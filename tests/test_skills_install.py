"""`job skills install|status|remove`: links the skills where each agent looks, never touches what it did not create.
Every test points HOME at a temp folder (JOB_APPS_HOME) and the private folder at another: the real ones are never read."""
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import skills_install as si  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.home, self.private = self.tmp / "home", self.tmp / "private"
        self.home.mkdir()
        env = {"JOB_APPS_HOME": str(self.home), "JOB_PRIVATE_DIR": str(self.private),
               "XDG_CONFIG_HOME": str(self.home / ".config"), "CODEX_HOME": str(self.home / ".codex")}
        self.patches = [patch.dict(os.environ, env), patch("shutil.which", return_value=None)]
        for p in self.patches:
            p.start()
        for d in (".codex", ".config/opencode", ".gemini"):        # every agent "installed" by its config folder
            (self.home / d).mkdir(parents=True)
        self.src = self.tmp / "skills"
        for name in ("job-a", "job-b"):
            (self.src / name).mkdir(parents=True)
            (self.src / name / "SKILL.md").write_text(f"---\nname: {name}\ndescription: x\n---\nbody\n", encoding="utf-8")
        (self.src / "job-b" / "references").mkdir()
        (self.src / "job-b" / "references" / "r.md").write_text("ref\n", encoding="utf-8")

    def tearDown(self):
        for p in self.patches:
            p.stop()
        shutil.rmtree(self.tmp)

    def record(self):
        return json.loads((self.private / "skills_installed.json").read_text(encoding="utf-8"))

    def cli(self, *args):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = si.main(list(args))
        return rc, buf.getvalue()


class TestInstall(Base):
    @unittest.skipIf(os.name == "nt", "Windows copies the skills (tested with os_name patched); these check POSIX links")
    def test_codex_is_namespaced_and_linked(self):
        si.install_agent("codex", False, self.src)
        link = self.home / ".agents/skills/job-harness-job-a"
        self.assertTrue(link.is_symlink())
        self.assertEqual(Path(os.readlink(link)), self.src / "job-a")
        self.assertTrue((self.home / ".agents/skills/job-harness-job-b/references/r.md").is_file())     # the whole folder is linked
        self.assertEqual(set(self.record()["codex"]["items"]), {"job-harness-job-a", "job-harness-job-b"})

    @unittest.skipIf(os.name == "nt", "Windows copies the skills (tested with os_name patched); these check POSIX links")
    def test_opencode_and_gemini_keep_plain_folder_names(self):
        si.install_agent("opencode", False, self.src)
        si.install_agent("gemini", False, self.src)
        self.assertTrue((self.home / ".config/opencode/skills/job-a").is_symlink())
        self.assertTrue((self.home / ".gemini/skills/job-b").is_symlink())

    def test_never_overwrites_a_folder_it_did_not_create_and_remove_leaves_it(self):
        mine = self.home / ".gemini/skills/job-a"
        mine.mkdir(parents=True)
        (mine / "SKILL.md").write_text("the person's own skill\n", encoding="utf-8")
        lines = si.install_agent("gemini", False, self.src)
        self.assertTrue(any("skipped job-a" in line for line in lines))
        self.assertFalse(mine.is_symlink())
        self.assertEqual((mine / "SKILL.md").read_text(encoding="utf-8"), "the person's own skill\n")
        self.assertNotIn("job-a", self.record()["gemini"]["items"])
        si.remove_agent("gemini", False)
        self.assertTrue((mine / "SKILL.md").is_file())                     # not ours: still there
        self.assertFalse((self.home / ".gemini/skills/job-b").exists())    # ours: gone

    def test_remove_deletes_only_what_install_created_and_the_record(self):
        other = self.home / ".agents/skills/someone-elses"
        other.mkdir(parents=True)
        si.install_agent("codex", False, self.src)
        si.remove_agent("codex", False)
        self.assertEqual([p.name for p in (self.home / ".agents/skills").iterdir()], ["someone-elses"])
        self.assertFalse((self.private / "skills_installed.json").exists())
        self.assertTrue((self.src / "job-a" / "SKILL.md").is_file())       # the source is never touched through the link

    @unittest.skipIf(os.name == "nt", "Windows copies the skills (tested with os_name patched); these check POSIX links")
    def test_remove_keeps_a_link_that_the_person_replaced_with_a_folder(self):
        si.install_agent("gemini", False, self.src)
        link = self.home / ".gemini/skills/job-a"
        link.unlink()
        link.mkdir()
        (link / "mine.txt").write_text("x", encoding="utf-8")
        lines = si.remove_agent("gemini", False)
        self.assertTrue((link / "mine.txt").is_file())
        self.assertTrue(any("kept    job-a" in line for line in lines))

    @unittest.skipIf(os.name == "nt", "Windows copies the skills (tested with os_name patched); these check POSIX links")
    def test_dry_run_writes_nothing(self):
        lines = si.install_agent("codex", True, self.src)
        self.assertTrue(all(line.startswith("  would install") for line in lines))
        self.assertFalse((self.home / ".agents").exists())
        self.assertFalse(self.private.exists())
        si.install_agent("codex", False, self.src)
        before = self.record()
        si.remove_agent("codex", True)
        self.assertEqual(self.record(), before)
        self.assertTrue((self.home / ".agents/skills/job-harness-job-a").is_symlink())

    def test_install_twice_is_idempotent(self):
        si.install_agent("codex", False, self.src)
        again = si.install_agent("codex", False, self.src)
        self.assertTrue(all("already installed" in line for line in again))

    def test_windows_copies_instead_of_linking_and_detects_a_stale_copy(self):
        with patch("osutil.os_name", return_value="win"):
            si.install_agent("codex", False, self.src)
            copy = self.home / ".agents/skills/job-harness-job-a"
            self.assertTrue(copy.is_dir() and not copy.is_symlink())
            self.assertEqual(self.record()["codex"]["items"]["job-harness-job-a"]["method"], "copy")
            self.assertTrue(si.agent_status("codex", self.src)["up_to_date"])
            (self.src / "job-a" / "SKILL.md").write_text("changed\n", encoding="utf-8")
            self.assertFalse(si.agent_status("codex", self.src)["up_to_date"])
            lines = si.install_agent("codex", False, self.src)             # refreshed, because the copy is ours
            self.assertTrue(any("updated job-harness-job-a" in line for line in lines))
            self.assertEqual((copy / "SKILL.md").read_text(encoding="utf-8"), "changed\n")
            si.remove_agent("codex", False)
            self.assertFalse(copy.exists())

    def test_agent_not_installed_is_skipped(self):
        shutil.rmtree(self.home / ".gemini")
        rc, out = self.cli("install", "--app", "gemini")
        self.assertEqual(rc, 0)
        self.assertIn("not found on this computer, skipped", out)
        self.assertFalse((self.home / ".gemini").exists())


class TestStatus(Base):
    def test_status_reports_per_agent_and_says_what_is_not_confirmed(self):
        rc, out = self.cli("status")
        self.assertEqual(rc, 0)
        for label in ("Codex (app and CLI): supported, not installed", "OpenCode: supported", "Gemini CLI: supported"):
            self.assertIn(label, out)
        self.assertIn("Cursor", out)
        self.assertIn("could not be confirmed", out)
        self.assertIn("AGENTS.md", out)

    @unittest.skipIf(os.name == "nt", "Windows copies the skills (tested with os_name patched); these check POSIX links")
    def test_status_json_and_stale_link(self):
        with patch.object(si, "SKILLS", self.src):
            si.install_agent("codex", False, self.src)
            rows = {r["agent"]: r for r in json.loads(self.cli("status", "--app", "codex", "--json")[1])["agents"]}
            self.assertEqual((rows["codex"]["installed"], rows["codex"]["up_to_date"]), (2, True))
        link = self.home / ".agents/skills/job-harness-job-a"
        link.unlink()
        os.symlink(self.tmp, link, target_is_directory=True)               # points somewhere else now
        self.assertEqual(si.agent_status("codex", self.src)["stale"], ["job-harness-job-a"])

    def test_agent_not_found_is_said_in_status(self):
        shutil.rmtree(self.home / ".codex")
        self.assertIn("agent not found on this computer", self.cli("status", "--app", "codex")[1])


class TestRealSkills(Base):
    def test_every_real_skill_is_listed_and_the_onboard_references_travel_with_it(self):
        names = si.skill_names()
        for n in ("job-daily", "job-onboard", "job-tailor", "job-start"):
            self.assertIn(n, names)
        si.install_agent("codex", False)
        self.assertTrue((self.home / ".agents/skills/job-harness-job-onboard/references/stage-1-profile.md").is_file())


if __name__ == "__main__":
    unittest.main()
