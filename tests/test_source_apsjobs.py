"""APSJobs guest requests against trimmed, offline Aura captures."""
from contextlib import ExitStack
import io
import json
import sys
import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
from sources import apsjobs as aps


def fixture(name):
    return (HERE / "fixtures" / ("apsjobs" + name)).read_text(encoding="utf-8")


def success(value):
    return {"actions": [{"state": "SUCCESS", "returnValue": {"returnValue": value}}]}


class TestAPSJobs(unittest.TestCase):
    def setUp(self):
        aps.start_run()
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.addCleanup(aps.start_run)
        self.html = fixture(".html")
        self.reply = json.loads(fixture("-listing.json"))
        self.page = self.reply["actions"][0]["returnValue"]["returnValue"]
        self.jobs = self.page["jobListings"]
        self.get = stack.enter_context(patch.object(aps.base, "http_get", return_value=(200, self.html)))
        self.post = stack.enter_context(patch.object(aps.urllib.request, "urlopen"))
        self.sleep = stack.enter_context(patch.object(aps.time, "sleep"))
        self.responses(self.reply)

    def responses(self, *values):
        self.post.side_effect = [io.BytesIO(json.dumps(v).encode()) for v in values]

    def request(self, index=0):
        req = self.post.call_args_list[index].args[0]
        form = {k: v[0] for k, v in parse_qs(req.data.decode()).items()}
        self.assertEqual((form["aura.pageURI"], form["aura.token"]), ("/s/job-search", "null"))
        params = json.loads(form["message"])["actions"][0]["params"]
        self.assertEqual(params["classname"], "aps_jobSearchController")
        return json.loads(form["aura.context"]), params

    def test_context_and_filters(self):
        static = json.loads(fixture("-static-data.json"))["actions"][0]["returnValue"]["returnValue"]
        options = {k: static[k + "Options"][0]["value"] for k in ("state", "department")}
        options["classification"] = [static["apsClassificationOptions"][0]["value"]]
        options["sortBy"] = static["sortOptions"][0]
        self.assertEqual(len(aps.search(dict(options, keywords="data"), 0)), 3)
        ctx, params = self.request()
        self.assertIn(ctx["fwuid"], self.html)
        self.assertIn(ctx["loaded"]["APPLICATION@markup://" + ctx["app"]], self.html)
        self.assertEqual(params["method"], "retrieveJobListings")
        raw, stamp = params["params"]["filter"].split("&requested=")
        self.assertTrue(stamp)
        fields = json.loads(raw)
        self.assertEqual(fields["searchString"], "data")
        for k, v in options.items():
            self.assertEqual(fields[k], [v] if k in ("state", "department") else v)
        self.assertFalse(fields["offsetIsLimit"])
        self.get.assert_called_once_with(aps.SITE + aps.PAGE)
        self.assertTrue(self.sleep.called)

    def test_item_and_cached_detail_route(self):
        self.jobs[0]["jobNotes"] = "<script>secret</script><p>Apply &amp; read</p>"
        self.jobs[1]["applicationURL"] = "https://careers.pageuppeople.com/123"
        self.responses(self.reply)
        a, b, c = aps.search({}, 0)
        self.assertEqual(a["classification"], "")
        self.assertEqual(a["salary"], "$91,867 - $102,446")
        self.assertEqual(a["vacancy_number"], "VN-0775432")
        self.assertTrue(b["url"].endswith("title=senior-officer-child-safety-projects&Id=" + b["id"]))
        text = aps.detail(a["id"])
        for phrase in ("Key Accountabilities", "Key Selection Criteria", "Apply & read"):
            self.assertIn(phrase, text)
        self.assertNotIn("secret", text)
        self.assertNotIn("<p>", text)
        for item, ats in zip((a, b, c), ("chris21", "pageup", "")):
            self.assertEqual(aps.route(item["id"]), ("external", ats))
        self.post.assert_called_once()

    def test_agency_link_and_lookup_failure(self):
        import prepare
        job = aps.search({}, 0)[2]
        self.assertEqual(job["apply_url"], self.jobs[2]["applicationURL"])
        with TemporaryDirectory() as folder:
            item = dict(job, n=1, fit=1, dir="ad")
            prepare.write_index(Path(folder), [item], "")
            for name in ("index.html", prepare.LABELS["en"]["summary_file"]):
                text = (Path(folder) / name).read_text(encoding="utf-8")
                self.assertIn(job["url"].replace("&", "&amp;") if name == "index.html" else job["url"], text)
                self.assertIn(job["apply_url"], text)
        for url in ("javascript:bad", "https://localhost/a", "https://user@host.test", "https://[", "https://x.test/\n"):
            self.assertEqual(aps._item(dict(self.jobs[0], applicationURL=url))["apply_url"], "")
        self.responses(success(None), {})
        self.assertIsNone(aps.route("missing"))
        self.assertIsNone(aps.route("failed"))

    def test_pages_dedupe_limit_age(self):
        first = success(dict(jobListings=[dict(self.jobs[0], jobId=str(i)) for i in range(15)],
                             jobListingCount=30, newOffset=15))
        self.jobs[0]["jobId"] = "0"
        self.jobs[1]["jobPostedDate"] = "2000-01-01"
        self.jobs[2]["jobPostedDate"] = "2099-01-01"
        self.responses(first, self.reply, first, self.reply)
        self.assertEqual(len(aps.search({}, 0)), 17)
        self.assertIn('"offset": 15', self.request(1)[1]["params"]["filter"])
        self.assertEqual(len(aps.search({"max_pages": 1}, 0)), 15)
        self.assertNotIn(self.jobs[1]["jobId"], [j["id"] for j in aps.search({}, 1)])
        self.get.assert_called_once()
        self.assertEqual(self.post.call_count, 4)

    def test_fresh_run_and_uncached_lookup(self):
        self.responses(self.reply, success(self.jobs[0]))
        item = aps.search({}, 0)[0]
        aps.start_run()
        self.assertEqual(aps.detail(item["id"]), item["description"])
        self.assertEqual(aps.route(item["id"]), ("external", "chris21"))
        self.assertEqual(self.get.call_count, 2)
        self.assertEqual(self.post.call_count, 2)
        self.assertEqual(self.request(1)[1]["params"], {"jobId": item["id"]})

    def test_alive(self):
        closed = {"actions": [{"state": "ERROR", "error": [{"message": "JOB_CLOSED"}]}]}
        self.responses(success(dict(jobId="x", jobCloseDate="2099-01-01")),
                       success(dict(jobId="x", jobCloseDate="2000-01-01")), closed, success(None), {}, [])
        for expected in [(True, "2099-01-01"), (False, "2000-01-01"), (False, None),
                         (False, None), (None, None), (None, None)]:
            self.assertEqual(aps.alive("x"), expected)
        self.assertEqual(self.request()[1]["method"], "getJobDetails")

    def test_context_refreshed_once(self):
        stale = {"event": {"descriptor": "markup://aura:clientOutOfSync"}}
        self.get.side_effect = [(200, self.html), (200, self.html.replace('fwuid": "', 'fwuid": "new'))]
        self.responses(stale, self.reply)
        self.assertEqual(len(aps.search({}, 0)), 3)
        self.assertEqual(self.request(1)[0]["fwuid"], "new" + self.request()[0]["fwuid"])
        self.assertEqual(self.get.call_count, 2)

    def test_persistent_staleness(self):
        stale = {"actions": [{"state": "ERROR", "error": [{"message": "aura:clientOutOfSync"}]}]}
        self.responses(stale, stale, self.reply)
        self.assertIn("_error", aps.search({}, 0)[0])
        self.assertEqual((self.get.call_count, self.post.call_count), (2, 2))

    def test_bad_responses_and_empty_page(self):
        self.get.return_value = (200, "<html>")
        self.assertIn("_error", aps.search({}, 0)[0])
        self.post.assert_not_called()
        self.get.return_value = (200, self.html)
        self.responses({}, success(None), success(dict(self.page, jobListings="bad")),
                       success(dict(jobListings=[], newOffset=15, jobListingCount=0)))
        for _ in range(3):
            self.assertIn("_error", aps.search({}, 0)[0])
        self.assertEqual(aps.search({}, 0), [])
        self.post.side_effect = [io.BytesIO(b"bad json"), OSError()]
        self.assertEqual(aps.detail("missing"), "")
        self.assertEqual(aps.alive("missing"), (None, None))
