"""ACT Government Jobs: public RSS discovery, with vacancy pages read on demand."""
from __future__ import annotations

import posixpath
import re
import sqlite3
import time
import urllib.request
import xml.etree.ElementTree as ET
from contextlib import closing
from email.utils import parsedate_to_datetime
from functools import lru_cache
from html.parser import HTMLParser
from typing import Any
from urllib.parse import unquote, urljoin, urlsplit

from common import data_dir
from sources import base

NAME, COUNTRY, NEEDS_LOGIN = "actgov", "au", False
DESCRIPTION = "ACT Government Jobs (public RSS; all vacancies by default)"
KEYS = "keywords, feed, location"

SITE = "https://www.jobs.act.gov.au"
DEFAULT_FEED = SITE + "/rss/subscribe?search_page_449671_submit_button=all"
CRAWL_DELAY = 20
LOCATION = "Australian Capital Territory"
BLOCKED = re.compile(
    r"captcha|cf-chl-|challenge-platform|just a moment|access denied|request (?:blocked|rejected)"
    r"|you have been blocked|verify (?:that )?you(?: are|'re) (?:a )?human|checking your browser"
    r"|(?:^|>\s*)(?:security )?(?:challenge|blocked)\b|enable javascript and cookies", re.I)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """Keep redirects from bypassing the path check and the crawl delay."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_opener = urllib.request.build_opener(NoRedirect())


def _allowed(url: str) -> bool:
    parts = urlsplit(url)
    path = posixpath.normpath("/" + unquote(parts.path).lstrip("/")).casefold()
    return (parts.scheme == "https" and parts.netloc.lower() == "www.jobs.act.gov.au"
            and not path.startswith("/search") and not any(c in url for c in "\r\n\t\\"))


def _database():
    return closing(sqlite3.connect(data_dir() / ".actgov-crawl.sqlite3", timeout=60))


def _get(url: str) -> tuple[int, str]:
    if not _allowed(url):
        return 400, ""
    # Discover, triage and prepare are separate commands. Share the timestamp and
    # serialize requests across processes using the same harness data directory.
    try:
        with _database() as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS request_clock (id INTEGER PRIMARY KEY, started REAL)")
            last = db.execute("SELECT started FROM request_clock WHERE id = 1").fetchone()
            if last:
                delay = CRAWL_DELAY - (time.time() - last[0])
                if delay > 0:
                    time.sleep(delay)
            db.execute("INSERT OR REPLACE INTO request_clock VALUES (1, ?)", (time.time(),))
            return base.http_get(url, opener=_opener)
    except sqlite3.Error:
        return 0, ""


def _listed(raw: str) -> str:
    try:
        return base.iso(parsedate_to_datetime(raw).isoformat())
    except (ValueError, TypeError, OverflowError):
        return ""


def search(search: dict[str, Any], max_age_days: int) -> list[dict[str, Any]]:
    feed = search.get("feed") or DEFAULT_FEED
    if not isinstance(feed, str) or not feed:
        return [{"_error": "actgov: set feed to a vacancy RSS URL from https://www.jobs.act.gov.au/rss"}]
    try:
        code, body = _get(feed)
        if code != 200:
            return [{"_error": f"actgov: HTTP {code}"}]
        channel = ET.fromstring(body).find("channel")
        if channel is None:
            raise ValueError("missing RSS channel")
    except (ET.ParseError, ValueError, TypeError):
        return [{"_error": "actgov: invalid RSS feed or URL"}]

    terms = str(search.get("keywords") or "").casefold().split()
    out = []
    seen = set()
    for item in channel.findall("item"):
        link = (item.findtext("link") or "").strip()
        guid = item.find("guid")
        if not link and guid is not None and guid.get("isPermaLink", "true").lower() == "true":
            link = (guid.text or "").strip()
        if not link:
            continue
        try:
            url = urljoin(feed, link)
            if not _allowed(url):
                continue
            parts = urlsplit(url)
        except ValueError:
            continue
        if not parts.path.strip("/"):
            continue
        heading = base.plain(item.findtext("title", ""))
        grade, _, salary = heading.partition(" -- ")
        description = base.guarded(item.findtext("description", ""))
        role, *details = description.removesuffix(base.GUARD_MARK).strip().split(" -- ")
        labels = {}
        work_type = ""
        for field in details:
            if field.startswith("[") and field.endswith("]"):
                work_type = field[1:-1]
            else:
                key, _, value = field.partition(":")
                labels[key.casefold()] = value.strip()
        path = parts.path.strip("/").split("/")
        company = "ACT Government"
        if len(path) >= 4 and path[0] == "jobs":
            company = base.plain(unquote(path[1]).replace("-", " ")).title().replace(" And ", " and ")
            if not work_type and path[2] in ("temporary", "permanent"):
                work_type = path[2].title()
        job_id = labels.get("position no") or path[-1]
        name, _, contact = labels.get("contact officer", "").partition(" on ")
        phone, _, email = contact.partition(" or ")
        if "@" in phone and not email:
            email, phone = phone, ""
        title = role or heading
        listed = _listed(item.findtext("pubDate", ""))
        text = " ".join((heading, description.replace(base.GUARD_MARK, ""), company, work_type)).casefold()
        if (not title or job_id in seen or not all(term in text for term in terms)
                or not base.recent(listed, max_age_days) or not base.place_ok(search, LOCATION, "ACT")):
            continue
        seen.add(job_id)
        # Even long RSS descriptions contain only metadata. Fetch the ad on demand.
        out.append(base.feed_item(
            NAME, "", job_id, title=title, company=company, location=LOCATION, url=url,
            listed=listed, classification=grade, salary=salary, work_type=work_type,
            contact_name=name, contact_phone=phone, contact_email=email,
            closes=base.iso(labels.get("closing date"))[:10], teaser=description[:300]))
    # Later commands receive only the position number, without the directorate path.
    if out:
        try:
            with _database() as db, db:
                db.execute("BEGIN IMMEDIATE")
                db.execute("CREATE TABLE IF NOT EXISTS vacancies (id TEXT PRIMARY KEY, url TEXT, closes TEXT)")
                if "closes" not in {col[1] for col in db.execute("PRAGMA table_info(vacancies)")}:
                    db.execute("ALTER TABLE vacancies ADD COLUMN closes TEXT")
                db.executemany("INSERT OR REPLACE INTO vacancies (id, url, closes) VALUES (?, ?, ?)",
                               ((job["id"], job["url"], job["closes"]) for job in out))
        except sqlite3.Error:
            return [{"_error": "actgov: could not save vacancy URLs"}]
    return out


def _job_page(job_id: str) -> tuple[int, str, str | None]:
    closes = None
    try:
        if "/" in job_id:  # Previously saved path-based IDs.
            url = f"{SITE}/{job_id}"
        else:
            with _database() as db:
                # Older caches have only id and url until the next discovery.
                row = db.execute("SELECT * FROM vacancies WHERE id = ?", (job_id,)).fetchone()
            if not row:
                return 0, "", None
            url = row[1]
            closes = row[2] or None if len(row) > 2 else None
        code, body = _get(url)
        if code == 200 and BLOCKED.search(body):
            return 0, "", None
        return code, body, closes
    except (sqlite3.Error, ValueError):
        return 0, "", None


@lru_cache(maxsize=32)
def _page_for_detail_or_route(job_id: str) -> tuple[int, str]:
    return _job_page(job_id)[:2]


def detail(job_id: str) -> str:
    code, body = _page_for_detail_or_route(job_id)
    if code != 200:
        return ""
    main = re.search(r"<main\b[^>]*>(.*?)</main\s*>", body, re.I | re.S)
    return base.guarded(main.group(1) if main else body)


class ApplyLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.href = ""
        self.label: list[str] = []
        self.links: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            attrs = dict(attrs)
            self.href = attrs.get("href") or ""
            self.label = [attrs.get("aria-label") or ""]

    def handle_data(self, data):
        if self.href:
            self.label.append(data)

    def handle_endtag(self, tag):
        if tag == "a":
            if self.href and re.match(r"\s*apply\b", "".join(self.label), re.I):
                self.links.append(self.href)
            self.href = ""


def route(job_id: str) -> tuple[str, str] | None:
    from applyroute import ats_of

    code, body = _page_for_detail_or_route(job_id)
    if code == 200:
        links = ApplyLinks()
        links.feed(body)
        for href in links.links:
            try:
                parts = urlsplit(href)
                if parts.scheme == "mailto" and "@" in parts.path:
                    return "external", "email"
                if parts.scheme in ("http", "https", "") and parts.hostname:
                    if parts.hostname != "www.jobs.act.gov.au":
                        return "external", ats_of(href)
            except ValueError:
                continue
    return None


def alive(job_id: str) -> tuple[bool | None, str | None]:
    code, body, closes = _job_page(job_id)
    if code in (404, 410):
        return False, None
    return (True, closes) if code == 200 and base.plain(body) else (None, None)
