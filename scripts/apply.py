"""Scripted applying (modes easy/full): submits prepared SEEK Quick Apply jobs with Playwright. No LLM.

  job apply <slug> [--dry]           apply to today's `prepared` SEEK jobs within quota
  job login <slug> seek              open the dedicated Chrome profile on SEEK's login page (once, by the person)
  python3 scripts/apply.py <slug> check --permit TOKEN [--consume] [--platform linkedin --key linkedin:123]
                                     {"ok": true|false, "why": ...}: may a real submission happen now?
                                     apply_seek.js and harness_browser.js ask this themselves right before the final
                                     click, so calling a Node script directly (without `job apply` or the MCP server)
                                     cannot skip the go-live, consent, quota, track limit and send permit checks.

Effective submission requires: state.mode in (easy, full) AND a valid go-live AND a one-time send permit. Agent shells fall back to dry-run
when go-live requires a human signature. Use --dry to fill forms without sending.
Otherwise the form is filled up to the review step (dry-run). LinkedIn Easy Apply uses the scheduled MCP browser only.

Resumés: with candidates/<slug>/seek_cvs.json ({"<track>": "<file name already saved on SEEK>"}) the area's resumé is
selected and only the tailored letter is uploaded, so the SEEK profile default never changes (an upload always becomes
SEEK's default). When the person turned on adapted documents (job state <slug> tailor on) that file is ignored: the job's adapted CV is uploaded,
and a job that is not adapted is never sent by itself. A track missing from that file is left for the person. Without the file, the job's CV is uploaded.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import random
import re
import secrets
import subprocess
import sys
import time
from pathlib import Path

import methods
import osutil
from common import ROOT, apply_tools_dir, browser_dir, cand_dir, node_env, private_dir, read_json, run_dir, save_json, today
from gates import human_floor, legacy_snapshot, valid_approval
from passphrase import atomic_file
from state import load_state
from tracker import dispatch_date, load, origin, quota, record_dispatch, set_status, unconfirmed_streak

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
    path = cand_dir(slug) / "seek_cvs.json"
    return read_json(path) if path.is_file() else None


def apply_routes(slug: str, keys: list[str]) -> dict[str, str]:
    """jobs.db `apply_route` per key: 'external' ads are applied for on the employer's site, never by this script."""
    if not keys:
        return {}
    from jobdb import connect
    with connect(slug) as con:
        rows = con.execute(f"SELECT key, apply_route FROM jobs WHERE key IN ({','.join('?' * len(keys))})", keys)
        return {r["key"]: r["apply_route"] or "" for r in rows}


PERMIT_SECONDS = 2 * 60 * 60


def permit_path(slug: str, token: str) -> Path:
    if not slug or slug in (".", "..") or any(c in slug for c in "/\\") or Path(slug).drive:
        raise ValueError("Invalid candidate slug for send permit")
    digest = hashlib.sha256(token.encode("utf-8")).hexdigest()[:16]
    return private_dir() / "permits" / f"{slug}-{digest}.json"


def permit_expires(path: Path) -> float:
    try:
        return float(json.loads(path.read_bytes())["expires"])
    except (OSError, ValueError, KeyError, TypeError):
        return 0


def create_permit(slug: str, *, key: str = "") -> str:
    token = secrets.token_hex(32)
    path = permit_path(slug, token)
    now = time.time()
    for old in path.parent.glob("*.json"):
        if permit_expires(old) <= now:
            old.unlink(missing_ok=True)
    for claim in path.parent.glob("*.claim"):
        try:
            if claim.stat().st_mtime + PERMIT_SECONDS <= now:
                claim.unlink(missing_ok=True)
        except FileNotFoundError:
            pass
    grant = {"expires": now + PERMIT_SECONDS, "python": sys.executable}   # the verifier a Node helper must be given
    if key:
        grant.update(key=key, run=os.environ.get("HARNESS_LINKEDIN_RUN"))
    atomic_file(path, json.dumps(grant).encode("utf-8"), create_only=True)
    return token


def check_permit(slug: str, token: str, *, consume: bool = False, key: str = "") -> bool:
    if not isinstance(token, str) or not re.fullmatch(r"[0-9a-f]{64}", token):
        return False
    path = permit_path(slug, token)
    if not permit_expires(path) > time.time():
        path.unlink(missing_ok=True)
        return False

    def matches():
        try:
            grant = json.loads(path.read_bytes())
            return (grant.get("key", "") == key and grant["expires"] > time.time()
                    and (not key or (scheduled_run(slug) and grant.get("run") == os.environ["HARNESS_LINKEDIN_RUN"])))
        except (OSError, ValueError, AttributeError, KeyError, TypeError):
            return False

    if not matches():
        return False
    if not consume:
        return True
    claim = path.with_suffix(".claim")
    try:
        fd = os.open(claim, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        return False
    try:
        # Re-read under the exclusive claim: another process may have consumed it since the first check.
        if not matches():
            return False
        path.unlink()
        return True
    except FileNotFoundError:
        return False
    finally:
        os.close(fd)
        claim.unlink(missing_ok=True)


def agent_submit_blocked() -> bool:
    return origin() == "agent" and "go-live" in human_floor()


AGENT_DRY_REASON = "Scripted submission needs your own terminal or schedule while go-live requires a human signature."


RUN_SECONDS = 12 * 60 * 60


def schedule_token_path(slug: str) -> Path:
    return private_dir() / "schedule" / f"{slug}.token"


def schedule_token(slug: str, *, create: bool = False) -> str:
    """Secret written when the person installs the agent schedule (job schedule install) and handed back by the
    scheduler's own command line. A manual `run_daily.py --scheduled` without it is not a scheduled run."""
    path = schedule_token_path(slug)
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        if not create:
            return ""
    try:
        atomic_file(path, secrets.token_hex(32).encode("ascii"), create_only=True)
    except FileExistsError:
        pass
    return schedule_token(slug)


def schedule_token_ok(slug: str, given) -> bool:
    known = schedule_token(slug)
    return bool(known) and isinstance(given, str) and hmac.compare_digest(known, given)


def run_proof_path(slug: str) -> Path:
    return private_dir() / "runs" / f"{slug}.json"


def start_run(slug: str, given) -> str:
    """Called by run_daily once it holds the run lock: a one-run nonce bound to that lock (content and timestamp) and
    to the start time. Returns "" unless the scheduler token is right and this process owns the lock."""
    from run_prepare import lock_path
    if not schedule_token_ok(slug, given):
        return ""
    lock = lock_path(slug)
    try:
        if lock.read_text() != str(os.getpid()):
            return ""
        nonce = secrets.token_hex(32)
        proof = {"nonce": hashlib.sha256(nonce.encode()).hexdigest(), "lock": str(os.getpid()),
                 "lock_mtime_ns": lock.stat().st_mtime_ns, "started": time.time()}
        atomic_file(run_proof_path(slug), json.dumps(proof).encode("utf-8"))
    except OSError:
        return ""
    return nonce


def end_run(slug: str) -> None:
    run_proof_path(slug).unlink(missing_ok=True)


def scheduled_run(slug, nonce=None):
    """True only inside the scheduler-started run that holds the lock, still within its time window, no STOP file."""
    from run_prepare import lock_path, stopped
    nonce = os.environ.get("HARNESS_LINKEDIN_RUN", "") if nonce is None else nonce
    try:
        if not isinstance(nonce, str) or not re.fullmatch(r"[0-9a-f]{64}", nonce):
            return False
        proof = json.loads(run_proof_path(slug).read_bytes())
        lock = lock_path(slug)
        return (hmac.compare_digest(proof["nonce"], hashlib.sha256(nonce.encode()).hexdigest())
                and lock.read_text() == proof["lock"] and lock.stat().st_mtime_ns == proof["lock_mtime_ns"]
                and 0 <= time.time() - proof["started"] < RUN_SECONDS and not stopped(slug))
    except (OSError, ValueError, KeyError, TypeError):
        return False


MAX_UNCONFIRMED = 3     # attempts in a row with no confirmation: something changed on the site, stop for the day


def track_cap(slug: str, key: str) -> str:
    """Why this job's track cannot send another application by itself today ('' when it can). Only sends made by the
    harness count: what the person applies to by hand is not limited by the track's max_per_day."""
    from triage import track_daily_limits
    apps = load(slug)
    track = next((a.get("track") for a in apps if a["key"] == key), None)
    try:
        limit = track_daily_limits(read_json(cand_dir(slug) / "targets.json", {"tracks": []})).get(track or "")
    except (ValueError, KeyError, TypeError) as exc:
        return f"targets.json is not valid: {exc}"
    if limit is None:
        return ""
    day = today()

    def sent_today(a: dict) -> bool:
        if dispatch_date(a) != day:                    # an attempt with no confirmation does not use the limit
            return False
        events = [*a.get("dispatches", []), *(h for h in a.get("history", []) if h.get("status") == "submitted")]
        return any(e.get("by") == "script" and str(e.get("date", ""))[:10] == day for e in events)

    sent = sum(a["key"] != key and a.get("track") == track and sent_today(a) for a in apps)
    return f"daily limit reached for track '{track}': {sent} of {limit} sent automatically" if sent >= limit else ""


def not_tailored(slug: str, key: str) -> str:
    """Why this job cannot be sent by itself when the person asked for adapted documents ('' when it can)."""
    import tailor
    if not tailor.required(slug):
        return ""
    row = next((a for a in load(slug) if a["key"] == key), None)
    return "" if row and tailor.is_tailored(row) else "its CV and letter are not adapted to the ad yet (job tailor)"


def can_submit(slug: str, platform: str = "seek", key: str = "") -> tuple[bool, str]:
    """Check mode, seals, method, quota and, with the job's key, its track's daily limit. The caller also checks the one-time permit."""
    if platform not in ("seek", "linkedin"):
        return False, f"{platform} has no automatic submission method."
    mode = load_state(slug)["mode"]
    if mode not in ("easy", "full"):
        return False, f"mode is {mode}, not easy/full"
    ok, why = valid_approval(slug, "go-live")
    if not ok:
        return False, why
    if platform == "linkedin":
        method = next(r for r in methods.effective(slug, "apply") if r["platform"] == platform)
        if not method["enabled"]:
            return False, f"LinkedIn Easy Apply disabled ({method['reason']}): {method['approval']}"
        if not scheduled_run(slug):
            return False, "LinkedIn requires an active scheduled run."
    elif (refusal := methods.seek_refusal(slug)):
        return False, refusal
    elif agent_submit_blocked():
        return False, AGENT_DRY_REASON
    q = quota(slug, platform)
    if q["platform_left"] <= 0 or q["day_left"] <= 0 or q["week_left"] <= 0:
        return False, f"limit reached: {q}"
    if unconfirmed_streak(slug, platform) >= MAX_UNCONFIRMED:
        return False, f"{MAX_UNCONFIRMED} attempts in a row without a confirmation on {platform}: check them before sending more"
    if key and (capped := track_cap(slug, key)):
        return False, capped
    if key and (general := not_tailored(slug, key)):
        return False, general
    return True, why


def authorise(slug: str, platform: str = "seek", key: str = "", token: str = "", *, consume: bool = False) -> tuple[bool, str]:
    """The one check every final click asks (browser.py before and the Node helpers at the click). With consume the
    send permit is spent and, for LinkedIn, the dispatch is written to the tracker before the click can happen."""
    ok, why = can_submit(slug, platform, key)
    if not ok:
        return False, why
    scope = {}
    if platform == "linkedin":
        row = next((r for r in load(slug) if r["key"] == key), None)
        if (not row or row.get("platform") != "linkedin" or row["status"] != "prepared"
                or row.get("submitted") or row.get("browser_submission_uncertain")):
            return False, "This LinkedIn job is not tracked as prepared, or it was already sent."
        scope = {"key": key}
    if not check_permit(slug, token, consume=consume, **scope):
        return False, "A valid, unused send permit is required."
    if consume and platform == "linkedin":
        record_dispatch(slug, key)
    return True, why


def stopped_by(res: dict) -> list[str]:
    """The exact questions (or page messages) that stopped a form, once each."""
    return list(dict.fromkeys(str(q).strip()[:300] for q in [*res.get("unanswered", []), *res.get("errors", [])] if str(q).strip()))[:6]


def stuck_message(results: list[dict]) -> str:
    """The desktop notification when a form stopped ('' when none did)."""
    stuck = [r for r in results if r.get("blocked_on")]
    if not stuck:
        return ""
    first = stuck[0]
    more = f" (+{len(stuck) - 1})" if len(stuck) > 1 else ""
    return f"{len(stuck)} form{'s' if len(stuck) > 1 else ''} stopped. {first.get('company') or first['title']}: {first['blocked_on'][0][:140]}{more}"


def apply(slug: str, force_dry: bool) -> list[dict]:
    legacy_snapshot()  # Freeze pre-MAC approvals before the read-only method lookup.
    refusal = methods.seek_refusal(slug)
    if refusal:
        raise SystemExit(refusal)
    live = load_state(slug)["mode"] in ("easy", "full") and valid_approval(slug, "go-live")[0] and not force_dry
    if live and agent_submit_blocked():
        print(f"Dry-run: {AGENT_DRY_REASON}")
        live = False
    results = []
    jobs = [a for a in load(slug) if a["status"] == "prepared" and a["platform"] == "seek"
            and Path(a.get("cv", "")).is_file() and Path(a.get("letter", "")).is_file()]
    import tailor
    from jobdb import descriptions
    from prepare import closed_by_date
    ad_text = descriptions(slug, [a["key"] for a in jobs])
    saved = None if tailor.required(slug) else saved_cvs(slug)      # adapted documents: this job's own CV is uploaded
    route = apply_routes(slug, [a["key"] for a in jobs])
    jobs = [a for a in jobs if route.get(a["key"]) in (None, "", "quick", "unknown")]   # employer sites: the person's
    for a in jobs:
        q = quota(slug, "seek")
        if live and (q["platform_left"] <= 0 or q["day_left"] <= 0 or q["week_left"] <= 0):
            break
        if live and unconfirmed_streak(slug, "seek") >= MAX_UNCONFIRMED:
            break                                          # the rest stay prepared
        if live and track_cap(slug, a["key"]):
            continue                                       # stays prepared: the person can still send it today
        if live and not_tailored(slug, a["key"]):
            continue                                       # stays prepared until `job tailor` adapts it
        if (closes := closed_by_date(a.get("closes"), ad_text.get(a["key"], ""))):
            set_status(slug, a["key"], "closed", by="script", note=f"closing date passed ({closes})")
            continue
        job_id = a["key"].split(":", 1)[1]
        cv_choice = []
        if saved is not None:
            if not saved.get(a.get("track", "")):
                set_status(slug, a["key"], "manual-review", reason=f"no saved SEEK resumé for track '{a.get('track')}' in seek_cvs.json")
                continue
            cv_choice = [saved[a["track"]]]
        env = node_env(apply_tools_dir()) or dict(os.environ)
        env.pop("JOB_PYTHON", None)
        env.pop("JOB_SUBMIT_PERMIT", None)
        token = create_permit(slug) if live else ""
        if token:
            env["JOB_SUBMIT_PERMIT"] = token
        try:
            r = subprocess.run([osutil.node(), str(APPLY / "apply_seek.js"), slug, job_id, a["cv"], a["letter"],
                                "submit" if live else "dry", "--launcher-stdin", str(profile_dir(slug)), a["key"], *cv_choice],
                               input=json.dumps(sys.executable),
                               capture_output=True, encoding="utf-8", cwd=APPLY, timeout=600, env=env)
        finally:
            if token:
                if not permit_path(slug, token).exists():     # spent at the click gate: a send was attempted
                    record_dispatch(slug, a["key"])
                permit_path(slug, token).unlink(missing_ok=True)
        try:
            res = json.loads(r.stdout.strip().splitlines()[-1])
        except Exception:
            res = {"outcome": "failed", "note": (r.stderr or r.stdout)[-300:]}
        status = {"submitted": "submitted", "dry-run": "dry-run", "needs-login": "prepared"}.get(res["outcome"], "manual-review")
        blocked_on = [] if status in ("submitted", "dry-run", "prepared") else stopped_by(res)
        if blocked_on:
            res["note"] = f"{res.get('note', '')} · Stopped by: {' | '.join(blocked_on)}"[:900]
        if res["outcome"] != "needs-login":
            set_status(slug, a["key"], status, note=res.get("note", ""), by="script", blocked_on=blocked_on,
                       reason="" if status in ("submitted", "dry-run") else res.get("note", ""))
        res["blocked_on"] = blocked_on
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
    ap.add_argument("--permit", default=""); ap.add_argument("--consume", action="store_true")
    ap.add_argument("--platform", default="seek", choices=["seek", "linkedin"]); ap.add_argument("--key", default="")
    a = ap.parse_args()
    if a.action == "login":
        login(a.slug, a.site); return
    if a.action == "check":
        try:
            ok, why = authorise(a.slug, a.platform, a.key, a.permit, consume=a.consume)
        except (SystemExit, Exception) as exc:                 # fail closed
            ok, why = False, f"the harness check failed: {exc}"
        print(json.dumps({"ok": ok, "why": why})); return
    res = apply(a.slug, a.dry)
    save_json(run_dir(a.slug) / "apply.json", {"results": res})        # the report reads it (e.g. a lost SEEK session)
    if (stuck := stuck_message(res)):
        osutil.notify(f"Job harness: {a.slug}", stuck)
    print(json.dumps([{k: r.get(k) for k in ("company", "title", "outcome", "note")} for r in res], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
