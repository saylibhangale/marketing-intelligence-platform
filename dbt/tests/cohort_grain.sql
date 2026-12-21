select campaign_id,report_date
from {{ ref('mart_campaign_cohort_daily') }}
group by campaign_id,report_date
having count(*) <> 1
