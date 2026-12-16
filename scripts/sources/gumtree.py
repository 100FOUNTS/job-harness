"""Gumtree Australia public Jobs pages. Read POLICY before enabling a search."""
from __future__ import annotations

import json
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlsplit

from sources import base

NAME, COUNTRY, NEEDS_LOGIN = "gumtree", "au", False
DESCRIPTION = "Gumtree Jobs Australia (written permission required for scraping, manual applications)"
KEYS = "keywords, location, location_id, max_pages"
POLICY = {"robots": "allow (pages)", "terms": "prohibit scraping without written permission", "note": "no-login read; person decides"}
APPLY = ("external", "gumtree")
HOST = "https://www.gumtree.com.au"
LOCATIONS = {"perth": "3008303"}
_SEARCH = re.compile(r"/s-jobs/(?:[a-z0-9-]+/){0,2}(?:page-[0-9]+/)?(?:k0)?c9302(?:l[0-9]+(?:r[0-9]+)?)?")
_DETAIL = re.compile(r"/web/listing/[a-z0-9-]+/([0-9]+)")
_paths: dict[str, str] = {}
_last_request = None
_suspended = False


def start_run() -> None:
    """A new discovery run: a challenge seen in an earlier run in this process no longer stops Gumtree."""
    global _suspended
    _suspended = False


def _url(path: str) -> str:
    # Only the two public page shapes. No arbitrary hosts, escapes, queries or robots exclusions.
    if ("ecg-api" in path.lower() or "/search/" in path or "/date/" in path or "/wp-json/" in path
            or not (_SEARCH.fullmatch(path) or _DETAIL.fullmatch(path))):
        raise ValueError("disallowed Gumtree path")
    return HOST + path


def _slug(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9 -]*", value):
        raise ValueError("invalid Gumtree slug")
    return re.sub(r"[ -]+", "-", value.lower().strip()).strip("-")


def _search_path(config: dict[str, Any]) -> str:
    location = _slug(config.get("location", ""))
    keyword = _slug(config.get("keywords", ""))
    lid = str(config.get("location_id", LOCATIONS.get(location, "")))
    if (location or lid) and not (location and re.fullmatch("[0-9]+", lid)):
        raise ValueError("provide location and a numeric location_id for other cities")
    code = ("k0" if keyword else "") + "c9302" + ("l" + lid if lid else "")
    return "/s-jobs/" + "/".join(filter(None, (location, keyword, code)))


def _get(path: str) -> tuple[int, str]:
    global _last_request, _suspended
    if _suspended:
        raise ValueError("suspended after challenge")
    url = _url(path)
    if _last_request is not None:
        time.sleep(max(0, 3 - (time.monotonic() - _last_request)))
    code, html = base.http_get(url, follow_redirects=False)
    _last_request = time.monotonic()
    # Normal ads include reCAPTCHA settings in their embedded data.
    visible = re.sub(r"<script\b[^>]*>.*?</script>", "", html, flags=re.I | re.S)
    if (code in (401, 403, 429) or re.search(r"/cdn-cgi/challenge-platform/|cf-chl-", html, re.I)
            or re.search(r"access denied|unusual traffic|just a moment|\b(?:re|h)?captcha\b|verify you are human", visible, re.I)):
        # Keep discover's transient HTTP 429 retry rule from retrying a challenge.
        _suspended = True
        raise ValueError(f"HTTP {code} challenge (stopped)")
    return code, html


def _scripts(html: str, marker: str):
    for attrs, body in re.findall(r"<script\b([^>]*)>(.*?)</script>", html, re.I | re.S):
        if marker in attrs:
            try:
                yield json.loads(body)
            except ValueError:
                continue


def _props(html: str) -> dict:
    return next(_scripts(html, "__NEXT_DATA__"), {}).get("props", {}).get("pageProps", {})


def _listed(age: str) -> str:
    now = datetime.now(timezone.utc)
    match = re.fullmatch(r"(\d+) (minute|hour|day|week)s? ago", age, re.I)
    if match:
        return base.iso(now - timedelta(**{match[2].lower() + "s": int(match[1])}))
    if age.lower() in ("yesterday", "today"):
        return base.iso(now - timedelta(days=int(age.lower() == "yesterday")))
    try:
        return base.iso(datetime.strptime(age, "%d/%m/%Y").date())
    except ValueError:
        return base.iso(age)


def _item(j: dict, limit: int, local: bool = False) -> dict | None:
    jid, path = str(j.get("id")), j.get("url") or ""
    match = _DETAIL.fullmatch(path)
    # Featured (Top/Premium) ads are ordinary job ads, but paid placements are shown outside the requested area
    # (the Perth fixture has a promoted job in Victoria). So in an area search they are skipped; in a nationwide
    # search nothing is out of area and they are kept, for coverage.
    if (j.get("featured") and local) or not match or match[1] != jid:
        return None
    listed = _listed(j.get("age") or "")
    if not base.recent(listed, limit):
        return None
    poster = j.get("adPosterData") or {}
    company = poster.get("companyName") or poster.get("businessName") or poster.get("name")
    fields = {}
    for field in j.get("listingDetails") or []:
        key = field.get("label") or field.get("icon") or ""
        fields[key.lower()] = base.plain(field.get("value") or "")
    url = _url(path)
    _paths[jid] = path
    # Gumtree already filters by location ID. Suburb names often omit the capital city.
    return base.feed_item(NAME, "", jid, title=base.plain(j.get("mainHeading") or ""), url=url,
                          company=base.plain(company or fields.get("company") or fields.get("company name", "")),
                          location=base.plain((j.get("location") or {}).get("text") or ""), listed=listed,
                          teaser=base.guarded(j.get("description") or ""),
                          work_type=fields.get("iconproductsbriefcase") or fields.get("work type", ""),
                          salary=fields.get("iconpaymentcoin") or fields.get("salary", ""))


def search(search: dict[str, Any], max_age_days: int) -> list[dict[str, Any]]:
    jobs = {}
    try:
        path = _search_path(search)
        visited = set()
        pages = int(search.get("max_pages", 1))
        if pages < 1:
            raise ValueError("max_pages must be positive")
        for _ in range(pages):
            if not path or path in visited:
                break
            if not _SEARCH.fullmatch(path):
                raise ValueError("invalid search page")
            visited.add(path)
            visited_path = path
            code, html = _get(path)
            if code != 200:
                raise ValueError(f"HTTP {code}")
            data = _props(html)["searchData"]
            for listing in data["results"]["listings"]:
                item = _item(listing, base.age_limit(search, max_age_days), bool(re.search(r"c9302l", visited_path)))
                if item:
                    jobs.setdefault(item["id"], item)
            path = (data.get("pager") or {}).get("nextPageUrl")
    except (ValueError, TypeError, AttributeError, KeyError, OverflowError) as exc:
        return [*jobs.values(), {"_error": f"gumtree {base.label(search)}: {exc}"}]
    return list(jobs.values())


def listing_id(url: str) -> str:
    u = urlsplit(url)
    match = _DETAIL.fullmatch(u.path)
    if (u.netloc.lower() not in ("gumtree.com.au", "www.gumtree.com.au") or u.scheme not in ("http", "https")
            or u.query or not match):
        return ""
    try:
        _url(u.path)
    except ValueError:
        return ""
    return match[1]


def remember(job_id: str, url: str) -> bool:
    if not job_id or listing_id(url) != job_id:
        return False
    _paths[job_id] = urlsplit(url).path
    return True


def _read(job_id: str):
    try:
        if not re.fullmatch("[0-9]+", str(job_id)):
            raise ValueError("invalid id")
        # A fresh process has an empty path cache: the "other" category path is only a guess (the fixture shows it
        # for one ad), so a 404 on a guessed path means "could not tell", never "closed".
        guessed = str(job_id) not in _paths
        code, html = _get(_paths.get(str(job_id), f"/web/listing/other/{job_id}"))
        if code in (404, 410):
            return (None if guessed else False), None, ""
        if code != 200:
            return None, None, ""
        props = _props(html)
        ad = (props.get("vipData") or {}).get("data") or {}
        if props.get("statusCode") in (404, 410) or ad.get("status") in ("REMOVED", "DELETED", "EXPIRED"):
            return False, None, ""
        posting = next((p for p in _scripts(html, "application/ld+json")
                        if isinstance(p, dict) and p.get("@type") == "JobPosting"), {})
        if posting or ad.get("status") == "ACTIVE":
            closes = base.iso(posting.get("validThrough") or ad.get("validThrough"))[:10] or None
            text = base.guarded(posting.get("description") or ad.get("description") or "")
            return not (closes and closes < time.strftime("%Y-%m-%d")), closes, text
        if re.search(r"(?:ad|listing) (?:has been removed|is no longer available|has expired)", html, re.I):
            return False, None, ""
    except (ValueError, TypeError, AttributeError):
        pass
    return None, None, ""


def detail(job_id: str, url: str = "") -> str:
    if url and not remember(job_id, url):
        return ""
    return _read(job_id)[2]


def alive(job_id: str) -> tuple[bool | None, str | None]:
    return _read(job_id)[:2]
