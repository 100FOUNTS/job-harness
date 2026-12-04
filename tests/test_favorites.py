"""Favourite companies: favorites.py, the panel's data (stars on cards and companies, the list with its counts) and POST /favorite."""
import json
import os
import sys
import threading
import unittest
import unittest.mock
import urllib.error
import urllib.request

from test_core import Base, ROOT

sys.path.insert(0, str(ROOT / "scripts"))


class TestFavoritesStore(Base):
    def test_add_is_by_whole_normalised_name_and_keeps_the_first_spelling(self):
        import favorites
        favorites.add("ana", "ACME Pty Ltd", "met them at the expo")
        favorites.add("ana", "  acme  ")                                 # same company: no duplicate, note kept
        favorites.add("ana", "Acme Australia")                           # another company
        self.assertEqual([(c["name"], c["note"]) for c in favorites.load("ana")],
                         [("ACME Pty Ltd", "met them at the expo"), ("Acme Australia", "")])
        favorites.add("ana", "Acme", note="")                            # an explicit note replaces it
        self.assertEqual(favorites.load("ana")[0]["note"], "")

    def test_remove(self):
        import favorites
        favorites.add("ana", "Kerman Contracting Limited")
        self.assertFalse(favorites.remove("ana", "Someone Else"))
        self.assertTrue(favorites.remove("ana", "kerman contracting"))
        self.assertEqual(favorites.load("ana"), [])

    def test_empty_name_is_refused(self):
        import favorites
        with self.assertRaises(SystemExit):
            favorites.add("ana", " .. ")


class TestPanelFavorites(Base):
    def seed(self):
        from tracker import add, set_status
        add("ana", {"key": "seek:1", "title": "Project Coordinator", "company": "Kerman Contracting Pty Ltd", "url": "u1", "platform": "seek", "fit": 90})
        add("ana", {"key": "seek:2", "title": "Engineer", "company": "Kerman Contracting", "url": "u2", "platform": "seek", "fit": 70})
        add("ana", {"key": "seek:3", "title": "Officer", "company": "Other Co", "url": "u3", "platform": "seek", "fit": 60})
        for k in ("seek:1", "seek:2", "seek:3"):
            set_status("ana", k, "prepared")
        set_status("ana", "seek:2", "submitted")

    def data(self):
        import panel
        with unittest.mock.patch.dict(os.environ, {"JOB_PACKAGE_DIR": str(self.tmp / "pkgs")}):
            return panel.data("ana")

    def test_cards_are_starred_and_the_list_counts_the_board(self):
        import favorites
        self.seed()
        favorites.add("ana", "Kerman Contracting Limited", "call the site manager")
        favorites.add("ana", "No Ads Yet")
        d = self.data()
        self.assertEqual({a["key"]: a["fav"] for a in d["apps"]}, {"seek:1": True, "seek:2": True, "seek:3": False})
        kerman, empty = d["favorites"]
        self.assertEqual((kerman["name"], kerman["note"]), ("Kerman Contracting Limited", "call the site manager"))
        self.assertEqual((kerman["cols"]["todo"], kerman["cols"]["sent"]), (1, 1))
        self.assertTrue(kerman["last"])
        self.assertEqual((empty["cols"], empty["ads"], empty["priority"]), ({"todo": 0, "sent": 0, "interview": 0, "offer": 0, "closed": 0}, 0, None))

    def test_no_favourites(self):
        self.seed()
        d = self.data()
        self.assertEqual(d["favorites"], [])
        self.assertFalse(any(a["fav"] for a in d["apps"]))

    def test_post_favorite(self):
        import favorites
        import panel
        from http.server import ThreadingHTTPServer
        srv = ThreadingHTTPServer(("127.0.0.1", 0), panel.Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{srv.server_port}/favorite"

        def post(body, token=panel.TOKEN):
            req = urllib.request.Request(url, data=json.dumps({"slug": "ana", **body}).encode(), headers={"X-Panel-Token": token})
            try:
                return json.loads(urllib.request.urlopen(req).read())
            except urllib.error.HTTPError as e:
                with e:
                    return {"code": e.code, **(json.loads(e.read() or b"{}") if e.code != 403 else {})}

        try:
            self.assertTrue(post({"company": "Kerman", "on": True, "note": "follow up in Jan"})["ok"])
            self.assertEqual(favorites.load("ana")[0]["note"], "follow up in Jan")
            self.assertTrue(post({"company": "kerman", "on": True, "note": "called"})["ok"])          # same company: note updated
            self.assertEqual([(c["name"], c["note"]) for c in favorites.load("ana")], [("Kerman", "called")])
            self.assertEqual(post({"company": "Kerman", "on": "yes"})["code"], 400)
            self.assertEqual(post({"company": "", "on": True})["code"], 400)
            self.assertEqual(post({"company": "x" * 201, "on": True})["code"], 400)
            self.assertEqual(post({"company": "Kerman", "on": False}, token="wrong")["code"], 403)
            self.assertEqual(post({"company": "Kerman", "on": False}), {"ok": True, "removed": True})
            self.assertEqual(favorites.load("ana"), [])
        finally:
            srv.shutdown(); srv.server_close()


if __name__ == "__main__":
    unittest.main()
