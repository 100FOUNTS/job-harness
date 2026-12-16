"""Trimmed public responses from I WORK FOR SA, captured 16 December 2026."""
import io
import json
import sys
import tempfile
import unittest
from email.message import Message
from pathlib import Path
from unittest.mock import call, patch
from urllib.response import addinfourl

FIXTURES = Path(__file__).resolve().parent / "fixtures"
sys.path.insert(0, str(FIXTURES.parent.parent / "scripts"))

import addlink
import applyroute
import discover
from sources import sagov

JOBS = (FIXTURES / "sagov_jobs.json").read_text(encoding="utf-8")
DETAIL = (FIXTURES / "sagov_detail.html").read_text(encoding="utf-8")


class TestSAGov(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        data = patch.object(sagov, "data_dir", return_value=Path(folder.name))
        data.start()
        self.addCleanup(data.stop)
        board = patch.object(sagov, "_board", sagov._Board())
        self.board = board.start()
        self.addCleanup(board.stop)
        self.responses = {sagov.HOME: (200, ""), sagov.API: (200, JOBS), sagov.AD + "939511": (200, DETAIL)}
        http = patch.object(sagov.base, "http_get", side_effect=lambda url, **kw: self.responses[url])
        self.http = http.start()
        self.addCleanup(http.stop)

    def test_filters_and_stable_url(self):
        search = {"platform": "sagov", "keywords": "engineer mining", "location": ["Perth", "adelaide"]}
        item, = discover.fetch(search, 0)
        self.assertEqual(item["id"], "939511")
        self.assertEqual(item["url"], sagov.AD + "939511")
        self.assertEqual(item["company"], "Department for Energy and Mining")
        self.assertEqual(item["work_type"], "Full time, Short Term Contract")
        self.assertIn("$110k", item["salary"])
        self.assertEqual(item["classification"], "PO5 - Professional Officer")
        self.assertTrue(item["listed"].startswith("2026-12-10"))
        self.assertEqual(item["closes"], "2027-01-10")
        self.assertEqual(sagov.search({"location": "Perth"}, 0), [])
        self.assertEqual(sagov.search({"keywords": "school"}, 1), [])
        self.assertEqual(len(sagov.search({"keywords": "engineer"}, 0)), 2)
        self.assertEqual(self.http.call_count, 2)

    def test_cookie_headers_and_delay_including_redirect(self):
        requests = []

        def respond(req, data):
            requests.append(req)
            headers = Message()
            status, body = self.responses.get(req.full_url, (200, DETAIL))
            if req.full_url == sagov.HOME:
                headers["Set-Cookie"] = "session=test; Path=/"
            if req.full_url == sagov.AD + "939511":
                status = 302
                headers["Location"] = "/jb/page/example"
            response = addinfourl(io.BytesIO(body.encode()), headers, req.full_url, status)
            response.msg = "test"
            return response

        from common import http_get
        self.http.side_effect = http_get
        with patch.object(self.board.opener, "_open", side_effect=respond), \
             patch.object(sagov.time, "time", return_value=100), patch.object(sagov.time, "sleep") as sleep:
            self.assertEqual(len(sagov.search({}, 0)), 3)
            self.assertIn("Electrical Engineer", sagov.detail("939511"))
        self.assertEqual([r.full_url for r in requests], [sagov.HOME, sagov.API, sagov.AD + "939511",
                                                        sagov.HOME + "jb/page/example"])
        self.assertEqual(requests[1].get_header("Accept"), "application/json")
        self.assertEqual(requests[1].get_header("X-iwfsa-modern"), "1")
        self.assertEqual(requests[1].get_header("Cookie"), "session=test")
        self.assertEqual(sleep.call_args_list, [call(2)] * 3)

    def test_guarded_detail_and_account(self):
        self.responses[sagov.AD + "939511"] = (200, DETAIL.replace("866982", '866982<span hidden>secret</span>'))
        text = sagov.detail("939511")
        self.assertIn("$136,746 - $149,562", text)
        self.assertIn("10/01/2027", text)
        self.assertNotIn("secret", text)
        route = applyroute.detect("sagov", "939511")
        self.assertEqual(applyroute.klass(*route), "account-ats")
        self.assertEqual(self.http.call_count, 3)  # detail() also loaded the board (API)

    def test_detail_alive_and_route_share_one_ad_request(self):
        self.assertIn("Electrical Engineer", sagov.detail("939511"))
        self.assertEqual(sagov.alive("939511"), (True, "2027-01-10"))
        self.assertEqual(sagov.route("939511"), ("external", "bigredsky"))
        self.assertEqual([c.args[0] for c in self.http.call_args_list],
                         [sagov.HOME, sagov.API, sagov.AD + "939511"])

    def test_external(self):
        item, = sagov.search({"keywords": "school"}, 0)
        self.assertEqual(item["url"], "https://jobs.education.sa.gov.au/")
        self.assertEqual(sagov.route("369894"), ("external", ""))
        self.assertEqual(sagov.alive("369894"), (True, "2027-11-06"))
        self.responses[sagov.AD + "939511"] = (200, DETAIL.replace("window.open('/jb/page/example')",
                                                                   "notifyRedirect('https://jobs.lever.co/example')"))
        self.assertEqual(sagov.route("939511"), ("external", "lever"))

    def test_detail_of_external_ad_in_a_fresh_process(self):
        self.assertEqual(sagov._board.jobs, {})
        self.assertEqual(sagov.detail("369894"), "")
        self.assertNotIn(sagov.AD + "369894", [c.args[0] for c in self.http.call_args_list])

    def test_home_challenge_stops_before_the_api(self):
        for body in ("<title>Just a moment...</title>", "Access denied", "CAPTCHA"):
            with self.subTest(body=body):
                self.setUp()
                self.responses[sagov.HOME] = (200, body)
                error = sagov.search({}, 0)[0]["_error"]
                self.assertIn("blocked or challenged", error)
                self.assertEqual(sagov.search({}, 0)[0]["_error"], error)
                self.assertEqual(sagov.alive("939511"), (None, None))
                self.assertEqual(sagov.detail("939511"), "")
                self.assertEqual([c.args[0] for c in self.http.call_args_list], [sagov.HOME])

    def test_api_challenge_is_reported(self):
        self.responses[sagov.API] = (429, "<title>Just a moment...</title>")
        self.assertIn("blocked or challenged", sagov.search({}, 0)[0]["_error"])

    def test_pacing_is_shared_between_processes(self):
        now = [100.0]
        with patch.object(sagov.time, "time", side_effect=lambda: now[0]), \
             patch.object(sagov.time, "sleep", side_effect=lambda n: now.__setitem__(0, now[0] + n)) as sleep:
            for _ in range(2):                         # a second handler stands for a second command
                sagov._wait_turn(sagov._Pace())
                now[0] += 0.5
            sagov._wait_turn(sagov._Pace())
        self.assertEqual([c.args[0] for c in sleep.call_args_list], [1.5, 1.5])
        with patch.object(sagov.time, "time", return_value=200.0), patch.object(sagov.time, "sleep") as sleep:
            sagov._wait_turn(sagov._Pace())
        sleep.assert_not_called()

    def test_bigredsky_host_boundaries(self):
        for url, ats in (("https://apply.bigredsky.com/x", "bigredsky"), ("https://bigredsky.com", "bigredsky"),
                         ("https://www.iworkfor.sa.gov.au/jb/page", "bigredsky"),
                         ("https://evilbigredsky.com/x", ""), ("https://bigredsky.com.example.org", ""),
                         ("https://iworkfor.sa.gov.au.example.org", ""), ("https://notiworkfor.sa.gov.au", "")):
            with self.subTest(url=url):
                self.assertEqual(applyroute.ats_of(url), ats)

    def test_pasted_external_link_without_detail_text(self):
        job = addlink.fetch_job(sagov.AD + "369894")
        self.assertEqual(job["key"], "sagov:369894")
        self.assertIn("jobs.education.sa.gov.au", job["description"])
        self.assertNotIn(sagov.AD + "369894", [c.args[0] for c in self.http.call_args_list])

    def test_pasted_link_keeps_the_original_failure_reason(self):
        self.responses[sagov.API] = (503, "")
        with self.assertRaises(addlink.AdError) as caught:
            addlink.fetch_job(sagov.AD + "369894")
        self.assertIn("HTTP 503", caught.exception.message)
        self.assertTrue(caught.exception.need_text)
        self.responses[sagov.API] = (200, JOBS)
        sagov._board.expires = 0
        self.responses[sagov.AD + "939511"] = (200, "Challenge")
        with self.assertRaises(addlink.AdError) as caught:
            addlink.fetch_job(sagov.AD + "939511")
        self.assertTrue(caught.exception.need_text)

    def test_pasted_stable_link(self):
        job = addlink.fetch_job(sagov.AD + "939511")
        self.assertEqual(job["key"], "sagov:939511")
        self.assertIn("$136,746", job["description"])

    def test_alive(self):
        self.assertEqual(sagov.alive("999"), (False, None))
        self.assertEqual(sagov.alive("939511"), (True, "2027-01-10"))
        # Simulate a new board snapshot before checking later server responses.
        self.board.expires = 0
        for result in [(200, "Applications have closed"), (200, "Job not found"), (404, ""), (410, "")]:
            self.responses[sagov.AD + "939511"] = result
            self.assertEqual(sagov.alive("939511"), (False, None))
        for result in [(200, "Challenge"), (403, ""), (429, ""), (0, "")]:
            self.responses[sagov.AD + "939511"] = result
            self.assertEqual(sagov.alive("939511"), (None, None))
            self.assertEqual(sagov.detail("939511"), "")

    def test_board_errors_are_unknown(self):
        for result in [(403, ""), (429, ""), (503, ""), (200, "bad"), (200, json.dumps({"total": 1, "jobs": []}))]:
            self.responses[sagov.API] = result
            self.assertEqual(sagov.alive("939511"), (None, None))
            self.assertIn("_error", sagov.search({}, 0)[0])
