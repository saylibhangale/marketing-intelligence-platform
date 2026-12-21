-- Aggregate opportunities before joining leads, then join aggregate campaign spend.
-- Preserves days with spend but no leads, and days with leads but no spend row.
WITH opportunity_by_lead AS (
    SELECT lead_id,
           SUM(CASE WHEN status = 'WON' THEN 1 ELSE 0 END) AS won_deals,
           SUM(won_revenue_cents) AS revenue_cents
    FROM {{ ref('stg_opportunities') }}
    GROUP BY lead_id
), leads_by_campaign_day AS (
    SELECT l.campaign_id, l.acquired_date AS report_date,
           COUNT(*) AS leads,
           SUM(CASE WHEN l.mql_date IS NOT NULL THEN 1 ELSE 0 END) AS mqls,
           SUM(CASE WHEN l.sql_date IS NOT NULL THEN 1 ELSE 0 END) AS sqls,
           SUM(CASE WHEN COALESCE(o.won_deals, 0) > 0 THEN 1 ELSE 0 END) AS won_leads,
           SUM(COALESCE(o.won_deals, 0)) AS won_deals,
           SUM(COALESCE(o.revenue_cents, 0)) AS revenue_cents
    FROM {{ ref('stg_leads') }} l
    LEFT JOIN opportunity_by_lead o ON l.lead_id = o.lead_id
    GROUP BY l.campaign_id, l.acquired_date
), campaign_days AS (
    SELECT campaign_id, report_date FROM leads_by_campaign_day
    UNION
    SELECT campaign_id, activity_date FROM {{ ref('stg_campaign_daily') }}
)
SELECT k.report_date, k.campaign_id, c.campaign_name, c.channel, c.region,
       COALESCE(l.leads, 0) AS leads,
       COALESCE(l.mqls, 0) AS mqls,
       COALESCE(l.sqls, 0) AS sqls,
       COALESCE(l.won_leads, 0) AS won_leads,
       COALESCE(l.won_deals, 0) AS won_deals,
       COALESCE(l.revenue_cents, 0) AS revenue_cents,
       p.impressions,
       p.clicks,
       p.spend_cents,
       CASE WHEN p.campaign_id IS NULL THEN 1 ELSE 0 END AS spend_missing
FROM campaign_days k
JOIN {{ ref('stg_campaigns') }} c ON k.campaign_id = c.campaign_id
LEFT JOIN leads_by_campaign_day l
    ON k.campaign_id = l.campaign_id AND k.report_date = l.report_date
LEFT JOIN {{ ref('stg_campaign_daily') }} p
    ON k.campaign_id = p.campaign_id AND k.report_date = p.activity_date
