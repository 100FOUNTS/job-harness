"""Employer facts in the panel (Companies, Visits), the visits sort, the daily package line and `employers seen`.
No network: the directory is a tiny gzip written here and the module-level overrides point at temp files."""
import contextlib
import gzip
import io
import json
import re
import shutil
import subprocess
import sys
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_visits import VBase, ROOT  # noqa: E402

sys.path.insert(0, str(ROOT / "scripts"))
import employers  # noqa: E402
import sponsors  # noqa: E402

DIRECTORY = {"version": 1, "employers": {
    "TINY TOOLS PTY LTD": {"name": "Tiny Tools Pty Ltd", "abn": "1", "n": 50, "hires": 20, "industry": "Manufacturing",
                           "occ": {"tech": 60, "prof": 40}},
    "BEACON ENGINEERING PTY LTD": {"name": "Beacon Engineering Pty Ltd", "abn": "2", "n": 110, "hires": 11,
                                   "industry": "Mining", "occ": {"prof": 70, "admin": 20, "tech": 10}},
    "BIG MINING PTY LTD": {"name": "Big Mining Pty Ltd", "abn": "3", "n": 3000, "hires": 600, "industry": "Mining"},
    "MIDDLE WORKS PTY LTD": {"name": "Middle Works Pty Ltd", "abn": "4", "n": 300, "hires": 90, "industry": "Mining"},
}, "groups": {}}


def write_directory(path: Path) -> None:
    with gzip.open(path, "wt", encoding="utf-8") as f:
        json.dump(DIRECTORY, f)


class EBase(VBase):
    def setUp(self):
        super().setUp()
        self.ref = self.tmp / "employers.json.gz"
        write_directory(self.ref)
        self.seen = self.tmp / "seen" / "employers_seen.json"
        for p in (unittest.mock.patch.object(employers, "REFERENCE", self.ref),
                  unittest.mock.patch.object(employers, "SEEN", self.seen)):
            p.start()
            self.addCleanup(p.stop)
        self.clear()
        self.addCleanup(self.clear)

    @staticmethod
    def clear():
        employers.load.cache_clear()
        employers._index.cache_clear()
        employers._facts.cache_clear()
        employers._read_seen.cache_clear()

    def fill(self):
        for company in ("Tiny Tools", "Beacon Engineering", "Big Mining", "Middle Works", "Mystery Cafe",
                        "Shire of Nowhere", "Hays"):
            self.ad(company)

    def companies(self):
        import panel
        return {g["company"]: g for g in panel.companies("ana")}


class TestCompanies(EBase):
    def test_companies_carry_size_hiring_and_top_occupations(self):
        self.fill()
        got = self.companies()
        tiny = got["Tiny Tools"]
        self.assertEqual((tiny["size"], tiny["size_label"], tiny["n"], tiny["hiring"], tiny["hires_rate"]),
                         ("under-100", "Under 100", 50, "high", 40))
        self.assertEqual((tiny["hiring_label"], tiny["industry"]), ("High", "Manufacturing"))
        self.assertEqual(tiny["occ_top"], [{"key": "tech", "pct": 60}, {"key": "prof", "pct": 40}])
        self.assertEqual(got["Beacon Engineering"]["size"], "100-249")
        self.assertEqual(len(got["Beacon Engineering"]["occ_top"]), 3)
        self.assertEqual(got["Middle Works"]["size"], "medium")
        self.assertEqual(got["Big Mining"]["size"], "large")
        self.assertEqual((got["Mystery Cafe"]["size"], got["Mystery Cafe"]["hiring"], got["Mystery Cafe"]["hires_rate"]),
                         ("probably-small", "", None))
        self.assertEqual(got["Shire of Nowhere"]["size"], "government")
        self.assertEqual(got["Hays"]["size"], "agency")
        # every size the panel's filter offers is a value the data can carry
        page = (ROOT / "templates/panel.html").read_text(encoding="utf-8")
        groups = page.split("const SIZE_GROUPS = [")[1].split("];")[0]
        for size in {g["size"] for g in got.values()} - {"under-100", "probably-small", "agency"}:     # agencies have their own filter
            self.assertIn(f'"{size}"', groups)
        self.assertIn('"small"', groups)

    def test_labels_follow_the_candidates_ui_language(self):
        intake = json.loads((self.d / "intake.json").read_text(encoding="utf-8"))
        intake["ui_language"] = "es"
        (self.d / "intake.json").write_text(json.dumps(intake), encoding="utf-8")
        self.fill()
        got = self.companies()
        self.assertEqual((got["Tiny Tools"]["size_label"], got["Tiny Tools"]["hiring_label"]), ("Menos de 100", "Alta"))
        self.assertEqual(got["Mystery Cafe"]["size_label"], "Probablemente pequeña")

    def test_a_missing_directory_degrades_to_nothing(self):
        self.fill()
        with unittest.mock.patch.object(employers, "REFERENCE", self.tmp / "absent.json.gz"):
            self.clear()
            got = self.companies()
            self.assertEqual(len(got), 7)
            for g in got.values():
                self.assertEqual((g["size"], g["size_label"], g["hiring"], g["hires_rate"], g["occ_top"]), ("", "", "", None, []))
            self.assertEqual(employers.line("Tiny Tools", "en"), "")

    def test_lookups_are_cached_per_process(self):
        with unittest.mock.patch.object(employers, "lookup", wraps=employers.lookup) as spy:
            self.clear()
            for _ in range(3):
                employers.facts("Tiny Tools", "en")
            self.assertEqual(spy.call_count, 1)

    def test_sponsor_display_is_untouched(self):
        self.ad("Tiny Tools")
        with unittest.mock.patch("sponsors.lookup", return_value={"match": "exact", "names": ["TINY TOOLS PTY LTD"],
                                                                   "lists": ["accredited 2025-01-15"], "more": 0}):
            g = self.companies()["Tiny Tools"]
        self.assertEqual((g["sponsor"], g["sponsor_name"]), ("exact", "TINY TOOLS PTY LTD"))


class TestVisits(EBase):
    def test_list_json_has_size_and_hiring_and_the_small_sort_puts_small_hirers_first(self):
        self.fill()
        res = self.v.places("ana", "Perth")
        by = {c["company"]: c for c in res["companies"]}
        self.assertEqual((by["Tiny Tools"]["size"], by["Tiny Tools"]["hiring"], by["Tiny Tools"]["hires_rate"]),
                         ("under-100", "high", 40))
        self.assertEqual(by["Mystery Cafe"]["size_label"], "Probably small")
        order = [c["company"] for c in self.v.sort_places(res["companies"], "small")]
        self.assertEqual(order[0], "Tiny Tools")                       # small and hiring a lot
        self.assertEqual(order[1], "Mystery Cafe")                     # small
        self.assertEqual(order[2], "Middle Works")                     # not small, but hires a lot (30%)
        self.assertEqual(order[3], "Beacon Engineering")               # the rest, in the usual order
        self.assertEqual(set(order[-2:]), {"Shire of Nowhere", "Hays"})   # government and agencies last
        # default order is unchanged by the new function
        self.assertEqual(self.v.sort_places(res["companies"], "priority"), res["companies"])

    def test_rank_rule(self):
        r = self.v.small_first_rank
        self.assertEqual([r({"size": s, "hiring": h}) for s, h in (
            ("under-100", "high"), ("probably-small", ""), ("medium", "high"), ("large", "low"), ("government", "high"),
            ("agency", ""))], [0, 1, 2, 3, 4, 4])
        self.assertEqual(r({"size": "probably-small", "hiring": "high", "agency": True}), 4)

    def test_cli_list_json_and_sort(self):
        self.fill()
        for extra, first in (([], None), (["--sort", "small"], "Tiny Tools")):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf), unittest.mock.patch.object(
                    sys, "argv", ["visits.py", "ana", "list", "--city", "Perth", "--json", *extra]):
                self.v.main()
            res = json.loads(buf.getvalue())
            self.assertTrue(all("size" in c and "hiring" in c for c in res["companies"]))
            if first:
                self.assertEqual(res["companies"][0]["company"], first)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_the_panels_javascript_ranks_and_filters_like_python(self):
        page = (ROOT / "templates/panel.html").read_text(encoding="utf-8")
        src = re.search(r"/\* @engine-begin \*/(.*?)/\* @engine-end \*/", page, re.S).group(1)
        cases = [{"size": s, "hiring": h, "agency": a} for s in ("under-100", "probably-small", "100-249", "medium", "large",
                 "government", "agency") for h in ("high", "medium", "") for a in (False, True)]
        js = src + f"const cases = {json.dumps(cases)};" + """
console.log(JSON.stringify({rank: cases.map(vSmallRank), small: cases.map(c => sizeGroupOk(c, "small")),
  medium: cases.map(c => sizeGroupOk(c, "medium")), all: cases.map(c => sizeGroupOk(c, ""))}));"""
        out = json.loads(subprocess.run(["node", "-"], input=js, capture_output=True, text=True, encoding="utf-8", check=True).stdout)
        self.assertEqual(out["rank"], [self.v.small_first_rank(c) for c in cases])
        self.assertEqual(out["small"], [c["size"] in ("under-100", "probably-small") for c in cases])
        self.assertEqual(out["medium"], [c["size"] == "medium" for c in cases])
        self.assertTrue(all(out["all"]))

    def test_the_page_has_the_controls_the_note_and_the_sort(self):
        page = (ROOT / "templates/panel.html").read_text(encoding="utf-8")
        self.assertIn('"sort.small": ["Small, hiring first", "Pequeñas, primero las que contratan"]', page)
        self.assertIn("WGEA 2024-25", page)
        self.assertIn("employers with 100+ staff must report", page)
        for needle in ('"f.hire": ["Hires a lot from outside", "Contratan mucho de afuera"]', "external hires", "${sizeChip(c)}${hireChip(c)}", 'esc(t("co.th.size"))',
                       'esc(t("co.th.hires"))', "const SIZE_GROUPS = ["):
            self.assertIn(needle, page)
        self.assertIn('"f.agency.opt.only"', page)
        self.assertNotIn("Sponsors only", page)                      # not a sort any more: it is a filter


class TestPackageLine(EBase):
    def test_line_in_english_and_spanish(self):
        self.assertEqual(employers.line("Middle Works", "en"), "Medium 250–999 · 30% external hires")
        self.assertEqual(employers.line("Middle Works", "es"), "Mediana 250–999 · 30% contrataciones externas")
        self.assertEqual(employers.line("Mystery Cafe", "es"), "Probablemente pequeña (no reporta a WGEA)")
        self.assertEqual(employers.line("Mystery Cafe", "en"), "Probably small (does not report to WGEA)")
        self.assertEqual(employers.line("Hays", "en"), "Agency")

    def test_notes_and_the_package_files_carry_it_for_the_person_only(self):
        import prepare
        job = {"key": "seek:1", "title": "Analyst", "company": "Middle Works", "platform": "seek", "url": "https://x.test/j"}
        n = prepare.notes_for(job, [], None, "ana")
        self.assertEqual(n["employer"], "Medium 250–999 · 30% external hires")
        pkg = self.tmp / "pkg"
        pkg.mkdir()
        item = {"n": 1, "key": "seek:1", "title": "Analyst", "company": "Middle Works", "url": "https://x.test/j", "fit": 70,
                "dir": "01_Middle", "platform": "seek", "notes": n}
        prepare.write_index(pkg, [item], "ana")
        self.assertIn("**Employer:** Medium 250–999 · 30% external hires", (pkg / "SUMMARY.md").read_text(encoding="utf-8"))
        self.assertIn("Employer: Medium", (pkg / "01_Middle" / "README.md").read_text(encoding="utf-8"))
        self.assertIn("Employer: Medium", (pkg / "index.html").read_text(encoding="utf-8"))

    def test_no_directory_no_line(self):
        with unittest.mock.patch.object(employers, "REFERENCE", self.tmp / "absent.json.gz"):
            self.clear()
            self.assertEqual(employers.line("Middle Works", "en"), "")

    def test_nothing_of_it_reaches_the_documents(self):
        for name in ("scripts/docs.py", "scripts/lint.py", "scripts/answer.py", "scripts/apply.py"):
            self.assertNotIn("employers", (ROOT / name).read_text(encoding="utf-8"), name)


class TestSeen(EBase):
    def test_seen_is_stored_locally_and_lookup_includes_it(self):
        out = employers.mark_seen("Tiny Tools Pty Ltd", "51-200 employees")
        self.assertEqual(out["linkedin_size"], "51-200")
        data = json.loads(self.seen.read_text(encoding="utf-8"))
        self.assertEqual(set(data), {"TINY TOOLS PTY LTD"})
        self.assertEqual(set(data["TINY TOOLS PTY LTD"]), {"linkedin_size", "seen"})
        self.assertEqual(employers.lookup("Tiny Tools Pty Ltd")["linkedin_size"], "51-200")
        self.assertNotIn("linkedin_size", employers.lookup("Beacon Engineering"))
        self.assertEqual(employers.facts("Tiny Tools Pty Ltd")["linkedin_size"], "51-200")
        self.assertTrue(employers.line("Tiny Tools Pty Ltd").endswith("· LinkedIn 51-200"))
        self.assertEqual([p.name for p in self.seen.parent.iterdir()], ["employers_seen.json"])   # no temp file left

    def test_a_second_company_and_a_correction_keep_the_rest(self):
        employers.mark_seen("Alpha", "11-50")
        employers.mark_seen("Beta Pty Ltd", "10,001+")
        employers.mark_seen("Alpha", "51-200")
        data = json.loads(self.seen.read_text(encoding="utf-8"))
        self.assertEqual({k: v["linkedin_size"] for k, v in data.items()}, {"ALPHA": "51-200", "BETA PTY LTD": "10001+"})

    def test_bad_input_is_refused_and_a_broken_file_is_not_fatal(self):
        for bad in ("", "big", "51", "abc-def"):
            with self.assertRaises(ValueError):
                employers.mark_seen("Alpha", bad)
        with self.assertRaises(ValueError):
            employers.mark_seen("  ", "11-50")
        self.assertFalse(self.seen.exists())
        self.seen.parent.mkdir(parents=True)
        self.seen.write_text("not json", encoding="utf-8")
        self.clear()
        self.assertNotIn("linkedin_size", employers.lookup("Tiny Tools"))
        employers.mark_seen("Alpha", "11-50")
        self.assertIn("ALPHA", json.loads(self.seen.read_text(encoding="utf-8")))

    def test_cli(self):
        argv = ["employers.py", "seen", "Alpha Co", "--linkedin", "201-500"]
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), unittest.mock.patch.object(sys, "argv", argv):
            employers.main()
        self.assertEqual(json.loads(buf.getvalue())["linkedin_size"], "201-500")
        with contextlib.redirect_stderr(io.StringIO()), unittest.mock.patch.object(
                sys, "argv", ["employers.py", "seen", "Alpha Co", "--linkedin", "lots"]):
            with self.assertRaises(SystemExit) as cm:
                employers.main()
        self.assertNotEqual(cm.exception.code, 0)

    def test_the_default_location_is_the_data_dir_and_git_ignored(self):
        with unittest.mock.patch.object(employers, "SEEN", None), \
                unittest.mock.patch("employers.data_dir", return_value=Path("/x")):
            self.assertEqual(employers.seen_file(), Path("/x/data/employers_seen.json"))
        self.assertIn("/data/", (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines())


if __name__ == "__main__":
    unittest.main()
