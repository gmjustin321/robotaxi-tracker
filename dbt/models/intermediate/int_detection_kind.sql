-- The trust rules, written once: your label first, then Claude at >= llm_trust_conf, then the scores.
with d as (
    select * from {{ ref('stg_detections') }}
),

rules as (
    select
        d.*,
        (human_label is null
         and coalesce(llm_conf, 0) >= {{ var('llm_trust_conf') }}
         and coalesce(llm_label, 'cant_tell') <> 'cant_tell')          as llm_trusted,
        case
            when coalesce(cybercab_score, 0) > av_score then 'cybercab'
            when coalesce(avride_prob, 0) >= greatest(coalesce(zoox_prob, 0), 1 - coalesce(zoox_prob, 0) - coalesce(avride_prob, 0)) then 'avride'
            when coalesce(zoox_prob, 0) >= {{ var('zoox_cut') }} then 'zoox'
            else 'waymo'
        end                                                             as model_kind
    from d
)

select
    rules.*,
    -- 'other' from a label means a robotaxi of none of the named companies; so far those were all Avride,
    -- so where the scores also say Avride, call it that
    case when coalesce(human_kind, case when llm_trusted then llm_kind end) = 'other' and model_kind = 'avride' then 'avride'
         else coalesce(human_kind, case when llm_trusted then llm_kind end, model_kind) end as kind,
    case
        when human_kind is not null then 'human'
        when llm_trusted and llm_kind is not null then 'llm'
        else 'model'
    end                                                                 as kind_source,
    -- counts as a robotaxi at any cutoff: you said so, or Claude did with confidence
    (coalesce(human_label = 'av', false) or (llm_trusted and llm_kind is not null))      as confirmed_robotaxi,
    -- never counts: you or a confident Claude said it isn't one
    (coalesce(human_label = 'not_av', false) or (llm_trusted and coalesce(llm_label = 'not_robotaxi', false))) as rejected
from rules
