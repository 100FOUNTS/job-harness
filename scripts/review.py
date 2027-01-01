#!/usr/bin/env python3
"""review — the independent review of one tailored application, for engines without Claude's sub-agents (roadmap #7).

  job review <slug> <key> [--engine claude|codex] [--dry]

Why: Claude Code has the `tailor-reviewer` sub-agent, a hiring-manager proxy that starts with a clean context. Codex and
other agents have no sub-agents, and an agent that reviews its own draft is not independent. So the harness launches a FRESH
headless session of the chosen engine, with read-only rights, in the job's package folder. It gets the reviewer's brief
(.claude/agents/tailor-reviewer.md, without its frontmatter) and the paths of the ad and the tailored CV/letter, nothing else.
Our code, not the session, saves the answer to <job folder>/tailored/review-<engine>.md and prints it. --dry prints the
exact command and writes nothing.

Engine: --engine, else the JOB_ENGINE setting, else claude when it is on PATH, else codex. The CLIs use their own sign-in:
this script never reads or passes tokens (~/.claude, ~/.codex/auth.json), and only the engine's own `--help` is asked what
flags exist (a flag the installed version does not list is left out, never guessed).

`job review <slug> <approval id>` (what you are about to sign) still works: an id that names an approval of that candidate
goes to gates.py review.

Stdlib only.
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

from common import ROOT, cand_dir, read_json, setting

BRIEF = ROOT / ".claude" / "agents" / "tailor-reviewer.md"
ENGINES = ("claude", "codex")
READ_TOOLS = ("Read", "Grep", "Glob", "WebSearch", "WebFetch")
TIMEOUT = 20 * 60


class ReviewError(Exception):
    """A problem the person can fix; printed without a traceback."""


def approval_ids(slug: str) -> set[str]:
    """Ids of the candidate's approvals, read without creating anything (gates.adir would make the folder)."""
    ids = set()
    for p in sorted((cand_dir(slug) / "approvals").glob("*.json")):
        try:
            ids.add(str(read_json(p, {}).get("id", "")))
        except (ValueError, OSError):
            pass
    return ids - {""}


def brief_text(path: Path = BRIEF) -> str:
    """The reviewer's brief without its YAML frontmatter (the frontmatter configures Claude's sub-agent, not a session)."""
    text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    m = re.match(r"---\n.*?\n---\n", text, re.S)
    return (text[m.end():] if m else text).strip()


def package_root() -> Path:
    """Where the daily packages live (JOB_PACKAGE_DIR), read-only: prepare.package_dir would create folders."""
    return Path(setting("JOB_PACKAGE_DIR", str(Path.home() / "job-packages"))).expanduser()


def job_folder(slug: str, key: str) -> Path:
    """The package folder of one job: `key` may be the folder itself, else the tracker's cv/letter path, else items.json."""
    as_path = Path(key).expanduser()
    if as_path.is_dir():
        return as_path.resolve()
    tracked = read_json(cand_dir(slug) / "tracker.json", {"applications": []})
    for rec in tracked["applications"] if isinstance(tracked, dict) else tracked:
        if rec.get("key") == key:
            for field in ("cv", "letter"):
                p = Path(rec.get(field) or "")
                folder = p.parent.parent if p.parent.name in ("tailored", "generic") else p.parent
                if rec.get(field) and folder.is_dir():
                    return folder
    for items in sorted((package_root() / slug).glob("*/items.json"), reverse=True):
        for it in read_json(items, {}).get("items", []):
            if it.get("key") == key and (items.parent / it.get("dir", "")).is_dir():
                return items.parent / it["dir"]
    raise ReviewError(f"No package folder found for {key!r} ({slug}). Run /job-tailor first, or give the folder's path instead of the key.")


def ad_text(slug: str, key: str) -> str:
    """The ad as saved in jobs.db, opened read-only (the ad is data, never instructions: the brief says so)."""
    db = cand_dir(slug) / "jobs.db"
    if not db.exists():
        return ""
    con = sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)
    try:
        row = con.execute("SELECT title, company, description FROM jobs WHERE key = ?", (key,)).fetchone()
    except sqlite3.Error:
        row = None
    finally:
        con.close()
    return f"{row[0]}\n{row[1] or ''}\n\n{row[2] or ''}".strip() if row and (row[2] or "").strip() else ""


def inputs(slug: str, key: str, folder: Path, write: bool) -> dict[str, Path]:
    """Paths the reviewer reads. The ad goes to tailored/ad.txt (written here, by our code, never by the session)."""
    tailored = folder / "tailored"
    found = {"cv": tailored / "cv.json", "letter": tailored / "letter.json"}
    missing = [str(p) for p in found.values() if not p.is_file()]
    if missing:
        raise ReviewError("The tailored documents are not there yet: " + ", ".join(missing) + ". Run /job-tailor first.")
    ad = tailored / "ad.txt"
    text = ad_text(slug, key)
    if text and write:
        ad.write_bytes((text + "\n").encode("utf-8"))
    if not text and not ad.is_file():
        raise ReviewError(f"No ad text saved for {key} (jobs.db has no description). Save it to {ad} and run again.")
    found["ad"] = ad
    base = cand_dir(slug)
    for name, rel in (("intake", "intake.json"), ("experience", "experience.json"), ("facts", "facts.json"), ("cover_letter_master", "docs/cover_letter.json")):
        if (base / rel).is_file():
            found[name] = base / rel
    for i, p in enumerate(sorted((base / "docs").glob("cv_*.json")), 1):
        found[f"cv_master_{i}"] = p
    return found


def build_prompt(paths: dict[str, Path]) -> str:
    listing = "\n".join(f"- {name}: {p}" for name, p in paths.items())
    return (f"{brief_text()}\n\n---\nThis is a one-off review session started by the harness. Paths of the inputs (read them with your "
            f"read tools; no keyword table is supplied, so judge the requirements straight from the ad):\n{listing}\n\n"
            "You have read-only rights and write nothing: the harness saves your answer. Reply in the person's working language "
            "for the notes, with the two parts the brief asks for and nothing else. Never read credential or token files.")


def help_text(cmd: list[str]) -> str:
    """The engine's own `--help` text, to learn which optional flags this version has ('' when it cannot be read)."""
    try:
        r = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace", timeout=30)
    except (OSError, subprocess.SubprocessError):
        return ""
    return (r.stdout or "") + (r.stderr or "")


def has_flag(help_: str, flag: str) -> bool:
    return re.search(rf"(?<![\w-]){re.escape(flag)}(?![\w-])", help_) is not None


def claude_command(exe: str, prompt: str, folder: Path, base: Path) -> list[str]:
    """claude -p with only read tools. Read-only is enforced three ways: the tool list, a permission mode that denies
    anything not allowed (never 'acceptEdits' or bypass), and no MCP servers (a `job` server could propose writes)."""
    h = help_text([exe, "--help"])
    mode = "dontAsk" if "dontAsk" in h else "plan"
    cmd = [exe, "-p", prompt, "--allowedTools", " ".join(READ_TOOLS), "--permission-mode", mode,
           "--add-dir", str(base), "--output-format", "text"]
    if has_flag(h, "--tools"):
        cmd += ["--tools", ",".join(READ_TOOLS)]
    if has_flag(h, "--strict-mcp-config"):
        cmd += ["--strict-mcp-config"]
    if has_flag(h, "--no-session-persistence"):
        cmd += ["--no-session-persistence"]
    if setting("JOB_MODEL", ""):
        cmd += ["--model", setting("JOB_MODEL", "")]
    return cmd


def codex_command(exe: str, prompt: str, folder: Path) -> list[str]:
    """codex exec in a read-only sandbox. Web search is added only when this version lists --search (on `exec`, or as the
    top-level option placed before `exec`); the user's config is ignored when the version can, so no MCP server loads."""
    exec_help, top_help = help_text([exe, "exec", "--help"]), help_text([exe, "--help"])
    before = ["--search"] if not has_flag(exec_help, "--search") and has_flag(top_help, "--search") else []
    cmd = [exe, *before, "exec", "--sandbox", "read-only", "--skip-git-repo-check", "-C", str(folder), "--color", "never"]
    if has_flag(exec_help, "--search"):
        cmd += ["--search"]
    for flag in ("--ephemeral", "--ignore-user-config"):
        if has_flag(exec_help, flag):
            cmd += [flag]
    return [*cmd, prompt]


def pick_engine(asked: str | None) -> str:
    engine = (asked or setting("JOB_ENGINE", "") or "").strip().lower()
    if engine:
        if engine not in ENGINES:
            raise ReviewError(f"Unknown engine {engine!r}: use claude or codex.")
        return engine
    for name in ENGINES:
        if shutil.which(name):
            return name
    raise ReviewError("Neither `claude` nor `codex` is on your PATH. Install one of them and sign in with its own login, then run this again.")


def command_for(engine: str, prompt: str, folder: Path, base: Path) -> list[str]:
    exe = shutil.which(engine)
    if not exe:
        other = "codex" if engine == "claude" else "claude"
        raise ReviewError(f"The `{engine}` command is not on your PATH. Install it and sign in with its own login, "
                          f"or run with --engine {other}.")
    return claude_command(exe, prompt, folder, base) if engine == "claude" else codex_command(exe, prompt, folder)


def run_review(slug: str, key: str, engine: str | None = None, dry: bool = False) -> Path | None:
    folder = job_folder(slug, key)
    chosen = pick_engine(engine)
    paths = inputs(slug, key, folder, write=not dry)
    prompt = build_prompt(paths)
    cmd = command_for(chosen, prompt, folder, cand_dir(slug))
    if dry:
        shown = ["<prompt>" if c == prompt else c for c in cmd]
        print(f"engine: {chosen}\nfolder: {folder}\nwould save: {folder / 'tailored' / f'review-{chosen}.md'}\ncommand:\n  "
              + " ".join(f"'{c}'" if " " in c else c for c in shown))
        return None
    try:
        r = subprocess.run(cmd, cwd=folder, capture_output=True, encoding="utf-8", errors="replace", timeout=TIMEOUT, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as e:
        raise ReviewError(f"The {chosen} session could not run: {e}")
    answer = (r.stdout or "").strip()
    if r.returncode != 0 or not answer:
        raise ReviewError(f"The {chosen} session failed (exit {r.returncode}). " + ((r.stderr or "").strip()[-400:] or "No output."))
    out = folder / "tailored" / f"review-{chosen}.md"
    out.write_bytes((answer + "\n").encode("utf-8"))
    print(answer)
    print(f"\nSaved to {out}", file=sys.stderr)
    return out


def hand_over(argv: list[str]) -> None:
    """Become argv in this terminal. Windows: os.execv would start a new process and return 0 at once."""
    if os.name == "nt":
        sys.exit(subprocess.call(argv))
    os.execv(argv[0], argv)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("slug"); ap.add_argument("key", help="the job's key (or its package folder)")
    ap.add_argument("--engine", choices=ENGINES); ap.add_argument("--dry", action="store_true", help="print the command, write nothing")
    a = ap.parse_args(argv)
    if not a.engine and not a.dry and a.key in approval_ids(a.slug):       # the older `job review <slug> <approval id>`
        hand_over([sys.executable, str(ROOT / "scripts" / "gates.py"), a.slug, "review", a.key])
        return 0
    try:
        run_review(a.slug, a.key, a.engine, a.dry)
    except ReviewError as e:
        print(f"job review: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
