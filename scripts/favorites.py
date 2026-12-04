"""Favourite companies: the candidate's own list of employers to apply to or to follow up closely.

  job fav <slug> add "Company" [--note "why"]
  job fav <slug> remove "Company"
  job fav <slug> list

Stored in candidates/<slug>/favorites.json. Marked with the star in the panel (Companies tab and the board's cards),
where the "Favourites" filter shows only them. It changes nothing in the search, the scores or triage: it is a list for
the person, not a rule. Not sealed, so no signature is needed.

A company is the same one when its WHOLE normalised name matches (blocklist.normalise): "ACME Pty Ltd" is "Acme",
but "Acme Australia" is another company.
"""
from __future__ import annotations

import argparse
from typing import Any

from blocklist import normalise
from common import cand_dir, read_json, save_json, today

MAX_FAVORITES = 500


def load(slug: str) -> list[dict[str, Any]]:
    return read_json(cand_dir(slug) / "favorites.json", {"companies": []})["companies"]


def _save(slug: str, items: list[dict[str, Any]]) -> None:
    save_json(cand_dir(slug) / "favorites.json", {"companies": items})


def keys(slug: str) -> set[str]:
    """The normalised names, to mark a company as a favourite wherever it shows."""
    return {normalise(c["name"]) for c in load(slug)}


def add(slug: str, company: str, note: str | None = None) -> dict[str, Any]:
    """Adds the company (or updates its note when it is already there). Returns its entry."""
    company = " ".join((company or "").split())
    if not normalise(company):
        raise SystemExit("Give a company name.")
    items = load(slug)
    old = next((c for c in items if normalise(c["name"]) == normalise(company)), None)
    if old:
        if note is not None:
            old["note"] = note.strip()
        entry = old
    else:
        if len(items) >= MAX_FAVORITES:
            raise SystemExit(f"The list is full ({MAX_FAVORITES} companies). Remove some first.")
        entry = {"name": company, "note": (note or "").strip(), "added": today()}
        items.append(entry)
    _save(slug, items)
    return entry


def remove(slug: str, company: str) -> bool:
    """Takes the company off the list. False when it was not on it."""
    items = load(slug)
    keep = [c for c in items if normalise(c["name"]) != normalise(company)]
    if len(keep) == len(items):
        return False
    _save(slug, keep)
    return True


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("slug")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("add"); p.add_argument("company"); p.add_argument("--note", default=None)
    p = sub.add_parser("remove"); p.add_argument("company")
    sub.add_parser("list")
    a = ap.parse_args()
    if a.cmd == "add":
        print(f"'{add(a.slug, a.company, a.note)['name']}' is on your favourites.")
    elif a.cmd == "remove":
        if not remove(a.slug, a.company):
            raise SystemExit(f"'{a.company}' is not on your favourites. `job fav {a.slug} list`")
        print(f"Removed '{a.company}' from your favourites.")
    else:
        items = load(a.slug)
        for c in items:
            print(f"{c['name']}  ({c.get('added', '')}){'  - ' + c['note'] if c.get('note') else ''}")
        if not items:
            print("No favourite companies yet.")


if __name__ == "__main__":
    main()
