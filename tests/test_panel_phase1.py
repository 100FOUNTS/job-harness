"""Status and local actions, release lookup, and ownership of launcher files."""
import io
import json
import os
import re
import shutil
import subprocess
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from test_panel_v3 import PanelBase

import apply
import blocks
import gates
import launcher
import panel
import passphrase
import run_prepare
import state
import update_check

PASSWORD = "a passphrase for the phase one tests"
RAW = b'{ "tracks" : [{"id":"water","priority":[1]}, {"id":"civil"}],\r\n "priority" : ["civil","water"], "note": "caf\\u00e9" }\r\n'
ORDER = ["water", "civil"]


class PhaseOneTests(PanelBase):
    def setUp(self):
        super().setUp()
        env = patch.dict(os.environ, {"JOB_DATA_DIR": str(self.tmp / "data"), "JOB_UPDATE_CHECK": "0",
                                      "JOB_HUMAN_SIGN": "go-live"})
        env.start()
        self.addCleanup(env.stop)
        self.targets = self.d / "targets.json"
        self.targets.write_bytes(RAW)
        secret = passphrase.hash_password(PASSWORD)
        passphrase.atomic_file(passphrase.password_file(), json.dumps(secret).encode())

    def call(self, path, body=None, token=True, lan=False, remote=False, headers=None):
        # Exercise real HTTP parsing and dispatch without requiring a socket.
        out = io.BytesIO()
        method = "POST" if body is not None else "GET"
        payload = json.dumps({"slug": "ana", **body}).encode() if body is not None else b""
        headers = {"Host": "127.0.0.1", "Content-Length": str(len(payload)), **(headers or {})}
        if token:
            headers["X-Panel-Token"] = panel.TOKEN
        raw = (f"{method} {path} HTTP/1.0\r\n" + "".join(f"{k}: {v}\r\n" for k, v in headers.items())
               + "\r\n").encode() + payload
        socket = Mock()
        socket.makefile.side_effect = [io.BytesIO(raw)]
        socket.sendall.side_effect = out.write
        socket.getsockname.return_value = ("127.0.0.1", 8765)
        with patch.multiple(panel, LAN=lan, REMOTE=remote):
            panel.Handler(socket, ("127.0.0.1", 8400), None)
        head, content = out.getvalue().split(b"\r\n\r\n", 1)
        return int(head.split()[1]), json.loads(content) if content.startswith(b"{") else content

    def go_live(self, files=None):
        gid = gates.request("ana", "go-live", files or ["targets.json"], "Test approval")
        gates.sign_with_passphrase("ana", gid, PASSWORD, "panel")
        return gid

    def track_order(self, **changes):
        return self.call("/tracks-order", {"order": ORDER, "passphrase": PASSWORD} | changes)

    def test_status_light_lists_each_decision_and_preserves_working_precedence(self):
        self.assertEqual(panel.panel_status("ana")["label"], "Ready")
        run = self.d / "data" / "2000-01-01"
        run.mkdir(parents=True)
        (run / "apply.json").write_text('{"results":[{"outcome":"needs-login"}]}', encoding="utf-8")
        (self.d / "pending_questions.json").write_text('{"questions":[{"question":"Start date?","status":"to-confirm"}]}', encoding="utf-8")
        gates.request("ana", "targets", ["targets.json"], "Test target approval")
        state.set_mode("ana", "easy")
        blocks.record("test", {}, "Guard refusal")
        got = panel.panel_status("ana")
        self.assertEqual(got["label"], "Needs your decision")
        causes = {c["code"]: c for c in got["causes"]}
        self.assertEqual(set(causes), {"approval", "questions", "seek", "go-live", "blocks"})
        self.assertIn("no signed", causes["go-live"]["detail"])
        self.assertEqual(causes["seek"]["fix"], "login-seek")
        new = self.d / "data" / "2000-01-02"
        new.mkdir()
        (new / "apply.json").write_text('{"results":[]}', encoding="utf-8")
        self.assertFalse(panel.lost_seek_session("ana"))
        lock = run_prepare.lock_path("ana")
        lock.parent.mkdir(exist_ok=True)
        self.assertTrue(run_prepare.acquire(lock))
        self.assertEqual(panel.panel_status("ana")["label"], "Working")
        os.utime(lock, (1, 1))
        self.assertEqual(panel.panel_status("ana")["label"], "Needs your decision")

    def test_checking_for_setup_and_update(self):
        with patch.dict(panel.SETUP_CHECKS, {"ana": 1}):
            self.assertEqual(panel.panel_status("ana")["causes"], [{"code": "setup"}])
            self.assertEqual(panel.panel_status("ana")["label"], "Checking")
        with patch.object(update_check, "status", return_value={"checking": True}):
            self.assertEqual(self.call("/api/status?slug=ana")[1]["causes"], [{"code": "update"}])

    def test_local_guard_and_token_for_each_action(self):
        with patch.object(apply, "login") as login:
            for path in ("/login-seek", "/tracks-order", "/mode", "/tailor"):
                for options in ({"token": False}, {"lan": True}, {"remote": True}, {"headers": {"X-Forwarded-For": "127.0.0.1"}}):
                    with self.subTest(path=path, options=options):
                        self.assertEqual(self.call(path, {}, **options)[0], 403)
            login.assert_not_called()
            self.assertEqual(self.call("/login-seek", {})[0], 200)
            login.assert_called_once_with("ana", "seek")

    def test_track_validation_and_password_failure_leave_targets_and_approvals_untouched(self):
        for invalid in (["bogus", "water"], ["water"], ["water", "water"], [None, "civil"]):
            self.assertEqual(self.track_order(order=invalid)[0], 400)
        self.assertEqual(self.track_order(passphrase="wrong")[0], 403)
        self.assertEqual(self.targets.read_bytes(), RAW)
        self.assertEqual(gates.load_all("ana"), [])

    def test_save_preserves_every_byte_outside_priority_and_signs(self):
        self.assertEqual(self.call("/api/profile?slug=ana")[1]["sending"]["tracks"], ["civil", "water"])
        self.assertEqual(self.track_order()[0], 200)
        self.assertEqual(self.targets.read_bytes(), RAW.replace(b'["civil","water"]', b'[\n    "water",\n    "civil"\n  ]'))
        valid, gid = gates.valid_approval("ana", "targets")
        self.assertTrue(valid)
        signer = gates.find("ana", gid)["signed_by"]
        self.assertEqual((signer["by"], signer["method"], signer["via"]), ("human", "passphrase", "panel"))

    def test_inserting_priority_preserves_file_order_and_other_bytes(self):
        raw = RAW.replace(b' "priority" : ["civil","water"],', b'')
        self.targets.write_bytes(raw)
        self.assertEqual(panel.sending_settings("ana")["tracks"], ORDER)
        self.assertEqual(self.track_order(order=ORDER[::-1])[0], 200)
        self.assertEqual(json.loads(self.targets.read_bytes())["priority"], ORDER[::-1])
        self.assertEqual(self.targets.read_bytes().replace(b',\n  "priority": [\n    "civil",\n    "water"\n  ]', b''), raw)

    def test_go_live_warning_and_opt_in_to_renewal(self):
        gid = self.go_live()
        settings = self.call("/api/profile?slug=ana")[1]["sending"]
        self.assertEqual(settings["track_seal"], gid)
        self.assertEqual(self.track_order()[1]["reason"], "track-seal")
        self.assertEqual(self.targets.read_bytes(), RAW)
        self.assertEqual(self.track_order(track_seal=gid)[0], 200)
        self.assertFalse(gates.valid_approval("ana", "go-live")[0])
        gid = self.go_live(["targets.json", "intake.json"])
        self.assertEqual(self.track_order(order=ORDER[::-1], track_seal=gid, resign_go_live=True)[0], 200)
        valid, renewed = gates.valid_approval("ana", "go-live")
        self.assertTrue(valid)
        self.assertNotEqual(renewed, gid)
        self.assertEqual(set(gates.find("ana", renewed)["files"]), {"targets.json", "intake.json"})

    def test_mode_requires_go_live_and_passphrase_only_for_easy(self):
        self.assertEqual(self.call("/mode", {"mode": "easy", "passphrase": PASSWORD})[1]["reason"], "go-live")
        self.assertEqual(self.call("/mode", {"mode": "live"})[0], 400)
        self.go_live(["intake.json"])
        self.assertEqual(panel.sending_settings("ana")["track_seal"], "")
        self.assertEqual(self.call("/mode", {"mode": "easy", "passphrase": "wrong"})[0], 403)
        self.assertEqual(self.call("/mode", {"mode": "easy", "passphrase": PASSWORD})[0], 200)
        self.assertEqual(state.load_state("ana")["mode"], "easy")
        passphrase.password_file().unlink()
        self.assertEqual(self.call("/mode", {"mode": "dry-run"})[0], 200)
        self.assertEqual(state.load_state("ana")["mode"], "dry-run")


    def test_adapted_documents_switch(self):
        import tailor
        self.assertEqual(self.call("/tailor", {"on": "yes"})[0], 400)
        self.assertEqual(self.call("/tailor", {"on": True})[0], 200)
        self.assertTrue(tailor.required("ana"))
        self.assertEqual(self.call("/tailor", {"on": False})[0], 200)
        self.assertFalse(tailor.required("ana"))

    def test_release_cache_and_opt_out(self):
        with patch.dict(os.environ, {"JOB_UPDATE_CHECK": "1"}), patch.object(update_check, "MEMORY", {}), \
                patch.object(update_check.threading, "Thread") as worker, patch.object(update_check.urllib.request, "urlopen") as http:
            response = http.return_value.__enter__.return_value
            response.read.return_value = b'{"tag_name":"v10.2.3"}'
            self.assertEqual(update_check.status(), {"checking": True})
            self.addCleanup(setattr, update_check, "ACTIVE", False)
            self.assertEqual(update_check.status(), {"checking": True})
            worker.assert_called_once()
            task = worker.call_args.kwargs
            task["target"](*task["args"])
            http.assert_called_once()
            self.assertEqual(http.call_args.args[0].full_url, update_check.URL)
            self.assertEqual(update_check.status(), {"version": "v10.2.3", "command": "git pull"})
            with patch.object(update_check, "plugin_mode", return_value=True):
                self.assertEqual(update_check.status()["command"], "claude plugin update job-harness@100founts")
            update_check.MEMORY.clear()
            with patch.object(update_check.time, "time", return_value=time.time() + 21590):
                self.assertEqual(update_check.status()["version"], "v10.2.3")
            self.assertEqual(worker.call_count, 1)
            with patch.object(update_check.time, "time", return_value=time.time() + 21610):
                with patch.dict(os.environ, {"JOB_UPDATE_CHECK": "0"}):
                    self.assertEqual(update_check.status(), {})
                self.assertEqual(worker.call_count, 1)
                self.assertEqual(update_check.status(), {"checking": True})
            self.assertEqual(worker.call_count, 2)

    def test_failed_release_lookup_is_silent_and_cached(self):
        path = passphrase.private_dir() / "update_check.json"
        with patch.dict(os.environ, {"JOB_UPDATE_CHECK": "1"}), patch.object(update_check, "MEMORY", {}), \
                patch.object(update_check.urllib.request, "urlopen", side_effect=OSError("offline")) as http:
            update_check.refresh(path)
            update_check.refresh(path)
            http.assert_called_once()
            self.assertEqual(update_check.status(), {})
            self.assertEqual(json.loads(path.read_bytes())["tag"], "")

    def test_launcher_refuses_existing_files_and_removes_only_its_own(self):
        home = self.tmp / "home"
        (home / "Desktop").mkdir(parents=True)
        with patch.object(Path, "home", return_value=home):
            # A Windows host cannot check POSIX modes or paths of the other systems
            for system in (("Windows",) if os.name == "nt" else ("Darwin", "Windows", "Linux")):
                with self.subTest(system=system), patch.object(launcher.platform, "system", return_value=system):
                    entries = launcher.shortcuts()
                    first = next(iter(entries))
                    first.parent.mkdir(parents=True, exist_ok=True)
                    first.write_bytes(b"mine")
                    launcher.manage()
                    launcher.manage(remove=True)
                    self.assertEqual(first.read_bytes(), b"mine")
                    first.unlink()
                    launcher.manage()
                    for path in entries:
                        self.assertIn(str(launcher.ROOT / "bin/job").encode(), path.read_bytes())
                        if system != "Windows":
                            self.assertTrue(path.stat().st_mode & 0o100)
                    launcher.manage(remove=True)
                    self.assertTrue(all(not path.exists() for path in entries))
                    launcher.manage()
                    first.write_bytes(b"edited after installation")
                    launcher.manage(remove=True)
                    self.assertEqual(first.read_bytes(), b"edited after installation")

    @unittest.skipUnless(shutil.which("node"), "Node.js is unavailable")
    def test_panel_script_parses(self):
        html = panel.PAGE.read_text(encoding="utf-8")
        js = re.search(r"<script>(.*?)</script>", html, re.S)[1]
        result = subprocess.run(["node", "--check"], input=js, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('data-seal-warning ${track_seal ? "" : "hidden"}', js)
