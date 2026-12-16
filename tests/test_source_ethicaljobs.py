"""Offline tests of EthicalJobs flight and JSON-LD responses."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
from sources import ethicaljobs as ej

LIST = (HERE / "fixtures/ethicaljobs-listing.html").read_text(encoding="utf-8")
DETAIL = (HERE / "fixtures/ethicaljobs-detail.html").read_text(encoding="utf-8")
SLUG = "VPTA/first-peoples-engagement-officer"


class EthicalJobs(unittest.TestCase):
    def setUp(self):
        for obj, key, value in [(ej, "_routes", {}), (ej, "_last_request", 0)]:
            p = patch.object(obj, key, value)
            p.start()
            self.addCleanup(p.stop)
        for name, obj, key in [("get", ej.base, "http_get"), ("sleep", ej.time, "sleep")]:
            p = patch.object(obj, key)
            setattr(self, name, p.start())
            self.addCleanup(p.stop)
        self.get.return_value = (200, LIST)

    def test_chunks_and_routes(self):
        jobs = ej.search({"keywords": "officer"}, 3)
        self.assertEqual(len(jobs), 3)
        self.assertEqual(jobs[0]["teaser"], 'Support "families" } { in the community.')
        self.assertEqual(jobs[0]["url"], ej.ROOT + "/members/" + jobs[0]["id"])
        self.assertEqual(ej.route(jobs[0]["id"]), ("external", "aptrack"))
        self.assertEqual(jobs[0]["apply_ats"], "aptrack")
        self.assertEqual(ej.route(jobs[1]["id"]), ("external", "form"))
        self.get.assert_called_once()
        self.get.return_value = (200, LIST.replace("www.aptrack.co", "jobs.lever.co"))
        ej.search({}, 0)
        self.assertEqual(ej.route(jobs[0]["id"]), ("external", "lever"))
        self.assertEqual(self.get.call_count, 2)

    def test_unknown_button_destination(self):
        self.get.return_value = (200, DETAIL.replace("email", "button"))
        self.assertEqual(ej.route(SLUG), ("external", ""))
        self.get.assert_called_once_with(ej.ROOT + "/members/" + SLUG)

    def test_unsafe_slugs(self):
        for slug in ("org/jo\u200bb", "org/job\n", "../job", "org/job?x", "org/job#x"):
            self.assertEqual(ej.detail(slug), "")
        self.get.assert_not_called()

    def test_unsafe_slugs_in_a_listing_are_skipped(self):
        bad = LIST.replace("VPTA/first-peoples-engagement-officer", "VPTA/first\\u200bpeople")
        self.assertNotEqual(bad, LIST)
        self.get.return_value = (200, bad)
        jobs = ej.search({}, 0)
        self.assertEqual(len(jobs), 2)                  # the other two ads stay; no "_error" row
        self.assertTrue(all("_error" not in j for j in jobs))
        self.assertTrue(all(ej._safe(j["id"]) for j in jobs))
        self.assertFalse(any("\u200b" in j["id"] for j in jobs))
        self.assertFalse(ej._safe("a/b\u200b") or ej._safe("a/b\x00") or ej._safe(None))

    def test_route_never_returns_none_for_the_ats(self):
        self.get.return_value = (200, DETAIL.replace("email", "button"))
        route = ej.route(SLUG)
        self.assertIsInstance(route[1], str)
        ej._routes[SLUG] = ("external", None)
        self.assertEqual(ej.route(SLUG), ("external", ""))
        import applyroute
        self.assertEqual(applyroute.detect("ethicaljobs", SLUG), ("external", ""))

    def test_pages(self):
        for total, limit in [(31, 4), (100, 2)]:
            self.get.reset_mock()
            self.get.return_value = (200, LIST.replace(r'\"total\":3', r'\"total\":' + str(total)))
            self.assertEqual(len(ej.search({"max_pages": limit}, 0)), 6)
            self.assertEqual(self.get.call_count, 2)
            self.assertIn("page=2", self.get.call_args.args[0])
            self.sleep.assert_called()

    def test_filters(self):
        ej.search(dict(keywords="social work", locations=["adelaide", 10], categories="Social Work",
                       workTypes="FULLTIME", sectors="4", workplaces="Hybrid"), 0)
        self.assertEqual(self.get.call_count, 2)
        self.assertEqual(parse_qs(urlsplit(self.get.call_args.args[0]).query),
                         dict(keywords=["social work"], locations=["9", "10"], categories=["47"],
                              workTypes=["3"], sectors=["4"], workplaces=["2"], page=["1"]))
        self.get.reset_mock()
        ej.search({"locations": [9, "10"]}, 0)
        self.get.assert_called_once()
        self.assertIn("_error", ej.search({"locations": "unknown"}, 0)[0])

    def test_member(self):
        self.get.return_value = (200, DETAIL)
        self.assertIn("Engagement Officer", ej.detail(SLUG))
        self.assertEqual(ej.route(SLUG), ("external", "form"))
        self.get.assert_called_once_with(ej.ROOT + "/members/" + SLUG)

    def test_alive(self):
        for year, expected in [("2099", True), ("2000", False)]:
            self.get.return_value = (200, DETAIL.replace("2027", year))
            self.assertEqual(ej.alive(SLUG), (expected, year + "-01-25"))
        self.get.return_value = (200, DETAIL.replace("false", "true"))
        self.assertFalse(ej.alive(SLUG)[0])
        self.get.return_value = (404, "")
        self.assertEqual(ej.alive(SLUG), (False, None))

    def test_errors(self):
        for response in [(503, ""), (200, '<script>self.__next_f.push([1,"{broken')]:
            self.get.return_value = response
            self.assertIn("_error", ej.search({}, 0)[0])
            self.assertEqual(ej.detail(SLUG), "")
            self.assertIsNone(ej.route(SLUG))
            self.assertEqual(ej.alive(SLUG), (None, None))
        self.get.side_effect = TimeoutError()
        self.assertEqual(ej.alive(SLUG), (None, None))
