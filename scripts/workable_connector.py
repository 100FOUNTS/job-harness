"""Review JSON brought from the person's Jobs by Workable connector. No network or writes."""
from __future__ import annotations

import argparse
from datetime import date, datetime
from hashlib import sha256
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from addlink import AdError, link_key, normalise_url
from blocklist import normalise as company_key
from candidate_profile import cv_json_path
from common import cand_dir, list_candidates, read_json
from guard import clean
import inbox
import methods
import tracker

MAX_BYTES = 200_000
SOURCE = inbox.WORKABLE_EVIDENCE
WRAPPERS = ("data", "result", "results")
STATUS_GROUPS = {
    "applied": ("applied", "submitted", "application received", "received", "new", "in review", "under review", "in progress"),
    "interview": ("interview", "interviewing", "interview scheduled", "phone screen", "phone interview", "technical interview"),
    "offer": ("offer", "offer made", "offer extended", "offered"),
    "hired": ("hired",),
    "rejected": ("rejected", "declined by employer", "not selected", "not moving forward", "disqualified", "unsuccessful"),
    "withdrawn": ("withdrawn", "application withdrawn", "withdrawn by candidate"),
}
STATUSES = {alias: status for status, aliases in STATUS_GROUPS.items() for alias in aliases}


def bounded_json(payload):
    """Accept a decoded JSON value or JSON text, with the same UTF-8 byte cap as the CLI."""
    try:
        raw = payload if isinstance(payload, (str, bytes)) else json.dumps(payload, ensure_ascii=False, allow_nan=False,
                                                                          separators=(",", ":"))
        if len(raw) > MAX_BYTES or isinstance(raw, str) and len(raw.encode("utf-8")) > MAX_BYTES:
            raise ValueError(f"Connector JSON exceeds {MAX_BYTES} bytes")
        return json.loads(raw.decode("utf-8-sig") if isinstance(raw, bytes) else raw)
    except (UnicodeError, RecursionError) as exc:
        raise ValueError("Expected UTF-8 JSON with supported nesting") from exc


def key(value):
    return re.sub(r"[\W_]+", "", value.casefold())


def fields(value):
    return {key(k): v for k, v in value.items()} if isinstance(value, dict) else {}


def field(row, *names):
    return next((row[name] for name in names if row.get(name) not in (None, "", [], {})), None)


def plain(value):
    if isinstance(value, dict):
        value = field(fields(value), "name", "label", "displayname", "formatted", "title", "value")
    if not isinstance(value, str):
        return ""
    value = re.sub(r"!?\[([^\]\n]+)\](?:\([^\n)]*\)|\[[^\]\n]*\])", r"\1", value)
    value = re.sub(r"(?m)^\s*(?:```[^\n]*$|#{1,6}\s+|[-+*>]\s+|\d+[.)]\s+)", "", value)
    for _ in range(2):
        value = re.sub(r"(`+|\*{1,3}|(?<!\w)_{1,3}|~~)([^\n]+?)\1", r"\2", value)
    return re.sub(r"[\x00-\x1f\x7f-\x9f]", "", clean(value)[0])


def unwrap(payload, names, expected):
    value = bounded_json(payload)
    while isinstance(value, dict):
        row = fields(value)
        nested = next((row[n] for n in names + WRAPPERS if isinstance(row.get(n), (dict, list))), None)
        if nested is None:
            break
        value = nested
    if not isinstance(value, expected):
        shape = "profile object" if expected is dict else "applications list"
        raise ValueError(f"Expected a Workable {shape} (directly or in a connector response)")
    return value


def sequence(value):
    return value if isinstance(value, list) else [value] if value else []


def profile_items(row, *names):
    return [text for item in sequence(field(row, *names)) if (text := plain(item))]


def timeline(row):
    start = plain(field(row, "startdate", "start", "from"))
    end = plain(field(row, "enddate", "end", "to"))
    if row.get("current") is True or row.get("ispresent") is True or row.get("iscurrent") is True:
        end = "Present"
    return plain(field(row, "dates", "daterange", "period")) or " – ".join(filter(None, (start, end)))


def normalise_profile(value, *, master=False):
    row = fields(value)
    profile = {
        "name": plain(field(row, "name", "fullname", "candidatename")) or " ".join(filter(None, (
            plain(row.get("firstname")), plain(row.get("lastname"))))),
        "headline": plain(field(row, "headline", "title", "profession", "jobtitle", "currenttitle")),
        "summary": plain(field(row, "summary", "about", "aboutme", "bio", "professionalsummary")),
        "skills": [], "experience": [], "education": [],
        "certificates": profile_items(row, "certificates", "certifications") + profile_items(row, "licences", "licenses"),
    }
    for item in sequence(field(row, "skills", "skillset", "competencies", "technicalskills")):
        if master and isinstance(item, list):  # master CV skill groups are [heading, comma-separated skills]
            item = item[1] if len(item) > 1 else ""
        if isinstance(item, str):
            profile["skills"].extend(text for s in re.split(r"[,;\n]", item) if (text := plain(s)))
        elif text := plain(item):
            profile["skills"].append(text)
    experience = sequence(field(row, "experience", "experiences", "workexperience", "employmenthistory", "employment"))
    if master:
        experience = experience + sequence(row.get("otheremployment"))
    for item in experience:
        entry = fields(item)
        role = plain(field(entry, "role", "title", "jobtitle", "position", "positiontitle")) or plain(item)
        employer = plain(field(entry, "org", "organisation", "organization", "company", "companyname", "employer"))
        if role or employer:
            profile["experience"].append({"role": role, "employer": employer, "dates": timeline(entry)})
    for item in sequence(field(row, "education", "educations", "educationhistory", "qualifications")):
        entry = fields(item)
        if isinstance(item, list):  # master CV education is [qualification, institution and date]
            name = plain(item[0]) if item else ""
            detail = plain(item[1]) if len(item) > 1 else ""
        else:
            name = plain(field(entry, "degree", "qualification", "title", "name")) or plain(item)
            school = plain(field(entry, "school", "institution", "university", "schoolname", "institutionname"))
            year = field(entry, "year", "graduationyear")
            year = str(year) if type(year) is int else plain(year)
            detail = ", ".join(filter(None, (school, timeline(entry) or year)))
        if name or detail:
            profile["education"].append({"qualification": name, "details": detail})
    return profile


def words(value):
    return " ".join(re.findall(r"[^\W_]+", value.casefold()))


def title_key(value):
    return " ".join(re.findall(r"[^\W_]+[+#]*", value.casefold()))


def compare_items(master, remote, columns):
    def identity(item):
        # Keep punctuation meaningful for titles and skills such as C++ and C#.
        return tuple(title_key(item[c]) for c in columns) if columns else item.casefold()

    remaining = list(remote)
    pairs = []
    missing = []
    for cv in master:
        match = next((item for item in remaining if identity(item) == identity(cv)), None)
        if match is None:
            missing.append(cv)
        else:
            remaining.remove(match)
            pairs.append((cv, match))
    if columns == ("role", "employer"):
        # Pair a probable correction only when the role or employer is unique on both sides.
        for column in columns:
            for cv in list(missing):
                value = title_key(cv[column])
                if not value or sum(title_key(item[column]) == value for item in master) != 1:
                    continue
                matches = [item for item in remaining if title_key(item[column]) == value]
                if len(matches) == 1:
                    missing.remove(cv)
                    remaining.remove(matches[0])
                    pairs.append((cv, matches[0]))
    changed = [(cv, item) for cv, item in pairs if columns and
               any(title_key(cv[f]) != title_key(item[f]) for f in cv)]
    return missing, changed, remaining


def compare(master, profile):
    gaps, differences, workable_only = [], [], []
    for name in ("name", "headline", "summary"):
        cv, remote = master[name], profile[name]
        if cv and not remote:
            gaps.append({"field": name, "cv": cv})
        elif remote and not cv:
            workable_only.append({"field": name, "workable": remote})
        elif cv.casefold() != remote.casefold():
            differences.append({"field": name, "cv": cv, "workable": remote})

    for name, columns in (("skills", ()), ("certificates", ()), ("education", ("qualification",)),
                          ("experience", ("role", "employer"))):
        missing, changed, remaining = compare_items(master[name], profile[name], columns)
        gaps.extend({"field": name, "cv": cv} for cv in missing)
        differences.extend({"field": name, "cv": cv, "workable": item} for cv, item in changed)
        workable_only.extend({"field": name, "workable": item} for item in remaining)
    return {"gaps": gaps, "differences": differences, "workable_only": workable_only}


def review_profile(slug, payload):
    profile = normalise_profile(unwrap(payload, ("profile", "candidateprofile", "candidate"), dict))
    if not any(profile.values()):
        raise ValueError("No recognised Workable profile fields")
    base = candidate_dir(slug, "profile")
    tracks = read_json(base / "targets.json", {}).get("tracks") or []
    paths = dict.fromkeys(cv_json_path(t) for t in tracks)
    if not paths:
        paths = dict.fromkeys(str(path.relative_to(base)) for path in sorted((base / "docs").glob("cv_*.json")))
    reviews, unavailable = [], []
    for rel in paths:
        path = (base / rel).resolve()
        if base not in path.parents or path.suffix != ".json" or not path.is_file():
            unavailable.append(rel)
            continue
        try:
            master = normalise_profile(read_json(path), master=True)
        except (ValueError, OSError):
            unavailable.append(rel)
            continue
        if any(master.values()):
            reviews.append({"cv_file": rel, **compare(master, profile)})
        else:
            unavailable.append(rel)
    note = ("Check whether the connector response was complete and confirm exact profile edits with the person."
            if reviews else "No readable master CV JSON was found for comparison.")
    return {"source": SOURCE, "reviews": reviews, "unavailable_cvs": unavailable, "note": note}


def job_url(value):
    if isinstance(value, str):
        link = re.fullmatch(r"\s*(?:\[[^\]\n]*\]\((https?://[^\s)]+)\)|<(https?://[^\s>]+)>)\s*", value, re.I)
        if link:
            value = link.group(1) or link.group(2)
    url = plain(value)
    try:
        parsed = urlsplit(url)
        if parsed.scheme in ("http", "https") and not parsed.username and not parsed.password and not re.search(r'[\s<>"\\]', url):
            return normalise_url(url)
    except (AdError, ValueError):
        pass
    return ""


def normalise_application(value):
    row = fields(value)
    job = fields(field(row, "job", "posting", "jobposting", "position"))
    company_fields = ("company", "companyname", "employer", "organisation", "organization")
    company = plain(field(row, *company_fields)) or plain(field(job, *company_fields))
    title = plain(field(row, "jobtitle", "positiontitle", "title", "role") or field(job, "title", "jobtitle", "name"))
    if not title:
        raise ValueError("Missing job title")
    status = plain(field(row, "status", "applicationstatus", "state"))
    stage = plain(field(row, "stage", "currentstage", "stagename", "applicationstage"))
    mapped = {s for text in (status, stage) if (s := STATUSES.get(words(text)))}
    outcomes = mapped - {"applied"}
    applied = plain(field(row, "applieddate", "appliedat", "appliedon", "dateapplied", "applicationdate",
                          "submittedat", "submittedon", "submitteddate", "datesubmitted"))
    if applied:
        try:
            applied = date.fromisoformat(applied).isoformat()
        except ValueError:
            try:
                applied = datetime.fromisoformat(applied.replace("Z", "+00:00")).date().isoformat()
            except ValueError:
                raise ValueError("Applied date is not an ISO date or timestamp") from None
        if applied > date.today().isoformat():
            raise ValueError("Applied date is in the future")
    raw_url = (field(row, "joburl", "joblink", "postingurl") or field(job, "joburl", "url", "link", "applyurl", "shortlink")
               or field(row, "url", "link", "applyurl"))
    jid = field(row, "jobid", "shortcode") or field(job, "shortcode", "id", "jobid")
    jid = str(jid) if type(jid) in (str, int) else ""
    tracker_key = f"workable:{jid}" if re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9._-]{0,199}", jid) else ""
    url = job_url(raw_url)
    return {"company": company, "title": title, "stage": stage, "status_label": status, "applied_date": applied, "url": url,
            "job_key": tracker_key, "status": next(iter(outcomes or mapped), "") if len(outcomes) <= 1 else "",
            "warning": "Conflicting Workable status and stage" if len(outcomes) > 1 else
                       "Invalid job URL" if raw_url and not url else ""}


def match_application(row, tracked):
    # A job ID or URL identifies the vacancy. For a text match use the whole employer name and role.
    strong = [a for a in tracked if (row["job_key"] and a["key"] == row["job_key"]) or
              (row["url"] and job_url(a.get("url")) == row["url"])]
    possible = strong or [a for a in tracked if row["company"] and company_key(a.get("company") or "") == company_key(row["company"])
                          and title_key(a.get("title") or "") == title_key(row["title"])]
    applied = row["applied_date"]
    if applied:
        dated = [a for a in possible if tracker.sent_date(a) == applied]
        if dated:
            possible = dated
        elif possible and all(tracker.sent_date(a) for a in possible):
            return possible, "Workable and tracker applied dates differ"
    return possible, "" if len(possible) <= 1 else "More than one tracker match"


def candidate_dir(slug, capability):
    if slug not in list_candidates():
        raise ValueError("Unknown candidate")
    method = next(row for row in methods.effective(slug, capability) if row["platform"] == "workable")
    if not method["enabled"]:
        raise ValueError(f"Workable {capability} connector is disabled in methods.json")
    return cand_dir(slug).resolve()


def proposal(row, key):
    applied = row["applied_date"]
    stage = " / ".join(dict.fromkeys(filter(None, (row["status_label"], row["stage"]))))
    proof = "\n".join((key, row["status"], applied))
    return {"key": key, "status": row["status"], "note": f"Workable applied date: {applied}" if applied else "",
            "evidence": {"source": SOURCE, "from": SOURCE, "date": date.today().isoformat(),
                         "message_id": "workable:" + sha256(proof.encode("utf-8")).hexdigest(),
                         "subject": "Application status", "quote": stage[:inbox.QUOTE_MAX]}}


def review_applications(slug, payload):
    items = unwrap(payload, ("applications", "jobapplications", "myapplications", "items"), list)
    candidate_dir(slug, "applications")
    tracked = tracker.load(slug)
    additions, needs_review, unchanged = [], [], []
    matched = {}
    seen_additions = set()
    for n, item in enumerate(items, 1):
        try:
            row = normalise_application(item) | {"row": n}
        except ValueError as exc:
            needs_review.append({"row": n, "reason": str(exc)})
            continue
        matches, warning = match_application(row, tracked)
        if warning or row["warning"]:
            needs_review.append(row | {"reason": warning or row["warning"], "matches": [a["key"] for a in matches]})
        elif matches:
            app = matches[0]
            matched.setdefault(app["key"], (app, []))[1].append(row)
        else:
            new_key = row["job_key"] or (link_key(row["url"]) if row["url"] else "")
            identity = new_key or (company_key(row["company"]), title_key(row["title"]), row["applied_date"])
            if identity not in seen_additions:
                additions.append(row | {"key": new_key, "platform": "workable", "evidence": SOURCE,
                                        "question": "Found in Workable, add to tracker?"})
                seen_additions.add(identity)

    proposals = []
    for app, rows in matched.values():
        row = rows[0] | {"key": app["key"], "current": app["status"]}
        status = row["status"]
        if len({r["status"] for r in rows}) > 1:
            needs_review.append(row | {"reason": "Conflicting Workable rows for the same tracker entry",
                                       "rows": [r["row"] for r in rows]})
        elif status == app["status"] or (status == "applied" and app["status"] in tracker.SENT):
            unchanged.append(row)
        elif status in inbox.PROPOSABLE:
            proposals.append(proposal(row, app["key"]))
        else:
            reason = "Confirm whether to record as applied" if status == "applied" else "Unrecognised Workable status or stage"
            needs_review.append(row | {"reason": reason})
    return {"source": SOURCE, "proposals": proposals, "validation": inbox.validate(slug, proposals),
            "additions": additions, "needs_review": needs_review, "unchanged": unchanged}


def show_applications(result):
    print(inbox.table(result["validation"]))
    for row in result["additions"]:
        stage = row["stage"] or row["status_label"] or "status unavailable"
        print(f"{row['question']} {row['company']} — {row['title']} ({stage}, {row['applied_date'] or 'date unavailable'})")
        if row["url"]:
            print(f"     {row['url']}")
    for row in result["needs_review"]:
        print(f"Review row {row['row']} {row.get('title', '')}: {row['reason']}")
    if result["unchanged"]:
        print(f"{len(result['unchanged'])} already recorded at the same status.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("slug")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("profile", "applications"):
        command = sub.add_parser(name)
        command.add_argument("--file", type=Path, required=True)
        command.add_argument("--json", action="store_true", help="print the full JSON review")
    args = parser.parse_args()
    try:
        with args.file.open("rb") as file:
            raw = file.read(MAX_BYTES + 1)
        if args.command == "profile":
            print(json.dumps(review_profile(args.slug, raw), ensure_ascii=False, indent=2))
        else:
            result = review_applications(args.slug, raw)
            if args.json:
                print(json.dumps(result, ensure_ascii=False, indent=2))
            else:
                show_applications(result)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
