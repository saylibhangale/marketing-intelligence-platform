select o.* from {{ ref('stg_opportunities') }} o
left join {{ ref('stg_leads') }} l on o.lead_id=l.lead_id
where l.lead_id is null or l.sql_date is null or o.created_date<l.sql_date
