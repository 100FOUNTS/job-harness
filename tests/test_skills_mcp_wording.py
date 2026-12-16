"""The skills name `job mcp` tools first and the shell command second (roadmap #6). A typo in a tool name would send an agent
to a tool that does not exist, so every tool a skill names must be one of the planned tools of the MCP server."""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import agents_md  # noqa: E402

TOOLS = {"status", "list_jobs", "import_jobs", "import_alert_email", "get_job", "read_file", "db_query", "gaps", "coverage", "pending_questions", "approvals", "read_comments",
         "save_answer", "ask_person", "add_document", "propose_intake", "propose_targets", "propose_cv", "request_approval", "track_set",
         "workable_profile_review", "workable_applications_review"}
SKILLS = ROOT / ".claude" / "skills"
FILES = sorted(SKILLS.glob("*/SKILL.md")) + sorted(SKILLS.glob("*/references/*.md"))
NAMED = re.compile(r"`([a-z][a-z_]*)` tool")


def text(p):
    return p.read_text(encoding="utf-8")


class TestSkillWording(unittest.TestCase):
    def test_every_tool_a_skill_names_exists(self):
        used = {}
        for f in FILES:
            for name in NAMED.findall(text(f)):
                used.setdefault(name, []).append(f.parent.name)
        self.assertTrue(used)
        self.assertEqual(set(used) - TOOLS, set(), used)

    def test_skills_that_use_the_harness_say_how_to_reach_it(self):
        for name in ("job-daily", "job-improve", "job-inbox", "job-interview", "job-onboard", "job-start", "job-tailor", "job-visits"):
            t = text(SKILLS / name / "SKILL.md")
            self.assertIn("Reaching the harness", t, name)
            self.assertIn("mcp__job__*", t, name)

    def test_no_skill_gives_an_agent_a_signing_tool(self):
        for f in FILES:
            t = text(f)
            self.assertNotRegex(t, r"`sign[a-z_]*` tool", f.name)
            self.assertNotIn("mcp__job__sign", t)

    def test_claude_only_steps_say_what_another_agent_does(self):
        for name in ("job-daily", "job-tailor"):
            t = text(SKILLS / name / "SKILL.md")
            self.assertIn("any other", t.lower(), name)
        self.assertIn("Any other agent", text(SKILLS / "job-onboard/references/stage-4-profiles.md"))
        self.assertIn("Any other agent", text(SKILLS / "job-onboard/references/stage-0-intake.md"))
        self.assertIn("any other agent", text(SKILLS / "job-onboard/references/stage-5-alerts.md"))

    def test_shell_commands_were_kept(self):
        """No step was removed: the developer-mode command stays next to every tool."""
        t = text(SKILLS / "job-tailor/SKILL.md")
        for cmd in ("job docs $slug build", "job coverage $slug", "job track $slug set <key> prepared"):
            self.assertIn(cmd, t)
        self.assertIn("job sign $slug <id> --by-agent", text(SKILLS / "job-onboard/SKILL.md"))
        self.assertIn("job inbox $slug apply", text(SKILLS / "job-inbox/SKILL.md"))

    def test_descriptions_are_kept_for_agents_md(self):
        for f in SKILLS.glob("*/SKILL.md"):
            self.assertTrue(agents_md.skill_description(f), f.parent.name)

    def test_agents_md_mentions_job_mcp(self):
        agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("If the `job` MCP tools are available", agents)
        self.assertIn("use them first", agents)
        self.assertNotIn("`job` MCP tools are available", (ROOT / "CLAUDE.md").read_text(encoding="utf-8"))


APPS = ["claude-desktop", "claude-code", "codex-app", "codex-cli", "opencode", "gemini-cli", "cursor"]


class TestAppGuides(unittest.TestCase):
    def test_one_guide_per_app_with_level_signin_and_first_sentence(self):
        for app in APPS:
            t = (ROOT / "docs" / "apps" / f"{app}.md").read_text(encoding="utf-8")
            self.assertRegex(t, r"\*\*Support level: (Full|Compatible|Unguarded)\.\*\*", app)
            self.assertIn("## Sign in", t)
            self.assertIn("Start my job search with job-harness", t)
            self.assertIn("A note on safety", t)
            self.assertIn("never", t.split("## Sign in")[1].split("##")[0].lower(), app)     # the harness never handles the login

    def test_guides_are_linked_from_getting_started_readme_and_spanish_readme(self):
        for rel, prefix in (("docs/GETTING-STARTED.md", "apps/"), ("README.md", "docs/apps/"), ("docs/es/README.md", "../apps/")):
            t = (ROOT / rel).read_text(encoding="utf-8")
            for app in APPS:
                self.assertIn(f"{prefix}{app}.md", t, (rel, app))

    def test_install_steps_use_the_real_commands(self):
        for app in ("codex-app", "codex-cli", "opencode", "gemini-cli", "cursor"):
            t = (ROOT / "docs" / "apps" / f"{app}.md").read_text(encoding="utf-8")
            self.assertIn("job setup", t)
            self.assertIn(f"job mcp register --app {'codex' if app.startswith('codex') else app.replace('-cli', '')}", t)


if __name__ == "__main__":
    unittest.main()
