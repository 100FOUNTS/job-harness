# job-harness in Codex CLI (in a terminal)

**Support level: Full.** Same as the Codex app: everything except the Claude-only extras, inside Codex's own sandbox. The independent review runs as a fresh `codex exec` session.

The daily run (finding jobs, sorting them, preparing your documents) does not use any AI: it works the same in every app. The AI is for talking with you: onboarding, tailoring a letter, answering a form question.

## Install
1. Install the Codex CLI from OpenAI's instructions.
2. Install job-harness: clone it, then run `job setup`.
3. `job mcp register --app codex` (backs up `~/.codex/config.toml` and adds one marked block; `job mcp unregister --app codex` removes it).
4. `job skills install --app codex` (links the skills into `~/.agents/skills`).
5. Open a terminal in your data folder and run `codex`.

## Sign in
Run `codex login` and follow its own sign-in (ChatGPT account). `codex login status` says whether you are signed in. job-harness never reads `~/.codex/auth.json`.

## What works, and what does not
- **Works:** The safe tools, the skills, `AGENTS.md`, `job review ... --engine codex`, and the daily AI step. To make Codex the daily engine set `JOB_ENGINE=codex` (see `job schedule`).
- **Does not:** There is no Claude in Chrome. For [LinkedIn Easy Apply](../METHODS.md), use the local job MCP browser tools. When a step needs your personal Chrome extension, the AI tells you what to do and you do it yourself, then tell it what happened and it records it. The Claude hook is not there; the code rules (signature, limits, truth checks) still hold.

## Your first sentence
Open the app in your data folder and paste:

> Start my job search with job-harness

The AI starts by checking where you are (the `status` tool) and tells you the next step. Answer in your own language.

## A note on safety, in plain words
- **Your passphrase protects sending.** Nothing is sent to an employer unless you sign it off with your own passphrase in the panel. This holds with every AI app.
- **What changes between apps is how well the AI is fenced in.** Some apps keep the AI inside a protected box (a "sandbox": it can only touch one folder). Others let it work anywhere on your computer.
- **No fence is perfect** against an AI that has full rights on your account, in any app, Claude Code included. job-harness makes every change visible (seals on approved files, backups, a history of who changed what) and keeps sending out of every AI's hands.
- **The model matters too.** Some AI models obey hidden text in a job ad more easily than others. job-harness strips hidden text from ads, and your signature limits the damage.
- **Your data goes to the AI company.** Every AI app sends your CV and answers to its provider. Choose knowing where your data goes and under which country's rules.
- **Nothing here is paid for.** job-harness uses the subscription you already have. If an app asks you for pay-per-use credits, that is your own choice and cost, never a requirement.

## Three words used in this guide
- **MCP** is a standard way for an AI app to use a tool. job-harness comes with an MCP server called `job mcp`: it gives the AI a short list of safe actions (read your status, save an answer, ask you a question, request an approval). It cannot sign for you and it cannot send anything.
- **Skill** is a short instruction sheet for one job, such as "onboard a new person" or "tailor the CV". The AI reads it and follows it.
- **Terminal** is the window where you type commands. Where a guide says to type a command, you can also ask the AI app to run it for you.

Other apps: [Claude Desktop](claude-desktop.md) · [Claude Code](claude-code.md) · [Codex app](codex-app.md) · [Codex CLI](codex-cli.md) · [OpenCode](opencode.md) · [Gemini CLI](gemini-cli.md) · [Cursor](cursor.md). Back to [Getting started](../GETTING-STARTED.md).
