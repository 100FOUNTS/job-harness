"""Read-only views see the searches a search_plan expands to (profile, alerts, links)."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import candidate_profile
from search_plan import plan_searches

TARGETS = {
    "tracks": [{"id": "mapping", "title_include": ["gis"]}, {"id": "safety", "title_include": ["safety"]}],
    "search_plan": {"platforms": ["seek", "linkedin"], "window_days": 3,
                    "locations": [{"id": "wa", "seek": "Western Australia WA", "linkedin": "Western Australia, Australia"}],
                    "terms": [{"keywords": "gis", "track": "mapping"}, {"keywords": "hse", "track": "safety", "max_pages": 1}]},
}


class TestPlanVisibility(unittest.TestCase):
    def test_plan_searches_expand_and_ignore_an_invalid_plan(self):
        self.assertEqual({(s["platform"], s["keywords"]) for s in plan_searches(TARGETS)},
                         {("seek", "gis"), ("linkedin", "gis"), ("seek", "hse"), ("linkedin", "hse")})
        self.assertEqual(plan_searches({"tracks": []}), [])
        bad = {**TARGETS, "search_plan": {**TARGETS["search_plan"], "platforms": ["nowhere"]}}
        self.assertEqual(plan_searches(bad), [])

    def test_profile_lists_plan_searches_under_their_track(self):
        tracks = {t["id"]: t for t in candidate_profile.searches(TARGETS)["tracks"]}
        self.assertEqual({(s["platform"], s["what"]) for s in tracks["mapping"]["searches"]}, {("seek", "gis"), ("linkedin", "gis")})
        self.assertEqual(len(tracks["safety"]["searches"]), 2)


if __name__ == "__main__":
    unittest.main()
