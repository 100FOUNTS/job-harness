import json
import subprocess
import sys
from datetime import date, timedelta

from test_core import Base, ROOT

from evaluate import auc, evaluate
from jobdb import connect
from tracker import load, save, set_status, stale


class TestStale(Base):
    def test_stale_dates_dry_run_and_untouched_statuses(self):
        old, cutoff, recent = [(date.today() - timedelta(days=n)).isoformat() for n in (31, 30, 10)]
        apps = [
            {"key": "old", "status": "submitted", "submitted": old,
             "history": [{"status": "submitted", "date": old}]},
            {"key": "legacy", "status": "applied", "history": [{"status": "applied", "date": old}]},
            {"key": "cutoff", "status": "applied", "submitted": cutoff, "history": []},
            {"key": "recent", "status": "submitted", "submitted": recent, "history": []},
            {"key": "missing", "status": "applied", "history": []},
            {"key": "changed", "status": "applied", "submitted": old, "history": [
                {"status": "applied", "date": old}, {"status": "interview", "date": old},
                {"status": "applied", "date": old}]},
        ]
        apps.extend({"key": status, "status": status, "submitted": old, "history": []}
                    for status in ("interview", "offer", "hired", "rejected", "no-response", "withdrawn", "prepared"))
        save("ana", apps)

        before = (self.d / "tracker.json").read_bytes()
        dry = stale("ana", dry=True)
        self.assertEqual([app["key"] for app in dry], ["old", "legacy"])
        self.assertEqual((self.d / "tracker.json").read_bytes(), before)

        self.assertEqual(stale("ana"), dry)
        saved = load("ana")
        self.assertEqual(saved[2:], apps[2:])
        for app in saved[:2]:
            self.assertEqual(app["status"], "no-response")
            self.assertEqual(app["history"][-1]["by"], "harness")
            self.assertEqual(app["history"][-1]["note"], "no reply in 30 days (automatic)")
        self.assertEqual(stale("ana"), [])
        self.assertEqual([app["key"] for app in stale("ana", days=20)], ["cutoff"])

    def test_interview_after_automatic_no_response(self):
        old = (date.today() - timedelta(days=31)).isoformat()
        save("ana", [{"key": "late", "status": "applied", "submitted": old, "history": []}])
        stale("ana")
        app = set_status("ana", "late", "interview")
        self.assertEqual(app["status"], "interview")
        self.assertEqual([event["status"] for event in app["history"]], ["no-response", "interview"])


class TestEvaluate(Base):
    def test_auc_with_ties_and_empty_group(self):
        # 80 beats both negatives. 60 beats 40 and ties 60.
        self.assertEqual(auc([80, 60], [60, 40]), 3.5 / 4)
        self.assertIsNone(auc([], [60, 40]))

    def test_fit_falls_back_to_jobs_db(self):
        save("ana", [{"key": "seek:1", "status": "interview"}, {"key": "seek:2", "status": "rejected", "fit": 0}])
        with connect("ana") as con:
            con.executemany("INSERT INTO jobs (key, fit) VALUES (?, ?)", [("seek:1", 80), ("seek:2", 90)])
        self.assertEqual(evaluate("ana")["total"]["auc"], 1)
        self.assertIsNone(load("ana")[0].get("fit"))

    def test_outcomes_tracks_and_cli_verdict(self):
        rows = [("interview", 80, "env"), ("offer", 60, "gis"), ("no-response", 60, "gis"),
                ("rejected", 40, "env"), ("withdrawn", 100, "env"), ("hired", None, "env"),
                ("applied", 10, "env")]
        save("ana", [{"status": status, "fit": fit, "track": track} for status, fit, track in rows])

        result = evaluate("ana")
        total = result["total"]
        self.assertEqual(total["outcomes"], {"interview": 1, "offer": 1, "hired": 1, "rejected": 1,
                                             "no-response": 1, "withdrawn": 1})
        self.assertEqual(total["positive"], {"scored": 2, "mean": 70, "median": 70})
        self.assertEqual(total["negative"], {"scored": 2, "mean": 50, "median": 50})
        self.assertEqual(total["auc"], 0.875)
        self.assertEqual(result["by_track"]["env"]["auc"], 1)
        self.assertEqual(result["by_track"]["gis"]["auc"], 0.5)

        command = [sys.executable, str(ROOT / "bin" / "job"), "eval", "ana"]     # Windows cannot run the shebang script directly
        output = subprocess.check_output(command, encoding="utf-8")
        self.assertIn("not enough data (need >= 5 positives and >= 20 negatives)", output.splitlines())
        self.assertEqual(json.loads(subprocess.check_output(command + ["--json"], encoding="utf-8")), result)
