# Phase 4 — Automated Data Ingestion

## Scope
This phase implements the Extract and raw/staging Load parts of our ETL. It validates the *physical source contract*, not individual business values, which is the job of Phase 5. No external APIs, credentials or production database installation are required. SQLite is the local staging store; PostgreSQL integration comes later.

## Flow
```mermaid
flowchart TD
 A[Source CSVs + manifest] --> B[Copy contracted files to temporary landing directory]
 B --> C{Verify file presence, checksum, schema, physical row count}
 C -->|Fails| X[Failed audit; no staging rows added]
 C -->|Passes| D[Calculate reproducible snapshot ID]
 D --> E[Archive exact source bytes]
 E --> F{Batch already loaded?}
 F -->|Yes| G[Verify existing staged counts; mark SKIPPED]
 F -->|No| H[Begin SQLite transaction]
 H --> I[Insert batch metadata + raw staging rows]
 I --> J{All staged counts match the manifest?}
 J -->|Yes| K[Commit; record SUCCESS]
 J -->|No/error| L[Rollback; record FAILED]
```

## Extraction
The simulated source is a folder containing four CSV files and one manifest. The pipeline copies those contracted files into a temporary landing directory and verifies the copied files. The fixture oracle isn't ingested. In actual deployments, connectors would download the same logical dataset from advertising and sales APIs, then provide equivalent source metadata.

## Raw landing and traceability
`data/landing/<batch_id>/` contains the original bytes verified against the manifest. Batch ID is SHA-256 of canonical snapshot type/period/file metadata. It is stable for the same source, independent of machine and run time. The archive is treated as immutable by the code (never overwritten); the local filesystem is not physically write-protected. Files are checked on replay; corruption is not silently repaired. A verified archive can remain after a failed database transaction to support investigation and retry.

## Raw staging
`data/staging.sqlite` contains these tables:

| Table | Grain | Data |
|---|---|---|
| stg_campaigns | Batch + source record number | Raw campaign columns |
| stg_campaign_daily | Batch + source record number | Raw campaign performance/spend columns |
| stg_leads | Batch + source record number | Raw CRM columns |
| stg_opportunities | Batch + source record number | Raw opportunity columns |
| ingestion_batches | Batch ID | Snapshot dates, archive location, time, manifest |
| ingestion_runs | Run ID | Attempt status and JSON audit report |

In each staging table, `batch_id`, `source_record_number` (1-based data record, excluding header), and `ingested_at` provide lineage. Keep source fields as TEXT exactly as parsed, including blanks, duplicate keys, and negative values. Use a primary key on batch + record ordinal, not business ID, so bad source records are not silently dropped. Their original CSV bytes are also retained. Phase 5 will convert values to types and enforce business constraints.

## Structural validation vs business validation
| Structural checks (Phase 4) | Business checks (Phase 5) |
|---|---|
| Required file exists | Customer ID is present |
| Manifest lists expected files | Campaign ID refers to valid campaign |
| SHA-256 hash matches file | No duplicate lead ID |
| CSV header order matches contract | Valid stage progression and dates |
| Expected column count and row count | Valid cost/revenue rules |

Dirty and severe data should successfully stage when physically intact. Severe business data publication will be blocked in Phase 5, not here.

## Idempotency
Batch ID identifies one source snapshot; run ID is a fresh UUID for every execution attempt. Running the same snapshot twice inserts facts once, but records two attempts. Status SUCCESS means a new batch staged; SKIPPED means an already-staged batch was verified by row counts. Distinct snapshots (e.g. clean and dirty) are retained as separate batches. The next phase must select a specific batch rather than aggregating across repeated snapshots.

## Atomicity and error handling
One SQLite transaction inserts the batch metadata and all staging records. The code uses BEGIN IMMEDIATE and COMMIT. If any load or row-count reconciliation fails, ROLLBACK undoes all inserts. Failure reports are written separately to ingestion_runs and logs/ingestion/<run_id>.json. In an interrupted process, a RUNNING audit row may remain and would need recovery/timeout monitoring in later orchestration; it is not treated as a successful load. The local log file and SQLite database are separate systems, so log creation is not part of the warehouse transaction.

## Run locally from VS Code
From the root with Python 3.10+:

```powershell
python run_phase4.py
```

On Windows, double-click RUN_PHASE_4_WINDOWS.bat instead. The runner stages the dirty snapshot, replays it, prints counts and runs the regression tests. To individually inspect:

```powershell
python -m src.ingest --input data/raw/dirty
python -m src.ingest --input data/raw/dirty
python -m src.inspect_staging
python -m unittest discover -s tests -v
```

Expected first-run stage counts: 8 campaigns, 723 campaign-day rows, 17,102 leads, 4,782 opportunities, total 22,615. The second run will be SKIPPED and counts will stay unchanged. If a previous successful batch already exists, the first invocation may also be SKIPPED.

If you want to stage another batch for later comparison:
```powershell
python -m src.ingest --input data/raw/clean
python -m src.ingest --input data/raw/severe
```

## Inspect directly using SQL
Open data/staging.sqlite in a SQLite viewer and run:
```sql
SELECT status, batch_id, started_at, finished_at FROM ingestion_runs;
SELECT batch_id, COUNT(*) AS staged_leads FROM stg_leads GROUP BY batch_id;
SELECT lead_id, COUNT(*) AS source_rows
FROM stg_leads
GROUP BY batch_id, lead_id
HAVING COUNT(*) > 1;
```

Notice this query detects duplicate business IDs while retaining the raw records.

## Verification
10 new local ingestion tests passed; 18 total tests including Phase 3. Verified successful staging/counts and row lineage, preservation of bad values, idempotent replay, missing-file failure, tampered-file failure retaining prior data, exact archive bytes, rollback after simulated partial insert, distinct batches, corrupt archive detection and severe-data staging. These tests ran in SQLite, not PostgreSQL or on the user's laptop.

## Next phase
Apply business validation, cross-table joins and date/type checks to one staged batch. Quarantine rejected rows with evidence, calculate per-source rejection rates, reconcile raw = accepted + quarantined, and implement a publication-blocking quality gate. No business-invalid row is allowed into validated facts.
