"""Extract published contacts with extract(ad_text) or extract_from_job(job).

Treat a standalone Privacy or Equal Employment Opportunity heading as a
footer only in an ad with preceding content. Ignore the rest of that field.
"""

import re


_EMAIL = re.compile(
    r"(?<![\w.+%@-])[a-z0-9_%+-]+(?:\.[a-z0-9_%+-]+)*@"
    r"(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}"
    r"(?![\w@-]|\.[\w-])",
    re.IGNORECASE | re.ASCII,
)
_GENERIC = {"careers", "jobs", "recruitment", "hr", "info", "admin", "apply", "talent"}
_NON_CONTACT = re.compile(
    r"^(?:no[._-]?reply|do[._-]?not[._-]?reply|privacy|legal|unsubscribe|abuse|postmaster)"
    r"(?:[.+_-]|$)"
)
_ASSET = re.compile(r"\d+x\.(?:png|jpe?g|gif|webp|svg|avif)")
_PHONE = re.compile(
    r"(?<![\w+$./-])"
    r"(?:\+61[ \t-]*(?:\(0?[23478]\)|(?:\(0\)[ \t-]*|0?)[23478])"
    r"|\(0[23478]\)|0[23478])"
    r"(?:[ \t-]*[0-9]){8}(?![\w@-]|[ \t]+[0-9]|[./][0-9])"
)
_NUMBER_LABEL = re.compile(
    r"\b(?:abn|acn|postcode|salary|job\s+(?:ref(?:erence)?|id|no|number|code)|"
    r"position\s+(?:no|number|id)|vacancy\s+(?:no|number|id)|reference|ref)"
    r"\.?\s*[:=]?[ \t]*[#\$]?[ \t]*$", re.IGNORECASE,
)
_NAME_WORD = r"[A-ZÀ-ÖØ-Þ][^\W\d_]*(?:['’\-][A-ZÀ-ÖØ-Þ][^\W\d_]*)*"
_NAME = re.compile(
    r"\b(?i:contact|call|reach out to|enquir(?:y|ies) to|speak (?:with|to))"
    r"(?:[ \t]*[:–-][ \t]*|[ \t]+)"
    rf"(?P<name>{_NAME_WORD}(?:[ \t]+{_NAME_WORD}){{1,2}})(?![\w'’-])"
)
_NOT_NAME = {
    "apply", "association", "australia", "centre", "center", "council", "department",
    "desk", "employment", "government", "group", "help", "human", "inc", "limited",
    "ltd", "now", "office", "people", "pty", "recruitment", "resources", "services",
    "support", "team", "the", "us",
}
_COMPANY_SUFFIX = re.compile(r"[ \t]+(?:pty|ltd|limited|inc)\b", re.IGNORECASE)
_ROLE = re.compile(
    r"\s*(?:\((?P<parenthetical>[^()\d@;:.!?]{2,70})\)|"
    r"(?:,|[–—])[ \t]*(?P<separated>[^,()\d@;:.!?]{2,70}?)"
    r"(?=[ \t]+(?i:on|at|via|by|or|and)\b|[,;:.!?]|$))"
)
_FOOTER = re.compile(
    r"[ \t]*(?:privacy(?: policy| statement| notice)?|"
    r"equal employment opportunity(?: statement)?)[ \t]*:?[ \t]*",
    re.IGNORECASE,
)
_SENTENCES = re.compile(r"[^\n]+?(?:(?!(?<=\b(?i:no|mr|ms|dr))\.)[.!?](?=\s|$)|(?=\n|$))")


def _without_footer(text: str) -> str:
    lines = []
    preceding_content = False
    for line in text.splitlines(keepends=True):
        if preceding_content and _FOOTER.fullmatch(line.strip()):
            return "".join(lines)
        preceding_content |= bool(line.strip())
        lines.append(line)
    return text


def _quote(sentence: str, start: int, end: int) -> str:
    """Keep the matched contact in view when the sentence is long."""
    left = max(0, min(start - 60, len(sentence) - 200))
    left = max(left, end - 200)
    return sentence[left:left + 200].strip()


def _matches(sentence: str):
    for match in _NAME.finditer(sentence):
        value = " ".join(match["name"].split())
        if (_NOT_NAME.intersection(value.casefold().split())
                or _COMPANY_SUFFIX.match(sentence, match.end())):
            continue
        contact = {"kind": "name", "value": value, "generic": False}
        title = _ROLE.match(sentence, match.end())
        if title:
            contact["role"] = (title["parenthetical"] or title["separated"]).strip()
        yield match.start("name"), title.end() if title else match.end("name"), contact

    for match in _EMAIL.finditer(sentence):
        value = match[0].lower()
        local, domain = value.rsplit("@", 1)
        if (domain == "example.com" or domain.endswith(".example.com")
                or _NON_CONTACT.match(local) or _ASSET.fullmatch(domain)):
            continue
        yield match.start(), match.end(), {
            "kind": "email", "value": value, "generic": local in _GENERIC,
        }

    for match in _PHONE.finditer(sentence):
        if _NUMBER_LABEL.search(sentence[:match.start()]):
            continue
        digits = re.sub(r"[^0-9]", "", match[0])
        national = digits[2:] if match[0].startswith("+") else digits
        yield match.start(), match.end(), {
            "kind": "phone", "value": "+61" + national.lstrip("0"), "generic": False,
        }


def _unique(contacts):
    seen = set()
    for contact in contacts:
        identity = contact["kind"], contact["value"].casefold().replace("’", "'")
        if identity not in seen:
            seen.add(identity)
            yield contact


def extract(text: str) -> list[dict]:
    """Return unique contacts in text order, with their source quotes."""
    contacts = []
    for segment in _SENTENCES.finditer(_without_footer(text)):
        sentence = segment[0]
        matches = sorted(_matches(sentence), key=lambda match: match[0])
        previous = None
        for start, end, contact in matches:
            contact["quote"] = _quote(sentence, start, end)
            if previous and previous[1]["kind"] == "name" and contact["kind"] != "name":
                name_end, person = previous
                # Only direct introductions such as "Jane Smith on ..." or "Jane Smith <...>".
                link = sentence[name_end:start].strip()
                if re.fullmatch(r",?\s*(?:on|at|via|:|[-–—])?\s*[<(]?", link, re.I):
                    contact["with"] = person["value"]
            previous = end, contact
            contacts.append(contact)
    return list(_unique(contacts))


def extract_from_job(job: dict) -> list[dict]:
    """Read the description and teaser, preferring evidence from the description."""
    contacts = _unique(extract(job.get("description") or "") + extract(job.get("teaser") or ""))
    return [dict(contact, key=job.get("key"), url=job.get("url")) for contact in contacts]
