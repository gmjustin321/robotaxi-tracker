-- One row per detected vehicle, with its scores, labels and direction.
select
    id              as detection_id,
    frame_id,
    camera_id,
    captured_at,
    cls             as vehicle_class,
    box_w,
    box_h,
    crop_path,
    av_score,                                               -- sensor-kit robotaxi score (Waymo, Zoox)
    cybercab_score,
    zoox_prob,
    avride_prob,                                            -- Avride (Hyundai Ioniq 5) vs Waymo / Zoox
    greatest(av_score, coalesce(cybercab_score, 0)) as robotaxi_score,
    label           as human_label,                         -- av / not_av, from the map or labeling page
    label_kind      as human_kind,                          -- waymo / zoox / cybercab / other
    llm_label,                                              -- Claude's answer
    llm_kind,
    llm_conf,
    llm_reason,
    travel,
    travel_source,
    facing
from {{ source('collector', 'detections') }}
