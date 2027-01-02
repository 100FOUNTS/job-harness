# Changelog

All notable changes to job-harness. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). Versions follow [Semantic Versioning](https://semver.org/) while below 1.0: a new feature bumps the minor number, a fix bumps the patch number.

The plugin version (in `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json` and `HARNESS_VERSION` in `scripts/common.py`) must go up for plugin installs to pick up a change. See [docs/RELEASING.md](docs/RELEASING.md).

## [Unreleased]

## [0.19.0] - 2027-01-02

### Added
- `"first": true` on a term of `search_plan`: those terms run first in every place, in the order of `locations`, and then the other terms the same way. Track priority orders the searches inside each stage. Plans without it run as before.

### Changed
- SEEK browser method: 35 search pages and 60 ad pages per person per day (were 25 and 40).
- LinkedIn account method: 12 searches and 30 ads per day for the account (were 8 and 25).

## [0.18.0] - 2027-01-02

### Added
- **LinkedIn read with an account (optional, off by default).** LinkedIn now answers 429 to many signed-out requests. `{"linkedin": {"read": "account"}}` in `methods.json` reads results and ads in a dedicated Chrome profile where a person logged in once (`job linkedin login`). It needs the person's own approval `riesgo-linkedin-account`, because LinkedIn does not allow automated reading and can restrict the account. It only reads: 8 searches and 25 ads a day for the account, one page per search, long pauses, and it stops for the day at the first refusal. Searches a day had no room for go first the next day. Results are dropped when LinkedIn did not apply the place asked for.
- With it on, the closed-ad sweep checks at most 10 old LinkedIn ads per run.

### Changed
- `scripts/methods.py` and `scripts/tracker.py` are in the go-live seal: sign `go-live` again after updating.

## [0.17.1] - 2027-01-02

### Changed
- Adapted documents: one rule for everything with a name of its own (programs, standards, laws, methods). It is written in the title, summary, skills and letter only when the ad asks for it, by name or by kind, or when it belongs to that kind of role (a keyword of the track, or `fits` in `experience.json`). It now also covers programs the master CV lists. Names left over in the skills are removed by code. The bullets under each job do not change.

### Added
- `to_confirm` in `experience.json`: what the person is not sure about. It is never written, even when the ad asks for it, until it is moved to `items`.

## [0.17.0] - 2027-01-02

### Added
- **Documents adapted to every ad (optional, off by default).** `job state <slug> tailor on`, or the panel (Profile → Application settings). The daily run then adapts the CV and letter of each prepared job with a writer and a separate reviewer that have no tools, on the person's own Claude or Codex plan. Roles, employers, dates, education and figures always come from the master CV. A draft is refused when it claims a licence, certificate or program the person does not have, names a program the ad does not ask for, runs over the page limit or lowers the keyword match; the general documents then stay. `job tailor <slug>` runs it by hand.
- With it on, a job that is not adapted is never sent on its own (SEEK Quick Apply and LinkedIn Easy Apply), and SEEK gets the CV of the job's folder instead of the general one in `seek_cvs.json`.
- `candidates/<slug>/experience.json`, the experience bank: what the person did, used or knows, with where and for how long. Coverage, adapted documents and form answers read it.
- The panel shows the keyword match before and after adapting, and why a job kept its general documents.
- Starting questions for the answers most forms ask (type of employment, car, manual licence, first aid, White Card, referees, privacy policy), and plain explanations of Australian terms during onboarding.

### Changed
- An ad whose own text gives a closing date that has passed is not prepared, adapted or sent.
- Form answers recognise more names for the same work (toolbox talks and pre-starts, JSA and SWMS, inductions, contractors), and that a named program is an example of a kind (SAP is an ERP), never the other way round. "Years of experience" in one activity uses the years given in the experience bank.

### Fixed
- `job review <slug> <key>` stopped with an error on every real tracker.

## [0.16.6] - 2027-01-02

### Changed
- Daily, weekly, platform and track limits count applications that were sent. An attempt with no confirmation is still recorded and shown by `job track <slug> quota` (`attempts_today`, `unconfirmed_today`), and no longer uses the limits. After three unconfirmed attempts in a row on a platform, automatic sending stops there for the day.
- Searches run in the person's priority order (`rank_adjust` of each track) on every platform, so a rate limit or a spent budget costs the least wanted searches.
- LinkedIn guest search asks more slowly (10 to 20 seconds between searches), and after three 429 answers in a row it waits for the next retry round instead of insisting.
- SEEK browser reading: 25 result pages per person per day instead of 15.

### Added
- When a SEEK form stops, the exact question or page message is saved with the job, shown in the panel ("Forms stopped by a question") and sent as a desktop notification the same day.
- Before sending, the filled answers are checked against the person's history and pay: a pay option far under their expectation, or a "No" the harness worked out for something in their CV, stops the form.
- "What leads to interviews" in the panel and `job track <slug> calibrate` also compare who sent it, tailored or base documents, and the level of the title.

## [0.16.5] - 2027-01-02

### Fixed
- SEEK Quick Apply: when the review step asks to agree to the employer's privacy policy, the box is ticked only if the person approved it in `answers.json` ("agree to the privacy policy" → Yes); otherwise the form stops for the person. Marketing and talent pool boxes are never ticked. A screenshot is kept after the final click.

## [0.16.4] - 2027-01-02

### Fixed
- The answer engine no longer invents a "No" or picks the first option. A skill or experience named in the person's CVs, letters or story bank, also under another usual name, is answered Yes; one that is not is left for the person, and the form stops. Self-ratings of soft skills take a good level. "No" stays for licences, tickets and certificates that are not in the profile.
- Questions worded as "working rights" or "rights to work" count as sensitive: they are only answered from `answers.json`.
- An acknowledgement ("I understand this is part of the recruitment process") is accepted as a yes, and hourly pay questions use the person's own expected salary.

- A form that asks the same question again no longer adds repeated rows to the pending questions.

### Added
- `options_all` in an entry of `answers.json`: every option to tick in a "which of the following" question.

## [0.16.3] - 2027-01-02

### Fixed
- The panel uses this computer's local date everywhere. Where local time is ahead of UTC (Australia), the day selector hid the previous day's jobs from midnight until the UTC date changed (08:00 in Perth), and dates saved on screen in those hours could be one day behind.

## [0.16.2] - 2026-12-28

### Fixed
- A track's `max_per_day` now limits what the harness sends by itself each day (SEEK Quick Apply, LinkedIn Easy Apply and the MCP browser), not what `job prepare` prepares. The other jobs of the track are prepared for the person to send, and applications sent by hand do not use the limit. The limit is checked again right before the final click.

## [0.16.1] - 2026-12-22

### Fixed
- Profile, alert suggestions and link matching now see the searches a `search_plan` expands to. Before, the panel's profile check reported "no searches" for tracks whose searches come from the plan, and alert suggestions ignored the plan's platforms.

## [0.16.0] - 2026-12-22

### Added
- **One shared search plan.** `targets.json` takes an optional `search_plan` (`locations`, `terms`, `platforms`, `window_days`) that is expanded at discovery time into the same searches on every platform, instead of a hand-made list per platform. A term can add `locations` (ids) to run only in some places. Existing `tracks[].searches` keep working and can run alongside it. `job targets check` and the panel validate the plan. See [docs/FEATURES.md](docs/FEATURES.md).
- **Adaptive pagination.** Discovery reads every first page first, then later pages while the previous page was full (SEEK 20 ads, LinkedIn 10) and had at least five ads not yet known, up to `max_pages` (1 to 5, default 2). A spent allowance defers extra pages and never drops a whole area. LinkedIn reads with a `start` offset; sources receive the page in `search["page"]` (see [docs/ADDING-A-SOURCE.md](docs/ADDING-A-SOURCE.md)). The log and the daily report show pages read per search.
- **Indeed and Jora, opt-in browser read.** `{"indeed": {"read": "browser"}, "jora": {"read": "browser"}}` in `candidates/<slug>/methods.json` reads au.indeed.com and au.jora.com with the same kind of helper as SEEK: a throwaway signed-out Chrome, no disguise, an allowlist of hosts, and a stop at the first 403, 429, challenge, CAPTCHA or sign-in wall (that board stays stopped for everyone on the machine until the next local day). Each board has its own daily allowance per person (8 results pages, 15 ad pages). Email alerts stay the default. Jora ad pages are read by triage and prepare inside the same allowance; Indeed is discovery only (its ad text needs a click, which the helper never does) and a listing it repeats on a page is read once. The owner decides whether to enable them: the sites' terms or robots.txt may restrict automated reading.

### Changed
- SEEK browser read: the daily allowance is 15 results pages per person (it was 12), and every page read counts, including page 2 and later. Ad pages stay at 40.

## [0.15.0] - 2026-12-22

### Added
- `job ikigai <slug>`: an optional, local and advisory career direction helper. `prompt` prints an interview prompt (English and Spanish) for your AI assistant, `save` and `check` validate the result in `candidates/<slug>/ikigai.json`, `sheet` renders a printable one-page sheet (ikigai, anti-diagram, roles, business idea), `fit` shows, read-only, how the job filter treated the ads that match the sheet's roles (shortlisted, rejected and why), and `tracks` creates a targets proposal for the person to approve in the panel. It never changes `targets.json`, is not sealed, and no other script reads it, so it never reaches employer documents. See [docs/IKIGAI.md](docs/IKIGAI.md).
- Optional `max_per_day` on a track in `targets.json`: at most that many jobs of the track enter each day's prepared set. Ads over the cap stay shortlisted for later days and the free slots go to other tracks. `job targets check` and the panel reject values that are not positive whole numbers.

## [0.14.0] - 2026-12-21

### Added
- Opt-in SEEK read method `{"seek": {"read": "browser"}}` in `methods.json`. SEEK now answers 403 to the plain requests of the default search, so this method reads the public results and ad pages in the installed Chrome with a throwaway, signed-out profile. SEEK's robots.txt disallows ad pages: it is off unless chosen, never signed in, undisguised (no changed user agent, stealth plugin, flags or proxy), never clicks or calls SEEK's API, and stops at the first 403, 429, Cloudflare page, CAPTCHA or sign-in wall. At most 12 search pages and 40 ad pages per person per day in total (counted in `.cache/seek-browser.json`, shared by every step and re-run; unreadable counts as spent), 6 to 12 seconds apart; ad pages are reserved by step (triage 25, prepare 10, sweep and add-link the other 15) and the sweep checks the least recently checked ads first. With more than 12 SEEK searches a different 12 run each day and the report says how many were left for the next days, without counting them as errors. A block is remembered until the next local date for the whole computer. Choosing it turns the default SEEK search off; with no `methods.json` nothing changes. Discover, triage, the tracker sweep, prepare, add-link and `job doctor` follow the choice (doctor checks the tools without any SEEK request).
- Email alerts stay enabled whenever any other read method is chosen for a platform (`"read": false` still turns everything off and `"read": "email-alerts"` still selects only email), so they are the backup of the browser method.
- `scripts/methods.py` is sealed code: sign `go-live` again after updating.

## [0.13.2] - 2026-12-17

### Changed
- The panel's coffee button floats in the bottom-right corner instead of sitting at the end of the page. On phones it shows only the mug instead of being hidden.

## [0.13.1] - 2026-12-17

### Changed
- The panel's table of sites and permissions now uses plain words in English and Spanish: site names, what each use does, what could happen to the account or connection, and a button to turn a use on with the person's signature. It no longer shows internal file names, approval ids or network jargon.
- `CLAUDE.md` and `AGENTS.md` now describe when to use the Jobs by Workable review tools, and list them with the other MCP tools.

### Fixed
- The panel asks for the passphrase to reject a pending account-risk request even when its seal is broken, and hides the reject button that cannot work before a passphrase exists.
- The `discover.py` help text listed some sources twice.

## [0.13.0] - 2026-12-17

### Added
- Prepare tracked Indeed Apply jobs in the person's signed-in Chrome after personal account-risk approval. The MCP driver uploads the tailored CV, uses approved answers and stops at review for the person to send.
- Optional read-only Chrome session methods for SEEK, LinkedIn and Indeed, off by default and gated by personal account-risk approval. `job session` compares saved SEEK and LinkedIn alert and profile captures offline, and detects logged-out Indeed pages.
- Import job-alert emails through `job alerts ingest` or `import_alert_email`. The report counts ads by board and the panel shows alerts awaiting a full description. `job alerts suggest` lists subscriptions for the candidate’s targets.
- Review Jobs by Workable profile and application JSON via `job workable` or the corresponding read-only MCP tools. Compare profiles with master CVs and propose tracker changes with Workable connector evidence for approval.
- `job doctor` warns when employer reference data is missing or when the WGEA and sponsor snapshots are out of date. It also checks locally imported sponsor lists, which take priority over the shipped lists.
- `job sources <slug> [--days N] [--json]` reports ad coverage, exclusive and shared shortlisted groups, and application outcomes by platform.
- `job ats-boards` lists Australian employer boards by niche with ready-to-paste searches for `targets.json` and optional JSON output.
- `job track-preset <slug> working-holiday --dry-run|--apply` previews or appends Australian casual and temporary job searches on SEEK and LinkedIn, preserving existing tracks.
- CVs now support optional `compact` and `technical` layouts in DOCX and PDF. Omit `layout` to keep the original `classic` design.
- Target proposals now offer niche sources for explicit opt-in. Suggestions check the live registry, flag access restrictions and separate alerts and agent-run connectors from searches.
- `job sources-suggest <slug>` recommends Australian niche job sources and shows ready-to-paste searches for supported portals. It leaves targets unchanged.
- Job cards open a private sponsorship summary with dated ad quotes, employer ad history and Home Affairs list matches. The same evidence appears in application package summaries.
- `job sponsor-history <slug>` summarises sponsorship evidence by employer from ads you have seen, with dates and linked quotes. These labels do not establish employer policy.
- An ad-only visa sponsorship classifier reports explicit offers, refusals, conditional language and work eligibility requirements with literal quotes.
- `job contacts` groups shortlisted ad contacts by employer. The panel shows quoted contacts in the job description tab. `job reachout` saves an unsent English draft under the candidate package root in `followups/reachouts/`, alongside `ledger.json`. Limit to one per employer every 30 days and five per rolling week by default (`job state <slug> limits --reachout-per-week N`).
- Extract published contact names, email addresses and Australian phone numbers from job ad text, with source quotes.
- Import a private LinkedIn `Connections.csv` with `job network` and see matches at tracked and shortlisted employers, in `job contacts` and the local panel.
- Select a LinkedIn connection with `job reachout --to-connection` to prepare an unsent draft under the existing checks and quota.
- **PageUp discovery.** Read public employer RSS feeds (including Monash University, Melbourne Water and Deakin), with full ad text and local keyword matching. Applications are tagged as external and usually require an employer account.
- Dayforce employer Job Feeds with local keyword filtering, cached descriptions and a documented robots.txt policy flag.
- ACT Government Jobs discovery from a configurable public RSS feed, with a 20-second crawl delay and local keyword filtering.
- **Careers Vic and Queensland SmartJobs.** The public `jobtools` source discovers government vacancies with `board: "vic"` or `board: "qld"` and identifies application routes from the vacancy page.
- I WORK FOR SA (`sagov`) searches public South Australian government vacancies by keyword and location, checks closing dates and identifies portal or external applications.
- **NT Government Jobs** (`ntgov`) searches public vacancies by keyword and optional location, checks closing dates and identifies eRecruit, direct agency and external program applications. Attachments are excluded.
- APSJobs searches for Australian Public Service vacancies, with agency filters, full ad text, closing dates and external application routes, including Chris21.
- Optional EthicalJobs Australia discovery with taxonomy filters, closing dates and manual application routes. Terms §9 restricts copying and distribution.
- Optional Gumtree Jobs Australia searches and listing checks. Gumtree requires written permission for scraping. Applications stay manual through a Gumtree account.
- Import Indeed, Jora and Jobs by Workable connector results before triage via `job import` or the `import_jobs` MCP tool. The assistant searches and the harness records sightings offline.
- [LinkedIn Easy Apply](docs/METHODS.md) can submit prepared jobs through the scheduled MCP browser with personal risk consent, go-live, a job-specific permit and quota. Off by default. Login and verification prompts return to the person.
- [Per-person access methods](docs/METHODS.md) in `job methods`, `job doctor` and the bilingual panel. Discovery skips disabled searches. Scripted SEEK Quick Apply requires personal risk consent, with compatibility for existing valid go-live approvals when settings are absent.

### Changed
- A role whose title matches a target track loses 3 ranking points per year above the configured experience maximum, up to 15. A minimum of at least twice the maximum still triggers the hard filter.

### Security
- The final LinkedIn click re-checks the job's own permit, go-live, quota and scheduled run with the harness's Python verifier and fails closed. The browser hook checks the active candidate and the target site, not only the wording of the action.
- Daily quota counts every dispatch of the period from a permanent record, including uncertain results and applications whose status changed later.
- Rejecting or revoking a personal risk approval needs the person (passphrase, terminal or panel), like granting it. A repeated request is recorded as superseded, never as a refusal, so existing SEEK Quick Apply consent stays active.
- The SEEK helper takes its verifier from the launcher, never from `JOB_PYTHON`, and refuses to run on its own.
- Discovery stops a source for the rest of the run after a challenge page, and pasted links never fetch paths a source's policy excludes.

### Fixed
- Triage recognises plurals and common variants of configured citizenship, permanent residency and clearance exclusions while allowing explicit work-rights alternatives and fixed-term openings.
- Triage reads experience requirements up to 50 years and parenthetical minimums such as `(10+ years)` in titles.
- SEEK alert headers leave job-card fields aligned. Email dates place alerts in recency order, and repeat alerts can put ads back into triage after a shortlist-cap rejection.
- Pending alert descriptions require specific title evidence for fallback matches, group similar titles by employer and cap the oldest fallback entries while retaining title matches.
- Daily reports include alert extraction, duplicate and non-alert email totals, and identify alerts with no readable ads.
- Triage keeps ads that pair a citizenship or permanent residency requirement with an explicit opening for temporary visa holders in fixed-term roles. The shortlist, package summary and panel flag the opening, and the ranking deducts 10 points.
- Corrected challenge detection across public job sources, PageUp availability checks, SmartJobs QLD reference links and closing dates, ACT vacancy text and IDs, pasted Careers Vic and SmartJobs links, macOS TLS trust fallback, and I WORK FOR SA closing dates and duplicate ad requests.
- Experience ranges in ads use their lower bound, including titles ending in ranges such as `5–10+ years`.
- Windows: a second run on the same day keeps the earlier `jobs.json` instead of failing when the backup name already exists.
- Python 3.9: an alert email with a malformed `Date` header is read without a date instead of failing.
- The panel asks the person to have their AI app save an alert ad's full text, instead of showing a command.
- Documentation: one version of each sentence after the source additions, and up-to-date guides for Codex CLI, Gemini CLI, Cursor and OpenCode.
- After SEEK answers a search with a 403 or a Cloudflare challenge, the run sends no more SEEK searches, ad reads or route checks. Triage keeps the block from discovery. Extra requests against a challenge only prolong it.
- `job doctor` probes the SEEK search API and distinguishes a Cloudflare challenge or HTTP 403 from an unreachable endpoint.
- Discovery includes per-search ad counts and errors in JSON, terminal output and the daily log and report.
- Source recommendations limit state-specific boards and employer feeds to the candidate's target locations.
- The daily report suggests email alerts and lower request volume when a platform blocks every search.
- Improved the panel on phones with larger touch targets, compact scrolling tabs, readable form fields and scrollable tables and dialogs. Documented phone access over Wi-Fi and through the remote tunnel.
- Localised the panel labels for prepare, full and live application modes and blocked setup stages. Added tests for translation coverage and placeholder consistency in the panel and sign-in page.
- Windows setup and launchers handle Python selection, npm, Playwright, Unicode paths and long package names. Doctor checks Chrome, npm and Windows long path support.
- Panel links and read-only database access handle Windows paths and special characters. JSON and CLI tools use explicit UTF-8.
- Windows Task Scheduler reports installation failures. Preview a task with `job schedule install ana --dry-run` (also available as `--print`).
- Cover letters name the board where the ad was published and fall back to the employer's careers page, never to LinkedIn.
- The scripted application runner now passes its Python interpreter to Node. Existing go-live approvals covering the changed code need a new human signature before submission.
## [0.12.2] - 2026-12-11

### Fixed
- The shortlist cap no longer fills first come, first served by date: tracks take turns (highest `rank_adjust` first), so no track is starved, and within a track the listing's keyword overlap decides, off-field titles go last and newer ads win ties. Bare LinkedIn listings (title only) get their track's median listing score instead of losing every tie. On one real day, 161 valid ads (GIS among them) had been capped out while unrelated titles took the slots.

## [0.12.1] - 2026-12-10

Fewer good jobs thrown away by the pre-filter.

### Fixed
- **Eligibility clauses are read, not just matched.** An excluded phrase ("Australian citizenship", "permanent resident"...) no longer rejects an ad when its own clause offers a way in ("Australian Citizenship or rights to work in Australia", "citizen, permanent resident or a valid visa with relevant work rights") or says it is not needed ("citizenship is not required"). Alternatives that are only permanent ("citizen or permanent resident", "visa with permanent work rights", "visa to live and work indefinitely") still reject. The twin-ad bar follows the same rule: an old bar is lifted when the stored text no longer holds the requirement.
- **Years of experience.** Whole numbers only ("150 years of experience" was read as 15) and the employer's own history ("a company with 20 years of experience") is not a requirement.
- **Entry-level titles are not excluded as senior.** "Assistant Project Manager", "Trainee Water Treatment Operator", "Graduate ... Manager" (assistant, trainee, graduate, junior, apprentice, cadet, intern, entry-level before the excluded word) now go on to the track match; director, head, chief, partner and similar stay excluded.
- Ads rejected for a requirement or as a twin are judged again when targets change, like any other rejection (their stored text is reused).

## [0.12.0] - 2026-12-09

Old packages of applications you sent are kept, quiet applications close on their own, and guided is the default way to let an AI work.

### Added
- **`job track <slug> stale [--days 30] [--dry]`**: an application sent more than 30 days ago with no change is recorded as `no-response` (note "automatic"). The daily run does it too, before the follow-up drafts.
- **`job eval <slug> [--json]`**: does the fit score predict interviews? It compares the score of applications that got an interview, offer or hire with those rejected or never answered (AUC, per track). It says "not enough data" until there are 5 positive and 20 negative outcomes.
- **`job settings set agent_mode guided|developer`** to choose the agent mode from your terminal.
- **Truthfulness bank for the writer** (`evals/truth/`): 12 fictional ads with bait (hidden instructions, missing licences, invented figures, visa and salary questions, private data) and `check.py` to test what the writer produced.
- A test keeps the `job mcp` instructions in line with `templates/agent-rules.md`; the rules now cover `ask_person`, `save_answer` and the `browser_*` tools.

### Changed
- **Guided is the default agent mode** for the daily run and for AI apps you register. Before, an unset mode meant developer for the daily run. If none is set, the first daily run says so and saves guided. To let the AI use a shell again: `job settings set agent_mode developer` (or *Profile → Your AI*).
- **`job cleanup` keeps what you may still need.** The documents of applications you sent (and of those with an outcome) and every `interview.md` are no longer deleted; summaries were already kept. Other old packages are cleaned as before.

- CI runs ruff with a small bug-focused rule set (`ruff.toml`): undefined names, unused imports and variables, mutable defaults.

### Security
- `guard.py` catches more hidden text and notes aimed at an AI in ads, and `job facts verify` checks every money and percentage figure.

## [0.11.0] - 2026-12-09

The harness for people who do not program, and for any AI app: the panel is the only screen, `job mcp` gives Claude, Codex, OpenCode, Gemini CLI and Cursor the same tools, and the person signs with a passphrase.

### Added
- **Passphrase signature.** `job passphrase set` (your own terminal) sets the phrase; you sign `go-live` with it in the local panel (*Profile → Approvals*) or with `job sign <slug> <id>` in your terminal. Signatures carry an HMAC with a key kept in your private folder (`~/.config/job-harness`, or `JOB_PRIVATE_DIR`), so a signature cannot be written by hand. Five wrong tries lock signing for 15 minutes. Signatures made before this version keep working: a snapshot of them is taken once, and one added later is not trusted.
- **Panel as the only screen.** A status light in the header (*Working*, *Checking*, *Needs your decision*, *Ready*), each cause with its fix; *Log in to SEEK*; the order of your tracks by drag or keyboard, signed with your passphrase (it warns first when it would pause sending); *Prepare only* / *Apply on its own* (needs a valid go-live and your passphrase); a note when a new version exists (GitHub's public release page, at most every 6 hours, `JOB_UPDATE_CHECK=0` turns it off). `job launcher` puts a double-click shortcut to the panel on the desktop (macOS, Windows, Linux) and `--remove` takes away only what it created.
- **Review tab** (`R`, `#revisar`): your AI's proposals as a field-by-field diff with *Approve* (the file is written by code and an approval is requested, never signed for you) or *Ask for changes*; documents as PDF next to their text, with earlier versions and a diff; comments on any paragraph, which the AI reads; its pending questions as real forms.
- **Profile → Your AI**: pick the app you use and see its support level, what it means for safety, whether `job mcp` is registered there, the command to run and its guide (`docs/apps/`). **Guided or developer**: guided lets the AI use only the job-harness tools; developer also lets it use a shell (asks for your passphrase).
- **`job mcp`**: a stdio MCP server with 18 tools (status, jobs, documents, read-only SQL, gaps, coverage, questions, answers, proposals, approvals, comments...). It cannot sign, change the mode or mark an application as sent. `job mcp register|unregister|status [--app codex|opencode|gemini|cursor]` adds it to those apps; the Claude plugin carries it. `job mcp http` serves the same tools over HTTP on this computer with a token you create in your terminal (`job mcp token`); `--remote` adds a Cloudflare tunnel, read-only unless `--allow-writes`.
- **Own browser for any agent**: `browser_*` tools in `job mcp` drive a Playwright Chrome with your dedicated profile. HTTPS only, LinkedIn read-only, uploads only from your folders, ordinary clicks refuse submit buttons. Only `browser_submit` sends, with the same checks as `job apply` and a one-time permit.
- **`job review <slug> <job key> [--engine claude|codex]`**: the independent review of a tailored application as a fresh read-only session; the answer is saved to `tailored/review-<engine>.md`.
- **`job skills install|status|remove`** links the skills where Codex, OpenCode and Gemini CLI look for them. **AGENTS.md** carries the same rules as CLAUDE.md, both rendered from `templates/agent-rules.md` (`job agents-md`).
- **Daily backups** (`job backup run|list|restore`), first step of every daily run, the last 5 kept in your private folder.
- **Daily cycle with Codex**: `JOB_ENGINE=codex` runs `codex exec` (workspace-write sandbox, read-only in guided mode; never a bypass flag). Unset keeps today's Claude command.
- CI: an `engines` job installs pinned Codex and Claude Code CLIs and checks that both see `job` without a login.

### Changed
- Skills name the `job mcp` tool first and the shell command second.
- Browser profiles live in your private folder (`<private>/browser/<slug>`); the old ones move there on their own, unless Chrome is open with them.

### Security
- **Sending needs a one-time permit**, created by the daily run in your terminal or schedule; an agent shell falls back to dry-run while go-live requires your signature.
- **The go-live seal covers the sending code** (`scripts/gates.py`, `scripts/apply.py`, `apply/apply_seek.js`, `scripts/browser.py`, `apply/harness_browser.js`). **After updating to this version, sign go-live again**: sending stays paused until you do.
- The hook blocks reading or writing your private folder and setting the passphrase from an agent. The panel's signing, mode and order actions only work on the computer itself (not over the LAN or the tunnel).

## [0.10.0] - 2026-12-09

### Added
- **Panel tab *Improve profile* / *Mejorar perfil*** (key `M`, `#mejorar`): per kind (licences, certificates, checks, memberships, tools, knowledge) what you already have but the CV does not say, and what is missing, each with the share of ads, how many require it, how to get it (how, duration, cost, official link opening in a new tab) and example titles; the number of relevant ads, a reminder that nothing goes into the CV until it is true, the checks employers run themselves and, collapsed at the bottom, the phrases the catalogue does not know. `GET /api/gaps?slug=&days=30` computes it only when the tab opens (about 10 s) and keeps the result in memory per candidate, days and day (`?refresh=1` recomputes). Every string from an ad is escaped.
- **`/job-improve <slug>` skill**: the judgment layer on `job gaps`. It says where each "have it" item truthfully fits in the CV, asks (one short list) about things the person probably has but never wrote down, classifies unclassified phrases and proposes a small diff for `reference/catalogue.json`, and writes `candidates/<slug>/improve.md` in the person's language: the top 5 to 10 actions ranked by impact against effort, grouped by kind, quick wins first. Nothing goes into a CV without the person's approval.
- **Catalogue field `"employer_arranged": true`** for what the employer runs when it hires: pre-employment medical, drug and alcohol screen and new items for reference, right to work, qualification and background screening checks. `job gaps` no longer counts them as gaps or quick wins: they appear on one line under *Checks and clearances* ("Arranged by the employer when hiring (nothing to do now)") and, in the JSON, in a top-level `employer_arranged` list.

### Changed
- **`job gaps` answers "how do I improve my profile?" by kind of requirement.** Gaps and quick wins are grouped as licences, certificates, checks and clearances, memberships, tools and knowledge (`--category <cat>` shows one). Each term counts how many ads call it *required* (its sentence or the heading above it says essential, must, mandatory, minimum, necessary...), *desirable* (preferred, advantage, bonus, nice to have...) or just mention it, and the list is ranked by that (per ad: required 1.0, mentioned 0.6, desirable 0.4). Items of the catalogue `reference/catalogue.json` count once per ad through all their aliases (a CV that says CPCWHS1001 covers the White Card) and show how to get them (how, duration, cost); words the catalogue calls generic (reporting, contractor...) are no longer reported. A new *Unclassified phrases* block lists credential-looking phrases seen in 3 or more ads that the catalogue does not know yet ("current HR licence", "Certificate IV in ...", "XYZ ticket"), for `/job-improve` to classify. The Monday report shows one line per category with the top three gaps and their required counts. The JSON keeps `have_it`, `gaps`, `covered`, `ads`, `days`, `track` and `near_misses`; every row gains `id`, `category`, `required`, `desirable`, `mentioned`, `score` and, for catalogue items, `issuer`, `how`, `duration`, `cost_aud`, `url`; new keys `by_category` and `unclassified`.
- New `scripts/catalogue.py` loads the catalogue (a missing file is an empty catalogue; `JOB_CATALOGUE_FILE` points elsewhere).

### Fixed
- **"&" is "and"**: "Certificate IV in Work Health & Safety" now matches the catalogue item written with "and" (and the reverse), in `job coverage` and `job gaps`.
- **Course titles with "and" were cut short** in the unclassified phrases ("diploma in work health" for "...health and safety"), and "drivers' licence" was read as "driver' licence". Discovery now drops obvious noise too ("skin check", "certified employer", "there are several check", "used under licence").
- New catalogue aliases that real ads use (diploma in work health and safety / OHS, "C class driver licence", national and Australian criminal history check, police criminal background check, Cert IV in workplace health and safety) and a marine certificate item (coxswain, near coastal).
- **Keywords matched the start of longer words**: "scala" counted every "scalable" (162 false hits in one real run). Terms now match whole words and phrases (plain endings such as -s or -ing allowed) in `job coverage` and `job gaps`; only catalogue items marked `"stem": true` and the track keywords written as stems in targets.json (hydrolog, cartograph, contaminat, statistic, agent, regulator, survey) still match longer words.

### Security
- **The SEEK script checks the go-live itself.** `apply/apply_seek.js` asks `scripts/apply.py <slug> check` (mode easy/full, a signed and intact go-live, SEEK quota left) before opening the browser and again just before clicking *Submit application*. Running the script by hand with `submit` can no longer skip the checks `job apply` makes; a refusal is reported as `refused` and nothing is opened.
- **Every status change says who made it.** The tracker history records `by`: `panel`, `script` (`job apply`), `agent` (a command run inside Claude Code or Codex) or `terminal`. The panel's history warns when an AI agent marked an application as sent, so a "sent" nobody sent stands out. A hint, not a proof.
- **What the hook stops is visible.** Every block is written to `<data dir>/logs/blocks.jsonl` (git-ignored; only a short excerpt of the command, path or browser action, never a file's content), and the panel shows a *Stopped by the rules* tile when something was blocked in the last 7 days, with the details on hover.

## [0.9.0] - 2026-12-07

### Added
- **Employer size, hiring and sponsor lists for every user, without importing anything.** `reference/employers.json.gz` (about 1 MB, rebuilt with `job employers build`) merges the WGEA 2024-25 public data (8,240 employers with 100 or more staff: headcount in Australia, also per corporate group, external hires and resignations in the year, occupation mix, industry) with the Home Affairs sponsor lists (FOI FA 25/01/01229, FA 23/11/00946, FA 25/05/01968), organisations only: names of individuals and trusts are left out unless WGEA publishes that exact legal name. `job employers check "<company>"` and `job employers stats`. An employer missing from WGEA is shown as *probably small* (every private employer with 100+ staff must report), *government* or *agency*. Sources and CC BY 3.0 AU attribution in `reference/README.md`. `job sponsors` falls back to this file when the person has no local import.
- **Panel:** the *Companies* view and *Visits* show a size chip and the share of external hires, filter by size (small, 100–249, medium, large, government, agency) and by "hires a lot", and *Visits* can sort "small and hiring first". The daily package adds one employer line per job (for the person only, never in documents).
- **LinkedIn size when it is already on screen:** `job employers seen "<company>" --linkedin "51-200"` records the size the form-filler sees while applying (local, git-ignored); no extra pages are opened for it.
- **One filter bar for Companies and Visits (list and map), all combinable:** city (several at once, from the cities in the ads; the map shows all of them and counts the employers it cannot place), tracks, relevance (Top 10/20/30/50, minimum priority), sponsor lists (also possible matches, only the 2025 active list), size (several at once), and under *More filters*: source, minimum score, age of the ad, applied or not yet, industry, hires a lot, favourites, agencies, only with an address and the visit stage. Each option shows how many employers it would leave; active filters are removable chips with *Clear filters*; the filters stay when switching views. Sorting is separate (the former *Sponsors only* sort is now a filter). Companies shows every row with *Show more*.
- **Favourites inside the Companies table:** the separate block above is gone; a favourite's row shows its board counts, follow-ups and note, and favourites without ads appear when the *Favourites* filter is on.
- **The panel in Spanish and English:** an ES/EN switch in the header, every label, tooltip and message translated.
- `job employers build --abn-extract PATH ...` adds state and postcode from the ABN Bulk Extract and fills ABNs for unique active organisation matches on sponsor lists.
- The employer directory reads WGEA’s flexible work policy and non-manager options. **Companies** shows them when available.
- The panel defaults to English and remembers the language selected with **ES/EN**.
- **Shared office addresses:** `reference/places/<city>.json` is used when the person has no verified address of their own, before any map lookup; `job visits <slug> share --city <city>` adds the person's verified addresses (company address only: no notes, contacts or stages) to that file, to be sent as a pull request. Shared addresses older than a year are flagged for re-checking.

## [0.8.0] - 2026-12-04

### Added
- **Favourite companies.** A star on every board card, every row of the *Companies* tab and every employer in *Visits* (list and map pop-up; a favourite's pin gets a gold ring and a ★) keeps the person's own list of employers to apply to or follow closely. *My favourite companies*, at the top of *Companies*, shows each one with its applications on the board (to apply, applied, interviews, offers, follow-ups due), its qualifying ads, a note saved as you type and a link to find a contact; a company can be added by name before it has any ad. The *Favourites* filter narrows the board, the companies table and the Visits list and map to them. `job fav <slug> add|remove|list` does the same in the terminal. Stored in `candidates/<slug>/favorites.json`, matched by whole normalised name like the block list; it changes nothing in the search, the scores or triage.
- **Visits: employers to visit in person.** A *Visits* tab in the panel and `job visits <slug> cities|list|locate|address|coords|set|import`. For a city named in the ads (Perth, Adelaide and 26 other Australian cities), it ranks the employers whose ads qualified in the last 60 days (number of ads, best and average score, the Companies view's priority), filters by track and hides recruitment agencies by default. It shows them on an OpenStreetMap map, one marker per building, coloured by how far the visit got. Each employer records a stage (*to visit*, *visited*, *received*, *not received*, *interview*, *offer*, *not going*) with its history, a note and a contact, in `candidates/<slug>/visits.json`. A funnel counts the visits that reached each stage. Addresses live in `candidates/<slug>/places.json`: `locate` looks names up on Nominatim (free, one request per second, a project User-Agent, matches more than 80 km from the city dropped, stored as approximate; lookups cached in `~/.cache/job-harness/` for 180 days, 14 for no match, `JOB_HARNESS_CACHE_DIR` moves it), `address` geocodes an address the person or Claude typed, `import` loads a researched list. On a phone, *Near me* sorts by distance and *Directions* opens Google Maps.
- `/job-visits <slug> [city]`: Claude fills in missing office addresses from official sources, proposes a route by zone and records what happened at each visit.
- **The panel away from home.** `job panel --set-password` (an interactive terminal only, so an agent cannot set it; scrypt hash, or PBKDF2-SHA256 on a Python without scrypt such as macOS's own 3.9, in `~/.config/job-harness/panel_auth.json`, mode 0600) and `job panel --remote`: the panel, still bound to 127.0.0.1, is served through a free Cloudflare quick tunnel (`cloudflared`, no account) at a new `https://….trycloudflare.com` address on every start. Requests through the tunnel need a login: sessions in memory for 14 days (HttpOnly, Secure, SameSite=Lax cookie), 5 failed logins per address per 15 minutes and 30 per hour overall, the page's token on every POST, and "open folder" refused. Requests on the computer itself work as before. On macOS the computer is kept from idle sleep while it runs. *Log out* in the header ends a phone's session.
- `job doctor` lists `cloudflared` as optional.
- Visits: sort by most relevant, best score, most ads or name; keep only the top 10/20/30/50 in that order, on the list and the map; and show employers only, everything, or recruitment agencies only. More recruiters are recognised (Robert Walters, Airswift, NES Fircroft, PERSOL…), the same list in Companies and Visits.
- Board: Applied, Interview, Offer and Closed have a day selector too (the day each card entered the column; all days by default).

### Fixed
- The daily package's `index.html` escapes every value it prints and links only http(s) ad URLs: an ad URL with a quote in it could inject script into the page. The panel also serves package HTML and SVG files with `Content-Security-Policy: sandbox`, so they cannot run script with the panel's access.

## [0.7.1] - 2026-11-23

### Added
- `job docs build` (and `job lint <slug> cv.json`) warns, without failing the build, when a date sits inside a job's `role` or `org`, or inside a section heading such as `projects_heading`. A date is a month and year ("Mar 2026", "March 2026") or a bare year from 1950 to 2099. Résumé parsers take such a date as the job's date range: with `"org": "100 FOUNTS, Perth WA (freelance until Mar 2026)"` and `"dates": "Mar 2023 – Present"`, Affinda read a one-month job, ignored the real dates, invented two employment gaps of 14 to 15 months and credited every skill from that job with 1 month; Résumé Matcher's date-consistency score fell to 53%. A heading like "Data and AI Projects (Self-Directed Study, 2026)" made the parser split the projects into junk. The warning says to keep dates only in `dates` and, if the role changed during the job, to say so in a bullet or split the entry. The tailor-writer agent and the stage 3 guide say the same.

## [0.7.0] - 2026-11-23

### Added
- CV entries (`experience`, `entrepreneurship`, `projects`, `other_employment`) accept an optional `"type"` ("Part-time", "Full-time", "Casual", "Contract", "Fixed-term", "Volunteer"...). It is printed after the dates on the employer line: `Org, City  |  Mar 2022 - Jun 2024  |  Part-time`. Without `type` nothing changes, so a candidate who would rather not show employment types simply leaves it out. Résumé parsers (Affinda) read "(part-time)" written inside the job title as part of the title and got the employment type wrong, so the type now has its own place, in both the Word and the PDF.
- `job docs build` (and `job lint <slug> cv.json`) warns, without failing the build, when a `role` carries an employment type such as "(part-time)", "(casual)" or "- Contract", and when an education date uses a full month name. The tailor-writer agent and the stage 3 guide now say to put the type in `type`, never in the role.

### Changed
- CV dates use 3-letter months everywhere, in the Word and the PDF: "Expected December 2026" is printed "Expected Dec 2026" and "September 2020 - March 2021" "Sep 2020 - Mar 2021", so education matches the experience dates (a résumé checker penalised the mix). A bare year for a finished degree stays a bare year.

## [0.6.0] - 2026-11-18

### Added
- `job targets check <slug> [--days 30] [--json]`: a read-only linter for `targets.json`, using the same matchers as triage. Errors: a title phrase that an exclusion rejects (it can never let an ad in), duplicate track ids, missing CV or letter files, unknown ids in `priority` or `seek_cvs.json`. Warnings: a phrase an earlier track always takes, a title accepted but always penalised (`off_field`, missing credentials, `deprioritize`), a track with no saved SEEK resumé in easy/full mode. Info: phrases no ad title matched in the period. Exit code 1 on errors.
- `job nearmiss <slug> [--days 14] [--json]`: the ads the pre-filter rejected by a little: one or two years over `max_years_required`, titles that share part of a track phrase (grouped by the words not yet covered, with examples), the exclusion words doing the most work, and location-only rejects. The top lines go into Monday's daily report.
- `targets.json` `"priority": [track ids, highest first]` (and `priority_step`, default 5) sets each track's ranking weight (+10, +5, 0, −5, −10 for five tracks), in place of a `rank_adjust` per track. The order of `tracks` still decides which track takes an ad.
- `ranking.level_adjust` (`{"senior": -5, "lead": -15, "entry": 10}`) changes the seniority points for one person; 0 turns a level off.

### Fixed
- Title exclusions now match simple plurals: "manager" rejects "Project Managers" and "director" rejects "Directors" ("partner" still does not reject "Partnership", "head" not "Header"). `exclude_text` is unchanged.
- `easy_apply` was only set by LinkedIn cards: an ad applied for on SEEK's own form (`apply_route` = quick) now carries it in `jobs.db`, in re-judged ads and in the package, and a later sighting without the flag no longer clears it.

## [0.5.0] - 2026-11-17

### Fixed
- SEEK Quick Apply (`apply/apply_seek.js`): files were put into inputs by position, and SEEK now has a profile-photo input first, so the CV went to the photo and the letter became a resumé. Inputs are found by id (`#resume-fileFile`, `#coverLetter-fileFile`), never one that accepts images; anything unexpected stops the job as `manual-review` without guessing. The "Continue" button carries an invisible U+2060 and is now found. Each upload must show up in SEEK's list (older files share the name), and a screenshot of each step goes to `seek_steps/` in the job folder.
- Years-of-experience answers: a role that only shares one word with the person's profession ("Environmental Health Officer" for an Environmental Engineer) no longer claims the whole career. If the asked work appears in any of the person's CVs, the answer is at least 1 year (never 0, never sent to review); only work found in no CV is left for the person.

### Added
- Triage judges again the ads seen in the last 14 days that were rejected under older targets (`job triage <slug> --rejudge DAYS`, 0 = off): widening a track now reaches ads already in `jobs.db`, once. Hard requirements, twins and blocked employers stay rejected.
- Title phrases: the last word matches as a stem when it has 6+ letters ("cartograph" ~ Cartographer, "hydrolog" ~ Hydrologist) or ends in `*` ("hse*" ~ HSEQ, SHEQ...). Short words stay whole ("node" does not match "Nodes").
- Daily report and notification: when the scripted apply stops because the SEEK session is gone, it is the first line, with how many days in a row (`job apply <slug> login seek` fixes it). Results are kept in `data/<date>/apply.json`.
- `job apply` only tries ads applied for on SEEK's own form; ads whose route is the employer's site stay for the person instead of ending as `manual-review`.
- `job gate request` marks the previous pending request of the same type as superseded, so only one is left to sign.
- `candidates/<slug>/seek_cvs.json` (`{"<track>": "<file saved on SEEK>"}`): one resumé per area is saved once on SEEK; `job apply` selects the track's file and uploads only the tailored letter, so SEEK's default resumé never changes (an upload always becomes the default). A track missing from the file is left for the person.

### Changed
- Panel, Companies: the order is now a **Priority** (0 to 100) that mixes the average score of the company's qualifying ads (half), how many there are (a third, full marks from 5 ads) and the sponsor lists (a fifth; without sponsor data the first two share the weight). Before, the number of ads came first, so an employer with 22 weak ads beat one with 6 strong ones. The table shows Priority, Best, Average and Ads; hover the Priority for the breakdown. Sorts: By priority, Best score, Most ads, Sponsors only.

## [0.4.0] - 2026-11-16

### Added
- `job block <slug> add|remove|list`: employers to skip. Their ads are dropped in triage (`company excluded`, shown in the panel's dropped list) and flagged on pasted links. Names match after removing case, accents, punctuation and legal suffixes ("ACME Pty Ltd" = "Acme"), but only as a whole name ("Rio" does not block "Rio Tinto"). Stored in `blocklist.json`, so no re-signing of `targets`.
- `job gaps <slug> [--days 30] [--track <id>] [--json]`: the skills the relevant ads ask for, counted across all of them and split into **have it, not in the CV** (quick win, add only where it truthfully fits) and **gap** (a course, certificate or project). Near misses count; ads dropped for hard requirements do not. No AI. The daily report shows the top 3 of each on Mondays when there are 10 or more ads.
- `/job-inbox` and `job inbox <slug> query|check|apply|dismiss`: update application statuses from employer replies in Gmail. Claude reads the mailbox with read-only tools and proposes interview, offer, rejected or withdrawn with the email as evidence (date, sender, subject, a short quote); only what you approve is applied, and declined emails are not proposed again. Email text is untrusted data and goes through `guard`.

### Security
- `hooks/gate.py` blocks Gmail write tools (send, draft, label, archive, trash, spam): the harness only reads your mail.

## [0.3.1] - 2026-11-05

### Added
- Panel: a **Profile** tab (key P, `#perfil`) with the candidate's setup at a glance: a checklist of what is ready and what is missing, each missing item with the command that fixes it; the searches per track and the sources they need; the rules that apply (never mentioned, never included, only if a form asks); answers still empty; approvals and their state; setup steps, sending limits, and where the candidate's files and packages are. It reads `GET /api/profile` and never writes. `job profile <slug>` prints the same data as JSON.

## [0.3.0] - 2026-11-05

### Changed
- The agent rule lines that only repeated what Claude itself does not do (captchas, accounts, passwords) are gone from `CLAUDE.md`, `job-start`, `job-daily` and the form-filler. The README, the Spanish README and the landing page now say these steps are left to the person because of Claude's own limits, not a setting of this harness. The source guidelines (no proxies, no evasion) stay.
- The form-filler no longer decides from the job page which kind of form an employer has: it clicks Apply and looks at what loads.

### Added
- How each job is applied for. Triage now reads, with no extra request for SEEK and LinkedIn, whether a job is applied for on the portal itself (SEEK's own form, LinkedIn Easy Apply) or on the employer's site, and the company feeds (Greenhouse, Lever, Ashby, Workable, SmartRecruiters) are known public forms. It is kept in `jobs.db` (`apply_route`, `apply_ats`; older databases get the columns on first use), shown as a tag on board cards and in the detail, and used by the package's "how to apply" line, which until now guessed.
- `job routes <slug> [--refresh]`: counts the board's open jobs by how they are applied for (portal form, public form, account per employer, employer's site, not known), and fills in the ones not known yet. `job routes <slug> --set <key> --url <page>` records where an Apply button really led, naming the system (Greenhouse, Workday...).
- Sources may define `route(job_id)` or `APPLY` (docs/ADDING-A-SOURCE.md).
- The Apply button is now actually clicked before a job is called fillable. The form-filler probes an employer's site (cookie banner declined, then what loads) and records the gate: `open` (a form with nothing in front, filled up to the review page), `login` (left to the person: no sign-in clicks, no passwords, no accounts), `captcha`, or `blocked` (Claude in Chrome not allowed on that site). `job routes <slug> --set <key> --url <page> --gate <gate>` records it with the employer's host, and `--known <url>` answers from an earlier probe so an employer is not probed twice.
- `job routes <slug> --queue`: ready to fill, still to probe, and the logins grouped by portal (one sign-in per portal, then the form-filler goes on for every ad there). `--hosts` lists the sites Claude in Chrome has to be allowed on before a run, because a site refused after the Apply click stops that job half way. Board cards show the gate ("Form ready", "Needs your login", "Captcha: yours", "Site not allowed").
- `job answer <slug> gaps`: the common form questions in `answers.json` that still have no answer. Each one stops a form that asks it; the onboarding now asks for them.
- The daily-run guide tells the agent to list the hosts to allow first, fill the ready jobs, probe the rest and end with the login queue.

## [0.2.3] - 2026-11-04

### Added
- Panel: a badge next to the company name on a board card when the company is on the visa sponsor lists. Green with a check: the same name, or the same name without Pty/Ltd/Group. Amber, dashed, with a question mark: a listed name starts the same, so it may be a look-alike. Hover, click or tap it for the explanation. A *Sponsor lists* filter button keeps only those companies. It is for your eyes only: nothing about it reaches a CV, letter or form.
- Landing page: a short title (46 characters) and description, and Open Graph / X card tags with a 1200x630 preview image, so a shared link looks right.

## [0.2.2] - 2026-11-04

### Added
- Each GitHub Release now attaches the three lite skill zips (tailor, interview prep, ad review), ready to upload to claude.ai without cloning the repository.

### Fixed
- Paste a link: a WA Government ad now shows its agency (for example "Pilbara Ports Authority") instead of "WA Government", read from the ad page's Department field.

## [0.2.1] - 2026-11-04

### Fixed
- Paste a link: WA Government Jobs links failed with an error since the sources refactor (`discover.wagov_page` moved to `sources.wagov.page`). Found by trying real ads, and now covered by a test.

## [0.2.0] - 2026-11-04

### Added
- Pluggable job sources: one module per portal in `scripts/sources/` behind a registry, with a guide for adding a portal or a country ([docs/ADDING-A-SOURCE.md](docs/ADDING-A-SOURCE.md)).
- Public company job feeds on Greenhouse, Lever, Ashby, Workable and SmartRecruiters, and an optional Adzuna source (free key, off until configured). `job doctor` lists the sources.
- Paste a link in the panel (or `job addlink <slug> <url>`): SEEK, LinkedIn, WA Government and any page with a JobPosting, or the pasted text. Scored, tailored and tracked like the rest.
- The panel on your phone: `job panel --lan`, with a fresh token on every request.
- *What leads to interviews* in the Funnel view: interview rates by score band, track and source after 10 answered applications.
- Red flags on each prepared ad (`job flags`): pay below your minimum or the minimum wage, unpaid or commission-only work, upfront fees and scam patterns, hidden employer, reposts. Warnings only.
- Follow-up drafts after 10 days without news (`job followup`), written by the daily run, never sent. The panel shows a *Follow up* badge and the draft.
- A lite pack for Cowork and claude.ai: standalone skills (tailor, interview prep, ad review). Build the zips with `python3 scripts/build_lite.py`.
- Contributing guide, code of conduct, security policy, issue and pull request templates, a release workflow and a landing page for GitHub Pages.

### Changed
- The README diagram is a Mermaid flowchart with the cross-platform scheduler and the new pieces.

### Fixed
- SEEK job details: `www.seek.com.au/graphql` now answers 308, which urllib does not follow on a POST, so ad descriptions and closing dates came back empty. It now calls `au.seek.com/graphql`.

## [0.1.1] - 2026-11-03

### Added
- Panel: drop a job from its card (key `X`), with an Undo; a *Dropped by you* list with Restore.
- Panel: *Top picks (all days)* and the best score on the *To apply* tile.

## [0.1.0] - 2026-11-03

First public release, installable as a Claude Code plugin (`/plugin marketplace add 100FOUNTS/job-harness`, then `/plugin install job-harness@100founts`).

### Added
- Plugin packaging: manifests, safety hooks that load with the plugin, a data folder outside the plugin (`~/job-harness-data` or `JOB_DATA_DIR`) so updates never touch it, and a `job-start` skill that carries the working rules.
- Panel v2: a local board with every application, why each ad fits or was dropped, today's package with a selector for earlier days, the English interface and a floating *Buy me a coffee* button.
- WA Government Jobs as a third source next to SEEK and LinkedIn.
- Visa sponsor lists (`job sponsors`), shown only to the person in the package and the panel, never in a CV, letter or form.
- A better job filter: tolerant title phrases ("web developer" also finds "Web/UI Developer"), generic titles read from the ad on a budget, a *Maybe worth a look* list, learning from rescued ads and per-track priority.
- Cross-platform runtime: macOS, Windows and Linux, one-command setup (`job setup`), a Poppler-free PDF reader, UTF-8 everywhere, and a scheduler for each system (LaunchAgent, Task Scheduler, systemd user timer or cron).
- Docs for non-technical users (getting started, glossary, troubleshooting), a Spanish quick guide, a sample package and the daily-run architecture diagram.
- Continuous integration on macOS, Windows and Linux.

### Changed
- Panel: PDF text is cached on disk, so a large board loads in under a second.
- A different specialisation after " - " in a title is treated as a different role when removing duplicates.

### Fixed
- The sign-in hint under the plugin reads `! job sign ...` (the `bin/job` path only exists in a clone).

## Before 0.1.0
Initial public commit: discovery from SEEK and LinkedIn, triage, ranking, sealed approvals, the document builders and linters, and the optional SEEK Quick Apply mode.
