"""The panel's shared filter engine (run in node, no browser), its Spanish/English dictionary, and the codes the server sends so the page can word them.
Nothing here touches the network."""
import json
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(ROOT / "scripts"))
from test_employer_facts import EBase  # noqa: E402
from test_panel_v3 import PanelBase  # noqa: E402

PAGE = ROOT / "templates" / "panel.html"
NODE = shutil.which("node")


def page() -> str:
    return PAGE.read_text(encoding="utf-8")


def script() -> str:
    return re.search(r"<script>(.*)</script>", page(), re.S).group(1)


def node(js: str):
    # the script goes through stdin: Windows caps a command line at 32,767 characters
    out = subprocess.run([NODE, "-"], input=js, capture_output=True, text=True, encoding="utf-8")
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def engine_js() -> str:
    return re.search(r"/\* @engine-begin \*/(.*?)/\* @engine-end \*/", page(), re.S).group(1)


ENTS = """
const J = (fit, track, city, seen) => ({fit, platform: "seek", track, city, seen: seen || "2026-12-01", title: "T" + fit, url: "u" + fit});
const E = (company, o) => Object.assign({company, key: company + "|x", city: "Perth", size: "probably-small", hiring: "", industry: "Mining", sponsor: "", sponsor_lists: [],
  agency: false, fav: false, jobs: []}, o);
const ents = [
  E("A", {size: "under-100", sponsor: "exact", sponsor_lists: ["active 2025"], jobs: [J(80, "gis"), J(70, "gis")]}),
  E("B", {size: "probably-small", jobs: [J(90, "gis")]}),
  E("C", {city: "Adelaide", size: "large", sponsor: "likely", sponsor_lists: ["2023 list"], jobs: [J(60, "software", "Adelaide")]}),
  E("D", {size: "medium", sponsor: "possible", jobs: [J(50, "gis", "Perth", "2026-10-01"), J(90, "software", "Adelaide")]}),
  E("Hays", {size: "agency", agency: true, jobs: [J(95, "gis")]}),
];
const ctx = {view: "companies", withEmp: true, withSp: true, applied: new Set(), norm: s => String(s).toLowerCase(), now: new Date("2026-12-07T12:00:00")};
const names = (F, c) => applyFilters(ents, Object.assign(F0(), F), c || ctx).map(r => r.e.company).sort().join("");
"""


class LocalDayTests(unittest.TestCase):
    def test_days_are_never_taken_from_the_utc_date(self):
        # In Perth the UTC date is yesterday until 08:00: the day selector then hid yesterday's jobs.
        self.assertNotRegex(script(), r"toISOString\(\)\.slice\(0, ?10\)")

    @unittest.skipUnless(NODE, "node is not installed")
    def test_local_day_just_after_midnight_in_perth(self):
        helper = re.search(r"^const localIso = .*$", script(), re.M).group(0)
        js = 'process.env.TZ = "Australia/Perth";\n' + helper + '\nconsole.log(JSON.stringify(localIso(new Date("2027-01-01T16:17:00Z"))));'
        self.assertEqual(node(js), "2027-01-02")


@unittest.skipUnless(NODE, "node is not installed")
class FilterEngineTests(unittest.TestCase):
    def run_js(self, body: str):
        return node(engine_js() + ENTS + body)

    def test_default_hides_agencies_and_every_city_is_in(self):
        out = self.run_js("console.log(JSON.stringify({d: names({}), all: names({agencies: 'all'}), only: names({agencies: 'only'})}))")
        self.assertEqual(out, {"d": "ABCD", "all": "ABCDHays", "only": "Hays"})

    def test_several_cities_are_an_or_and_a_row_keeps_only_the_ads_of_those_cities(self):
        out = self.run_js("""
const perth = applyFilters(ents, Object.assign(F0(), {cities: ["Perth"]}), ctx), both = applyFilters(ents, Object.assign(F0(), {cities: ["Perth", "Adelaide"]}), ctx);
const d = perth.find(r => r.e.company === "D");
console.log(JSON.stringify({perth: perth.map(r => r.e.company).sort().join(""), both: both.map(r => r.e.company).sort().join(""),
  dAds: d.ads, dBest: d.best, dCities: d.cities, bothD: both.find(r => r.e.company === "D").ads}))""")
        self.assertEqual(out, {"perth": "ABD", "both": "ABCD", "dAds": 1, "dBest": 50, "dCities": ["Perth"], "bothD": 2})

    def test_several_sizes_are_an_or(self):
        out = self.run_js("""console.log(JSON.stringify({sl: names({sizes: ["small", "large"]}), ml: names({sizes: ["medium", "large"]}),
  small: names({sizes: ["small"]}), g: names({sizes: ["government"]}), a100: names({sizes: ["100-249"]})}))""")
        self.assertEqual(out, {"sl": "ABC", "ml": "CD", "small": "AB", "g": "", "a100": ""})

    def test_sponsor_exact_or_likely_possible_on_request_and_the_active_list(self):
        out = self.run_js("""console.log(JSON.stringify({sp: names({sponsor: true}), poss: names({sponsor: true, spPossible: true}),
  active: names({sponsor: true, spActive: true}), orphan: names({spPossible: true}),
  noData: names({sponsor: true}, Object.assign({}, ctx, {withSp: false}))}))""")
        self.assertEqual(out, {"sp": "AC", "poss": "ACD", "active": "A", "orphan": "ABCD", "noData": "ABCD"})

    def test_sponsor_size_track_and_top_n_together(self):
        out = self.run_js("""
const many = [];
for (let i = 0; i < 15; i++) many.push(E("N" + i, {size: i % 2 ? "large" : "under-100", sponsor: i % 3 ? "" : "exact", jobs: [J(50 + i * 3, i < 10 ? "gis" : "software")]}));
const f = (o) => applyFilters(many, Object.assign(F0(), o), ctx).map(r => r.e.company);
const base = {sponsor: true, sizes: ["small"], tracks: ["gis"]};
console.log(JSON.stringify({both: f(base).sort(), top1: f(Object.assign({top: 1}, base)), top10all: f({top: 10}).length, top10min: Math.min(...applyFilters(many, Object.assign(F0(), {top: 10}), ctx).map(r => r.priority)),
  restMax: Math.max(...applyFilters(many, F0(), ctx).filter(r => !f({top: 10}).includes(r.e.company)).map(r => r.priority)),
  large: countWith(many, Object.assign(F0(), {sponsor: true, tracks: ["gis"]}), ctx, {sizes: ["large"]}),
  allTop: f({top: 10, sizes: ["large"]}).length}))""")
        self.assertEqual(out["both"], ["N0", "N6"])
        self.assertEqual(out["top1"], ["N6"])                                      # Top N is applied after the other filters, by priority
        self.assertEqual(out["top10all"], 10)
        self.assertGreaterEqual(out["top10min"], out["restMax"])                    # nobody left out beats anybody kept
        self.assertEqual(out["large"], 2)                                          # sponsored, gis, large: N3 and N9
        self.assertEqual(out["allTop"], 7)                                         # only 7 large companies: Top 10 cannot add more

    def test_counts_per_option_follow_the_other_active_filters(self):
        out = self.run_js("""
const F = Object.assign(F0(), {cities: ["Perth"], tracks: ["gis"]});
const sizes = {}; for (const [k] of SIZE_GROUPS) sizes[k] = countWith(ents, F, ctx, {sizes: [k]});
console.log(JSON.stringify({sizes, tracksSoftware: countWith(ents, F, ctx, {tracks: ["software"]}), cityAdelaide: countWith(ents, F, ctx, {cities: ["Adelaide"]}),
  cityAll: countWith(ents, F, ctx, {cities: []}), sp: countWith(ents, F, ctx, {sponsor: true}), now: applyFilters(ents, F, ctx).length}))""")
        self.assertEqual(out["sizes"], {"small": 2, "100-249": 0, "medium": 1, "large": 0, "government": 0})
        self.assertEqual(out["tracksSoftware"], 0)                                 # D's software ad is in Adelaide: Perth + software leaves nothing
        self.assertEqual(out["cityAdelaide"], 0)                                   # Adelaide + gis: C and D have only software ads there
        self.assertEqual(out["cityAll"], 3)
        self.assertEqual(out["sp"], 1)
        self.assertEqual(out["now"], 3)

    def test_score_age_source_applied_and_priority_narrow_or_drop(self):
        out = self.run_js("""
const ap = Object.assign({}, ctx, {applied: new Set(["b"])});
const a = applyFilters(ents, Object.assign(F0(), {minScore: 75}), ctx).find(r => r.e.company === "A");
console.log(JSON.stringify({minScoreAds: a.ads, minScoreNames: names({minScore: 75}), age7: names({age: 7}), age60: names({age: 60}),
  src: names({sources: ["linkedin"]}), srcSeek: names({sources: ["seek", "linkedin"]}), no: names({applied: "no"}, ap), yes: names({applied: "yes"}, ap),
  prio: names({prio: 70}), fav: names({fav: true}), inds: names({industries: ["Manufacturing"]}), hire: names({hire: true}), q: names({}, Object.assign({}, ctx, {q: "t60"}))}))""")
        self.assertEqual((out["minScoreAds"], out["minScoreNames"]), (1, "ABD"))      # A keeps its 80 ad only; C (60) goes
        self.assertEqual(out["age7"], "ABCD")                                         # D keeps its recent ad
        self.assertEqual(out["age60"], "ABCD")
        self.assertEqual((out["src"], out["srcSeek"]), ("", "ABCD"))
        self.assertEqual((out["no"], out["yes"]), ("ACD", "B"))
        self.assertEqual(out["fav"], "")
        self.assertEqual((out["inds"], out["hire"]), ("", ""))
        self.assertEqual(out["q"], "C")

    def test_visits_rows_need_coordinates_and_stages_and_a_changed_row_stays(self):
        out = self.run_js("""
const v = ents.map((e, i) => Object.assign({}, e, {place: i < 2 ? {lat: -31.9, lon: 115.8} : null, visit: {stage: i === 0 ? "visited" : "todo"}}));
const c = Object.assign({}, ctx, {view: "visits"});
const n = (F, cc) => applyFilters(v, Object.assign(F0(), F), cc || c).map(r => r.e.company).sort().join("");
console.log(JSON.stringify({coords: n({coords: true}), stage: n({stages: ["visited"]}), pinned: n({stages: ["visited"]}, Object.assign({}, c, {pin: "B|x"})), both: n({stages: ["todo"], coords: true})}))""")
        self.assertEqual(out, {"coords": "AB", "stage": "A", "pinned": "AB", "both": "B"})

    def test_cleanF_repairs_whatever_was_saved(self):
        out = self.run_js("""console.log(JSON.stringify([cleanF(null), cleanF({top: 7, age: 3, prio: 500, minScore: -4, sizes: "x", cities: ["Perth", 4], agencies: "zzz", spPossible: true, applied: "maybe"}),
  cleanF({sponsor: true, spPossible: true, top: 20})]))""")
        default, bad, keep = out
        self.assertEqual((default["agencies"], default["cities"], default["top"]), ("hide", [], 0))
        self.assertEqual((bad["top"], bad["age"], bad["prio"], bad["minScore"], bad["sizes"], bad["cities"], bad["agencies"], bad["spPossible"], bad["applied"]),
                         (0, 0, 100, 0, [], ["Perth"], "hide", False, ""))          # a sponsor sub-option without the sponsor filter is dropped
        self.assertEqual((keep["spPossible"], keep["top"]), (True, 20))

    def test_the_small_first_rank_and_size_groups_match_python(self):
        import visits
        cases = [{"size": s, "hiring": h, "agency": a} for s in ("under-100", "probably-small", "100-249", "medium", "large", "government", "agency")
                 for h in ("high", "medium", "") for a in (False, True)]
        out = node(engine_js() + f"const cases = {json.dumps(cases)};" + "console.log(JSON.stringify({rank: cases.map(vSmallRank), small: cases.map(c => sizeGroupOk(c, 'small'))}))")
        self.assertEqual(out["rank"], [visits.small_first_rank(c) for c in cases])
        self.assertEqual(out["small"], [c["size"] in ("under-100", "probably-small") for c in cases])


@unittest.skipUnless(NODE, "node is not installed")
class CompaniesViewTests(unittest.TestCase):
    def test_no_ad_favourites_appear_last_only_with_favourites_and_match_search(self):
        company_js = script().split("const FILLER =", 1)[1].split("/* ---------- visits:", 1)[0]
        out = node(engine_js() + ENTS + "const FILLER =" + company_js + """
const cbody = {}, $ = () => cbody;
const t = (k, args) => k === "flex.summary" ? args.options : k;
const tn = k => k, esc = String, fmt = String, scoreCls = () => "";
const icon = {star: "", ext: ""};
const F = F0(), FS = () => F, S = {csort: "name", climit: 60, q: ""};
const fctx = () => ({...ctx, q: S.q, withEmp: false, withSp: false});
const favorite = (name, note) => ({name, note, cols: {todo: 1, sent: 0, interview: 0, offer: 0, closed: 0}, follow_up: 1});
const D = {companies: [E("Zeta Pty Ltd", {fav: true, jobs: [J(80, "gis")],
  flex: {policy: true, options: ["hours", "remote"]}})],
  favorites: [favorite("Alpha", "Check next week"), favorite("Zeta", "")]};
let count;
const fbarPaint = (_, n) => { count = n; };
const paint = (fav, q = "") => {
  F.fav = fav; S.q = q; companiesPaint();
  return {html: cbody.innerHTML, count};
};
console.log(JSON.stringify({off: paint(false), on: paint(true), match: paint(true, " NEXT "), miss: paint(true, "missing")}));
""")
        off, on, match, miss = (out[k] for k in ("off", "on", "match", "miss"))
        self.assertNotIn("<b>Alpha</b>", off["html"])
        self.assertIn('data-favnote="Zeta"', off["html"])
        self.assertIn('title="flex.policy.yes">flex.hours, flex.remote</small>', off["html"])
        self.assertLess(on["html"].index("<b>Zeta Pty Ltd</b>"), on["html"].index("<b>Alpha</b>"))
        self.assertNotIn("<b>Zeta</b>", on["html"])
        self.assertIn("fav.noads", match["html"])
        self.assertIn('<td class="r">—</td>' * 4, match["html"])
        self.assertIn('data-favboard="Alpha"', match["html"])
        self.assertIn("co.empty", miss["html"])
        self.assertEqual([case["count"] for case in (off, on, match, miss)], [1, 2, 1, 0])


class DictionaryTests(unittest.TestCase):
    @staticmethod
    def tr():
        src = page()
        block = re.search(r"const TR = (\{.*?\n\});", src, re.S).group(1)
        return node("const TR = " + block + "; console.log(JSON.stringify(TR));") if NODE else {}

    @unittest.skipUnless(NODE, "node is not installed")
    def test_the_script_is_valid_javascript(self):
        p = subprocess.run([NODE, "--check", "-"], input=script(), capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(p.returncode, 0, p.stderr)

    @unittest.skipUnless(NODE, "node is not installed")
    def test_every_key_the_page_uses_exists_in_spanish_and_english(self):
        tr = self.tr()
        src = page()
        used = set(re.findall(r"""\b(?:t|te)\("([^"]+)\"""", src)) | set(re.findall(r'data-i18n="([^"]+)"', src))
        for attrs in re.findall(r'data-i18n-attr="([^"]+)"', src):
            used |= {part.split(":", 1)[1] for part in attrs.split(";") if ":" in part}
        plural = set(re.findall(r"""\b(?:tn|ten)\("([^"]+)\"""", src))
        prefixes = set(re.findall(r"""\bt\("([^"]+\.)"\s*\+""", src))
        missing = sorted(k for k in used if not k.endswith(".") and k not in tr)
        missing += sorted(f"{k}{s}" for k in plural for s in (".one", ".other") if f"{k}{s}" not in tr)
        missing += sorted(p for p in prefixes if not any(k.startswith(p) for k in tr))
        self.assertEqual(missing, [])
        self.assertGreater(len(used), 300)

    @unittest.skipUnless(NODE, "node is not installed")
    def test_both_languages_are_filled_and_use_the_same_placeholders(self):
        holes, mismatched = [], []
        for key, pair in self.tr().items():
            self.assertEqual(len(pair), 2, key)
            if not all(isinstance(x, str) for x in pair) or (not pair[0].strip() and not pair[1].strip() and pair[0] != pair[1]):
                holes.append(key)
            if sorted(re.findall(r"\{(\w+)\}", pair[0])) != sorted(re.findall(r"\{(\w+)\}", pair[1])):
                mismatched.append(key)
        self.assertEqual((holes, mismatched), ([], []))

    @unittest.skipUnless(NODE, "node is not installed")
    def test_the_translation_function_is_not_shadowed_and_the_choice_is_saved(self):
        src = script()
        self.assertNotRegex(src, r"\bt\s*=>")                                        # an arrow parameter named t would hide t()
        self.assertNotRegex(src, r"\((?:[^()]*,\s*)?t\)\s*=>")
        for needle in ('localStorage.setItem(LANG_KEY, l)', 'data-lang="es"', 'data-lang="en"'):
            self.assertIn(needle, src + page())

    @unittest.skipUnless(NODE, "node is not installed")
    def test_english_default_and_saved_choice(self):
        language = re.search(r"const LANG_KEY .*?(?=let LANG)", script(), re.S).group()
        result = node("""
            const navigator = {language: "es-AU"};
            let saved;
            const localStorage = {getItem: () => saved};
        """ + language + """
            const choices = [null, "es", "en", "fr"].map(value => { saved = value; return pickLang(); });
            localStorage.getItem = () => { throw Error("Storage unavailable"); };
            console.log(JSON.stringify([...choices, pickLang()]));
        """)
        self.assertEqual(result, ["en", "es", "en", "en", "en"])


class PayloadCodeTests(PanelBase):
    def test_state_comes_with_a_code_and_the_values_to_put_in_the_sentence(self):
        import status
        s = status.work_state("ana", [], [], [], None, [])
        self.assertEqual((s["code"], s["label"]), ("uptodate", "Up to date"))
        s = status.work_state("ana", ["master-docs"], [], [], None, [])
        self.assertEqual((s["code"], s["args"]), ("approval", {"slug": "ana", "gid": "master-docs"}))
        self.assertEqual(status.work_state("ana", [], ["go-live"], [], None, [])["code"], "broken")
        q = status.work_state("ana", [], [], ["a", "b"], None, [])
        self.assertEqual((q["code"], q["args"]["n"]), ("questions", 2))
        self.assertTrue(q["why"] and q["action"])                                    # the English sentences stay, for old clients

    def test_funnel_and_calibration_carry_codes(self):
        import panel
        from tracker import load
        self.track("seek:1", status="applied")
        f = panel.funnel("ana", load("ana"))
        self.assertEqual(f["stage_codes"], ["prepared", "applied", "interview", "offer"])
        info = panel.calibration_hint_info({
            "by_fit": {"60-79": {"answered": 6, "interviews": 2}, "20-39": {"answered": 6, "interviews": 2}},
            "by_track": {"water": {"answered": 6, "interviews": 4}, "gis": {"answered": 6, "interviews": 0}},
            "by_platform": {"seek": {"answered": 12, "interviews": 4}}})
        self.assertEqual((info["kind"], info["key"]), ("track", "water"))
        self.assertTrue(0 <= info["lo"] < info["hi"] <= 100)
        self.assertIsNone(panel.calibration_hint_info({"by_fit": {}, "by_track": {}, "by_platform": {}}))
        self.assertIn("water", panel.calibration_hint({
            "by_fit": {"60-79": {"answered": 6, "interviews": 2}, "20-39": {"answered": 6, "interviews": 2}},
            "by_track": {"water": {"answered": 6, "interviews": 4}, "gis": {"answered": 6, "interviews": 0}},
            "by_platform": {"seek": {"answered": 12, "interviews": 4}}}))

    def test_each_ad_in_the_board_data_names_its_city(self):
        import panel
        self.track("seek:1", status="prepared", location="Perth WA")
        apps = panel.data("ana")["apps"]
        self.assertEqual(apps[0]["city"], "Perth")
        self.assertIn("sponsor_lists", apps[0])

    def test_the_profile_is_worded_in_the_asked_language_and_english_is_unchanged(self):
        import candidate_profile
        en = candidate_profile.profile("ana")
        es = candidate_profile.profile("ana", "es")
        self.assertEqual(set(en), set(es))
        en_text = json.dumps(en["checklist"], ensure_ascii=False)
        es_text = json.dumps(es["checklist"], ensure_ascii=False)
        self.assertNotEqual(en_text, es_text)
        self.assertEqual(json.dumps(candidate_profile.profile("ana", "en")["checklist"], ensure_ascii=False), en_text)
        self.assertEqual([c["status"] for c in en["checklist"]], [c["status"] for c in es["checklist"]])      # statuses are codes, the same in both


class CompaniesPayloadTests(EBase):
    def test_companies_carry_their_cities_and_each_ad_its_own(self):
        import panel
        self.fill()
        got = {g["company"]: g for g in panel.companies("ana")}
        g = got["Tiny Tools"]
        self.assertTrue(all("city" in j for j in g["jobs"]))
        self.assertIsInstance(g["cities"], list)
        self.assertIn("sponsor_lists", g)
        self.assertIn(g["size"], ("under-100", "probably-small"))                  # codes, not labels: the page words them


class LoginPageTests(unittest.TestCase):
    def test_the_login_page_has_no_script_and_follows_the_language(self):
        import panel
        es = panel.login_page("", "es-CL,es;q=0.9").decode()
        en = panel.login_page("", "en-US").decode()
        self.assertIn('lang="es"', es)
        self.assertIn("Contraseña", es)
        self.assertIn("Password", en)
        self.assertNotIn("Contraseña", en)
        for page_ in (es, en):
            self.assertNotIn("<script", page_)
        self.assertIn("Entrar", panel.login_page("", "en", lang="es").decode())             # ?lang= beats the browser
        self.assertIn("no es correcta", panel.login_page("That password is not right.", "es").decode())
        self.assertIn("not right", panel.login_page("That password is not right.", "en").decode())


if __name__ == "__main__":
    unittest.main()
