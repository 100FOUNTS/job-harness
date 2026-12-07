"""Build and query the public Australian employer directory.

  job employers build [--wgea PATH|URL] [--sponsors PATH] [--abn-extract PATH ...] [--out PATH]
  job employers check "<company>" [--json]
  job employers stats
  job employers seen "<company>" --linkedin "51-200"   remember the size LinkedIn shows (local, never shared)
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import io
import json
import re
import shutil
import urllib.request
from bisect import bisect_left
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator
from datetime import date
from functools import lru_cache
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any, BinaryIO
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import sponsors
from common import HARNESS_VERSION, data_dir, read_json, reference_dir
from sponsors import core, normalize
from visits import AGENCY_RX

WGEA_URL = ("https://data.gov.au/data/dataset/4d35cd80-2538-4705-82f3-d0d18e823d98/resource/"
            "380faa66-1126-4020-8b89-496821290624/download/wgea_public_dataset_2025.zip")
REFERENCE = reference_dir() / "employers.json.gz"
SEEN: Path | None = None     # override of the local "seen on LinkedIn" file (tests); None = data_dir()/data/employers_seen.json
COMPOSITION = "wgea_workforce_composition_2025.csv"
MOVEMENTS = "wgea_workforce_management_statistics_2025.csv"
FLEXIBLE_WORK = "wgea_questionnaire_flexible_work_2025.csv"
ABR_ATTRIBUTION = "ABN Bulk Extract, Australian Business Register, CC BY 3.0 AU"
ATTRIBUTION = ("Contains data derived from the WGEA Dataset (Workplace Gender Equality Agency, 2024-25 public data "
               "file, data.gov.au) and from Freedom of Information releases FA 25/01/01229, FA 23/11/00946 and "
               "FA 25/05/01968 (Australian Government Department of Home Affairs), all licensed under CC BY 3.0 AU "
               "(https://creativecommons.org/licenses/by/3.0/au/). Modified: summarised into employer size, hiring, "
               "flexible work and sponsor-list presence; names of individuals left out. Not endorsed by the "
               "Commonwealth, WGEA or the Department of Home Affairs.")
SPONSOR_SOURCES = {
    "accredited 2025-01-15": "FOI FA 25/01/01229",
    "active 2023-10-31": "FOI FA 23/11/00946",
    "active 2025-04-30": "FOI FA 25/05/01968",
}
FLEX_OPTIONS = {
    "flexible hours of work": "hours",
    "compressed working weeks": "compressed",
    "reduced hours or part time work": "part-time",
    "job sharing arrangements": "job-share",
    "working fully remote": "remote",
    "hybrid working": "remote",
    "working from home": "remote",
    "time-in-lieu": "time-in-lieu",
    "purchased leave": "purchased-leave",
    "unpaid leave": "unpaid-leave",
}
OCCUPATIONS = {
    "Professionals": "prof",
    "Technicians and Trades Workers": "tech",
    "Clerical and Administrative Workers": "admin",
    "Community and Personal Service Workers": "community",
    "Labourers": "labour",
    "Sales Workers": "sales",
    "Machinery Operators and Drivers": "machinery",
    "Other managers": "managers",
    "Senior managers": "managers",
    "Key Management Personnel": "managers",
    "Other Executives and General Managers": "managers",
    "CEOs": "managers",
    "Heads of Business": "managers",
    "Overseas Reporting Managers": "managers",
}
GOVERNMENT = re.compile(
    r"\b(?:DEPARTMENT|COUNCIL|SHIRE|CITY OF|TOWN OF|GOVERNMENT|AUTHORITY|COMMISSION|"
    r"HEALTH SERVICE|LOCAL HEALTH DISTRICT|HOSPITAL AND HEALTH|STATE OF|BOARD OF)\b"
)
ORGANISATION = re.compile(
    r"\b(?:LTD|INC|CORPORATION|CORP|NL|CO OPERATIVE|COOPERATIVE|ASSOCIATION|UNIVERSITY|"
    r"COUNCIL|SHIRE|CITY OF|TOWN OF|DEPARTMENT|MINISTRY|HOSPITAL|HEALTH|SERVICES?|COLLEGE|"
    r"SCHOOL|INSTITUTE|FOUNDATION|AUTHORITY|COMMISSION|BOARD|CHURCH|CLUB|SOCIETY|ALLIANCE|GROUP)\b"
)
FOREIGN_FORM = re.compile(r"\b(?:B V|BV|GMBH|LLC|LP|PLC|SA|AG|SPA|SDN BHD)$")
TRUST = re.compile(r"\b(?:TRUSTEES?|FAMILY|ATF)\b|\bTRUST\b(?! (?:CORPORATION|BANK|COMPANY)\b)")
JUNK = re.compile(r"\b(?:SOURCE|HOME AFFAIRS|F O I|FOI|PAGE \d+|INTERNAL DOCUMENTS|"
                  r"RELEASED BY|FREEDOM OF INFORMATION)\b")
SIZE_LABELS = {
    "en": {"large": "Large 1000+", "medium": "Medium 250–999", "100-249": "100–249",
           "under-100": "Under 100", "probably-small": "Probably small", "government": "Government",
           "agency": "Agency"},
    "es": {"large": "Grande 1000+", "medium": "Mediana 250–999", "100-249": "100–249",
           "under-100": "Menos de 100", "probably-small": "Probablemente pequeña",
           "government": "Gobierno", "agency": "Agencia"},
}
HIRING_LABELS = {
    "en": {"high": "High", "medium": "Medium", "low": "Low", "": ""},
    "es": {"high": "Alta", "medium": "Media", "low": "Baja", "": ""},
}


def wgea_file(path_or_url: str) -> Path:
    if not path_or_url.startswith(("https://", "http://")):
        return Path(path_or_url).expanduser()
    cache = Path.home() / ".cache" / "job-harness"
    cache.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha256(path_or_url.encode()).hexdigest()
    path = cache / f"wgea-{key}.zip"
    if not path.is_file():
        req = urllib.request.Request(path_or_url, headers={"User-Agent": f"job-harness/{HARNESS_VERSION}"})
        with urllib.request.urlopen(req, timeout=60) as response:
            with NamedTemporaryFile(dir=cache, delete=False) as f:
                tmp = Path(f.name)
                try:
                    shutil.copyfileobj(response, f)
                    f.close()
                    tmp.replace(path)
                finally:
                    f.close()
                    tmp.unlink(missing_ok=True)
    return path


def wgea_rows(z: ZipFile, member: str) -> Iterator[dict[str, str]]:
    with io.TextIOWrapper(z.open(member), encoding="utf-8-sig", newline="") as f:
        yield from csv.DictReader(f)


def count(row: dict[str, str]) -> int | None:
    try:
        return int(row["n_employees"])
    except (TypeError, ValueError):
        return None


def occupation_mix(counts: Counter[str], n: int) -> dict[str, int]:
    if not n:
        return {}
    # Largest remainders keep the rounded shares at 100%.
    parts = {key: divmod(value * 100, n) for key, value in counts.items() if value > 0}
    shares = {key: whole for key, (whole, _) in parts.items()}
    for key in sorted(parts, key=lambda key: (-parts[key][1], key))[:100 - sum(shares.values())]:
        shares[key] += 1
    return {key: value for key, value in shares.items() if value}


def read_flexible_work(z: ZipFile, by_abn: dict[str, dict]) -> None:
    if FLEXIBLE_WORK not in z.namelist():
        return
    for row in wgea_rows(z, FLEXIBLE_WORK):
        entry = by_abn.get((row.get("employer_abn") or "").strip())
        if entry is None:
            continue
        question = (row.get("question_text") or "").strip().split(maxsplit=1)
        response = (row.get("response") or "").strip().casefold()
        if question and question[0] == "3.1" and response in {"yes", "no"}:
            entry.setdefault("flex", {})["policy"] = response == "yes"
        elif question and question[0] == "3.2" and (option := FLEX_OPTIONS.get(response)):
            audience = (row.get("additional_question_info_2") or "").strip().casefold()
            if audience in {"all employees", "non-manager", "non-managers", "manager", "no"}:
                options = entry.setdefault("flex", {}).setdefault("options", set())
                if audience in {"all employees", "non-manager", "non-managers"}:
                    options.add(option)
    for entry in by_abn.values():
        if "options" in entry.get("flex", {}):
            entry["flex"]["options"] = sorted(entry["flex"]["options"])


def read_wgea(path: Path) -> tuple[dict, dict, str, int]:
    by_abn: dict[str, dict] = {}
    group_keys: dict[str, str] = {}
    with ZipFile(path) as z:
        # The ZIP's CSV dates are stable across rebuilds on different days.
        built = date(*max(z.getinfo(member).date_time[:3] for member in (COMPOSITION, MOVEMENTS))).isoformat()
        for row in wgea_rows(z, COMPOSITION):
            abn = row["employer_abn"].strip()
            name = row["employer_name"].strip()
            if not abn or not name:
                continue
            if abn not in by_abn:
                entry = {"name": name, "abn": abn, "industry": row["anzsic_division"].strip(),
                         "n": 0, "hires": 0, "resign": 0, "occ": Counter()}
                group = row["corporate_group_name"].strip()
                if group and group.upper() not in {"NA", "N/A"}:
                    group_key = normalize(group)
                    group_keys.setdefault(group_key, group)
                    entry["group"] = group_key
                by_abn[abn] = entry
            entry = by_abn[abn]
            n = count(row)
            if n is not None:
                entry["n"] += n
                entry["occ"][OCCUPATIONS.get(row["occupation"], "other")] += n
        movement = {"External appointments": "hires", "Resignations": "resign"}
        for row in wgea_rows(z, MOVEMENTS):
            field = movement.get(row["movement_type"])
            entry = by_abn.get(row["employer_abn"].strip())
            if field and entry is not None:
                entry[field] += count(row) or 0
        read_flexible_work(z, by_abn)

    employers: dict[str, dict] = {}
    groups = {key: {"name": name, "n": 0, "hires": 0, "resign": 0, "members": 0}
              for key, name in group_keys.items()}
    for entry in by_abn.values():
        if "group" in entry:
            group = groups[entry["group"]]
            for field in ("n", "hires", "resign"):
                group[field] += entry[field]
            group["members"] += 1
        key = normalize(entry["name"])
        if key not in employers or (entry["n"], entry["abn"]) > (
            employers[key].get("n", 0), employers[key]["abn"]
        ):
            entry["occ"] = occupation_mix(entry["occ"], entry["n"])
            employers[key] = {field: value for field, value in entry.items() if value}
    return employers, groups, built, len(by_abn)


def merge_sponsors(path: Path, employers: dict[str, dict]) -> dict:
    wgea_names = set(employers)
    wgea_cores = {core(name) for name in wgea_names} - {""}
    report: dict[str, Any] = dict.fromkeys(
        ("kept", "dropped_person_or_trust", "dropped_junk", "matched_to_wgea"), 0
    )
    samples: dict[str, list[str]] = {key: [] for key in ("kept", "dropped_person_or_trust", "dropped_junk")}
    items = read_json(path)["entries"]
    for raw_key in sorted(items):
        item = items[raw_key]
        name = item["name"]
        key = normalize(name)
        tags = sorted(set(item["lists"]) & SPONSOR_SOURCES.keys())
        letters = sum(c.isalpha() for c in key)
        marker = JUNK.search(key)
        trust = TRUST.search(key)
        # a trust's name often carries a family's name: only the exact legal name WGEA itself publishes is kept
        matched = key in wgea_names or (not trust and core(key) in wgea_cores)
        if not tags or letters < 3 or sum(c.isdigit() for c in key) > letters or marker or not core(key):
            category = "dropped_junk"
        elif not matched and (trust or not (ORGANISATION.search(key) or FOREIGN_FORM.search(key))):
            category = "dropped_person_or_trust"
        else:
            category = "kept"
            report["matched_to_wgea"] += matched
            record = employers.setdefault(key, {"name": name})
            record["sponsor"] = sorted(set(record.get("sponsor", [])) | set(tags))
        report[category] += 1
        if category == "kept":
            sample = name
        elif category == "dropped_person_or_trust":
            sample = f"[name withheld, trust marker: {trust[0]}]" if trust else (
                f"[name withheld, {len(key.split())} words, no organisation marker]"
            )
        else:
            sample = f"[OCR marker: {marker[0]}]" if marker else "[invalid row withheld]"
        if len(samples[category]) < 5 and sample not in samples[category]:
            samples[category].append(sample)
    return {**report, "samples": samples}


def abr_records(stream: BinaryIO) -> Iterator[ET.Element]:
    """Keep the current ABR record intact and detach completed XML from its parent."""
    stack: list[ET.Element] = []
    record = None
    for event, element in ET.iterparse(stream, events=("start", "end")):
        if event == "start":
            stack.append(element)
            if element.tag == "ABR":
                record = element
        else:
            if element is record:
                yield element
                record = None
            if record is None:
                element.clear()
                if len(stack) > 1:
                    stack[-2].remove(element)
            stack.pop()


def abr_extract(paths: Iterable[Path]) -> Iterator[ET.Element]:
    files = set()
    for path in paths:
        path = path.expanduser().resolve()
        if path.is_dir():
            members = {p.resolve() for p in path.rglob("*")
                       if p.suffix.lower() in {".xml", ".zip"} and p.is_file()}
            if not members:
                raise ValueError(f"no XML or ZIP files in {path}")
            files.update(members)
        else:
            files.add(path)
    for path in sorted(files):
        if path.suffix.lower() == ".zip":
            with ZipFile(path) as archive:
                members = [m for m in archive.infolist() if m.filename.lower().endswith(".xml")]
                if not members:
                    raise ValueError(f"no XML files in {path}")
                for member in members:
                    with archive.open(member) as stream:
                        yield from abr_records(stream)
        else:
            with path.open("rb") as stream:
                yield from abr_records(stream)


def merge_abr(paths: Iterable[Path], employers: dict[str, dict]) -> dict[str, int]:
    by_abn = defaultdict(list)
    sponsor_names = set()
    for key, entry in employers.items():
        if entry.get("abn"):
            by_abn[entry["abn"]].append(key)
        elif entry.get("sponsor"):
            sponsor_names.add(key)
    report = dict.fromkeys(("abr_records", "abr_individuals_skipped", "abr_locations",
                            "abr_sponsor_matches", "abr_ambiguous_names"), 0)
    located = set()
    matches: dict[str, dict[str, str] | None] = {}
    for record in abr_extract(paths):
        report["abr_records"] += 1
        entity_type = record.findtext("EntityType/EntityTypeInd", "").strip().upper()
        if entity_type == "IND":
            report["abr_individuals_skipped"] += 1
        if not entity_type or entity_type == "IND":
            continue
        abn_node = record.find("ABN")
        if abn_node is None:
            continue
        abn = (abn_node.text or "").strip()
        if not abn:
            continue
        keys = by_abn.get(abn, [])
        name = ""
        if sponsor_names and abn_node.get("status") == "ACT":
            name = normalize(record.findtext("MainEntity/NonIndividualName/NonIndividualNameText", ""))
        sponsor_match = name in sponsor_names
        if not keys and not sponsor_match:
            continue
        address = record.find("MainEntity/BusinessAddress/AddressDetails")
        location = {} if address is None else {
            field.lower(): value for field in ("State", "Postcode")
            if (value := address.findtext(field, "").strip())
        }
        for key in keys:
            if location:
                employers[key].update(location)
                located.add(key)
        if sponsor_match:
            matches[name] = None if name in matches else {"abn": abn, **location}
    for name, match in matches.items():
        if match is None:
            report["abr_ambiguous_names"] += 1
        else:
            employers[name].update(match, abr_sponsor=True)
            report["abr_sponsor_matches"] += 1
            if "state" in match or "postcode" in match:
                located.add(name)
    report["abr_locations"] = len(located)
    return report


def build(wgea: str | Path, sponsor_path: Path, out: Path, abn_extract: Iterable[Path] = ()) -> dict:
    employers, groups, built, abns = read_wgea(wgea_file(str(wgea)))
    report = merge_sponsors(sponsor_path, employers)
    abn_paths = tuple(abn_extract)
    if abn_paths:
        report.update(merge_abr(abn_paths, employers))
    directory = {
        "version": 1, "built": built, "attribution": ATTRIBUTION,
        "sources": {
            "wgea": {"year": "2024-25", "url": WGEA_URL, "licence": "CC BY 3.0 AU",
                     "attribution": "Source: Workplace Gender Equality Agency public data 2024-25, "
                                    "data.gov.au, licensed under CC BY 3.0 AU"},
            "sponsors": {
                "lists": SPONSOR_SOURCES,
                "publisher": "Australian Government Department of Home Affairs, FOI disclosure log",
                "licence": "CC BY 3.0 AU",
                "kept": "organisations only: names of individuals and trusts not published by WGEA are left out",
                "note": "Read by OCR from released PDFs; names may contain errors; a match does not mean "
                        "the employer sponsors today or for a given role.",
            },
        },
        "employers": employers,
        "groups": {key: {field: value for field, value in group.items() if value}
                   for key, group in groups.items()},
    }
    if abn_paths:
        directory["attribution"] += f" {ABR_ATTRIBUTION}. Modified: matched ABNs, states and postcodes."
        directory["sources"]["abr"] = {"attribution": ABR_ATTRIBUTION, "licence": "CC BY 3.0 AU"}
    out.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=out.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            with gzip.GzipFile(filename="", fileobj=f, mode="wb", mtime=0) as compressed:
                with io.TextIOWrapper(compressed, encoding="utf-8", newline="\n") as stream:
                    json.dump(directory, stream, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            f.close()
            tmp.replace(out)
        finally:
            f.close()
            tmp.unlink(missing_ok=True)
    load.cache_clear()
    _index.cache_clear()
    _facts.cache_clear()
    sponsors._index.cache_clear()
    return {**report, "wgea_abns": abns, "groups": len(groups), "bytes": out.stat().st_size}


@lru_cache(maxsize=2)
def load(path: Path) -> dict:
    if not path.is_file():
        return {}
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return json.load(f)


def core_index(keys: Iterable[str]) -> dict[str, list[str]]:
    index: dict[str, list[str]] = defaultdict(list)
    for key in keys:
        if short := core(key):
            index[short].append(key)
    return index


@lru_cache(maxsize=2)
def _index(path: Path) -> tuple:
    data = load(path)
    entries = data.get("employers", {})
    entities = {key: entry for key, entry in entries.items() if "abn" in entry and not entry.get("abr_sponsor")}
    groups = data.get("groups", {})
    entity_cores = core_index(entities)
    sponsor_cores = core_index(key for key, entry in entries.items() if entry.get("sponsor"))
    return (entries, entities, groups, entity_cores, core_index(groups), sponsor_cores,
            sorted(entity_cores), sorted(sponsor_cores))


def prefix_matches(short: str, index: dict[str, list[str]], keys: list[str]) -> Iterator[str]:
    if len(short.split()) >= 2 or sum(c.isalpha() for c in short) >= 5:
        prefix = short + " "
        for i in range(bisect_left(keys, prefix), len(keys)):
            if not keys[i].startswith(prefix):
                break
            yield from index[keys[i]]


def size_band(n: int) -> str:
    if n >= 1000:
        return "large"
    if n >= 250:
        return "medium"
    return "100-249" if n >= 100 else "under-100"


def hiring_band(rate: int | None) -> str:
    if rate is None:
        return ""
    if rate >= 25:
        return "high"
    return "medium" if rate >= 10 else "low"


def result(company: str, match: str | None, entry: dict, group: dict, tags: set[str]) -> dict:
    n = entry.get("n", 0)
    level = group if group.get("n", 0) > n else entry
    total = level.get("n", 0)
    rate = level.get("hires", 0) * 100 // total if total else None
    kind = "employer"
    if (entry.get("abn") and not entry.get("abr_sponsor")) or group:
        size = size_band(total)
    elif GOVERNMENT.search(normalize(company)):
        kind = size = "government"
    elif AGENCY_RX.search(company):
        kind = size = "agency"
    else:
        size = "probably-small"
    return {"match": match, "name": entry.get("name") or group.get("name") or company,
            "abn": entry.get("abn"), "state": entry.get("state", ""), "postcode": entry.get("postcode", ""),
            "flex": entry.get("flex", {}), "n": total, "entity_n": n, "group": group.get("name", ""),
            "size": size, "hires_rate": rate, "hiring": hiring_band(rate), "occ": dict(entry.get("occ", {})),
            "industry": entry.get("industry", ""), "sponsor": sorted(tags), "kind": kind}


def lookup(company: str) -> dict:
    """Match employer names and attach historical sponsor tags."""
    entries, entities, groups, entity_cores, group_cores, sponsor_cores, ordered, sponsor_ordered = _index(REFERENCE)
    norm = normalize(company or "")
    # Trading names such as “WSP in Australia” use a geographic qualifier.
    short = core(norm.removesuffix(" IN AUSTRALIA"))
    entry, group, match = {}, {}, None
    if norm in entities:
        entry, match = entities[norm], "exact"
    elif entries.get(norm, {}).get("abr_sponsor"):
        entry, match = entries[norm], "exact"
    elif candidates := entity_cores.get(short):
        entry = entities[max(candidates, key=lambda key: (entities[key].get("n", 0), key))]
        match = "likely"
    elif norm in groups or short in group_cores:
        key = norm if norm in groups else max(group_cores[short], key=lambda key: (groups[key].get("n", 0), key))
        group, match = groups[key], "group"
    else:
        key = max(prefix_matches(short, entity_cores, ordered),
                  key=lambda key: (entities[key].get("n", 0), key), default=None)
        if key is not None:
            entry, match = entities[key], "possible"
    group = group or groups.get(entry.get("group"), {})
    matched_norm = normalize(entry.get("name") or group.get("name", ""))
    sponsor_hits = {norm, matched_norm}
    for candidate in {short, core(matched_norm)}:
        sponsor_hits.update(sponsor_cores.get(candidate, []))
    if match is None:
        if entries.get(norm, {}).get("sponsor"):
            entry, match = entries[norm], "exact"
        elif candidates := sponsor_cores.get(short):
            entry, match = entries[min(candidates)], "likely"
        else:
            # Sponsor-only possibilities follow the same prefix rule.
            key = min(prefix_matches(short, sponsor_cores, sponsor_ordered), default=None)
            if key is not None:
                entry, match = entries[key], "possible"
                sponsor_hits.add(key)
    tags = {tag for key in sponsor_hits for tag in entries.get(key, {}).get("sponsor", [])}
    row = result(company or "", match, entry, group, tags)
    if seen := read_seen().get(norm, {}).get("linkedin_size"):
        row["linkedin_size"] = seen
    return row


def seen_file() -> Path:
    return SEEN or data_dir() / "data" / "employers_seen.json"


@lru_cache(maxsize=2)
def _read_seen(path: Path, stamp: tuple) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {key: value for key, value in data.items() if isinstance(value, dict)} if isinstance(data, dict) else {}


def read_seen() -> dict[str, dict]:
    """What the person's own browser showed (LinkedIn company size), by normalised name; {} without the file."""
    path = seen_file()
    try:
        info = path.stat()
    except OSError:
        return {}
    return _read_seen(path, (info.st_mtime_ns, info.st_size))


LINKEDIN_SIZE = re.compile(r"^(\d[\d,]*)\s*(?:[-–]\s*(\d[\d,]*)|(\+))$")


def clean_linkedin_size(raw: str) -> str:
    """'51-200 employees' -> '51-200'; '10,001+' -> '10001+'; '' when it is not a LinkedIn size band."""
    text = re.sub(r"\s*employees?\b.*$", "", (raw or "").strip(), flags=re.I)
    m = LINKEDIN_SIZE.match(text)
    if not m:
        return ""
    low = m[1].replace(",", "")
    return f"{low}+" if m[3] else f"{low}-{m[2].replace(',', '')}"


def mark_seen(company: str, linkedin_size: str, today: date | None = None) -> dict:
    """Remember the company size LinkedIn showed on a page that was open anyway. Written atomically, local only."""
    key, size = normalize(company or ""), clean_linkedin_size(linkedin_size)
    if not key:
        raise ValueError("company is empty")
    if not size:
        raise ValueError(f"not a LinkedIn size band: {linkedin_size!r} (expected e.g. 51-200 or 10001+)")
    path = seen_file()
    data = dict(read_seen())
    data[key] = {"linkedin_size": size, "seen": (today or date.today()).isoformat()}
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile("w", dir=path.parent, delete=False, encoding="utf-8", newline="\n") as f:
        tmp = Path(f.name)
        try:
            json.dump(data, f, ensure_ascii=False, indent=1, sort_keys=True)
            f.write("\n")
            f.close()
            tmp.replace(path)
        finally:
            f.close()
            tmp.unlink(missing_ok=True)
    _read_seen.cache_clear()
    _facts.cache_clear()
    return {"company": key, **data[key]}


NO_FACTS: dict[str, Any] = {"size": "", "size_label": "", "n": 0, "hiring": "", "hiring_label": "", "hires_rate": None,
                            "industry": "", "occ_top": [], "employer_match": None, "linkedin_size": "",
                            "state": "", "postcode": "", "flex": {}}


@lru_cache(maxsize=4096)
def _facts(company: str, lang: str, path: Path, seen: tuple) -> dict:
    row = lookup(company)
    labels = SIZE_LABELS.get(lang, SIZE_LABELS["en"])
    hiring = HIRING_LABELS.get(lang, HIRING_LABELS["en"])
    top = sorted(row["occ"].items(), key=lambda kv: (-kv[1], kv[0]))[:3]
    return {"size": row["size"], "size_label": labels[row["size"]], "n": row["n"], "hiring": row["hiring"],
            "hiring_label": hiring[row["hiring"]], "hires_rate": row["hires_rate"], "industry": row["industry"],
            "occ_top": [{"key": key, "pct": pct} for key, pct in top], "employer_match": row["match"],
            "linkedin_size": row.get("linkedin_size", ""), "state": row["state"], "postcode": row["postcode"],
            "flex": row["flex"]}


def facts(company: str, lang: str = "en") -> dict:
    """The employer facts the panel, the visits list and the package show, cached per process. All of NO_FACTS (size
    ''), never an error, when reference/employers.json.gz is missing: a miss without data is not 'probably small'."""
    if not load(REFERENCE):
        return dict(NO_FACTS)
    try:
        info = seen_file().stat()
        stamp = (info.st_mtime_ns, info.st_size)
    except OSError:
        stamp = ()
    return dict(_facts(company or "", lang, REFERENCE, (stamp, str(seen_file()))))


def line(company: str, lang: str = "en") -> str:
    """One short line for the daily package ('' without the directory):
    'Medium 250–999 · 34% external hires' / 'Probablemente pequeña (no reporta a WGEA)'. For the person's eyes only."""
    f = facts(company, lang)
    if not f["size"]:
        return ""
    es = lang == "es"
    if f["employer_match"] is None and f["size"] == "probably-small":
        text = ("Probablemente pequeña (no reporta a WGEA)" if es else "Probably small (does not report to WGEA)")
    else:
        text = f["size_label"]
        if f["hires_rate"] is not None:
            text += f" · {f['hires_rate']}% " + ("contrataciones externas" if es else "external hires")
        if f["employer_match"] == "possible":
            text += " (coincidencia posible)" if es else " (possible match)"
    if f["linkedin_size"]:
        text += f" · LinkedIn {f['linkedin_size']}"
    return text


def stats() -> dict:
    data = load(REFERENCE)
    entries, groups = data.get("employers", {}), data.get("groups", {})
    sizes: Counter[str] = Counter()
    hiring: Counter[str] = Counter()
    overlap: Counter[str] = Counter()
    for entry in entries.values():
        wgea = "abn" in entry and not entry.get("abr_sponsor")
        row = lookup(entry["name"]) if wgea else result(
            entry["name"], "exact", entry, {}, set(entry.get("sponsor", []))
        )
        sizes[row["size"]] += 1
        hiring[row["hiring"] or "unknown"] += 1
        if wgea:
            overlap["wgea"] += 1
            overlap["wgea_with_sponsor"] += bool(row["sponsor"])
        else:
            overlap["sponsor_only_legal_names"] += 1
    return {"employers": len(entries), "groups": len(groups), "size": dict(sizes),
            "hiring": dict(hiring), "sponsor_overlap": dict(overlap)}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--wgea", default=WGEA_URL)
    b.add_argument("--sponsors", type=Path, default=sponsors.data_file())
    b.add_argument("--out", type=Path, default=REFERENCE)
    b.add_argument("--abn-extract", nargs="+", type=Path, default=(), metavar="PATH",
                   help="local directories or ZIPs containing ABN Bulk Extract XML")
    c = sub.add_parser("check")
    c.add_argument("company")
    c.add_argument("--json", action="store_true")
    sub.add_parser("stats")
    sn = sub.add_parser("seen")
    sn.add_argument("company")
    sn.add_argument("--linkedin", required=True, help='size band LinkedIn shows, e.g. "51-200"')
    args = ap.parse_args()
    if args.cmd == "build":
        output = build(args.wgea, args.sponsors.expanduser(), args.out.expanduser(), args.abn_extract)
    elif args.cmd == "stats":
        output = stats()
    elif args.cmd == "seen":
        try:
            output = mark_seen(args.company, args.linkedin)
        except ValueError as e:
            raise SystemExit(f"error: {e}")
    else:
        output = lookup(args.company)
        if not args.json:
            size = SIZE_LABELS["en"][output["size"]]
            rate = output["hires_rate"]
            hiring = f" | {rate}% external hires" if rate is not None else ""
            group = f" | {output['group']}" if output["group"] and output["group"] != output["name"] else ""
            tags = f" | {', '.join(output['sponsor'])}" if output["sponsor"] else ""
            seen = f" | LinkedIn {output['linkedin_size']}" if output.get("linkedin_size") else ""
            print(f"{output['name']} ({output['match'] or 'no match'}) | {size}{group}{hiring}{tags}{seen}")
            if output["industry"]:
                print(output["industry"])
            if output["occ"]:
                print(", ".join(f"{key} {share}%" for key, share in output["occ"].items()))
            return
    print(json.dumps(output, ensure_ascii=False, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
