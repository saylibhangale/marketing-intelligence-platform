# Phase 10 — End-to-end validation

## Objective

Validate the complete local pipeline with an isolated, reproducible demonstration, independent KPI reconciliation, documented implementation, and regression-test evidence.

## Step 1 — Run the final checkpoint

Extract the ZIP into a new folder and open the inner `marketing_intelligence_v2` directory in VS Code. Do not merge into an older checkpoint. In the terminal:

```powershell
python --version
python run_phase10.py
```

Python 3.10+ is required; no pip install is needed. Or double-click `RUN_PHASE_10_WINDOWS.bat`.

The runner writes a new workspace at `demo/phase10/<UTC timestamp>/` each time. It uses the supplied dirty and severe source snapshots, which are entirely synthetic. It makes no network requests and does not install a scheduler. Your Phase 9 workspace, dashboards and scheduler registrations remain untouched.

## Step 2 — Understand what is tested

| Scenario | Expected evidence |
|---|---|
| Valid dirty source | SUCCESS, HEALTHY, approved rows published; limited invalid rows quarantined |
| Independent reconciliation | Warehouse facts = campaign-day report CSV = published KPI aggregates |
| Severe source | BLOCKED, CRITICAL; dashboard hash unchanged |
| Repeated watchdog check | Same active incident, no duplicate event |
| Recovery using the valid fixture | SUCCESS, HEALTHY, RECOVERY event; ingestion marked SKIPPED for existing batch |
| Simulated missed refresh | 31-hour publication age raises STALE_RELEASE without altering real health |
| Regression suite | Complete test run returns success |

The final report requires at least 10,000 leads and no duplicated campaign-day keys. The dirty fixture has complete spend coverage; missing spend would invalidate this specific demo comparison. All dollar totals are integer cents until presentation.

The terminal should end with `PHASE 10 COMPLETE` and the exact evidence index path. On failure, read the printed error and the timestamped `failure.json`; a failed run does not produce a passing evidence index.

## Step 3 — Explore and retain your results

Open the printed `index.html` in Chrome or Edge (in File Explorer or VS Code). It links to the following files in that run folder:

- `data/automation/Current_Dashboard.html`: marketing dashboard, with filters in a full browser.
- `data/monitoring/Pipeline_Monitor.html`: health, freshness, integrity, and the deliberate failed run.
- `evidence.json`: machine-readable KPI checks, run statuses, durations, test count and dashboard fingerprint.
- `regression_tests.txt`: actual test results from your machine.
- `logs/automation/` and `logs/monitoring/incidents/`: the run audits and incident transitions.

The final monitor should be HEALTHY and the history includes a deliberately BLOCKED attempt. This is expected. A 2-of-3 success rate in this scripted run is not a production SLA and is not evidence of poor real-world reliability. Actual runtime varies with hardware. Keep the full timestamped directory privately if you want to inspect audit records and verify artifact fingerprints.

## Validation checklist

- Run the final checkpoint and confirm the terminal reports `PHASE 10 COMPLETE`.
- Open the generated evidence index, marketing dashboard and operational monitor.
- Verify dashboard filtering in a full browser and compare the reported metrics with the evidence JSON.
- Inspect the generated audit and regression results in the isolated run directory.

The local pipeline is verified using synthetic data. External integrations and unattended deployment require separate runtime verification.
