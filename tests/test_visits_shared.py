"""Visits, shared directory of employer addresses (reference/places/<city>.json): used as a fallback after the
candidate's own places, flagged when old, and fed by `share`, which publishes company facts only. No network: the
shared directory is a temp folder (visits.SHARED_DIR) and geocoding is mocked."""
import contextlib
import io
import json
import os
import sys
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_visits import VBase, ago  # noqa: E402


class SBase(VBase):
    def setUp(self):
        super().setUp()
        self.shared_dir = self.tmp / "shared-places"
        self.sp = unittest.mock.patch.object(self.v, "SHARED_DIR", self.shared_dir)
        self.sp.start()
        self.v._shared_cache.clear()

    def tearDown(self):
        self.sp.stop()
        self.v._shared_cache.clear()
        super().tearDown()

    @property
    def sfile(self):
        return self.shared_dir / "perth.json"

    def put_shared(self, places, city="Perth", raw=None):
        self.shared_dir.mkdir(parents=True, exist_ok=True)
        text = raw if raw is not None else json.dumps({"version": 1, "city": city, "places": places})
        (self.shared_dir / f"{city.lower()}.json").write_text(text, encoding="utf-8")

    def shared_rec(self, company, lat=-31.95, lon=115.86, verified=None, address="1 St Georges Tce, Perth WA 6000", **extra):
        return {"company": company, "address": address, "lat": lat, "lon": lon, "verified": verified or ago(10), **extra}

    def place_of(self, company, city="Perth"):
        res = self.v.places("ana", city)
        return next(c for c in res["companies"] if c["company"] == company)["place"]

    def run_cli(self, *args):
        buf = io.StringIO()
        code = 0
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()), \
                unittest.mock.patch.object(sys, "argv", ["visits.py", "ana", *args]):
            try:
                self.v.main()
            except SystemExit as e:
                code = e.code or 0
        return code, buf.getvalue()


class TestFallback(SBase):
    def test_shared_place_is_used_as_exact_with_source_shared(self):
        self.ad("Acme Pty Ltd")
        self.put_shared({self.v.ckey("Acme"): self.shared_rec("Acme", zone="CBD")})
        p = self.place_of("Acme Pty Ltd")
        self.assertEqual((p["confidence"], p["source"], p["lat"], p["lon"], p["zone"]), ("exact", "shared", -31.95, 115.86, "CBD"))
        self.assertEqual(p["address"], "1 St Georges Tce, Perth WA 6000")
        self.assertEqual((p["verified"], p["stale"]), (ago(10), False))
        self.assertEqual(self.v.places("ana", "Perth")["missing"], 0)

    def test_no_shared_entry_means_no_place(self):
        self.ad("Acme")
        self.put_shared({self.v.ckey("Other"): self.shared_rec("Other")})
        self.assertIsNone(self.place_of("Acme"))
        self.assertEqual(self.v.places("ana", "Perth")["missing"], 1)

    def test_other_city_file_is_not_used(self):
        self.ad("Acme")
        self.put_shared({self.v.ckey("Acme"): self.shared_rec("Acme")}, city="Adelaide")
        self.assertIsNone(self.place_of("Acme"))

    def test_own_exact_place_wins(self):
        self.ad("Acme")
        self.put_shared({self.v.ckey("Acme"): self.shared_rec("Acme")})
        self.v.set_coords("ana", "Acme", "Perth", -32.0, 116.0, "9 Mine St")
        p = self.place_of("Acme")
        self.assertEqual((p["address"], p["lat"], p["source"]), ("9 Mine St", -32.0, "manual"))
        self.assertNotIn("stale", p)

    def test_own_guess_or_place_without_point_yields_to_shared(self):
        self.ad("Acme")
        self.ad("Beta")
        self.put_shared({self.v.ckey("Acme"): self.shared_rec("Acme"), self.v.ckey("Beta"): self.shared_rec("Beta", lat=-31.0)})
        self.v._store_place("ana", "Acme", "Perth", lat=-33.0, lon=117.0, source="nominatim", confidence="approx", address="guess")
        self.v._store_place("ana", "Beta", "Perth", lat=None, lon=None, source="manual", confidence="approx", address="typed")
        self.assertEqual((self.place_of("Acme")["source"], self.place_of("Acme")["lat"]), ("shared", -31.95))
        self.assertEqual((self.place_of("Beta")["source"], self.place_of("Beta")["lat"]), ("shared", -31.0))

    def test_locate_only_looks_up_employers_without_coordinates_after_both(self):
        for n in ("Shared Co", "Own Co", "Nowhere Co"):
            self.ad(n)
        self.put_shared({self.v.ckey("Shared Co"): self.shared_rec("Shared Co")})
        self.v.set_coords("ana", "Own Co", "Perth", -32.0, 116.0)
        asked = []

        def fake(q):
            asked.append(q)
            return None
        with unittest.mock.patch.object(self.v, "geocode", side_effect=fake):
            res = self.v.locate("ana", "Perth")
        self.assertEqual(res, {"found": 0, "missing": ["Nowhere Co"]})
        self.assertEqual([q for q in asked if "Co" in q], ["Nowhere Co, Perth, Australia"])

    def test_list_output_marks_shared_places(self):
        self.ad("Acme")
        self.ad("Old Co")
        self.put_shared({self.v.ckey("Acme"): self.shared_rec("Acme"),
                         self.v.ckey("Old Co"): self.shared_rec("Old Co", verified=ago(400))})
        code, out = self.run_cli("list", "--city", "Perth")
        self.assertEqual(code, 0)
        self.assertIn("[shared]", out)
        self.assertIn("[shared, stale: re-check]", out)


class TestBrokenSharedFile(SBase):
    def test_broken_files_mean_no_shared_places(self):
        self.ad("Acme")
        for raw in ("{not json", "", "[]", '"x"', '{"places": []}', '{"places": 3}', "\x00\x01", "[" * 100000):
            self.put_shared(None, raw=raw)
            self.v._shared_cache.clear()
            self.assertIsNone(self.place_of("Acme"), raw[:20])
            self.assertEqual(self.v.shared_places("Perth"), {})

    def test_unreadable_bytes_do_not_raise(self):
        self.ad("Acme")
        self.shared_dir.mkdir(parents=True)
        self.sfile.write_bytes(b"\xff\xfe\x00bad")
        self.assertIsNone(self.place_of("Acme"))

    def test_bad_entries_are_dropped_good_ones_kept(self):
        self.ad("Acme")
        self.ad("Beta")
        k = self.v.ckey
        self.put_shared({k("Acme"): self.shared_rec("Acme"),
                         k("Beta"): self.shared_rec("Beta", lat="north"),
                         "NOADDR": self.shared_rec("N", address=""), "STR": "text", "NUM": 5,
                         "BIGLAT": self.shared_rec("B", lat=999), "NAN": self.shared_rec("B", lon=float("nan"))})
        self.assertEqual(set(self.v.shared_places("Perth")), {k("Acme")})
        self.assertIsNone(self.place_of("Beta"))

    def test_missing_directory_or_file(self):
        self.ad("Acme")
        self.assertFalse(self.shared_dir.exists())
        self.assertIsNone(self.place_of("Acme"))
        self.assertEqual(self.v.shared_places(""), {})


class TestStaleAndCache(SBase):
    def test_older_than_a_year_is_flagged_but_still_used(self):
        for n in ("Fresh", "Year", "Old", "Undated", "BadDate"):
            self.ad(n)
        k = self.v.ckey
        self.put_shared({k("Fresh"): self.shared_rec("Fresh", verified=ago(364)),
                         k("Year"): self.shared_rec("Year", verified=ago(365)),
                         k("Old"): self.shared_rec("Old", verified=ago(366)),
                         k("Undated"): {**self.shared_rec("Undated"), "verified": None},
                         k("BadDate"): self.shared_rec("BadDate", verified="13/13/2020")})
        got = {n: self.place_of(n) for n in ("Fresh", "Year", "Old", "Undated", "BadDate")}
        self.assertEqual({n: p["stale"] for n, p in got.items()},
                         {"Fresh": False, "Year": False, "Old": True, "Undated": True, "BadDate": True})
        self.assertTrue(all(p["source"] == "shared" and p["lat"] is not None for p in got.values()))
        self.assertEqual(got["Old"]["verified"], ago(366))

    def test_cached_until_the_file_changes(self):
        self.put_shared({"A": self.shared_rec("A")})
        first = self.v.shared_places("Perth")
        self.assertIs(self.v.shared_places("Perth"), first)                    # no second parse
        with unittest.mock.patch.object(Path, "read_text", side_effect=AssertionError("re-read")):
            self.v.shared_places("Perth")
        self.put_shared({"A": self.shared_rec("A"), "B": self.shared_rec("B")})
        st = self.sfile.stat()
        os.utime(self.sfile, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
        self.assertEqual(set(self.v.shared_places("Perth")), {"A", "B"})
        self.sfile.unlink()
        self.assertEqual(self.v.shared_places("Perth"), {})

    def test_city_names_with_spaces_map_to_a_file_name(self):
        self.assertEqual(self.v._shared_file("Gold Coast").name, "gold-coast.json")
        self.assertEqual(self.v._shared_file("perth").name, "perth.json")
        self.assertIsNone(self.v._shared_file("  "))


class TestShare(SBase):
    def setUp(self):
        super().setUp()
        self.v.set_coords("ana", "Acme Pty Ltd", "Perth", -31.95, 115.86, "1 St Georges Tce, Perth WA 6000")
        self.v._store_place("ana", "Acme Pty Ltd", "Perth", zone="CBD", note="SECRET-NOTE reception is rude")
        self.v.set_details("ana", "Acme Pty Ltd", "Perth", note="SECRET-VISIT-NOTE", contact="SECRET-CONTACT Sarah 0400 000 000")
        self.v.set_stage("ana", "Acme Pty Ltd", "Perth", "received", "SECRET-STAGE-NOTE")
        self.v.set_coords("ana", "Beta Mining", "Perth", -31.9, 115.8, "2 Hay St, Perth WA 6000")
        self.v._store_place("ana", "Guess Co", "Perth", lat=-31.0, lon=115.0, source="nominatim", confidence="approx", address="g")
        self.v._store_place("ana", "NoAddr Co", "Perth", lat=-31.0, lon=115.0, confidence="exact", address="")
        self.v._store_place("ana", "NoPoint Co", "Perth", lat=None, lon=None, confidence="exact", address="3 X St")
        self.v.set_coords("ana", "Adelaide Co", "Adelaide", -34.9, 138.6, "4 King William St, Adelaide SA")

    def shared(self):
        return json.loads(self.sfile.read_text(encoding="utf-8"))

    def test_share_writes_company_facts_only(self):
        res = self.v.share("ana", "Perth")
        self.assertEqual((res["added"], res["updated"], res["skipped"]), (2, 0, 3))
        self.assertTrue(res["file"].endswith("perth.json"))
        text = self.sfile.read_text(encoding="utf-8")
        for secret in ("SECRET", "Sarah", "0400", "received", "history", "contact", "note", "stage", "candidates", '"ana"',
                       "nominatim", "manual", "confidence", "source"):
            self.assertNotIn(secret, text, secret)
        data = json.loads(text)
        self.assertEqual(set(data), {"version", "city", "places"})
        self.assertEqual((data["version"], data["city"]), (1, "Perth"))
        k = self.v.ckey("Acme Pty Ltd")
        self.assertEqual(data["places"][k], {"company": "Acme Pty Ltd", "address": "1 St Georges Tce, Perth WA 6000",
                                             "lat": -31.95, "lon": 115.86, "zone": "CBD", "verified": self.v.today()})
        beta = data["places"][self.v.ckey("Beta Mining")]
        self.assertEqual(set(beta), {"company", "address", "lat", "lon", "verified"})          # zone is optional
        self.assertEqual(set(data["places"]), {k, self.v.ckey("Beta Mining")})                  # no approx, no gaps, no other city

    def test_file_is_sorted_and_stable(self):
        self.v.share("ana", "Perth")
        first = self.sfile.read_text(encoding="utf-8")
        self.assertTrue(first.endswith("}\n"))
        self.assertEqual(first, json.dumps(json.loads(first), ensure_ascii=False, indent=1, sort_keys=True) + "\n")
        res = self.v.share("ana", "Perth")                                                       # again: nothing changes
        self.assertEqual((res["added"], res["updated"], res["skipped"]), (0, 0, 5))
        self.assertEqual(self.sfile.read_text(encoding="utf-8"), first)

    def test_adds_only_missing_and_updates_older_ones(self):
        k, kb = self.v.ckey("Acme Pty Ltd"), self.v.ckey("Beta Mining")
        self.put_shared({k: self.shared_rec("Acme", lat=-1.0, lon=1.0, verified=ago(30), address="old address"),
                         kb: self.shared_rec("Beta Mining", lat=-2.0, lon=2.0, verified=self.v.today(), address="shared wins"),
                         "KEEP": self.shared_rec("Someone Else", verified=ago(900))})
        res = self.v.share("ana", "Perth")
        self.assertEqual((res["added"], res["updated"], res["skipped"]), (0, 1, 4))
        places = self.shared()["places"]
        self.assertEqual(places[k]["address"], "1 St Georges Tce, Perth WA 6000")                # older: replaced
        self.assertEqual(places[k]["verified"], self.v.today())
        self.assertEqual(places[kb]["address"], "shared wins")                                   # same date: kept
        self.assertEqual(places["KEEP"]["company"], "Someone Else")                              # others untouched
        self.assertEqual(len(places), 3)

    def test_newer_shared_place_is_not_overwritten_and_undated_one_is(self):
        k, kb = self.v.ckey("Acme Pty Ltd"), self.v.ckey("Beta Mining")
        self.put_shared({k: self.shared_rec("Acme", verified="2999-01-01", address="future"),
                         kb: {"company": "Beta Mining", "address": "x", "lat": 1, "lon": 2}})
        res = self.v.share("ana", "Perth")
        self.assertEqual((res["added"], res["updated"]), (0, 1))
        places = self.shared()["places"]
        self.assertEqual(places[k]["address"], "future")
        self.assertEqual(places[kb]["address"], "2 Hay St, Perth WA 6000")

    def test_dry_run_writes_nothing(self):
        res = self.v.share("ana", "Perth", dry_run=True)
        self.assertEqual((res["added"], res["updated"], res["skipped"]), (2, 0, 3))
        self.assertFalse(self.shared_dir.exists())
        k = self.v.ckey("Acme Pty Ltd")
        self.put_shared({k: self.shared_rec("Acme", verified=ago(30), address="old")})
        before = self.sfile.read_text(encoding="utf-8")
        res = self.v.share("ana", "Perth", dry_run=True)
        self.assertEqual((res["added"], res["updated"]), (1, 1))
        self.assertEqual(self.sfile.read_text(encoding="utf-8"), before)
        self.assertEqual([p.name for p in self.shared_dir.iterdir()], ["perth.json"])           # no temp files left

    def test_share_refuses_to_overwrite_a_broken_file(self):
        self.put_shared(None, raw="{broken")
        res = self.v.share("ana", "Perth")
        self.assertIs(res["ok"], False)
        self.assertEqual(self.sfile.read_text(encoding="utf-8"), "{broken")

    def test_shared_places_come_back_through_the_fallback(self):
        self.v.share("ana", "Perth")
        (self.d / "places.json").unlink()                                                        # a new person: nothing of their own
        self.ad("Acme Pty Ltd")
        p = self.place_of("Acme Pty Ltd")
        self.assertEqual((p["source"], p["confidence"], p["stale"]), ("shared", "exact", False))

    def test_cli_share_and_dry_run(self):
        code, out = self.run_cli("share", "--city", "Perth", "--dry-run")
        self.assertEqual((code, set(json.loads(out))), (0, {"added", "updated", "skipped", "file"}))
        self.assertFalse(self.sfile.exists())
        code, out = self.run_cli("share", "--city", "Perth")
        self.assertEqual((code, json.loads(out)["added"]), (0, 2))
        self.assertTrue(self.sfile.exists())
        code, out = self.run_cli("share")                                                        # the city is required
        self.assertNotEqual(code, 0)
        self.put_shared(None, raw="nope")
        code, out = self.run_cli("share", "--city", "Perth")
        self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
