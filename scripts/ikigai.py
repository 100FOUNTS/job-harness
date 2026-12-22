"""Local career direction: interview prompt, printable sheet, historical fit and track proposals."""
from __future__ import annotations

import argparse
from datetime import date
from html import escape
import json
from pathlib import Path
import re
import sqlite3
from typing import NamedTuple
import unicodedata

from common import ROOT, cand_dir, candidates_dir, read_json
from guard import clean, suspicious
from jobdb import connect
from passphrase import atomic_file

FILENAME = "ikigai.json"
MAX_BYTES = 64 * 1024
LANGUAGES = ("en", "es")
STATUSES = ("provisional", "confirmed")
SHEET_MARKER = "<!-- job-harness ikigai sheet -->"


class Items(NamedTuple):
    limit: int
    element: object
    required: bool = True


class OptionalText(NamedTuple):
    limit: int


CIRCLES = ("love", "good_at", "world_needs", "paid_for")
INTERSECTIONS = ("passion", "mission", "profession", "vocation")
SCHEMA = {
    "version": 1,
    "language": 2,
    "status": 11,
    "updated": 10,
    "circles": dict.fromkeys(CIRCLES, Items(3, 32)),
    "intersections": dict.fromkeys(INTERSECTIONS, 64),
    "center": 80,
    "anti": {
        "pairs": Items(5, {"seek": 90, "holds_back": 90}),
        "cycle": OptionalText(120),
        "next_test": 120,
    },
    "roles": Items(6, {
        "title": 64, "why": 110, "wear": 110,
        "search_terms": Items(8, 64), "avoid_terms": Items(8, 64, required=False),
    }),
    "business": {"type": 64, "first_idea": 120, "first_test": 120},
    "provisional": Items(5, 95, required=False),
}
METADATA = {"version", "language", "status", "updated"}


def validate(data) -> list[str]:
    """Reject malformed data and return paths of conclusions still missing from a draft."""
    errors: list[str] = []
    missing: list[str] = []

    def inspect(value, rule, path):
        if path == "version":
            if type(value) is not int or value != rule:
                errors.append("version must be 1")
        elif isinstance(rule, dict):
            if not isinstance(value, dict):
                errors.append(f"{path or 'Sheet'} must be an object")
                return
            if value.keys() - rule.keys():
                errors.append(f"{path or 'Sheet'} contains unexpected fields")
            for key, child in rule.items():
                field = f"{path}.{key}" if path else key
                if key not in value:
                    errors.append(f"Missing field: {field}")
                else:
                    inspect(value[key], child, field)
        elif isinstance(rule, Items):
            if not isinstance(value, list) or len(value) > rule.limit:
                errors.append(f"{path} must be a list of at most {rule.limit} items")
                return
            if rule.required and not value:
                missing.append(path)
            for index, item in enumerate(value):
                inspect(item, rule.element, f"{path}[{index}]")
        else:
            limit = rule.limit if isinstance(rule, OptionalText) else rule
            if not isinstance(value, str) or len(value) > limit:
                errors.append(f"{path} must be text of at most {limit} characters")
                return
            # These are plain text fields. Have the ad guard check the same literal text the reader sees.
            _, flags = clean(escape(value))
            if flags["invisible_chars"] or suspicious(flags) or any(
                unicodedata.category(char) in {"Cc", "Cf", "Cs", "Zl", "Zp"} for char in value
            ):
                errors.append(f"{path} contains invisible, control or instruction-like text")
            elif not value.strip() and not isinstance(rule, OptionalText):
                if path in METADATA or path.endswith("]") or path.endswith(".title"):
                    errors.append(f"{path} must contain text")
                else:
                    missing.append(path)

    inspect(data, SCHEMA, "")
    if errors:
        raise ValueError("\n".join(errors))
    if data["language"] not in LANGUAGES:
        errors.append("language must be en or es")
    if data["status"] not in STATUSES:
        errors.append("status must be provisional or confirmed")
    try:
        if date.fromisoformat(data["updated"]).isoformat() != data["updated"]:
            raise ValueError
    except ValueError:
        errors.append("updated must be a valid YYYY-MM-DD date")
    for index, role in enumerate(data["roles"]):
        for field in ("search_terms", "avoid_terms"):
            for term in role[field]:
                if not re.search(r"[^\W_]", term) or "*" in term:
                    errors.append(f"roles[{index}].{field} must contain literal title phrases with letters or numbers")
                    break
    if data["status"] == "confirmed":
        errors.extend(f"Missing conclusion: {path}" for path in missing)
    if errors:
        raise ValueError("\n".join(errors))
    return missing


def read_sheet(path: Path) -> tuple[dict, list[str]]:
    if not path.is_file():
        raise ValueError(f"Missing sheet file: {path}")
    with path.open("rb") as stream:
        payload = stream.read(MAX_BYTES + 1)
    if len(payload) > MAX_BYTES:
        raise ValueError(f"Sheet must be at most {MAX_BYTES // 1024} KiB")
    try:
        data = json.loads(payload.decode("utf-8"))
    except (ValueError, RecursionError):
        raise ValueError("Expected a UTF-8 JSON sheet") from None
    return data, validate(data)


def save_sheet(path: Path, source: Path) -> list[str]:
    data, missing = read_sheet(source)
    payload = (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    if len(payload) > MAX_BYTES:
        raise ValueError(f"Formatted sheet must be at most {MAX_BYTES // 1024} KiB")
    atomic_file(path, payload)
    return missing


LABELS = {
    "en": {
        "heading": "My ikigai, career and business", "diagram": "My ikigai", "anti": "My anti-diagram",
        "love": "What I love", "good_at": "What I do well", "world_needs": "What the world needs",
        "paid_for": "What I can be paid for", "passion": "Passion", "mission": "Mission",
        "profession": "Profession", "vocation": "Vocation", "seek": "What I look for",
        "holds_back": "What holds me back", "cycle": "The repeating cycle", "next_test": "Next test",
        "roles": "Roles worth exploring", "business": "What kind of business to start",
        "type": "Business type", "first_idea": "First idea", "first_test": "First test",
        "provisional": "Provisional", "confirmed": "Confirmed", "pending": "To explore",
        "notes": "Provisional conclusions",
    },
    "es": {
        "heading": "Mi ikigai, profesión y emprendimiento", "diagram": "Mi ikigai", "anti": "Mi antidiagrama",
        "love": "Lo que amo", "good_at": "En lo que soy bueno", "world_needs": "Lo que el mundo necesita",
        "paid_for": "Por lo que me pueden pagar", "passion": "Pasión", "mission": "Misión",
        "profession": "Profesión", "vocation": "Vocación", "seek": "Lo que busco",
        "holds_back": "Lo que me frena", "cycle": "El ciclo que se repite", "next_test": "Próxima prueba",
        "roles": "Roles que vale la pena explorar", "business": "Qué tipo de negocio montar",
        "type": "Tipo de negocio", "first_idea": "Primera idea", "first_test": "Primera prueba",
        "provisional": "Provisional", "confirmed": "Confirmado", "pending": "Por explorar",
        "notes": "Conclusiones provisionales",
    },
}
CSS = """
* { box-sizing: border-box }
body { margin: 0; background: #eeece4; color: #182831; font: 16px/1.35 system-ui, sans-serif }
main { max-width: 1200px; padding: 24px; margin: auto; overflow-wrap: anywhere }
header { display: flex; align-items: baseline; flex-wrap: wrap; gap: .25em 1em; margin-bottom: .8em }
h1 { font-size: 2em; line-height: 1.05; margin: 0 }
h2 { font-size: 1.35em; line-height: 1.1; margin: 0 0 .5em }
p, dl, dd, ol, figure { margin: 0 }
time { white-space: nowrap }
.panels { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px }
section { border-radius: 12px; padding: 14px; background: #fcfaf5; break-inside: avoid }
.diagram { text-align: center }
svg { width: 100%; height: auto; display: block; margin: auto }
.region { display: grid; place-content: center; height: 100%; font: 12px/1.15 system-ui, sans-serif }
.region strong { display: block; font-size: 14px; margin-bottom: 2px }
.region.compact { font-size: 10px }
.center { color: #fff }
table { width: 100%; table-layout: fixed; border-spacing: 4px }
th, td { text-align: left; vertical-align: top; padding: .35em .55em; border-radius: .4em }
td:first-child, .roles { background: #deeee7 }
td:last-child, .business { background: #f4e6d6 }
.cycle { background: #20383f; color: #fff; padding: .55em .65em; border-radius: .4em; margin: .5em 0 }
.next { margin: .55em .3em 0 }
.roles ol { padding-left: 1.4em }
.roles li + li, dd + dt { margin-top: .35em }
dt { font-weight: 650 }
footer { margin-top: .65em }
@media screen and (max-width: 680px) {
  .panels { grid-template-columns: minmax(0, 1fr) }
  main { padding: 12px }
}
@page { size: A4 landscape; margin: 8mm }
@media print {
  body { font-size: 9pt; line-height: 1.25; background: white; print-color-adjust: exact; -webkit-print-color-adjust: exact }
  main { padding: 0 }
  .panels { gap: 2mm }
  section { padding: 2.5mm }
  table { border-spacing: 2px }
  th, td { padding: .25em .5em }
  svg { width: 100%; max-height: 82mm }
}
"""


def diagram(data: dict, labels: dict) -> str:
    positions = {
        "love": (217, 11, 166, 76), "good_at": (76, 136, 123, 116),
        "world_needs": (401, 136, 123, 116), "paid_for": (217, 298, 166, 76),
        "passion": (143, 87, 134, 62), "mission": (323, 87, 134, 62),
        "profession": (143, 237, 134, 62), "vocation": (323, 237, 134, 62),
        "center": (249, 151, 102, 78),
    }
    pending = labels["pending"]
    values = {key: " · ".join(items) for key, items in data["circles"].items()}
    values.update(data["intersections"], center=data["center"])
    regions = []
    for key, (x, y, width, height) in positions.items():
        title = labels.get(key, "Ikigai")
        css = "region center" if key == "center" else "region"
        text = values[key] if values[key].strip() else pending
        if len(text) > 55:
            css += " compact"
        regions.append(
            f'<foreignObject x="{x}" y="{y}" width="{width}" height="{height}">'
            f'<div xmlns="http://www.w3.org/1999/xhtml" class="{css}"><strong>{escape(title)}</strong>'
            f'<span>{escape(text)}</span></div></foreignObject>'
        )
    return f"""<svg viewBox="0 0 600 388" role="group" aria-label="{escape(labels['diagram'])}">
<g fill-opacity=".48" aria-hidden="true">
<circle cx="300" cy="134" r="134" fill="#79c6b2"/>
<circle cx="217" cy="190" r="134" fill="#edc66e"/>
<circle cx="383" cy="190" r="134" fill="#e8a4b7"/>
<circle cx="300" cy="246" r="134" fill="#9eb8dd"/>
</g>
<path d="M256 134 Q300 119 344 134 Q359 190 344 246 Q300 261 256 246 Q241 190 256 134Z"
 fill="#20383f" aria-hidden="true"/>
{"".join(regions)}
</svg>"""


def render(data: dict) -> str:
    labels = LABELS[data["language"]]
    pending = labels["pending"]

    def value(text: str) -> str:
        return escape(text if text.strip() else pending)

    pairs = "".join(f"<tr><td>{value(pair['seek'])}</td><td>{value(pair['holds_back'])}</td></tr>"
                    for pair in data["anti"]["pairs"])
    roles = "".join(f"<li><strong>{value(role['title'])}</strong><br>{value(role['why'])}</li>"
                    for role in data["roles"][:4])
    business = "".join(f"<dt>{labels[key]}</dt><dd>{value(data['business'][key])}</dd>"
                       for key in ("type", "first_idea", "first_test"))
    notes = " · ".join(escape(note) for note in data["provisional"])
    anti = (f"<table><thead><tr><th scope='col'>{labels['seek']}</th><th scope='col'>{labels['holds_back']}</th></tr>"
            f"</thead><tbody>{pairs}</tbody></table>" if pairs else f"<p>{pending}</p>")
    cycle = data["anti"]["cycle"]
    cycle_bar = f"<p class='cycle'><strong>{labels['cycle']}</strong><br>{value(cycle)}</p>" if cycle.strip() else ""
    roles_list = f"<ol>{roles}</ol>" if roles else f"<p>{pending}</p>"
    footer = f"<footer><strong>{labels['notes']}</strong> · {notes}</footer>" if notes else ""
    return f"""<!doctype html>
{SHEET_MARKER}
<html lang="{escape(data['language'])}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'">
<title>{labels['heading']}</title>
<style>{CSS}</style>
</head>
<body><main>
<header><h1>{labels['heading']}</h1><p><strong>{labels[data['status']]}</strong>
 · <time>{escape(data['updated'])}</time></p></header>
<div class="panels">
<section class="diagram"><h2>{labels['diagram']}</h2>{diagram(data, labels)}</section>
<section><h2>{labels['anti']}</h2>{anti}{cycle_bar}
<p class="next"><strong>{labels['next_test']}</strong><br>{value(data['anti']['next_test'])}</p></section>
<section class="roles"><h2>{labels['roles']}</h2>{roles_list}</section>
<section class="business"><h2>{labels['business']}</h2><dl>{business}</dl></section>
</div>
{footer}
</main></body>
</html>
"""


def write_sheet(path: Path, data: dict) -> None:
    content = render(data).encode("utf-8")
    if path.is_symlink():
        raise ValueError("Choose an output path without a file symlink")
    if not path.exists():
        atomic_file(path, content, create_only=True)
        return
    if not path.is_file():
        raise ValueError("Choose a new output path or an existing ikigai sheet")
    with path.open("rb") as stream:
        expected_header = f"<!doctype html>\n{SHEET_MARKER}\n".encode()
        if stream.read(len(expected_header)) != expected_header:
            raise ValueError("Choose a new output path or an existing ikigai sheet")
    atomic_file(path, content)


SENIORITY = r"(?<!\w)(?:senior|sr\.?|principal|lead|managers?|head\s+of|directors?|chief|superintendent)(?!\w)"
REASONS = {
    "no_track": "Title matched no track",
    "title_excluded": "Seniority/title excluded",
    "hard_requirement": "Hard requirement",
    "years_required": "Years required",
    "shortlist_cap": "Over shortlist cap",
    "other": "Other",
}


def phrase_pattern(terms: list[str], extra: str = "") -> re.Pattern:
    phrases = [r"(?<!\w)" + r"\s+".join(map(re.escape, term.split())) + r"(?!\w)" for term in terms]
    return re.compile("|".join(phrases + ([extra] if extra else [])) or r"(?!)", re.IGNORECASE)


def reason_group(reason: str) -> str:
    reason = reason.casefold().removeprefix("twin ad ")
    if reason.startswith("title does not match any target track"):
        return "no_track"
    if reason.startswith("seniority/title excluded"):
        return "title_excluded"
    if reason.startswith("requirement excluded"):
        return "hard_requirement"
    if re.match(r"requires \d+\+? years?\b", reason):
        return "years_required"
    if reason.startswith("over shortlist cap"):
        return "shortlist_cap"
    return "other"


def target_tracks(base: Path) -> list[dict]:
    data = read_json(base / "targets.json")
    tracks = data.get("tracks") if isinstance(data, dict) else None
    if not isinstance(tracks, list) or any(
        not isinstance(track, dict) or not isinstance(track.get("id"), str) or not track["id"]
        for track in tracks
    ):
        raise ValueError("targets.json must have a tracks list with an id for each track")
    return tracks


def fit(slug: str, base: Path, data: dict) -> dict:
    outside = dict.fromkeys((track["id"] for track in target_tracks(base)), 0)
    roles = [{
        "title": role["title"], "matched": 0, "out_of_reach": 0, "shortlisted": 0,
        "rejected": 0, "unjudged": 0, "rejection_reasons": dict.fromkeys(REASONS, 0), "rejected_examples": [],
    } for role in data["roles"]]
    patterns = [(phrase_pattern(role["search_terms"]), phrase_pattern(role["avoid_terms"], SENIORITY))
                for role in data["roles"]]
    has_database = (base / "jobs.db").is_file()
    if has_database:
        with connect(slug, readonly=True) as db:
            for ad in db.execute("SELECT key, title, company, verdict, reason, track FROM jobs ORDER BY key"):
                title = ad["title"] or ""
                matched = False
                for role, (include, exclude) in zip(roles, patterns):
                    if not include.search(title):
                        continue
                    matched = True
                    role["matched"] += 1
                    if exclude.search(title):
                        role["out_of_reach"] += 1
                    elif ad["verdict"] == "shortlisted":
                        role["shortlisted"] += 1
                    elif ad["verdict"] == "rejected":
                        role["rejected"] += 1
                        role["rejection_reasons"][reason_group(ad["reason"] or "")] += 1
                        if len(role["rejected_examples"]) < 5:
                            role["rejected_examples"].append({key: ad[key] or "" for key in ("key", "title", "company")})
                    else:
                        role["unjudged"] += 1
                if not matched and ad["verdict"] == "shortlisted" and ad["track"] in outside:
                    outside[ad["track"]] += 1
    return {"database_exists": has_database, "roles": roles, "shortlisted_outside_roles": outside}


def print_fit(report: dict) -> None:
    if not report["database_exists"]:
        print("No jobs.db yet. Counts are zero until ads are stored.")
    for role in report["roles"]:
        print("{title}: {matched} matched, {out_of_reach} out of reach, {shortlisted} shortlisted, "
              "{rejected} rejected, {unjudged} without a shortlist or rejection verdict".format(**role))
        for reason, count in role["rejection_reasons"].items():
            if count:
                print(f"  {REASONS[reason]}: {count}")
        for ad in role["rejected_examples"]:
            print("  {key} · {title} · {company}".format(**ad))
    print("Shortlisted ads matching no role, by existing track:")
    for track, count in report["shortlisted_outside_roles"].items():
        print(f"  {track}: {count}")


def role_id(title: str) -> str:
    words = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode().lower()
    ident = re.sub(r"[^a-z0-9]+", "-", words).strip("-")
    if not ident:
        raise ValueError("Give each proposed role a title that can form an ASCII track id")
    return "ikigai-" + ident


def propose_tracks(slug: str, base: Path, data: dict) -> str:
    from mcp_server import propose_merge

    existing = target_tracks(base)
    if not existing:
        raise ValueError("Set up a primary track before proposing career direction tracks")
    primary = next((track for track in existing if track.get("primary")), existing[0])
    template = {key: primary[key] for key in ("cv", "letter", "cv_pdf", "keywords") if key in primary}
    current = {track["id"]: track for track in existing}
    additions = []
    used = set()
    if not data["roles"]:
        raise ValueError("Add at least one role with search terms before proposing tracks")
    for role in data["roles"]:
        ident = role_id(role["title"])
        if ident in used:
            raise ValueError(f"More than one role produces track id {ident}. Give the role families distinct titles.")
        used.add(ident)
        phrases = list(dict.fromkeys(" ".join(term.split()) for term in role["search_terms"]))
        if not phrases:
            raise ValueError(f"Add search terms for {role['title']} before proposing tracks")
        if ident in current:
            if current[ident].get("title_include") != phrases:
                raise ValueError(f"Track {ident} already exists with different phrases. Review it in targets first.")
            continue
        additions.append(template | {"id": ident, "title_include": phrases, "rank_adjust": 0, "searches": []})
    if not additions:
        raise ValueError("Every role already has a track with these title phrases")
    note = "Career direction title phrases for review. The owner sets the final track order."
    return propose_merge(slug, "targets", {"tracks": existing + additions}, note)["path"]


def print_check(missing: list[str]) -> None:
    if missing:
        print("Provisional sheet. Missing conclusions:")
        for path in missing:
            print(f"  {path}")
    else:
        print("Sheet is valid. All required conclusions are present.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("slug")
    sub = parser.add_subparsers(dest="command", required=True)
    prompt = sub.add_parser("prompt", help="print the interview prompt")
    prompt.add_argument("--lang", choices=LANGUAGES, default="en")
    save = sub.add_parser("save", help="validate and save interview conclusions")
    save.add_argument("--file", type=Path, required=True)
    sub.add_parser("check", help="validate the saved sheet and list missing conclusions")
    sheet = sub.add_parser("sheet", help="render a printable HTML sheet")
    sheet.add_argument("--out", type=Path)
    history = sub.add_parser("fit", help="compare role titles with historical filter decisions")
    history.add_argument("--json", action="store_true")
    sub.add_parser("tracks", help="write a targets proposal for the owner to review")
    args = parser.parse_args()

    try:
        if args.command == "prompt":
            path = ROOT / "docs" / "prompts" / f"ikigai-interview.{args.lang}.md"
            print(path.read_text(encoding="utf-8"), end="")
            return
        if (not args.slug or args.slug in {".", ".."} or re.search(r"[/\\:]", args.slug)
                or (candidates_dir() / args.slug).resolve().parent != candidates_dir().resolve()):
            raise ValueError("Expected a candidate slug inside the candidates folder")
        base = cand_dir(args.slug)
        stored = base / FILENAME
        if stored.is_symlink():
            raise ValueError("The saved sheet must be a local file in the candidate folder")
        if args.command == "save":
            missing = save_sheet(stored, args.file.expanduser())
            print(f"Saved {stored}")
            print_check(missing)
            return
        data, missing = read_sheet(stored)
        if args.command == "check":
            print_check(missing)
        elif args.command == "sheet":
            out = args.out.expanduser() if args.out else base / "ikigai.html"
            write_sheet(out, data)
            print(out)
        elif args.command == "fit":
            report = fit(args.slug, base, data)
            if args.json:
                print(json.dumps(report, ensure_ascii=False, indent=2))
            else:
                print_fit(report)
        elif args.command == "tracks":
            print(f"Proposal for the owner's review in the panel: {propose_tracks(args.slug, base, data)}")
    except (ValueError, OSError, sqlite3.Error) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
