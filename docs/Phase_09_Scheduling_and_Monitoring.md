# Phase 9 — Automated scheduling and monitoring

## Goal

Phase 8 created a one-command pipeline. Phase 9 makes it operational: a scheduled daily run, an independent hourly watchdog, a health report, and incident/recovery records. The existing Soft Pearl marketing dashboard, data model, and KPI calculations remain unchanged.

```text
Windows Task Scheduler (daily)                Windows Task Scheduler (hourly)
          |                                               |
          v                                               v
src.scheduled_run                                  src.monitor
          |                                               |
          v                                               |
Phase 8 orchestrator -> trusted dashboard and run audit --+
          |                                               |
          +--> check current report & bundle integrity <--+
                                                          |
                                   health.json + Pipeline_Monitor.html
                                                          |
                                   Incident events / recovery events
```

## 1. Run the Phase 9 demonstration first

Extract the new cumulative ZIP into a new folder; open `marketing_intelligence_v2` in VS Code. The latest responsive marketing dashboard is already included. No earlier ZIP needs to be applied.

```powershell
python run_phase9.py
```

Alternatively double-click `RUN_PHASE_9_WINDOWS.bat`.

The demo runs a healthy synthetic snapshot, a deliberately severe blocked snapshot, a repeated watchdog check (deduplicated incident), and recovery. It then simulates a missed refresh using a future assessment time; the simulation does not alter the live health state. It runs the complete automated regression suite and prints `PHASE 9 COMPLETE` on success.

After the demo, open these in Chrome or Edge:

- `data/automation/Current_Dashboard.html` — your marketing report (same design and content).
- `data/monitoring/Pipeline_Monitor.html` — the new operational status dashboard.

The demo intentionally includes a failed/blocked input. Its history therefore reflects a mix of successful and blocked attempts even though the final health status is HEALTHY.

## 2. Separate execution from monitoring

| Source file | Responsibility |
|---|---|
| `src/orchestrate.py` | Phase 8 ingestion, validation, warehouse, reporting, and atomic release. |
| `src/scheduled_run.py` | Run one input batch and immediately run a health check; report nonzero exit code if the pipeline or health check fails. |
| `src/monitor.py` | Independent, read-only assessment of the pipeline audit history, current release, artifact fingerprints, and service-level freshness; then write monitoring outputs. |
| `REGISTER_PHASE_9_TASKS.ps1` | Optional local registration of two Windows tasks. |
| `run_phase9.py` | Demonstration plus regression suite, not the scheduled production command. |

Why an **independent** watchdog? If a scheduled pipeline does not start, it cannot report its own failure. A separate scheduled health check can detect that no new dashboard has been released within the expected time. No laptop task can run while the laptop is powered off; independent off-device monitoring would require cloud infrastructure.

## 3. How health is calculated

The default dashboard publication SLA is **30 hours**, allowing six hours of grace beyond a daily schedule. The default maximum active runtime is **60 minutes**. These are configurable operational assumptions, not employer requirements.

- Read timestamped audit JSON files and reject corrupt or invalid records.
- Determine the latest attempt and latest completed attempt.
- Calculate success rate as successful completed attempts divided by SUCCESS + FAILED + BLOCKED. BUSY and RUNNING are excluded from the completed denominator.
- Locate the pipeline run ID embedded in the current HTML and match the run audit and manifest.
- Verify SHA-256 fingerprints of the released HTML, archived HTML, all report CSVs, BI marts, and warehouse file. This detects accidental missing or altered artifacts; it is not a signed or adversary-proof integrity system.
- Evaluate time since the recorded pipeline publication. The synthetic data's historical snapshot date is shown separately; this is publication freshness, not freshness of an external data source.
- Detect a RUNNING audit older than the runtime threshold.
- Report the most severe active condition, preserving the last verified release on a blocked or failed batch.

| Health status | Exit code | Meaning |
|---|---:|---|
| HEALTHY | 0 | Latest completed run succeeded, released bundle verified, no active issue. |
| RUNNING | 0 | A recent pipeline is in progress with no known critical or warning issue. |
| WARNING | 2 | Audit corruption, lock contention, or other warning. |
| CRITICAL | 1 | Blocked/failed pipeline, stale release, missing/corrupt artifacts, run timeout, or missing release after a successful run. |
| UNKNOWN | 3 | No valid run history or no released report yet. |
| BUSY | 3 | Another monitor instance owns the monitoring lock. |

The scheduled-run wrapper returns the pipeline's nonzero exit code first. If the pipeline succeeds, it returns the monitor exit code. The Windows scheduler's own state and last result are separate from the pipeline's audit.

## 4. Incident lifecycle and monitoring files

The monitor computes a signature from active issue codes and severities.

- New issue signature -> INCIDENT_OPENED or INCIDENT_CHANGED.
- Same signature -> no duplicate event.
- Issues cleared -> RECOVERY.

The state is stored atomically, so restarting the monitor does not normally duplicate unchanged incidents. A corrupt state file is reported and deduplication resets. Notifications are **local JSON incident records only**; there is no email, Slack, SMS, or external alert delivery.

| Path | Contents |
|---|---|
| `data/monitoring/Pipeline_Monitor.html` | Responsive operational report with health, freshness, integrity, alerts, and newest 100 run records. |
| `data/monitoring/health.json` | Machine-readable current health and run summary. |
| `data/monitoring/incident_state.json` | Signature of previous active issues. |
| `logs/monitoring/incidents/` | Incident opens/changes and recovery records. |
| `logs/automation/` | Phase 8 run-level and stage-level audit trail. |
| `logs/automation/alerts/` | Per-attempt pipeline alerts. |

The monitoring page is a generated static report; refresh/reopen it after a new check. It does not need JavaScript. The marketing report remains interactive when viewed in a full browser.

## 5. Manual operational commands

Run one day-to-day batch and immediately monitor:

```powershell
python -m src.scheduled_run --source data/raw/dirty
```

Run the watchdog without re-ingesting or refreshing the report:

```powershell
python -m src.monitor
```

Configure SLA and timeout:

```powershell
python -m src.monitor --max-age-hours 30 --max-run-minutes 60
```

Use a configured complete input folder instead of the demo fixture if you provide new source snapshots. No external data-source credentials are currently configured.

## 6. Register daily and hourly tasks on Windows (optional)

After the demonstration passes, use PowerShell in the new project folder:

```powershell
.\REGISTER_PHASE_9_TASKS.ps1 -At "08:00" -Source "data/raw/dirty"
```

This explicitly creates two tasks with the current logged-in user:

- `MarketingIntelligence-Phase9-Pipeline` — daily at 8:00 AM local laptop time, configurable.
- `MarketingIntelligence-Phase9-Watchdog` — hourly on the hour.

No stored password is required. Both tasks require an available laptop and logged-in user, with Task Scheduler permissions and applicable power settings. The schedule is not installed merely by extracting or running the demo. If the previous default Phase 8 scheduled task is enabled, the registration script stops rather than silently disabling it; decide which task to keep and disable the duplicate yourself. Use `-Replace` only if replacing your existing Phase 9 tasks is intended.

Verify the new tasks:

```powershell
Get-ScheduledTask -TaskName "MarketingIntelligence-Phase9-*"
Get-ScheduledTaskInfo -TaskName "MarketingIntelligence-Phase9-Pipeline"
Get-ScheduledTaskInfo -TaskName "MarketingIntelligence-Phase9-Watchdog"
```

Trigger an initial real scheduled execution:

```powershell
Start-ScheduledTask -TaskName "MarketingIntelligence-Phase9-Pipeline"
```

After completion, check the task result and the monitor HTML. If PowerShell script execution is restricted, use Task Scheduler's GUI and configure the installed Python executable, the project folder as Start in, and these arguments: `-m src.scheduled_run --source data/raw/dirty` for daily execution and `-m src.monitor` for hourly execution. Do not weaken system execution policy.

The Windows registration script has not been exercised on a physical Windows computer in the build environment. Actual scheduler registration and an unattended execution must be verified on your laptop.

## 7. Verification

Run `python -m unittest discover -s tests -v`. Phase 9 adds tests for successful integrity verification, stale freshness, modified or missing artifacts, stuck runs, busy attempts, blocked batches and recovery, incident deduplication, corrupt audit, empty workspace, concurrent monitor, pending audit, invalid thresholds and exit propagation. Prior phases remain covered.
