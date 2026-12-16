"""Read-only session imports, tested with synthetic page captures."""
import json
import subprocess
import sys
import unittest

from test_core import Base, ROOT

import session
from mcp_server import merge_patch
from session_pages import parse_page

FIXTURES = ROOT / "tests/fixtures/session"


def fixture(name):
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


class TestSessionPages(unittest.TestCase):
    def test_seek_saved_searches(self):
        parsed = parse_page(fixture("seek_alerts"), "alerts")
        first, second, third = parsed["alerts"]
        self.assertTrue(parsed["complete"])
        self.assertEqual(first, {"name": "Marine technician in Tasmania TAS", "keywords": "Marine technician",
                                 "location": "Tasmania TAS", "email": True, "frequency": "daily",
                                 "filters": {"classification": "Science & Technology"}})
        self.assertEqual((second["frequency"], second["email"], second["filters"]), (None, False, {"work_type": "Part time"}))
        self.assertEqual(third["frequency"], "weekly")

    def test_linkedin_dialog_only_and_truncated_location(self):
        parsed = parse_page(fixture("linkedin_alerts"), "alerts")
        first, second = parsed["alerts"]
        self.assertTrue(parsed["complete"])
        self.assertEqual((first["keywords"], first["location"], first["frequency"], first["email"]),
                         ("Marine Technician", "Hobart, Tasmania, Australia", "weekly", True))
        self.assertEqual(first["filters"], {"workplace_type": "remote", "distance": "within 12 miles"})
        self.assertEqual((second["frequency"], second["email"]), ("daily", False))
        self.assertEqual(second["filters"], {"job_type": "F", "experience_level": "Entry level"})

    def test_structure_or_visible_text_and_partial_lists(self):
        seek = fixture("seek_alerts")
        seek["url"] = "https://www.seek.com.au/my-activity/saved-searches"
        del seek["text"]
        self.assertIsNone(parse_page(seek, "alerts")["alerts"][0]["frequency"])
        linkedin = fixture("linkedin_alerts")
        linkedin["buttons"].append("Show 2 more")
        linkedin.pop("links")
        parsed = parse_page(linkedin, "alerts")
        self.assertFalse(parsed["complete"])
        self.assertEqual(len(parsed["alerts"]), 2)

    def test_conflicting_dates_with_matching_precision(self):
        self.assertFalse(session.date_conflict("February 2021 – Current", "Feb. 2021 - Present"))
        self.assertFalse(session.date_conflict("2021 – present", "Feb 2021 - Present"))
        self.assertTrue(session.date_conflict("2020 – present", "Feb 2021 - Present"))

    def test_seek_profile(self):
        profile = parse_page(fixture("seek_profile"), "profile")["profile"]
        self.assertEqual(profile["completeness_gaps"], ["summary", "default_resume"])
        self.assertIsNone(profile["headline_present"])
        self.assertEqual(profile["roles"][0], {"title": "Marine Technician", "employer": "Bay Instruments",
                                              "dates": "Feb 2021 – Present"})
        self.assertEqual(profile["education"], [{"title": "Diploma of Marine Science", "institution": "Coast College",
                                                 "dates": "2018"}])
        self.assertEqual(profile["skills"], ["Sampling", "Python"])
        self.assertEqual(profile["flags"], {"visibility": "standard", "default_resume": False})
        self.assertNotIn("reader@example.test", json.dumps(profile))
        self.assertNotIn("0412", json.dumps(profile))

    def test_linkedin_profile(self):
        profile = parse_page(fixture("linkedin_profile"), "profile")["profile"]
        self.assertTrue(profile["headline_present"])
        self.assertTrue(profile["summary_present"])
        self.assertFalse(profile["sections_complete"]["roles"])
        self.assertEqual(profile["roles"][1], {"title": "Research Assistant", "employer": "Blue Reef Institute",
                                              "dates": "Jan 2019 - Dec 2020"})
        self.assertEqual(profile["education"][0]["institution"], "Coast College")
        self.assertEqual(profile["skills"], ["Sampling", "Python"])
        self.assertEqual(profile["flags"], {"open_to_work": True, "visibility": "recruiters only"})
        self.assertNotIn("assistant@example.test", json.dumps(profile))

    def test_logged_out_challenge_and_wrong_page(self):
        for capability in ("profile", "alerts"):
            self.assertEqual(parse_page(fixture("indeed_loggedout"), capability),
                             {"platform": "indeed", "status": "not_logged_in"})
        self.assertEqual(parse_page({"url": "https://www.linkedin.com/checkpoint/verify"}, "alerts")["status"], "challenge")
        self.assertEqual(parse_page({"url": "https://profile.indeed.com", "title": "Just a moment"}, "profile")["status"], "challenge")
        self.assertEqual(parse_page({"url": "https://profile.indeed.com"}, "profile")["status"], "unsupported")
        self.assertEqual(parse_page(fixture("seek_profile"), "alerts")["status"], "wrong_page")
        with self.assertRaises(ValueError):
            parse_page({"url": "https://www.linkedin.com.invalid/jobs/alerts/"}, "alerts")

    def test_only_explicit_empty_alerts_can_be_compared(self):
        page = {"url": "https://www.linkedin.com/jobs/alerts", "headings": ["H2: Manage job alerts"]}
        self.assertFalse(parse_page(page, "alerts")["complete"])
        page["text"] = "Manage job alerts\nNo job alerts yet."
        self.assertTrue(parse_page(page, "alerts")["complete"])


class TestSessionCompare(Base):
    def setUp(self):
        super().setUp()
        self.targets = {"priority": ["water", "lab"], "tracks": [
            {"id": "lab", "cv": "docs/cv_lab.json", "title_include": ["river monitoring"], "searches": [
                {"platform": "seek", "keywords": "  MARINE  technician ", "where": "TAS"},
                {"platform": "seek", "keywords": "Hydrographer", "where": "Hobart, TAS"},
            ]},
            {"id": "water", "primary": True, "cv": "docs/cv_water.json", "searches": [
                {"platform": "seek", "keywords": "Tidal Modeller", "where": "Hobart TAS"},
                {"platform": "linkedin", "keywords": "Marine Technician", "location": "Hobart TAS"},
            ]},
        ]}
        (self.d / "targets.json").write_text(json.dumps(self.targets), encoding="utf-8")

    def test_proposal_and_email_suggestions(self):
        result = session.run("ana", "alerts", fixture("seek_alerts"))
        self.assertEqual([r["action"] for r in result["email_suggestions"]], ["enable_email", "create_email_alert"])
        addition, = result["site_only"]
        self.assertEqual(addition["track"], "lab")
        self.assertEqual(addition["search"], {"platform": "seek", "keywords": "River monitoring", "where": "Tasmania TAS"})
        merged = merge_patch(self.targets, result["changes"])
        self.assertEqual(merged["tracks"][0]["searches"], self.targets["tracks"][0]["searches"] + [addition["search"]])
        self.assertEqual(merged["tracks"][1], self.targets["tracks"][1])
        self.assertEqual(merged["priority"], self.targets["priority"])
        self.assertEqual(json.loads((self.d / "targets.json").read_text(encoding="utf-8")), self.targets)

    def test_linkedin_filters_retained_and_ambiguous_track_left_open(self):
        page = fixture("linkedin_alerts")
        page["buttons"].append("Show 2 more")
        page["text"] = page["text"].replace("Weekly via email and notification", "Weekly via notification")
        result = session.run("ana", "alerts", page)
        self.assertFalse(result["complete"])
        addition, = result["site_only"]
        self.assertIsNone(addition["track"])
        self.assertEqual(addition["track_options"], ["lab", "water"])
        self.assertEqual(addition["filters"]["experience_level"], "Entry level")
        self.assertIsNone(result["changes"])
        self.assertEqual([r["action"] for r in result["email_suggestions"]], ["enable_email"])

    def test_partial_alert_list_never_suggests_creating_missing_searches(self):
        page = fixture("seek_alerts") | {"truncated": True}
        result = session.run("ana", "alerts", page)
        self.assertEqual([r["action"] for r in result["email_suggestions"]], ["enable_email"])

    def test_primary_master_cv_and_profile_gaps(self):
        cv = {"name": "Example Person", "contact": "master@example.test",
              "experience": [{"role": "Marine Technician", "org": "Bay Instruments, Hobart", "dates": "2020 – Present"},
                             {"role": "Research Assistant", "org": "Blue Reef Institute", "dates": "Jan 2019 – Dec 2020"},
                             {"role": "Surveyor", "org": "Fictional Shire", "dates": "2017 – 2018"}],
              "other_employment": [], "education": [["Bachelor of Statistics", "Sample University"]],
              "skills": [["Tools", "Python, MATLAB"]]}
        (self.d / "docs").mkdir(exist_ok=True)
        (self.d / "docs/cv_water.json").write_text(json.dumps(cv), encoding="utf-8")
        (self.d / "docs/cv_lab.json").write_text("{}", encoding="utf-8")
        result = session.run("ana", "profile", fixture("seek_profile"))
        self.assertEqual(result["master_cv"], "docs/cv_water.json")
        self.assertEqual([r["kind"] for r in result["gaps"]],
                         ["missing_section", "missing_section", "role_dates", "missing_role", "missing_education", "missing_skill"])
        self.assertNotIn("master@example.test", json.dumps(result))
        partial = session.run("ana", "profile", fixture("linkedin_profile"))
        self.assertNotIn("missing_role", [r["kind"] for r in partial["gaps"]])

    def test_cli_matches_analysis_and_never_writes(self):
        before = {p: p.read_bytes() for p in self.d.rglob("*") if p.is_file()}
        cmd = [sys.executable, str(ROOT / "bin/job"), "session", "ana", "alerts", "--file"]
        output = subprocess.check_output(cmd + [str(FIXTURES / "seek_alerts.json"), "--json"], text=True)
        self.assertEqual(json.loads(output), session.run("ana", "alerts", fixture("seek_alerts")))
        output = subprocess.check_output(cmd + [str(FIXTURES / "seek_alerts.json")], text=True)
        self.assertIn("Suggest creating an email alert: Tidal Modeller / Hobart TAS", output)
        output = subprocess.check_output(cmd + [str(FIXTURES / "indeed_loggedout.json")], text=True)
        self.assertIn("not logged in", output)
        self.assertEqual(before, {p: p.read_bytes() for p in self.d.rglob("*") if p.is_file()})
