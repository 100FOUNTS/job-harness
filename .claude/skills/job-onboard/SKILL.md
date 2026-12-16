---
name: job-onboard
description: Onboards a job-search candidate in the job-harness, one stage at a time (intake, profile and gaps, target tracks, master CV/cover letter, SEEK/LinkedIn profiles, alerts). Use when the user says "onboard <name>", "/job-onboard 2 ana", "create the master CV", "fix the LinkedIn/SEEK profile" or "set up alerts".
argument-hint: "<stage 0-5> <slug>"
arguments: [stage, slug]
---

# Onboarding orchestrator

Stage **$stage** · candidate **$slug**. Answer the user in their language; candidate documents in the intake's `docs_language` (en-AU by default). Under the plugin the commands are `/job-harness:<skill>` (for example `/job-harness:job-onboard`); in a clone they are `/job-onboard` and so on.

## Before starting (always)
**Reaching the harness.** If the `job` MCP tools are available (in Claude Code: `mcp__job__*`; the server is `job mcp`), use them first: each step below names the tool, then the shell command for developer mode / Claude Code. A step with no tool says so: run the command only if you have a shell, otherwise tell the person what is needed and carry on with the rest.

1. The `status` tool (developer mode: `job status $slug`) — stage states, pending signatures, broken seals, open questions, next step. If the candidate does not exist: `job new $slug --name "..." --source-dir "..."` (no `job mcp` tool for this yet: with only the tools, ask the person to run it, or to create the candidate in the panel).
2. Read `candidates/$slug/progress.md` and `intake.json` (the `read_file` tool, or open the files) and the harness rules (`CLAUDE.md`, or `AGENTS.md` for other agents, already loaded). Never rely on chat history.
3. `job learn list` (no `job mcp` tool for this yet; skip it with only the tools) — apply the lessons (they exist because something went wrong before).

## Stages
| Stage | Procedure | Output | Gate |
|---|---|---|---|
| 0 Intake | [references/stage-0-intake.md](references/stage-0-intake.md) | source docs read, facts extracted | — |
| 1 Profile and gaps | [references/stage-1-profile.md](references/stage-1-profile.md) | intake.json, answers.json, facts.json, questions | — |
| 2 Target tracks | [references/stage-2-targets.md](references/stage-2-targets.md) | targets.json | targets (you, OK in chat) |
| 3 Master documents | [references/stage-3-docs.md](references/stage-3-docs.md) | docs/*.json → docx/pdf, lint + facts ok | master-docs (you, OK in chat) |
| 4 Platform profiles | [references/stage-4-profiles.md](references/stage-4-profiles.md) | proposal → approved changes applied | profile-changes (you, OK in chat) |
| 5 Alerts | [references/stage-5-alerts.md](references/stage-5-alerts.md) | saved searches = targets.searches | — |

**Stage 2.** Once tracks and locations are known, review `source_suggestions` from `propose_targets` (developer mode: `job sources-suggest $slug` on the saved draft). Explain each match and any flags. Ask “Which sources should we add?” / “¿Qué fuentes añadimos?”. Add only explicitly accepted, non-null searches to the matching tracks in the revised proposal. Keep alerts and agent-run connectors separate.

## When finishing a stage (always)
1. `job state $slug stage $stage --status done --summary "..."` (or `blocked` + `job ask $slug add "..." --blocks $stage`): no `job mcp` tool for this yet, developer mode / Claude Code only. With only the tools, say in your answer that the stage is done, or call `ask_person` for what blocks it.
2. If the stage has a gate: the `request_approval` tool (developer mode: `job gate request $slug --type <type> --files ... --description "..."`), show the user what they are approving in plain words (the `approvals` tool lists the files and the seal state; developer mode: `job review $slug <id>` also runs the automatic checks), and ask for an explicit OK in the chat. With only the `job mcp` tools you stop here: there is no tool that signs, so tell the person to sign in the panel (`job panel`). Claude Code / developer mode, after their OK, sign it yourself: `job sign $slug <id> --by-agent --note "User approved in chat: '<their words>'"`. Do not ask the person to type sign commands for these approvals. Only `go-live` needs the person's own signature (it is never part of onboarding), and only if the owner has not set `JOB_HUMAN_SIGN=""`. If a `--by-agent` signature is refused because the owner made a type human-only, ask the person to sign with their passphrase in the local panel (Profile → Approvals) or run `job sign $slug <id>` in their own terminal. They set the passphrase with `job passphrase set` in their own terminal.
3. Rewrite `candidates/$slug/progress.md` (done / pending / next step): a file edit in Claude Code; with only the tools, put the same text in your answer.
4. Any new lesson → `job learn log --kind ... --area ... --lesson "..."` (no `job mcp` tool for this yet).

## Rules for every stage
- Ask only what is missing; propose defaults the user can override. One short list of questions at a time.
- Never write a user-visible claim you cannot trace to a source document or to the user's words.
- Profile edits and alerts change the person's accounts: only after explicit approval in chat, one tab at a time.
- Never delete anything in the person's accounts; tell the user what to delete.
- Never sign an approval the person has not explicitly OK'd in the chat for that specific approval.
