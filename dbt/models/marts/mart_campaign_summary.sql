WITH totals AS (
    SELECT campaign_id, campaign_name, channel, region,
           SUM(leads) AS leads, SUM(mqls) AS mqls, SUM(sqls) AS sqls,
           SUM(won_leads) AS won_leads, SUM(won_deals) AS won_deals,
           SUM(revenue_cents) AS revenue_cents,
           SUM(spend_missing) AS missing_spend_days,
           CASE WHEN SUM(spend_missing)=0 THEN SUM(spend_cents) END AS spend_cents,
           CASE WHEN SUM(spend_missing)=0 THEN SUM(impressions) END AS impressions,
           CASE WHEN SUM(spend_missing)=0 THEN SUM(clicks) END AS clicks
    FROM {{ ref('mart_campaign_cohort_daily') }}
    GROUP BY campaign_id,campaign_name,channel,region
)
SELECT *,
       1.0*mqls/NULLIF(leads,0) AS lead_to_mql_rate,
       1.0*sqls/NULLIF(mqls,0) AS mql_to_sql_rate,
       1.0*won_leads/NULLIF(leads,0) AS lead_to_win_rate,
       1.0*clicks/NULLIF(impressions,0) AS click_through_rate,
       spend_cents/100.0/NULLIF(leads,0) AS cost_per_lead_usd,
       spend_cents/100.0/NULLIF(won_leads,0) AS cost_per_won_lead_usd,
       1.0*(revenue_cents-spend_cents)/NULLIF(spend_cents,0) AS campaign_roi_proxy,
       CASE WHEN channel IN ('Paid Search','Paid Social')
            THEN 1.0*revenue_cents/NULLIF(spend_cents,0) END AS roas,
       DENSE_RANK() OVER(ORDER BY revenue_cents DESC) AS revenue_rank
FROM totals
