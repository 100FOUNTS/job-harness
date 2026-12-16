"""Profile gaps across many ads: what the market asks for that your master CV lacks, by kind (licence, certificate,
check, membership, tool, knowledge), ranked by how often it is REQUIRED. coverage.py's per-ad check, added up.

  job gaps <slug> [--days 30] [--track <id>] [--category <cat>] [--json]

Ads counted (seen in the last --days): shortlisted or tracked ads (not skipped by the person) and the near misses of the
panel's "Maybe worth a look" (dropped only because the title matched no track, but their text fits). Ads dropped for a
hard requirement (citizenship, clearance, seniority, years, location) are left out: they say nothing about skills.
Each ad is checked against the master CV of its own track (the PDF an ATS reads; the track's CV json if no PDF is built).

  have it   the person has it (intake.json) but the CV does not say it: a quick win, add it where it truthfully fits
  gap       in neither: a learning candidate (course, certificate, project). Never a keyword to stuff into the CV
  covered   already in the CV
  employer arranged   things the employer runs when it hires (pre-employment medical, drug and alcohol screen, reference,
            right to work and qualification checks): not a gap, listed on one line. Catalogue items with "employer_arranged": true

The terms are coverage.py's vocabulary: track keywords, the catalogue (reference/catalogue.json, with how
to get each item) and common technologies. Matching is whole word/phrase; a catalogue item counts once per ad however many
of its aliases appear. Words the catalogue lists as `generic` (reporting, contractor...) are dropped: they are noise, not gaps.

Each mention in an ad is "required" (its sentence, or the heading above it, says essential / must / required / mandatory /
minimum / need / necessary / you will have / to be successful), "desirable" (desirable / preferred / advantage / bonus /
nice to have / highly regarded) or "mentioned". A term's ad counts as the strongest of its mentions. Score per term =
sum over its ads of required 1.0, mentioned 0.6, desirable 0.4; rows are ranked by score, then ads.

`unclassified` lists credential-looking phrases that appear in 3+ ads and are in neither the catalogue nor the vocabulary
("hr licence", "certificate iv in ...", "xyz ticket"): raw material for /job-improve to classify. Terms in fewer than 2
ads are ignored. No LLM, no network.
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import catalogue
from common import cand_dir, read_json
from coverage import Term, _norm, profile_text, status_of, vocab_terms

MIN_ADS = 2
MIN_DISCOVERY_ADS = 3                                                                      # an unknown phrase must show in this many ads
MAX_UNCLASSIFIED = 25
HARD = ("requirement excluded", "seniority/title excluded", "requires ", "location ")   # triage.judge reasons: not about skills
TOP_EXAMPLES = 5                                                                          # terms per list that get example titles
WEIGHT = {"required": 1.0, "mentioned": 0.6, "desirable": 0.4}
TITLES = {"licence": "Licences", "certificate": "Certificates", "check": "Checks and clearances",
          "membership": "Memberships", "tool": "Tools and software", "knowledge": "Knowledge"}
EMPLOYER_LINE = "Arranged by the employer when hiring (nothing to do now): "
CATALOGUE_KEYS = ("issuer", "how", "duration", "cost_aud", "url")


# --- ads --------------------------------------------------------------------------------------------------------------

def cv_path(slug: str, track: dict[str, Any]) -> Path | None:
    """The track's master CV: its PDF, else docs/master/<First_Last>_Resume.pdf, else the track's CV json."""
    base = cand_dir(slug)
    name = read_json(base / "intake.json", {}).get("name", "").replace(" ", "_")
    for rel in (track.get("cv_pdf"), f"docs/master/{name}_Resume.pdf" if name else None, track.get("cv")):
        if rel and (base / rel).is_file():
            return base / rel
    return None


def cv_texts(slug: str, targets: dict[str, Any]) -> dict[str, str]:
    from facts import extract_text
    out: dict[str, str] = {}
    for t in targets.get("tracks", []):
        p = cv_path(slug, t)
        if p:
            try:
                out[t["id"]] = _norm(extract_text(p))
            except Exception:                       # an unreadable CV must not hide the others
                pass
    return out


def _bullets(raw: Any) -> list[str]:
    """jobs.bullets is a JSON list as text; tolerate plain text."""
    if not raw:
        return []
    try:
        v = json.loads(raw) if isinstance(raw, str) else raw
        if isinstance(v, list):
            return [str(x) for x in v if x]
    except ValueError:
        pass
    return [str(raw)]


def _parts(r: Any) -> list[str]:
    """The ad as separate texts, in reading order: title, teaser, one line per bullet, description."""
    return [p for p in (r["title"], r["teaser"], "\n".join("• " + b for b in _bullets(r["bullets"])), r["description"]) if p]


def relevant_ads(slug: str, days: int = 30, track: str | None = None) -> list[dict[str, Any]]:
    """[{key, title, track, text, parts, day, kind}]: shortlisted/tracked ads plus near misses, minus hard-requirement drops."""
    from tracker import load
    db = cand_dir(slug) / "jobs.db"
    if not db.exists():
        return []
    targets = read_json(cand_dir(slug) / "targets.json", {})
    default = next((t["id"] for t in targets.get("tracks", []) if t.get("primary")), (targets.get("tracks") or [{}])[0].get("id"))
    apps = {a["key"]: a for a in load(slug)}
    since = (date.today() - timedelta(days=days)).isoformat()
    con = sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    rows = con.execute("SELECT key, title, track, verdict, reason, last_seen, teaser, bullets, description FROM jobs "
                       "WHERE last_seen >= ? ORDER BY last_seen DESC", (since,)).fetchall()
    con.close()
    out: dict[str, dict[str, Any]] = {}
    for r in rows:
        app = apps.get(r["key"])
        if not ((app and app["status"] != "skipped") or r["verdict"] == "shortlisted"):
            continue
        if r["verdict"] == "rejected" and (r["reason"] or "").startswith(HARD):
            continue
        parts = _parts(r)
        out[r["key"]] = {"key": r["key"], "title": r["title"] or "", "day": r["last_seen"], "kind": "relevant",
                         "track": (app or {}).get("track") or r["track"] or default, "parts": parts, "text": "\n".join(parts)}
    near = _near_misses(slug, days)
    if near:
        by_key = {r["key"]: _parts(r) for r in rows}
        for m in near:
            if m["key"] not in out and m["key"] in by_key:
                out[m["key"]] = {"key": m["key"], "title": m["title"], "day": m["day"], "kind": "near miss",
                                 "track": m["track"] or default, "parts": by_key[m["key"]], "text": "\n".join(by_key[m["key"]])}
    return [a for a in out.values() if track in (None, a["track"])]


def _near_misses(slug: str, days: int) -> list[dict[str, Any]]:
    try:
        import panel
        return panel.maybes(slug, days=days, n=10 ** 6)
    except Exception:                               # the near-miss list is a bonus: never break the command over it
        return []


# --- required / desirable ---------------------------------------------------------------------------------------------

_NOT = r"(?<!\bnot )(?<!\bno )"
REQ = re.compile(_NOT + r"\b(?:essential|must|required|mandatory|minimum|necessary|needed?|needs to|you will have|you'll have|"
                 r"to be successful)\b")
REQ_HEAD = re.compile(REQ.pattern + r"|\b(?:key |essential |minimum )?requirements?\b")        # a heading may say just "Requirements"
DES = re.compile(r"\b(?:desirable|preferred|preferably|advantage(?:ous)?|nice to have|highly regarded|well regarded|"
                 r"a plus|beneficial)\b|(?<!annual )(?<!performance )(?<!signing )(?<!sign on )\bbonus\b(?! (?:scheme|payment|structure))")
NEAR = 100                                                  # a marker only reaches a term this many characters away
LABEL_SENTENCES = 3                                         # a "Label:" inside a line colours this many sentences after it
BULLET = re.compile(r"^\s*[•·▪●■*>–—-]+\s*")
_ABBR = re.compile(r"\b(e\.g|i\.e|cert|approx|etc|vs|inc|pty|ltd|no|dip|st)\.", re.I)


def _class_of(text: str, head: bool = False) -> str | None:
    """'required' / 'desirable' for a heading or label; None when neither or both (e.g. 'Essential / desirable')."""
    r, d = bool((REQ_HEAD if head else REQ).search(text)), bool(DES.search(text))
    return None if r == d else "required" if r else "desirable"


def _sentences(line: str) -> list[str]:
    line = _ABBR.sub(lambda m: m.group(1), line)
    parts = re.split(r"(?<=[.!?;])\s+|\s+[•·▪●■]\s*", line)
    return [p.strip() for p in parts if p and p.strip()]


def _is_heading(line: str) -> bool:
    """A line that only names a section: ends with a colon, or is short, has no sentence and says essential/desirable."""
    if line.endswith(":"):
        return len(line) <= 100
    return len(line) <= 50 and ":" not in line and not re.search(r"[.!?]\s+\S", line) and bool(REQ_HEAD.search(line.lower()) or DES.search(line.lower()))


def ad_segments(parts: list[str]) -> list[tuple[str, str | None]]:
    """[(normalised text, state)]: the ad cut into sentences/lines, each with the 'required'/'desirable' state its section
    heading or "Label:" gives it (None if none). Works on text with newlines (list lines, headings) and on a single
    run of text (sentences, inline "Essential: ... Desirable: ...")."""
    segs: list[tuple[str, str | None]] = []
    for part in parts:
        heading: str | None = None
        for line in part.split("\n"):
            bullet = bool(BULLET.match(line))
            line = BULLET.sub("", line).strip()
            if not line:
                continue
            if not bullet and _is_heading(line):
                heading = _class_of(line.lower().rstrip(":"), head=True)
                segs.append((_norm(line), heading))
                continue
            state, left = heading, 0
            for sent in _sentences(line):
                m = re.match(r"([^:]{2,60}):\s+\S", sent)
                if m:                                       # "Essential skills: SQL, Excel"
                    state, left = _class_of(m.group(1).lower(), head=True), LABEL_SENTENCES
                elif left:
                    left -= 1
                else:
                    state = heading
                segs.append((_norm(sent), state))
    return segs


def mention_class(seg: str, state: str | None, span: tuple[int, int]) -> str:
    """required / desirable / mentioned for one mention: the nearest marker in its sentence (within NEAR characters),
    else what its heading or label says."""
    best: tuple[int, str] | None = None
    for rx, kind in ((REQ, "required"), (DES, "desirable")):
        for m in rx.finditer(seg):
            dist = max(m.start() - span[1], span[0] - m.end(), 0)
            if dist <= NEAR and (best is None or dist < best[0]):
                best = (dist, kind)
    return best[1] if best else state or "mentioned"


def ad_level(term: Term, segs: list[tuple[str, str | None]]) -> str | None:
    """The strongest class (required > mentioned > desirable) over every mention of the term in the ad; None if unseen."""
    seen = {mention_class(seg, state, sp) for seg, state in segs for sp in term.spans(seg)}
    return max(seen, key=WEIGHT.get) if seen else None            # type: ignore[arg-type]


# --- discovery of credentials the vocabulary does not know ------------------------------------------------------------

TRIGGER = r"licen[cs]es?|tickets?|certificates?|certifications?|accreditations?|cards?|clearances?|registrations?|checks?"
STOP = set("a an the any all of with and or for to in on at by as is are be have has hold holds holding must should will your our "
           "their current currently valid relevant appropriate full open own one two this that these those other another "
           "required essential desirable preferred minimum active up date new existing recognised recognized proof "
           "evidence able possess possessing obtain obtaining maintain maintaining ensure ensuring including include "
           "such used under".split())
NOISE_FIRST = {"check": set("quality sense health double spot system data sanity status compliance safety daily pre regular routine "
                            "site final cross random equipment plausibility error integrity code document fact gate file input "
                            "name balance pressure vehicle bank pre-start prestart visual skin free there also about several additional due "
                            "following these those".split()),
               "card": set("credit business score report gift sim debit loyalty graphics sd memory greeting id".split()),
               "certificate": set("about".split()),
               "registration": set("user event domain vehicle company business course online".split()),
               "ticket": set("support jira service help issue incident bug change".split())}
LABELLED = re.compile(r"\b(?:accredited|qualified|certified|licen[cs]ed)\s+(?:as\s+(?:an?\s+)?)?([a-z0-9&+']+(?: [a-z0-9&+']+){0,2})")
COURSE = re.compile(r"\b(cert(?:ificate)?\s*(?:iii|iv|ii|i|[1-4])|advanced diploma|graduate (?:certificate|diploma)|diploma)\s+"
                    r"(?:in|of)\s+([a-z&']+(?: [a-z&']+){0,3})")
CUT = STOP | {"across", "from", "from", "equivalent", "related", "similar", "etc", "plus", "ideally", "also", "who", "that", "which", "when", "than"}
NOISE_TAIL = set("employer employers place workplace company organisation organization bachelor institution specialist specialists "
                 "consultant consultants".split())                 # "certified employer", "accredited carer friendly employer": not a credential
NOISE_HEAD = {"candidate", "candidates", "applicant", "applicants", "people", "person", "individual", "individuals", "professional",
              "professionals", "staff", "team", "members", "trainer", "trainers", "training", "provider", "providers"}


def _singular(w: str) -> str:
    return "licence" if re.fullmatch(r"licen[cs]es?", w) else w[:-1] if w.endswith("s") and not w.endswith("ss") else w


def _trim(words: list[str], stops: set[str]) -> list[str]:
    while words and words[0] in stops:
        words = words[1:]
    return words


def candidate_phrases(seg: str) -> set[str]:
    """Credential-looking phrases in one normalised sentence: '<words> licence|ticket|card|check|...', 'qualified/accredited
    <words>' and 'Certificate IV in <words>' / 'Diploma of <words>'."""
    out: set[str] = set()
    for clause in re.split(r"[,;:()|\n]| - | – ", seg.replace("\u2019", "'").replace("'s ", " ").replace("s' ", "s ")):
        clause = re.sub(r"[^a-z0-9&+' ]", " ", clause)
        clause = re.sub(r"\s+", " ", clause).strip()
        for m in re.finditer(rf"((?:[a-z0-9&+']+ ){{1,3}})({TRIGGER})\b", clause + " "):
            trig = _singular(m.group(2))
            before = m.group(1).split()
            words = _trim(before, STOP)
            if words and before[-1] not in STOP and words[0] not in NOISE_FIRST.get(trig, set()) and words[0] not in NOISE_HEAD:
                out.add(" ".join(words + [trig]))
        for m in LABELLED.finditer(clause):
            words = m.group(1).split()
            cut = next((i for i, w in enumerate(words) if w in CUT), len(words))
            words = words[:cut]
            if words and words[0] not in NOISE_HEAD and len(words[0]) > 2 and not NOISE_TAIL.intersection(words):
                out.add(m.group(0).split()[0] + " " + " ".join(words))
        for m in COURSE.finditer(clause):
            words = m.group(2).split()
            cut = next((i for i, w in enumerate(words) if w in CUT and not (w == "and" and 0 < i < len(words) - 1)), len(words))
            if words[:cut]:
                level = re.sub(r"^cert\b", "certificate", m.group(1))
                out.add(f"{level} in " + " ".join(words[:cut]))
    return {re.sub(r"\bdrivers\b", "driver", p) for p in out if 2 <= len(p.split()) <= 7}


def discover(ads: list[tuple[str, list[tuple[str, str | None]]]], known: list[Term], min_ads: int = MIN_DISCOVERY_ADS,
             top: int = MAX_UNCLASSIFIED) -> list[dict[str, Any]]:
    """[{phrase, ads, examples}]: credential-looking phrases in `min_ads`+ ads that no catalogue item or vocabulary term covers.
    `ads` = [(title, segments)]."""
    items = catalogue.items()
    seen: dict[str, list[str]] = {}
    for title, segs in ads:
        found: set[str] = set()
        for seg, _ in segs:
            found |= candidate_phrases(seg)
        for p in found:
            seen.setdefault(p, []).append(title)
    out = []
    for phrase, titles in seen.items():
        if len(titles) < min_ads or catalogue.is_generic(phrase):
            continue
        n = _norm(phrase)
        if any(any(re.search(rf"(?<!\w){re.escape(a)}(?!\w)", n) or re.search(rf"(?<!\w){re.escape(n)}(?!\w)", a)
                   for a in i["aliases"]) for i in items):
            continue                                               # the catalogue already knows it
        if any(not t.generic and t.has(n) and (len(t.term) > 3 or " " in t.term) for t in known):
            continue                                               # a track keyword or technology already covers it
        out.append({"phrase": phrase, "ads": len(titles), "examples": list(dict.fromkeys(titles))[:2]})
    out.sort(key=lambda x: (-x["ads"], x["phrase"]))
    return out[:top]


# --- the aggregate ----------------------------------------------------------------------------------------------------

def _row(t: Term, level_counts: dict[str, int], not_in_cv: int, status: str, examples: list[str], checked: int) -> dict[str, Any]:
    ads = sum(level_counts.values())
    row: dict[str, Any] = {"term": t.term, "id": t.id, "category": t.category, "priority": t.prio, "ads": ads,
                           "required": level_counts["required"], "desirable": level_counts["desirable"],
                           "mentioned": level_counts["mentioned"],
                           "score": round(sum(WEIGHT[k] * n for k, n in level_counts.items()), 1),
                           "not_in_cv": not_in_cv, "status": status, "examples": examples, "pct": round(100 * ads / checked)}
    if t.item:
        row.update({k: t.item[k] for k in CATALOGUE_KEYS if t.item.get(k) is not None})
        if catalogue.is_employer_arranged(t.item):
            row["employer_arranged"] = True
    return row


def gaps(slug: str, days: int = 30, track: str | None = None, category: str | None = None) -> dict[str, Any]:
    targets = read_json(cand_dir(slug) / "targets.json", {})
    cvs = cv_texts(slug, targets)
    ads = relevant_ads(slug, days, track)
    profile = profile_text(slug)
    vocab: dict[str | None, list[Term]] = {}
    acc: dict[str, dict[str, Any]] = {}
    checked, seen_ads = 0, []
    for ad in ads:
        cv = cvs.get(ad["track"]) if ad["track"] in cvs else next(iter(cvs.values()), None)
        if cv is None:
            continue
        checked += 1
        if ad["track"] not in vocab:
            vocab[ad["track"]] = vocab_terms(slug, ad["track"])
        whole = _norm(ad["text"])
        segs = ad_segments(ad["parts"])
        seen_ads.append((ad["title"], segs))
        for term in vocab[ad["track"]]:
            if term.generic or not term.has(whole):
                continue
            level = ad_level(term, segs) or "mentioned"            # a match split across two segments still counts
            a = acc.setdefault(term.term, {"t": term, "levels": {"required": 0, "mentioned": 0, "desirable": 0},
                                           "not_in_cv": 0, "status": "covered", "examples": []})
            a["levels"][level] += 1
            st = status_of(term, cv, profile)
            if st != "covered":
                a["not_in_cv"] += 1
                a["status"] = st
            if len(a["examples"]) < 2 and ad["title"] not in a["examples"]:
                a["examples"].append(ad["title"])
    rows = [_row(a["t"], a["levels"], a["not_in_cv"], a["status"], a["examples"], checked) for a in acc.values()]
    rows = sorted((r for r in rows if r["ads"] >= MIN_ADS and category in (None, r["category"])),
                  key=lambda r: (-r["score"], -r["ads"], r["term"]))
    arranged = [t for t in rows if t.get("employer_arranged")]            # the employer runs these: not a gap, not a quick win
    rows = [t for t in rows if not t.get("employer_arranged")]
    by = lambda s: [t for t in rows if t["status"] == s]
    cats = catalogue.categories()
    cats = cats + [c for c in dict.fromkeys(r["category"] for r in rows) if c not in cats]
    by_category = {c: {"have_it": [t for t in by("have it") if t["category"] == c],
                       "gaps": [t for t in by("gap") if t["category"] == c]} for c in cats if category in (None, c)}
    known = [t for ts in vocab.values() for t in ts]
    unclassified = discover(seen_ads, known) if category is None and checked else []
    return {"days": days, "track": track, "category": category, "ads": checked,
            "near_misses": sum(a["kind"] == "near miss" for a in ads),
            "have_it": by("have it"), "gaps": by("gap"), "covered": by("covered"),
            "by_category": by_category, "employer_arranged": arranged, "unclassified": unclassified}


# --- output -----------------------------------------------------------------------------------------------------------

def _how(t: dict[str, Any]) -> str:
    """Short 'how to get it' for a catalogue item: how, duration, cost."""
    if not t.get("how"):
        return ""
    how = t["how"] if len(t["how"]) <= 80 else t["how"][:79].rstrip() + "…"
    extra = [x for x in (t.get("duration"), f"${t['cost_aud']}" if t.get("cost_aud") else None) if x]
    return how + (f" ({', '.join(extra)})" if extra else "")


def _cell(text: str) -> str:
    return text.replace("|", "/").replace("\n", " ")


def _section(title: str, hint: str, rows: list[dict[str, Any]], total: int) -> list[str]:
    if not rows:
        return []
    lines = ["", f"### {title}", hint, "", "| Term | Ads | Required | % | How to get it | Example titles |", "|---|---|---|---|---|---|"]
    for i, t in enumerate(rows):
        ex = "; ".join(t["examples"]) if i < TOP_EXAMPLES else ""
        lines.append(f"| {_cell(t['term'])} | {t['ads']} of {total} | {t['required']} | {t['pct']}% | {_cell(_how(t))} | {_cell(ex)} |")
    return lines


def table(r: dict[str, Any]) -> str:
    if not r["ads"]:
        return f"No relevant ads with a readable CV in the last {r['days']} days (needs jobs.db and a master CV per track)."
    head = f"Profile gaps over {r['ads']} relevant ads, last {r['days']} days" + \
           (f", track {r['track']}" if r["track"] else "") + (f", {r['category']} only" if r.get("category") else "") + \
           (f" ({r['near_misses']} near misses)" if r["near_misses"] else "")
    lines = [head, "Ranked by how often the ads REQUIRE it (essential / must / mandatory), then by how many ads mention it."]
    for cat, sec in r["by_category"].items():
        arranged = r.get("employer_arranged") if cat == "check" else None
        if not (sec["have_it"] or sec["gaps"] or arranged):
            continue
        lines += ["", f"## {TITLES.get(cat, cat.capitalize())}"]
        lines += _section("Have it, not in the CV (quick win)", "Add each only where it truthfully fits: the ads ask for it and you have it.",
                          sec["have_it"], r["ads"])
        lines += _section("Gap (learning candidates)", "Not in your CV or your intake. A course, certificate, licence or project is the way in; "
                          "do not add the word to the CV until it is true.", sec["gaps"], r["ads"])
        if arranged:
            lines += ["", EMPLOYER_LINE + ", ".join(f"{t['term']} ({t['ads']} ads)" for t in arranged)]
    if r["covered"]:
        lines += ["", "Already in your CV: " + ", ".join(f"{t['term']} ({t['ads']})" for t in r["covered"][:12])]
    if not (r["have_it"] or r["gaps"]):
        lines += ["", f"No term missing from the CV appears in {MIN_ADS}+ ads."]
    if r.get("unclassified"):
        lines += ["", "## Unclassified phrases (for /job-improve to review)",
                  f"Credential-looking phrases in {MIN_DISCOVERY_ADS}+ ads that the catalogue does not know yet. Check what each one is before acting on it.",
                  "", "| Phrase | Ads | Example titles |", "|---|---|---|"]
        lines += [f"| {_cell(u['phrase'])} | {u['ads']} of {r['ads']} | {_cell('; '.join(u['examples']))} |" for u in r["unclassified"]]
    return "\n".join(lines)


def report_lines(slug: str, day: str, min_ads: int = 10, top: int = 3) -> list[str]:
    """A few lines for the daily report: Mondays only, and only with at least `min_ads` relevant ads in the last 30 days.
    One line per category that has gaps (top 3 by score, with how many ads require each)."""
    try:
        if date.fromisoformat(day).weekday() != 0:
            return []
        r = gaps(slug)
    except Exception:
        return []
    if r["ads"] < min_ads or not (r["have_it"] or r["gaps"]):
        return []
    lines = [f"## 🎯 Profile gaps (weekly, {r['ads']} relevant ads, last {r['days']} days)", ""]
    if r["have_it"]:
        lines.append("- **Have it, not in your CV (add where true):** " + ", ".join(f"{t['term']} ({t['ads']} ads)" for t in r["have_it"][:top]))
    for cat, sec in r["by_category"].items():
        if sec["gaps"]:
            lines.append(f"- **{TITLES.get(cat, cat.capitalize())} to get:** " +
                         ", ".join(f"{t['term']} ({t['ads']} ads, {t['required']} required)" for t in sec["gaps"][:top]))
    return lines + [f"- Full list: `job gaps {slug}`", ""]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("slug"); ap.add_argument("--days", type=int, default=30); ap.add_argument("--track")
    ap.add_argument("--category", choices=catalogue.categories(), help="only this kind: " + ", ".join(catalogue.categories()))
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    r = gaps(a.slug, a.days, a.track, a.category)
    print(json.dumps(r, ensure_ascii=False, indent=2) if a.json else table(r))


if __name__ == "__main__":
    main()
