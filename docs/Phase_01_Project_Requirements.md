# Phase 1 — Business Requirements

## Project
Marketing Intelligence & Automated Data Quality Platform

## Business scenario
A fictional B2B software company runs Paid Search, Paid Social, Email and Webinar campaigns. Its marketing team measures acquisition and lead progression; sales records opportunity outcomes, and finance needs consistent revenue and marketing cost totals. We will use fabricated data only; no employer/customer records are involved.

## Current-state workflow
1. An analyst collects campaign performance and expenditure files, CRM lead statuses and sales outcomes.
2. They manually combine extracts using campaign and lead identifiers.
3. They check missing records, duplicates, and inconsistent values.
4. They calculate funnel and ROI metrics and deliver reports.
5. When a source is late or incorrect, the team investigates and repeats the process.

These are the fictional scenario's assumptions, not measured operational facts.

## Business problem
Manual ingestion, joining, reconciliation and reporting are repetitive, error-prone and difficult to audit. The business needs a repeatable, trustworthy pipeline so analysts can focus on interpreting results.

## Objective
Build an end-to-end automated daily snapshot workflow that validates and integrates marketing, CRM and sales data, publishes reconciled KPIs, logs exceptions, and makes a failed run visible without replacing the last trusted report.

## Stakeholders
| Stakeholder | Requirement |
| --- | --- |
| Marketing manager | Compare campaign & channel performance, conversion, spend and ROI |
| Sales team | Understand how MQLs progress to SQLs and won deals |
| Finance team | Reconcile cost and attributed revenue to accepted sources |
| Data/analytics engineer | Monitor data quality, recover failed runs and trace data lineage |

## Functional requirements
- FR-01: Accept synthetic campaign master, daily campaign performance/spend, CRM lead status, and sales opportunity/transaction data. Define schemas in Phase 2.
- FR-02: Run a scheduled daily batch and record run ID, input hash, timestamp, status and row counts.
- FR-03: Validate required IDs, data types, allowed stages, dates, uniqueness/grain, relationships and nonnegative costs/revenue.
- FR-04: Quarantine rejected source records with reasons. Reject missing files, invalid schema, invalid campaign master or excessive source rejection.
- FR-05: Join validated source tables using defined business keys without duplicating leads, spend or revenue.
- FR-06: Reconcile raw counts = accepted + rejected, target counts = accepted at each fact grain, and accepted source spend/revenue totals = corresponding published totals.
- FR-07: Publish a campaign analytics mart and a dashboard with date, campaign and channel filters; show conversion, expenditure, revenue, ROAS and ROI.
- FR-08: Retain last successful data/report on failed validation or reconciliation; create a traceable failure record.
- FR-09: Rerunning an identical snapshot does not create duplicate warehouse facts.
- FR-10: Demonstrate pipeline scheduling/retries and failure monitoring using Airflow in the integration track; start locally with a tested Python/SQL path.

## Business metric definitions
| Metric | Definition |
| --- | --- |
| Leads | Distinct eligible lead IDs acquired during selected cohort period |
| Marketing-qualified leads (MQLs) | Acquired leads satisfying the synthetic MQL rules/status |
| Sales-qualified leads (SQLs) | Acquired leads reaching the SQL stage |
| MQL-to-SQL conversion | SQL leads divided by MQL leads |
| Lead-to-win conversion | Distinct acquired leads with a won sales outcome divided by acquired leads |
| CPL | Marketing spend divided by acquired leads |
| CAC | Spend divided by distinct acquired new customers (only if customer/acquisition data reliably supports this; otherwise label cost per won lead) |
| Attributed won revenue | Sum of accepted won revenue linked to attributable leads, using specified customer/lead attribution |
| ROAS | Attributed won revenue divided by advertising spend; restrict to ad channels when reporting ROAS |
| Campaign ROI proxy | (Attributed won revenue - campaign spend) / campaign spend; does not account for all costs, margins, or causal lift |

Use integer USD cents for calculations and null/not applicable when denominator = zero. Report attributed revenue by lead acquisition cohort (not transaction close date), and aggregate spend on campaign calendar dates. These conventions will be visible in the reporting model. Use one explicit synthetic attribution rule, not causal incrementality.

## Nonfunctional requirements
- Reproducible environment and deterministic sample data.
- No real personal information, secret keys, paid API or enterprise-cloud access required for local operation.
- Batch idempotency: same snapshot can be rerun safely.
- Quality/reconciliation evidence retained with every run; meaningful error reasons.
- No unsupported performance or business impact claims: measure actual processing duration and accepted counts on local synthetic data.
- Portable BI export; Power BI Desktop integration is a later step, not a requirement to run the local demo.

## Acceptance criteria (targets, not completed results)
| ID | Criterion | Evidence |
| --- | --- | --- |
| AC-01 | Process a realistic demo snapshot of at least 10,000 leads | Run log and source manifest |
| AC-02 | Raw = accepted + quarantined for every source | Reconciliation report |
| AC-03 | Accepted spend and revenue match corresponding mart totals exactly | SQL tests and reconciliation |
| AC-04 | Missing schema/source or >2% invalid rows in any one transactional feed blocks publishing | Failure demonstration and unchanged prior good warehouse |
| AC-05 | Duplicate replay produces no duplicate facts | Same snapshot rerun and uniqueness checks |
| AC-06 | Every quarantined record has source and rejection reason | Quarantine report |
| AC-07 | Dashboard metrics can be filtered by date/channel/campaign and match SQL calculations | Dashboard and independent query |
| AC-08 | A daily schedule and failure monitoring are configured and demonstrated in the integration environment | Airflow run evidence |

## Initial scope
In: synthetic deterministic data, Python ingestion, CSV/raw staging, PostgreSQL target (SQLite local development), SQL/dbt transformations, quality tests, Airflow orchestration/configuration, and BI-ready dataset/dashboard.
Out initially: live ad/CRM authentication, streaming, production cloud infrastructure, personal information, profit-margin modelling and experiments/incrementality. Add live API connections only when credentials/access and scope are decided.

## Delivery sequence
1. Business requirements (this document).
2. Source data contract, dimensional modelling and architecture.
3. Generate source datasets and validate schemas.
4. Implement extraction and staging.
5. Build transformations, validation, quarantine, and reconciliation.
6. Publish warehouse and marketing metrics.
7. Build reporting and verify metrics.
8. Configure orchestration, monitoring, failure handling, and tests.
9. Test the integration/deployment track; document unverified items.
10. Demonstrate the complete workflow and record verification evidence.
