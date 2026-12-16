"""How each job is applied for: on the portal itself, or on the employer's own site (and, when known, which system).

  job routes <slug> [--all] [--refresh]       count the board's open jobs by how they are applied for
  job routes <slug> --set <key> --url <apply url> [--gate open|login|captcha|blocked]
                                              record what the Apply button really led to (the form-filler does this)
  job routes <slug> --known <apply url>       what an earlier probe found on that employer's site (so it is not probed twice)
  job routes <slug> --queue                   the board's jobs grouped by what they need: logins (per portal), probe, ready
  job routes <slug> --hosts                   the sites Claude in Chrome has to be allowed on before a run

A route is one of
  quick     applied for on the portal (SEEK's own form, LinkedIn Easy Apply): the form-filler's best-tested path
  external  applied for on the employer's own site; `ats` names the system when it is known (greenhouse, lever, ...)
  unknown   the source cannot say

A probe is the Apply button actually clicked, and what loaded is the gate:
  open     a form with no account in front of it: the form-filler fills it up to the review page
  login    a sign-in or account step first: the person signs in once per portal, then the form-filler goes on
  captcha  a captcha or bot check: left to the person
  blocked  Claude in Chrome was not allowed on that site: allow it and probe again

A class groups the routes by what the person has to do, which is what the count prints:
  quick · open-ats (greenhouse, lever, ashby, workable, smartrecruiters: public forms, usually no account)
  · account-ats (workday, pageup, taleo, icims, ...: usually an account per employer) · company-site · unknown

The route is read where the harness already looks at the ad (triage, one request or none), never by logging in. A source
tells it with `route(job_id)` or the constant `APPLY = (route, ats)`; see docs/ADDING-A-SOURCE.md.
"""
from __future__ import annotations

import argparse
import json
import random
import re
import time
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

import sources
from common import cand_dir
from jobdb import connect

# Host fragment → system. Public application forms first, then the portals that ask for an account per employer.
OPEN_ATS = {"greenhouse": r"greenhouse\.io", "lever": r"lever\.co", "ashby": r"ashbyhq\.com",
            "workable": r"workable\.com", "smartrecruiters": r"smartrecruiters\.com"}
ACCOUNT_ATS = {"bigredsky": r"(?:^|\.)bigredsky\.com$|^(?:www\.)?iworkfor\.sa\.gov\.au$",
               "erecruit": r"^jobs\.nt\.gov\.au$", "gumtree": r"(?:^|\.)gumtree\.com\.au$",
               "workday": r"myworkdayjobs\.com|myworkdaysite\.com|workday\.com", "pageup": r"pageuppeople\.com",
               "taleo": r"taleo\.net", "icims": r"icims\.com", "successfactors": r"successfactors\.(com|eu)|sapsf\.",
               "oracle": r"oraclecloud\.com", "neogov": r"governmentjobs\.com|neogov\.com", "jobvite": r"jobvite\.com",
               "bamboohr": r"bamboohr\.com", "livehire": r"livehire\.com", "dayforce": r"dayforcehcm\.com",
               "employmenthero": r"employmenthero\.com", "chris21": r"chris21\.com", "elmo": r"elmotalent\.com",
               "aurion": r"(?:^|\.)aurion\.cloud$",
               "jobtools": r"^(?:jobs\.careers\.vic\.gov\.au|smartjobs\.qld\.gov\.au|apply\.correctionsjobs\.vic\.gov\.au)$"}
OPEN, ACCOUNT = tuple(OPEN_ATS), tuple(ACCOUNT_ATS)
CLASSES = ("quick", "open-ats", "account-ats", "company-site", "unknown")
GATES = ("open", "login", "captcha", "blocked")
GATE_LABELS = {"open": "Form ready", "login": "Needs your login", "captcha": "Captcha: yours", "blocked": "Site not allowed in Chrome"}
BASE_HOSTS = ("www.linkedin.com", "www.seek.com.au", "au.seek.com", "jobs.wa.gov.au", "www.iworkfor.sa.gov.au")
LABELS = {"quick": "Apply on the portal", "open-ats": "Public form (no account usually)",
          "account-ats": "Account per employer", "company-site": "Employer's site (system unknown)", "unknown": "Not known yet"}

INDEED_LABEL = re.compile(r"^(?:apply with indeed|easily apply|indeed apply)$", re.I)
INDEED_EXTERNAL = re.compile(r"^apply on (?:the )?(?:company|employer)(?:'s)? (?:site|website)$", re.I)


def indeed_host(host: str) -> bool:
    return host.rstrip(".").lower() == "indeed.com" or host.rstrip(".").lower().endswith(".indeed.com")


def indeed_id(url: str) -> str:
    parts = urlparse(url)
    if not indeed_host(parts.hostname or ""):
        return ""
    param = {"/jobs": "vjk", "/viewjob": "jk", "/rc/clk": "jk", "/pagead/clk": "jk"}.get(parts.path.rstrip("/"))
    ids = parse_qs(parts.query).get(param, [])
    return ids[0] if len(ids) == 1 and re.fullmatch(r"[a-zA-Z0-9_-]+", ids[0]) else ""


def indeed_search(jid: str, title: str = "", url: str = "") -> str:
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", jid):
        raise ValueError("Invalid Indeed job ID.")
    parts = urlparse(url)
    query = parse_qs(parts.query) if indeed_host(parts.hostname or "") and parts.path.rstrip("/") == "/jobs" else {}
    fields = {"q": query.get("q", [title])[0], "l": query.get("l", [""])[0], "vjk": jid}
    return "https://au.indeed.com/jobs?" + urlencode({k: v for k, v in fields.items() if v})


def indeed_route(row: dict) -> dict:
    """Route evidence from a badge, an application link, or explicit connector metadata."""
    dest = next((row.get(k) for k in ("apply_url", "applyUrl", "applicationUrl") if isinstance(row.get(k), str)), "")
    host = urlparse(dest).hostname or ""
    label = next((row.get(k).strip() for k in ("apply_label", "applyLabel", "applyType", "applicationType")
                  if isinstance(row.get(k), str) and row[k].strip()), "")
    labels = row.get("badges") or row.get("badge", [])
    labels = labels if isinstance(labels, list) else [labels]
    labels = [v.strip() for v in [label, *labels] if isinstance(v, str)]
    if ((host and not indeed_host(host)) or row.get("apply_route") == "external" or label.lower() == "external" or
            any(INDEED_EXTERNAL.fullmatch(v) for v in labels)):
        return {"apply_route": "external", "apply_ats": ats_of(dest) or row.get("apply_ats", ""), "easy_apply": False}
    marked = any(str(row.get(k, "")).lower() in ("true", "1") for k in ("easy_apply", "easyApply", "indeedApply"))
    if (host == "smartapply.indeed.com" or row.get("apply_route") == "quick" or marked or
            any(INDEED_LABEL.fullmatch(v) for v in labels)):
        return {"apply_route": "quick", "apply_ats": "", "easy_apply": True}
    return {}


def ats_of(url: str) -> str:
    """Name of the application system a URL belongs to ('' when it is not one we know)."""
    host = (urlparse(url).hostname or "").lower()
    for name, rx in {**OPEN_ATS, **ACCOUNT_ATS}.items():
        if re.search(rx, host):
            return name
    return ""


def klass(route: str, ats: str) -> str:
    if route == "quick":
        return "quick"
    if route == "external":
        return "open-ats" if ats in OPEN else "account-ats" if ats in ACCOUNT else "company-site"
    return "unknown"


def detect(platform: str, job_id: str) -> tuple[str, str]:
    """(route, ats) from the job's source: its APPLY constant, else its route(job_id), else ('unknown', '').
    Never raises: a failed request is 'unknown', and unknown is tried again later."""
    if platform in ("indeed", "jora"):
        return "external", ""
    if platform == "workable-connector":
        return "external", "workable"
    src = sources.get(platform)
    if src is None:
        return "unknown", ""
    try:
        if getattr(src, "APPLY", None):
            return tuple(src.APPLY)                                  # type: ignore[return-value]
        if sources.has(platform, "route"):
            r = src.route(job_id)
            return (r[0], r[1]) if r and r[0] in ("quick", "external") else ("unknown", "")
    except Exception:
        pass
    return "unknown", ""


def record(slug: str, key: str, route: str, ats: str = "") -> None:
    with connect(slug) as con:
        flag = "True" if route == "quick" else "False" if route == "external" and key.startswith("indeed:") else None
        con.execute("UPDATE jobs SET apply_route=?, apply_ats=?, easy_apply=COALESCE(?, easy_apply) WHERE key=?",
                    (route, ats, flag, key))


def record_many(slug: str, jobs: list[dict[str, Any]]) -> None:
    """Shortlisted jobs just read by triage: find each one's route once and keep it on the job and in jobs.db."""
    with connect(slug) as con:
        known = {r["key"]: (r["apply_route"] or "") for r in con.execute("SELECT key, apply_route FROM jobs")}
    for j in jobs:
        route, ats = (j.get("apply_route") or "", j.get("apply_ats") or "")
        if j.get("apply_route_default") and known.get(j["key"]) in ("quick", "external"):
            continue
        if j["platform"] == "indeed" and not route:
            route = indeed_route(j).get("apply_route", "")
        if not route:
            if known.get(j["key"]) in ("quick", "external"):
                continue
            route, ats = detect(j["platform"], j["id"])
        j["apply_route"], j["apply_ats"] = route, ats
        record(slug, j["key"], route, ats)


def open_jobs(slug: str, everything: bool = False) -> list[dict[str, Any]]:
    """The board's applications still to do (or all but the dropped ones with --all), with their stored route."""
    from tracker import load
    keep = ("prepared", "manual-review") if not everything else None
    apps = [a for a in load(slug) if (a["status"] in keep if keep else a["status"] not in ("skipped", "closed"))]
    with connect(slug, readonly=True) as con:
        cols = {r[1] for r in con.execute("PRAGMA table_info(jobs)")}
        rows = {r["key"]: r for r in con.execute("SELECT * FROM jobs")} if "apply_route" in cols else {}
    return [{"key": a["key"], "platform": a["platform"], "title": a["title"], "company": a.get("company", ""),
             "route": (rows[a["key"]]["apply_route"] if a["key"] in rows else "") or "",
             "ats": (rows[a["key"]]["apply_ats"] if a["key"] in rows else "") or ""} for a in apps]


def count(slug: str, refresh: bool = False, everything: bool = False) -> dict[str, Any]:
    jobs = open_jobs(slug, everything)
    if refresh:
        todo = [j for j in jobs if j["route"] not in ("quick", "external")]
        for n, j in enumerate(todo):
            j["route"], j["ats"] = detect(j["platform"], j["key"].split(":", 1)[1])
            if j["route"] != "unknown":
                record(slug, j["key"], j["route"], j["ats"])
            if n < len(todo) - 1 and sources.get(j["platform"]) and not getattr(sources.get(j["platform"]), "APPLY", None):
                time.sleep(random.uniform(1.0, 2.5))                 # one polite request per job, like a person opening ads
    by_class: dict[str, int] = {c: 0 for c in CLASSES}
    by_platform: dict[str, dict[str, int]] = {}
    by_ats: dict[str, int] = {}
    for j in jobs:
        c = klass(j["route"], j["ats"])
        by_class[c] += 1
        by_platform.setdefault(j["platform"], {c: 0 for c in CLASSES})[c] += 1
        if j["ats"]:
            by_ats[j["ats"]] = by_ats.get(j["ats"], 0) + 1
    return {"open_jobs": len(jobs), "by_class": by_class, "by_platform": by_platform, "by_ats": by_ats,
            "unknown_keys": [j["key"] for j in jobs if klass(j["route"], j["ats"]) == "unknown"]}


def host_of(url: str) -> str:
    return (urlparse(url).hostname or "").lower()


def set_url(slug: str, key: str, url: str, gate: str = "") -> dict[str, str]:
    """What the Apply button really led to (read by the person or the form-filler): the employer's host, the system's name
    when it is one we know, and the gate (open | login | captcha | blocked) when the probe saw it."""
    if gate and gate not in GATES:
        raise SystemExit(f"gate must be one of {', '.join(GATES)}")
    ats, host = ats_of(url), host_of(url)
    with connect(slug) as con:
        if not con.execute("SELECT 1 FROM jobs WHERE key=?", (key,)).fetchone():
            raise SystemExit(f"no job {key} in jobs.db")
        con.execute("UPDATE jobs SET apply_route='external', apply_ats=?, apply_host=?, "
                    "apply_gate=CASE WHEN ? != '' THEN ? ELSE apply_gate END WHERE key=?", (ats, host, gate, gate, key))
    return {"key": key, "route": "external", "ats": ats, "host": host, "gate": gate}


def known(slug: str, url: str) -> dict[str, str]:
    """What an earlier probe found on this employer's host: {host, ats, gate} (gate '' when never probed). A second ad of the
    same employer does not need a second probe."""
    host = host_of(url)
    with connect(slug, readonly=True) as con:
        cols = {r[1] for r in con.execute("PRAGMA table_info(jobs)")}
        row = (con.execute("SELECT apply_ats, apply_gate FROM jobs WHERE apply_host=? AND apply_gate != '' "
                           "ORDER BY last_seen DESC LIMIT 1", (host,)).fetchone() if host and "apply_host" in cols else None)
    return {"host": host, "ats": (row["apply_ats"] if row else "") or ats_of(url), "gate": (row["apply_gate"] if row else "") or ""}


def board(slug: str) -> list[dict[str, Any]]:
    """The jobs still to do, with route, system, host and gate."""
    from tracker import load
    apps = [a for a in load(slug) if a["status"] in ("prepared", "manual-review")]
    with connect(slug, readonly=True) as con:
        cols = {r[1] for r in con.execute("PRAGMA table_info(jobs)")}
        rows = {r["key"]: r for r in con.execute("SELECT * FROM jobs")} if "apply_gate" in cols else {}
    out = []
    for a in apps:
        r = rows.get(a["key"])
        g = lambda c: ((r[c] if r is not None else "") or "")        # noqa: E731
        out.append({"key": a["key"], "platform": a["platform"], "title": a["title"], "company": a.get("company", ""),
                    "route": g("apply_route"), "ats": g("apply_ats"), "host": g("apply_host"), "gate": g("apply_gate")})
    return out


def manual_only(j: dict[str, Any]) -> bool:
    """Applications the person always sends by hand: every Gumtree ad (the site forbids automated use without written
    permission) and EthicalJobs' own application form (reCAPTCHA)."""
    return j["platform"] == "gumtree" or (j["platform"] == "ethicaljobs" and j.get("ats") == "form")


def queue(slug: str) -> dict[str, Any]:
    """What is left for the person and what the harness can do alone: logins grouped by portal (one sign-in per portal, then
    the form-filler continues for every ad of that employer), jobs still to probe, and jobs ready to fill."""
    every = board(slug)
    manual = [j["key"] for j in every if manual_only(j)]
    jobs = [j for j in every if not manual_only(j)]
    logins: dict[str, dict[str, Any]] = {}
    for j in jobs:
        if j["gate"] == "login":
            g = logins.setdefault(j["host"] or "unknown", {"host": j["host"], "ats": j["ats"], "jobs": []})
            g["jobs"].append(f"{j['company']} — {j['title']} ({j['key']})")
    ready = [j["key"] for j in jobs if j["gate"] == "open" or j["route"] == "quick"]
    to_probe = [j["key"] for j in jobs if j["route"] != "quick" and not j["gate"]]
    return {"open_jobs": len(every), "manual_only": manual, "ready_to_fill": len(ready), "to_probe": len(to_probe), "to_probe_keys": to_probe,
            "login_queue": sorted(logins.values(), key=lambda g: -len(g["jobs"])),
            "captcha": [j["key"] for j in jobs if j["gate"] == "captcha"],
            "blocked_hosts": sorted({j["host"] for j in jobs if j["gate"] == "blocked" and j["host"]})}


def hosts_to_allow(slug: str) -> list[str]:
    """Sites Claude in Chrome must be allowed on for the board's jobs: the portals plus every employer host a probe found.
    Chrome asks per site, and a site refused after the Apply click stops that job half way."""
    return sorted(set(BASE_HOSTS) | {j["host"] for j in board(slug) if j["host"]})


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("slug")
    ap.add_argument("--all", action="store_true", help="every job on the board, not only those still to do")
    ap.add_argument("--refresh", action="store_true", help="ask the portals for the jobs whose route is not known yet")
    ap.add_argument("--set", metavar="KEY"); ap.add_argument("--url"); ap.add_argument("--gate", default="")
    ap.add_argument("--known", metavar="URL"); ap.add_argument("--queue", action="store_true"); ap.add_argument("--hosts", action="store_true")
    a = ap.parse_args()
    if not (cand_dir(a.slug) / "jobs.db").exists():
        raise SystemExit(f"no jobs.db for {a.slug}: run `job discover` first")
    if a.set:
        if not a.url:
            raise SystemExit("--set needs --url (the page the Apply button led to)")
        print(json.dumps(set_url(a.slug, a.set, a.url, a.gate), indent=2))
        return
    if a.known:
        print(json.dumps(known(a.slug, a.known), indent=2))
        return
    if a.queue:
        print(json.dumps(queue(a.slug), indent=2, ensure_ascii=False))
        return
    if a.hosts:
        print("\n".join(hosts_to_allow(a.slug)))
        return
    r = count(a.slug, a.refresh, a.all)
    print(json.dumps(r | {"classes": {c: LABELS[c] for c in CLASSES}}, indent=2))


if __name__ == "__main__":
    main()
