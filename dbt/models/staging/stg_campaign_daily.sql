select * from {{ source('warehouse', 'fact_campaign_daily') }}
