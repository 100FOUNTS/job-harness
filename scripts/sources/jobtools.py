"""Public Careers Vic and Queensland SmartJobs listings on Jobtools.

Only the public search and vacancy paths are used, including for redirects.
"""
from __future__ import annotations

import html
import json
import random
import re
import time
from datetime import datetime
from typing import Any
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

from sources import base

NAME, COUNTRY, NEEDS_LOGIN = "jobtools", "au", False
DESCRIPTION = "Careers Vic and Queensland SmartJobs (public government vacancies)"
KEYS = "board (vic or qld), keywords, pages, location"
DETAIL_DELAY = (1.5, 3.0)

BOARDS = {
    "vic": ("https://jobs.careers.vic.gov.au", "14188"),
    "qld": ("https://smartjobs.qld.gov.au", "14904"),
}
SEARCH_PATH = "/jobtools/jncustomsearch.searchResults"
DETAIL_PATH = "/jobtools/jncustomsearch.viewFullSingle"
QLD_PATH = re.compile(r"/jobs/(QLD-[0-9]+-[0-9]{2})")
NEXT_OFFSET = re.compile(r"in_pg\.value\s*=\s*([0-9]{1,8})\s*;\s*document\.resultsform\.in_nav\.value\s*=\s*['\"]next_set", re.I)
ROW = {
    "vic": re.compile(r'<li\b[^>]*class="job-item"[^>]*>(.*?)(?=</li>|<li\b[^>]*class="job-item")', re.I | re.S),
    "qld": re.compile(r'<li\b[^>]*>\s*(<h3\b.*?)(?=</li>\s*(?:<!--[^>]*-->\s*)*(?:<li\b[^>]*>\s*<h3\b|</ol>))', re.I | re.S),
}
ROUTES: dict[str, tuple[str, str]] = {}


def match(pattern: str, body: str) -> str:
    found = re.search(pattern, body, re.I | re.S)
    return found[1] if found else ""


def marked(body: str, tag: str, marker: str, attribute: str = "class") -> str:
    return match(rf'<{tag}\b[^>]*\b{attribute}=["\'][^"\']*\b{marker}\b[^"\']*["\'][^>]*>(.*?)</{tag}\s*>', body)


def date_iso(raw: str) -> str:
    raw = raw.strip()
    date = base.listed_at(raw)
    if date:
        return date.date().isoformat()
    for fmt in ("%d-%b-%Y", "%d %B %Y", "%d %b %Y", "%A, %d %B %Y"):
        try:
            return datetime.strptime(raw, fmt).date().isoformat()
        except ValueError:
            continue
    return ""


def _allowed(board: str, url: str) -> bool:
    try:
        target = urlsplit(url)
    except ValueError:
        return False
    return (f"{target.scheme}://{target.netloc}" == BOARDS[board][0]
            and "in_savejob" not in {key.lower() for key in parse_qs(target.query, keep_blank_values=True)}
            and (target.path.lower() in (SEARCH_PATH.lower(), DETAIL_PATH.lower())
                 or board == "qld" and bool(QLD_PATH.fullmatch(target.path))))


def public_get(board: str, path: str, **params: Any) -> tuple[int, str]:
    site, organ = BOARDS[board]
    if path in (SEARCH_PATH, DETAIL_PATH):
        path += "?" + urlencode({"in_organid": organ, **params})
    url = site + path

    def allowed(url: str) -> bool:
        return _allowed(board, url)

    return base.http_get(url, redirect_ok=allowed) if allowed(url) else (0, "")


def detail_url(board: str, jid: str) -> str:
    site, organ = BOARDS[board]
    if board == "qld" and QLD_PATH.fullmatch(f"/jobs/{jid}"):
        return f"{site}/jobs/{jid}"
    if jid.isascii() and jid.isdecimal():
        return site + DETAIL_PATH + "?" + urlencode({"in_organid": organ, "in_jnCounter": jid})
    return ""


def link_id(url: str) -> str:
    """The discovery ID of an allowed public vacancy URL."""
    for board, (_, organ) in BOARDS.items():
        if not _allowed(board, url):
            continue
        target = urlsplit(url)
        if board == "qld" and (ref := QLD_PATH.fullmatch(target.path)):
            return f"qld/{ref[1]}"
        if target.path.lower() == DETAIL_PATH.lower():
            query = {key.lower(): vals[0] for key, vals in parse_qs(target.query).items()}
            jid = query.get("in_jncounter", "")
            if query.get("in_organid", organ) == organ and jid.isascii() and jid.isdecimal():
                return f"{board}/{jid}"
    return ""


def salary(body: str) -> str:
    # SmartJobs renders these display fields in JavaScript. Read numeric values as data.
    ranges = []
    for start, end, unit in ((1, 2, "yearly"), (3, 4, "fortnightly")):
        low, high = (match(rf"\bsal{i}\s*=\s*'([0-9]+(?:\.[0-9]+)?)'", body) for i in (start, end))
        if low and high:
            ranges.append(f"${low} - ${high} ({unit})")
    return " / ".join(ranges)


def listing(board: str, row: str, agency: str) -> dict[str, Any] | None:
    heading = match(r"<h[23]\b[^>]*>(.*?)</h[23]>", row)
    href = html.unescape(match(r'<a\b[^>]*\shref\s*=\s*["\']([^"\']+)["\']', heading))
    source, jid = base.split_id(link_id(urljoin(BOARDS[board][0] + SEARCH_PATH, href)))
    if source != board:
        return None
    url = detail_url(board, jid)
    anchor = match(r"<a\b[^>]*>(.*?)</a>", heading)
    if not url or not anchor:
        return None

    if board == "qld":
        title = base.plain(match(r"<strong\b[^>]*>(.*?)</strong>", anchor) or anchor)
        company = base.plain(re.sub(r"<strong\b[^>]*>.*?</strong>", "", anchor, count=1, flags=re.I | re.S)).lstrip(", ")
        location = ", ".join(base.plain(v) for v in re.findall(r'<strong\b[^>]*class="locality"[^>]*>(.*?)</strong>', row, re.I | re.S))
        dates = {kind.lower(): date_iso(value) for kind, value in re.findall(
            r'<time\b[^>]*class="date-(closes|posted)"[^>]*datetime="([^"]+)"', row, re.I)}
        closes = dates.get("closes", "")
        work_type = base.plain(marked(heading, "span", "type"))
        pay = salary(marked(row, "span", "salary"))
        classification = base.plain(marked(row, "strong", "grade"))
        teaser = base.guarded(marked(row, "div", "search-description"))
        listed = dates.get("posted", "")
    else:
        fields = {base.plain(k).lower().rstrip(":"): base.plain(v) for k, v in re.findall(
            r'<p\b[^>]*>\s*<span\b[^>]*class="label"[^>]*>(.*?)</span>(.*?)</p>', row, re.I | re.S)}
        title = base.plain(anchor)
        company = fields.get("agency") or fields.get("department") or fields.get("organisation") or agency
        location = base.plain(re.sub(r'<span\b[^>]*class="sr-only"[^>]*>.*?</span>', "",
                                     marked(row, "p", "loc-mark"), flags=re.I | re.S))
        closes = date_iso(fields.get("closing date", ""))
        work_type = fields.get("work type", "")
        pay = fields.get("salary range") or fields.get("salary", "")
        classification = fields.get("classification", "")
        teaser = ""
        listed = date_iso(fields.get("date posted", ""))
    return base.feed_item(NAME, board, jid, title=title, company=company, location=location, url=url,
                          listed=base.iso(listed), closes=closes, salary=pay, work_type=work_type,
                          classification=classification, teaser=teaser) if title else None


def search(search: dict[str, Any], max_age_days: int) -> list[dict[str, Any]]:
    label = base.label(search)
    board = search.get("board")
    if board not in ("vic", "qld"):
        return [{"_error": f"{NAME} {label}: board must be vic or qld"}]
    pages = search.get("pages", 2)
    if type(pages) is not int or pages < 1:
        return [{"_error": f"{NAME} {label}: pages must be a positive integer"}]
    params = {"in_jobDate": "All"}
    if search.get("keywords"):
        params["in_skills"] = str(search["keywords"])
    out: list[dict[str, Any]] = []
    seen = set()
    offset = 0
    for index in range(pages):
        if index:
            time.sleep(random.uniform(*DETAIL_DELAY))
            params.update(in_pg=str(offset), in_nav="next_set")
        code, body = public_get(board, SEARCH_PATH, **params)
        agency = base.plain(match(r'<meta\b[^>]*property="og:site_name"\s+content="Careers at the ([^"]+)"', body))
        listed = []
        for row in ROW[board].findall(body):
            try:
                item = listing(board, row, agency)
            except ValueError:  # malformed href
                continue
            if item:
                listed.append(item)
        if base.challenged(code, body, has_content=bool(listed)):
            return out + [{"_error": f"{NAME} {label}: blocked or challenged"}]
        if code != 200:
            return out + [{"_error": f"{NAME} {label}: HTTP {code}"}]
        fresh = False
        for item in listed:
            if item["id"] in seen:
                continue
            seen.add(item["id"])
            fresh = True
            if base.place_ok(search, item["location"]) and base.recent(item["listed"], base.age_limit(search, max_age_days)):
                out.append(item)
        next_offsets = [int(n) for n in NEXT_OFFSET.findall(body) if int(n) > offset]
        if not fresh or not next_offsets:
            break
        offset = min(next_offsets)
    return out


def job_posting(body: str) -> dict[str, Any]:
    for raw in re.findall(r'<script\b[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', body, re.I | re.S):
        try:
            data = json.loads(raw)
        except ValueError:
            continue
        if isinstance(data, dict) and data.get("@type") == "JobPosting":
            return data
    return {}


def apply_route(body: str) -> tuple[str, str]:
    from applyroute import ats_of

    controls = re.findall(r"<(?:input|a|button)\b[^<>]*>", body, re.I)
    for tag in controls:
        if re.search(r'\b(?:value|title|aria-label)=["\']Apply\b|\bclass=["\'][^"\']*\bapply\b', tag, re.I):
            url = match(r"""(?:location\.href\s*=\s*|\bhref\s*=\s*)["']((?:https?:)?//[^"'\s]+)""", tag)
            if url:
                try:
                    return "external", ats_of(html.unescape(url))
                except ValueError:
                    continue
    for link, label in re.findall(r'<a\b[^>]*href=["\']((?:https?:)?//[^"\']+)["\'][^>]*>(.*?)</a>', body, re.I | re.S):
        if re.match(r"apply\b", base.plain(label), re.I):
            try:
                return "external", ats_of(html.unescape(link))
            except ValueError:
                continue
    return "external", NAME


def read_ad(job_id: str) -> tuple[bool | None, dict[str, Any], tuple[str, str] | None]:
    """Read availability, ad fields and application route in one public request."""
    board, jid = base.split_id(job_id)
    if board not in BOARDS or not detail_url(board, jid):
        return None, {}, None
    code, body = (public_get(board, DETAIL_PATH, in_jnCounter=jid) if jid.isdecimal()
                  else public_get(board, f"/jobs/{jid}"))
    if code in (404, 410):
        return False, {}, None

    posting = job_posting(body)
    description = (marked(body, "div", "jobDesc") if board == "vic"
                   else marked(body, "div", "overview", "id"))
    visible = base.plain(description)
    if base.challenged(code, body, has_content=bool(visible or posting.get("description"))) or code != 200:
        return None, {}, None
    if re.match(
            r"^(?:(?:this|the) )?(?:job|vacancy|position)(?: is)? (?:no longer available|not found)\b",
            visible, re.I):
        return False, {}, None
    if not description and not posting:
        if re.search(r"(?:no longer (?:available|advertised)|(?:job|vacancy) (?:was )?not found|invalid job)", base.plain(body), re.I):
            return False, {}, None
        return None, {}, None

    fields = [(base.plain(k).rstrip(":"), base.guarded(v)) for k, v in re.findall(
        r'<tr\b[^>]*>\s*<th\b[^>]*>(.*?)</th>\s*<td\b[^>]*>(.*?)</td>\s*</tr>', body, re.I | re.S)]
    closes = date_iso(str(posting.get("validThrough", ""))) or next(
        (date_iso(value) for key, value in fields if key.lower() in ("closing date", "application close date")), "")
    if board == "qld" and not closes:
        closes = date_iso(base.plain(match(r"Closing Date:\s*<strong\b[^>]*>(.*?)</strong>", description)))
    if board == "qld" and (pay := salary(body)):
        fields.append(("Salary", pay))
    organisation = posting.get("hiringOrganization")
    if isinstance(organisation, dict) and isinstance(organisation.get("name"), str):
        fields.insert(0, ("Employer", base.guarded(organisation["name"])))
    fallback = posting.get("description")
    text = base.guarded(description or (fallback if isinstance(fallback, str) else ""))
    if fields:
        text = "\n".join([text, *(f"{k}: {v}" for k, v in fields if k and v)]).strip()
    metadata = {key.lower(): value for key, value in fields}
    title = base.plain(str(posting.get("title") or "")) or metadata.get("position title") or metadata.get("job title")
    if not title:
        # Search pages may have hidden headings and generic "Job details" headings.
        headings = re.finditer(r"<(h[12])\b[^>]*>.*?</\1\s*>", body, re.I | re.S)
        title = next((label for heading in headings if (label := base.plain(heading[0]))
                      and label.casefold() not in ("job search", "job details", "position details")), "")
    if not title:
        title = base.plain(match(r"<title\b[^>]*>(.*?)</title\s*>", body))
    ad = {"title": title, "description": text, "closes": closes,
          "company": metadata.get("employer") or metadata.get("agency") or metadata.get("department", ""),
          "location": metadata.get("workplace location") or metadata.get("location", ""),
          "listed": date_iso(str(posting.get("datePosted") or "")),
          "salary": metadata.get("salary range") or metadata.get("salary", "")}
    return not (closes and closes < time.strftime("%Y-%m-%d")), ad, apply_route(body)


def page(job_id: str) -> tuple[bool | None, str | None, str, tuple[str, str] | None]:
    active, ad, application = read_ad(job_id)
    return active, ad.get("closes") or None, ad.get("description", ""), application


def detail(job_id: str) -> str:
    _, _, description, application = page(job_id)
    if application:
        if len(ROUTES) >= 128:
            ROUTES.pop(next(iter(ROUTES)))
        ROUTES[job_id] = application
    else:
        ROUTES.pop(job_id, None)
    return description


def route(job_id: str) -> tuple[str, str] | None:
    return ROUTES.pop(job_id, None) or page(job_id)[3]


def alive(job_id: str) -> tuple[bool | None, str | None]:
    active, closes, _, _ = page(job_id)
    return active, closes
