"""Gumtree Jobs public pages, offline."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))

import addlink
import applyroute
import discover
from sources import gumtree as gt

SEARCH = (HERE / "fixtures/gumtree_search.html").read_text(encoding="utf-8")
DETAIL = (HERE / "fixtures/gumtree_detail.html").read_text(encoding="utf-8")
CONFIG = {"location": "Perth", "keywords": "kitchen hand"}


class Gumtree(unittest.TestCase):
    def setUp(self):
        for target, value in (("_suspended", False), ("_paths", {}), ("_last_request", None)):
            p = patch.object(gt, target, value)
            p.start()
            self.addCleanup(p.stop)
        for target, attr in (("sources.base.http_get", "get"), ("time.sleep", "sleep")):
            p = patch(target)
            setattr(self, attr, p.start())
            self.addCleanup(p.stop)
        self.get.return_value = 200, SEARCH

    def test_pages_and_mapping(self):
        jobs = gt.search(CONFIG | {"max_pages": 2}, 0)
        prefix = gt.HOST + "/s-jobs/perth/kitchen-hand/"
        self.assertEqual([c.args[0] for c in self.get.call_args_list],
                         [prefix + "k0c9302l3008303", prefix + "page-2/k0c9302l3008303r10"])
        self.assertFalse(self.get.call_args.kwargs["follow_redirects"])
        self.sleep.assert_called_once()
        self.assertEqual([j["id"] for j in jobs], ["1346113761", "1345706448"])
        j, old = jobs
        self.assertEqual((j["title"], j["company"], j["location"]), ("Kitchen hand", "Example Cafe", "Innaloo, WA"))
        self.assertEqual((j["teaser"], j["work_type"], j["salary"]), ("Prepare food.", "Casual", "Hourly Rate"))
        self.assertEqual((old["company"], old["listed"][:10]), ("Example Kitchen", "2026-11-14"))
        self.get.return_value = 200, DETAIL
        self.assertEqual(gt.detail(j["id"]), "Prepare sandwiches.")
        self.assertEqual(self.get.call_args.args[0], j["url"])

    def test_featured_ads_only_skipped_in_an_area_search(self):
        self.assertEqual("1319473109" in [j["id"] for j in gt.search(CONFIG, 0)], False)
        self.assertIn("1319473109", [j["id"] for j in gt.search({"keywords": "sandwich"}, 0)])

    def test_config_and_age(self):
        self.assertEqual(gt._search_path({}), "/s-jobs/c9302")
        self.assertEqual(gt._search_path({"location": "some city", "location_id": 123}), "/s-jobs/some-city/c9302l123")
        self.assertIn("_error", gt.search({"location": "unknown"}, 0)[0])
        self.get.return_value = 200, SEARCH.replace("14/11/2026", "14/11/2000")
        self.assertEqual(len(gt.search(CONFIG, 1)), 1)
        self.get.assert_called_once()

    def test_refuse_paths(self):
        for path in ("/m-a.html", "/t-a.html", "/web/syi", "/web/manage-ads", "/a.json", "/ecg-api",
                     "/s-jobs/ecg-api/k0c9302", "/searchEbayWebListings", "//other.example", "/s-jobs/search/c9302"):
            with self.assertRaises(ValueError):
                gt._get(path)
            self.assertEqual(gt.detail(path), "")
            self.assertIn("_error", gt.search({"keywords": path}, 0)[0])
        self.get.assert_not_called()
        self.get.return_value = 200, SEARCH.replace("/s-jobs/perth/kitchen-hand/page-2/k0c9302l3008303r10", "/web/syi")
        self.assertIn("_error", gt.search(CONFIG | {"max_pages": 2}, 0)[-1])
        self.get.assert_called_once()

    def test_challenges(self):
        for response in ((403, ""), (429, ""), (200, "<title>Just a moment...</title>"), (200, "<div>CAPTCHA</div>")):
            gt._suspended = False
            self.get.reset_mock()
            self.get.return_value = response
            error = gt.search({"max_pages": 3}, 0)[0]["_error"]
            self.assertIn("challenge", error)
            self.assertIsNone(discover.TRANSIENT.search(error))
            self.get.assert_called_once()
            self.assertEqual(gt.alive("12"), (None, None))
            self.assertEqual(gt.detail("12"), "")

            self.assertIn("_error", gt.search(CONFIG, 0)[0])
            self.get.assert_called_once()

    def test_fresh_detail_and_pasted_links(self):
        job = gt.search(CONFIG, 0)[0]
        gt._paths.clear()
        self.get.return_value = 200, DETAIL
        self.assertEqual(gt.detail(job["id"], job["url"]), "Prepare sandwiches.")
        self.assertEqual(self.get.call_args.args[0], job["url"])
        self.assertEqual(addlink.recognise(job["url"]), ("gumtree", job["id"]))
        self.assertEqual(addlink.fetch_job(job["url"])["url"], job["url"])
        self.get.reset_mock()
        for path in ("/web/syi", "/web/listing/search/1", "/ecg-api", "/web/listing/job/1?x=1"):
            with self.assertRaises(addlink.AdError):
                addlink.fetch_job(gt.HOST + path)
            with self.assertRaises(addlink.AdError):
                addlink._SafeRedirect().redirect_request(None, None, 302, "", {}, gt.HOST + path)
        self.get.assert_not_called()

    def test_alive_and_fallback(self):
        for code, body, state in ((200, DETAIL, True), (404, "", None), (410, "", None),
                                  (200, "This ad has been removed", False), (500, "", None), (200, "", None)):
            self.get.return_value = code, body
            self.assertEqual(gt.alive("1319473109"), (state, None))     # empty cache: the path is a guess
        gt._paths["1319473109"] = "/web/listing/other/1319473109"
        for code in (404, 410):                                         # known path: a 404 really means closed
            self.get.return_value = code, ""
            self.assertEqual(gt.alive("1319473109"), (False, None))
        self.get.return_value = 200, DETAIL.replace("JobPosting", "Other")
        self.assertEqual(gt.detail("1319473109"), "Fallback")

    def test_route(self):
        route = applyroute.detect("gumtree", "12")
        self.assertEqual(route, ("external", "gumtree"))
        self.assertEqual(applyroute.klass(*route), "account-ats")
        self.get.assert_not_called()
