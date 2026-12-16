"""PageUp employer portals: one public RSS request per search, with full ad text.

The careers.pageuppeople.com robots rules permit public listings and job pages.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import urlsplit

from sources import base

NAME, COUNTRY, NEEDS_LOGIN = "pageup", "*", False
DESCRIPTION = "PageUp employer job boards (public RSS, one portal per search)"
KEYS = "client, portal, lang, keywords, company, location, max_age_days"
APPLY = ("external", "pageup")

SITE = "https://careers.pageuppeople.com"
NS = {"job": "http://pageuppeople.com/"}
SEGMENT = re.compile(r"[A-Za-z0-9_-]+")
SALARY = re.compile(r"(?:remuneration|salary(?: range)?):\s*(\$[\d,.]+(?:\s+[-–—]\s+\$[\d,.]+)?)", re.I)
_last_descriptions: dict[str, str] = {}
_APPLY_LINK = re.compile(r"""<a\b[^>]*\sclass\s*=\s*["'](?:[^"']*\s)?apply-link(?=[\s"'])""", re.I)


def _allowed(url: str) -> bool:
    try:
        parts = urlsplit(url)
        return parts.scheme == "https" and bool(re.fullmatch(
            r"(?:[a-z0-9-]+\.)*pageuppeople\.com", parts.netloc, re.I))
    except ValueError:
        return False


def _date(value: str) -> str:
    try:
        return base.iso(parsedate_to_datetime(value).isoformat())
    except (ValueError, OverflowError):
        return ""


def _feed(portal: str) -> tuple[int, ET.Element | None, bool]:
    code, body = base.http_get(f"{SITE}/{portal}/rss", redirect_ok=_allowed)
    if code != 200:
        return code, None, base.challenged(code, body)
    try:
        channel = ET.fromstring(body).find("channel")
    except (ET.ParseError, ValueError):
        channel = None
    return code, channel, channel is None and base.challenged(code, body)


def _field(item: ET.Element, name: str) -> str:
    return item.findtext(name, default="", namespaces=NS).strip()


def _reference(item: ET.Element) -> str:
    ref = _field(item, "job:refNo")
    if ref:
        return ref
    for name in ("link", "guid"):
        match = re.search(r"/job/(\d+)(?:[/#?]|$)", _field(item, name))
        if match:
            return match.group(1)
    return ""


def _description(item: ET.Element) -> str:
    return base.guarded(_field(item, "job:description")) or base.guarded(_field(item, "description"))


def search(search: dict[str, Any], max_age_days: int) -> list[dict[str, Any]]:
    client = str(search.get("client") or "").strip()
    parts = (client, str(search.get("portal") or "cw").strip(), str(search.get("lang") or "en").strip())
    if not all(SEGMENT.fullmatch(part) for part in parts):
        return [{"_error": "pageup: the search needs a valid `client`, `portal` and `lang`"}]
    portal = "/".join(parts)
    label = base.label(search)
    code, channel, blocked = _feed(portal)
    if blocked:
        return [{"_error": f"pageup {label}: blocked or challenged"}]
    if code != 200:
        return [{"_error": f"pageup {label}: HTTP {code}"}]
    if channel is None:
        return [{"_error": f"pageup {label}: invalid RSS"}]

    out = []
    _last_descriptions.clear()
    limit = base.age_limit(search, max_age_days)
    words = str(search.get("keywords") or "").casefold().split()
    company = base.plain(str(search.get("company") or client))
    for item in channel.findall("item"):
        ref = _reference(item)
        title = base.plain(_field(item, "title"))
        if not SEGMENT.fullmatch(ref) or not title:
            continue
        listed = _date(_field(item, "pubDate"))
        place = base.plain(_field(item, "job:location"))
        if not base.recent(listed, limit) or not base.place_ok(search, place):
            continue
        description = _description(item)
        teaser = base.guarded(_field(item, "description"))
        searchable = f"{title} {teaser} {description}".replace(base.GUARD_MARK, "").casefold()
        if not all(word in searchable for word in words):
            continue
        salary = base.plain(_field(item, "job:salary"))
        if not salary and (match := SALARY.search(description)):
            salary = match.group(1)
        url = _field(item, "link") or _field(item, "guid")
        if url and not _allowed(url):
            continue
        if not url:
            url = f"{SITE}/{portal}/job/{ref}"
        job = base.feed_item(
            NAME, portal, ref, title=title, company=company, location=place,
            url=url, listed=listed, closes=_date(_field(item, "job:closingDate"))[:10] or None,
            work_type=base.plain(_field(item, "job:workType")), salary=salary,
            **base.description_item(description))
        if teaser:
            job["teaser"] = teaser
        _last_descriptions[job["id"]] = description
        out.append(job)
    return out


def _job_parts(job_id: str) -> tuple[str, str]:
    parts = job_id.split("/")
    if len(parts) != 4 or not all(SEGMENT.fullmatch(part) for part in parts):
        return "", ""
    return "/".join(parts[:3]), parts[3]


def detail(job_id: str) -> str:
    if job_id in _last_descriptions:
        return _last_descriptions[job_id]
    portal, ref = _job_parts(job_id)
    if not portal:
        return ""
    _, channel, _ = _feed(portal)
    if channel is not None:
        for item in channel.findall("item"):
            if _reference(item) == ref:
                return _description(item)
    return ""


def alive(job_id: str) -> tuple[bool | None, str | None]:
    portal, ref = _job_parts(job_id)
    if not portal:
        return None, None
    code, body = base.http_get(f"{SITE}/{portal}/job/{ref}", redirect_ok=_allowed)
    if code in (404, 410):
        return False, None
    # PageUp initially hides the entire body until its JavaScript has initialised.
    has_ad = bool(_APPLY_LINK.search(body)
                  or re.search(r"\bjob (?:no\.?|number):(?:\s|<[^>]+>)*" + re.escape(ref) + r"\b", body, re.I)
                  or re.search(r'"@type"\s*:\s*"JobPosting"', body, re.I))
    if base.challenged(code, body, has_content=has_ad) or code != 200:
        return None, None
    text = base.plain(re.sub(r"<body\b[^>]*>", "<body>", body, count=1, flags=re.I)).casefold()
    if "no longer available" in text or "applications have closed" in text:
        return False, None
    if has_ad or re.search(r"\bapply now\b", text):
        return True, None
    return None, None
