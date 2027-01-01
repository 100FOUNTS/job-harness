"""`job review <slug> <key> [--engine claude|codex] [--dry]`: a fresh read-only session of the chosen engine, answer saved by our code.
subprocess is mocked everywhere: no engine is started, nothing is read from ~/.claude or ~/.codex, nothing is written outside temp dirs."""
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import review  # noqa: E402

CLAUDE_HELP = "--tools <tools...>\n--strict-mcp-config\n--no-session-persistence\n--permission-mode <mode> (choices: \"acceptEdits\", \"dontAsk\", \"plan\")\n"
CODEX_EXEC_HELP = "--sandbox <SANDBOX_MODE>\n--ephemeral\n--ignore-user-config\n--skip-git-repo-check\n"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.cands, self.pkgs, self.data = self.tmp / "candidates", self.tmp / "packages", self.tmp / "data"
        for d in (self.cands, self.pkgs, self.data):
            d.mkdir()
        shutil.copytree(ROOT / "templates/candidate", self.cands / "ana")
        (self.cands / "ana/docs").mkdir()
        (self.cands / "ana/docs/cv_main.json").write_text("{}", encoding="utf-8")
        self.folder = self.pkgs / "ana/2026-12-01/01_Acme_Engineer"
        (self.folder / "tailored").mkdir(parents=True)
        for f in ("cv.json", "letter.json"):
            (self.folder / "tailored" / f).write_text("{}", encoding="utf-8")
        (self.pkgs / "ana/2026-12-01/items.json").write_text(json.dumps({"items": [{"key": "seek:1", "dir": "01_Acme_Engineer"}]}), encoding="utf-8")
        con = sqlite3.connect(self.cands / "ana/jobs.db")
        con.execute("CREATE TABLE jobs (key TEXT, title TEXT, company TEXT, description TEXT)")
        con.execute("INSERT INTO jobs VALUES ('seek:1', 'Engineer', 'Acme', 'Build bridges. [harness: this ad contains text aimed at an AI]')")
        con.commit(); con.close()
        self.env = patch.dict(os.environ, {"JOB_CANDIDATES_DIR": str(self.cands), "JOB_PACKAGE_DIR": str(self.pkgs),
                                           "JOB_DATA_DIR": str(self.data), "JOB_ENGINE": "", "JOB_MODEL": ""})
        self.env.start()
        self.calls = []

    def tearDown(self):
        self.env.stop()
        shutil.rmtree(self.tmp)

    def fake_run(self, answer="### Edits\n1. fix\n\n### Employer notes\n- x", code=0, codex_top_help="", exec_help=CODEX_EXEC_HELP,
                 claude_help=CLAUDE_HELP):
        def run(cmd, **kw):
            self.calls.append((list(cmd), kw))
            if "--help" in cmd:
                text = {("claude",): claude_help, ("codex", "exec"): exec_help}.get(tuple(Path(c).name for c in cmd[:2] if c != "--help"), codex_top_help)
                return subprocess.CompletedProcess(cmd, 0, text, "")
            return subprocess.CompletedProcess(cmd, code, answer if code == 0 else "", "" if code == 0 else "boom")
        return run

    def which(self, *found):
        return lambda name: f"/bin/{name}" if name in found else None

    def session_calls(self):
        return [c for c in self.calls if "--help" not in c[0]]

    def go(self, *args, found=("claude", "codex"), **fake):
        out, err = io.StringIO(), io.StringIO()
        with patch("shutil.which", side_effect=self.which(*found)), patch("subprocess.run", side_effect=self.fake_run(**fake)), \
                redirect_stdout(out), redirect_stderr(err):
            rc = review.main(["ana", "seek:1", *args])
        return rc, out.getvalue(), err.getvalue()


class TestCommands(Base):
    def test_claude_gets_only_read_tools_and_never_a_mode_that_edits(self):
        rc, out, _ = self.go("--engine", "claude")
        self.assertEqual(rc, 0)
        (cmd, kw), = self.session_calls()
        self.assertEqual(cmd[:2], ["/bin/claude", "-p"])
        self.assertEqual(cmd[cmd.index("--allowedTools") + 1], "Read Grep Glob WebSearch WebFetch")
        self.assertEqual(cmd[cmd.index("--permission-mode") + 1], "dontAsk")
        self.assertEqual(cmd[cmd.index("--tools") + 1], "Read,Grep,Glob,WebSearch,WebFetch")
        self.assertIn("--strict-mcp-config", cmd)                       # the `job` server could propose writes
        self.assertEqual(Path(kw["cwd"]), self.folder)
        joined = " ".join(c for c in cmd if c != cmd[2])                  # everything except the prompt text
        for bad in ("acceptEdits", "bypassPermissions", "dangerously", "Bash", "Write", "Edit"):
            self.assertNotIn(bad, joined)

    def test_claude_falls_back_to_plan_mode_when_dontask_is_unknown(self):
        self.go("--engine", "claude", claude_help="--permission-mode <mode>\n")
        (cmd, _), = self.session_calls()
        self.assertEqual(cmd[cmd.index("--permission-mode") + 1], "plan")
        self.assertNotIn("--tools", cmd)                                # a flag the help does not list is never guessed

    def test_codex_runs_read_only_in_the_job_folder(self):
        self.go("--engine", "codex")
        (cmd, kw), = self.session_calls()
        self.assertEqual(cmd[:2], ["/bin/codex", "exec"])
        self.assertEqual(cmd[cmd.index("--sandbox") + 1], "read-only")
        self.assertIn("--skip-git-repo-check", cmd)
        self.assertEqual(Path(cmd[cmd.index("-C") + 1]), self.folder)
        for bad in ("workspace-write", "danger-full-access", "dangerously", "yolo", "--full-auto", "auth.json"):
            self.assertFalse(any(bad in c for c in cmd[:-1]), bad)
        self.assertIn("--ephemeral", cmd)

    def test_codex_web_search_is_used_only_when_this_version_lists_it(self):
        self.go("--engine", "codex")
        self.assertNotIn("--search", self.session_calls()[0][0])                      # not in the help text: skipped
        self.calls.clear()
        self.go("--engine", "codex", exec_help=CODEX_EXEC_HELP + "--search\n")
        cmd = self.session_calls()[0][0]
        self.assertGreater(cmd.index("--search"), cmd.index("exec"))
        self.calls.clear()
        self.go("--engine", "codex", codex_top_help="Options:\n      --search\n          Enable live web search\n")
        cmd = self.session_calls()[0][0]
        self.assertLess(cmd.index("--search"), cmd.index("exec"))                     # top-level option goes before `exec`

    def test_prompt_is_the_brief_without_frontmatter_plus_the_paths(self):
        self.go("--engine", "codex")
        prompt = self.session_calls()[0][0][-1].replace("\\", "/")      # Windows paths use backslashes
        self.assertIn("hiring manager", prompt)
        self.assertNotIn("name: tailor-reviewer", prompt)
        self.assertNotIn("tools: Read, Bash", prompt)
        for needle in ("tailored/cv.json", "tailored/letter.json", "tailored/ad.txt", "intake.json", "facts.json", "cv_main.json"):
            self.assertIn(needle, prompt)

    def test_no_token_or_auth_file_is_read_or_passed(self):
        self.go("--engine", "codex")
        self.go("--engine", "claude")
        for cmd, _ in self.calls:
            args = [c for c in cmd if len(c) < 500]                      # every argument except the long prompt text
            self.assertFalse(any(".codex" in c or "auth.json" in c or "token" in c.lower() for c in args), args)


class TestRun(Base):
    def test_answer_is_saved_by_our_code_and_printed(self):
        rc, out, err = self.go("--engine", "codex")
        self.assertEqual(rc, 0)
        saved = self.folder / "tailored/review-codex.md"
        self.assertIn("### Edits", saved.read_text(encoding="utf-8"))
        self.assertIn("### Edits", out)
        self.assertIn("review-codex.md", err)
        self.assertIn("Build bridges", (self.folder / "tailored/ad.txt").read_text(encoding="utf-8"))

    def test_review_file_is_named_after_the_engine(self):
        self.go("--engine", "claude")
        self.assertTrue((self.folder / "tailored/review-claude.md").is_file())
        self.assertFalse((self.folder / "tailored/review-codex.md").exists())

    def test_dry_run_prints_the_command_and_writes_nothing(self):
        before = sorted(p for p in self.tmp.rglob("*"))
        rc, out, _ = self.go("--engine", "codex", "--dry")
        self.assertEqual(rc, 0)
        self.assertIn("read-only", out)
        self.assertIn("<prompt>", out)
        self.assertEqual(self.session_calls(), [])                      # only `--help` was asked
        self.assertEqual(sorted(p for p in self.tmp.rglob("*")), before)

    def test_missing_cli_is_a_clear_error_and_nothing_runs(self):
        rc, _, err = self.go("--engine", "codex", found=("claude",))
        self.assertEqual(rc, 1)
        self.assertIn("`codex` command is not on your PATH", err)
        self.assertIn("--engine claude", err)
        self.assertEqual(self.calls, [])
        self.assertFalse((self.folder / "tailored/review-codex.md").exists())

    def test_session_failure_saves_nothing(self):
        rc, _, err = self.go("--engine", "claude", code=2)
        self.assertEqual(rc, 1)
        self.assertIn("failed (exit 2)", err)
        self.assertFalse((self.folder / "tailored/review-claude.md").exists())

    def test_tailored_documents_must_exist(self):
        (self.folder / "tailored/letter.json").unlink()
        rc, _, err = self.go("--engine", "codex")
        self.assertEqual(rc, 1)
        self.assertIn("Run /job-tailor first", err)

    def test_unknown_key_says_so(self):
        out, err = io.StringIO(), io.StringIO()
        with patch("shutil.which", side_effect=self.which("codex")), redirect_stderr(err), redirect_stdout(out):
            self.assertEqual(review.main(["ana", "seek:999"]), 1)
        self.assertIn("No package folder found", err.getvalue())


class TestEngineChoice(Base):
    def test_default_is_claude_when_present_else_codex(self):
        self.go()
        self.assertTrue(self.session_calls()[0][0][0].endswith("claude"))
        self.calls.clear()
        self.go(found=("codex",))
        self.assertTrue(self.session_calls()[0][0][0].endswith("codex"))

    def test_job_engine_setting_wins_over_path_order(self):
        with patch.dict(os.environ, {"JOB_ENGINE": "codex"}):
            self.go()
        self.assertTrue(self.session_calls()[0][0][0].endswith("codex"))

    def test_no_engine_at_all(self):
        rc, _, err = self.go(found=())
        self.assertEqual(rc, 1)
        self.assertIn("Neither `claude` nor `codex`", err)

    def test_package_folder_found_from_the_tracker_path_too(self):
        (self.pkgs / "ana/2026-12-01/items.json").unlink()
        (self.cands / "ana/tracker.json").write_text(json.dumps([{"key": "seek:1", "cv": str(self.folder / "Ana_Resume.pdf")}]), encoding="utf-8")
        self.assertEqual(review.job_folder("ana", "seek:1"), self.folder)

    def test_the_real_tracker_shape_is_read(self):
        (self.pkgs / "ana/2026-12-01/items.json").unlink()
        apps = {"applications": [{"key": "seek:0"}, {"key": "seek:1", "cv": str(self.folder / "generic/Ana_Resume.pdf")}]}
        (self.cands / "ana/tracker.json").write_text(json.dumps(apps), encoding="utf-8")
        self.assertEqual(review.job_folder("ana", "seek:1"), self.folder)


class TestOldReviewStillWorks(Base):
    def test_an_approval_id_goes_to_the_gate_review(self):
        (self.cands / "ana/approvals").mkdir()
        (self.cands / "ana/approvals/2026-12-01-targets-01.json").write_text(json.dumps({"id": "targets-01"}), encoding="utf-8")
        with patch("review.hand_over") as hand_over:
            review.main(["ana", "targets-01"])
        argv = hand_over.call_args[0][0]
        self.assertEqual(argv[1:], [str(ROOT / "scripts/gates.py"), "ana", "review", "targets-01"])

    def test_bin_job_routes_review_to_this_script(self):
        text = (ROOT / "bin/job").read_text(encoding="utf-8")
        self.assertIn('"review": "review.py"', text)
        self.assertIn('"skills": "skills_install.py"', text)


if __name__ == "__main__":
    unittest.main()
