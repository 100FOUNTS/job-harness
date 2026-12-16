"""NT Government Jobs. Only the public search form and job details are allowed here.
The full job descriptions are attachments excluded by robots.txt. Never follow links or redirects.
"""
from __future__ import annotations

import http.client
import http.cookiejar
import json
import re
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any

from sources import base

NAME, COUNTRY, NEEDS_LOGIN = "ntgov", "au", False
DESCRIPTION = "NT Government Jobs (jobs.nt.gov.au)"
KEYS = "keywords, location, max_age_days"
DETAIL_DELAY = (3.0, 4.5)
SEARCH = "https://jobs.nt.gov.au/Home/Search"
DETAIL = "https://jobs.nt.gov.au/Home/JobDetails?rtfId="
_routes: dict[str, tuple[str, str]] = {}
_next_request = 0.0
_listing_index: dict[str, dict] | None = None


def start_run() -> None:
    global _listing_index
    _listing_index = None
    _routes.clear()


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def _session():
    # The public form sets anonymous session cookies needed by the JSON POST.
    return urllib.request.build_opener(_NoRedirect(), urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))


def _request(session, url, payload=None):
    global _next_request
    headers = {"User-Agent": base.UA}
    data = None
    if payload is not None:
        headers.update({"Content-Type": "application/json; charset=utf-8", "Referer": SEARCH,
                        "X-Requested-With": "XMLHttpRequest"})
        data = json.dumps(payload).encode()
    delay = _next_request - time.monotonic()
    if delay > 0:
        time.sleep(delay)
    try:
        with session.open(urllib.request.Request(url, data=data, headers=headers), timeout=25) as response:
            return response.status, response.read().decode("utf-8-sig", errors="replace")
    except urllib.error.HTTPError as exc:
        return exc.code, ""
    except (OSError, ValueError, http.client.HTTPException):
        return 0, ""
    finally:
        _next_request = time.monotonic() + 3


def _listing(keyword):
    session = _session()
    code, _ = _request(session, SEARCH)
    if code != 200:
        return [], f"HTTP {code}"
    payload = dict.fromkeys("VacancyNumber SelectedAgencyList SelectedCategoryList SelectedLocationsList "
                            "RemunerationRangeFrom RemunerationRangeTo SelectedVacanycyType DateAdvertisedAfter "
                            "SalaryRangeFrom SalaryRangeTo JobAlertID JobAlertName EmailAlert AgencyList CategoryList "
                            "LocationsList VacanycyTypeList results jobAlerts".split())
    payload["Keyword"] = keyword
    code, body = _request(session, SEARCH, payload)
    if code != 200:
        return [], f"HTTP {code}"
    try:
        result = json.loads(body)
        rows = result["data"]
        if result["success"] is True and isinstance(rows, list) and all(
                isinstance(r, dict) and re.fullmatch(r"[0-9]+", str(r.get("rtfId"))) for r in rows):
            return rows, ""
    except (ValueError, TypeError, KeyError):
        pass
    return [], "invalid search response"


def _date(value):
    try:
        return datetime.strptime(value, "%d/%m/%Y").date().isoformat()
    except (ValueError, TypeError):
        return ""


def _item(row):
    jid = str(row["rtfId"])
    added = re.fullmatch(r"/Date\((\d+)\)/", row.get("dateAdded") or "")
    listed = base.iso(int(added[1])) if added else ""
    prices = [f"${row[k]:,.0f}" for k in ("lowestRemuneration", "highestRemuneration")
              if isinstance(row.get(k), (int, float)) and row[k] > 0]
    contact = base.plain(row.get("contactPerson"))
    email = re.search(r"[\w.+-]+@[\w.-]+\.\w+", contact)
    if row.get("RecruitmentProgramUrl") or row.get("hasRecruitmentProgramUrl"):
        ats = ""
    elif row.get("offlineApplicationsOnlyFlag") or row.get("applicationType") == "Offline Applications":
        ats = "email"
    elif row.get("canApplyOnline") or row.get("applicationType") == "Online Applications":
        ats = "erecruit"
    else:
        ats = ""
    if ats or jid not in _routes:
        _routes[jid] = ("external", ats)
    else:
        ats = _routes[jid][1]
    return base.feed_item(NAME, "", jid, title=base.plain(row.get("jobTitle")), company=base.plain(row.get("agency")),
                          location=base.plain(row.get("locations")), listed=listed, url=DETAIL + jid,
                          teaser=base.guarded(row.get("primaryObjective")), work_type=base.plain(row.get("vacancyType")),
                          salary=" - ".join(dict.fromkeys(prices)), closes=_date(row.get("closingDate")),
                          position_number=base.plain(str(row.get("positionNumber") or "")), contact=base.guarded(row.get("contactPerson")),
                          contact_email=email[0] if email else "", application_type=base.plain(row.get("applicationType")),
                          apply_route="external", apply_ats=ats)


def search(search: dict[str, Any], max_age_days: int) -> list[dict[str, Any]]:
    rows, error = _listing(search.get("keywords", ""))
    if not error:
        try:
            items = (_item(r) for r in rows if not r.get("isCanceled"))
            return [j for j in items if base.place_ok(search, j["location"])
                    and base.recent(j["listed"], base.age_limit(search, max_age_days))]
        except (ValueError, TypeError, AttributeError):
            error = "invalid vacancy data"
    return [{"_error": f"ntgov {base.label(search)}: {error}"}]


def _page(job_id):
    if not re.fullmatch(r"[0-9]+", job_id):
        return None, ""
    code, body = _request(_session(), DETAIL + job_id)
    if code in (404, 410):
        return False, ""
    if code != 200:
        return None, ""
    panel = re.search(r'<div class="jobTitle panel-title".*?(?=<span>Attachments|<span>Apply:|</form>|$)', body, re.S)
    text = base.guarded(panel[0] if panel else body)
    if re.search(r"\b(?:applications? (?:have |are )?closed|(?:job|vacancy|position|advertisement) (?:has |is )?closed|"
                 r"no longer available|not found|closes?:\s*closed)\b", text, re.I):
        return False, ""
    if text.lower().strip(" .") == "closed":
        return False, ""
    if not panel or "Primary Objective:" not in text:
        return None, ""
    if not _routes.get(job_id, ("", ""))[1]:
        apply = base.plain(body[panel.end():].split("</form>")[0])
        if "Apply Direct To Agency" in apply:
            _routes[job_id] = ("external", "email")
        elif "Apply Online" in apply:
            _routes[job_id] = ("external", "erecruit")
        elif "Apply:" in apply:
            _routes[job_id] = ("external", "")
    return True, text


def detail(job_id: str) -> str:
    return _page(job_id)[1]


def route(job_id: str) -> tuple[str, str] | None:
    if job_id not in _routes:
        _page(job_id)
    return _routes.get(job_id)


def alive(job_id: str) -> tuple[bool | None, str | None]:
    global _listing_index
    if _listing_index is None:
        rows, error = _listing("")
        _listing_index = {} if error else {str(r["rtfId"]): r for r in rows}
    row = _listing_index.get(job_id)
    # A successful response has no completeness guarantee.
    if not row:
        return None, None
    if row.get("isCanceled"):
        return False, None
    active, text = _page(job_id)
    if active is not True:
        return active, None
    match = re.search(r"Closes:\s*(\d{2}/\d{2}/\d{4})", text)
    closes = _date(match[1] if match else row.get("closingDate"))
    today = datetime.now(timezone(timedelta(hours=9, minutes=30))).date().isoformat()
    return not closes or closes >= today, closes or None
