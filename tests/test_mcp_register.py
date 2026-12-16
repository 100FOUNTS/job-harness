"""Registration is tested against disposable app configuration directories."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from test_core import ROOT


class TestMCPRegister(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.env = dict(os.environ, JOB_APPS_HOME=str(self.home), CODEX_HOME=str(self.home / "codex"),
                        XDG_CONFIG_HOME=str(self.home / "config"), JOB_PRIVATE_DIR=str(self.home / "private"),
                        JOB_DATA_DIR=str(self.home / "data"), PATH="")
        self.codex = self.home / "codex/config.toml"

    def run_job(self, *args, code=0, env=None):
        result = subprocess.run([sys.executable, str(ROOT / "bin/job"), "mcp", *args],
                                capture_output=True, encoding="utf-8", env=env or self.env, timeout=15)
        self.assertEqual(result.returncode, code, result.stderr)
        return result

    def write(self, path, content):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def test_codex_register_replaces_and_removes(self):
        old = 'model = "test"\n[mcp_servers.other]\ncommand = "other"\n'
        self.write(self.codex, old)
        self.run_job("register", "--app", "codex")
        registered = self.codex.read_text(encoding="utf-8")
        self.assertIn("[mcp_servers.job]", registered)
        self.assertIn("startup_timeout_sec", registered)
        try:
            import tomllib
        except ImportError:
            pass
        else:
            self.assertEqual(tomllib.loads(registered)["mcp_servers"]["other"]["command"], "other")
        self.codex.write_text(registered.replace("startup_timeout_sec = 15", "startup_timeout_sec = 20"), encoding="utf-8")
        self.run_job("register", "--app", "codex")
        self.assertEqual(self.codex.read_text(encoding="utf-8"), registered)
        self.assertIn(old, [path.read_text(encoding="utf-8") for path in self.codex.parent.glob("*.job-harness-backup-*")])
        self.assertIn("registered=yes, command exists=yes", self.run_job("status", "--app", "codex").stdout)
        self.run_job("unregister", "--app", "codex")
        self.assertEqual(self.codex.read_text(encoding="utf-8"), old)

    def test_foreign_codex_table(self):
        old = '[mcp_servers.job]\ncommand = "foreign"\n'
        self.write(self.codex, old)
        result = self.run_job("register", "--app", "codex", code=1)
        self.assertIn("foreign", result.stderr)
        self.assertEqual(self.codex.read_text(encoding="utf-8"), old)
        self.assertEqual(list(self.codex.parent.iterdir()), [self.codex])

    def test_json_apps_preserve_existing_content_and_owner_edits(self):
        for app, relative, group in (
            ("opencode", "config/opencode/opencode.json", "mcp"),
            ("gemini", ".gemini/settings.json", "mcpServers"),
            ("cursor", ".cursor/mcp.json", "mcpServers"),
        ):
            with self.subTest(app=app):
                old = {"other": True, group: {"other": {"command": "existing"}}}
                path = self.write(self.home / relative, json.dumps(old))
                self.run_job("register", "--app", app)
                data = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(data[group]["other"], old[group]["other"])
                self.assertIn("job", data[group])
                if app == "opencode":
                    self.assertEqual(data["permission"], {"bash": "deny", "edit": "deny"})
                    data["permission"]["edit"] = "ask"
                    old["permission"] = data["permission"]
                data["owner edit"] = old["owner edit"] = "preserve"
                path.write_text(json.dumps(data), encoding="utf-8")
                self.run_job("unregister", "--app", app)
                self.assertEqual(json.loads(path.read_text(encoding="utf-8")), old)
                self.assertTrue(list(path.parent.glob("*.job-harness-backup-*")))

    def test_modes_and_foreign_permissions(self):
        path = self.write(self.home / "config/opencode/opencode.json", '{"permission":{"bash":"ask"}}')
        result = self.run_job("register", "--app", "opencode")
        self.assertIn("existing permission", result.stdout)
        self.run_job("unregister", "--app", "opencode")
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), {"permission": {"bash": "ask"}})
        path.write_text("{}", encoding="utf-8")
        self.write(self.home / "data/settings.json", '{"agent_mode":"developer"}')
        self.run_job("register", "--app", "opencode")
        self.assertNotIn("permission", json.loads(path.read_text(encoding="utf-8")))

    def test_dry_run_and_uninstalled_apps(self):
        old = 'model = "test"\n'
        self.write(self.codex, old)
        result = self.run_job("register", "--dry")
        self.assertIn("+[mcp_servers.job]", result.stdout)
        self.assertIn("opencode: not installed, skipped", result.stdout)
        self.assertEqual(self.codex.read_text(encoding="utf-8"), old)
        self.assertEqual(list(self.codex.parent.iterdir()), [self.codex])
        self.assertFalse((self.home / "private").exists())

    @unittest.skipUnless(os.environ.get("JOB_LIVE_ENGINE_TESTS") == "1" and shutil.which("codex"),
                         "enable JOB_LIVE_ENGINE_TESTS=1 with Codex on PATH")
    def test_codex_cli_lists_job(self):
        self.codex.parent.mkdir()
        env = self.env | {"PATH": os.environ["PATH"]}
        self.run_job("register", "--app", "codex", env=env)
        result = subprocess.run([shutil.which("codex"), "mcp", "list"], capture_output=True,
                                encoding="utf-8", check=True, env=env, timeout=15)
        self.assertRegex(result.stdout, r"(?m)^job\s")
