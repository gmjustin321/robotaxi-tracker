-- Until crash months and camera months overlap, compare shares: each kind's share of Austin robotaxi crashes in
-- NHTSA's last 3 complete months against its share of our camera passes (all days collected so far).
-- Assumes each company's activity mix didn't change much between those months. ratio > 1 = more crashes than
-- its share of passes would suggest. Tesla Model Y robotaxis are listed for completeness: our cameras can't
-- tell them from ordinary cars, so they have no pass share.
with w as (
    select (max(incident_month) - interval '1 month')::date as last_month
    from {{ ref('stg_nhtsa_ads_reports') }}
),
crashes as (
    select coalesce(our_kind, case when company = 'Tesla' then 'tesla_model_y' else lower(company) end) as kind,
           count(*) as crashes
    from {{ ref('fct_av_crashes') }} cross join w
    where incident_month between (w.last_month - interval '2 months')::date and w.last_month
      and company in ('Waymo', 'Zoox', 'Avride', 'Tesla')
    group by 1
),
passes as (
    select kind, count(*) as passes
    from {{ ref('fct_robotaxi_passes') }}
    where cutoff = {{ var('pass_cutoff') }} and area = 'Austin' and kind in ('waymo', 'zoox', 'avride', 'cybercab')
    group by 1
),
j as (
    select kind, coalesce(c.crashes, 0) as crashes, p.passes
    from crashes c full join passes p using (kind)
)
select
    j.kind,
    (w.last_month - interval '2 months')::date                                   as crash_months_from,
    w.last_month                                                                  as crash_months_to,
    j.crashes,
    -- shares are among the kinds our cameras can count (Model Y crashes are left out of them)
    case when j.passes is not null then round(100.0 * j.crashes / nullif(sum(j.crashes) filter (where j.passes is not null) over (), 0), 1) end
                                                                                  as crash_share_pct,
    j.passes,
    round(100.0 * j.passes / nullif(sum(j.passes) over (), 0), 1)                 as pass_share_pct,
    round((1.0 * j.crashes / nullif(sum(j.crashes) filter (where j.passes is not null) over (), 0))
          / nullif(1.0 * j.passes / nullif(sum(j.passes) over (), 0), 0), 2)      as crash_to_pass_ratio
from j cross join w
