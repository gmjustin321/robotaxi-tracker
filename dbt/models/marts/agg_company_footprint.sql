-- Where each robotaxi company has been seen, from our own cameras: an observed operating area.
-- Austin is split into ~half-mile squares. For each company and square:
--   regular    = {{ var('footprint_regular_passes') }}+ passes at the default cutoff
--   occasional = {{ var('footprint_min_passes') }} or more (one alone could be a false match)
--   once       = exactly one pass
--   watched  = a camera there sent {{ var('footprint_min_frames') }}+ frames but saw none of this company
-- Squares with no working camera aren't listed: we can't say anything about them.
{% set cell_m = var('footprint_cell_m') %}
with box as (
    select min(lat) - 0.03 as lat0, min(lon) - 0.035 as lon0,
           {{ cell_m }} / 110574.0 as dlat,
           {{ cell_m }} / (111320.0 * cos(radians(avg(lat)))) as dlon
    from {{ ref('stg_cameras') }}
    where area = 'Austin' and lat is not null
),
cams as (
    select c.camera_id, c.frames, c.first_frame_at,
           floor((c.lat - box.lat0) / box.dlat)::int as gi,
           floor((c.lon - box.lon0) / box.dlon)::int as gj
    from {{ ref('dim_cameras') }} c cross join box
    where c.area = 'Austin' and c.lat is not null and c.frames > 0
),
companies as (
    select unnest(array['waymo', 'zoox', 'avride', 'cybercab', 'other']) as kind
),
passes as (
    select camera_id, kind, count(*) as passes, min(passed_at) as first_pass_at, max(passed_at) as last_pass_at
    from {{ ref('fct_robotaxi_passes') }}
    where cutoff = {{ var('pass_cutoff') }} and area = 'Austin'
    group by camera_id, kind
),
cell_kind as (
    select k.kind, c.gi, c.gj,
           count(distinct c.camera_id) as cameras,
           sum(c.frames) as frames,
           coalesce(sum(p.passes), 0) as passes,
           min(p.first_pass_at) as first_pass_at,
           max(p.last_pass_at) as last_pass_at
    from cams c
    cross join companies k
    left join passes p on p.camera_id = c.camera_id and p.kind = k.kind
    group by k.kind, c.gi, c.gj
)
select
    ck.kind || '-' || ck.gi || '-' || ck.gj        as footprint_key,
    ck.kind, ck.gi, ck.gj,
    box.lat0 + ck.gi * box.dlat                    as lat_min,
    box.lat0 + (ck.gi + 1) * box.dlat              as lat_max,
    box.lon0 + ck.gj * box.dlon                    as lon_min,
    box.lon0 + (ck.gj + 1) * box.dlon              as lon_max,
    ck.cameras, ck.frames, ck.passes, ck.first_pass_at, ck.last_pass_at,
    case when ck.passes >= {{ var('footprint_regular_passes') }} then 'regular'
         when ck.passes >= {{ var('footprint_min_passes') }} then 'occasional'
         when ck.passes = 1 then 'once'
         when ck.frames >= {{ var('footprint_min_frames') }} then 'watched'
         else 'too_little_data' end              as status,
    round((({{ cell_m }} / 1609.344) ^ 2)::numeric, 3) as sq_mi
from cell_kind ck cross join box
