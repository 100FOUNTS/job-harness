"""Sealed approvals: what a person approved is bound to the sha256 of the files.

If an approved file changes later, the seal breaks and the approval stops counting
(e.g. editing intake.json after go-live puts the daily run back in dry-run).

  job gate request <slug> --type master-docs|profile-changes|go-live|targets|report --files a b --description "..."
  job gate list <slug>
  job gate verify <slug>
  job review <slug> <id>
  job sign <slug> <id>                 human signature: needs the passphrase in your terminal or local panel
  job sign <slug> <id> --by-agent --note "User approved in chat: '...'"   only for AGENT_OK types
  job gate reject <slug> <id> --note "..."
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
from getpass import getpass
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

import passphrase as credentials
from common import ROOT, HARNESS_VERSION, cand_dir, load_intake, now_iso, read_json

CODE_FILES = ("scripts/gates.py", "scripts/apply.py", "apply/apply_seek.js", "scripts/browser.py", "apply/harness_browser.js")

TYPES = ("master-docs", "profile-changes", "go-live", "targets", "report")
AGENT_OK = {"master-docs", "profile-changes", "go-live", "targets", "report"}  # agent signs ONLY after an explicit OK in
                                                                     # chat, recording the user's exact words in --note


def human_floor() -> set[str]:
    """Types only a person can sign. Default: go-live. An owner who wants to approve everything from the chat sets
    JOB_HUMAN_SIGN="" (or a comma list) in their environment."""
    return {t for t in os.environ.get("JOB_HUMAN_SIGN", "go-live").split(",") if t}


def adir(slug: str) -> Path:
    d = cand_dir(slug) / "approvals"
    d.mkdir(exist_ok=True)
    return d


def sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_all(slug: str) -> list[dict[str, Any]]:
    return [read_json(p) | {"_path": str(p)} for p in sorted(adir(slug).glob("*.json"))]


def find(slug: str, gid: str) -> dict[str, Any]:
    for g in load_all(slug):
        if g["id"] == gid:
            return g
    raise SystemExit(f"Approval '{gid}' not found. `job gate list {slug}`")


def seals_ok(slug: str, g: dict[str, Any]) -> tuple[bool, list[str]]:
    base = cand_dir(slug)
    broken = [f for f, h in g["files"].items() if not (base / f).is_file() or sha(base / f) != h]
    if g["type"] == "go-live" and "code" in g:
        code = g["code"]
        if set(code) != set(CODE_FILES):
            broken.append("harness code seal has a different file list")
        broken.extend(f"harness code changed: {f}" for f in CODE_FILES if f in code
                      and (not (ROOT / f).is_file() or sha(ROOT / f) != code[f]))
    return (not broken), broken


def valid_approval(slug: str, typ: str) -> tuple[bool, str]:
    if typ in human_floor():
        legacy_snapshot()                    # before anything new can be written: legacy signatures are frozen here
    signed = [g for g in load_all(slug) if g["type"] == typ and g["status"] == "signed"]
    if not signed:
        return False, f"no signed '{typ}' approval"
    g = signed[-1]
    if typ in human_floor() and not human_signature_ok(g):
        return False, f"'{g['id']}' needs a valid human signature"
    ok, broken = seals_ok(slug, g)
    return (True, g["id"]) if ok else (False, f"'{g['id']}' seal broken by changes in: {', '.join(broken)}")


def request(slug: str, typ: str, files: list[str], description: str) -> str:
    base = cand_dir(slug)
    for f in files:
        if not (base / f).is_file():
            raise SystemExit(f"File not found (relative to candidate folder): {f}")
    date = now_iso()
    hashes = {f: sha(base / f) for f in files}
    code = {"code": {f: sha(ROOT / f) for f in CODE_FILES}} if typ == "go-live" else {}
    previous = [g for g in load_all(slug) if g["type"] == typ]
    gid = f"{typ}-{len(previous) + 1:02d}"
    write({"_path": str(adir(slug) / f"{date[:10]}-{gid}.json"), "id": gid, "type": typ, "status": "pending",
           "requested": date, "description": description, "files": hashes, "harness_version": HARNESS_VERSION,
           "signed_by": None} | code)
    for old in previous:
        if old["status"] == "pending":
            old.update(status="rejected", rejected={"note": f"superseded by {gid}", "date": date})
            write(old)
    return gid


def write(g: dict[str, Any]) -> None:
    path = Path(g.pop("_path"))
    credentials.atomic_file(path, (json.dumps(g, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def check(label: str, fn: Any) -> str:
    """One automatic check as a checklist line; a check that cannot run says so instead of failing the review."""
    try:
        issues = fn()
    except Exception as e:
        return f"  ? {label}: not checked ({type(e).__name__}: {str(e)[:60]})"
    return f"  ✓ {label}" if not issues else f"  ✗ {label}: " + "; ".join(issues[:3])


def doc_checks(slug: str, f: str) -> list[str]:
    path = cand_dir(slug) / f
    if not path.is_file() or path.suffix not in (".docx", ".pdf", ".md", ".txt"):
        return []
    kind = "letter" if re.search(r"letter|carta|cover", path.name, re.I) else "cv"

    def lint_issues() -> list[str]:
        from lint import lint
        return lint(slug, path, kind)["issues"]

    def facts_issues() -> list[str]:
        from facts import verify
        return [f"unregistered figure {x}" for x in verify(slug, path)["unknown_figures"]]

    return [check(f"lint {f}", lint_issues), check(f"facts verify {f}", facts_issues)]


def intake_checks(slug: str) -> list[str]:
    def rules_issues() -> list[str]:
        rules = load_intake(slug).get("rules")
        return [] if rules and (rules.get("never_mention") or rules.get("never_include")) else ["intake rules empty or missing"]

    def mode_issues() -> list[str]:
        from state import load_state
        return [f"mode is '{m}'"] if (m := load_state(slug)["mode"]) == "live" else []

    return [check("intake rules present (never_mention / never_include)", rules_issues),
            check("mode is not already live", mode_issues)]


def checklist(slug: str, g: dict[str, Any]) -> str:
    """Read-only evidence for the person about to sign: seals first, then the automatic checks for this kind."""
    base = cand_dir(slug)
    lines = [f"Review {g['id']} ({g['type']}, {g['status']}), harness {g.get('harness_version', 'unknown')}", "Sealed files:"]
    for f, h in g["files"].items():
        state = "unchanged" if (base / f).is_file() and sha(base / f) == h else "CHANGED since request" if (base / f).exists() else "MISSING"
        lines.append(f"  {'✓' if state == 'unchanged' else '✗'} {f}: {state}")
    if "code" in g:
        lines.append("Sealed harness code:")
        for f, h in g["code"].items():
            unchanged = (ROOT / f).is_file() and sha(ROOT / f) == h
            lines.append(f"  {'✓' if unchanged else '✗'} {f}: {'unchanged' if unchanged else 'CHANGED or MISSING'}")
    lines.append("Automatic checks:")
    extra = {"master-docs": lambda: [c for f in g["files"] for c in doc_checks(slug, f)],
             "targets": lambda: intake_checks(slug), "go-live": lambda: intake_checks(slug)}.get(g["type"])
    lines += (extra() if extra else []) or ["  (none for this kind)"]
    return "\n".join(lines)


def signature_mac(g: dict[str, Any], date: str, *, create: bool = False) -> str:
    fields = {k: g[k] for k in ("id", "type", "files")}
    if "code" in g:
        fields["code"] = g["code"]
    payload = json.dumps(fields | {"date": date}, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hmac.new(credentials.sign_key(create=create), payload, "sha256").hexdigest()


def canonical(g: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps({k: v for k, v in g.items() if k != "_path"}, sort_keys=True,
                                     ensure_ascii=False).encode("utf-8")).hexdigest()


def legacy_file() -> Path:
    return credentials.private_dir() / "legacy_signatures.json"


def legacy_trusted(g: dict[str, Any]) -> bool:
    """A human signature from before the passphrase (no mac) counts only if it existed when this version first ran.
    The list is written once into the private folder, which an agent sandboxed to the data folder cannot write; an
    approval forged later in approvals/ is not on it."""
    f = legacy_snapshot()
    try:
        known = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    slug = Path(g.get("_path", "")).parent.parent.name
    return known.get(f"{slug}/{g.get('id')}") == canonical(g)


def legacy_snapshot() -> Path:
    """Write the list of pre-passphrase human signatures once (see legacy_trusted)."""
    from common import list_candidates
    f = legacy_file()
    if not f.exists():
        known = {}
        for slug in list_candidates():
            for a in load_all(slug):
                sb = a.get("signed_by") or {}
                if sb.get("by") == "human" and "mac" not in sb:
                    known[f"{slug}/{a['id']}"] = canonical(a)
        try:
            credentials.atomic_file(f, json.dumps(known, indent=2).encode("utf-8"), create_only=True)
        except FileExistsError:
            pass
    return f


def human_signature_ok(g: dict[str, Any]) -> bool:
    signed = g.get("signed_by") or {}
    if signed.get("by") != "human":
        return False
    if "mac" not in signed:
        return signed.get("method") != "passphrase" and legacy_trusted(g)
    try:
        return hmac.compare_digest(signed["mac"], signature_mac(g, signed["date"]))
    except (OSError, KeyError, TypeError, ValueError):
        return False


def pending(slug: str, gid: str) -> dict[str, Any]:
    g = find(slug, gid)
    if g["status"] != "pending":
        raise SystemExit(f"{gid} is {g['status']}, not pending")
    return g


def signable(slug: str, gid: str) -> dict[str, Any]:
    g = pending(slug, gid)
    ok, broken = seals_ok(slug, g)
    if not ok:
        raise SystemExit(f"Seal already broken ({', '.join(broken)}). Request a new approval.")
    return g


def sign_with_passphrase(slug: str, gid: str, passphrase: str, via: str) -> None:
    if via not in ("terminal", "panel"):
        raise ValueError("Unknown signature channel")
    if not credentials.verify(passphrase):
        raise credentials.Refused("incorrect", "Incorrect passphrase.")
    g = signable(slug, gid)
    date = now_iso()
    g.update(status="signed", signed_by={"by": "human", "method": "passphrase", "via": via,
                                         "date": date, "harness_version": HARNESS_VERSION,
                                         "mac": signature_mac(g, date, create=True)})
    write(g)


def sign(slug: str, gid: str, by_agent: bool, note: str) -> None:
    g = signable(slug, gid)
    if by_agent:
        if g["type"] in human_floor():
            raise SystemExit(f"'{g['type']}' needs a human signature. Open the local panel or run: job sign {slug} {gid}")
        if not note.startswith("User approved in chat:"):
            raise SystemExit('--by-agent needs --note "User approved in chat: ..."')
        g.update(status="signed", signed_by={"by": "agent", "note": note, "date": now_iso(),
                                             "harness_version": HARNESS_VERSION})
        write(g)
    else:
        if not sys.stdin.isatty():
            raise SystemExit("Use the local panel's Profile → Approvals or sign in your interactive terminal.")
        if not credentials.configured():
            raise SystemExit("Run `job passphrase set` in your terminal first.")
        print(checklist(slug, g) + "\n")
        print(g["description"])
        sign_with_passphrase(slug, gid, getpass("Passphrase: "), "terminal")
    print(f"✅ {gid} signed")


def reject(slug: str, gid: str, note: str, *, pending_only: bool = False) -> None:
    g = pending(slug, gid) if pending_only else find(slug, gid)
    g.update(status="rejected", rejected={"note": note, "date": now_iso()})
    write(g)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("slug")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("request"); p.add_argument("--type", required=True, choices=TYPES)
    p.add_argument("--files", nargs="+", required=True); p.add_argument("--description", required=True)
    sub.add_parser("list"); sub.add_parser("verify")
    p = sub.add_parser("review"); p.add_argument("id")
    p = sub.add_parser("sign"); p.add_argument("id"); p.add_argument("--by-agent", action="store_true")
    p.add_argument("--note", default="")
    p = sub.add_parser("reject"); p.add_argument("id"); p.add_argument("--note", default="")
    a = ap.parse_args()

    if a.cmd == "request":
        gid = request(a.slug, a.type, a.files, a.description)
        print(f"Requested {gid}. The person reviews with `job review {a.slug} {gid}` and signs with `job sign {a.slug} {gid}`.")
    elif a.cmd == "list":
        for g in load_all(a.slug):
            ok, _ = seals_ok(a.slug, g)
            print(f"{g['id']:22} {g['status']:9} {'seal ok' if ok else 'SEAL BROKEN'}  {g['description']}")
    elif a.cmd == "verify":
        bad = [(g["id"], seals_ok(a.slug, g)[1]) for g in load_all(a.slug) if g["status"] == "signed" and not seals_ok(a.slug, g)[0]]
        print(json.dumps({"ok": not bad, "broken": bad}, indent=2))
        sys.exit(1 if bad else 0)
    elif a.cmd == "review":
        g = find(a.slug, a.id); ok, broken = seals_ok(a.slug, g); g.pop("_path")
        print(checklist(a.slug, g) + "\n")
        print(json.dumps(g | {"seal_ok": ok, "broken": broken}, indent=2, ensure_ascii=False))
    elif a.cmd == "sign":
        sign(a.slug, a.id, a.by_agent, a.note)
    elif a.cmd == "reject":
        reject(a.slug, a.id, a.note); print("rejected")


if __name__ == "__main__":
    main()
