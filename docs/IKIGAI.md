# Career direction (ikigai)

[Español](es/IKIGAI.md)

Career direction is an optional local exercise. It gives you an ikigai,
an anti-diagram of what you look for and what gets in the way, a short list
of role families and a business idea to test. Use it to compare interests
and working conditions with the ads the harness has already seen. Patterns
and business demand are hypotheses.

## Commands

Run these from the harness. Replace `<slug>` with your candidate slug.

| Command | What it does |
|---|---|
| `job ikigai <slug> prompt [--lang es\|en]` | Prints the interview for an assistant of your choice. English is the default. |
| `job ikigai <slug> save --file <json>` | Validates and saves the version 1 JSON to `candidates/<slug>/ikigai.json`. |
| `job ikigai <slug> check` | Validates the saved file and lists the fields or conclusions that are missing. |
| `job ikigai <slug> sheet [--out <path>]` | Writes a self-contained A4 landscape HTML sheet. The default is `candidates/<slug>/ikigai.html`. It shows up to the first four roles. |
| `job ikigai <slug> fit [--json]` | Compares all saved roles with stored titles and historical filter verdicts. |
| `job ikigai <slug> tracks` | Creates a pending targets proposal. Review it in the panel before applying it. |

[See the fictional example](examples/ikigai.example.json) for the JSON shape.
Use UTF-8, up to 64 KiB and a YYYY-MM-DD date. Keep every field and use
`provisional` status with empty strings or arrays for unfinished conclusions.
Use `confirmed` when the required conclusions are complete. An empty cycle
is valid when you have no recurring cycle to record. Keep short phrases and
use at most six roles, five anti-diagram pairs and three entries per circle.

## Reading the historical fit

Each role matches literal title phrases at word boundaries, ignoring case.
Multiple phrases in one role count the same ad once. One ad can match more
than one role. Titles with an avoid phrase or a seniority word count under
*Out of reach*. The remaining matches show the last stored shortlist or
rejection verdict and a separate count for ads without either verdict.
Rejected examples show up to five ad keys, titles and companies per role.
The per-track count shows shortlisted ads whose titles match none of the
role families, regardless of the avoid phrases. These are past decisions
across the stored ads. The live filter can use broader matching, requirements
and descriptions.

`tracks` appends a proposed track per new role family, with its search terms
as title phrases, rank adjustment zero, and the primary track's document
paths and keywords where present. It uses the first track if none is marked
primary. The owner sets the final order. Review the whole proposed track
list and regenerate the proposal if your targets changed since it was made.
The command leaves the active targets file and searches as they are.

## Privacy

The CLI uses local files and SQLite. It makes zero network requests and
calls zero models. If you choose an external assistant for the interview,
share only the information you are comfortable giving that service. Keep
the source JSON and any exported HTML in a private location. Git ignores
the default JSON and HTML paths. The daily package, employer documents and
standard go-live workflow leave the sheet out. A targets proposal only adds
role-derived IDs and title phrases from the sheet, alongside inherited
settings. Keep personal notes out of those two inputs.

## Fictional example

Someone who enjoys writing clear instructions and needs early feedback
might explore technical writing and learning design. Their anti-diagram
could link the wish for early feedback with a habit of polishing every
screenshot before sharing. A first test could be to watch someone try a
rough guide before editing it. The fit report can show whether past ads
with those titles made the shortlist and which exclusions mattered.
