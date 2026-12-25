-- One row per camera: location, what it is, and how much it has collected.
with f as (
    select camera_id, sum(frames) as frames, sum(moving_vehicles) as moving_vehicles,
           min(first_frame_at) as first_frame_at, max(last_frame_at) as last_frame_at
    from {{ ref('agg_camera_traffic_hourly') }}     -- permanent rollup: survives raw-frame retention
    group by camera_id
),
p as (
    select camera_id, count(*) as passes, max(passed_at) as last_pass_at
    from {{ ref('fct_robotaxi_passes') }}
    where cutoff = {{ var('pass_cutoff') }}
    group by camera_id
)
select
    c.camera_id, c.area, c.camera_name, c.camera_kind, c.source, c.enabled,
    c.street, c.city, c.county, c.state, c.zip, c.lat, c.lon, c.heading_deg, c.time_zone,
    coalesce(f.frames, 0)            as frames,
    coalesce(f.moving_vehicles, 0)   as moving_vehicles,
    f.first_frame_at,
    f.last_frame_at,
    coalesce(p.passes, 0)            as passes,
    p.last_pass_at
from {{ ref('stg_cameras') }} c
left join f using (camera_id)
left join p using (camera_id)
