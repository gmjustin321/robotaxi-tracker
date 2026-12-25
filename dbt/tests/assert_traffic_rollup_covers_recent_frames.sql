-- Every frame from the last 2 days (up to the last full hour) must be counted in the traffic rollup.
-- Catches a stalled incremental build before the retention job deletes the raw frames it would have counted.
{{ config(severity='warn') }}
with raw as (
    select camera_id, count(*) as frames from {{ ref('stg_frames') }}
    where captured_at >= date_trunc('hour', now()) - interval '2 days'
      and captured_at <  date_trunc('hour', now()) - interval '1 hour'
    group by 1
), rolled as (
    select camera_id, sum(frames) as frames from {{ ref('agg_camera_traffic_hourly') }}
    where hour_utc at time zone 'UTC' >= date_trunc('hour', now()) - interval '2 days'
      and hour_utc at time zone 'UTC' <  date_trunc('hour', now()) - interval '1 hour'
    group by 1
)
select r.camera_id, r.frames as raw_frames, coalesce(o.frames, 0) as rolled_frames
from raw r left join rolled o using (camera_id)
where coalesce(o.frames, 0) < r.frames
