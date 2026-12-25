-- One row per Austin camera: what's around it (jobs and resident workers within a radius, from the Census)
-- next to how many robotaxis it saw. Used to ask: do robotaxis go where the jobs are?
{% set r = var('context_radius_m') %}
with cams as (
    select camera_id, street, zip, lat, lon, frames, moving_vehicles, passes, first_frame_at, last_frame_at
    from {{ ref('dim_cameras') }}
    where area = 'Austin' and lat is not null and frames > 0
),
near as (
    select c.camera_id,
           sum(b.jobs) as jobs_nearby,
           sum(b.resident_workers) as resident_workers_nearby
    from cams c
    join {{ ref('stg_census_blocks') }} b
      on b.lat between c.lat - {{ r }} / 110574.0 and c.lat + {{ r }} / 110574.0
     and b.lon between c.lon - {{ r }} / 95000.0 and c.lon + {{ r }} / 95000.0
    where sqrt(((b.lat - c.lat) * 110574) ^ 2 + ((b.lon - c.lon) * 111320 * cos(radians(c.lat))) ^ 2) <= {{ r }}
    group by c.camera_id
)
select
    c.camera_id, c.street, c.zip, c.lat, c.lon,
    coalesce(n.jobs_nearby, 0)               as jobs_nearby,
    coalesce(n.resident_workers_nearby, 0)   as resident_workers_nearby,
    c.frames, c.moving_vehicles, c.passes,
    round(1000.0 * c.passes / nullif(c.frames, 0), 2)           as passes_per_1000_frames,
    round(1000.0 * c.passes / nullif(c.moving_vehicles, 0), 2)  as passes_per_1000_vehicles,
    ntile(4) over (order by coalesce(n.jobs_nearby, 0))              as jobs_quartile,
    ntile(4) over (order by coalesce(n.resident_workers_nearby, 0))  as residents_quartile
from cams c
left join near n using (camera_id)
