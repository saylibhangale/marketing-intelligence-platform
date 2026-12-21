# Phase 7 — Reporting and Power BI Desktop

## Objective
Present the trusted dimensional mart as a portfolio report with three pages: executive overview, marketing analytics, and data quality monitoring. The report must show actual synthetic results, maintain correct metric semantics under filters, and avoid mixing different historical quality attempts.

## Outputs
- data/report/CampaignDaily.csv: one row per campaign-day from the approved warehouse.
- QualityRuns.csv: one row per run with status, snapshot, threshold and current publication flags.
- QualitySources.csv: one row per quality run and source with count and money reconciliation.
- QualityRejections.csv: one entry per quarantined record/run with source lineage and rules (raw record contents are excluded from reporting).
- WarehousePublication.csv: exported warehouse batch and quality-run IDs.
- WarehouseReconciliation.csv: expected and actual mart totals.
- Marketing_Intelligence_Dashboard.html: standalone, offline three-page dashboard with date, channel, region and campaign filters, CSV export, linked quality-run selector and rejection pagination.
- powerbi/measures.dax, Power_Query_Import.md, Marketing_Intelligence_Theme.json and BUILD_IN_POWER_BI.md: native Power BI Desktop build package.

This environment does not have Power BI Desktop. The HTML dashboard is fully generated and independently tested, but it is not a native .pbix file. Native Power BI construction and refresh verification must be completed on the Windows laptop. No paid Power BI service account is required for the local CSV/HTML workflow.

## Marketing report model
CampaignDaily is a flattened curated mart, not a direct join of raw leads, spending and opportunities. It preserves one campaign-day row and avoids join fanout. Calculations are recomputed from additive totals under filters. Ratios of sums are used, not averages of daily rates. Missing spend is explicitly flagged and invalidates cost/ROI in the relevant group. An explicit zero denominator is undefined, not zero. Distinct won leads differ from won deals; CAC is not claimed. Revenue attribution is lead acquisition cohort, not close-date bookings; ROI is a revenue-minus-spend proxy, not actual profit or causal lift.

## Quality report model
QualityRuns (1) -> QualitySources (*) and QualityRejections (*) by quality_run_id. A run slicer selects a single audit. Do not connect audit rows with CampaignDaily, as that might multiply marketing metrics or expose blocked data. WarehousePublication and WarehouseReconciliation describe the actual exported warehouse and remain independent of selected quality runs. It is legitimate for a later quality attempt to be BLOCKED while the earlier published warehouse is still healthy.

## Page layouts
1. Executive overview: KPIs, daily cohort revenue trend, revenue by channel, ranked campaigns.
2. Marketing analytics: conversion rates, cost per lead, funnel, channel conversion and efficiency table.
3. Data quality monitoring: single quality-run selector, raw/accepted/quarantine/published counts, per-source reconciliation, paginated rejection detail, warehouse reconciliation.

## Tested synthetic values (unfiltered)
17,097 leads, 10,267 MQLs, 5,510 SQLs, 1,358 won leads, 1,449 won deals; $152,196.46 spend and $4,928,499.00 won revenue. MQL to SQL = 53.67%; lead to win = 7.94%; cost per lead = $8.90. The dirty PASS has 11 quarantined records; the severe BLOCKED run has 1,716 rejected lead records (9.12%) and 1,722 quarantined records across sources. The current warehouse is still sourced from the dirty PASS.

## Run on Windows
From the extracted root in VS Code:
```powershell
python run_phase7.py
```
Or double-click RUN_PHASE_7_WINDOWS.bat. It ingests/validates the dirty and severe snapshots, builds the warehouse from the trusted batch, exports report tables and HTML, and runs 49 cumulative tests. Open data/report/Marketing_Intelligence_Dashboard.html in a browser. The included demo/phase7 folder contains sample outputs so the dashboard can be viewed immediately without running code.

For the native Power BI report, follow powerbi/BUILD_IN_POWER_BI.md: load CSVs, set data types, create relationships and DAX measures, import the visual theme, assemble visuals and save Marketing_Intelligence.pbix. The DAX formulas follow the same metric definitions validated in Python/SQL, but DAX execution itself needs Desktop verification. Click Refresh after a new local export. Scheduled refresh/automation is later.

## Verification
Eight new Phase 7 tests join 41 previous tests. They verify the current warehouse publication is used, exact totals, ratios of sums, missing-spend behavior, linked audit rows, rejected record lineage without raw data, warehouse reconciliation export, standalone payload and missing warehouse handling. A JavaScript smoke test in Node exercised filters, reset, report navigation, quality run selection and quarantine pagination. No native Power BI runtime or actual browser screenshot was available; visual design was implemented in responsive CSS, but final rendering should be inspected by opening the HTML on Windows.
