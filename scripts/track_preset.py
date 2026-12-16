"""Preview or append a ready-made track without replacing candidate settings."""
import argparse
import difflib
import json
import sys
from pathlib import Path

from common import ROOT, cand_dir, read_json, save_json


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("slug")
    parser.add_argument("preset", choices=["working-holiday"])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if Path(args.slug).name != args.slug or args.slug in ("", ".."):
        parser.error("Expected a candidate slug")
    path = cand_dir(args.slug) / "targets.json"
    targets = read_json(path)
    tracks = targets.get("tracks", [])
    if any(t.get("id") == args.preset for t in tracks):
        print(f"{args.preset} already exists. No changes.")
        return

    track = read_json(ROOT / "templates/presets/working_holiday.json")
    primary = next((t for t in tracks if t.get("primary")), tracks[0] if tracks else {})
    for key in ("cv", "letter", "cv_pdf"):
        if primary.get(key):
            track[key] = primary[key]
            if not (path.parent / track[key]).is_file():
                print(f"Warning: missing inherited {key}: {track[key]}", file=sys.stderr, flush=True)
    updated = {**targets, "tracks": [*tracks, track]}

    def lines(data):
        return json.dumps(data, ensure_ascii=False, indent=2).splitlines(keepends=True)

    print("".join(difflib.unified_diff(lines(targets), lines(updated),
                                      "a/targets.json", "b/targets.json")), end="", flush=True)
    if args.apply:
        save_json(path, updated)


if __name__ == "__main__":
    main()
