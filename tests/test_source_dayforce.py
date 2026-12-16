"""Dayforce fixture and mocked HTTP, including urllib's real redirect handler."""
import io
import json
import sys
import unittest
import urllib.request
from email.message import Message
from pathlib import Path
from unittest.mock import patch
from urllib.response import addinfourl

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import applyroute
from sources import base, dayforce

FIXTURE = ROOT / "tests/fixtures/dayforce_sydneywater_jobfeeds.json"
CONFIG = {"platform": "dayforce", "client": "sydneywater", "company": "Sydney Water"}
FEED_URL = "https://www.dayforcehcm.com/api/sydneywater/v1/jobfeeds"
REGIONAL_URL = "https://aus262.dayforcehcm.com/api/sydneywater/v1/jobfeeds"
JOB_ID = "sydneywater/2368"


class TestDayforce(unittest.TestCase):
    def setUp(self):
        self.body = FIXTURE.read_text(encoding="utf-8")
        self.jobs = json.loads(self.body)
        cache = patch.object(dayforce, "_feed_cache", {})
        cache.start()
        self.addCleanup(cache.stop)
        http = patch.object(base, "http_get", return_value=(200, self.body))
        self.http = http.start()
        self.addCleanup(http.stop)

    def test_search_and_cached_detail(self):
        items = dayforce.search(CONFIG, 0)
        self.assertEqual([item["id"] for item in items], [JOB_ID, "sydneywater/2455"])
        first = items[0]
        self.assertEqual(first["title"], "Maintenance Technician Level 1 - North region")
        self.assertEqual(first["company"], "Sydney Water")
        self.assertEqual(first["location"], "North Sydney, NSW, AU")
        self.assertEqual(first["url"], self.jobs[0]["JobDetailsUrl"])
        self.assertEqual(first["listed"], "2026-11-19T00:00:00+00:00")
        self.assertNotIn("work_type", first)
        self.assertEqual(first["teaser"], first["description"][:300])
        self.assertEqual(dayforce.detail(JOB_ID), first["description"])
        self.http.assert_called_once_with(FEED_URL, redirect_ok=dayforce._allowed)

    def test_html_cleanup_and_fallback_id(self):
        job = self.jobs[0]
        job.pop("ReferenceNumber")
        job["Description"] = "<p>Water &amp; wastewater</p><script>hidden</script>"
        self.http.return_value = (200, json.dumps([job]))
        self.assertEqual(dayforce.detail("sydneywater/733"), "Water & wastewater")
        self.assertEqual(dayforce.detail("sydneywater/733"), "Water & wastewater")
        self.http.assert_called_once_with(FEED_URL, redirect_ok=dayforce._allowed)

    def test_local_filters(self):
        for config, expected in (
            ({"keywords": "GRADUATE PROGRAM"}, ["sydneywater/2455"]),
            ({"keywords": "technician wastewater"}, [JOB_ID]),
            ({"keywords": "nonexistent"}, []),
            ({"location": "Parramatta"}, ["sydneywater/2455"]),
        ):
            with self.subTest(config=config):
                self.assertEqual([j["id"] for j in dayforce.search(CONFIG | config, 0)], expected)

    def test_urllib_follows_regional_get_redirect(self):
        requests = []

        class MockHTTPS(urllib.request.HTTPSHandler):
            def https_open(handler, request):
                requests.append((request.get_method(), request.full_url))
                headers = Message()
                if request.full_url == FEED_URL:
                    headers["Location"] = REGIONAL_URL
                    response = addinfourl(io.BytesIO(), headers, request.full_url, 302)
                    response.msg = "Found"
                else:
                    self.assertEqual(request.full_url, REGIONAL_URL)
                    response = addinfourl(io.BytesIO(self.body.encode()), headers, request.full_url, 200)
                    response.msg = "OK"
                return response

        build = urllib.request.build_opener
        from common import http_get
        with patch.object(base, "http_get", http_get), patch.object(
                urllib.request, "build_opener", side_effect=lambda handler: build(
                    urllib.request.ProxyHandler({}), MockHTTPS(), handler)):
            self.assertEqual(len(dayforce.search(CONFIG, 0)), 2)
        self.assertEqual(requests, [("GET", FEED_URL), ("GET", REGIONAL_URL)])

    def test_route_uses_existing_account_ats_class(self):
        route = applyroute.detect("dayforce", JOB_ID)
        self.assertEqual(route, ("external", "dayforce"))
        self.assertEqual(applyroute.klass(*route), "account-ats")
        self.assertEqual(applyroute.ats_of(self.jobs[0]["ApplyUrl"]), "dayforce")
        self.http.assert_not_called()

    def test_alive_refreshes_and_detects_job_removed_from_feed(self):
        dayforce.search(CONFIG, 0)
        self.http.return_value = (200, "[]")
        self.assertEqual(dayforce.alive(JOB_ID), (False, None))
        self.assertEqual(self.http.call_count, 2)
        self.assertEqual(self.http.call_args.args, (FEED_URL,))

    def test_alive_checks_detail_status(self):
        for code, alive in ((200, True), (404, False), (403, None), (429, None), (0, None), (500, None)):
            with self.subTest(code=code):
                self.http.side_effect = [(200, self.body), (code, "<h1>Vacancy</h1>")]
                self.assertEqual(dayforce.alive(JOB_ID), (alive, None))
                self.assertEqual(self.http.call_args.args, (self.jobs[0]["JobDetailsUrl"],))

    def test_policy(self):
        self.assertEqual(dayforce.POLICY["robots"], "disallow")

    def test_invalid_rows_do_not_hide_valid_jobs(self):
        job = self.jobs[0]
        rows = [None, {}, dict(job, Title=" "), dict(job, JobDetailsUrl=""),
                dict(job, JobDetailsUrl="https://dayforcehcm.com.example.org/job"), self.jobs[1]]
        self.http.return_value = (200, json.dumps(rows))
        self.assertEqual([j["id"] for j in dayforce.search(CONFIG, 0)], ["sydneywater/2455"])
        self.assertEqual(dayforce.detail(JOB_ID), "")
        self.assertEqual(dayforce.alive(JOB_ID), (None, None))
        self.assertTrue(all(c.args == (FEED_URL,) for c in self.http.call_args_list))

    def test_blocked_detail_and_foreign_redirect(self):
        for body in ("", "CAPTCHA", "Access denied", "Just a moment..."):
            self.http.side_effect = [(200, self.body), (200, body)]
            self.assertEqual(dayforce.alive(JOB_ID), (None, None))
            self.assertFalse(self.http.call_args.kwargs["redirect_ok"]("https://notdayforcehcm.com"))

    def test_real_ad_with_recaptcha_and_challenged_feed(self):
        title = self.jobs[0]["Title"]
        body = f'<h1>{title}</h1><div class="g-recaptcha"></div>'
        self.http.side_effect = [(200, self.body), (200, body), (429, "<h1>Access denied</h1>")]
        self.assertEqual(dayforce.alive(JOB_ID), (True, None))
        self.assertIn("blocked or challenged", dayforce.search(CONFIG, 0)[0]["_error"])

    def test_feed_errors_are_indeterminate(self):
        for code, body in ((200, "{"), (200, "{}"), (200, "[null]"), (403, ""), (429, ""), (0, ""), (404, "")):
            with self.subTest(code=code, body=body):
                self.http.return_value = (code, body)
                self.assertIn("_error", dayforce.search(CONFIG, 0)[0])
                self.assertEqual(dayforce.detail(JOB_ID), "")
                self.assertEqual(dayforce.alive(JOB_ID), (None, None))

    def test_search_requires_client(self):
        self.assertIn("_error", dayforce.search({"platform": "dayforce"}, 0)[0])
        self.http.assert_not_called()
