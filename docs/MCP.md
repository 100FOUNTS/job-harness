# Job harness over MCP

The `job mcp` server connects an AI app to the local job harness using newline-delimited JSON-RPC over stdio. It supports MCP versions `2025-06-18`, `2025-03-26` and `2024-11-05`. The app launches the server when needed. Start `job panel` to review questions, proposals and approvals at `http://127.0.0.1:8765/`.

## Registration

Claude Code and compatible Claude plugin hosts get the server through the job-harness plugin. For a clone, preview and register the server from a terminal.

```sh
job mcp register --dry
job mcp register
job mcp status
job mcp unregister
```

Use `--app claude-code|codex|opencode|gemini|cursor` to select a client. Registration checks for the app's configuration directory or command on your PATH.

| Client | Registration |
| --- | --- |
| Claude Code | Uses `claude mcp add --scope user` when the CLI is on PATH. The dry run prints the command. |
| Claude Desktop | Use the plugin where supported. For a manual stdio connection, point the desktop client's MCP configuration at the same absolute Python executable and `scripts/mcp_server.py`. |
| Codex app and CLI | Adds a marked block to `$CODEX_HOME/config.toml` or `~/.codex/config.toml`. An existing user-managed `job` entry is preserved. |
| OpenCode | Adds `mcp.job` in `$XDG_CONFIG_HOME/opencode/opencode.json` or `~/.config/opencode/opencode.json`. |
| Gemini CLI | Adds `mcpServers.job` in `~/.gemini/settings.json`. |
| Cursor | Adds `mcpServers.job` in `~/.cursor/mcp.json`. |

Before a file change, registration backs up the existing config and retains five backups per file. Unregistration uses the managed marker in Codex and the registration record in the harness's private folder for JSON configs. Edited or foreign JSON entries are preserved. Status checks Claude and Codex sign-in through their official CLIs. The client you choose receives the candidate information you share through its MCP session.

## Supported engine versions

The `engines` CI job pins Codex CLI 0.169.0 (`@openai/codex`) and Claude Code 2.1.337
(`@anthropic-ai/claude-code`) in `.github/workflows/ci.yml`. It registers Codex through
`scripts/mcp_register.py` and Claude Code through `claude mcp add --scope user`. Each
CLI's `mcp list` must show `job` in a fresh temporary home. Claude Code can list the
entry while skipping its health check for an untrusted folder.

The stdlib test client exercises the candidate workflow separately over MCP stdio.
It checks questions, answers, intake proposals, pending go-live approvals and
refusal to mark a submission. These checks require no login, credentials or model calls.

With the CLIs on your PATH, run both registration checks and the shared scenario locally.

```sh
JOB_LIVE_ENGINE_TESTS=1 python3 -m unittest tests.test_engine_scenario -v
```

## Guided and developer modes

The MCP server and daily runner read `agent_mode` from the harness data directory's `settings.json` and default to guided. To opt in to developer mode, run `job settings set agent_mode developer` locally or use Profile → Your AI in the panel, which asks for your passphrase. In guided mode, registration sets OpenCode's Bash and edit permissions to deny when the owner has no permission configuration. Codex, Claude, Gemini and Cursor use their own tool and sandbox settings. In developer mode, registration leaves those tools available according to the client's settings and removes the OpenCode denial it previously added if the owner has left it intact. Both modes offer the same MCP tools. The person signs approvals in the panel.

## Tools

Call `status` first. It lists candidate slugs when called without arguments. Every other tool uses the selected candidate's `slug`. Results are compact JSON inside MCP text content.

| Tool | Result or action |
| --- | --- |
| `status` | Candidate context, next action, modes, pending counts and panel address. |
| `import_jobs` | Write official Indeed, Jora or Workable results to today’s discovery file before triage. |
| `import_alert_email` | Import one supplied RFC822 job-alert email (up to 512,000 UTF-8 bytes) into discovery. Reads the supplied text only and writes the import locally. |
| `workable_profile_review` | Read-only comparison of Jobs by Workable profile JSON (up to 200,000 UTF-8 bytes) with the master CVs. Returns proposals only. Ask the person to approve the exact text before editing through the connector. |
| `workable_applications_review` | Read-only comparison of Jobs by Workable applications JSON (up to 200,000 UTF-8 bytes) with the tracker. Returns proposals only. Show them to the person and apply changes only after explicit approval. |
| `list_jobs` | Tracker records with an optional status and limit. |
| `get_job` | Saved ad, tracker record and package file paths. |
| `read_file` | UTF-8 text within the candidate folder, up to 200 KB. |
| `db_query` | One read-only SELECT or WITH query against jobs.db, up to 200 rows with a one-second query budget. |
| `gaps` | Profile gaps from relevant ads, optionally filtered by category. |
| `coverage` | Compare a saved ad with the prepared CV or target track CV. |
| `pending_questions` | Questions waiting for the person. |
| `approvals` | Approval records with current seal results. |
| `read_comments` | Panel comments, optionally filtered by exact target. |
| `save_answer` | Save a person-approved answer with a dated source and clear its matching pending question. Optional `covers` entries add matching phrases. |
| `ask_person` | Add a panel question with its reason and optional choices. |
| `add_document` | Copy a person-provided document of up to 20 MB into the candidate inbox. Duplicate names receive a suffix. |
| `propose_intake` | Store a JSON merge patch, note and diff for intake review. |
| `propose_targets` | Store a JSON merge patch, note and diff for targets review. |
| `propose_cv` | Check CV JSON, figures and lint, then save a proposal when those checks pass. |
| `request_approval` | Create a pending approval for candidate-relative files and direct the person to the panel. |
| `track_set` | Record an agent-attributed status change. Recording a submission stays with the harness. |

An unrestricted AI client can run tools outside the MCP connection. The MCP interface offers no signing, mode-change or quota-change operation.

## Browser tools

Install Playwright with `job setup --apply-tools`. The browser tools use the same dedicated Chrome profile as scripted SEEK Quick Apply. The person signs into SEEK with `job login <slug> seek` and closes that Chrome window before opening the profile through MCP. One session owns the profile at a time. It closes after ten minutes of inactivity or when the server exits.

| Tool | Arguments after `slug` | Action |
| --- | --- | --- |
| `browser_open` | `url`, optional `key` | Open an HTTPS page. A tracked job key with a package path enables step screenshots in the job's package. |
| `browser_snapshot` | | Read visible controls, form IDs, values, options, headings and errors. Take a fresh snapshot after navigating or moving to another step. |
| `browser_prepare_indeed` | `key` | Prepare one step of a tracked Indeed Apply job in the person's Chrome. Requires the person's signed `riesgo-indeed-indeed-apply` approval. Repeat while the result is `in-progress`. Stops at review, challenges or unanswered fields. The person sends in Chrome. |
| `browser_fill` | `id`, `value` | Type into a text field or set a textarea value and fire its input and change events. |
| `browser_choose` | `id`, `option` | Select an exact option by label or value, or select a radio option by its ID. |
| `browser_check` | `id`, `on` | Set a checkbox to true or false. |
| `browser_upload` | `id`, `path` | Upload a regular file within the candidate folder or `JOB_PACKAGE_DIR/<slug>`. |
| `browser_typeahead` | `id`, `text` | Type and pick a unique exact or prefix match. Ambiguous results return candidates for another choice. |
| `browser_click` | `id` | Use ordinary controls such as Apply to open a form, Continue or cookie dismissal. Submit-like controls are refused. |
| `browser_submit` | `key`, `id` | Send only for the job key and site bound by `browser_open`, with an intact go-live, remaining quota and an unused send permit. |
| `browser_close` | | Close the session and release the profile. |

LinkedIn allows edits only inside a tracked [Easy Apply](METHODS.md) flow. Open the canonical job URL with its key. Leave profile changes, sharing and notifications unticked. Stop at review unless the scheduled agent has the job permit, signed `riesgo-linkedin-easy-apply`, intact go-live, easy/full mode and quota. Hand login, CAPTCHA, anti-bot and verification prompts to the person. The tools inspect the main page. Forms built inside iframes, shadow DOM or separate windows may need the person to complete them.

A normal MCP session has no send permit. SEEK uses a one-time `JOB_SUBMIT_PERMIT`. LinkedIn permits are scoped to one prepared job and expire when the agent exits or after two hours, whichever comes first. The harness records a confirmed send as `submitted` and an uncertain send as `manual-review`. Check the employer site after an uncertain send. Treat screenshots as part of the candidate's application data, since they can show personal information.

## Panel comments

The server reads `candidates/<slug>/comments.json` as a JSON array. Each entry has an `id` string, a `target` string identifying the document or view, an `anchor` identifying the passage, a `text` string, an ISO 8601 `date` string and a boolean `resolved`.

```json
[
  {
    "id": "comment-1",
    "target": "docs/master/cv.json",
    "anchor": "summary",
    "text": "Use my current title here.",
    "date": "2026-12-09T10:00:00+08:00",
    "resolved": false
  }
]
```

The panel writes this file (Review tab). `anchor` is a field path for JSON documents (`summary`, `experience.0.bullets.1`), `p<N>` for the Nth paragraph of a PDF or text file, a section name for CV proposals, the field path for intake and targets proposals, and `proposal` or `document` for a comment on the whole thing. An entry may also carry a `quote` string, the words the comment is about; readers can ignore it. Targets are `docs/...` (a file in the candidate folder), `packages/<day>/<folder>/<file>` (a tailored document) or `proposals/<file>.json`. A proposal the person approves or sends back gets a status in its file (`applied`, `accepted`, `changes-requested`) and a comment, so read comments after proposing something.

A missing file returns an empty list.

## From the web

On the computer that runs the harness, open an interactive terminal and run:

```sh
job mcp token
job mcp http --remote
```

Save the token when it appears. The harness stores only its SHA-256 hash in its private directory.
Use `job mcp token --rotate` to replace it. Running servers pick up the replacement on the next
request. The remote server requires `cloudflared` and prints a temporary HTTPS URL ending in
`/mcp`. Keep the computer awake and online. The URL changes when you restart the tunnel.

Send the token in the `Authorization: Bearer` header on every request. Anyone with the URL
and token can read candidate data exposed through MCP. A remote server offers read tools by
default. Add `--allow-writes` at startup to enable write tools such as `ask_person`. Browser tools
are unavailable in remote mode, even with that flag. The policy applies to the entire listener.

For local clients, `job mcp http` listens on `http://127.0.0.1:8766/mcp`. Use `--port` to change
the port. Set a token to require authentication locally. HTTP uses JSON responses over
Streamable HTTP. Initialise with a standalone POST, then send the returned `Mcp-Session-Id`
on subsequent requests. Later POSTs may contain a batch. Sessions are kept in memory and the
least recently used session is evicted when the server exceeds 256 sessions. GET returns 405.

### Web connector support

Official documentation checked on 9 December 2026. Compatibility below is based on the
published authentication options.

- **Claude web** supports custom remote MCP on Free (one connector), Pro, Max, Ultra,
  Team and Enterprise. Team owners and Enterprise owners or users with the relevant
  administrative permission can add workspace connectors. Where API-key sign-in is offered,
  enter the printed HTTPS endpoint, select **API key**, choose **Authorization: Bearer**, and
  paste the token itself. OAuth is optional. Workspace members using a shared credential get
  the same harness access. [Claude Help Center](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp)
- **ChatGPT web** offers full custom MCP with write actions on Business and Enterprise/Edu,
  subject to workspace permissions. Pro supports custom servers with read/fetch permissions.
  Its custom MCP authentication options are OAuth, anonymous access, or a mix of those two.
  ChatGPT web cannot connect to the harness's authenticated bearer-token endpoint today.
  [ChatGPT Help Center](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt)
  [OpenAI custom MCP server guide](https://developers.openai.com/api/docs/guides/custom-mcp-server)

### Command-line clients on another computer

For Claude Code, set `JOB_MCP_TOKEN` in your shell to the issued token, then register the printed
endpoint. The CLI saves the expanded Authorization header in its MCP configuration. Use
user scope to keep it outside a shared project.
[Claude Code MCP documentation](https://code.claude.com/docs/en/mcp)

```sh
claude mcp add --transport http --scope user job-remote https://YOUR-HOST.trycloudflare.com/mcp \
  --header "Authorization: Bearer ${JOB_MCP_TOKEN}"
```

For Codex CLI, export `JOB_MCP_TOKEN` before starting Codex and add this entry to its user
`config.toml`. The configuration references the environment variable by name.
[Codex MCP documentation](https://learn.chatgpt.com/docs/extend/mcp?surface=cli)

```toml
[mcp_servers.job_remote]
url = "https://YOUR-HOST.trycloudflare.com/mcp"
bearer_token_env_var = "JOB_MCP_TOKEN"
```
