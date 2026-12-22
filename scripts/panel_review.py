"""What the panel shows for reviewing and deciding (roadmap phase 3.3): the AI's proposals as diffs, documents next to their text
with earlier versions, comments on a paragraph, pending questions as forms, the AI picker and the guided / developer switch.

Python standard library only, no state of its own: everything is a file the harness already has.

  candidates/<slug>/proposals/*.json   what `propose_intake`, `propose_targets` and `propose_cv` (scripts/mcp_server.py) saved
  candidates/<slug>/comments.json      the person's comments, the format docs/MCP.md defines; the agent reads them with `read_comments`
  candidates/<slug>/pending_questions.json   questions from the daily run and from `ask_person`; answers go through
                                       mcp_server.save_answer (the same code path the agent's tool uses), source "person via panel"
  <data dir>/settings.json             `ai_app` (the agent the person uses) and `agent_mode` (guided | developer), other keys kept

The panel never signs for the person. Approving an intake or targets proposal writes the file through code and asks for the matching
approval, which still needs the passphrase signature in Profile → Approvals.

A "target" names what a comment or a view is about: `proposals/<file>.json`, `docs/...` (a file of the candidate folder) or
`packages/<day>/<folder>/<file>` (a tailored document in the daily package folder).
"""
from __future__ import annotations

import contextlib
import difflib
import io
import json
import os
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any

from common import HARNESS_VERSION, ROOT, agent_mode, cand_dir, data_dir, now_iso, read_json, setting

SCHEMA = "job-harness.panel/v1"
CAPABILITIES = ["board", "status-light", "approvals", "passphrase-signature", "tracks-editor", "mode-switch",
                "review-proposals", "review-documents", "document-versions", "comments", "pending-questions",
                "ai-picker", "agent-mode", "contract"]

COMMENT_MAX, ANCHOR_MAX, TARGET_MAX, QUOTE_MAX, ANSWER_MAX = 2000, 200, 300, 300, 2000
DOC_SUFFIXES = (".pdf", ".docx", ".json", ".md", ".txt")
PROPOSAL_RX = re.compile(r"^[A-Za-z0-9][\w.-]*\.json$")
VERSION_RX = re.compile(r"^\.\d{6}$")             # keep_previous (common.py) renames an earlier file to <stem>.<HHMMSS><suffix>
APPROVAL_TYPE = {"intake": "profile-changes", "targets": "targets"}
DECIDED = ("applied", "accepted")


class BadInput(ValueError):
    """The request cannot be done as asked (HTTP 400). A situation that changed meanwhile is a SystemExit (HTTP 409), as in the tracker."""


def pkg_root(slug: str) -> Path:
    return Path(setting("JOB_PACKAGE_DIR", str(Path.home() / "job-packages"))).expanduser() / slug


def contract() -> dict[str, Any]:
    """GET /api/contract: what this panel offers, so the agent side can check it speaks the same version."""
    return {"schema": SCHEMA, "capabilities": CAPABILITIES, "harness_version": HARNESS_VERSION}


# ---------------------------------------------------------------------------------------------------------------------
# files
# ---------------------------------------------------------------------------------------------------------------------
def write_text(path: Path, text: str) -> None:
    """Replace a file whole, so a reader (the agent, the daily run) never sees half of it. Keeps the file's permissions."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".panel-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        if path.exists():
            shutil.copymode(path, name)
        else:
            os.chmod(name, 0o644)
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def write_json(path: Path, data: Any) -> None:
    write_text(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def read_list(path: Path) -> list[Any]:
    """A JSON list file; missing is empty, damaged stops the write (it must not be overwritten by a guess)."""
    try:
        data = read_json(path, [])
    except ValueError:
        raise SystemExit(f"{path.name} is not valid JSON. Fix or remove it first.") from None
    return data if isinstance(data, list) else []


# ---------------------------------------------------------------------------------------------------------------------
# diffs
# ---------------------------------------------------------------------------------------------------------------------
def line_diff(old: list[str], new: list[str], context: int = 1) -> list[dict[str, str]]:
    """Changed lines only, with `context` unchanged lines around them: [{op: '+' | '-' | ' ' | '…', text}]. '…' marks skipped lines."""
    rows: list[dict[str, str]] = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if tag == "equal":
            lines = old[i1:i2]
            if len(lines) > 2 * context:
                if rows:
                    rows += [{"op": " ", "text": x} for x in lines[:context]]
                rows.append({"op": "…", "text": ""})
                rows += [{"op": " ", "text": x} for x in lines[-context:]]
            else:
                rows += [{"op": " ", "text": x} for x in lines]
        else:
            rows += [{"op": "-", "text": x} for x in old[i1:i2]] + [{"op": "+", "text": x} for x in new[j1:j2]]
    while rows and rows[0]["op"] == "…":
        rows.pop(0)
    while rows and rows[-1]["op"] == "…":
        rows.pop()
    if rows and rows[-1]["op"] == " " and all(r["op"] == " " for r in rows):
        return []
    return rows


def flatten(value: Any, path: str = "") -> dict[str, Any]:
    """An object as {dotted.path: leaf}: nested objects open up, lists and scalars are leaves (the unit a person reads)."""
    if isinstance(value, dict) and value:
        out: dict[str, Any] = {}
        for k, v in value.items():
            out.update(flatten(v, f"{path}.{k}" if path else str(k)))
        return out
    return {path: value}


def field_diff(old: dict[str, Any], new: dict[str, Any]) -> list[dict[str, Any]]:
    """Field by field: [{path, kind: changed | added | removed, old, new}]; for two lists also the items added and removed."""
    a, b = flatten(old), flatten(new)
    rows = []
    for path in [*a, *(p for p in b if p not in a)]:
        if path in a and path in b and a[path] == b[path]:
            continue
        kind = "changed" if path in a and path in b else "removed" if path in a else "added"
        row = {"path": path, "kind": kind, "old": a.get(path), "new": b.get(path)}
        if isinstance(a.get(path), list) and isinstance(b.get(path), list):
            row["items_removed"] = [x for x in a[path] if x not in b[path]]
            row["items_added"] = [x for x in b[path] if x not in a[path]]
        rows.append(row)
    return rows


def cv_lines(value: Any) -> list[str]:
    """One section of a CV JSON as the lines a person reads: a string is a line; a list of short strings (skills, education)
    is one line; an object's text fields become 'key: text'; bullets get a bullet."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        out: list[str] = []
        for item in value:
            if isinstance(item, list) and all(isinstance(x, str) for x in item):
                out.append(" — ".join(x for x in item if x))
            else:
                out += cv_lines(item)
        return out
    if isinstance(value, dict):
        out = []
        for k, v in value.items():
            if k == "bullets" and isinstance(v, list):
                out += [f"• {x}" for x in v]
            elif isinstance(v, str):
                out.append(f"{k}: {v}")
            else:
                out += cv_lines(v)
        return out
    return [] if value is None else [str(value)]


def cv_diff(old: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
    """Section by section: {sections: [{name, status: changed | added | removed, diff}], unchanged: [names]}."""
    names = [*new, *(k for k in old if k not in new)]
    sections, same = [], []
    for name in names:
        if str(name).startswith("_"):
            continue
        a = cv_lines(old[name]) if name in old else []
        b = cv_lines(new[name]) if name in new else []
        if a == b:
            same.append(name)
            continue
        rows = line_diff(a, b, 1) or [{"op": "+", "text": x} for x in b]
        sections.append({"name": name, "status": "added" if name not in old else "removed" if name not in new else "changed",
                         "diff": rows})
    return {"sections": sections, "unchanged": same}


# ---------------------------------------------------------------------------------------------------------------------
# proposals
# ---------------------------------------------------------------------------------------------------------------------
def proposal_path(slug: str, name: str) -> Path:
    if not isinstance(name, str) or not PROPOSAL_RX.match(name):
        raise BadInput("That is not a proposal name.")
    path = cand_dir(slug) / "proposals" / name
    if not path.is_file():
        raise SystemExit("That proposal is no longer there.")
    return path


def proposal_kind(name: str, rec: dict[str, Any]) -> str:
    """intake | targets | cv-master | cv-tailored, or unknown for a file this panel cannot act on."""
    if isinstance(rec.get("cv_json"), dict):
        return "cv-tailored" if rec.get("kind") == "tailored" else "cv-master"
    for kind in ("intake", "targets"):
        if name.startswith(kind + "-") and isinstance(rec.get("changes"), dict):
            return kind
    return "unknown"


def load_proposal(slug: str, name: str) -> tuple[Path, dict[str, Any], str]:
    path = proposal_path(slug, name)
    try:
        rec = read_json(path)
    except ValueError:
        raise BadInput("That proposal file is damaged.") from None
    if not isinstance(rec, dict):
        raise BadInput("That proposal file is damaged.")
    return path, rec, proposal_kind(name, rec)


def merge(old: dict[str, Any], changes: dict[str, Any]) -> dict[str, Any]:
    from mcp_server import merge_patch                 # the very function `propose_*` used to show the agent's diff
    return merge_patch(old, changes)


def master_cv(slug: str) -> tuple[str, dict[str, Any]]:
    """The master CV JSON a CV proposal is read against: the primary track's `cv` file (else the first track that has one)."""
    base = cand_dir(slug)
    tracks = read_json(base / "targets.json", {}).get("tracks", [])
    for t in sorted((t for t in tracks if isinstance(t, dict)), key=lambda t: not t.get("primary")):
        rel = t.get("cv")
        if isinstance(rel, str) and rel.endswith(".json") and (base / rel).is_file():
            try:
                return rel, read_json(base / rel)
            except ValueError:
                continue
    return "", {}


def breaks_go_live(slug: str, kind: str) -> bool:
    """Would changing this file break the seal of a valid go-live? (Then sending stops until the person signs again.)"""
    import gates
    valid, gid = gates.valid_approval(slug, "go-live")
    return bool(valid and f"{kind}.json" in gates.find(slug, gid)["files"])


def proposal_summary(slug: str, path: Path, open_by_target: dict[str, int]) -> dict[str, Any]:
    try:
        rec = read_json(path)
    except ValueError:
        rec = {}
    rec = rec if isinstance(rec, dict) else {}
    return {"name": path.name, "target": f"proposals/{path.name}", "kind": proposal_kind(path.name, rec),
            "note": str(rec.get("note") or ""), "job": rec.get("key") or "", "status": rec.get("status") or "pending",
            "date": rec.get("decided") or "", "modified": path.stat().st_mtime,
            "open_comments": open_by_target.get(f"proposals/{path.name}", 0)}


def proposals(slug: str) -> list[dict[str, Any]]:
    """Newest first (files are named <kind>-<nanosecond stamp>.json by the tools)."""
    folder = cand_dir(slug) / "proposals"
    files = sorted((p for p in folder.glob("*.json") if p.is_file() and PROPOSAL_RX.match(p.name)),
                   key=lambda p: (p.stat().st_mtime_ns, p.name), reverse=True) if folder.is_dir() else []
    open_by = open_counts(slug)
    return [proposal_summary(slug, p, open_by) for p in files]


def proposal_detail(slug: str, name: str) -> dict[str, Any]:
    _, rec, kind = load_proposal(slug, name)
    out: dict[str, Any] = {"name": name, "target": f"proposals/{name}", "kind": kind, "note": str(rec.get("note") or ""),
                           "status": rec.get("status") or "pending", "decided": rec.get("decided") or "",
                           "approval": rec.get("approval") or "", "job": rec.get("key") or "",
                           "comments": comments(slug, f"proposals/{name}")}
    if kind in ("intake", "targets"):
        old = read_json(cand_dir(slug) / f"{kind}.json", {})
        out |= {"file": f"{kind}.json", "fields": field_diff(old, merge(old, rec["changes"])),
                "breaks_go_live": breaks_go_live(slug, kind), "approval_type": APPROVAL_TYPE[kind]}
    elif kind.startswith("cv-"):
        base_name, old = master_cv(slug)
        out |= {"file": base_name, "against": base_name} | cv_diff(old, rec["cv_json"])
    return out


def decide(slug: str, name: str, status: str, comment: str, extra: dict[str, Any] | None = None) -> None:
    path, rec, _ = load_proposal(slug, name)
    write_json(path, rec | {"status": status, "decided": now_iso()} | (extra or {}))
    add_comment(slug, f"proposals/{name}", "proposal", comment)


def approve(slug: str, name: str, confirm_seal: bool = False) -> dict[str, Any]:
    """The person approves a proposal. Intake and targets: the file is written by code (the AI's merge patch applied to what is
    there now) and the matching approval is requested; it is NOT signed here, the person signs it with the passphrase in
    Approvals. A CV proposal is only marked accepted and the agent is told through a comment: building the documents stays with
    the agent and the scripts. Changing a file that a valid go-live seals needs `confirm_seal` (sending pauses until re-signed)."""
    import gates
    _, rec, kind = load_proposal(slug, name)
    if rec.get("status") in DECIDED:
        raise SystemExit("That proposal was already approved.")
    if kind == "unknown":
        raise BadInput("This panel cannot apply that kind of proposal.")
    if kind.startswith("cv-"):
        decide(slug, name, "accepted", "Approved by the person in the panel. Build the documents from this CV with the harness "
                                       "(job docs build) and ask for the master-docs approval.")
        return {"ok": True, "status": "accepted"}
    target = cand_dir(slug) / f"{kind}.json"
    old = read_json(target, {})
    new = merge(old, rec["changes"])
    if kind == "intake" and old.get("name") and not new.get("name"):
        raise BadInput("The change would remove the candidate's name.")
    if kind == "targets":
        if not isinstance(new.get("tracks"), list):
            raise BadInput("The change would leave targets.json without its list of tracks.")
        import sources
        from search_plan import search_plan_errors
        from triage import track_daily_limits
        try:
            track_daily_limits(new)
        except ValueError as exc:
            raise BadInput(str(exc)) from exc
        errors = search_plan_errors(new, sources.REGISTRY)
        if errors:
            raise BadInput("\n".join(errors))
    seal = breaks_go_live(slug, kind) and new != old
    if seal and not confirm_seal:
        return {"ok": False, "reason": "seal", "error": "Applying this change pauses sending until go-live is signed again."}
    if new != old:
        write_json(target, new)
    gid = gates.request(slug, APPROVAL_TYPE[kind], [f"{kind}.json"],
                        f"{kind}.json changed from the AI's proposal, approved in the panel: {str(rec.get('note') or '')[:200]}")
    decide(slug, name, "applied", f"Approved by the person in the panel and applied to {kind}.json. "
                                  f"The signature ({gid}) is still theirs to give in Approvals.", {"approval": gid})
    return {"ok": True, "status": "applied", "approval": gid, "breaks_go_live": seal}


def ask_changes(slug: str, name: str, text: str) -> dict[str, Any]:
    """'Ask for changes': the reason is a comment the agent reads with `read_comments`; the proposal is marked so."""
    if not text.strip():
        raise BadInput("Say what should change: a comment is required.")
    _, rec, _ = load_proposal(slug, name)
    if rec.get("status") in DECIDED:
        raise SystemExit("That proposal was already approved.")
    decide(slug, name, "changes-requested", text.strip())
    return {"ok": True, "status": "changes-requested"}


# ---------------------------------------------------------------------------------------------------------------------
# documents
# ---------------------------------------------------------------------------------------------------------------------
def inside(root: Path, path: Path) -> bool:
    return root.resolve() in path.resolve().parents


def master_files(slug: str) -> list[Path]:
    """The documents of the candidate folder worth reviewing: everything in docs/master, plus the CV and letter files the tracks name."""
    base = cand_dir(slug)
    found = [p for p in sorted((base / "docs" / "master").glob("*")) if p.suffix.lower() in DOC_SUFFIXES and p.is_file()
             and not VERSION_RX.match(Path(p.stem).suffix)]
    for t in read_json(base / "targets.json", {}).get("tracks", []):
        for key in ("cv", "letter", "cv_pdf"):
            rel = t.get(key) if isinstance(t, dict) else None
            p = base / rel if isinstance(rel, str) else None
            if p and p.is_file() and p.suffix.lower() in DOC_SUFFIXES and p not in found and inside(base / "docs", p):
                found.append(p)
    return found


def package_files(slug: str, days: int = 7, cap: int = 60) -> list[tuple[Path, str]]:
    """Tailored documents in the newest daily package folders, with the job each belongs to."""
    root, out = pkg_root(slug), []
    for manifest in sorted(root.glob("*/items.json"), reverse=True)[:days]:
        try:
            items = read_json(manifest, {"items": []}).get("items", [])
        except ValueError:
            continue
        for it in items:
            folder = manifest.parent / str(it.get("dir") or "")
            if not it.get("dir") or not folder.is_dir():
                continue
            title = " · ".join(filter(None, [str(it.get("title") or ""), str(it.get("company") or "")]))
            for p in sorted([*folder.glob("*.pdf"), *folder.glob("*.docx"), *folder.glob("tailored/*.json"), *folder.glob("tailored/*.md")]):
                out.append((p, title))
    return out[:cap]


def target_of(slug: str, path: Path) -> str:
    base = cand_dir(slug)
    return path.relative_to(base).as_posix() if inside(base, path) else "packages/" + path.relative_to(pkg_root(slug)).as_posix()


def resolve(slug: str, target: str) -> Path:
    """The file a document target names, or BadInput. Only `docs/...` of the candidate folder and the daily package folder."""
    if not isinstance(target, str) or not target or len(target) > TARGET_MAX or "\0" in target:
        raise BadInput("That is not a document.")
    rel = Path(target)
    if rel.is_absolute() or ".." in rel.parts:
        raise BadInput("That is not a document.")
    if rel.parts[0] == "packages" and len(rel.parts) > 1:
        root, path = pkg_root(slug), pkg_root(slug) / Path(*rel.parts[1:])
    elif rel.parts[0] == "docs":
        root, path = cand_dir(slug), cand_dir(slug) / rel
    else:
        raise BadInput("That is not a document.")
    if path.suffix.lower() not in DOC_SUFFIXES or not inside(root, path) or not path.is_file():
        raise SystemExit("That document is no longer there.")
    return path


def versions(path: Path) -> list[Path]:
    """Earlier copies next to a file, newest first: <stem>.<HHMMSS><suffix> (what keep_previous in common.py leaves) and <name>.prev."""
    found = [p for p in path.parent.iterdir() if p.is_file() and p != path and (
        p.name == path.name + ".prev" or (p.suffix == path.suffix and p.stem.startswith(path.stem + ".")
                                          and VERSION_RX.match(p.stem[len(path.stem):])))]
    return sorted(found, key=lambda p: (p.stat().st_mtime_ns, p.name), reverse=True)


def documents(slug: str) -> list[dict[str, Any]]:
    open_by = open_counts(slug)

    def row(p: Path, group: str, title: str) -> dict[str, Any]:
        t = target_of(slug, p)
        return {"target": t, "name": p.name, "group": group, "title": title, "kind": p.suffix.lower().lstrip("."),
                "modified": p.stat().st_mtime, "versions": len(versions(p)), "open_comments": open_by.get(t, 0)}
    return [row(p, "master", "") for p in master_files(slug)] + [row(p, "tailored", title) for p, title in package_files(slug)]


def leaves(value: Any, path: str = "") -> list[tuple[str, str]]:
    """The text of a CV or letter JSON as (path, text) paragraphs: each string, and each short list of strings (a skill, a degree)."""
    if isinstance(value, str):
        return [(path, value)] if value.strip() else []
    if isinstance(value, list):
        if value and all(isinstance(i, list) and all(isinstance(x, str) for x in i) for i in value):
            return [(f"{path}.{n}", " — ".join(x for x in i if x)) for n, i in enumerate(value)]
        return [leaf for n, i in enumerate(value) for leaf in leaves(i, f"{path}.{n}" if path else str(n))]
    if isinstance(value, dict):
        return [leaf for k, v in value.items() if not str(k).startswith("_")
                for leaf in leaves(v, f"{path}.{k}" if path else str(k))]
    return []


def read_text(path: Path) -> tuple[str, str]:
    """(text, problem). A PDF needs the harness's reader (Node pdfjs or Poppler); without it the PDF still shows, the text does not."""
    try:
        if path.suffix.lower() == ".json":
            return "", ""
        if path.suffix.lower() in (".md", ".txt") or path.name.endswith(".prev") and path.name[:-5].endswith((".md", ".txt")):
            return path.read_text(encoding="utf-8", errors="replace"), ""
        from facts import extract_text
        return extract_text(path), ""
    except Exception as e:                              # a damaged or unreadable file must not break the view
        return "", f"{e.__class__.__name__}"


def paragraphs_of(path: Path) -> tuple[list[dict[str, str]], str]:
    """[{anchor, label, text}]: JSON by field path; anything else by paragraph (p1, p2...), or by line when it has no blank lines."""
    if path.suffix.lower() == ".json" or path.name.endswith(".json.prev"):
        try:
            return [{"anchor": p, "label": p, "text": x} for p, x in leaves(json.loads(path.read_text(encoding="utf-8")))][:600], ""
        except ValueError:
            return [], "ValueError"
    text, problem = read_text(path)
    blocks = [re.sub(r"\s*\n\s*", " ", b).strip() for b in re.split(r"\n\s*\n", text.strip())]
    blocks = [b for b in blocks if b]
    if len(blocks) <= 1:
        blocks = [x.strip() for x in text.splitlines() if x.strip()]
    return [{"anchor": f"p{n}", "label": "", "text": b[:1500]} for n, b in enumerate(blocks[:400], 1)], problem


def lines_of(paras: list[dict[str, str]]) -> list[str]:
    return [f"{p['label']}: {p['text']}" if p["label"] else p["text"] for p in paras]


def document(slug: str, target: str, version: str = "") -> dict[str, Any]:
    """One document for review: where to open the file, its text in paragraphs a comment can name, the earlier versions, and the
    text diff of the shown version against the one before it."""
    path = resolve(slug, target)
    older = versions(path)
    chain = [path, *older]
    shown = path
    if version:
        shown = next((p for p in older if p.name == version), None)           # type: ignore[assignment]
        if shown is None:
            raise BadInput("That version does not exist.")
    paras, problem = paragraphs_of(shown)
    before = chain[chain.index(shown) + 1] if chain.index(shown) + 1 < len(chain) else None
    diff: list[dict[str, str]] = []
    if before is not None:
        diff = line_diff(lines_of(paragraphs_of(before)[0]), lines_of(paras), 1)
    when = lambda p: p.stat().st_mtime                  # noqa: E731
    return {"target": target, "name": path.name, "kind": path.suffix.lower().lstrip("."), "version": version,
            "versions": [{"id": "", "label": "current", "modified": when(path)}] +
                        [{"id": p.name, "label": p.name, "modified": when(p)} for p in older],
            "paragraphs": paras, "text_problem": problem, "previous": before.name if before else "", "has_previous": before is not None, "diff": diff, "comments": comments(slug, target)}


# ---------------------------------------------------------------------------------------------------------------------
# comments
# ---------------------------------------------------------------------------------------------------------------------
def comments_file(slug: str) -> Path:
    return cand_dir(slug) / "comments.json"


def comments(slug: str, target: str | None = None) -> list[dict[str, Any]]:
    rows = [c for c in read_list(comments_file(slug)) if isinstance(c, dict) and "target" in c]
    return [c for c in rows if target is None or c["target"] == target]


def open_counts(slug: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for c in comments(slug):
        if not c.get("resolved"):
            out[c["target"]] = out.get(c["target"], 0) + 1
    return out


def known_target(slug: str, target: str) -> bool:
    try:
        if target.startswith("proposals/"):
            proposal_path(slug, target[len("proposals/"):])
        else:
            resolve(slug, target)
    except (BadInput, SystemExit):
        return False
    return True


def add_comment(slug: str, target: str, anchor: str, text: str, quote: str = "") -> dict[str, Any]:
    """Append {id, target, anchor, text, date, resolved} to comments.json (docs/MCP.md). `quote` (optional) is the words the comment
    is about, kept so the agent sees the passage even after the document changed."""
    if not text.strip():
        raise BadInput("Write the comment first.")
    if not known_target(slug, target):
        raise BadInput("That document or proposal is not there.")
    rows = read_list(comments_file(slug))
    nums = [int(m.group(1)) for c in rows if isinstance(c, dict) and (m := re.fullmatch(r"comment-(\d+)", str(c.get("id", ""))))]
    entry: dict[str, Any] = {"id": f"comment-{max(nums, default=0) + 1}", "target": target, "anchor": anchor or "",
                             "text": text.strip(), "date": now_iso(), "resolved": False}
    if quote.strip():
        entry["quote"] = quote.strip()
    write_json(comments_file(slug), [*rows, entry])
    return entry


def resolve_comment(slug: str, cid: str, resolved: bool = True) -> dict[str, Any]:
    rows = read_list(comments_file(slug))
    for c in rows:
        if isinstance(c, dict) and c.get("id") == cid:
            c["resolved"] = resolved
            write_json(comments_file(slug), rows)
            return c
    raise SystemExit("That comment is no longer there.")


# ---------------------------------------------------------------------------------------------------------------------
# pending questions
# ---------------------------------------------------------------------------------------------------------------------
def pending_file(slug: str) -> Path:
    return cand_dir(slug) / "pending_questions.json"


def questions(slug: str) -> list[dict[str, Any]]:
    """The questions waiting for the person, as forms: free text, or one of the options. `suggested` is what the daily run's rules
    would have answered (a hint, never preselected: the person's answer is theirs)."""
    rows = read_json(pending_file(slug), {"questions": []}).get("questions", [])
    return [{"question": str(q.get("question") or ""), "why": str(q.get("why") or ""), "job": str(q.get("job") or ""),
             "options": [str(o) for o in q.get("options") or []], "date": str(q.get("date") or ""),
             "asked_by": "agent" if q.get("source") == "agent" else "daily-run",
             "suggested": "" if q.get("answered") in (None, "") else str(q["answered"]), "source": str(q.get("source") or "")}
            for q in rows if isinstance(q, dict) and q.get("status", "to-confirm") == "to-confirm" and q.get("question")]


def answer_question(slug: str, question: str, answer: str) -> dict[str, Any]:
    """Save the person's answer through the very function the agent's `save_answer` tool runs (answers.json with a dated source,
    and the question leaves pending_questions.json); the source reads 'person via panel'."""
    asked = next((q for q in questions(slug) if q["question"].strip() == question.strip()), None)
    if asked is None:
        raise SystemExit("That question was already answered or removed.")
    if asked["options"] and answer not in asked["options"]:
        raise BadInput("Choose one of the options.")
    if not answer.strip():
        raise BadInput("Write the answer first.")
    import mcp_server
    try:
        mcp_server.save_answer(slug, asked["question"], answer.strip(), client="panel")
    except ValueError as e:
        raise BadInput(str(e)) from None
    return {"ok": True, "left": len(questions(slug))}


# ---------------------------------------------------------------------------------------------------------------------
# the AI picker and the guided / developer switch
# ---------------------------------------------------------------------------------------------------------------------
#   id: (label, support level, docs/apps guide, name `job mcp register --app` knows (None: nothing to register from here))
AI_APPS = {
    "claude-desktop": ("Claude Desktop", "full", "claude-desktop.md", None),
    "claude-code": ("Claude Code", "full", "claude-code.md", "claude-code"),
    "codex-app": ("Codex app", "full", "codex-app.md", "codex"),
    "codex-cli": ("Codex CLI", "full", "codex-cli.md", "codex"),
    "opencode": ("OpenCode", "compatible", "opencode.md", "opencode"),
    "gemini": ("Gemini CLI", "compatible", "gemini-cli.md", "gemini"),
    "cursor": ("Cursor", "compatible", "cursor.md", "cursor"),
    "other": ("Other", "unguarded", None, None),
}


def settings_file() -> Path:
    return data_dir() / "settings.json"


def read_settings() -> dict[str, Any]:
    try:
        data = read_json(settings_file(), {})
    except ValueError:
        raise SystemExit("settings.json is not valid JSON. Fix it first.") from None
    return data if isinstance(data, dict) else {}


def write_setting(key: str, value: Any, *, only_if_missing: bool = False) -> None:
    """Change one key of settings.json and keep every other (env, agent_mode, ai_app...)."""
    settings = read_settings()
    if not only_if_missing or key not in settings:
        settings[key] = value
        write_json(settings_file(), settings)


def registration(register_app: str | None) -> dict[str, Any] | None:
    """Is `job mcp` registered in that app, and is the app signed in? Read from the registration tool's own status (which asks the
    official CLIs, never reading their tokens). None when there is nothing to register from here."""
    if not register_app:
        return None
    try:
        import mcp_register
        path = mcp_register.locations()[register_app]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            mcp_register.status_line(register_app, path, mcp_register.installed(register_app, path))
    except Exception:
        return {"known": False}
    fields = {k.strip(): v for k, v in re.findall(r"([\w ]+?)=(\w+)", out.getvalue())}
    yes = lambda k: fields.get(k) == "yes"             # noqa: E731
    return {"known": True, "installed": yes("installed"), "registered": yes("registered"),
            "command_exists": yes("command exists"), "signed_in": fields.get("signed in", "") or None}


def agent_mode_state() -> dict[str, str]:
    """Report the saved selection and the shared effective mode."""
    mode = str(read_settings().get("agent_mode") or "").lower()
    return {"agent_mode": mode if mode in ("guided", "developer") else "unset", "effective": agent_mode()}


def ai_state(with_registration: bool = True) -> dict[str, Any]:
    chosen = read_settings().get("ai_app")
    chosen = chosen if chosen in AI_APPS else ""
    apps = [{"id": k, "label": v[0], "level": v[1], "guide": v[2] is not None,
             "command": f"job mcp register --app {v[3]}" if v[3] else ""} for k, v in AI_APPS.items()]
    sel = next((a for a in apps if a["id"] == chosen), None)
    return {"ai_app": chosen, "apps": apps, "selected": sel,
            "registration": registration(AI_APPS[chosen][3]) if chosen and with_registration else None} | agent_mode_state()


def set_ai_app(app: str) -> dict[str, Any]:
    if app not in AI_APPS:
        raise BadInput("Choose one of the listed apps.")
    write_setting("ai_app", app)
    return {"ok": True}


def set_agent_mode(mode: str) -> dict[str, Any]:
    """The caller has already checked who may do this (local client; the passphrase for developer)."""
    if mode not in ("guided", "developer"):
        raise BadInput("Choose guided or developer.")
    write_setting("agent_mode", mode)
    return {"ok": True} | agent_mode_state()


def guide(app: str) -> dict[str, Any]:
    """The text of docs/apps/<app>.md, read-only (the page shows it as simple text)."""
    entry = AI_APPS.get(app)
    if not entry or not entry[2]:
        raise BadInput("There is no guide for that app.")
    path = ROOT / "docs" / "apps" / entry[2]
    if not path.is_file():
        raise SystemExit("That guide is not installed.")
    return {"app": app, "label": entry[0], "text": path.read_text(encoding="utf-8")}
