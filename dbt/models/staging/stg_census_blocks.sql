-- One row per census block: where it is, jobs located there, workers who live there (LODES 2024).
select
    geoid,
    county,
    lat,
    lon,
    jobs,
    resident_workers,
    year as census_year
from {{ source('census', 'census_blocks') }}
