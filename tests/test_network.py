"""LinkedIn export import, employer matching and private reach-out drafts."""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
CSV = ROOT / "tests" / "fixtures" / "linkedin-connections.csv"
sys.path.insert(0, str(ROOT / "scripts"))
import jobdb
import mcp_server
import network
import panel
import prepare
import reachout
import tracker


def enter(case, manager):
    """TestCase.enterContext for Python 3.9 (it only exists from 3.11)."""
    value = manager.__enter__()
    case.addCleanup(manager.__exit__, None, None, None)
    return value


class NetworkTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.person = self.root / "candidates" / "example"
        sample = ROOT / "candidates" / "example"
        for name in ("intake.json", "targets.json", "docs/cv_main.json", "docs/cover_letter.json"):
            path = self.person / name
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(sample / name, path)
        enter(self, patch.dict(os.environ, JOB_DATA_DIR=temp.name, JOB_CANDIDATES_DIR=str(self.person.parent),
                                     JOB_PACKAGE_DIR=str(self.root / "packages"), JOB_UPDATE_CHECK="0"))
        self.store = self.person / "network.json"
        self.ad("west", "Westco")
        self.ad("west-published", "Westco Pty Ltd", description="Email careers@westco.invalid.")
        self.ad("cost", "Costal Works Ltd", verdict="dropped")
        self.ad("film", "Filmworks", verdict="dropped")
        tracker.add("example", {"key": "cost", "company": "Costal Works Ltd", "title": "Surveyor",
                                "url": "https://test.invalid/cost", "platform": "seek"})

    def ad(self, key, company, title="Surveyor", description="", verdict="shortlisted"):
        with jobdb.connect("example") as db:
            db.execute("INSERT INTO jobs(key,company,title,description,verdict,url) VALUES(?,?,?,?,?,?)",
                       (key, company, title, description, verdict, f"https://test.invalid/{key}"))

    def cli(self, command, *args, check=True):
        return subprocess.run([sys.executable, ROOT / "bin" / "job", command, "example", *args],
                              encoding="utf-8", capture_output=True, check=check)

    def test_import_with_bom_notes_and_empty_email_then_replace(self):
        self.assertTrue(CSV.read_bytes().startswith(b"\xef\xbb\xbfNotes:"))
        self.assertEqual(json.loads(self.cli("network", "employers", "--json").stdout), [])
        imported = self.cli("network", "import", "--file", CSV)
        self.assertEqual(json.loads(imported.stdout), {"count": 6, "companies": 3})
        first = json.loads(self.store.read_text(encoding="utf-8"))["connections"][0]
        self.assertEqual(first, {"first_name": "Noé", "last_name": "Fable", "name": "Noé Fable", "email": "",
                                 "url": "https://www.linkedin.com/in/noe-fable", "company": "Westco Pty Ltd",
                                 "position": "Lead, Hydrology", "connected_on": "01 Jan 2024"})
        if os.name != "nt":
            self.assertEqual(self.store.stat().st_mode & 0o077, 0)

        source = self.root / "updated.csv"
        source.write_text("First Name,Bad Header\nA,B\n", encoding="utf-8")
        before = self.store.read_bytes()
        self.assertNotEqual(self.cli("network", "import", "--file", source, check=False).returncode, 0)
        self.assertEqual(self.store.read_bytes(), before)
        source.write_text(",".join(network.COLUMNS) + "\n", encoding="utf-8")
        replaced = self.cli("network", "import", "--file", source)
        self.assertEqual(json.loads(replaced.stdout), {"count": 0, "companies": 0})
        self.assertEqual(json.loads(self.store.read_text(encoding="utf-8")), {"connections": []})

    def test_employers_and_contacts_share_normalised_matches(self):
        network.import_connections("example", CSV)
        rows = json.loads(self.cli("network", "employers", "--json").stdout)
        self.assertEqual([row["company"] for row in rows], ["Costal Works Ltd", "Westco"])
        self.assertEqual([person["name"] for person in rows[0]["connections"]], ["Neri Vellum", "Vela Vellum"])
        self.assertEqual(rows[0]["connections"][1]["url"], "")
        self.assertEqual(set(rows[1]["connections"][0]), {"name", "position", "url", "connected_on"})
        self.assertIn("Lead, Hydrology", self.cli("network", "employers").stdout)
        combined, = json.loads(self.cli("contacts", "--json").stdout)
        self.assertEqual(combined["connections"], rows[1]["connections"])
        self.assertEqual(combined["contacts"][0]["value"], "careers@westco.invalid")
        job, = json.loads(self.cli("contacts", "--job", "west", "--json").stdout)
        self.assertEqual(job["contacts"], [])
        self.assertEqual(job["connections"], rows[1]["connections"])
        output = self.cli("contacts", "--job", "west").stdout
        self.assertIn("People you know at this employer", output)
        self.assertIn("Noé Fable", output)
        self.assertNotIn("peri.quill@example.invalid", output)

    def panel_get(self, path, *, remote=False):
        socket = Mock()
        out = io.BytesIO()
        headers = "Host: 127.0.0.1\r\n"
        if remote:
            headers += "Cf-Connecting-Ip: 192.0.2.1\r\n"
        socket.makefile.return_value = io.BytesIO(f"GET {path} HTTP/1.0\r\n{headers}\r\n".encode())
        socket.sendall.side_effect = out.write
        socket.getsockname.return_value = ("127.0.0.1", 8765)
        with patch.multiple(panel, LAN=False, REMOTE=remote), patch.object(panel.Handler, "session_ok", return_value=True):
            panel.Handler(socket, ("127.0.0.1", 8400), None)
        headers, body = out.getvalue().split(b"\r\n\r\n", 1)
        return int(headers.split()[1]), body

    def test_panel_detail_and_private_file_access(self):
        network.import_connections("example", CSV)
        for lang in ("en", "es"):
            path = f"/api/job?slug=example&key=cost&lang={lang}"
            code, body = self.panel_get(path)
            self.assertEqual(code, 200)
            result = json.loads(body)
            self.assertEqual(result["contacts"], [])
            self.assertEqual(result["connections"][0]["url"], "https://www.linkedin.com/in/neri-vellum")
            self.assertNotIn("email", result["connections"][0])
            code, body = self.panel_get(path, remote=True)
            self.assertEqual(code, 200)
            self.assertEqual(json.loads(body)["connections"], [])
        page = panel.PAGE.read_text(encoding="utf-8")
        self.assertIn('["People you know at this employer", "Personas que conoces en esta empresa"]', page)
        self.assertIn("esc(details.join", page)
        with self.assertRaisesRegex(ValueError, "private"):
            mcp_server.read_file("example", "network.json")

    def test_connection_draft_uses_shared_ledger_and_omits_contact_details(self):
        network.import_connections("example", CSV)
        result = self.cli("reachout", "--job", "west", "--to-connection", "  NOÉ  fable ")
        file = Path(result.stdout.split("yourself: ", 1)[1].strip())
        text = file.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("To: Noé Fable\nSubject: Enquiry about Surveyor\n\nHello Noé,"))
        self.assertIn("we are connected on LinkedIn", text)
        self.assertTrue(text.endswith("Sam Taylor\n"))
        for private in ("linkedin.com", "example.invalid", "Lead, Hydrology", "01 Jan 2024"):
            self.assertNotIn(private, text)
        record, = json.loads((file.parent / "ledger.json").read_text(encoding="utf-8"))
        self.assertEqual(record["connection"], "Noé Fable")
        self.assertEqual(record["employer"], "WESTCO")
        with self.assertRaisesRegex(ValueError, "30 days"):
            reachout.draft("example", "west-published")
        url = f"/files/example/followups/reachouts/{file.name}"
        self.assertEqual(self.panel_get(url)[0], 200)
        self.assertEqual(self.panel_get(url, remote=True)[0], 404)

    def test_connection_drafts_reject_wrong_employer_lint_and_respect_weekly_limit(self):
        network.import_connections("example", CSV)
        self.ad("lint", "Westco", title="Visa assistance")
        self.ad("other", "Filmworks")
        for key, name, error in [("west", "Lumi Fern", "at this employer"),
                                 ("lint", "Peri Quill", "restricted topic")]:
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, error):
                reachout.draft("example", key, to_connection=name)
        conflict = self.cli("reachout", "--job", "west", "--contact", "a@example.invalid",
                            "--to-connection", "Noé Fable", check=False)
        self.assertEqual(conflict.returncode, 2)
        self.assertFalse((self.root / "packages").exists())
        self.cli("state", "limits", "--reachout-per-week", "1")
        today = date(2026, 4, 1)
        reachout.draft("example", "west-published", today=today)
        with self.assertRaisesRegex(ValueError, "last 7 days"):
            reachout.draft("example", "other", today=today, to_connection="Lumi Fern")

    def test_application_documents_are_identical_with_and_without_network(self):
        targets = json.loads((self.person / "targets.json").read_text(encoding="utf-8"))
        track = targets["tracks"][0]
        cv = self.person / track["cv_pdf"]
        cv.parent.mkdir(parents=True, exist_ok=True)
        cv.write_bytes(b"Synthetic master CV")
        job = {"key": "west", "company": "Westco", "title": "Surveyor", "track": track["id"],
               "url": "https://test.invalid/west", "platform": "seek"}

        def build_package(label):
            folder = self.root / label
            folder.mkdir()
            with patch.object(prepare, "build", return_value={"ok": True, "pdf": None}) as render, \
                    patch.object(prepare, "extract_text", return_value=""):
                item = prepare.build_one("example", targets, folder, 1, 50, [], {}, job.copy(), "Sam_Taylor",
                                         {app["key"]: app for app in tracker.load("example")})
            render.assert_called_once()
            generated_letter = render.call_args.args[1]
            return generated_letter.read_bytes(), (folder / item["dir"] / cv.name).read_bytes()

        before = build_package("before")
        network.import_connections("example", CSV)
        self.assertEqual(build_package("after"), before)
        self.assertIn(b"Hiring Manager", before[0])
