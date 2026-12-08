"""The panel's Improve profile tab: GET /api/gaps (computed when the tab opens, cached per candidate, days and day) and the page's
rendering (labels in both languages, every string from an ad escaped, links that open safely). Nothing here touches the network."""
import datetime
import json
import re
import shutil
import subprocess
import sys
import types
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_panel_v3 import PanelBase, Server  # noqa: E402

PAGE = Path(__file__).resolve().parent.parent / "templates" / "panel.html"
NODE = shutil.which("node")
RESULT = {"days": 30, "track": None, "category": None, "ads": 12, "near_misses": 2, "have_it": [], "gaps": [], "covered": [],
          "by_category": {"licence": {"have_it": [], "gaps": [{"term": "White Card", "id": "white-card", "category": "licence", "ads": 5,
                                                              "required": 3, "pct": 42, "examples": ["Site Admin"]}]}},
          "employer_arranged": [], "unclassified": []}


class GapsApiTests(PanelBase):
    def setUp(self):
        super().setUp()
        self.g = types.SimpleNamespace(gaps=unittest.mock.Mock(side_effect=lambda slug, days=30, *a: dict(RESULT, days=days)))
        p = unittest.mock.patch.dict(sys.modules, {"gaps": self.g})
        p.start(); self.addCleanup(p.stop)
        import panel
        self.panel = panel
        panel._GAPS.clear()
        self.addCleanup(panel._GAPS.clear)

    def get(self, path):
        with Server(self.panel, lan=False) as s:
            code, hdr, raw = s.req("GET", path)
        return code, hdr, json.loads(raw)

    def test_returns_the_gaps_as_json_with_30_days_by_default(self):
        code, hdr, out = self.get("/api/gaps?slug=ana&lang=es")
        self.assertEqual(code, 200)
        self.assertIn("application/json", hdr["Content-Type"])
        self.assertEqual((out["ads"], out["days"]), (12, 30))
        self.assertEqual(out["by_category"]["licence"]["gaps"][0]["term"], "White Card")
        self.g.gaps.assert_called_once_with("ana", 30)

    def test_the_result_is_cached_per_candidate_days_and_day_and_refresh_recomputes(self):
        with Server(self.panel, lan=False) as s:
            for _ in range(3):
                s.req("GET", "/api/gaps?slug=ana")
            self.assertEqual(self.g.gaps.call_count, 1)
            s.req("GET", "/api/gaps?slug=ana&lang=en&days=30")          # the language is not part of the key
            self.assertEqual(self.g.gaps.call_count, 1)
            s.req("GET", "/api/gaps?slug=ana&days=7")
            self.assertEqual(self.g.gaps.call_count, 2)
            s.req("GET", "/api/gaps?slug=ana&refresh=1")
            self.assertEqual(self.g.gaps.call_count, 3)
        tomorrow = (datetime.date.today() + datetime.timedelta(days=1)).isoformat()
        with unittest.mock.patch.object(self.panel, "date", types.SimpleNamespace(today=lambda: datetime.date.fromisoformat(tomorrow))):
            self.panel.gaps_get("ana", {})
        self.assertEqual(self.g.gaps.call_count, 4)                      # a new day computes again...
        self.assertEqual({k[2] for k in self.panel._GAPS}, {tomorrow})    # ...and yesterday's entries are dropped

    def test_it_is_computed_only_when_asked_never_with_the_board(self):
        with Server(self.panel, lan=False) as s:
            self.assertEqual(s.req("GET", "/?slug=ana")[0], 200)
            self.assertEqual(s.req("GET", "/api/data?slug=ana")[0], 200)
            self.assertEqual(s.req("GET", "/api/profile?slug=ana")[0], 200)
        self.g.gaps.assert_not_called()

    def test_bad_days_and_failures_are_json_not_a_stack_trace(self):
        for bad in ("0", "-3", "abc", "9999"):
            code, _, out = self.get(f"/api/gaps?slug=ana&days={bad}")
            self.assertEqual((code, out["ok"]), (400, False), bad)
        self.g.gaps.assert_not_called()
        self.g.gaps.side_effect = RuntimeError("boom /secret/path")
        code, _, out = self.get("/api/gaps?slug=ana")
        self.assertEqual((code, out["ok"]), (500, False))
        self.assertNotIn("secret", json.dumps(out))
        self.g.gaps.side_effect = None
        self.g.gaps.return_value = dict(RESULT)
        self.assertEqual(self.get("/api/gaps?slug=ana")[0], 200)         # a failure was not cached

    def test_unknown_candidate_and_the_documentation(self):
        with Server(self.panel, lan=False) as s:
            self.assertEqual(s.req("GET", "/api/gaps?slug=nobody")[0], 404)
        self.assertIn("/api/gaps", self.panel.__doc__)


class GapsApiRealTests(PanelBase):
    def test_a_candidate_without_ads_gets_an_empty_but_complete_answer(self):
        import panel
        panel._GAPS.clear(); self.addCleanup(panel._GAPS.clear)
        with Server(panel, lan=False) as s:
            code, _, raw = s.req("GET", "/api/gaps?slug=ana")
        out = json.loads(raw)
        self.assertEqual((code, out["ads"]), (200, 0))
        for k in ("by_category", "employer_arranged", "unclassified", "days"):
            self.assertIn(k, out)


@unittest.skipUnless(NODE, "node is not installed")
class ImproveViewTests(unittest.TestCase):
    src = PAGE.read_text(encoding="utf-8")

    def tr(self):
        block = re.search(r"const TR = (\{.*?\n\});", self.src, re.S).group(1)
        out = subprocess.run([NODE, "-"], input="const TR = " + block + "; console.log(JSON.stringify(TR));", capture_output=True,
                             text=True, encoding="utf-8")
        self.assertEqual(out.returncode, 0, out.stderr)
        return json.loads(out.stdout)

    def test_the_tab_the_shortcut_and_the_labels_exist_in_both_languages(self):
        self.assertIn('data-view="improve"', self.src)
        self.assertIn('"#mejorar": "improve"', self.src)
        self.assertIn("/api/gaps?slug=", self.src)
        self.assertIn("async function improveView", self.src)
        self.assertIn('m: "improve"', self.src)
        tr = self.tr()
        self.assertEqual(tr["tab.improve"], ["Improve profile", "Mejorar perfil"])
        keys = [k for k in tr if k.startswith("imp.")]
        self.assertGreater(len(keys), 25)
        for k in keys:
            self.assertTrue(all(isinstance(x, str) and x.strip() for x in tr[k]), k)
        for c in ("licence", "certificate", "check", "membership", "tool", "knowledge"):
            self.assertIn("imp.cat." + c, tr)
        self.assertIn("job-improve", tr["imp.next"][0])
        self.assertIn("hasta que sea verdad", tr["imp.truth"][1])
        self.assertIn("until it is true", tr["imp.truth"][0])
        for text in (v for k in keys for v in tr[k]):                  # the person's rule: no visa wording on the page
            self.assertNotRegex(text.lower(), r"\bvisas?\b|sponsor")

    def run_view(self, body: str):
        code = re.search(r"const IMP_SHOWN.*?(?=async function improveView)", self.src, re.S).group()
        esc = re.search(r"const esc = .*", self.src).group()
        js = f"""{esc}
const t = (k, v) => k + (v ? JSON.stringify(v) : ""), tn = (k, n) => k + "#" + n;
{code}
{body}"""
        out = subprocess.run([NODE, "-"], input=js, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(out.returncode, 0, out.stderr)
        return out.stdout

    def test_every_string_from_an_ad_is_escaped_and_links_open_safely(self):
        html = self.run_view("""
const evil = '<img src=x onerror=alert(1)>"\\'';
const row = (o) => Object.assign({term: evil, ads: 5, pct: 3, required: 2, examples: [evil, evil, "third"], how: evil, duration: evil, cost_aud: evil}, o);
console.log(impList("T", "N", [row({url: "https://example.org/x?a=1&b=\\"2"}), row({url: "javascript:alert(1)"}), row({url: "http://insecure.example"}), row({how: ""})]));""")
        self.assertNotIn("<img", html)
        self.assertNotIn("onerror=alert(1)>", html)
        self.assertIn("&lt;img src=x onerror=alert(1)&gt;", html)
        self.assertEqual(html.count('target="_blank" rel="noopener"'), 1)       # https only; javascript: and http: get no link
        self.assertIn('href="https://example.org/x?a=1&amp;b=&quot;2"', html)
        self.assertNotIn("javascript:", html)
        self.assertNotIn("third", html)                                       # at most two example titles

    def test_long_lists_fold_after_ten_rows(self):
        html = self.run_view("""
const rows = Array.from({length: 13}, (_, i) => ({term: "Item" + i, ads: 3, pct: 1, required: 0, examples: []}));
console.log(impList("T", "N", rows)); console.log(impList("T", "N", []) === "");""")
        self.assertIn("<details", html)
        self.assertIn("imp.more#3", html)
        self.assertEqual(html.count("<tr><td><b>"), 13)
        self.assertTrue(html.strip().endswith("true"))


if __name__ == "__main__":
    unittest.main()
