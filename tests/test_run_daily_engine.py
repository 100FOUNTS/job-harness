"""The agent step of the daily run (roadmap #9): the configured engine, per agent mode. Nothing is launched: `step` is mocked,
and the data folder is a temp dir."""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import run_daily  # noqa: E402
from common import agent_mode  # noqa: E402

DEVELOPER_CLAUDE = ["/bin/claude", "-p", "/job-daily ana", "--chrome", "--model", "sonnet", "--permission-mode", "acceptEdits",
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


class TestAgentMode(Base):
    def test_only_explicit_developer_values_enable_developer_mode(self):
        self.assertEqual(agent_mode(), "guided")
        settings = self.data / "settings.json"
        for document in ("{}", "[]", "{"):
            with self.subTest(document=document):
                settings.write_text(document, encoding="utf-8")
                self.assertEqual(agent_mode(), "guided")
        for value in ("", None, "guided", "unknown", " developer ", False):
            with self.subTest(value=value):
                self.mode(value)
                self.assertEqual(agent_mode(), "guided")
        for value in ("developer", "DeVeLoPeR"):
            with self.subTest(value=value):
                self.mode(value)
                self.assertEqual(agent_mode(), "developer")

    def test_settings_command_preserves_other_keys(self):
        settings = self.data / "settings.json"
        settings.write_text('{"ai_app": "codex-cli"}', encoding="utf-8")
        command = [sys.executable, str(ROOT / "bin/job"), "settings", "set", "agent_mode"]
        subprocess.run([*command, "developer"], check=True, capture_output=True)
        self.assertEqual(json.loads(settings.read_text(encoding="utf-8")), {"ai_app": "codex-cli", "agent_mode": "developer"})
        invalid = subprocess.run([*command, "invalid"], capture_output=True)
        self.assertNotEqual(invalid.returncode, 0)
        self.assertEqual(agent_mode(), "developer")


class TestClaude(Base):
    def test_unset_mode_uses_guided_command(self):
        self.assertEqual(run_daily.agent_cmd("ana"), run_daily.claude_cmd("ana", mode="guided"))

    def test_developer_mode_keeps_existing_command(self):
        self.mode("developer")
        self.assertEqual(run_daily.agent_cmd("ana"), DEVELOPER_CLAUDE)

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
        self.mode("developer")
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
        self.mode("developer")
        cmd = run_daily.agent_cmd("ana")
        self.assertEqual(cmd[:2], ["/bin/codex", "exec"])
        self.assertEqual(cmd[cmd.index("--sandbox") + 1], "workspace-write")
        self.assertIn("--skip-git-repo-check", cmd)
        self.assertEqual(Path(cmd[cmd.index("-C") + 1]), self.data)

    def test_unset_mode_is_read_only(self):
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

    def test_missing_mode_warns_once_and_saves_guided(self):
        settings = self.data / "settings.json"
        settings.write_text('{"ai_app": "claude-code"}', encoding="utf-8")
        first, second = io.StringIO(), io.StringIO()
        with patch("run_daily.step") as step:
            run_daily.daily("ana", first)
            run_daily.daily("ana", second)
        warning, = first.getvalue().splitlines()
        self.assertIn("agent_mode is unset. Using guided mode", warning)
        self.assertIn("job settings set agent_mode developer", warning)
        self.assertEqual(second.getvalue(), "")
        self.assertEqual(json.loads(settings.read_text(encoding="utf-8")), {"ai_app": "claude-code", "agent_mode": "guided"})
        for call in step.call_args_list:
            if call.args[1] == "agent run":
                self.assertIn("dontAsk", call.args[2])

    def test_present_modes_do_not_trigger_migration(self):
        for value in ("developer", "guided", "", None):
            with self.subTest(value=value), patch("run_daily.step"):
                self.mode(value)
                out = io.StringIO()
                run_daily.daily("ana", out)
                self.assertEqual(out.getvalue(), "")
                settings = self.data / "settings.json"
                self.assertEqual(json.loads(settings.read_text(encoding="utf-8")), {"agent_mode": value})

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
