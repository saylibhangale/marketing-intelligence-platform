# Phase 2 — System Architecture & Data Modelling

## Design decision
Extend the Phase 1 requirements with a new, independent sales opportunity feed. The previous quick prototype embedded won revenue in lead records; this design will replace that simplification in later phases. Phase 2 contains a tested schema and SQL proof of concept, not a deployed production pipeline.

## Target system architecture

```mermaid
flowchart TD
  A[Campaign master CSV] --> E[Raw snapshot landing]
  B[Campaign activity and spend CSV] --> E
  C[CRM leads CSV] --> E
  D[Sales opportunities CSV] --> E
  E --> F[Python validation and quarantine]
  F --> G{Quality and reconciliation gate}
  G -->|Pass| H[Atomic warehouse snapshot]
  G -->|Fail| I[Failure audit + last good report retained]
  H --> J[SQL/dbt campaign cohort mart]
  J --> K[Power BI CSV and dashboard]
  L[Airflow scheduler] -. orchestrates .-> E
  L -. orchestrates .-> F
  L -. orchestrates .-> J
```

The ingestion files simulate source system exports; REST API ingestion is a future extension. We start with SQLite for dependency-free testing, then use PostgreSQL as the integration warehouse. Airflow controls dependency scheduling; dbt manages SQL transformation and data tests. Neither is needed to prove this schema.

## Source data contracts (CSV, UTF-8, one header row)
All source files in one batch are full snapshots as of the same declared date, not delta feeds. The synthetic generator in Phase 3 will write a manifest with snapshot date, input names, row counts and hashes. All dates use YYYY-MM-DD and must be no later than the snapshot date. Empty strings for optional dates become SQL NULL. Monetary values are integer USD cents; not floats. Required IDs are non-empty stable synthetic strings. There is no identifying personal information.

### campaigns.csv — one row per campaign
| Field | Type | Rule |
|---|---|---|
| campaign_id | Text | Primary key, required |
| campaign_name | Text | Required |
| channel | Text | Paid Search / Paid Social / Email / Webinars |
| region | Text | Required; e.g. US, Canada, UK |

### campaign_daily.csv — one row per campaign per activity date
| Field | Type | Rule |
|---|---|---|
| campaign_id | Text | Exists in campaigns |
| activity_date | Date | Required, composite key with campaign_id |
| impressions | Integer | Nonnegative promotional exposure count |
| clicks | Integer | 0 to impressions |
| spend_cents | Integer | Nonnegative cost in USD cents |

Impressions/clicks are modeled promotional activity in the demo. Their real platform definitions may differ by channel; this is not a claim that all ad/email/webinar platforms report identical metrics.

### leads.csv — one row per CRM lead
| Field | Type | Rule |
|---|---|---|
| lead_id | Text | Primary key, required |
| customer_id | Text | Required stable synthetic prospect/account ID; repeats across leads are allowed |
| campaign_id | Text | Exists in campaigns |
| acquired_date | Date | Required |
| mql_date | Date | Nullable; >= acquired_date |
| sql_date | Date | Nullable; requires mql_date and >= mql_date |

Stages are derived from whether milestone dates exist, as of the snapshot. One campaign is attributed per lead in this simplified model. No multi-touch ranking or incremental lift is inferred.

### opportunities.csv — one row per sales opportunity
| Field | Type | Rule |
|---|---|---|
| opportunity_id | Text | Primary key, required |
| lead_id | Text | References a validated SQL lead |
| created_date | Date | >= referenced lead's sql_date |
| close_date | Date | Required for WON/LOST; null for OPEN; >= created_date |
| status | Text | OPEN / WON / LOST |
| won_revenue_cents | Integer | Positive when WON; zero otherwise |

This is modeled booked won revenue, not invoice-level cash or profit. A lead can have zero, one, or multiple opportunities. Finance cannot infer actual payment dates from these fields.

## Warehouse: dimensional model with shared dimensions

```mermaid
erDiagram
    DIM_CAMPAIGN ||--o{ FACT_CAMPAIGN_DAILY : has
    DIM_CAMPAIGN ||--o{ FACT_LEAD : attributed_to
    DIM_CUSTOMER ||--o{ FACT_LEAD : has
    DIM_DATE ||--o{ FACT_CAMPAIGN_DAILY : activity_date
    DIM_DATE ||--o{ FACT_LEAD : acquired_date
    FACT_LEAD ||--o{ FACT_OPPORTUNITY : generates
    DIM_DATE ||--o{ FACT_OPPORTUNITY : created_date
```

Three dimensions: dim_date (one row per calendar date), dim_campaign (one row per campaign), dim_customer (one row per synthetic account ID, derived from validated leads). Dates are role-playing dimensions: acquisition, qualification, creation and close dates reference the same calendar.

Three facts:
- fact_campaign_daily: campaign_id + activity_date, impressions/clicks/spend.
- fact_lead: lead_id, acquisition and milestone dates.
- fact_opportunity: opportunity_id, lead_id, status, won revenue.

This is a multi-fact dimensional model with an explicit lead-to-opportunity link (not one pure star). It accommodates the real one-to-many relationships. A reporting mart has exactly one row per campaign and acquisition/activity calendar date.

## Cardinality and fanout
A campaign can have many leads; a customer can have many leads; one lead can have many opportunities. A campaign/day can have at most one spend row.

Example: campaign C101 has $100 spend on September 1. Leads L1 and L2 were acquired. L1 has two won opportunities ($300 and $200); L2 has no opportunity. Naively joining spend to leads and opportunities yields 3 rows, $300 summed spend and 3 counted lead rows. Correct result is 2 leads, 1 won lead, 2 won opportunities, $500 revenue, $100 spend.

Use opportunity aggregation by lead_id, then lead aggregation by (campaign_id, acquired_date), then join to one campaign/day spend row. Use the union of campaign/day keys to retain spend-only and lead-only days. A day with missing spend has NULL spend (not zero) plus a spend_missing flag. Do not calculate cost/ROI on an incomplete spend group. Legitimately zero spend requires an explicit source row.

## Attribution and metric semantics
- Opportunities inherit the lead's campaign and acquisition date; revenue appears in the acquisition-date cohort even if a sale closes later. This is not recognized revenue by close date.
- All metrics describe the latest snapshot, so historical cohort results may evolve as opportunities mature.
- MQLs and SQLs count distinct qualified leads; won_leads count distinct leads with >=1 won opportunity, while won_deals count opportunities. Those differ.
- A customer/account can have multiple leads. Aggregated campaign-day lead counts cannot support company-wide distinct-new-customer CAC without reliable new-customer information. Initially report cost per won lead instead of CAC.
- Conversion rates are ratios of sums, never simple averages of daily rates.
- ROAS uses paid ad campaigns only; ROI proxy does not capture full cost/margin or causal impact. Exclude/flag incomplete spend coverage and treat zero denominators as undefined.

## Raw, staging, warehouse and mart layers
| Layer | Purpose |
|---|---|
| Raw | Immutable source files, manifest, run IDs and timestamps |
| Staging | Parse, standardize, validate; retain accepted rows; record rejected rows and reasons |
| Warehouse | Typed facts/dimensions, constraints, atomic snapshot load |
| Mart | Business-grain aggregates and BI export |

Snapshot acceptance checks: missing/bad schema or invalid campaign master fails; each fact feed must have <=2% rejected rows, raw = accepted + quarantined, warehouse row counts match accepted rows, campaign spend and won revenue totals reconcile exactly. A failed parent record means dependent child facts are invalid/orphaned and quarantined. A validated SQL lead must precede its opportunity. All fatal conditions and cross-table checks are for implementation in Phase 4–5, not enforced by the Phase 2 DDL alone.

## Phase 2 executable evidence
- warehouse_schema.sql creates the six warehouse tables and keys/constraints.
- campaign_cohort_mart.sql defines the aggregation-before-join query.
- test_design.py exercises the SQL in an in-memory SQLite database.

Run: `python -m unittest -v test_design`

Expected 8 successful tests: multiple opportunities do not duplicate lead or spend; spend-only day survives; lead-only day flags missing spend; row/revenue/spend reconciliation; PK duplicate detection, FK orphan detection, stage order, and open deal revenue rule.

PostgreSQL-compatible syntax is intended; PostgreSQL execution will be verified separately later. The older prototype pipeline has not been migrated yet; this model is the approved target proposal for Phase 3 onward.

## Next phase
Implement the deterministic four-file dataset generator and snapshot manifest, including realistic cross-table relationships and controlled bad-record fixtures. Do not begin ingestion until the generator is reproducible and its file contract is validated.
