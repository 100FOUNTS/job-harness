"""What the hook stopped: one JSON line per block in <data dir>/logs/blocks.jsonl, for the person to see in the panel.

The hook (hooks/gate.py) writes; the panel reads the last days. A line holds the date, the tool, the rule's message and
a short excerpt of what was attempted (a command, a file path or a browser action: never a file's content). Writing it
can never stop or change the hook's answer.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from common import data_dir, now_iso

EXCERPT = 160


def log_file() -> Path:
    return data_dir() / "logs" / "blocks.jsonl"


def excerpt(tool: str, inp: dict[str, Any]) -> str:
    """The part of the attempt worth showing: the command, the path, or the browser action's words."""
    if tool == "Bash":
        text = str(inp.get("command", ""))
    elif tool in ("Read", "Grep", "Glob", "Write", "Edit", "MultiEdit", "NotebookEdit"):
        text = str(inp.get("file_path") or inp.get("notebook_path") or inp.get("path") or inp.get("pattern") or "")
    elif tool.startswith("mcp__claude-in-chrome__"):
        items = inp.get("actions") if tool.endswith("browser_batch") else [{"input": inp}]
        text = " | ".join(str((it.get("input") or {}).get("action_summary") or (it.get("input") or {}).get("text") or "")
                          for it in items or [] if isinstance(it, dict))
    else:
        text = ""
    text = re.sub(r"\s+", " ", text).strip()
    return text[:EXCERPT] + ("…" if len(text) > EXCERPT else "")


def record(tool: str, inp: dict[str, Any], reason: str) -> None:
    try:
        f = log_file()
        f.parent.mkdir(parents=True, exist_ok=True)
        with f.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"date": now_iso(), "tool": tool, "reason": reason, "what": excerpt(tool, inp)},
                                ensure_ascii=False) + "\n")
    except Exception:
        pass


def recent(days: int = 7, limit: int = 20) -> list[dict[str, Any]]:
    """The newest blocks of the last `days` days, newest first."""
    try:
        lines = log_file().read_text(encoding="utf-8").splitlines()[-500:]
    except OSError:
        return []
    since = (datetime.now() - timedelta(days=days)).isoformat()[:19]
    out = []
    for line in reversed(lines):
        try:
            b = json.loads(line)
        except ValueError:
            continue
        if str(b.get("date", ""))[:19] < since:
            break
        out.append({k: str(b.get(k, "")) for k in ("date", "tool", "reason", "what")})
        if len(out) >= limit:
            break
    return out
