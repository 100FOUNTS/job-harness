"""Report what a job ad says about visa sponsorship and work eligibility.

This is for ad analysis only. Never use the results to write anything into a
CV or cover letter.
"""
from __future__ import annotations

import re

SENT_END = re.compile(r"(?<![A-Za-z]\.[A-Za-z])[.!?;](?:\s|$)|[\n•]")           # not inside "e.g." or "a.m."


def sentence_span(text: str, pos: int) -> tuple[int, int]:
    """Start and end of the sentence or bullet around a position: bounded by a full stop, ; ! ? or a line break."""
    start = max((m.end() for m in SENT_END.finditer(text[:pos])), default=0)
    end = SENT_END.search(text, pos)
    return start, end.start() if end else len(text)


def sentence_at(text: str, pos: int) -> str:
    return text[slice(*sentence_span(text, pos))]


# --- Eligibility clauses: an excluded phrase that sits in a clause offering a way in for a temporary visa holder is not a barrier
PERMANENT = re.compile(r"\b(?:permanent(?:ly)?|PR|residen\w+|citizen\w*|indefinite(?:ly)?|settled|ongoing)\b", re.I)
ALTERNATIVE = re.compile(
    r"(?:(?:full|valid|unrestricted|appropriate|current|relevant|existing|ongoing|working|legal|a|an|the)\s+){0,3}"
    r"(?:work(?:ing)?\s+(?:rights?|visas?|entitlements?|authori[sz]ation)"
    r"|(?:the\s+)?rights?\s+to\s+work|visas?(?:\s+holders?)?|(?:eligible|eligibility|entitled|authori[sz]ed|permitted|able)\s+to\s+work"
    r"|(?:legally\s+)?entitled\s+to\s+work|permission\s+to\s+work)", re.I)
CONNECTOR = re.compile(r"\b(?:or|and\s*/\s*or)\b|/", re.I)
NOT_PERMANENT_AFTER = re.compile(r"^\W*(?:\w+\W+){0,5}?(?:permanent(?:ly)?|indefinite(?:ly)?|ongoing)\b", re.I)
NEGATED = re.compile(r"\b(?:not\s+(?:be\s+)?(?:a\s+)?(?:required|essential|necessary|mandatory|requirement|needed)|no\s+need|"
                     r"(?:does|do|did)\s*n['’]?o?t\s+need|need\s+not|(?:is|are)n['’]t\s+(?:required|essential|necessary)|without\s+the\s+need)\b", re.I)
CITIZEN = r"citizen(?:s|ship)?"
RESIDENCY = r"permanent[\s-]+residen(?:ts?|cy|ce)"
PR = r"(?-i:PR)"
NV = r"NV[\s-]*{level}|negative[\s-]+vetting[\s-]+(?:level[\s-]+)?(?:{level}|{word})"
CITIZENSHIP_OR_PR = re.compile(rf"\b(?:{CITIZEN}|{RESIDENCY}|{PR})\b", re.I)
CLEARANCE_WORD = re.compile(r"\b(?:clearances?|vetting|NV[\s-]*[12]|PV|AGSVA)\b", re.I)

AU_CITIZEN = rf"(?:Australian\s+{CITIZEN}|{CITIZEN}\s+of\s+Australia)"
AU_PR = (rf"(?:(?:hold|have|possess)\s+Australian\s+{PR}|Australian\s+{PR}"
         r"(?=\s+(?:holders?|only|(?:(?:is|are)\s+)?(?:required|mandatory|essential))\b))")

REQUIREMENT_VARIANTS = {
    **dict.fromkeys(("australian citizen", "australian citizens", "australian citizenship"), AU_CITIZEN),
    **dict.fromkeys(("permanent resident", "permanent residents", "permanent residency", "permanent residence"),
                    rf"(?:{RESIDENCY}|{AU_PR})"),
    "citizenship is required": r"citizenship\s+(?:is\s+)?(?:required|mandatory|essential)",
    "baseline clearance": r"baseline[\s-]+(?:security[\s-]+)?clearances?",
    "security clearance": r"security[\s-]+clearances?",
    "nv1": NV.format(level=1, word="one"),
    "nv2": NV.format(level=2, word="two"),
}


def requirement_pattern(phrases: list[str]) -> re.Pattern[str] | None:
    """Expand known eligibility terms only when configured, keeping other exclusions literal."""
    alternatives = dict.fromkeys(REQUIREMENT_VARIANTS.get(phrase.casefold(), re.escape(phrase)) for phrase in phrases)
    return re.compile(r"\b(?:" + "|".join(alternatives) + r")\b", re.I) if alternatives else None


FIXED_TERM_NOTES = {
    "en": "The ad states a citizenship or permanent residency requirement. Temporary visa holders may be considered for fixed-term roles.",
    "es": "El aviso menciona un requisito de ciudadanía o residencia permanente. Las personas con visa temporal podrían optar a cargos a plazo fijo.",
}
TEMPORARY_STATUS = r"temporary\s+(?:work\s+)?(?:visas?(?:\s+holders?)?|work(?:ing)?\s+(?:rights?|entitlements?))"
TEMPORARY_TERM = r"(?:fixed[-‑–\s]+term|non[-‑–\s]+permanent|temporary|contract)"
FIXED_TERM_CONSIDERATION = re.compile(
    rf"\b{TEMPORARY_STATUS}\s+"
    r"(?P<modal>may|can|could|might|will|cannot|can['’]t|won['’]t)\s+(?:(?P<negative>not|never)\s+)?"
    r"(?:be\s+(?:considered|eligible)|apply)\s+for\s+(?:(?:a|an|the|similar|other)\s+)?"
    rf"{TEMPORARY_TERM}(?:\s*(?:/|,|or\b|and\b)\s*{TEMPORARY_TERM})*"
    r"\s+(?:appointments?|opportunities|opportunity|positions?|roles?|jobs?|employment|contracts?)\b", re.I)
VISA_HOLDERS_INCLUDED = re.compile(r"\band\s+(?:temporary\s+)?(?:work\s+)?visa holders?\s+"
                                  r"(?:are\s+welcome|(?:may|can)\s+apply)\b"
                                  r"(?!\s+(?:to|for)\s+(?:other|different|separate|another)\b)", re.I)


def fixed_term_opening_after(text: str, pos: int) -> bool:
    """Look for an explicit opening in the same clause or the one immediately following the status."""
    boundary = SENT_END.search(text, pos)
    end = boundary.end() if boundary else len(text)
    clauses = [text[pos:end]]
    if boundary:
        following = text[end:].lstrip(" \t\r\n•")
        next_boundary = SENT_END.search(following)
        clauses.append(following[:next_boundary.end()] if next_boundary else following)
    for clause in clauses:
        if is_question(clause.strip()):
            continue
        for match in FIXED_TERM_CONSIDERATION.finditer(clause):
            if match["modal"].lower() in {"may", "can", "could", "might", "will"} and not match["negative"]:
                return True
    return False


def has_fixed_term_eligibility(text: str) -> bool:
    return any(fixed_term_opening_after(text, m.end()) for m in CITIZENSHIP_OR_PR.finditer(text))


def is_citizenship_requirement(phrase: str) -> bool:
    return bool(CITIZENSHIP_OR_PR.search(phrase) and not CLEARANCE_WORD.search(phrase))


def offers_alternative(clause: str) -> bool:
    """True if the clause lets someone without the excluded status in: 'citizen or have the right to work in Australia',
    'citizenship or valid work rights', 'visa holders welcome'. Not when the only other option is also permanent
    ('citizen or permanent resident', 'visa with permanent work rights', 'visa to live and work indefinitely')."""
    for c in CONNECTOR.finditer(clause):
        after = clause[c.end():c.end() + 140]
        for a in ALTERNATIVE.finditer(after):
            between = after[:a.start()]
            if len(between.split()) > 6 or PERMANENT.search(between) or NOT_PERMANENT_AFTER.match(after[a.end():a.end() + 60]):
                continue
            return True
        before = clause[max(0, c.start() - 70):c.start()]                    # "valid work rights or Australian citizenship"
        for a in ALTERNATIVE.finditer(before):
            if len(before[a.end():].split()) <= 6 and not PERMANENT.search(before[max(0, a.start() - 30):a.start()]):
                return True
    return False


def requirement_hit(text: str, ex_text: re.Pattern[str]) -> re.Match[str] | None:
    """First excluded phrase in the ad that really is a barrier: not negated ('citizenship is not required') and not
    offered with a way in for a temporary visa holder ('Australian citizenship or rights to work in Australia').
    Judged on the clause around the phrase (ads often lose their punctuation), never on the whole ad."""
    for m in ex_text.finditer(text):
        citizenship = is_citizenship_requirement(m.group())
        if citizenship and fixed_term_opening_after(text, m.end()):
            continue
        start, end = sentence_span(text, m.start())
        sentence, p = text[start:end], m.start() - start
        # A fixed-term opening cannot stand in for a separate requirement (e.g. a clearance).
        nearby = FIXED_TERM_CONSIDERATION.sub(lambda match: " " * len(match.group()), sentence)
        nearby = nearby[max(0, p - 90):p + len(m.group()) + 140]
        if NEGATED.search(sentence[max(0, p - 60):p + len(m.group()) + 80]) or offers_alternative(nearby):
            continue
        if citizenship and VISA_HOLDERS_INCLUDED.search(sentence[m.end() - start:]):
            continue
        return m
    return None


# Keep sponsorship nouns next to offer/refusal language. Bare "sponsorship"
# in a job title or as the object of "manage" is often about commercial partners.
VISA = (r"(?:TSS\s+visa|Skills\s+in\s+Demand\s+visa|"
        r"(?:subclass\s+)?(?:482|494|186)(?:\s*[/,]\s*(?:482|494|186))*(?:\s+visa)?)")
SPONSORSHIP = rf"(?:(?:{VISA}|visa|employer|work[- ]visa)\s+)?sponsorship\b"
UNRELATED = (r"(?:(?:corporate|commercial|event|sports?|community)\s+$|"
             r"^\s+(?:of|for)\s+(?:(?:our|the)\s+)?(?:events?|memberships?|partners?|"
             r"professional development|programmes?|programs?))")
CANNOT = (r"(?:cannot|can['’]t|won['’]t|will\s+not|unable\s+to|"
          r"not\s+(?:able|in\s+a\s+position)\s+to|(?:do|does)\s+not|"
          r"do(?:es)?n['’]t|(?:are|is)\s+not\s+(?:offering|providing))")
PROVIDE = r"(?:offer(?:ing)?|provid(?:e|ing)|arrang(?:e|ing)|support(?:ing)?|consider(?:ing)?|discuss(?:ing)?)"
SPONSOR_PERSON = r"sponsor(?:ing)?\s+(?:(?:the|a|an|suitable|right|successful|eligible|overseas)\s+)*(?:candidates?|applicants?|workers?|you)\b"
OFFER = r"(?:available|provided|offered|supported|included)\b"
SPONSOR_PATTERNS = {
    "sponsorship_refusal": re.compile(
        rf"\b(?:no\s+{SPONSORSHIP}|{SPONSORSHIP}[\s:–—-]+(?:(?:is|will be)\s+)?"
        rf"(?:not\s+{OFFER}|unavailable\b)|not\s+open\s+to\s+{SPONSORSHIP}|{CANNOT}\s+(?:(?:{PROVIDE})\s+{SPONSORSHIP}|"
        rf"sponsor\b(?=\s*(?:[.!?,;]|$)|\s+for\s+(?:this|the)\s+(?:role|position)\b)|{SPONSOR_PERSON})|"
        rf"{SPONSORSHIP}\s+(?:isn|won)['’]t\s+(?:be\s+)?{OFFER})", re.I),
    "sponsorship_conditional": re.compile(
        rf"\b(?:{SPONSORSHIP}[\s:–—-]+(?:may|might|could|can)\s+(?:not\s+)?(?:be\s+)?"
        rf"(?:considered|discussed|{OFFER})\b|(?:may|might|could)\s+(?:{PROVIDE}\s+"
        rf"{SPONSORSHIP}|{SPONSOR_PERSON}))", re.I),
    "sponsorship_offer": re.compile(
        rf"\b(?:{SPONSORSHIP}[\s:–—-]+(?:(?:is|will be)\s+)?{OFFER}|"
        rf"{OFFER}\s+{SPONSORSHIP}|open\s+to\s+{SPONSORSHIP}|"
        rf"(?:we|employer)\s+(?:(?:will|can)\s+)?(?:{PROVIDE}\s+{SPONSORSHIP}|{SPONSOR_PERSON})|"
        rf"{VISA}\s+sponsorship\b)", re.I),
}
NAMED_VISA = re.compile(rf"\b(?:TSS\s+visa|Skills\s+in\s+Demand\s+visa|"
                        rf"subclass\s+{VISA}|{VISA}\s+visa)\b", re.I)
VISA_NEGATION = re.compile(r"\b(?:not|no|never|cannot|unable|ineligible|unavailable)\b", re.I)
VISA_CONTEXT = re.compile(r"\b(?:benefits?|available|offer(?:ed)?|provid(?:e|ed)|support(?:ed)?|"
                          r"discuss(?:ed)?|consider(?:ed)?|pathway)\b", re.I)
VISA_CONDITION = re.compile(r"\b(?:may|might|could|potential|subject to)\b", re.I)

REQUIREMENT = re.compile(
    r"\b(?:must|required|requires?|mandatory|essential|only|need(?:s|ed)?|"
    r"condition of employment|eligibility|pre[- ]requisite)\b", re.I)
STATUS = {
    "citizen": re.compile(r"\b(?:Australian\s+(?:or\s+(?:New\s+Zealand|NZ)\s+)?citizen(?:ship|s)?|citizenship)\b", re.I),
    "permanent_resident": re.compile(r"\bpermanent\s+residen(?:ts?|cy|ce)\b|\b(?-i:PR)\b", re.I),
    "baseline_clearance": re.compile(r"\bbaseline(?=\s+(?:level|security|clearance|vetting|required|mandatory|essential)\b)|\bAGSVA\s+baseline\b", re.I),
    "nv1": re.compile(r"\b(?:NV\s*1|negative\s+vetting\s+(?:level\s+)?(?:1|one))\b", re.I),
    "nv2": re.compile(r"\b(?:NV\s*2|negative\s+vetting\s+(?:level\s+)?(?:2|two))\b", re.I),
    "pv": re.compile(r"\b(?:(?-i:PV)|positive\s+vetting)\b", re.I),
}
CLEARANCES = {"baseline_clearance", "nv1", "nv2", "pv"}
RIGHTS = re.compile(r"\b(?:work(?:ing)?\s+(?:rights?|entitlements?|authori[sz]ation|visas?)|"
                    r"rights?\s+to\s+work|(?:entitled|authori[sz]ed|permitted)\s+to\s+work)\b", re.I)
CONTRAST = re.compile(r"\b(?:but|however|whereas|although)\b|,(?=\s*(?:and\s+)?(?:no|we|you|applicants|candidates)\b)", re.I)


# A question written without its question mark ("Q: is visa sponsorship available") is still a question.
QUESTION_LEAD = re.compile(
    r"^\W*(?:q(?:uestion)?\s*\d*\s*[:.)-]\s*)?(?:(?:is|are)\s+\w|(?:do|does|did|will|would|can|could|should)\s+"
    r"(?:you|we|they|the|this|your|our|my|i|any)\b)", re.I)


def is_question(sentence: str) -> bool:
    return sentence.endswith("?") or bool(QUESTION_LEAD.match(sentence))


def _sentences(text: str):
    start = 0
    for boundary in SENT_END.finditer(text):
        end = boundary.start()
        if text[end] not in "\n•":
            end += 1
        yield text[start:end].strip()
        start = boundary.end()
    yield text[start:].strip()


def _sponsorship_signals(clause: str):
    matches = []
    for kind, pattern in SPONSOR_PATTERNS.items():
        for match in pattern.finditer(clause):
            before = clause[:match.start()]
            after = clause[match.end():]
            if re.search(UNRELATED, before, re.I) or re.search(UNRELATED, after, re.I):
                continue
            # "No 482 sponsorship" and "482 sponsorship" overlap.
            if any(start < match.end() and match.start() < end for start, end, _ in matches):
                continue
            matches.append((match.start(), match.end(), kind))
    if matches:
        yield from ((start, kind, None) for start, _, kind in matches)
    elif match := NAMED_VISA.search(clause):
        # A named visa offered in an ad benefit is evidence. An existing visa
        # requirement or a question about a visa does not offer sponsorship.
        if REQUIREMENT.search(clause):
            return
        bare_visa = not clause[:match.start()].strip(" -–—:") and not clause[match.end():].strip(" .!:)")
        if VISA_NEGATION.search(clause) or not (bare_visa or VISA_CONTEXT.search(clause)
                                               or VISA_CONDITION.search(clause)):
            return
        kind = "sponsorship_conditional" if VISA_CONDITION.search(clause) else "sponsorship_offer"
        yield match.start(), kind, None


def _eligibility_signals(clause: str):
    if NEGATED.search(clause):
        return
    required = REQUIREMENT.search(clause)
    alternative = offers_alternative(clause)
    for name, pattern in STATUS.items():
        match = pattern.search(clause)
        if not match:
            continue
        label = clause.strip().rstrip(".!").casefold() == match.group().casefold()
        clearance_context = name in CLEARANCES and re.search(
            r"\b(?:hold|obtain|clearance|vetting|AGSVA)\b", clause, re.I
        )
        if required or label or clearance_context:
            # A work visa alternative lifts citizenship/PR restrictions.
            # An alternative clearance level is still a clearance requirement.
            if name in CLEARANCES or requirement_hit(clause, pattern):
                yield match.start(), "eligibility_requirement", name
    for match in ALTERNATIVE.finditer(clause):
        visa_alternative = alternative and re.match(
            r"(?:(?:a|an|the)\s+)?(?:valid|suitable|appropriate|current)\s+visa\b", match.group(), re.I
        )
        if (RIGHTS.search(match.group()) or visa_alternative) and (required or alternative or match.start() == 0):
            yield match.start(), "eligibility_requirement", "australian_work_rights"
            break


def classify(text: str) -> dict:
    """Classify ad evidence, keeping literal excerpts in original order."""
    quotes, signals, requires = [], [], []
    kinds = set()
    for sentence in _sentences(text):
        if is_question(sentence):
            continue
        evidence = []
        start = 0
        ends = [(m.start(), m.end()) for m in CONTRAST.finditer(sentence)]
        for end, next_start in [*ends, (len(sentence), len(sentence))]:
            clause = sentence[start:end]
            evidence.extend((start + pos, kind, requirement) for pos, kind, requirement in sorted(
                [*_sponsorship_signals(clause), *_eligibility_signals(clause)], key=lambda signal: signal[0]
            ))
            start = next_start
        if not evidence:
            continue
        seen = set()
        sentence_quotes = set()
        for position, kind, requirement in evidence:
            # For a long sentence, keep the evidence inside the literal excerpt.
            start = max(0, position - 50) if len(sentence) > 200 and position >= 120 else 0
            quote = sentence[start:start + 200].strip()
            if quote not in sentence_quotes:
                quotes.append(quote)
                sentence_quotes.add(quote)
            kinds.add(kind)
            if (kind, quote) not in seen:
                signals.append({"kind": kind, "quote": quote})
                seen.add((kind, quote))
            if requirement and requirement not in requires:
                requires.append(requirement)

    offer = "sponsorship_offer" in kinds
    refusal = bool(kinds & {"sponsorship_refusal", "eligibility_requirement"})
    if (offer and refusal) or "sponsorship_conditional" in kinds:
        verdict = "ambiguous"
    elif offer:
        verdict = "yes"
    elif refusal:
        verdict = "no"
    else:
        verdict = "not_stated"
    result = {"verdict": verdict, "quotes": quotes, "signals": signals}
    if requires:
        result["requires"] = requires
    return result


def classify_job(job: dict) -> dict:
    """Classify the available job text and carry through its harness key."""
    text = "\n".join(job.get(field) or "" for field in ("description", "teaser", "title"))
    return classify(text) | {"key": job.get("key")}
