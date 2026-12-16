"""Synthetic connector responses through the Workable review and inbox approval paths."""
from datetime import date, timedelta
import json
import os
import subprocess
import sys

from test_core import Base, ROOT
import inbox
import tracker
import workable_connector as workable


class TestWorkableConnector(Base):
    def setUp(self):
        super().setUp()
        self.applied = (date.today() - timedelta(days=7)).isoformat()
        self.cv = self.d / "docs" / "cv_main.json"
        self.cv.parent.mkdir(exist_ok=True)
        self.cv.write_text(json.dumps({
            "name": "Ana Test", "title": "Data Engineer", "summary": "Builds reliable data pipelines.",
            "skills": [["Languages", "Python, SQL, C++"]],
            "experience": [{"role": "Analyst", "org": "Acme", "dates": "2020 – 2022"},
                           {"role": "Engineer", "org": "Delta", "dates": "2022 – Present"}],
            "education": [["BSc", "Test University, 2019"]], "certificates": ["First Aid"],
            "contact": "private@example.com",
        }), encoding="utf-8")
        (self.d / "targets.json").write_text(json.dumps({"tracks": [{"id": "main"}, {"id": "alt", "cv": "docs/cv_main.json"},
                                                                   {"id": "missing"}]}), encoding="utf-8")

    def snapshot(self):
        return {path.relative_to(self.d): path.read_bytes() for path in self.d.rglob("*") if path.is_file()}

    def track(self, key="workable:abc", title="Data Engineer", company="Acme", status="applied", url="https://example.com/jobs/abc"):
        tracker.add("ana", {"key": key, "title": title, "company": company, "url": url, "platform": key.split(":")[0]})
        if status != "prepared":
            tracker.set_status("ana", key, "applied", submitted=self.applied)
        if status != "applied":
            tracker.set_status("ana", key, status)

    def cli(self, command, payload, *flags):
        path = self.tmp / "results.json"
        path.write_bytes(payload if isinstance(payload, bytes) else json.dumps(payload).encode())
        args = [sys.executable, str(ROOT / "bin/job"), "workable", "ana", command, "--file", str(path), *flags]
        return subprocess.run(args, capture_output=True, encoding="utf-8", env=os.environ.copy())

    def test_profile_shapes_and_comparison_are_read_only(self):
        first = {"candidateProfile": {"firstName": "Ana", "last_name": "Test", "headline": "### **Analyst**",
                                      "about": "<p>Builds reliable data pipelines.</p><p hidden>ignore this</p>",
                                      "skills": [{"name": "`Python`"}, "[Rust](https://example.com/rust)", "C#"],
                                      "workExperience": [{"jobTitle": "Analyst", "company": {"name": "Acme"},
                                                          "startDate": "2020", "end_date": "2021"}],
                                      "educationHistory": [{"degree": "BSc", "school": "Test University", "graduationYear": "2019"}],
                                      "internal": "secret"}}
        second = {"data": {"profile": {"full_name": "Ana Test", "title": "Analyst", "summary": "Builds reliable data pipelines.",
                                      "skill_set": "Python; Rust; C#", "employment_history": [{"role": "Analyst", "employer": "Acme",
                                                                                               "date_range": "2020 – 2021"}],
                                      "education": [["BSc", "Test University, 2019"]]}}}
        before = self.snapshot()
        result = workable.review_profile("ana", first)
        self.assertEqual(result, workable.review_profile("ana", json.dumps(second)))
        self.assertEqual(len(result["reviews"]), 1)
        self.assertEqual(result["unavailable_cvs"], ["docs/cv_missing.json"])
        review = result["reviews"][0]
        self.assertEqual(review["cv_file"], "docs/cv_main.json")
        self.assertEqual([r["field"] for r in review["differences"]], ["headline", "experience"])
        self.assertEqual(review["differences"][1]["workable"]["dates"], "2020 – 2021")
        self.assertIn({"field": "skills", "cv": "C++"}, review["gaps"])
        self.assertIn({"field": "certificates", "cv": "First Aid"}, review["gaps"])
        self.assertEqual([r["workable"] for r in review["workable_only"]], ["Rust", "C#"])
        self.assertNotIn("secret", str(result))
        self.assertNotIn("private@example.com", str(result))
        cli = self.cli("profile", first)
        self.assertEqual(cli.returncode, 0, cli.stderr)
        self.assertEqual(json.loads(cli.stdout), result)
        self.assertEqual(self.snapshot(), before)

    def test_application_proposals_apply_only_via_inbox(self):
        self.track()
        items = [{"id": "application-id", "job": {"id": "abc", "company": {"name": "<b>Acme</b>"}, "title": "**Data Engineer**"},
                  "status": "in_progress", "currentStage": {"label": "Interview Scheduled"}, "appliedAt": f"{self.applied}T12:00:00Z"},
                 {"job_title": "*Developer*", "company_name": "<b>Other</b>", "job_url": "https://example.com/jobs/xyz?utm_source=workable",
                  "application_status": "Submitted", "date_applied": self.applied}]
        before = self.snapshot()
        result = workable.review_applications("ana", {"data": {"jobApplications": items}})
        self.assertEqual(result, workable.review_applications("ana", items))
        self.assertEqual(len(result["proposals"]), 1)
        row = result["validation"][0]
        self.assertEqual((row["key"], row["current"], row["status"]), ("workable:abc", "applied", "interview"))
        self.assertEqual(row["evidence"]["source"], "Workable connector")
        self.assertTrue(row["ok"], row)
        addition = result["additions"][0]
        self.assertEqual((addition["title"], addition["company"], addition["status"]), ("Developer", "Other", "applied"))
        self.assertEqual(addition["url"], "https://example.com/jobs/xyz")
        self.assertEqual(addition["applied_date"], self.applied)
        self.assertEqual(addition["question"], "Found in Workable, add to tracker?")
        cli = self.cli("applications", items, "--json")
        self.assertEqual(cli.returncode, 0, cli.stderr)
        self.assertEqual(json.loads(cli.stdout), result)
        self.assertIn("Found in Workable", self.cli("applications", items).stdout)
        self.assertEqual(self.snapshot(), before)
        approved = inbox.apply("ana", result["proposals"], keys="workable:abc")
        self.assertEqual(len(approved["applied"]), 1)
        app, = tracker.load("ana")
        self.assertEqual(app["status"], "interview")
        self.assertIn("Workable connector", app["history"][-1]["note"])
        self.assertEqual(workable.review_applications("ana", items)["proposals"], [])

    def test_name_fallback_and_inbox_transition_rules(self):
        self.track(key="seek:1", status="offer")
        self.track(key="seek:2", title="Programmer", status="prepared")
        rows = [{"jobTitle": "Data Engineer", "employer": "Acme Pty. Ltd", "stage": "Interview", "appliedOn": self.applied},
                {"jobTitle": "Programmer", "employer": "Acme", "stage": "Rejected"}]
        result = workable.review_applications("ana", {"items": rows})
        back, unsent = result["validation"]
        self.assertFalse(back["ok"] or unsent["ok"])
        self.assertIn("goes backwards", back["errors"][0])
        self.assertIn("not sent", unsent["errors"][0])
        self.assertEqual(inbox.apply("ana", result["proposals"], every=True)["applied"], [])

    def test_ambiguous_matches_conflicts_and_invalid_fields_need_review(self):
        self.track(key="seek:1")
        self.track(key="seek:2")
        self.track(key="workable:python", title="Programmer", url="https://example.com/python")
        row = {"company": "Acme", "title": "Data Engineer", "stage": "Interview", "appliedDate": self.applied}
        python = {"jobUrl": "https://example.com/python?utm_campaign=jobs", "title": "Programmer"}
        rows = [row, python | {"status": "Offer"}, python | {"status": "Rejected"}, {"title": "Bad", "jobUrl": "javascript:alert(1)"},
                {"title": "Bad date", "appliedOn": "yesterday"}, {"title": "Conflict", "status": "Rejected", "stage": "Offer"}]
        result = workable.review_applications("ana", rows)
        self.assertFalse(result["proposals"] or result["additions"])
        reasons = {r["row"]: r["reason"] for r in result["needs_review"]}
        self.assertIn("More than one", reasons[1])
        self.assertIn("Conflicting Workable rows", reasons[2])
        self.assertIn("Invalid job URL", reasons[4])
        self.assertIn("ISO date", reasons[5])
        self.assertIn("Conflicting Workable status and stage", reasons[6])

    def test_input_limits_and_unknown_shapes(self):
        with self.assertRaisesRegex(ValueError, "No recognised"):
            workable.review_profile("ana", {"password": "irrelevant"})
        with self.assertRaisesRegex(ValueError, "applications list"):
            workable.review_applications("ana", {"invalid": []})
        for payload in ({"summary": "é" * 100_000}, b" " * (workable.MAX_BYTES + 1)):
            with self.subTest(type=type(payload)), self.assertRaisesRegex(ValueError, "200000 bytes"):
                workable.review_profile("ana", payload)
        valid = b"[]" + b" " * (workable.MAX_BYTES - 2)
        self.assertEqual(self.cli("applications", valid).returncode, 0)
        self.assertIn("200000 bytes", self.cli("applications", valid + b" ").stderr)

    def test_disabled_methods(self):
        (self.d / "methods.json").write_text('{"workable":{"applications": false}}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "disabled in methods.json"):
            workable.review_applications("ana", [])
        self.assertTrue(workable.review_profile("ana", {"title": "Analyst"})["reviews"])
