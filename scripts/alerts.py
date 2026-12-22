"""Parse supplied job-alert mail and import its ads. No mailbox access or HTTP requests."""
from __future__ import annotations

import argparse
import hashlib
import json
import mailbox
import re
import sys
from collections import Counter
from email import policy
from email.parser import BytesParser
from email.utils import parseaddr
from html import unescape
from html.parser import HTMLParser
from itertools import groupby
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from addlink import AdError, canonical, key_for, link_key, normalise_url, recognise
from applyroute import INDEED_EXTERNAL, INDEED_LABEL, indeed_id, indeed_route
from search_plan import plan_searches
from sources.base import plain

MAX_EMAIL_BYTES = 512_000
URL = re.compile(r'https?://[^\s<>"\[\]()]+', re.I)
POSTED = re.compile(r"^(?:posted(?: on|:)?\s+.+|recently posted|\d+\+?\s+(?:minute|hour|day|week)s? ago)$", re.I)
SEEK_SECTION = re.compile(r"^jobs you (?:may|might) have missed\b", re.I)
SEEK_PREFERENCE = re.compile(r"^matches your preferences?\b", re.I)
NON_ALERT = re.compile(
    r"\b(?:application (?:update|outcome|confirmation|status|received|unsuccessful)|"
    r"(?:confirm(?:ation)? of|responded to|new activity in|thank you for|we received|we have received|"
    r"unsuccessful with) (?:your |the )?(?:application|jobs you applied)|"
    r"thanks for applying|thank you for applying|you applied for|interview (?:invitation|request)|"
    r"still accepting applications|save your searches|advertised vacancy|job alert (?:created|activated))\b", re.I)
ALERT_SUBJECT = re.compile(r"\b(?:jobs? alerts?|new jobs?|jobs? (?:matching|posted|recommendations?|suggestions?)|"
                           r"new opportunities|(?:matching|recommended) jobs?)\b", re.I)

BOARDS = {
    "seek": ("SEEK", "Save a search and enable ‘Email me new jobs’."),
    "linkedin": ("LinkedIn", "Run a Jobs search, turn on the alert and enable email in Manage job alerts."),
    "indeed": ("Indeed", "Sign in, run a search and activate its email alert."),
    "jora": ("Jora", "Search for a role and subscribe to new jobs by email."),
    "wagov": ("WA Government Jobs", "Subscribe to job alerts for your agencies or search criteria."),
    "nsw": ("I Work for NSW", "Sign in and set up a job alert for your search."),
    "tas": ("Tasmanian Government Jobs", "Subscribe to vacancy alerts for your chosen categories."),
    "apsjobs": ("APSJobs", "Sign in and create a vacancy alert for your classification and location."),
    "ethicaljobs": ("EthicalJobs", "Search and subscribe to matching jobs by email."),
    "gumtree": ("Gumtree", "Save a Jobs search and enable its notifications."),
    "workday": ("Workday", "Set a job alert on the employer’s careers portal if available."),
    "successfactors": ("SuccessFactors", "Create a job alert on the employer’s careers site or join its Talent Community."),
    "backpacker": ("Backpacker Job Board", "Subscribe to new jobs for your location or category."),
    "pageup": ("PageUp", "Subscribe to job alerts on the employer’s careers portal."),
    "eightfold": ("Eightfold", "Enable job matches on the employer’s careers portal."),
}
DOMAINS = {
    "seek": ("seek.com.au", "seek.com"), "linkedin": ("linkedin.com",),
    "wagov": ("governmentjobs.wa.gov.au", "jobs.wa.gov.au", "bigredsky.com"),
    "successfactors": ("jobs2web.com", "successfactors.com", "successfactors.eu", "sapsf.com", "sapsf.eu"),
    "workday": ("myworkday.com", "myworkdayjobs.com", "myworkdaysite.com", "workday.com"),
    "pageup": ("pageuppeople.com",), "eightfold": ("careers.worley.com", "eightfold.ai"),
    "indeed": ("indeed.com", "indeedemail.com"), "jora": ("jora.com",),
    "ethicaljobs": ("ethicaljobs.com.au",), "gumtree": ("gumtree.com.au",),
    "apsjobs": ("apsjobs.gov.au",), "nsw": ("iworkfor.nsw.gov.au",), "tas": ("careers.tas.gov.au",),
    "backpacker": ("backpackerjobboard.com.au",),
}
SOURCE_ALIASES = {"nswgov": "nsw", "tasgov": "tas", "backpackerjobboard": "backpacker"}


def within(host, domains):
    return any(host == d or host.endswith("." + d) for d in domains)


def sender_board(message, host):
    list_id = str(message.get("List-Id", "")).lower()
    list_host = re.search(r"<([\w.-]+)>\s*$", list_id) or re.fullmatch(r"([\w.-]+)", list_id.strip())
    for board, domains in DOMAINS.items():
        if within(host, domains) or (list_host and within(list_host[1], domains)):
            return board
    return ""


def classify(message, body):
    sender, address = parseaddr(str(message.get("From", "")))
    local, _, host = address.lower().rpartition("@")
    board = sender_board(message, host)
    subject = str(message.get("Subject", ""))
    if not board or NON_ALERT.search(subject) or NON_ALERT.search(sender):
        return board, False
    if board == "seek":
        alert = (sender.lower() in {"seek job alerts", "seek recommendations"}
                 or "job recommendations" in body[:1000].lower()
                 or bool(re.search(r"\bnew jobs for\b", subject, re.I))
                 or (local == "jobmail" and "based on your saved search" in body[:1200].lower())
                 or bool(re.search(r"jobalerts|recommendations", str(message.get("List-Id", "")), re.I)))
        return board, alert and not re.search(r"applications|reminders", sender, re.I)
    if board == "linkedin":
        return board, local in {"jobalerts-noreply", "jobs-noreply"} or bool(ALERT_SUBJECT.search(subject))
    if board == "eightfold":
        return board, bool(re.search(r"\bjob is a match\b", subject, re.I) or ALERT_SUBJECT.search(subject))
    return board, bool(ALERT_SUBJECT.search(subject))


def split_url(url):
    try:
        u = urlsplit(url)
        if u.scheme in {"http", "https"} and u.hostname and not u.username and not u.password and not u.port:
            return u
    except ValueError:
        pass
    return None


def direct_job(url, board):
    """Recognise individual vacancies only. Return (key, clean URL) without resolving links."""
    u = split_url(url)
    if not u:
        return None
    host, path, query = u.hostname, unquote(u.path), parse_qs(u.query)
    if board in ("seek", "linkedin", "wagov") and within(host, DOMAINS[board]):
        path = path.removeprefix("/comm") if board == "linkedin" and path.startswith("/comm/") else path
        canonical_path = {"seek": r"/job/\d+/?", "linkedin": r"/jobs/view/(?:[^/]+-)?\d{5,}/?",
                          "wagov": r"/jobs/(?!search/?$)[\w-]+/?"}[board]
        if re.fullmatch(canonical_path, path) and (job := recognise(u._replace(path=path, query="").geturl())):
            return f"{job[0]}:{job[1]}", canonical(*job)
    if board == "successfactors":
        if not re.fullmatch(r"/job/(?:[^/]+/)?\d+/?", path):
            return None
        # jobs2web portals commonly use an employer-owned hostname. Keep the same URL hash as job add-link.
        clean = normalise_url(url)
        return link_key(clean), clean
    if board == "eightfold":
        pid = query.get("pid", [""])[0]
        if within(host, ("eightfold.ai", "careers.worley.com")) and path.startswith(("/careers", "/job")) and pid.isdecimal():
            clean = normalise_url(u._replace(query=f"pid={pid}", fragment="").geturl())
            return link_key(clean), clean
        return None
    if not within(host, DOMAINS[board]):
        return None
    if board == "workday" and within(host, ("myworkdayjobs.com", "myworkdaysite.com")):
        if re.search(r"/job/(?:[^/]+/)*[^/]+_[A-Za-z0-9-]*\d[A-Za-z0-9-]*/?$", path):
            clean = normalise_url(u._replace(query="", fragment="").geturl())
            return link_key(clean), clean
    if board == "pageup":
        if match := re.fullmatch(r"/(\d+/[\w-]+/[\w-]+)/job/(\d+)(?:/[^/]+)?/?", path):
            clean = f"https://careers.pageuppeople.com/{match[1]}/job/{match[2]}"
            return f"pageup:{match[1]}/{match[2]}", clean
    if board == "gumtree":
        clean = normalise_url(u._replace(query="", fragment="").geturl())
        if recognise(clean):
            return key_for(clean), clean
        if match := re.fullmatch(r"/s-ad/[\w-]+/[\w-]+/[\w-]+/(\d+)/?", path):
            return f"gumtree:{match[1]}", clean
    if board == "indeed" and (jid := indeed_id(u.geturl())):
        return f"indeed:{jid}", canonical("indeed", jid)
    patterns = {
        "jora": r"/job/[^/]+-([a-fA-F0-9]{8,64})/?",
        "ethicaljobs": r"/members/([\w-]+/[\w-]+)/?",
        "nsw": r"/job/[^/]+-(\d+)/?",
        "tas": r"/(?:cw|en)/job/(\d+)(?:/[^/]+)?/?",
        "backpacker": r"/job/(\d+)(?:/[^/]+)?/?",
    }
    if board in patterns and (match := re.fullmatch(patterns[board], path, re.ASCII)):
        return f"{board}:{match[1]}", normalise_url(u._replace(query="", fragment="").geturl())
    if board == "apsjobs" and path == "/s/job-details":
        jid = query.get("Id", [""])[0]
        if re.fullmatch(r"[a-zA-Z0-9]+", jid):
            return f"apsjobs:{jid}", normalise_url(url)
    return None


def destinations(url, board):
    """Inspect a destination parameter on a board-owned redirect, at most two levels deep."""
    url = unescape(url).rstrip(".,")
    for _ in range(3):
        u = split_url(url)
        if not u:
            return
        yield url, u
        if not within(u.hostname, DOMAINS[board]):
            break
        if board == "eightfold" and u.path != "/vsimp":
            break
        parameters = parse_qs(u.query)
        url = next((v[0] for name, v in parameters.items()
                    if name.lower() in {"url", "u", "redirect", "redirecturl", "redirect_url", "redirect_uri",
                                        "destination", "dest", "target", "targeturl", "n"}
                    and v[0].startswith(("https://", "http://"))), "")


def resolve(url, board):
    for destination, _ in destinations(url, board):
        try:
            if job := direct_job(destination, board):
                return job
        except (AdError, ValueError):
            break


class MailHTML(HTMLParser):
    """Read visible text and anchors, preserving line boundaries and WA job-card classes."""
    BLOCKS = frozenset(("br", "div", "p", "tr", "td", "li", "h1", "h2", "h3", "hr"))
    WA_FIELDS = frozenset("title department summary location closing salary".split())

    def __init__(self, body):
        super().__init__(convert_charrefs=True)
        self.rows = []
        self.parts = []
        self.anchors = []
        self.field = ""
        self.hidden = []
        self.feed(body)
        self.close()
        self.flush()

    def flush(self):
        text = " ".join("".join(self.parts).split())
        if text:
            anchor = self.anchors[-1] if self.anchors else None
            if anchor:
                anchor[1] = True
            self.rows.append((text, anchor[0] if anchor else "", self.field))
        self.parts.clear()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if self.hidden:
            if tag == self.hidden[-1]:
                self.hidden.append(tag)
            return
        if (tag in {"script", "style", "head", "template"} or "hidden" in attrs
                or (attrs.get("aria-hidden") or "").lower() == "true"
                or re.search(r"display\s*:\s*none|visibility\s*:\s*hidden", attrs.get("style") or "", re.I)):
            if tag not in {"area", "br", "hr", "img", "input", "link", "meta", "source", "wbr"}:
                self.hidden.append(tag)
            return
        if tag in self.BLOCKS or tag == "a":
            self.flush()
        if tag == "a":
            self.anchors.append([attrs.get("href") or "", False])
        fields = [c.removeprefix("job-alert-") for c in (attrs.get("class") or "").split()
                  if c.startswith("job-alert-")]
        if field := next((f for f in fields if f in self.WA_FIELDS), ""):
            self.field = field

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if self.hidden:
            if tag == self.hidden[-1]:
                self.hidden.pop()
            return
        if tag in self.BLOCKS or tag == "a":
            self.flush()
        if tag == "a" and self.anchors:
            url, had_text = self.anchors.pop()
            if url and not had_text:
                self.rows.append(("", url, self.field))
        if tag in ("a", "td", "div", "p"):
            self.field = ""

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(" ".join(data.split()) if not self.parts else re.sub(r"\s+", " ", data))


def text_rows(body):
    for line in body.splitlines():
        line = line.strip()
        if not line or re.fullmatch(r"[-*=\s]{3,}", line):
            continue
        if m := URL.search(line):
            yield line[:m.start()].strip(" [(:]"), m[0], ""
        else:
            yield line, "", ""


def job_item(board, key, url, title, **fields):
    platform, jid = key.split(":", 1)
    title = plain(title).strip()
    if not title:
        title = f"Job {jid}"
    return {"key": key, "id": jid, "platform": platform, "title": title, "url": url,
            "source": f"email alert ({BOARDS[board][0]})", "email_board": board, **fields}


def details(lines, positional=False):
    fields, words = {}, []
    for line in lines:
        label = re.match(r"^(company|employer|agency|location|salary|posted|closing(?: date)?|closes)\s*:\s*(.+)", line, re.I)
        if label:
            name = label[1].lower()
            name = {"agency": "company", "employer": "company", "closing date": "closes", "closing": "closes"}.get(name, name)
            fields[name] = label[2]
        elif POSTED.fullmatch(line):
            fields["posted"] = line
        elif not re.match(r"^(?:apply with resume|this company is actively hiring)\b", line, re.I):
            words.append(line)
    if positional and len(words) >= 2:
        fields.setdefault("company", words.pop(0))
        fields.setdefault("location", words.pop(0))
    if positional and words and not words[0].startswith(("*", "•", "- ")):
        fields.setdefault("salary", words.pop(0))
    if words:
        fields["snippet"] = " ".join(words)
    return fields


def card_jobs(board, rows, body, *, html=False):
    """SEEK and LinkedIn keep text before the vacancy link; their HTML can link the card title."""
    patterns = {"seek": r"based on your saved search for\s+(.+?)(?:,\s*we|\n\s*we|[.!](?:\s|$))",
                "linkedin": r"based on your alert for\s+[“\"']([^”\"'\n]+)"}
    name = re.search(patterns[board], body, re.I | re.S)
    before = []
    for url, group in groupby(rows, key=lambda row: row[1]):
        lines = [line for line, _, _ in group if line]
        if not url:
            for line in lines:
                if line.lower() == "logo" or re.search(r"based on your (?:saved search|alert) for", line, re.I):
                    before.clear()
                elif board == "seek" and SEEK_SECTION.match(line):
                    before.clear()
                elif board == "seek" and (SEEK_PREFERENCE.match(line) or (not before and POSTED.fullmatch(line))):
                    continue
                elif not re.match(r"^(?:hi\b|we[’']ve found\b|view job recommendations|%%|seek$)", line, re.I):
                    before.append(line)
            continue
        dest = resolve(url, board)
        if dest:
            key, clean = dest
            line = lines[0] if lines else ""
            anchor_title = line if line and not re.fullmatch(r"(?:view(?: this)? job|apply(?: now)?|see job)", line, re.I) else ""
            if anchor_title:
                title = anchor_title
                fields = details(lines[1:], positional=True) if html else {}
            elif len(before) >= 3:
                title, *rest = before
                fields = details(rest, positional=True)
            else:
                title, fields = (before[0] if before else ""), details(before[1:])
            if name:
                fields["alert_name"] = " ".join(name[1].split())
            if sid := next((v[0] for _, parsed in destinations(url, board) for k, v in parse_qs(parsed.query).items()
                            if k.lower() == "savedsearchid"), ""):
                fields["saved_search_id"] = sid
            yield job_item(board, key, clean, title, **fields)
        before.clear()


def wa_job(url, title, fields):
    if match := resolve(url, "wagov"):
        return job_item("wagov", *match, title, **fields)
    u = split_url(url)
    if (u and u.hostname == "email.governmentjobs.wa.gov.au" and re.fullmatch(r"/c/[^/]+", u.path)
            and plain(title) and plain(fields.get("company", ""))):
        identity = "\0".join(" ".join(plain(s).casefold().split())
                             for s in (fields["company"], title, fields.get("closes", "")))
        key = "wagov:email-" + hashlib.sha256(identity.encode()).hexdigest()[:20]
        return job_item("wagov", key, url, title, unresolved_url=url, **fields)
    return None


def wa_fields(fields):
    summary = fields.pop("summary", "")
    fields.update(details(summary.splitlines()))
    if summary:
        fields["snippet"] = summary
    for name, pattern in {
        "location": r"(?:\bbased in\s+|\blocation\s*:\s*)(.+?)(?:\s+-\s+|[;\n]|$)",
        "salary": r"\bsalary\s*:\s*(\$[\d,.]+(?:\s*(?:-|–|to)\s*\$[\d,.]+)?(?:\s+per annum)?(?:\s*\+\s*[\d.]+% superannuation)?)",
        "closes": r"\bclos(?:es|ing(?: date)?)\s*:\s*(\d{4}-\d{2}-\d{2}|\d{1,2}\s+[A-Za-z]+\s+\d{4})",
    }.items():
        if not fields.get(name) and (match := re.search(pattern, summary, re.I)):
            fields[name] = match[1].strip().rstrip(".")
    return fields


def wa_html(rows):
    title = url = ""
    fields = {}
    for line, href, field in rows:
        if field == "title" and href and line:
            if job := wa_job(url, title, wa_fields(fields)):
                yield job
            title, url, fields = line, href, {}
        elif field in {"department", "summary", "location", "closing", "salary"}:
            fields[{"department": "company", "closing": "closes"}.get(field, field)] = line
    if job := wa_job(url, title, wa_fields(fields)):
        yield job


def wa_text(body):
    cards = re.split(r"\n\s*(?:›|â[^\n]{1,4})\s*\n\s*\(\s*https?://[^\s)]+\s*\)", body)
    for card in cards:
        if m := re.search(r"\(\s*(https?://[^\s)]+)\s*\)\s*\n", card):
            title = re.split(r"\n\s*\n|\n\s*[Â®]+\s*\n", card[:m.start()].strip())[-1].strip()
            agency, _, summary = card[m.end():].partition("\n")
            if job := wa_job(m[1], title, wa_fields({"company": agency.strip(), "summary": summary.strip()})):
                yield job


def link_jobs(board, rows, body, *, html=False):
    before = []
    last_indeed = None
    company = re.search(r"you joined the (.+?) talent community", body, re.I)
    for line, url, _ in rows:
        if board == "indeed" and (INDEED_LABEL.fullmatch(line) or INDEED_EXTERNAL.fullmatch(line)):
            dest = resolve(url, board) if url else None
            if last_indeed and (dest and dest[0] == last_indeed["key"] or not url and (html or not before)):
                last_indeed.update(indeed_route({"apply_label": line}))
                continue
        if not url:
            before.append(line)
            continue
        if dest := resolve(url, board):
            key, clean = dest
            title = line
            fields = {}
            if board == "successfactors":
                if company:
                    fields["company"] = company[1]
                head, sep, place = title.rpartition(" - ")
                if sep and re.search(r",\s*[A-Z]{2}(?:,\s*[A-Z]{2})?$", place):
                    title, fields["location"] = head, place
            elif board == "eightfold":
                if line.lower() != "apply now" or len(before) < 2:
                    before.clear()
                    continue
                title = before[1] if before[0].endswith("Careers") else before[0]
                fields = {"company": "Worley", "location": next((s for s in before if " | " in s), "")}
            elif not title or re.fullmatch(r"(?:view(?: this)? job|apply(?: now)?|read more)", title, re.I):
                parts = before[-1:]
                title = parts[0] if parts else ""
            job = job_item(board, key, clean, title, **fields)
            if board == "indeed":
                job.update(indeed_route({"badges": [line, *before] if not line or INDEED_LABEL.fullmatch(line)
                                                   else [line]}))
                last_indeed = job
            yield job
        else:
            last_indeed = None
        before.clear()


def part_text(part):
    if part is None:
        return ""
    try:
        return part.get_content()
    except LookupError:
        return (part.get_payload(decode=True) or b"").decode("utf-8", errors="replace")


def parse_email(raw):
    """Return classification and jobs for one RFC822 message. MIME attachments are ignored."""
    if isinstance(raw, str):
        raw = raw.encode("utf-8")
    if not isinstance(raw, bytes) or not raw or len(raw) > MAX_EMAIL_BYTES:
        raise ValueError(f"expected RFC822 mail of 1–{MAX_EMAIL_BYTES} bytes")
    try:
        message = BytesParser(policy=policy.default).parsebytes(raw)
        text = part_text(message.get_body(("plain",)))
        html = part_text(message.get_body(("html",)))
        board, alert = classify(message, text or html)
        try:
            sent = getattr(message["Date"], "datetime", None)
        except (TypeError, ValueError):                 # Python 3.9 raises TypeError for a malformed Date header
            sent = None
    except (RecursionError, UnicodeError, ValueError) as exc:
        raise ValueError("invalid RFC822 message") from exc
    if not alert:
        return {"board": board, "kind": "non-alert" if board else "unknown", "jobs": []}
    rows = MailHTML(html).rows if html else []
    if board == "wagov":
        jobs = list(wa_html(rows)) or list(wa_text(text))
    elif board in ("seek", "linkedin"):
        jobs = list(card_jobs(board, text_rows(text), text))
        if not jobs:
            jobs = list(card_jobs(board, rows, " ".join(line for line, _, _ in rows), html=True))
    else:
        jobs = list(link_jobs(board, rows, " ".join(line for line, _, _ in rows), html=True))
        if not jobs:
            jobs = list(link_jobs(board, text_rows(text), text))
    unique = {}
    for job in jobs:
        if sent:
            job["listed"] = sent.date().isoformat()
        old = unique.get(job["key"], {})
        old.update({k: v for k, v in job.items() if v and not old.get(k)})
        unique[job["key"]] = old
    return {"board": board, "kind": "alert", "jobs": list(unique.values())}


def ingest(slug, messages):
    from common import cand_dir, read_json, run_dir, save_json
    from import_jobs import import_alert_jobs
    from methods import EMAIL_METHOD, effective
    from visits import _flock

    enabled = {row["platform"] for row in effective(slug, "read") if row["id"] == EMAIL_METHOD and row["enabled"]}
    counts, jobs = {}, []
    for raw in messages:
        parsed = parse_email(raw)
        kind = parsed["kind"]
        if kind == "alert":
            if not parsed["jobs"]:
                kind = "unresolved"
            elif parsed["board"] in enabled:
                jobs.extend(parsed["jobs"])
            else:
                kind = "disabled"
        counts[kind] = counts.get(kind, 0) + 1
    result = {"messages": counts, "parsed": len(jobs), **import_alert_jobs(slug, jobs)}
    path = run_dir(slug, result["date"]) / "alerts.json"
    with _flock(cand_dir(slug) / ".discovery.lock"):
        previous = read_json(path, {})
        totals = {key: previous.get(key, 0) + result[key] for key in ("parsed", "duplicates", "imported")}
        message_totals = Counter(previous.get("messages", {})) + Counter(counts)
        save_json(path.with_suffix(".tmp"), totals | {"messages": dict(message_totals)}).replace(path)
    return result


def supplied_messages(path):
    if path.suffix.lower() == ".mbox":
        box = mailbox.mbox(path, create=False)
        try:
            for key in box.iterkeys():
                with box.get_file(key) as entry:
                    yield entry.read(MAX_EMAIL_BYTES + 1)
        finally:
            box.close()
    else:
        with path.open("rb") as handle:
            yield handle.read(MAX_EMAIL_BYTES + 1)


def suggest(slug, recommendations=None):
    from common import cand_dir, read_json
    from jobdb import email_boards
    from source_suggest import suggest as sources_suggest

    base = cand_dir(slug)
    targets = read_json(base / "targets.json")
    if recommendations is None:
        recommendations = sources_suggest(targets, read_json(base / "intake.json", {}))
    selected = {s["platform"] for track in [targets, *targets.get("tracks", [])] for s in track.get("searches", [])}
    selected.update(s["platform"] for s in plan_searches(targets))
    selected.update(row["source"] for row in recommendations)
    # General boards can be used for any of the candidate's existing tracks.
    if targets.get("tracks"):
        selected.update(("indeed", "jora"))
    selected = {SOURCE_ALIASES.get(board, board) for board in selected}
    seen = email_boards(slug)
    return [{"platform": k, "board": label, "setup": setup} for k, (label, setup) in BOARDS.items()
            if k in selected and k not in seen]


def main():
    parser = argparse.ArgumentParser(prog="job alerts", description=__doc__)
    parser.add_argument("slug")
    commands = parser.add_subparsers(dest="command", required=True)
    load = commands.add_parser("ingest", help="read supplied RFC822 or mbox mail")
    load.add_argument("--file", type=Path)
    load.add_argument("--dir", type=Path)
    hints = commands.add_parser("suggest", help="suggest email alerts for boards in your targets")
    describe = commands.add_parser("describe", help="add the full description for a pending alert")
    describe.add_argument("key")
    describe.add_argument("--file", required=True, help="ad text or - for stdin")
    for command in (load, hints, describe):
        command.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        if args.command == "ingest":
            files = [args.file] if args.file else []
            if args.dir:
                if not args.dir.is_dir():
                    parser.error("--dir must be an existing folder")
                files.extend(sorted(p for p in args.dir.iterdir() if p.is_file() and p.suffix.lower() in (".eml", ".mbox")))
            if not args.file and not args.dir:
                parser.error("ingest requires --file or --dir")
            result = ingest(args.slug, (raw for p in dict.fromkeys(files) for raw in supplied_messages(p)))
            print(json.dumps(result) if args.json else
                  f"{result['imported']} jobs imported, {result['duplicates']} duplicates from {sum(result['messages'].values())} messages")
        elif args.command == "suggest":
            suggestions = suggest(args.slug)
            if args.json:
                print(json.dumps(suggestions, ensure_ascii=False))
            else:
                for item in suggestions:
                    print(f"{item['board']} — {item['setup']}")
        else:
            from jobdb import save_alert_description

            if args.file == "-":
                value = sys.stdin.read(MAX_EMAIL_BYTES + 1)
            else:
                with Path(args.file).open(encoding="utf-8") as handle:
                    value = handle.read(MAX_EMAIL_BYTES + 1)
            save_alert_description(args.slug, args.key, value)
            print(json.dumps({"key": args.key, "saved": True}) if args.json else
                  f"Description saved for {args.key}. Run job triage {args.slug}.")
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
