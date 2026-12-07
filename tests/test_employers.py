"""The employer directory builds and queries offline from public-data fixtures."""
from __future__ import annotations

import csv
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import employers
import sponsors


class EmployersTest(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.zip = self.root / "wgea.zip"
        self.local = self.root / "sponsors.json"
        self.out = self.root / "employers.json.gz"
        shared = ("employer_abn", "employer_name", "corporate_group_name", "anzsic_division")
        big = ("1", "Widget Australia Pty Ltd", "Widget Global Holdings", "Manufacturing")
        small = ("2", "Widget Pty Ltd", "Widget Global Holdings", "Manufacturing")
        with ZipFile(self.zip, "w") as z:
            for member, column, rows in (
                (employers.COMPOSITION, "occupation", [
                    (*big, "Professionals", 700), (*big, "CEOs", 100),
                    (*big, "Professionals", "withheld"),
                    (*small, "Technicians and Trades Workers", 250),
                    ("3", "Beacon Engineering Pty Ltd", "", "Manufacturing", "Other", 110),
                    ("4", "Tiny Tools Pty Ltd", "", "Manufacturing", "Other", 50),
                    ("5", "Middle Works Pty Ltd", "", "Manufacturing", "Other", 300),
                ]),
                (employers.MOVEMENTS, "movement_type", [
                    (*big, "External appointments", 300), (*big, "Internal appointments", 700),
                    (*big, "Resignations", 20), (*small, "Resignations", 5),
                    (*small, "External appointments", 15),
                    ("3", "Beacon Engineering Pty Ltd", "", "", "External appointments", 11),
                ]),
            ):
                buf = io.StringIO()
                writer = csv.writer(buf)
                writer.writerow((*shared, column, "n_employees"))
                writer.writerows(rows)
                z.writestr(member, buf.getvalue().encode("utf-8-sig"))
        self.tag = "active 2025-04-30"
        names = ["Widget Pty Limited", "Beyond Logistics Ltd", "Mallard GmbH",
                 "Hall, Richard", "G G and T A Searle", "The Trustee for Example Family Trust Pty Ltd",
                 "SOURCE DEPARTMENT OF HOME AFFAIRS", "PAGE 17 LTD", "00819 AB"]
        self.local.write_text(json.dumps({"source": "/private/must-not-leak", "entries": {
            sponsors.normalize(name): {"name": name, "lists": [self.tag]} for name in names
        }}), encoding="utf-8")
        self.report = employers.build(self.zip, self.local, self.out)
        ref = patch.object(employers, "REFERENCE", self.out)
        ref.start()
        self.addCleanup(ref.stop)
        self.addCleanup(employers.load.cache_clear)
        self.addCleanup(employers._index.cache_clear)
        self.addCleanup(sponsors._index.cache_clear)

    def test_deterministic_with_filtered_sponsors(self) -> None:
        other = self.root / "other.gz"
        employers.build(self.zip, self.local, other)
        self.assertEqual(self.out.read_bytes(), other.read_bytes())
        self.assertEqual(self.out.read_bytes()[4:8], bytes(4))
        self.assertEqual(self.report["kept"], 3)
        self.assertEqual(self.report["matched_to_wgea"], 1)
        self.assertEqual(self.report["dropped_person_or_trust"], 3)
        self.assertEqual(self.report["dropped_junk"], 3)
        data = employers.load(self.out)
        self.assertEqual(len(data["employers"]), 7)
        self.assertNotIn("must-not-leak", json.dumps(data))
        self.assertEqual(data["groups"]["WIDGET GLOBAL HOLDINGS"],
                         {"name": "Widget Global Holdings", "n": 1050, "hires": 315, "resign": 25, "members": 2})

    def test_matching_levels_and_group_metrics(self) -> None:
        exact = employers.lookup("Widget Pty Ltd")
        self.assertEqual((exact["match"], exact["abn"], exact["entity_n"]), ("exact", "2", 250))
        self.assertEqual((exact["size"], exact["n"], exact["hires_rate"], exact["hiring"]),
                         ("large", 1050, 30, "high"))
        likely = employers.lookup("Widget")
        self.assertEqual((likely["match"], likely["abn"], likely["occ"], likely["sponsor"]),
                         ("likely", "1", {"prof": 87, "managers": 13}, [self.tag]))
        self.assertEqual(employers.lookup("Widget in Australia")["abn"], "1")
        self.assertEqual(employers.lookup("Widget Holdings")["match"], "likely")
        group = employers.lookup("Widget Global Holdings")
        self.assertEqual((group["match"], group["n"], group["hires_rate"]), ("group", 1050, 30))
        possible = employers.lookup("Beacon")
        self.assertEqual((possible["match"], possible["size"], possible["hiring"]),
                         ("possible", "100-249", "medium"))
        self.assertIsNone(employers.lookup("Beac")["match"])
        tiny = employers.lookup("Tiny Tools")
        self.assertEqual((tiny["size"], tiny["hiring"]), ("under-100", "low"))
        self.assertEqual(employers.lookup("Middle Works")["size"], "medium")
        self.assertEqual(employers.stats()["sponsor_overlap"],
                         {"wgea": 5, "wgea_with_sponsor": 2, "sponsor_only_legal_names": 2})

    def test_sponsor_only_and_misses(self) -> None:
        sponsor = employers.lookup("Beyond Logistics")
        self.assertEqual((sponsor["match"], sponsor["size"], sponsor["sponsor"]),
                         ("likely", "probably-small", [self.tag]))
        for name, size in (("Shire of Perth", "government"), ("Hays", "agency"), ("Unlisted", "probably-small")):
            with self.subTest(name=name):
                row = employers.lookup(name)
                self.assertEqual((row["match"], row["size"], row["hires_rate"]), (None, size, None))

    def test_sponsors_fallback_and_local_precedence(self) -> None:
        with patch.object(sponsors, "REFERENCE", self.out), patch.object(sponsors, "DATA", self.root / "missing"):
            sponsors._index.cache_clear()
            self.assertEqual(sponsors.lookup("Beyond Logistics")["lists"], [self.tag])
            self.assertIn(self.tag, sponsors.describe("Beyond Logistics"))
            with patch.object(sponsors, "REFERENCE", None):
                sponsors._index.cache_clear()
                self.assertEqual(sponsors.describe("Beyond Logistics"), "")
        with patch.object(sponsors, "REFERENCE", self.out), patch.object(sponsors, "DATA", self.local):
            sponsors._index.cache_clear()
            self.assertIsNotNone(sponsors.lookup("Hall Richard"))
