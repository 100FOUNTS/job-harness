"""Private decision evidence, using only fictional jobs."""
import json
import os
from datetime import date
from unittest.mock import patch

from test_core import Base, ROOT
from test_eligibility import FIXED_TERM_ADS
from answer import decide
from common import read_json, run_dir, save_json
import jobdb
import panel
import prepare
import review
import sponsor_evidence as ev
import sponsors
import tracker
import triage


def enter(case, manager):
    """TestCase.enterContext for Python 3.9 (it only exists from 3.11)."""
    value = manager.__enter__()
    case.addCleanup(manager.__exit__, None, None, None)
    return value


class EvidenceTests(Base):
    def setUp(self):
        super().setUp()
        enter(self, patch.dict(os.environ, JOB_PACKAGE_DIR=str(self.tmp / "packages")))
        self.db = self.d / "jobs.db"
        self.job = dict(key="seek:1", company="Acme", title="Analyst", platform="seek", url="https://example.test")
        self.entries = {sponsors.normalize("Acme"): {"name": "ACME", "lists": ["accredited 2025-01-15"]}}
        enter(self, patch("sponsors._index", return_value=(self.entries, {})))

    def insert(self, i, text):
        date = f"2026-01-0{i}"
        with jobdb.connect("ana") as con:
            con.execute("""INSERT INTO jobs(key,company,title,platform,description,first_seen,last_seen)
                           VALUES (?, 'Acme','Analyst','seek',?,?,?)""", (f"seek:{i}", text, date, date))

    def test_sources_dates_threshold_and_cache(self):
        self.insert(1, "Visa sponsorship available.")
        self.insert(2, "No sponsorship.")
        ad = self.job | {"description": "Visa sponsorship available.", "last_seen": "2026-01-01"}
        with patch.object(ev.sponsor_history, "history", wraps=ev.sponsor_history.history) as read:
            self.assertIsNone(ev.evidence(ad, self.db)["history"])
            self.assertIsNone(ev.evidence(ad, self.db)["history"])
            calls = read.call_count
            self.assertGreater(calls, 0)
            ev.evidence(ad, self.db)
            self.assertEqual(read.call_count, calls)
            self.insert(3, "Analyst wanted.")
            data = ev.evidence(ad, self.db)
            self.assertGreater(read.call_count, calls)
        self.assertEqual(data["ad"]["quotes"], [ad["description"]])
        self.assertEqual(data["ad"]["verdict"], "yes")
        self.assertEqual(data["ad"]["seen"], "2026-01-01")
        self.assertEqual(data["history"]["label"], "mixed")
        self.assertEqual(data["history"]["counts"], dict(yes=1, no=1, ambiguous=0, not_stated=1))
        self.assertEqual(data["official"]["match"]["match"], "exact")
        output = ev.lines(data, "en")
        self.assertIn("2026-01-01 – 2026-01-03", output["history"])
        self.assertIn("Accredited sponsors 2025-01-15", output["official"])

    def test_missing_and_unmatched(self):
        data = ev.evidence({"company": "Other"}, self.db)
        self.assertIn("no match", ev.lines(data, "en")["official"])
        self.assertIn("2025-01-15", ev.lines(data, "en")["official"])
        self.entries = {}
        sponsors._index.return_value = (self.entries, {})
        result = ev.lines(ev.evidence(self.job, self.db), "en")
        self.assertIn("not stated", result["ad"])
        self.assertEqual(result["history"], "no data")
        self.assertIn("Home Affairs · no data", result["official"])
        self.assertFalse(self.db.exists())

    def test_panel_detail_and_bilingual_rendering(self):
        self.insert(1, "Visa sponsorship available.")
        tracker.add("ana", self.job)
        page = (ROOT / "templates/panel.html").read_text(encoding="utf-8")
        self.assertIn("esc(j.sponsor_evidence[k])", page)
        for lang, headings in ev.HEADINGS.items():
            detail = panel.detail("ana", "seek:1", lang)
            self.assertIn("Visa sponsorship available.", detail["sponsor_evidence"]["ad"])
            self.assertIn("2025-01-15", detail["sponsor_evidence"]["official"])
            for heading in headings:
                self.assertIn(heading, page)
        self.assertEqual(detail["sponsor_evidence"]["history"], "sin datos")

    def test_package_is_display_only(self):
        self.insert(1, "Visa sponsorship available for <b>analysts</b>.")
        (self.d / "master.json").write_text('{"paragraphs": {}}')
        (self.d / "master.pdf").write_bytes(b"fictional CV")
        targets = {"tracks": [{"id": "a", "letter": "master.json", "cv_pdf": "master.pdf"}]}
        with patch.multiple(prepare, build=lambda *args: {"ok": True, "pdf": "letter.pdf"},
                            set_status=lambda *a, **kw: None, check_job=lambda *a: [], set_flags=lambda *a: None,
                            extract_text=lambda *a: ""), patch.object(prepare, "fill_letter", wraps=prepare.fill_letter) as fill:
            item = prepare.build_one("ana", targets, self.tmp, 1, 80, [], {}, self.job | {"track": "a"},
                                     "Ana", {self.job["key"]: {}})
        self.assertNotIn("sponsor", json.dumps(fill.call_args.args))
        before = json.dumps(item)
        prepare.write_index(self.tmp, [item], "ana")
        self.assertEqual(json.dumps(item), before)
        self.assertNotIn("sponsor", before)
        folder = self.tmp / item["dir"]
        self.assertEqual((folder / "Ana_Resume.pdf").read_bytes(), b"fictional CV")
        self.assertNotIn("sponsor", (folder / "letter.json").read_text(encoding="utf-8"))
        for path in (folder / "README.md", self.tmp / "SUMMARY.md", self.tmp / "index.html"):
            text = path.read_text(encoding="utf-8")
            self.assertIn("2025-01-15", text)
            self.assertIn("Visa sponsorship available", text)
            self.assertNotIn("<b>analysts", text)
        tailored = folder / "tailored"
        tailored.mkdir()
        for name in ("cv.json", "letter.json"):
            (tailored / name).write_text("{}")
        inputs = review.inputs("ana", item["key"], folder, write=True)
        self.assertTrue({"ad", "cv", "letter"} <= inputs.keys())
        for path in inputs.values():
            self.assertNotIn("2025-01-15", path.read_text(encoding="utf-8"))
            self.assertNotIn("sponsor_evidence", path.read_text(encoding="utf-8"))

    def test_fixed_term_note_is_visible_in_triage_package_and_panel_only(self):
        cv_summary = "Analyst experienced in monitoring and audits."
        save_json(self.d / "master.json", {"summary": cv_summary})
        (self.d / "master.pdf").write_text(cv_summary, encoding="utf-8")
        save_json(self.d / "letter.json", {"paragraphs": {"intro": "I am applying for {{position}}."}})
        targets = {"tracks": [{"id": "a", "title_include": ["analyst"], "cv": "master.json",
                               "letter": "letter.json", "cv_pdf": "master.pdf",
                               "keywords": {"core": ["monitoring", "audits"]}}],
                   "exclude_text": ["Australian citizen", "Australian citizens", "permanent resident", "permanent residents"]}
        save_json(self.d / "targets.json", targets)
        for platform, wording in (("wagov", FIXED_TERM_ADS[-1]), ("indeed", FIXED_TERM_ADS[0])):
            with self.subTest(platform=platform):
                day = date.today().isoformat()
                desc = "The team conducts monitoring and audits."
                flagged = self.job | {"key": f"{platform}:1", "id": "1", "platform": platform,
                                      "description": f"{desc} {wording}"}
                plain = self.job | {"key": "indeed:2", "id": "2", "platform": "indeed",
                                    "company": "Beta", "description": desc}
                jobs = [flagged, plain]
                jobdb.record_seen("ana", jobs, day)
                save_json(run_dir("ana") / "jobs.json", {"new_jobs": jobs})
                with patch("applyroute.detect", return_value=("", "")):
                    triage.triage("ana", day, 10, rejudge_days=0)
                short = read_json(run_dir("ana") / "shortlist.json")["shortlist"]
                self.assertEqual([j["key"] for j in short], [flagged["key"], plain["key"]])
                self.assertTrue(short[0]["fixed_term_eligibility"])
                self.assertFalse(short[1].get("fixed_term_eligibility"))
                self.assertEqual(prepare.score(short[0], targets)[0], prepare.score(short[1], targets)[0] - 10)
                if platform != "wagov":
                    continue
                with patch.multiple(prepare, build=lambda *a: {"ok": True, "pdf": "letter.pdf"},
                                    extract_text=lambda p: p.read_text(encoding="utf-8"),
                                    alive=lambda key: (True, "")), patch("prepare.time.sleep"):
                    items = prepare.prepare("ana", 10)
                self.assertEqual([item["key"] for item in items], [plain["key"], flagged["key"]])
                pkg = prepare.package_dir("ana")
                self.assertIn("Temporary visa holders may be considered", (pkg / "SUMMARY.md").read_text(encoding="utf-8"))
                for lang, fragment in (("en", "Temporary visa holders may be considered"),
                                       ("es", "con visa temporal podrían optar")):
                    self.assertIn(fragment, panel.detail("ana", flagged["key"], lang)["fixed_term_eligibility"])
                self.assertIn("esc(j.fixed_term_eligibility)", (ROOT / "templates/panel.html").read_text(encoding="utf-8"))
                folder = pkg / items[1]["dir"]
                form_answer = decide("ana", "Tell us about yourself", "textarea", [])["answer"]
                self.assertIn(cv_summary.rstrip("."), form_answer)
                cv = next(folder.glob("*_Resume.pdf")).read_text(encoding="utf-8")
                self.assertEqual(cv, cv_summary)
                for output in (cv, (folder / "letter.json").read_text(encoding="utf-8"), form_answer):
                    self.assertNotRegex(output.lower(), r"visa|work(?:ing)? rights|sponsor|citizen|residen")
