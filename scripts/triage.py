"""Deterministic pre-filter: cheap rules first, so the LLM only reads jobs worth judging.

  job triage <slug> [--date YYYY-MM-DD] [--max 40]
  → data/<date>/shortlist.json  {shortlist: [...], rejected: [{key, title, reason}]}

Rules (all from targets.json):
- title must match one track's `title_include` (all words of a phrase in order, up to 2 other words/separators between) → that track is assigned (first match wins, tracks in priority order)
- title must not match `exclude_title` (seniority the candidate is not targeting)
- text must not state an `exclude_text` requirement. An explicit fixed-term opening for temporary visa holders
  can lift a citizenship/PR exclusion.
- a title match can pass with a minimum above the configured years maximum, up to (but excluding) twice that maximum
- location must match `locations_include`
After a change to targets.json or the filter rules, ads seen in the last 14 days (`--rejudge DAYS`, 0 = off) that were
rejected under the older rules are judged again with today's new ads.
Before the shortlist cap, direct matches take turns by track (highest rank_adjust first), so no track is starved;
within a track, keyword overlap in the listing first, off-field titles last, newer ads on ties.
A track's optional `max_per_day` (integer >= 1) limits how many of its jobs the harness sends by itself each day
(apply.py). It does not limit the shortlist or the daily package. Ads that versions 0.15.0 to 0.16.1 deferred for that
limit still return while within `max_age_days` of their last sighting.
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
from datetime import date, timedelta
from typing import Any

from blocklist import normalise as normalise_company
from common import cand_dir, keep_previous, read_json, run_dir, save_json, today
from jobdb import connect, descriptions, job_from_row, pending_alerts, record_triage, rejudge_candidates, requirement_rejects
from sponsorship import (FIXED_TERM_NOTES, has_fixed_term_eligibility, is_citizenship_requirement,
                         requirement_hit, requirement_pattern, sentence_at)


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


def eligibility_text(job: dict[str, Any]) -> str:
    """Use the full ad where it repeats a preview that may have omitted the following clause."""
    description = job.get("description", "")
    previews = [job.get("teaser", ""), *job.get("bullets", [])]
    full = description.casefold()
    return " ".join([job.get("title", ""), *(p for p in previews if p.casefold() not in full), description])


def fixed_term_eligibility(job: dict[str, Any]) -> bool:
    return bool(job.get("fixed_term_eligibility")) or has_fixed_term_eligibility(eligibility_text(job))


def title_track(title: str, tracks: list[dict[str, Any]]) -> str | None:
    for t in tracks:
        r, ex = prx(t.get("title_include", [])), xrx(t.get("exclude_title", []))
        if r and r.search(title) and not title_excluded(ex, title):
            return t["id"]
    return None


def words_rx(words: list[str]) -> str | None:
    return r"\b(" + "|".join(re.escape(w) for w in words) + r")" if words else None


OFF_FIELD_PENALTY = 18
DEFERRED_TRACK_CAP = "below the daily track cap"


def track_daily_limit(track: dict[str, Any]) -> int | None:
    if "max_per_day" not in track:
        return None
    limit = track["max_per_day"]
    if type(limit) is not int or limit < 1:
        raise ValueError(f"track '{track.get('id', '?')}': max_per_day must be an integer >= 1 (got {limit!r})")
    return limit


def track_daily_limits(targets: dict[str, Any]) -> dict[str, int]:
    return {t.get("id", ""): limit for t in targets["tracks"]
            if isinstance(t, dict) and (limit := track_daily_limit(t)) is not None}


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


def cap_order(direct: list[tuple[Any, ...]],
              targets: dict[str, Any]) -> list[tuple[Any, ...]]:
    """Order direct matches for the shortlist cap: tracks take turns, highest rank_adjust first (targets order breaks
    ties), so a low-priority track still gets slots instead of being starved; within a track, best listing fit first,
    off-field titles last, newer ads on ties (the input is newest first and the sorts are stable)."""
    tracks = {t["id"]: t for t in targets["tracks"]}
    off_field = off_field_title_rx(targets)
    groups: dict[str, list[tuple[Any, ...]]] = {}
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


def assign_track(title: str, tracks: list[dict[str, Any]], text: str = "", *, description: str = "") -> str | None:
    """First track (priority order) whose title_include matches and whose own exclude_title does not.
    Then `description_include` {words, min, titles}: a generic title (e.g. "Fire Planning Officer") whose ad
    mentions the track's words at least `min` times (`description_only` limits fallback evidence to the full ad).
    With `required: true`, the direct title match instead
    needs at least `min` distinct configured terms in the description, and there is no fallback for that track."""
    for t in tracks:
        if not title_track(title, [t]):
            continue
        di = t.get("description_include") or {}
        if not di.get("required"):
            return t["id"]
        if (pattern := rx(di["words"])) and len({m[0].casefold() for m in pattern.finditer(description)}) >= di.get("min", 3):
            return t["id"]
    for t in tracks:
        di, ex = t.get("description_include"), xrx(t.get("exclude_title", []))
        if not di or di.get("required") or title_excluded(ex, title) or not (prx(di.get("titles", [])) or re.compile("")).search(title):
            continue
        if len(rx(di["words"]).findall(description if di.get("description_only") else text)) >= di.get("min", 3):
            return t["id"]
    return None


YEARS_NUMBER = r"(?<![\w.,$])\d{1,2}(?!\d|[.,]\d)"
YEARS_UPPER = rf"(?:\s*[-–]\s*|\s+to\s+){YEARS_NUMBER}"
YEARS_UNIT = r"\s*\+?\s*years?\b"
YEARS_REQ = re.compile(rf"({YEARS_NUMBER})(?:{YEARS_UPPER})?{YEARS_UNIT}"
                       r"(?:'|’)?\s*(?:of\s+)?(?:\w+\s+){0,4}?experience\b", re.I)
YEARS_RANGE = rf"({YEARS_NUMBER}){YEARS_UPPER}{YEARS_UNIT}"
TITLE_YEARS_RANGE = re.compile(rf"{YEARS_RANGE}(?!\s+ago\b)", re.I)
TITLE_YEARS_MINIMUM = re.compile(rf"\(\s*({YEARS_NUMBER}){YEARS_UNIT}\s*\)", re.I)
YEARS_RANGE_END = re.compile(rf"(?:^|[,(:])\s*{YEARS_RANGE}[).!?]*\s*$", re.I)
# A "N years" figure that describes the employer, not the candidate: "our 150 years of experience", "established over 20 years ago"
COMPANY_TENURE = re.compile(r"\b(?:our|company|firm|business(?:es)?|organi[sz]ation|group|history|heritage|established|founded|since\s+\d{4}|"
                            r"in\s+business|family[- ](?:owned|run)|combined|collective|(?:operating|trading|operated|serving|delivering|providing)\s+(?:for|since))\b", re.I)
CANDIDATE_ASK = re.compile(r"\b(?:you|your|candidates?|applicants?|successful|must|requires?|required|requirements?|essential|minimum|"
                           r"desirable|ideally|proven|demonstrated|should|seeking|looking\s+for)\b", re.I)


def min_years_required(text: str, *, title: str = "") -> int | None:
    """Smallest whole-year experience requirement, including a title range or a parenthetical minimum.
    Use the lower end of a range and ignore the employer's own history."""
    vals = []
    for source, pattern in ((text, YEARS_REQ), (text, YEARS_RANGE_END),
                            (title, TITLE_YEARS_RANGE), (title, TITLE_YEARS_MINIMUM)):
        for m in pattern.finditer(source):
            years = int(m.group(1))
            if not 0 < years <= 50:
                continue
            sentence = sentence_at(source, m.start(1))
            if COMPANY_TENURE.search(sentence) and not CANDIDATE_ASK.search(sentence):
                continue
            vals.append(years)
    return min(vals) if vals else None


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
    text = ad_text(job)
    ex_title = xrx(targets.get("exclude_title", []))
    ex_text = requirement_pattern(targets.get("exclude_text", []))
    loc = rx(targets.get("locations_include", []))
    # "Scientist to Associate Director": a seniority range is judged by its entry point, not its ceiling
    lead = re.split(r"\s+to\s+", title, maxsplit=1, flags=re.I)[0]
    if m := title_excluded(ex_title, lead):
        return None, f"seniority/title excluded ('{m.group()}')"
    if ex_text and (m := requirement_hit(eligibility_text(job), ex_text)):
        return None, f"requirement excluded ('{m.group()}')"
    my = targets.get("max_years_required")
    req = min_years_required(text, title=title)
    if (my is not None and req is not None and req > my
            and (req >= 2 * my or not title_track(title, targets["tracks"]))):
        return None, f"requires {req}+ years (max {my})"
    if loc and job.get("location") and not loc.search(job["location"]):
        return None, f"location '{job['location']}'"
    track = assign_track(title, targets["tracks"], text, description=job.get("description", ""))
    if not track:
        return None, "title does not match any target track"
    return track, "ok"


GENERIC_ORG = {"the", "of", "and", "shire", "city", "town", "department", "dept", "council", "government", "group", "pty", "ltd"}


# Title tails that only say where, how long or how senior: the same ad reposted, not a different role
NOISE_TAIL = re.compile(r"\b(perth|wa|western australia|adelaide|sa|regional|remote|metro|based|fifo|dido|roster|\d+\s*:\s*\d+"
                        r"|contract|month|year|fixed[- ]term|permanent|full[- ]time|part[- ]time|hybrid|immediate start)\b|\bto\b", re.I)


def title_without_noise(title: str) -> str:
    head, *tails = re.split(r"\s+[-–|]\s+", title)
    return " ".join([head, *(t for t in tails if not NOISE_TAIL.search(t))])


def dedupe_key(title: str, company: str) -> str:
    """Same ad posted on both platforms or twice by the same employer: normalised title + first company word.
    Tails after " - " stay unless they are only place/term/seniority noise: "Environmental Consultant – Contaminated
    Lands" and "Environmental Consultant - Environmental Approvals" at WSP are different roles."""
    words = [w for w in re.findall(r"[a-z]+", company.lower()) if w not in GENERIC_ORG]
    return re.sub(r"[^a-z]+", " ", title_without_noise(title).lower()).strip() + "|" + (words or [""])[0]


def bar_twins(barred: dict[str, str], stored: list[dict[str, str]], targets: dict[str, Any]) -> dict[str, str]:
    """The twin-ad bar follows today's rules, not the ones in force when an ad was first rejected: an ad stored as rejected
    for a requirement is judged on its stored text again; if the requirement no longer holds (the clause offers a way in)
    its bar is lifted, unless another copy of the same ad still holds it."""
    ex_text = requirement_pattern(targets.get("exclude_text", []))
    held, lifted = {}, set()
    for r in stored:
        key = dedupe_key(r["title"], r["company"])
        text = eligibility_text(r)
        if ex_text and (m := requirement_hit(text, ex_text)):
            held[key] = f"requirement excluded ('{m.group()}')"
        else:
            lifted.add(key)
    return {k: v for k, v in barred.items() if k not in lifted - set(held)} | held


GENERIC_PENDING_WORDS = frozenset("job role position officer coordinator assistant adviser advisor administrator "
                                 "specialist consultant analyst technician worker manager trainee graduate technical".split())
PENDING_ALERT_LIMIT = 40


def by_description_possible(title: str, targets: dict[str, Any], *, email: bool = False) -> bool:
    """A title that a track's `description_include` could still claim once the full ad is read."""
    for t in targets["tracks"]:
        di, ex = t.get("description_include"), xrx(t.get("exclude_title", []))
        if not di or not di.get("words") or title_excluded(ex, title):
            continue
        if di.get("required") and not title_track(title, [t]):
            continue
        title_gate = prx(di.get("titles", [])) if not di.get("required") else None
        if title_gate and not title_gate.search(title):
            continue
        if not email:
            return True
        # A broad gate such as "Officer" needs topical evidence in the title before asking for a manual read.
        keywords = t.get("keywords", {})
        terms = [*di.get("titles", []), *di["words"], *keywords.get("core", []), *keywords.get("support", [])]
        specific = prx([term for term in terms if any(w.rstrip("s") not in GENERIC_PENDING_WORDS
                                                     for w in re.findall(r"[a-z]+", term.lower()))])
        if specific and specific.search(title):
            return True
    return False


def pending_alert_groups(jobs: list[dict[str, Any]], targets: dict[str, Any]) -> list[list[dict[str, Any]]]:
    """Group fallback titles by normalised role and employer, newest first. Keep direct matches individually."""
    groups = {}
    for job in sorted(jobs, key=lambda j: j.get("listed") or "", reverse=True):
        company = normalise_company(job["company"])
        key = (job["key"],)
        if company and not job.get("description") and not title_track(job["title"], targets["tracks"]):
            key = (company, " ".join(re.findall(r"\w+", title_without_noise(job["title"]).casefold())))
        groups.setdefault(key, []).append(job)
    return list(groups.values())


def pending_alert_entries(groups: list[list[dict[str, Any]]]) -> list[dict[str, Any]]:
    return [group[0] | {"count": len(group)} for group in groups]


def record_routes(slug: str, short: list[dict[str, Any]]) -> None:
    """How each shortlisted job is applied for (portal form or the employer's site): kept on the job and in jobs.db."""
    from applyroute import record_many
    record_many(slug, short)
    from jobdb import restore_routes
    restore_routes(slug, short)


def deferred_track_jobs(slug: str, day: str | None, max_age_days: int) -> list[dict[str, Any]]:
    if not (cand_dir(slug) / "jobs.db").is_file():
        return []
    from tracker import seen_keys

    day = day or today()
    since = (date.fromisoformat(day) - timedelta(days=max_age_days)).isoformat()
    tracked = seen_keys(slug)
    with connect(slug, readonly=True) as con:
        rows = con.execute("SELECT * FROM jobs WHERE verdict='shortlisted' AND outcome=? AND last_seen BETWEEN ? AND ? "
                           "ORDER BY listed DESC, key", (DEFERRED_TRACK_CAP, since, day))
        return [job_from_row(row) for row in rows if row["key"] not in tracked]


def triage(slug: str, day: str | None, max_n: int, rejudge_days: int = 14) -> dict[str, Any]:
    import methods
    import sources
    from discover import BLOCKED_ERROR
    readers = {n: (m.detail, getattr(m, "DETAIL_DELAY", (0.8, 1.8))) for n, m in sources.REGISTRY.items() if sources.has(n, "detail")}
    from blocklist import with_blocklist
    targets = with_blocklist(slug, read_json(cand_dir(slug) / "targets.json"))
    track_daily_limits(targets)
    discovery = read_json(run_dir(slug, day) / "jobs.json", {"new_jobs": []})
    # Discovery and triage can run in separate processes. An earlier successful search can leave ads in the queue.
    sources.seek.start_run(blocked=any(row.get("platform") == "seek" and BLOCKED_ERROR.search(row.get("error") or "")
                                      for row in discovery.get("searches", [])),
                           backend=methods.seek_backend(slug), slug=slug, stage="triage")
    sources.linkedin.set_backend(methods.linkedin_backend(slug))
    jobs = discovery["new_jobs"]
    if rejudge_days:                                            # old rules or repeat email sightings after the shortlist cap
        have = {j["key"] for j in jobs}
        jobs += [j for j in rejudge_candidates(slug, targets, rejudge_days, day=day) if j["key"] not in have]
    pending_by_key = {j["key"]: j for j in pending_alerts(slug)}
    queued = {j["key"] for j in jobs}
    for j in jobs:
        if prior := pending_by_key.get(j["key"]):
            j.update({k: v for k, v in prior.items() if v and not j.get(k)})
    jobs += [j for k, j in pending_by_key.items() if k not in queued and j["description"]]
    deferred = {j["key"]: j for j in deferred_track_jobs(slug, day, targets.get("max_age_days", 3))}
    queued = {j["key"] for j in jobs}
    jobs += [j for k, j in deferred.items() if k not in queued]
    known = descriptions(slug, [j["key"] for j in jobs])        # fetched on an earlier day: no second request
    for j in jobs:
        j["description"] = j.get("description") or known.get(j["key"], "")
    short, rejected, pending = [], [], []
    disabled = set()
    if any(j.get("email_board") for j in jobs):
        disabled = set(methods.read_disabled(slug))

    def can_read(j):
        return (j["platform"] in readers and not j.get("unresolved_url")
                and (not j.get("email_board") or j["platform"] not in disabled))

    def reject(j: dict[str, Any], why: str) -> None:
        r = {"key": j["key"], "title": j.get("title"), "company": j.get("company"), "reason": why}
        if why.startswith("title does not match"):
            r["hits"] = hits(ad_text(j), targets)             # near-miss score: track keywords the ad mentions anyway
        rejected.append(r)

    def read(j: dict[str, Any]) -> tuple[str | None, str]:
        """One spaced request for the full ad (empty on failure: teaser + bullets still judged), then judged again."""
        fn, (lo, hi) = readers[j["platform"]]
        j["description"] = fn(j["id"], j.get("url", "")) if j["platform"] == "gumtree" else fn(j["id"])
        if j["platform"] == "ntgov" and j["description"] and not j.get("apply_ats"):
            if route := sources.ntgov.route(j["id"]):
                j["apply_route"], j["apply_ats"] = route
        time.sleep(random.uniform(lo, hi))
        track, why = judge(j, targets)
        if track and not j["description"] and j["platform"] == "linkedin":
            track, why = None, "description unavailable (LinkedIn rate limit): retry tomorrow"
        return track, why

    direct, maybes, carry = [], [], []
    for j in sorted(jobs, key=lambda x: x.get("listed") or "", reverse=True):
        track, why = judge(j, targets)
        if (j.get("email_board") and (j.get("unresolved_url") or j["platform"] in disabled)
                and not j.get("apply_route")):
            j["apply_route"] = "unknown"
        readable = not j["description"] and can_read(j)
        citizenship_preview = readable and why.startswith("requirement excluded") and is_citizenship_requirement(why)
        if track and j["key"] in deferred:
            carry.append(j | {"track": track, "deferred_track_cap": True})
        elif citizenship_preview and title_track(j.get("title", ""), targets["tracks"]):
            direct.append((j, track, why, True))
        elif ((citizenship_preview or (not track and why.startswith("title does not match") and not j["description"]))
              and (readable or j.get("email_board"))
              and by_description_possible(j["title"], targets, email=not readable)):
            maybes.append(j)
        else:
            direct.append((j, track, why, bool(track and readable)))
    direct = cap_order(direct, targets)
    for j, track, why, needs_detail in direct:                  # titles that already match a track: no reading budget
        if track or needs_detail:
            if len(short) < max_n:
                if needs_detail:
                    track, why = read(j)
                if track and (j["description"] or not j.get("email_board")):
                    short.append(j | {"track": track})
                    continue
            if j.get("email_board") and (not j["description"] or (track and j["key"] in pending_by_key)):
                if title_track(j["title"], targets["tracks"]) or by_description_possible(j["title"], targets, email=True):
                    pending.append(j)
                    continue
                if track and not j["description"]:
                    reject(j, "email alert title lacks track evidence")
                    continue
        reject(j, why if not track else "over shortlist cap")
    # Generic titles whose ad might still qualify: most promising first, within the daily reading budget
    budget = targets.get("max_detail_fetches", 60)
    maybes.sort(key=lambda x: hits(ad_text(x), targets, words=True), reverse=True)     # stable: recency breaks ties
    for j in maybes:
        manual_read = j.get("email_board") and by_description_possible(j["title"], targets, email=True)
        if j.get("email_board") and (not can_read(j) or len(short) >= max_n or budget <= 0):
            if manual_read:
                pending.append(j)
            else:
                reject(j, "title does not match any target track (not read: daily reading budget)")
        elif len(short) >= max_n:
            reject(j, "title does not match any target track")
        elif budget <= 0:
            reject(j, "title does not match any target track (not read: daily reading budget)")
        else:
            budget -= 1
            track, why = read(j)
            if track:
                short.append(j | {"track": track})
            elif manual_read and not j["description"]:
                pending.append(j)
            else:
                reject(j, why)
    short.extend(carry)  # Already shortlisted on an earlier run, outside the cap for new ads.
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
    for j in short:
        if fixed_term_eligibility(j):
            j["fixed_term_eligibility"] = True
    # Older unread alerts share the same limit. Retain the member keys so later sightings keep their group count.
    considered = {j["key"] for j in jobs}
    for key, j in pending_by_key.items():
        if key not in considered:
            if title_track(j["title"], targets["tracks"]) or by_description_possible(j["title"], targets, email=True):
                pending.append(j)
            else:
                reject(j, "email alert title lacks track evidence")
    groups, dropped, fallback_count = [], 0, 0
    for group in pending_alert_groups(pending, targets):
        lead = group[0]
        if lead["description"] or title_track(lead["title"], targets["tracks"]):
            groups.append(group)
        elif fallback_count < PENDING_ALERT_LIMIT:
            groups.append(group)
            fallback_count += 1
        else:
            dropped += 1
            for j in group:
                reject(j, "pending description cap")
    out = {"shortlist": short, "rejected": rejected}
    if groups:
        out["pending_description"] = pending_alert_entries(groups)
    if dropped:
        out["pending_description_dropped"] = dropped
    record_triage(slug, jobs, short, rejected, targets, (j for group in groups for j in group))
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
    import board_browser                                        # Indeed/Jora descriptions: only when methods.json selects the browser read
    with board_browser.run(a.slug):
        r = triage(a.slug, a.date, a.max, a.rejudge)
    reasons: dict[str, int] = {}
    for x in r["rejected"]:
        k = x["reason"].split(" (")[0].split(" '")[0]
        reasons[k] = reasons.get(k, 0) + 1
    print(json.dumps({"shortlist": len(r["shortlist"]), "rejected": len(r["rejected"]),
                      "pending_description": len(r.get("pending_description", [])), "reasons": reasons,
                      "shortlisted": [
                          f"{j['track']}: {j['title']} — {j.get('company', '')}"
                          + (f" · {FIXED_TERM_NOTES['en']}" if j.get("fixed_term_eligibility") else "")
                          for j in r["shortlist"]
                      ]},
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
