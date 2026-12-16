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
                                 "cv.pdf", "letter.pdf", "submit", str(profile), "seek:123"],
                                capture_output=True, text=True, env=env, timeout=10)
        self.assertEqual(result.returncode, 3, result.stderr)
        outcome = json.loads(result.stdout)
        self.assertEqual(outcome["outcome"], "refused")
        self.assertIn("permit", outcome["note"])
        self.assertFalse(profile.exists())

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
                           env=os.environ.copy(), timeout=60)
        out = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual(out["outcome"], "refused")
        self.assertIn("not easy/full", out["note"])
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
