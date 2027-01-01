"""Jobtools source tests, using trimmed HTML and mocked HTTP."""
import io
import re
import urllib.request
from datetime import datetime
from email.message import Message
from urllib.response import addinfourl
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "scripts"))

from applyroute import klass  # noqa: E402
from sources import jobtools  # noqa: E402

datetime.strptime("1 Jan 2027", "%d %b %Y")       # fills the month-name cache before a test replaces time.strftime


def fixture(board, kind):
    return (ROOT / "fixtures" / f"jobtools_{board}_{kind}.html").read_text(encoding="utf-8")


class TestJobtools(unittest.TestCase):
    def setUp(self):
        jobtools.ROUTES.clear()
        mocked = patch.object(jobtools.base, "http_get")
        self.http = mocked.start()
        self.addCleanup(mocked.stop)
        self.addCleanup(jobtools.ROUTES.clear)

    def test_vic_results(self):
        self.http.return_value = (200, fixture("vic", "results"))
        jobs = jobtools.search({"board": "vic", "pages": 1, "location": "Ballarat"}, 3)
        job = jobs[0]
        self.assertEqual(job["id"], "vic/226658964")
        self.assertEqual(job["title"], "Field Officer - Ballarat")
        self.assertEqual(job["company"], "Department of Justice and Community Safety")
        self.assertEqual(job["location"], "Western - Ballarat")
        self.assertEqual(job["closes"], "2027-01-03")
        self.assertEqual(job["work_type"], "Casual/Temporary")
        self.assertEqual(job["classification"], "CCP1")
        self.assertEqual(job["listed"], "")
        self.assertTrue(job["url"].endswith("in_organid=14188&in_jnCounter=226658964"))
        self.http.assert_called_once()

    def test_qld_results_include_short_references_and_ignore_feedback_honeypot(self):
        self.http.return_value = (200, fixture("qld", "results"))
        jobs = jobtools.search({"board": "qld", "pages": 1}, 0)
        self.assertEqual([j['id'] for j in jobs], ['qld/223220589', 'qld/QLD-123456-26'])
        job = next(j for j in jobs if j["id"] == "qld/223220589")
        self.assertEqual(job["title"], "Teacher - Engineering")
        self.assertEqual(job["company"], "TAFE Queensland")
        self.assertEqual(job["location"], "North West Qld")
        self.assertEqual(job["work_type"], "Permanent Full-time")
        self.assertEqual(job["salary"], "$97339.13 - $121863.06 (yearly)")
        self.assertEqual(job["closes"], "2027-01-03")
        self.assertIn("career change", job["teaser"])
        self.assertTrue(job["url"].endswith("in_organid=14904&in_jnCounter=223220589"))
        reference = jobs[1]
        self.assertEqual(reference["title"], "Project Engineer")
        self.assertEqual(reference["company"], "Test Department")
        self.assertEqual(reference["closes"], "2027-01-12")
        self.assertEqual(reference["url"], jobtools.BOARDS["qld"][0] + "/jobs/QLD-123456-26")

    def test_posting_date_is_not_the_closing_date(self):
        body = fixture("qld", "results").replace(
            '<time class="date-closes"', '<time class="date-posted" datetime="2001-01-01"></time>'
            '<time class="date-closes"', 1)
        self.http.return_value = (200, body)
        query = {"board": "qld", "pages": 1}
        job = jobtools.search(query, 0)[0]
        self.assertEqual(job["closes"], "2027-01-03")
        self.assertTrue(job["listed"].startswith("2001-01-01"))
        self.assertEqual([j["id"] for j in jobtools.search(query, 3)], ["qld/QLD-123456-26"])

    def test_pagination_and_keyword_encoding(self):
        for board, organ in (("vic", "14188"), ("qld", "14904")):
            with self.subTest(board=board), patch.object(jobtools.time, "sleep") as sleep:
                first = fixture(board, "results")
                second = first.replace("226658964", "12345").replace("223220589", "12345")
                self.http.reset_mock()
                self.http.side_effect = [(200, first), (200, second)]
                jobs = jobtools.search({"board": board, "pages": 2, "keywords": "civil & water"}, 0)
                self.assertEqual(len(jobs), 3 if board == "qld" else 2)
                self.assertEqual(len({j["id"] for j in jobs}), len(jobs))
                urls = [urlsplit(call.args[0]) for call in self.http.call_args_list]
                self.assertTrue(all(url.path == jobtools.SEARCH_PATH for url in urls))
                initial = {"in_organid": [organ], "in_jobDate": ["All"], "in_skills": ["civil & water"]}
                self.assertEqual(parse_qs(urls[0].query), initial)
                self.assertEqual(parse_qs(urls[1].query), initial | {"in_pg": ["20"], "in_nav": ["next_set"]})
                sleep.assert_called_once()

    def test_detail_includes_visible_description_and_fields(self):
        for job_id, expected in (
            ("vic/226499317", ("Help justice-involved young people", "Location: North West - Malmsbury",
                              "Salary Range: $116,413 - $140,849")),
            ("qld/223178610", ("About TAFE Queensland", "Employer: TAFE Queensland",
                              "Workplace Location: Townsville region", "Position type: Flexible full-time")),
        ):
            with self.subTest(job_id=job_id):
                body = fixture(job_id.split("/")[0], "detail")
                self.http.return_value = (200, body.replace(
                    expected[0], '<span style="display:none">invisible</span>' + expected[0], 1))
                description = jobtools.detail(job_id)
                for phrase in expected:
                    self.assertIn(phrase, description)
                self.assertNotIn("invisible", description)
                self.assertNotIn("Email a friend", description)
                self.assertEqual(urlsplit(self.http.call_args.args[0]).path, jobtools.DETAIL_PATH)

    def test_route_uses_apply_control_and_reuses_detail(self):
        self.http.return_value = (200, fixture("qld", "detail"))
        jobtools.detail("qld/223178610")
        self.assertEqual(jobtools.route("qld/223178610"), ("external", "aurion"))
        self.http.assert_called_once()
        self.http.return_value = (200, fixture("vic", "detail"))
        self.assertEqual(jobtools.route("vic/226499317"), ("external", "jobtools"))
        self.assertEqual(klass("external", "jobtools"), "account-ats")

    def test_route_for_plain_apply_links_and_portal_forms(self):
        body = fixture("qld", "detail")
        body = re.sub(r'<input[^>]*value="Apply online"[^>]*>', "", body)
        self.http.return_value = (200, body + '<a href="https://example.com">Website</a>')
        self.assertIsNone(jobtools.route("qld/QLD-EXAMPLE"))
        self.http.assert_not_called()
        self.assertEqual(jobtools.route("qld/223178610"), ("external", "jobtools"))
        self.http.return_value = (200, body + '<a href="https://jobs.lever.co/team/123">Apply now</a>')
        self.assertEqual(jobtools.route("qld/223178610"), ("external", "lever"))

    def test_alive_closing_date_and_unavailable(self):
        self.http.return_value = (200, fixture("qld", "detail"))
        with patch.object(jobtools.time, "strftime", return_value="2026-12-31"):
            self.assertEqual(jobtools.alive("qld/223178610"), (True, "2026-12-31"))
        with patch.object(jobtools.time, "strftime", return_value="2027-01-01"):
            self.assertEqual(jobtools.alive("qld/223178610"), (False, "2026-12-31"))
        for code, body, expected in (
            (404, "", False), (410, "", False), (200, "<p>This job is no longer available</p>", False),
            (200, '<div class="jobDesc">This job is no longer available.</div>', False),
            (403, "", None), (429, "", None), (503, "", None), (0, "", None), (200, "<html", None),
        ):
            with self.subTest(code=code, body=body):
                self.http.return_value = (code, body)
                self.assertEqual(jobtools.alive("vic/226499317"), (expected, None))

    def test_disallowed_paths_never_built_or_followed(self):
        prohibited = ("JnCustomLogin.Login", "jncustomsearch.printJobs", "jncustomep.customemailJobs",
                      "apCustomAppMgr.Welcome")
        for path in prohibited:
            with self.subTest(path=path):
                self.assertEqual(jobtools.detail(f"vic/{path}"), "")
        self.http.assert_not_called()
        self.http.return_value = (200, fixture("vic", "results"))
        jobtools.search({"board": "vic", "pages": 1, "keywords": "&in_pg=123"}, 0)
        url = self.http.call_args.args[0]
        allows = self.http.call_args.kwargs["redirect_ok"]
        self.assertEqual(parse_qs(urlsplit(url).query)["in_skills"], ["&in_pg=123"])
        for path in prohibited:
            self.assertFalse(allows(f"{jobtools.BOARDS['vic'][0]}/jobtools/{path}"))
        self.assertFalse(allows("https://example.com" + jobtools.DETAIL_PATH))
        self.assertTrue(allows(f"{jobtools.BOARDS['vic'][0]}{jobtools.DETAIL_PATH}"))

    def test_blocked_search_is_reported(self):
        for body in ("<title>Just a moment...</title>", "Access denied", "CAPTCHA"):
            self.http.return_value = (200, body)
            self.assertIn("blocked", jobtools.search({"board": "vic"}, 0)[0]["_error"])
            self.assertEqual(jobtools.alive("vic/123"), (None, None))

    def test_qld_reference_detail_alive_and_path_policy(self):
        path = "/jobs/QLD-123456-26"
        qld, vic = (jobtools.BOARDS[b][0] for b in ("qld", "vic"))
        self.http.return_value = (200, fixture("qld", "reference"))
        self.assertIn("Help deliver infrastructure projects", jobtools.detail("qld/QLD-123456-26"))
        with patch.object(jobtools.time, "strftime", return_value="2027-01-12"):
            self.assertEqual(jobtools.alive("qld/QLD-123456-26"), (True, "2027-01-12"))
        with patch.object(jobtools.time, "strftime", return_value="2027-01-13"):
            self.assertEqual(jobtools.alive("qld/QLD-123456-26"), (False, "2027-01-12"))
        for request in self.http.call_args_list:
            self.assertEqual(request.args, (qld + path,))
        allow = self.http.call_args.kwargs["redirect_ok"]
        self.assertTrue(allow(qld + path))
        for url in (vic + path, qld + path + "/", qld + path + "/more", qld + path + "?in_SaveJob=Y",
                    qld + "/jobs/QLD-123A-26", qld + "/jobs/QLD-123456-2026"):
            self.assertFalse(allow(url))
        self.http.reset_mock()
        for board, bad_path in (("vic", path), ("qld", path + "/more"), ("qld", "/jobs/QLD-ABC-26")):
            self.assertEqual(jobtools.public_get(board, bad_path), (0, ""))
        self.assertEqual(jobtools.detail("vic/QLD-123456-26"), "")
        self.http.assert_not_called()

    def test_cloudflare_body_reports_challenge_even_for_http_errors(self):
        body = (ROOT / "fixtures/challenge_cloudflare.html").read_text(encoding="utf-8")
        for status in (200, 403, 429):
            self.http.return_value = (status, body)
            self.assertIn("blocked or challenged", jobtools.search({"board": "qld"}, 0)[0]["_error"])
            self.assertEqual(jobtools.alive("qld/QLD-123456-26"), (None, None))

    def test_challenge_widgets_and_messages_need_to_be_primary_content(self):
        challenged = jobtools.base.challenged
        for html in ("<h1>Attention Required</h1>", "<h2>Verify that you are human</h2>",
                     '<main><div class="h-captcha" data-sitekey="example"></div></main>',
                     '<main><div class="widget g-recaptcha" data-sitekey="example"></div></main>',
                     '<form id="cf-chl-form"></form>'):
            with self.subTest(html=html):
                self.assertTrue(challenged(200, html))
                self.assertFalse(challenged(200, html, has_content=True))
        for html in ('<input type="text" name="captcha" id="feedback-captcha">',
                     '<script src="https://www.recaptcha.net/recaptcha/api.js"></script>',
                     '<script src="/cdn-cgi/challenge-platform/scripts/jsd/main.js"></script>',
                     '<main>No vacancies</main><footer><div class="h-captcha"></div></footer>',
                     '<h1>Research Engineer</h1><p>Resolve access denied errors on shared systems.</p>'):
            self.assertFalse(challenged(200, html), html)

    def test_vic_redirects_stop_before_second_request(self):
        from common import http_get

        def redirect(opener, request, data):
            headers = Message()
            headers["Location"] = "/jobtools/" + path
            response = addinfourl(io.BytesIO(), headers, request.full_url, 302)
            response.msg = "Found"
            return response

        self.http.side_effect = http_get
        for path in ("JnCustomLogin.Login", "jncustomsearch.printJobs", "jncustomep.customemailJobs",
                     "apCustomAppMgr.Welcome", "jncustomlogin.login", "jncustomlogin.JobSeekerToolBoxAction",
                     "apcustomappmgr.Welcome", "jncustomsearch.Welcome", "jncustomlogin.Welcome"):
            with self.subTest(path=path), patch.object(urllib.request.OpenerDirector, "_open",
                                                       autospec=True, side_effect=redirect) as transport:
                self.assertIn("HTTP 302", jobtools.search({"board": "vic"}, 0)[0]["_error"])
                transport.assert_called_once()

    def test_malformed_results_and_http_errors(self):
        self.http.return_value = (200, '<li class="job-item"><h2><a href="//[bad">Bad</a></h2></li>')
        self.assertEqual(jobtools.search({"board": "vic"}, 0), [])
        self.http.return_value = (200, '<script type="application/ld+json">{"broken":}</script>')
        self.assertEqual(jobtools.detail("vic/226499317"), "")
        self.assertIsNone(jobtools.route("vic/226499317"))
        self.http.return_value = (429, "")
        self.assertEqual(jobtools.search({"board": "qld"}, 0), [{"_error": "jobtools qld: HTTP 429"}])
        self.http.reset_mock()
        self.assertIn("_error", jobtools.search({"board": "unrecognised"}, 0)[0])
        self.assertIn("_error", jobtools.search({"board": "vic", "pages": "bad"}, 0)[0])
        self.http.assert_not_called()


if __name__ == "__main__":
    unittest.main()
