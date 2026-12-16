"""PageUp public RSS and job-page checks with all HTTP mocked."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import applyroute
from sources import base, pageup

RSS = (ROOT / "tests/fixtures/pageup_monash_rss.xml").read_text(encoding="utf-8")
CONFIG = {"platform": "pageup", "client": "513", "portal": "cw", "lang": "en", "company": "Monash University"}
PORTAL = "https://careers.pageuppeople.com/513/cw/en"
JOB_ID = "513/cw/en/693859"


class TestPageUp(unittest.TestCase):
    def setUp(self):
        patcher = patch.object(base, "http_get", return_value=(200, RSS))
        self.http = patcher.start()
        self.addCleanup(patcher.stop)
        pageup._last_descriptions.clear()
        self.addCleanup(pageup._last_descriptions.clear)

    def test_search_maps_rss_and_detail_reuses_it(self):
        jobs = pageup.search(CONFIG, 0)
        self.assertEqual(len(jobs), 3)
        job = jobs[0]
        self.assertEqual(job["platform"], "pageup")
        self.assertEqual(job["id"], JOB_ID)
        self.assertEqual(job["title"], "Research Fellow, Data Analyst in Bipolar Disorder")
        self.assertEqual(job["company"], "Monash University")
        self.assertIn("Clayton campus", job["location"])
        self.assertEqual(job["url"], f"{PORTAL}/job/693859")
        self.assertEqual(job["listed"], "2026-12-10T13:00:00+00:00")
        self.assertEqual(job["closes"], "2027-01-22")
        self.assertEqual(job["work_type"], "Fixed-term (Full-time)")
        self.assertEqual(job["salary"], "$86,195 - $116,981")
        self.assertIn("global datasets", job["teaser"])
        self.assertIn("Remuneration", job["description"])
        self.assertNotIn("<iframe", job["description"])
        self.assertEqual(pageup.detail(JOB_ID), job["description"])
        self.http.assert_called_once_with(f"{PORTAL}/rss", redirect_ok=pageup._allowed)

    def test_detail_without_discovery(self):
        self.assertIn("Remuneration", pageup.detail(JOB_ID))
        self.http.assert_called_once_with(f"{PORTAL}/rss", redirect_ok=pageup._allowed)

    def test_keywords_match_title_or_full_description_case_insensitively(self):
        for query, expected in (("DATA analyst", [JOB_ID]), ("mass spectrometry", ["513/cw/en/702301"]),
                                ("no matching keyword", [])):
            with self.subTest(query=query):
                jobs = pageup.search(dict(CONFIG, keywords=query), 0)
                self.assertEqual([job["id"] for job in jobs], expected)

    def test_age_and_location_filter(self):
        self.http.return_value = (200, RSS.replace("Thu, 10 Dec 2026", "Thu, 10 Dec 2020"))
        self.assertEqual(pageup.search(CONFIG, 7), [])
        jobs = pageup.search(dict(CONFIG, max_age_days=0, location="medical centre"), 7)
        self.assertEqual([job["id"] for job in jobs], ["513/cw/en/702301"])

    def test_invalid_feed_and_http_error(self):
        for body in ("<rss>", "<html/>"):
            with self.subTest(body=body):
                self.http.return_value = (200, body)
                self.assertEqual(pageup.search(CONFIG, 0), [{"_error": "pageup Monash University: invalid RSS"}])
                self.assertEqual(pageup.detail(JOB_ID), "")
        self.http.return_value = (503, "")
        self.assertEqual(pageup.search(CONFIG, 0), [{"_error": "pageup Monash University: HTTP 503"}])

    def test_missing_client_does_not_fetch(self):
        self.assertIn("_error", pageup.search({"platform": "pageup"}, 0)[0])
        self.http.assert_not_called()

    def test_route_is_account_ats(self):
        self.assertEqual(pageup.APPLY, ("external", "pageup"))
        self.assertEqual(applyroute.klass(*pageup.APPLY), "account-ats")
        self.http.assert_not_called()

    def test_foreign_links_and_redirects(self):
        self.http.return_value = (200, RSS.replace(PORTAL, "https://pageuppeople.com.example.org"))
        self.assertEqual(pageup.search(CONFIG, 0), [])
        allowed = self.http.call_args.kwargs["redirect_ok"]
        self.assertTrue(allowed(PORTAL))
        for url in ("https://pageuppeople.com.example.org", "https://fakepageuppeople.com", "https://["):
            self.assertFalse(allowed(url))

    def test_alive_states(self):
        for code, body, expected in (
            (200, "<h1>Research Fellow</h1><a>Apply now</a>", True),
            (200, "<h1>Careers</h1>", None),
            (200, "", None),
            (200, "<title>Just a moment...</title>Apply now", None),
            (200, "Access denied", None),
            (200, "<p>This job is <strong>no longer available</strong>.</p>", False),
            (404, "", False),
            (410, "", False),
            (403, "", None),
            (429, "", None),
            (0, "", None),
        ):
            with self.subTest(code=code, body=body):
                self.http.return_value = (code, body)
                self.assertEqual(pageup.alive(JOB_ID), (expected, None))
                self.http.assert_called_with(f"{PORTAL}/job/693859", redirect_ok=pageup._allowed)

    def test_alive_on_pageup_detail_with_hidden_body_and_recaptcha(self):
        body = (Path(__file__).with_name("fixtures") / "pageup_detail.html").read_text(encoding="utf-8")
        for html in (body, body.replace('class="apply-link button"', 'class="button"').replace("Apply now", "Continue"),
                     body.replace("<strong>Job No.:</strong> 693859", "Project Coordinator")):
            self.http.return_value = (200, html)
            self.assertEqual(pageup.alive(JOB_ID), (True, None))
