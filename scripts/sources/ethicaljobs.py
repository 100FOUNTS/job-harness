"""Public EthicalJobs listings and member pages. All applications are manual."""
from __future__ import annotations

import json
import re
import time
from datetime import datetime, timezone
from urllib.parse import quote, urlencode, urlsplit
from typing import Any

from sources import base

NAME, COUNTRY, NEEDS_LOGIN = "ethicaljobs", "au", False
DESCRIPTION = "EthicalJobs Australia (personal use, terms §9 restrict copying/distribution)"
POLICY = {"robots": "allow", "terms": "§9 restricts copying/distribution", "note": "personal use"}
FILTERS = ("locations", "categories", "workTypes", "sectors", "workplaces")
KEYS = "keywords, pages, max_pages, " + ", ".join(FILTERS)
ROOT = "https://www.ethicaljobs.com.au"
DETAIL_DELAY = (2.5, 4)
BUTTON_HOSTS = {"aptrack.co": "aptrack", "jobadder.com": "jobadder", "aplitrak.com": "aplitrak",
                "hrpartner.io": "hrpartner", "smartjobs.qld.gov.au": "smartjobs"}
_routes = {}
_decoder = json.JSONDecoder()
_last_request = 0.0


def _get(url):
    global _last_request
    delay = _last_request + 3 - time.monotonic()
    if delay > 0:
        time.sleep(delay)
    _last_request = time.monotonic()
    return base.http_get(url)


def _flight(html, key):
    chunks = []
    for match in re.finditer(r'self\.__next_f\.push\(\s*\[\s*1\s*,\s*"', html):
        try:
            chunks.append(_decoder.raw_decode(html, match.end() - 1)[0])
        except ValueError:
            continue
    data = "".join(chunks)
    # raw_decode balances nested objects and ignores braces inside escaped strings.
    for match in re.finditer(r'\{\s*"' + key + r'"\s*:', data):
        try:
            obj = _decoder.raw_decode(data, match.start())[0]
        except ValueError:
            continue
        if key == "job" and isinstance(obj[key], dict):
            return obj[key]
        if key == "jobs" and isinstance(obj[key], list) and isinstance(obj.get("total"), int):
            return obj
    return {}


def _listing(params):
    code, html = _get(ROOT + "/jobs?" + urlencode(params, doseq=True))
    if code != 200:
        raise ValueError(f"HTTP {code}")
    data = _flight(html, "jobs")
    if not data:
        raise ValueError("invalid listing")
    return data


def _filters(search):
    params = {"keywords": search.get("keywords", "")}
    taxonomies = None
    for key in FILTERS:
        values = search.get(key, [])
        for value in values if isinstance(values, list) else [values]:
            value = str(value).strip()
            if not value.isdecimal():
                if taxonomies is None:
                    taxonomies = _listing({"page": 1}).get("taxonomies", {})
                value = next((i for i, row in taxonomies.get(key, {}).items()
                              if not row.get("archived") and value.casefold() in
                              (row.get("title", "").casefold(), row.get("slug", "").casefold())), None)
                if not value:
                    raise ValueError(f"unknown {key} filter")
            params.setdefault(key, []).append(value)
    return params


def _safe(slug):
    # The slug is the job id everywhere (database key, URL, file names): ASCII letters, digits, "_" and "-" only,
    # never control or invisible characters.
    return isinstance(slug, str) and re.fullmatch(r"[A-Za-z0-9_-]+/[A-Za-z0-9_-]+", slug) is not None


def _url(slug):
    if not _safe(slug):
        raise ValueError("invalid slug")
    return ROOT + "/members/" + quote(slug)


def _remember(slug, job):
    from applyroute import ats_of

    if job.get("applyMethod") == "email":
        # The on-site form may require a CV and loads invisible reCAPTCHA v3.
        _routes[slug] = ("external", "form")
    elif job.get("applyMethod") == "button":
        # Only listings expose the destination. Never probe /apply/external.
        url = job.get("applyButton") or ""
        host = urlsplit(url).hostname or ""
        ats = ats_of(url) or next((name for domain, name in BUTTON_HOSTS.items()
                                   if host == domain or host.endswith("." + domain)), "")
        if url or slug not in _routes:
            _routes[slug] = ("external", ats or "")


def search(search: dict[str, Any], max_age_days: int) -> list[dict[str, Any]]:
    items = []
    try:
        pages = int(search.get("max_pages", search.get("pages", 2)))
        if pages < 1:
            return []
        params = _filters(search)
        for page in range(1, pages + 1):
            data = _listing(dict(params, page=page))
            for job in data["jobs"]:
                slug = job["slug"]
                if not _safe(slug):
                    continue                                # an id with odd characters is never stored
                location = ", ".join(base.plain(loc["name"]) for loc in job.get("locations", []))
                items.append(base.feed_item(NAME, "", slug, url=_url(slug), title=base.plain(job["title"]),
                                            company=base.plain(job.get("organisationName", "")),
                                            location=location, teaser=base.guarded(job.get("summary") or "")))
                _remember(slug, job)
                # Discovery and triage can run in separate processes.
                if slug in _routes:
                    items[-1]["apply_route"], items[-1]["apply_ats"] = _routes[slug]
            if not data["jobs"] or page * 30 >= data["total"]:
                break
    except Exception as exc:
        return items + [{"_error": f"{NAME}: {exc}"}]
    return items


def _member(slug):
    code, html = _get(_url(slug))
    if code != 200:
        return code, {}, {}
    job = _flight(html, "job")
    _remember(slug, job)
    for raw in re.findall(r"""<script\b[^>]*type=["']application/ld\+json["'][^>]*>(.*?)</script>""", html, re.I | re.S):
        # The site sometimes wraps escaped HTML attribute quotes in literal quotes.
        try:
            posting = json.loads(raw.replace('"\\&quot;', r'\"').replace('\\&quot;"', r'\"'))
        except ValueError:
            continue
        if isinstance(posting, dict) and posting.get("@type") == "JobPosting":
            return code, posting, job
    return code, {}, job


def detail(job_id: str) -> str:
    try:
        return base.guarded(_member(job_id)[1].get("description") or "")
    except Exception:
        return ""


def route(job_id: str) -> tuple[str, str] | None:
    try:
        if job_id not in _routes:
            _member(job_id)
        found = _routes.get(job_id)
        # applyroute.detect() wants two strings: an unknown ATS is "", never None.
        return (found[0], found[1] or "") if found else None
    except Exception:
        return None


def alive(job_id: str) -> tuple[bool | None, str | None]:
    try:
        code, posting, job = _member(job_id)
        if code == 404:
            return False, None
        end = base.listed_at(posting.get("validThrough") or job.get("expiresAt"))
        closing = end.date().isoformat() if end else None
        if job.get("isExpired") or str(job.get("status")).lower() in ("closed", "expired"):
            return False, closing
        if end:
            return end > datetime.now(timezone.utc), closing
        if job.get("isExpired") is False:
            return True, None
    except Exception:
        pass
    return None, None
