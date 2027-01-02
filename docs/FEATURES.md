# Features in detail

The [README](../README.md) gives the short version. This page has the details of each feature. En español: [docs/es/FUNCIONES.md](es/FUNCIONES.md).

- [The daily run](#the-daily-run)
- [Finding jobs](#finding-jobs)
- [Ranking and filters](#ranking-and-filters)
- [After you apply](#after-you-apply)
- [Improving your profile](#improving-your-profile)
- [Employers and visits](#employers-and-visits)
- [The panel](#the-panel)
- [Your AI and its mode](#your-ai-and-its-mode)
- [Backups, launcher and updates](#backups-launcher-and-updates)

## The daily run
Every day, at the hour you choose, the harness:
1. **discovers** new jobs from your saved searches on SEEK (search JSON), LinkedIn (public guest pages), WA Government Jobs, ACT Government Jobs (RSS), Careers Vic, Queensland SmartJobs, I WORK FOR SA, NT Government Jobs, APSJobs, EthicalJobs and Gumtree Jobs (optional, written permission required). It uses no browser, no login and no AI.
   For NT, add `{"platform":"ntgov","keywords":"officer","location":"Darwin"}` to `searches`. Location is optional. Discovery reads the objective and public job details and skips attachments. Check the ad for an eRecruit sign-in, an agency email or a program page.
2. **filters** them by your rules: target titles, seniority, years asked, citizenship or clearance requirements and location. Titles match with small variations ("web developer" also finds "Web/UI Developer"). When a title is too generic, it reads the ad and keeps it if it names your core skills.
3. **ranks** them by **fit** (your keywords found in the ad) plus **odds** (title level, years asked, fields you are not in, credentials or licences you lack, preferred places). You can move a whole track, or some titles, down or up.
4. **prepares** up to 15 jobs: a CV and cover letter for each (docx and PDF), checked for invented figures and rule breaks.
   **Adapted documents (optional).** Turn it on in the panel (Profile → Application settings) or with `job state <slug> tailor on`. A writer then adapts the CV and letter of every prepared job to its ad, and a separate reviewer corrects the draft. Roles, dates, employers, education and figures cannot change. Anything with a name of its own (a program, a standard, a method) is named only when the ad asks for it or it belongs to that kind of role, and a draft that fails the checks keeps the general documents. Only adapted jobs are sent on their own, with that job's CV. It uses your own Claude or Codex plan (`JOB_TAILOR_MAX`, default 15 jobs a day; `JOB_TAILOR_MODEL`). List what you did, used or know in `candidates/<slug>/experience.json`.
5. writes a **daily package** (`~/job-packages/<slug>/<date>/`, or `JOB_PACKAGE_DIR`). It has a summary per job: what it is, why it fits, the odds, what to watch and how to apply ([see a sample](sample-package.md)).

The run then marks quiet applications as no-response, writes follow-up drafts and cleans old packages:
- **Cleanup** removes the documents of jobs you did not apply to after 15 days.
- **What it keeps:** summaries, the folders of applications you sent (or that have an outcome) and every `interview.md`.

Ads it dropped stay visible in the panel, with the reason. The best near misses of the week are listed under *Maybe worth a look*, and rescuing one teaches the filter a new title.

### CV layouts

Set `"layout": "compact"` at the top level of the candidate’s `docs/cv_<track>.json` or in `tailored/cv.json` for one application. Rebuild the CV to apply it to both DOCX and PDF.

- `classic` keeps the original layout and is the default when you omit the field.
- `compact` uses narrower margins, tighter spacing and inline skill groups to aim for one or two pages.
- `technical` puts Key Skills above the summary and enlarges the bullets for experience and projects.

All three use one column and keep the same content, checks and three-page limit. Other values fail the build. The cover letter stays the same.

## Finding jobs

### Shared search plan

Add an optional `search_plan` at the top level of `targets.json` to reuse the same terms and areas across platforms.

```json
{
  "search_plan": {
    "window_days": 3,
    "locations": [
      {"id": "wa", "seek": "Western Australia WA", "linkedin": "Western Australia, Australia"},
      {"id": "sa", "seek": "Adelaide SA", "linkedin": "Adelaide, South Australia, Australia"}
    ],
    "terms": [
      {"keywords": "environmental", "track": "environmental", "max_pages": 3},
      {"keywords": "gis", "track": "gis"}
    ],
    "platforms": ["seek", "linkedin", "wagov"]
  }
}
```

Keep the named track IDs in `tracks`. A location can have an optional `id` label and a string for each platform that should search there. A term can add `"locations": ["wa"]` (location ids) to run only there, which keeps small areas from using a results page in every city. Mark the terms that matter most with `"first": true`: they run in the first place, then in the second, and only then the other terms in the same order of places. WA Government Jobs searches once per term because it has no location input. The plan combines identical platform, keyword and location queries and uses the largest page cap. Existing track-level `searches` run alongside the plan and can be omitted on any track.

Discovery tries all first pages before reading later pages. SEEK and LinkedIn continue when the previous page had at least 20 or 10 distinct ads respectively, including at least five that the existing known-ad filter would keep and that did not appear on an earlier page of that search. `max_pages` defaults to 2 and accepts 1–5. WA Government Jobs uses the cap and stops at a short page. The SEEK browser method allows 35 results pages and 60 ad pages per person per day. Searches beyond the first-page budget rotate across days, and extra pages that exceed the budget appear as deferred. The daily report gives the page count for each search.

`window_days` accepts 1–14 and overrides the discovery date window for plan searches. SEEK rounds up to its next supported window and LinkedIn uses the exact window. When omitted, discovery uses its usual `max_age_days` value. Shortlist expiry still uses `max_age_days`.

### Other ways to find jobs

- **Indeed and Jora Australia browser reads (optional).** In `candidates/<slug>/methods.json`, set `{"indeed":{"read":"browser"},"jora":{"read":"browser"}}` to enable both, or include just the board you choose. Add searches with `platform`, `keywords` and `location` to `targets.json`. Email alerts are the default and stay available with browser reads. Jora ad pages are read inside the daily allowance; Indeed is discovery only (title, employer, place and date), because Indeed shows an ad's text only after a click, which the helper never does, so open an Indeed ad from the report to read it. A listing Indeed repeats on a page is read once. Review each board’s terms and `robots.txt` before enabling it, as they may restrict automated reading.
- Each board uses a temporary signed-out Chrome profile and allows **8 results pages and 15 ad pages per person per local day**, with 6–10 seconds between reads in a run. The first HTTP 403 or 429, challenge, CAPTCHA or sign-in wall stops that board for everyone using the same local harness data until the next local day. `job doctor <slug>` checks the local browser tools and reports the allowance and any stop for enabled boards.
- **Saved searches and alerts.** `job session <slug> alerts --file <dump.json>` compares a local SEEK or LinkedIn capture with `targets.json` by keyword and location. Add `--json` for the site's visible filters and a merge patch for the existing targets proposal. Review the additions before applying them. If a target search has no alert, the report suggests setting up email delivery. The person creates or changes the alert on the site.
- **Source suggestions.** `job sources-suggest <slug>` previews searches without saving them. An employer URL such as `https://apply.workable.com/acme/` in a track’s `employers` identifies a public Workable ATS account. Only matching search configurations are skipped. Indeed, Jora and Jobs by Workable MCP are external connectors with no search entry.
- **I WORK FOR SA**. South Australian government jobs. Search the public board locally by keywords and optional location (`{"platform": "sagov", "keywords": "engineer", "location": "Adelaide"}`).
- **APSJobs (Australian Public Service).** Add `{"platform":"apsjobs","keywords":"data","state":["VIC"],"classification":["APS Level 6"],"max_pages":2}` to your saved searches. Each page has up to 15 vacancies and the default limit is two pages. You can also filter by `department` and order by `sortBy`. Use APSJobs option values and arrays for state, classification and department. Apply on the agency’s recruitment site. APSJobs pauses new vacancies from 17 December 2026 to 4 January 2027, so empty results are normal then.
- **EthicalJobs** For personal use, review §9 of the terms before enabling this source. It restricts copying and distribution. Button ads lead to employer sites. Email ads use a manual form with reCAPTCHA v3 and may require a CV. `{"platform":"ethicaljobs","keywords":"officer","locations":["Adelaide",10],"max_pages":2}`
- **Gumtree Jobs Australia (optional).** `robots.txt` allows public search and detail pages, but Gumtree's terms prohibit scraping without written permission. You decide whether to enable this source. With permission, add `{"platform":"gumtree","keywords":"kitchen hand","location":"perth","max_pages":2}`. Perth has a built-in ID (3008303). For another city, use its URL slug and set `location_id` to the digits after the `l` in `c9302l…`, before any radius suffix starting with `r`. Omit both location fields for a nationwide search. The reader defaults to one page, waits three seconds between requests and stops on a challenge. Featured ads are skipped because paid placements can fall outside the requested area (the Perth fixture includes a promoted job in Victoria). This can also omit local promotions. Reading needs no login. Send messages or applications yourself through your Gumtree account.

In claude.ai → Settings → Connectors, connect Indeed, Jora or Jobs by Workable. The assistant searches with your tracks. The harness never calls these connectors. After discovery and before triage, pass one platform’s JSON list to `import_jobs(slug, platform, jobs)` or run `job import ana --platform indeed --file results.json`. Choose `indeed`, `jora` or `workable`. Use `--file -` for stdin. Each ad needs an ID, title and web link.
- **Job alerts by email.** The agent-driven daily run can read two days of alerts through your own read-only Gmail connector and pass them to `import_alert_email`. You can import exports with `job alerts <slug> ingest --file alerts.mbox` (also `.eml` or `--dir <folder>`). The daily report counts jobs by board. When a full ad is unavailable, open it from the report or panel and run `job alerts <slug> describe <key> --file ad.txt` before triage. Run `job alerts <slug> suggest` for boards in your targets that have no imported alerts.
- **Your Jobs by Workable account.** `/job-improve` compares the connector’s profile snapshot with your master CVs using `workable_profile_review` or `job workable <slug> profile --file <profile.json>`. Approve the exact text before the assistant edits the profile through the connector. `/job-inbox` uses `workable_applications_review` or `job workable <slug> applications --file <applications.json> --json` to propose tracker status changes and additions. Approved status changes go through `job inbox apply` with Workable connector evidence. Each review accepts up to 200,000 UTF-8 bytes of JSON.
- **More sources, no scraping.** Follow single employers through their public job feeds on Greenhouse, Lever, Ashby, Workable, SmartRecruiters, PageUp or Dayforce, with an entry like `{"platform": "lever", "company": "acme", "location": "Perth"}` in `targets.json`. For PageUp, use the employer’s portal, for example `{"platform": "pageup", "client": "513", "portal": "cw", "lang": "en", "keywords": "research fellow", "company": "Monash University"}`. You can also add Adzuna with a free key (`JOB_ADZUNA_APP_ID` / `JOB_ADZUNA_APP_KEY`). `job doctor` lists the sources. A new portal or country is one small module: [ADDING-A-SOURCE.md](ADDING-A-SOURCE.md).
- **Australian employer boards.** Run `job ats-boards --niche gis` and paste a search into a track’s `searches` in `targets.json`. The [catalogue](../reference/README.md#ats_boardsjson) records Australian locations seen in public API responses on 16 December 2026. Searches cover the whole board. The five APIs showed no boards for major water and engineering consultancies such as GHD, Aurecon, Arup, WSP, Jacobs, Stantec and AECOM. Most use Workday, PageUp or their own sites. Try those portals or set up alerts.
- **Dayforce Job Feeds.** Add `{"platform": "dayforce", "client": "sydneywater", "keywords": "graduate", "company": "Sydney Water"}` to `targets.json`. Dayforce documents this employer feed as public. The www and regional hosts publish `Disallow: /` in `robots.txt` and the terms allow personal use at a human pace. Enable it per employer if you choose to use the [documented API exception](ADDING-A-SOURCE.md#rules-these-are-not-optional).
- **Paste a link.** Found an ad yourself? Paste its link in the panel, or its text when the page can't be read, or run `job addlink <slug> <url>`. It is scored, gets a CV and cover letter and lands in *To apply*. If your rules would have dropped it, you are told why.

### Working Holiday in Australia

Replace `ana` with your candidate slug. Preview the diff first, then apply it if it looks right.

```sh
job track-preset ana working-holiday --dry-run
job track-preset ana working-holiday --apply
```

This appends one track to `targets.json`. An existing `working-holiday` track stays untouched. Check the CV and letter paths copied from the primary track (or the first track) and review the documents for fit. A change invalidates existing targets and go-live seals.

SEEK searches Australia for farm hands, fruit picking and packing, harvest work, kitchen hands, baristas, bartenders, waitstaff, housekeeping, cleaning, labouring, warehouse work, retail assistants and hospitality all-rounders. LinkedIn covers tour guides and hostel staff. Casual and temporary work are preferences, not hard filters. Narrow `where` (SEEK) or `location` (LinkedIn) as needed. Existing location and experience rules still apply.

The triage note flags the usual six-month limit per employer and possible exceptions. Check the activity and postcode yourself for the 88 days of regional specified work. The preset does not calculate eligibility or add work-rights information to application documents.

You can enable Gumtree Jobs with written permission and import Indeed and Jora ads from their official connectors or email alerts. With your signed risk approval, the harness can prepare an Indeed Apply application up to review for you to send in Chrome. Backpacker Job Board uses email alerts only because it shows an anti-bot check.

## Indeed Apply

Indeed ads marked **Apply with Indeed** or **Easily apply** use the portal application route. Employer-site buttons keep the external route. In **Profile → Access methods**, the person can enable Indeed Apply by signing `riesgo-indeed-indeed-apply`. The method starts disabled because Indeed restricts automated use and the account may be restricted.

In a local job MCP session with Chrome signed in, `browser_prepare_indeed` opens the selected result from the Indeed search page and switches to its Smart Apply tab. It uses the tracked tailored CV PDF and approved answers. If Indeed requires sign-in, an email code or a bot check, the person takes over. Missing required answers appear in the panel. At review, the panel shows **Ready to submit in Indeed**. Review and send in Chrome while the local MCP session remains open.

The browser capture covered the resume screen. Contact, employer questions and review use generic labels and standard HTML controls and have been tested offline with synthetic forms. Their live layouts, native form navigation and draft persistence after Chrome closes are unverified. An unrecognised step is left for the person.

## Ranking and filters
- **Fixed-term eligibility.** If an ad pairs a citizenship or permanent residency requirement with an explicit opening for temporary visa holders in fixed-term roles, it can pass triage. The shortlist, package summary and panel show a private note, and the ad loses 10 ranking points. The note is for your review only.
- **Experience above your maximum.** If the title matches a track, a minimum above your configured maximum costs 3 points per extra year (up to 15) and appears in the score breakdown. Triage still drops a role asking for at least twice your maximum.
- **Checking your filters.** `job targets check <slug>` lints `targets.json`. It reports:
  - phrases an exclusion makes useless;
  - phrases an earlier track always takes;
  - titles you accept but always penalise;
  - missing CV files;
  - phrases no recent ad matched.

  `job nearmiss <slug>` lists ads the pre-filter nearly kept and the exclusions that do the most work. The top lines appear in Monday's report.
- **Priority as a list.** In `targets.json`, `"priority": ["ai", "data", "software"]` (highest first) sets each track's weight in the ranking, instead of a `rank_adjust` per track. Each step is worth +5 by default (`priority_step`). The order of `tracks` still decides which track takes an ad. `ranking.level_adjust` (`{"senior": -5, "lead": -15}`) changes the seniority points for one person; 0 turns one off.
- **Red flags.** Each prepared ad is checked (`job flags`) for:
  - pay below your minimum or the legal minimum wage;
  - unpaid trials and commission-only work;
  - upfront fees and other scam patterns;
  - a hidden employer;
  - constant reposts.

  These are warnings only: nothing is dropped or re-ranked.
- **Companies to skip.** `job block <slug> add "Acme" --note "why"` drops that employer's ads in triage. They show in the panel's dropped list as `company excluded`. `remove` and `list` manage the list.
  - The whole name must match, ignoring case, "Pty Ltd", "Inc", "The" and punctuation.
  - It is not a sealed approval, so it needs no re-signing.

## After you apply
- **Follow-ups.** An application with no news for 10 days gets a short, polite follow-up draft in its folder (`job followup`). It is never sent for you.
- **No response.** After 30 days with no news, `job track <slug> stale` records the application as no-response. The daily run does this for you; `--dry` only lists them. A later reply can still move it to interview or offer.
- **Replies in your mailbox.** `/job-inbox <slug>` reads employer replies in your Gmail through a read-only connector and proposes status changes. Nothing changes until you approve.
- **What leads to interviews.** After 10 applications with an answer, the panel's *Funnel* shows interview rates by score band, track and source. When something stands out, it adds one plain suggestion.
- **Does the score predict interviews?** `job eval <slug>` answers this (AUC, overall and per track). It needs 5 interviews and 20 rejections or silences. Your targets never change by themselves.
- **Interview prep.** `/job-interview <slug> <key>` builds a prep pack: likely questions, STAR answers from your real history, questions to ask. It can also run a mock interview.

## Improving your profile

`job session <slug> profile --file <dump.json> [--json]` compares a local SEEK or LinkedIn capture with the primary master CV. It reports missing sections, roles, education, skills and date differences when visible. The report keeps headline and summary presence and visible account flags without retaining contact details. An Indeed capture can report a logged-out session.

Chrome capture is off by default. In **Profile → Access methods**, each platform's read-only profile and alerts share a personal `riesgo-<platform>-session` approval. Automated access carries an account risk on SEEK, LinkedIn and Indeed. Once the person signs, the assistant can capture the requested page in their own Chrome and save a cleaned JSON file in their private candidate folder. The CLI compares that file offline. See the [capture procedure](../.claude/skills/job-improve/SKILL.md#optional-profile-and-alert-comparison-in-chrome).
- **What the market asks for.** `job gaps <slug>` reads the last 30 days of relevant ads (shortlisted, tracked and near misses) and adds up what they ask for that your CV lacks.
  - **Kinds:** licences, certificates, checks and clearances, memberships, tools and software, and knowledge.
  - **Have it:** you have it but the CV does not say so. Add it where true.
  - **Gap:** something to consider getting, like a course, licence or project.
  - **For each one:** how many ads ask for it, how many *require* it, and how to get it (how, duration, indicative cost, official link). The details come from the catalogue `reference/catalogue.json`.
  - **Employer checks:** pre-employment medicals, drug and alcohol screens and reference checks are run by the employer when hiring. They get one line, not a to-do.
  - **Unknown phrases:** phrases that look like credentials but are not in the catalogue are listed at the bottom.
  - **Not keyword stuffing:** nothing goes into the CV until it is true.
- **Panel and plan.** The panel's *Improve profile* tab shows the same data. `/job-improve <slug>` has Claude turn it into a ranked plan (`improve.md`), ask about things you have but never wrote down, and propose catalogue additions. On Mondays the daily report shows the top three of each kind.

## Career direction (ikigai)

`job ikigai <slug>` offers an optional local interview prompt, a printable ikigai
and anti-diagram, and a report comparing suggested roles with stored filter verdicts.
You can bring proposed title phrases to the panel for review. [Career direction guide](IKIGAI.md)

## Employers and visits
- **Data freshness.** `job doctor` warns separately when active or accredited sponsor lists are over 18 months old or WGEA data is over 24 months old. It checks the latest date for each list in the directory and any local import.
- **Sponsorship in ads.** `job sponsor-history <slug>` summarises ads with descriptions by employer. Questions do not count as offers. A tie between positive and negative ads gives `mixed`. Values of `--min-ads` below 3 are raised to 3 with a notice.
- **Published contacts.** `job contacts <slug>` links names to contact details only when the ad explicitly pairs them. `job reachout <slug> --job <key>` drafts an enquiry without sending it, signs with the master CV name and warns if it differs from intake. It blocks references to visas, residency and work rights. The default is 5 drafts per rolling 7 days. Set 1–20 with `job state <slug> limits --reachout-per-week N`.
- **Your LinkedIn network.** In LinkedIn, go to *Settings → Data privacy → Get a copy of your data → Connections*. Import `Connections.csv` with `job network <slug> import --file Connections.csv`. Re-importing replaces the local copy. `job network <slug> employers` finds connections at companies in your tracker and shortlist. Matches also appear in `job contacts <slug>` for shortlisted employers and in the ad tab of the local panel. Use `job reachout <slug> --job <key> --to-connection "First Last"` for an unsent LinkedIn draft subject to the same checks and limits. The imported data stays local and out of CVs and cover letters.
- **Favourite companies.** Star an employer to keep your own list of companies to apply to or follow closely. You can star it on a board card, in the *Companies* tab or in *Visits* (in the list or the map pop-up, where its pin gets a ★). You can also type its name there, even if it has no ads yet.
  - **What each one shows:** what you have with it on the board (to apply, applied, interviews), a note, and a link to find a contact.
  - **Filter:** *Favourites* narrows the board, the companies table and the Visits map to them.
  - **Terminal:** `job fav <slug> add|remove|list` does the same.
  - **No effect on search:** favourites change nothing in the search or the scores.
- **Employer directory.** Companies and Visits show reported headcount, external hires as a share of staff and matches on historical visa sponsor lists. *Probably small* means no WGEA match was found; a trading name or a gap in coverage can also explain a miss. See [sources and attribution](../reference/README.md).
- **Filters.** Companies and Visits share one filter bar. Combine filters such as city, size and sponsor list, and open **More filters** for options such as industry, favourites and visit stage.
- **Visit employers in person.** The *Visits* tab ranks the employers whose ads qualified in a city, by number of ads and best score. That covers Perth, Adelaide or any city named in your ads.
  - **Map:** it puts them on an OpenStreetMap map (free).
  - **Marking a visit:** *visited*, *someone received me* or *nobody did*, *interview*, *offer*, with a note and a contact. A funnel counts how far your visits got.
  - **Addresses:** `job visits <slug> locate` gives approximate ones from OpenStreetMap. You or Claude can also type them in; `/job-visits <slug> <city>` looks up official addresses and proposes a route.
  - **Shared addresses:** `job visits <slug> share --city <city>` adds verified company addresses to a shared file that holds company addresses only.
  - **On the phone:** *Near me* sorts them by distance.

## The panel
`job panel` opens a local board at `http://127.0.0.1:8765`, reachable only from your computer.
- **Status.** The header shows whether the harness is working, checking, ready, or waiting for a decision. Pending approvals and questions open from the header.
- **Application settings.** In **Profile → Application settings** you can:
  - log in to SEEK;
  - reorder tracks;
  - switch between **Prepare only** and **Apply on its own**.

  Saving the track order needs your signing passphrase. If it changes a file sealed by a valid go-live, you can renew and sign that approval in the same step. **Apply on its own** needs a valid go-live approval and your passphrase.
- **Review (`R`).** This tab is where you decide on what your AI proposes.
  - **Questions:** what the daily run could not answer, and what your AI asked with `ask_person`. They appear as forms with a choice or free text. Your answer is saved as `person via panel` with its date, and the question leaves the list.
  - **Proposals:** changes to your profile details or target tracks open as a field-by-field diff. CV proposals open as a section-by-section diff against your master CV.
    - **Approve** on an intake or targets proposal writes the change through code and asks for the matching approval. The panel never signs for you: you sign with your passphrase in Profile → Approvals. If a valid go-live seals that file, you are told that sending pauses until you sign it again.
    - **Approve** on a CV proposal only marks it accepted and tells your AI. Building the documents stays with the harness.
    - **Ask for changes** needs a comment.
  - **Documents:** master and tailored CVs and letters open as a PDF next to their text. A version picker appears when earlier copies exist, with the changes against the previous version. Click a paragraph, or select words in it, to leave a comment. Comments are saved in `comments.json`, and your AI reads them with `read_comments`.
- **On trusted Wi-Fi.** Connect the phone and computer to the same network. Run `job panel --lan` on the computer and open the full printed link, including `?t=…`, in the phone’s browser. Keep it private. HTTP is unencrypted and anyone on the network with the link can view and edit the board. Press Ctrl+C on the computer to stop access.
- **Away from home.** Install `cloudflared` on the computer (`brew install cloudflared` on macOS, no Cloudflare account required). Set a password once in your own terminal with `job panel --set-password`. Run `job panel --remote`, open the printed `https://….trycloudflare.com` link on your phone and enter that password. Press Ctrl+C to close the tunnel. The separate `job mcp http --remote` command publishes an MCP endpoint for AI clients, not the panel.
  - **Limits:** logins are limited to 5 failures per 15 minutes, and sessions last 14 days.
  - **Your computer** must stay on, awake and online. The address changes every time you start it.
  - **Who can see it:** anyone with the address and the password sees your whole board.
  - **Nothing is hosted anywhere:** the data never leaves your computer except to your own browser.
  - **What works from the phone:** comments, change requests and answers. Approving a proposal and switching modes only work on the computer itself.
- **Language.** The panel starts in English. **ES/EN** in the header switches it and remembers your choice.

## Your AI and its mode
- **Pick your app.** *Profile → Your AI* lets you pick the app you use: Claude Desktop, Claude Code, Codex app or CLI, OpenCode, Gemini CLI, Cursor or other.
- **What it shows:**
  - the app's support level (Full, Compatible, Unguarded) and what that means for safety, in plain words;
  - whether `job mcp` is registered and signed in there;
  - the command to run (`job mcp register --app <app>`). The panel shows it; it does not run it;
  - that app's guide.
- **Guided or developer.**
  - **Guided**, the default, lets the AI use only the job-harness tools.
  - **Developer** also lets it use a shell and edit files. The signature, limits and truth checks still hold.
  - **Switching:** both can only be set on the computer itself, and developer asks for your passphrase. From your terminal: `job settings set agent_mode developer`.
- `GET /api/contract` names the panel contract (`job-harness.panel/v1`) and its capabilities.

## Backups, launcher and updates
- **Backups.** The agent-driven daily runner backs up the candidates folder before writing its daily log.
  - **Commands:** `job backup` makes a snapshot on demand, `job backup list` shows the saved archives, and `job backup restore NAME --to DIR` recovers one into a new folder outside the candidates folder.
  - **Where:** the last five changed snapshots are kept in `~/.config/job-harness/backups`. Set `JOB_BACKUP_DIR` to move them somewhere outside the repository and the data folder.
  - **What they hold:** `jobs.db` is included; browser profiles and Python caches are not.
- **Browser profiles.** Playwright profiles live in `~/.config/job-harness/browser/<slug>`. If a legacy profile is locked and the move is deferred, close Chrome.
- **Launcher.** `job launcher` creates a double-click shortcut for the local panel; `job launcher --remove` removes it.
- **Updates.** The panel checks GitHub's public release at most every six hours and shows the update command when a newer release exists. `JOB_UPDATE_CHECK=0` turns the check off.

## Victorian and Queensland government searches

Add a search with `"platform": "jobtools"` and `"board": "vic"` for Careers Vic or `"board": "qld"` for Queensland SmartJobs. Optional `keywords` goes to the portal, `location` filters locally and `pages` caps requests (default 2).
