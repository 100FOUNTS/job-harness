"""ACT Government Jobs tests using an anonymised RSS sample and mocked HTTP and time."""
import sqlite3
import sys
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from sources import actgov, get

FEED = "https://www.jobs.act.gov.au/rss/subscribe?search_page_449671_submit_button=all"
FIXTURE = (ROOT / "tests/fixtures/actgov_rss_real.xml").read_text(encoding="utf-8")
POSITION = "56911"
PAGE = actgov.SITE + "/jobs/digital-canberra/temporary/56911#56911"


class TestActGov(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.calls = []
        self.responses = {FEED: (200, FIXTURE)}
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)

        def start(mock):
            self.addCleanup(mock.stop)
            return mock.start()

        start(patch.object(actgov.sqlite3, "connect", return_value=db))
        start(patch.object(actgov, "closing", side_effect=nullcontext))
        self.addCleanup(actgov._page_for_detail_or_route.cache_clear)
        start(patch.object(actgov.base, "http_get", side_effect=self.http_get))
        start(patch.object(actgov.time, "time", side_effect=lambda: self.now))
        self.sleep = start(patch.object(actgov.time, "sleep", side_effect=self.advance))

    def advance(self, seconds):
        self.now += seconds

    def http_get(self, url, *, opener):
        self.assertIs(opener, actgov._opener)
        self.calls.append((url, self.now))
        return self.responses.get(url, (404, ""))

    def search(self, **config):
        return actgov.search({"platform": "actgov", **config}, 0)

    def test_registry_and_keyword_filter(self):
        self.assertIs(get("actgov"), actgov)
        job, = self.search(keywords="cONTent digital grade")
        self.assertEqual(job["id"], POSITION)
        self.assertEqual(job["url"], PAGE)
        self.assertEqual(job["title"], "Assistant Director, Content and Change")
        self.assertEqual(job["company"], "Digital Canberra")
        self.assertEqual(job["classification"], "Senior Officer Grade C")
        self.assertEqual(job["salary"], "$127,597 - $136,873")
        self.assertEqual(job["work_type"], "Temporary with a Possibility of Permanency")
        self.assertEqual(job["contact_name"], "Test Contact")
        self.assertEqual(job["contact_phone"], "(02) 5550 0100")
        self.assertEqual(job["contact_email"], "contact@example.org")
        self.assertEqual(job["closes"], "2026-12-30")
        self.assertEqual(job["listed"], "2026-12-16T00:00:00+11:00")
        self.assertEqual(self.calls, [(FEED, 100)])

    def test_other_positions_and_path_fallback(self):
        _, school, director = self.search()
        self.assertEqual((school["id"], school["company"], school["work_type"]),
                         ("64865", "Education", "Permanent"))
        self.assertEqual((director["id"], director["company"], director["closes"]),
                         ("72941", "City and Environment", "2027-01-13"))
        custom = actgov.SITE + "/rss/custom"
        self.responses[custom] = (200, FIXTURE.replace(" -- [Temporary]", ""))
        job, = self.search(feed=custom, keywords="solutions")
        self.assertEqual(job["work_type"], "Temporary")

    def test_detail_reads_page_and_route_reuses_it(self):
        page = PAGE
        self.responses[page] = (200, '<main><p>Full vacancy.</p>'
                               '<a href="https://example.pageuppeople.com/apply"><b>Apply</b> now</a></main>')
        job, = self.search(keywords="content")
        self.assertEqual(job["id"], POSITION)
        self.assertNotIn("description", job)
        self.assertIn("Full vacancy.", actgov.detail(POSITION))
        self.assertEqual(actgov.route(POSITION), ("external", "pageup"))
        self.assertEqual(self.calls, [(FEED, 100), (page, 120)])

    def test_detail_extracts_nested_vacancy_and_falls_back_to_rss(self):
        body = (ROOT / "tests/fixtures/actgov_detail.html").read_text(encoding="utf-8")
        self.responses[PAGE] = (200, body)
        self.search(keywords="content")
        detail = actgov.detail(POSITION)
        self.assertIn("Coordinate project delivery", detail)
        self.assertIn("Position description", detail)
        self.assertIn("Apply Now", detail)
        self.assertNotIn("Search all opportunities", detail)
        self.assertNotIn("Acknowledgement of Country", detail)
        self.assertEqual(actgov.route(POSITION), ("external", "pageup"))
        actgov._page_for_detail_or_route.cache_clear()
        self.responses[PAGE] = (200, "<nav>Search all opportunities</nav><footer>Generic footer</footer>")
        detail = actgov.detail(POSITION)
        self.assertIn("Assistant Director, Content and Change", detail)
        self.assertNotIn("Generic footer", detail)

    def test_id_comes_from_url_with_or_without_position_number(self):
        self.responses[FEED] = (200, FIXTURE
                                .replace("/56911#56911", "/10001/Project title with spaces")
                                .replace("Position no: 56911", "Position no: 10100")
                                .replace("/64865#64865", "/10002/Different title")
                                .replace(" -- Position no: 64865", ""))
        first, second, _ = self.search()
        self.assertEqual((first["id"], first["position_number"]), ("10001", "10100"))
        self.assertEqual((second["id"], second["position_number"]), ("10002", ""))

    def test_crawl_delay_shared_by_feed_route_and_alive(self):
        page = PAGE
        self.search()
        self.advance(7)
        self.assertIsNone(actgov.route(POSITION))
        self.assertEqual(actgov.alive(POSITION), (False, None))
        self.responses[page] = (503, "")
        self.assertEqual(actgov.alive(POSITION), (None, None))
        self.advance(25)
        self.responses[page] = (200, "<main>Full vacancy.</main>")
        self.assertEqual(actgov.alive(POSITION), (True, "2026-12-30"))
        self.assertEqual(self.calls, [(FEED, 100), (page, 120), (page, 140), (page, 160), (page, 185)])
        self.assertEqual([c.args[0] for c in self.sleep.call_args_list], [13, 20, 20])

    def test_missing_feed_and_disallowed_paths_make_no_requests(self):
        with patch.object(actgov, "DEFAULT_FEED", ""):
            self.assertIn("set feed", actgov.search({}, 0)[0]["_error"])
        self.assertIn("_error", self.search(feed=actgov.SITE + "/rss/../%73earch")[0])
        self.assertIn("_error", self.search(feed="https://example.com/rss")[0])
        self.assertEqual(actgov.alive("search?query=maps"), (None, None))
        self.assertEqual(self.calls, [])

    def test_bad_xml_and_http_errors(self):
        for response, message in [((200, "<html/>"), "invalid RSS"),
                                  ((302, ""), "HTTP 302"),
                                  ((429, ""), "HTTP 429"),
                                  ((429, "<h1>Attention Required</h1>"), "blocked or challenged")]:
            with self.subTest(response=response):
                self.responses[FEED] = response
                self.assertIn(message, self.search()[0]["_error"])

    def test_age_and_place_filters(self):
        self.responses[FEED] = (200, FIXTURE.replace("2026", "2000"))
        self.assertEqual(actgov.search({"feed": FEED}, 1), [])
        self.assertEqual(self.search(location="Perth"), [])

    def test_failed_or_blocked_page_has_no_detail_or_route(self):
        import applyroute
        self.search()
        for result in ((503, ""), (200, ""), (200, "<main>Verify you are human</main>"),
                       (200, '<title>Access denied</title><a href="mailto:test@example.org">Apply</a>')):
            with self.subTest(result=result):
                actgov._page_for_detail_or_route.cache_clear()
                self.responses[PAGE] = result
                self.assertEqual(actgov.detail(POSITION), "")
                self.assertEqual(applyroute.detect("actgov", POSITION), ("unknown", ""))
                self.assertEqual(actgov.alive(POSITION), (None, None))

    def test_no_apply_destination_and_plain_company(self):
        self.responses[FEED] = (200, FIXTURE.replace("digital-canberra", "%3Cb%3Edigital%3C%2Fb%3E"))
        job, = self.search(keywords="content")
        self.assertEqual(job["company"], "Digital")
        self.responses[job["url"]] = (200, "<main>Read the instructions</main>")
        self.assertIsNone(actgov.route(POSITION))


if __name__ == "__main__":
    unittest.main()
