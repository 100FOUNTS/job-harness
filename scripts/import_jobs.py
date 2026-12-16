"""Merge official connector results into today's discovery file, before triage. No requests."""
import argparse
import json
from pathlib import Path
import re
import sys

from addlink import AdError, normalise_url
from applyroute import detect
from blocklist import with_blocklist
from common import cand_dir, list_candidates, read_json, run_dir, save_json
from jobdb import CONNECTOR_METHOD as METHOD, CONNECTOR_SOURCES as PLATFORMS, record_seen, settled
from sources.base import GUARD_MARK, description_item, feed_item, guarded, iso, plain
import tracker
from triage import dedupe_key, judge

EMPTY = ("", None, [], {})


def normalise(platform, row):
    if not isinstance(row, dict):
        raise ValueError("expected a job object")

    def field(*names):
        for name in names:
            value = row.get(name)
            if isinstance(value, dict) and name in ("company", "employer", "location", "salary"):
                value = value.get("name") or value.get("formatted") or ", ".join(
                    str(value[k]) for k in ("city", "region", "country") if value.get(k))
            if value is None or value == "":
                continue
            if not isinstance(value, str) and not (type(value) in (int, float) and name not in ("title", "jobTitle", "description", "snippet")):
                raise ValueError(f"invalid {name}")
            if str(value).strip():
                return str(value).strip()
        return ""

    jid = field("id", "jobkey", "jobKey", "job_id", "jobId", "shortcode")
    if not re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9._-]{0,199}", jid):
        raise ValueError("missing or invalid job id")
    title = plain(field("title", "jobTitle"))
    if not title:
        raise ValueError("missing title")
    url = field("url", "link", "jobUrl", "applyUrl", "apply_url", "shortlink")
    if not re.match(r"^https?://", url, re.I) or re.search(r'[\s<>"\\]', url):
        raise ValueError("expected an HTTP(S) job URL")
    try:
        normalise_url(url)  # Validate locally, preserve signed apply links including fragments.
    except (AdError, ValueError) as exc:
        raise ValueError(f"invalid URL: {exc}") from exc

    # Workable's public company feed uses account/shortcode IDs and has its own detail reader.
    source = "workable-connector" if platform == "workable" else platform
    route, ats = detect(source, jid)
    return feed_item(
        source, "", jid, key=f"{platform}:{jid}", source=PLATFORMS[platform], source_method=METHOD,
        search=METHOD, tracks=[], title=title, url=url, apply_route=route, apply_ats=ats,
        company=plain(field("company", "companyName", "employer")),
        location=plain(field("formattedLocation", "location")), salary=plain(field("salary", "salaryText")),
        listed=iso(plain(field("posted", "date", "datePosted", "published_on"))),
        work_type=plain(field("job_type", "jobType", "employment_type")),
        **description_item(guarded(field("description", "snippet"))))


def merge(old, new):
    """Same ad twice: keep every field either copy has, the longer text where both do (a short repeat never wipes a
    full description, and with it the eligibility clauses triage reads)."""
    out = dict(old)
    for name, value in new.items():
        have = out.get(name)
        if value in EMPTY:
            continue
        if have in EMPTY or (isinstance(value, str) and isinstance(have, str) and len(value) > len(have)):
            out[name] = value
    text = out.get("description") or ""
    if GUARD_MARK in (old.get("description") or "") + (new.get("description") or "") and GUARD_MARK not in text:
        text = f"{text} {GUARD_MARK}".strip()
    if text:
        out.update(description_item(text))
    return out


def _place(value):
    return frozenset(re.findall(r"[a-z]+", (value or "").lower()))


def _same_place(a, b):
    return not a or not b or a <= b or b <= a        # "Perth" is the same place as "Perth WA"; Darwin is not


def import_jobs(slug, platform, jobs):
    if platform not in PLATFORMS:
        raise ValueError("platform must be indeed, jora or workable")
    if not isinstance(jobs, list):
        raise ValueError("expected a JSON list of jobs")
    batch = {}
    for index, row in enumerate(jobs):
        try:
            job = normalise(platform, row)
        except ValueError as exc:
            raise ValueError(f"jobs[{index}]: {exc}") from exc
        batch[job["key"]] = merge(batch[job["key"]], job) if job["key"] in batch else job

    if slug not in list_candidates():
        raise ValueError("unknown candidate")
    targets = with_blocklist(slug, read_json(cand_dir(slug) / "targets.json"))
    path = run_dir(slug) / "jobs.json"
    day = path.parent.name
    result = read_json(path, {"date": day, "new_jobs": [], "already_known": 0, "errors": [], "retried": []})
    queue = result["new_jobs"]
    existing = tracker.load(slug) + queue
    queued = {j["key"]: j for j in queue}
    skip = {j["key"] for j in existing} | settled(slug, targets)
    # Same title and employer is only a twin in the same place: one employer can hire the same role in two cities.
    twins = {}
    for j in existing:
        if j.get("company"):
            twins.setdefault(dedupe_key(j.get("title") or "", j["company"]), []).append(_place(j.get("location")))
    added = 0
    for key, job in batch.items():
        if key in queued:
            # A later copy can carry the full ad (and its eligibility clauses) that the queued one lacks.
            queued[key].update(merge(queued[key], job))
            continue
        if key in skip:
            continue
        twin = dedupe_key(job["title"], job["company"])
        place = _place(job["location"])
        if job["company"] and any(_same_place(place, p) for p in twins.get(twin, [])):
            # Triage must see eligibility clauses missing from the shorter copy.
            if not judge(job, targets)[1].startswith("requirement excluded"):
                continue
        queue.append(job)
        if job["company"]:
            twins.setdefault(twin, []).append(place)
        added += 1
    record_seen(slug, batch.values(), day)
    result["already_known"] = result.get("already_known", 0) + len(batch) - added
    save_json(path, result)
    return {"date": day, "imported": added, "duplicates": len(jobs) - added}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("slug")
    parser.add_argument("--platform", choices=PLATFORMS, required=True)
    parser.add_argument("--file", required=True, help="JSON file or - for stdin")
    args = parser.parse_args()
    try:
        raw = sys.stdin.read() if args.file == "-" else Path(args.file).read_text(encoding="utf-8")
        print(json.dumps(import_jobs(args.slug, args.platform, json.loads(raw))))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
