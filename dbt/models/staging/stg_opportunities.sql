select * from {{ source('warehouse', 'fact_opportunity') }}
