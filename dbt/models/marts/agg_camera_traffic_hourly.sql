-- Traffic each camera saw, per UTC hour: the permanent record of frames and vehicles.
-- Incremental: each run re-adds only the last few hours and never deletes older ones, so the counts survive
-- after the collector's retention job deletes raw frames (after CAMPROBE_KEEP_ROWS_DAYS, 90 by default).
-- full_refresh=false: even `dbt build --full-refresh` won't rebuild it from the (partly deleted) raw rows.
{{ config(materialized='incremental', unique_key=['camera_id', 'hour_utc'],
          incremental_strategy='delete+insert', full_refresh=false) }}
select
    camera_id,
    date_trunc('hour', captured_at at time zone 'UTC')  as hour_utc,
    count(*)                                            as frames,
    sum(vehicles)                                       as vehicles,
    sum(moving_vehicles)                                as moving_vehicles,
    min(captured_at)                                    as first_frame_at,
    max(captured_at)                                    as last_frame_at,
    now()                                               as built_at
from {{ ref('stg_frames') }}
{% if is_incremental() %}
where captured_at >= (select coalesce(max(hour_utc), '1970-01-01'::timestamp) at time zone 'UTC'
                      from {{ this }}) - interval '{{ var("traffic_reprocess_hours") }} hours'
{% endif %}
group by 1, 2
