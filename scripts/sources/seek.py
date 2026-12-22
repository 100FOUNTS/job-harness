"""SEEK Australia: the public search JSON the site itself uses; descriptions and expiry through the site's GraphQL.

Since December 2026 SEEK answers 403 to those plain calls. A second, opt-in backend ("browser", selected with
{"seek": {"read": "browser"}} in methods.json) reads the public pages in a signed-out Chrome through
scripts/seek_browser.py. SEEK's robots.txt disallows ad pages, so it is off unless the person chooses it."""
from __future__ import annotations

import json
import re
import sys
from datetime import date
import urllib.parse
from typing import Any

import seek_browser
import seek_budget
from sources import base

NAME, COUNTRY, NEEDS_LOGIN = "seek", "AU", False
DESCRIPTION = "SEEK Australia (public search JSON, GraphQL for the full ad)"
KEYS = "keywords, where, page_size"
PLAN_LOCATION_KEY = "where"
PAGE_SIZE = 20                   # a browser results page can contain more cards
DETAIL_DELAY = (0.8, 1.8)

API = "https://www.seek.com.au/api/jobsearch/v5/search"
DEFAULT_LOCATION = "Western Australia WA"
BLOCKED = "blocked (Cloudflare/403)"
CHALLENGE = re.compile(r"Attention Required!\s*\|\s*Cloudflare|\bcf-[\w-]+|/cdn-cgi/challenge-platform/", re.I)
GQL = "https://au.seek.com/graphql"            # www.seek.com.au/graphql now answers 308, which urllib does not follow on a POST
HEADERS = {"seek-request-brand": "seek", "seek-request-country": "AU"}
_LINK_OUT: dict[str, bool] = {}                  # job id → "applied for on the employer's site", noted while reading the ad
_suspended = False
_suspended_day: date | None = None               # browser backend: a block lasts until the next local date, even in the panel
BACKENDS = ("search", "browser")
_backend = "search"                              # "search" = the API calls above (the default), "browser" = seek_browser
_PAGES: dict[str, Any] = {}                      # browser backend: ad id → what one page load showed (None = failed)
_UNAVAILABLE_SHOWN = False
_BUDGET_SHOWN = False


def start_run(*, blocked: bool = False, backend: str = "search", slug: str | None = None, stage: str = "") -> None:
    """Reset the block for discovery, or restore it for triage in a separate process. `backend` is what the person
    selected for SEEK reading (methods.seek_backend). With the browser backend, `slug` and `stage` say whose daily
    allowance the pages count against (see seek_budget.py); a block any process met earlier today, on this machine,
    stops this run before it opens a page."""
    global _suspended, _suspended_day, _backend, _UNAVAILABLE_SHOWN, _BUDGET_SHOWN
    _suspended, _suspended_day = blocked, None
    _backend = backend if backend in BACKENDS else "search"
    _UNAVAILABLE_SHOWN = _BUDGET_SHOWN = False
    _PAGES.clear()
    seek_browser.reset()
    if _backend == "browser":
        seek_browser.configure(slug, stage)
        if _suspended or (slug and seek_budget.blocked_today()):
            _stop()


def _stop() -> None:
    global _suspended, _suspended_day
    _suspended, _suspended_day = True, date.today()


def _halted() -> bool:
    """Browser backend: has SEEK said no today (in this process or, through the budget file, anywhere on this machine)?"""
    return _suspended and _suspended_day == date.today()


def set_backend(backend: str, slug: str | None = None, stage: str = "") -> None:
    """Choose the backend without clearing a block found earlier in this process (tracker sweep, prepare, add-link)."""
    global _backend
    backend = backend if backend in BACKENDS else "search"
    if backend != _backend:
        _backend = backend
        _PAGES.clear()
    if _backend == "browser":
        seek_browser.configure(slug, stage)


def ads_left() -> bool:
    """Browser backend: can one more ad page be read for this stage today? (False after a block or when spent.)"""
    return _backend != "browser" or (not _halted() and seek_browser.ads_left())


def backend() -> str:
    return _backend


def _browser_error(keywords: str, exc: Exception) -> dict[str, str]:
    """The error row for a browser failure. A block uses the strings of the API backend so discover and triage
    recognise it (BLOCKED_ERROR) and stop reading SEEK for the run."""
    global _UNAVAILABLE_SHOWN
    if isinstance(exc, seek_browser.Blocked):
        _stop()
        return {"_error": f"seek {keywords}: {'HTTP 403' if exc.status == 403 else BLOCKED}"}
    if isinstance(exc, seek_browser.Unavailable):
        if _UNAVAILABLE_SHOWN:
            return {"_error": f"seek {keywords}: browser method unavailable (see the first error)"}
        _UNAVAILABLE_SHOWN = True
        return {"_error": f"seek {keywords}: browser method unavailable: {exc}. Install the browser tools "
                          "(job setup --apply-tools) and Google Chrome, or choose another SEEK method in methods.json"}
    return {"_error": f"seek {keywords}: {exc}"}


def _card_item(card: dict[str, Any]) -> dict[str, Any]:
    return {
        "platform": "seek", "id": str(card["id"]), "title": base.plain(str(card.get("title") or "")),
        "company": base.plain(str(card.get("company") or "")), "location": str(card.get("location") or ""),
        "listed": seek_browser.listed_iso(str(card.get("listed") or "")),
        "url": f"https://www.seek.com.au/job/{card['id']}", "teaser": base.plain(str(card.get("teaser") or "")),
        "bullets": [base.plain(str(b)) for b in (card.get("bullets") or [])][:6],
        "salary": str(card.get("salary") or ""), "work_type": str(card.get("work_type") or ""),
        "classification": str(card.get("classification") or "").strip().strip("()").strip(),   # the card shows "(Construction)"
    }


def _browser_search(search: dict[str, Any], max_age_days: int) -> list[dict[str, Any]]:
    keywords = search["keywords"]
    if _halted():
        return [{"_error": f"seek {keywords}: blocked or challenged: stopped without calling the API"}]
    try:
        cards = seek_browser.search(seek_browser.results_url(search, max_age_days))
    except seek_browser.BrowserError as exc:
        return [_browser_error(keywords, exc)]
    out, seen = [], set()
    for card in cards:
        if str(card.get("id") or "").isdigit() and card["id"] not in seen:
            seen.add(card["id"])
            out.append(_card_item(card))
    return out


def _page(job_id: str) -> dict[str, Any] | None:
    """Browser backend: read the ad page once per run; description, apply route and open/closed all come from it."""
    global _UNAVAILABLE_SHOWN, _BUDGET_SHOWN
    if job_id in _PAGES:
        return _PAGES[job_id]
    if _halted():
        return None
    try:
        raw = seek_browser.detail(job_id)
    except seek_browser.Blocked:
        _stop()
        return None
    except seek_browser.BrowserError as exc:
        once = ((seek_browser.Unavailable, "_UNAVAILABLE_SHOWN"), (seek_browser.OverBudget, "_BUDGET_SHOWN"))   # say these once per run
        flag = next((name for kind, name in once if isinstance(exc, kind)), "")
        if not (flag and globals()[flag]):
            print(f"seek {job_id}: {exc}", file=sys.stderr)
        if flag:
            globals()[flag] = True
        _PAGES[job_id] = None
        return None
    page = {"state": raw["state"], "description": base.guarded(raw.get("adHtml") or ""),
            "route": raw.get("route") if raw.get("route") in ("quick", "external") else None,
            "title": raw.get("title") or "", "company": raw.get("company") or "",
            "location": raw.get("location") or "", "salary": raw.get("salary") or ""}
    _PAGES[job_id] = page
    return page


def read_page(job_id: str) -> dict[str, Any] | None:
    """What the browser backend saw on one ad page (title, company, location, salary, guarded description, state);
    None when the page could not be read. Only meaningful with the browser backend."""
    return _page(job_id) if _backend == "browser" else None


def search_url(search: dict[str, Any], max_age_days: int) -> str:
    age = seek_browser.daterange(max_age_days) if "window_days" in search else max_age_days
    q = {"siteKey": "AU-Main", "sourcesystem": "houston", "where": search.get("where", DEFAULT_LOCATION),
         "keywords": search["keywords"], "page": search.get("page", 1), "pageSize": search.get("page_size", 30),
         "sortmode": "ListedDate", "daterange": age}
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
    if _backend == "browser":
        return _browser_search(search, max_age_days)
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
    if _backend == "browser":
        page = _page(job_id)
        return page["description"] if page else ""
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
    if _backend == "browser":
        page = _page(job_id)
        return (page["route"], "") if page and page["route"] else None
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
    """GraphQL isExpired/status/expiresAt (no job → closed). One request. With the browser backend: the ad page's own
    state (it shows "no longer advertised" once closed); a page that failed to load is unknown, never closed."""
    if _backend == "browser":
        page = _page(job_id)
        return ({"open": True, "closed": False}.get(page["state"]) if page else None), None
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
