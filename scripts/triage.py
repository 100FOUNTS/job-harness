"""Deterministic pre-filter: cheap rules first, so the LLM only reads jobs worth judging.

  job triage <slug> [--date YYYY-MM-DD] [--max 40]
  → data/<date>/shortlist.json  {shortlist: [...], rejected: [{key, title, reason}]}

Rules (all from targets.json):
- title must match one track's `title_include` (all words of a phrase in order, up to 2 other words/separators between) → that track is assigned (first match wins, tracks in priority order)
- title must not match `exclude_title` (seniority the candidate is not targeting)
- text must not match `exclude_text` (citizenship/PR/clearance requirements)
- location must match `locations_include`
After a change to targets.json, ads seen in the last 14 days (`--rejudge DAYS`, 0 = off) that were rejected under the
older targets are judged again with today's new ads, so widening a track also reaches ads already in jobs.db.
Before the shortlist cap, direct matches take turns by track (highest rank_adjust first), so no track is starved;
within a track, keyword overlap in the listing first, off-field titles last, newer ads on ties.
Shortlisted jobs get their full description (the source's detail(): LinkedIn guest page, SEEK GraphQL...; one request
each, spaced) and are re-judged. Company feeds (greenhouse, lever, ashby) already carry it: no request.
Generic titles that a track's `description_include` could still claim are read too, best keyword overlap first, at most
`max_detail_fetches` per run (default 60); the rest are rejected "not read: daily reading budget" (and judged again tomorrow).
Rejected-by-title ads carry `hits` (track keywords found in the ad text) as a near-miss score.
A description already in jobs.db is reused instead of fetched again. Every verdict, reason and description goes to jobs.db.
"""
from __future__ import annotations

import argparse
import json
import random
import re
import time
from typing import Any

from common import cand_dir, keep_previous, read_json, run_dir, save_json
from jobdb import descriptions, record_triage, rejudge_candidates, requirement_rejects


def rx(words: list[str]) -> re.Pattern[str] | None:
    return re.compile(r"\b(" + "|".join(re.escape(w) for w in words) + r")\b", re.I) if words else None


def xrx(words: list[str]) -> re.Pattern[str] | None:
    """Whole title exclusions, including simple plurals of the final word."""
    alts = [re.escape(w) + (r"(?:s|es)?" if re.search(r"[a-z]$", w, re.I) else "") for w in words]
    return re.compile(r"\b(" + "|".join(alts) + r")\b", re.I) if alts else None


SEP = r"[\s/&,|()\-–]+"
GAP = SEP + r"(?:\w+" + SEP + r"){0,2}"          # up to 2 other words (or "and", "UI"...) between the words of a phrase


def prx(phrases: list[str]) -> re.Pattern[str] | None:
    """Phrase matcher for titles: all words of a phrase, in order, with up to 2 other words or separators between them
    ("web developer" ~ "Web/UI Developer", "data integration" ~ "Data and Integration Specialist"). Whole words, except
    the last word of a phrase when it is a long stem (6+ letters: "cartograph" ~ "Cartographer", "hydrolog" ~
    "Hydrologist") or ends in "*" ("hse*" ~ "HSEQ Advisor"); "node" still does not match "Nodes"."""
    def alt(p: str) -> str:
        star = p.strip().endswith("*")
        ws = [w for w in re.split(r"[\s/\-–]+", p.strip().rstrip("*")) if w]
        last = re.escape(ws[-1]) + (r"\w*" if star or len(ws[-1]) >= 6 else "")
        return "(?:" + GAP.join([re.escape(w) for w in ws[:-1]] + [last]) + ")"
    alts = [alt(p) for p in phrases if p.strip()]
    return re.compile(r"\b(" + "|".join(alts) + r")\b", re.I) if alts else None


def hits(text: str, targets: dict[str, Any], words: bool = False) -> int:
    """Distinct track keywords (core + support, all tracks; + description_include words if `words`) found in the text."""
    low = text.lower()
    terms = {w.lower() for t in targets.get("tracks", []) for k in ("core", "support") for w in t.get("keywords", {}).get(k, [])}
    if words:
        terms |= {w.lower() for t in targets.get("tracks", []) for w in (t.get("description_include") or {}).get("words", [])}
    return sum(1 for w in terms if re.search(r"(?<!\w)" + re.escape(w) + r"(?!\w)", low))


def ad_text(j: dict[str, Any]) -> str:
    return " ".join([j.get("title", ""), j.get("teaser", ""), " ".join(j.get("bullets", [])), j.get("description", "")])


def words_rx(words: list[str]) -> str | None:
    return r"\b(" + "|".join(re.escape(w) for w in words) + r")" if words else None


OFF_FIELD_PENALTY = 18


def off_field_title_rx(targets: dict[str, Any]) -> re.Pattern[str] | None:
    ranking = targets.get("ranking") or {}
    if pattern := words_rx(ranking.get("off_field", [])):
        return re.compile(pattern + r"\w*\b", re.I)
    return None


def shortlist_priority(job: dict[str, Any], track: dict[str, Any],
                       off_field: re.Pattern[str] | None) -> int:
    """How well a direct match fits its own track, from what the listing shows before the full ad is read."""
    title = job.get("title", "")
    listing = " ".join([title, job.get("teaser", ""), " ".join(job.get("bullets", []))])
    penalty = OFF_FIELD_PENALTY if off_field and off_field.search(title) else 0
    return hits(listing, {"tracks": [track]}) - penalty


def listing_shown(job: dict[str, Any]) -> bool:
    return bool(job.get("teaser") or job.get("bullets"))


def rank_of(track: dict[str, Any]) -> int:
    try:
        return int(track.get("rank_adjust") or 0)
    except (TypeError, ValueError):
        return 0


def cap_order(direct: list[tuple[dict[str, Any], str | None, str]],
              targets: dict[str, Any]) -> list[tuple[dict[str, Any], str | None, str]]:
    """Order direct matches for the shortlist cap: tracks take turns, highest rank_adjust first (targets order breaks
    ties), so a low-priority track still gets slots instead of being starved; within a track, best listing fit first,
    off-field titles last, newer ads on ties (the input is newest first and the sorts are stable)."""
    tracks = {t["id"]: t for t in targets["tracks"]}
    off_field = off_field_title_rx(targets)
    groups: dict[str, list[tuple[dict[str, Any], str | None, str]]] = {}
    for row in direct:
        if row[1]:
            groups.setdefault(row[1], []).append(row)
    for rows in groups.values():
        score = {id(r): shortlist_priority(r[0], tracks[r[1]], off_field) for r in rows}
        # A bare listing (LinkedIn search shows only the title) would always lose to one with a teaser: give it the
        # track's median listing score instead, keeping its own off-field penalty.
        shown = sorted(score[id(r)] for r in rows if listing_shown(r[0]))
        median = shown[len(shown) // 2] if shown else 0
        for r in rows:
            if not listing_shown(r[0]):
                score[id(r)] += median
        rows.sort(key=lambda r: score[id(r)], reverse=True)
    queues = [groups[t["id"]] for t in sorted(targets["tracks"], key=rank_of, reverse=True) if t["id"] in groups]
    ordered = [q[i] for i in range(max(map(len, queues), default=0)) for q in queues if i < len(q)]
    return ordered + [row for row in direct if not row[1]]


def assign_track(title: str, tracks: list[dict[str, Any]], text: str = "") -> str | None:
    """First track (priority order) whose title_include matches and whose own exclude_title does not.
    Then `description_include` {words, min, titles}: a generic title (e.g. "Fire Planning Officer") whose ad
    mentions the track's words at least `min` times."""
    for t in tracks:
        r, ex = prx(t.get("title_include", [])), xrx(t.get("exclude_title", []))
        if r and r.search(title) and not title_excluded(ex, title):
            return t["id"]
    for t in tracks:
        di, ex = t.get("description_include"), xrx(t.get("exclude_title", []))
        if not di or title_excluded(ex, title) or not (prx(di.get("titles", [])) or re.compile("")).search(title):
            continue
        if len(rx(di["words"]).findall(text)) >= di.get("min", 3):
            return t["id"]
    return None


YEARS_REQ = re.compile(r"(?:minimum|min\.?|at least|over|more than)?\s*(?<![\w.,$])(\d{1,2})(?![\d.,]\d)\s*(?:\+|-|–|to)?\s*(?:(?<![\w.,$])(\d{1,2})(?![\d.,]\d))?\s*\+?\s*years?(?:'|’)?\s*(?:of\s+)?(?:\w+\s+){0,4}?experience", re.I)
# A "N years" figure that describes the employer, not the candidate: "our 150 years of experience", "established over 20 years ago"
COMPANY_TENURE = re.compile(r"\b(?:our|company|firm|business(?:es)?|organi[sz]ation|group|history|heritage|established|founded|since\s+\d{4}|"
                            r"in\s+business|family[- ](?:owned|run)|combined|collective|(?:operating|trading|operated|serving|delivering|providing)\s+(?:for|since))\b", re.I)
CANDIDATE_ASK = re.compile(r"\b(?:you|your|candidates?|applicants?|successful|must|requires?|required|requirements?|essential|minimum|"
                           r"desirable|ideally|proven|demonstrated|should|seeking|looking\s+for)\b", re.I)


SENT_END = re.compile(r"(?<![A-Za-z]\.[A-Za-z])[.!?;](?:\s|$)|[\n•]")           # not inside "e.g." or "a.m."


def sentence_span(text: str, pos: int) -> tuple[int, int]:
    """Start and end of the sentence or bullet around a position: bounded by a full stop, ; ! ? or a line break."""
    start = max((m.end() for m in SENT_END.finditer(text[:pos])), default=0)
    end = SENT_END.search(text, pos)
    return start, end.start() if end else len(text)


def sentence_at(text: str, pos: int) -> str:
    return text[slice(*sentence_span(text, pos))]


def min_years_required(text: str) -> int | None:
    """Smallest 'N years experience' requirement in the ad (for '3-5 years' → 3). None if not stated.
    Whole numbers only ("150 years" is not 15) and not the employer's own history ("our 20 years in business")."""
    vals = []
    for m in YEARS_REQ.finditer(text):
        if not 0 < int(m.group(1)) < 30:
            continue
        sentence = sentence_at(text, m.start(1))
        if COMPANY_TENURE.search(sentence) and not CANDIDATE_ASK.search(sentence):
            continue
        vals.append(int(m.group(1)))
    return min(vals) if vals else None


# --- Eligibility clauses: an excluded phrase that sits in a clause offering a way in for a temporary visa holder is not a barrier
PERMANENT = re.compile(r"\b(?:permanent(?:ly)?|PR|residen\w+|citizen\w*|indefinite(?:ly)?|settled|ongoing)\b", re.I)
ALTERNATIVE = re.compile(
    r"(?:(?:full|valid|unrestricted|appropriate|current|relevant|existing|ongoing|working|legal|a|an|the)\s+){0,3}"
    r"(?:work(?:ing)?\s+(?:rights?|visas?|entitlements?|authori[sz]ation)"
    r"|(?:the\s+)?rights?\s+to\s+work|visas?(?:\s+holders?)?|(?:eligible|eligibility|entitled|authori[sz]ed|permitted|able)\s+to\s+work"
    r"|(?:legally\s+)?entitled\s+to\s+work|permission\s+to\s+work)", re.I)
CONNECTOR = re.compile(r"\b(?:or|and\s*/\s*or)\b|/", re.I)
NOT_PERMANENT_AFTER = re.compile(r"^\W*(?:\w+\W+){0,5}?(?:permanent(?:ly)?|indefinite(?:ly)?|ongoing)\b", re.I)
NEGATED = re.compile(r"\b(?:not\s+(?:be\s+)?(?:a\s+)?(?:required|essential|necessary|mandatory|requirement|needed)|no\s+need|"
                     r"(?:does|do|did)\s*n['’]?o?t\s+need|need\s+not|(?:is|are)n['’]t\s+(?:required|essential|necessary)|without\s+the\s+need)\b", re.I)


def offers_alternative(clause: str) -> bool:
    """True if the clause lets someone without the excluded status in: 'citizen or have the right to work in Australia',
    'citizenship or valid work rights', 'visa holders welcome'. Not when the only other option is also permanent
    ('citizen or permanent resident', 'visa with permanent work rights', 'visa to live and work indefinitely')."""
    for c in CONNECTOR.finditer(clause):
        after = clause[c.end():c.end() + 140]
        for a in ALTERNATIVE.finditer(after):
            between = after[:a.start()]
            if len(between.split()) > 6 or PERMANENT.search(between) or NOT_PERMANENT_AFTER.match(after[a.end():a.end() + 60]):
                continue
            return True
        before = clause[max(0, c.start() - 70):c.start()]                    # "valid work rights or Australian citizenship"
        for a in ALTERNATIVE.finditer(before):
            if len(before[a.end():].split()) <= 6 and not PERMANENT.search(before[max(0, a.start() - 30):a.start()]):
                return True
    return False


def requirement_hit(text: str, ex_text: re.Pattern[str]) -> re.Match[str] | None:
    """First excluded phrase in the ad that really is a barrier: not negated ('citizenship is not required') and not
    offered with a way in for a temporary visa holder ('Australian citizenship or rights to work in Australia').
    Judged on the clause around the phrase (ads often lose their punctuation), never on the whole ad."""
    for m in ex_text.finditer(text):
        start, end = sentence_span(text, m.start())
        sentence, p = text[start:end], m.start() - start
        if NEGATED.search(sentence[max(0, p - 60):p + len(m.group()) + 80]) or offers_alternative(sentence[max(0, p - 90):p + len(m.group()) + 140]):
            continue
        return m
    return None


# --- Title exclusions: "Assistant Project Manager", "Trainee Water Treatment Operator" are entry level, not the excluded seniority
ENTRY_WORD = re.compile(r"(?:assistant|trainee|graduate|junior|jr|apprentice|cadet|intern|entry[- ]level)", re.I)
NEVER_ENTRY = re.compile(r"(?:director|head|chief|partner|president|principal|executive|vp)\b", re.I)


def title_excluded(ex: re.Pattern[str] | None, title: str) -> re.Match[str] | None:
    """First excluded word in the title, unless an entry-level qualifier (assistant, trainee, graduate, junior, apprentice,
    cadet, intern) stands up to 2 words before it in the same segment ("Assistant Project Manager", "Graduate Environmental
    Project Manager"). Top-level words (director, head, chief, partner...) stay excluded whatever the prefix."""
    if not ex:
        return None
    for m in ex.finditer(title):
        before = re.split(r"\s[-–]\s|[|,:/(]", title[:m.start()])[-1]
        near = " ".join(before.split()[-3:])
        if not NEVER_ENTRY.match(m.group()) and any(ENTRY_WORD.fullmatch(w.strip(".")) for w in re.findall(r"entry[- ]level|[\w.]+", near, re.I)):
            continue
        return m
    return None


def judge(job: dict[str, Any], targets: dict[str, Any]) -> tuple[str | None, str]:
    title = job.get("title", "")
    if blocked := targets.get("exclude_companies"):         # set by blocklist.with_blocklist: whole-name match, see blocklist.py
        from blocklist import matches
        if name := matches(job.get("company", ""), blocked):
            return None, f"company excluded ('{name}')"
    text = " ".join([title, job.get("teaser", ""), " ".join(job.get("bullets", [])), job.get("description", "")])
    ex_title, ex_text, loc = xrx(targets.get("exclude_title", [])), rx(targets.get("exclude_text", [])), rx(targets.get("locations_include", []))
    # "Scientist to Associate Director": a seniority range is judged by its entry point, not its ceiling
    lead = re.split(r"\s+to\s+", title, maxsplit=1, flags=re.I)[0]
    if m := title_excluded(ex_title, lead):
        return None, f"seniority/title excluded ('{m.group()}')"
    if ex_text and (m := requirement_hit(text, ex_text)):
        return None, f"requirement excluded ('{m.group()}')"
    my = targets.get("max_years_required")
    req = min_years_required(text)
    if my is not None and req is not None and req > my:
        return None, f"requires {req}+ years (max {my})"
    if loc and job.get("location") and not loc.search(job["location"]):
        return None, f"location '{job['location']}'"
    track = assign_track(title, targets["tracks"], text)
    if not track:
        return None, "title does not match any target track"
    return track, "ok"


GENERIC_ORG = {"the", "of", "and", "shire", "city", "town", "department", "dept", "council", "government", "group", "pty", "ltd"}


# Title tails that only say where, how long or how senior: the same ad reposted, not a different role
NOISE_TAIL = re.compile(r"\b(perth|wa|western australia|adelaide|sa|regional|remote|metro|based|fifo|dido|roster|\d+\s*:\s*\d+"
                        r"|contract|month|year|fixed[- ]term|permanent|full[- ]time|part[- ]time|hybrid|immediate start)\b|\bto\b", re.I)


def dedupe_key(title: str, company: str) -> str:
    """Same ad posted on both platforms or twice by the same employer: normalised title + first company word.
    Tails after " - " stay unless they are only place/term/seniority noise: "Environmental Consultant – Contaminated
    Lands" and "Environmental Consultant - Environmental Approvals" at WSP are different roles."""
    head, *tails = re.split(r"\s+[-–|]\s+", title)
    keep = [t for t in tails if not NOISE_TAIL.search(t)]
    words = [w for w in re.findall(r"[a-z]+", company.lower()) if w not in GENERIC_ORG]
    return re.sub(r"[^a-z]+", " ", " ".join([head] + keep).lower()).strip() + "|" + (words or [""])[0]


def bar_twins(barred: dict[str, str], stored: list[dict[str, str]], targets: dict[str, Any]) -> dict[str, str]:
    """The twin-ad bar follows today's rules, not the ones in force when an ad was first rejected: an ad stored as rejected
    for a requirement is judged on its stored text again; if the requirement no longer holds (the clause offers a way in)
    its bar is lifted, unless another copy of the same ad still holds it."""
    ex_text = rx(targets.get("exclude_text", []))
    held, lifted = {}, set()
    for r in stored:
        key = dedupe_key(r["title"], r["company"])
        text = " ".join([r["title"], r["teaser"], r["description"]])
        if ex_text and (m := requirement_hit(text, ex_text)):
            held[key] = f"requirement excluded ('{m.group()}')"
        else:
            lifted.add(key)
    return {k: v for k, v in barred.items() if k not in lifted - set(held)} | held


def by_description_possible(title: str, targets: dict[str, Any]) -> bool:
    """A title that a track's `description_include` could still claim once the full ad is read."""
    for t in targets["tracks"]:
        di, ex = t.get("description_include"), xrx(t.get("exclude_title", []))
        if di and not title_excluded(ex, title) and (not di.get("titles") or prx(di["titles"]).search(title)):
            return True
    return False


def record_routes(slug: str, short: list[dict[str, Any]]) -> None:
    """How each shortlisted job is applied for (portal form or the employer's site): kept on the job and in jobs.db."""
    from applyroute import record_many
    record_many(slug, short)
    from jobdb import restore_routes
    restore_routes(slug, short)


def triage(slug: str, day: str | None, max_n: int, rejudge_days: int = 14) -> dict[str, Any]:
    import sources
    readers = {n: (m.detail, getattr(m, "DETAIL_DELAY", (0.8, 1.8))) for n, m in sources.REGISTRY.items() if sources.has(n, "detail")}
    from blocklist import with_blocklist
    targets = with_blocklist(slug, read_json(cand_dir(slug) / "targets.json"))
    jobs = read_json(run_dir(slug, day) / "jobs.json", {"new_jobs": []})["new_jobs"]
    if rejudge_days:                                            # targets changed: recent ads rejected under the old ones
        have = {j["key"] for j in jobs}
        jobs += [j for j in rejudge_candidates(slug, targets, rejudge_days) if j["key"] not in have]
    known = descriptions(slug, [j["key"] for j in jobs])        # fetched on an earlier day: no second request
    for j in jobs:
        j["description"] = j.get("description") or known.get(j["key"], "")
    short, rejected = [], []

    def reject(j: dict[str, Any], why: str) -> None:
        r = {"key": j["key"], "title": j.get("title"), "company": j.get("company"), "reason": why}
        if why.startswith("title does not match"):
            r["hits"] = hits(ad_text(j), targets)             # near-miss score: track keywords the ad mentions anyway
        rejected.append(r)

    def read(j: dict[str, Any]) -> tuple[str | None, str]:
        """One spaced request for the full ad (empty on failure: teaser + bullets still judged), then judged again."""
        fn, (lo, hi) = readers[j["platform"]]
        j["description"] = fn(j["id"])
        time.sleep(random.uniform(lo, hi))
        track, why = judge(j, targets)
        if track and not j["description"] and j["platform"] == "linkedin":
            track, why = None, "description unavailable (LinkedIn rate limit): retry tomorrow"
        return track, why

    direct, maybes = [], []
    for j in sorted(jobs, key=lambda x: x.get("listed", ""), reverse=True):
        track, why = judge(j, targets)
        if (not track and why.startswith("title does not match") and not j.get("description")
                and j["platform"] in readers and by_description_possible(j.get("title", ""), targets)):
            maybes.append(j)
        else:
            direct.append((j, track, why))
    direct = cap_order(direct, targets)
    for j, track, why in direct:                                # titles that already match a track: no reading budget
        if track and len(short) < max_n:
            if not j.get("description") and j["platform"] in readers:
                track, why = read(j)
            if track:
                short.append(j | {"track": track}); continue
        reject(j, why if not track else "over shortlist cap")
    # Generic titles whose ad might still qualify: most promising first, within the daily reading budget
    budget = targets.get("max_detail_fetches", 60)
    maybes.sort(key=lambda x: hits(ad_text(x), targets, words=True), reverse=True)     # stable: recency breaks ties
    for j in maybes:
        if len(short) >= max_n:
            reject(j, "title does not match any target track")
        elif budget <= 0:
            reject(j, "title does not match any target track (not read: daily reading budget)")
        else:
            budget -= 1
            track, why = read(j)
            if track:
                short.append(j | {"track": track})
            else:
                reject(j, why)
    # The same ad on the other platform can be shorter (SEEK often drops the eligibility paragraph LinkedIn keeps):
    # a twin excluded for a requirement takes its shortlisted copy with it.
    # Remembered across days: the readable twin may not be readable tomorrow (LinkedIn 429).
    barred_file = cand_dir(slug) / "barred.json"
    barred = bar_twins(read_json(barred_file, {}), requirement_rejects(slug), targets)
    barred.update({dedupe_key(r["title"] or "", r["company"] or ""): r["reason"] for r in rejected
                   if r["reason"].startswith("requirement excluded")})
    save_json(barred_file, barred)
    for j in [j for j in short if dedupe_key(j.get("title", ""), j.get("company", "")) in barred]:
        short.remove(j)
        rejected.append({"key": j["key"], "title": j.get("title"), "company": j.get("company"),
                         "reason": "twin ad " + barred[dedupe_key(j.get("title", ""), j.get("company", ""))]})
    out = {"shortlist": short, "rejected": rejected}
    record_triage(slug, jobs, short, rejected, targets)
    record_routes(slug, short)
    keep_previous(run_dir(slug, day) / "shortlist.json")
    save_json(run_dir(slug, day) / "shortlist.json", out)
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("slug"); ap.add_argument("--date"); ap.add_argument("--max", type=int, default=40)
    ap.add_argument("--rejudge", type=int, default=14, metavar="DAYS",
                    help="also judge ads seen in the last DAYS days that were rejected under older targets (0: off)")
    a = ap.parse_args()
    r = triage(a.slug, a.date, a.max, a.rejudge)
    reasons: dict[str, int] = {}
    for x in r["rejected"]:
        k = x["reason"].split(" (")[0].split(" '")[0]
        reasons[k] = reasons.get(k, 0) + 1
    print(json.dumps({"shortlist": len(r["shortlist"]), "rejected": len(r["rejected"]), "reasons": reasons,
                      "shortlisted": [f"{j['track']}: {j['title']} — {j.get('company', '')}" for j in r["shortlist"]]},
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
