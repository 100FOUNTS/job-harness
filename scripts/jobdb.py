"""Job memory: every ad ever listed for a candidate, one row per ad, in candidates/<slug>/jobs.db (SQLite).

Written by discover (sightings), triage (verdict, reason, full description) and prepare (fit, outcome), so:
- an ad already judged under the same targets.json is not judged again (nor its description fetched again);
- a repost under another title is recognised by its description;
- the market can be read across days (employers, requirements that exclude the person, salaries).

  job db <slug> import            backfill from data/<date>/jobs*.json, shortlist*.json and tracker.json
  job db <slug> stats             what the searches found, why ads were dropped, who hires
  job db <slug> show <key>        one ad with its sightings
  job db <slug> sql "<SELECT>"    read-only query (tables: jobs, sightings)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from typing import Any, Iterable

from common import cand_dir, read_json, today

FIELDS = ("platform", "title", "company", "location", "url", "listed", "salary", "work_type", "classification",
          "search", "teaser", "easy_apply")
EMAIL_FIELDS = ("email_board", "alert_name", "saved_search_id", "posted", "closes", "unresolved_url")
PENDING_ALERT = "Read the ad in your browser"
SCHEMA = f"""
CREATE TABLE IF NOT EXISTS jobs (
  key TEXT PRIMARY KEY, {", ".join(f + " TEXT" for f in FIELDS)}, tracks TEXT, bullets TEXT, description TEXT,
  {", ".join(f + " TEXT" for f in EMAIL_FIELDS)},
  first_seen TEXT, last_seen TEXT, times_seen INTEGER DEFAULT 0,
  verdict TEXT, reason TEXT, track TEXT, judged_with TEXT, fit INTEGER, outcome TEXT,
  apply_route TEXT, apply_ats TEXT, apply_gate TEXT, apply_host TEXT);
CREATE TABLE IF NOT EXISTS sightings (key TEXT, day TEXT, PRIMARY KEY (key, day));
"""
# Ads handed over by an official connector (job import): where they came from is not a column of its own, but
# `search` keeps the method and the key prefix keeps the portal.
CONNECTOR_METHOD = "official-connector"
CONNECTOR_SOURCES = {"indeed": "Indeed", "jora": "Jora", "workable": "Jobs by Workable"}
# Verdicts worth judging again even under the same targets: they depended on the day, not on the ad
TRANSIENT = ("over shortlist cap", "pending description cap", "description unavailable",
             "title does not match any target track (not read")
REPOST_SIMILARITY = 0.7          # RPS reposted with a longer company blurb: 0.77; same employer, other role: ≤ 0.65
TRIAGE_RULES_VERSION = 3         # Give recent rejections one re-judgement when the filter changes.


class Connection(sqlite3.Connection):
    """`with connect(...)` commits (or rolls back) and also closes: Windows cannot delete a database that is still open."""
    def __exit__(self, *exc: Any) -> Any:
        try:
            return super().__exit__(*exc)
        finally:
            self.close()


def connect(slug: str, readonly: bool = False) -> sqlite3.Connection:
    p = cand_dir(slug) / "jobs.db"
    con = (sqlite3.connect(p.resolve().as_uri() + "?mode=ro", uri=True, factory=Connection) if readonly
           else sqlite3.connect(p, factory=Connection))
    con.row_factory = sqlite3.Row
    if not readonly:
        con.executescript(SCHEMA)
        have = {r[1] for r in con.execute("PRAGMA table_info(jobs)")}
        for col in ("apply_route", "apply_ats", "apply_gate", "apply_host", *EMAIL_FIELDS):
            if col not in have:
                con.execute(f"ALTER TABLE jobs ADD COLUMN {col} TEXT")
    return con


def shortlisted(slug: str, key: str | None = None) -> list[dict]:
    if not (cand_dir(slug) / "jobs.db").is_file():
        return []
    sql = "SELECT key, company, title, description, teaser, url FROM jobs WHERE verdict='shortlisted'"
    with connect(slug, readonly=True) as db:
        if key is not None:
            return [dict(row) for row in db.execute(sql + " AND key=?", (key,))]
        return [dict(row) for row in db.execute(sql + " ORDER BY company COLLATE NOCASE, key")]


def provenance(row: Any) -> dict[str, str]:
    """Source and method of an imported ad rebuilt from the database."""
    if "email_board" in row.keys() and (board := row["email_board"]):
        from alerts import BOARDS
        from methods import EMAIL_METHOD

        return {f: row[f] for f in EMAIL_FIELDS if row[f]} | {
            "source_method": EMAIL_METHOD, "source": f"email alert ({BOARDS[board][0]})"}
    if (row["search"] or "") != CONNECTOR_METHOD:
        return {}
    source = CONNECTOR_SOURCES.get(row["key"].split(":", 1)[0])
    return {"source_method": CONNECTOR_METHOD, **({"source": source} if source else {})}


def application_fields(row: Any) -> dict[str, Any]:
    return {"apply_route": row["apply_route"] or "", "apply_ats": row["apply_ats"] or "",
            "easy_apply": row["apply_route"] == "quick" or str(row["easy_apply"]).lower() in ("true", "1")}


def restore_routes(slug: str, jobs: list[dict[str, Any]]) -> None:
    """Restore stored routes and keep portal apply flags true."""
    with connect(slug) as con:
        for j in jobs:
            row = con.execute("SELECT apply_route, apply_ats, easy_apply FROM jobs WHERE key=?", (j["key"],)).fetchone()
            fields = application_fields(row) if row else {}
            easy = str(j.get("easy_apply", "")).lower() in ("true", "1")
            quick = j.get("apply_route") == "quick"
            j.update(fields)
            j["easy_apply"] = easy or quick or fields.get("easy_apply", False)


def targets_hash(targets: dict[str, Any]) -> str:
    return hashlib.sha1(json.dumps([TRIAGE_RULES_VERSION, targets], sort_keys=True).encode()).hexdigest()[:12]


KEEP_TRUE = {"easy_apply": "easy_apply=CASE WHEN jobs.easy_apply='True' THEN 'True' ELSE excluded.easy_apply END"}  # a later card without the flag never clears it


def record_seen(slug: str, jobs: Iterable[dict[str, Any]], day: str) -> None:
    """One sighting per ad per day; listing fields refreshed, judgement and description kept."""
    with connect(slug) as con:
        for j in jobs:
            vals = {f: str(j.get(f, "") if j.get(f) is not None else "") for f in FIELDS}
            vals.update({f: j[f] for f in ("apply_route", "apply_ats") if f in j})
            vals.update({f: j[f] for f in EMAIL_FIELDS if j.get(f)})
            if j.get("apply_route") == "quick":
                vals["easy_apply"] = "True"
            vals |= {"tracks": json.dumps(j.get("tracks", [])), "bullets": json.dumps(j.get("bullets", []))}
            cols = ", ".join(vals)
            updates = dict(KEEP_TRUE)
            if j.get("apply_route_default"):
                updates.update({f: f"{f}=CASE WHEN jobs.apply_route IN ('quick', 'external') THEN jobs.{f} ELSE excluded.{f} END"
                                for f in ("apply_route", "apply_ats")})
            elif j["key"].startswith("indeed:") and j.get("apply_route") == "external":
                updates["easy_apply"] = "easy_apply='False'"
            if j.get("email_board"):
                # A short alert may complement a listing without erasing useful fields already seen.
                updates.update({c: f"{c}=COALESCE(NULLIF(excluded.{c}, ''), jobs.{c})" for c in FIELDS if c not in KEEP_TRUE})
            else:
                updates.update({c: f"{c}=CASE WHEN jobs.email_board IS NULL THEN excluded.{c} "
                                f"ELSE COALESCE(NULLIF(excluded.{c}, ''), jobs.{c}) END"
                                for c in ("teaser", "location", "company", "salary")})
            con.execute(f"INSERT INTO jobs (key, {cols}, first_seen, last_seen) VALUES (?, {', '.join('?' * len(vals))}, ?, ?) "
                        f"ON CONFLICT(key) DO UPDATE SET {', '.join(updates.get(c, f'{c}=excluded.{c}') for c in vals)}, "
                        "first_seen=MIN(first_seen, excluded.first_seen), last_seen=MAX(last_seen, excluded.last_seen)",
                        (j["key"], *vals.values(), day, day))
            con.execute("INSERT OR IGNORE INTO sightings VALUES (?, ?)", (j["key"], day))
            con.execute("UPDATE jobs SET times_seen=(SELECT COUNT(*) FROM sightings WHERE key=?) WHERE key=?", (j["key"], j["key"]))


def settled(slug: str, targets: dict[str, Any]) -> set[str]:
    """Ads rejected under these exact targets for a reason that will not change tomorrow."""
    with connect(slug) as con:
        rows = con.execute("SELECT key, reason FROM jobs WHERE verdict='rejected' AND judged_with=?", (targets_hash(targets),))
        return {r["key"] for r in rows if not r["reason"].startswith(TRANSIENT)}


def rejudge_candidates(slug: str, targets: dict[str, Any], days: int, *, day: str | None = None) -> list[dict[str, Any]]:
    """Rebuild recent rejections under older rules, and email repeats previously rejected for the shortlist cap."""
    from datetime import date, timedelta
    from tracker import seen_keys

    day = day or today()
    since = (date.fromisoformat(day) - timedelta(days=days)).isoformat()
    tracked = seen_keys(slug)
    with connect(slug) as con:
        rows = con.execute("SELECT * FROM jobs WHERE verdict='rejected' AND "
                           "((judged_with IS NOT ? AND last_seen >= ?) OR "
                           "(reason='over shortlist cap' AND email_board IS NOT NULL AND last_seen=? AND first_seen<?))",
                           (targets_hash(targets), since, day, day)).fetchall()
    out = []
    for r in rows:
        if (r["reason"] or "").startswith("company excluded") or (r["reason"] == "over shortlist cap" and r["key"] in tracked):
            continue
        out.append(job_from_row(r))
    return out


def requirement_rejects(slug: str) -> list[dict[str, str]]:
    """Ads stored as rejected for a requirement (their text is kept): the evidence behind the twin-ad bar."""
    with connect(slug) as con:
        rows = con.execute("SELECT key, title, company, teaser, description, reason FROM jobs "
                           "WHERE verdict='rejected' AND reason LIKE 'requirement excluded%'").fetchall()
    return [{f: r[f] or "" for f in r.keys()} for r in rows]


def descriptions(slug: str, keys: Iterable[str]) -> dict[str, str]:
    keys = list(keys)
    with connect(slug) as con:
        rows = con.execute(f"SELECT key, description FROM jobs WHERE description != '' AND key IN ({','.join('?' * len(keys))})", keys)
        return {r["key"]: r["description"] for r in rows}


def job_from_row(row: Any) -> dict[str, Any]:
    return {f: row[f] or "" for f in FIELDS} | {
        "key": row["key"], "id": row["key"].split(":", 1)[1], "description": row["description"] or "",
        "tracks": json.loads(row["tracks"] or "[]"), "bullets": json.loads(row["bullets"] or "[]"),
    } | application_fields(row) | provenance(row)


def email_boards(slug: str) -> set[str]:
    if not (cand_dir(slug) / "jobs.db").is_file():
        return set()
    with connect(slug, readonly=True) as con:
        if "email_board" not in {row["name"] for row in con.execute("PRAGMA table_info(jobs)")}:
            return set()
        return {r[0] for r in con.execute("SELECT DISTINCT email_board FROM jobs WHERE email_board IS NOT NULL")}


def pending_alerts(slug: str, *, grouped: bool = False) -> list[dict[str, Any]]:
    if not (cand_dir(slug) / "jobs.db").is_file():
        return []
    from tracker import seen_keys

    tracked = seen_keys(slug)
    with connect(slug, readonly=True) as con:
        rows = con.execute("SELECT * FROM jobs WHERE verdict='pending-description' ORDER BY last_seen DESC, key")
        jobs = [job_from_row(r) for r in rows if r["key"] not in tracked]
    if grouped:
        from triage import pending_alert_entries, pending_alert_groups

        targets = read_json(cand_dir(slug) / "targets.json", {"tracks": []})
        return pending_alert_entries(pending_alert_groups(jobs, targets))
    return jobs


def save_alert_description(slug: str, key: str, raw: str) -> None:
    from addlink import MIN_AD_CHARS, guard_text

    description, _ = guard_text(raw)
    if len(description) < MIN_AD_CHARS:
        raise ValueError("Paste the full job description")
    with connect(slug) as con:
        changed = con.execute("UPDATE jobs SET description=? WHERE key=? AND verdict='pending-description'",
                              (description, key)).rowcount
        if not changed:
            raise ValueError("No pending email-alert job with that key")


def record_triage(slug: str, jobs: list[dict[str, Any]], short: list[dict[str, Any]],
                  rejected: list[dict[str, Any]], targets: dict[str, Any], pending=()) -> None:
    desc = {j["key"]: j.get("description", "") for j in jobs}
    h = targets_hash(targets)
    with connect(slug) as con:
        for j in short:
            con.execute("UPDATE jobs SET verdict='shortlisted', reason='ok', track=?, judged_with=?, "
                        "description=COALESCE(NULLIF(?, ''), description) WHERE key=?", (j["track"], h, desc.get(j["key"], ""), j["key"]))
        for r in rejected:
            con.execute("UPDATE jobs SET verdict='rejected', reason=?, judged_with=?, "
                        "description=COALESCE(NULLIF(?, ''), description) WHERE key=?", (r["reason"], h, desc.get(r["key"], ""), r["key"]))
        for j in pending:
            con.execute("UPDATE jobs SET verdict='pending-description', reason=?, judged_with=? WHERE key=?",
                        (PENDING_ALERT, h, j["key"]))


def record_outcome(slug: str, key: str, fit: int | None, outcome: str) -> None:
    with connect(slug) as con:
        con.execute("UPDATE jobs SET fit=COALESCE(?, fit), outcome=? WHERE key=?", (fit, outcome, key))


def similarity(a: str, b: str) -> float:
    """Share of 3-word shingles in common (Jaccard): a reposted ad keeps its text even when the title changes."""
    def shingles(t: str) -> set[tuple[str, ...]]:
        w = re.findall(r"[a-z0-9]+", t.lower())
        return {tuple(w[i:i + 3]) for i in range(len(w) - 2)}
    sa, sb = shingles(a), shingles(b)
    return len(sa & sb) / len(sa | sb) if sa and sb else 0.0


def backfill(slug: str) -> dict[str, int]:
    """Load the dated folders and the tracker written before jobs.db existed. Verdicts are imported as
    judged_with='import', so each ad is judged once more under today's targets before it counts as settled."""
    base = cand_dir(slug)
    n = {"sightings": 0, "verdicts": 0, "descriptions": 0, "tracked": 0}
    for day_dir in sorted(p for p in (base / "data").glob("*") if p.is_dir()):
        for f in sorted(day_dir.glob("jobs*.json")):
            jobs = read_json(f).get("new_jobs", [])
            record_seen(slug, jobs, day_dir.name)
            n["sightings"] += len(jobs)
        for f in sorted(day_dir.glob("shortlist*.json")):
            sl = read_json(f)
            with connect(slug) as con:
                for j in sl.get("shortlist", []):
                    con.execute("UPDATE jobs SET verdict='shortlisted', reason='ok', track=?, judged_with='import', "
                                "description=COALESCE(NULLIF(?, ''), description) WHERE key=?",
                                (j.get("track"), j.get("description", ""), j["key"]))
                    n["descriptions"] += bool(j.get("description"))
                for r in sl.get("rejected", []):
                    con.execute("UPDATE jobs SET verdict='rejected', reason=?, judged_with='import' WHERE key=?", (r["reason"], r["key"]))
                n["verdicts"] += len(sl.get("shortlist", [])) + len(sl.get("rejected", []))
    from tracker import load
    for a in load(slug):
        with connect(slug) as con:
            if not con.execute("SELECT 1 FROM jobs WHERE key=?", (a["key"],)).fetchone():   # tracked before its folder kept it
                record_seen(slug, [a], a.get("date", ""))
            con.execute("UPDATE jobs SET fit=COALESCE(?, fit), outcome=COALESCE(outcome, ?) WHERE key=?",
                        (a.get("fit"), a["status"], a["key"]))
        n["tracked"] += 1
    return n


def stats(slug: str) -> dict[str, Any]:
    with connect(slug, readonly=True) as con:
        q = lambda sql: [tuple(r) for r in con.execute(sql)]
        reasons: dict[str, int] = {}
        for (reason, c) in q("SELECT reason, COUNT(*) FROM jobs WHERE verdict='rejected' GROUP BY reason"):
            k = reason.split(" (")[0].split(" '")[0]
            reasons[k] = reasons.get(k, 0) + c
        return {
            "ads": q("SELECT COUNT(*), SUM(times_seen>1), MAX(times_seen), MIN(first_seen), MAX(last_seen) FROM jobs")[0],
            "by_platform": dict(q("SELECT platform, COUNT(*) FROM jobs GROUP BY platform")),
            "verdicts": dict(q("SELECT COALESCE(verdict, 'not judged'), COUNT(*) FROM jobs GROUP BY 1")),
            "rejection_reasons": dict(sorted(reasons.items(), key=lambda x: -x[1])),
            "requirements_that_exclude": dict(q("SELECT reason, COUNT(*) c FROM jobs WHERE reason LIKE 'requirement excluded%' "
                                                "GROUP BY reason ORDER BY c DESC LIMIT 10")),
            "employers_shortlisted": dict(q("SELECT company, COUNT(*) c FROM jobs WHERE verdict='shortlisted' "
                                            "GROUP BY company ORDER BY c DESC LIMIT 10")),
            "outcomes": dict(q("SELECT outcome, COUNT(*) FROM jobs WHERE outcome IS NOT NULL GROUP BY outcome")),
            "with_salary": q("SELECT COUNT(*) FROM jobs WHERE salary != ''")[0][0],
            "with_description": q("SELECT COUNT(*) FROM jobs WHERE description != ''")[0][0],
        }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("slug"); ap.add_argument("cmd", choices=["import", "stats", "show", "sql"]); ap.add_argument("arg", nargs="?")
    a = ap.parse_args()
    if a.cmd == "import":
        out: Any = backfill(a.slug)
    elif a.cmd == "stats":
        out = stats(a.slug)
    elif a.cmd == "show":
        with connect(a.slug, readonly=True) as con:
            row = con.execute("SELECT * FROM jobs WHERE key=?", (a.arg,)).fetchone()
            out = dict(row) | application_fields(row) | {"sightings": [r[0] for r in con.execute("SELECT day FROM sightings WHERE key=? ORDER BY day", (a.arg,))]} if row else {}
    else:
        with connect(a.slug, readonly=True) as con:
            out = [dict(r) for r in con.execute(a.arg)]
    print(json.dumps(out, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()
