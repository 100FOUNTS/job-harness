#!/usr/bin/env python3
"""agents_md — render CLAUDE.md and AGENTS.md from one source, templates/agent-rules.md.

Why: Claude Code reads CLAUDE.md, Codex/OpenCode/Gemini CLI/Cursor read AGENTS.md. Two hand-kept copies drift
apart, so the rules live once and each file is generated. The marker syntax is documented at the top of the source
(a comment that never reaches the outputs).

  job agents-md             write CLAUDE.md and AGENTS.md
  job agents-md --check     exit 1 and print a unified diff when a committed file differs from what would be written

Stdlib only; output is deterministic (skills sorted by folder name, no dates).
"""
from __future__ import annotations

import argparse
import difflib
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "templates" / "agent-rules.md"
SKILLS = ROOT / ".claude" / "skills"
TARGETS = {"claude": "CLAUDE.md", "agents": "AGENTS.md"}
HEADER = "<!-- generated from templates/agent-rules.md by `job agents-md`, do not edit by hand -->"

NOTES = re.compile(r"\A<!-- agent-rules source notes.*?end of source notes -->\n", re.S)
BLOCK = re.compile(r"^<!-- only:(\w+) -->\n(.*?)^<!-- /only -->\n", re.S | re.M)
INLINE = re.compile(r"<!-- only:(\w+) -->(.*?)<!-- /only -->")
MARKER = re.compile(r"<!--\s*/?only\b")
SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z\"`])")


def _keep(match: re.Match, target: str) -> str:
    """Return the marked text when it is for this target, nothing otherwise. Unknown targets are a typo: fail."""
    name = match.group(1)
    if name not in TARGETS:
        raise ValueError(f"unknown target in marker: only:{name} (use {', '.join(TARGETS)})")
    return match.group(2) if name == target else ""


def strip_blocks(text: str, target: str) -> str:
    """Apply the only: markers for one target (block form first, then inline) and check none is left over."""
    text = BLOCK.sub(lambda m: _keep(m, target), text)
    text = INLINE.sub(lambda m: _keep(m, target), text)
    if MARKER.search(text):
        raise ValueError("unbalanced or nested only: marker in templates/agent-rules.md")
    return text


def skill_description(path: Path) -> str:
    """The `description:` value from a SKILL.md frontmatter ('' when there is none)."""
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0].strip() != "---":
        return ""
    for line in lines[1:]:
        if line.strip() == "---":
            break
        if line.startswith("description:"):
            return line.split(":", 1)[1].strip().strip("\"'")
    return ""


def first_sentence(description: str) -> str:
    """One line per skill: the description up to its first sentence (the trigger phrases come after it)."""
    return SENTENCE_END.split(description.strip(), maxsplit=1)[0]


def skill_names(skills_dir: Path = SKILLS) -> list[str]:
    """Folder names under .claude/skills that hold a SKILL.md, sorted."""
    return sorted(p.parent.name for p in skills_dir.glob("*/SKILL.md"))


def skills_list(skills_dir: Path = SKILLS) -> str:
    """Markdown bullets, one per skill, built from the files (never hand-copied)."""
    rows = []
    for name in skill_names(skills_dir):
        desc = first_sentence(skill_description(skills_dir / name / "SKILL.md"))
        rows.append(f"- `{name}` (`.claude/skills/{name}/SKILL.md`): {desc}")
    return "\n".join(rows)


def render(target: str, source: str | None = None, skills_dir: Path = SKILLS) -> str:
    """The full text of CLAUDE.md (target 'claude') or AGENTS.md (target 'agents')."""
    if target not in TARGETS:
        raise ValueError(f"unknown target: {target}")
    text = SOURCE.read_text(encoding="utf-8") if source is None else source
    text = NOTES.sub("", text.replace("\r\n", "\n"), count=1)
    text = strip_blocks(text, target)
    if "{{skills}}" in text:
        if target != "agents":
            raise ValueError("{{skills}} may only be used inside an only:agents block")
        text = text.replace("{{skills}}", skills_list(skills_dir))
    return HEADER + "\n" + text


def outputs(root: Path = ROOT) -> dict[Path, str]:
    return {root / name: render(target) for target, name in TARGETS.items()}


def check(root: Path = ROOT) -> str:
    """A unified diff of every committed file that differs from the generated one ('' when all match)."""
    diffs = []
    for path, want in outputs(root).items():
        have = path.read_text(encoding="utf-8") if path.exists() else ""
        if have != want:
            diffs.extend(difflib.unified_diff(have.splitlines(True), want.splitlines(True),
                                              f"{path.name} (committed)", f"{path.name} (generated)"))
            diffs.append("\n")
    return "".join(diffs)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Generate CLAUDE.md and AGENTS.md from templates/agent-rules.md")
    ap.add_argument("--check", action="store_true", help="do not write; exit 1 with a diff when a file is out of date")
    args = ap.parse_args(argv)
    if args.check:
        diff = check()
        if diff:
            sys.stdout.write(diff)
            print("CLAUDE.md / AGENTS.md are out of date: run `job agents-md` and commit the result.", file=sys.stderr)
            return 1
        print("CLAUDE.md and AGENTS.md are up to date.")
        return 0
    for path, text in outputs().items():
        path.write_bytes(text.encode("utf-8"))      # LF on every OS (write_text has no newline= before Python 3.10)
        print(f"wrote {path.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
