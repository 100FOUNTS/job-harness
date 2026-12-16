"""Exercise the stdio protocol through the same entry point as an MCP client."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from test_core import ROOT
from jobdb import connect
from tracker import add, set_status


class TestMCPServer(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.candidate = self.home / "candidates" / "ana"
        shutil.copytree(ROOT / "templates/candidate", self.candidate)
        self.env = dict(os.environ, JOB_DATA_DIR=str(self.home),
                        JOB_CANDIDATES_DIR=str(self.candidate.parent), JOB_PRIVATE_DIR=str(self.home / "private"),
                        JOB_PACKAGE_DIR=str(self.home / "packages"))
        with patch.dict(os.environ, self.env):
            with connect("ana") as database:
                database.execute("INSERT INTO jobs (key, description) VALUES (?, ?)", ("one", "Use Python"))
            add("ana", {"key": "one", "title": "Engineer", "company": "Example"})
            packaged_cv = self.home / "packages" / "ana" / "cv.txt"
            packaged_cv.parent.mkdir(parents=True)
            packaged_cv.write_text("Python", encoding="utf-8")
            set_status("ana", "one", "prepared", cv=str(packaged_cv))
        self.server = subprocess.Popen([sys.executable, str(ROOT / "bin/job"), "mcp"],
                                       stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                       encoding="utf-8", env=self.env)
        self.addCleanup(self.close_server)
        self.ident = 0

    def close_server(self):
        self.server.stdin.close()
        try:
            self.server.wait(timeout=5)
        finally:
            if self.server.poll() is None:
                self.server.kill()
                self.server.wait()
            self.server.stdout.close()
            self.server.stderr.close()
        self.assertEqual(self.server.returncode, 0)

    def rpc(self, method, params=None, notification=False):
        self.ident += 1
        message = {"jsonrpc": "2.0", "method": method, "params": params or {}}
        if not notification:
            message["id"] = self.ident
        self.server.stdin.write(json.dumps(message) + "\n")
        self.server.stdin.flush()
        if not notification:
            response = json.loads(self.server.stdout.readline())
            self.assertEqual(response["id"], self.ident)
            return response

    def call(self, name, expect_error=False, **args):
        result = self.rpc("tools/call", {"name": name, "arguments": {"slug": "ana", **args}})["result"]
        self.assertEqual(bool(result.get("isError")), expect_error, result)
        content = result["content"][0]["text"]
        return content if expect_error else json.loads(content)

    def load(self, file):
        return json.loads((self.candidate / file).read_text(encoding="utf-8"))

    def test_connector_import(self):
        row = {"id": "123", "title": "Analyst", "url": "https://au.jora.com/job/123"}
        result = self.call("import_jobs", platform="jora", jobs=[row])
        self.assertEqual(result["imported"], 1)
        self.assertEqual(self.load(f"data/{result['date']}/jobs.json")["new_jobs"][0]["key"], "jora:123")
        self.call("import_jobs", platform="seek", jobs=[row], expect_error=True)
        self.call("import_jobs", platform="jora", jobs=[{}], expect_error=True)

    def test_workable_account_reviews_are_read_only_and_size_limited(self):
        names = {"workable_profile_review", "workable_applications_review"}
        tools = self.rpc("tools/list")["result"]["tools"]
        self.assertEqual({tool["name"] for tool in tools if tool["name"] in names and tool["annotations"]["readOnlyHint"]}, names)
        tracker_file = self.candidate / "tracker.json"
        before = tracker_file.read_bytes()
        result = self.call("workable_profile_review", payload='{"profile":{"headline":"Engineer"}}')
        self.assertEqual(result["source"], "Workable connector")
        result = self.call("workable_applications_review", payload={"applications": [
            {"company": "Example", "jobTitle": "Engineer", "stage": "Interview"},
            {"company": "Other", "jobTitle": "Analyst", "status": "Applied"},
        ]})
        self.assertEqual(result["proposals"][0]["key"], "one")
        self.assertFalse(result["validation"][0]["ok"])
        self.assertEqual(result["additions"][0]["title"], "Analyst")
        for name in names:
            self.assertIn("200000 bytes", self.call(name, payload={"ignored": "é" * 100_000}, expect_error=True))
        self.assertEqual(tracker_file.read_bytes(), before)

    def test_protocol(self):
        for version in ("2024-11-05", "2025-03-26", "2025-06-18", "future"):
            result = self.rpc("initialize", {"protocolVersion": version, "clientInfo": {"name": "Test"}})["result"]
            self.assertEqual(result["protocolVersion"], "2025-06-18" if version == "future" else version)
            self.assertEqual(result["serverInfo"]["name"], "job-harness")
            self.assertIn("Call status first", result["instructions"])
        self.rpc("notifications/initialized", notification=True)
        self.assertEqual(self.rpc("ping")["result"], {})
        self.assertEqual(self.rpc("resources/list")["result"], {"resources": []})
        self.assertEqual(self.rpc("prompts/list")["result"], {"prompts": []})
        self.assertEqual(self.rpc("unknown")["error"]["code"], -32601)
        tools = self.rpc("tools/list")["result"]["tools"]
        names = {item["name"] for item in tools}
        browser_tools = {name for name in names if name.startswith("browser_")}
        self.assertEqual(browser_tools, {f"browser_{action}" for action in (
            "open", "snapshot", "fill", "choose", "check", "upload", "typeahead", "click", "submit", "close", "prepare_indeed",
        )})
        self.assertIn("import_alert_email", names)
        self.assertEqual(len(names - browser_tools), 22)
        for tool in tools:
            self.assertEqual(tool["inputSchema"]["type"], "object")
            self.assertFalse(tool["annotations"]["destructiveHint"])
            self.assertNotIn("sign", tool["name"])
        self.call("sign", expect_error=True)

    def test_status_defaults_to_guided_and_honours_developer_opt_in(self):
        self.assertEqual(self.call("status")["agent_mode"], "guided")
        settings = self.home / "settings.json"
        for mode, effective in (("", "guided"), ("DEVELOPER", "developer")):
            with self.subTest(mode=mode):
                settings.write_text(json.dumps({"agent_mode": mode}), encoding="utf-8")
                self.assertEqual(self.call("status")["agent_mode"], effective)

    def test_reads(self):
        bare = self.rpc("tools/call", {"name": "status"})["result"]["content"][0]["text"]
        self.assertEqual(json.loads(bare)["candidates"], ["ana"])
        self.assertEqual(self.call("status")["pending_questions"], 0)
        self.assertEqual(self.call("list_jobs", limit=1)[0]["key"], "one")
        self.assertEqual(self.call("list_jobs", status="closed"), [])
        job = self.call("get_job", key="one")
        self.assertEqual(job["ad"]["description"], "Use Python")
        self.assertEqual(Path(job["package_paths"]["cv"]).name, "cv.txt")
        self.assertEqual(self.call("db_query", sql="SELECT key FROM jobs")["rows"], [["one"]])
        self.assertIn("text", self.call("read_file", path="intake.json"))
        self.assertIsInstance(self.call("gaps"), dict)
        self.assertIsInstance(self.call("coverage", key="one"), dict)
        self.assertEqual(self.call("pending_questions"), {"questions": []})
        self.assertEqual(self.call("approvals"), [])
        self.assertEqual(self.call("read_comments"), [])
        (self.candidate / "comments.json").write_text('[{"target":"cv","text":"One"},{"target":"ad","text":"Two"}]', encoding="utf-8")
        self.assertEqual(self.call("read_comments", target="cv")[0]["text"], "One")

    def test_read_boundaries(self):
        outside = self.candidate.parent / "outside.txt"
        outside.write_text("private", encoding="utf-8")
        (self.candidate / "outside.txt").symlink_to(outside)
        (self.candidate / "binary.txt").write_bytes(b"binary\0")
        (self.candidate / "large.txt").write_text("x" * 200_001, encoding="utf-8")
        for path in ("../outside.txt", str(outside), "outside.txt", "binary.txt", "large.txt"):
            with self.subTest(path=path):
                self.call("read_file", path=path, expect_error=True)
        self.call("status", slug="../ana", expect_error=True)
        for sql in ("INSERT INTO jobs (key) VALUES ('other')", "UPDATE jobs SET description='other'",
                    "ATTACH DATABASE 'other' AS other", "PRAGMA writable_schema=ON",
                    "SELECT * FROM jobs; SELECT * FROM jobs",
                    "WITH x AS (SELECT 1) DELETE FROM jobs",
                    "SELECT load_extension('other')"):
            with self.subTest(sql=sql):
                self.call("db_query", sql=sql, expect_error=True)
        result = self.call("db_query", sql="WITH RECURSIVE x(n) AS (VALUES(1) UNION ALL "
                                          "SELECT n+1 FROM x WHERE n<1000) SELECT n FROM x")
        self.assertEqual(len(result["rows"]), 200)
        self.assertTrue(result["truncated"])
        self.call("db_query", expect_error=True, sql="WITH RECURSIVE x(n) AS "
                  "(VALUES(1) UNION ALL SELECT n+1 FROM x) SELECT max(n) FROM x")

    def test_questions_and_answers(self):
        self.rpc("initialize", {"clientInfo": {"name": "Test App"}})
        self.call("ask_person", question="Notice period", why="Required", options=["Two weeks"])
        self.call("ask_person", question="Preferred city", why="Required")
        self.assertEqual(self.load("pending_questions.json")["questions"][0]["source"], "agent")
        self.call("save_answer", question="Notice period", answer="Two weeks", covers=["start date"])
        self.call("save_answer", question="Notice period", answer="Three weeks")
        entries = [row for row in self.load("answers.json")["answers"] if "notice period" in row["match"]]
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["answer"], "Three weeks")
        self.assertEqual(entries[0]["source"], "person via Test App")
        self.assertIn("date", entries[0])
        self.assertEqual([q["question"] for q in self.load("pending_questions.json")["questions"]], ["Preferred city"])

    def test_documents_and_proposals(self):
        source = self.home / "resume.txt"
        source.write_text("My resume", encoding="utf-8")
        first = self.call("add_document", source_path=str(source), kind="cv")
        second = self.call("add_document", source_path=str(source), kind="cv")
        self.assertEqual(Path(first["path"]).read_text(encoding="utf-8"), "My resume")
        self.assertEqual(Path(second["path"]).name, "resume-2.txt")
        for name in ("intake", "targets"):
            before = (self.candidate / f"{name}.json").read_bytes()
            result = self.call(f"propose_{name}", changes={"nested": {"added": "value"}}, note="Please review")
            payload = json.loads(Path(result["path"]).read_text(encoding="utf-8"))
            self.assertIn('+"nested"', payload["diff"].replace(" ", ""))
            self.assertEqual((self.candidate / f"{name}.json").read_bytes(), before)
        cv = {"name": "Test", "title": "Engineer", "contact": "QLD", "summary": "Improved output by 47%.",
              "skills": [["Software", "Python"]], "experience": [], "education": [], "languages": "English"}
        result = self.call("propose_cv", kind="master", cv_json=cv)
        self.assertFalse(result["ok"])
        self.assertIn("Figure missing from facts: 47%", result["problems"])
        result = self.call("propose_cv", kind="tailored", key="one", cv_json=cv | {"summary": "Engineer."})
        self.assertTrue(result["ok"])
        self.assertTrue(Path(result["path"]).is_file())

    def test_approval_and_tracking(self):
        self.call("request_approval", type="targets", files=["../outside"], description="Review", expect_error=True)
        result = self.call("request_approval", type="targets", files=["targets.json"], description="Review")
        self.assertIn("person signs", result["message"])
        approval = self.call("approvals")[0]
        self.assertEqual((approval["id"], approval["status"], approval["seal_ok"]), (result["id"], "pending", True))
        self.call("track_set", key="one", status="submitted", expect_error=True)
        result = self.call("track_set", key="one", status="manual-review", note="Needs person")
        self.assertEqual(result["history"][-1]["by"], "agent")
