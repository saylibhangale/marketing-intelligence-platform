# Phase 6 — Dimensional Warehouse and dbt Transformations

## Objective
Materialize the exact Phase 2 dimensional design from Phase 5's currently approved quality batch, calculate accurate campaign-day analytics, test reconciliation and produce BI-ready CSVs. The local Python/SQLite implementation is runnable without installs. PostgreSQL/dbt is an optional integration configuration with matching SQL models; this environment lacks the database/runtime to execute the full integration.

## Source selection and trust boundary
`quality_publication` points to a quality PASS audit and a specific staged batch. Unlike "latest staged batch", this does not select a more recent severe or blocked snapshot. The warehouse opens a consistent read transaction, verifies the matching quality audit, and checks accepted row counts/spend/revenue against the typed validated source tables. It never reads rejected rows. A whole-snapshot warehouse replacement is transactional: child facts are deleted first, then dimensions, followed by parent-to-child inserts. Facts and marts are committed together after reconciliation; a failed warehouse load rolls back to the last successful publication. Old source batches remain available in staging.

## Model
| Object | Grain | Verified dirty-snapshot records |
|---|---|---:|
| dim_date | Date | 90 |
| dim_campaign | Campaign ID | 8 |
| dim_customer | Synthetic prospect/account ID | 15,005 |
| fact_campaign_daily | Campaign ID + activity date | 720 |
| fact_lead | Lead ID | 17,097 |
| fact_opportunity | Opportunity ID | 4,779 |
| mart_campaign_cohort_daily | Campaign ID + report date | 720 |
| mart_campaign_summary | Campaign ID | 8 |
| mart_channel_summary | Channel | 4 |

Three shared dimensions provide descriptive context, and the three fact tables hold measures and activities at distinct grains. This is a multi-fact dimensional model (fact constellation) rather than one pure star. Opportunities reference leads; a lead may have multiple opportunities. All date roles reference the date dimension. Customer IDs represent synthetic prospects/accounts, not necessarily paying or newly acquired customers.

## Transformations
1. Aggregate opportunities by lead ID (won_deals, won_revenue_cents).
2. Left join that one-row-per-lead result to lead records.
3. Compute lead, MQL, SQL, distinct won-lead and won-deal counts by campaign and acquisition date.
4. Use the union of lead campaign/date keys and spend keys to retain spend-only and lead-only days.
5. Join the aggregated lead data and campaign spend at one campaign/day grain.
6. Materialize cohort mart and build a campaign and channel summary. Use ratios of sums, not averages of daily rates. DENSE_RANK ranks campaigns by won revenue.

Acquisition cohort attribution: booked revenue from an opportunity is attributed back to its lead's acquisition date, even if the sales close occurs later. It reflects eventual outcomes as of the snapshot, not revenue earned on the report date. No causal attribution, profit or margin is implied. Cost calculations require complete spend coverage; a missing spend row differs from an explicit zero spend. Unknown/zero denominators return NULL.

## KPI definitions
| KPI | Calculation |
|---|---|
| Lead to MQL rate | MQLs / leads |
| MQL to SQL rate | SQLs / MQLs |
| Lead to win rate | Distinct won leads / leads |
| Click-through rate | Clicks / impressions |
| Cost per lead | Spend / leads |
| Cost per won lead | Spend / distinct won leads (not CAC) |
| ROI proxy | (Won revenue - campaign spend) / campaign spend |
| ROAS | Won revenue / ad spend, paid search/social only |

Rates are fractions in CSVs; format as percent in BI. Monetary base fields are integer USD cents; derived cost fields are USD. The generator has multiple opportunities per lead, so won_leads (1,358) differs from won_deals (1,449). True distinct-new-customer CAC requires acquisition status/history not present in this model.

## Verified synthetic totals
- 4,083,951 promotional impressions, 211,433 clicks.
- 17,097 leads, 10,267 MQLs, 5,510 SQLs.
- 1,358 won leads (1,449 won opportunities).
- $152,196.46 accepted marketing spend, $4,928,499.00 accepted won revenue.
- Counts and sums match the approved source, warehouse tables, cohort mart, and selected summary aggregates.
- The severe snapshot was blocked in Phase 5 and cannot replace the warehouse's trusted source.
- 11 new Phase 6 tests + 30 previous tests = 41 passing tests in the local build environment.

## Local execution on Windows (recommended)
Extract this checkpoint into a new folder and open it in VS Code. Requires Python 3.10+ only.
```powershell
python run_phase6.py
```
Or double-click RUN_PHASE_6_WINDOWS.bat. The demo ingests dirty and severe snapshots, checks PASS/BLOCKED outcomes, materializes the current approved batch, inspects counts and runs all regression tests. Outputs: data/warehouse.sqlite, data/bi/mart_campaign_cohort_daily.csv, data/bi/mart_campaign_summary.csv, data/bi/mart_channel_summary.csv, data/bi/publication.json and timestamped logs. Sample cloud-generated CSVs are included in demo/phase6. CSV export writes individual files and a publication manifest after success; it is not an atomic multi-file transaction. Export failure is reported without undoing the committed warehouse. Re-export before using incomplete output.
```sql
SELECT * FROM warehouse_publication;
SELECT campaign_id, leads, won_leads, won_deals, revenue_cents, spend_cents,
       mql_to_sql_rate, cost_per_lead_usd, revenue_rank
FROM mart_campaign_summary ORDER BY revenue_rank,campaign_id;
```

## Optional PostgreSQL + dbt integration
Install Docker Desktop (or connect to a dedicated local Postgres instance) and use a separate Python environment if your Python 3.13 installation has dependency issues. Example PowerShell commands from the project root after Phase 6 locally succeeds:

```powershell
docker compose up -d postgres
docker compose ps
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-postgres.txt
$env:MARKETING_PG_DSN = "postgresql://marketing:marketing_demo_local@127.0.0.1:5433/marketing"
$env:DBT_PASSWORD = "marketing_demo_local"
.venv\Scripts\python.exe -m src.postgres_loader
.venv\Scripts\dbt.exe debug --project-dir dbt --profiles-dir dbt
.venv\Scripts\dbt.exe build --project-dir dbt --profiles-dir dbt
```

The compose instance binds port 5433 to localhost and is for demo use; never reuse its demo password in a shared/production environment. If you customize the password, adjust both connection settings. The optional loader writes facts into a dedicated marketing_warehouse schema atomically and runs the shared cohort SQL to validate counts before commit. dbt sources reference those facts; staging views wrap them; dbt refs build marketing_analytics marts. Built-in unique/not_null checks and singular tests check grain, funnel, opportunity linkage and reconciliation. The SQL model bodies and singular tests were executed by substituting refs and running in SQLite to prove parity with the local SQL. Actual dbt compilation, adapter setup, PostgreSQL execution and Docker integration have **not** been run here; those should be verified on a compatible computer. Individual dbt table builds are not a transaction spanning the whole DAG; production would add versioned schemas and atomic promotion. No external services are used by the local path.

## Next phase
Import the curated campaign-day mart into Power BI, create interactive KPIs, funnel and channel visuals, and expose the quality audit. Use ratios of sums and flag incomplete spend; do not count multiple opportunities as unique customers.
