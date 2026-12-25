-- One row per grabbed image or video clip.
select
    id          as frame_id,
    camera_id,
    captured_at,
    n_vehicles  as vehicles,
    n_new       as moving_vehicles,     -- vehicles not parked: the denominator for share of traffic
    brightness,
    saved_path  as full_frame_path
from {{ source('collector', 'frames') }}
