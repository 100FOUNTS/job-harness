"""Eligibility clauses, years of experience and entry-level title exceptions in the deterministic filter."""
from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

TARGETS = {"exclude_title": ["manager", "operator", "director", "head"],
           "exclude_text": ["australian citizen", "australian citizenship", "permanent resident", "permanent residency", "security clearance"],
           "max_years_required": 5,
           "tracks": [{"id": "env", "title_include": ["environmental", "project", "water treatment"]}]}

FIXED_TERM_ADS = (
    "This is a permanent position open to Australian citizens and permanent residents; "
    "temporary visa holders may be considered for fixed-term/temporary/contract opportunities.",
    "Australian citizenship or permanent residency is required for permanent positions. "
    "Applicants with temporary work rights may be considered for fixed term appointments.",
    "Must be an Australian citizen or permanent resident, but candidates on a temporary visa "
    "can be considered for similar non-permanent positions.",
)


def verdict(title: str, text: str, targets: dict | None = None) -> tuple[str | None, str]:
    from triage import judge
    return judge({"title": title, "description": text}, targets or TARGETS)


class TestEligibilityClauses(unittest.TestCase):
    # Snippets copied from real ads
    PASS = [
        "Australian Citizenship or rights to work in Australia.",
        "Eligibility To work with us, you must: be an Australian or New Zealand citizen, permanent resident or have a valid visa with relevant work rights for the term of the appointment.",
        "Applicants must be an Australian citizen/permanent resident or have a suitable visa in place in order to apply",
        "Possess current and valid Australian working rights (e.g. Australian citizenship, permanent residency, or an appropriate working visa)",
        "To be eligible to apply, you must be an Australian / New Zealand citizen or hold permanent residency status, or alternatively, a Visa that entitles you to work in Australia",
        "Australian citizenship or full Australian working rights",
        "Work rights: Australian citizenship, permanent residency or a visa with unrestricted work rights",
        "Applicants must have a valid working visa (for fixed term appointments) or be an Australian citizen.",
        "Australian citizenship is not required for this role.",
        "There is no need to be an Australian citizen to apply.",
        "The successful candidate does not need security clearance.",
        "Visa holders are welcome: Australian citizens, permanent residents and visa holders may apply",
    ]
    STILL_REJECTED = [
        "You must be an Australian citizen or hold a permanent work visa to be considered for this role.",
        "To be eligible to work at the PTA you must be either an Australian Citizen, have Permanent Residency status or hold a current visa with permanent working rights in Australia.",
        "For a permanent appointment, applicants must be an Australian citizen, permanent resident, or have a visa to live and work indefinitely in Australia.",
        "Australian citizenship or permanent residency is an essential requirement.",
        "Must hold Australian Citizenship",
        "Australian Citizen, PR or NZ Citizen.",
        "Permanent appointments will require Australian Citizenship or Permanent Residency or New Zealand Citizenship with unrestricted work rights",
        "Permanent appointments may be made to individuals who hold citizenship, permanent residency, or visas that enable ongoing employment in Australia",
        "Australian citizenship is essential for this role, security clearance is required.",
        "Candidates who need to obtain a security clearance. Visa holders may apply for other roles.",
    ]

    def test_clauses_that_offer_a_way_in_do_not_reject(self):
        for text in self.PASS:
            with self.subTest(text=text):
                self.assertEqual(verdict("Environmental Officer", "Great job. " + text + " Apply now."), ("env", "ok"))

    def test_permanent_only_alternatives_still_reject(self):
        for text in self.STILL_REJECTED:
            with self.subTest(text=text):
                got = verdict("Environmental Officer", "Great job. " + text + " Apply now.")
                self.assertIsNone(got[0])
                self.assertTrue(got[1].startswith("requirement excluded"), got)

    def test_plural_and_alternative_spellings_of_configured_requirements(self):
        for text in (
            "Open to Australian citizens only",
            "Only Australian citizens and permanent residents may apply",
            "You must hold Australian PR",
            "Applicants must be citizens of Australia",
            "Citizens or permanent residents",
            "Australian citizens or permanent residents",
            "Applicants must hold Australian permanent residence",
            "Current security clearances are required",
            "Australian citizens and permanent visa holders may apply.",
        ):
            with self.subTest(text=text):
                self.assertTrue(verdict("Environmental Officer", text)[1].startswith("requirement excluded"))
        for text in (
            "Citizenship or valid work rights are accepted.",
            "Australian citizens or valid work rights holders may apply.",
            "Australian citizens, permanent residents and visa holders may apply.",
            "Australian citizenship is not required.",
            "Security clearances are not required.",
            "You must hold Australian PR. Temporary visa holders may be considered for fixed-term roles.",
            "You will manage Australian PR campaigns for our clients.",
        ):
            with self.subTest(text=text):
                self.assertEqual(verdict("Environmental Officer", text), ("env", "ok"))

    def test_candidate_exclusions_remain_literal_and_opt_in(self):
        targets = TARGETS | {"exclude_text": ["rotating roster", "NV1"]}
        self.assertEqual(verdict("Environmental Officer", "Australian citizens only.", targets), ("env", "ok"))
        self.assertEqual(verdict("Environmental Officer", "A rotating roster is required.", targets),
                         (None, "requirement excluded ('rotating roster')"))
        self.assertIsNone(verdict("Environmental Officer", "Negative Vetting Level 1 is mandatory.", targets)[0])

    def test_the_alternative_must_sit_in_the_same_clause(self):
        text = ("Strong attention to detail, not essential: GIS experience desirable. Mentoring of juniors across the team and clients "
                "and a great culture with plenty of social events for everyone at the company. Australian citizenship is essential for this role")
        self.assertIsNone(verdict("Environmental Officer", text)[0])           # "not essential" belongs to another clause
        self.assertIsNone(verdict("Environmental Officer", "Visa holders welcome in our team. Great culture. Must be an Australian citizen.")[0])

    def test_first_hard_phrase_decides(self):
        text = "Australian citizenship or valid work rights. A security clearance is required."
        self.assertIn("security clearance", verdict("Environmental Officer", text)[1].lower())

    def test_fixed_term_openings_lift_citizenship_or_pr_exclusions(self):
        targets = TARGETS | {"exclude_text": [*TARGETS["exclude_text"], "permanent residents", "australian citizens"]}
        for text in (*FIXED_TERM_ADS, "Australian citizenship is required for permanent roles.\n\n"
                     "• Temporary visa holders can apply for a fixed‑term appointment."):
            with self.subTest(text=text):
                self.assertEqual(verdict("Environmental Officer", text, targets), ("env", "ok"))

    def test_fixed_term_opening_does_not_clear_other_requirements(self):
        text = FIXED_TERM_ADS[-1].removesuffix(".") + ", and a security clearance is required."
        self.assertIn("security clearance", verdict("Environmental Officer", text)[1].lower())
        text = FIXED_TERM_ADS[1] + " Australian citizenship is mandatory for this vacancy."
        self.assertIn("Australian citizenship", verdict("Environmental Officer", text)[1])

    def test_fixed_term_language_without_an_opening_still_rejects(self):
        for text in (
            "Australian citizenship is essential. This is a fixed-term role.",
            "Australian citizenship is essential. Temporary visa holders cannot be considered for fixed-term roles.",
            "Australian citizenship is essential. Temporary visa holders may not be considered for fixed-term roles.",
            "Australian citizenship is essential. Can temporary visa holders be considered for fixed-term roles?",
            "Australian citizenship is essential. Temporary visa holders may be considered for permanent positions.",
            "Australian citizenship is essential. This is an office role. Temporary visa holders may be considered for fixed-term roles.",
        ):
            with self.subTest(text=text):
                self.assertEqual(verdict("Environmental Officer", text), (None, "requirement excluded ('Australian citizenship')"))

    def test_requirement_hit_returns_the_barrier(self):
        from triage import requirement_hit, rx
        ex = rx(TARGETS["exclude_text"])
        self.assertIsNone(requirement_hit("Australian citizenship or the right to work in Australia", ex))
        self.assertEqual(requirement_hit("Must be Australian citizen. Or something else", ex).group(), "Australian citizen")


class TestYears(unittest.TestCase):
    def test_senior_associate_ranges_use_the_lower_bound(self):
        from triage import min_years_required
        for years in ("5–10+ years", "5-10 years", "5 to 10 years"):
            with self.subTest(years=years):
                title = f"Hydraulic Engineer – Senior/Associate, Building Services, {years}"
                targets = {"tracks": [{"id": "hydraulic", "title_include": ["hydraulic engineer"]}]}
                self.assertEqual(min_years_required(title), 5)
                self.assertEqual(min_years_required(f"Requires {years} of experience"), 5)
                self.assertEqual(verdict(title, "Design building services.", targets | {"max_years_required": 5}),
                                 ("hydraulic", "ok"))
                self.assertEqual(verdict(title, "Design building services.", targets | {"max_years_required": 4}),
                                 ("hydraulic", "ok"))

    def test_numbers_are_whole(self):
        from triage import min_years_required
        self.assertIsNone(min_years_required("Drawing on more than 150 years of experience, we lead the way"))
        self.assertEqual(min_years_required("Minimum 5 years experience in HSE"), 5)
        self.assertEqual(min_years_required("3-5 years experience in water"), 3)
        self.assertEqual(min_years_required("3 to 5 years' experience"), 3)
        self.assertEqual(min_years_required("At least 10+ years of relevant experience"), 10)
        self.assertEqual(min_years_required("2 - 4 years experience"), 2)
        self.assertIsNone(min_years_required("1.5 years experience"))
        self.assertIsNone(min_years_required("The company was founded 5–10 years ago"))

    def test_company_history_is_not_a_requirement(self):
        from triage import min_years_required
        self.assertIsNone(min_years_required("Traffic Force is a proudly Western Australian-owned traffic management company with 20 years of experience delivering safe, reliable services."))
        self.assertIsNone(min_years_required("Our team brings a combined 40 years of experience to every project."))
        self.assertIsNone(min_years_required("Established in 1990, the company has over 25 years of experience in the industry."))
        self.assertEqual(min_years_required("Our company is growing. You must have 3 years of experience in compliance."), 3)
        self.assertEqual(min_years_required("We are looking for an advisor with 8 years experience."), 8)
        self.assertEqual(min_years_required("Our client requires 12 years of experience in mining."), 12)

    def test_judge_uses_it(self):
        self.assertEqual(verdict("Environmental Officer", "We have 150 years of experience. Join us.")[0], "env")
        self.assertEqual(verdict("Environmental Officer", "Requires 7 years of experience"), ("env", "ok"))
        self.assertEqual(verdict("Environmental Officer (6–10+ years), Perth", ""), ("env", "ok"))
        self.assertEqual(verdict("Environmental Officer", "Fixed-term contract for 6-10 years.")[0], "env")

    def test_large_gaps_still_reject_at_twice_the_maximum(self):
        for years, minimum in [("10–15", 10), ("15+", 15)]:
            with self.subTest(years=years):
                self.assertEqual(verdict("Senior Environmental Officer", f"Requires {years} years of experience."),
                                 (None, f"requires {minimum}+ years (max 5)"))

    def test_large_minimums_and_single_minimums_in_titles(self):
        from triage import min_years_required
        self.assertEqual(verdict("Environmental Officer", "Requires 30+ years experience."),
                         (None, "requires 30+ years (max 5)"))
        self.assertEqual(verdict("Environmental Officer (10+ years)", ""), (None, "requires 10+ years (max 5)"))
        self.assertEqual(min_years_required("Requires 50 years of experience."), 50)
        self.assertIsNone(min_years_required("Requires 51 years of experience."))
        self.assertIsNone(min_years_required("", title="Environmental Officer (2 years fixed term)"))

    def test_description_only_track_keeps_the_years_filter(self):
        targets = TARGETS | {"tracks": [{"id": "env", "title_include": ["environmental"],
                                        "description_include": {"words": ["monitoring"], "min": 1}}]}
        self.assertEqual(verdict("Field Officer", "Monitoring. Requires 7 years of experience.", targets),
                         (None, "requires 7+ years (max 5)"))

    def test_same_track_experience_gap_lowers_score_and_is_explained(self):
        from prepare import notes_for, score
        targets = TARGETS | {"tracks": [{"id": "env", "title_include": ["environmental"],
                                        "keywords": {"core": ["monitoring", "audits", "mapping"]}}]}
        base = {"track": "env", "platform": "wagov", "title": "Senior Environmental Officer"}
        near = base | {"description": "Monitoring, audits and mapping. Requires 5–10+ years of experience."}
        over = base | {"description": "Monitoring, audits and mapping. Requires 7 years of experience."}
        points, hits, odds = score(over, targets)
        self.assertEqual(points, score(near, targets)[0] - 6)
        self.assertIn("experience_gap:-6", odds["why"])
        self.assertIn("-6", notes_for(over, hits, odds)["watch"])
        title_only = near | {"title": "Senior Environmental Officer (7–10+ years), Perth",
                             "description": "Monitoring, audits and mapping."}
        self.assertIn("experience_gap:-6", score(title_only, targets)[2]["why"])
        capped = over | {"description": "Monitoring, audits and mapping. Requires 13 years of experience."}
        self.assertIn("experience_gap:-15", score(capped, targets | {"max_years_required": 8})[2]["why"])

    def test_experience_gap_still_affects_order_at_the_score_floor(self):
        from prepare import score
        base = {"title": "Senior Environmental Engineer", "track": "env"}
        at_max = score(base | {"description": "Requires 5–10+ years of experience."}, TARGETS)
        above_max = score(base | {"description": "Requires 7 years of experience."}, TARGETS)
        self.assertEqual((at_max[0], above_max[0]), (0, 0))
        self.assertEqual(above_max[2]["rank"], at_max[2]["rank"] - 6)


class TestEntryLevelTitles(unittest.TestCase):
    def test_entry_prefix_lifts_the_exclusion(self):
        for title in ("Assistant Project Manager", "Trainee Water Treatment Operator", "Graduate Environmental Project Manager",
                      "Junior Project Manager", "Apprentice Water Treatment Operator", "Cadet Project Manager", "Intern Project Manager",
                      "Entry-Level Project Manager", "Environmental Assistant Project Manager"):
            with self.subTest(title=title):
                self.assertEqual(verdict(title, "")[0], "env")

    def test_other_titles_stay_excluded(self):
        for title in ("Project Manager", "Senior Project Manager", "Water Treatment Operator", "Assistant Director Environment",
                      "Graduate Head of Environment", "Assistant Head of Environment", "Environmental Officer - Assistant, Project Manager",
                      "Graduate Program - Project Director"):
            with self.subTest(title=title):
                got = verdict(title, "")
                self.assertIsNone(got[0])
                self.assertIn("excluded", got[1])

    def test_a_track_is_still_required(self):
        got = verdict("Assistant Manager", "")
        self.assertEqual(got, (None, "title does not match any target track"))

    def test_track_level_exclusions_use_the_same_exception(self):
        from triage import assign_track
        track = {"id": "gis", "title_include": ["gis"], "exclude_title": ["consultant"]}
        self.assertEqual(assign_track("Graduate GIS Consultant", [track]), "gis")
        self.assertIsNone(assign_track("GIS Consultant", [track]))


class TestTwinBar(unittest.TestCase):
    def test_bar_follows_current_rules(self):
        from triage import bar_twins, dedupe_key
        stored = [{"title": "Graduate Environmental Consultant", "company": "SLR Consulting", "teaser": "",
                   "description": "Australian Citizenship or rights to work in Australia."},
                  {"title": "Fire Planning Officer", "company": "Biodiversity", "teaser": "",
                   "description": "Must hold Australian citizenship."}]
        old = {dedupe_key(r["title"], r["company"]): "requirement excluded ('Australian Citizenship')" for r in stored}
        got = bar_twins(old, stored, TARGETS)
        self.assertNotIn(dedupe_key("Graduate Environmental Consultant", "SLR Consulting"), got)
        self.assertIn(dedupe_key("Fire Planning Officer", "Biodiversity"), got)
        self.assertEqual(bar_twins({"x|y": "requirement excluded ('x')"}, [], TARGETS), {"x|y": "requirement excluded ('x')"})   # unknown evidence stays

    def test_a_copy_that_still_holds_keeps_the_bar(self):
        from triage import bar_twins, dedupe_key
        a = {"title": "Officer", "company": "Acme", "teaser": "", "description": "Citizens or have the right to work."}
        b = a | {"description": "Must hold Australian citizenship."}
        key = dedupe_key("Officer", "Acme")
        self.assertIn(key, bar_twins({key: "requirement excluded"}, [a, b], TARGETS))
        self.assertNotIn(key, bar_twins({key: "requirement excluded"}, [a | {"description": "Australian citizen or valid visa"}], TARGETS))


    def test_stored_fixed_term_opening_lifts_the_twin_bar(self):
        from triage import bar_twins
        stored = {"title": "Environmental Officer", "company": "Acme", "teaser": "", "description": FIXED_TERM_ADS[1]}
        self.assertEqual(bar_twins({"environmental officer|acme": "requirement excluded"}, [stored], TARGETS), {})


class TestTriageEndToEnd(unittest.TestCase):
    def test_citizenship_in_a_preview_is_checked_against_the_full_ad(self):
        from common import run_dir, save_json
        from triage import triage
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"JOB_CANDIDATES_DIR": tmp}):
            save_json(Path(tmp) / "ana" / "targets.json", TARGETS)
            preview = FIXED_TERM_ADS[1].split(". ", 1)[0] + "."
            job = {"key": "wagov:1", "id": "1", "platform": "wagov", "title": "Environmental Officer",
                   "company": "Acme", "teaser": preview}
            save_json(run_dir("ana") / "jobs.json", {"new_jobs": [job]})
            with patch("sources.wagov.detail", return_value=FIXED_TERM_ADS[1]) as detail, patch("time.sleep"), \
                    patch("applyroute.detect", return_value=("", "")):
                out = triage("ana", None, 40, rejudge_days=0)
            detail.assert_called_once_with("1")
            self.assertTrue(out["shortlist"][0]["fixed_term_eligibility"])

    def test_recent_rejections_are_rejudged_after_the_rules_change(self):
        from common import save_json
        from jobdb import connect, record_seen
        from triage import triage
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"JOB_CANDIDATES_DIR": tmp}):
            save_json(Path(tmp) / "ana" / "targets.json", TARGETS)
            jobs = [
                {"key": "wagov:1", "platform": "wagov", "title": "Environmental Officer",
                 "company": "Acme", "description": FIXED_TERM_ADS[1]},
                {"key": "indeed:2", "platform": "indeed", "title": "Project Officer",
                 "company": "Beta", "description": "Requires 7 years of experience."},
            ]
            record_seen("ana", jobs, date.today().isoformat())
            legacy_hash = hashlib.sha1(json.dumps(TARGETS, sort_keys=True).encode()).hexdigest()[:12]
            with connect("ana") as con:
                con.executemany("UPDATE jobs SET verdict='rejected', reason=?, judged_with=? WHERE key=?",
                                [("requirement excluded ('Australian citizenship')", legacy_hash, "wagov:1"),
                                 ("requires 7+ years (max 5)", legacy_hash, "indeed:2")])
            with patch("applyroute.detect", return_value=("", "")):
                out = triage("ana", None, 40)
            self.assertEqual({j["key"] for j in out["shortlist"]}, {"wagov:1", "indeed:2"})

    def test_twin_of_a_still_barred_ad_is_dropped_and_a_lifted_one_is_kept(self):
        from jobdb import connect, record_seen
        import triage
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"JOB_CANDIDATES_DIR": tmp}):
            (Path(tmp) / "ana").mkdir()
            (Path(tmp) / "ana" / "targets.json").write_text(json.dumps(TARGETS), encoding="utf-8")
            jobs = [{"key": "seek:1", "id": "1", "platform": "seek", "title": "Environmental Officer", "company": "Alpha Pty",
                     "description": "Australian citizenship or valid work rights in Australia.", "listed": "2026-12-01"},
                    {"key": "seek:2", "id": "2", "platform": "seek", "title": "Project Officer", "company": "Beta Pty",
                     "description": "Great role", "listed": "2026-12-01"}]
            record_seen("ana", jobs, "2026-12-01")
            (Path(tmp) / "ana" / "barred.json").write_text(json.dumps({"environmental officer|alpha": "requirement excluded ('Australian citizenship')"}), encoding="utf-8")
            with connect("ana") as con:       # the old rejection, made under the older rules
                con.execute("UPDATE jobs SET verdict='rejected', reason=\"requirement excluded ('Australian citizenship')\" WHERE key='seek:1'")
            from common import run_dir, save_json
            save_json(run_dir("ana", "2026-12-02") / "jobs.json", {"new_jobs": [jobs[0] | {"key": "seek:9"}, jobs[1]]})
            out = triage.triage("ana", "2026-12-02", 40, rejudge_days=0)
            self.assertEqual(sorted(j["key"] for j in out["shortlist"]), ["seek:2", "seek:9"])
            self.assertNotIn("environmental officer|alpha", json.loads((Path(tmp) / "ana" / "barred.json").read_text(encoding="utf-8")))


if __name__ == "__main__":
    unittest.main()
