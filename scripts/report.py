"""Daily summary: what was applied to (company, role, link, CV, fit, summary) and what needs a person.

  job report <slug> [--date YYYY-MM-DD] [--notify]
  → data/<date>/report.md  (+ desktop notification with --notify)
"""
from __future__ import annotations

import argparse
import re

import osutil
from common import cand_dir, read_json, run_dir, today
from discover import search_line
from followup import line as followup_line
from gaps import report_lines as gaps_lines
from state import load_state
from tracker import calibrate, followups, load, quota

LABEL = {"submitted": "✅ Submitted", "dry-run": "🧪 Filled, not sent (dry-run)", "manual-review": "✋ Needs a person",
         "prepared": "📝 Ready for the person to apply (open link → Apply → upload CV + letter)", "skipped": "⏭️ Skipped", "failed": "❌ Failed", "shortlisted": "🔎 Shortlisted",
         "applied": "📨 Applied by the person", "closed": "🚫 Ad closed before applying", "interview": "🗣️ Interview",
         "offer": "🎉 Offer", "hired": "🏁 Hired", "rejected": "✖️ Rejected", "no-response": "🔇 No response", "withdrawn": "↩️ Withdrawn"}


def login_streak(slug: str, day: str) -> int:
    """Days in a row, up to `day`, on which the scripted apply stopped because the SEEK session was gone."""
    from datetime import date, timedelta
    d, n = date.fromisoformat(day), 0
    while n < 60:
        p = cand_dir(slug) / "data" / d.isoformat() / "apply.json"
        res = read_json(p, {"results": []})["results"] if p.exists() else None
        if not res or not any(r.get("outcome") == "needs-login" for r in res):
            return n
        n, d = n + 1, d - timedelta(days=1)
    return n


def login_alert(slug: str, day: str) -> str:
    n = login_streak(slug, day)
    if not n:
        return ""
    when = "today" if n == 1 else f"{n} days in a row"
    return (f"🚨 SEEK session lost ({when}): nothing was sent. Run `job apply {slug} login seek`, log in to SEEK, "
            "then close that window.")


def build(slug: str, day: str) -> str:
    from collections import Counter
    from alerts import BOARDS
    from jobdb import PENDING_ALERT, pending_alerts

    st = load_state(slug)
    apps = [a for a in load(slug) if a["date"] == day or a.get("submitted") == day
            or a.get("method") == "indeed-apply" and a["status"] == "dry-run" and a["history"][-1]["date"][:10] == day
            or any(h["date"][:10] == day and h["status"] in ("closed", "interview", "offer", "hired", "rejected") for h in a["history"])]
    sl = read_json(run_dir(slug, day) / "shortlist.json", {"shortlist": [], "rejected": []})
    jobs = read_json(run_dir(slug, day) / "jobs.json", {"new_jobs": [], "errors": []})
    lines = [f"# Daily report: {slug}, {day}", "",
             f"**Mode:** {st['mode']}  ·  **New jobs found:** {len(jobs['new_jobs'])}  ·  **Shortlisted:** {len(sl['shortlist'])}"
             f"  ·  **Pre-filter rejected:** {len(sl['rejected'])}", ""]
    if (alert := login_alert(slug, day)):
        lines[2:2] = [f"## {alert}", ""]
    counts = Counter(j["email_board"] for j in jobs["new_jobs"] if j.get("email_board"))
    alerts = read_json(run_dir(slug, day) / "alerts.json", {})
    if counts or alerts:
        lines += ["## Email alerts", ""]
        lines += [f"- {BOARDS[board][0]}: {count} new" for board, count in sorted(counts.items())]
        if alerts:
            duplicates, non_alerts = alerts["duplicates"], alerts["messages"].get("non-alert", 0)
            lines.append(f"- {alerts['parsed']} extracted · {duplicates} duplicate{'s' if duplicates != 1 else ''}"
                         f" · {non_alerts} non-alert email{'s' if non_alerts != 1 else ''}")
            if unresolved := alerts["messages"].get("unresolved"):
                lines.append(f"- {unresolved} alert email{'s' if unresolved != 1 else ''} had no readable ads")
        lines.append("")
    pending = pending_alerts(slug, grouped=True)
    dropped = sl.get("pending_description_dropped", 0)
    if pending or dropped:
        lines += [f"## {PENDING_ALERT} ({len(pending)})", ""]
        if dropped:
            lines += [f"{dropped} older pending alert {'entry' if dropped == 1 else 'entries'} omitted to limit manual review.", ""]
        if pending:
            lines += [f"Save the full ad with `job alerts {slug} describe <key> --file <text-file>`, then run `job triage {slug}`.", ""]
        for j in pending:
            title = re.sub(r"([\\\[\]])", r"\\\1", j["title"])
            count = f" · ×{j['count']}" if j["count"] > 1 else ""
            lines.append(f"- [{title}](<{j['url']}>) · {j['company']} · `{j['key']}`{count}")
            if j["teaser"]:
                lines.append(f"  {j['teaser']}")
        lines.append("")
    order = ["offer", "interview", "submitted", "applied", "dry-run", "manual-review", "prepared", "closed", "rejected",
             "failed", "skipped", "shortlisted"]
    for s in order:
        group = [a for a in apps if a["status"] == s]
        if not group:
            continue
        lines += [f"## {LABEL[s]} ({len(group)})", "", "| Company | Role | Platform | Fit | Summary | Link |", "|---|---|---|---|---|---|"]
        for a in group:
            if s == "dry-run" and a.get("method") == "indeed-apply":
                summ = "Ready to submit in Indeed. Review in your browser."
            else:
                summ = (a.get("summary") or a.get("reason") or "").replace("|", "/")
            lines.append(f"| {a.get('company') or ''} | {a['title']} | {a['platform']} | {a.get('fit') or ''} | {summ} | [open]({a['url']}) |")
        lines.append("")
        lines += [f"- ⚠️ **Red flags, {a.get('company') or a['title']}:** " + "; ".join(a["red_flags"]) for a in group if a.get("red_flags")]
        lines += [""] if any(a.get("red_flags") for a in group) else []
    due = [f for f in followups(slug) if f["action"] != "waiting (already chased)"]
    if due:
        lines += [f"## 📬 Follow-ups due ({len(due)})", "", "| Company | Role | Sent | Action |", "|---|---|---|---|"]
        lines += [f"| {f['company'] or ''} | {f['title']} | {f['sent']} | {f['action']} |" for f in due] + [""]
    if (fu := followup_line(slug)):
        lines += [f"**📬 {fu}**", ""]
    cal = calibrate(slug)["total"]
    if cal["with_outcome"]:
        lines += [f"**Outcomes so far:** {cal['interviews']} interviews from {cal['sent']} sent "
                  f"({cal['with_outcome']} with a known result) · `job track {slug} calibrate`", ""]
    lines += gaps_lines(slug, day)
    try:
        from datetime import date
        from nearmiss import summary_lines
        if date.fromisoformat(day).weekday() == 0 and (near := summary_lines(slug)):
            lines += ["## Near misses (weekly)", ""] + near + [""]
    except Exception:                              # optional weekly advice must never break the report
        pass
    q = quota(slug)
    lines += [f"**Remaining today:** {q['day_left']} · **this week:** {q['week_left']}", ""]
    if jobs.get("searches"):
        lines += ["## Discovery searches", ""]
        lines += [f"- {search_line(row)}" for row in jobs["searches"]]
        lines += [f"- {note}" for note in jobs.get("notes", [])] + [""]
    elif jobs.get("errors"):
        lines += ["**Discovery errors:** " + "; ".join(jobs["errors"]), ""]
    for platform in jobs.get("blocked_platforms", []):
        name = {"seek": "SEEK", "linkedin": "LinkedIn"}.get(platform, platform)
        lines += [f"**{name} blocked every search.** Use {name} email alerts and reduce request volume.", ""]
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__); ap.add_argument("slug"); ap.add_argument("--date")
    ap.add_argument("--notify", action="store_true")
    a = ap.parse_args()
    day = a.date or today()
    md = build(a.slug, day)
    p = run_dir(a.slug, day) / "report.md"
    p.write_text(md, encoding="utf-8")
    print(p)
    if a.notify:
        apps = [x for x in load(a.slug) if x["date"] == day]
        msg = f"{sum(x['status'] == 'submitted' for x in apps)} sent · {sum(x['status'] == 'dry-run' for x in apps)} dry-run · " \
              f"{sum(x['status'] == 'manual-review' for x in apps)} need you"
        osutil.notify(f"Job harness: {a.slug}", login_alert(a.slug, day) or msg)


if __name__ == "__main__":
    main()
