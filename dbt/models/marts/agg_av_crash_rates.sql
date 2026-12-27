-- Crashes per 1,000 camera passes, per robotaxi kind and month, in Austin.
-- Exposure = our passes at the default cutoff. If cameras watched only part of a month, passes are scaled up to
-- the full month (passes_est). A rate is given only when both sides are complete enough:
--   crash data:  NHTSA's newest month is still filling in, so it counts only up to the month before it
--   camera data: at least crash_rate_min_days days collected in the month
-- A pass is a robotaxi seen at one of our cameras, not a mile driven: compare kinds and months, not with
-- human-driver crash rates.
with crashes as (
    select our_kind as kind, incident_month as month, count(*) as crashes,
           count(*) filter (where has_injury) as injury_crashes,
           count(*) filter (where robotaxi_was_stopped) as crashes_while_stopped
    from {{ ref('fct_av_crashes') }}
    where our_kind is not null
    group by 1, 2
),
crash_window as (
    select (max(incident_month) - interval '1 month')::date as complete_through
    from {{ ref('stg_nhtsa_ads_reports') }}
),
passes as (
    select kind, date_trunc('month', local_date)::date as month, count(*) as passes
    from {{ ref('fct_robotaxi_passes') }}
    where cutoff = {{ var('pass_cutoff') }} and area = 'Austin' and kind in ('waymo', 'zoox', 'avride', 'cybercab')
    group by 1, 2
),
coverage as (
    select date_trunc('month', local_date)::date as month, count(distinct local_date) as days_observed
    from {{ ref('fct_robotaxi_passes') }}
    where cutoff = {{ var('pass_cutoff') }} and area = 'Austin'
    group by 1
),
grid as (
    select kind, month from crashes
    union
    select kind, month from passes
)
select
    g.month,
    g.kind,
    coalesce(c.crashes, 0)                                                   as crashes,
    coalesce(c.injury_crashes, 0)                                            as injury_crashes,
    coalesce(c.crashes_while_stopped, 0)                                     as crashes_while_stopped,
    coalesce(p.passes, 0)                                                    as passes_seen,
    coalesce(v.days_observed, 0)                                             as days_observed,
    extract(day from (g.month + interval '1 month' - interval '1 day'))::int as days_in_month,
    round(p.passes * extract(day from (g.month + interval '1 month' - interval '1 day')) / nullif(v.days_observed, 0)) as passes_est,
    g.month <= w.complete_through                                            as crash_data_complete,
    coalesce(v.days_observed, 0) >= {{ var('crash_rate_min_days') }}                                       as camera_data_complete,
    case when g.month <= w.complete_through and coalesce(v.days_observed, 0) >= {{ var('crash_rate_min_days') }} and p.passes > 0
         then round(1000.0 * coalesce(c.crashes, 0) * v.days_observed
                    / (p.passes * extract(day from (g.month + interval '1 month' - interval '1 day'))), 2)
    end                                                                      as crashes_per_1000_passes
from grid g
cross join crash_window w
left join crashes  c using (kind, month)
left join passes   p using (kind, month)
left join coverage v on v.month = g.month
