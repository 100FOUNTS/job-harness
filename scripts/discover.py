"""Discover new jobs from the candidate's saved searches and optional shared search plan, without the LLM.

Each search names its `platform`; the portal code lives in scripts/sources/ (one small module per portal, see
docs/ADDING-A-SOURCE.md): seek, linkedin, wagov, actgov, jobtools, sagov, ntgov, apsjobs, ethicaljobs, gumtree, adzuna
and the company feeds greenhouse, lever, workable, smartrecruiters, ashby, pageup, dayforce. A handful of requests per day, spaced out, like a person opening their alerts.

  job discover <slug> [--max-age-days 3] [--dry]
  → candidates/<slug>/data/<date>/jobs.json  (new jobs only: tracked ads and ads already rejected under the same
    targets are skipped; every ad found is still recorded as a sighting in jobs.db)
  Search counts use the same known-ad filter. An ad can appear in multiple searches, and run totals count it once.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import sys
import time

import methods
from typing import Any

import sources
from common import cand_dir, keep_previous, read_json, run_dir, save_json
from jobdb import record_seen, settled
from search_plan import expand_search_plan, search_plan_errors
from sources.base import GUARD_MARK, guarded, label  # noqa: F401  (prepare imports GUARD_MARK from here)
from tracker import seen_keys


def fetch(search: dict[str, Any], max_age_days: int) -> list[dict[str, Any]]:
    """Run one saved search through its source (scripts/sources/<platform>.py)."""
    src = sources.get(search.get("platform", ""))
    if src is None:
        return [{"_error": f"unknown platform '{search.get('platform')}' (available: {', '.join(sources.names())})"}]
    return src.search(search, max_age_days)


def detail(platform: str, job_id: str) -> str:
    """Full text of an ad from its source ('' when the source has no detail or the request failed)."""
    return sources.get(platform).detail(job_id) if sources.has(platform, "detail") else ""


def seek_detail(job_id: str) -> str:
    return detail("seek", job_id)


def linkedin_detail(job_id: str) -> str:
    return detail("linkedin", job_id)


def wagov_detail(job_id: str) -> str:
    return detail("wagov", job_id)


def ntgov_detail(job_id: str) -> str:
    return detail("ntgov", job_id)


def alive(key: str) -> tuple[bool | None, str | None]:
    """Is the ad still open? (True/False, closing date YYYY-MM-DD when the platform says it); None = could not tell
    (or the source cannot say). One or two requests; never raised into the daily run."""
    platform, jid = key.split(":", 1)
    if platform == "workable" and "/" not in jid:  # Connector keys have no company feed account.
        return None, None
    if platform == "wagov" and jid.startswith("email-"):  # An alert hash is not a vacancy ID.
        return None, None
    return sources.get(platform).alive(jid) if sources.has(platform, "alive") else (None, None)


# A search that failed for a passing reason (429 rate limit, 5xx, network) is retried after the others, up to
# len(RETRY_WAITS) more rounds; a 4xx other than 429 is a broken search and is not retried. Real failure 2026-11-02:
# LinkedIn answered 429 to 4 of one candidate's searches and the run finished without them.
RETRY_WAITS = [float(x) for x in os.environ.get("JOB_DISCOVER_RETRY_WAITS", "90,300").split(",") if x]
RATE_LIMIT_STOP = 3
TRANSIENT = re.compile(r"HTTP (0|429|5\d\d)$")
# SEEK browser method: searches the daily page allowance had no room for. Planned rotation, not a failure.
DEFERRED = re.compile(r"browser search budget reached$")
DEFERRED_TEXT = "left for the next days (daily budget)"
BLOCKED_ERROR = re.compile(r"(?:HTTP 403|blocked \(Cloudflare/403\)|blocked or challenged(?:: stopped without calling the API)?"
                           r"|suspended after challenge|HTTP \d+ challenge \(stopped\))$", re.I)


def search_line(row: dict[str, Any]) -> str:
    """One compact line for the CLI, the scheduler log and the daily report."""
    location = row["location"]
    if isinstance(location, list):
        location = ", ".join(map(str, location))
    name = " / ".join(str(v) for v in (row["platform"], row["keywords"], row["board"], location) if v)
    line = f"{name} · {row['returned']} ads, {row['new']} new, {row['already_known']} already seen"
    if row.get("deferred"):
        line += f" · {DEFERRED_TEXT}"
    if row["error"]:
        line += f" · {row['error']}"
    if "pages_read" in row:
        count = row["pages_read"]
        line += f" · {count} page{'s' if count != 1 else ''} read"
    return " ".join(line.split())


def discover(slug: str, max_age_days: int, dry: bool = False) -> dict[str, Any]:
    import board_browser

    with board_browser.run(slug):
        return _discover(slug, max_age_days, dry)


def _discover(slug: str, max_age_days: int, dry: bool) -> dict[str, Any]:
    targets = read_json(cand_dir(slug) / "targets.json")
    plan_errors = search_plan_errors(targets, sources.REGISTRY)
    if plan_errors:
        raise SystemExit("\n".join(plan_errors))
    for name in sources.names():                       # per-run state: cached listings, a source stopped by a challenge
        if name not in ("indeed", "jora") and sources.has(name, "start_run"):
            sources.REGISTRY[name].start_run()
    backend = methods.seek_backend(slug)               # "browser" only when methods.json selects it
    if backend != "search":
        sources.seek.start_run(backend=backend, slug=slug, stage="discover")
    sources.linkedin.set_backend(methods.linkedin_backend(slug))
    jobs: dict[str, dict[str, Any]] = {}
    disabled = methods.read_disabled(slug)
    saved = [(search, [track["id"]]) for track in targets["tracks"] for search in track.get("searches", [])]
    if "search_plan" in targets:
        saved.extend((search, search["tracks"]) for search in expand_search_plan(targets["search_plan"], sources.REGISTRY))
    searches = []
    for search, tracks in saved:
        platform = search.get("platform", "?")
        row = disabled.get(platform)
        if row:
            print(f"Skipping {row['platform']}.read {row['id']}: disabled ({row['reason']})", file=sys.stderr)
            continue
        default_location = getattr(sources.get(platform), "DEFAULT_LOCATION", "")
        location = next((search[k] for k in ("where", "location", "locations", "state") if k in search), default_location)
        record = {"platform": platform, "track": tracks[0], "keywords": search.get("keywords") or search.get("what"),
                  "board": next((search[k] for k in ("board", "company", "account", "client", "feed") if search.get(k)), None),
                  "location": location, "error": None, "pages_read": 0}
        if len(tracks) > 1:
            record["tracks"] = tracks
        searches.append((search, record, set()))
    # The person's priority (rank_adjust) decides the order, so a rate limit or a spent budget costs the least wanted.
    priority = {track["id"]: track.get("rank_adjust") or 0 for track in targets["tracks"]}
    # A plan with `first` terms sets its own stages; the priority then orders the searches inside each one.
    searches.sort(key=lambda item: (item[0].get("stage", 0),
                                    -max(priority.get(t, 0) for t in item[1].get("tracks", [item[1]["track"]]))))
    if backend == "browser":                           # more searches than the page budget: a different slice each day
        from seek_browser import rotate
        searches = rotate(searches, lambda item: item[1]["platform"] == "seek")
    if sources.linkedin.backend() == "account":
        from linkedin_account import pending_first
        searches = pending_first(searches, lambda item: item[0])
    from blocklist import with_blocklist
    skip = seen_keys(slug) | settled(slug, with_blocklist(slug, targets))      # same hash triage records under
    errors, retried = [], []
    pending, page = searches, 1
    while pending:
        next_page = []
        for rnd in range(len(RETRY_WAITS) + 1):
            if rnd:
                time.sleep(RETRY_WAITS[rnd - 1] * random.uniform(1.0, 1.3))
                retried.extend(label(s) for s, _, _ in pending)
            failed, limited = [], {}                   # platform → 429 answers in a row in this round
            for s, row, keys in pending:
                platform = row["platform"]
                if limited.get(platform, 0) >= RATE_LIMIT_STOP:     # it said no several times: stop asking for now
                    if rnd < len(RETRY_WAITS):
                        failed.append((s, row, keys))
                    else:
                        row["error"] = f"{label(s)}: HTTP 429 (not asked again: {platform} is limiting requests)"
                        errors.append(row["error"])
                    continue
                limited_now = False
                page_keys = set()
                retry = deferred = False
                search_label = label(s)
                tracks = row.get("tracks", [row["track"]])
                for j in fetch(s | {"page": page}, s.get("window_days", max_age_days)):
                    if "_error" in j:
                        error = j["_error"]
                        limited_now = limited_now or error.endswith("HTTP 429")
                        if DEFERRED.search(error):
                            row["deferred"] = deferred = True
                            continue
                        if TRANSIENT.search(error):
                            if rnd < len(RETRY_WAITS):
                                retry = True
                                continue
                            error = f"{error} (after {rnd} retries)"
                        errors.append(error)
                        row["error"] = f"{row['error']}; {error}" if row["error"] else error
                        continue
                    key = f"{j['platform']}:{j['id']}"
                    page_keys.add(key)
                    job = jobs.setdefault(key, j | {"key": key, "tracks": [], "search": search_label})
                    job["tracks"].extend(track for track in tracks if track not in job["tracks"])
                if retry and not (row["error"] or deferred):
                    failed.append((s, row, keys))
                elif not (row["error"] or deferred):
                    row["pages_read"] = page
                    source = sources.get(row["platform"])
                    full_page = getattr(source, "PAGE_SIZE", None)
                    cap = s.get(getattr(source, "PAGES_KEY", "max_pages"), getattr(source, "DEFAULT_PAGES", 1))
                    if row["platform"] == "linkedin" and sources.linkedin.backend() == "account":
                        cap = 1                                  # one page (about 25 ads) per search
                    if (full_page and page < cap and len(page_keys) >= full_page
                            and len(page_keys - skip - keys) >= getattr(source, "MIN_NEW_PER_PAGE", 5)):
                        next_page.append((s, row, keys))
                keys.update(page_keys)
                limited[platform] = limited.get(platform, 0) + 1 if limited_now else 0
                if not deferred:                              # nothing was requested for a deferred page
                    time.sleep(random.uniform(*getattr(sources.get(platform), "SEARCH_DELAY", (2.0, 4.5))))
            pending = failed
            if not pending:
                break
        pending, page = next_page, page + 1
    search_results, platform_blocked = [], {}
    for _, row, keys in searches:
        known = len(keys & skip)
        row.update(returned=len(keys), new=len(keys) - known, already_known=known)
        search_results.append(row)
        fully_blocked = not keys and bool(BLOCKED_ERROR.search(row["error"] or ""))
        platform = row["platform"]
        platform_blocked[platform] = platform_blocked.get(platform, True) and fully_blocked
    left = {}
    for _, row, _ in searches:
        if row.get("deferred"):
            left[row["platform"]] = left.get(row["platform"], 0) + 1
    notes = [f"{platform}: {n} search{'es' if n != 1 else ''} {DEFERRED_TEXT}" for platform, n in left.items()]
    result = {"date": run_dir(slug).name, "notes": notes, "new_jobs": [j for k, j in jobs.items() if k not in skip],
              "already_known": len([k for k in jobs if k in skip]), "errors": errors, "retried": retried,
              "searches": search_results, "blocked_platforms": [p for p, blocked in platform_blocked.items() if blocked]}
    if not dry:
        from import_jobs import merge
        from visits import _flock

        path = run_dir(slug) / "jobs.json"
        with _flock(cand_dir(slug) / ".discovery.lock"):
            queue = {j["key"]: j for j in result["new_jobs"]}
            for j in read_json(path, {"new_jobs": []})["new_jobs"]:
                key = j["key"]
                if j.get("email_board") and key not in skip:
                    queue[key] = merge(queue[key], j) if key in queue else j
            result["new_jobs"] = list(queue.values())
            record_seen(slug, (queue.get(k, j) for k, j in jobs.items()), result["date"])
            keep_previous(path)
            save_json(path, result)
    return result


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("slug"); ap.add_argument("--max-age-days", type=int)
    ap.add_argument("--dry", action="store_true", help="do not write jobs.json")
    a = ap.parse_args()
    age = a.max_age_days or read_json(cand_dir(a.slug) / "targets.json").get("max_age_days", 3)
    r = discover(a.slug, age, a.dry)
    by = {}
    for j in r["new_jobs"]:
        by[j["platform"]] = by.get(j["platform"], 0) + 1
    print(json.dumps({"new_jobs": len(r["new_jobs"]), "already_known": r["already_known"], "by_platform": by,
                      "retried": r["retried"], "errors": r["errors"], "searches": r["searches"],
                      "blocked_platforms": r["blocked_platforms"]}, indent=2))
    for row in r["searches"]:
        print(search_line(row), file=sys.stderr)
    for note in r.get("notes", []):
        print(note, file=sys.stderr)


if __name__ == "__main__":
    main()
