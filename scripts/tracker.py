"""Application tracker: one record per job, so nothing is applied to twice and limits hold.

candidates/<slug>/tracker.json is bookkeeping: only this script writes it (the hook blocks hand edits).

Statuses: shortlisted → prepared → dry-run (filled, not sent) | submitted | manual-review | skipped | failed | closed
  applied   = the person sent it by hand (does not count towards the automation limits; submitted does)
  closed    = the ad closed before anyone applied (job track <slug> sweep)
  after applying: interview → offer → hired, or rejected | no-response | withdrawn (job track <slug> set <key> <status>)

  job track <slug> add --key seek:123 --title ... --company ... --url ... --platform seek --track environmental
  job track <slug> set <key> <status> [--note "..."] [--fit 82] [--cv path] [--letter path] [--summary "..."]
  job track <slug> list [--date YYYY-MM-DD] [--status submitted]
  job track <slug> quota [--platform seek]      → how many more can be submitted today/this week
  job track <slug> csv                          → tracker.csv for a spreadsheet
  job track <slug> followups [--days 10]        sent and quiet for N days: who to chase (and what to say)
  (red_flags: warnings about the ad, written by scripts/flags.py; followup_draft: the email draft, by scripts/followup.py)
  job track <slug> calibrate                    does the fit score predict interviews? (needs outcomes)
  job track <slug> sweep [--dry]                not yet applied and the ad has closed → closed (one request per ad)
  job track <slug> stale [--days 30] [--dry]    sent and quiet for more than N days → no-response

Every status change records who made it (history "by"): panel (the person's board), script (`job apply`), agent (a
command run by an AI agent: Claude Code or Codex set their own environment variables) or terminal. It lets the panel
show a "submitted" no script and no person marked. A hint, not a proof: a process can drop those variables.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
from datetime import date, timedelta
from typing import Any

from common import cand_dir, now_iso, read_json, save_json, today

STATUSES = ("shortlisted", "prepared", "dry-run", "submitted", "applied", "manual-review", "skipped", "failed", "closed",
            "interview", "offer", "hired", "rejected", "no-response", "withdrawn")
COUNTS_TOWARDS_LIMIT = {"submitted"}
SENT = {"submitted", "applied"}                              # the application left: waiting for the employer
OUTCOMES = {"interview", "offer", "hired", "rejected", "no-response", "withdrawn"}
PENDING = {"shortlisted", "prepared", "dry-run", "manual-review"}   # nobody has applied yet
NO_REPLY_DAYS = 30                                           # sent and silent this long: counts as an answer (no) in calibrate()


def path(slug: str):
    return cand_dir(slug) / "tracker.json"


def load(slug: str) -> list[dict[str, Any]]:
    return read_json(path(slug), {"applications": []})["applications"]


def save(slug: str, apps: list[dict[str, Any]]) -> None:
    save_json(path(slug), {"applications": apps})


def seen_keys(slug: str) -> set[str]:
    return {a["key"] for a in load(slug)}


def add(slug: str, rec: dict[str, Any]) -> dict[str, Any]:
    apps = load(slug)
    if any(a["key"] == rec["key"] for a in apps):
        raise SystemExit(f"{rec['key']} already tracked")
    rec = rec | {"status": "shortlisted", "date": today(), "history": [{"date": now_iso(), "status": "shortlisted"}]}
    apps.append(rec)
    save(slug, apps)
    return rec


def origin() -> str:
    """Who runs this process when the caller does not say: an AI agent's shell, or a person's terminal."""
    return "agent" if os.environ.get("CLAUDECODE") or any(k.startswith("CODEX_") for k in os.environ) else "terminal"


def _record_status(app: dict[str, Any], status: str, by: str, **fields: Any) -> None:
    app["status"] = status
    app.update({k: v for k, v in fields.items() if v not in (None, "")})
    app.setdefault("history", []).append(
        {"date": now_iso(), "status": status, "note": fields.get("note") or "", "by": by})
    if status in SENT:
        app["submitted"] = app.get("submitted") or today()


def set_status(slug: str, key: str, status: str, by: str | None = None, **fields: Any) -> dict[str, Any]:
    if status not in STATUSES:
        raise SystemExit(f"status must be one of {STATUSES}")
    apps = load(slug)
    for a in apps:
        if a["key"] == key:
            if status == "submitted":
                q = quota(slug, a.get("platform"), exclude=key)    # a dispatch already recorded for this job is not counted twice
                if q["platform_left"] <= 0 or q["day_left"] <= 0 or q["week_left"] <= 0:
                    raise SystemExit(f"Limit reached, not marking as submitted: {q}")
            _record_status(a, status, by or origin(), **fields)
            save(slug, apps)
            return a
    raise SystemExit(f"{key} not tracked")


def set_note(slug: str, key: str, text: str) -> dict[str, Any]:
    """The person's own notes on one application (the panel's Notes box). Not a status change: no history entry."""
    apps = load(slug)
    for a in apps:
        if a["key"] == key:
            a["notes"] = text.strip()[:4000]
            save(slug, apps)
            return a
    raise SystemExit(f"{key} not tracked")


def set_flags(slug: str, key: str, flags: list[str]) -> dict[str, Any]:
    """Red flags of one application (scripts/flags.py): short sentences for the person, [] when none (the field is then
    absent). Warnings only: not a status change, no history entry, and nothing else depends on them."""
    apps = load(slug)
    for a in apps:
        if a["key"] == key:
            flags = [str(f) for f in flags or []]
            if flags != a.get("red_flags", []):
                a.pop("red_flags", None)
                if flags:
                    a["red_flags"] = flags
                save(slug, apps)
            return a
    raise SystemExit(f"{key} not tracked")


def set_followup(slug: str, key: str, draft: str) -> dict[str, Any]:
    """Where the follow-up email draft for this application was written (scripts/followup.py). Not a status change."""
    apps = load(slug)
    for a in apps:
        if a["key"] == key:
            a["followup_draft"] = str(draft)
            save(slug, apps)
            return a
    raise SystemExit(f"{key} not tracked")


def set_tailored(slug: str, key: str, result: dict[str, Any] | None, why: str = "") -> dict[str, Any]:
    """The documents of this job were adapted to its ad (`result` of scripts/tailor.py), or why they were not."""
    apps = load(slug)
    for a in apps:
        if a["key"] == key:
            if result:
                a["tailored"] = {"date": today(), "before": result["before"], "after": result["after"]}
                a.pop("tailor_failed", None)
                if a["status"] == "prepared":
                    _record_status(a, "prepared", "script", cv=result["cv"], letter=result["letter"], note="tailored (writer + reviewer)")
            else:
                a["tailor_failed"] = {"date": today(), "why": why[:500], "tries": (a.get("tailor_failed") or {}).get("tries", 0) + 1}
            save(slug, apps)
            return a
    raise SystemExit(f"{key} not tracked")


def record_dispatch(slug: str, key: str, by: str = "script") -> dict[str, Any]:
    """The send click is about to happen (or just did). Written BEFORE the outcome is known, and never removed:
    it is the record of every attempt. It uses the limits only while the result is unknown or once it is confirmed."""
    apps = load(slug)
    for a in apps:
        if a["key"] == key:
            a.setdefault("dispatches", []).append({"date": now_iso(), "by": by})
            save(slug, apps)
            return a
    raise SystemExit(f"{key} not tracked")


def dispatch_date(a: dict[str, Any]) -> str:
    """The day this application was first sent ('' if it never was): a 'submitted' entry in the history, status
    submitted, or a click whose result is not written yet. A finished attempt with no confirmation is not a send."""
    dates = [h["date"][:10] for h in a.get("history", []) if h.get("status") in COUNTS_TOWARDS_LIMIT and h.get("date")]
    if a["status"] in COUNTS_TOWARDS_LIMIT and a.get("submitted"):
        dates.append(a["submitted"])
    last = last_dispatch(a)
    if last and a["status"] == "prepared" and last >= max((h.get("date", "") for h in a.get("history", [])), default=""):
        dates.append(last[:10])                                # the click is happening now
    return min(dates, default="")


def last_dispatch(a: dict[str, Any]) -> str:
    return max((d["date"] for d in a.get("dispatches", []) if isinstance(d, dict) and d.get("date")), default="")


def unconfirmed_streak(slug: str, platform: str) -> int:
    """How many of today's latest attempts on this platform ended, one after another, without a confirmation."""
    tried = sorted((a for a in load(slug) if a.get("platform") == platform and last_dispatch(a)[:10] == today()),
                   key=last_dispatch, reverse=True)
    return next((n for n, a in enumerate(tried) if dispatch_date(a)), len(tried))


def quota(slug: str, platform: str | None = None, exclude: str | None = None) -> dict[str, Any]:
    """What is left of the limits. Only applications that were sent use them, whatever their status is now; attempts
    with no confirmation do not use them (see `attempts`). Every value here is a limit: 0 means no more sends.
    `exclude`: a job whose own dispatch is being finalised."""
    from state import load_state
    lim = load_state(slug)["limits"]
    apps = [a for a in load(slug) if a["key"] != exclude]
    sent = [(d, a) for a in apps if (d := dispatch_date(a))]
    t = today()
    week_start = (date.today() - timedelta(days=6)).isoformat()
    day = [a for d, a in sent if d == t]
    week = [a for d, a in sent if d >= week_start]
    plat = [a for a in day if platform and a.get("platform") == platform]
    return {"day_left": lim["per_day"] - len(day), "week_left": lim["per_week"] - len(week),
            "platform_left": lim["per_platform"] - len(plat) if platform else lim["per_platform"]}


def attempts(slug: str, platform: str | None = None) -> dict[str, int]:
    """Today's clicks on the send button, for information: all of them, and the jobs still without a confirmation."""
    t = today()
    tried = [a for a in load(slug) if last_dispatch(a)[:10] == t and platform in (None, a.get("platform"))]
    return {"attempts_today": sum(d["date"][:10] == t for a in tried for d in a["dispatches"]),
            "unconfirmed_today": sum(not dispatch_date(a) for a in tried)}


def sent_date(a: dict[str, Any]) -> str:
    return a.get("submitted") or next((h["date"][:10] for h in a.get("history", []) if h["status"] in SENT), "")


def stale(slug: str, days: int = NO_REPLY_DAYS, dry: bool = False) -> list[dict[str, Any]]:
    """Record no-response for old sent applications with no subsequent change of status."""
    current = date.today()
    if not 0 <= days < current.toordinal():
        raise SystemExit("--days must be a non-negative number within the calendar range")
    cutoff = current - timedelta(days=days)
    apps = load(slug)
    out = []
    for a in apps:
        if a["status"] not in SENT:
            continue
        try:
            sent = date.fromisoformat(sent_date(a))
        except ValueError:
            continue
        if sent >= cutoff:
            continue
        history = a.get("history", [])
        # Check position as well as date so a same-day change after sending still counts.
        first_sent = next((i for i, h in enumerate(history) if h["status"] in SENT), None)
        if first_sent is None:
            changed = any(h["date"][:10] >= sent.isoformat() for h in history)
        else:
            changed = any(h["status"] != history[first_sent]["status"] for h in history[first_sent + 1:])
        if changed:
            continue
        out.append({"key": a["key"], "sent": sent.isoformat(), "was": a["status"]})
        if not dry:
            _record_status(a, "no-response", "harness", note=f"no reply in {days} days (automatic)")
    if out and not dry:
        save(slug, apps)
    return out


def followups(slug: str, days: int = 10) -> list[dict[str, Any]]:
    """Sent, no answer for `days`: chase once (a short message to the recruiter or the hiring contact on LinkedIn,
    or a reply to the confirmation email); after 30 quiet days mark it no-response. Drafts only, never sent."""
    cutoff = (date.today() - timedelta(days=days)).isoformat()
    stale = (date.today() - timedelta(days=30)).isoformat()
    out = []
    for a in load(slug):
        sd = sent_date(a)
        if a["status"] in SENT and sd and sd <= cutoff:
            chased = any(h["status"] in SENT and "follow-up" in (h.get("note") or "") for h in a["history"])
            out.append({"key": a["key"], "company": a.get("company"), "title": a["title"], "sent": sd,
                        "action": "mark no-response" if sd <= stale else ("waiting (already chased)" if chased else "follow up"),
                        "draft": f"Hello, I applied for the {a['title']} role on {sd} and remain very interested. "
                                 f"Is there an update on the timeline? Happy to provide anything else you need."})
    return out


def reached_interview(app: dict[str, Any]) -> bool:
    stages = ("interview", "offer", "hired")
    return app["status"] in stages or any(h["status"] in stages for h in app.get("history", []))


SENIOR_TITLE = re.compile(r"\b(senior|snr|sr|principal|lead|manager|superintendent|head|director)\b", re.I)
ENTRY_TITLE = re.compile(r"\b(graduate|junior|trainee|intern|entry|assistant|cadet)\b", re.I)


def title_level(title: str) -> str:
    return "entry" if ENTRY_TITLE.search(title) else "senior" if SENIOR_TITLE.search(title) else "mid"


def calibrate(slug: str) -> dict[str, Any]:
    """Interview rate by fit band, track and platform, over applications with a known outcome. Advisory only:
    under ~10 outcomes the numbers mean little, and nothing here changes targets.json by itself."""
    done = [a for a in load(slug) if a["status"] in OUTCOMES or a["status"] in SENT]
    quiet_since = (date.today() - timedelta(days=NO_REPLY_DAYS)).isoformat()
    def row(group):
        got = [a for a in group if reached_interview(a)]
        known = [a for a in group if a["status"] in OUTCOMES]
        # answered = an outcome is known, or it was sent NO_REPLY_DAYS ago and nobody replied (a silent "no")
        silent = [a for a in group if a["status"] in SENT and sent_date(a) and sent_date(a) <= quiet_since]
        answered = len(known) + len(silent)
        return {"sent": len(group), "with_outcome": len(known), "answered": answered, "interviews": len(got),
                "interview_rate": round(len(got) / len(group), 2) if group else None,
                "answered_rate": round(len(got) / answered, 2) if answered else None}
    def by(fn):
        groups: dict[str, list] = {}
        for a in done:
            groups.setdefault(fn(a), []).append(a)
        return {k: row(v) for k, v in sorted(groups.items())}
    band = lambda a: "unknown" if a.get("fit") is None else f"{min(a['fit'] // 20 * 20, 80)}-{min(a['fit'] // 20 * 20, 80) + 19 if a['fit'] < 80 else 100}"
    total = row(done)
    return {"total": total, "by_fit": by(band), "by_track": by(lambda a: a.get("track") or "?"),
            "by_platform": by(lambda a: a.get("platform") or "?"),
            "by_how": by(lambda a: "auto" if any(h["status"] == "submitted" for h in a.get("history", [])) else "hand"),
            "by_documents": by(lambda a: "tailored" if any("tailored" in (h.get("note") or "") for h in a.get("history", [])) else "base"),
            "by_level": by(lambda a: title_level(a.get("title") or "")),
            "note": "fewer than 10 outcomes: too early to change the ranking" if total["answered"] < 10 else
                    "compare the interview rate across fit bands: if high-fit does not beat low-fit, the ranking needs work"}


LINKEDIN_SWEEP = 10                       # with the "account" read method: old LinkedIn ads checked per run


def sweep(slug: str, dry: bool = False) -> list[dict[str, Any]]:
    """Ads nobody has applied to yet that have since closed → status closed. Unknown answers leave the ad alone.
    With SEEK's browser read method the daily page allowance is small (and shared with the other stages), so SEEK ads
    are checked in the order least recently checked first, then highest fit; once the allowance is spent the rest are
    left unknown, which changes nothing."""
    import random, time
    import methods
    import seek_budget
    from discover import alive
    from sources import linkedin, seek
    linkedin.set_backend("guest")                             # the sweep never spends the account's pages
    few = methods.linkedin_backend(slug) == "account"         # LinkedIn limits this connection: a few guest checks per run
    seek.set_backend(methods.seek_backend(slug), slug, "sweep")   # the SEEK read method the person selected (default: API)
    browser = seek.backend() == "browser"
    since = (date.today() - timedelta(days=30)).isoformat()
    ads = [a for a in load(slug) if a["status"] in PENDING and a["date"] >= since]    # older pending ads are left as they are
    if browser or few:
        seen = seek_budget.last_checked(slug)
        ads.sort(key=lambda a: (seen.get(a["key"], ""), -(a.get("fit") or 0)))
    out = []
    asked = 0
    for a in ads:
        is_seek = a["key"].startswith("seek:")
        is_few = few and a["key"].startswith("linkedin:")
        if is_few and asked >= LINKEDIN_SWEEP:
            continue
        asked += is_few
        if browser and is_seek and not seek.ads_left():
            continue
        time.sleep(random.uniform(1.0, 2.5))
        state, _ = alive(a["key"])
        if is_few or (browser and is_seek and state is not None):
            seek_budget.mark_checked(slug, a["key"])
        if state is False:
            out.append({"key": a["key"], "title": a["title"], "company": a.get("company"), "was": a["status"]})
            if not dry:
                set_status(slug, a["key"], "closed", note="ad closed (sweep)")
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("slug")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("add")
    for k in ("key", "title", "company", "url", "platform", "track"):
        p.add_argument(f"--{k}", required=k in ("key", "title", "url", "platform"))
    p.add_argument("--location", default=""); p.add_argument("--fit", type=int); p.add_argument("--summary", default="")
    p = sub.add_parser("set"); p.add_argument("key"); p.add_argument("status", choices=STATUSES)
    for k in ("note", "cv", "letter", "summary", "reason"):
        p.add_argument(f"--{k}", default="")
    p.add_argument("--fit", type=int)
    p = sub.add_parser("list"); p.add_argument("--date"); p.add_argument("--status")
    p = sub.add_parser("quota"); p.add_argument("--platform")
    sub.add_parser("csv")
    p = sub.add_parser("followups"); p.add_argument("--days", type=int, default=10)
    sub.add_parser("calibrate")
    p = sub.add_parser("sweep"); p.add_argument("--dry", action="store_true")
    p = sub.add_parser("stale"); p.add_argument("--days", type=int, default=NO_REPLY_DAYS)
    p.add_argument("--dry", action="store_true")
    a = ap.parse_args()

    if a.cmd == "add":
        rec = {k: getattr(a, k) for k in ("key", "title", "company", "url", "platform", "track", "location", "fit", "summary")}
        print(json.dumps(add(a.slug, rec), ensure_ascii=False))
    elif a.cmd == "set":
        r = set_status(a.slug, a.key, a.status, note=a.note, cv=a.cv, letter=a.letter, summary=a.summary,
                       reason=a.reason, fit=a.fit)
        print(f"{r['key']} → {r['status']}")
    elif a.cmd == "list":
        for x in load(a.slug):
            if (a.date and x["date"] != a.date) or (a.status and x["status"] != a.status):
                continue
            print(f"{x['date']}  {x['status']:13} {x['platform']:8} {x.get('company') or '':30.30} {x['title']:45.45} {x['url']}")
    elif a.cmd == "quota":
        print(json.dumps(quota(a.slug, a.platform) | attempts(a.slug, a.platform)))
    elif a.cmd == "followups":
        print(json.dumps(followups(a.slug, a.days), ensure_ascii=False, indent=2))
    elif a.cmd == "calibrate":
        print(json.dumps(calibrate(a.slug), ensure_ascii=False, indent=2))
    elif a.cmd == "sweep":
        print(json.dumps(sweep(a.slug, a.dry), ensure_ascii=False, indent=2))
    elif a.cmd == "stale":
        print(json.dumps(stale(a.slug, a.days, a.dry), ensure_ascii=False, indent=2))
    else:
        out = cand_dir(a.slug) / "tracker.csv"
        cols = ["date", "status", "platform", "company", "title", "track", "fit", "url", "submitted", "summary", "reason"]
        with out.open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore"); w.writeheader(); w.writerows(load(a.slug))
        print(out)


if __name__ == "__main__":
    main()
