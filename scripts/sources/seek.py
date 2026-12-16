"""SEEK Australia: the public search JSON the site itself uses; descriptions and expiry through the site's GraphQL."""
from __future__ import annotations

import json
import re
import urllib.parse
from typing import Any

from sources import base

NAME, COUNTRY, NEEDS_LOGIN = "seek", "AU", False
DESCRIPTION = "SEEK Australia (public search JSON, GraphQL for the full ad)"
KEYS = "keywords, where, page_size"
DETAIL_DELAY = (0.8, 1.8)

API = "https://www.seek.com.au/api/jobsearch/v5/search"
DEFAULT_LOCATION = "Western Australia WA"
BLOCKED = "blocked (Cloudflare/403)"
CHALLENGE = re.compile(r"Attention Required!\s*\|\s*Cloudflare|\bcf-[\w-]+|/cdn-cgi/challenge-platform/", re.I)
GQL = "https://au.seek.com/graphql"            # www.seek.com.au/graphql now answers 308, which urllib does not follow on a POST
HEADERS = {"seek-request-brand": "seek", "seek-request-country": "AU"}
_LINK_OUT: dict[str, bool] = {}                  # job id → "applied for on the employer's site", noted while reading the ad
_suspended = False


def start_run(*, blocked: bool = False) -> None:
    """Reset the block for discovery, or restore it for triage in a separate process."""
    global _suspended
    _suspended = blocked


def search_url(search: dict[str, Any], max_age_days: int) -> str:
    q = {"siteKey": "AU-Main", "sourcesystem": "houston", "where": search.get("where", DEFAULT_LOCATION),
         "keywords": search["keywords"], "page": 1, "pageSize": search.get("page_size", 30),
         "sortmode": "ListedDate", "daterange": max_age_days}
    return f"{API}?{urllib.parse.urlencode(q)}"


def search_blocked(code: int, body: str) -> bool:
    return code == 403 or (code > 0 and not body.lstrip().startswith(("{", "[")) and bool(CHALLENGE.search(body)))


def search_data(body: str) -> list[dict[str, Any]] | None:
    try:
        response = json.loads(body)
    except ValueError:
        return None
    data = response.get("data") if isinstance(response, dict) else None
    return data if isinstance(data, list) and all(isinstance(row, dict) for row in data) else None


def search(search: dict[str, Any], max_age_days: int) -> list[dict[str, Any]]:
    global _suspended
    if _suspended:
        return [{"_error": f"seek {search['keywords']}: blocked or challenged: stopped without calling the API"}]
    code, body = base.http_get(search_url(search, max_age_days), read_error_body=True)
    if search_blocked(code, body):
        _suspended = True
        error = "HTTP 403" if code == 403 else BLOCKED
        return [{"_error": f"seek {search['keywords']}: {error}"}]
    if code != 200:
        return [{"_error": f"seek {search['keywords']}: HTTP {code}"}]
    data = search_data(body)
    if data is None:
        return [{"_error": f"seek {search['keywords']}: invalid search response"}]
    out = []
    for j in data:
        out.append({
            "platform": "seek", "id": str(j.get("id")), "title": j.get("title", ""),
            "company": (j.get("advertiser") or {}).get("description", ""),
            "location": ", ".join(l.get("label", "") for l in j.get("locations", [])[:1]),
            "listed": j.get("listingDate", ""), "url": f"https://www.seek.com.au/job/{j.get('id')}",
            "teaser": j.get("teaser", ""), "bullets": j.get("bulletPoints", []),
            "salary": j.get("salaryLabel", ""), "work_type": ", ".join(j.get("workTypes", []) or []),
            "classification": ", ".join(c.get("classification", {}).get("description", "")
                                        for c in j.get("classifications", [])[:1]),
        })
    return out


def detail(job_id: str) -> str:
    """Full description of a SEEK job (the job page itself returns 403; the site's GraphQL does not). Shortlist only."""
    if _suspended:
        return ""
    q = {"operationName": "jobDetails", "variables": {"jobId": job_id},
         "query": "query jobDetails($jobId: ID!) { jobDetails(id: $jobId) { job { content(platform: WEB) isLinkOut } } }"}
    body = base.post_json(GQL, q, HEADERS) or {}
    job = ((body.get("data") or {}).get("jobDetails") or {}).get("job") or {}
    if isinstance(job.get("isLinkOut"), bool):
        _LINK_OUT[job_id] = job["isLinkOut"]
    return base.guarded(job.get("content") or "")


def route(job_id: str) -> tuple[str, str] | None:
    """How the ad is applied for: SEEK's own form ("quick") or the employer's site ("external"). Free when detail()
    just read the ad; otherwise one GraphQL request. None = could not tell."""
    if job_id not in _LINK_OUT:
        if _suspended:
            return None
        q = {"operationName": "jobDetails", "variables": {"jobId": job_id},
             "query": "query jobDetails($jobId: ID!) { jobDetails(id: $jobId) { job { isLinkOut } } }"}
        job = ((base.post_json(GQL, q, HEADERS) or {}).get("data") or {}).get("jobDetails") or {}
        flag = (job.get("job") or {}).get("isLinkOut")
        if not isinstance(flag, bool):
            return None
        _LINK_OUT[job_id] = flag
    return ("external", "") if _LINK_OUT[job_id] else ("quick", "")


def alive(job_id: str) -> tuple[bool | None, str | None]:
    """GraphQL isExpired/status/expiresAt (no job → closed). One request."""
    q = {"operationName": "jobDetails", "variables": {"jobId": job_id}, "query":
         "query jobDetails($jobId: ID!) { jobDetails(id: $jobId) { job { isExpired status expiresAt { dateTimeUtc } } } }"}
    data = (base.post_json(GQL, q, HEADERS) or {}).get("data") or {}
    if "jobDetails" not in data:
        return None, None
    job = (data["jobDetails"] or {}).get("job")
    if not job:
        return False, None
    closes = ((job.get("expiresAt") or {}).get("dateTimeUtc") or "")[:10] or None
    return not (job.get("isExpired") or (job.get("status") or "Active") != "Active"), closes
