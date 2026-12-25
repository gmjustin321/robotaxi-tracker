-- One row per robotaxi sighting per score cutoff (the map's 0.8 / 0.9 / 0.95 buttons).
-- A sighting: confirmed by you or Claude, or scoring at least the cutoff and not rejected by you or Claude.
{% set cutoffs = var('map_cutoffs') %}
with cutoffs as (
    {% for c in cutoffs %}select {{ c }}::numeric as cutoff{% if not loop.last %} union all {% endif %}{% endfor %}
)
select
    co.cutoff,
    k.detection_id,
    k.frame_id,
    k.camera_id,
    c.area,
    k.captured_at,
    (k.captured_at at time zone c.time_zone)   as captured_local,
    k.kind,
    k.kind_source,
    k.robotaxi_score,
    k.box_w,
    k.crop_path,
    k.human_label,
    k.travel,
    k.travel_source,
    k.facing,
    now()                                      as built_at
from {{ ref('int_detection_kind') }} k
join {{ ref('stg_cameras') }} c using (camera_id)
cross join cutoffs co
where k.confirmed_robotaxi
   or (k.robotaxi_score >= co.cutoff and not k.rejected)
