"""Summarise sponsorship evidence in ads you have seen, grouped by employer.

Labels describe only those ads and cannot establish employer policy.
Never use this history in CVs or cover letters.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

from common import cand_dir
from sponsors import normalize
from sponsorship import classify_job

NOTICE = "Based only on ads you have seen with descriptions. Labels do not establish employer policy."


def _label(counts: dict, total: int, minimum: int) -> str:
    if total < minimum:
        return "too_few_ads"
    if counts["yes"] > counts["no"]:
        return "offers_sponsorship"
    if counts["no"] and not counts["yes"] and not counts["ambiguous"]:
        return "excludes"
    if counts["not_stated"] == total:
        return "silent"
    return "mixed"


def history(db_path_or_connection, company: str | None = None, min_ads: int = 3) -> list[dict]:
    """Count distinct ads seen, including small samples only for an explicit company."""
    if min_ads < 3:
        print(f"Note: --min-ads raised from {min_ads} to 3.", file=sys.stderr)
        min_ads = 3
    if not isinstance(db_path_or_connection, sqlite3.Connection):
        uri = Path(db_path_or_connection).resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            return history(db, company, min_ads)

    wanted = normalize(company) if company is not None else None
    groups = {}
    cursor = db_path_or_connection.cursor()
    cursor.row_factory = sqlite3.Row
    cursor.execute("""SELECT key, company, url, title, teaser, description, first_seen, last_seen
                      FROM jobs WHERE description IS NOT NULL ORDER BY last_seen DESC, key""")
    for row in cursor:
        name = normalize(row["company"] or "")
        if not name or (wanted is not None and name != wanted) or not row["description"].strip():
            continue
        if name not in groups:
            groups[name] = {
                "company": name, "ads_seen": 0, "basis": NOTICE,
                "counts": dict.fromkeys(("yes", "no", "ambiguous", "not_stated"), 0),
                "first_seen": None, "last_seen": None, "examples": [],
            }
        group = groups[name]
        result = classify_job(dict(row))
        group["ads_seen"] += 1
        group["counts"][result["verdict"]] += 1
        for field, pick in (("first_seen", min), ("last_seen", max)):
            if date := row[field]:
                group[field] = pick(group[field] or date, date)
        if result["quotes"] and len(group["examples"]) < 3:
            group["examples"].append({"key": row["key"], "url": row["url"], "quote": result["quotes"][0]})

    output = []
    for group in groups.values():
        group["label"] = _label(group["counts"], group["ads_seen"], min_ads)
        if wanted is not None or group["label"] != "too_few_ads":
            output.append(group)
    return sorted(output, key=lambda item: (-item["ads_seen"], item["company"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("slug")
    parser.add_argument("--company")
    parser.add_argument("--min-ads", type=int, default=3)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        rows = history(cand_dir(args.slug) / "jobs.db", args.company, args.min_ads)
    except (sqlite3.Error, ValueError) as exc:
        parser.error(str(exc))
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return
    print(NOTICE)
    for row in rows:
        counts = ", ".join(f"{key}={value}" for key, value in row["counts"].items())
        print(f"{row['company']} — {row['ads_seen']} ads seen ({row['first_seen']} to {row['last_seen']})"
              f" — {row['label']} ({counts})")
        for example in row["examples"]:
            print(f"  {example['key']} {example['url'] or ''} “{example['quote']}”")


if __name__ == "__main__":
    main()
