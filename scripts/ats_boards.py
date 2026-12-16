"""List Australian employer boards and searches for targets.json, entirely offline."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

CATALOGUE = Path(__file__).resolve().parent.parent / "reference" / "ats_boards.json"
TOKEN_KEYS = {
    "greenhouse": "board",
    "ashby": "board",
    "lever": "company",
    "smartrecruiters": "company",
    "workable": "account",
}


def load_boards(niche: str | None = None) -> list[dict]:
    boards = json.loads(CATALOGUE.read_text(encoding="utf-8"))
    return [board for board in boards if niche is None or board["niche"] == niche]


def search_entry(board: dict) -> dict:
    platform = board["platform"]
    return {"platform": platform, TOKEN_KEYS[platform]: board["token"], "name": board["company"]}


def main() -> None:
    parser = argparse.ArgumentParser(prog="job ats-boards", description=__doc__)
    parser.add_argument("--niche", choices=("gis", "water-eng", "tech"))
    parser.add_argument("--json", action="store_true", help="include a search object with each board")
    args = parser.parse_args()
    boards = load_boards(args.niche)
    if args.json:
        print(json.dumps([board | {"search": search_entry(board)} for board in boards], indent=2))
        return
    for board in boards:
        status = "confirmed" if board["au_postings_confirmed"] else "estimated"
        print(f"{board['company']} ({board['niche']}) — {board['au_postings_seen']} {status} AU postings "
              f"on {board['checked']}" + (f" — {board['note']}" if board["note"] else ""))
        print("  " + json.dumps(search_entry(board)))


if __name__ == "__main__":
    main()
