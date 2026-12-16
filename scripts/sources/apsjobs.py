"""Anonymous APSJobs Aura searches. Listings already contain the full ad."""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timezone
from typing import Any

from sources import base

NAME, COUNTRY, NEEDS_LOGIN = "apsjobs", "au", False
DESCRIPTION = "APSJobs (Australian Public Service, federal agencies)"
KEYS = "keywords/searchString, state, classification, department, sortBy, max_pages (or pages), max_age_days"
SITE = "https://www.apsjobs.gov.au"
PAGE = "/s/job-search"
_cache: dict[str, dict] = {}
_last_request = 0.0


def _pace() -> None:
    global _last_request
    delay = _last_request + 3 - time.monotonic()
    if delay > 0:
        time.sleep(delay)
    _last_request = time.monotonic()


def _context() -> dict:
    _pace()
    code, html = base.http_get(SITE + PAGE)
    if code != 200:
        raise ValueError(f"HTTP {code}")
    match = re.search(r'\bauraConfig\s*=\s*', html)
    if not match:
        raise ValueError("missing auraConfig")
    config, _ = json.JSONDecoder().raw_decode(html, match.end())
    ctx = config["context"]
    key = "APPLICATION@markup://" + ctx["app"]
    version = ctx["loaded"][key]
    if not all(isinstance(v, str) and v for v in (ctx["fwuid"], version, ctx["mode"])):
        raise ValueError("invalid Aura context")
    return dict(mode=ctx["mode"], app=ctx["app"], fwuid=ctx["fwuid"], loaded={key: version},
                dn=[], globals={}, uad=True)


def _post(context: dict, counter: int, method: str, params: dict) -> dict:
    action = {"id": "1;a", "descriptor": "aura://ApexActionController/ACTION$execute",
              "callingDescriptor": "UNKNOWN", "params": {
                  "namespace": "", "classname": "aps_jobSearchController", "method": method,
                  "params": params, "cacheable": False, "isContinuation": False}}
    form = {"message": json.dumps({"actions": [action]}), "aura.context": json.dumps(context),
            "aura.pageURI": PAGE, "aura.token": "null"}
    url = f"{SITE}/s/sfsites/aura?r={counter}&aura.ApexAction.execute=1"
    req = urllib.request.Request(url, data=urllib.parse.urlencode(form).encode(), headers={
        "User-Agent": base.UA, "Origin": SITE, "Referer": SITE + PAGE,
        "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8"})
    _pace()
    try:
        with urllib.request.urlopen(req, timeout=25) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        raise ValueError(f"HTTP {exc.code}") from exc
    except OSError as exc:
        raise ValueError("HTTP 0") from exc


class _Client:
    """One bootstrap per discovery run, shared across saved searches and pages."""
    def __init__(self):
        self.context = None
        self.counter = 0

    def call(self, method: str, **params: Any) -> Any:
        for attempt in range(2):
            if self.context is None:
                self.context = _context()
            self.counter += 1
            reply = _post(self.context, self.counter, method, params)
            # Inspect error metadata only, never instructions or strings in an ad.
            actions = reply.get("actions") or []
            action = actions[0] if actions else {}
            errors = action.get("error") or []
            metadata = [reply.get(k) for k in ("event", "events", "exceptionEvent", "message", "error", "descriptor")]
            if re.search(r"clientOutOfSync|framework.{0,30}(outdated|out of date|out of sync)", json.dumps([metadata, errors]), re.I):
                self.context = None
                if attempt:
                    raise ValueError("outdated Aura context")
                continue
            if action.get("state") != "SUCCESS":
                if method == "getJobDetails" and errors and errors[0].get("message") == "JOB_CLOSED":
                    return None
                raise ValueError("invalid Aura response")
            return action["returnValue"]["returnValue"]


_client = _Client()


def start_run() -> None:
    global _client
    _client = _Client()
    _cache.clear()


def _filter(search: dict, offset: int) -> str:
    fields = dict.fromkeys("salaryFrom salaryTo closingDate positionInitiative securityClearance officeArrangement "
                           "duration category opportunityType employmentStatus lastVisitedId daysInPast name type "
                           "notificationsEnabled savedSearchId".split())
    fields.update(searchString=search.get("searchString") or search.get("keywords") or None,
                  sortBy=search.get("sortBy"), offset=offset, offsetIsLimit=False)
    for key in ("state", "classification", "department"):
        value = search.get(key)
        if isinstance(value, str):
            value = [value]
        if value is not None and (not isinstance(value, list) or not all(isinstance(x, str) for x in value)):
            raise ValueError(f"invalid {key}")
        fields[key] = value
    stamp = datetime.now(timezone.utc).strftime("%a %b %d %Y %H:%M:%S GMT+0000 (Coordinated Universal Time)")
    return json.dumps(fields) + "&requested=" + stamp


def agency_url(value: Any) -> str:
    from addlink import AdError, normalise_url

    if not isinstance(value, str) or not re.fullmatch(r"""https?://[^\s<>"'\\]+""", value, re.I):
        return ""
    try:
        parsed = urllib.parse.urlsplit(value)
        if parsed.username is not None or "%" in parsed.netloc:
            return ""
        normalise_url(value)
    except (ValueError, AdError):
        return ""
    return value  # Preserve signed queries and fragments.


def _item(job: dict) -> dict:
    from applyroute import ats_of

    apply_url = agency_url(job.get("applicationURL"))
    jid = job["jobId"]
    title = base.plain(job["jobName"])
    if not isinstance(jid, str) or not jid.isalnum() or not title.strip():
        raise ValueError("invalid job")
    slug = re.sub("[^a-z0-9]+", "-", title.lower()).strip("-")
    text = base.guarded("\n".join(job.get(k) or "" for k in (
        "jobDescription", "jobDuties", "jobEligibilityRequirements", "jobNotes")))
    salary = " - ".join(f"${job[k]:,.0f}" for k in ("jobSalaryFrom", "jobSalaryTo") if job.get(k) is not None)
    return base.feed_item(NAME, "", jid, source="APSJobs", title=title,
                          url=f"{SITE}/s/job-details?title={slug}&Id={jid}",
                          company=base.plain(job.get("departmentName") or ""),
                          location=base.plain(job.get("jobLocation") or ""),
                          listed=base.iso(job.get("jobPostedDate")), salary=salary,
                          classification=base.plain(job.get("jobClassification") or ""),
                          vacancy_number=base.plain(job.get("vacancyNumber") or ""),
                          closes=base.plain(job.get("jobCloseDate") or ""),
                          apply_url=apply_url, apply_route="external", apply_ats=ats_of(apply_url),
                          **base.description_item(text))


def search(search: dict[str, Any], max_age_days: int) -> list[dict[str, Any]]:
    items = {}
    offset = 0
    try:
        for _ in range(int(search.get("max_pages", search.get("pages", 2)))):
            data = _client.call("retrieveJobListings", filter=_filter(search, offset))
            jobs, total, following = data["jobListings"], data["jobListingCount"], data["newOffset"]
            if not isinstance(jobs, list) or type(total) is not int or total < 0 or type(following) is not int:
                raise ValueError("invalid listing page")
            for job in jobs:
                if base.recent(job.get("jobPostedDate"), base.age_limit(search, max_age_days)):
                    item = _item(job)
                    items[item["id"]] = _cache[item["id"]] = item
            if len(jobs) < 15 or following >= total:
                break
            if following <= offset:
                raise ValueError("invalid offset")
            offset = following
    except Exception as exc:
        reason = str(exc) if re.fullmatch(r"HTTP \d+", str(exc)) else "invalid response or search"
        return [*items.values(), {"_error": f"apsjobs {base.label(search)}: {reason}"}]
    return list(items.values())


def _lookup(job_id: str) -> dict:
    if job_id not in _cache:
        job = _client.call("getJobDetails", jobId=job_id)
        if not job or job.get("jobId") != job_id:
            return {}
        _cache[job_id] = _item(job)
    return _cache[job_id]


def detail(job_id: str) -> str:
    try:
        return _lookup(job_id).get("description", "")
    except Exception:
        return ""


def route(job_id: str) -> tuple[str, str] | None:
    """("external", ats) for a confirmed ad ("" = its agency system is unknown); None when the lookup failed
    or the ad is gone, so applyroute keeps it 'unknown' and tries again later."""
    from applyroute import ats_of
    try:
        job = _lookup(job_id)
        return ("external", ats_of(job["apply_url"])) if job else None
    except Exception:
        return None


def alive(job_id: str) -> tuple[bool | None, str | None]:
    try:
        job = _client.call("getJobDetails", jobId=job_id)
        if job is None or job == {}:
            _cache.pop(job_id, None)
            return False, None
        if job["jobId"] != job_id:
            return None, None
        closes = job.get("jobCloseDate") or None
        active = not closes or date.fromisoformat(closes) >= date.today()
        if not active:
            _cache.pop(job_id, None)
        return active, closes
    except Exception:
        return None, None
