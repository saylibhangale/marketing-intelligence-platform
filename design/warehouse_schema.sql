-- Phase 2 warehouse design, compatible with SQLite and PostgreSQL.
-- Blank date strings must be converted to NULL at ingestion.
CREATE TABLE dim_date (
    calendar_date DATE PRIMARY KEY NOT NULL,
    calendar_year INTEGER NOT NULL,
    calendar_month INTEGER NOT NULL CHECK (calendar_month BETWEEN 1 AND 12)
);

CREATE TABLE dim_campaign (
    campaign_id TEXT PRIMARY KEY NOT NULL,
    campaign_name TEXT NOT NULL,
    channel TEXT NOT NULL CHECK (channel IN ('Paid Search', 'Paid Social', 'Email', 'Webinars')),
    region TEXT NOT NULL
);

-- Synthetic prospect/account identity, not proof of a paying customer.
CREATE TABLE dim_customer (
    customer_id TEXT PRIMARY KEY NOT NULL
);

-- Grain: one campaign on one calendar date.
CREATE TABLE fact_campaign_daily (
    campaign_id TEXT NOT NULL REFERENCES dim_campaign(campaign_id),
    activity_date DATE NOT NULL REFERENCES dim_date(calendar_date),
    impressions INTEGER NOT NULL CHECK (impressions >= 0),
    clicks INTEGER NOT NULL CHECK (clicks BETWEEN 0 AND impressions),
    spend_cents BIGINT NOT NULL CHECK (spend_cents >= 0),
    PRIMARY KEY (campaign_id, activity_date)
);

-- Grain: one acquired lead in the latest complete CRM snapshot.
CREATE TABLE fact_lead (
    lead_id TEXT PRIMARY KEY NOT NULL,
    customer_id TEXT NOT NULL REFERENCES dim_customer(customer_id),
    campaign_id TEXT NOT NULL REFERENCES dim_campaign(campaign_id),
    acquired_date DATE NOT NULL REFERENCES dim_date(calendar_date),
    mql_date DATE REFERENCES dim_date(calendar_date),
    sql_date DATE REFERENCES dim_date(calendar_date),
    CHECK (mql_date IS NULL OR mql_date >= acquired_date),
    CHECK (sql_date IS NULL OR (mql_date IS NOT NULL AND sql_date >= mql_date))
);

-- Grain: one sales opportunity in the latest complete sales snapshot.
-- A lead may have zero or many opportunities. Revenue is booked only when won.
-- Across-table validation enforces opportunity creation on/after the lead's SQL date.
CREATE TABLE fact_opportunity (
    opportunity_id TEXT PRIMARY KEY NOT NULL,
    lead_id TEXT NOT NULL REFERENCES fact_lead(lead_id),
    created_date DATE NOT NULL REFERENCES dim_date(calendar_date),
    close_date DATE REFERENCES dim_date(calendar_date),
    status TEXT NOT NULL CHECK (status IN ('OPEN', 'WON', 'LOST')),
    won_revenue_cents BIGINT NOT NULL CHECK (won_revenue_cents >= 0),
    CHECK (close_date IS NULL OR close_date >= created_date),
    CHECK (
        (status = 'OPEN' AND close_date IS NULL AND won_revenue_cents = 0)
        OR (status = 'LOST' AND close_date IS NOT NULL AND won_revenue_cents = 0)
        OR (status = 'WON' AND close_date IS NOT NULL AND won_revenue_cents > 0)
    )
);

CREATE INDEX idx_lead_campaign_date ON fact_lead(campaign_id, acquired_date);
CREATE INDEX idx_opportunity_lead ON fact_opportunity(lead_id);
