select * from {{ ref('mart_campaign_cohort_daily') }}
where won_leads>sqls or sqls>mqls or mqls>leads or won_deals<won_leads
   or revenue_cents<0 or spend_cents<0
