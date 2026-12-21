# Phase 3 — Data Collection & Generation

## Objective
Generate four related, reproducible synthetic source extracts that adhere to the Phase 2 data contracts, plus known test fixtures for demonstrating errors. No Google/Meta/CRM/sales systems are contacted, and no real customer data is used. Real API extraction is deferred to a later optional extension. These are mock source snapshots, not validated warehouse data yet.

## Why generate the data?
We need sufficient volume, controlled relationships, natural-looking variation and intentionally invalid records to test automation. Downloading four unrelated datasets would not guarantee usable join keys, a shared time window, or reliable test expectations.

## How the generator works
1. Seed Python's random number generator with 42 and choose a fixed 90-day period (2026-09-01 through 2026-11-29, inclusive).
2. Create eight campaign master rows across Paid Search, Paid Social, Email and Webinars, and US/Canada/UK.
3. Iterate through calendar days and campaigns. Simulate impressions and clicks and calculate cost in integer USD cents; weekday/weekend volume varies and channel parameters differ.
4. Generate lead IDs from campaign clicks. A proportion of leads reuse customer IDs, representing multiple leads at one synthetic account.
5. Generate plausible MQL and SQL milestone dates conditional on earlier stages. Future milestones are not shown in the as-of snapshot.
6. Create opportunities only for SQL leads, after their SQL milestone. Some qualified leads receive multiple opportunities; others receive none. Open and lost opportunities book no won revenue, while closed-won opportunities book positive amounts.
7. For dirty and severe profiles, append controlled invalid rows without altering the clean parent data. This retains a known clean baseline.
8. Write all four CSVs, a manifest and a separate fixture-expectation file.

These channel rates and sales outcome probabilities are illustrative generator assumptions, not real company performance measurements.

## File contracts and grains
See Phase 2's architecture document and `design/warehouse_schema.sql` for exact data types and relationships. Every snapshot contains:
- campaigns.csv — one row/campaign.
- campaign_daily.csv — one row/campaign and date, impressions, clicks, spend in cents.
- leads.csv — one row/lead, a repeatable account ID, campaign ID, acquisition and qualification dates.
- opportunities.csv — one row/opportunity, related lead ID, creation and close dates, status, won revenue in cents.
- manifest.json — snapshot period, seed, profile, schemas, SHA-256 fingerprints and physical row counts.
- fixture_expectations.json — test oracle only (expected clean and injected row counts/reasons). The later pipeline must independently verify records, not trust this file.

## Available fixture profiles
| Source | Clean rows | Dirty-file rows | Injected rows |
|---|---:|---:|---:|
| campaigns.csv | 8 | 8 | 0 |
| campaign_daily.csv | 720 | 723 | 3 |
| leads.csv | 17,097 | 17,102 | 5 |
| opportunities.csv | 4,779 | 4,782 | 3 |
| Total | 22,604 | 22,615 | 11 |

Dirty profile includes duplicate source keys, missing customer ID, unknown campaign, SQL without MQL, future dates, negative spend (also a repeated key), orphan opportunity and an open opportunity with positive booked revenue. The severe profile adds bad campaign IDs to enough lead rows that its per-feed rejection rate exceeds 2%.

The test oracle counts injected rows, not individual rule violations. A row may violate more than one rule, and the future pipeline should quarantine each record only once.

## Manifest vs. data validation
`verify_snapshot` checks whether source files match the delivered manifest and data contract: hashes, header names/order, row lengths and row counts. It does not certify their business correctness. The dirty and severe snapshots intentionally pass structural checks. The quality gate, cross-source validation, audit logs and quarantining arrive with the ingestion/quality phases.

## Run the project
Python 3.10+; no package installs required. Unzip the project, open a terminal in its root and run:

```bash
python -m src.verify_snapshot --input data/raw/clean
python -m src.verify_snapshot --input data/raw/dirty
python -m src.generate_data --output data/raw/severe --profile severe
python -m src.verify_snapshot --input data/raw/severe
python -m unittest discover -s tests -v
```

The two sample snapshots are included, so there is no need to regenerate them. Generate a new snapshot in a different directory, e.g.:

```bash
python -m src.generate_data --output data/raw/new_clean --profile clean
```

Repeat with the same seed, start and days to reproduce the identical files. For a smaller or different snapshot use --days and --start. The default dirty/severe fixture requires enough history to produce at least one sales opportunity; the 90-day examples meet this. The generator refuses to overwrite existing snapshot files unless --force is passed. Do not pass --force on custom source data you want to preserve.

## Verification evidence
Eight Phase 3 automated tests passed: manifest and minimum volume, determinism, cross-table relationships and date order, Phase 2 warehouse load and reconciled totals, dirty-profile row count and threshold, severe-profile threshold, checksum tampering and accidental overwrite protection. Warehouse proof uses SQLite. PostgreSQL, actual automated ingestion, data-quality quarantine and Airflow orchestration remain for subsequent phases.

## Next phase
Build Python extraction and ingestion that loads an immutable raw snapshot, parses files, records audit metadata, stages rows, and validates source availability. Reuse the tested source data contracts and do not rely on fixture expectations during actual ingestion.
