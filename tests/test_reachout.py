"""Published recipients, truthful drafts and rolling quota, isolated from candidate data."""
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import jobdb
import lint
import reachout


class ReachoutTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        env = patch.dict(os.environ, JOB_DATA_DIR=tmp.name, JOB_CANDIDATES_DIR=tmp.name,
                         JOB_PACKAGE_DIR=str(self.root / "packages"))
        env.start()
        self.addCleanup(env.stop)
        self.person = self.root / "sam"
        self.person.mkdir()
        self.intake = self.person / "intake.json"
        self.intake.write_text(json.dumps({"name": "Sam Lee", "rules": {"never_mention": ["secret"]}}))
        self.cv = self.person / "docs" / "cv_main.json"
        self.cv.parent.mkdir()
        self.cv.write_text(json.dumps({"name": "Sam Lee"}))
        self.day = date(2026, 1, 1)
        self.ad("one", "Westco Pty Ltd", "Email jobs@westco.com.au or Jo@Westco.com.au.")
        self.ad("two", "WESTCO", "Contact Mike West on 0412 345 678.", teaser="Email hr@westco.com.au.")
        self.ad("three", "Other", "Email other@other.com.au.", verdict="dropped")

    def ad(self, key, company, description, title="Surveyor", teaser="", verdict="shortlisted"):
        with jobdb.connect("sam") as db:
            db.execute("INSERT INTO jobs(key,company,description,title,teaser,verdict,url) VALUES(?,?,?,?,?,?,?)",
                       (key, company, description, title, teaser, verdict, "https://test.invalid/" + key))

    def cli(self, cmd, *args):
        return subprocess.check_output([sys.executable, str(ROOT / "bin/job"), cmd, "sam", *args], text=True)

    def test_listing(self):
        groups = json.loads(self.cli("contacts", "--json"))
        self.assertEqual(len(groups), 1)
        items = groups[0]["contacts"]
        self.assertEqual({c["key"] for c in items}, {"one", "two"})
        self.assertEqual({c["kind"] for c in items}, {"phone", "name", "email"})
        item = next(c for c in items if c["value"] == "jobs@westco.com.au")
        self.assertTrue(item["generic"])
        self.assertIn(item["value"], item["quote"])
        self.assertEqual(item["url"], "https://test.invalid/one")
        output = self.cli("contacts", "--job", "one")
        self.assertIn("generic inbox", output)
        self.assertNotIn("Mike West", output)
        self.assertFalse((self.root / "packages").exists())

    def test_message_and_ledger(self):
        path = reachout.draft("sam", "one", today=self.day)
        text = path.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("To: Jo@Westco.com.au\nSubject: Enquiry about Surveyor\n"))
        self.assertIn("Sam Lee", text)
        self.assertLessEqual(len(text.split()), 150)
        self.assertNotRegex(text.lower(), "visa|work rights|sponsor|attach|experience")
        self.assertTrue(lint.lint("sam", path, "letter")["ok"])
        rows = json.loads((path.parent / "ledger.json").read_text(encoding="utf-8"))
        self.assertEqual(rows, [{"date": "2026-01-01", "employer": "WESTCO", "key": "one",
                                 "email": "Jo@Westco.com.au", "file": path.name}])

    def test_only_same_ad(self):
        self.ad("none", "North", "Email jo [at] north.com.au")
        for key, email in [("one", "hr@westco.com.au"), ("one", "jo.smith@westco.com.au"),
                           ("three", "other@other.com.au"), ("none", None)]:
            with self.assertRaises(ValueError):
                reachout.draft("sam", key, email)
        self.assertFalse((self.root / "packages").exists())
        self.cli("reachout", "--job", "one", "--contact", "jobs@westco.com.au")
        self.assertIn("To: jobs@westco.com.au", next(self.root.rglob("*.md")).read_text(encoding="utf-8"))

    def test_master_name_wins_with_warning(self):
        self.cv.write_text(json.dumps({"name": "Samuel Lee"}))
        with patch("sys.stderr", new_callable=io.StringIO) as stderr:
            text = reachout.draft("sam", "one").read_text(encoding="utf-8")
        self.assertIn("Warning", stderr.getvalue())
        self.assertTrue(text.endswith("Samuel Lee\n"))
        self.assertNotIn("Sam Lee", text)

    def test_missing_cv_name_blocks_draft(self):
        self.cv.write_text("{}")
        with self.assertRaisesRegex(ValueError, "master CV"):
            reachout.draft("sam", "one")

    def test_restricted_titles(self):
        for i, title in enumerate(["Visa", "Work-rights", "Working rights", "Right-to-work", "Sponsorship", "CV attached", "Secret",
                                   "Work entitlements", "Permission to work", "Right to work", "Visa status",
                                   "Residency", "Surveyor\nBcc: foo", "word " * 151]):
            self.ad(str(i), "North", "Email jobs@north.com.au", title)
            with self.assertRaises(ValueError):
                reachout.draft("sam", str(i))
        self.assertFalse((self.root / "packages").exists())

    def test_employer_window(self):
        path = reachout.draft("sam", "one", today=self.day)
        with self.assertRaisesRegex(ValueError, "30 days"):
            reachout.draft("sam", "two", today=self.day + timedelta(days=29))
        self.assertEqual(len(json.loads((path.parent / "ledger.json").read_text(encoding="utf-8"))), 1)
        self.assertTrue(reachout.draft("sam", "two", today=self.day + timedelta(days=30)).exists())

    def test_weekly_window(self):
        for i in range(6):
            self.ad(str(i), f"Firm {i}", f"Email jobs@firm{i}.com.au")
        for i in range(5):
            reachout.draft("sam", str(i), today=self.day)
        with self.assertRaisesRegex(ValueError, "7 days"):
            reachout.draft("sam", "5", today=self.day + timedelta(days=6))
        reachout.draft("sam", "5", today=self.day + timedelta(days=7))

    def test_panel_evidence(self):
        import panel
        import tracker
        tracker.add("sam", {"key": "one", "title": "Surveyor", "company": "Westco",
                            "url": "https://test.invalid/one", "platform": "seek"})
        for lang in ("en", "es"):
            items = panel.detail("sam", "one", lang)["contacts"]
            self.assertTrue(items[0]["generic"])
            self.assertIn("Jo@Westco.com.au", items[1]["quote"])

    def test_ledger_failure_does_not_publish(self):
        with patch.object(reachout, "_write", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                reachout.draft("sam", "one")
        self.assertFalse(list(self.root.rglob("*.md")))
        reachout.draft("sam", "one")

    def test_configured_limit(self):
        self.cli("state", "limits", "--reachout-per-week", "1")
        reachout.draft("sam", "one")
        self.ad("new", "New Firm", "Email jobs@newfirm.com.au")
        with self.assertRaisesRegex(ValueError, "7 days"):
            reachout.draft("sam", "new")
        self.cli("state", "limits", "--reachout-per-week", "20")
        reachout.draft("sam", "new")

    def test_invalid_limits_rejected_at_configuration_and_use(self):
        for value in (0, 21):
            with self.subTest(value=value):
                result = subprocess.run([sys.executable, ROOT / "bin/job", "state", "sam", "limits",
                                         "--reachout-per-week", str(value)], capture_output=True, text=True)
                self.assertEqual(result.returncode, 2)
                self.assertIn("between 1 and 20", result.stderr)
                with patch.object(reachout, "load_state", return_value={"limits": {"reachout_per_week": value}}):
                    with self.assertRaisesRegex(ValueError, "between 1 and 20"):
                        reachout.draft("sam", "one")
