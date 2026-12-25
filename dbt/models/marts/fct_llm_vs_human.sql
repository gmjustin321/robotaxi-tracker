-- Crops both you and Claude labeled: did Claude agree? This is the LLM layer's measured accuracy.
with d as (
    select * from {{ ref('stg_detections') }}
    where human_label is not null and llm_label is not null
)
select
    detection_id,
    camera_id,
    captured_at,
    human_label,
    human_kind,
    llm_label,
    llm_kind,
    llm_conf,
    llm_conf >= {{ var('llm_trust_conf') }} as llm_trusted,
    case
        when human_label = 'not_av' then llm_label = 'not_robotaxi'
        when human_label = 'av' and human_kind is not null then llm_kind = human_kind
        when human_label = 'av' then llm_label not in ('not_robotaxi', 'cant_tell')
        else null
    end as agrees
from d
