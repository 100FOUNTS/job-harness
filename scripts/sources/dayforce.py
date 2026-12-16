"""Dayforce Job Feeds: one employer's documented public feed, enabled by default.

  {"platform": "dayforce", "client": "sydneywater", "keywords": "graduate", "company": "Sydney Water"}

The www and regional hosts publish robots.txt with Disallow: /. The feed is a
documented public API for job boards (see rule 3 in docs/ADDING-A-SOURCE.md).
The terms allow personal use at a human pace. Configure the source only if
you choose to use the feed under this policy.
"""
from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import quote, urlsplit

from sources import base

NAME, COUNTRY, NEEDS_LOGIN = "dayforce", "*", False
DESCRIPTION = "Dayforce public employer Job Feeds (robots.txt disallows; opt in per employer)"
KEYS = "client, keywords, company, location, max_age_days"
APPLY = ("external", "dayforce")
POLICY = {
    "robots": "disallow",
    "terms": "personal use, human pace",
    "note": "Documented public job-board API; see rule 3 in docs/ADDING-A-SOURCE.md.",
}

API = "https://www.dayforcehcm.com/api"
_feed_cache: dict[str, dict[str, dict[str, Any]]] = {}


def _allowed(url: str) -> bool:
    try:
        parts = urlsplit(url)
        return parts.scheme == "https" and bool(re.fullmatch(
            r"(?:[a-z0-9-]+\.)*dayforcehcm\.com", parts.netloc, re.I))
    except ValueError:
        return False


def _field(job: dict[str, Any], name: str) -> str:
    value = job.get(name)
    return base.plain(str(value)) if value is not None else ""


def _feed(client: str) -> tuple[int, dict[str, dict[str, Any]] | None, bool]:
    code, body = base.http_get(f"{API}/{quote(client, safe='')}/v1/jobfeeds", redirect_ok=_allowed)
    try:
        data = json.loads(body) if code == 200 else None
    except ValueError:
        data = None
    if not isinstance(data, list):
        return code, None, base.challenged(code, body)
    jobs = {}
    for job in data:
        if not isinstance(job, dict):
            continue
        reference = job.get("ReferenceNumber")
        if reference is None or reference == "":
            reference = job.get("ParentRequisitionCode")
        if not isinstance(reference, (str, int)) or isinstance(reference, bool) or not str(reference).strip():
            continue
        ref = str(reference).strip()
        url = job.get("JobDetailsUrl")
        if not (isinstance(job.get("Title"), str) and _field(job, "Title")
                and isinstance(url, str) and _allowed(url)):
            # Retain an invalid reference so alive can distinguish it from a removed ad.
            jobs.setdefault(ref, {})
            continue
        jobs[ref] = job
    if data and not jobs:
        return code, None, False
    _feed_cache[client] = jobs
    return code, jobs, False


def _description(job: dict[str, Any]) -> str:
    return base.guarded(str(job.get("Description") or ""))


def search(search: dict[str, Any], max_age_days: int) -> list[dict[str, Any]]:
    client = str(search.get("client") or "").strip()
    if not client:
        return [{"_error": "dayforce: the search needs a `client`"}]
    code, jobs, blocked = _feed(client)
    if jobs is None:
        reason = "blocked or challenged" if blocked else "invalid job feed" if code == 200 else f"HTTP {code}"
        return [{"_error": f"dayforce {client}: {reason}"}]

    limit = base.age_limit(search, max_age_days)
    keywords = str(search.get("keywords") or "").casefold().split()
    items = []
    for reference, job in jobs.items():
        if not job:
            continue
        location = ", ".join(filter(None, (_field(job, key) for key in ("City", "State", "Country"))))
        listed = job.get("DatePosted")
        if not base.recent(listed, limit) or not base.place_ok(search, location):
            continue
        title, description = _field(job, "Title"), _description(job)
        searchable = f"{title} {description.removesuffix(base.GUARD_MARK)}".casefold()
        if not all(word in searchable for word in keywords):
            continue
        company = search.get("company") or _field(job, "CompanyName") or _field(job, "ParentCompanyName") or client
        work_type = _field(job, "JobType") if isinstance(job.get("JobType"), str) else ""
        fields = {"work_type": work_type} if any(c.isalpha() for c in work_type) else {}
        items.append(base.feed_item(
            NAME, client, reference, title=title, company=company, location=location,
            listed=base.iso(listed), url=job.get("JobDetailsUrl") or "",
            **fields, **base.description_item(description)))
    return items


def detail(job_id: str) -> str:
    client, reference = base.split_id(job_id)
    if not client or not reference:
        return ""
    jobs = _feed_cache.get(client)
    if jobs is None:
        _, jobs, _ = _feed(client)
    return _description((jobs or {}).get(reference, {}))


def alive(job_id: str) -> tuple[bool | None, str | None]:
    client, reference = base.split_id(job_id)
    if not client or not reference:
        return None, None
    _, jobs, _ = _feed(client)
    if jobs is None:
        return None, None
    if reference not in jobs:
        return False, None
    url = jobs[reference].get("JobDetailsUrl")
    if not url or not _allowed(url):
        return None, None
    code, body = base.http_get(url, redirect_ok=_allowed)
    if code in (404, 410):
        return False, None
    title = _field(jobs[reference], "Title").casefold()
    headings = re.findall(r"<(title|h[12])\b[^>]*>(.*?)</\1\s*>", body, re.I | re.S)
    has_ad = (bool(title and any(title == base.plain(heading).casefold() for _, heading in headings))
              or bool(re.search(r'"@type"\s*:\s*"JobPosting"', body, re.I)))
    if code != 200 or not body.strip() or base.challenged(code, body, has_content=has_ad):
        return None, None
    return True, None
