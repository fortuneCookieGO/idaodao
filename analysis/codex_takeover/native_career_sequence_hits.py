"""Actual settled Entry stages, never infer full hits from the final packet.

The caller's detached Builder and its one Store own this scene-local ledger.
Only a sealed original sequence can prove its physical stage budget. A full
hit requires one same living-spawn identity hit in every damaging stage.
"""
import hashlib, os
from native_career_state_patch import _freeze
from native_career_phase_sources import can_damage,profile_key
import native_career_sequence as sequence

NS='career_sequence_hits'


def hit_budget(e,phase,context):
    source=phase.get('career_sequence')
    if source is None:return None
    sequence.resolve_phase_row(e,phase,context)
    plan=source.sequence.plan;stages=plan['stages']
    # 同一原始序列的每个目标共用阶段预算；仍按完整可变profile和已校验序列失效。
    budget_key=(source.sequence.payload_sha256,profile_key(e))
    cached=e.__dict__.get('_career_sequence_hit_budget')
    if cached is None or cached[0]!=budget_key:
        cached=(budget_key,tuple(i for i,s in enumerate(stages,1)if can_damage(e,s['row'])))
        e._career_sequence_hit_budget=cached
    return cached[1]


def record(e,phase,state,context,primary,*,budget=None):
    from native_changsheng_five_source import completion as manual_input_completion
    manual=manual_input_completion(e,phase,state,context,primary)
    if manual is not None:return manual
    expected=hit_budget(e,phase,context) if budget is None else budget
    if expected is None:return {}
    ordinal=phase['ordinal']
    if ordinal not in expected:return {}
    scope=tuple(context['scope'])
    key=hashlib.sha256(repr(_freeze((scope,phase['root'],phase['flow'],phase['generation']))).encode()).hexdigest()
    ledger=state.setdefault('status',{}).setdefault(NS,{})
    node=ledger.setdefault(key,dict(scope=scope,root=phase['root'],flow=phase['flow'],
        generation=phase['generation'],expected=list(expected),stages={}))
    if (tuple(node['scope'])!=scope or node['expected']!=list(expected)
        or node['generation']!=phase['generation']):raise ValueError('Actual sequence hit budget changed')
    stage=node['stages'].setdefault(str(ordinal),dict(settled=True,targets={}))
    actor=context.get('target');spawn=context.get('target_generation')
    if primary is not None:
        if type(actor)is not int or type(spawn)is not int or spawn<=0:raise ValueError('Actual sequence hit spawn identity required')
        identity=str(actor)+':'+str(spawn);positive=primary['damage']>0
        old=stage['targets'].get(identity)
        if old is not None and old is not positive:raise ValueError('Actual settled sequence outcome changed')
        stage['targets'][identity]=positive
    complete=ordinal==expected[-1]and all(str(i)in node['stages']for i in expected)
    common=None
    if complete:
        for i in expected:
            hits={a for a,v in node['stages'][str(i)]['targets'].items()if v is True}
            common=hits if common is None else common&hits
    _limit=16 if os.environ.get('TD_FAST_MOVEMENT')=='1' else 128
    while len(ledger)>_limit:ledger.pop(next(iter(ledger)))
    return dict(sequence_complete=complete,complete_hit=bool(complete and common),
        sequence_completion_origin='all actual source-bound damaging stages settled;complete_hit requires same target spawn in every stage')
