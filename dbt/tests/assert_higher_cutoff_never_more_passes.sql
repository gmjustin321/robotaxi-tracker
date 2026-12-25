-- Raising the cutoff can only drop sightings, so total passes must not go up.
with t as (select cutoff, count(*) n from {{ ref('fct_robotaxi_passes') }} group by cutoff)
select a.cutoff, a.n, b.cutoff as higher_cutoff, b.n as higher_n
from t a join t b on b.cutoff > a.cutoff
where b.n > a.n
