"""Offline checks for the Australian ATS catalogue and its CLI."""
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import ats_boards
import sources


class AtsBoardsTest(unittest.TestCase):
    def test_catalogue(self):
        boards = ats_boards.load_boards()
        self.assertTrue(boards)
        self.assertEqual(len(boards), len({(b["platform"], b["token"]) for b in boards}))
        for board in boards:
            with self.subTest(board=board):
                self.assertEqual(set(board), {"company", "platform", "token", "niche",
                                              "au_postings_seen", "au_postings_confirmed",
                                              "evidence_url", "checked", "note"})
                self.assertIn(board["niche"], ("gis", "tech", "water-eng"))
                self.assertIn(board["platform"], sources.names())
                self.assertTrue(board["token"])
                self.assertGreaterEqual(board["au_postings_seen"], 0)
                self.assertIs(board["au_postings_confirmed"], board["company"] != "Propeller Aero")
                api = sources.get(board["platform"]).API
                self.assertTrue(board["evidence_url"].startswith(api + "/"))
                self.assertIn("/" + board["token"], board["evidence_url"])
                if not board["au_postings_seen"]:
                    self.assertEqual(board["platform"], "workable")
                    self.assertIn(board["token"], {"employmenthero", "nearmap", "safetyculture", "veris", "alluvium"})
                if board["company"] == "Propeller Aero":
                    self.assertEqual(board["note"], "au count not re-verified")

    def test_search_keys(self):
        for board in ats_boards.load_boards():
            with self.subTest(board=board):
                search = ats_boards.search_entry(board)
                self.assertEqual(search["platform"], board["platform"])
                keys = sources.get(board["platform"]).KEYS.split(", ")
                required = set(keys) - {"name", "location", "country", "pages", "max_age_days"}
                self.assertEqual(len(required), 1)
                self.assertEqual(search[required.pop()], board["token"])

    def test_niche(self):
        for niche in ("gis", "water-eng", "tech"):
            boards = ats_boards.load_boards(niche)
            self.assertTrue(boards)
            self.assertEqual(boards, [b for b in ats_boards.load_boards() if b["niche"] == niche])

    def test_estimate_label(self):
        output = subprocess.check_output([sys.executable, str(ROOT / "bin/job"), "ats-boards",
                                          "--niche", "gis"], encoding="utf-8")
        self.assertIn("Propeller Aero (gis) — 11 estimated AU postings", output)
        self.assertIn("Nearmap (gis) — 4 confirmed AU postings", output)

    def test_json_cli(self):
        output = subprocess.check_output([sys.executable, str(ROOT / "bin/job"), "ats-boards",
                                          "--niche", "gis", "--json"], encoding="utf-8")
        self.assertEqual(json.loads(output), [b | {"search": ats_boards.search_entry(b)}
                                              for b in ats_boards.load_boards("gis")])
