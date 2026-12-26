-- One row per self-driving crash in Austin per company. A crash reported by two companies for the same vehicle
-- (GM and Cruise did this) counts once; NHTSA links those reports with the same incident ID. A fleet operator's
-- own report of a robotaxi company's car (company 'Other', e.g. an I-Pace) is dropped when that company reported too.
with r0 as (
    select *, count(*) filter (where company <> 'Other') over (partition by incident_key) as named_reports
    from {{ ref('stg_nhtsa_ads_reports') }}
    where is_austin
),
r as (
    select * from r0 where not (company = 'Other' and named_reports > 0)
)
select
    incident_key || '|' || company                     as crash_key,
    incident_key,
    company,
    max(our_kind)                                      as our_kind,
    max(model)                                         as model,
    min(incident_month)                                as incident_month,
    bool_or(is_driverless)                             as is_driverless,
    bool_or(has_injury)                                as has_injury,
    max(highest_injury)                                as highest_injury,
    max(crash_with)                                    as crash_with,
    bool_or(robotaxi_was_stopped)                      as robotaxi_was_stopped,
    max(robotaxi_speed_mph)                            as robotaxi_speed_mph,
    max(sv_precrash_movement)                          as robotaxi_movement,
    count(*)                                           as reports,
    max(narrative)                                     as narrative
from r
group by incident_key, company
