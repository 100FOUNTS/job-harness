"""Read-only sponsorship summaries for fictional ads seen by one candidate."""
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from jobdb import SCHEMA
from sponsor_history import history

YES = "Visa sponsorship available."
NO = "No sponsorship."
MAYBE = "Sponsorship may be considered."
SILENT = "Join our team."


class TestSponsorHistory(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "demo" / "jobs.db"
        self.path.parent.mkdir()
        self.db = sqlite3.connect(self.path)
        self.addCleanup(self.db.close)
        self.db.executescript(SCHEMA)

    def add(self, company, *texts):
        for text in texts:
            n = self.db.total_changes + 1
            self.db.execute("""INSERT INTO jobs
                (key, company, description, url, first_seen, last_seen, times_seen)
                VALUES (?, ?, ?, ?, ?, ?, 4)""",
                (f"seek:{n}", company, text, f"https://example.org/{n}",
                 f"2026-01-{n:02}", f"2026-02-{n:02}"))

    def test_variants_dates_counts_and_examples(self):
        self.add("Café Pty. Limited", YES, MAYBE)
        self.add("CAFE PTY LTD", YES, NO, NO, SILENT, None, "  ")
        self.add("", YES, YES, YES)
        row, = history(self.db)
        self.assertEqual(row["ads_seen"], 6)
        self.assertEqual(row["counts"], dict(yes=2, no=2, ambiguous=1, not_stated=1))
        self.assertEqual(row["label"], "mixed")
        self.assertEqual((row["first_seen"], row["last_seen"]), ("2026-01-01", "2026-02-06"))
        self.assertEqual(row["examples"], [
            {"key": f"seek:{n}", "url": f"https://example.org/{n}", "quote": quote}
            for n, quote in [(5, NO), (4, NO), (3, YES)]])
        self.assertEqual(history(self.db, "Cafe Pty Ltd"), [row])
        self.assertTrue(self.db.in_transaction)

    def test_labels_and_minimum(self):
        self.add("A", NO, NO, SILENT)
        self.add("B", YES, NO, NO)
        self.add("C", MAYBE, SILENT, SILENT)
        self.add("D", SILENT, SILENT, SILENT)
        self.add("E", YES)
        self.assertEqual({r["company"]: r["label"] for r in history(self.db)},
                         dict(A="excludes", B="mixed", C="mixed", D="silent"))
        self.assertEqual(history(self.db, "e")[0]["label"], "too_few_ads")
        self.assertEqual(history(self.db, "missing"), [])
        self.assertEqual(history(self.db, min_ads=4), [])
        self.add("F", YES, YES)
        self.add("G", YES, YES, NO)
        with patch("sys.stderr", new_callable=io.StringIO) as notes:
            self.assertEqual(history(self.db, "e", 1)[0]["label"], "too_few_ads")
            labels = {r["company"]: r["label"] for r in history(self.db, min_ads=0)}
        self.assertNotIn("F", labels)
        self.assertEqual(labels["G"], "offers_sponsorship")
        self.assertIn("raised from 1 to 3", notes.getvalue())

    def test_tie_between_offers_and_refusals_is_mixed(self):
        self.add("T", YES, NO, SILENT)
        self.add("U", YES, YES, NO, NO)
        self.add("V", YES, YES, NO)
        labels = {r["company"]: r["label"] for r in history(self.db)}
        self.assertEqual(labels, dict(T="mixed", U="mixed", V="offers_sponsorship"))

    def test_cli_json(self):
        self.add("West", SILENT)
        self.add("East", NO)
        self.db.execute("UPDATE jobs SET title = '482 sponsorship' WHERE company = 'West'")
        self.db.commit()
        before = self.path.read_bytes()
        result = subprocess.run(
            [sys.executable, ROOT / "bin/job", "sponsor-history", "demo",
             "--company", "west", "--min-ads", "1", "--json"],
            env=dict(os.environ, JOB_CANDIDATES_DIR=str(self.path.parent.parent)), text=True, capture_output=True, check=True)
        self.assertIn("raised from 1 to 3", result.stderr)
        rows = json.loads(result.stdout)
        self.assertEqual(rows, history(self.path, "West"))
        self.assertEqual(rows[0]["label"], "too_few_ads")
        self.assertEqual(self.path.read_bytes(), before)

    def test_missing_database_is_not_created(self):
        missing = self.path.with_name("missing.db")
        with self.assertRaises(sqlite3.OperationalError):
            history(missing)
        self.assertFalse(missing.exists())
