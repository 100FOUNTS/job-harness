"""Windows regressions. Never install tools, launch browsers or register scheduled tasks."""
import io
import os
from pathlib import Path, PureWindowsPath
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import candidate_profile
import common
import docs
import doctor
import jobdb
import launcher
import mcp_register
import new_candidate
import panel
import prepare
import schedule
import setup
import tracker


class WindowsTests(unittest.TestCase):
    def test_profile_lock_is_text_append(self):
        import browser
        with tempfile.TemporaryDirectory() as tmp, patch("browser.browser_dir", return_value=Path(tmp) / "profile"), \
                patch("browser.subprocess.Popen"):
            session = browser.Session("ana")
            try:
                self.assertEqual(session.lock.mode, "a")
            finally:
                session.stop(graceful=False)

    def test_cmd_forwards_every_argument_to_the_single_dispatcher(self):
        lines = (ROOT / "bin/job.cmd").read_text(encoding="utf-8").splitlines()
        calls = [i for i, line in enumerate(lines) if "%*" in line]
        self.assertTrue(calls)
        for i in calls:
            self.assertTrue(lines[i].endswith('"%~dp0job" %*'))
            self.assertEqual(lines[i + 1], "exit /b %errorlevel%")

    def test_task_preview_with_spaces_and_unicode(self):
        python = r"C:\Program Files\Python\python.exe"
        pkg = r"C:\Users\José Cruz\Jobs"
        out = io.StringIO()
        with patch.object(sys, "argv", ["schedule", "install", "ana", "--dry-run"]), \
                patch("schedule.job_env", return_value={"JOB_PACKAGE_DIR": pkg}), \
                patch("schedule.plugin_mode", return_value=False), patch("osutil.os_name", return_value="win"), \
                patch("osutil.python", return_value=[python]), patch("schedule.cand_dir") as candidate, \
                patch("subprocess.run") as run, patch("subprocess.Popen") as popen, redirect_stdout(out):
            schedule.main()
            args = schedule.plan_install("ana", 9, 0, "prepare", "win")["cmds"][0][0]
        candidate.assert_not_called()
        run.assert_not_called()
        popen.assert_not_called()
        self.assertEqual(out.getvalue().strip(), "$ " + subprocess.list2cmdline(args))
        self.assertEqual(args[args.index("/TR") + 1], subprocess.list2cmdline(
            [python, str(schedule.runner_py("prepare")), "ana", "--env", "JOB_PACKAGE_DIR=" + pkg]))

    def test_bad_task_time_is_rejected_before_installation(self):
        with patch.object(sys, "argv", ["schedule", "install", "ana", "--hour", "24", "--dry-run"]), \
                patch("osutil.os_name", return_value="win"), patch("schedule.install") as install, \
                redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            schedule.main()
        install.assert_not_called()

    def test_batch_launchers_decode_utf8_paths(self):
        root = Path("José 10%!")
        with patch("launcher.platform.system", return_value="Windows"), patch.object(launcher, "ROOT", root):
            batch = next(iter(launcher.shortcuts().values())).decode("utf-8")
        self.assertIn("José 10%%!", batch)
        for text in (batch, schedule.launcher_text("win")):
            self.assertIn("chcp 65001", text)
            self.assertIn("DisableDelayedExpansion", text)

    def test_home_and_read_only_database_with_uri_characters(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder).resolve()
            env = {"HOME": str(home), "USERPROFILE": str(home), "JOB_CANDIDATES_DIR": "~/José #1 %20",
                   "JOB_PACKAGE_DIR": "~/My jobs"}
            with patch.dict(os.environ, env):
                base = home / "José #1 %20" / "ana"
                base.mkdir(parents=True)
                self.assertEqual(common.candidates_dir(), base.parent)
                self.assertEqual(docs._in_candidate("ana", Path("~/Résumé.json")), home / "Résumé.json")
                pkg = home / "My jobs" / "ana"
                self.assertEqual(prepare.package_dir("ana").parent, pkg)
                self.assertEqual(panel.pkg_root("ana"), pkg)
                self.assertEqual(candidate_profile.package_dir("ana"), pkg)
                with jobdb.connect("ana") as db:
                    db.execute("CREATE TABLE demo(x)")
                with jobdb.connect("ana", readonly=True) as db:
                    self.assertEqual(db.execute("SELECT count(*) FROM demo").fetchone()[0], 0)
                    with self.assertRaises(sqlite3.OperationalError):
                        db.execute("INSERT INTO demo VALUES (1)")

    def test_csv_has_one_crlf_per_record(self):
        with tempfile.TemporaryDirectory() as folder, patch("tracker.cand_dir", return_value=Path(folder)), \
                patch("tracker.load", return_value=[{"title": "Diseño, 東京"}]), \
                patch.object(sys, "argv", ["tracker", "ana", "csv"]), redirect_stdout(io.StringIO()):
            tracker.main()
            data = (Path(folder) / "tracker.csv").read_bytes()
            self.assertIn('"Diseño, 東京"'.encode(), data)
            self.assertEqual(len(data.splitlines()), 2)
            self.assertEqual(data.count(b"\r\n"), 2)

    def test_json_utf8_lf_and_crlf_input(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test.json"
            for save in (common.save_json, panel.review.write_json):
                save(path, {"key": "東京"})
                data = path.read_bytes()
                self.assertIn("東京".encode(), data)
                self.assertNotIn(b"\r", data)
                path.write_bytes(data.replace(b"\n", b"\r\n"))
                self.assertEqual(common.read_json(path)["key"], "東京")

    def test_windows_names_and_path_budget(self):
        with patch.object(sys, "platform", "win32"), patch.object(common, "ROOT", Path("Plugins/CACHE/example")):
            self.assertTrue(common.plugin_mode())
            base = Path.cwd().anchor
            pkg = Path(base) / ("x" * (178 - len(base)))
            name = prepare.job_folder_name(pkg, 3, "A" * 40, "B" * 40, "Ana")
            self.assertTrue(name.startswith("03_"))
            self.assertLess(len(str(pkg / name / "Ana_Cover_Letter.docx")), 260)
            for slug in ("NUL", "CoM1.txt", "bad.", "a:b", "bad "):
                with patch.object(sys, "argv", ["new", slug, "--name", "Test"]), redirect_stderr(io.StringIO()), \
                        patch("new_candidate.candidates_dir") as candidates, self.assertRaises(SystemExit):
                    new_candidate.main()
                candidates.assert_not_called()

    def test_local_panel_uses_bound_port_and_posix_urls(self):
        self.assertEqual(panel.package_url("ana", PureWindowsPath(r"day\A #1\résumé.pdf")),
                         "/files/ana/day/A%20%231/r%C3%A9sum%C3%A9.pdf")
        with patch.object(sys, "argv", ["panel", "--port", "0"]), patch("panel.ThreadingHTTPServer") as server, \
                patch("osutil.open_path") as launch, redirect_stdout(io.StringIO()), patch.object(panel, "LAN", False):
            server.return_value.server_port = 8899
            panel.main()
            server.assert_called_once_with(("127.0.0.1", 0), panel.Handler)
            launch.assert_called_once_with("http://127.0.0.1:8899/")

    def test_windows_doctor_checks_are_optional(self):
        with patch("doctor.os_name", return_value="windows"), patch("doctor.seek_search_status", return_value="unreachable"), \
                patch("doctor.long_paths_enabled", return_value=None), patch("osutil.chrome_path", return_value=None), \
                patch("doctor.node_version", return_value=22), patch("doctor.chrome_flag", return_value=False), \
                patch("shutil.which", return_value=None):
            info = doctor.gather()
            required, optional = doctor.report(info)
        self.assertTrue(info["node_ok"])
        self.assertFalse(info["chrome"])
        self.assertFalse(info["npm"])
        self.assertTrue(any("long paths" in name and not ok and "short" in fix for ok, name, fix in optional))
        self.assertFalse(any("long paths" in name for _, name, _ in required))

    def test_registry_switch_and_access_denied(self):
        reg = MagicMock()
        with patch.dict(sys.modules, {"winreg": reg}):
            for value in (1, 0):
                reg.QueryValueEx.return_value = (value, 4)
                self.assertEqual(doctor.long_paths_enabled(), bool(value))
            reg.OpenKey.side_effect = PermissionError
            self.assertIsNone(doctor.long_paths_enabled())

    def test_windows_setup_uses_local_playwright_and_cmd_shims(self):
        dest = ROOT / "Applying Tools"
        paths = {"node": r"C:\Program Files\node.exe", "npm.cmd": r"C:\Program Files\npm.cmd",
                 "claude": r"C:\My Tools\claude.cmd"}
        with patch("osutil.os_name", return_value="win"), patch("setup.apply_tools_dir", return_value=dest), \
                patch("setup.step_tools", return_value=True), patch("shutil.which", side_effect=paths.get), \
                patch("subprocess.run") as run, redirect_stdout(io.StringIO()):
            run.return_value.returncode = 0
            self.assertTrue(setup.npm(["install"], dest))
            run.assert_called_once_with([paths["npm.cmd"], "install"], cwd=dest)
            self.assertTrue(setup.step_playwright(False))
            run.assert_called_with([paths["node"], str(dest / "node_modules/playwright/cli.js"), "install", "chromium"], cwd=dest)
            docs.export_pdf(dest / "résumé.json", "cv", dest / "résumé.pdf")
            self.assertEqual(run.call_args.args[0][:2], [paths["node"], str(ROOT / "templates/docs/generar_pdf.js")])
            mcp_register.cli(["claude", "--help"])
            self.assertEqual(run.call_args.args[0][0], paths["claude"])
            self.assertEqual(run.call_args.kwargs["encoding"], "utf-8")
