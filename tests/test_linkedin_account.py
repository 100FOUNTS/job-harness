"""The opt-in LinkedIn account reader, without a browser or any request."""
import io
import json
import os
import queue
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import board_budget  # noqa: E402
import discover  # noqa: E402
import linkedin_account as la  # noqa: E402
import methods  # noqa: E402
import tracker  # noqa: E402
from sources import linkedin  # noqa: E402

CARD = {"id": "4507562742", "title": "Safety <b>Advisor", "company": "Acme", "location": "Perth, WA", "listed": "2 days ago", "easy_apply": True}
OK = {"ok": True, "ads": [CARD], "where": "Western Australia, Australia"}
AD = {"ok": True, "state": "open", "adHtml": "<p>Duties here</p>", "route": "external"}


class Proc:
    """A helper that answers from a list."""
    def __init__(self, replies):
        self.asked, self.replies, self.lines = [], list(replies), queue.SimpleQueue()
        self.stdin = self.stdout = self

    def write(self, raw):
        request = json.loads(raw)
        self.asked.append(request)
        self.lines.put(b"" if request["cmd"] == "close" else json.dumps(self.replies.pop(0)).encode() + b"\n")

    def readline(self):
        return self.lines.get()

    def flush(self): pass
    def close(self): pass
    def wait(self, timeout=None): return 0
    def terminate(self): pass


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        env = patch.dict(os.environ, {"JOB_DATA_DIR": tmp.name, "JOB_PRIVATE_DIR": tmp.name + "/private"})
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(linkedin.set_backend, "guest")
        self.addCleanup(la.reset)
        self.addCleanup(linkedin._APPLY.clear)
        linkedin.set_backend("account")
        self.pauses = []

    def helper(self, *replies):
        self.proc = Proc(replies)
        la._client = la.Account(spawn=lambda _b: self.proc, sleep=self.pauses.append, pause=lambda: 20)


class Reading(Base):
    def test_search_builds_the_place_into_the_words_and_escapes_cards(self):
        self.helper(OK)
        with patch("sources.base.http_get", side_effect=AssertionError("guest request")):
            rows = linkedin.search({"keywords": "hse"}, 3)
        self.assertEqual(self.proc.asked[0]["url"],
                         "https://www.linkedin.com/jobs/search-results/?keywords=hse+jobs+in+Western+Australia&f_TPR=r259200")
        self.assertEqual((rows[0]["id"], rows[0]["easy_apply"], rows[0]["url"]),
                         ("4507562742", True, "https://www.linkedin.com/jobs/view/4507562742/"))
        self.assertTrue(rows[0]["listed"])
        self.assertEqual(la.place("Adelaide, South Australia, Australia"), "Adelaide, South Australia")

    def test_results_for_another_place_are_not_used(self):
        self.helper(OK | {"where": "Australia"})
        rows = linkedin.search({"keywords": "hse"}, 3)
        self.assertEqual(len(rows), 1)
        self.assertIn("did not apply the place", rows[0]["_error"])
        self.assertEqual(la._done(), {})

    def test_first_refusal_stops_the_day_and_is_not_retried(self):
        self.helper({"blocked": True, "reason": "HTTP 429"})
        first = linkedin.search({"keywords": "hse"}, 3)[0]["_error"]
        second = linkedin.search({"keywords": "gis"}, 3)[0]["_error"]
        self.assertEqual(len([a for a in self.proc.asked if a["cmd"] != "close"]), 1)
        for error in (first, second):
            self.assertRegex(error, discover.BLOCKED_ERROR)
            self.assertNotRegex(error, discover.TRANSIENT)
        self.helper(OK)                                          # another process, the same day
        self.assertIn("_error", linkedin.search({"keywords": "gis"}, 3)[0])
        self.assertEqual(self.proc.asked, [])

    def test_a_closed_session_says_what_to_do_and_a_new_login_clears_only_that(self):
        self.helper({"blocked": True, "reason": la.LOGGED_OUT})
        self.assertIn("job linkedin login", linkedin.search({"keywords": "hse"}, 3)[0]["_error"])
        board_budget.clear_block("linkedin", la.LOGGED_OUT)
        self.assertIsNone(board_budget.status("linkedin")["block"])
        board_budget.record_block("linkedin", "account", "HTTP 429")
        board_budget.clear_block("linkedin", la.LOGGED_OUT)
        self.assertEqual(board_budget.status("linkedin")["block"]["reason"], "HTTP 429")

    def test_daily_allowance_belongs_to_the_account(self):
        self.helper(*[OK] * 12)
        for n in range(12):
            self.assertEqual(len(linkedin.search({"keywords": f"word {n}"}, 3)), 1)
        self.assertRegex(linkedin.search({"keywords": "one more"}, 3)[0]["_error"], discover.DEFERRED)
        self.assertEqual(self.pauses, [20] * 11)
        self.assertEqual(board_budget.status("linkedin")["people"], {"account": {"searches": 12, "ads": 0}})

    def test_ad_text_and_route_come_from_one_page(self):
        self.helper(AD)
        with patch("sources.base.http_get", side_effect=AssertionError("guest request")):
            self.assertIn("Duties here", linkedin.detail("4507562742"))
            self.assertEqual(linkedin.route("4507562742"), ("external", ""))
            self.assertIsNone(linkedin.route("4507562743"))
        self.helper(AD | {"state": "closed"})
        self.assertEqual(linkedin.detail("4507562744"), "")

    def test_unread_ads_say_each_reason_once(self):
        self.helper({"error": "page did not load"}, {"error": "page did not load"})
        with redirect_stderr(io.StringIO()) as log:
            self.assertEqual([linkedin.detail("4507562742"), linkedin.detail("4507562743")], ["", ""])
        self.assertEqual(log.getvalue().count("page did not load"), 1)

    def test_searches_left_out_go_first_the_next_day(self):
        items = [{"platform": "linkedin", "keywords": "a"}, {"platform": "seek", "keywords": "s"},
                 {"platform": "linkedin", "keywords": "b"}, {"platform": "linkedin", "keywords": "c"}]
        la._mark_done(items[0])
        self.assertEqual([i["keywords"] for i in la.pending_first(items, lambda i: i)], ["b", "s", "c", "a"])


class Policy(Base):
    def effective(self, config, signed):
        slug = self.dir / "candidates/ana"
        slug.mkdir(parents=True, exist_ok=True)
        (slug / "methods.json").write_text(json.dumps(config))
        with patch("gates.valid_approval", side_effect=lambda _s, t, **_k: (signed and t == "riesgo-linkedin-account", "")):
            return methods.linkedin_backend("ana"), "linkedin" in methods.read_disabled("ana")

    def test_needs_both_the_choice_and_the_persons_approval(self):
        chosen = {"linkedin": {"read": "account"}}
        self.assertEqual(self.effective({}, True), ("guest", False))
        self.assertEqual(self.effective(chosen, False), ("guest", True))          # chosen but not approved: nothing is read
        self.assertEqual(self.effective(chosen, True), ("account", False))

    def test_discovery_reads_one_page_per_search(self):
        slug = self.dir / "candidates/ana"
        slug.mkdir(parents=True)
        (slug / "targets.json").write_text(json.dumps({"tracks": [{"id": "t", "searches": [
            {"platform": "linkedin", "keywords": "hse", "max_pages": 3}]}]}))
        ads = [CARD | {"id": str(4507562700 + n)} for n in range(25)]
        self.helper(OK | {"ads": ads})
        with patch("methods.linkedin_backend", return_value="account"), patch("discover.time.sleep"):
            found = discover.discover("ana", 3, dry=True)
        self.assertEqual((len(found["new_jobs"]), found["searches"][0]["pages_read"], found["errors"]), (25, 1, []))

    def test_sweep_asks_about_few_old_ads_and_never_with_the_account(self):
        ads = [{"key": f"linkedin:{n}", "status": "prepared", "date": tracker.date.today().isoformat(), "title": "x"} for n in range(30)]
        backends = []
        with patch("tracker.load", return_value=ads), patch("methods.linkedin_backend", return_value="account"), \
                patch("methods.seek_backend", return_value="search"), patch("time.sleep"), \
                patch("discover.alive", side_effect=lambda _k: (backends.append(linkedin.backend()), (None, None))[1]) as alive:
            self.assertEqual(tracker.sweep("ana"), [])
            first = {c.args[0] for c in alive.call_args_list}
            tracker.sweep("ana")
        self.assertEqual((len(first), alive.call_count, set(backends)), (10, 20, {"guest"}))
        self.assertFalse(first & {c.args[0] for c in alive.call_args_list[10:]})


class Helper(unittest.TestCase):
    def test_node_side(self):
        subprocess.run(["node", "--test", str(ROOT / "tests/linkedin_read_driver.cjs")], check=True, timeout=60, capture_output=True)

    def test_it_only_reads_and_does_not_hide(self):
        code = "\n".join(line for line in (ROOT / "apply/linkedin_read.js").read_text(encoding="utf-8").splitlines()
                         if not line.lstrip().startswith("//"))
        for word in (".click(", ".fill(", ".type(", ".press(", "fetch(", "userAgent", "stealth", "ignoreDefaultArgs", "proxy", "voyager"):
            self.assertNotIn(word, code)


if __name__ == "__main__":
    unittest.main()
