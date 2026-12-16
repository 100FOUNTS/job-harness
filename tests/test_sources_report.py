"""Exercise the sources report through the CLI with a local database and tracker."""
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from jobdb import SCHEMA  # noqa: E402


class SourcesReportTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        tmp = temporary.name
        self.env = {**os.environ, "JOB_CANDIDATES_DIR": tmp}
        self.candidate = Path(tmp) / "ana"
        self.candidate.mkdir()
        self.db = self.candidate / "jobs.db"
        self.tracker = self.candidate / "tracker.json"

    def run_report(self, *args):
        return subprocess.check_output([sys.executable, str(ROOT / "bin/job"), "sources", "ana", *args],
                                       env=self.env, text=True)

    def fixture(self):
        today = date.today().isoformat()
        old = (date.today() - timedelta(days=40)).isoformat()
        rows = [
            ("seek:1", "Analyst", "Acme Pty Ltd", "shortlisted", 70, today),
            ("seek:2", "ANALYST - Perth", "Acme", "shortlisted", 69, today),
            ("seek:3", "Planner", "Acme", "shortlisted", None, today),
            ("seek:4", "Scientist", "Acme", "shortlisted", 90, today),
            ("seek:5", "Engineer", "Acme", "shortlisted", 80, today),
            ("seek:6", "Writer", "Acme", "rejected", 80, today),
            ("linkedin:1", "Engineer", "Acme", "shortlisted", 75, old),
            ("linkedin:2", "Writer", "Acme", "shortlisted", 75, today),
            ("lever:1", "Designer", "Acme", "shortlisted", 70, today),
        ]
        con = sqlite3.connect(self.db)
        try:
            with con:
                con.executescript(SCHEMA)
                con.executemany(
                    "INSERT INTO jobs (key, platform, title, company, verdict, fit, first_seen, last_seen) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    [(key, key.split(":")[0], title, company, verdict, fit, first_seen, today)
                     for key, title, company, verdict, fit, first_seen in rows],
                )
        finally:
            con.close()
        statuses = {"seek:1": "submitted", "seek:2": "applied", "seek:3": "rejected",
                    "seek:4": "dry-run", "seek:5": "closed", "linkedin:1": "interview",
                    "linkedin:2": "offer", "direct:1": "hired"}
        self.tracker.write_text(json.dumps({"applications": [
            {"key": key, "status": status} for key, status in statuses.items()
        ]}), encoding="utf-8")

    def test_exclusive_shared_and_tracker_counts_in_json(self):
        self.fixture()
        before = {p.name: p.read_bytes() for p in self.candidate.iterdir()}
        report = json.loads(self.run_report("--json"))
        rows = {row["platform"]: row for row in report["platforms"]}
        self.assertEqual(rows["seek"], {"platform": "seek", "ads": 6, "shortlisted": 5, "fit_70": 3,
                                       "exclusive": 3, "applications": 3, "interviews_offers": 0,
                                       "exclusive_share": 0.6})
        self.assertEqual(report["exclusive_groups"], 5)
        self.assertEqual(report["multi_platform_groups"], 1)
        self.assertEqual(list(rows), ["seek", "lever", "linkedin", "direct"])
        self.assertEqual(rows["linkedin"]["applications"], 2)
        self.assertEqual(rows["linkedin"]["interviews_offers"], 2)
        self.assertEqual(rows["direct"]["interviews_offers"], 1)
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.candidate.iterdir()})

    def test_table_lists_only_platforms_needed_to_reach_80_percent(self):
        self.fixture()
        output = self.run_report()
        self.assertIn("Shortlisted groups on several platforms: 1", output)
        self.assertEqual(output.splitlines()[-1],
                         "Platforms reaching 80% of exclusive shortlisted groups: seek, lever")

    def test_days_filters_first_seen_and_leaves_tracker_counts_intact(self):
        self.fixture()
        report = json.loads(self.run_report("--days", "7", "--json"))
        self.assertEqual(report["days"], 7)
        self.assertEqual(report["multi_platform_groups"], 0)
        self.assertEqual(report["exclusive_groups"], 6)
        self.assertEqual(report["platforms_reaching_80_pct"], ["seek", "lever"])
        linkedin = next(row for row in report["platforms"] if row["platform"] == "linkedin")
        self.assertEqual((linkedin["ads"], linkedin["applications"]), (1, 2))

    def test_history_counts_once_on_recorded_platform(self):
        self.tracker.write_text(json.dumps({"applications": [
            {"key": "seek:1", "platform": "direct", "status": "rejected",
             "history": [{"status": "interview"}, {"status": "rejected"}]},
            {"key": "seek:2", "platform": "direct", "status": "rejected",
             "history": [{"status": "interview"}, {"status": "offer"}, {"status": "rejected"}]},
        ]}))
        row, = json.loads(self.run_report("--json"))["platforms"]
        self.assertEqual((row["platform"], row["applications"], row["interviews_offers"]), ("direct", 2, 2))

    def test_missing_database_is_not_created(self):
        report = json.loads(self.run_report("--json"))
        self.assertEqual(report["platforms"], [])
        self.assertEqual(report["platforms_reaching_80_pct"], [])
        self.assertFalse(self.db.exists())
