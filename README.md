<div align="center">

# job-harness

**An honest, daily job-search assistant for Australia, built for Claude Code.**

It finds new jobs on SEEK, LinkedIn, WA Government Jobs and ACT Government Jobs, ranks them against your real profile, and prepares a checked CV and cover letter for the best ones. You click Apply.
It finds new jobs on SEEK, LinkedIn, WA Government Jobs, Careers Vic and Queensland SmartJobs, ranks them against your real profile, and prepares a checked CV and cover letter for the best ones. You click Apply.
It finds new jobs on SEEK, LinkedIn, WA Government Jobs and I WORK FOR SA, ranks them against your real profile, and prepares a checked CV and cover letter for the best ones. You click Apply.
It finds new jobs on SEEK, LinkedIn, WA Government Jobs and NT Government Jobs, ranks them against your real profile, and prepares a checked CV and cover letter for the best ones. You click Apply.
It finds new jobs on SEEK, LinkedIn, WA Government Jobs and APSJobs, ranks them against your real profile, and prepares a checked CV and cover letter for the best ones. You click Apply.
It finds new jobs on SEEK, LinkedIn, WA Government Jobs and EthicalJobs, ranks them against your real profile, and prepares a checked CV and cover letter for the best ones. You click Apply.
It finds new jobs on SEEK, LinkedIn and WA Government Jobs, Gumtree Jobs (optional, written permission required), ranks them against your real profile, and prepares a checked CV and cover letter for the best ones. You click Apply.

[![CI: macOS · Windows · Linux](https://github.com/100FOUNTS/job-harness/actions/workflows/ci.yml/badge.svg)](https://github.com/100FOUNTS/job-harness/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-22c55e.svg)](LICENSE)
![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-3776ab.svg)
![Built for Claude Code](https://img.shields.io/badge/built%20for-Claude%20Code-d97757.svg)
[![Buy me a coffee](https://img.shields.io/badge/%E2%98%95%20Buy%20me%20a%20coffee-f06f3a.svg)](https://donate.stripe.com/4gM28t7b1g0kgHd5YE4wM00)

[Getting started](docs/GETTING-STARTED.md) · [Features](docs/FEATURES.md) · [Troubleshooting](docs/TROUBLESHOOTING.md) · [Español](docs/es/README.md) · [Overview page](https://100founts.github.io/job-harness/)

<img src="docs/assets/panel.png" alt="The local panel: today's ads to apply to with their score, Open ad and I applied buttons; columns for Applied, Interview, Offer and Closed. Sample data for the fictional candidate." width="900">
<br><sub>The local panel (<code>job panel</code>), with sample data for a fictional candidate.</sub>

</div>

## Contents
- [Why job-harness](#why-job-harness)
- [Features](#features)
- [How it works](#how-it-works)
- [Requirements](#requirements)
- [Install](#install)
- [Quick start](#quick-start)
- [Everyday commands](#everyday-commands)
- [Safety and approvals](#safety-and-approvals)
- [Privacy and costs](#privacy-and-costs)
- [Limitations](#limitations)
- [Project layout](#project-layout)
- [Configuration](#configuration)
- [Contributing](#contributing) · [Support](#support) · [License](#license)

## Why job-harness
- **Truthful by design.** Every figure in a CV or letter must come from your own `facts.json`, and the checks reject anything else. Job ads are treated as data: hidden text is stripped and ads that try to instruct an AI are flagged.
- **You stay in control.** By default nothing is ever submitted for you. The optional submitting modes need your own passphrase signature.
- **Free to run.** The daily run is plain scripts: no AI, no paid API, no scraping service. The AI steps (onboarding, tailoring, interview prep) use your own Claude plan.
- **Your data stays on your computer.** There is no server. A candidate is a folder.

New to the terminal? Follow **[docs/GETTING-STARTED.md](docs/GETTING-STARTED.md)**. No install at all? The **[lite pack](lite/README.md)** works in a normal claude.ai or Cowork chat.

## Features
| | |
|---|---|
| **Daily discovery** | SEEK, LinkedIn guest pages, WA Government Jobs, employer feeds (Greenhouse, Lever, Ashby, Workable, SmartRecruiters, PageUp) and Adzuna with a free key. You can also paste a link to any ad. |
| **Daily discovery** | SEEK, LinkedIn guest pages, WA Government Jobs, employer feeds (Greenhouse, Lever, Ashby, Workable, SmartRecruiters, Dayforce) and Adzuna with a free key. You can also paste a link to any ad. |
| **Daily discovery** | SEEK, LinkedIn guest pages, WA Government Jobs, ACT Government Jobs (RSS), employer feeds (Greenhouse, Lever, Ashby, Workable, SmartRecruiters) and Adzuna with a free key. You can also paste a link to any ad. |
| **Daily discovery** | SEEK, LinkedIn guest pages, WA Government Jobs, Careers Vic, Queensland SmartJobs, employer feeds (Greenhouse, Lever, Ashby, Workable, SmartRecruiters) and Adzuna with a free key. You can also paste a link to any ad. |
| **Daily discovery** | SEEK, LinkedIn guest pages, WA Government Jobs, I WORK FOR SA, employer feeds (Greenhouse, Lever, Ashby, Workable, SmartRecruiters) and Adzuna with a free key. You can also paste a link to any ad. |
| **Daily discovery** | SEEK, LinkedIn guest pages, WA Government Jobs, NT Government Jobs, employer feeds (Greenhouse, Lever, Ashby, Workable, SmartRecruiters) and Adzuna with a free key. You can also paste a link to any ad. |
| **Daily discovery** | SEEK, LinkedIn guest pages, WA Government Jobs, APSJobs, employer feeds (Greenhouse, Lever, Ashby, Workable, SmartRecruiters) and Adzuna with a free key. You can also paste a link to any ad. |
| **Daily discovery** | SEEK, LinkedIn guest pages, WA Government Jobs, EthicalJobs, employer feeds (Greenhouse, Lever, Ashby, Workable, SmartRecruiters) and Adzuna with a free key. You can also paste a link to any ad. |
| **Filtering and ranking** | Your titles, seniority, years asked, citizenship or clearance rules and locations. Scored by fit plus odds, with track priorities and near misses you can rescue. |
| **Checked documents** | Up to 15 tailored CVs and letters a day (docx and PDF), verified against `facts.json` and your own rules (`job lint`). |
| **Tailoring and interviews** | `/job-tailor` runs a writer and a separate reviewer on the day's top jobs. `/job-interview` builds a prep pack and runs mock interviews. |
| **A local panel** | A board for what to apply to, what you applied to and what happened next, with funnel stats and a review tab for questions, proposals and document comments. It also works on your phone, at home or through a password-protected tunnel. |
| **After applying** | Follow-up drafts after 10 quiet days, automatic no-response after 30, Gmail replies to statuses with `/job-inbox`, and `job eval` to check whether the score predicts interviews. |
| **Profile gaps** | `job gaps` / `/job-improve`: the licences, certificates, tools and knowledge the market asks for that your CV lacks, with how to get them. |
| **Employers and visits** | Favourite companies, company size and hiring data, and a map to plan in-person visits. |
| **Red flags** | Pay below the minimum, unpaid trials, commission-only work, upfront fees, hidden employers and constant reposts. |
| **Any AI app** | `job mcp` gives Claude, Codex, OpenCode, Gemini CLI and Cursor the same safe tools. |

To enable ACT Government Jobs, add a saved search with `platform: "actgov"`. It uses the [all-vacancies RSS feed](https://www.jobs.act.gov.au/rss/subscribe?search_page_449671_submit_button=all) by default. Optionally set `keywords` to filter locally or `feed` to select another ACT vacancy feed.

Each feature is explained in **[docs/FEATURES.md](docs/FEATURES.md)**.

<details>
<summary>20-second tour of the panel</summary>
<p align="center"><img src="docs/assets/demo.gif" alt="A 20-second tour of the panel with sample data: open an ad's details and full text, drop a job with Undo, see what leads to interviews, and the ads you dropped." width="900"></p>
</details>

## How it works
```mermaid
flowchart LR
    SCHED["Scheduler 09:00<br/>launchd / Task Scheduler / systemd-cron<br/>a STOP file turns it off"]
    subgraph SRC["Job sources (public, no login)"]
        direction TB
        B1["SEEK, LinkedIn, WA Government Jobs"]
        B2["ATS feeds: Greenhouse, Lever, Workable,<br/>SmartRecruiters, Ashby, PageUp<br/>Adzuna (optional, free key)"]
        B2["ATS feeds: Greenhouse, Lever, Workable,<br/>SmartRecruiters, Ashby, Dayforce<br/>Adzuna (optional, free key)"]
        B1["SEEK, LinkedIn, WA Government Jobs, ACT Government Jobs"]
        B1["SEEK, LinkedIn, WA Government Jobs, Careers Vic, Queensland SmartJobs"]
        B1["SEEK, LinkedIn, WA Government Jobs,<br/>I WORK FOR SA"]
        B1["SEEK, LinkedIn, WA Government Jobs, NT Government Jobs"]
        B1["SEEK, LinkedIn, WA Government Jobs, APSJobs"]
        B1["SEEK, LinkedIn, WA Government Jobs, EthicalJobs"]
        B1["SEEK, LinkedIn, WA Government Jobs, Gumtree"]
        B2["ATS feeds: Greenhouse, Lever, Workable,<br/>SmartRecruiters, Ashby<br/>Adzuna (optional, free key)"]
    end
    PASTE["You paste a link<br/>in the panel"]
    DISC["Discover<br/>sources registry, new ads only"]
    TRI["Triage<br/>your filters, full ad text"]
    RANK["Rank + prepare<br/>fit and odds, up to 15 a day"]
    CHECK["Document checks<br/>facts verify, lint"]
    PKG[("Daily package<br/>summary, CV, letter")]
    FLAGS["Red flags<br/>shown on each card"]
    FOLLOW["Follow-up drafts<br/>for quiet applications"]
    YOU["You apply<br/>open the link, upload the PDFs"]
    GOLIVE{{"Go-live seal<br/>signed and intact"}}
    QA["SEEK Quick Apply<br/>easy mode only"]

    SCHED --> DISC
    SRC --> DISC --> TRI --> RANK --> CHECK --> PKG --> YOU
    PASTE -.-> TRI
    RANK -.-> FLAGS
    PKG -.-> FOLLOW
    PKG -. "easy mode" .-> GOLIVE -.-> QA
```
<sub>Dotted lines are optional. Only the last step can submit, and it needs your signed go-live. Interactive version with every box linked to its code: <a href="docs/daily-run.archify.json"><code>docs/daily-run.archify.json</code></a> (made with <a href="https://github.com/tt-a1i/archify">Archify</a>).</sub>

Discovery and filtering are code; Claude only judges the shortlist, writes tailored documents and, in the optional modes, fills forms. A sample daily package: [docs/sample-package.md](docs/sample-package.md).

## Requirements
| | What | Needed for |
|---|---|---|
| **Required** | macOS, Windows or Linux | everything |
| **Required** | A paid Claude plan (Pro, Max, Ultra, Team or Enterprise) with Claude Code (desktop app Code tab or CLI) | onboarding, tailoring, judgment steps |
| **Required** | Python 3.9+ and Node.js 20+ | the scripts; building and reading CVs and letters |
| **Required** | A folder with your CVs, certificates and other documents | stage 0 (intake) |
| Optional | The **Claude in Chrome** extension (`/chrome` in Claude Code) | the profile and alerts stages, LinkedIn extraction |
| Optional | Playwright (`job setup --apply-tools`) | scripted SEEK Quick Apply and the MCP browser tools |

`job doctor` checks all of this and prints the exact command to fix what is missing.

> [!NOTE]
> Windows and Linux support is new. The test suite runs on macOS, Windows and Linux in CI, but day-to-day use so far has been on macOS. If something breaks, see [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) and open an issue.

## Install
<details open>
<summary><b>A. Claude desktop app (no terminal)</b></summary>

1. Install the desktop app ([download](https://code.claude.com/docs/en/desktop-quickstart)), sign in and open the **Code** tab.
2. Type `/plugin marketplace add 100FOUNTS/job-harness`, then `/plugin install job-harness@100founts` (or **+ → Add plugins**). If the app rejects those commands, run them once in a terminal as in B; both share the same plugins.
3. Type `/job-harness:job-start`. Step by step: [docs/GETTING-STARTED.md](docs/GETTING-STARTED.md).
</details>

<details>
<summary><b>B. Claude Code in a terminal, as a plugin</b></summary>

```bash
claude plugin marketplace add 100FOUNTS/job-harness
claude plugin install job-harness@100founts
claude                      # then type: /job-harness:job-start
```
- **Skill names:** installed as a plugin, the skills are namespaced (`/job-harness:job-start`, `/job-harness:job-daily`, ...).
- **The `job` command:** `job ...` works in Claude's shell.
- **Your data:** it lives in `~/job-harness-data` (or `JOB_DATA_DIR`), outside the plugin, so updates never touch it.
- **Where to open Claude Code:** in that folder, every time, because the safety hooks only run there.

Tested with Claude Code 2.1.337 on macOS.
</details>

<details>
<summary><b>C. Clone (developers)</b></summary>

```bash
git clone https://github.com/100FOUNTS/job-harness.git
cd job-harness
bin/job setup               # Windows: bin\job.cmd setup
claude                      # open Claude Code in this folder (the hooks only load inside it)
```
`job setup` checks Python and Node.js, installs the document tools, links `job` on macOS/Linux or shows how to add it to Path on Windows, and creates the package folder. It is safe to run again. In a clone the skills have short names: `/job-start`, `/job-onboard`, ...
</details>

<details>
<summary><b>D. Other AI apps (Codex, OpenCode, Gemini CLI, Cursor)</b></summary>

Run `job setup`, then:
- `job mcp register --app <app>` gives the app the safe `job mcp` tools;
- `job skills install --app <app>` links the skills where that app looks for them.

`job mcp status` shows which apps are connected. Signing in is always the app's own login: the harness never reads or stores tokens.

One guide per app, with its support level, install steps, sign-in and a safety note:
[Claude Desktop](docs/apps/claude-desktop.md) · [Claude Code](docs/apps/claude-code.md) · [Codex app](docs/apps/codex-app.md) · [Codex CLI](docs/apps/codex-cli.md) · [OpenCode](docs/apps/opencode.md) · [Gemini CLI](docs/apps/gemini-cli.md) · [Cursor](docs/apps/cursor.md).

To connect from another computer, create a token with `job mcp token` and start `job mcp http --remote` (read-only by default). The MCP tools and the browser tools are documented in [docs/MCP.md](docs/MCP.md).
</details>

### Windows installation (PowerShell)

Install Python 3.9 or newer from [python.org](https://www.python.org/downloads/windows/) and [Node.js LTS](https://nodejs.org/) (20 or newer). Extract the project to a short path such as `C:\Jobs`. In File Explorer, open the folder containing `bin`, type `powershell` in the address bar and press Enter.

```powershell
.\bin\job.cmd setup
.\bin\job.cmd doctor
.\bin\job.cmd panel
```

Keep the window open while using the panel. Press Ctrl+C to stop it. Use `.\bin\job.cmd` wherever this guide says `job`, or add the project's `bin` folder to your user Path and reopen PowerShell. For optional browser automation, install Google Chrome and run `.\bin\job.cmd setup --apply-tools`.

After onboarding, replace `ana` with your candidate name. Preview the daily task with `.\bin\job.cmd schedule install ana --hour 9 --dry-run`. This prints the `schtasks` command without creating a task. Remove `--dry-run` to install it at 9 am local time. Check it with `.\bin\job.cmd schedule status ana`. Keep the PC awake at that time.

**Upgrading from 0.12.1 (any system): one go-live re-approval is expected.** This release changes three files that the go-live approval seals (`scripts/apply.py`, `apply/apply_seek.js` and `scripts/browser.py`). A go-live signed under 0.12.1 therefore shows "seal broken" and sending pauses until you approve a new go-live in **Profile → Approvals** or in your own terminal. This is deliberate: the sealed files decide whether anything is sent, so an older signature cannot vouch for the new ones. Nothing else needs renewing.

## Quick start
1. **Start:** `/job-start` (plugin: `/job-harness:job-start`). Claude checks your machine, explains what happens, and asks your first name and where your documents are.
2. **Onboard** one stage at a time. `job status <name>` always shows the next step.

   | Stage | What happens |
   |---|---|
   | 0 Intake | Claude reads your documents and extracts facts, each with its source |
   | 1 Profile and gaps | Your rules, preferences and the figures you can explain in an interview |
   | 2 Target tracks | The role families you apply to, with titles, keywords and searches |
   | 3 Master documents | One CV per track and a cover letter template, built and checked |
   | 4 Platform profiles | An audit of your SEEK and LinkedIn profiles, then the fixes you approve (needs Claude in Chrome) |
   | 5 Alerts | Saved searches on each platform (needs Claude in Chrome) |
3. **Schedule the daily run:** `job schedule install <name> --hour 9`.
   - **Where it runs:** macOS LaunchAgent, Windows Task Scheduler, or a Linux systemd timer. Without systemd it prints a crontab line.
   - **Test it:** `job schedule run-now <name>` runs it once now.
   - **Without the terminal:** a scheduled task in the Claude desktop app also works, but it only runs while the app is open.
4. **See the results:** `job panel` opens the board at `http://127.0.0.1:8765`. The same files are in `~/job-packages/<name>/<date>/` (or `JOB_PACKAGE_DIR`).

## Everyday commands
| Command | What it does |
|---|---|
| `job status [name]` | Where each candidate is and the exact next step |
| `job panel` | The local board (`--lan` for your phone at home, `--remote` through a password-protected tunnel) |
| `job addlink <name> <url>` | Score a job you found yourself and prepare its documents |
| `job track <name> set <key> <status>` | Record what happened: `applied`, `interview`, `offer`, `rejected`, ... |
| `job sources <name> [--days N] [--json]` | Ad coverage, exclusive shortlists and application outcomes by platform. `--days` filters ads by first-seen date. Tracker counts cover all dates. |
| `job gaps <name>` | What the market asks for that your CV lacks |
| `job eval <name>` | Whether the fit score predicts interviews |
| `job doctor` | Check the machine and the sources |
| `job help` | Every command |

| Skill | Purpose |
|---|---|
| `job-start` | First run: checks the machine, explains the harness, creates the candidate |
| `job-onboard` | Onboarding stages 0 to 5 |
| `job-daily` | The agent-driven daily cycle (modes `dry-run`/`live`) |
| `job-tailor` | A writer and a separate reviewer tailor the day's top jobs |
| `job-interview` | Interview prep pack for one application, and a mock interview |
| `job-inbox` | Employer replies in your Gmail (read-only) → proposed status changes, applied after you approve |
| `job-improve` | A ranked plan to improve your profile from `job gaps` |
| `job-visits` | Plan in-person visits to employers in a city and record what happened |
| `job-learn` | Reviews recorded lessons and proposes improvements |

## Safety and approvals
<details>
<summary><b>What it never does</b></summary>

- It never submits an application without your own signature on a **go-live** approval.
- It never invents experience, dates or figures.
- It never uses a paid service or API.
- It never deletes anything in your accounts.
- It does not solve captchas, create accounts or type passwords. That is a limit of Claude itself; such a job is marked `manual-review` for you to finish.
</details>

**Approvals.** An approval is a record that you checked something. It is sealed with the sha256 fingerprint of the files it covers; if a file changes, the seal breaks.

| Approval | Covers | Who signs |
|---|---|---|
| `targets`, `master-docs`, `profile-changes`, `report` | tracks and searches, master CV and letter, SEEK/LinkedIn edits, the daily report | Claude, only after your explicit OK in the chat (your words are recorded) |
| `go-live` | letting the harness **submit** applications | **only you**, with your passphrase (`job passphrase set`, then the panel's Profile → Approvals or `job sign`) |

- **When go-live is needed:** only for the optional submitting modes. A go-live also seals the submission code.
- **Who can sign it:** the owner can let Claude sign it with `JOB_HUMAN_SIGN=""` (not recommended).

**Modes.**

| Mode | What happens | Submits? |
|---|---|---|
| `prepare` | Scripts discover, filter, rank and build the package | No: you apply |
| `easy` | `prepare` + scripted SEEK Quick Apply (Playwright, a dedicated browser profile) | SEEK Quick Apply only, with a valid go-live |
| `full` | `easy` + simple company forms without account creation (an agent in Chrome) | Yes, with a valid go-live |
| `dry-run` | Agent-driven cycle (`/job-daily`): fills forms, stops before the last click | No |
| `live` | The same cycle, clicking submit | Yes, with a valid go-live |

- **Starting mode:** new candidates start in `dry-run`, and the daily schedule then behaves like `prepare`.
- **Changing it:** `job state <name> mode <mode>`.
- **Limits:** limits per platform, per day and per week are enforced in code (`job track <name> quota`).

**Safeguards.**

| Piece | What it guarantees |
|---|---|
| `facts.json` + `job facts verify` | No invented figures, including every money and percentage value |
| `intake.rules` + `job lint` | Your rules, an ATS-safe format, CV length, a one-page letter |
| `answers.json` + `job answer` | Known questions get approved answers; sensitive ones are never improvised |
| `tracker.json` + quotas | No duplicates; limits per platform, day and week |
| `hooks/gate.py` | **Blocks** signing as a human, hand-editing bookkeeping, reading secrets or browser profiles, deleting your data, and submit clicks without a valid go-live. **Asks you first** before the harness's own rules change |
| `scripts/guard.py` | Strips hidden text from every ad and flags text aimed at an AI |
| `evals/truth/` | Adversarial ads that test whether the writer keeps the truth |

The hook uses pattern matching. It stops mistakes and casual workarounds, not deliberate obfuscation. The submission code checks go-live on its own as well.

## Privacy and costs
- **Your files stay on your computer.** The harness has no server. What Claude reads during a session (your CV, the ads) is processed under your own Claude plan.
- **The daily run costs nothing.** Discover, triage, prepare and the report are plain scripts.
- **Your AI plan is used for:**
  - onboarding, `/job-tailor`, `/job-interview` and `/job-inbox`;
  - the optional agent-driven daily cycle (`--runner agent`), on your Claude or Codex plan (`JOB_ENGINE=codex`).
- **Agent mode:** the agent runs in **guided** mode by default (harness tools only). To let it use a shell: `job settings set agent_mode developer`.

## Limitations
- **Australia only** as built: SEEK AU, LinkedIn with Australian locations, WA Government Jobs, ACT Government Jobs, Australian work-rights questions.
- **Sites change.** When a job source changes their pages or block requests, a search returns nothing until the harness is updated. LinkedIn's guest pages rate-limit (HTTP 429) after many requests; one run a day is fine.
- **Australia only** as built: SEEK AU, LinkedIn with Australian locations, WA Government Jobs, Careers Vic, Queensland SmartJobs, Australian work-rights questions.
- **Sites change.** When SEEK, LinkedIn, WA Government Jobs, Careers Vic or Queensland SmartJobs change their pages or block requests, a search returns nothing until the harness is updated. LinkedIn's guest pages rate-limit (HTTP 429) after many requests; one run a day is fine.
- **Australia only** as built: SEEK AU, LinkedIn with Australian locations, WA Government Jobs, I WORK FOR SA, Australian work-rights questions.
- **Sites change.** When SEEK, LinkedIn, WA Government Jobs or I WORK FOR SA change their pages or block requests, a search returns nothing until the harness is updated. LinkedIn's guest pages rate-limit (HTTP 429) after many requests; one run a day is fine.
- **Australia only** as built: SEEK AU, LinkedIn with Australian locations, WA Government Jobs, NT Government Jobs, Australian work-rights questions.
- **Sites change.** When SEEK, LinkedIn, WA Government Jobs or NT Government Jobs change their pages or block requests, a search returns nothing until the harness is updated. LinkedIn's guest pages rate-limit (HTTP 429) after many requests; one run a day is fine.
- **Australia only** as built: SEEK AU, LinkedIn with Australian locations, WA Government Jobs, APSJobs, Australian work-rights questions.
- **Sites change.** When SEEK, LinkedIn, WA Government Jobs or APSJobs change their pages or block requests, a search returns nothing until the harness is updated. LinkedIn's guest pages rate-limit (HTTP 429) after many requests; one run a day is fine.
- **Australia only** as built: SEEK AU, LinkedIn with Australian locations, WA Government Jobs, EthicalJobs, Australian work-rights questions.
- **Sites change.** When SEEK, LinkedIn, WA Government Jobs or EthicalJobs change their pages or block requests, a search returns nothing until the harness is updated. LinkedIn's guest pages rate-limit (HTTP 429) after many requests; one run a day is fine.
- **Platform terms.** Scripted applying is against LinkedIn's terms and likely SEEK's, and can get an account restricted. LinkedIn Easy Apply is deliberately not scripted. The default run only reads public search results.
- **Australia only** as built: SEEK AU, LinkedIn with Australian locations, WA Government Jobs, Australian work-rights questions.
- **Sites change.** When SEEK, LinkedIn or WA Government Jobs change their pages or block requests, a search returns nothing until the harness is updated. LinkedIn's guest pages rate-limit (HTTP 429) after many requests; one run a day is fine.
- **Platform terms.** Scripted applying is against LinkedIn's terms and likely SEEK's, and can get an account restricted. LinkedIn Easy Apply is off by default. [Scheduled sends](docs/METHODS.md) require your signed risk consent and go-live. The default run only reads public search results.
- **Ranking is scoring, not prediction.** It orders the list; you decide. Read every ad before applying: SEEK sometimes shortens an ad and drops its eligibility paragraph.
- **External application systems** (Workday, PageUp, ...) usually need an account, so they are left to you.
- **The schedule** only runs while the computer is on. macOS and systemd catch up on wake.

## Project layout
```
bin/job, bin/job.cmd     single entry point (`job help`); .cmd is for Windows
.claude-plugin/          plugin and marketplace manifests
.claude/skills/          the nine skills above
.claude/agents/          job-triager, tailor-writer, tailor-reviewer, form-filler, profile-auditor
hooks/                   gate.py (PreToolUse safety rules)
scripts/                 discover, triage, prepare, apply, docs, lint, facts, tracker, panel, schedule, ...
templates/agent-rules.md the one source of the agent rules (`job agents-md` writes CLAUDE.md and AGENTS.md)
templates/               blank candidate files, docx/PDF generators, the panel
apply/                   SEEK Quick Apply (Playwright)
evals/truth/             adversarial truthfulness bank for the writer
candidates/example/      a fictional candidate ("Sam Taylor") showing every file
docs/                    guides, app guides, diagrams, sample package, landing page
lite/                    standalone skills for claude.ai and Cowork
```

**A candidate is a folder.** Everything about a person lives in `candidates/<slug>/` (in a plugin install, inside your data folder). The code holds nothing about any particular person.

| File | What it holds |
|---|---|
| `intake.json` | Contact, rules (e.g. never mention visa), preferences, sensitive answers used only when a form asks, `docs_language`, `ui_language` |
| `targets.json` | Tracks (role families) with their CV, titles, searches and ranking keywords; global filters |
| `facts.json` | Every figure a CV or letter may use, with its source |
| `answers.json` | Pre-approved answers to application questions |
| `docs/` | One CV JSON per track and a cover letter template |
| `state.json`, `tracker.json`, `approvals/` | Bookkeeping, changed only through `job` commands |
| `jobs.db` | Every ad ever listed (SQLite): verdict, reason, description, fit, outcome |

## Configuration
Owner settings stay out of git. Put them in `.claude/settings.local.json` (a clone) or `<data folder>/settings.json` (a plugin install):
```json
{ "env": { "JOB_PACKAGE_DIR": "/Users/you/job-packages", "JOB_HUMAN_SIGN": "go-live" } }
```
| Setting | Effect |
|---|---|
| `JOB_PACKAGE_DIR` | Where the daily packages go (default `~/job-packages`; on macOS keep it outside `~/Documents`) |
| `JOB_HUMAN_SIGN` | Which approvals need your own signature (default `go-live`; `""` lets Claude sign all after your OK) |
| `JOB_DATA_DIR` | Where candidate data lives in a plugin install (default `~/job-harness-data`) |
| `JOB_ENGINE` | `claude` (default) or `codex` for the agent-driven cycle |
| `JOB_ADZUNA_APP_ID` / `JOB_ADZUNA_APP_KEY` | Adds Adzuna as a source (free key) |
| `JOB_BACKUP_DIR`, `JOB_UPDATE_CHECK=0`, `JOB_SUPPORT_URL` | Backup location, turn off update checks, change or hide (`""`) the panel's coffee button |

**To stop everything:** create an empty file named `STOP` in `candidates/<slug>/`.

## Contributing
Bug reports, broken-site reports, new sources and new countries are welcome:
- **Start here:** [CONTRIBUTING.md](CONTRIBUTING.md) and the [Code of Conduct](CODE_OF_CONDUCT.md).
- **A new source or country:** [docs/ADDING-A-SOURCE.md](docs/ADDING-A-SOURCE.md).
- **Security problems:** [SECURITY.md](SECURITY.md).
- **Changes by version:** [CHANGELOG.md](CHANGELOG.md); releases are cut as in [docs/RELEASING.md](docs/RELEASING.md).
- **Before a pull request:** run `job test`.

More help: [Getting started](docs/GETTING-STARTED.md) · [Glossary](docs/GLOSSARY.md) · [Troubleshooting](docs/TROUBLESHOOTING.md) · [Guía en español](docs/es/README.md).

## Support
job-harness is free, open source and uses no paid services. If it helped your job search, a coffee keeps it going.

<p align="center"><a href="https://donate.stripe.com/4gM28t7b1g0kgHd5YE4wM00"><img src="docs/assets/buy-me-a-coffee.png" alt="Buy me a coffee: support 100 FOUNTS, who build job-harness" width="180"></a><br>Prefer a monthly sponsorship? <a href="https://github.com/sponsors/100FOUNTS">Sponsor 100FOUNTS on GitHub</a>.</p>

## License
[MIT](LICENSE) © 2026 job-harness contributors
