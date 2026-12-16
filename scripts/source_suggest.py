"""Read-only Australian source recommendations for targets.json."""
from __future__ import annotations

import re

import sources

# Table order breaks ties. State keys also match their own abbreviations.
PUBLIC = (r"engineer(?:ing|s)?|water|environment(?:al)?|health\w*|policy|admin\w*|ict|gis|"
          r"planning|planner|project officer|analyst|public sector|government|education|social work\w*")
CASUAL = (r"casual|hospitality|working holiday|backpacker\w*|farm\w*|labou?rer\w*|retail|cleaner\w*|"
          r"cleaning|barista|waitstaff|fruit pick\w*")
WATER = r"water (?:utilities|utility|engineer\w*|industry|sector|corporation|supply|treatment)|wastewater|^water$"
VIC_PLACES = "victoria|melbourne|geelong"
NSW_PLACES = "new south wales|sydney|newcastle|wollongong"
RULES = (
    # source, status, keywords, state aliases, reason
    ("ethicaljobs", "registry", r"community|social work\w*|youth|disability|ndis|environment(?:al)? ngo|"
     r"advocacy|fundrais\w*|case manage\w*|non profit|nonprofit|charity", {}, "EthicalJobs covers community and non-profit roles."),
    ("backpackerjobboard", "alerts_only", CASUAL, {}, "Use Backpacker Job Board alerts for seasonal work due to its anti-bot check."),
    ("gumtree", "registry", CASUAL, {}, "Gumtree lists local casual jobs."),
    ("indeed", "official connector", CASUAL, {}, "Use the official Indeed connector for casual roles."),
    ("jora", "official connector", CASUAL, {}, "Use the official Jora connector for casual roles."),
    ("jobs_by_workable", "official connector", CASUAL, {}, "Use the official Jobs by Workable MCP connector for casual roles."),
    ("workable", "registry", r"(?<![\w.-])apply\.workable\.com/(?!j/|api/)([\w-]+)(?=[/?#\s]|$)", {},
     "Follow the employer’s public Workable ATS feed."),
    ("pageup", "registry", WATER + r"|melbourne water|universit(?:y|ies)|monash|deakin", {"VIC": VIC_PLACES},
     "PageUp employer feeds include Melbourne Water, Monash and Deakin."),
    ("dayforce", "registry", WATER + r"|sydney water", {"NSW": NSW_PLACES}, "Sydney Water uses Dayforce for vacancies."),
    ("wagov", "registry", PUBLIC, {"WA": "western australia|perth|fremantle|bunbury"}, "WA Government Jobs covers state agencies."),
    ("jobtools", "registry", PUBLIC, {"VIC": VIC_PLACES, "QLD": "queensland|brisbane|gold coast|cairns"},
     "Jobtools covers government vacancies in {states}."),
    ("sagov", "registry", PUBLIC, {"SA": "south australia|adelaide"}, "SA government vacancies."),
    ("ntgov", "registry", PUBLIC, {"NT": "northern territory|darwin|alice springs"}, "NT government vacancies."),
    ("actgov", "registry", PUBLIC, {"ACT": "australian capital territory|canberra"}, "ACT government vacancies via RSS."),
    ("nswgov", "alerts_only", PUBLIC, {"NSW": NSW_PLACES},
     "Use NSW government email alerts due to the site's anti-bot check."),
    ("tasgov", "alerts_only", PUBLIC, {"TAS": "tasmania|hobart|launceston"},
     "Use Tasmania government email alerts due to the site's anti-bot check."),
    ("apsjobs", "registry", PUBLIC, {}, "APSJobs covers federal public service roles."),
)


FLAGS = {
    "dayforce": "robots.txt disallows automated access",
    "ethicaljobs": "review the site's terms before use",
    "gumtree": "review the site's terms before use",
}


def _search(source, query, selected, location):
    entry = {"platform": source, "keywords": query}
    if source == "workable":
        return dict(platform=source, account=query, location="Australia")
    if source == "pageup":
        # Public PageUp careers portals, one employer per search.
        if _matches("deakin", [query]):
            return dict(platform=source, client="949", portal="cw", lang="en", company="Deakin University")
        if _matches(r"monash|universit(?:y|ies)", [query]):
            return dict(platform=source, client="513", portal="cw", lang="en", company="Monash University")
        return dict(platform=source, client="391", portal="cw", lang="en", company="Melbourne Water")
    if source == "dayforce":
        return dict(platform=source, client="sydneywater", company="Sydney Water")
    if source == "jobtools":
        entry.update(board=selected[0].lower(), location=location, pages=1)
    elif source == "sagov":
        entry.update(location=location)
    elif source == "gumtree":
        entry.update(location=location or "Australia")
    elif source == "apsjobs":
        entry.update(state=selected, classification=[], department=[], max_pages=1)
    elif source == "ethicaljobs":
        entry.update(locations=[], categories=[])
    return entry


def _strings(value):
    if isinstance(value, str):
        if value.strip():
            yield value.strip()
    elif isinstance(value, (list, dict)):
        for item in value.values() if isinstance(value, dict) else value:
            yield from _strings(item)


def _matches(pattern, values):
    rx = re.compile(rf"\b(?:{pattern})\b", re.I)
    return any(rx.search(re.sub(r"[-_]+", " ", value)) for value in values)


def _search_key(search):
    # Labels and pagination do not change which jobs the search targets.
    def normalise(value):
        if isinstance(value, list):
            return tuple(sorted(normalise(item) for item in value))
        return str(value).strip().casefold()

    keys = ("platform", "account", "client", "portal", "lang", "board", "keywords",
            "location", "state", "classification", "department", "locations", "categories")
    return tuple((key, normalise(search[key])) for key in keys if search.get(key))


def suggest(targets: dict, profile: dict | None = None) -> list[dict]:
    """Rank specific matches ahead of location-only and national defaults."""
    tracks = targets.get("tracks", [])
    searches = [s for t in [targets, *tracks] for s in t.get("searches", [])]
    existing = {_search_key(s) for s in searches}
    ranking = targets.get("ranking", {})
    profile = profile or {}
    prefs = profile.get("preferences") or {}
    filters = [t.get("filters") or {} for t in [targets, *tracks]]
    limits = list(_strings([t.get(k) for t in [targets, *tracks, *filters] for k in ("locations_include", "locations")]))
    preferred = list(_strings([prefs.get("locations_in_priority"), prefs.get("preferred_locations"),
                              profile.get("locations_in_priority"), profile.get("preferred_locations"),
                              ranking.get("preferred_locations"), ranking.get("secondary_locations")]))
    places = limits or preferred or list(_strings([s.get(k) for s in searches for k in ("where", "location", "locations", "state")]))
    states = {code for _, _, _, aliases, _ in RULES for code, names in aliases.items()
              if _matches(code + "|" + names, places)}
    allowed = set(states)
    if not states and (not places or any(p.casefold() in {"australia", "nationwide", "all australia"} for p in places)):
        allowed = {"NSW", "VIC", "QLD", "WA"}
    terms = list(_strings([t.get(k) for t in tracks for k in
                           ("title_include", "titles", "keywords", "description_include", "employers", "sectors")]))
    terms.extend(_strings([s.get(k) for s in searches for k in ("keywords", "what")]))
    employers = terms + list(_strings(profile))
    public_terms = [term for term in terms if _matches(PUBLIC, [term])]
    default_term = next(iter(terms), "")
    ranked = []
    for source, status, pattern, aliases, why in RULES:
        selected = [code for code in aliases if code in allowed]
        if aliases and not selected:
            continue
        if status == "registry":
            status = "built" if sources.get(source) is not None else "planned"
        if pattern == PUBLIC:
            if not states and not public_terms:
                continue
            queries = public_terms or [default_term]
            # National fallback states come last.
            priority = 1 if states and aliases else 2
            if aliases and not states:
                priority = 3
            elif source == "wagov" and status == "built" and public_terms:
                priority = 0
        else:
            evidence = employers if source in ("pageup", "dayforce") else terms
            if source == "workable":
                queries = [match[1] for value in employers for match in re.finditer(pattern, value, re.I)]
            else:
                queries = [term for term in evidence if _matches(pattern, [term])]
            if source == "pageup":
                # Prefer named employers over the generic water industry fallback.
                queries.sort(key=lambda term: bool(_matches(WATER, [term])))
            if not queries:
                continue
            priority = 1
        search = None
        if status == "built":
            if source == "apsjobs":
                selected = sorted(states)
            location = next(iter(places), "")
            if aliases:
                code = selected[0]
                location = next((place for place in places if _matches(code + "|" + aliases[code], [place])), "")
            for query in queries:
                search = _search(source, query.rstrip("*").strip(), selected, location)
                if _search_key(search) not in existing:
                    break
            else:
                continue
        if source in FLAGS:
            why += " Flagged: " + FLAGS[source] + "."
        if status == "official connector":
            why += " Agent-run only."
        ranked.append((priority, {"source": source, "status": status, "search": search,
                                  "flagged": source in FLAGS, "why": why.format(states=" and ".join(selected))}))
    return [row for _, row in sorted(ranked, key=lambda pair: pair[0])]


if __name__ == "__main__":
    import argparse
    import json
    from alerts import SOURCE_ALIASES, suggest as suggest_alerts
    from common import cand_dir, read_json

    parser = argparse.ArgumentParser(prog="job sources-suggest", description=__doc__)
    parser.add_argument("slug")
    slug = parser.parse_args().slug
    folder = cand_dir(slug)
    recommendations = suggest(read_json(folder / "targets.json"), read_json(folder / "intake.json", {}))
    alert_setup = {row["platform"]: row["setup"] for row in suggest_alerts(slug, recommendations)}
    for row in recommendations:
        if setup := alert_setup.get(SOURCE_ALIASES.get(row["source"], row["source"])):
            row["email_alert"] = setup
    print(json.dumps(recommendations, indent=2))
