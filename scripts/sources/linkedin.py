"""LinkedIn: the public guest search (HTML cards) and guest job pages. No login; rate limits (429) are retried by discover.

A second, opt-in backend ("account", methods.linkedin_backend) reads the same things in a dedicated Chrome profile with
a saved session, through scripts/linkedin_account.py. It never falls back to guest requests."""
from __future__ import annotations

import html
import re
import sys
import urllib.parse
from typing import Any

from sources import base

NAME, COUNTRY, NEEDS_LOGIN = "linkedin", "*", False
DESCRIPTION = "LinkedIn public guest search (no login; any country)"
KEYS = "keywords, location"
PAGE_SIZE = 10
SEARCH_DELAY = (10.0, 20.0)                      # 429 on many searches from 2026-12-30: ask more slowly
DETAIL_DELAY = (4.0, 8.0)
DEFAULT_LOCATION = "Western Australia, Australia"

SEARCH = "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"
POSTING = "https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/"
_APPLY: dict[str, str] = {}                      # job id → "quick" | "external", noted while reading the page
_backend = "guest"
_shown: set[str] = set()                         # account backend: each reason for an unread ad is said once per run


def set_backend(backend: str) -> None:
    global _backend
    _backend = "account" if backend == "account" else "guest"
    _shown.clear()


def backend() -> str:
    return _backend


def _account_detail(job_id: str) -> str:
    import linkedin_account
    try:
        ad = linkedin_account.client().ad(job_id)
    except linkedin_account.BrowserError as exc:
        why = linkedin_account.error_text(exc)
        if why not in _shown:
            print(f"linkedin {job_id}: {why}", file=sys.stderr)
            _shown.add(why)
        return ""
    if ad.get("route") in ("quick", "external"):
        _APPLY[job_id] = ad["route"]
    return base.guarded(ad["adHtml"]) if ad["state"] == "open" else ""


def search(search: dict[str, Any], max_age_days: int) -> list[dict[str, Any]]:
    if _backend == "account":
        import linkedin_account
        return linkedin_account.search(search, max_age_days)
    q = {"keywords": search["keywords"], "location": search.get("location", DEFAULT_LOCATION),
         "f_TPR": f"r{max_age_days * 86400}", "start": (search.get("page", 1) - 1) * PAGE_SIZE}
    code, body = base.http_get(f"{SEARCH}?{urllib.parse.urlencode(q)}")
    if code != 200:
        return [{"_error": f"linkedin {search['keywords']}: HTTP {code}"}]
    out = []
    for card in body.split('<li')[1:]:
        jid = re.search(r"urn:li:jobPosting:(\d+)", card)
        if not jid:
            continue
        def grab(cls: str) -> str:
            m = re.search(rf'class="[^"]*{cls}[^"]*"[^>]*>(.*?)</', card, re.S)
            return html.unescape(" ".join(re.sub(r"<[^>]+>", " ", m.group(1)).split())) if m else ""
        date = re.search(r'datetime="([^"]+)"', card)
        out.append({"platform": "linkedin", "id": jid.group(1), "title": grab("base-search-card__title"),
                    "company": grab("base-search-card__subtitle"), "location": grab("job-search-card__location"),
                    "listed": date.group(1) if date else "",
                    "url": f"https://www.linkedin.com/jobs/view/{jid.group(1)}/",
                    "easy_apply": "Easy Apply" in card, "teaser": "", "bullets": []})
    return out


def detail(job_id: str) -> str:
    """Full description of a LinkedIn job (public guest endpoint). Used for the shortlist only."""
    if _backend == "account":
        return _account_detail(job_id)
    code, body = base.http_get(POSTING + job_id)
    if code == 200:
        _note(job_id, body)
    m = re.search(r"show-more-less-html__markup[^>]*>(.*)</div>\s*<button", body, re.S) if code == 200 else None
    m = m or (re.search(r"show-more-less-html__markup[^>]*>(.*?)</div>", body, re.S) if code == 200 else None)
    return base.guarded(m.group(1)) if m else ""


def _note(job_id: str, page: str) -> None:
    """The guest page's apply link says where the application happens: `apply-link-onsite` is Easy Apply (on LinkedIn),
    `apply-link-offsite` the employer's own site (seen 2026-11-05). A page with neither (closed, trimmed) says nothing."""
    if "apply-link-offsite" in page:
        _APPLY[job_id] = "external"
    elif "apply-link-onsite" in page:
        _APPLY[job_id] = "quick"


def route(job_id: str) -> tuple[str, str] | None:
    """"quick" (Easy Apply) or "external" (the employer's site): free when detail() just read the page, else one request."""
    if job_id not in _APPLY and _backend == "guest":
        code, body = base.http_get(POSTING + job_id)
        if code == 200:
            _note(job_id, body)
    return (_APPLY[job_id], "") if job_id in _APPLY else None


def alive(job_id: str) -> tuple[bool | None, str | None]:
    """Guest page: 404/410 or the `closed-job` banner ("No longer accepting applications", seen 2026-11-03) → closed."""
    code, body = base.http_get(POSTING + job_id)
    if code in (404, 410):
        return False, None
    if code != 200:
        return None, None
    return 'class="closed-job' not in body, None
