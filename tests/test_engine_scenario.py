"""Exercise the engine-facing MCP contract and optionally check real CLI registration."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

if __package__:
    from .mcp_client import MCPClient, ROOT, SERVER
else:
    from mcp_client import MCPClient, ROOT, SERVER

sys.path.insert(0, str(ROOT / "scripts"))
from jobdb import connect
from tracker import add


class TestEngineScenario(unittest.TestCase):
    def test_candidate_workflow(self):
        with TemporaryDirectory() as folder:
            home = Path(folder)
            candidate = home / "candidates" / "ana"
            shutil.copytree(ROOT / "templates/candidate", candidate)
            env = dict(os.environ, JOB_CANDIDATES_DIR=str(candidate.parent),
                       JOB_DATA_DIR=str(home / "data"), JOB_PRIVATE_DIR=str(home / "private"),
                       JOB_CATALOGUE_FILE=str(ROOT / "tests/fixtures/catalogue.json"))
            with patch.dict(os.environ, env):
                with connect("ana") as database:
                    database.execute("INSERT INTO jobs (key, description) VALUES (?, ?)", ("one", "Use Python"))
                add("ana", {"key": "one", "title": "Engineer", "company": "Example"})

            with MCPClient(env) as client:
                self.assertEqual(client.initialize()["serverInfo"]["name"], "job-harness")
                tools = {tool["name"] for tool in client.tools()}

                def call(name, **args):
                    return client.call(name, slug="ana", **args)

                self.assertEqual(client.call("status")["candidates"], ["ana"])
                self.assertEqual(call("status")["pending_questions"], 0)
                self.assertEqual([job["key"] for job in call("list_jobs")], ["one"])
                job = call("get_job", key="one")
                self.assertEqual(job["ad"]["description"], "Use Python")
                self.assertEqual(job["tracker"]["title"], "Engineer")
                self.assertIsInstance(call("gaps")["gaps"], list)

                question = "What is your notice period?"
                call("ask_person", question=question, why="The employer asks for it")
                self.assertEqual([row["question"] for row in call("pending_questions")["questions"]], [question])
                call("save_answer", question=question, answer="Three weeks")
                answers = json.loads((candidate / "answers.json").read_text(encoding="utf-8"))["answers"]
                self.assertEqual([row["answer"] for row in answers if question.lower() in row["match"]],
                                 ["Three weeks"])
                self.assertEqual(call("pending_questions")["questions"], [])

                intake = candidate / "intake.json"
                before = intake.read_bytes()
                changes = {"docs_language": "es"}
                proposal = call("propose_intake", changes=changes, note="Review the document language")
                path = Path(proposal["path"])
                self.assertEqual(path.parent, candidate.resolve() / "proposals")
                self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["changes"], changes)
                self.assertEqual(intake.read_bytes(), before)

                request = call("request_approval", type="go-live", files=["intake.json"], description="Review")
                approvals = call("approvals")
                self.assertEqual([(a["id"], a["type"], a["status"]) for a in approvals],
                                 [(request["id"], "go-live", "pending")])

                # browser_submit is the one guarded sender (go-live, quota, one-time permit); nothing else may sign,
                # switch mode or send.
                others = [tool for tool in tools if tool != "browser_submit"]
                self.assertFalse({part for tool in others for part in tool.split("_")}
                                 & {"sign", "mode", "submit", "submitted", "apply", "approve"})
                if "browser_submit" in tools:
                    refused = call("browser_submit", key="one", id="x", expect_error=True)
                    self.assertRegex(refused, "(?i)go-live|mode|permit|session|open")
                for name in ("sign", "set_mode", "submit", "apply"):
                    with self.subTest(tool=name):
                        self.assertIn("Unknown tool", call(name, expect_error=True))
                self.assertIn("Only the harness", call("track_set", key="one", status="submitted", expect_error=True))
                self.assertEqual(call("get_job", key="one")["tracker"], job["tracker"])
                self.assertEqual(call("approvals"), approvals)


@unittest.skipUnless(os.environ.get("JOB_LIVE_ENGINE_TESTS") == "1", "set JOB_LIVE_ENGINE_TESTS=1")
class TestCLIRegistration(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        # Keep runtime paths and platform variables while excluding inherited app settings and API credentials.
        self.env = {key: os.environ[key] for key in ("PATH", "SystemRoot", "WINDIR", "COMSPEC", "PATHEXT")
                    if key in os.environ}
        self.env.update(HOME=str(self.home), USERPROFILE=str(self.home),
                        CODEX_HOME=str(self.home / "codex"), XDG_CONFIG_HOME=str(self.home / "config"),
                        CLAUDE_CONFIG_DIR=str(self.home), JOB_DATA_DIR=str(self.home / "data"),
                        JOB_PRIVATE_DIR=str(self.home / "private"), DISABLE_TELEMETRY="1",
                        CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1")

    def cli(self, *args):
        result = subprocess.run(args, cwd=self.home, env=self.env, timeout=30,
                                capture_output=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, f"{args!r}\n{result.stdout}\n{result.stderr}")
        return result.stdout

    @unittest.skipUnless(shutil.which("codex"), "codex CLI is unavailable")
    def test_codex_registration(self):
        self.cli(sys.executable, str(ROOT / "scripts/mcp_register.py"), "register", "--app", "codex")
        self.assertRegex(self.cli("codex", "mcp", "list"), r"(?m)^job\s+.*mcp_server\.py\b")

    @unittest.skipUnless(shutil.which("claude"), "claude CLI is unavailable")
    def test_claude_registration(self):
        self.cli("claude", "mcp", "add", "--scope", "user", "job", "--", sys.executable, str(SERVER))
        self.assertRegex(self.cli("claude", "mcp", "list"), r"(?m)^job: .*mcp_server\.py\b")
