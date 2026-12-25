-- Jobs and resident workers per square mile on a grid of ~0.25-mile squares around the Austin cameras.
-- The map draws this as its Jobs / Residents layer.
{% set cell_m = var('grid_cell_m') %}
with box as (
    select min(lat) - 0.03 as lat0, max(lat) + 0.03 as lat1,
           min(lon) - 0.035 as lon0, max(lon) + 0.035 as lon1,
           {{ cell_m }} / 110574.0 as dlat,
           {{ cell_m }} / (111320.0 * cos(radians(avg(lat)))) as dlon
    from {{ ref('stg_cameras') }}
    where area = 'Austin' and lat is not null
),
cells as (
    select floor((b.lat - box.lat0) / box.dlat)::int as gi,
           floor((b.lon - box.lon0) / box.dlon)::int as gj,
           sum(b.jobs) as jobs,
           sum(b.resident_workers) as resident_workers
    from {{ ref('stg_census_blocks') }} b
    cross join box
    where b.lat between box.lat0 and box.lat1 and b.lon between box.lon0 and box.lon1
    group by 1, 2
)
select
    c.gi || '-' || c.gj                          as cell_id,
    box.lat0 + c.gi * box.dlat                   as lat_min,
    box.lat0 + (c.gi + 1) * box.dlat             as lat_max,
    box.lon0 + c.gj * box.dlon                   as lon_min,
    box.lon0 + (c.gj + 1) * box.dlon             as lon_max,
    c.jobs,
    c.resident_workers,
    round(c.jobs / ({{ cell_m }} / 1609.344) ^ 2)             as jobs_per_sq_mi,
    round(c.resident_workers / ({{ cell_m }} / 1609.344) ^ 2) as residents_per_sq_mi
from cells c
cross join box
