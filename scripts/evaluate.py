"""Evaluate how well fit scores rank recorded application outcomes."""
from __future__ import annotations

import argparse
from bisect import bisect_left, bisect_right
import json
import math
from statistics import mean, median
from typing import Any

from common import cand_dir
from jobdb import connect
from tracker import OUTCOMES, load

POSITIVE = {"interview", "offer", "hired"}
NEGATIVE = {"rejected", "no-response"}
NOT_ENOUGH_DATA = "not enough data (need >= 5 positives and >= 20 negatives)"


def auc(positive: list[float], negative: list[float]) -> float | None:
    """Probability that a positive outranks a negative, with half credit for ties."""
    if not positive or not negative:
        return None
    ranked = sorted(negative)
    credit = sum((bisect_left(ranked, fit) + bisect_right(ranked, fit)) / 2 for fit in positive)
    return credit / (len(positive) * len(negative))


def summarise(apps: list[dict[str, Any]]) -> dict[str, Any]:
    outcomes = dict.fromkeys(sorted(OUTCOMES), 0)
    positive = []
    negative = []
    for app in apps:
        status = app["status"]
        outcomes[status] += 1
        fit = app.get("fit")
        if type(fit) not in (int, float) or not math.isfinite(fit):
            continue
        if status in POSITIVE:
            positive.append(fit)
        elif status in NEGATIVE:
            negative.append(fit)

    def fit_stats(scores: list[float]) -> dict[str, Any]:
        return {"scored": len(scores), "mean": mean(scores) if scores else None,
                "median": median(scores) if scores else None}

    rank = auc(positive, negative)
    if len(positive) < 5 or len(negative) < 20:
        verdict = NOT_ENOUGH_DATA
    elif rank > 0.5:
        verdict = "fit ranks positives above negatives more often than chance"
    elif rank < 0.5:
        verdict = "fit ranks positives above negatives less often than chance"
    else:
        verdict = "fit ranks positives above negatives at chance level"
    return {"outcomes": outcomes, "positive": fit_stats(positive), "negative": fit_stats(negative),
            "auc": rank, "verdict": verdict}


def evaluate(slug: str) -> dict[str, Any]:
    apps = [app for app in load(slug) if app["status"] in OUTCOMES]
    missing = [app for app in apps if app["status"] != "withdrawn" and app.get("fit") is None]
    if missing and (cand_dir(slug) / "jobs.db").exists():
        with connect(slug, readonly=True) as con:
            for app in missing:
                row = con.execute("SELECT fit FROM jobs WHERE key=?", (app["key"],)).fetchone()
                if row is not None:
                    app["fit"] = row["fit"]
    tracks: dict[str, list[dict[str, Any]]] = {}
    for app in apps:
        tracks.setdefault(app.get("track") or "?", []).append(app)
    return {"total": summarise(apps),
            "by_track": {track: summarise(group) for track, group in sorted(tracks.items())}}


def print_summary(label: str, result: dict[str, Any]) -> None:
    def display(value: float | None) -> str:
        return "n/a" if value is None else f"{value:.3f}"

    print(label)
    print("  Outcomes: " + ", ".join(f"{status}={count}" for status, count in result["outcomes"].items()))
    for group in ("positive", "negative"):
        stats = result[group]
        print(f"  {group.capitalize()} fit (scored={stats['scored']}): "
              f"mean={display(stats['mean'])}, median={display(stats['median'])}")
    print(f"  AUC: {display(result['auc'])}")
    print(result["verdict"])


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("slug")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    result = evaluate(args.slug)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print_summary("Overall", result["total"])
        for track, summary in result["by_track"].items():
            print()
            print_summary(f"Track {track}", summary)


if __name__ == "__main__":
    main()
