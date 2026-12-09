"""Prune old daily packages, keeping summaries, sent application folders and interview.md files.

  job cleanup <slug> [--days 15] [--dry]
"""
from __future__ import annotations

import argparse
import shutil
from datetime import date, timedelta
from pathlib import Path
from typing import Iterator

import tracker
from prepare import SUMMARY_FILES, package_dir


def removable(item: Path) -> Iterator[Path]:
    if item.name == "interview.md":
        return
    if not item.is_symlink() and item.is_dir() and any(item.rglob("interview.md")):
        for child in item.iterdir():
            yield from removable(child)
    else:
        yield item


def cleanup(slug: str, days: int, dry: bool) -> list[str]:
    base = package_dir(slug).parent
    limit = (date.today() - timedelta(days=days)).isoformat()
    sent_statuses = tracker.SENT | (tracker.OUTCOMES - {"none"})
    sent_folders = {
        Path(app[field]).parent.resolve()
        for app in tracker.load(slug)
        if app.get("status") in sent_statuses
        for field in ("cv", "letter")
        if app.get(field)
    }
    removed = []
    kept = 0
    for day in sorted(p for p in base.iterdir() if p.is_dir() and p.name < limit):
        for item in day.iterdir():
            if item.name in SUMMARY_FILES:
                continue                      # the summary stays forever
            if item.is_dir() and item.resolve() in sent_folders:
                kept += 1
                continue
            for path in removable(item):
                removed.append(str(path))
                if not dry:
                    if not path.is_symlink() and path.is_dir():
                        shutil.rmtree(path)
                    else:
                        path.unlink()
    action = "would remove" if dry else "removed"
    print(f"{action} {len(removed)} items older than {days} days "
          f"(summaries and interview prep preserved, {kept} sent-application folders kept)")
    return removed


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__); ap.add_argument("slug")
    ap.add_argument("--days", type=int, default=15); ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()
    cleanup(a.slug, a.days, a.dry)


if __name__ == "__main__":
    main()
