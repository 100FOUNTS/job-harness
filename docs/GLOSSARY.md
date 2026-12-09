# Glossary

Words used in this project, in plain language.

**AGENTS.md.** The rules file other AI agents (Codex, OpenCode, Gemini CLI, Cursor) read, the counterpart of `CLAUDE.md`. Both are generated from one source, `templates/agent-rules.md`, by `job agents-md`, so they never disagree. Developers edit the source, not the two files.

**Approval** (also *gate*). A record that you checked something and agree. There are five kinds: `targets`, `master-docs`, `profile-changes`, `report` and `go-live`. Claude signs the first four after you say OK in the chat; only you sign `go-live`. See *Seal* and *Sign*.

**Candidate.** One job seeker and everything about them, kept in one folder, `candidates/<slug>/`. One install can hold several candidates (yourself, a partner, a friend). The only candidate shipped with the code is the fictional `example`.

**Data folder.** Where your private files live. In a clone of the repository it is the repository folder itself (`candidates/` inside it). Installed as a plugin it is `~/job-harness-data` (or the folder in `JOB_DATA_DIR`), outside the plugin code, so updating the plugin never touches it. `python3 scripts/common.py where` prints it.

**Employer directory.** Public data on Australian employers, including headcount, external hires and past visa sponsor lists. *Probably small* is a guess based on finding no WGEA match. See [sources and attribution](../reference/README.md).

**Engine.** The AI program that runs an agent step on its own: `claude` or `codex` (setting `JOB_ENGINE`). Used by the agent-driven daily cycle and by `job review`. It always signs in with its own login, never through job-harness.

**Facts** (`facts.json`). The list of numbers and claims a CV or letter may use, each with its source ("managed 12 staff", "reduced costs by 8%"). `job facts verify` rejects any figure that is not in the list, so nothing can be invented.

**Go-live.** The approval that allows the harness to *submit* applications for you (only in the optional modes `easy`, `full` and `live`). Without it nothing is ever submitted. Only you can sign it, unless the owner changed that setting.

**Guided mode and developer mode.** Two ways to let an AI work. In guided mode (`agent_mode` is `guided` in `settings.json`) the AI uses only the `job mcp` tools (and, for the daily run, read access): no shell, no file editing. In developer mode it can also run commands, as before. Guided is the default for daily runs and AI app registration. The first daily run with no mode set logs a warning and saves guided mode. You can opt in locally with `job settings set agent_mode developer` or in Profile → Your AI, where developer mode asks for your passphrase.

**Hook.** A small safety program that Claude Code runs before every action Claude takes. The harness's hook (`hooks/gate.py`) blocks dangerous actions (for example signing as you, deleting your data, or clicking submit without a valid go-live) and asks you first before Claude changes the harness's own rules.

**Intake.** The first stage of onboarding, and the file `intake.json` it fills: who you are, your contact details, your rules (for example "never mention visa"), your preferences, and the sensitive answers (work rights and the like) that are used **only** when an application form asks.

**Manual review** (`manual-review`). The status of a job the harness could not finish safely, for example a form question it has no approved answer for, or an application that needs an account. It is left to you, with the reason written down. The harness never guesses.

**Master documents.** Your approved base CV (one per track) and your cover letter template, in `candidates/<slug>/docs/`. Every daily CV and letter starts from them. Changing a master document after you approved it breaks its seal.

**Modes.** How far the daily run goes. `prepare`: scripts find and rank jobs and build your package; you apply. `easy`: also submits SEEK Quick Apply applications with a script. `full`: easy plus simple company forms. `dry-run` and `live`: the older agent-driven cycle where Claude fills forms in Chrome and stops before the last click (`dry-run`) or clicks submit (`live`). Anything that submits needs a valid go-live.

**Package** (daily package). The folder for one day: `~/job-packages/<slug>/<date>/`, with `SUMMARY.md`, `index.html` and one subfolder per job holding the tailored CV and cover letter (PDF and docx) and a short summary of the job. After 15 days `job cleanup` removes the documents of jobs you did not apply to; summaries, the folders of applications you sent and `interview.md` files are kept.

**Improve profile.** The panel's tab (and `job gaps`, and the `/job-improve` skill) that shows what the relevant ads ask for that your CV lacks, by kind: licences, certificates, checks, memberships, tools, knowledge. *Have it* = your profile says you have it but the CV does not; *gap* = you do not have it yet. Checks the employer runs when hiring are listed on one line, not as gaps.

**Panel.** The local board you open with `job panel`: every application across days, why each ad fits or was dropped, and buttons to record what happened. It runs on your computer only (`127.0.0.1`).

**Plugin.** A bundle (skills, agents, hooks) that you install into Claude Code from a marketplace. Installed this way the commands are `/job-harness:<name>`. The alternative is a *clone*: downloading the repository and working inside it.

**Quota** (limits). The maximum number of applications per platform, per day and per week. `job track <slug> quota` shows what is left; the tracker refuses to record more.

**Review (independent).** A second reading of a tailored CV and letter by an AI that did not write them. With Claude it is a helper agent. With any engine, `job review <slug> <job key> --engine claude|codex` starts a fresh read-only session with only the ad, the two documents and the reviewer's brief, and saves its answer in `tailored/review-<engine>.md`. (`job review <slug> <approval id>` is the older command that shows what you are about to sign.)

**Seal.** The fingerprint (sha256) of the files an approval covers. If one of those files changes after you approved it, the seal breaks: the approval stops counting, and submissions stop until you sign again.

**Skill.** A short instruction sheet for one step (onboarding, tailoring, the inbox...). It lives in `.claude/skills/<name>/SKILL.md`. `job skills install` links the skills where Codex, OpenCode and Gemini CLI look for them and `job skills status` shows whether they are up to date; `AGENTS.md` lists them for any other agent.

**Review.** The panel's tab where you decide on what your AI proposes: pending questions as forms, proposals (profile details, target tracks, CVs) as diffs with Approve and Ask for changes, and documents as a PDF next to their text, with earlier versions and comments on any paragraph. Approving never signs: it writes the file through code and asks for the approval, which only your passphrase signs. Comments go to `comments.json`, and your AI reads them with `read_comments`.

**Your AI (AI picker).** Profile → Your AI: the app you use, its support level (Full, Compatible, Unguarded), the safety note, whether `job mcp` is registered there and the command to register it. Saved as `ai_app` in `settings.json`.

**Panel contract.** `GET /api/contract` returns `{"schema": "job-harness.panel/v1", "capabilities": [...], "harness_version"}`, so the AI side can check which panel features exist.

**Status light.** The panel header shows what the harness is doing and links to approvals, pending questions, SEEK login, or recent blocks when they require your attention.

**Launcher.** A double-click shortcut to the local panel. Install it with `job launcher` and remove it with `job launcher --remove`.

**Track priority.** The order you save in **Profile → Application settings**. The first track gets the highest ranking adjustment. Saving changes may require you to renew go-live if it seals your target tracks.

**Sign.** To make an approval official. Claude signs the ordinary approvals with `job sign ... --by-agent` after your OK in the chat, and writes your words in the note. Set your passphrase once with `job passphrase set` in your terminal. Use it to sign `go-live` in the local panel under **Profile → Approvals** or with `job sign <slug> <id>` in your terminal. A new go-live approval seals the submission code and candidate files.

**Candidate backup.** A compressed snapshot of the candidates folder, including `jobs.db`. `job backup list` shows up to five snapshots and `job backup restore NAME --to DIR` extracts one into a new folder outside the candidates folder.

**Browser profile.** The saved Playwright session for one candidate, stored in `~/.config/job-harness/browser/<slug>` by default. Scripted SEEK Quick Apply and the MCP browser tools share it. The harness moves a legacy profile once it finds no Chrome lock. [Browser tools](MCP.md#browser-tools)

**Slug.** The short name of a candidate used in commands and folder names: lowercase letters, no spaces or accents (for example `ana`).

**Track.** A family of roles you apply to, with its own CV, title keywords and searches. Someone might have a main track (their profession) and an entry-level track in a nearby field. Defined in `targets.json`.

**MCP (Model Context Protocol)** — The connection between an AI app and the harness. `job mcp` serves candidate tools over stdio. `job mcp register` connects supported clients, and the person signs approvals in `job panel`. [MCP tools and app setup](MCP.md)
