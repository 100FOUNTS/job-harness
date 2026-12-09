#!/usr/bin/env python3
"""skills_install — put the harness skills where each AI agent looks for them (roadmap #6).

  job skills install [--app codex|opencode|gemini|all] [--dry]   link every .claude/skills/<name> into the agent's skills folder
  job skills status  [--app ...] [--json]                       per agent: supported? installed? up to date?
  job skills remove  [--app ...] [--dry]                        delete only what `install` created

Confirmed skills locations (official docs, read 2026-12-09). Only these agents are touched:
  Codex (app and CLI)   $HOME/.agents/skills            symlinks are followed, folder name is free
      https://developers.openai.com/codex/skills  (308-redirects to https://learn.chatgpt.com/docs/build-skills)
  OpenCode              ~/.config/opencode/skills       the folder name is the skill's ID; it also reads ~/.claude/skills and ~/.agents/skills
      https://opencode.ai/docs/skills/
  Gemini CLI            ~/.gemini/skills/               alias ~/.agents/skills/; "name should match the directory name"
      https://geminicli.com/docs/cli/skills/   and   https://geminicli.com/docs/cli/creating-skills/
NOT confirmed, so nothing is installed and the output says so (AGENTS.md lists every skill and is the fallback):
  Cursor: cursor.com/docs/skills (and /docs/context/skills, /help/customization/skills) answered a 308 redirect to
          docs.grok.com/build/agents-window/skills, which documents Grok Build, not Cursor; its snippets in search results
          mention .cursor/skills but I could not read the user-level folder from Cursor's own page.
  Claude Code / Claude Desktop: the plugin (or the project's own .claude/skills) already carries them; nothing to link.

Rules: a skill folder is linked (symlink; copied on Windows or when symlinks are refused) and never replaces a folder this
script did not create; everything it creates is recorded in private_dir()/skills_installed.json and `remove` deletes only that.
Codex gets the namespace `job-harness-<name>` (its docs set no rule on folder names); OpenCode and Gemini keep the plain
folder name, because their docs tie the skill's name to its folder. An agent is touched only when its CLI is on PATH or its
config folder exists. Tests point HOME at a temp folder with JOB_APPS_HOME (the same override `job mcp register` uses).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any, Callable

import osutil
from common import ROOT, private_dir, read_json, save_json

SKILLS = ROOT / ".claude" / "skills"
RECORD = "skills_installed.json"
NAMESPACE = "job-harness-"


def home() -> Path:
    """The person's home folder; JOB_APPS_HOME overrides it so tests never touch the real one."""
    return Path(os.environ["JOB_APPS_HOME"]).expanduser() if os.environ.get("JOB_APPS_HOME") else Path.home()


def config_home() -> Path:
    return Path(os.environ["XDG_CONFIG_HOME"]).expanduser() if os.environ.get("XDG_CONFIG_HOME") else home() / ".config"


def codex_home() -> Path:
    return Path(os.environ["CODEX_HOME"]).expanduser() if os.environ.get("CODEX_HOME") else home() / ".codex"


# agent -> label, where its user-level skills live, whether to namespace the folder, and how to tell it is installed
AGENTS: dict[str, dict[str, Any]] = {
    "codex": {"label": "Codex (app and CLI)", "folder": lambda: home() / ".agents" / "skills", "namespaced": True,
              "cli": "codex", "config": lambda: codex_home()},
    "opencode": {"label": "OpenCode", "folder": lambda: config_home() / "opencode" / "skills", "namespaced": False,
                 "cli": "opencode", "config": lambda: config_home() / "opencode"},
    "gemini": {"label": "Gemini CLI", "folder": lambda: home() / ".gemini" / "skills", "namespaced": False,
               "cli": "gemini", "config": lambda: home() / ".gemini"},
}
UNCONFIRMED = {
    "cursor": "Cursor: its skills folder could not be confirmed from Cursor's own documentation, so nothing is installed. "
              "AGENTS.md lists every skill and Cursor reads it.",
    "claude": "Claude Code / Claude Desktop: the plugin (or the project's .claude/skills) already carries the skills; nothing to link.",
}


def skill_names(src: Path | None = None) -> list[str]:
    return sorted(p.parent.name for p in (src or SKILLS).glob("*/SKILL.md"))


def digest(folder: Path) -> str:
    """One hash for a whole skill folder (paths and bytes), to tell a copy is up to date."""
    h = hashlib.sha256()
    for p in sorted(folder.rglob("*")):
        if p.is_file():
            h.update(p.relative_to(folder).as_posix().encode())
            h.update(p.read_bytes())
    return h.hexdigest()


def record_path() -> Path:
    return private_dir() / RECORD


def load_record() -> dict[str, Any]:
    return read_json(record_path(), {}) or {}


def save_record(rec: dict[str, Any]) -> None:
    rec = {a: v for a, v in rec.items() if v.get("items")}
    if rec:
        record_path().parent.mkdir(parents=True, exist_ok=True)
        save_json(record_path(), rec)
    elif record_path().exists():
        record_path().unlink()


def detected(agent: str) -> bool:
    spec = AGENTS[agent]
    return bool(shutil.which(spec["cli"])) or spec["config"]().is_dir()


def dest_name(agent: str, skill: str) -> str:
    return NAMESPACE + skill if AGENTS[agent]["namespaced"] else skill


def link_or_copy(src: Path, dest: Path) -> str:
    """Symlink the skill folder (copy on Windows, or when the OS refuses the link). Returns the method used."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    if osutil.os_name() != "win":
        try:
            os.symlink(src, dest, target_is_directory=True)
            return "symlink"
        except OSError:
            pass
    shutil.copytree(src, dest)
    return "copy"


def remove_ours(dest: Path, entry: dict[str, Any]) -> bool:
    """Delete what we created, and only that: a symlink we made, or a copy we made (never a folder that replaced it)."""
    if entry.get("method") == "symlink" and dest.is_symlink():
        dest.unlink()
        return True
    if entry.get("method") == "copy" and dest.is_dir() and not dest.is_symlink():
        shutil.rmtree(dest)
        return True
    return not os.path.lexists(dest)       # already gone counts as removed; anything else is not ours any more


def is_current(dest: Path, entry: dict[str, Any], src: Path) -> bool:
    if entry.get("method") == "symlink":
        return dest.is_symlink() and Path(os.readlink(dest)) == src and dest.exists()
    return dest.is_dir() and not dest.is_symlink() and digest(dest) == digest(src)


def install_agent(agent: str, dry: bool, src_root: Path | None = None) -> list[str]:
    src_root = src_root or SKILLS
    spec, rec = AGENTS[agent], load_record()
    folder: Path = spec["folder"]()
    mine = rec.setdefault(agent, {"folder": str(folder), "items": {}})["items"]
    lines = []
    for skill in skill_names(src_root):
        name, src, dest = dest_name(agent, skill), src_root / skill, folder / dest_name(agent, skill)
        entry = mine.get(name)
        if os.path.lexists(dest) and not entry:
            lines.append(f"  skipped {name}: {dest} already exists and the harness did not create it")
        elif entry and is_current(dest, entry, src):
            lines.append(f"  ok      {name}: already installed")
        elif dry:
            lines.append(f"  would {'update' if entry else 'install'} {name} -> {dest}")
        else:
            if entry and not remove_ours(dest, entry):
                lines.append(f"  skipped {name}: {dest} was replaced by something that is not ours")
                continue
            method = link_or_copy(src, dest)
            mine[name] = {"skill": skill, "source": str(src), "method": method}
            lines.append(f"  {'updated' if entry else 'installed'} {name} ({method}) -> {dest}")
    if not dry:
        save_record(rec)
    return lines


def remove_agent(agent: str, dry: bool) -> list[str]:
    rec = load_record()
    items = (rec.get(agent) or {}).get("items", {})
    folder = Path((rec.get(agent) or {}).get("folder", ""))
    lines = []
    for name, entry in list(items.items()):
        dest = folder / name
        if dry:
            lines.append(f"  would remove {name} ({dest})")
        elif remove_ours(dest, entry):
            del items[name]
            lines.append(f"  removed {name}")
        else:
            lines.append(f"  kept    {name}: {dest} was replaced by something that is not ours")
    if not dry:
        save_record(rec)
    return lines or ["  nothing installed by the harness"]


def agent_status(agent: str, src_root: Path | None = None) -> dict[str, Any]:
    src_root = src_root or SKILLS
    spec = AGENTS[agent]
    items = (load_record().get(agent) or {}).get("items", {})
    folder = Path((load_record().get(agent) or {}).get("folder") or spec["folder"]())
    stale = [n for n, e in items.items() if not is_current(folder / n, e, src_root / e["skill"])]
    wanted = {dest_name(agent, s) for s in skill_names(src_root)}
    return {"agent": agent, "label": spec["label"], "supported": True, "detected": detected(agent), "folder": str(spec["folder"]()),
            "installed": len(items), "wanted": len(wanted), "up_to_date": bool(items) and not stale and wanted <= set(items),
            "stale": sorted(stale)}


def status_line(s: dict[str, Any]) -> str:
    if not s["installed"]:
        state = "not installed" + ("" if s["detected"] else " (agent not found on this computer)")
    else:
        state = f"installed {s['installed']}/{s['wanted']}, " + ("up to date" if s["up_to_date"] else "OUT OF DATE: run `job skills install`")
    return f"{s['label']}: supported, {state}\n  folder: {s['folder']}"


def pick(app: str) -> list[str]:
    return list(AGENTS) if app == "all" else [app]


def run(action: str, app: str, dry: bool, as_json: bool, out: Callable[[str], None] = print) -> int:
    agents = pick(app)
    if action == "status":
        rows = [agent_status(a) for a in agents]
        if as_json:
            out(json.dumps({"agents": rows, "not_confirmed": [] if app != "all" else list(UNCONFIRMED)}, indent=2))
            return 0
        for r in rows:
            out(status_line(r))
        if app == "all":
            for msg in UNCONFIRMED.values():
                out(msg)
        return 0
    for a in agents:
        if action == "install" and not detected(a):
            out(f"{AGENTS[a]['label']}: not found on this computer, skipped")
            continue
        out(f"{AGENTS[a]['label']} ({AGENTS[a]['folder']()}):")
        for line in (install_agent(a, dry) if action == "install" else remove_agent(a, dry)):
            out(line)
    if app == "all" and action == "install":
        for msg in UNCONFIRMED.values():
            out(msg)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=["install", "status", "remove"])
    ap.add_argument("--app", default="all", choices=[*AGENTS, "all"])
    ap.add_argument("--dry", action="store_true", help="print what would change, write nothing")
    ap.add_argument("--json", action="store_true", help="status as JSON")
    a = ap.parse_args(argv)
    return run(a.action, a.app, a.dry, a.json)


if __name__ == "__main__":
    sys.exit(main())
