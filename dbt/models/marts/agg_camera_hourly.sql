-- One row per camera per local hour: traffic seen and robotaxi passes by company.
with cams as (
    select camera_id, area, time_zone from {{ ref('stg_cameras') }}
),
traffic as (   -- from the permanent hourly rollup, so it still works after raw frames are deleted
    select t.camera_id,
           (t.hour_utc at time zone 'UTC') at time zone c.time_zone as local_hour_start,
           t.frames,
           t.moving_vehicles
    from {{ ref('agg_camera_traffic_hourly') }} t
    join cams c using (camera_id)
),
passes as (
    select camera_id,
           date_trunc('hour', passed_local)                 as local_hour_start,
           count(*)                                         as passes,
           count(*) filter (where kind = 'waymo')           as waymo,
           count(*) filter (where kind = 'zoox')            as zoox,
           count(*) filter (where kind = 'avride')          as avride,
           count(*) filter (where kind = 'cybercab')        as cybercab,
           count(*) filter (where kind = 'other')           as other
    from {{ ref('fct_robotaxi_passes') }}
    where cutoff = {{ var('pass_cutoff') }}
    group by 1, 2
)
select
    t.camera_id,
    c.area,
    t.local_hour_start,
    t.local_hour_start::date                 as local_date,
    extract(hour from t.local_hour_start)::int as local_hour,
    t.frames,
    t.moving_vehicles,
    coalesce(p.passes, 0)   as passes,
    coalesce(p.waymo, 0)    as waymo,
    coalesce(p.zoox, 0)     as zoox,
    coalesce(p.avride, 0)   as avride,
    coalesce(p.cybercab, 0) as cybercab,
    coalesce(p.other, 0)    as other
from traffic t
join cams c using (camera_id)
left join passes p using (camera_id, local_hour_start)
