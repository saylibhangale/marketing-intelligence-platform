with expected as (
    select (select count(*) from {{ ref('stg_leads') }}) as leads,
           (select coalesce(sum(won_revenue_cents),0) from {{ ref('stg_opportunities') }}) as revenue,
           (select coalesce(sum(spend_cents),0) from {{ ref('stg_campaign_daily') }}) as spend
), actual as (
    select coalesce(sum(leads),0) as leads,coalesce(sum(revenue_cents),0) as revenue,
           coalesce(sum(spend_cents),0) as spend
    from {{ ref('mart_campaign_cohort_daily') }}
)
select e.* from expected e cross join actual a
where e.leads<>a.leads or e.revenue<>a.revenue or e.spend<>a.spend
