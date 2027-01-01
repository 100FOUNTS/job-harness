# Stage 1 — Profile and gaps

Goal: `intake.json` (who, rules, preferences, sensitive answers), `answers.json` (form Q&A) and `facts.json` (confirmed figures).

1. Fill `intake.json` from stage 0 with defaults marked as assumptions (with the `job mcp` tools: the `propose_intake` tool writes a proposal the person reviews, and never changes `intake.json` itself; Claude Code / developer mode may edit the file). Ask ONE compact list of what is missing, typically:
   - work rights / visa / sponsorship (stored in `sensitive_only_if_asked`, never in documents),
   - target roles and seniority, locations, FIFO, employment type, salary, start date,
   - licence (country, IDP), certificates (issuer, expiry), referees (2, at least one professional),
   - date conflicts found in stage 0.
2. Rules the user states go to `intake.rules` (`never_mention`, `never_include`, `other`). They are enforced by `job lint`.
3. Figures: for each number in the old CV ask whether the person can explain how it was measured. Keep → `job facts <slug> add` (no `job mcp` tool for this yet: developer mode; with only the tools, list the confirmed figures in `propose_intake`'s note); uncertain → "approximately"; unmeasurable (e.g. "awareness +35%") → remove. Non-claim numbers (ISO 14001, phone, journal pages) → `facts.json` `allow` list.
4. `answers.json`: map common Australian form questions (right to work, sponsorship now vs future, visa, salary, notice, licence, police check, medical, FIFO, relocation, EEO, referees) to answers. Anything unknown stays `null` → manual-review. Ask the person for each one and word it with them (right to work and sponsorship especially: they are only used in a field that asks), and record each with the `save_answer` tool (developer mode: `job answer ...`; questions you cannot ask now go to `ask_person`); `job answer <slug> gaps` (the `pending_questions` tool shows what is waiting) lists what is still empty, because every empty answer stops a form that asks that question.

5. `experience.json` (the experience bank): `{"items": [{"term": "toolbox talks", "level": "did", "where": "Acme", "years": 1}]}`. One item for each thing the person did, used or knows that ads ask for, even when the old CV never said it. `did` = done at work (`where` and `years` when known); `background` = studied or known, never done at work; `"kind": "tool"` for programs and `"kind": "name"` for standards, laws and methods with a name of their own; those are written only when the ad asks for them, so add `"asked_as": ["cad"]` (the kind an ad may ask for) and `"fits": ["hse"]` (tracks where the name always helps). What the person is not sure about goes in a second list, `to_confirm`, and is never written until they confirm it; the general kind ("ERP systems") can go in `items`. Ask with examples in plain words ("did you gather the crew before the shift to talk about the risks? Ads call that a toolbox talk"). `job tailor`, `job coverage` and the form answers all read it.
6. Ask whether they want every prepared job adapted to its ad (`job state <slug> tailor on`, or the panel). It is off by default and uses more of their AI plan.

Lessons
- Explain an Australian term when you ask about it. "Contract" means a job with an end date, "casual" has no guaranteed hours, "FIFO" is flying in to a site for a roster, a "White Card" is the construction induction. A person who asked for "contract" meant a formal full-time job.
- Do not over-explain obvious points to the user (e.g. that a career changer will not apply to senior roles). Propose the action.
- "Will you require sponsorship now **or in the future**?" ≠ "Do you currently require sponsorship?": answer both truthfully and separately.
