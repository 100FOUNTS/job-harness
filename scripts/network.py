"""Import a private LinkedIn connections export and match it to candidate employers."""
from __future__ import annotations

import argparse
import csv
import json
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from common import cand_dir, read_json
from jobdb import shortlisted
from tracker import load as tracked
from visits import ckey

FILENAME = "network.json"
COLUMNS = {"First Name": "first_name", "Last Name": "last_name", "URL": "url",
           "Email Address": "email", "Company": "company", "Position": "position",
           "Connected On": "connected_on"}
DISPLAY_FIELDS = ("name", "position", "url", "connected_on")
PEOPLE_HEADING = "People you know at this employer"


def profile_url(value: str) -> str:
    """Only link to HTTPS LinkedIn URLs from an imported CSV."""
    if any(char.isspace() or ord(char) < 32 or char == "\\" for char in value):
        return ""
    try:
        parts = urlsplit(value)
        host = parts.hostname or ""
    except ValueError:
        return ""
    if (parts.scheme == "https" and parts.netloc.lower() == host
            and (host == "linkedin.com" or host.endswith(".linkedin.com"))):
        return value
    return ""


def parse_connections(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as source:
        rows = csv.reader(source, strict=True)
        for row in rows:
            header = [column.strip() for column in row]
            if COLUMNS.keys() <= set(header):
                break
        else:
            raise ValueError("Expected the header of a LinkedIn Connections.csv export.")

        indexes = {field: header.index(column) for column, field in COLUMNS.items()}
        connections = []
        for row in rows:
            if not any(value.strip() for value in row):
                continue
            if len(row) != len(header):
                raise ValueError(f"Invalid connection row at line {rows.line_num}.")
            connection = {field: " ".join(row[index].split()) for field, index in indexes.items()}
            connection["name"] = " ".join(filter(None, (connection["first_name"], connection["last_name"])))
            connections.append(connection)
    return connections


def import_connections(slug: str, source: Path) -> dict:
    connections = parse_connections(source)
    path = cand_dir(slug) / FILENAME
    # Stage the replacement with private permissions, leaving a previous import intact on failure.
    handle = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         prefix=f"{FILENAME}.", suffix=".tmp", delete=False)
    staged = Path(handle.name)
    try:
        with handle:
            json.dump({"connections": connections}, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        staged.replace(path)
    finally:
        staged.unlink(missing_ok=True)
    return {"count": len(connections), "companies": len(index_by_company(connections))}


def index_by_company(connections: list[dict]) -> dict[str, list[dict]]:
    groups = {}
    for connection in connections:
        company = ckey(connection["company"])
        if company and connection["name"]:
            groups.setdefault(company, []).append(connection)
    return groups


def by_company(slug: str) -> dict[str, list[dict]]:
    return index_by_company(read_json(cand_dir(slug) / FILENAME, {"connections": []})["connections"])


def at_employer(slug: str, company: str) -> list[dict]:
    return by_company(slug).get(ckey(company), []) if company else []


def display_connections(connections: list[dict]) -> list[dict]:
    return [{key: profile_url(person[key]) if key == "url" else person[key] for key in DISPLAY_FIELDS}
            for person in connections]


def employers(slug: str) -> list[dict]:
    groups = by_company(slug)
    matches = {}
    if groups:
        for job in [*tracked(slug), *shortlisted(slug)]:
            company = job.get("company") or ""
            key = ckey(company)
            if key in groups and key not in matches:
                matches[key] = {"company": company, "connections": display_connections(groups[key])}
    return sorted(matches.values(), key=lambda match: match["company"].casefold())


def print_connections(connections: list[dict]) -> None:
    for person in connections:
        print("  " + " · ".join(person[field] for field in DISPLAY_FIELDS if person[field]))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("slug")
    commands = parser.add_subparsers(dest="command", required=True)
    importing = commands.add_parser("import")
    importing.add_argument("--file", required=True, type=Path)
    listing = commands.add_parser("employers")
    listing.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        if args.command == "import":
            print(json.dumps(import_connections(args.slug, args.file.expanduser())))
            return
        matches = employers(args.slug)
        if args.json:
            print(json.dumps(matches, ensure_ascii=False, indent=2))
        else:
            for match in matches:
                print(match["company"])
                print_connections(match["connections"])
    except (ValueError, OSError, csv.Error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
