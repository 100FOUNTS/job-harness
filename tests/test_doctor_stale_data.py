"""Employer and sponsor data freshness in job doctor."""
import gzip
import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import doctor  # noqa: E402


class TestDoctorStaleData(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.reference = root / "employers.json.gz"
        self.local = root / "sponsors.json"
        for name, value in (("reference_dir", root), ("sponsors_file", self.local)):
            override = patch.object(doctor, name, return_value=value)
            override.start()
            self.addCleanup(override.stop)

    def write_reference(self, year="2024-25"):
        with gzip.open(self.reference, "wt", encoding="utf-8") as f:
            json.dump({"built": "2099-01-01", "sources": {
                "wgea": {"year": year},
                "sponsors": {"lists": {"active 2025-04-30": "FOI", "active 2023-10-31": "FOI",
                                      "accredited 2025-01-15": "FOI"}},
            }}, f)

    def test_fresh_at_threshold_and_absent_local_is_optional(self):
        self.write_reference()
        rows = doctor.reference_checks(date(2026, 10, 30))
        self.assertEqual([ok for ok, _, _ in rows], [True, False, True])
        self.assertIn("accredited sponsors (as at 2025-01-15, older than 18 months)", rows[1][1])
        self.assertIn("as at 2025-04-30", rows[0][1])
        self.assertIn("as at 2025-06-30", rows[2][1])

    def test_old_reference_dates(self):
        self.write_reference()
        for today, expected in ((date(2026, 10, 31), [False, False, True]),
                                (date(2027, 6, 30), [False, False, True]),
                                (date(2027, 7, 1), [False, False, False])):
            with self.subTest(today=today):
                rows = doctor.reference_checks(today)
                self.assertEqual([ok for ok, _, _ in rows], expected)
                self.assertIn("older than 18 months", rows[0][1])
        self.assertIn("older than 24 months", rows[2][1])

    def test_local_lists_use_newest_date_and_take_priority(self):
        self.write_reference()
        self.local.write_text(json.dumps({"lists": ["active 2025-03-01", "accredited 2025-02-01"]}),
                              encoding="utf-8")
        self.assertEqual([r[0] for r in doctor.reference_checks(date(2026, 9, 1))[-2:]], [True, False])
        reference, _, _, local, _ = doctor.reference_checks(date(2026, 9, 2))
        self.assertTrue(reference[0])
        self.assertFalse(local[0])
        self.assertIn("takes priority", local[1])
        self.assertIn("as at 2025-03-01", local[1])
        self.assertIn("job sponsors import", local[2])

    def test_missing_reference_has_rebuild_command(self):
        [(ok, message, fix)] = doctor.reference_checks(date(2026, 12, 12))
        self.assertFalse(ok)
        self.assertIn("missing", message)
        self.assertIn("job employers build", fix)

    def test_unreadable_files_warn(self):
        self.reference.write_bytes(b"invalid gzip")
        self.local.write_text("invalid JSON", encoding="utf-8")
        rows = doctor.reference_checks(date(2026, 12, 12))
        self.assertEqual([ok for ok, _, _ in rows], [False, False])
        self.assertTrue(all("unreadable" in message for _, message, _ in rows))

    def test_missing_or_invalid_dates_warn(self):
        self.write_reference(year="2024-XX")
        self.local.write_text('{"lists": ["active 2025-02-30"]}', encoding="utf-8")
        _, _, wgea, local, missing = doctor.reference_checks(date(2026, 12, 12))
        for ok, message, _ in (wgea, local, missing):
            self.assertFalse(ok)
            self.assertIn("no usable cut-off date", message)

    def test_warnings_are_optional_and_serialisable(self):
        self.write_reference()
        with patch.object(doctor, "chrome_flag", return_value=False), \
                patch.object(doctor, "seek_search_status", return_value="unreachable"), \
                patch.object(doctor, "date", wraps=date) as clock:
            clock.today.return_value = date(2026, 12, 12)
            report = doctor.gather()
        rows = report["reference_data"]
        required, optional = doctor.report(report)
        self.assertFalse(rows[0][0])
        self.assertIn(rows[0], optional)
        self.assertNotIn(rows[0], required)
        self.assertEqual(json.loads(json.dumps(report))["reference_data"][0], list(rows[0]))
