-- Deduplication can only remove sightings, never add them.
with s as (select cutoff, camera_id, count(*) n from {{ ref('fct_robotaxi_sightings') }} group by 1, 2),
     p as (select cutoff, camera_id, count(*) n from {{ ref('fct_robotaxi_passes') }} group by 1, 2)
select p.cutoff, p.camera_id, p.n as passes, s.n as sightings
from p left join s using (cutoff, camera_id)
where p.n > coalesce(s.n, 0)
