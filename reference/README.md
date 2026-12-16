# Reference data

Public data shipped with the harness. Nothing here is about a candidate.

## ats_boards.json

Run `job ats-boards [--niche gis|water-eng|tech] [--json]` offline. Paste a search object into a track’s `searches` in `targets.json`. The niche describes the employer. Add `location` to narrow the results.

On 16 December 2026, public API checks matched posting locations to Australia on Greenhouse, Lever, Ashby, Workable and SmartRecruiters. Counts are a snapshot. In JSON, `au_postings_confirmed` distinguishes checked counts from estimates. Each `evidence_url` reconstructs the public API request from the board token and adapter. The original probe did not retain exact query strings. Workable rate limits prevented a second check of Propeller Aero’s initial estimate. Zero means an Australian Workable account had no open roles.

The tokens checked revealed no boards for GHD, Aurecon, Arup, WSP, Jacobs, Stantec or AECOM. Other tokens may exist. Most large engineering and water consultancies use Workday, PageUp or their own systems. Use those portals or employer alerts.

## employers.json.gz

Built with `job employers build` (see `scripts/employers.py`). For each employer: size (headcount in Australia, also for its corporate group), external hires and resignations in the year, occupation mix, industry, reported flexible work for non-managers when available, and whether its name appeared on the Home Affairs sponsor lists.

Contains data derived from the WGEA Dataset (Workplace Gender Equality Agency, 2024-25 public data file, [data.gov.au](https://data.gov.au/data/dataset/wgea-dataset)) and from Freedom of Information releases FA 25/01/01229, FA 23/11/00946 and FA 25/05/01968 (Australian Government Department of Home Affairs), all licensed under [CC BY 3.0 AU](https://creativecommons.org/licenses/by/3.0/au/). Modified: summarised into employer size, hiring, flexible work and sponsor-list presence; names of individuals left out. Not endorsed by the Commonwealth, WGEA or the Department of Home Affairs.

To add states and postcodes, pass the local ABN Bulk Extract ZIPs to `job employers build --abn-extract public_split_1_10.zip public_split_11_20.zip`. You can also pass a directory containing the XML files. The build skips sole traders and adds an ABN to a sponsor-only entry only for a unique active match on its normalised legal name.

ABN Bulk Extract, Australian Business Register, CC BY 3.0 AU. Source: data.gov.au. Modified to keep matched ABNs, states and postcodes.

What it does not say:
- Not being in WGEA does not prove an employer is small: state government bodies do not report, and an ad may use a trading name.
- Sponsor names were read by OCR from scanned PDFs (about 7% misread or missed on a checked page). A match does not mean the employer sponsors today or for a given role, and a miss does not mean it does not.
- Sponsor information is for the person's own eyes in the panel and the package, never for a CV, letter or form.

Only organisations are kept from the sponsor lists. Individuals and trusts are left out unless WGEA publishes that exact legal name as an employer with 100 or more staff. To ask for a name to be removed, open an issue.

## places/

Office addresses of employers per city, shared by users with `job visits <slug> share --city <city>`. Company addresses only: no notes, contacts or visit stages.

## catalogue.json

A static catalogue of what Australian job ads ask for beyond plain skills: licences (White Card, driver and high risk work licences), certificates (First Aid, Cert IV WHS, ISO auditor, cloud and project certifications), checks (police, Working with Children, security clearances), memberships (Engineers Australia, AIHS, CPA...), tools and software, and knowledge areas. `job gaps` uses it to group what you lack by type and to say how to get it.

Each item has an id, name, category, lowercase aliases (British and US spellings) matched as whole words or phrases in ad text, and, where it applies, the issuing body, a one-sentence route to get it, a typical duration and a typical cost range in AUD. A `generic` list holds words that appear in ads but are not something to learn, so they are never reported as gaps.

An item may carry `"employer_arranged": true`: something the employer runs when it hires (pre-employment medical, drug and alcohol screen, reference, right to work, qualification and background screening checks). A candidate cannot prepare it in advance, so `job gaps` and the panel list it on one line instead of as a gap.

What to keep in mind:
- Costs and durations are typical and indicative, not quotes. Prices change by provider and state; check before paying for anything.
- Links go only to official bodies (government, regulators, training.gov.au unit pages, professional bodies, vendor certification pages). Nothing here is endorsed by any issuer, and there are no affiliate or course-seller links.
- Rules differ by state and territory (Working with Children checks, licences, registrations). The `how` text says so where it matters. Clearances and some cards usually need Australian citizenship or other eligibility.
- Nothing about a candidate is stored here.

To propose an addition or a correction (a missing licence, a wrong cost, a dead link, an alias that matches unrelated text), open an issue or a pull request that edits `reference/catalogue.json`. Keep aliases specific, give an official URL when you have one, and do not repeat an alias another item already uses.
