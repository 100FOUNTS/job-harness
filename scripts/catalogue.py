"""The catalogue (reference/catalogue.json): licences, certificates, checks, memberships, tools and knowledge
the Australian job market asks for, each with the words ads use for it (aliases) and, when known, how to get it.

  {"version": 1, "categories": ["licence", ...],
   "items": [{"id": "white-card", "name": "White Card (General Construction Induction)", "category": "licence",
              "aliases": ["white card", "cpcwhs1001"], "stem": false, "issuer": ..., "how": ..., "duration": ...,
              "cost_aud": ..., "url": ..., "employer_arranged": false}],
   "generic": ["reporting", "contractor", ...]}      # words too common to be a gap: never reported by `job gaps`

`"employer_arranged": true` marks what the employer runs when it hires (pre-employment medical, drug and alcohol screen,
reference check...): the person cannot do anything about it in advance, so `job gaps` lists it on one line, not as a gap.

`load()` never raises: a missing or unreadable file is an empty catalogue (the gap report then works from the track
keywords and the technology list only). `JOB_CATALOGUE_FILE` points elsewhere (tests). Matching is whole word/phrase on
both sides; only items marked `"stem": true` also match longer words (prefix). No LLM, no network.
"""
from __future__ import annotations

import json
import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from common import reference_dir

CATEGORIES = ["licence", "certificate", "check", "membership", "tool", "knowledge"]
SUFFIX = r"(?:s|es|ed|ing)?"                      # plain inflections a whole-word term may carry: audit -> audits, auditing
_cache: dict[str, tuple[float, dict[str, Any]]] = {}


def norm(text: str) -> str:
    """Lower case, hyphens and slashes as spaces (full-stack = full stack, CI/CD = ci cd), "&" as "and" (health & safety =
    health and safety). The length may differ from the input: spans only ever refer to normalised text, normalised on both sides."""
    return re.sub(r"[-‐-―/]", " ", re.sub(r"\s*&\s*", " and ", text.lower()))


@lru_cache(maxsize=4096)
def phrase_rx(term: str, stem: bool = False) -> re.Pattern[str]:
    """Whole word/phrase on both sides. A stem keeps only the left boundary (hydrolog -> hydrology, hydrological)."""
    t = re.escape(norm(term))
    if stem:
        return re.compile(rf"(?<!\w){t}")
    if not t[-1:].isalnum():
        return re.compile(rf"(?<!\w){t}(?!\w)")
    # A short single word (an acronym: BAS, SAP, AWS) takes only a plural s: "bas" + "ed" is "based" (real miss, 2026-12-08:
    # 196 ads "asked for BAS/GST").
    suffix = "s?" if " " not in norm(term).strip() and len(norm(term).strip()) <= 4 else SUFFIX
    return re.compile(rf"(?<!\w){t}{suffix}(?!\w)")


def path() -> Path:
    return Path(os.environ["JOB_CATALOGUE_FILE"]) if os.environ.get("JOB_CATALOGUE_FILE") else reference_dir() / "catalogue.json"


def _item(raw: dict[str, Any]) -> dict[str, Any] | None:
    name = str(raw.get("name") or "").strip()
    if not name:
        return None
    base = re.sub(r"\s*\([^)]*\)", "", name).strip()                       # "White Card (General ...)" also answers to "white card"
    aliases: list[str] = []
    # The name answers too, unless it is one short word: "Go (Golang)" must not match every "go" in an ad (real miss,
    # 2026-12-08: 62 environmental ads "asked for Go"). Short names are matched only when listed in `aliases`.
    own = [n for n in (name, base) if " " in n.strip() or len(n.strip()) >= 5]
    for a in [*own, *[str(x) for x in raw.get("aliases") or []]]:
        n = norm(a).strip()
        if n and n not in aliases:
            aliases.append(n)
    item = {k: v for k, v in raw.items() if k not in ("aliases",)}
    item.update({"id": raw.get("id") or re.sub(r"\W+", "-", base.lower()).strip("-"), "name": name,
                 "category": raw.get("category") or "knowledge", "stem": bool(raw.get("stem")), "aliases": tuple(aliases)})
    return item


def load() -> dict[str, Any]:
    """{"categories": [...], "items": [...], "generic": set(), "path": str}. Cached per file and modification time."""
    p = path()
    try:
        mtime = p.stat().st_mtime
    except OSError:
        mtime = -1.0
    hit = _cache.get(str(p))
    if hit and hit[0] == mtime:
        return hit[1]
    raw: dict[str, Any] = {}
    if mtime >= 0:
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            raw = data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            raw = {}
    items = [i for r in raw.get("items") or [] if isinstance(r, dict) and (i := _item(r))]
    cats = [c for c in raw.get("categories") or [] if isinstance(c, str)] or list(CATEGORIES)
    cats += [i["category"] for i in items if i["category"] not in cats]
    out = {"categories": cats, "items": items, "generic": {norm(str(g)).strip() for g in raw.get("generic") or []}, "path": str(p)}
    _cache[str(p)] = (mtime, out)
    return out


def is_employer_arranged(item: dict[str, Any] | None) -> bool:
    return bool(item and item.get("employer_arranged"))


def categories() -> list[str]:
    return load()["categories"]


def items() -> list[dict[str, Any]]:
    return load()["items"]


def item_has(item: dict[str, Any], text: str) -> bool:
    """Any alias of the item in `text` (already normalised with norm())."""
    return any(phrase_rx(a, item["stem"]).search(text) for a in item["aliases"])


def find_item(item: dict[str, Any], text: str) -> list[tuple[int, int]]:
    """Spans of every alias of the item in the normalised `text`, overlapping spans merged: several aliases = one mention."""
    spans = sorted(m.span() for a in item["aliases"] for m in phrase_rx(a, item["stem"]).finditer(text))
    out: list[tuple[int, int]] = []
    for s, e in spans:
        if out and s < out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], e))
        else:
            out.append((s, e))
    return out


def match(text: str) -> list[dict[str, Any]]:
    """The catalogue items an ad/CV/profile text mentions, each once however many aliases match (text is normalised here)."""
    t = norm(text)
    return [i for i in items() if item_has(i, t)]


def lookup(term: str) -> dict[str, Any] | None:
    """The item whose id, name or alias is `term`."""
    n = norm(term).strip()
    for i in items():
        if n == norm(i["id"]).strip() or n in i["aliases"]:
            return i
    return None


def category_of(term: str) -> str | None:
    i = lookup(term)
    return i["category"] if i else None


def is_generic(term: str) -> bool:
    return norm(term).strip() in load()["generic"]
