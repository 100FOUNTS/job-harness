"""Read shortlisted contacts and prepare Australian English enquiry drafts. Never sends mail."""
from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
from datetime import date
from pathlib import Path

from adcontacts import extract_from_job
from common import cand_dir, load_intake, read_json
from jobdb import connect
from lint import text_issues
from answer import main_cv
from panel_review import pkg_root
from prepare import safe
from state import load_state, valid_reachout_limit
from visits import _flock, _write, ckey


def shortlisted(slug: str, key: str | None = None) -> list[dict]:
    if not (cand_dir(slug) / "jobs.db").is_file():
        return []
    sql = "SELECT key, company, title, description, teaser, url FROM jobs WHERE verdict='shortlisted'"
    with connect(slug, readonly=True) as db:
        if key is not None:
            return [dict(row) for row in db.execute(sql + " AND key=?", (key,))]
        return [dict(row) for row in db.execute(sql + " ORDER BY company COLLATE NOCASE, key")]


def contacts(slug: str, key: str | None = None) -> list[dict]:
    groups = {}
    for job in shortlisted(slug, key):
        found = extract_from_job(job)
        if found:
            company = job["company"] or ""
            group = groups.setdefault(ckey(company), {"company": company, "contacts": []})
            group["contacts"].extend(found)
    return list(groups.values())


def recipient(job: dict, contact: str | None) -> str:
    emails = [c for c in extract_from_job(job) if c["kind"] == "email"]
    for item in sorted(emails, key=lambda c: c["generic"]):
        if contact is None or item["value"] == contact.lower():
            # Extraction normalises case. Restore the literal spelling from the evidence.
            match = re.search(re.escape(item["value"]), item["quote"], re.I | re.ASCII)
            if match and any(match[0] in (job[field] or "") for field in ("description", "teaser")):
                return match[0]
    raise ValueError("No matching published email in this shortlisted ad.")


def message(slug: str, job: dict, email: str) -> str:
    # Only a profile name and the advertised role. No free-form ad text, claims or attachments.
    name = main_cv(slug).get("name")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("A name in the master CV is required.")
    name = name.strip()
    intake_name = (load_intake(slug).get("name") or "").strip()
    if intake_name and intake_name != name:
        print("Warning: intake name differs from the master CV. Using the CV name.", file=sys.stderr)
    title = (job["title"] or "").split(" | ")[0].strip()
    if not title or any(len(s.splitlines()) != 1 or "@" in s for s in (title, name)):
        raise ValueError("A single-line profile name and job title are required.")
    text = (f"To: {email}\nSubject: Enquiry about {title}\n\n"
            "Hello hiring team,\n\n"
            "I saw your advertisement and would like to express my interest in the role. "
            "Would you welcome a CV for this position or similar opportunities on your team? "
            "Please let me know the best way to apply.\n\n"
            f"Thank you for your time.\n\nKind regards,\n{name}\n")
    issues = text_issues(slug, text)
    if re.search(r"\b(?:visas?|residency|sponsor\w*|work(?:ing)?[-\s]*(?:rights?|entitlements?|permits?|authori[sz]ation)|"
                 r"(?:rights?|permission|entitled|permitted|eligibility|eligible|authori[sz]ed)[-\s]+to[-\s]+work|attach\w*|enclos\w*)\b", text, re.I):
        issues.append("restricted topic or attachment reference")
    if len(text.split()) > 150:
        issues.append("over 150 words")
    if issues:
        raise ValueError(", ".join(issues))
    return text


def draft(slug: str, key: str, contact: str | None = None, today: date | None = None) -> Path:
    jobs = shortlisted(slug, key)
    if not jobs or not ckey(jobs[0]["company"] or ""):
        raise ValueError("A shortlisted ad with an employer is required.")
    job = jobs[0]
    email = recipient(job, contact)
    text = message(slug, job, email)
    today = today or date.today()
    employer = ckey(job["company"])
    limit = load_state(slug).get("limits", {}).get("reachout_per_week", 5)
    if not valid_reachout_limit(limit):
        raise ValueError("reachout_per_week must be an integer between 1 and 20.")
    # Keep a single ledger across daily packages. Deleting a draft never frees quota.
    root = pkg_root(slug) / "followups" / "reachouts"
    ledger = root / "ledger.json"
    with _flock(root / ".lock"):
        rows = read_json(ledger, [])
        if not isinstance(rows, list):
            raise ValueError("Invalid reachout ledger.")
        weekly = 0
        for row in rows:
            if not isinstance(row, dict) or not row.get("employer") or not isinstance(row.get("date"), str):
                raise ValueError("Invalid reachout ledger entry.")
            age = (today - date.fromisoformat(row["date"])).days
            if age < 30 and row["employer"] == employer:
                raise ValueError("Already drafted for this employer within 30 days.")
            weekly += age < 7
        if weekly >= limit:
            raise ValueError("Reach-out limit for the last 7 days reached.")
        path = root / f"{today}_{safe(employer)}_{len(rows) + 1}.md"
        record = {"date": today.isoformat(), "employer": employer, "key": key,
                  "email": email, "file": path.name}
        if path.exists():
            raise ValueError("Draft path already exists.")
        # Publish only after the complete message and quota reservation are on disk.
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            staged = Path(tmp) / "draft"
            staged.write_text(text, encoding="utf-8")
            _write(ledger, rows + [record])
            try:
                staged.replace(path)
            except OSError:
                _write(ledger, rows)
                raise
        return path


def main() -> None:
    parser = argparse.ArgumentParser(prog="job")
    commands = parser.add_subparsers(dest="command", required=True)
    for cmd in ("contacts", "reachout"):
        sub = commands.add_parser(cmd)
        sub.add_argument("slug")
        sub.add_argument("--job", required=cmd == "reachout")
        if cmd == "contacts":
            sub.add_argument("--json", action="store_true")
        else:
            sub.add_argument("--contact")
    args = parser.parse_args()
    try:
        if args.command == "reachout":
            print("Draft only. Review and send yourself:", draft(args.slug, args.job, args.contact))
            return
        groups = contacts(args.slug, args.job)
        if args.json:
            print(json.dumps(groups, ensure_ascii=False, indent=2))
            return
        for group in groups:
            print(group["company"] or "(unknown employer)")
            for c in group["contacts"]:
                label = " (generic inbox)" if c["generic"] else ""
                print(f"  {c['kind']}: {c['value']}{label} [{c['key']}] {c['url']}\n    {c['quote']}")
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
