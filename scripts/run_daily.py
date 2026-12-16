"""Daily runner with an AI agent (Claude or Codex). Works on macOS, Windows and Linux.

  python scripts/run_daily.py <slug> [--env JOB_X=value ...]
- random start delay (0–20 min) unless JOB_NO_DELAY=1, so it never runs at the exact same minute
- lock: never two runs at once; STOP file: kill switch; logs per day
- discovery and triage are scripts (no LLM); the agent only judges, writes and applies
- the engine is JOB_ENGINE: `claude` (default) or `codex`; the agent mode is `agent_mode` in <data dir>/settings.json:
    developer (explicit opt-in) (Claude: Bash scripts, edits, Claude in Chrome; Codex: workspace-write sandbox)
    guided (default): the agent reaches the harness only through the `job mcp` tools (Claude: mcp__job__* plus Read/Glob/Grep, no
            Bash, no edits, no Chrome; Codex: read-only sandbox). Register the tools first: `job mcp register`.
  Set developer mode with `job settings set agent_mode developer`.
  Never a bypass or yolo flag, for either engine. A missing engine fails that one step; the run goes on.
"""
from __future__ import annotations

import argparse
import json
from contextlib import contextmanager
import os
import random
import shutil
import time
from typing import TextIO

import apply
import osutil
from common import ROOT, agent_mode, data_dir, plugin_mode, setting
from panel_review import read_settings, write_setting
from run_prepare import guarded, py, say, setup_env, step

TOOLS = ("Agent Bash(python3 scripts/*) Bash(python scripts/*) Bash(py -3 scripts/*) Bash(bin/job *) Bash(./bin/job *) "
         "Bash(pdftoppm *) Read Write Edit Glob Grep mcp__claude-in-chrome__*")
GUIDED_TOOLS = "mcp__job__* mcp__plugin_job-harness_job__* Read Glob Grep"     # the plugin's server carries the plugin's prefix
GUIDED_DENY = "Bash Write Edit MultiEdit NotebookEdit"


def engine() -> str:
    return (setting("JOB_ENGINE", "") or "claude").strip().lower()


def keep_awake() -> list[str]:
    return ["caffeinate", "-i"] if osutil.os_name() == "mac" and shutil.which("caffeinate") else []


def claude_cmd(slug: str, mode: str = "") -> list[str]:
    skill = "/job-harness:job-daily" if plugin_mode() else "/job-daily"
    if (mode or agent_mode()) == "guided":     # only the job mcp tools and read tools; dontAsk refuses the rest instead of asking
        return [*keep_awake(), shutil.which("claude") or "claude", "-p", f"{skill} {slug}",
                "--model", os.environ.get("JOB_MODEL") or "sonnet", "--permission-mode", "dontAsk",
                "--allowedTools", GUIDED_TOOLS, "--disallowedTools", GUIDED_DENY, "--output-format", "text"]
    tools = TOOLS + " Bash(job *)" if plugin_mode() else TOOLS
    return [*keep_awake(), shutil.which("claude") or "claude", "-p", f"{skill} {slug}", "--chrome",
            "--model", os.environ.get("JOB_MODEL") or "sonnet",     # a cheaper model is enough here
            "--permission-mode", "acceptEdits", "--allowedTools", tools, "--output-format", "text"]


def codex_prompt(slug: str) -> str:
    """The daily prompt for Codex: it has no slash commands, so it is pointed at the skill file."""
    skill = ROOT / ".claude" / "skills" / "job-daily" / "SKILL.md"
    return (f"Run the daily job-application cycle for candidate {slug}. Open {skill} and follow it from top to bottom: it is the "
            "procedure, and AGENTS.md wins over it. Reach the harness with the `job` MCP tools (registered by `job mcp register`) "
            "and call `status` first. Use only the job browser tools for forms. You have no sub-agents: judge and write yourself, and list every step you "
            "cannot do as manual-review in your answer. Never sign an approval. Only browser_submit may send with a scheduled job permit.")


def codex_cmd(slug: str, mode: str = "") -> list[str]:
    """codex exec in the data folder. Developer mode: workspace-write (writes only there). Guided: read-only, the MCP tools do
    the writing. No bypass flag, ever."""
    sandbox = "read-only" if (mode or agent_mode()) == "guided" else "workspace-write"
    return [*keep_awake(), shutil.which("codex") or "codex", "exec", "--sandbox", sandbox, "--skip-git-repo-check",
            "-C", str(data_dir()), codex_prompt(slug)]


def agent_cmd(slug: str) -> list[str] | None:
    """The command of the configured engine, or None for an engine this runner does not know."""
    builders = {"claude": claude_cmd, "codex": codex_cmd}
    return builders[engine()](slug) if engine() in builders else None


def agent_run(slug: str, out: TextIO) -> None:
    """The agent step. A missing or unknown engine is logged and the run goes on, as any failed step does."""
    cmd = agent_cmd(slug)
    if cmd is None:
        return say(out, f"agent run failed: unknown JOB_ENGINE {engine()!r} (use claude or codex)")
    exe = cmd[2] if cmd[0] == "caffeinate" else cmd[0]
    if not os.path.isabs(exe):                         # the builders put the full path when which() found the engine
        return say(out, f"agent run failed: `{engine()}` is not installed or not on the PATH (install it and sign in with its own login). The run goes on.")
    step(out, "agent run", cmd, cwd=data_dir())       # plugin: the data folder is the workspace the hooks guard


@contextmanager
def linkedin_permits(slug, scheduler_token=""):
    """Marks the agent's environment with the active person and, only inside a run the OS scheduler started (its token
    is checked against the private one), a one-run proof and one send permit per job already prepared when the
    agent starts. Anything else leaves the agent without a LinkedIn send path."""
    permits, started = {}, ""
    names = ("HARNESS_LINKEDIN_RUN", "HARNESS_LINKEDIN_PERMITS")
    for name in names:
        os.environ.pop(name, None)
    os.environ["JOB_ACTIVE_CANDIDATE"] = slug
    try:
        if scheduler_token and apply.origin() == "terminal":
            started = apply.start_run(slug, scheduler_token)
        if started:
            os.environ["HARNESS_LINKEDIN_RUN"] = started
            if apply.can_submit(slug, "linkedin")[0]:
                for row in apply.load(slug):
                    if (row.get("platform") == "linkedin" and row["status"] == "prepared"
                            and not row.get("submitted") and not row.get("browser_submission_uncertain")):
                        key = row["key"]
                        permits[key] = apply.create_permit(slug, key=key)
                os.environ["HARNESS_LINKEDIN_PERMITS"] = json.dumps(permits)
        yield
    finally:
        for name in names + ("JOB_ACTIVE_CANDIDATE",):
            os.environ.pop(name, None)
        if started:
            apply.end_run(slug)
        for token in permits.values():
            apply.permit_path(slug, token).unlink(missing_ok=True)


def daily(slug: str, out: TextIO, *, scheduled: str = "") -> None:
    step(out, "backup", py("backup", "run"))       # before anything writes: a snapshot to go back to (job backup)
    if "agent_mode" not in read_settings():
        say(out, "WARNING: agent_mode is unset. Using guided mode. To enable developer mode, run: job settings set agent_mode developer")
        write_setting("agent_mode", "guided", only_if_missing=True)
    if os.environ.get("JOB_NO_DELAY") != "1":
        time.sleep(random.randrange(1200))
    step(out, "discover", py("discover", slug))
    step(out, "triage", py("triage", slug))
    with linkedin_permits(slug, scheduled):
        agent_run(slug, out)
    step(out, "followup drafts", py("followup", slug, "draft-all"), quiet=True)   # drafts only, nothing is sent
    step(out, "report", py("report", slug, "--notify"), quiet=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("slug"); ap.add_argument("--env", action="append", default=[], metavar="JOB_X=value")
    ap.add_argument("--scheduled", nargs="?", const="", default="", metavar="TOKEN",
                    help="the scheduler token the OS scheduler passes (job schedule install); anything else is a manual run")
    a = ap.parse_args()
    setup_env(a.env)
    guarded(a.slug, "daily", lambda slug, out: daily(slug, out, scheduled=a.scheduled))


if __name__ == "__main__":
    main()
