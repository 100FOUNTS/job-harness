"""I WORK FOR SA. The public search form loads the entire board in one anonymous session."""
from __future__ import annotations

import html
import json
import re
import sqlite3
import time
import urllib.parse
import urllib.request
from contextlib import closing
from datetime import datetime
from typing import Any

from common import data_dir
from sources import base

NAME, COUNTRY, NEEDS_LOGIN = "sagov", "au", False
DESCRIPTION = "I WORK FOR SA (South Australian government vacancies)"
KEYS = "keywords, location, max_age_days"
DETAIL_DELAY = (2.0, 2.5)
HOME = "https://www.iworkfor.sa.gov.au/"
API = HOME + "iworkforsa/api/jobs.php"
AD = HOME + "page.php?pageID=160&AdvertID="
CRAWL_DELAY = 2  # robots.txt Crawl-delay, kept between commands too
# Search form c_181[] and c_185[].
TYPES = {40484: "Full time", 40485: "Part time", 40695: "Casual", 40696: "Long Term Contract",
         40697: "Ongoing", 40698: "Short Term Contract"}


def _wait_turn(pace: "_Pace") -> None:
    """Keep CRAWL_DELAY seconds between our requests, across processes too: discover, triage and prepare are
    separate commands. The timestamp lives in a small SQLite file in the harness data directory, and the lock is
    held while waiting so two commands running together take turns."""
    try:
        with closing(sqlite3.connect(data_dir() / ".sagov-crawl.sqlite3", timeout=60)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS request_clock (id INTEGER PRIMARY KEY, started REAL)")
            row = db.execute("SELECT started FROM request_clock WHERE id = 1").fetchone()
            last = max(row[0] if row else 0, pace.last or 0)
            delay = min(CRAWL_DELAY, CRAWL_DELAY - (time.time() - last)) if last else 0
            if delay > 0:
                time.sleep(delay)
            pace.last = time.time()
            db.execute("INSERT OR REPLACE INTO request_clock VALUES (1, ?)", (pace.last,))
    except (sqlite3.Error, OSError):  # no usable data directory: at least pace this process
        if pace.last:
            delay = CRAWL_DELAY - (time.time() - pace.last)
            if delay > 0:
                time.sleep(delay)
        pace.last = time.time()


class _Pace(urllib.request.BaseHandler):
    """urllib runs this hook again on each redirect, including pageID=160 → /jb/page/…"""
    last = None

    def https_request(self, req):
        _wait_turn(self)
        if req.full_url == API:
            req.add_unredirected_header("Accept", "application/json")
            req.add_unredirected_header("X-IWFSA-Modern", "1")
            req.add_unredirected_header("Referer", HOME)
        return req

    http_request = https_request


class _Board:
    def __init__(self):
        self.opener = urllib.request.build_opener(_Pace(), urllib.request.HTTPCookieProcessor())
        self.started = False
        self.blocked = False
        self.jobs = {}
        self.expires = 0
        self.routes = {}
        self.pages = {}

    def get(self, url):
        if self.blocked:  # a challenge page: stop, do not call the API
            return 403, ""
        if not self.started:
            code, body = base.http_get(HOME, opener=self.opener)
            if base.challenged(code, body):
                self.blocked = True
                return 403, ""
            if code != 200:
                return code, ""
            self.started = True
        return base.http_get(url, opener=self.opener)

    def load(self):
        # Share one snapshot across saved searches and batches of availability checks.
        if time.monotonic() < self.expires:
            return None
        code, body = self.get(API)
        if self.blocked:
            return "blocked or challenged: stopped without calling the API"
        if code != 200:
            if base.challenged(code, body):
                self.blocked = True
                return "blocked or challenged"
            return f"HTTP {code}"
        try:
            data = json.loads(body)
            rows = data["jobs"]
            jobs = {str(row["advert_id"]): row for row in rows}
            if (not isinstance(rows, list) or len(jobs) != len(rows) or len(rows) != data.get("total", len(rows))
                    or not all(jid.isdecimal() for jid in jobs)):
                return "incomplete board"
        except (ValueError, KeyError, TypeError):
            if base.challenged(code, body):
                self.blocked = True
                return "blocked or challenged"
            return "invalid board"
        self.routes.clear()
        self.pages.clear()
        self.jobs = jobs
        self.expires = time.monotonic() + 60
        return None


_board = _Board()


def start_run() -> None:
    global _board
    _board = _Board()


def _external(row):
    url = row.get("external_url") or ""
    return url if isinstance(url, str) and re.match(r"https?://[\w.-]+(?:/|$)", url, re.I) else ""


def search(search: dict[str, Any], max_age_days: int) -> list[dict[str, Any]]:
    if error := _board.load():
        return [{"_error": f"{NAME} {base.label(search)}: {error}"}]
    try:
        return _filter(search, max_age_days)
    except (TypeError, AttributeError, ValueError):
        return [{"_error": f"{NAME} {base.label(search)}: invalid listing fields"}]


def _filter(search, max_age_days):
    words = str(search.get("keywords") or "").casefold().split()
    items = []
    for jid, row in _board.jobs.items():
        if not base.recent(row.get("posted_at"), base.age_limit(search, max_age_days)):
            continue
        location = base.plain(", ".join(row.get("locations") or []))
        if not base.place_ok(search, location):
            continue
        title = base.plain(row.get("title") or "")
        agency = base.plain(row.get("agency") or "")
        classification = base.plain(", ".join(row.get("classification") or []))
        fields = f"{title} {agency} {classification} {row.get('reference', '')}".casefold()
        if not all(word in fields for word in words):
            continue
        ids = (row.get("job_type_ids") or []) + (row.get("position_status_ids") or [])
        items.append(base.feed_item(NAME, "", jid, title=title, company=agency, location=location,
                                    listed=base.iso(row.get("posted_at")), closes=base.iso(row.get("closes_at"))[:10],
                                    url=_external(row) or AD + jid,
                                    salary=base.plain(", ".join(row.get("salary") or [])),
                                    classification=classification, work_type=", ".join(TYPES[i] for i in ids if i in TYPES)))
    return items


def _ats(url):
    from applyroute import ats_of
    return "external", ats_of(url)


def _page(job_id):
    if job_id in _board.pages:
        return _board.pages[job_id]
    code, body = _board.get(AD + urllib.parse.quote(job_id, safe=""))
    ad = re.search(r"""<div class=['"]aContainer['"]>""", body, re.I)
    if base.challenged(code, body, has_content=bool(ad)):
        return 403, ""
    if code != 200:
        return code, ""
    # Only inspect application controls. The page defines notifyRedirect even for on-site ads.
    redirect = re.search(r"""notifyRedirect\(\s*['"](https?://[^'"]+)""", body, re.I)
    if not redirect:
        redirect = re.search(r"""<(?:input|a)\b(?=[^>]*\bapplyBtn\b)[^>]*?(?:href=|window\.open\()\s*['"](https?://[^'"]+)""",
                             body, re.I)
    if not redirect:
        redirect = re.search(r"""<a\b[^>]*href=['"](https?://[^'"]+)['"][^>]*>\s*Apply(?: now)?\s*</a>""", body, re.I)
    if redirect:
        _board.routes[job_id] = _ats(html.unescape(redirect[1]))
    elif re.search(r"""name=['"]applyBtn['"]""", body, re.I):
        _board.routes[job_id] = ("external", "bigredsky")
    if ad:
        content = re.split(r"""<!--\s*<div class=['"]aFooter['"]|<div class=['"]mobile-option-btn['"]""",
                           body[ad.end():], maxsplit=1, flags=re.I)[0]
        if text := base.guarded(content):
            if len(_board.pages) >= 32:
                _board.pages.pop(next(iter(_board.pages)))
            _board.pages[job_id] = (code, text)
            return code, text
    text = base.plain(body)
    return code, text if _closed(text) else ""


def _closed(text):
    return re.search(r"^(?:404 )?(?:not found|closed)\b|(?:page|advert(?:isement)?|vacancy|position|job|applications?) (?:is |was |has |have |has been )?"
                     r"(?:closed|expired|not found|no longer available|withdrawn)", text, re.I)


def detail(job_id: str) -> str:
    # Ads on an employer's own site have no text here. Load the board in a fresh process too; without it
    # we cannot tell them from on-site ads, so ask for nothing.
    if _board.load() or _external(_board.jobs.get(job_id, {})):
        return ""
    _, text = _page(job_id)
    return "" if _closed(text) else text


def route(job_id: str) -> tuple[str, str] | None:
    if job_id in _board.routes:
        return _board.routes[job_id]
    if _board.load():
        return None
    if url := _external(_board.jobs.get(job_id, {})):
        return _ats(url)
    if job_id in _board.jobs:
        _page(job_id)
    return _board.routes.get(job_id)


def alive(job_id: str) -> tuple[bool | None, str | None]:
    if _board.load():
        return None, None
    row = _board.jobs.get(job_id)
    if row is None:
        return False, None
    closing = base.listed_at(row.get("closes_at"))
    if not _external(row):
        code, text = _page(job_id)
        if code in (404, 410) or _closed(text):
            return False, None
        if code != 200 or not text:
            return None, None
        match = re.search(r"Applications close:\s*(\d+/\d+/\d{4})", text, re.I)
        if match:
            try:
                closing = datetime.strptime(match[1], "%d/%m/%Y")
            except ValueError:
                pass
    return True, closing.date().isoformat() if closing else None
