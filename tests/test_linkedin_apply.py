"""No network or real browser profile. Exercise the scheduled runner, MCP boundary and tracker."""
from itertools import product
import json
import os
import shutil
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

from test_browser import BrowserBase
from test_core import ROOT
import apply
from browser import Browser
import gates
import mcp_server
import passphrase
import run_daily
import run_prepare
import schedule
import state
import tracker

RISK = "riesgo-linkedin-easy-apply"


class TestLinkedIn(BrowserBase):
    def setUp(self):
        super().setUp()
        self.key = "linkedin:123"
        self.url = "https://www.linkedin.com/jobs/view/123/"
        tracker.add("ana", {"key": self.key, "platform": "linkedin", "url": self.url, "cv": str(self.cv)})
        tracker.set_status("ana", self.key, "prepared")
        self.browser = Browser()
        self.session = Mock(timer=None, key=self.key, site=self.browser.site(self.url))
        self.browser.sessions["ana"] = self.session
        self.session.request.side_effect = self.dispatch
        lock = run_prepare.lock_path("ana")
        lock.parent.mkdir(exist_ok=True)
        self.assertTrue(run_prepare.acquire(lock))
        self.password = "fixture password only"
        passphrase.atomic_file(passphrase.password_file(), json.dumps(passphrase.hash_password(self.password)).encode())
        state.save_state("ana", state.default_state("ana"))
        state.set_mode("ana", "easy")

    def dispatch(self, command, **params):
        if command == "preflight":
            return {"ok": True}
        if command == "submit":
            self.assertEqual(params["linkedin_key"], self.key)
            gate = self.final_gate(params)
            if not gate["ok"]:
                return {"refused": True, "why": gate["why"]}
            return {"confirmed": True, "url": self.url, "confirmation": "Your application was sent to Example"}
        return {"url": self.url}

    def final_gate(self, params):
        """What harness_browser.js asks Python right before the click (apply.py check ... --consume)."""
        v = params["verify"]
        ok, why = apply.authorise(v["slug"], "linkedin", v["key"], v["permit"], consume=True)
        return {"ok": ok, "why": why}

    def scheduled(self, scheduler_token=None):
        """The run the OS scheduler starts: it hands the runner the token created when the schedule was installed."""
        return run_daily.linkedin_permits("ana", apply.schedule_token("ana", create=True) if scheduler_token is None else scheduler_token)

    def sign(self, *types):
        for typ in types:
            gid = gates.request("ana", typ, ["intake.json"] if typ == "go-live" else [], "fixture")
            gates.sign_with_passphrase("ana", gid, self.password, "panel")

    def refuse(self, reason):
        with self.assertRaisesRegex(ValueError, reason):
            self.browser.action("ana", "submit", key=self.key, id="7")
        self.assertNotIn("submit", [c.args[0] for c in self.session.request.call_args_list])

    def test_gate_matrix(self):
        # Each condition varies independently, including a valid permit with lost consent.
        self.sign("go-live", RISK)
        with self.scheduled():
            grants, nonce = os.environ["HARNESS_LINKEDIN_PERMITS"], os.environ["HARNESS_LINKEDIN_RUN"]
            for risk, live, permit, scheduled, clear, quota in product((False, True), repeat=6):
                conditions = (risk, live, permit, scheduled, clear, quota)
                if all(conditions):
                    break  # The positive path is exercised through the MCP server below.
                with self.subTest(conditions=conditions), patch.dict(
                    os.environ, HARNESS_LINKEDIN_PERMITS=grants if permit else "{}",
                    HARNESS_LINKEDIN_RUN=nonce if scheduled else "",
                ), patch("apply.valid_approval", return_value=(live, "go-live")), patch(
                    "gates.valid_approval", return_value=(risk, "risk")
                ), patch("apply.quota", return_value={"platform_left": int(quota), "day_left": 1, "week_left": 2}):
                    self.session.request.side_effect = [{"url": self.url}, {"ok": clear}, {"confirmed": True}]
                    self.refuse("Submit refused|review blocked")

    def test_approvals_are_independent(self):
        self.sign(RISK)
        with self.scheduled():
            self.refuse("go-live")

    def test_seek_consent_never_covers_linkedin(self):
        self.sign("go-live", "riesgo-seek-quick-apply")
        with self.scheduled():
            self.refuse(RISK)
        with patch.dict(os.environ, JOB_HUMAN_SIGN=""):
            with self.assertRaisesRegex(SystemExit, "human signature"):
                gates.sign("ana", gates.request("ana", RISK, [], "test"), True, "User approved in chat: yes")

    def test_schedule_job_binding_and_revocation(self):
        self.sign("go-live", RISK)
        self.assertNotIn("--scheduled", schedule.run_argv("ana", "agent", scheduled=True))     # no schedule installed yet
        token = apply.schedule_token("ana", create=True)
        argv = schedule.run_argv("ana", "agent", scheduled=True)
        self.assertEqual(argv[argv.index("--scheduled") + 1], token)
        self.assertNotIn("--scheduled", schedule.run_argv("ana", "agent"))
        self.assertNotIn("--scheduled", schedule.run_argv("ana", "prepare", scheduled=True))
        with self.scheduled(""):
            self.refuse("scheduled")
        with self.scheduled():
            token = json.loads(os.environ["HARNESS_LINKEDIN_PERMITS"])[self.key]
            self.assertFalse(apply.check_permit("ana", token))
            for grants in ({}, {self.key: apply.create_permit("ana")}, {self.key: apply.create_permit("ana", key="linkedin:2")}):
                with patch.dict(os.environ, HARNESS_LINKEDIN_PERMITS=json.dumps(grants)):
                    self.refuse("permit")
            with patch.dict(os.environ, HARNESS_LINKEDIN_RUN=""):
                self.refuse("scheduled")
            with patch.dict(os.environ, HARNESS_LINKEDIN_RUN="0" * 64):
                self.refuse("scheduled")
            with patch("apply.quota", return_value={"day_left": 1, "week_left": 2, "platform_left": 0}) as quota:
                self.refuse("limit")
                quota.assert_called_once_with("ana", "linkedin")
            self.assertTrue(apply.check_permit("ana", token, key=self.key))
        self.assertFalse(apply.permit_path("ana", token).exists())

    def test_challenge_and_changed_consent_during_preflight(self):
        self.sign("go-live", RISK)
        with self.scheduled():
            for prompt in ("CAPTCHA", "login", "verification", "anti-bot"):
                self.session.request.side_effect = [{"url": self.url}, ValueError(prompt)]
                self.refuse(prompt)

            self.session.request.side_effect = [{"url": self.url}, {"ok": False, "captcha": True}]
            self.refuse("review blocked")

            def revoke(command, **params):
                if command == "preflight":
                    (self.d / "methods.json").write_text('{"linkedin":{"apply":false}}')
                return self.dispatch(command, **params)

            self.session.request.side_effect = revoke
            self.refuse("disabled")

    def test_direct_chrome_submit_blocked_even_in_live(self):
        self.sign("go-live", RISK)
        state.set_mode("ana", "live")
        result = subprocess.run([sys.executable, str(ROOT / "hooks/gate.py")], input=json.dumps({
            "tool_name": "mcp__claude-in-chrome__computer",
            "tool_input": {"action": "left_click", "action_summary": "LinkedIn Easy Apply: Submit application"},
        }), text=True, capture_output=True, env=os.environ | {"CLAUDE_PROJECT_DIR": str(ROOT)})
        self.assertEqual(result.returncode, 2)
        self.assertIn("browser_submit", result.stderr)

    def test_dry_run_stop_expiry_and_broken_seal(self):
        self.sign("go-live", RISK)
        with self.scheduled():
            state.set_mode("ana", "dry-run")
            self.refuse("mode")
            state.set_mode("ana", "full")
            with patch("run_prepare.stopped", return_value=True):
                self.refuse("scheduled")
            with patch("apply.time.time", return_value=apply.time.time() + apply.PERMIT_SECONDS + 1):
                self.refuse("permit")
            with (self.d / "intake.json").open("a") as f:
                f.write(" ")
            self.refuse("seal broken")

    def test_uncertain_confirmation_requires_manual_review(self):
        self.sign("go-live", RISK)
        with self.scheduled():
            self.session.request.side_effect = [{"url": self.url}, {"ok": True}, {"confirmed": False}]
            with self.assertRaisesRegex(ValueError, "No new application confirmation"):
                self.browser.action("ana", "submit", key=self.key, id="7")
        row = tracker.load("ana")[-1]
        self.assertEqual(row["status"], "manual-review")
        self.assertTrue(row["browser_submission_uncertain"])
        self.assertNotIn("submitted", row)

    def test_confirmed_mcp_send_once_without_seek(self):
        self.sign("go-live", RISK)
        with self.scheduled(), patch("mcp_server.browser", self.browser), patch.dict(os.environ, CLAUDECODE="1"):
            result = mcp_server.Server().call({"name": "browser_submit",
                                               "arguments": {"slug": "ana", "key": self.key, "id": "7"}})
            self.assertFalse(result.get("isError"), result)
            with self.assertRaisesRegex(ValueError, "permit"):
                self.browser.action("ana", "submit", key=self.key, id="7")
        row = tracker.load("ana")[-1]
        self.assertEqual((row["status"], row["method"]), ("submitted", "linkedin-easy-apply"))
        self.assertTrue(row["submitted"] and row["history"][-1]["date"])
        self.assertEqual(row["history"][-1]["note"], "Your application was sent to Example")
        self.assertEqual(tracker.quota("ana", "linkedin")["platform_left"], 4)
        self.assertEqual(tracker.quota("ana", "seek")["platform_left"], 5)

    def test_read_and_review_without_consent_and_wrong_job(self):
        self.browser.action("ana", "snapshot")
        self.browser.action("ana", "fill", id="5", value="Example")
        self.session.request.assert_called_with("fill", expected_url=self.url, linkedin_key=self.key, id="5", value="Example")
        for url in (self.url.replace("123", "456"), self.url + "?currentJobId=456", "https://www.linkedin.com/in/me"):
            self.session.request.side_effect = None
            self.session.request.return_value = {"url": url}
            self.assertEqual(self.browser.action("ana", "snapshot")["url"], url)
            self.refuse("tracked LinkedIn")

    # --- the final click: harness_browser.js asks the Python harness itself --------------------------------------

    def gate_in_node(self, verify, key=None, profile=None):
        """Run only finalGate() of the real helper (no browser) and return what it decided."""
        from common import browser_dir
        script = r"""
const vm = require("node:vm");
const path = require("node:path");
const source = require("node:fs").readFileSync("apply/harness_browser.js", "utf8");
const [verify, key, profile] = JSON.parse(process.argv[1]);
const ctx = {require, process: {argv: [null, null, profile, ""], env: process.env}, __dirname: path.resolve("apply"), URL, verify, key};
vm.runInNewContext(source.split("(async () => {")[0] + ";this.out = finalGate(verify, key)", ctx);
console.log(JSON.stringify(ctx.out));
"""
        out = subprocess.run(["node", "-e", script, json.dumps([verify, key or self.key, profile or str(browser_dir("ana"))])],
                             cwd=ROOT, capture_output=True, encoding="utf-8", env=os.environ.copy(), check=True)
        return json.loads(out.stdout)

    def grant(self):
        token = json.loads(os.environ["HARNESS_LINKEDIN_PERMITS"])[self.key]
        return {"python": sys.executable, "slug": "ana", "key": self.key, "permit": token,
                "run": os.environ["HARNESS_LINKEDIN_RUN"]}

    @unittest.skipUnless(shutil.which("node"), "Node is not installed")
    def test_helper_final_gate_spends_permit_through_python_and_fails_closed(self):
        self.sign("go-live", RISK)
        with self.scheduled():
            good = self.grant()
            fake = self.tmp / "fake" / "python3"          # a "verifier" that always agrees
            fake.parent.mkdir()
            fake.write_text("#!/bin/sh\necho '{\"ok\": true}'\n")
            fake.chmod(0o755)
            for label, bad in {
                "missing": None, "other interpreter": good | {"python": str(fake)}, "relative interpreter": good | {"python": "python3"},
                "not python": good | {"python": "/bin/sh"}, "other job": good | {"key": "linkedin:456"},
                "unknown permit": good | {"permit": "0" * 64}, "no run proof": good | {"run": ""},
                "wrong run proof": good | {"run": "1" * 64}, "other candidate": good | {"slug": "bea"},
            }.items():
                with self.subTest(label):
                    self.assertFalse(self.gate_in_node(bad)["ok"], label)
                    self.assertTrue(apply.permit_path("ana", good["permit"]).exists(), "refusals must not spend the permit")
                    self.assertNotIn("dispatches", tracker.load("ana")[-1])
            self.assertFalse(self.gate_in_node(good, profile=str(self.tmp / "elsewhere"))["ok"])
            # The real thing: Python agrees once, spends the permit and records the dispatch BEFORE any click.
            self.assertEqual(self.gate_in_node(good), {"ok": True})
            self.assertFalse(apply.permit_path("ana", good["permit"]).exists())
            self.assertEqual(len(tracker.load("ana")[-1]["dispatches"]), 1)
            self.assertFalse(self.gate_in_node(good)["ok"])             # single use
        row = tracker.load("ana")[-1]
        self.assertEqual(row["status"], "prepared")
        self.assertEqual(tracker.quota("ana", "linkedin")["platform_left"], 4)    # counted while its result is unknown

    def test_helper_cannot_click_without_the_gate_and_does_not_mislabel_a_refusal(self):
        source = (ROOT / "apply/harness_browser.js").read_text(encoding="utf-8")
        body = source[source.index("async function send("):source.index("async function checkChallenge")]
        self.assertLess(body.index("finalGate("), body.index("node.click("))
        self.assertIn("refused: true", body)
        self.sign("go-live", RISK)
        with self.scheduled():
            self.session.request.side_effect = [{"url": self.url}, {"ok": True}, {"refused": True, "why": "limit reached"}]
            with self.assertRaisesRegex(ValueError, "Submit refused: limit reached"):
                self.browser.action("ana", "submit", key=self.key, id="7")
        row = tracker.load("ana")[-1]
        self.assertEqual(row["status"], "prepared")                      # a refusal is not an uncertain send
        self.assertNotIn("browser_submission_uncertain", row)

    def test_apply_check_cli_fails_closed(self):
        self.sign("go-live", RISK)
        base = [sys.executable, str(ROOT / "scripts/apply.py"), "ana", "check", "--platform", "linkedin", "--key", self.key]
        def ask(*extra, env=None):
            r = subprocess.run(base + list(extra), capture_output=True, encoding="utf-8", env=env or os.environ.copy())
            return json.loads(r.stdout.strip().splitlines()[-1])
        self.assertFalse(ask("--permit=" + "0" * 64, "--consume")["ok"])
        self.assertFalse(ask()["ok"])
        with self.scheduled():
            token = json.loads(os.environ["HARNESS_LINKEDIN_PERMITS"])[self.key]
            self.assertTrue(ask("--permit=" + token)["ok"])
            self.assertFalse(ask("--permit=" + token, env=os.environ | {"HARNESS_LINKEDIN_RUN": ""})["ok"])
            subprocess.run(base[:-1] + ["linkedin:456", "--permit=" + token, "--consume"], env=os.environ.copy(), capture_output=True)
            self.assertTrue(apply.permit_path("ana", token).exists())

    # --- quota: sends count whatever the status says afterwards; attempts do not ---------------------------------------

    def test_unconfirmed_attempts_are_reported_but_do_not_use_the_quota(self):
        for i, status in enumerate(("dry-run", "manual-review", "interview", "skipped", "failed")):
            key = f"linkedin:9{i}"
            tracker.add("ana", {"key": key, "platform": "linkedin", "url": self.url})
            tracker.set_status("ana", key, "prepared")
            tracker.record_dispatch("ana", key)                         # the click was gated
            tracker.set_status("ana", key, status, by="agent")          # then someone changes the status
        q = tracker.quota("ana", "linkedin")
        limits = state.default_state("ana")["limits"]
        self.assertEqual((q["platform_left"], q["day_left"]), (limits["per_platform"], limits["per_day"]))
        self.assertEqual(tracker.attempts("ana", "linkedin"), {"attempts_today": 5, "unconfirmed_today": 5})
        self.assertEqual(tracker.unconfirmed_streak("ana", "linkedin"), 5)
        tracker.set_status("ana", "linkedin:94", "submitted", by="script")          # a later confirmation does
        self.assertEqual(tracker.quota("ana", "linkedin")["platform_left"], limits["per_platform"] - 1)

    def test_submitted_then_changed_still_counts_and_uncertain_does_not(self):
        key = "linkedin:777"
        tracker.add("ana", {"key": key, "platform": "linkedin", "url": self.url})
        tracker.set_status("ana", key, "submitted", by="script")
        before = tracker.quota("ana", "linkedin")
        tracker.set_status("ana", key, "interview", by="agent")         # status moved on: the send still happened today
        self.assertEqual(tracker.quota("ana", "linkedin"), before)
        # An uncertain result (clicked, no confirmation) is an attempt, not a send.
        self.sign("go-live", RISK)
        with self.scheduled():
            self.session.request.side_effect = lambda command, **p: (
                {"confirmed": False} if command == "submit" and self.final_gate(p)["ok"] else self.dispatch(command, **p))
            with self.assertRaisesRegex(ValueError, "No new application confirmation"):
                self.browser.action("ana", "submit", key=self.key, id="7")
        row = next(r for r in tracker.load("ana") if r["key"] == self.key)
        self.assertEqual(row["status"], "manual-review")
        after = tracker.quota("ana", "linkedin")
        self.assertEqual((after["platform_left"], tracker.attempts("ana", "linkedin")["unconfirmed_today"]), (before["platform_left"], 1))

    # --- scheduled-run proof ------------------------------------------------------------------------------------

    def test_manual_runs_cannot_claim_to_be_scheduled(self):
        self.sign("go-live", RISK)
        right = apply.schedule_token("ana", create=True)
        for label, given in {"bare flag": "", "guess": "0" * 64, "other person's": apply.schedule_token("bea", create=True)}.items():
            with self.subTest(label), self.scheduled(given):
                self.assertNotIn("HARNESS_LINKEDIN_RUN", os.environ)
                self.assertNotIn("HARNESS_LINKEDIN_PERMITS", os.environ)
                self.refuse("scheduled")
        with patch("apply.origin", return_value="agent"), self.scheduled(right):
            self.assertNotIn("HARNESS_LINKEDIN_RUN", os.environ)        # an agent's shell is never a scheduler
        # The proof is bound to the run lock, the run's start time and the process environment.
        with self.scheduled():
            nonce = os.environ["HARNESS_LINKEDIN_RUN"]
            self.assertTrue(apply.scheduled_run("ana"))
            lock = run_prepare.lock_path("ana")
            with patch.dict(os.environ, HARNESS_LINKEDIN_RUN=""):
                self.assertFalse(apply.scheduled_run("ana"))
            with patch("apply.time.time", return_value=apply.time.time() + apply.RUN_SECONDS + 1):
                self.assertFalse(apply.scheduled_run("ana"))            # a stale proof dies with the run window
            os.utime(lock, ns=(1, 1))                                   # lock taken over or rewritten: proof no longer matches
            self.assertFalse(apply.scheduled_run("ana"))
            self.assertTrue(nonce)
        self.assertFalse(apply.run_proof_path("ana").exists())          # removed when the run ends
        self.assertFalse(apply.scheduled_run("ana", nonce))
        proof_after_manual_start = apply.start_run("ana", right)        # the lock here is this test's own: allowed...
        self.assertTrue(proof_after_manual_start)
        run_prepare.lock_path("ana").write_text("1")                    # ...but a lock owned by another process is not
        self.assertEqual(apply.start_run("ana", right), "")
        apply.end_run("ana")

    def test_schedule_print_never_shows_the_token_and_install_creates_it(self):
        token = apply.schedule_token("ana", create=True)
        self.assertEqual(apply.schedule_token("ana", create=True), token)       # created once, then stable
        self.assertRegex(token, r"^[0-9a-f]{64}$")
        with patch("sys.argv", ["schedule.py", "install", "ana", "--runner", "agent", "--print"]), \
                patch("sys.stdout", new_callable=__import__("io").StringIO) as out:
            schedule.main()
        self.assertNotIn(token, out.getvalue())
        self.assertIn("--scheduled", out.getvalue() + schedule.plist("ana", 9, 0, "agent"))
        schedule.MASK_TOKEN = False
        self.assertIn(token, schedule.plist("ana", 9, 0, "agent"))
        self.assertNotIn("--scheduled", schedule.plist("ana", 9, 0, "prepare"))

    # --- Chrome hook: the active candidate and the LinkedIn target -------------------------------------------------

    def hook(self, payload, **env):
        merged = {k: v for k, v in os.environ.items() if k != "JOB_ACTIVE_CANDIDATE"} | {"CLAUDE_PROJECT_DIR": str(ROOT)} | env
        return subprocess.run([sys.executable, str(ROOT / "hooks/gate.py")], input=json.dumps(payload), text=True,
                              capture_output=True, env=merged)

    def test_hook_judges_the_active_candidate_and_any_linkedin_target(self):
        import shutil as sh
        sh.copytree(self.d, self.tmp / "bea")
        state.save_state("bea", state.default_state("bea"))
        self.sign("go-live")
        state.set_mode("ana", "live")                                   # ana is live with a valid go-live; bea is not
        click = lambda summary, **extra: {"tool_name": "mcp__claude-in-chrome__computer",
                                          "tool_input": {"action": "left_click", "action_summary": summary} | extra}
        seek = click("Submits the application on SEEK")
        self.assertEqual(self.hook(seek, JOB_ACTIVE_CANDIDATE="ana").returncode, 0)
        self.assertEqual(self.hook(seek, JOB_ACTIVE_CANDIDATE="bea").returncode, 2)      # not "any candidate"
        self.assertEqual(self.hook(seek, JOB_ACTIVE_CANDIDATE="nobody").returncode, 2)
        self.assertEqual(self.hook(seek).returncode, 2)                  # two candidates, none marked: unknown, closed
        # LinkedIn is recognised by URL or any field, not only by the action text.
        for extra in ({"url": "https://www.linkedin.com/jobs/view/123/"}, {"text": "https://media.licdn.com/x"},
                      {"tabUrl": "https://WWW.LINKEDIN.COM/jobs/view/1"}):
            with self.subTest(extra):
                self.assertEqual(self.hook(click("Submit application", **extra), JOB_ACTIVE_CANDIDATE="ana").returncode, 2)
        batch = {"tool_name": "mcp__claude-in-chrome__browser_batch", "tool_input": {"actions": [
            {"name": "computer", "input": {"action": "left_click", "action_summary": "Clicks Submit",
                                           "url": "https://www.linkedin.com/jobs/view/1"}}]}}
        self.assertEqual(self.hook(batch, JOB_ACTIVE_CANDIDATE="ana").returncode, 2)


@unittest.skipUnless(shutil.which("node"), "Node is not installed")
class TestLinkedInControls(unittest.TestCase):
    def test_helper_detects_prompts_and_only_allows_modal_submit(self):
        # Run the actual page-side checks with a tiny DOM and no Chrome or network.
        subprocess.run(["node", "-e", r"""
const assert = require("node:assert/strict");
const vm = require("node:vm");
const source = require("node:fs").readFileSync("apply/harness_browser.js", "utf8");
const document = {body: {innerText: ""}, querySelectorAll: () => []};
const ctx = {require, process, document, location: {pathname: "/jobs/view/123/"}, window: {}, URL};
vm.runInNewContext(source.split("(async () => {")[0] +
  "page = {evaluateHandle: (fn, arg) => fn(arg)}; this.api = elements()", ctx);
ctx.api.then(api => {
  for (const text of ["CAPTCHA", "Verify your identity", "Sign in", "Security check", "Anti-bot challenge"]) {
    document.body.innerText = text;
    assert.equal(api.challenge(), true, text);
  }
  document.body.innerText = "Review your application";
  assert.equal(api.challenge(), false);
  const button = {closest: () => ({}), matches: sel => sel.includes("button"), getAttribute: () => null,
                  innerText: "Submit application"};
  assert.equal(api.easyControl(button, true), true);
  assert.equal(api.easyControl(button, false), false);
  assert.equal(api.easyControl({...button, closest: () => null}, true), false);
  assert.equal(api.easyControl({...button, innerText: "Save profile"}, true), false);
});
"""], cwd=ROOT, check=True)
