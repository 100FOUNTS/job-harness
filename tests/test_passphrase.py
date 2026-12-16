"""Exercise signing and the send boundary with fictional data and isolated private state."""
import concurrent.futures
import io
import json
import os
import shlex
import stat
import subprocess
import sys
import unittest
from unittest.mock import patch

from test_core import Base, ROOT

import apply
import gates
import panel
import passphrase
import state

PHRASE = "correct horse battery"


class TestPassphrase(Base):
    def setUp(self):
        super().setUp()
        env = patch.dict(os.environ, JOB_PRIVATE_DIR=str(self.tmp / "private area"),
                         JOB_DATA_DIR=str(self.tmp / "data"), JOB_HUMAN_SIGN="go-live")
        env.start()
        self.addCleanup(env.stop)

    def set_phrase(self):
        with patch("passphrase.sys.stdin.isatty", return_value=True), patch("passphrase.origin", return_value="terminal"), \
                patch("passphrase.getpass", side_effect=[PHRASE, PHRASE]) as prompt:
            passphrase.set_passphrase()
            self.assertEqual(prompt.call_count, 2)

    def request(self):
        return gates.request("ana", "go-live", ["intake.json"], "Review the sending configuration")

    def test_set_requires_own_interactive_terminal_and_minimum_length(self):
        for tty, origin, phrase in [(False, "terminal", PHRASE), (True, "agent", PHRASE),
                                    (True, "terminal", "short")]:
            with patch("passphrase.sys.stdin.isatty", return_value=tty), patch("passphrase.origin", return_value=origin), \
                    patch("passphrase.getpass", return_value=phrase), self.assertRaises(SystemExit):
                passphrase.set_passphrase()
            self.assertFalse(passphrase.configured())
        self.set_phrase()
        self.assertNotIn(PHRASE, passphrase.password_file().read_text(encoding="utf-8"))
        if os.name != "nt":                     # Windows has no POSIX file modes
            self.assertEqual(stat.S_IMODE(passphrase.password_file().stat().st_mode), 0o600)
        self.assertTrue(passphrase.verify(PHRASE))

    def test_persistent_rate_limit(self):
        self.set_phrase()
        for _ in range(4):
            self.assertFalse(passphrase.verify("wrong"))
        with self.assertRaisesRegex(passphrase.Refused, "Too many"):
            passphrase.verify("wrong")
        check = subprocess.run([sys.executable, "-c", "import passphrase; passphrase.verify('wrong')"],
                               cwd=ROOT / "scripts", capture_output=True, encoding="utf-8")
        self.assertNotEqual(check.returncode, 0)
        self.assertIn("Too many", check.stderr)
        with self.assertRaisesRegex(passphrase.Refused, "Too many"):
            passphrase.verify(PHRASE)
        with patch("passphrase.time.time", return_value=passphrase.time.time() + 901):
            self.assertTrue(passphrase.verify(PHRASE))
            self.assertFalse(passphrase.verify("wrong"))

    def test_signature_hmac_and_tampering(self):
        self.set_phrase()
        gid = self.request()
        gates.sign_with_passphrase("ana", gid, PHRASE, "terminal")
        rec = gates.find("ana", gid)
        sig = rec["signed_by"]
        self.assertEqual((sig["by"], sig["method"], sig["via"]), ("human", "passphrase", "terminal"))
        self.assertEqual(len(sig["mac"]), 64)
        self.assertEqual(len(passphrase.sign_key()), 32)
        if os.name != "nt":                     # Windows has no POSIX file modes
            self.assertEqual(stat.S_IMODE((passphrase.private_dir() / "sign_key").stat().st_mode), 0o600)
        self.assertTrue(gates.valid_approval("ana", "go-live")[0])
        sig["mac"] = "0" * 64
        gates.write(rec.copy())
        self.assertFalse(gates.valid_approval("ana", "go-live")[0])
        del sig["mac"]
        gates.write(rec)
        self.assertFalse(gates.valid_approval("ana", "go-live")[0])

    def test_legacy_human_approval_still_valid(self):
        gid = self.request()
        rec = gates.find("ana", gid)
        del rec["code"]
        rec.update(status="signed", signed_by={"by": "human", "date": "2025-01-01"})
        gates.write(rec)
        self.assertTrue(gates.valid_approval("ana", "go-live")[0])

    def test_legacy_signature_forged_after_the_snapshot_is_refused(self):
        self.assertFalse(gates.valid_approval("ana", "go-live")[0])        # first run: the legacy list is written now
        self.assertTrue(gates.legacy_file().exists())
        gid = self.request()
        rec = gates.find("ana", gid)
        del rec["code"]
        rec.update(status="signed", signed_by={"by": "human", "date": "2025-01-01"})   # written later, e.g. by an agent
        gates.write(rec)
        ok, why = gates.valid_approval("ana", "go-live")
        self.assertFalse(ok)
        self.assertIn("valid human signature", why)

    def test_seal_detects_changed_harness_code(self):
        code = self.tmp / "send.py"
        code.write_text("original", encoding="utf-8")
        self.set_phrase()
        with patch("gates.CODE_FILES", ("send.py",)), patch("gates.ROOT", self.tmp):
            gid = self.request()
            gates.sign_with_passphrase("ana", gid, PHRASE, "terminal")
            self.assertIn("send.py", gates.checklist("ana", gates.find("ana", gid)))
            code.write_text("edited", encoding="utf-8")
            valid, why = gates.valid_approval("ana", "go-live")
            self.assertFalse(valid)
            self.assertIn("harness code changed: send.py", why)

    def test_terminal_flow_and_removed_confirmation(self):
        gid = self.request()
        cmd = [sys.executable, str(ROOT / "bin/job"), "sign", "ana", gid]
        r = subprocess.run(cmd, input="", capture_output=True, encoding="utf-8")
        self.assertIn("local panel", r.stderr)
        r = subprocess.run(cmd + ["--confirm", "ana"], input="", capture_output=True, encoding="utf-8")
        self.assertEqual(r.returncode, 2)
        with patch("gates.sys.stdin.isatty", return_value=True), self.assertRaisesRegex(SystemExit, "passphrase set"):
            gates.sign("ana", gid, False, "")
        self.set_phrase()
        with patch("gates.sys.stdin.isatty", return_value=True), patch("gates.getpass", return_value=PHRASE), \
                patch("sys.stdout", new_callable=io.StringIO) as out:
            gates.sign("ana", gid, False, "")
            self.assertIn("Sealed harness code", out.getvalue())
        self.assertTrue(gates.valid_approval("ana", "go-live")[0])

    def test_permit_is_scoped_and_single_use(self):
        token = apply.create_permit("ana")
        self.assertTrue(apply.check_permit("ana", token))
        self.assertFalse(apply.check_permit("bea", token))
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: apply.check_permit("ana", token, consume=True), range(2)))
        self.assertEqual(sorted(results), [False, True])
        self.assertFalse(apply.check_permit("ana", token))

    def test_expired_permits_are_refused_and_cleaned(self):
        token = apply.create_permit("ana")
        other = apply.create_permit("ana")
        with patch("apply.time.time", return_value=apply.time.time() + 7201):
            self.assertFalse(apply.check_permit("ana", token, consume=True))
            apply.create_permit("bea")
        self.assertFalse(apply.permit_path("ana", token).exists())
        self.assertFalse(apply.permit_path("ana", other).exists())

    def test_apply_agent_falls_back_unless_owner_opted_out(self):
        self.set_phrase()
        risk = gates.request("ana", "riesgo-seek-quick-apply", [], "risk")
        gates.sign_with_passphrase("ana", risk, PHRASE, "panel")
        gates.sign_with_passphrase("ana", self.request(), PHRASE, "terminal")
        state.save_state("ana", state.default_state("ana"))
        state.set_mode("ana", "easy")
        cv = self.d / "intake.json"
        job = {"key": "seek:1", "title": "T", "platform": "seek", "status": "prepared",
               "cv": str(cv), "letter": str(cv)}

        def run_node(args, **kw):
            permit = kw["env"].get("JOB_SUBMIT_PERMIT")
            if args[6] == "submit":
                self.assertTrue(apply.check_permit("ana", permit, consume=True))
            else:
                self.assertEqual(args[6], "dry")
                self.assertIsNone(permit)
            return subprocess.CompletedProcess(args, 0, '{"outcome":"dry-run"}', "")

        with patch("apply.origin", return_value="agent"), patch("apply.load", return_value=[job]), \
                patch("apply.apply_routes", return_value={}), patch("apply.profile_dir", return_value=self.tmp), \
                patch("apply.set_status"), patch("apply.record_dispatch") as dispatch, \
                patch("apply.subprocess.run", side_effect=run_node) as runner, \
                patch("sys.stdout", new_callable=io.StringIO) as out:
            apply.apply("ana", False)
            self.assertIn("Dry-run:", out.getvalue())
            dispatch.assert_not_called()
            self.assertEqual(runner.call_args.args[0][6], "dry")
            with patch.dict(os.environ, JOB_HUMAN_SIGN=""):
                gid = self.request()
                gates.sign("ana", gid, True, "User approved in chat: go ahead")
                self.assertTrue(gates.valid_approval("ana", "go-live")[0])
                apply.apply("ana", False)
            self.assertEqual(runner.call_args.args[0][6], "submit")
            dispatch.assert_called_once_with("ana", "seek:1")           # the permit was spent at the click gate

    def panel_request(self, path, *, body=None, peer="127.0.0.1", token=True, lan=False, remote=False):
        handler = panel.Handler.__new__(panel.Handler)
        handler.path = path
        handler.client_address = (peer, 1234)
        handler.headers = {"Host": "127.0.0.1"}
        if token:
            handler.headers["X-Panel-Token"] = panel.TOKEN
        raw = json.dumps(body).encode() if body is not None else b""
        handler.headers["Content-Length"] = str(len(raw))
        handler.rfile = io.BytesIO(raw)
        with patch.object(panel, "LAN", lan), patch.object(panel, "REMOTE", remote), \
                patch.object(handler, "send") as response:
            (handler.do_GET if body is None else handler.do_POST)()
            code, payload = response.call_args.args[:2]
        return code, payload

    def test_panel_requests_and_signs_risk_locally(self):
        self.set_phrase()
        body = {"slug": "ana", "type": "riesgo-seek-quick-apply"}
        for kwargs in ({"remote": True}, {"lan": True}, {"token": False}):
            self.assertEqual(self.panel_request("/request-risk", body=body, **kwargs)[0], 403)
        self.assertEqual(self.panel_request("/request-risk", body=body | {"type": "go-live"})[0], 400)
        code, payload = self.panel_request("/request-risk", body=body)
        self.assertEqual(code, 200)
        self.assertFalse(gates.valid_approval("ana", body["type"])[0])
        signing = {"slug": "ana", "id": json.loads(payload)["id"], "passphrase": PHRASE}
        self.assertEqual(self.panel_request("/sign", body=signing)[0], 200)
        self.assertTrue(gates.valid_approval("ana", body["type"])[0])

    def test_panel_rejects_a_risk_approval_only_with_the_passphrase(self):
        self.set_phrase()
        body = {"slug": "ana", "type": "riesgo-seek-quick-apply"}
        gid = json.loads(self.panel_request("/request-risk", body=body)[1])["id"]
        decline = {"slug": "ana", "id": gid, "note": "No"}
        self.assertEqual(self.panel_request("/reject", body=decline)[0], 403)                 # no passphrase: refused
        self.assertEqual(self.panel_request("/reject", body=decline | {"passphrase": "wrong"})[0], 403)
        self.assertEqual(self.panel_request("/reject", body=decline | {"passphrase": 7})[0], 403)
        self.assertEqual(gates.find("ana", gid)["status"], "pending")
        self.assertEqual(self.panel_request("/reject", body=decline | {"passphrase": PHRASE})[0], 200)
        done = gates.find("ana", gid)
        self.assertEqual((done["status"], done["rejected"]["by"], done["rejected"]["via"]), ("rejected", "human", "panel"))

    def test_panel_sign_requires_loopback_mode_token_and_passphrase(self):
        self.set_phrase()
        gid = self.request()
        body = {"slug": "ana", "id": gid, "passphrase": "a wrong secret"}
        for kwargs in ({"peer": "192.0.2.3"}, {"lan": True}, {"remote": True}):
            for route in ("/sign", "/reject"):
                code, payload = self.panel_request(route, body=body, **kwargs)
                self.assertEqual(code, 403)
                self.assertIn(b"127.0.0.1", payload)
        self.assertEqual(self.panel_request("/sign", body=body, token=False)[0], 403)
        code, payload = self.panel_request("/sign", body=body)
        self.assertEqual(code, 403)
        self.assertEqual(json.loads(payload)["reason"], "incorrect")
        self.assertNotIn(body["passphrase"].encode(), payload)
        self.assertEqual(gates.find("ana", gid)["status"], "pending")
        body["passphrase"] = PHRASE
        self.assertEqual(self.panel_request("/sign", body=body)[0], 200)
        code, payload = self.panel_request("/api/approvals?slug=ana")
        self.assertEqual(code, 200)
        signed, = json.loads(payload)["approvals"]
        self.assertEqual(signed["signed_by"]["via"], "panel")
        self.assertTrue(signed["seal_ok"])
        self.assertIn("scripts/apply.py", signed["code"])
        self.assertNotIn("mac", signed["signed_by"])
        self.assertNotIn(PHRASE.encode(), payload)
        gid = self.request()
        self.assertEqual(self.panel_request("/reject", body={"slug": "ana", "id": gid, "note": "Revise"})[0], 200)
        self.assertEqual(gates.find("ana", gid)["rejected"]["note"], "Revise")

    def test_hook_protects_private_paths_and_passphrase_setting(self):
        private = os.environ["JOB_PRIVATE_DIR"]
        for tool, fields in [
            ("Read", {"file_path": private + "/sign_key"}),
            ("Grep", {"path": private, "pattern": "hash"}),
            ("Glob", {"pattern": "~/.config/job-harness/**"}),
            ("Bash", {"command": "cat \"$JOB_PRIVATE_DIR/sign_key\""}),
            ("Bash", {"command": "rg hash " + shlex.quote(private)}),
            ("Bash", {"command": "cat ~/.config/job-harness/sign_key"}),
            ("Bash", {"command": "bin/job passphrase set"}),
            ("Bash", {"command": "echo '{}' > ~/.config/job-harness/permits/ana-0.json"}),
            ("Bash", {"command": "cp x " + shlex.quote(private) + "/legacy_signatures.json"}),
            ("Write", {"file_path": private + "/permits/ana-1.json", "content": "{}"}),
        ]:
            with self.subTest(tool=tool, fields=fields):
                r = subprocess.run([sys.executable, str(ROOT / "hooks/gate.py")],
                                   input=json.dumps({"tool_name": tool, "tool_input": fields}),
                                   capture_output=True, encoding="utf-8", env=os.environ | {"CLAUDE_PROJECT_DIR": str(ROOT)})
                self.assertEqual(r.returncode, 2, r.stderr)


if __name__ == "__main__":
    unittest.main()
