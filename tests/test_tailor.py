"""`job tailor`: adapted documents for every prepared job. The engine, the document builder and the coverage text are faked:
no session is started and nothing is written outside temp dirs."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import answer  # noqa: E402
import apply  # noqa: E402
import prepare  # noqa: E402
import run_prepare  # noqa: E402
import state  # noqa: E402
import tailor  # noqa: E402
import tracker  # noqa: E402
from common import read_json, save_json  # noqa: E402

AD = "Safety Advisor. You will run toolbox talks and internal audits across our sites and report to the manager."
CV = {"name": "ANA", "title": "Engineer", "contact": "x", "summary": "Engineer.", "skills": [["A", "audits"], ["B", "reports"], ["C", "Excel"]],
      "experience": [{"role": "Engineer", "org": "Acme", "dates": "Jan 2020 - Dec 2022", "bullets": ["Ran audits.", "Wrote reports."]}],
      "education": [["BEng", "Uni", "2019"]], "certificates": []}
LETTER = {"_instrucciones": "x", "sender": ["Ana"], "date": "{{date}}", "recipient": [], "salutation": "", "re": "", "sign_off": "", "name": "Ana",
          "paragraphs": {p: "{{x}}" for p in tailor.LETTER_PARTS}}


def draft(**over):
    d = {"title": "Engineer | Safety", "summary": "Engineer with practical experience in toolbox talks.",
         "skills": [["Safety", "toolbox talks"], ["Audits", "internal audits"], ["Software", "Excel"]], "experience": [["Ran audits.", "Wrote reports."]],
         "letter": {"contact_name": "", "contact_title": "", "address": "Perth WA", "reference": ""} | {p: f"Text for {p}." for p in tailor.LETTER_PARTS}}
    return d | over


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        env = patch.dict(os.environ, {"JOB_CANDIDATES_DIR": str(self.tmp / "c"), "JOB_PACKAGE_DIR": str(self.tmp / "p"),
                                      "JOB_DATA_DIR": str(self.tmp / "d"), "JOB_TAILOR_MODEL": "m"})
        env.start(); self.addCleanup(env.stop)
        self.base = self.tmp / "c/ana"
        shutil.copytree(ROOT / "templates/candidate", self.base)
        (self.base / "docs").mkdir()
        save_json(self.base / "docs/cv_main.json", CV); save_json(self.base / "docs/cover_letter.json", LETTER)
        save_json(self.base / "targets.json", {"tracks": [{"id": "hse", "cv": "docs/cv_main.json", "letter": "docs/cover_letter.json",
                                                          "title_include": ["safety"], "keywords": {"core": ["audit"], "support": []}}]})
        save_json(self.base / "experience.json", {"items": [{"term": "toolbox talks", "level": "did"}, {"term": "internal audits", "level": "did", "years": 1},
                                                            {"term": "SAP", "level": "did", "kind": "tool"}, {"term": "groundwater", "level": "background"}]})
        self.folder = self.tmp / "p/ana/2027-01-02/01_Acme"
        self.folder.mkdir(parents=True)
        for f in ("Ana_Resume", "Ana_Cover_Letter"):
            (self.folder / f"{f}.pdf").write_text("general")
        save_json(self.base / "tracker.json", {"applications": [{"key": "seek:1", "title": "Safety Advisor", "company": "Acme", "url": "u", "platform": "seek",
            "track": "hse", "status": "prepared", "date": "2027-01-02", "cv": str(self.folder / "Ana_Resume.pdf"),
            "letter": str(self.folder / "Ana_Cover_Letter.pdf"), "history": []}]})

    def app(self):
        return tracker.load("ana")[0]

    def run_it(self, answers, ad=AD, pages=1, after="toolbox talks internal audits audit", ok=True):
        asked = []

        def ask(engine, model, prompt):
            asked.append(prompt)
            r = answers[len(asked) - 1]
            if isinstance(r, Exception):
                raise r
            return r

        def build(slug, src, kind, out, name):
            pdf = out / f"{name}.pdf"
            pdf.write_text("adapted"); pdf.with_suffix(".docx").write_text("adapted")
            return {"ok": ok, "pdf": str(pdf), "problems": []}
        with patch("tailor.ask", ask), patch("docs.build", build), patch("lint.pdf_pages", return_value=pages), \
             patch("facts.extract_text", side_effect=lambda p: after if Path(p).read_text() == "adapted" else "audit"), \
             patch("jobdb.descriptions", return_value={"seek:1": ad}), patch("review.pick_engine", return_value="claude"):
            rows = tailor.tailor("ana")
        return rows, asked


class TestSwitch(Base):
    def test_off_by_default_and_only_the_person_turns_it_on(self):
        self.assertFalse(tailor.required("ana")); self.assertFalse(run_prepare.tailoring_required("ana"))
        state.set_tailor("ana", True)
        self.assertTrue(tailor.required("ana")); self.assertTrue(run_prepare.tailoring_required("ana"))
        state.set_tailor("ana", False)
        self.assertFalse(tailor.required("ana"))

    def test_daily_run_adapts_after_preparing_and_before_sending(self):
        for on, expected in ((True, True), (False, False)):
            state.set_tailor("ana", on)
            with patch("run_prepare.step") as step, patch("run_prepare.mode_of", return_value="easy"):
                run_prepare.prepare("ana", None)
            labels = [c.args[1] for c in step.call_args_list]
            self.assertEqual("tailor" in labels, expected)
            if expected:
                self.assertEqual([x for x in labels if x in ("prepare", "tailor", "apply")], ["prepare", "tailor", "apply"])

    def test_a_job_that_is_not_adapted_is_not_sent(self):
        self.assertEqual(apply.not_tailored("ana", "seek:1"), "")                 # off: nothing changes
        state.set_tailor("ana", True)
        self.assertIn("not adapted", apply.not_tailored("ana", "seek:1"))
        self.run_it([draft(), {"edits": []}])
        self.assertEqual(apply.not_tailored("ana", "seek:1"), "")
        (self.folder / "tailored/cv.json").unlink()                               # the mark alone is not enough
        self.assertIn("not adapted", apply.not_tailored("ana", "seek:1"))


class TestTailor(Base):
    def test_adapted_documents_take_the_place_of_the_general_ones(self):
        rows, asked = self.run_it([draft(), {"edits": []}])
        self.assertTrue(rows[0]["ok"], rows)
        self.assertEqual((self.folder / "Ana_Resume.pdf").read_text(), "adapted")
        self.assertEqual((self.folder / "generic/Ana_Resume.pdf").read_text(), "general")
        self.assertGreater(self.app()["tailored"]["after"], self.app()["tailored"]["before"])
        self.assertEqual(len(asked), 2)
        self.assertNotIn(asked[0][:400], asked[1][400:])                          # the reviewer never sees the writer's prompt
        self.assertEqual(self.run_it([])[0], [])                                  # done once

    def test_roles_dates_and_education_always_come_from_the_master(self):
        self.run_it([draft(experience=[["Ran audits."]], education=[["PhD", "Oxford", "2024"]], name="OTHER"), {"edits": []}])
        cv = read_json(self.folder / "tailored/cv.json")
        self.assertEqual((cv["name"], cv["education"], cv["experience"][0]["org"]), ("ANA", CV["education"], "Acme"))

    def test_a_dropped_role_or_too_many_bullets_is_refused(self):
        for bad in ([], [["a"] * 5]):
            rows, _ = self.run_it([draft(experience=bad)] * 2)
            self.assertFalse(rows[0]["ok"])
        self.assertEqual((self.folder / "Ana_Resume.pdf").read_text(), "general")

    def test_a_name_left_in_the_skills_is_removed_by_code(self):
        sap = draft(skills=[["Safety", "toolbox talks"], ["Audits", "internal audits"], ["Software", "Excel, SAP"], ["Systems", "SAP"]])
        rows, asked = self.run_it([sap, {"edits": []}])
        self.assertTrue(rows[0]["ok"], rows); self.assertEqual(len(asked), 2)
        self.assertEqual(read_json(self.folder / "tailored/cv.json")["skills"][2:], [["Software", "Excel"]])
        self.assertIn("LEAVE OUT", asked[0]); self.assertIn("): SAP", asked[0])

    def test_a_name_in_a_sentence_is_sent_back_to_the_writer(self):
        rows, asked = self.run_it([draft(summary="Engineer with toolbox talks and SAP."), draft(), {"edits": []}])
        self.assertTrue(rows[0]["ok"], rows); self.assertIn("SAP, which this ad does not ask for", asked[1])

    def test_the_reviewer_cannot_bring_a_name_back(self):
        rows, _ = self.run_it([draft(), {"edits": [{"old": "toolbox talks.", "new": "toolbox talks and SAP."}]}])
        self.assertTrue(rows[0]["ok"], rows)
        self.assertNotIn("SAP", (self.folder / "tailored/cv.json").read_text())

    def names(self, ad, track="hse", **item):
        save_json(self.base / "experience.json", {"items": [{"term": "HAZOP", "level": "background", "kind": "name"} | item]})
        return "HAZOP" in tailor.unasked("ana", track, ad)

    def test_one_rule_for_standards_laws_and_methods_too(self):
        self.assertTrue(self.names(AD))
        self.assertFalse(self.names(AD + " HAZOP studies."))
        self.assertFalse(self.names(AD + " Process safety reviews.", asked_as=["process safety"]))
        self.assertFalse(self.names(AD, fits=["hse"])); self.assertTrue(self.names(AD, fits=["gis"]))

    def test_programs_of_the_master_follow_the_rule_and_track_keywords_stay(self):
        self.assertIn("AutoCAD", tailor.unasked("ana", "hse", AD))
        self.assertNotIn("AutoCAD", tailor.unasked("ana", "hse", AD + " AutoCAD is a plus."))
        t = read_json(self.base / "targets.json"); t["tracks"][0]["keywords"]["core"].append("autocad"); save_json(self.base / "targets.json", t)
        self.assertNotIn("AutoCAD", tailor.unasked("ana", "hse", AD))

    def test_an_ad_that_asks_for_an_erp_accepts_the_one_the_person_used(self):
        self.assertNotIn("SAP", tailor.unasked("ana", "hse", AD + " Experience with an ERP."))

    def test_what_is_not_confirmed_is_never_written(self):
        save_json(self.base / "experience.json", {"items": [{"term": "ERP systems", "level": "did"}], "to_confirm": [{"term": "SAP"}, {"term": "WHS Act"}]})
        ad = AD + " SAP and the WHS Act are essential. ERP."
        self.assertEqual({"SAP", "WHS Act"} - set(tailor.unasked("ana", "hse", ad)), set())
        rows, _ = self.run_it([draft(summary="Engineer with toolbox talks and knowledge of the WHS Act.")] * 2, ad=ad)
        self.assertFalse(rows[0]["ok"])
        self.assertTrue(self.run_it([draft(summary="Engineer with toolbox talks and ERP systems."), {"edits": []}], ad=ad)[0][0]["ok"])

    def test_a_job_bullet_of_the_master_keeps_its_program(self):
        m = json.loads(json.dumps(CV)); m["experience"][0]["bullets"][0] = "Drew plans in AutoCAD."; save_json(self.base / "docs/cv_main.json", m)
        self.assertTrue(self.run_it([draft(experience=[["Drew plans in AutoCAD.", "Wrote reports."]]), {"edits": []}])[0][0]["ok"])

    def test_office_is_not_an_exception_for_every_microsoft_program(self):
        save_json(self.base / "experience.json", {"items": [{"term": t, "level": "did", "kind": "tool"} for t in ("Microsoft Project", "Microsoft Office")]})
        office, project = (draft(summary=f"Engineer with experience in toolbox talks and {t}.") for t in ("Microsoft Office", "Microsoft Project"))
        rows, asked = self.run_it([project, office, {"edits": []}])
        self.assertTrue(rows[0]["ok"], rows); self.assertIn("Microsoft Project, which", asked[1])

    def test_a_program_the_ad_asks_for_stays(self):
        sap = draft(skills=[["Safety", "toolbox talks"], ["Audits", "internal audits"], ["Software", "Excel, SAP"]])
        self.assertTrue(self.run_it([sap, {"edits": []}], ad=AD + " You have used SAP.")[0][0]["ok"])

    def test_a_kind_of_program_can_be_named_when_it_fits(self):
        crm = draft(summary="Engineer with experience in toolbox talks and CRM systems.")
        save_json(self.base / "experience.json", {"items": [{"term": "CRM systems", "level": "did"}]})
        self.assertTrue(self.run_it([crm, {"edits": []}])[0][0]["ok"])

    def test_licences_certificates_and_programs_are_never_deduced(self):
        for claim in ("White Card", "Certificate IV in Work Health and Safety", "Salesforce"):
            rows, _ = self.run_it([draft(summary=f"Engineer with {claim}.")] * 2, ad=AD + f" {claim} required.")
            self.assertFalse(rows[0]["ok"], claim)

    def test_the_level_of_a_program_the_person_uses_is_allowed(self):
        self.assertTrue(self.run_it([draft(summary="Engineer with advanced Excel."), {"edits": []}])[0][0]["ok"])

    def test_the_letter_never_volunteers_a_weakness(self):
        d = draft(); d["letter"]["why_company"] = "I do not have construction experience."
        self.assertFalse(self.run_it([d] * 2)[0][0]["ok"])

    def test_longer_or_weaker_documents_are_refused(self):
        self.assertFalse(self.run_it([draft(), {"edits": []}], pages=3)[0][0]["ok"])
        self.assertFalse(self.run_it([draft(), {"edits": []}], after="nothing")[0][0]["ok"])

    def test_three_failures_and_it_stops_trying(self):
        for _ in range(tailor.MAX_TRIES):
            self.assertEqual(len(self.run_it([draft(experience=[])] * 2)[0]), 1)
        self.assertEqual(self.run_it([])[0], [])

    def test_engine_down_stops_the_run_and_does_not_count_as_a_failure(self):
        with self.assertRaises(tailor.EngineError):
            self.run_it([tailor.EngineError("usage limit")])
        self.assertNotIn("tailor_failed", self.app())

    def test_a_closed_ad_is_closed_not_adapted(self):
        rows, asked = self.run_it([], ad=AD + " Applications close 30 November 2026.")
        self.assertEqual((asked, self.app()["status"]), ([], "closed"))


class TestReview(Base):
    def edit(self, **e):
        cv, letter = tailor.merge(draft(), CV, LETTER, self.app())
        return tailor.apply_edits(cv, letter, [e])

    def test_a_replacement_is_applied(self):
        cv, _, done = self.edit(old="practical experience in toolbox talks", new="experience in toolbox talks", why="x")
        self.assertIn("with experience in toolbox talks", cv["summary"]); self.assertEqual(len(done), 1)

    def test_an_unsupported_claim_that_cannot_be_corrected_stops_the_job(self):
        with self.assertRaises(tailor.TailorError):
            self.edit(old="text that is not there", new="", unsupported=True)
        self.assertEqual(self.edit(old="text that is not there", new="y")[2], [])

    def test_employers_and_dates_are_out_of_reach(self):
        cv, _, done = self.edit(old="Acme", new="Google")
        self.assertEqual((cv["experience"][0]["org"], done), ("Acme", []))


class TestEngineCall(Base):
    def test_claude_runs_without_tools_in_an_empty_folder(self):
        seen = {}

        def run(cmd, **kw):
            seen.update(cmd=cmd, files=os.listdir(kw["cwd"]), input=kw["input"])
            return type("R", (), {"returncode": 0, "stdout": 'ok {"a": 1} ', "stderr": ""})()
        with patch("tailor.shutil.which", return_value="/x/claude"), patch("tailor.subprocess.run", run):
            self.assertEqual(tailor.ask("claude", "sonnet", "P"), {"a": 1})
        self.assertEqual(seen["cmd"][seen["cmd"].index("--tools") + 1], "")
        self.assertIn("--strict-mcp-config", seen["cmd"]); self.assertEqual((seen["files"], seen["input"]), ([], "P"))

    def test_an_answer_that_is_not_json_fails_only_this_job(self):
        r = type("R", (), {"returncode": 0, "stdout": "sorry", "stderr": ""})()
        with patch("tailor.shutil.which", return_value="/x/claude"), patch("tailor.subprocess.run", return_value=r), self.assertRaises(tailor.TailorError):
            tailor.ask("claude", "", "P")


class TestClosingDate(unittest.TestCase):
    def test_dates_with_a_year(self):
        for text, want in (("Applications close 30 November 2026.", "2026-11-30"), ("Closing date: 5/01/2027", "2027-01-05"),
                           ("Applications close on Friday, 8th January 2027", "2027-01-08"), ("The position closes 3 Feb 2027", "2027-02-03"),
                           ("Applications close 30 November.", ""), ("We work closely with 30 teams since 1 May 2020", ""), ("Applications close 31 February 2027", "")):
            self.assertEqual(prepare.closing_date(text), want, text)

    def test_the_board_date_wins(self):
        with patch("prepare.today", return_value="2027-01-02"):
            self.assertEqual(prepare.closed_by_date("2027-02-01", "Applications close 30 November 2026"), "")
            self.assertEqual(prepare.closed_by_date("", "Applications close 30 November 2026"), "2026-11-30")
            self.assertEqual(prepare.closed_by_date(None, "Applications close 2 January 2027"), "")


class TestFormAnswers(Base):
    def ask(self, q, *options):
        return answer.decide("ana", q, "radio", list(options))["answer"]

    def test_same_work_under_another_name(self):
        self.assertEqual(self.ask("Do you have experience conducting pre-start meetings?", "Yes", "No"), "Yes")

    def test_a_named_program_answers_for_its_kind_but_not_the_other_way_round(self):
        self.assertEqual(self.ask("Do you have experience using ERP software?", "Yes", "No"), "Yes")
        self.assertIsNone(self.ask("Do you have experience using JD Edwards?", "Yes", "No"))

    def test_studied_is_not_answered_as_experience(self):
        self.assertIsNone(self.ask("Do you have experience in groundwater?", "Yes", "No"))

    def test_years_of_one_activity(self):
        self.assertEqual(self.ask("How many years' experience do you have conducting internal audits?", "No experience", "1 year", "3 years"), "1 year")


if __name__ == "__main__":
    unittest.main()
