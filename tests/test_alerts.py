"""Synthetic RFC822 fixtures and the CLI/MCP discovery path."""
import json
import mailbox
import subprocess
import sys
import unittest
from datetime import date, timedelta
from email.message import EmailMessage
from unittest.mock import patch

from test_core import Base, ROOT
from addlink import key_for, normalise_url
from alerts import MAX_EMAIL_BYTES, ingest, parse_email, suggest
from common import read_json, run_dir, save_json
from discover import alive, discover
from import_jobs import import_jobs
from jobdb import connect, pending_alerts, record_seen
from mcp_server import Server
from methods import effective
from report import build
from tracker import add, load
from triage import triage

FIXTURES = ROOT / "tests" / "fixtures" / "alerts"
SEEK_KEY = "seek:80000001"
FULL_AD = "Build mapping tools and maintain a spatial data catalogue for local planning projects."


def raw(name):
    return (FIXTURES / f"{name}.eml").read_bytes()


def jobs(name):
    return parse_email(raw(name))["jobs"]


def alert(body, sent="Wed, 15 May 2030 09:00:00 +0800"):
    message = EmailMessage()
    message["From"] = "SEEK Recommendations <jobmail@seek.com.au>"
    message["Subject"] = "New jobs for mapping"
    invalid = sent == "Invalid date"          # Python 3.9 refuses to build a message with this header: swap it in the bytes
    if sent:
        message["Date"] = "Wed, 15 May 2030 09:00:00 +0800" if invalid else sent
    message.set_content(body)
    raw = message.as_bytes()
    return raw.replace(b"Date: Wed, 15 May 2030 09:00:00 +0800", b"Date: Invalid date") if invalid else raw


def card(jid, title, company="Example Atlas"):
    return f"{title}\n{company}\nPerth WA\nView job https://www.seek.com.au/job/{jid}\n"


class Parsers(unittest.TestCase):
    def test_seek_section_headers_do_not_shift_card_fields(self):
        message = alert("Jobs you may have missed\n"
                        "Matches your preference, posted few days ago\n"
                        "Posted a few days ago\n"
                        "Data Analyst\nExample Atlas\nPerth WA\n$85,000\nPosted yesterday\n"
                        "View job https://www.seek.com.au/job/80000010\n"
                        "Jobs you may have missed\n" + card(80000011, "Data Officer\nMatches your preference, posted today"))
        first, second = parse_email(message)["jobs"]
        self.assertEqual((first["title"], first["company"], first["location"], first["salary"], first["posted"]),
                         ("Data Analyst", "Example Atlas", "Perth WA", "$85,000", "Posted yesterday"))
        self.assertEqual((second["title"], second["company"], second["location"]),
                         ("Data Officer", "Example Atlas", "Perth WA"))

    def test_alert_date_is_optional(self):
        for sent in (None, "Invalid date"):
            with self.subTest(sent=sent):
                job, = parse_email(alert(card(80000010, "Data Analyst"), sent))["jobs"]
                self.assertFalse(job.get("listed"))

    def test_seek_plain_preferred_and_metadata(self):
        job, = jobs("seek_saved")
        self.assertEqual((job["key"], job["title"], job["company"], job["location"], job["salary"]),
                         (SEEK_KEY, "Data Analyst – Maps", "Example Atlas", "Perth WA", "Base Salary + Super"))
        self.assertEqual((job["alert_name"], job["saved_search_id"]), ("Cartography in Perth", "fake-search"))
        self.assertEqual(job["url"], "https://www.seek.com.au/job/80000001")
        job, = jobs("seek_recommendations")
        self.assertEqual((job["key"], job["company"], job["posted"]), ("seek:80000002", "Fictional Ridge", "Recently posted"))
        self.assertIn("traverse maps", job["snippet"])
        self.assertNotIn("salary", job)

    def test_seek_html_local_redirect_and_hidden_content(self):
        with patch("urllib.request.urlopen", side_effect=AssertionError):
            job, = jobs("seek_html")
        self.assertEqual((job["key"], job["title"]), ("seek:80000003", "Ecology Officer"))
        self.assertEqual((job["company"], job["location"], job["saved_search_id"]),
                         ("Mock Reserve", "Broome WA", "fake-html-search"))

    def test_linkedin(self):
        job, = jobs("linkedin_saved")
        self.assertEqual((job["key"], job["title"], job["company"], job["location"], job["alert_name"]),
                         ("linkedin:4900000001", "Data Analyst", "Mock Works", "Hobart, TAS", "Water data"))
        self.assertEqual(job["url"], "https://www.linkedin.com/jobs/view/4900000001/")
        self.assertEqual([(j["key"], j["company"]) for j in jobs("linkedin_suggestions")],
                         [("linkedin:4900000002", "Mock Lab"), ("linkedin:4900000003", "Example Studio")])

    def test_wa_unresolved_hash_and_fields(self):
        job, = jobs("wagov")
        different_link = parse_email(raw("wagov").replace(b"synthetic-token", b"synthetic-other"))["jobs"][0]
        different_date = parse_email(raw("wagov").replace(b"2030-04-02", b"2030-04-12"))["jobs"][0]
        self.assertEqual(job["key"], different_link["key"])
        self.assertNotEqual(job["key"], different_date["key"])
        self.assertEqual(job["url"], job["unresolved_url"])
        self.assertEqual((job["company"], job["location"], job["salary"], job["closes"]),
                         ("Mock Records Authority", "Albany", "$92,000 per annum", "2030-04-02"))
        plain_job, = jobs("wagov_plain")
        self.assertEqual((plain_job["title"], plain_job["company"], plain_job["location"], plain_job["closes"]),
                         ("Synthetic Science Officer", "Department of Fiction", "Albany", "2030-04-02"))

    def test_ats_jobs(self):
        j2w, = jobs("jobs2web")
        self.assertTrue(j2w["key"].startswith("link:"))
        self.assertEqual(j2w["key"], key_for(j2w["url"]))
        self.assertEqual(j2w["key"], key_for(normalise_url(j2w["url"] + "?from=email&refid=42&utm_source=J2WEmail")))
        self.assertEqual((j2w["title"], j2w["company"], j2w["location"]),
                         ("Mapping Assistant", "Mock Quarry", "Lake Example, WA, AU"))
        worley, = jobs("worley")
        self.assertEqual((worley["title"], worley["location"], worley["company"]),
                         ("Fictional Design Technician", "Mock City | West Example", "Worley"))
        self.assertTrue(worley["url"].endswith("?pid=8000000123"))
        self.assertEqual(jobs("worley_opaque"), [])
        workday, = jobs("workday")
        self.assertEqual(workday["key"], key_for(workday["url"]))
        pageup, = jobs("pageup")
        self.assertEqual(pageup["key"], "pageup:999/cw/en/999991")

    def test_conservative_url_patterns(self):
        expected = {
            "indeed": "indeed:abcdef0123456789", "listid": "indeed:abcdef0123456789",
            "jora": "jora:aaaabbbbccccdddd", "ethicaljobs": "ethicaljobs:mocklab/data-analyst",
            "gumtree": "gumtree:1399999999", "apsjobs": "apsjobs:ABc000000000001",
            "nsw": "nsw:999999", "tas": "tas:999994", "backpacker": "backpacker:999995",
        }
        for fixture, key in expected.items():
            with self.subTest(fixture=fixture):
                job, = jobs(fixture)
                self.assertEqual((job["key"], job["title"]), (key, "Data Analyst"))

    def test_non_alerts_are_skipped_even_when_linking_to_jobs(self):
        fixtures = ("seek_update", "seek_activity", "seek_reminder", "seek_nudge", "seek_employer",
                    "linkedin_update", "wagov_vacancy", "workday_confirmation", "pageup_outcome")
        for fixture in fixtures:
            with self.subTest(fixture=fixture):
                self.assertEqual((parse_email(raw(fixture))["kind"], jobs(fixture)), ("non-alert", []))
        self.assertEqual(parse_email(raw("indeed").replace(b"indeedemail.com", b"indeedemail.com.example.test"))["kind"],
                         "unknown")

    def test_size_limit(self):
        for invalid in ("", "é" * (MAX_EMAIL_BYTES // 2 + 1)):
            with self.subTest(length=len(invalid)), self.assertRaisesRegex(ValueError, "expected RFC822"):
                parse_email(invalid)


class AlertImport(Base):
    def configure(self, searches=None):
        targets = read_json(self.d / "targets.json")
        targets["locations_include"] = []
        targets["tracks"] = [{"id": "data", "title_include": ["Data Analyst", "Data Officer"],
                              "searches": searches or []}]
        save_json(self.d / "targets.json", targets)

    def cli(self, *args, input=None):
        result = subprocess.run([sys.executable, str(ROOT / "bin/job"), "alerts", "ana", *map(str, args), "--json"],
                                input=input, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_cli_eml_mbox_directory_and_suggest(self):
        self.configure([{"platform": "seek", "keywords": "data", "location": "Sydney NSW"},
                        {"platform": "apsjobs", "keywords": "data"}])
        box = mailbox.mbox(self.tmp / "batch.mbox")
        try:
            box.add(raw("wagov"))
            box.add(raw("seek_update"))
        finally:
            box.close()
        exports = self.tmp / "mail"
        exports.mkdir()
        (exports / "read.eml").write_bytes(raw("indeed"))
        first = self.cli("ingest", "--file", FIXTURES / "seek_saved.eml")
        second = self.cli("ingest", "--file", self.tmp / "batch.mbox", "--dir", exports)
        self.assertEqual(first["imported"], 1)
        self.assertEqual(second["imported"], 2)
        self.assertEqual(second["messages"], {"alert": 2, "non-alert": 1})
        suggestions = {row["platform"]: row["setup"] for row in self.cli("suggest")}
        self.assertEqual(set(suggestions), {"apsjobs", "nsw", "jora"})
        self.assertEqual(suggestions, {row["platform"]: row["setup"] for row in suggest("ana")})
        output = subprocess.check_output([sys.executable, str(ROOT / "bin/job"), "sources-suggest", "ana"], text=True)
        recommended = {row["source"]: row for row in json.loads(output)}
        self.assertEqual(recommended["nswgov"]["email_alert"], suggestions["nsw"])
        self.assertEqual(recommended["apsjobs"]["email_alert"], suggestions["apsjobs"])

    def test_email_date_orders_alerts_and_a_duplicate_cap_rejection_returns_next_day(self):
        self.configure()
        today = date.today().isoformat()
        tomorrow = (date.today() + timedelta(days=1)).isoformat()
        old, new = "seek:80000010", "seek:80000011"
        older = alert(card(80000011, "Data Analyst", "Sample Dunes"), "Mon, 13 May 2030 09:00:00 +0800")
        upcoming = alert(card(80000010, "Data Officer"), "Tue, 14 May 2030 09:00:00 +0800")
        ingest("ana", [older, upcoming])
        path = run_dir("ana") / "jobs.json"
        first = read_json(path)
        capped, newest = first["new_jobs"]
        self.assertEqual((capped["listed"], newest["listed"]), ("2030-05-13", "2030-05-14"))
        capped["description"] = FULL_AD
        save_json(path, first)
        with patch("sources.seek.detail", return_value=FULL_AD) as detail, patch("triage.time.sleep"):
            result = triage("ana", today, 1)
        detail.assert_called_once_with("80000010")
        self.assertEqual([j["key"] for j in result["shortlist"]], [old])
        self.assertEqual([(j["key"], j["reason"]) for j in result["rejected"]], [(new, "over shortlist cap")])

        # A different listing with the same title and employer is queued first. The email is counted as a duplicate.
        twin = {k: v for k, v in capped.items() if k != "email_board"} | {
            "key": "seek:80000012", "id": "80000012", "listed": "2030-05-13T00:00:00+00:00"}
        save_json(run_dir("ana", tomorrow) / "jobs.json", {"new_jobs": [twin]})
        record_seen("ana", [twin], tomorrow)
        repeat = alert(card(80000011, "Data Analyst", "Sample Dunes"))
        with patch("common.today", return_value=tomorrow):
            self.assertEqual(ingest("ana", [repeat])["duplicates"], 1)
        self.assertEqual([j["key"] for j in read_json(run_dir("ana", tomorrow) / "jobs.json")["new_jobs"]], [twin["key"]])
        with patch("sources.seek.detail", side_effect=AssertionError("unexpected read")):
            [retried] = triage("ana", tomorrow, 1)["shortlist"]
        self.assertEqual((retried["key"], retried["description"], retried["listed"]), (new, FULL_AD, "2030-05-15"))

    def test_pending_requires_specific_title_evidence_groups_twins_and_caps_oldest(self):
        from panel import data

        self.configure()
        targets = read_json(self.d / "targets.json")
        targets["tracks"][0]["description_include"] = {
            "words": ["mapping", "spatial"], "min": 2, "titles": ["officer", "coordinator", "materials trainee"],
        }
        save_json(self.d / "targets.json", targets)
        day = date.today().isoformat()
        tomorrow = (date.today() + timedelta(days=1)).isoformat()
        old = alert(card(80000020, "Mapping Officer", "Example Past"), "Tue, 14 May 2030 09:00:00 +0800")
        noisy = ("Fleet Management Officer", "Records Management Officer", "Biosecurity Officer", "Track & Grounds Officer",
                 "Research Officer", "Office Coordinator", "Officer", "Coordinator")
        newer = alert("".join(card(80000030 + i, title) for i, title in enumerate(noisy))
                      + card(80000040, "Technical Officer Materials Trainee - Perth")
                      + card(80000041, "Technical Officer Materials Trainee – Perth WA")
                      + card(80000042, "Data Analyst", "Example Future")
                      + card(80000043, "Data Officer", "Example Future"))
        ingest("ana", [old])
        with patch("triage.PENDING_ALERT_LIMIT", 1), patch("sources.seek.detail", return_value=""), patch("triage.time.sleep"):
            self.assertEqual(triage("ana", day, 10)["pending_description"][0]["title"], "Mapping Officer")
            with patch("common.today", return_value=tomorrow):
                ingest("ana", [newer])
            result = triage("ana", tomorrow, 10)
        pending = {j["title"]: j["count"] for j in result["pending_description"]}
        self.assertEqual(pending, {"Technical Officer Materials Trainee - Perth": 2, "Data Analyst": 1, "Data Officer": 1})
        self.assertEqual({j["title"]: j["count"] for j in data("ana")["pending_alerts"]}, pending)
        self.assertEqual({j["title"] for j in result["rejected"]}, set(noisy) | {"Mapping Officer"})
        self.assertEqual(result["pending_description_dropped"], 1)
        report = build("ana", tomorrow)
        self.assertIn("×2", report)
        self.assertIn("1 older pending alert entry omitted", report)

    def test_report_counts_ingest_batches_including_unresolved_emails(self):
        self.configure()
        self.assertEqual(ingest("ana", [raw("seek_saved")])["imported"], 1)
        unresolved = alert("View job https://email.seek.com.au/opaque/synthetic")
        outcome = ingest("ana", [raw("seek_saved"), raw("seek_update"), unresolved])
        self.assertEqual(outcome["messages"], {"alert": 1, "non-alert": 1, "unresolved": 1})
        report = build("ana", date.today().isoformat())
        self.assertIn("2 extracted · 1 duplicate · 1 non-alert email", report)
        self.assertIn("1 alert email had no readable ads", report)

    def test_readable_generic_title_can_still_qualify_from_its_full_description(self):
        self.configure()
        targets = read_json(self.d / "targets.json")
        targets["tracks"][0]["description_include"] = {"words": ["mapping"], "min": 1, "titles": ["officer"]}
        save_json(self.d / "targets.json", targets)
        ingest("ana", [alert(card(80000050, "Research Officer"))])
        with patch("sources.seek.detail", return_value=FULL_AD), patch("triage.time.sleep"):
            [shortlisted] = triage("ana", None, 10)["shortlist"]
        self.assertEqual(shortlisted["title"], "Research Officer")

    def test_report_omits_absent_discovery_metadata(self):
        self.configure()
        save_json(run_dir("ana") / "jobs.json", {"new_jobs": []})
        report = build("ana", date.today().isoformat())
        self.assertIn("New jobs found:** 0", report)
        self.assertNotIn("Discovery searches", report)
        self.assertNotIn("blocked every search", report)

    def test_dedupe_with_discovery_and_tracker_in_both_orders(self):
        self.configure([{"platform": "seek", "keywords": "mapping"}])
        listing = {"platform": "seek", "id": "80000001", "title": "Data Analyst – Maps", "company": "Example Atlas",
                   "url": "https://www.seek.com.au/job/80000001", "location": "Perth WA", "description": FULL_AD}
        with patch("discover.fetch", return_value=[listing]), patch("discover.time.sleep"):
            discover("ana", 3)
            self.assertEqual(ingest("ana", [raw("seek_saved")])["duplicates"], 1)
            self.assertEqual(ingest("ana", [raw("wagov")])["imported"], 1)
            latest = discover("ana", 3)
        by_key = {j["key"]: j for j in latest["new_jobs"]}
        self.assertEqual(len(by_key), 2)
        self.assertEqual(by_key[SEEK_KEY]["description"], FULL_AD)
        self.assertEqual(by_key[SEEK_KEY]["source"], "email alert (SEEK)")
        add("ana", {"key": "seek:80000002"})
        self.assertEqual(ingest("ana", [raw("seek_recommendations")])["duplicates"], 1)
        self.assertEqual(len(load("ana")), 1)
        with connect("ana") as db:
            self.assertEqual(db.execute("SELECT count(*) FROM sightings WHERE key=?", (SEEK_KEY,)).fetchone()[0], 1)

    def test_pending_ad_report_panel_and_carry_over(self):
        from panel import data

        self.configure()
        ingest("ana", [raw("seek_saved"), raw("wagov")])
        with patch("sources.seek.detail", return_value="") as detail, patch("sources.wagov.detail") as wa_detail, patch("triage.time.sleep"):
            result = triage("ana", None, 10)
        detail.assert_called_once_with("80000001")
        wa_detail.assert_not_called()
        self.assertEqual((result["shortlist"], result["rejected"]), ([], []))
        self.assertEqual({j["platform"] for j in result["pending_description"]}, {"seek", "wagov"})
        self.assertEqual(load("ana"), [])
        report = build("ana", date.today().isoformat())
        self.assertIn("Read the ad in your browser (2)", report)
        self.assertIn("SEEK: 1", report)
        self.assertIn("WA Government Jobs: 1", report)
        self.assertEqual(len(data("ana")["pending_alerts"]), 2)
        self.cli("describe", SEEK_KEY, "--file", "-", input=FULL_AD)
        tomorrow = (date.today() + timedelta(days=1)).isoformat()
        with patch("sources.seek.detail", side_effect=AssertionError):
            shortlisted, = triage("ana", tomorrow, 10)["shortlist"]
        self.assertEqual((shortlisted["key"], shortlisted["description"]), (SEEK_KEY, FULL_AD))
        unresolved, = pending_alerts("ana")
        with patch("sources.wagov.alive", side_effect=AssertionError):
            self.assertEqual(alive(unresolved["key"]), (None, None))

    def test_connector_description_promotes_pending_job_and_rechecks_rules(self):
        self.configure()
        ingest("ana", [raw("indeed")])
        self.assertEqual(len(triage("ana", None, 10)["pending_description"]), 1)
        targets = read_json(self.d / "targets.json")
        targets["exclude_text"] = ["security clearance"]
        save_json(self.d / "targets.json", targets)
        import_jobs("ana", "indeed", [{"id": "abcdef0123456789", "title": "Data Analyst",
                                       "url": "https://au.indeed.com/viewjob?jk=abcdef0123456789",
                                       "description": "You must have security clearance to apply."}])
        result = triage("ana", None, 10)
        self.assertTrue(result["rejected"][0]["reason"].startswith("requirement excluded"))
        self.assertEqual(pending_alerts("ana"), [])

    def test_mcp_import_and_limits(self):
        self.configure()
        server = Server()
        tool = next(t for t in server.dispatch({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})["result"]["tools"]
                    if t["name"] == "import_alert_email")
        self.assertFalse(tool["annotations"]["readOnlyHint"])
        def call(message):
            return server.call({"name": "import_alert_email", "arguments": {"slug": "ana", "raw": message}})

        with patch("urllib.request.urlopen", side_effect=AssertionError):
            self.assertEqual(json.loads(call(raw("seek_saved").decode())["content"][0]["text"])["imported"], 1)
            self.assertEqual(json.loads(call(raw("seek_saved").decode())["content"][0]["text"])["duplicates"], 1)
            self.assertTrue(call("x" * (MAX_EMAIL_BYTES + 1))["isError"])
        self.assertEqual([j["key"] for j in read_json(run_dir("ana") / "jobs.json")["new_jobs"]], [SEEK_KEY])

    def test_methods_default_and_disable_search_only(self):
        self.configure([{"platform": "seek", "keywords": "data"}])
        rows = {r["platform"]: r for r in effective("ana", "read") if r["id"] == "email-alerts"}
        self.assertTrue({"indeed", "jora", "nsw", "tas", "backpacker", "workday", "successfactors"}.issubset(rows))
        self.assertTrue(all(r["enabled"] and r["needs_account"] and r["permitted"] for r in rows.values()))
        save_json(self.d / "methods.json", {"seek": {"read": "email-alerts"}, "jora": {"read": False}})
        with patch("discover.fetch", side_effect=AssertionError):
            discover("ana", 3)
        self.assertEqual(ingest("ana", [raw("seek_saved"), raw("jora")])["messages"], {"alert": 1, "disabled": 1})
        with patch("sources.seek.detail", side_effect=AssertionError):
            self.assertEqual(len(triage("ana", None, 10)["pending_description"]), 1)
