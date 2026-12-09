# job-harness in Claude Desktop (Claude app, Code tab)

**Support level: Full.** Everything works: the plugin, the safe tools (`job mcp`), the safety hook as an extra layer, the helper agents (writer and reviewer), the starting summary, and Claude in Chrome if you want it.

The daily run (finding jobs, sorting them, preparing your documents) does not use any AI: it works the same in every app. The AI is for talking with you: onboarding, tailoring a letter, answering a form question.

## Install
1. Install the Claude desktop app from the [official quickstart](https://code.claude.com/docs/en/desktop-quickstart) and open it.
2. Click **Code** at the top of the sidebar.
3. Make a folder called `job-harness-data` in your home folder and choose it in the Code tab.
4. Install the plugin: type `/plugin marketplace add 100FOUNTS/job-harness`, then `/plugin install job-harness@100founts`. The plugin already carries `job mcp` and the skills, so there is nothing else to register.

The full click-by-click version, with what to do if a step does not work, is in [GETTING-STARTED](../GETTING-STARTED.md).

## Sign in
Open the app and sign in with your Anthropic account, in the app's own window. job-harness never sees your password or your sign-in. To check, a terminal command `claude auth status` says whether you are signed in.

## What works, and what does not
- **Works:** Everything in the list above. The independent review of a tailored CV runs as a helper agent with a clean start. You can also run it as a fresh session with `job review <name> <job> --engine claude`.
- **Does not:** Windows and Linux are newer and have had less real-world use. Whether the ordinary chat tab (not the Code tab) uses `job mcp` smoothly is still being tested: use the Code tab.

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
