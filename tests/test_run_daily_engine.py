"""The agent step of the daily run (roadmap #9): the configured engine, per agent mode. Nothing is launched: `step` is mocked,
the data folder is a temp dir, and the unset-mode Claude command must stay exactly what it was before."""
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import run_daily  # noqa: E402

TODAY_CLAUDE = ["/bin/claude", "-p", "/job-daily ana", "--chrome", "--model", "sonnet", "--permission-mode", "acceptEdits",
                "--allowedTools", run_daily.TOOLS, "--output-format", "text"]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.data = self.tmp / "data"
        self.data.mkdir()
        self.env = patch.dict(os.environ, {"JOB_DATA_DIR": str(self.data), "JOB_ENGINE": "", "JOB_MODEL": "", "JOB_NO_DELAY": "1"})
        self.env.start()
        self.which = patch("shutil.which", side_effect=lambda c: f"/bin/{c}" if c in ("claude", "codex", "caffeinate") else None)
        self.which.start()
        self.os = patch("osutil.os_name", return_value="linux")
        self.os.start()
        self.plugin = patch("run_daily.plugin_mode", return_value=False)
        self.plugin.start()

    def tearDown(self):
        for p in (self.plugin, self.os, self.which, self.env):
            p.stop()
        shutil.rmtree(self.tmp)

    def mode(self, value):
        (self.data / "settings.json").write_text(json.dumps({"agent_mode": value}), encoding="utf-8")


class TestClaude(Base):
    def test_unset_mode_keeps_todays_command_byte_for_byte(self):
        self.assertEqual(run_daily.agent_mode(), "developer")
        self.assertEqual(run_daily.claude_cmd("ana"), TODAY_CLAUDE)
        self.assertEqual(run_daily.agent_cmd("ana"), TODAY_CLAUDE)

    def test_developer_mode_is_the_same_as_unset(self):
        self.mode("developer")
        self.assertEqual(run_daily.agent_cmd("ana"), TODAY_CLAUDE)

    def test_guided_mode_allows_only_job_tools_and_reads(self):
        self.mode("guided")
        cmd = run_daily.agent_cmd("ana")
        tools = cmd[cmd.index("--allowedTools") + 1].split()
        self.assertEqual(tools, ["mcp__job__*", "mcp__plugin_job-harness_job__*", "Read", "Glob", "Grep"])
        self.assertNotIn("--chrome", cmd)
        self.assertNotIn("acceptEdits", cmd)
        self.assertEqual(cmd[cmd.index("--permission-mode") + 1], "dontAsk")
        self.assertEqual(set(cmd[cmd.index("--disallowedTools") + 1].split()), {"Bash", "Write", "Edit", "MultiEdit", "NotebookEdit"})
        self.assertEqual(cmd[2], "/job-daily ana")

    def test_plugin_install_keeps_the_namespaced_skill_and_job_shell_rule(self):
        with patch("run_daily.plugin_mode", return_value=True):
            cmd = run_daily.agent_cmd("ana")
            self.assertEqual(cmd[2], "/job-harness:job-daily ana")
            self.assertTrue(cmd[cmd.index("--allowedTools") + 1].endswith("Bash(job *)"))

    def test_mac_keeps_awake(self):
        with patch("osutil.os_name", return_value="mac"):
            self.assertEqual(run_daily.agent_cmd("ana")[:2], ["caffeinate", "-i"])


class TestCodex(Base):
    def setUp(self):
        super().setUp()
        os.environ["JOB_ENGINE"] = "codex"

    def test_developer_mode_is_workspace_write_in_the_data_folder(self):
        cmd = run_daily.agent_cmd("ana")
        self.assertEqual(cmd[:2], ["/bin/codex", "exec"])
        self.assertEqual(cmd[cmd.index("--sandbox") + 1], "workspace-write")
        self.assertIn("--skip-git-repo-check", cmd)
        self.assertEqual(Path(cmd[cmd.index("-C") + 1]), self.data)

    def test_guided_mode_is_read_only(self):
        self.mode("guided")
        cmd = run_daily.agent_cmd("ana")
        self.assertEqual(cmd[cmd.index("--sandbox") + 1], "read-only")

    def test_never_a_bypass_or_yolo_flag(self):
        for mode in ("", "developer", "guided"):
            if mode:
                self.mode(mode)
            cmd = run_daily.agent_cmd("ana")
            flags = [c for c in cmd[:-1]]
            for bad in ("dangerously", "danger-full-access", "yolo", "--full-auto", "bypass"):
                self.assertFalse(any(bad in c for c in flags), (mode, bad))

    def test_prompt_points_at_the_skill_and_the_mcp_tools(self):
        prompt = run_daily.agent_cmd("ana")[-1]
        self.assertIn("ana", prompt)
        self.assertIn(str(ROOT / ".claude/skills/job-daily/SKILL.md"), prompt)
        self.assertIn("`job` MCP tools", prompt)
        self.assertIn("Never sign an approval", prompt)


class TestAgentStep(Base):
    def run_step(self, **env):
        seen, out = [], io.StringIO()
        with patch("run_daily.step", side_effect=lambda o, label, cmd, **k: seen.append((label, cmd, k)) or True), patch.dict(os.environ, env):
            run_daily.agent_run("ana", out)
        return seen, out.getvalue()

    def test_step_is_called_agent_run_in_the_data_folder(self):
        seen, _ = self.run_step()
        (label, cmd, kw), = seen
        self.assertEqual((label, cmd[0], Path(kw["cwd"])), ("agent run", "/bin/claude", self.data))

    def test_daily_order_keeps_the_other_steps(self):
        labels = []
        with patch("run_daily.step", side_effect=lambda o, label, cmd, **k: labels.append(label) or True), \
                patch("run_daily.guarded", side_effect=lambda slug, name, body: body(slug, io.StringIO())), \
                patch.object(sys, "argv", ["run_daily", "ana"]):
            run_daily.main()
        self.assertEqual(labels, ["backup", "discover", "triage", "agent run", "followup drafts", "report"])

    def test_missing_codex_fails_cleanly_and_the_run_goes_on(self):
        with patch("shutil.which", side_effect=lambda c: "/bin/claude" if c == "claude" else None):
            seen, text = self.run_step(JOB_ENGINE="codex")
        self.assertEqual(seen, [])
        self.assertIn("agent run failed", text)
        self.assertIn("`codex` is not installed", text)

    def test_unknown_engine_fails_cleanly(self):
        seen, text = self.run_step(JOB_ENGINE="gemini")
        self.assertEqual(seen, [])
        self.assertIn("unknown JOB_ENGINE", text)


if __name__ == "__main__":
    unittest.main()
