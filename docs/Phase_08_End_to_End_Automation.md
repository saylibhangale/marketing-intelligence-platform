# Phase 8 — End-to-end marketing analytics automation

## 1. What we are automating

Previously, ingestion, data quality, warehouse transformation, and reporting were available as separate stages. Phase 8 introduces an **orchestrator**: a program that executes these stages in dependency order, checks their outcomes, and releases a fresh, trusted dashboard only when the preceding steps succeed.

This is a local, production-style portfolio simulation using the existing synthetic marketing data and standard-library Python. It is not a live Salesforce/advertising API integration or a cloud workflow.

```text
Source snapshot (manifest + CSV files)
          |
          v
Archive & hash-based ingestion -> SQLite staging
          |
          v
Quality gate (reconcile, quarantine, reject if threshold exceeded)
          | PASS                             | BLOCKED
          v                                  v
Fresh dimensional warehouse & marts       Alert + audit
          |                                Keep previous report
          v
Generate HTML + Power BI-ready CSV exports
          |
          v
Verify batch/quality lineage and expected files
          |
          v
Atomic release -> Current_Dashboard.html
          |
          v
Timestamped run audit + immutable output bundle
```

## 2. How the orchestrator works

Source code: `src/orchestrate.py`. It calls the existing reusable Python functions, not shell commands for each earlier phase.

| Stage | Function | Why it matters |
|---|---|---|
| Ingestion | `ingest(...)` | Archives a complete snapshot and assigns a deterministic batch hash. A replay is SKIPPED rather than duplicating rows. |
| Data quality | `process(...)` | Evaluates source-level rejection rates (default 2%), mandatory campaign master validity, accepted/quarantined counts, and financial reconciliation. |
| Warehouse | `build(...)` | Builds a fresh run-specific SQLite dimensional warehouse and exports BI marts. |
| Reporting | `export(...)` | Builds the same Soft Pearl report and the six Power BI-ready extracts; embeds the DM Sans fonts and validated data. |
| Publish | `atomic_bytes(...)` | Verifies expected outputs and exact batch/quality run identity, then replaces the current dashboard in one file operation. |

A successful run stores the candidate warehouse and reports together in a uniquely identified run directory. The seven report artifacts (HTML plus six CSVs) and BI artifacts are fingerprinted with SHA-256. The single published HTML is copied atomically from the completed candidate. The original Phase 6 database and Phase 7 report files are not overwritten by Phase 8. If reporting or publication fails, the existing released dashboard remains intact. A crash or logging failure after the final replacement may leave an incomplete audit; the HTML carries the pipeline run ID and the audit's published flag distinguishes that case.

The new scheduler uses a nonblocking OS-level file lock to prevent overlapping Phase 8 runs. It does not protect against running older phase scripts simultaneously, so run only one pipeline against the staging database at a time.

## 3. Start in VS Code (Windows)

Extract the cumulative Phase 8 ZIP into a new folder. Open the contained `marketing_intelligence_v2` folder in VS Code. This copy already includes the final responsive Soft Pearl dashboard template, pre-rendered file preview, embedded fonts, and Python report exporter; no separate Phase 7 update is needed.

Run:

```powershell
python run_phase8.py
```

Or double-click `RUN_PHASE_8_WINDOWS.bat`.

The demonstration intentionally runs three scenarios:
1. Dirty fixture: valid publication with a small number of quarantined records.
2. Same dirty fixture: successful replay, ingestion SKIPPED, unchanged totals.
3. Severe fixture: BLOCKED by the gate, local failure alert created, last successful dashboard unchanged.

The demonstration then runs the complete regression suite. The severe case is an **expected** block, not a failed Phase 8 demo. Look for `PHASE 8 COMPLETE`.

Open `data/automation/Current_Dashboard.html` in Chrome or Edge. This is the automatically refreshed local dashboard. Do not confuse it with the old Phase 7 HTML in `data/report/`.

## 4. Run one batch in normal operation

```powershell
python -m src.orchestrate --source data/raw/dirty
```

For your own new source snapshot, provide its complete folder path (manifest and all four expected CSVs). The input files must follow the project's schema and manifest contracts.

```powershell
python -m src.orchestrate --source "C:\path\to\incoming_snapshot"
```

The single-batch command is what Task Scheduler should run. Do **not** schedule the demo runner, because it deliberately processes the severe fixture and executes tests.

Default rejection threshold: 0.02, or 2% per transactional source. The quality rules remain the same as Phase 5; changing threshold is an operator decision, not part of the default schedule.

## 5. Learn how to monitor it

| Status | Exit code | Action |
|---|---:|---|
| SUCCESS | 0 | Current dashboard and full run bundle released. |
| FAILED | 1 | Inspect the failed step and error; fix the cause, then rerun. |
| BLOCKED | 2 | Inspect quality-gate reasons and quarantine reports; correct the source, then rerun. |
| BUSY | 3 | Another Phase 8 run owns the lock; wait for it to complete. |

- `logs/automation/<run_id>.json`: timestamps, duration, step status, batch ID, quality and warehouse run IDs, output paths, and result.
- `logs/automation/alerts/<run_id>.json`: local alert for a failed, blocked, or busy run.
- `logs/quality/`: source quarantine reports and validation audits.
- `data/automation/runs/<run_id>/warehouse.sqlite`: warehouse candidate for that run.
- `data/automation/runs/<run_id>/report/`: HTML and Power BI CSV bundle.
- `data/automation/runs/<run_id>/bi/`: exported warehouse marts.
- `data/automation/runs/<run_id>/manifest.json`: artifact fingerprints and source lineage for a completed candidate.
- `data/automation/Current_Dashboard.html`: the last successfully released HTML.

These are local alerts, not email or Slack notifications. The scheduler also records the task exit status. A successful run has a distinct immutable bundle even when the input batch is repeated. A failed candidate may remain on disk for investigation but it is not the current release.

## 6. Optional daily scheduling on your laptop

After the demo passes, use Windows PowerShell from the project directory:

```powershell
.\REGISTER_PHASE_8_TASK.ps1 -At "08:00" -Source "data/raw/dirty"
```

8:00 AM is an example/default using your laptop's local time. Change it as desired. The script registers a task for the current logged-in user; it does not store a password. The laptop needs to be available, logged in, and allowed to run the task. The source path is fixed: place new complete snapshots at the configured source location or update the task.

Check or trigger the task in PowerShell:

```powershell
Get-ScheduledTaskInfo -TaskName "MarketingIntelligence-Phase8"
Start-ScheduledTask -TaskName "MarketingIntelligence-Phase8"
```

If your organization prevents script execution, use Task Scheduler's GUI instead of changing security settings: Create Task, choose a daily trigger, select Start a program, use your installed Python executable, arguments `-m src.orchestrate --source data/raw/dirty`, and Start in the full project directory. Choose "Do not start a new instance" for overlapping runs.

Windows task registration and scheduling must be verified on the user's Windows laptop. The local implementation and tests were run in the build environment; the scheduler was not installed on your device.

## 7. Tests

```powershell
python -m unittest discover -s tests -v
```

Phase 8 regression tests cover successful release, idempotent replay, blocked data, reporting and publish failures, missing source, wrong report identity, concurrent runs, and invalid gate configuration. The original data model, KPI definitions, dashboard content, and Soft Pearl design are preserved.
