-- Every model score must be a probability.
select detection_id, av_score, cybercab_score, zoox_prob
from {{ ref('stg_detections') }}
where av_score not between 0 and 1
   or cybercab_score not between 0 and 1
   or zoox_prob not between 0 and 1
