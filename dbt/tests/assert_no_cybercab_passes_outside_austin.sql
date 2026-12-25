-- Tesla's Cybercab only operates in Austin, so a Cybercab pass anywhere else is a false match.
-- Warn rather than fail: it flags a known model weakness (tiny freeway crops) without blocking the build.
{{ config(severity='warn') }}
select pass_id, camera_id, area, passed_at, box_w, robotaxi_score, crop_path
from {{ ref('fct_robotaxi_passes') }}
where kind = 'cybercab' and area <> 'Austin' and cutoff = {{ var('pass_cutoff') }}
