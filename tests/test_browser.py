"""Exercise MCP browser policy and a real Playwright session against a local form."""
import os
import shutil
import subprocess
import time
import unittest
from unittest.mock import Mock, patch

from test_core import Base, ROOT
from test_submit_guards import go_live

import apply
from browser import Browser, Session, upload_path
from common import apply_tools_dir, node_env
from mcp_server import Server
import tracker


class BrowserBase(Base):
    def setUp(self):
        env = {k: v for k, v in os.environ.items()
               if k not in ("CLAUDECODE", "JOB_HUMAN_SIGN", "JOB_SUBMIT_PERMIT") and not k.startswith("CODEX_")}
        env_patch = patch.dict(os.environ, env, clear=True)
        env_patch.start()
        self.addCleanup(env_patch.stop)
        super().setUp()
        os.environ.update(JOB_DATA_DIR=str(self.tmp / "data"), JOB_PACKAGE_DIR=str(self.tmp / "packages"))
        self.folder = self.tmp / "packages/ana/2026-12-09/01_Example"
        self.folder.mkdir(parents=True)
        self.cv = self.folder / "cv.pdf"
        self.cv.write_bytes(b"test CV")
        self.key = "seek:1"
        tracker.add("ana", {"key": self.key, "platform": "seek", "cv": str(self.cv)})

    def tearDown(self):
        if hasattr(self, "browser"):
            self.browser.close_all()
        super().tearDown()


class TestPolicy(BrowserBase):
    def setUp(self):
        super().setUp()
        self.browser = Browser()
        self.session = Mock(timer=None, key=self.key, site=("https", "example.test", 443))
        self.browser.sessions["ana"] = self.session
        self.url = "https://example.test/apply"
        self.session.request.return_value = {"url": self.url}

    def test_open_requires_https(self):
        for url in ["file:///tmp/form.html", "http://example.test", "https://user@example.test",
                    "https://example.test\\@linkedin.com"]:
            with self.subTest(url=url), self.assertRaisesRegex(ValueError, "HTTPS"):
                self.browser.open("ana", url)

    def test_linkedin_mutations_are_tool_errors_even_after_redirect(self):
        self.session.request.return_value = {"url": "https://AU.linkedin.com./profile"}
        with patch("mcp_server.browser", self.browser):
            response = Server().call({"name": "browser_fill", "arguments": {"slug": "ana", "id": "x", "value": "a"}})
        self.assertTrue(response["isError"])
        self.assertIn("Paste proposed changes yourself", response["content"][0]["text"])
        self.session.request.assert_called_once_with("location")
        self.assertEqual(self.browser.action("ana", "snapshot"), self.session.request.return_value)

    def test_upload_paths_and_symlink_escape(self):
        outside = self.tmp / "outside.pdf"
        outside.touch()
        (self.d / "escape.pdf").symlink_to(outside)
        other_package = self.folder.parent.parent.parent / "someone-else.pdf"
        other_package.touch()
        for file in [outside, self.d / "escape.pdf", other_package, self.folder]:
            with self.subTest(file=file), self.assertRaisesRegex(ValueError, "inside the candidate"):
                self.browser.action("ana", "upload", id="1", path=str(file))
        self.assertEqual(upload_path("ana", str(self.cv)), self.cv.resolve())
        self.assertEqual(upload_path("ana", "intake.json"), (self.d / "intake.json").resolve())

    def test_send_requires_go_live_permit_and_platform_quota(self):
        with self.assertRaisesRegex(ValueError, "mode"):
            self.browser.action("ana", "submit", key=self.key, id="7")
        go_live(mode="full")
        with self.assertRaisesRegex(ValueError, "permit"):
            self.browser.action("ana", "submit", key=self.key, id="7")
        with patch.dict(os.environ, JOB_SUBMIT_PERMIT=apply.create_permit("ana")), patch(
            "browser.tracker.quota", return_value={"platform_left": 0, "day_left": 2, "week_left": 3}
        ):
            with self.assertRaisesRegex(ValueError, "limit"):
                self.browser.action("ana", "submit", key=self.key, id="7")
            self.assertTrue(apply.check_permit("ana", os.environ["JOB_SUBMIT_PERMIT"]))

    def test_confirmed_send_is_attributed_to_script_and_permit_is_spent(self):
        go_live(mode="full")
        token = apply.create_permit("ana")
        self.session.request.side_effect = [
            {"url": self.url}, {"ok": True}, {"url": self.url, "confirmed": True}, {"url": self.url},
        ]
        with patch.dict(os.environ, JOB_SUBMIT_PERMIT=token):
            self.assertEqual(self.browser.action("ana", "submit", key=self.key, id="7")["status"], "submitted")
            with self.assertRaisesRegex(ValueError, "unused send permit"):
                self.browser.action("ana", "submit", key=self.key, id="7")
        self.assertFalse(apply.check_permit("ana", token))
        row, = tracker.load("ana")
        self.assertEqual((row["status"], row["history"][-1]["by"]), ("submitted", "script"))

    def test_uncertain_send_consumes_permit_and_marks_manual_review(self):
        go_live(mode="full")
        token = apply.create_permit("ana")
        with patch.dict(os.environ, JOB_SUBMIT_PERMIT=token):
            with self.assertRaisesRegex(ValueError, "No new application confirmation"):
                self.browser.action("ana", "submit", key=self.key, id="7")
            with self.assertRaisesRegex(ValueError, "unused send permit"):
                self.browser.action("ana", "submit", key=self.key, id="7")
        row, = tracker.load("ana")
        self.assertEqual((row["status"], row["history"][-1]["by"]), ("manual-review", "script"))
        self.assertTrue(row["browser_submission_uncertain"])
        self.assertFalse(apply.check_permit("ana", token))

    def test_idle_session_releases_profile(self):
        self.browser.idle_seconds = 0.01
        self.browser.action("ana", "snapshot")
        deadline = time.monotonic() + 2
        while "ana" in self.browser.sessions and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertNotIn("ana", self.browser.sessions)
        self.session.stop.assert_called_once()


@unittest.skipUnless(shutil.which("node"), "Node is not installed")
class TestHelperProtocol(BrowserBase):
    def test_profile_lock_and_json_lines_without_chromium(self):
        session = Session("ana")
        try:
            with self.assertRaisesRegex(ValueError, "already own"):
                Session("ana")
            with self.assertRaisesRegex(ValueError, "Only HTTPS"):
                session.request("open", url="http://example.test", folder=None)
            with self.assertRaisesRegex(ValueError, "Open a page"):
                session.request("snapshot")
        finally:
            session.stop()
        replacement = Session("ana")
        replacement.stop()


@unittest.skipUnless(shutil.which("node"), "Node is not installed")
class TestPlaywrightForm(BrowserBase):
    def open_fixture(self):
        result = subprocess.run(
            ["node", "-e", "require('playwright')"], cwd=ROOT / "apply",
            env=node_env(apply_tools_dir()), capture_output=True, timeout=10,
        )
        if result.returncode:
            self.skipTest("Playwright is not installed")
        url = (ROOT / "tests/fixtures/forms/application.html").as_uri()
        self.browser = Browser(fixture_url=url)
        try:
            self.browser.open("ana", url, self.key)
        except ValueError as exc:
            if any(message in str(exc) for message in (
                "Executable doesn't exist", "Permission denied", "Operation not permitted",
                "bootstrap_check_in",

            )):
                self.skipTest(f"Chromium unavailable: {exc}")
            raise

    def do(self, command, label=None, **kwargs):
        if label:
            kwargs["id"] = self.fields()[label]["id"]
        return self.browser.action("ana", command, **kwargs)

    def fields(self):
        return {item["label"]: item for item in self.do("snapshot")["elements"]}

    def test_form_and_one_time_submission(self):
        self.open_fixture()
        with self.assertRaisesRegex(ValueError, "already own"):
            Session("ana")
        self.do("click", "Dismiss cookies")
        self.do("click", "Apply")
        initial = self.fields()
        self.assertEqual(initial["Name"]["id"], self.fields()["Name"]["id"])
        self.assertTrue(initial["Name"]["required"])
        self.assertEqual(initial["Name"]["form"], initial["Cover note"]["form"])
        self.do("fill", "Name", value="Ana Example")
        self.do("fill", "Cover note", value="I model catchments.")
        self.do("choose", "Track", option="Environment")
        self.do("choose", "Office", option="Remote")
        self.do("check", "Consent", on=True)
        self.do("upload", "CV", path=str(self.cv))
        self.assertEqual(self.do("typeahead", "Location", value="Per")["candidates"], ["Perth", "Perth Airport"])
        self.assertEqual(self.do("typeahead", "Location", value="Perth")["selected"], "Perth")
        values = {label: field["value"] for label, field in self.fields().items()}
        for label, value in {"Name": "Ana Example", "Cover note": "I model catchments.", "Track": "env",
                             "Remote": True, "Consent": True, "CV": ["cv.pdf"], "Location": "Perth"}.items():
            self.assertEqual(values[label], value)
        self.do("click", "Check answers")  # a plain button whose page code calls requestSubmit: blocked by the harness
        self.assertIn("Continue", self.fields())  # the form is still there, nothing was sent
        self.do("click", "Continue")  # requires native setter, input and change events
        fields = self.fields()
        self.assertTrue(fields["Continue"]["submit"])
        self.assertFalse(fields["Back"]["submit"])
        with self.assertRaisesRegex(ValueError, "require browser_submit"):
            self.do("click", "Submit application")
        go_live(mode="full")
        submit = fields["Submit application"]["id"]
        with self.assertRaisesRegex(ValueError, "permit"):
            self.do("submit", key=self.key, id=submit)
        token = apply.create_permit("ana")
        with patch.dict(os.environ, JOB_SUBMIT_PERMIT=token):
            self.assertEqual(self.do("submit", key=self.key, id=submit)["status"], "submitted")
            with self.assertRaisesRegex(ValueError, "unused send permit"):
                self.do("submit", key=self.key, id=submit)
        self.assertFalse(apply.check_permit("ana", token))
        row, = tracker.load("ana")
        self.assertEqual((row["status"], row["history"][-1]["by"]), ("submitted", "script"))
        self.assertTrue(list(self.folder.glob("browser_steps-*/*_submit.png")))
