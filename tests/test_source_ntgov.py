"""Public NT search and detail fixtures. No live HTTP."""
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

FIX = Path(__file__).resolve().parent / "fixtures"
sys.path.insert(0, str(FIX.parents[1] / "scripts"))

import addlink
import applyroute
from sources import ntgov


class TestNTGov(unittest.TestCase):
    def setUp(self):
        self.feed = json.loads((FIX / "ntgov_search.json").read_text(encoding="utf-8"))
        self.html = (FIX / "ntgov_detail.html").read_text(encoding="utf-8")
        self.calls = []
        for target, value in [("urllib.request.OpenerDirector.open", self.open),
                              ("time.sleep", MagicMock()), ("sources.ntgov._next_request", 0),
                              ("sources.ntgov._listing_index", None), ("sources.ntgov._routes", {})]:
            mock = patch(target, value)
            mock.start()
            self.addCleanup(mock.stop)

    def open(self, req, timeout):
        url = req.full_url
        self.calls.append(req)
        self.assertRegex(url, r"^https://jobs\.nt\.gov\.au/Home/(Search|JobDetails\?rtfId=\d+)$")
        if url == ntgov.SEARCH:
            body = json.dumps(self.feed) if req.data else "<form></form>"
        else:
            body = self.html
        response = MagicMock()
        response.__enter__.return_value = response
        response.status = 200
        response.read.return_value = body.encode()
        return response

    def test_search_and_routes(self):
        jobs = ntgov.search({"keywords": "officer"}, 0)
        self.assertEqual([r.get_method() for r in self.calls], ["GET", "POST"])
        post = self.calls[1]
        self.assertEqual(json.loads(post.data)["Keyword"], "officer")
        self.assertIsNone(json.loads(post.data)["SelectedLocationsList"])
        self.assertEqual(post.get_header("Referer"), ntgov.SEARCH)
        ntgov.time.sleep.assert_called_once()
        job, direct, program = jobs
        self.assertEqual((job["id"], job["position_number"], job["location"]), ("363143", "034730", "Darwin"))
        self.assertEqual(job["salary"], "$262,223 - $281,160")
        self.assertEqual(job["closes"], "2027-01-03")
        self.assertTrue(job["listed"].startswith("2026-12-"))
        self.assertIn("executive leadership", job["teaser"])
        self.assertEqual(applyroute.klass(*applyroute.detect("ntgov", job["id"])), "account-ats")
        self.assertEqual(ntgov.route(direct["id"]), ("external", "email"))
        self.assertEqual(direct["contact_email"], "jobs@example.org")
        self.assertEqual(ntgov.route(program["id"]), ("external", ""))
        self.assertEqual(len(self.calls), 2)

    def test_filters(self):
        for row in self.feed["data"]:
            row["dateAdded"] = "/Date(1000000000000)/"
        self.assertFalse(ntgov.search({"location": "darwin", "max_age_days": 1}, 0))
        self.feed["data"][2]["isCanceled"] = True
        self.assertEqual([j["id"] for j in ntgov.search({"location": ["DARWIN"]}, 0)], ["363143"])

    def test_detail_and_robots(self):
        self.html = self.html.replace("Enquiries", "<span hidden>secret</span>Enquiries")
        for path in ("/services/foo", "/Home/DownloadAttachment/123"):
            self.html += f'<a href="{path}">Download</a>'
            self.assertEqual(ntgov.detail(path), "")
            with self.assertRaises(addlink.AdError):
                addlink.fetch_job("https://jobs.nt.gov.au" + path)
            self.assertIsNone(ntgov._NoRedirect().redirect_request(None, None, 302, "", {}, path))
        text = ntgov.detail("363143")
        self.assertIn("executive leadership", text)
        self.assertNotIn("secret", text)
        self.assertNotIn("Attachments", text)
        self.assertEqual(ntgov.route("363143"), ("external", "erecruit"))
        self.assertEqual(len(self.calls), 1)

    def test_direct_detail_and_pasted_link(self):
        self.html = self.html.replace("Apply Online", "Apply Direct To Agency")
        self.assertEqual(ntgov.route("362664"), ("external", "email"))
        self.assertEqual(addlink.fetch_job(ntgov.DETAIL + "362664")["key"], "ntgov:362664")

    def test_alive(self):
        self.assertEqual(ntgov.alive("999"), (None, None))
        self.assertEqual(len(self.calls), 2)
        self.html = self.html.replace("03/01/2027", "03/01/2099")
        self.assertEqual(ntgov.alive("363143"), (True, "2099-01-03"))
        self.html = self.html.replace("2099", "2001")
        self.assertEqual(ntgov.alive("363143"), (False, "2001-01-03"))
        for self.html in ("Applications have closed", "Job not found"):
            self.assertEqual(ntgov.alive("363143"), (False, None))
        self.html = "<html>Unexpected page</html>"
        self.assertEqual(ntgov.alive("363143"), (None, None))

        self.assertEqual(sum(r.full_url == ntgov.SEARCH for r in self.calls), 2)

    def test_incomplete_and_route_upgrade(self):
        self.feed["data"] = []
        self.assertEqual(ntgov.alive("363143"), (None, None))
        ntgov._routes["363143"] = ("external", "")
        ntgov.detail("363143")
        self.assertEqual(ntgov.route("363143"), ("external", "erecruit"))
        with self.assertRaises(addlink.AdError):
            addlink._SafeRedirect().redirect_request(None, None, 302, "", {},
                                                    "https://jobs.nt.gov.au/Home/DownloadAttachment/1")

    def test_detail_status_and_failed_post(self):
        for status, expected in [(404, False), (410, False), (503, None)]:
            ntgov.start_run()
            with patch.object(ntgov, "_request", side_effect=[(200, ""), (200, json.dumps(self.feed)), (status, "")]):
                self.assertEqual(ntgov.alive("363143"), (expected, None))
        with patch.object(ntgov, "_request", side_effect=[(200, ""), (429, "")]):
            self.assertEqual(ntgov.search({"keywords": "gis"}, 0), [{"_error": "ntgov gis: HTTP 429"}])

    def test_missing_email_and_hidden_text(self):
        row = self.feed["data"][1]
        row["contactPerson"] = "Enquiries only"
        row["primaryObjective"] = "Visible <span hidden>secret</span>"
        job = ntgov.search({"location": "Batchelor"}, 0)[0]
        self.assertEqual((job["apply_ats"], job["contact_email"], job["teaser"]), ("email", "", "Visible"))

    def test_errors(self):
        for self.feed in ({"success": False, "data": []}, {"success": True, "data": [{}]}, None):
            self.assertIn("_error", ntgov.search({}, 0)[0])
            self.assertEqual(ntgov.alive("363143"), (None, None))
        with patch("urllib.request.OpenerDirector.open", side_effect=OSError()):
            self.assertIn("HTTP 0", ntgov.search({}, 0)[0]["_error"])
            self.assertEqual(ntgov.detail("363143"), "")
            self.assertEqual(ntgov.alive("363143"), (None, None))
