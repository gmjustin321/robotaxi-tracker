-- One row per NHTSA crash report (latest version), with the company and our vehicle kind worked out.
-- our_kind matches fct_robotaxi_passes.kind where our cameras can see that vehicle: Waymo, Zoox and Tesla's
-- Cybercab. Tesla's Model Y robotaxis look like ordinary cars to the detector, so they get no kind.
with r as (
    select * from {{ source('nhtsa', 'nhtsa_ads_reports') }}
),
named as (
    select
        r.*,
        case
            when reporting_entity ilike 'waymo%'                                    then 'Waymo'
            when reporting_entity ilike 'tesla%'                                    then 'Tesla'
            when reporting_entity ilike 'zoox%'                                     then 'Zoox'
            when reporting_entity ilike 'avride%'                                   then 'Avride'
            when reporting_entity ilike 'cruise%' or reporting_entity ilike 'general motors%' then 'Cruise'
            else 'Other'
        end as company
    from r
)
select
    report_id,
    report_version,
    coalesce(same_incident_id, report_id)                          as incident_key,
    company,
    reporting_entity,
    operating_entity,
    make,
    model,
    case
        when company = 'Waymo'                              then 'waymo'
        when company = 'Zoox'                               then 'zoox'
        when company = 'Avride'                             then 'avride'
        when company = 'Tesla' and model ilike '%cybercab%' then 'cybercab'
    end                                                            as our_kind,
    driver_operator_type,
    driver_operator_type = 'None'                                  as is_driverless,
    incident_month,
    initcap(city)                                                  as city,
    upper(state)                                                   as state,
    initcap(city) = 'Austin' and upper(state) in ('TX', 'TEXAS')   as is_austin,
    crash_with,
    highest_injury,
    highest_injury ~* '^(minor|moderate|serious|fatal)'            as has_injury,
    sv_precrash_movement,
    sv_precrash_movement in ('Stopped', 'Parked')                  as robotaxi_was_stopped,
    nullif(regexp_replace(coalesce(sv_precrash_speed_mph, ''), '[^0-9.]', '', 'g'), '')::numeric as robotaxi_speed_mph,
    roadway_type,
    narrative,
    narrative_cbi = 'Y'                                            as narrative_withheld,
    source_file,
    loaded_at
from named
