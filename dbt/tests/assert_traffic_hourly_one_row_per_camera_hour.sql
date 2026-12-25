-- The traffic rollup must have one row per camera per hour, or counts would double.
select camera_id, hour_utc, count(*) as rows
from {{ ref('agg_camera_traffic_hourly') }}
group by 1, 2
having count(*) > 1
