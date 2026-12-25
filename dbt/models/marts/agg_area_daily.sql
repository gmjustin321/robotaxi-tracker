-- One row per area per local day: the headline numbers, including robotaxi share of moving traffic.
select
    area,
    local_date,
    count(distinct camera_id) filter (where frames > 0)  as cameras_reporting,
    count(distinct camera_id) filter (where passes > 0)  as cameras_with_pass,
    sum(frames)            as frames,
    sum(moving_vehicles)   as moving_vehicles,
    sum(passes)            as passes,
    sum(waymo)             as waymo,
    sum(zoox)              as zoox,
    sum(cybercab)          as cybercab,
    sum(other)             as other,
    round(100.0 * sum(passes) / nullif(sum(moving_vehicles), 0), 3) as robotaxi_share_pct
from {{ ref('agg_camera_hourly') }}
group by area, local_date
