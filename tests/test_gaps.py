"""job gaps: terms the relevant ads ask for, counted across ads and checked against each track's master CV; categories,
required/desirable, whole-word matching, the catalogue and discovery of unknown credential phrases."""
import contextlib
import datetime
import io
import json
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_core import Base  # noqa: E402

TARGETS = {"exclude_title": [], "locations_include": [],
           "tracks": [{"id": "data", "primary": True, "title_include": ["data analyst"], "cv": "docs/cv_data.json",
                       "keywords": {"core": ["sql", "excel"], "support": ["reporting"]}},
                      {"id": "gis", "title_include": ["gis analyst"], "cv": "docs/cv_gis.json",
                       "keywords": {"core": ["arcgis"], "support": []}}]}
NO_MATCH = "title does not match any target track"


class Gaps(Base):
    def setUp(self):
        super().setUp()
        (self.d / "targets.json").write_text(json.dumps(TARGETS), encoding="utf-8")
        intake = json.loads((self.d / "intake.json").read_text(encoding="utf-8"))
        intake["skills"] = ["Tableau", "Excel"]
        (self.d / "intake.json").write_text(json.dumps(intake), encoding="utf-8")
        (self.d / "docs").mkdir(exist_ok=True)
        (self.d / "docs/cv_data.json").write_text(json.dumps({"summary": "SQL and Excel analyst"}), encoding="utf-8")
        (self.d / "docs/cv_gis.json").write_text(json.dumps({"summary": "ArcGIS mapping"}), encoding="utf-8")
        self.day = datetime.date.today().isoformat()

    def add(self, n, title, text, verdict="shortlisted", reason="ok", track="data", day=None):
        from jobdb import connect, record_seen
        record_seen("ana", [{"key": f"seek:{n}", "platform": "seek", "title": title, "company": f"Co{n}", "url": f"u{n}"}],
                    day or self.day)
        with connect("ana") as con:
            con.execute("UPDATE jobs SET verdict=?, reason=?, track=?, description=? WHERE key=?",
                        (verdict, reason, track, text, f"seek:{n}"))

    def fixture(self):
        old = (datetime.date.today() - datetime.timedelta(days=60)).isoformat()
        self.add(1, "Data Analyst A", "Power BI, Tableau and SQL daily")
        self.add(2, "Data Analyst B", "Power BI and tableau; Excel; Kafka once")
        self.add(3, "Data Analyst C", "Power BI reporting, SQL")
        self.add(4, "Citizen Analyst", "Power BI, Power BI. Kafka", verdict="rejected", reason="requirement excluded 'clearance'")
        self.add(5, "Old Analyst", "Power BI, Tableau", day=old)
        self.add(6, "GIS Analyst", "ArcGIS and Power BI", track="gis")

    def terms(self, r, *sections):
        return [t["term"] for s in sections for t in r[s]]

    def test_counts_statuses_and_exclusions(self):
        import gaps
        self.fixture()
        r = gaps.gaps("ana")
        self.assertEqual(r["ads"], 4)                                  # 1, 2, 3 and 6; dropped and old ads out
        pbi = next(t for t in r["gaps"] if t["term"] == "power bi")
        self.assertEqual((pbi["ads"], pbi["pct"], pbi["status"]), (4, 100, "gap"))
        self.assertEqual(len(pbi["examples"]), 2)
        tab = next(t for t in r["have_it"] if t["term"] == "tableau")  # in intake, not in the CV
        self.assertEqual(tab["ads"], 2)
        self.assertNotIn("kafka", self.terms(r, "gaps", "have_it", "covered"))     # one live ad only
        self.assertEqual(next(t for t in r["covered"] if t["term"] == "sql")["ads"], 2)
        self.assertNotIn("arcgis", self.terms(r, "gaps", "have_it", "covered"))    # one ad: under the minimum

    def test_each_ad_is_checked_against_its_own_track_cv(self):
        import gaps
        self.add(1, "GIS A", "ArcGIS, SQL", track="gis")
        self.add(2, "GIS B", "ArcGIS, SQL", track="gis")
        self.add(3, "Data A", "ArcGIS, SQL", track="data")
        self.add(4, "Data B", "ArcGIS, SQL", track="data")
        r = gaps.gaps("ana")
        arc = next(t for t in r["gaps"] + r["covered"] + r["have_it"] if t["term"] == "arcgis")
        self.assertEqual((arc["ads"], arc["not_in_cv"]), (4, 2))       # the gis CV has it, the data CV does not
        self.assertEqual(arc["status"], "gap")
        only = gaps.gaps("ana", track="gis")
        self.assertEqual(only["ads"], 2)
        self.assertEqual(next(t for t in only["covered"] if t["term"] == "arcgis")["not_in_cv"], 0)

    def test_skipped_by_the_person_is_out_and_tracked_is_in(self):
        import gaps
        from tracker import add, set_status
        self.add(1, "A", "Power BI", verdict="rejected", reason="over shortlist cap")
        self.add(2, "B", "Power BI", verdict="rejected", reason="over shortlist cap")
        self.add(3, "C", "Power BI")
        for n in (1, 2):
            add("ana", {"key": f"seek:{n}", "title": "x", "url": "u", "platform": "seek", "track": "data"})
        set_status("ana", "seek:2", "skipped")
        self.assertEqual(gaps.gaps("ana")["ads"], 2)                   # 1 (tracked) and 3 (shortlisted)

    def test_near_misses_are_included(self):
        import gaps
        self.add(1, "Data Analyst", "Power BI and SQL")
        self.add(2, "Reporting Wizard", "SQL, Excel, reporting, Power BI", verdict="rejected", reason=NO_MATCH)
        r = gaps.gaps("ana")
        self.assertEqual((r["ads"], r["near_misses"]), (2, 1))

    def test_no_db_and_output(self):
        import gaps
        self.assertIn("No relevant ads", gaps.table(gaps.gaps("ana")))
        self.fixture()
        out = gaps.table(gaps.gaps("ana"))
        self.assertIn("### Have it, not in the CV (quick win)", out)
        self.assertIn("### Gap (learning candidates)", out)
        self.assertIn("## Tools and software", out)
        self.assertIn("| power bi | 4 of 4 | 0 | 100% |", out)
        self.assertIn("do not add the word to the CV until it is true", out)
        with contextlib.redirect_stdout(io.StringIO()) as buf:
            sys.argv = ["gaps", "ana", "--json"]
            gaps.main()
        self.assertEqual(json.loads(buf.getvalue())["ads"], 4)

    def test_report_rule_monday_and_enough_ads(self):
        import gaps
        self.fixture()
        monday = datetime.date(2026, 11, 16).isoformat()
        tuesday = datetime.date(2026, 11, 17).isoformat()
        self.assertEqual(gaps.report_lines("ana", monday), [])         # 4 ads: under 10
        for n in range(10, 18):
            self.add(n, f"Data Analyst {n}", "Power BI and Tableau")
        lines = gaps.report_lines("ana", monday)
        self.assertTrue(any("power bi" in x for x in lines))
        self.assertTrue(any("tableau" in x for x in lines))
        self.assertLessEqual(len(lines), 10)
        self.assertEqual(gaps.report_lines("ana", tuesday), [])        # weekly

    # --- whole words, stems, catalogue ----------------------------------------------------------------------------

    def row(self, r, term):
        return next((t for t in r["have_it"] + r["gaps"] + r["covered"] if t["term"] == term), None)

    def test_scala_is_not_scalable_and_stems_still_match(self):
        import gaps
        self.add(1, "Dev A", "Scalable systems in the cloud")
        self.add(2, "Dev B", "Building scalable services")
        self.assertIsNone(self.row(gaps.gaps("ana"), "scala"))
        self.add(3, "Dev C", "Scala and Spark")
        self.add(4, "Dev D", "Experience with Scala (Scala 3)")
        self.assertEqual(self.row(gaps.gaps("ana"), "scala")["ads"], 2)
        targets = dict(TARGETS, tracks=[dict(TARGETS["tracks"][0], keywords={"core": ["hydrolog"], "support": []})])
        (self.d / "targets.json").write_text(json.dumps(targets), encoding="utf-8")
        self.add(5, "Water A", "Hydrological modelling")
        self.add(6, "Water B", "A hydrologist role")
        self.assertEqual(self.row(gaps.gaps("ana"), "hydrolog")["ads"], 2)          # a track keyword written as a stem
        self.add(7, "Geo A", "Geospatial analysis")
        self.add(8, "Geo B", "geospatially aware")
        self.assertEqual(self.row(gaps.gaps("ana"), "Geospatial")["ads"], 2)        # a catalogue item with "stem": true

    def test_short_names_and_acronyms_do_not_match_common_words(self):
        import catalogue
        p = self.tmp / "short.json"
        p.write_text(json.dumps({"items": [
            {"id": "golang", "name": "Go (Golang)", "category": "tool", "aliases": ["golang"]},
            {"id": "bas", "name": "BAS / GST", "category": "knowledge", "aliases": ["bas", "gst"]}]}), encoding="utf-8")
        os.environ["JOB_CATALOGUE_FILE"] = str(p)
        self.assertEqual(catalogue.match("Ready to go? A role based in Perth"), [])   # real misses, 2026-12-08
        self.assertEqual([i["id"] for i in catalogue.match("Golang services; lodge BAS statements")], ["golang", "bas"])
        self.assertEqual([i["id"] for i in catalogue.match("prepare the BASs")], ["bas"])

    def test_catalogue_item_counts_once_through_its_aliases_and_the_cv_alias_covers_it(self):
        import gaps
        for n in (1, 2):
            self.add(n, f"Site Admin {n}", "Hold a White Card (CPCWHS1001) - the white card is essential.")
        self.add(3, "Site Admin 3", "Construction induction card needed")
        r = gaps.gaps("ana")
        wc = self.row(r, "White Card (General Construction Induction)")
        self.assertEqual((wc["id"], wc["category"], wc["ads"], wc["status"]), ("white-card", "licence", 3, "gap"))
        self.assertEqual((wc["issuer"], wc["duration"], wc["cost_aud"]), ("Registered training organisation", "~6 h", "60-150"))
        self.assertEqual(len([t for t in r["gaps"] if t["id"] == "white-card"]), 1)
        self.assertIn(wc, r["by_category"]["licence"]["gaps"])
        (self.d / "docs/cv_data.json").write_text(json.dumps({"summary": "SQL, Excel. Holds CPCWHS1001"}), encoding="utf-8")
        self.assertEqual(self.row(gaps.gaps("ana"), "White Card (General Construction Induction)")["status"], "covered")
        intake = json.loads((self.d / "intake.json").read_text(encoding="utf-8"))
        intake["skills"] = ["White Card"]
        (self.d / "intake.json").write_text(json.dumps(intake), encoding="utf-8")
        (self.d / "docs/cv_data.json").write_text(json.dumps({"summary": "SQL, Excel"}), encoding="utf-8")
        self.assertEqual(self.row(gaps.gaps("ana"), "White Card (General Construction Induction)")["status"], "have it")

    def test_required_desirable_and_ranking(self):
        import gaps
        self.add(1, "A", "A police check is mandatory for this role.")
        self.add(2, "B", "About you\nEssential criteria:\n- National police check\n- SQL\nDesirable:\n- Tableau\n- Police clearance")
        self.add(3, "C", "Tableau is essential. Police check is a bonus.")
        self.add(4, "D", "We run a police check. Tableau is nice to have.")
        self.add(5, "E", "Tableau, Power BI")
        r = gaps.gaps("ana")
        pc = self.row(r, "National Police Check")
        self.assertEqual((pc["ads"], pc["required"], pc["desirable"], pc["mentioned"]), (4, 2, 1, 1))
        self.assertEqual(pc["score"], 3.0)                              # 1.0 + 1.0 + 0.4 + 0.6
        tab = self.row(r, "tableau")                                   # ads 2, 3, 4, 5
        self.assertEqual((tab["ads"], tab["required"], tab["desirable"], tab["mentioned"], tab["status"]), (4, 1, 2, 1, "have it"))
        self.assertEqual(tab["score"], 2.4)
        self.assertGreater(pc["score"], tab["score"])
        ranked = [t["score"] for t in r["gaps"]]
        self.assertEqual(ranked, sorted(ranked, reverse=True))        # rows come ranked by score

    def test_classification_of_text_without_newlines_and_negations(self):
        import gaps
        from coverage import Term
        sql = Term("sql", "core", "tool", ("sql",))
        tab = Term("tableau", "ad", "tool", ("tableau",))
        segs = gaps.ad_segments(["Essential: SQL. Desirable: Tableau. We also use sql daily and tableau."])
        self.assertEqual(gaps.ad_level(sql, segs), "required")          # the strongest mention wins
        self.assertEqual(gaps.ad_level(tab, segs), "desirable")         # the label colours the next sentences too
        segs = gaps.ad_segments(["Desirable: Tableau. One. Two. Three. Four. We use tableau."])
        self.assertEqual(gaps.ad_level(tab, segs), "mentioned")         # ...but only a few: its own sentence and the last one differ
        self.assertEqual(sorted({c for _, c in segs}, key=str), [None, "desirable"])
        segs = gaps.ad_segments(["Essential: SQL. Desirable: Tableau."])
        self.assertEqual((gaps.ad_level(sql, segs), gaps.ad_level(tab, segs)), ("required", "desirable"))
        self.assertEqual(gaps.ad_level(sql, gaps.ad_segments(["SQL is a must and Tableau is highly regarded."])), "required")
        self.assertEqual(gaps.ad_level(tab, gaps.ad_segments(["SQL is a must and Tableau is highly regarded."])), "desirable")
        self.assertEqual(gaps.ad_level(sql, gaps.ad_segments(["SQL experience is not required."])), "mentioned")
        self.assertEqual(gaps.ad_level(sql, gaps.ad_segments(["Responsibilities:\nWrite SQL\nPreferred skills:\nSQL tuning"])), "mentioned")
        self.assertEqual(gaps.ad_level(sql, gaps.ad_segments(["Must have skills\n- SQL"])), "required")
        self.assertIsNone(gaps.ad_level(tab, gaps.ad_segments(["Nothing here"])))

    def test_generic_words_are_never_reported(self):
        import gaps
        for n in (1, 2, 3):
            self.add(n, f"Analyst {n}", "Reporting to the board. Reporting, Power BI")
        r = gaps.gaps("ana")
        self.assertNotIn("reporting", self.terms(r, "gaps", "have_it", "covered"))
        self.assertIsNotNone(self.row(r, "power bi"))

    def test_discovery_of_unknown_credential_phrases(self):
        import gaps
        for n in (1, 2, 3):
            self.add(n, f"People Partner {n}", "You hold a current HR licence. A police check is required. Power BI.")
        self.add(4, "People Partner 4", "Valid HR licence")
        self.add(5, "Ticket A", "XYZ ticket needed")
        self.add(6, "Ticket B", "Holds an xyz ticket")
        u = gaps.gaps("ana")["unclassified"]
        hr = next(x for x in u if x["phrase"] == "hr licence")
        self.assertEqual(hr["ads"], 4)
        self.assertTrue(1 <= len(hr["examples"]) <= 2 and hr["examples"][0].startswith("People Partner"))
        self.assertNotIn("xyz ticket", [x["phrase"] for x in u])        # seen in 2 ads only
        self.assertNotIn("police check", [x["phrase"] for x in u])      # the catalogue knows it
        self.assertLessEqual(len(u), gaps.MAX_UNCLASSIFIED)
        self.assertEqual(gaps.gaps("ana", category="tool")["unclassified"], [])

    def test_missing_catalogue_does_not_crash(self):
        import catalogue, gaps
        os.environ["JOB_CATALOGUE_FILE"] = str(self.tmp / "nope.json")
        self.assertEqual(catalogue.items(), [])
        self.assertIsNone(catalogue.category_of("white card"))
        self.assertFalse(catalogue.is_generic("reporting"))
        self.fixture()
        r = gaps.gaps("ana")
        self.assertEqual(self.row(r, "power bi")["category"], "tool")  # a TECH term
        self.assertEqual(self.row(r, "sql")["category"], "knowledge")  # a track keyword that is not in the catalogue
        (self.tmp / "bad.json").write_text("{not json", encoding="utf-8")
        os.environ["JOB_CATALOGUE_FILE"] = str(self.tmp / "bad.json")
        self.assertEqual(catalogue.items(), [])
        self.assertIn("## Tools and software", gaps.table(gaps.gaps("ana")))

    def test_categories_table_json_and_filter(self):
        import gaps
        for n in (1, 2, 3):
            self.add(n, f"Admin {n}", "White card essential. Police check. Power BI. Scalable.")
        r = gaps.gaps("ana")
        self.assertEqual(list(r["by_category"]), ["licence", "certificate", "check", "membership", "tool", "knowledge"])
        self.assertEqual([t["term"] for t in r["by_category"]["check"]["gaps"]], ["National Police Check"])
        out = gaps.table(r)
        self.assertLess(out.index("## Licences"), out.index("## Checks and clearances"))
        self.assertLess(out.index("## Checks and clearances"), out.index("## Tools and software"))
        self.assertIn("| White Card (General Construction Induction) | 3 of 3 | 3 | 100% | One-day online or classroom course (~6 h, $60-150) |", out)
        self.assertIn("## Unclassified phrases (for /job-improve to review)", gaps.table(dict(r, unclassified=[
            {"phrase": "hr licence", "ads": 3, "examples": ["A"]}])))
        only = gaps.gaps("ana", category="licence")
        self.assertEqual(list(only["by_category"]), ["licence"])
        self.assertTrue(all(t["category"] == "licence" for t in only["gaps"] + only["have_it"] + only["covered"]))
        with contextlib.redirect_stdout(io.StringIO()) as buf:
            sys.argv = ["gaps", "ana", "--category", "check", "--json"]
            gaps.main()
        j = json.loads(buf.getvalue())
        self.assertEqual([t["term"] for t in j["gaps"]], ["National Police Check"])
        self.assertEqual(set(j["gaps"][0]) & {"id", "category", "required", "desirable", "score", "how"},
                         {"id", "category", "required", "desirable", "score", "how"})

    def test_report_has_one_line_per_category_with_required_counts(self):
        import gaps
        monday = datetime.date(2026, 11, 16).isoformat()
        for n in range(1, 11):
            self.add(n, f"Admin {n}", "White card is essential. Police check. Power BI.")
        lines = "\n".join(gaps.report_lines("ana", monday))
        self.assertIn("**Licences to get:** White Card (General Construction Induction) (10 ads, 10 required)", lines)
        self.assertIn("**Checks and clearances to get:** National Police Check (10 ads, 0 required)", lines)
        self.assertIn("power bi", lines)

    def test_ampersand_is_and_on_both_sides(self):
        import catalogue, gaps
        from coverage import vocab_terms
        self.assertEqual(catalogue.norm("Work Health & Safety, D&A"), "work health and safety, d and a")
        for n in (1, 2):
            self.add(n, f"HSE Advisor {n}", "Certificate IV in Work Health & Safety is essential. Drug and alcohol screen.")
        r = gaps.gaps("ana")
        self.assertEqual(self.row(r, "Certificate IV in Work Health and Safety")["ads"], 2)
        self.assertEqual(next(t for t in r["employer_arranged"] if t["id"] == "drug-alcohol")["ads"], 2)   # alias written with "&"
        segs = gaps.ad_segments(["Certificate IV in Work Health & Safety is essential"])    # spans refer to the normalised text itself
        self.assertEqual(gaps.ad_level(next(t for t in vocab_terms("ana") if t.id == "cert-iv-whs"), segs), "required")

    def test_employer_arranged_checks_are_one_line_not_gaps(self):
        import gaps
        for n in (1, 2, 3):
            self.add(n, f"Admin {n}", "A national police check is essential. Reference checks will be conducted. Drug & alcohol screen. Power BI.")
        monday = datetime.date(2026, 11, 16).isoformat()
        r = gaps.gaps("ana")
        self.assertEqual({t["id"]: t["ads"] for t in r["employer_arranged"]}, {"reference-check": 3, "drug-alcohol": 3})
        self.assertTrue(all(t["employer_arranged"] for t in r["employer_arranged"]))
        listed = self.terms(r, "gaps", "have_it", "covered") + [t["term"] for s in r["by_category"].values() for k in s.values() for t in k]
        self.assertNotIn("Reference check", listed)
        self.assertNotIn("Drug and alcohol screen", listed)
        self.assertEqual([t["term"] for t in r["by_category"]["check"]["gaps"]], ["National Police Check"])
        out = gaps.table(r)
        self.assertIn("Arranged by the employer when hiring (nothing to do now): Drug and alcohol screen (3 ads), Reference check (3 ads)", out)
        self.assertGreater(out.index("Arranged by the employer"), out.index("## Checks and clearances"))
        self.assertLess(out.index("Arranged by the employer"), out.index("## Tools and software"))
        self.assertNotIn("reference check", [u["phrase"] for u in r["unclassified"]])
        for n in range(4, 12):
            self.add(n, f"Admin {n}", "Reference check. Power BI.")
        self.assertNotIn("Reference check", "\n".join(gaps.report_lines("ana", monday)))
        self.assertEqual(gaps.gaps("ana", category="tool")["employer_arranged"], [])

    def test_discovery_keeps_course_titles_whole_and_drops_noise(self):
        import gaps
        phrases = gaps.candidate_phrases
        self.assertIn("certificate iv in training and assessment", phrases("certificate iv in training and assessment is required"))
        self.assertIn("diploma in work health and safety", phrases("a diploma in work health and safety, or similar"))
        self.assertIn("c class driver licence", phrases("a current c class drivers' licence"))
        for noise in ("book your free skin check today", "we are a certified employer", "there are several check points",
                      "a certified great place to work", "accredited carer friendly employer", "this is used under licence"):
            self.assertEqual(phrases(noise), set(), noise)

    def test_real_catalogue_aliases_and_employer_arranged_items(self):
        import catalogue
        os.environ["JOB_CATALOGUE_FILE"] = str(Path(__file__).resolve().parent.parent / "reference/catalogue.json")
        ids = lambda t: [i["id"] for i in catalogue.match(t)]
        self.assertIn("cert-iv-whs", ids("Certificate IV in Work Health & Safety"))
        self.assertIn("diploma-whs", ids("Diploma in Work Health and Safety"))
        self.assertIn("driver-licence-c", ids("C Class driver licence"))
        self.assertIn("national-police-check", ids("Australian criminal history check"))
        self.assertIn("cert-iv-tae", ids("Certificate IV in Training & Assessment"))
        for text, want in (("Australian working rights check", "right-to-work-check"), ("pre-employment medical", "pre-employment-medical"),
                           ("Reference checks", "reference-check"), ("qualification check", "qualification-check"),
                           ("background screening", "background-screening"), ("drug and alcohol screen", "drug-alcohol-test")):
            hit = next(i for i in catalogue.match(text) if i["id"] == want)
            self.assertTrue(catalogue.is_employer_arranged(hit), want)
        every = [a for i in catalogue.items() for a in i["aliases"]]
        self.assertEqual(len(every), len(set(every)), "an alias is used by two items")
        self.assertTrue(all(i["category"] == "check" for i in catalogue.items() if i.get("employer_arranged")))
        self.assertFalse(catalogue.is_employer_arranged(catalogue.lookup("national-police-check")))

    def test_catalogue_module(self):
        import catalogue
        self.assertEqual(catalogue.category_of("CPCWHS1001"), "licence")
        self.assertEqual(catalogue.category_of("police-check"), "check")
        self.assertEqual(catalogue.category_of("white card"), "licence")
        self.assertTrue(catalogue.is_generic("Reporting"))
        self.assertEqual([i["id"] for i in catalogue.match("I hold a White-Card and a national police check, CPCWHS1001")],
                         ["white-card", "police-check"])
        self.assertEqual(catalogue.match("whitecards and geospatial"), [catalogue.lookup("geo")])    # stem only for Geospatial


if __name__ == "__main__":
    unittest.main()
