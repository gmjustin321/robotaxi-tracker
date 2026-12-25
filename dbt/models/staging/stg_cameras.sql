-- One row per camera, with readable names and its local time zone.
select
    id              as camera_id,
    source,
    city            as area,            -- Austin, SF or LA: the collector's region
    name            as camera_name,
    kind            as camera_kind,     -- snapshot (Austin) or video (Caltrans)
    lat,
    lon,
    enabled,
    street,
    city_name       as city,            -- from OpenStreetMap reverse geocoding
    county,
    state,
    zip,
    heading_deg,                        -- which way the camera looks, when you set it in the map
    case when city = 'Austin' then 'America/Chicago' else 'America/Los_Angeles' end as time_zone
from {{ source('collector', 'cameras') }}
