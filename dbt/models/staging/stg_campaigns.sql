select * from {{ source('warehouse', 'dim_campaign') }}
