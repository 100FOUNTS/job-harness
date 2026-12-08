"""Scripted applying (modes easy/full): submits prepared SEEK Quick Apply jobs with Playwright. No LLM.

  job apply <slug> [--dry]           apply to today's `prepared` SEEK jobs within quota
  job login <slug> seek              open the dedicated Chrome profile on SEEK's login page (once, by the person)
  python3 scripts/apply.py <slug> check   {"ok": true|false, "why": ...}: may a real SEEK submission happen now?
                                     apply_seek.js asks this itself before a "submit" run, so calling the Node script
                                     directly (without `job apply`) cannot skip the go-live check.

Effective submission requires: state.mode in (easy, full) AND a valid go-live AND not --dry.
Otherwise the form is filled up to the review step (dry-run). LinkedIn Easy Apply: not automated (account risk).

Resumés: with candidates/<slug>/seek_cvs.json ({"<track>": "<file name already saved on SEEK>"}) the area's resumé is
selected and only the tailored letter is uploaded, so the SEEK profile default never changes (an upload always becomes
SEEK's default). A track missing from that file is left for the person. Without the file, the job's CV is uploaded.
"""
from __future__ import annotations

import argparse
import json
import random
import subprocess
import time
from pathlib import Path

import osutil
from common import ROOT, apply_tools_dir, browser_dir, cand_dir, node_env, read_json, run_dir, save_json, today
from gates import valid_approval
from state import load_state
from tracker import load, quota, set_status

APPLY = ROOT / "apply"


def profile_dir(slug: str) -> Path:
    d = browser_dir(slug)
    d.mkdir(parents=True, exist_ok=True)
    return d


def login(slug: str, site: str) -> None:
    url = {"seek": "https://www.seek.com.au/oauth/login", "linkedin": "https://www.linkedin.com/login"}[site]
    if not osutil.open_chrome(url, profile_dir(slug)):
        raise SystemExit("Google Chrome was not found on this machine. Install it, then run this again.")
    print(f"Chrome opened with the dedicated profile ({profile_dir(slug)}). The person logs in once; then close that window.")


def saved_cvs(slug: str) -> dict[str, str] | None:
    """{track: file name of the resumé already saved on SEEK for that area}, or None to upload the job's CV."""
    return read_json(cand_dir(slug) / "seek_cvs.json", None)


def apply_routes(slug: str, keys: list[str]) -> dict[str, str]:
    """jobs.db `apply_route` per key: 'external' ads are applied for on the employer's site, never by this script."""
    if not keys:
        return {}
    from jobdb import connect
    with connect(slug) as con:
        rows = con.execute(f"SELECT key, apply_route FROM jobs WHERE key IN ({','.join('?' * len(keys))})", keys)
        return {r["key"]: r["apply_route"] or "" for r in rows}


def can_submit(slug: str) -> tuple[bool, str]:
    """May a real SEEK submission happen now? Mode easy/full, a signed and intact go-live, SEEK quota left."""
    mode = load_state(slug)["mode"]
    if mode not in ("easy", "full"):
        return False, f"mode is {mode}, not easy/full"
    ok, why = valid_approval(slug, "go-live")
    if not ok:
        return False, why
    q = quota(slug, "seek")
    if q["platform_left"] <= 0 or q["day_left"] <= 0 or q["week_left"] <= 0:
        return False, f"limit reached: {q}"
    return True, why


def apply(slug: str, force_dry: bool) -> list[dict]:
    live = load_state(slug)["mode"] in ("easy", "full") and valid_approval(slug, "go-live")[0] and not force_dry
    results = []
    jobs = [a for a in load(slug) if a["status"] == "prepared" and a["platform"] == "seek"
            and Path(a.get("cv", "")).is_file() and Path(a.get("letter", "")).is_file()]
    saved = saved_cvs(slug)
    route = apply_routes(slug, [a["key"] for a in jobs])
    jobs = [a for a in jobs if route.get(a["key"]) in (None, "", "quick", "unknown")]   # employer sites: the person's
    for a in jobs:
        q = quota(slug, "seek")
        if live and (q["platform_left"] <= 0 or q["day_left"] <= 0 or q["week_left"] <= 0):
            break
        job_id = a["key"].split(":", 1)[1]
        cv_choice = []
        if saved is not None:
            if not saved.get(a.get("track", "")):
                set_status(slug, a["key"], "manual-review", reason=f"no saved SEEK resumé for track '{a.get('track')}' in seek_cvs.json")
                continue
            cv_choice = [saved[a["track"]]]
        r = subprocess.run(["node", str(APPLY / "apply_seek.js"), slug, job_id, a["cv"], a["letter"],
                            "submit" if live else "dry", str(profile_dir(slug)), a["key"], *cv_choice],
                           capture_output=True, encoding="utf-8", cwd=APPLY, timeout=600,
                           env=node_env(apply_tools_dir()))
        try:
            res = json.loads(r.stdout.strip().splitlines()[-1])
        except Exception:
            res = {"outcome": "failed", "note": (r.stderr or r.stdout)[-300:]}
        status = {"submitted": "submitted", "dry-run": "dry-run", "needs-login": "prepared"}.get(res["outcome"], "manual-review")
        if res["outcome"] != "needs-login":
            set_status(slug, a["key"], status, note=res.get("note", ""), by="script",
                       reason="" if status in ("submitted", "dry-run") else res.get("note", ""))
        results.append({"key": a["key"], "company": a.get("company"), "title": a["title"], **res})
        if res["outcome"] == "needs-login":
            break
        if live and status == "submitted":
            time.sleep(random.uniform(240, 720))          # 4–12 min between submissions
    return results


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("slug"); ap.add_argument("action", nargs="?", default="run", choices=["run", "login", "check"])
    ap.add_argument("site", nargs="?", default="seek"); ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()
    if a.action == "login":
        login(a.slug, a.site); return
    if a.action == "check":
        ok, why = can_submit(a.slug)
        print(json.dumps({"ok": ok, "why": why})); return
    res = apply(a.slug, a.dry)
    save_json(run_dir(a.slug) / "apply.json", {"results": res})        # the report reads it (e.g. a lost SEEK session)
    print(json.dumps([{k: r.get(k) for k in ("company", "title", "outcome", "note")} for r in res], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
