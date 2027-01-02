"""Shared plan expansion and page scheduling with offline sources and a temporary job database."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import discover
import jobdb
import sources
from search_plan import expand_search_plan, search_plan_errors


def plan(*platforms):
    return {"platforms": list(platforms), "locations": [{"id": "wa", "seek": "Western Australia WA",
                                                         "linkedin": "Western Australia, Australia"}],
            "terms": [{"keywords": "gis", "track": "mapping", "max_pages": 3}]}


class TestExpansion(unittest.TestCase):
    def test_cross_product_missing_locations_and_duplicate_tracks(self):
        data = plan("seek", "linkedin", "wagov", "seek")
        data["window_days"] = 4
        data["locations"] += [{"id": "sa", "seek": "Adelaide SA"}, data["locations"][0].copy()]
        data["terms"] += [{"keywords": "gis", "track": "survey", "max_pages": 4},
                          {"keywords": "environmental", "track": "survey"}]
        before = deepcopy(data)
        result = expand_search_plan(data, sources.REGISTRY)
        self.assertEqual(data, before)
        self.assertEqual([(s["platform"], s["keywords"], s.get("where") or s.get("location")) for s in result],
                         [("seek", "gis", "Western Australia WA"), ("seek", "gis", "Adelaide SA"),
                          ("seek", "environmental", "Western Australia WA"), ("seek", "environmental", "Adelaide SA"),
                          ("linkedin", "gis", "Western Australia, Australia"),
                          ("linkedin", "environmental", "Western Australia, Australia"),
                          ("wagov", "gis", None), ("wagov", "environmental", None)])
        self.assertEqual(result[0]["track"], "mapping")
        self.assertEqual(result[0]["tracks"], ["mapping", "survey"])
        self.assertEqual([s["max_pages"] for s in result], [4, 4, 2, 2, 4, 2, 4, 2])
        self.assertEqual([s["pages"] for s in result if s["platform"] == "wagov"], [4, 2])
        self.assertTrue(all(s["window_days"] == 4 for s in result))


    def test_first_terms_run_in_every_place_before_the_others(self):
        data = plan("seek", "wagov")
        data["locations"] = [{"id": "wa", "seek": "Western Australia WA"}, {"id": "sa", "seek": "Adelaide SA"}]
        data["terms"] = [{"keywords": "compliance", "track": "mapping"}, {"keywords": "gis", "track": "mapping", "first": True}]
        self.assertEqual({(s["platform"], s["keywords"], s.get("where")): s["stage"] for s in expand_search_plan(data, sources.REGISTRY)},
                         {("seek", "gis", "Western Australia WA"): 0, ("seek", "gis", "Adelaide SA"): 1,
                          ("seek", "compliance", "Western Australia WA"): 2, ("seek", "compliance", "Adelaide SA"): 3,
                          ("wagov", "gis", None): 0, ("wagov", "compliance", None): 2})
        targets = {"tracks": [{"id": "mapping"}], "search_plan": data}
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"JOB_CANDIDATES_DIR": tmp, "JOB_DATA_DIR": tmp}), \
                patch("discover.fetch", return_value=[]) as fetch, patch("discover.time.sleep"):
            (Path(tmp) / "ana").mkdir()
            (Path(tmp) / "ana/targets.json").write_text(json.dumps(targets))
            discover.discover("ana", 3, dry=True)
        self.assertEqual([c.args[0]["stage"] for c in fetch.call_args_list], [0, 0, 1, 2, 2, 3])
        del data["terms"][1]["first"]
        self.assertFalse(any("stage" in s for s in expand_search_plan(data, sources.REGISTRY)))
        data["terms"][1]["first"] = "yes"
        self.assertEqual(search_plan_errors(targets, sources.REGISTRY), ["search_plan.terms[1].first must be true or false"])

    def test_term_locations_limit_where_a_term_runs(self):
        data = plan("seek", "linkedin", "wagov")
        data["locations"] = [{"id": "wa", "seek": "Western Australia WA", "linkedin": "Western Australia, Australia"},
                             {"id": "sa", "seek": "Adelaide SA", "linkedin": "Adelaide, South Australia, Australia"}]
        data["terms"] = [{"keywords": "gis", "track": "mapping"},
                         {"keywords": "safety", "track": "mapping", "locations": ["wa"]}]
        result = expand_search_plan(data, sources.REGISTRY)
        self.assertEqual([(s["platform"], s["keywords"], s.get("where") or s.get("location")) for s in result],
                         [("seek", "gis", "Western Australia WA"), ("seek", "gis", "Adelaide SA"),
                          ("seek", "safety", "Western Australia WA"),
                          ("linkedin", "gis", "Western Australia, Australia"),
                          ("linkedin", "gis", "Adelaide, South Australia, Australia"),
                          ("linkedin", "safety", "Western Australia, Australia"),
                          ("wagov", "gis", None), ("wagov", "safety", None)])
        data["terms"][1]["locations"] = ["nt"]
        errors = search_plan_errors({"tracks": [{"id": "mapping"}], "search_plan": data}, sources.REGISTRY)
        self.assertTrue(any("locations must list ids" in e for e in errors), errors)


class TestDiscovery(unittest.TestCase):
    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        tmp = Path(temp_dir.name)
        self.path = tmp / "fictional"
        self.path.mkdir()
        self.patch_env = patch.dict(os.environ, {"JOB_DATA_DIR": str(tmp), "JOB_CANDIDATES_DIR": str(tmp),
                                                "JOB_PRIVATE_DIR": str(tmp / "private")})
        self.patch_env.start()
        self.addCleanup(self.patch_env.stop)
        spacing = patch("discover.time.sleep")
        spacing.start()
        self.addCleanup(spacing.stop)
        network = patch("sources.base.http_get", side_effect=AssertionError("Unexpected HTTP request"))
        network.start()
        self.addCleanup(network.stop)

    def targets(self, search_plan=None, searches=None):
        targets = {"tracks": [{"id": "mapping"}]}
        if search_plan is not None:
            targets["search_plan"] = search_plan
        if searches is not None:
            targets["tracks"][0]["searches"] = searches
        (self.path / "targets.json").write_text(json.dumps(targets), encoding="utf-8")
        return targets

    @staticmethod
    def ads(platform, start, count):
        return [{"platform": platform, "id": str(i), "key": f"{platform}:{i}"} for i in range(start, start + count)]

    def test_first_pages_before_extras_and_stop_at_cap_short_page_or_known_ads(self):
        config = plan("seek", "linkedin", "wagov")
        config["window_days"] = 4
        config["locations"].append({"id": "sa", "seek": "Adelaide SA"})
        targets = self.targets(config)
        known = self.ads("seek", 0, 15) + self.ads("linkedin", 0, 6) + self.ads("wagov", 0, 20)
        jobdb.record_seen("fictional", known, "2026-12-21")
        jobdb.record_triage("fictional", known, [],
                            [{"key": j["key"], "reason": "title does not match any target track"} for j in known], targets)
        calls = []

        def fetch(search, age):
            platform, page = search["platform"], search["page"]
            place = search.get("where")
            calls.append((platform, place, page, age))
            count = {"seek": 20, "linkedin": 10, "wagov": 20}[platform]
            if place == "Adelaide SA":
                return self.ads(platform, 100, 19)  # enough new ads, but the page is short
            if page == 2 and platform == "wagov":
                return []
            return self.ads(platform, (page - 1) * count, count)

        with patch.object(discover, "fetch", fetch):
            result = discover.discover("fictional", 8, dry=True)
        self.assertEqual(calls, [("seek", "Western Australia WA", 1, 4), ("seek", "Adelaide SA", 1, 4),
                                 ("linkedin", None, 1, 4), ("wagov", None, 1, 4),
                                 ("seek", "Western Australia WA", 2, 4), ("wagov", None, 2, 4),
                                 ("seek", "Western Australia WA", 3, 4)])
        self.assertEqual([r["pages_read"] for r in result["searches"]], [3, 1, 1, 2])
        self.assertEqual(result["searches"][0]["already_known"], 15)
        self.assertIn("60 ads, 45 new, 15 already seen · 3 pages read", discover.search_line(result["searches"][0]))

    def test_budget_refusal_on_second_page_is_deferred_without_losing_other_searches(self):
        self.targets(plan("seek", "linkedin"))
        (self.path / "methods.json").write_text(json.dumps({"seek": {"read": "browser"}}), encoding="utf-8")
        calls = []

        def fetch(search, age):
            platform, page = search["platform"], search["page"]
            calls.append((platform, page))
            if platform == "seek" and page == 2:
                return [{"_error": "seek gis: browser search budget reached"}]
            return self.ads(platform, 0, 20 if platform == "seek" else 10)

        self.addCleanup(sources.seek.start_run)
        with patch.object(discover, "fetch", fetch):
            result = discover.discover("fictional", 3, dry=True)
        self.assertEqual(calls, [("seek", 1), ("linkedin", 1), ("seek", 2), ("linkedin", 2)])
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["blocked_platforms"], [])
        seek, linkedin = result["searches"]
        self.assertTrue(seek["deferred"])
        self.assertEqual(seek["pages_read"], 1)
        self.assertEqual((linkedin["pages_read"], linkedin["returned"]), (2, 10))  # repeated page stops pagination

    def test_retry_stays_on_the_same_page_before_any_extra_pages(self):
        self.targets(plan("seek", "linkedin"))
        calls = []

        def fetch(search, age):
            platform, page = search["platform"], search["page"]
            calls.append((platform, page))
            if calls == [("seek", 1)]:
                return [{"_error": "seek gis: HTTP 503"}]
            return self.ads(platform, 0, 20) if page == 1 and platform == "seek" else []

        with patch.object(discover, "fetch", fetch), patch.object(discover, "RETRY_WAITS", [0]):
            result = discover.discover("fictional", 3, dry=True)
        self.assertEqual(calls, [("seek", 1), ("linkedin", 1), ("seek", 1), ("seek", 2)])
        self.assertEqual(result["retried"], ["gis"])
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["searches"][0]["pages_read"], 2)

    def test_legacy_searches_keep_their_age_and_single_page_default(self):
        legacy = {"platform": "linkedin", "keywords": "cartographer"}
        self.targets(searches=[legacy])
        with patch.object(discover, "fetch", return_value=self.ads("linkedin", 0, 10)) as fetch:
            result = discover.discover("fictional", 8, dry=True)
        fetch.assert_called_once_with(legacy | {"page": 1}, 8)
        self.assertEqual(result["searches"][0]["pages_read"], 1)

        config = plan("linkedin") | {"window_days": 4}
        self.targets(config, searches=[legacy])
        with patch.object(discover, "fetch", return_value=[]) as fetch:
            discover.discover("fictional", 8, dry=True)
        self.assertEqual([(call.args[0]["keywords"], call.args[1]) for call in fetch.call_args_list],
                         [("cartographer", 8), ("gis", 4)])

        self.targets()
        with patch.object(discover, "fetch") as fetch:
            result = discover.discover("fictional", 8, dry=True)
        fetch.assert_not_called()
        self.assertEqual(result["searches"], [])


class TestSourcePages(unittest.TestCase):
    def test_linkedin_offset_and_window(self):
        search = {"keywords": "gis", "location": "Adelaide, South Australia, Australia"}
        with patch("sources.base.http_get", return_value=(200, "")) as get:
            sources.linkedin.search(search, 3)
            sources.linkedin.search(search | {"page": 2}, 4)
            sources.linkedin.search(search | {"page": 5}, 4)
        queries = [parse_qs(urlsplit(call.args[0]).query) for call in get.call_args_list]
        self.assertEqual([q["start"] for q in queries], [["0"], ["10"], ["40"]])
        self.assertEqual([q["f_TPR"] for q in queries], [["r259200"], ["r345600"], ["r345600"]])

    def test_seek_api_uses_page_and_rounds_plan_window(self):
        search = {"keywords": "gis"}
        legacy = sources.seek.search_url(search, 4)
        planned = sources.seek.search_url(search | {"page": 3, "window_days": 4}, 4)
        self.assertEqual(parse_qs(urlsplit(legacy).query)["daterange"], ["4"])
        query = parse_qs(urlsplit(planned).query)
        self.assertEqual((query["page"], query["daterange"]), (["3"], ["7"]))

    def test_wagov_reads_just_the_requested_page_in_discovery(self):
        with patch("sources.base.http_get", return_value=(200, "")) as get:
            self.assertEqual(sources.wagov.search({"keywords": "gis", "page": 2, "pages": 4}, 4), [])
        get.assert_called_once()
        self.assertEqual(parse_qs(urlsplit(get.call_args.args[0]).query), {"query": ["gis"], "page": ["2"]})
