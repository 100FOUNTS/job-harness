# job-harness in OpenCode

**Support level: Compatible.** The safe tools (`job mcp`), the skills and `AGENTS.md` work. The protection is medium: it comes from OpenCode's permission settings, and most setups have no sandbox around the AI.

The daily run (finding jobs, sorting them, preparing your documents) does not use any AI: it works the same in every app. The AI is for talking with you: onboarding, tailoring a letter, answering a form question.

## Install
1. Install OpenCode from [opencode.ai](https://opencode.ai).
2. Install job-harness: clone it, then run `job setup`.
3. `job mcp register --app opencode`. It backs up `~/.config/opencode/opencode.json`, adds the `job` tool server, and records exactly what it added so `job mcp unregister --app opencode` removes only that. In guided mode it also turns off the AI's shell and file editing, but only if you have not set your own permissions: it never overwrites your choices.
4. `job skills install --app opencode` (links the skills into `~/.config/opencode/skills`; `job skills remove --app opencode` removes only those).
5. Open a terminal in your data folder and run `opencode`.

## Sign in
Run `opencode auth login` and choose your provider, using OpenCode's own sign-in. job-harness never handles it.

## What works, and what does not
- **Works:** The safe tools, the skills, `AGENTS.md`, and the independent review through `job review` (it launches Claude or Codex, so you need one of them installed and signed in).
- **Does not:** There is no Claude in Chrome. For [LinkedIn Easy Apply](../METHODS.md), use the local job MCP browser tools. When a step needs your personal Chrome extension, the AI tells you what to do and you do it yourself, then tell it what happened and it records it. The daily AI step (`JOB_ENGINE`) supports only Claude and Codex; the scripts-only daily run works with any setup. Protection depends on your permission settings.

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
