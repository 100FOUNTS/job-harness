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

import methods
import passphrase as credentials
from common import ROOT, HARNESS_VERSION, cand_dir, load_intake, now_iso, read_json

OLD_FILES = ("scripts/gates.py", "scripts/apply.py", "apply/apply_seek.js", "scripts/browser.py", "apply/harness_browser.js")

CODE_FILES = OLD_FILES + ("scripts/methods.py", "scripts/run_daily.py", "scripts/schedule.py", "scripts/tracker.py", "hooks/gate.py")
CODE_FILES += ("apply/indeed.js", "scripts/indeed_apply.py")
RISK_TYPES = tuple(r["approval"] for r in methods.catalog() if r["approval"])
TYPES = RISK_TYPES + ("master-docs", "profile-changes", "go-live", "targets", "report")
AGENT_OK = {"master-docs", "profile-changes", "go-live", "targets", "report"}  # agent signs ONLY after an explicit OK in
                                                                     # chat, recording the user's exact words in --note


def human_floor() -> set[str]:
    """Risk approvals always need a person. Default additional type: go-live. An owner who wants to approve everything from the chat sets
    JOB_HUMAN_SIGN="" (or a comma list) in their environment."""
    return set(RISK_TYPES) | {t for t in os.environ.get("JOB_HUMAN_SIGN", "go-live").split(",") if t}


def adir(slug: str) -> Path:
    d = cand_dir(slug) / "approvals"
    d.mkdir(exist_ok=True)
    return d


def sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_all(slug: str) -> list[dict[str, Any]]:
    return [read_json(p) | {"_path": str(p)} for p in sorted((cand_dir(slug) / "approvals").glob("*.json"))]


def find(slug: str, gid: str) -> dict[str, Any]:
    for g in load_all(slug):
        if g["id"] == gid:
            return g
    raise SystemExit(f"Approval '{gid}' not found. `job gate list {slug}`")


# Historical SEEK consent only. This fingerprint never authorises current code.
OLD_HASHES = {
    "apply/apply_seek.js": "6519939b2db3ce96ad4ea200874a7ea5b2c59a4d4070d0aca8e90f465f76be6c",
    "scripts/browser.py": "5aff7b260e8b31117a93b1eae2d044a4f6f3ce2d6369b6bb4fde4df0d15df1ba",
    "apply/harness_browser.js": "fd19d5c95d6a190ffbd95dd7df9ebd615763cc9734f9d4c41821fe8c52078cf8",
    "scripts/gates.py": "ffaebadd8e74414be4692536c938649a552cf76cd5b23801c86780eef3e6cc43",
    "scripts/apply.py": "e438cad8b2dc400cb607b4f9e578b89b24c8c2614440cac2eaea30f755bddbe2",
}


def compatible_upgrade(code: dict[str, str]) -> bool:
    """The code seal of a go-live signed under 0.12.1, before this release. That signature stays evidence of consent."""
    return bool(code) and code == OLD_HASHES


def risk_decision(g):
    if g["status"] == "signed":
        return True
    if g["status"] != "rejected":
        return False
    # Older versions marked replaced requests as rejected.
    note = g.get("rejected", {}).get("note", "")
    return bool(g.get("signed_by") or g.get("explicit_rejection")
                or not re.fullmatch(re.escape("superseded by " + g["type"]) + r"-\d+", note))


def legacy_seek_consent(slug, approval):
    records = load_all(slug)
    if any(g["type"] == approval and risk_decision(g) for g in records):
        return False
    return any(g["type"] == "go-live" and g["status"] == "signed"
               and ("code" not in g or g["code"] == OLD_HASHES)
               and human_signature_ok(g) for g in records)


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


def valid_approval(slug: str, typ: str, *, readonly: bool = False) -> tuple[bool, str]:
    if not readonly and typ in human_floor():
        legacy_snapshot()                    # before anything new can be written: legacy signatures are frozen here
    records = [g for g in load_all(slug) if g["type"] == typ]
    signed = [g for g in records if g["status"] == "signed"]
    if typ in RISK_TYPES:
        decided = [g for g in records if risk_decision(g)]
        latest = max(decided, key=lambda g: int(g["id"].rsplit("-", 1)[1]), default=None)
        signed = [latest] if latest and latest["status"] == "signed" and latest.get("candidate") == slug else []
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
    if typ in RISK_TYPES:
        code = {"candidate": slug}
    previous = [g for g in load_all(slug) if g["type"] == typ]
    gid = f"{typ}-{len(previous) + 1:02d}"
    write({"_path": str(adir(slug) / f"{date[:10]}-{gid}.json"), "id": gid, "type": typ, "status": "pending",
           "requested": date, "description": description, "files": hashes, "harness_version": HARNESS_VERSION,
           "signed_by": None} | code)
    for old in previous:
        if old["status"] == "pending":
            old.update(status="superseded" if typ in RISK_TYPES else "rejected", rejected={"note": f"superseded by {gid}", "date": date})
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
    if g["type"] in RISK_TYPES:
        lines.append("Account risk: automation is not permitted and may lead to account restrictions.")
    if compatible_upgrade(g.get("code", {})):
        lines.append("Verified code upgrade from 0.12.1 (original signature retained).")
    elif "code" in g:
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
    if g["type"] in RISK_TYPES:
        fields["candidate"] = g["candidate"]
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
    try:
        known = json.loads(legacy_snapshot().read_text(encoding="utf-8"))
    except (OSError, ValueError):                # also a private folder this process cannot write: fail closed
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
        # Read-only callers (job methods, doctor, the panel) freeze the legacy list too, once: an old signature
        # would otherwise show as unsigned until the first apply, and a person's SEEK consent must not flicker.
        return g["type"] not in RISK_TYPES and signed.get("method") != "passphrase" and legacy_trusted(g)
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
    if g["type"] in RISK_TYPES and g.get("candidate") != slug:
        raise SystemExit("Risk approval belongs to another candidate.")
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


def reject(slug: str, gid: str, note: str, *, pending_only: bool = False, passphrase: str | None = None,
           via: str = "") -> None:
    """Declining or revoking. A risk approval (riesgo-*) is the person's own decision both ways: rejecting one
    needs their passphrase, exactly like granting it, so an agent cannot switch a person's consent off."""
    g = pending(slug, gid) if pending_only else find(slug, gid)
    rejected = {"note": note, "date": now_iso()}
    if g["type"] in RISK_TYPES:
        if via not in ("terminal", "panel") or not isinstance(passphrase, str):
            raise credentials.Refused("incorrect", "Rejecting a risk approval needs the person's passphrase "
                                                   "(local panel or their own terminal).")
        if not credentials.verify(passphrase):
            raise credentials.Refused("incorrect", "Incorrect passphrase.")
        rejected |= {"by": "human", "via": via}
    g.update(status="rejected", explicit_rejection=True, rejected=rejected)
    write(g)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("slug")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("request"); p.add_argument("--type", required=True, choices=TYPES)
    p.add_argument("--files", nargs="+", default=[]); p.add_argument("--description", required=True)
    sub.add_parser("list"); sub.add_parser("verify")
    p = sub.add_parser("review"); p.add_argument("id")
    p = sub.add_parser("sign"); p.add_argument("id"); p.add_argument("--by-agent", action="store_true")
    p.add_argument("--note", default="")
    p = sub.add_parser("reject"); p.add_argument("id"); p.add_argument("--note", default="")
    a = ap.parse_args()

    if a.cmd == "request":
        if not a.files and a.type not in RISK_TYPES:
            ap.error("--files required for this approval")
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
        passphrase, via = None, ""
        if find(a.slug, a.id)["type"] in RISK_TYPES:
            if not sys.stdin.isatty():
                raise SystemExit("Only the person can reject a risk approval: use the local panel's Profile → Approvals "
                                 "or run this in your own interactive terminal.")
            if not credentials.configured():
                raise SystemExit("Set your passphrase in your own terminal first.")
            passphrase, via = getpass("Passphrase: "), "terminal"
        reject(a.slug, a.id, a.note, passphrase=passphrase, via=via); print("rejected")


if __name__ == "__main__":
    main()
