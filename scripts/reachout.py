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
from common import load_intake, read_json
from jobdb import shortlisted
from lint import text_issues
from answer import main_cv
import network
from panel_review import pkg_root
from prepare import safe
from state import load_state, valid_reachout_limit
from visits import _flock, _write, ckey


def contacts(slug: str, key: str | None = None) -> list[dict]:
    groups = {}
    connections = network.by_company(slug)
    for job in shortlisted(slug, key):
        found = extract_from_job(job)
        company = job["company"] or ""
        employer = ckey(company)
        people = connections.get(employer)
        if found or people:
            if employer not in groups:
                groups[employer] = {"company": company, "contacts": []}
                if people:
                    groups[employer]["connections"] = network.display_connections(people)
            group = groups[employer]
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


def message(slug: str, job: dict, to: str, *, first_name: str | None = None) -> str:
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
    greeting = "hiring team"
    introduction = "I saw your advertisement"
    if first_name is not None:
        if not first_name or any(len(s.splitlines()) != 1 for s in (to, first_name)):
            raise ValueError("A single-line connection name and first name are required.")
        greeting = first_name
        introduction = "I noticed we are connected on LinkedIn. I saw the advertisement"
    text = (f"To: {to}\nSubject: Enquiry about {title}\n\n"
            f"Hello {greeting},\n\n"
            f"{introduction} and would like to express my interest in the role. "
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


def draft(slug: str, key: str, contact: str | None = None, today: date | None = None,
          *, to_connection: str | None = None) -> Path:
    jobs = shortlisted(slug, key)
    if not jobs or not ckey(jobs[0]["company"] or ""):
        raise ValueError("A shortlisted ad with an employer is required.")
    job = jobs[0]
    employer = ckey(job["company"])
    if to_connection is None:
        email = recipient(job, contact)
        text = message(slug, job, email)
        recipient_record = {"email": email}
    else:
        if contact is not None:
            raise ValueError("Choose one reach-out recipient.")
        name = " ".join(to_connection.split()).casefold()
        matches = [person for person in network.at_employer(slug, job["company"])
                   if person["name"].casefold() == name]
        if not matches:
            raise ValueError("No matching LinkedIn connection at this employer.")
        if len(matches) > 1:
            raise ValueError("More than one LinkedIn connection has that name at this employer.")
        connection = matches[0]
        text = message(slug, job, connection["name"], first_name=connection["first_name"])
        recipient_record = {"connection": connection["name"]}
    today = today or date.today()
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
                  **recipient_record, "file": path.name}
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
            recipients = sub.add_mutually_exclusive_group()
            recipients.add_argument("--contact")
            recipients.add_argument("--to-connection")
    args = parser.parse_args()
    try:
        if args.command == "reachout":
            path = draft(args.slug, args.job, args.contact, to_connection=args.to_connection)
            print("Draft only. Review and send yourself:", path)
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
            if group.get("connections"):
                print(f"  {network.PEOPLE_HEADING}")
                network.print_connections(group["connections"])
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
