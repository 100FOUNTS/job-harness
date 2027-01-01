"""Guards around a real submission: the SEEK script asks the harness itself, every status change says who made it,
and every hook block is logged for the panel."""
import json
import os
import shutil
import subprocess
import sys
import unittest
import unittest.mock
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

from test_core import Base  # noqa: E402


def accept_seek_risk(slug):
    import passphrase
    from gates import request, sign_with_passphrase

    password = "correct horse battery"
    passphrase.atomic_file(passphrase.password_file(), json.dumps(passphrase.hash_password(password)).encode())
    sign_with_passphrase(slug, request(slug, "riesgo-seek-quick-apply", [], "risk"), password, "panel")


def go_live(slug="ana", mode="easy"):
    from gates import request, sign_with_passphrase
    from state import default_state, save_state, set_mode
    save_state(slug, default_state(slug))
    password = "correct horse battery"
    accept_seek_risk(slug)
    sign_with_passphrase(slug, request(slug, "go-live", ["intake.json"], "go"), password, "terminal")
    set_mode(slug, mode)


def check_cli(slug="ana", *args):
    r = subprocess.run([sys.executable, str(ROOT / "scripts/apply.py"), slug, "check", *args], capture_output=True,
                       encoding="utf-8", env=os.environ.copy())
    r.check_returncode()
    return json.loads(r.stdout.strip().splitlines()[-1])


class TestStoppedForms(unittest.TestCase):
    def test_the_exact_question_is_kept_once_and_notified(self):
        from apply import stopped_by, stuck_message
        res = {"unanswered": ["Do you hold a forklift licence?"] * 3, "errors": ["Do you agree to the Privacy Policy (You must accept to continue)"]}
        blocked = stopped_by(res)
        self.assertEqual(blocked, ["Do you hold a forklift licence?", "Do you agree to the Privacy Policy (You must accept to continue)"])
        text = stuck_message([{"title": "Officer", "company": "Acme", "blocked_on": blocked}, {"title": "Sent", "blocked_on": []}])
        self.assertEqual(text, "1 form stopped. Acme: Do you hold a forklift licence?")
        self.assertEqual(stuck_message([{"title": "Sent", "blocked_on": []}]), "")

    def test_answers_that_contradict_the_person_stop_the_form(self):
        import answer
        with unittest.mock.patch.object(answer, "own_salary", return_value=90000.0), \
                unittest.mock.patch.object(answer, "history_text", return_value="arcgis and microsoft excel"):
            check = lambda q, a, src="rule:x": answer.check_answers("ana", [{"q": q, "a": a, "src": src}])
            self.assertTrue(check("What's your expected hourly rate?", "$10", "answers.json"))
            self.assertFalse(check("What's your expected hourly rate?", "$45"))
            self.assertFalse(check("What is your expected annual base salary?", "$80k - $100k"))
            self.assertTrue(check("Do you have experience using ArcGIS?", "No"))
            self.assertFalse(check("Do you have experience using ArcGIS?", "No", "answers.json"))    # the person's own word
            self.assertFalse(check("Do you have experience using Surfer?", "No"))
            self.assertFalse(check("Do you have an ArcGIS certificate?", "No"))


@unittest.skipUnless(shutil.which("node"), "Node is not installed")
class TestPrivacyConsent(unittest.TestCase):
    def run_boxes(self, labels, reply):
        source = (ROOT / "apply" / "apply_seek.js").read_text(encoding="utf-8")
        code = source[source.index("const PRIVACY = "):source.index("(async () => {\n  if (!python)")]
        js = """class SafeStop extends Error {}
const out = {answered: []}, human = async () => {}, ticked = [];
const answer = () => (REPLY);
CODE
const box = (label) => ({isChecked: async () => false, check: async () => ticked.push(label),
  evaluate: async (fn) => fn({labels: [{innerText: label}]})});
const page = {locator: () => ({all: async () => LABELS.map(box)})};
acceptPrivacy(page).then(() => console.log(JSON.stringify(ticked)), (e) => console.log(JSON.stringify(e.constructor.name)));
""".replace("REPLY", json.dumps(reply)).replace("CODE", code).replace("LABELS", json.dumps(labels))
        r = subprocess.run(["node", "-"], input=js, capture_output=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_only_an_approved_privacy_box_is_ticked(self):
        privacy = "Do you agree to the Privacy Policy. Click here to view"
        others = ["I agree to the privacy policy and to marketing emails", "Show strong interest", "Join our talent pool"]
        approved = {"answer": "Yes", "source": "answers.json"}
        self.assertEqual(self.run_boxes([privacy, *others], approved), [privacy])
        self.assertEqual(self.run_boxes([privacy], {"answer": "Yes", "source": "rule:willingness"}), "SafeStop")


class TestCanSubmit(Base):
    def setUp(self):
        env = {k: v for k, v in os.environ.items()
               if k not in ("CLAUDECODE", "JOB_HUMAN_SIGN") and not k.startswith("CODEX_")}
        patch = unittest.mock.patch.dict(os.environ, env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        super().setUp()
        os.environ.update(JOB_PRIVATE_DIR=str(self.tmp / "_private"), JOB_DATA_DIR=str(self.tmp / "_data"))

    def test_dry_run_mode_refuses(self):
        from apply import can_submit
        from state import default_state, save_state
        save_state("ana", default_state("ana"))
        ok, why = can_submit("ana")
        self.assertFalse(ok)
        self.assertIn("not easy/full", why)
        self.assertFalse(check_cli()["ok"])

    def test_easy_mode_without_go_live_refuses(self):
        from apply import can_submit
        from state import default_state, save_state, set_mode
        save_state("ana", default_state("ana"))
        set_mode("ana", "easy")                      # easy itself does not ask for go-live: the submission does
        self.assertFalse(can_submit("ana")[0])

    def track_jobs(self, limit=1):
        import tracker
        (self.d / "targets.json").write_text(json.dumps({"tracks": [{"id": "hse", "max_per_day": limit}, {"id": "water"}]}),
                                             encoding="utf-8")
        doc = str(self.d / "intake.json")
        for key, track in (("seek:1", "hse"), ("seek:2", "hse"), ("seek:3", "water")):
            tracker.add("ana", {"key": key, "platform": "seek", "title": key, "track": track, "cv": doc, "letter": doc})
            tracker.set_status("ana", key, "prepared")
        return tracker

    def test_track_limit_counts_only_automatic_sends(self):
        from apply import can_submit, create_permit
        go_live()
        tracker = self.track_jobs()
        tracker.set_status("ana", "seek:1", "submitted", by="panel")     # by hand: does not use the track's limit
        self.assertTrue(can_submit("ana", "seek", "seek:2")[0])
        tracker.record_dispatch("ana", "seek:1")
        ok, why = can_submit("ana", "seek", "seek:2")
        self.assertFalse(ok)
        self.assertIn("track 'hse'", why)
        self.assertFalse(check_cli("ana", "--key=seek:2", "--permit", create_permit("ana"))["ok"])
        self.assertTrue(can_submit("ana", "seek", "seek:1")[0])          # its own dispatch is not counted against it
        self.assertTrue(can_submit("ana", "seek", "seek:3")[0])

    def test_attempts_do_not_use_limits_but_three_unconfirmed_stop_the_day(self):
        from apply import can_submit
        go_live()
        tracker = self.track_jobs(limit=1)
        for key in ("seek:1", "seek:2", "seek:3"):
            self.assertTrue(can_submit("ana", "seek", key)[0], key)      # the failed hse attempt leaves the limit free
            tracker.record_dispatch("ana", key)
            tracker.set_status("ana", key, "manual-review", by="script")
        self.assertEqual(tracker.quota("ana", "seek")["platform_left"], 5)
        ok, why = can_submit("ana", "seek", "seek:1")
        self.assertFalse(ok)
        self.assertIn("without a confirmation", why)
        tracker.set_status("ana", "seek:3", "submitted", by="script")
        self.assertTrue(can_submit("ana", "seek", "seek:1")[0])

    def test_track_limit_fails_closed_on_an_invalid_value(self):
        from apply import can_submit
        go_live()
        self.track_jobs(limit=0)
        self.assertFalse(can_submit("ana", "seek", "seek:1")[0])

    def test_scripted_run_leaves_jobs_over_the_track_limit_prepared(self):
        import apply
        go_live()
        tracker = self.track_jobs()
        sent = []

        def run_node(args, **kw):
            sent.append(args[-1])
            self.assertTrue(apply.check_permit("ana", kw["env"]["JOB_SUBMIT_PERMIT"], consume=True))
            return subprocess.CompletedProcess(args, 0, '{"outcome":"submitted"}', "")

        with unittest.mock.patch("apply.apply_routes", return_value={}), unittest.mock.patch("apply.time.sleep"), \
                unittest.mock.patch("apply.osutil.node", return_value="node"), \
                unittest.mock.patch("apply.profile_dir", return_value=self.tmp), \
                unittest.mock.patch("apply.subprocess.run", side_effect=run_node):
            apply.apply("ana", False)
        self.assertEqual(sent, ["seek:1", "seek:3"])
        self.assertEqual({a["key"]: a["status"] for a in tracker.load("ana")},
                         {"seek:1": "submitted", "seek:2": "prepared", "seek:3": "submitted"})

    def test_signed_go_live_allows_and_broken_seal_refuses(self):
        from apply import can_submit, create_permit
        go_live()
        self.assertTrue(can_submit("ana")[0])
        self.assertFalse(check_cli()["ok"])
        permit = create_permit("ana")
        self.assertTrue(check_cli("ana", "--permit", permit)["ok"])
        self.assertTrue(check_cli("ana", "--permit", permit, "--consume")["ok"])
        self.assertFalse(check_cli("ana", "--permit", permit)["ok"])
        (self.d / "intake.json").write_text("{}", encoding="utf-8")      # edited after signing → seal broken
        ok, why = can_submit("ana")
        self.assertFalse(ok)
        self.assertIn("seal broken", why)

    @unittest.skipUnless(shutil.which("node"), "Node is not installed")
    def test_seek_submit_with_signed_go_live_still_needs_a_permit(self):
        go_live()
        profile = self.tmp / "profile"
        env = os.environ.copy()
        env.pop("JOB_SUBMIT_PERMIT", None)
        result = subprocess.run(["node", str(ROOT / "apply/apply_seek.js"), "ana", "123",
                                 "cv.pdf", "letter.pdf", "submit", "--launcher-stdin", str(profile), "seek:123"],
                                input=json.dumps(sys.executable),
                                capture_output=True, encoding="utf-8", env=env, timeout=10)
        self.assertEqual(result.returncode, 3, result.stderr)
        outcome = json.loads(result.stdout)
        self.assertEqual(outcome["outcome"], "refused")
        self.assertIn("permit", outcome["note"])
        self.assertFalse(profile.exists())

    # --- the verifier of a send is never chosen by the caller (JOB_PYTHON, stdin of a stand-alone run, other profile) ---

    def fake_python(self):
        marker = self.tmp / "fake-ran"
        fake = self.tmp / "fake" / "python3"
        fake.parent.mkdir()
        fake.write_text(f"#!/bin/sh\ntouch '{marker}'\necho '{{\"ok\": true}}'\n")
        fake.chmod(0o755)
        return fake, marker

    def submit_gate(self, python, token, profile, *, env=None, launched=True):
        """Run only submitAllowed() of the real apply_seek.js (no browser), with a stand-in stdin and argv."""
        from common import browser_dir
        script = r"""
const vm = require("node:vm");
const path = require("node:path");
const source = require("node:fs").readFileSync("apply/apply_seek.js", "utf8");
const [argv, env] = JSON.parse(process.argv[1]);
const ctx = {require, process: {argv, env, stdin: {isTTY: false}}, __dirname: path.resolve("apply"), console};
vm.runInNewContext(source.split("(async () => {")[0] + ";this.out = submitAllowed(false)", ctx);
console.log(JSON.stringify(ctx.out));
"""
        argv = [None, None, "ana", "123", "cv.pdf", "letter.pdf", "submit"] + (["--launcher-stdin"] if launched else []) + [
            str(profile or browser_dir("ana")), "seek:123"]
        child_env = os.environ.copy() | (env or {})
        r = subprocess.run(["node", "-e", script, json.dumps([argv, {"JOB_SUBMIT_PERMIT": token}])], cwd=ROOT,
                           input=json.dumps(python), capture_output=True, encoding="utf-8", env=child_env, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    @unittest.skipUnless(shutil.which("node") and os.name != "nt", "Node and a POSIX shell are needed")
    def test_verifier_comes_from_the_launcher_and_its_permit_never_from_the_environment(self):
        from apply import create_permit, permit_path
        from common import browser_dir
        go_live()
        fake, marker = self.fake_python()
        token = create_permit("ana")
        # The launcher's own interpreter, recorded in the private permit, is accepted.
        self.assertTrue(self.submit_gate(sys.executable, token, None)["ok"])
        # JOB_PYTHON (the old override) is ignored: the fake is never run, the real verifier decides.
        self.assertTrue(self.submit_gate(sys.executable, token, None, env={"JOB_PYTHON": str(fake)})["ok"])
        self.assertFalse(marker.exists())
        # A different interpreter on the pipe, even a correctly named one that always says yes, is refused unrun.
        for label, python, profile in (("fake python3", str(fake), None), ("not python", "/bin/sh", None),
                                       ("relative", "python3", None), ("nothing", None, None),
                                       ("other profile", sys.executable, self.tmp / "elsewhere" / "ana")):
            with self.subTest(label):
                out = self.submit_gate(python, token, profile, env={"JOB_PYTHON": str(fake)})
                self.assertFalse(out["ok"], out)
                self.assertFalse(marker.exists())
                self.assertTrue(permit_path("ana", token).exists())      # a refusal spends nothing
        # Without the launcher flag (a stand-alone run) there is no verifier at all.
        self.assertFalse(self.submit_gate(sys.executable, token, None, launched=False)["ok"])
        self.assertTrue(browser_dir("ana").parent.name == "browser")

    @unittest.skipUnless(shutil.which("node") and os.name != "nt", "Node and a POSIX shell are needed")
    def test_standalone_helper_fails_closed_even_with_a_real_permit_and_a_fake_verifier(self):
        from apply import create_permit, permit_path
        go_live()
        fake, marker = self.fake_python()
        token = create_permit("ana")
        env = os.environ | {"JOB_SUBMIT_PERMIT": token, "JOB_PYTHON": str(fake), "PATH": f"{fake.parent}:{os.environ['PATH']}"}
        for mode in ("submit", "dry"):
            r = subprocess.run(["node", str(ROOT / "apply/apply_seek.js"), "ana", "123", "cv.pdf", "letter.pdf", mode,
                                str(self.tmp / "profile"), "seek:123"], capture_output=True, encoding="utf-8", env=env, timeout=60)
            out = json.loads(r.stdout.strip().splitlines()[-1])
            self.assertEqual((r.returncode, out["outcome"]), (3, "refused"), mode)
            self.assertIn("Missing Python launcher", out["note"])
        self.assertFalse(marker.exists())                               # neither JOB_PYTHON nor a PATH python3 ran
        self.assertTrue(permit_path("ana", token).exists())
        self.assertFalse((self.tmp / "profile").exists())

    def test_launcher_records_its_interpreter_in_the_permit_and_does_not_forward_job_python(self):
        from apply import create_permit, permit_path
        token = create_permit("ana")
        self.assertEqual(json.loads(permit_path("ana", token).read_text(encoding="utf-8"))["python"], sys.executable)
        source = (ROOT / "apply/apply_seek.js").read_text(encoding="utf-8")
        self.assertNotIn("JOB_PYTHON", source)
        self.assertNotIn('"python3"', source)

    def test_quota_spent_refuses(self):
        from apply import can_submit
        go_live()
        with unittest.mock.patch("apply.quota", return_value={"platform_left": 0, "day_left": 3, "week_left": 9}):
            ok, why = can_submit("ana")
        self.assertFalse(ok)
        self.assertIn("limit", why)


@unittest.skipUnless(shutil.which("node"), "Node is not installed")
class TestSeekScriptAsksTheHarness(Base):
    def test_direct_submit_without_go_live_opens_nothing(self):
        from state import default_state, save_state
        save_state("ana", default_state("ana"))
        r = subprocess.run(["node", str(ROOT / "apply/apply_seek.js"), "ana", "123", "cv.pdf", "letter.pdf", "submit",
                            str(self.tmp / "profile"), "seek:123"], capture_output=True, encoding="utf-8",
                           env=os.environ | {"JOB_PYTHON": sys.executable}, timeout=60)
        out = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual(out["outcome"], "refused")
        self.assertIn("Missing Python launcher", out["note"])
        self.assertFalse((self.tmp / "profile").exists())               # no browser was opened


class TestWhoChangedTheStatus(Base):
    def setUp(self):
        super().setUp()
        from tracker import add
        add("ana", {"key": "seek:1", "title": "T", "company": "C", "url": "u", "platform": "seek"})

    def last(self):
        from tracker import load
        return load("ana")[0]["history"][-1]["by"]

    def test_explicit_origin_wins(self):
        from tracker import set_status
        with unittest.mock.patch.dict(os.environ, {"CLAUDECODE": "1"}):
            set_status("ana", "seek:1", "applied", note="from the panel", by="panel")
        self.assertEqual(self.last(), "panel")

    def test_agent_shell_is_recorded(self):
        from tracker import set_status
        with unittest.mock.patch.dict(os.environ, {"CLAUDECODE": "1"}):
            set_status("ana", "seek:1", "submitted")
        self.assertEqual(self.last(), "agent")
        with unittest.mock.patch.dict(os.environ, {"CODEX_SANDBOX": "seatbelt"}):
            set_status("ana", "seek:1", "interview")
        self.assertEqual(self.last(), "agent")

    def test_plain_terminal(self):
        from tracker import set_status
        env = {k: v for k, v in os.environ.items() if k != "CLAUDECODE" and not k.startswith("CODEX_")}
        with unittest.mock.patch.dict(os.environ, env, clear=True):
            set_status("ana", "seek:1", "applied")
        self.assertEqual(self.last(), "terminal")


class TestBlocksLog(Base):
    def hook(self, payload):
        env = os.environ | {"CLAUDE_PROJECT_DIR": str(ROOT), "JOB_DATA_DIR": str(self.tmp / "_data")}
        return subprocess.run([sys.executable, str(ROOT / "hooks/gate.py")], input=json.dumps(payload),
                              capture_output=True, encoding="utf-8", env=env).returncode

    def lines(self):
        f = self.tmp / "_data/logs/blocks.jsonl"
        return [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines()] if f.exists() else []

    def test_a_block_is_logged_with_an_excerpt_and_never_the_content(self):
        self.assertEqual(self.hook({"tool_name": "Write", "tool_input": {
            "file_path": "candidates/ana/tracker.json", "content": "SECRET-BODY"}}), 2)
        (b,) = self.lines()
        self.assertEqual((b["tool"], b["what"]), ("Write", "candidates/ana/tracker.json"))
        self.assertIn("bookkeeping", b["reason"])
        self.assertNotIn("SECRET-BODY", json.dumps(b))

    def test_allowed_calls_are_not_logged(self):
        self.assertEqual(self.hook({"tool_name": "Bash", "tool_input": {"command": "ls"}}), 0)
        self.assertEqual(self.lines(), [])

    def test_browser_submit_is_logged(self):
        self.assertEqual(self.hook({"tool_name": "mcp__claude-in-chrome__computer", "tool_input": {
            "action": "left_click", "action_summary": "Click Submit application"}}), 2)
        self.assertEqual(self.lines()[0]["what"], "Click Submit application")

    def test_recent_reads_newest_first_and_skips_old(self):
        with unittest.mock.patch.dict(os.environ, {"JOB_DATA_DIR": str(self.tmp / "_data")}):
            import blocks
            f = blocks.log_file()
            f.parent.mkdir(parents=True)
            f.write_text("\n".join(json.dumps({"date": d, "tool": "Bash", "reason": r, "what": ""}) for d, r in
                                   (("2020-01-01T00:00:00+08:00", "old"), ("2999-01-01T00:00:00+08:00", "a"),
                                    ("2999-01-02T00:00:00+08:00", "b"))) + "\nnot json\n", encoding="utf-8")
            self.assertEqual([b["reason"] for b in blocks.recent()], ["b", "a"])


if __name__ == "__main__":
    unittest.main()
