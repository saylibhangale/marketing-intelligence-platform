# Marketing Intelligence & Automated Data Quality Platform

[![Continuous testing](https://github.com/saylibhangale/marketing-intelligence-platform/actions/workflows/ci.yml/badge.svg)](https://github.com/saylibhangale/marketing-intelligence-platform/actions/workflows/ci.yml)

A reproducible analytics-engineering project that turns fictional marketing, CRM and sales snapshots into a trusted KPI dashboard. It demonstrates a repeatable batch pipeline, data-quality gates, dimensional modeling, reconciliation, fault isolation and independent monitoring.

**Scope:** synthetic data only; a local Python/SQLite implementation. Optional enterprise integration files are supplied but are not represented as executed production deployments.

**[Explore the live project](https://saylibhangale.github.io/marketing-intelligence-platform/) · [Open the interactive dashboard](https://saylibhangale.github.io/marketing-intelligence-platform/dashboard.html) · [View validation evidence](docs/cloud_verification/phase10_evidence.json)**

## Native Power BI report

The native Power BI Desktop report contains four pages covering executive KPIs, marketing funnel and channel performance, source-to-warehouse reconciliation, and data-quality monitoring. It uses embedded synthetic snapshot data and DAX measures.

**[Download the Power BI report (PBIX)](docs/Marketing_Automation_Intelligence_Project.pbix)** · [Explore the browser dashboard](https://saylibhangale.github.io/marketing-intelligence-platform/dashboard.html)

Open the PBIX in Power BI Desktop for interactive analysis. The browser dashboard is a separate HTML presentation of the project; the Power BI report is a fixed snapshot.

## Demonstration results

| Verified metric | Result |
|---|---:|
| Accepted synthetic leads | 17,097 |
| Marketing spend | $152,196.46 |
| Attributed won revenue | $4,928,499.00 |
| Regression tests | 74 / 74 passed |

The valid source fixture quarantined 11 records and published a verified release. The intentionally severe fixture quarantined 1,722 records, was blocked, and preserved the last-good dashboard. Replay skipped duplicate ingestion and recovery was recorded. The figures demonstrate pipeline correctness on fictional data; they are not business performance claims.

[Build verification](BUILD_VERIFICATION.txt) · [Regression test log](docs/cloud_verification/phase10_regression_tests.txt)

## Quick start (Windows / macOS / Linux)

1. Clone or download this repository and open the project folder.

   ```bash
   git clone https://github.com/saylibhangale/marketing-intelligence-platform.git
   cd marketing-intelligence-platform
   ```
2. Confirm Python 3.10 or newer: `python --version` (use `python3` on systems where appropriate).
3. Run the final demonstration:

```bash
python run_phase10.py
```

Windows users may double-click `RUN_PHASE_10_WINDOWS.bat`. No third-party Python packages, network services or database server are required for the local demonstration.

The runner creates a fresh, timestamped **isolated** workspace beneath `demo/phase10/`. It does not modify your separate Phase 9 release, register tasks or publish online. It exercises normal publication, a deliberately blocked source, incident deduplication, replay and recovery, simulated stale publication, direct SQL-to-CSV reconciliation and the complete test suite. On success, open the printed `index.html` path in Chrome or Edge to access the evidence, dashboard and monitor. On failure, inspect `failure.json` and the test log if available.

## Business problem and users

Marketing analysts often need to combine campaign spend, CRM lead progression and sales outcomes across sources. Manual validation creates a risk of duplicated revenue and unreliable reports. The platform automates those checks and prevents a bad batch from replacing the latest trusted report.

- Marketing: funnel trends, channel and campaign comparisons, spend, conversion and ROI proxy.
- Sales: MQL-to-SQL transition and eventual won outcomes.
- Finance: accepted spend and won-revenue reconciliation.
- Analytics engineering: run audit, quality exceptions, stale publication and operational incidents.

## Architecture

```mermaid
flowchart TD
  S["Synthetic source snapshots: campaign, spend, CRM, opportunity"] --> I["Hash and archive; idempotent SQLite staging"]
  I --> Q{"Quality, quarantine and reconciliation gate"}
  Q -->|Pass| W["Dimensional warehouse: separate fact grains"]
  Q -->|Block| A["Run audit and local incident; preserve trusted release"]
  W --> M["Campaign-day SQL mart and BI-ready CSV"]
  M --> R["Report exporter and bundle verification"]
  R --> P["Atomic current HTML release"]
  P --> D["Interactive marketing dashboard"]
  P --> H["Independent health watchdog"]
  A --> H
  H --> O["Monitor HTML, integrity, freshness and recovery"]
```

Daily execution and hourly monitoring are separate responsibilities. The Phase 9 Windows scheduler registration script is optional and must be exercised on a Windows laptop to claim unattended scheduling.

## Data model

| Table | Grain |
|---|---|
| dim_campaign | One campaign |
| dim_date | One calendar day |
| dim_customer | One synthetic prospect/account identity |
| fact_campaign_daily | One campaign and activity date |
| fact_lead | One acquired lead |
| fact_opportunity | One sales opportunity |
| mart_campaign_cohort_daily | One campaign and lead acquisition/calendar date |

Opportunity revenue is aggregated before joining to leads, eliminating one-to-many fanout. The mart retains spend-only and lead-only campaign days. Monetary reconciliation uses integer cents. Attributed won revenue follows the lead acquisition cohort and reflects eventual sales outcomes in the source snapshot. It is not causal lift or revenue on the invoice date. Cost per won lead is not true CAC; the ROI proxy excludes other costs.

## Continuous testing

[GitHub Actions](https://github.com/saylibhangale/marketing-intelligence-platform/actions/workflows/ci.yml) runs the full end-to-end demonstration and regression suite on every push to `main` and pull request targeting `main`. It can also be started manually with **Run workflow**.

| Runner | Python |
|---|---|
| Ubuntu | 3.10, 3.13 |
| Windows | 3.13 |
| macOS | 3.13 |

Each job checks fixture integrity, pipeline publication, SQL-to-CSV reconciliation, quality blocking, replay and recovery, and all regression tests. Validation evidence and test logs are retained as workflow artifacts for 14 days. Failed checks fail the job; no deployment credentials or external database services are needed. The workflow validates the local Python/SQLite implementation, separately from the native Power BI report and optional PostgreSQL integration.

## Reproducible evidence

The Phase 10 runner checks business metric totals directly in the warehouse facts and independently in the exported campaign-day CSV, compares both with the published totals, checks duplicate grain and verifies that the rejected run leaves the dashboard hash unchanged. It also runs the existing regression tests.

```bash
python -m unittest discover -s tests -v
```

For an actual day-to-day local run (not the isolated demo):

```bash
python -m src.scheduled_run --source data/raw/dirty
python -m src.monitor
```

See [Scheduling and monitoring](docs/Phase_09_Scheduling_and_Monitoring.md) for optional Windows scheduling, required permissions and its verification steps.

## Repository layout

- `src/` — deterministic data creation, ingestion, quality, warehouse, reporting, orchestration and monitor.
- `data/raw/` — reproducible synthetic source fixtures.
- `design/` — SQL schema and metric definitions.
- `tests/` — automated local regression tests.
- `powerbi/` — HTML dashboard template; Power BI import guidance, DAX and theme.
- `dbt/`, `compose.yaml`, `requirements-postgres.txt` — optional PostgreSQL/dbt integration materials.
- `docs/` — technical phase documentation, architecture, and final validation instructions.
- `run_phase10.py` — final isolated evidence runner.

## Verification boundaries

| Capability | Status |
|---|---|
| Python/SQLite local pipeline and SQL marts | Tested in the local demo and regression suite |
| Static HTML marketing dashboard and operational monitor | Generated locally; filter interactions require opening in a full browser |
| Native Power BI Desktop report | Downloadable PBIX with embedded synthetic data; open in Power BI Desktop for interactive analysis |
| PostgreSQL and dbt | Integration configuration/models supplied; actual runtime needs verification |
| Windows Task Scheduler | Registration script supplied; actual unattended installation remains a separate step |
| Airflow, cloud scheduling/deployment, email/Slack notifications | Not implemented in this local project |

The dataset is fictional and does not contain employer or customer records. Generated local audit files and temporary outputs are excluded from source control.

For the reproducible end-to-end validation procedure, see [End-to-end validation](docs/Phase_10_Final_Delivery.md). Final build evidence is recorded in [BUILD_VERIFICATION.txt](BUILD_VERIFICATION.txt), with the [machine-readable evidence](docs/cloud_verification/phase10_evidence.json) and [regression test log](docs/cloud_verification/phase10_regression_tests.txt).
