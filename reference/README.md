# Reference data

Public data shipped with the harness. Nothing here is about a candidate.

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
