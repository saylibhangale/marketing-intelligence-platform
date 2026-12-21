# Phase 5 — Automated Data Quality & Reconciliation

## Goal
Validate one specific ingested snapshot, preserve its original records, quarantine invalid rows with lineage and reasons, reconcile raw records and monetary amounts, and publish only validated typed data when the quality gate passes. This extends the Phase 4 ingestion process; the code uses local SQLite and Python.

## Workflow
```mermaid
flowchart TD
 A[Raw staging: selected batch] --> B[Validate campaign master]
 B --> C[Validate campaign activity and CRM leads]
 C --> D[Validate sales opportunities against accepted SQL leads]
 D --> E[Accepted typed records and quarantined records]
 E --> F[Row-count and monetary reconciliation]
 F --> G{Quality gate}
 G -->|PASS| H[Transactional publication of valid tables]
 G -->|BLOCKED| I[Retain last successful publication]
 G -->|ERROR| J[Rollback and audit error]
 H --> K[Accepted-to-target count and money checks]
```

## Validation rules
| Rule | Example |
|---|---|
| REQUIRED | missing customer ID or lead ID |
| DUPLICATE_KEY | duplicate lead, opportunity or campaign-day business key |
| CAMPAIGN_FK | campaign ID missing from the accepted campaign master |
| LEAD_FK / LEAD_NOT_SQL | opportunity references nonexistent/unqualified lead |
| INTEGER / NEGATIVE | noninteger or negative impressions, clicks, spend or revenue |
| CLICKS | clicks exceed impressions |
| DATE_FORMAT / DATE_RANGE | invalid ISO date or date outside snapshot period |
| FUNNEL_DATE | SQL with no MQL or qualification before earlier milestone |
| OPPORTUNITY_DATE | opportunity before SQL qualification or close before creation |
| STATUS / STATUS_DATE / REVENUE_STATUS | invalid state, close-date contradiction, or revenue inconsistent with state |
| CHANNEL | unknown campaign channel |

Each raw row can have several rule violations, but it is quarantined **once**. The first valid occurrence of a business key is kept; later valid repeats are rejected. If an earlier occurrence is invalid, a later valid row can be accepted. IDs and other strings are trimmed, blank optional dates become NULL, monetary amounts become exact integers in USD cents. Validation of campaign parents precedes spend/leads, then opportunities are checked against accepted SQL leads. The original raw rows remain intact. Never rely on fixture_expectations.json to decide which records are invalid.

## Quality tables (same SQLite staging database)
- quality_runs: one unique run per validation attempt, statuses RUNNING, PASS, BLOCKED, ERROR.
- quality_rejections: one row per rejected record per quality run, with source file, source record number, raw JSON, rule codes and reasons.
- valid_campaigns, valid_campaign_daily, valid_leads, valid_opportunities: accepted typed data keyed by batch and business key, with source record number.
- quality_publication: one current successful batch pointer. Historic accepted batches are retained. Do not aggregate across batches.
- logs/quality/<run_id>.json and <run_id>_quarantine.csv: convenient review outputs. DB audit and quarantine remain authoritative.

## Reconciliation
Raw record count = accepted row count + quarantined row count, independently for every source.
For monetary sources: sum of parseable raw cents = accepted cents + quarantined parseable cents. Separately count any unparseable monetary values; do not treat them as zero or claim all raw money has been reconciled when nonnumeric values exist.
If gate passes, accepted counts and cents must exactly match the typed target tables in the same transaction. Monetary values are not rounded floats. A failed accepted-to-target check triggers rollback and preserves prior publication.

## Quality gate
For each transactional source separately, rejection rate = quarantined / raw count. Block if any exceeds 2% (configurable). Also block if any campaign master row is invalid, if there are no accepted campaigns/activity/lead rows, or if reconciliation fails. A zero-opportunity batch may legitimately occur. BLOCKED is an expected quality outcome (CLI exit 2); an infrastructure/execution problem is ERROR (exit 1). PASS exits 0. A successful batch is published only after all target checks succeed, and an unsuccessful batch leaves the prior pointer and data untouched. Retry of the same passing batch replaces its validated rows atomically without duplication while retaining each quality audit. If a later validation blocks a previously published batch, it leaves prior good publication intact; review the latest audit before serving it.

## Verified synthetic results
| Source | Dirty raw | Accepted | Quarantined |
|---|---:|---:|---:|
| campaigns.csv | 8 | 8 | 0 |
| campaign_daily.csv | 723 | 720 | 3 |
| leads.csv | 17,102 | 17,097 | 5 |
| opportunities.csv | 4,782 | 4,779 | 3 |
| Total | 22,615 | 22,604 | 11 |

Accepted spend = 15,219,646 cents ($152,196.46). Accepted won revenue = 492,849,900 cents ($4,928,499.00). These are synthetic and matched to published typed tables.
Severe lead feed = 18,813 raw, 1,716 quarantined, 17,097 accepted candidates, ~9.12% rejection. It blocks publication; no new valid rows for that run are published, and the previous good batch remains current.

## Run on your Windows laptop
Extract the project and open the root folder in VS Code.
```powershell
python run_phase5.py
```
Or double-click RUN_PHASE_5_WINDOWS.bat. This stages clean, dirty, and severe snapshots, validates them independently by exact batch ID, checks the previous publication after the expected block, inspects audit paths, and runs all 30 cumulative tests. It is safe to repeat the demo. SQLite connections in test helpers are explicitly closed to address Windows temporary-file locking.

Individual command example:
```powershell
python -m src.ingest --input data/raw/dirty
python -m src.quality --batch <batch_id_from_ingestion_report>
```
Replace the placeholder with the actual 64-character batch ID. Omitting --batch selects the most recently staged snapshot by ingestion time, which may be severe; skipping identical ingestion does not update that time. Use --batch explicitly in orchestrated workflows.
```sql
SELECT status, batch_id, started_at, finished_at FROM quality_runs;
SELECT source_file, source_record_number, rule_codes_json, reasons_json
FROM quality_rejections WHERE quality_run_id='<actual_quality_run_id>';
SELECT batch_id, COUNT(*) FROM valid_leads GROUP BY batch_id;
SELECT batch_id FROM quality_publication;
```

## Tested behaviors
12 new Phase 5 tests + 18 previous = 30 total passed in the build environment. Includes clean/dirty profiles, exact injected error counts, cents and counts reconciliation, multiple failures on one row, severe batch block and last-good preservation, idempotent re-validation, invalid campaign master, missing batch error, unparseable currency, simulated target rollback, threshold by feed and exported rejection lineage. Tests run in SQLite; local Windows verification is for the user to execute. Phase 6 still needs to materialize the dimensional warehouse and mart from the current successful batch; APIs, PostgreSQL and dbt integration remain later.

## Next phase
Build the Phase 2 dimensions and facts and the campaign cohort mart from the quality_publication batch only. Add warehouse count/amount and dbt tests.
