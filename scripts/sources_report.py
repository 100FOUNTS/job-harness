"""Read-only report of ad coverage and application outcomes by source.

  job sources <slug> [--days N] [--json]

--days filters ads by first_seen. Tracker counts always cover all dates.
"""
from __future__ import annotations

import argparse
import json
from collections import defaultdict
from datetime import date, timedelta
from typing import Any

import tracker
from common import cand_dir
from jobdb import connect
from triage import dedupe_key

COLUMNS = {"ads": "Ads", "shortlisted": "Shortlisted", "fit_70": "Fit >= 70",
           "exclusive": "Exclusive", "applications": "Applied", "interviews_offers": "Interview+"}


def sources_report(slug: str, days: int | None = None) -> dict[str, Any]:
    counts = defaultdict(lambda: dict.fromkeys(COLUMNS, 0))
    groups: dict[str, set[str]] = defaultdict(set)

    if (cand_dir(slug) / "jobs.db").exists():
        sql = "SELECT platform, title, company, verdict, fit FROM jobs"
        params = ()
        if days is not None:
            sql += " WHERE first_seen >= ?"
            params = ((date.today() - timedelta(days=days)).isoformat(),)
        with connect(slug, readonly=True) as con:
            for platform, title, company, verdict, fit in con.execute(sql, params):
                platform = platform or "unknown"
                row = counts[platform]
                row["ads"] += 1
                if verdict == "shortlisted":
                    row["shortlisted"] += 1
                    row["fit_70"] += fit is not None and fit >= 70
                    groups[dedupe_key(title or "", company or "")].add(platform)

    shared = 0
    for platforms in groups.values():
        if len(platforms) == 1:
            counts[next(iter(platforms))]["exclusive"] += 1
        else:
            shared += 1

    for app in tracker.load(slug):
        status = app["status"]
        if status in tracker.SENT or status in tracker.OUTCOMES:
            row = counts[app.get("platform") or app["key"].split(":", 1)[0]]
            row["applications"] += 1
            row["interviews_offers"] += tracker.reached_interview(app)

    total = len(groups) - shared
    rows = []
    coverage_platforms = []
    covered = 0
    for platform, row in sorted(counts.items(), key=lambda item: (-item[1]["exclusive"], item[0])):
        rows.append({"platform": platform, **row, "exclusive_share": row["exclusive"] / total if total else 0})
        if covered * 5 < total * 4:
            coverage_platforms.append(platform)
            covered += row["exclusive"]

    return {"days": days, "platforms": rows, "exclusive_groups": total, "multi_platform_groups": shared,
            "platforms_reaching_80_pct": coverage_platforms}


def render(report: dict[str, Any]) -> str:
    headers = ["Platform", *COLUMNS.values(), "Share"]
    rows = [[row["platform"], *(str(row[key]) for key in COLUMNS), f"{row['exclusive_share']:.1%}"]
            for row in report["platforms"]]
    widths = [max(map(len, column)) for column in zip(headers, *rows)]
    lines = ["  ".join([cells[0].ljust(widths[0]), *(cell.rjust(width) for cell, width in zip(cells[1:], widths[1:]))])
             for cells in [headers, *rows]]
    lines.append(f"Shortlisted groups on several platforms: {report['multi_platform_groups']}")
    platforms = ", ".join(report["platforms_reaching_80_pct"]) or "none (no exclusive groups)"
    lines.append(f"Platforms reaching 80% of exclusive shortlisted groups: {platforms}")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("slug")
    ap.add_argument("--days", type=int, help="Only count ads first seen in the last N days")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    if args.days is not None and args.days < 0:
        ap.error("--days must be non-negative")
    report = sources_report(args.slug, args.days)
    print(json.dumps(report, indent=2) if args.json else render(report))


if __name__ == "__main__":
    main()
