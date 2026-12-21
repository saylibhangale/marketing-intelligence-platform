select * from {{ source('warehouse', 'fact_lead') }}
