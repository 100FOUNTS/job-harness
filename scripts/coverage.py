"""Keyword coverage: what the ad asks for, checked against the text an ATS reads from the CV. Ideas from ai-job-search
(/apply step 5d) and career-ops (jd-skill-gap.mjs); Jobscan sells the same view as a match percentage.

  job coverage <slug> <cv.pdf|cv.docx> --job <key>     (or --text "ad text") → table + JSON

The vocabulary (see `vocab_terms`) is, in this order: the track keywords of targets.json (core, support); the items of
the catalogue (reference/catalogue.json: licences, certificates, checks, memberships, tools, knowledge;
priority "ad", or the keyword's own priority when a track keyword is the same thing); and common technologies (TECH,
priority "ad") the lists do not name: an ad that demands .NET must show .NET as a gap even when .NET is in no track
(real miss: a .NET full-stack role, 2026-11-03). Every term has a category: the catalogue's, "tool" for a TECH term,
"knowledge" for any other track keyword. Each one is:
  covered    in the CV text
  have it    not in the CV, but in intake.json (skills, coursework, experience): add it where it truthfully fits
  gap        in neither: leave it out of the CV (never stuff a keyword); the letter can address it honestly

Matching is whole word/phrase on both sides ("scala" is not "scalable"), with plain inflections allowed (audit, audits,
auditing). A term matches longer words (prefix) only when it is a stem: a catalogue item with "stem": true, or a track
keyword listed in STEMS below (hydrolog, cartograph, contaminat...). A catalogue item matches through all its aliases and
counts once. Words the catalogue lists as `generic` stay here (they are the person's own track keywords and count in the
match %); `job gaps` drops them.
No LLM: the ad's own vocabulary beyond these terms is not seen, so a low percentage is a prompt to read the ad, not a
verdict.
"""
from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import catalogue
from common import cand_dir, read_json
from catalogue import norm as _norm
from catalogue import phrase_rx

# Track keywords written as truncated stems in targets.json (prepare.score matches every keyword by prefix, so people
# wrote them that way): they keep matching longer words. Everything else is a whole word or phrase.
STEMS = {"hydrolog", "cartograph", "contaminat", "statistic", "agent", "regulator", "survey"}


TECH = [".net", "asp.net", "c#", "entity framework", "vb.net", "golang", "rust", "kotlin", "swift", "scala", "php", "ruby",
        "c++", "matlab", "azure", "gcp", "google cloud", "kubernetes", "terraform", "ansible", "kafka", "rabbitmq", "spark",
        "airflow", "databricks", "snowflake", "power bi", "tableau", "sap", "salesforce", "servicenow", "dynamics 365",
        "sharepoint", "mongodb", "redis", "elasticsearch", "graphql", "vue", "svelte", "django", "flask", "laravel",
        "spring boot", "node.js", "typescript", "react native", "flutter", "ios", "android", "linux", "powershell",
        "jenkins", "github actions", "gitlab", "selenium", "cypress", "playwright", "scada", "plc", "opc ua", "mqtt",
        "arcgis", "qgis", "fme", "pytorch", "tensorflow", "langchain", "openai", "sql server", "oracle", "mysql",
        "postgresql", "kanban", "itil", "togaf", "cissp", "pmp", "prince2"]


@dataclass(frozen=True)
class Term:
    """One thing an ad can ask for. `term` is what is reported (a catalogue item's name, else the keyword); `aliases`
    are the normalised words that count as a mention (a keyword has one, a catalogue item several)."""
    term: str
    prio: str
    category: str
    aliases: tuple[str, ...]
    stem: bool = False
    id: str | None = None
    generic: bool = False
    item: Any = None                                    # the catalogue entry (a dict), None for a plain keyword

    def has(self, text: str) -> bool:
        """`text` already normalised (_norm)."""
        return any(a in text and phrase_rx(a, self.stem).search(text) for a in self.aliases)   # substring first: cheap

    def spans(self, text: str) -> list[tuple[int, int]]:
        """Where the term is mentioned in the normalised text; overlapping alias hits are one mention."""
        found = sorted(m.span() for a in self.aliases if a in text for m in phrase_rx(a, self.stem).finditer(text))
        out: list[tuple[int, int]] = []
        for s, e in found:
            if out and s < out[-1][1]:
                out[-1] = (out[-1][0], max(out[-1][1], e))
            else:
                out.append((s, e))
        return out


def _has(term: str | Term, text: str, stem: bool = False) -> bool:
    """Whole word/phrase (plain inflections allowed); a stem keeps only the left boundary. `text` normalised (_norm)."""
    return term.has(text) if isinstance(term, Term) else bool(phrase_rx(term, stem).search(text))


def vocab_terms(slug: str, track_id: str | None = None) -> list[Term]:
    """Track keywords (core, support), catalogue items, then the common technologies, each term once."""
    from prepare import track_keywords
    targets = read_json(cand_dir(slug) / "targets.json")
    tracks = [t for t in targets["tracks"] if track_id in (None, t["id"])] or targets["tracks"]
    items = catalogue.items()
    by_alias = {a: i for i in items for a in i["aliases"]}
    tech = {_norm(t).strip() for t in TECH}
    out: list[Term] = []
    seen: set[str] = set()                              # normalised names/aliases already in the vocabulary

    def add_item(item: dict[str, Any], prio: str) -> None:
        if item["id"] not in seen:
            seen.add(item["id"]); seen.update(item["aliases"])
            out.append(Term(item["name"], prio, item["category"], item["aliases"], item["stem"], item["id"], False, item))

    for t in tracks:
        kw = track_keywords(slug, t)
        for prio in ("core", "support"):
            for term in kw[prio]:
                n = _norm(term).strip()
                if n in seen:
                    continue
                if n in by_alias:
                    add_item(by_alias[n], prio)
                    continue
                seen.add(n)
                out.append(Term(term, prio, "tool" if n in tech else "knowledge", (n,), n in STEMS,
                                generic=catalogue.is_generic(term)))
    for item in items:
        if item["id"] not in seen and not seen.intersection(item["aliases"]):
            add_item(item, "ad")
    for term in TECH:
        n = _norm(term).strip()
        if n in seen:
            continue
        if n in by_alias:
            add_item(by_alias[n], "ad")
        else:
            seen.add(n)
            out.append(Term(term, "ad", "tool", (n,)))
    return out


def vocabulary(slug: str, track_id: str | None = None) -> list[tuple[str, str]]:
    """(term, priority) the check looks for (see vocab_terms)."""
    return [(t.term, t.prio) for t in vocab_terms(slug, track_id)]


def profile_text(slug: str) -> str:
    """intake.json (skills, coursework, experience) and the experience bank, normalised: what the person has even when the CV does not say it."""
    base = cand_dir(slug)
    return _norm(json.dumps([read_json(base / "intake.json"), read_json(base / "experience.json", {})], ensure_ascii=False))


def status_of(term: str | Term, cv: str, profile: str) -> str:
    """cv and profile are already normalised (_norm). A catalogue item counts through all its aliases."""
    return "covered" if _has(term, cv) else "have it" if _has(term, profile) else "gap"


def coverage(slug: str, ad_text: str, cv_text: str, track_id: str | None = None) -> dict[str, Any]:
    ad, cv, profile = _norm(ad_text), _norm(cv_text), profile_text(slug)
    rows = [{"term": t.term, "priority": t.prio, "category": t.category, "status": status_of(t, cv, profile)}
            for t in vocab_terms(slug, track_id) if t.has(ad)]
    core = [r for r in rows if r["priority"] == "core"]
    pct = round(100 * sum(r["status"] == "covered" for r in rows) / len(rows)) if rows else None
    return {"match_pct": pct, "terms": rows,
            "core_missing": [r["term"] for r in core if r["status"] != "covered"],
            "have_it": [r["term"] for r in rows if r["status"] == "have it"],
            "gaps": [r["term"] for r in rows if r["status"] == "gap"]}


def table(r: dict[str, Any]) -> str:
    lines = [f"Match: {r['match_pct']}%" if r["match_pct"] is not None else "Match: no track keyword in the ad",
             "", "| Term | Priority | Status |", "|---|---|---|"]
    return "\n".join(lines + [f"| {x['term']} | {x['priority']} | {x['status']} |" for x in r["terms"]])


def main() -> None:
    from facts import extract_text
    from jobdb import descriptions
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("slug"); ap.add_argument("cv"); ap.add_argument("--job"); ap.add_argument("--text")
    ap.add_argument("--track"); ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    ad = a.text or (descriptions(a.slug, [a.job]).get(a.job, "") if a.job else "")
    if not ad:
        raise SystemExit("No ad text: pass --text, or --job <key> for an ad whose description is in jobs.db")
    cv = Path(a.cv) if Path(a.cv).is_absolute() or Path(a.cv).exists() else cand_dir(a.slug) / a.cv
    r = coverage(a.slug, ad, extract_text(cv), a.track)
    print(json.dumps(r, ensure_ascii=False, indent=2) if a.json else table(r))


if __name__ == "__main__":
    main()
