"""Offline checks for Australian niche source recommendations."""
import copy
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import sources
from source_suggest import suggest


class SourceSuggestions(unittest.TestCase):
    def rows(self, targets, profile=None):
        before = copy.deepcopy(targets)
        result = suggest(targets, profile)
        self.assertEqual(targets, before)
        rows = {row["source"]: row for row in result}
        self.assertEqual(len(rows), len(result))
        for name, row in rows.items():
            self.assertTrue(row["why"])
            if row["search"] is not None:
                self.assertEqual(row["status"], "built")
                self.assertEqual(row["search"]["platform"], name)
                self.assertIn(name, sources.names())
        return rows

    def test_water_perth(self):
        targets = {"locations_include": ["Perth"], "tracks": [{"title_include": ["Water Engineer"]}]}
        rows = self.rows(targets)
        self.assertEqual(set(rows), {"wagov", "apsjobs"})
        self.assertEqual(rows["wagov"]["search"], {"platform": "wagov", "keywords": "Water Engineer"})
        with patch.dict(sources.REGISTRY, clear=True):
            self.assertIsNone(self.rows(targets)["wagov"]["search"])

    def test_national(self):
        rows = self.rows({"tracks": [{"keywords": {"core": ["GIS analyst"]}}]})
        self.assertEqual(next(iter(rows)), "apsjobs")
        self.assertEqual(set(rows), {"apsjobs", "nswgov", "jobtools", "wagov"})
        self.assertEqual(rows["nswgov"]["status"], "alerts_only")
        for state in ("VIC", "QLD"):
            self.assertIn(state, rows["jobtools"]["why"])

    def test_social_melbourne(self):
        rows = self.rows({"tracks": [{"searches": [{"platform": "seek", "where": "Melbourne",
                                                    "keywords": "Social Worker"}]}]})
        self.assertEqual(next(iter(rows)), "ethicaljobs")
        self.assertNotIn("QLD", rows["jobtools"]["why"])
        self.assertNotIn("wagov", rows)

    def test_backpacker(self):
        rows = self.rows({"ranking": {"preferred_locations": ["Queensland"]},
                          "tracks": [{"title_include": ["Backpacker", "farm labourer"]}]})
        self.assertEqual(set(rows), {"gumtree", "backpackerjobboard", "indeed", "jora", "jobs_by_workable", "jobtools", "apsjobs"})
        self.assertEqual(rows["backpackerjobboard"]["status"], "alerts_only")

    def test_runtime_registry_and_restrictions(self):
        targets = {"locations_include": ["Brisbane", "Melbourne", "Sydney", "Hobart", "Darwin", "Canberra", "Adelaide"],
                   "tracks": [{"titles": ["Water Engineer", "Social Worker", "Casual"]}]}
        dynamic = "pageup dayforce actgov jobtools sagov ntgov apsjobs ethicaljobs gumtree".split()
        alerts = {"nswgov", "tasgov", "backpackerjobboard"}
        connectors = {"indeed", "jora", "jobs_by_workable"}
        for registered in (False, True):
            registry = dict.fromkeys([*dynamic, *alerts, *connectors], object()) if registered else {}
            with patch.dict(sources.REGISTRY, registry, clear=True):
                rows = self.rows(targets)
                for name in dynamic:
                    self.assertEqual(rows[name]["status"], "built" if registered else "planned")
                    self.assertEqual(rows[name]["search"] is not None, registered)
                for name in alerts | connectors:
                    self.assertIsNone(rows[name]["search"])
                    self.assertEqual(rows[name]["status"], "alerts_only" if name in alerts else "official connector")
                for name in ("dayforce", "ethicaljobs", "gumtree"):
                    self.assertTrue(rows[name]["flagged"])
                    self.assertIn("flagged", rows[name]["why"].lower())
        self.assertEqual(rows["gumtree"]["search"]["keywords"], "Casual")
        self.assertEqual(rows["ethicaljobs"]["search"]["keywords"], "Social Worker")
        self.assertEqual(rows["jobtools"]["search"]["board"], "vic")
        self.assertEqual(rows["sagov"]["search"]["location"], "Adelaide")
        self.assertIn("QLD", rows["apsjobs"]["search"]["state"])
        for name in ("pageup", "dayforce"):
            self.assertTrue(rows[name]["search"]["client"])
            self.assertTrue(rows[name]["search"]["company"])

    def test_proposal_uses_draft_and_intake_without_adding_searches(self):
        import mcp_server as mcp
        changes = {"tracks": [{"titles": ["Planner"]}], "locations_include": ["Adelaide"]}
        with patch.object(mcp, "inside", side_effect=lambda slug, path: path), \
                patch.object(mcp, "read_json", side_effect=[{}, {"employers": ["Monash"]}]), \
                patch.object(mcp, "proposal", return_value={"path": "draft"}) as save:
            result = mcp.propose_targets("demo", copy.deepcopy(changes), "review")
        self.assertEqual(save.call_args.args[2]["changes"], changes)
        self.assertEqual({r["source"] for r in result["source_suggestions"]}, {"sagov", "apsjobs"})

    def test_existing_across_tracks(self):
        rows = self.rows({"locations_include": ["WA", "Perth"], "tracks": [
            {"title_include": ["Planner"]}, {"searches": [{"platform": "wagov", "keywords": "GIS"}]}]})
        self.assertEqual(rows["wagov"]["search"]["keywords"], "Planner")
        rows = self.rows({"locations_include": ["WA"], "tracks": [
            {"titles": ["Planner"]}, {"searches": [{"platform": "WAGOV", "keywords": " planner ", "pages": 2}]}]})
        self.assertNotIn("wagov", rows)

    def test_public_workable_and_external_connector(self):
        targets = {"tracks": [{"titles": ["Casual"], "employers": [
            "https://apply.workable.com/acme/", "https://apply.workable.com/example/j/ABC/"]},
            {"searches": [{"platform": "workable", "account": "acme", "location": "Australia", "name": "ACME"}]}]}
        rows = self.rows(targets)
        self.assertEqual(rows["workable"]["search"],
                         {"platform": "workable", "account": "example", "location": "Australia"})
        for name in ("indeed", "jora", "jobs_by_workable"):
            self.assertEqual(rows[name]["status"], "official connector")
            self.assertIsNone(rows[name]["search"])
        targets["searches"] = [rows["workable"]["search"]]
        self.assertNotIn("workable", self.rows(targets))
        targets["searches"][0]["location"] = "Sydney"
        self.assertIn("workable", self.rows(targets))

    def test_same_client_different_label(self):
        targets = {"tracks": [{"employers": ["Monash"]}], "searches": [
            {"platform": "pageup", "client": "513", "portal": "cw", "lang": "en", "company": "Monash"}]}
        with patch.dict(sources.REGISTRY, {"pageup": object()}):
            self.assertNotIn("pageup", self.rows(targets))
            targets["searches"][0]["client"] = "949"
            self.assertEqual(self.rows(targets)["pageup"]["search"]["client"], "513")

    def test_other_states_and_employers(self):
        rows = self.rows({"locations_include": ["Adelaide", "NT", "Canberra", "Tasmania"]},
                         {"employers": ["Monash", "Sydney Water"]})
        self.assertEqual(set(rows), {"apsjobs", "actgov", "ntgov", "sagov", "tasgov"})
        self.assertEqual(rows["tasgov"]["status"], "alerts_only")
        self.assertIn("RSS", rows["actgov"]["why"])

    def test_location_filters_override_stale_search_locations(self):
        rows = self.rows({"filters": {"locations": ["Perth WA", "Adelaide SA"]}, "tracks": [{
            "titles": ["Water Engineer", "Social Worker"],
            "searches": [{"platform": "seek", "keywords": "water", "where": "Sydney NSW"}],
        }]}, {"employers": ["Sydney Water", "Melbourne Water"]})
        self.assertEqual(set(rows), {"wagov", "sagov", "apsjobs", "ethicaljobs"})
        self.assertEqual(rows["apsjobs"]["search"]["state"], ["SA", "WA"])

    def test_intake_preferred_locations_constrain_employer_suggestions(self):
        targets = {"tracks": [{"titles": ["Water Engineer"]}]}
        for field in ("locations_in_priority", "preferred_locations"):
            with self.subTest(field=field):
                rows = self.rows(targets, {"preferences": {field: ["Western Australia", "South Australia"]}})
                self.assertEqual(set(rows), {"wagov", "sagov", "apsjobs"})
        rows = self.rows(targets, {"preferred_locations": ["Victoria"]})
        self.assertEqual(rows["pageup"]["search"]["company"], "Melbourne Water")
        self.assertNotIn("dayforce", rows)
        rows = self.rows(targets, {"preferences": {"locations_in_priority": ["New South Wales"]}})
        self.assertEqual(rows["dayforce"]["search"]["company"], "Sydney Water")
        self.assertNotIn("pageup", rows)

    def test_next_unconfigured_query(self):
        rows = self.rows({"locations_include": ["WA"], "tracks": [
            {"titles": ["Planner", "GIS analyst"], "searches": [{"platform": "wagov", "keywords": "Planner"}]}]})
        self.assertEqual(rows["wagov"]["search"]["keywords"], "GIS analyst")

    def test_no_signal(self):
        self.assertEqual(suggest({"exclude_title": ["analyst"], "tracks": [{"title_include": ["artist"]}]}), [])
