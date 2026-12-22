"""Title matching (tolerant phrases), the daily reading budget and the near-miss score."""
import json
import os
import shutil
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

KW = {"core": ["java", "python"], "support": ["sql", "ci/cd"]}
T = {"locations_include": ["Perth", "WA"], "exclude_title": ["senior"],
     "tracks": [{"id": "sw", "title_include": ["web developer", "full stack developer", "ai engineer"], "keywords": KW},
                {"id": "data", "title_include": ["data integration", "data engineer"], "keywords": KW}]}


class TestPhrases(unittest.TestCase):
    def m(self, phrase, title):
        from triage import prx
        return bool(prx([phrase]).search(title))

    def test_tolerant_matches(self):
        for p, t in (("web developer", "Web/UI Developer"), ("web developer", "Web & Mobile Developer"),
                     ("full stack developer", "Full Stack / Java Developer"), ("full stack developer", "Full-Stack Developer"),
                     ("full-stack", "Senior Full Stack Engineer"), ("data integration", "Data and Integration Specialist"),
                     ("data integration", "Senior Data Integration Specialist"), ("web developer", "WEB DEVELOPER"),
                     ("business intelligence developer", "Business Intelligence Developer"), ("node", "Node Developer")):
            self.assertTrue(self.m(p, t), (p, t))

    def test_strict_matches(self):
        for p, t in (("web developer", "Developer - Web"), ("ai engineer", "Maintenance Engineer"), ("ai engineer", "Email Engineer"),
                     ("node", "Nodes Operator"), ("web developer", "Web Design Content Marketing Lead Developer"),
                     ("data integration", "Database Integration")):
            self.assertFalse(self.m(p, t), (p, t))

    def test_stems(self):
        from triage import prx
        for p, t in (("cartograph", "Cartographer"), ("hydrolog", "Senior Hydrologist"), ("hse*", "HSEQ Advisor"),
                     ("water engineer", "Water Engineering Lead")):
            self.assertTrue(prx([p]).search(t), (p, t))
        for p, t in (("hse", "HSEQ Advisor"), ("node", "Nodes Operator"), ("gis", "Gisborne Officer")):
            self.assertFalse(prx([p]).search(t), (p, t))

    def test_single_word_as_before(self):
        from triage import prx
        self.assertTrue(prx(["gis"]).search("Environmental GIS Officer"))
        self.assertFalse(prx(["gis"]).search("Logistics Officer"))

    def test_safety_advisor_matches_the_safety_track(self):
        from triage import judge
        targets = {"locations_include": ["Perth", "WA"], "max_years_required": 5,
                   "tracks": [{"id": "env", "title_include": ["environmental advisor"]},
                              {"id": "hse", "title_include": ["hse advisor", "safety advisor", "whs officer"]}]}
        ad = {"title": "Safety Advisor", "location": "Perth WA", "description": "Conduct WHS audits and incident investigations."}
        self.assertEqual(judge(ad, targets), ("hse", "ok"))

    def test_exclude_title_unchanged(self):
        from triage import judge
        self.assertEqual(judge({"title": "Web/UI Developer", "location": "Perth WA"}, T)[0], "sw")
        self.assertIsNone(judge({"title": "Senior Web/UI Developer", "location": "Perth WA"}, T)[0])
        t = dict(T, tracks=[dict(T["tracks"][0], exclude_title=["junior"])])
        self.assertIsNone(judge({"title": "Junior Web & Mobile Developer", "location": "Perth WA"}, t)[0])
        self.assertEqual(judge({"title": "Web & Mobile Developer", "location": "Perth WA"}, t)[0], "sw")


    def test_required_description_must_support_a_direct_title_before_a_catch_all(self):
        from triage import by_description_possible, judge
        targets = {"tracks": [
            {"id": "coordination", "title_include": ["project officer"], "exclude_title": ["logistics"],
             "description_include": {"words": ["water", "infrastructure"], "min": 2, "required": True}},
            {"id": "environmental", "title_include": ["project officer"]},
        ]}
        ad = {"title": "Project Officer", "teaser": "water infrastructure"}
        self.assertTrue(by_description_possible(ad["title"], targets))
        self.assertEqual(judge(ad, targets)[0], "environmental")
        self.assertEqual(judge(ad | {"description": "Water. Water."}, targets)[0], "environmental")
        evidence = {"description": "Water infrastructure projects"}
        self.assertEqual(judge(ad | evidence, targets)[0], "coordination")
        self.assertEqual(judge(ad | evidence | {"title": "Logistics Project Officer"}, targets)[0], "environmental")
        self.assertIsNone(judge(ad | evidence | {"title": "Accountant"}, targets)[0])

    def test_description_only_fallback_uses_the_full_ad(self):
        from triage import judge
        targets = {"tracks": [{"id": "process", "description_include": {"titles": ["process engineer"],
                    "words": ["water"], "min": 1, "description_only": True}}]}
        ad = {"title": "Water Process Engineer", "teaser": "Water projects"}
        self.assertIsNone(judge(ad, targets)[0])
        self.assertEqual(judge(ad | {"description": "Design and commission water plants."}, targets)[0], "process")


class TestDailyTrackCap(unittest.TestCase):
    def setUp(self):
        self.targets = {"tracks": [
            {"id": "hse", "max_per_day": 2, "keywords": {"core": ["audit", "inspection"]}},
            {"id": "water", "keywords": {"core": ["sampling"]}},
        ]}
        self.jobs = [self.job("1", "Safety Advisor", "hse", "audit inspection"),
                     self.job("2", "Site Safety Advisor", "hse", "audit"),
                     self.job("3", "Compliance Advisor", "hse", "audit"),
                     self.job("4", "Water Analyst", "water", "sampling")]

    def job(self, key, title, track, description):
        return {"key": f"seek:{key}", "track": track, "title": title, "company": "ACME",
                "description": description}

    def select(self, existing=(), limits=None, max_n=3):
        from prepare import select_ranked
        limits = {"hse": 2} if limits is None else limits
        ranked, outcome = select_ranked(self.jobs, self.targets, "", max_n, existing, {}, {}, limits)
        return [j["key"] for _, j in ranked], {key: why for key, (_, why) in outcome.items()}

    def test_overflow_is_deferred_and_other_track_fills_the_slot(self):
        from triage import DEFERRED_TRACK_CAP
        self.assertEqual(self.select(), (["seek:1", "seek:2", "seek:4"], {"seek:3": DEFERRED_TRACK_CAP}))
        self.assertEqual(self.select(limits={})[0], ["seek:1", "seek:2", "seek:3"])

    def test_already_packaged_jobs_count_in_same_day_top_up(self):
        from triage import DEFERRED_TRACK_CAP
        keys, outcome = self.select(existing=[{"track": "hse"}])
        self.assertEqual(keys, ["seek:1", "seek:4"])
        self.assertEqual(outcome, {"seek:2": DEFERRED_TRACK_CAP, "seek:3": DEFERRED_TRACK_CAP})

    def test_duplicate_does_not_take_a_track_slot(self):
        self.jobs[1]["title"] = self.jobs[0]["title"]
        self.assertEqual(self.select(), (["seek:1", "seek:3", "seek:4"], {"seek:2": "twin of seek:1"}))

    def test_still_shortlisted_after_missing_the_package_on_a_later_day(self):
        from triage import DEFERRED_TRACK_CAP
        self.jobs[3]["deferred_track_cap"] = True
        self.assertEqual(self.select(max_n=1)[1]["seek:4"], DEFERRED_TRACK_CAP)


class TestBudget(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        os.environ["JOB_CANDIDATES_DIR"] = str(self.tmp)
        (self.tmp / "ana" / "data" / "2026-01-01").mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self.tmp)
        os.environ.pop("JOB_CANDIDATES_DIR", None)

    def run_triage(self, jobs, max_n=40, day="2026-01-01", **extra):
        import sources
        from triage import triage
        t = json.loads(json.dumps(T)) | extra
        t["tracks"][0]["description_include"] = {"words": ["python"], "min": 2, "titles": ["developer"]}
        (self.tmp / "ana" / "targets.json").write_text(json.dumps(t), encoding="utf-8")
        daily = self.tmp / "ana" / "data" / day
        daily.mkdir(exist_ok=True)
        (daily / "jobs.json").write_text(json.dumps({"new_jobs": jobs}), encoding="utf-8")
        calls = []
        def fake(job_id):
            calls.append(job_id)
            return "We use python and python daily."
        with unittest.mock.patch.object(sources.seek, "detail", fake), unittest.mock.patch.object(
                sources.seek, "route", lambda i: ("quick", "")), unittest.mock.patch("time.sleep"):
            return triage("ana", day, max_n), calls

    def assert_cap_winner(self, jobs, **targets):
        out, calls = self.run_triage(jobs, max_n=1, **targets)
        self.assertEqual(calls, ["2"])
        self.assertEqual([j["key"] for j in out["shortlist"]], ["seek:2"])
        self.assertEqual([(r["key"], r["reason"]) for r in out["rejected"]],
                         [("seek:1", "over shortlist cap")])

    def test_cap_prefers_higher_rank_adjust_to_recency(self):
        self.assert_cap_winner([self.job(1, "Web Developer", "2026-01-02"), self.job(2, "Data Engineer")],
                               tracks=[T["tracks"][0], dict(T["tracks"][1], rank_adjust=5)])

    def test_cap_penalises_off_field_titles_within_a_track(self):
        self.assert_cap_winner([self.job(1, "Embedded Web Developer", "2026-01-02"), self.job(2, "Web Developer")],
                               ranking={"off_field": ["embed"]})

    def test_cap_prefers_keywords_from_the_matched_track(self):
        self.assert_cap_winner([self.job(1, "Web Developer", "2026-01-02", "Golang"),
                                self.job(2, "Web Developer") | {"bullets": ["Python"]}],
                               tracks=[T["tracks"][0], dict(T["tracks"][1], keywords={"core": ["Golang"]})])

    def test_cap_lets_tracks_take_turns_so_a_low_priority_track_is_not_starved(self):
        jobs = [self.job(1, "Data Engineer", "2026-01-04"), self.job(2, "Web Developer", "2026-01-03", "python"),
                self.job(3, "Full Stack Developer", "2026-01-02", "java python"), self.job(4, "AI Engineer", "2026-01-01", "Great team")]
        out, _ = self.run_triage(jobs, max_n=3, tracks=[dict(T["tracks"][0], rank_adjust=10), T["tracks"][1]])
        self.assertEqual([j["key"] for j in out["shortlist"]], ["seek:3", "seek:1", "seek:2"])
        self.assertEqual([(r["key"], r["reason"]) for r in out["rejected"]], [("seek:4", "over shortlist cap")])

    def test_track_cap_deferral_is_carried_without_a_new_sighting_or_detail_fetch(self):
        from jobdb import connect, record_outcome, record_seen
        from triage import DEFERRED_TRACK_CAP
        old = self.job(1, "Web Developer")
        record_seen("ana", [old], "2025-12-31")
        tracks = [dict(T["tracks"][0], max_per_day=1), T["tracks"][1]]
        self.run_triage([old], tracks=tracks)
        record_outcome("ana", old["key"], 80, DEFERRED_TRACK_CAP)
        other = self.job(2, "Data Engineer")
        out, calls = self.run_triage([other], max_n=1, day="2026-01-02", tracks=tracks)
        self.assertEqual(calls, ["2"])
        self.assertEqual([j["key"] for j in out["shortlist"]], [other["key"], old["key"]])
        self.assertEqual(out["rejected"], [])
        with connect("ana", readonly=True) as con:
            row = con.execute("SELECT verdict, outcome FROM jobs WHERE key=?", (old["key"],)).fetchone()
        self.assertEqual(tuple(row), ("shortlisted", DEFERRED_TRACK_CAP))

    def test_cap_scores_a_title_only_listing_at_its_track_median(self):
        from triage import cap_order
        jobs = [self.job(1, "Web Developer", "2026-01-04", "Great team"), self.job(2, "Web Developer", "2026-01-03"),
                self.job(3, "Web Developer", "2026-01-02", "java python sql"), self.job(4, "Web Developer", "2026-01-01", "python")]
        order = cap_order([(j, "sw", "") for j in jobs], T)
        self.assertEqual([j["key"] for j, _, _ in order], ["seek:3", "seek:2", "seek:4", "seek:1"])

    def test_cap_breaks_ties_by_recency(self):
        self.assert_cap_winner([self.job(1, "Web Developer"), self.job(2, "Web Developer", "2026-01-02")])

    def test_the_apply_route_is_kept_on_the_shortlisted_job_and_in_jobs_db(self):
        from jobdb import record_seen
        record_seen("ana", [self.job(1, "Python Developer") | {"tracks": []}], "2026-01-01")          # discover has done this by triage time
        out, _ = self.run_triage([self.job(1, "Python Developer")])
        self.assertEqual([(j["apply_route"], j["apply_ats"]) for j in out["shortlist"]], [("quick", "")])
        saved = json.loads((self.tmp / "ana" / "data" / "2026-01-01" / "shortlist.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["shortlist"][0]["apply_route"], "quick")
        from jobdb import connect
        with connect("ana", readonly=True) as con:
            self.assertEqual(con.execute("SELECT apply_route FROM jobs WHERE key='seek:1'").fetchone()[0], "quick")

    def job(self, i, title, listed="2026-01-01", teaser=""):
        return {"key": f"seek:{i}", "id": str(i), "platform": "seek", "title": title, "company": "Co", "location": "Perth WA",
                "listed": listed, "teaser": teaser, "bullets": []}

    def test_budget_respected_and_best_first(self):
        jobs = [self.job(1, "Software Developer", "2026-01-03"), self.job(2, "Platform Developer Trainee", "2026-01-02"),
                self.job(3, "Systems Developer", "2026-01-01", "Java, SQL and CI/CD pipelines"),
                self.job(4, "Content Officer", "2026-01-03")]            # title not claimable by description: never read
        out, calls = self.run_triage(jobs, max_detail_fetches=1)
        self.assertEqual(calls, ["3"])                                    # richest teaser first, despite being the oldest
        self.assertEqual([j["key"] for j in out["shortlist"]], ["seek:3"])
        why = {r["key"]: r["reason"] for r in out["rejected"]}
        self.assertIn("not read: daily reading budget", why["seek:1"])
        self.assertIn("not read: daily reading budget", why["seek:2"])
        self.assertEqual(why["seek:4"], "title does not match any target track")

    def test_direct_matches_do_not_use_budget(self):
        jobs = [self.job(1, "Web/UI Developer"), self.job(2, "Full Stack / Java Developer"), self.job(3, "Systems Developer")]
        out, calls = self.run_triage(jobs, max_detail_fetches=0)
        self.assertEqual(sorted(calls), ["1", "2"])                       # matching titles are read to judge, free of budget
        self.assertEqual(sorted(j["key"] for j in out["shortlist"]), ["seek:1", "seek:2"])
        self.assertEqual(next(r for r in out["rejected"] if r["key"] == "seek:3")["reason"],
                         "title does not match any target track (not read: daily reading budget)")

    def test_default_budget_and_shortlist_cap(self):
        out, calls = self.run_triage([self.job(i, f"Role {i} Developer") for i in range(70)])
        self.assertEqual(len(calls), 40)                                  # stops reading once max_n (40) are shortlisted
        out, calls = self.run_triage([self.job(i, f"Role {i} Developer") for i in range(70)], max_detail_fetches=5)
        self.assertEqual(len(calls), 5)

    def test_near_miss_hits_and_transient_reason(self):
        out, _ = self.run_triage([self.job(1, "Content Officer", teaser="python java and sql"), self.job(2, "Cook")])
        h = {r["key"]: r.get("hits") for r in out["rejected"]}
        self.assertEqual(h, {"seek:1": 3, "seek:2": 0})
        from jobdb import TRANSIENT
        self.assertTrue("title does not match any target track (not read: daily reading budget)".startswith(TRANSIENT))


class TestCompanyBlocklist(unittest.TestCase):
    """Excluded employers: whole-name match after normalisation, dropped in triage and flagged on pasted links."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        os.environ["JOB_CANDIDATES_DIR"] = str(self.tmp)
        (self.tmp / "ana" / "data" / "2026-01-01").mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self.tmp)
        os.environ.pop("JOB_CANDIDATES_DIR", None)

    def test_normalisation_ignores_case_suffixes_and_punctuation(self):
        from blocklist import matches
        for ad in ("ACME Pty Ltd", "Acme Pty. Ltd.", "The Acme Limited", "acme", "Acme Inc."):
            self.assertEqual(matches(ad, ["Acme"]), "Acme", ad)
        self.assertEqual(matches("Smith and Sons", ["Smith & Sons Pty Ltd"]), "Smith & Sons Pty Ltd")
        self.assertEqual(matches("Caf\u00e9 Rio", ["Cafe Rio"]), "Cafe Rio")

    def test_whole_name_only_no_substring_false_positives(self):
        from blocklist import matches
        self.assertIsNone(matches("Rio Tinto", ["Rio"]))
        self.assertIsNone(matches("Acme Australia", ["Acme"]))
        self.assertIsNone(matches("Macmillan", ["Acme"]))
        self.assertEqual(matches("Rio Tinto Limited", ["Rio Tinto"]), "Rio Tinto")
        self.assertIsNone(matches("", ["Acme"]))
        self.assertIsNone(matches("The Pty Ltd", ["Acme"]))

    def test_add_remove_list_and_duplicates(self):
        import blocklist
        self.assertIn("Blocked", blocklist.add("ana", "Acme Pty Ltd", note="rejected twice"))
        self.assertIn("already", blocklist.add("ana", "ACME"))
        self.assertEqual(blocklist.names("ana"), ["Acme Pty Ltd"])
        self.assertEqual(blocklist.load("ana")[0]["note"], "rejected twice")
        self.assertIn("Unblocked", blocklist.remove("ana", "acme limited"))
        self.assertEqual(blocklist.names("ana"), [])
        with self.assertRaises(SystemExit):
            blocklist.remove("ana", "Acme")
        with self.assertRaises(SystemExit):
            blocklist.add("ana", "  ")

    def test_judge_rejects_with_reason_and_only_for_listed_companies(self):
        from triage import judge
        job = {"title": "Web Developer", "company": "ACME Pty Ltd", "location": "Perth WA"}
        self.assertEqual(judge(job, T)[0], "sw")
        self.assertEqual(judge(job, T | {"exclude_companies": ["Acme"]}), (None, "company excluded ('Acme')"))
        self.assertEqual(judge(job, T | {"exclude_companies": ["Other"]})[0], "sw")

    def test_triage_drops_the_ad_and_the_panel_reason_is_stored(self):
        import blocklist
        from jobdb import connect, record_seen
        from triage import triage
        blocklist.add("ana", "Acme")
        t = json.loads(json.dumps(T))
        (self.tmp / "ana" / "targets.json").write_text(json.dumps(t), encoding="utf-8")
        mk = lambda i, co: {"key": f"seek:{i}", "id": str(i), "platform": "linkedin", "title": "Web Developer", "company": co,
                            "location": "Perth WA", "listed": "2026-01-01", "teaser": "", "bullets": [], "description": "python"}
        jobs = [mk(1, "Acme Pty Ltd"), mk(2, "Rio Tinto")]
        (self.tmp / "ana" / "data" / "2026-01-01" / "jobs.json").write_text(json.dumps({"new_jobs": jobs}), encoding="utf-8")
        record_seen("ana", [j | {"tracks": []} for j in jobs], "2026-01-01")
        with unittest.mock.patch("applyroute.record_many"):
            out = triage("ana", "2026-01-01", 40)
        self.assertEqual([j["key"] for j in out["shortlist"]], ["seek:2"])
        self.assertEqual(out["rejected"][0]["reason"], "company excluded ('Acme')")
        with connect("ana", readonly=True) as con:
            row = con.execute("SELECT verdict, reason FROM jobs WHERE key='seek:1'").fetchone()
        self.assertEqual(tuple(row), ("rejected", "company excluded ('Acme')"))

    def test_with_blocklist_keeps_targets_untouched_when_empty(self):
        import blocklist
        self.assertIs(blocklist.with_blocklist("ana", T), T)
        blocklist.add("ana", "Acme")
        self.assertEqual(blocklist.with_blocklist("ana", T)["exclude_companies"], ["Acme"])

    def test_blocklist_does_not_touch_the_sealed_targets_file(self):
        import blocklist
        p = self.tmp / "ana" / "targets.json"
        p.write_text(json.dumps(T), encoding="utf-8")
        before = p.read_bytes()
        blocklist.add("ana", "Acme")
        self.assertEqual(p.read_bytes(), before)
        self.assertTrue((self.tmp / "ana" / "blocklist.json").exists())


if __name__ == "__main__":
    unittest.main()
