"""Indeed Apply coverage without a live site or a real candidate profile."""
import json
import shutil
import subprocess
import unittest
from unittest.mock import Mock, patch

from test_browser import BrowserBase
from test_core import ROOT
import addlink
import alerts
import apply
import applyroute
from browser import Browser
from common import load_intake, save_json
import gates
import indeed_apply
from import_jobs import import_jobs
from jobdb import connect, record_seen
import mcp_server
import methods
import panel
import passphrase
import tracker

FIXTURES = ROOT / "tests/fixtures/indeed"
RISK = "riesgo-indeed-indeed-apply"
KEY = "indeed:local123"
URL = "https://au.indeed.com/viewjob?jk=local123"
JOB = {"id": "local123", "platform": "indeed", "key": KEY, "title": "Sample surveyor", "url": URL}
QUESTION = "Which surveying instrument do you use?"


class IndeedBase(BrowserBase):
    def setUp(self):
        super().setUp()
        tracker.add("ana", JOB | {"cv": str(self.cv)})
        tracker.set_status("ana", KEY, "prepared")
        record_seen("ana", [JOB | {"apply_route": "quick"}], "2026-12-16")
        intake = load_intake("ana")
        intake["contact"]["email"] = "survey@example.test"
        save_json(self.d / "intake.json", intake)
        save_json(self.d / "answers.json", {"answers": [
            {"match": ["legally entitled to work"], "answer": "Yes", "sensitive": True},
        ]})

    def sign(self, approval=RISK):
        password = "synthetic fixture password"
        passphrase.atomic_file(passphrase.password_file(), json.dumps(passphrase.hash_password(password)).encode())
        gid = gates.request("ana", approval, [], "Synthetic fixture")
        gates.sign_with_passphrase("ana", gid, password, "panel")
        return gid

    def ready_row(self):
        return next(row for row in tracker.load("ana") if row["key"] == KEY)


class TestIndeedPolicy(IndeedBase):
    def setUp(self):
        super().setUp()
        self.browser = Browser()

    def test_methods_default_off_until_signed_and_settings_override(self):
        method = lambda: next(row for row in methods.effective("ana", "apply") if row["id"] == "indeed-apply")
        self.assertEqual((method()["enabled"], method()["reason"], method()["risk"], method()["approval"]),
                         (False, "unsigned", "account", RISK))
        with self.assertRaisesRegex(ValueError, RISK), patch("browser.Session") as session:
            self.browser.prepare_indeed("ana", KEY)
        session.assert_not_called()
        self.sign("riesgo-indeed-session")
        self.assertFalse(method()["enabled"])
        self.sign()
        self.assertTrue(method()["enabled"])
        save_json(self.d / "methods.json", {"indeed": {"apply": False}})
        self.assertEqual(method()["reason"], "settings")
        self.assertFalse(method()["enabled"])

    def test_seal_covers_new_drivers(self):
        for name in ("apply/indeed.js", "scripts/indeed_apply.py"):
            gate = gates.find("ana", gates.request("ana", "go-live", [], "Synthetic go-live"))
            self.assertIn(name, gate["code"])
            gate["code"][name] = "broken"
            self.assertIn(f"harness code changed: {name}", gates.seals_ok("ana", gate)[1])

    def test_submit_and_generic_click_refused_on_indeed(self):
        session = Mock(indeed_key=KEY, timer=None)
        session.request.return_value = {"url": "https://smartapply.indeed.com/beta/indeedapply/form/review"}
        self.browser.sessions["ana"] = session
        with patch("mcp_server.browser", self.browser):
            server = mcp_server.Server()
            for tool in ("browser_click", "browser_submit"):
                args = {"slug": "ana", "id": "submit"} | ({"key": KEY} if tool.endswith("submit") else {})
                self.assertTrue(server.call({"name": tool, "arguments": args})["isError"])
        self.assertEqual([call.args[0] for call in session.request.call_args_list], ["location", "location"])
        self.assertFalse(apply.can_submit("ana", "indeed")[0])
        with self.assertRaisesRegex(ValueError, "search result"):
            self.browser.open("ana", URL, KEY)
        with self.assertRaisesRegex(ValueError, "browser_prepare_indeed"):
            self.browser.open("ana", session.request.return_value["url"], KEY)

    def test_challenge_stops_before_any_browser_edit(self):
        self.sign()
        session = Mock(indeed_key=None, timer=None)
        session.request.return_value = {"phase": "challenge"}
        with patch("browser.Session", return_value=session):
            result = self.browser.prepare_indeed("ana", KEY)
        self.assertEqual(result["status"], "manual-review")
        self.assertEqual(self.ready_row()["status"], "manual-review")
        session.request.assert_called_once_with("indeed_open",
            url="https://au.indeed.com/jobs?q=Sample+surveyor&vjk=local123", job="local123", title="Sample surveyor")

    def test_pending_questions_and_ready_use_mcp_tracker_and_panel(self):
        self.sign()
        fields = [field("q", QUESTION, kind="select-one", options=[{"label": "Example laser", "value": "b", "disabled": False}])]
        session = Mock(indeed_key=KEY, indeed_cv=self.cv.resolve(), timer=None)
        question_step = {"phase": "questions", "elements": fields, "url": "https://smartapply.indeed.com/step", "truncated": False}
        session.request.side_effect = [question_step, question_step, {"phase": "review"}]
        self.browser.sessions["ana"] = session
        with patch("mcp_server.browser", self.browser):
            call = {"name": "browser_prepare_indeed", "arguments": {"slug": "ana", "key": KEY}}
            for _ in range(2):
                result = mcp_server.Server().call(call)
                self.assertEqual(json.loads(result["content"][0]["text"])["questions"], [QUESTION])
            pending, = mcp_server.pending_questions("ana")["questions"]
            self.assertEqual((pending["job"], pending["question"], pending["answered"]), (KEY, QUESTION, None))
            result = mcp_server.Server().call(call)
        self.assertEqual(json.loads(result["content"][0]["text"])["status"], "ready")
        self.assertEqual((self.ready_row()["status"], self.ready_row()["method"]), ("dry-run", "indeed-apply"))
        self.assertNotIn("submitted", self.ready_row())
        self.assertTrue(panel.detail("ana", KEY)["indeed_ready"])
        self.assertEqual([call.args[0] for call in session.request.call_args_list], ["indeed_state"] * 3)

    def test_external_route_never_opens_for_preparation(self):
        self.sign()
        record_seen("ana", [JOB | {"apply_route": "external"}], "2026-12-16")
        with patch("browser.Session") as session, self.assertRaisesRegex(ValueError, "badge"):
            self.browser.prepare_indeed("ana", KEY)
        session.assert_not_called()


def field(id_, label, kind="text", **overrides):
    return {"id": id_, "type": kind, "label": label, "question": "", "value": "", "explicit": True,
            "required": True, "clickable": False, "disabled": False, "options": [], **overrides}


class TestIndeedAnswers(IndeedBase):
    def test_approved_contact_and_sensitive_answers_without_heuristics(self):
        fields = [
            field("email", "Email address", kind="email"),
            field("rights", "Are you legally entitled to work in Australia?", kind="select-one",
                  options=[{"label": option, "value": option, "disabled": False} for option in ("Yes", "No")]),
            field("visa", "What is your visa subclass?"),
            field("generic", "Anything else you want us to know?", kind="textarea"),
            field("willing", "Are you willing to work at night?"),
            field("anonymous", "right to work", explicit=False),
        ]
        changes, missing = indeed_apply.plan_answers("ana", fields)
        self.assertEqual([(row["id"], row["value"]) for row in changes],
                         [("email", "survey@example.test"), ("rights", "Yes")])
        self.assertEqual([label for label, _ in missing],
                         ["What is your visa subclass?", "Anything else you want us to know?",
                          "Are you willing to work at night?", "Unlabelled required Indeed field"])

    def test_approved_facts_exact_and_no_sensitive_values_in_other_fields(self):
        save_json(self.d / "facts.json", {"claims": [
            {"text": "Salary expectation", "value": "95000", "status": "approved"},
        ]})
        save_json(self.d / "answers.json", {"answers": [
            {"match": ["tell us about yourself", "do you need a visa"], "answer": "Subclass 417", "sensitive": True},
        ]})
        intake = {"name": "Test User"}
        self.assertIsNone(indeed_apply.approved("ana", "Tell us about yourself", intake, "text"))
        self.assertIsNone(indeed_apply.approved("ana", "Do you need a visa?", intake, "textarea"))
        self.assertEqual(indeed_apply.approved("ana", "Do you need a visa?", intake, "text"), "Subclass 417")
        self.assertEqual(indeed_apply.approved("ana", "Salary expectation *", intake, "number"), "95000")


class TestIndeedRouting(IndeedBase):
    def test_connector_badge_persists_and_external_destination_wins(self):
        for details, route, flag in [
            ({"badges": ["Easily apply"]}, "quick", True),
            ({}, "quick", True),
            ({"easyApply": True, "applyUrl": "https://www.example.test/careers/1"}, "external", False),
        ]:
            import_jobs("ana", "indeed", [JOB | details])
            with connect("ana") as con:
                record = con.execute("SELECT * FROM jobs WHERE key=?", (KEY,)).fetchone()
                self.assertEqual((record["apply_route"], record["easy_apply"]), (route, str(flag)))

    def test_alert_binds_badge_to_only_one_job(self):
        raw = f"""From: alerts@indeedemail.com
To: user@example.test
Subject: New jobs matching your search
Content-Type: text/html; charset=utf-8

<a href="{URL}">Sample surveyor</a><span>Easily apply</span>
<a href="https://au.indeed.com/viewjob?jk=another">Sample chemist</a><span>Apply on company site</span>
""".encode()
        first, second = alerts.parse_email(raw)["jobs"]
        self.assertEqual((first["apply_route"], second["apply_route"]), ("quick", "external"))
        self.assertIn("vjk=local123", first["url"])

    def test_pasted_link_uses_search_and_detects_selected_badge(self):
        text = "Sample surveyor\nEasily apply\n" + "A sample description for a synthetic test. " * 5
        with patch("addlink.fetch_html") as fetch:
            result = addlink.fetch_job(URL, text, title="Sample surveyor")
        fetch.assert_not_called()
        self.assertEqual((result["key"], result["apply_route"]), (KEY, "quick"))
        self.assertEqual(applyroute.indeed_id(result["url"]), "local123")
        html = '<div data-jk="other">Easily apply</div><div data-jk="local123">Apply on company site</div>'
        with patch("addlink.fetch_html", return_value=html) as fetch, patch("addlink.from_page", return_value=result):
            fetched = addlink.fetch_job(URL)
        self.assertTrue(fetch.call_args.args[0].startswith("https://au.indeed.com/jobs?"))
        self.assertEqual(fetched["apply_route"], "external")


@unittest.skipUnless(shutil.which("node"), "Node is not installed")
class TestIndeedChromium(IndeedBase):
    def test_offline_driver_classification_and_review_guards(self):
        subprocess.run(["node", str(ROOT / "tests/indeed_driver.cjs")], cwd=ROOT, check=True, timeout=10)

    def test_offline_application_never_clicks_review_buttons(self):
        file = self.tmp / "indeed-fixture.html"
        sections = {name: (FIXTURES / f"{name}.html").read_text(encoding="utf-8") for name in ("resume", "questions", "review")}
        file.write_text("""<!doctype html><main></main><script>
const steps = """ + json.dumps(sections) + """;
const container = document.querySelector('main');
function step(name) {
  container.innerHTML = steps[name];
  if (name === 'resume') {
    document.querySelector('[data-testid=ResumeOptionsMenu]').onclick = () => {
      document.querySelector('[data-testid=ResumeOptionsMenu-upload]').hidden = false;
    };
    const file = document.querySelector('input[type=file]');
    document.querySelector('[data-testid=ResumeOptionsMenu-upload]').onclick = () => file.click();
    file.onchange = () => {
      document.querySelector('[data-testid$=file-resume-radio-card-label]').innerText = file.files[0].name;
    };
  }
  if (name === 'review') {
    for (const button of document.querySelectorAll('button')) button.onclick = () => {
      document.querySelector('h1').innerText = 'Unexpected click';
    };
    return;
  }
  document.querySelector('button:last-of-type').onclick = () => step(name === 'resume' ? 'questions' : 'review');
}
step('resume');
</script>""")
        self.sign()
        self.browser = Browser(fixture_url=file.as_uri())
        result = self.browser.prepare_indeed("ana", KEY)
        if any(message in result.get("note", "") for message in (
            "Executable doesn't exist", "Permission denied", "Operation not permitted", "Chromium could not start",
            "Playwright is unavailable",
        )):
            self.skipTest(result["note"])
        self.assertEqual(result["status"], "in-progress", result)
        result = self.browser.prepare_indeed("ana", KEY)
        self.assertEqual(result.get("questions"), [QUESTION], result)
        mcp_server.save_answer("ana", QUESTION, "Example laser", client="test")
        self.assertEqual(self.browser.prepare_indeed("ana", KEY)["status"], "in-progress")
        self.assertEqual(self.browser.prepare_indeed("ana", KEY)["status"], "ready")
        snap = self.browser.action("ana", "snapshot")
        session = self.browser.sessions["ana"]
        for control in [item for item in snap["elements"] if item["role"] == "button"]:
            for command in ("click", "preflight", "submit"):
                with self.subTest(label=control["label"], command=command), self.assertRaisesRegex(ValueError, "review-only"):
                    session.request(command, id=control["id"], expected_url=file.as_uri())
        self.assertEqual(self.browser.action("ana", "snapshot")["headings"], ["Review your application"])
