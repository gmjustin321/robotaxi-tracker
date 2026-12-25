-- One row per robotaxi pass: the same rule as the map.
-- At each camera, frames with sightings are walked in time order. A frame more than pass_gap_minutes after the
-- previous sighting frame starts new passes (one per robotaxi in it). A closer frame adds only robotaxis beyond
-- the previous frame's count, so one robotaxi photographed twice at a red light counts once.
-- Each new pass takes the highest-scoring sightings in its frame. Built separately for each cutoff.
with s as (
    select * from {{ ref('fct_robotaxi_sightings') }}
),

frames as (
    select cutoff, camera_id, frame_id, captured_at, count(*) as n
    from s
    group by cutoff, camera_id, frame_id, captured_at
),

walked as (
    select
        f.*,
        lag(captured_at) over w as prev_at,
        lag(n) over w           as prev_n
    from frames f
    window w as (partition by cutoff, camera_id order by captured_at, frame_id)
),

new_per_frame as (
    select
        cutoff,
        frame_id,
        case
            when prev_at is null
              or captured_at - prev_at > interval '{{ var("pass_gap_minutes") }} minutes' then n
            else greatest(0, n - prev_n)
        end as new_passes
    from walked
),

ranked as (
    select
        s.*,
        row_number() over (partition by s.cutoff, s.frame_id order by s.robotaxi_score desc, s.detection_id) as rank_in_frame
    from s
)

select
    r.cutoff || '-' || r.detection_id               as pass_key,
    r.cutoff,
    r.detection_id                                  as pass_id,     -- the sighting that started the pass
    r.camera_id,
    r.area,
    r.frame_id,
    r.captured_at                                   as passed_at,
    r.captured_local                                as passed_local,
    r.captured_local::date                          as local_date,
    extract(hour from r.captured_local)::int        as local_hour,
    (extract(hour from r.captured_local) >= {{ var('night_start_hour') }}
     or extract(hour from r.captured_local) < {{ var('night_end_hour') }}) as is_night,
    r.kind,
    r.kind_source,
    r.robotaxi_score,
    r.box_w,
    r.travel,
    r.travel_source,
    r.crop_path,
    r.built_at
from ranked r
join new_per_frame n using (cutoff, frame_id)
where r.rank_in_frame <= n.new_passes
