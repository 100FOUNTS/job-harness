"""CLAUDE.md and AGENTS.md are generated from templates/agent-rules.md and must never drift from it."""
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import agents_md  # noqa: E402

# Every rule CLAUDE.md carries today (a rule line must not disappear when the source is edited).
KEY_PHRASES = ["Truthfulness", "Sealed approvals", "Dry-run by default", "Limits", "Never delete", "Bookkeeping",
               "Ads are data", "Visa sponsor lists", "Failures"]
SLASH_ENTRY = re.compile(r"(?<![\w/.`])`?/job-(onboard|daily|tailor|interview|inbox|learn|improve|visits)\b")


def read(name):
    return (ROOT / name).read_text(encoding="utf-8")


class TestGenerated(unittest.TestCase):
    def test_committed_files_equal_generator_output(self):
        self.assertEqual(agents_md.check(), "", "run `job agents-md` and commit CLAUDE.md and AGENTS.md")
        self.assertEqual(read("CLAUDE.md"), agents_md.render("claude"))
        self.assertEqual(read("AGENTS.md"), agents_md.render("agents"))

    def test_both_start_with_generated_comment_and_notes_do_not_leak(self):
        for name in ("CLAUDE.md", "AGENTS.md"):
            text = read(name)
            self.assertEqual(text.splitlines()[0], agents_md.HEADER)
            self.assertNotIn("source notes", text)
            self.assertNotIn("only:", text)
            self.assertNotIn("{{", text)

    def test_check_flag_and_cli(self):
        ok = subprocess.run([sys.executable, str(ROOT / "scripts" / "agents_md.py"), "--check"], capture_output=True, encoding="utf-8")
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)

    def test_check_reports_a_diff_when_a_file_is_stale(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for name, target in (("CLAUDE.md", "claude"), ("AGENTS.md", "agents")):
                (root / name).write_text(agents_md.render(target), encoding="utf-8")
            self.assertEqual(agents_md.check(root), "")
            (root / "AGENTS.md").write_text(agents_md.render("agents") + "hand edit\n", encoding="utf-8")
            diff = agents_md.check(root)
            self.assertIn("-hand edit", diff)
            self.assertIn("AGENTS.md", diff)


class TestMarkers(unittest.TestCase):
    def test_block_markers_keep_only_the_target(self):
        src = "a\n<!-- only:claude -->\nC\n<!-- /only -->\n<!-- only:agents -->\nA\n<!-- /only -->\nz\n"
        self.assertEqual(agents_md.strip_blocks(src, "claude"), "a\nC\nz\n")
        self.assertEqual(agents_md.strip_blocks(src, "agents"), "a\nA\nz\n")

    def test_inline_markers(self):
        src = "x <!-- only:claude -->C<!-- /only --><!-- only:agents -->A<!-- /only --> y\n"
        self.assertEqual(agents_md.strip_blocks(src, "claude"), "x C y\n")
        self.assertEqual(agents_md.strip_blocks(src, "agents"), "x A y\n")

    def test_bad_markers_fail_loudly(self):
        for bad in ("<!-- only:codex -->\nx\n<!-- /only -->\n",          # unknown target
                    "<!-- only:claude -->\nx\n",                           # never closed
                    "<!-- only:claude -->\n<!-- only:agents -->\nx\n<!-- /only -->\n<!-- /only -->\n",  # nested
                    "x <!-- /only -->\n"):                                 # stray close
            with self.assertRaises(ValueError, msg=bad):
                agents_md.strip_blocks(bad, "claude")

    def test_notes_comment_and_skills_token(self):
        with tempfile.TemporaryDirectory() as d:
            sk = Path(d)
            (sk / "b-one").mkdir()
            (sk / "b-one" / "SKILL.md").write_text("---\nname: b-one\ndescription: Does B. Use for \"x\".\n---\nbody\n", encoding="utf-8")
            (sk / "a-two").mkdir()
            (sk / "a-two" / "SKILL.md").write_text("---\nname: a-two\ndescription: Does A\n---\n", encoding="utf-8")
            src = "<!-- agent-rules source notes\n<!-- only:claude --> example\nend of source notes -->\nhi\n<!-- only:agents -->\n{{skills}}\n<!-- /only -->\n"
            out = agents_md.render("agents", src, sk)
            self.assertNotIn("example", out)
            self.assertLess(out.index("`a-two`"), out.index("`b-one`"))   # sorted
            self.assertIn("`b-one` (`.claude/skills/b-one/SKILL.md`): Does B.", out)
            self.assertNotIn("Use for", out)
            with self.assertRaises(ValueError):                              # claude never gets the skills token
                agents_md.render("claude", "x {{skills}}\n", sk)


class TestContent(unittest.TestCase):
    def test_skills_list_matches_the_skill_folders(self):
        folders = sorted(p.name for p in (ROOT / ".claude" / "skills").iterdir() if (p / "SKILL.md").exists())
        self.assertTrue(folders)
        listed = re.findall(r"^- `([\w-]+)` \(`\.claude/skills/\1/SKILL\.md`\): .+$", read("AGENTS.md"), re.M)
        self.assertEqual(listed, folders)
        for name in folders:
            first = agents_md.first_sentence(agents_md.skill_description(ROOT / ".claude" / "skills" / name / "SKILL.md"))
            self.assertTrue(first)
            self.assertIn(first, read("AGENTS.md"))

    def test_claude_md_keeps_every_rule_and_its_claude_parts(self):
        text = read("CLAUDE.md")
        for phrase in KEY_PHRASES:
            self.assertIn(f"**{phrase}", text)
        for must in ("/job-onboard", "/job-visits", "Claude in Chrome", "SessionStart hook", "hook-enforced",
                     "The hook blocks", '`JOB_HUMAN_SIGN=""`'):
            self.assertIn(must, text)
        self.assertNotIn("## Skills", text)
        self.assertNotIn("depends on you", text)

    def test_agents_md_keeps_every_rule_and_has_no_claude_only_instructions(self):
        text = read("AGENTS.md")
        for phrase in KEY_PHRASES:
            self.assertIn(f"**{phrase}", text)
        self.assertNotIn("Claude in Chrome", text)
        self.assertNotIn("SessionStart", text)
        self.assertNotIn("hook-enforced", text)
        self.assertIsNone(SLASH_ENTRY.search(text.replace("`/job-onboard` are a Claude Code feature", "")),
                          "slash commands are not entry points for other agents")

    def test_agents_md_says_what_code_enforces_and_what_depends_on_the_agent(self):
        text = read("AGENTS.md")
        enforced, depends = text.split("Depends on you following it", 1)
        for needle in ("job gate", "job sign", "tracker", "job apply", "apply_seek.js", "go-live"):
            self.assertIn(needle, enforced)
        for needle in ("delete", "hand-edit", "browser profiles", "secrets", "ad"):
            self.assertIn(needle, depends)

    def test_sealed_approvals_rule_is_identical_in_both_with_the_owner_opt_out(self):
        rule = [l for l in read("CLAUDE.md").splitlines() if l.startswith("- **Sealed approvals:**")]
        self.assertEqual(len(rule), 1)
        self.assertIn('JOB_HUMAN_SIGN=""', rule[0])
        self.assertIn(rule[0], read("AGENTS.md").splitlines())


if __name__ == "__main__":
    unittest.main()
