import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import sources
from targets_check import check_targets
from triage import assign_track


class WorkingHoliday(unittest.TestCase):
    def setUp(self):
        self.track = json.loads((ROOT / "templates/presets/working_holiday.json").read_text(encoding="utf-8"))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "ana/targets.json"
        self.path.parent.mkdir()
        self.targets = json.loads((ROOT / "templates/candidate/targets.json").read_text(encoding="utf-8"))
        self.targets["tracks"][0]["cv"] = "docs/custom.json"
        self.path.write_text(json.dumps(self.targets))

    def cli(self, mode):
        return subprocess.check_output(
            [sys.executable, str(ROOT / "bin/job"), "track-preset", "ana", "working-holiday", mode],
            stderr=subprocess.STDOUT, env={**os.environ, "JOB_CANDIDATES_DIR": str(self.path.parents[1])}, encoding="utf-8")

    def test_titles_and_hints(self):
        self.assertEqual(check_targets({**self.targets, "tracks": [self.track]}), [])
        for title in ("Farm Hand", "Fruit Picker", "Fruit Packer", "Harvest Worker", "Kitchen Hand",
                      "Barista", "Bartender", "Waitstaff", "Housekeeping", "Cleaner", "Labourer",
                      "Warehouse Assistant", "Retail Assistant", "Hospitality All-Rounder", "Tour Guide",
                      "Hostel Receptionist"):
            self.assertEqual(assign_track(title, [self.track]), "working-holiday", title)
        self.assertIsNone(assign_track("Warehouse Manager", [self.track]))
        self.assertTrue({"casual", "temporary"} <= set(self.track["keywords"]["support"]))
        self.assertNotIn("max_years_required", self.track)
        self.assertNotIn("88 days", json.dumps({k: v for k, v in self.track.items() if k != "_triage_note"}))

    def test_registered_searches(self):
        self.assertTrue(self.track["searches"])
        for search in self.track["searches"]:
            self.assertIn(search["platform"], sources.names())
            self.assertTrue(search["keywords"].strip())

    def test_preview_then_append_only(self):
        before = self.path.read_bytes()
        preview = self.cli("--dry-run")
        self.assertIn("+++ b/targets.json", preview)
        self.assertIn('+      "id": "working-holiday"', preview)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])
        self.assertEqual(self.cli("--apply"), preview)
        result = json.loads(self.path.read_text(encoding="utf-8"))
        added = result["tracks"].pop()
        self.assertEqual(result, self.targets)
        self.assertEqual(added["cv"], "docs/custom.json")
        self.assertEqual(added["id"], "working-holiday")
        applied = self.path.read_bytes()
        self.cli("--apply")
        self.assertEqual(self.path.read_bytes(), applied)

    @unittest.skipIf(os.name == "nt", "the example targets name a <Name>_Resume.pdf placeholder, which Windows cannot create as a file")
    def test_missing_inherited_documents_warn_before_diff(self):
        primary = self.targets["tracks"][0]
        pdf = self.path.parent / primary["cv_pdf"]
        pdf.parent.mkdir(parents=True)
        pdf.touch()
        for mode in ("--dry-run", "--apply"):
            with self.subTest(mode=mode):
                output = self.cli(mode)
                warnings = output.split("--- a/targets.json")[0]
                for key in ("cv", "letter"):
                    self.assertIn(f"Warning: missing inherited {key}: {primary[key]}", warnings)
                self.assertNotIn("cv_pdf", warnings)
        self.assertEqual(len(json.loads(self.path.read_text(encoding="utf-8"))["tracks"]), len(self.targets["tracks"]) + 1)

    def test_preserve_customised_track(self):
        self.targets["tracks"].append({"id": "working-holiday", "searches": []})
        self.path.write_text(json.dumps(self.targets))
        before = self.path.read_bytes()
        self.cli("--apply")
        self.assertEqual(self.path.read_bytes(), before)
