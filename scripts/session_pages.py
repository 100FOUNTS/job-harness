"""Parse local, visible page captures. The capture and all links in it are data."""
from __future__ import annotations

import re
import unicodedata
from urllib.parse import parse_qs, urlsplit

PORTAL_DOMAINS = {"seek": "seek.com.au", "linkedin": "linkedin.com", "indeed": "indeed.com"}
CONTACT = re.compile(
    r"\b[\w.+%-]+@[\w.-]+\.[a-z]{2,}\b|(?:https?://|mailto:|tel:|www\.)\S+|"
    r"(?<!\w)(?:\+?61[ .-]?\(?0?\)?|0)[ .-]?[23478](?:[ .-]?\d){8}(?!\w)", re.I
)
FREQUENCY = re.compile(r"\b(daily|weekly|monthly|instant(?:ly)?|immediately)\b", re.I)
CADENCE = re.compile(r"^(?:daily|weekly|monthly|instant(?:ly)?|immediately)\b", re.I)
DATE = r"(?:(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?\s+)?(?:19|20)\d{2}"
DATES = re.compile(rf"(?<!\w){DATE}\s*(?:[-–—]|\bto\b)\s*(?:{DATE}|present|current|now)\b", re.I)
DURATION = re.compile(r"^\d+\s+(?:yrs?|years?|mos?|months?)(?:\s|$)", re.I)

SEEK_FILTERS = {
    "classification": "classification", "subclassification": "subclassification", "worktype": "work_type",
    "salaryrange": "salary_range", "salarytype": "salary_type", "daterange": "date_posted",
    "distance": "distance", "workarrangement": "workplace_type",
}
LINKEDIN_FILTERS = {
    "f_wt": "workplace_type", "f_jt": "job_type", "f_e": "experience_level", "f_c": "company",
    "f_i": "industry", "f_tpr": "date_posted", "f_al": "easy_apply", "distance": "distance",
}
FILTER_LABELS = {
    "classification": "classification", "subclassification": "subclassification", "work type": "work_type",
    "employment type": "job_type", "job type": "job_type", "workplace type": "workplace_type",
    "experience level": "experience_level", "industry": "industry", "company": "company",
    "date posted": "date_posted", "salary": "salary_range", "distance": "distance", "filters": "other",
}
SECTIONS = {
    "personal summary": "summary", "summary": "summary", "about": "summary", "career history": "roles",
    "experience": "roles", "education": "education", "skills": "skills", "profile visibility": "visibility",
    "resumé": "resume", "résumé": "resume", "resume": "resume",
}
PANELS = re.compile(r"^(?:profile activity|verifications|personal details|languages|references|about your next role|"
                    r"licen[cs]es.*|activity|suggested for you|analytics|connected apps|profile language|"
                    r"public profile & url|people you may know|job seekers|download apps|about us)$", re.I)
CARD_CONTROL = re.compile(r"^(?:add(?: .*)?|edit(?: .*)?|show all(?: .*)?|verify|verified|more|see more|"
                          r"… ?more|review this company|don't include|found in (?:your )?resumé|"
                          r"no (?:skills|education|experience|career history)(?: yet| added.*)?|"
                          r".+ logo|\d+ endorsements?|endorsed by .*)$", re.I)
EMPLOYMENT_TYPE = re.compile(r"^(?:full.time|part.time|self.employed|freelance|contract|internship|apprenticeship|seasonal)$", re.I)


def clean(value):
    return " ".join(CONTACT.sub("", re.sub(r"[\u200b-\u200f\u2060\ufeff]", "", str(value or ""))).split())


def key(value):
    return unicodedata.normalize("NFKC", clean(value)).casefold()


def split_url(value):
    try:
        return urlsplit(str(value or ""))
    except ValueError:
        return urlsplit("")


def on_portal(url, platform):
    host = url.hostname or ""
    domain = PORTAL_DOMAINS[platform]
    return host == domain or host.endswith("." + domain) or (platform == "seek" and host == "au.seek.com")


class Page:
    def __init__(self, dump):
        self.url = split_url(dump.get("url"))
        self.title = clean(dump.get("title"))
        visible_text = dump.get("text") or dump.get("visible_text") or ""
        self.lines = [line for raw in str(visible_text).splitlines() if (line := clean(raw))]
        self.headings = []
        self.buttons = []
        self.links = []
        self.fields = []
        self.truncated = bool(dump.get("truncated"))
        for heading in dump.get("headings") or []:
            if isinstance(heading, str):
                m = re.match(r"^H([1-6]):\s*(.*)", heading, re.I)
                self.headings.append((int(m[1]), clean(m[2])) if m else (0, clean(heading)))
        for button in dump.get("buttons") or []:
            if isinstance(button, str):
                self.buttons.append(clean(button))
        for link in dump.get("links") or []:
            if isinstance(link, str):
                label, _, href = link.rpartition(" -> ")
            elif isinstance(link, dict):
                label, href = link.get("text") or link.get("label"), link.get("href")
            else:
                continue
            self.links.append((clean(label), split_url(href)))
        self.fields = [f for f in dump.get("fields") or [] if isinstance(f, dict) and f.get("visible", True)]
        self.testids = set(t for t in dump.get("testids") or [] if isinstance(t, str))
        for node in dump.get("elements") or []:
            # The harness browser snapshot uses one list of accessible controls.
            if not isinstance(node, dict):
                continue
            tag, label = key(node.get("tag")), clean(node.get("label"))
            if tag == "a":
                self.links.append((label, split_url(node.get("href"))))
            elif tag == "button":
                self.buttons.append(label)
            elif tag in ("input", "select"):
                self.fields.append({"checked": node.get("value")} | node)

    def status(self, platform):
        prompts = [self.title, *self.lines, *(name for _, name in self.headings)]
        if (re.search(r"/(?:checkpoint|challenge|captcha|authwall|verify)(?:/|$)", self.url.path, re.I)
                or {"captcha", "challenge", "challenge-form"} & self.testids
                or any(key(f.get("autocomplete")) == "one-time-code" for f in self.fields)
                or any(re.match(r"(?:just a moment|attention required|security (?:check|verification)|"
                                r"verify (?:your identity|you are human)|captcha\b|checking your browser)", p, re.I)
                       for p in prompts)):
            return "challenge"
        if (re.search(r"/(?:login|sign-?in|auth|uas/login)(?:/|$)", self.url.path, re.I)
                or any(key(f.get("type")) == "password" for f in self.fields)
                or (platform == "indeed" and (any(key(name) in ("sign in", "log in") for name in self.buttons)
                    or any(key(name) in ("sign in", "log in") and (not url.netloc or on_portal(url, platform))
                           for name, url in self.links)))
                or any(re.match(r"^(?:please )?(?:sign in|log in)(?: to (?:continue|indeed|seek|linkedin))?[.!]?$",
                                p, re.I) for p in [self.title, *(name for _, name in self.headings)])):
            return "not_logged_in"
        return "ok"


def alert_blocks(names, lines):
    """Associate repeated names in display order, using the next named card as a boundary."""
    start = 0
    positions = []
    for name in names:
        found = next((i for i in range(start, len(lines)) if key(lines[i]) == key(name)), None)
        positions.append(found)
        if found is not None:
            start = found + 1
    end = len(lines)
    blocks = []
    for position in reversed(positions):
        blocks.append([] if position is None else lines[position + 1:end])
        if position is not None:
            end = position
    return list(reversed(blocks))


def filters(query, aliases, block):
    values = {aliases[k.casefold()]: v[0] for k, v in query.items() if k.casefold() in aliases and v}
    for line in block:
        label, sep, value = line.partition(":")
        if sep and key(label) in FILTER_LABELS and clean(value):
            values[FILTER_LABELS[key(label)]] = value.strip()
    return {name: clean(value) for name, value in values.items() if clean(value)}


def delivery(text):
    match = FREQUENCY.search(text)
    return key(match[1]) if match else None


def labelled(block, label):
    return next((line.partition(":")[2].strip() for line in block if key(line).startswith(label + ":")), "")


def seek_alerts(page):
    searches = [(name, url) for name, url in page.links if on_portal(url, "seek")
                and (url.path.rstrip("/") == "/jobs" or re.search(r"-jobs(?:-in-|$)", url.path))
                and key(name) not in ("jobs", "job search", "search jobs")]
    links = {key(name): url for name, url in searches}
    names = [name for _, name in page.headings if key(name) != "saved searches"
             and (key(name) in links or re.search(r"\s+in\s+", name, re.I))]
    if not names:
        names = list(dict.fromkeys(name for name, _ in searches if name))
    checks = [f for f in page.fields if key(f.get("label") or f.get("aria")) == "email me new jobs"]
    daily = next((delivery(s) for s in page.lines if re.search(r"job alerts are sent to your email", s, re.I)), None)
    out = []
    for i, (name, block) in enumerate(zip(names, alert_blocks(names, page.lines))):
        url = links.get(key(name))
        query = parse_qs(url.query) if url else {}
        parts = re.split(r"\s+in\s+", name, flags=re.I)
        keywords = clean(query.get("keywords", [labelled(block, "keywords") or
                                                (" in ".join(parts[:-1]) if len(parts) > 1 else name)])[0])
        location = clean(query.get("where", [labelled(block, "location") or (parts[-1] if len(parts) > 1 else "")])[0])
        email = checks[i].get("checked") if len(checks) == len(names) else None
        email = email if isinstance(email, bool) else None
        frequency = next((delivery(line) for line in block if re.search(
            r"^(?:email frequency|frequency)\s*:|^(?:daily|weekly|monthly|instant(?:ly)?)(?:\s+via\b|$)", line, re.I)), None)
        out.append(dict(name=name, keywords=keywords, location=location, email=email,
                        frequency=None if email is False else frequency or (daily if email else None),
                        filters=filters(query, SEEK_FILTERS, block)))
    return out


def linkedin_alerts(page):
    rows = []
    search = None
    for label, url in page.links:
        if not on_portal(url, "linkedin"):
            continue
        if url.path.rstrip("/") in ("/jobs/search-results", "/jobs/search"):
            search = (label, url)
        elif re.fullmatch(r"/jobs/alerts/[^/]+/setting/?", url.path) and label.startswith("Edit job alert for "):
            description = label.removeprefix("Edit job alert for ")
            name, search_url = search or ("", split_url(""))
            if name and description.startswith(name + " at "):
                location = description[len(name) + 4:]
            else:
                name, _, location = description.rpartition(" at ") if " at " in description else ("", "", "")
            if name:
                rows.append((name, location, parse_qs(search_url.query)))
            search = None
    visible = page.lines
    dialog = next((i for i, line in enumerate(visible) if key(line) == "manage job alerts"), None)
    if dialog is not None:
        visible = visible[dialog + 1:]
    end = next((i for i, line in enumerate(visible) if key(line) in ("top job picks for you", "recent job searches")), len(visible))
    visible = visible[:end]
    if not rows and dialog is not None:
        # Snapshots with no hrefs can still carry the two visible lines before the delivery line.
        for i in range(2, len(visible)):
            if CADENCE.match(visible[i]) and not any(CADENCE.match(s) for s in visible[i - 2:i]):
                name, location = visible[i - 2:i]
                rows.append((name, location.removeprefix("Location:").strip(), {}))
    out = []
    for (name, location, query), block in zip(rows, alert_blocks([r[0] for r in rows], visible)):
        display, _, workplace = name.rpartition(", ")
        if not re.fullmatch(r"(?:on.site|hybrid|remote)(?:(?:\s+or\s+|\s*[,·]\s*)(?:on.site|hybrid|remote))*",
                            workplace, re.I):
            display, workplace = name, ""
        cadence = next((s for s in block if CADENCE.match(s)), "")
        location = labelled(block, "location") or location
        if cadence and (index := block.index(cadence)) > 0:
            detail = block[index - 1]
            if location and key(detail).startswith(key(location)):
                location = detail
        location = clean(query.get("location", [location])[0])
        attributes = filters(query, LINKEDIN_FILTERS, block)
        if workplace:
            attributes["workplace_type"] = workplace
        radius = re.search(r"\s+\((within [^)]+)\)$", location, re.I)
        if radius:
            attributes.setdefault("distance", radius[1])
            location = location[:radius.start()]
        _, _, via = key(cadence).partition(" via ")
        email = bool(re.search(r"\be-?mail\b", via, re.I)) if via else None
        out.append(dict(name=name, keywords=clean(query.get("keywords", [display])[0]),
                        location=location, frequency=delivery(cadence), email=email, filters=attributes))
    return out


def parse_alerts(page, platform):
    rows = seek_alerts(page) if platform == "seek" else linkedin_alerts(page)
    labels = {key(s) for s in [*page.lines, *(h for _, h in page.headings)]}
    expected = "saved searches" if platform == "seek" else "manage job alerts"
    empty = any(re.match(r"^(?:you (?:don't|do not) have any|you haven't (?:saved|created) any|no)(?: active)? "
                         r"(?:saved searches|job alerts)(?: yet| found)?[.!]?$", s) for s in labels)
    partial = page.truncated or any(re.fullmatch(r"show \d+ more", key(b)) for b in page.buttons)
    partial = partial or any(not (row["keywords"] and row["location"]) for row in rows)
    complete = expected in labels and bool(rows or empty) and not partial
    return {"alerts": rows, "complete": complete}


def profile_sections(page):
    headings = {key(name) for level, name in page.headings if level < 4}
    sections = {}
    current = None
    for line in page.lines:
        name = key(line).rstrip(":")
        if name in SECTIONS:
            current = sections.setdefault(SECTIONS[name], [])
        elif name in headings or PANELS.match(name):
            current = None
        elif current is not None:
            current.append(line)
    return sections


def item_headings(page):
    items = {}
    current = None
    for level, name in page.headings:
        if level in (1, 2):
            current = SECTIONS.get(key(name))
        elif level in (3, 4, 5) and current and name:
            items.setdefault(current, []).append(name)
    return items


def entry(lines, title="", employer="", *, education=False):
    dates = next((m[0] for line in lines if (m := DATES.search(line))), "")
    if not dates and education:
        dates = next((line for line in lines if re.fullmatch(DATE, line, re.I)), "")
    return {"title": title, "institution" if education else "employer": employer, "dates": dates}


def profile_entries(page, platform, section, lines):
    education = section == "education"
    headings = item_headings(page).get(section, [])
    if headings:
        rows = []
        for name, block in zip(headings, alert_blocks(headings, lines)):
            meta = [s for s in block if not CARD_CONTROL.fullmatch(s) and key(s) != key(name)]
            org = meta[0].partition(" · ")[0] if meta and not DATES.search(meta[0]) and not re.fullmatch(DATE, meta[0], re.I) else ""
            rows.append(entry(meta, name, org, education=education))
        return rows
    if not lines:
        return []
    body = []
    for line in lines:
        if not CARD_CONTROL.fullmatch(line) and (not body or key(body[-1]) != key(line)):
            body.append(line)
    rows = []
    start = 0
    group = ""
    for i, line in enumerate(body):
        if platform == "linkedin" and not education and " · " in line and DURATION.match(line.partition(" · ")[2]) and not DATES.search(line):
            group = body[i - 1] if i else ""
            start = i + 1
            continue
        date_match = DATES.match(line) or (education and re.fullmatch(DATE, line, re.I))
        if not date_match:
            continue
        meta = body[start:i]
        if education and platform == "linkedin":
            title, org = (meta[-1], meta[-2]) if len(meta) >= 2 else ("", meta[-1] if meta else "")
        elif len(meta) >= 2 and not (group and EMPLOYMENT_TYPE.fullmatch(meta[-1])):
            title, org = meta[-2], meta[-1].partition(" · ")[0]
        else:
            title, org = (meta[-2] if len(meta) >= 2 else meta[-1] if meta else ""), group
        if title:
            rows.append(entry([line], title, org, education=education))
        start = i + 1
    return rows


def parse_profile(page, platform):
    sections = profile_sections(page)
    headings = {key(name) for _, name in page.headings}
    visible = {key(line) for line in page.lines}
    summary = None
    if "summary" in sections:
        summary = any(not CARD_CONTROL.fullmatch(line) and not re.match(
            r"^(?:add|write|tell us|no summary|no about)", line, re.I) for line in sections["summary"])
    elif any(key(b) in ("add summary", "add about") for b in page.buttons):
        summary = False
    headline = None
    if line := next((s for s in page.lines if key(s).startswith("headline:")), None):
        headline = bool(line.partition(":")[2].strip())
    elif platform == "linkedin" and page.lines:
        for i, line in enumerate(page.lines[:-1]):
            if key(line) in headings - set(SECTIONS) and re.search(r"\bcontact info\b", " ".join(page.lines[i + 1:i + 8]), re.I):
                following = key(page.lines[i + 1])
                if following != key(line):
                    headline = following != "contact info"
                    break
    flags = {}
    signals = [*page.lines, *page.buttons, *(name for name, _ in page.links)]
    for signal in signals:
        if m := re.search(r"^open to work(?:\s*[·:–-]\s*(recruiters only|all linkedin members|off))?(?:\b|$)", signal, re.I):
            if "open_to_work" not in flags or m[1]:
                flags["open_to_work"] = key(m[1]) != "off"
                if m[1] and key(m[1]) != "off":
                    flags["visibility"] = key(m[1])
    if platform == "seek":
        levels = {"public", "standard", "limited", "hidden", "private"}
        for line in sections.get("visibility", []):
            if key(line).removeprefix("profile visibility: ") in levels:
                flags["visibility"] = key(line).removeprefix("profile visibility: ")
                break
        default = r"\bdefault r[eé]sum[eé]\b"
        if any(re.search(r"\bno " + default, line, re.I) for line in sections.get("resume", [])):
            flags["default_resume"] = False
        elif any(re.search(default + r"|^default$", line, re.I) for line in sections.get("resume", [])):
            flags["default_resume"] = True
    skills = [part.strip() for line in sections.get("skills", []) if not CARD_CONTROL.fullmatch(line)
              and not re.search(r"\b(?:at .+|skill assessments?)$", line, re.I)
              for part in re.split(r"[•;]", line) if part.strip()]
    sections_seen = {section for heading, section in SECTIONS.items() if heading in headings | visible}
    partial = {section for label, url in page.links if key(label).startswith("show all")
               for section in ("experience", "education", "skills") if url.path.rstrip("/").endswith("/details/" + section)}
    if "experience" in partial:
        partial.remove("experience")
        partial.add("roles")
    if page.truncated:
        partial.update(("roles", "education", "skills"))
    sections_complete = {s: s in sections and s not in partial for s in ("roles", "education", "skills")}
    missing = [s for s, present in (("headline", headline), ("summary", summary),
                                   ("default_resume", flags.get("default_resume"))) if present is False]
    roles = profile_entries(page, platform, "roles", sections.get("roles", []))
    education = profile_entries(page, platform, "education", sections.get("education", []))
    for section, items in (("roles", roles), ("education", education), ("skills", skills)):
        if sections_complete[section] and not items:
            if any(not CARD_CONTROL.fullmatch(line) for line in sections[section]):
                sections_complete[section] = False
            else:
                missing.append(section)
    return dict(headline_present=headline, summary_present=summary, roles=roles, education=education,
                skills=list(dict.fromkeys(skills)), flags=flags, completeness_gaps=missing,
                sections_complete=sections_complete, sections_seen=sorted(sections_seen))


def parse_page(dump, capability):
    if not isinstance(dump, dict):
        raise ValueError("Expected a JSON page object")
    if capability not in ("alerts", "profile"):
        raise ValueError("Expected alerts or profile")
    page = Page(dump)
    platform = next((name for name in PORTAL_DOMAINS if on_portal(page.url, name)), None)
    if not platform or page.url.scheme != "https":
        raise ValueError("Expected a SEEK, LinkedIn or Indeed HTTPS page URL")
    status = page.status(platform)
    if status == "ok":
        if platform == "indeed":
            status = "unsupported"
        elif capability == "alerts":
            expected = "/my-activity/saved-searches" if platform == "seek" else "/jobs/alerts"
            if page.url.path.rstrip("/") != expected:
                status = "wrong_page"
        elif capability == "profile":
            path = page.url.path.rstrip("/")
            valid = path == "/profile/me" if platform == "seek" else bool(re.fullmatch(r"/in/[^/]+", path))
            if not valid:
                status = "wrong_page"
    result = {"platform": platform, "status": status}
    if status != "ok":
        return result
    return result | (parse_alerts(page, platform) if capability == "alerts" else {"profile": parse_profile(page, platform)})
