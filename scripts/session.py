"""Compare a saved browser page with the candidate's searches or primary master CV."""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from common import cand_dir, read_json
from panel_review import master_cv
from search_plan import plan_searches
from session_pages import clean, key, parse_page
from sources import linkedin, seek
from triage import prx

LOCATION_KEYS = {"seek": "where", "linkedin": "location"}
DEFAULT_LOCATIONS = {"seek": seek.DEFAULT_LOCATION, "linkedin": linkedin.DEFAULT_LOCATION}
STATES = {
    "australian capital territory": "act", "new south wales": "nsw", "northern territory": "nt",
    "queensland": "qld", "south australia": "sa", "tasmania": "tas", "victoria": "vic", "western australia": "wa",
}
STATUS = {
    "not_logged_in": "not logged in",
    "challenge": "Login verification or browser challenge. Ask the person to handle it in Chrome.",
    "unsupported": "Indeed capture support is limited to detecting a logged-out page.",
    "wrong_page": "This capture is from a different page.",
}


def location_key(value):
    value = " ".join(re.sub(r",\s*australia$", "", key(value)).replace(",", " ").split())
    for name, code in STATES.items():
        value = re.sub(rf"\b{name}\b(?: {code}\b)?", code, value)
    return value


def search_key(search, platform, *, target=False):
    location = search.get(LOCATION_KEYS[platform], search.get("location") or search.get("where"))
    if target and location is None:
        location = DEFAULT_LOCATIONS[platform]
    return key(search.get("keywords") or search.get("what")), location_key(location)


def compare_alerts(parsed, targets):
    platform = parsed["platform"]
    tracks = [t for t in targets.get("tracks", []) if t.get("id")]
    searches = {}
    for track in tracks:
        for search in track.get("searches", []):
            if search.get("platform") == platform:
                searches.setdefault(search_key(search, platform, target=True), (track["id"], search))
    for search in plan_searches(targets):
        if search.get("platform") == platform:
            searches.setdefault(search_key(search, platform, target=True), (search["tracks"][0], search))

    seen, review = {}, {}
    for alert in parsed["alerts"]:
        identity = search_key(alert, platform)
        if not all(identity):
            continue
        seen.setdefault(identity, []).append(alert)
        if identity not in searches:
            review.setdefault(identity, alert)

    additions, by_track = [], {}
    for alert in review.values():
        search = {"platform": platform, "keywords": alert["keywords"], LOCATION_KEYS[platform]: alert["location"]}
        matches = [t["id"] for t in tracks if (titles := prx(t.get("title_include", []))) and titles.search(alert["keywords"])]
        choices = matches or [t["id"] for t in tracks]
        track_id = choices[0] if len(choices) == 1 else None
        additions.append({"search": search, "track": track_id, "track_options": choices, "filters": alert["filters"]})
        if track_id:
            by_track.setdefault(track_id, []).append(search)

    # JSON merge patch replaces arrays. Every track and its existing searches must come along.
    changes = {"tracks": [
        track | {"searches": track.get("searches", []) + by_track[track["id"]]}
        if track.get("id") in by_track else track for track in targets["tracks"]
    ]} if by_track else None
    suggestions = []
    for identity, (track_id, search) in searches.items():
        matching = seen.get(identity, [])
        if any(alert["email"] is True for alert in matching):
            continue
        if matching:
            action = "verify_email" if any(alert["email"] is None for alert in matching) else "enable_email"
        elif parsed["complete"] and all(identity):
            action = "create_email_alert"
        else:
            continue
        suggestions.append({"track": track_id, "search": search, "action": action})
    return {"site_only": additions, "changes": changes, "email_suggestions": suggestions}


def date_parts(value):
    value = re.sub(r"\b(?:current|now)\b", "present", key(value))
    value = re.sub(r"\b([a-z]{3})[a-z]*\.? (?=\d{4}\b)", r"\1 ", value)
    return re.split(r"\s*(?:[–—-]|\bto\b)\s*", value)


def date_conflict(expected, found):
    left, right = date_parts(expected), date_parts(found)
    if len(left) != len(right):
        return False
    for a, b in zip(left, right):
        # A year-only display is compatible with a more precise month/year in that year.
        if a == b or (a.isdigit() and b.endswith(" " + a)) or (b.isdigit() and a.endswith(" " + b)):
            continue
        return True
    return False


def contains_phrase(left, right):
    """Treat an employer with a CV location suffix, or a verbose qualification, as a candidate match."""
    a, b = key(left), key(right)
    return bool(a and b and (re.search(rf"(?<!\w){re.escape(a)}(?!\w)", b)
                            or re.search(rf"(?<!\w){re.escape(b)}(?!\w)", a)))


def cv_education(cv):
    for row in cv.get("education", []):
        if isinstance(row, dict):
            yield clean(row.get("role")), clean(row.get("org"))
        elif isinstance(row, list) and len(row) == 2:
            yield clean(row[0]), clean(row[1])
        elif isinstance(row, str):
            yield clean(row), ""


def compare_profile(profile, cv):
    """Use the profile-auditor's missing-section, role/date, education and skill checks."""
    gaps = [{"kind": "missing_section", "section": s} for s in profile["completeness_gaps"]]
    for role in [*cv.get("experience", []), *cv.get("other_employment", [])]:
        title, employer, dates = (clean(role.get(k)) for k in ("role", "org", "dates"))
        matching = [r for r in profile["roles"] if key(title) == key(r["title"])]
        same_role = [r for r in matching if contains_phrase(employer, r["employer"])]
        if same_role:
            if dates and all(r["dates"] and date_conflict(dates, r["dates"]) for r in same_role):
                gaps.append(dict(kind="role_dates", title=title, employer=employer,
                                 expected=dates, found=list(dict.fromkeys(r["dates"] for r in same_role))))
        elif matching and all(r["employer"] for r in matching):
            gaps.append(dict(kind="verify_employer", title=title, employer=employer,
                             found=list(dict.fromkeys(r["employer"] for r in matching))))
        elif title and not matching and profile["sections_complete"]["roles"]:
            gaps.append(dict(kind="missing_role", title=title, employer=employer))
    if profile["sections_complete"]["education"]:
        for title, institution in cv_education(cv):
            if title and not any(contains_phrase(title, row["title"]) for row in profile["education"]):
                gaps.append(dict(kind="missing_education", title=title, institution=institution))
    if profile["sections_complete"]["skills"]:
        skills = (part for row in cv.get("skills", []) if isinstance(row, list) and len(row) == 2
                  for part in re.split(r"[,;•]", row[1]))
        expected = dict.fromkeys(clean(skill) for skill in skills if clean(skill))
        for skill in expected:
            if not any(key(skill) == key(found) for found in profile["skills"]):
                gaps.append(dict(kind="missing_skill", skill=skill))
    return gaps


def run(slug, capability, dump):
    parsed = parse_page(dump, capability)
    if parsed["status"] != "ok":
        return parsed | {"message": STATUS[parsed["status"]]}
    if capability == "alerts":
        targets = read_json(cand_dir(slug) / "targets.json")
        return parsed | compare_alerts(parsed, targets)
    cv_path, cv = master_cv(slug)
    return parsed | {"master_cv": cv_path or None, "gaps": compare_profile(parsed["profile"], cv)}


ACTIONS = {
    "create_email_alert": "Suggest creating an email alert",
    "enable_email": "Suggest enabling email for the existing alert",
    "verify_email": "Check the existing alert’s email delivery",
}
GAPS = {
    "missing_section": "Incomplete section",
    "missing_role": "CV role missing from profile",
    "verify_employer": "Check employer against CV",
    "role_dates": "Check role dates against CV",
    "missing_education": "CV education missing from profile",
    "missing_skill": "CV skill missing from profile",
}


def describe_search(search):
    return " / ".join(str(v) for v in (search.get("keywords") or search.get("what"),
                                       search.get("where") or search.get("location")) if v)


def show(result):
    print(f"{result['platform']} — {result.get('message', 'capture read')}")
    if "alerts" in result:
        for item in result["site_only"]:
            track = item["track"] or "choose a track"
            attributes = ", ".join(f"{name}={value}" for name, value in item["filters"].items())
            suffix = f" · site filters: {attributes}" if attributes else ""
            print(f"  Propose adding to targets ({track}): {describe_search(item['search'])}{suffix}")
        if result["site_only"]:
            print("  Review the additions through the existing targets proposal before applying them.")
        for item in result["email_suggestions"]:
            print(f"  {ACTIONS[item['action']]}: {describe_search(item['search'])}")
        if not result["complete"]:
            print("  Capture incomplete. Alert creation suggestions require a complete list.")
        if result["complete"] and not (result["site_only"] or result["email_suggestions"]):
            print("  No differences found in the captured searches.")
    if "profile" in result:
        print(f"  Master CV: {result['master_cv'] or 'no master CV found'}")
        for gap in result["gaps"]:
            subject = next(gap[k] for k in ("section", "title", "skill") if k in gap)
            if gap["kind"] == "role_dates":
                subject += f" ({gap['employer']}, CV {gap['expected']}, profile {', '.join(gap['found'])})"
            elif gap["kind"] == "verify_employer":
                subject += f" (CV {gap['employer']}, profile {', '.join(gap['found'])})"
            print(f"  {GAPS[gap['kind']]}: {subject}")
        uncaptured = [s for s, complete in result["profile"]["sections_complete"].items() if not complete]
        if uncaptured:
            print("  Sections with incomplete capture: " + ", ".join(uncaptured))
        if not result["gaps"]:
            print("  No gaps identified in the captured sections.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("slug")
    parser.add_argument("capability", choices=("alerts", "profile"))
    parser.add_argument("--file", type=Path, required=True)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        result = run(args.slug, args.capability, read_json(args.file))
    except (OSError, ValueError) as exc:
        parser.exit(2, f"Invalid session input: {exc}\n")
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        show(result)


if __name__ == "__main__":
    main()
