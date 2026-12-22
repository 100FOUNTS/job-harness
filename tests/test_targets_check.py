"""targets_check: the linter flags phrases triage/prepare would never let through or always penalise."""
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from targets_check import check_targets  # noqa: E402


def found(t, level, base=None, **kw):
    return [f for f in check_targets(t, base, **kw) if f["level"] == level]


def T(*tracks, **top):
    return {"tracks": [{"id": i, "title_include": p, **extra} for i, p, extra in tracks], **top}


class TestPhrases(unittest.TestCase):
    def test_excluded_phrase_is_error(self):
        t = T(("a", ["senior engineer", "data analyst"], {"exclude_title": ["analyst"]}), exclude_title=["senior"])
        e = found(t, "error")
        self.assertEqual({(f["track"], f["phrase"]) for f in e}, {("a", "senior engineer"), ("a", "data analyst")})
        self.assertIn("global", [f for f in e if f["phrase"] == "senior engineer"][0]["msg"])
        self.assertIn("track's", [f for f in e if f["phrase"] == "data analyst"][0]["msg"])

    def test_clean_targets_have_no_findings(self):
        self.assertEqual(check_targets(T(("a", ["gis analyst"], {}), ("b", ["water engineer"], {}))), [])

    def test_max_per_day_accepts_positive_integers_and_can_be_omitted(self):
        self.assertEqual(check_targets(T(("a", [], {}), ("b", [], {"max_per_day": 1}),
                                         ("c", [], {"max_per_day": 3}))), [])

    def test_max_per_day_rejects_invalid_values(self):
        for value in (0, -1, "2", 2.0, 1.5, True, False, None, [], {}):
            with self.subTest(value=value):
                error, = found(T(("hse", [], {"max_per_day": value})), "error")
                self.assertEqual(error["track"], "hse")
                self.assertIn("max_per_day must be an integer >= 1", error["msg"])

    def test_panel_refuses_invalid_max_per_day_before_applying_targets(self):
        import panel_review
        changes = {"tracks": [{"id": "hse", "max_per_day": 0}]}
        with patch.object(panel_review, "load_proposal", return_value=(None, {"changes": changes}, "targets")), \
             patch.object(panel_review, "cand_dir", return_value=ROOT), patch.object(panel_review, "read_json", return_value={}), \
             patch.object(panel_review, "write_json") as write:
            with self.assertRaisesRegex(panel_review.BadInput, "max_per_day must be an integer >= 1"):
                panel_review.approve("ana", "targets.json")
        write.assert_not_called()

    def test_conditional_track_does_not_always_shadow_later_title(self):
        t = T(("coordination", ["project officer"], {"description_include": {"required": True, "words": ["water"]}}),
              ("environmental", ["project officer"], {}))
        self.assertEqual(found(t, "warn"), [])

    def test_penalised_phrase_says_the_penalty(self):
        t = T(("env", ["botanist", "hygiene", "chartered engineer", "ecologist", "scientist"], {}),
              ranking={"off_field": ["botanist", "hygien"], "missing_credentials": ["chartered"],
                       "deprioritize": {"terms": ["ecologist"], "points": 5}})
        w = {f["phrase"]: f["msg"] for f in found(t, "warn")}
        self.assertEqual(set(w), {"botanist", "hygiene", "chartered engineer", "ecologist"})
        self.assertIn("-18", w["botanist"]); self.assertIn("-8", w["chartered engineer"]); self.assertIn("-5", w["ecologist"])

    def test_shadowed_phrase_and_info_when_excluded(self):
        t = T(("ai", ["ml engineer"], {}), ("data", ["ml engineer", "data analyst"], {}))
        w = found(t, "warn")
        self.assertEqual([(f["track"], f["phrase"]) for f in w], [("data", "ml engineer")])
        t["tracks"][0]["exclude_title"] = ["ml"]
        self.assertEqual(found(t, "warn"), [])
        self.assertEqual([(f["track"], f["phrase"]) for f in found(t, "info")], [("data", "ml engineer")])

    def test_duplicates(self):
        t = T(("a", ["gis analyst", "GIS Analyst"], {}), ("a", ["x person"], {}))
        self.assertEqual([f["phrase"] for f in found(t, "warn")], ["gis analyst"])
        self.assertEqual([f["track"] for f in found(t, "error")], ["a"])


class TestFiles(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_missing_cv_and_letter(self):
        (self.tmp / "docs").mkdir()
        (self.tmp / "docs/cv.json").write_text("{}", encoding="utf-8")
        t = T(("a", ["gis analyst"], {"cv": "docs/cv.json", "letter": "docs/letter.json"}))
        e = found(t, "error", self.tmp)
        self.assertEqual(len(e), 1); self.assertIn("letter", e[0]["msg"])

    def test_priority(self):
        t = T(("a", ["x one"], {"rank_adjust": 3}), ("b", ["y two"], {}), priority=["a", "zzz"])
        self.assertEqual([f["track"] for f in found(t, "error")], ["zzz"])
        msgs = {f["track"]: f["msg"] for f in found(t, "warn")}
        self.assertIn("rank_adjust", msgs["a"]); self.assertIn("missing from priority", msgs["b"])
        self.assertEqual(found(T(("a", ["x one"], {})), "warn"), [])         # no priority list: nothing to say

    def test_seek_cvs(self):
        t = T(("a", ["x one"], {}), ("b", ["y two"], {}))
        r = check_targets(t, seek={"_note": "n", "a": "a.pdf", "ghost": "g.pdf"})
        self.assertEqual([(f["level"], f["track"]) for f in r], [("error", "ghost"), ("warn", "b")])
        self.assertEqual([f["level"] for f in check_targets(t, seek=None, mode="easy")], ["warn"])
        self.assertEqual(check_targets(t, seek=None, mode="dry-run"), [])

    def test_unmatched_titles_grouped_per_track(self):
        t = T(("a", ["gis analyst", "cartograph", "water engineer"], {}))
        i = found(t, "info", seen_titles=["Senior GIS Analyst", "Cartographer"])
        self.assertEqual(len(i), 1)
        self.assertIn("water engineer", i[0]["msg"]); self.assertNotIn("cartograph;", i[0]["msg"])
        self.assertEqual(found(t, "info", seen_titles=None), [])


class TestSearchPlan(unittest.TestCase):
    def plan(self):
        return {"platforms": ["seek", "linkedin", "wagov"], "locations": [{"id": "wa", "seek": "Western Australia WA"}],
                "terms": [{"keywords": "gis", "track": "mapping"}]}

    def errors(self, plan):
        return [f["msg"] for f in found(T(("mapping", [], {}), search_plan=plan), "error")]

    def test_valid_plan_can_omit_searches_and_optional_limits(self):
        self.assertEqual(self.errors(self.plan()), [])
        plan = self.plan() | {"window_days": 14}
        plan["terms"][0]["max_pages"] = 5
        self.assertEqual(self.errors(plan), [])

    def test_wrong_types_empty_lists_and_unknown_platforms(self):
        self.assertEqual(self.errors(None), ["search_plan must be an object"])
        for patch_data, expected in (
            ({"terms": []}, "search_plan.terms must be a non-empty list"),
            ({"terms": ["gis"]}, "search_plan.terms[0] must be an object"),
            ({"terms": [{"keywords": "", "track": "missing"}]}, "search_plan.terms[0].track must name an existing track id"),
            ({"terms": [{"keywords": [], "track": "mapping"}]}, "search_plan.terms[0].keywords must be a non-empty string"),
            ({"platforms": "seek"}, "search_plan.platforms must be a non-empty list"),
            ({"platforms": [[]]}, "search_plan.platforms[0] must be a non-empty string"),
            ({"platforms": ["unregistered"]}, "search_plan.platforms[0] names an unknown platform"),
            ({"locations": []}, "search_plan.locations must be a non-empty list"),
            ({"locations": ["wa"]}, "search_plan.locations[0] must be a non-empty object"),
            ({"locations": [{"seek": 1}]}, "search_plan.locations[0].seek must be a non-empty string"),
            ({"locations": [{"unregistered": "Perth"}]}, "search_plan.locations[0] names an unknown platform"),
        ):
            with self.subTest(patch_data=patch_data):
                self.assertIn(expected, "\n".join(self.errors(self.plan() | patch_data)))

    def test_limits_reject_invalid_values(self):
        for field, maximum in (("window_days", 14), ("max_pages", 5)):
            for value in (True, 0, -1, "2", 2.0, maximum + 1, None):
                with self.subTest(field=field, value=value):
                    plan = self.plan()
                    target = plan if field == "window_days" else plan["terms"][0]
                    target[field] = value
                    self.assertIn(f"{field} must be an integer from 1 to {maximum}", "\n".join(self.errors(plan)))

    def test_panel_refuses_an_invalid_plan_before_applying_targets(self):
        import panel_review
        changes = T(("mapping", [], {}), search_plan=self.plan() | {"platforms": ["unregistered"]})
        with patch.object(panel_review, "load_proposal", return_value=(None, {"changes": changes}, "targets")), \
             patch.object(panel_review, "cand_dir", return_value=ROOT), patch.object(panel_review, "read_json", return_value={}), \
             patch.object(panel_review, "write_json") as write:
            with self.assertRaisesRegex(panel_review.BadInput, "unknown platform"):
                panel_review.approve("fictional", "targets.json")
        write.assert_not_called()


class TestCli(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        d = self.tmp / "ana"
        d.mkdir()
        (d / "targets.json").write_text(json.dumps(T(("a", ["gis analyst", "water engineer"], {}),
                                                     ("b", ["gis analyst"], {}))), encoding="utf-8")
        (d / "state.json").write_text(json.dumps({"mode": "dry-run"}), encoding="utf-8")
        con = sqlite3.connect(d / "jobs.db")
        con.execute("CREATE TABLE jobs (key TEXT, title TEXT, last_seen TEXT)")
        con.executemany("INSERT INTO jobs VALUES (?,?,?)", [
            ("1", "GIS Analyst", date.today().isoformat()),
            ("2", "Water Engineer", (date.today() - timedelta(days=90)).isoformat())])
        con.commit(); con.close()
        self.env = {**os.environ, "JOB_CANDIDATES_DIR": str(self.tmp)}

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def run_cli(self, *args):
        return subprocess.run([sys.executable, str(ROOT / "scripts/targets_check.py"), *args], env=self.env,
                              capture_output=True, encoding="utf-8")

    def test_json_with_and_without_check_word(self):
        for args in (("check", "ana", "--json"), ("ana", "--json")):
            r = self.run_cli(*args)
            self.assertEqual(r.returncode, 0, r.stderr)
            d = json.loads(r.stdout)
            self.assertEqual(d["errors"], [])
            self.assertEqual([f["track"] for f in d["warnings"]], ["b"])      # shadowed
            self.assertIn("water engineer", d["info"][0]["msg"])              # only seen 90 days ago

    def test_exit_code_and_text(self):
        (self.tmp / "ana/targets.json").write_text(json.dumps(T(("a", ["x one"], {"cv": "nope.json"}))), encoding="utf-8")
        r = self.run_cli("check", "ana")
        self.assertEqual(r.returncode, 1)
        self.assertTrue(r.stdout.startswith("ERRORS (1)")); self.assertIn("1 errors", r.stdout)

    def test_never_writes(self):
        before = sorted(p.name for p in (self.tmp / "ana").iterdir())
        self.run_cli("check", "ana")
        self.assertEqual(before, sorted(p.name for p in (self.tmp / "ana").iterdir()))


if __name__ == "__main__":
    unittest.main()
