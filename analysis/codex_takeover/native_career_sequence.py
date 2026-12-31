"""Opt-in, detached adaptation of career proposals to actual Entry schedules.

No hidden child is learned. Ordinary legacy roots retain their audited base
branch/postpone policy; old Basic input groups and78 families stay unchanged.
prepare does not install pending/issued/CD/serial. The existing socket owner's
single Store success precedes committed and the ordinary Entry installation.
Unsupported named branches remain explicit deferred records.
"""
from __future__ import annotations
from collections import OrderedDict
from dataclasses import dataclass,field,fields as dcfields,is_dataclass,replace
import copy
import hashlib
import json
import math
import os
import types
from native_career_mechanic_state import MechanicPlan,NAMESPACE,copy_transient_state,profile_fingerprint
from native_career_state_patch import _serialized_hash, clone_plain as _clone_plain, _rs_hash_py_graph
from native_skill_cooldowns import binding,build_skill_cooldown
from native_entry_skills import duration,damaging,args,RESOURCE_INDEX
from skill_phase_policy import POSTPONE_MS,POSTPONE_OPEN_ROUTINE
from skill_cast_routines import DEFAULT
from native_career_action_read import now as action_now

_SEAL=object();POLICY='offline-description-entry-sequence-v1'
# Exact module-owned status names, not any status from another ability. The
# namespace is already owned by the existing controller/scope; a new action
# alone cannot manufacture a second-cast permission.
LEASES={
0:{18109501:('shouzhong_array',),18110001:('shangshan_pursuit',),
   18150001:('daquying_second',),18150010:('daquying_second',)},
1:{16102001:('wuhen_recast',),16107001:('fenglei_recast',)},
2:{15301001:('cloud_combo',),15306001:('fulong_combo',),15307001:('sky_repeat',),15308001:('arrow_repeat',),
   15322441:('longgang_second',),15322450:('longgang_second',)},
3:{13112001:('jianghu_second',),13110001:('drunken_second',),13103001:('lixian_second',)},
4:{14103001:('baoyu',),14122001:('qianji',)},
5:{17150001:('jihun_second',),17150011:('jihun_second',)},
6:{11003101:('bodhi_window',),11009001:('luohan_window',)},
7:{12106001:('spin_blink',),12108001:('spin_blink',),12111001:('umbrella_return',),12121001:('rush_second',),12110001:('@shun_until',)},
8:{19030001:('canghai_pending',)},
9:{20004001:('taxue',),20009001:('tiandi',)},
10:{11123101:('short_window:11123101',),11124001:('taotie_second',),11131001:('guard_counter',)},
11:{11141032:('guard_follow',)},
12:{11150301:('qiwu',),11150702:('right_second',),11151401:('blood_second','blood_from_escape'),
    11151301:('guard_retreat','guard_counter'),11151101:('fengling','core_pending'),11152001:('shadow',)},
13:{11160601:('liuyun_second',),11160901:('guan_second',),11160101:('guizhen_manual',)},
}
RECAST_KINDS=frozenset(('owned_recast','allow_recast','cast_admission_override'))
BRANCH_KINDS=frozenset(('select_stage','entry_branch','sequence_request','channel_schedule','delegate_sequence','sequence_variant_request'))

def _num(v,name,low=0,high=2**31-1):
    if type(v)not in(int,float)or not math.isfinite(v)or not low<=v<=high:raise ValueError('Invalid career sequence '+name)
    return v
def _canonical(v):
    if v is None or type(v)in(bool,int,str):return v
    if type(v)is float:
        if math.isnan(v):raise ValueError('NaN sequence payload')
        return repr(v)
    if type(v)is bytes:return {'bytes':v.hex()}
    if type(v)in(list,tuple):return [_canonical(x)for x in v]
    if type(v)is dict:
        # _canonical_sha sorts the string keys once when it encodes the complete payload.
        return {str(k):_canonical(x) for k,x in v.items() if k!='_career_sequence'}
    if is_dataclass(v):return {'class':type(v).__module__+'.'+type(v).__name__,'fields':{f.name:_canonical(getattr(v,f.name))for f in dcfields(v)}}
    raise ValueError('Unsupported opaque sequence payload '+type(v).__name__)
def _canonical_sha(v):return hashlib.sha256(json.dumps(v,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()
def _sha(v,snapshot=()):
    if snapshot and _serialized_hash(v)==snapshot[0]:return snapshot[1]
    return _canonical_sha(_canonical(v))
def enabled(e,root=None):
    return bool(e.profile.get('_description_semantics_enabled')is True and(root is None or e.data['entries'].get(root,{}).get('description_semantics')is True))
def _identity(e,plan,context):
    if(not enabled(e,plan['spell'])or not e.handles(plan['spell'])or plan['spell']not in e.profile.get('skills',())
       or tuple(plan.get('scope',()))!=tuple(context.get('scope',()))or context['scope'][0]!=e.actor
       or type(plan.get('flow'))is not int or not 0<=plan['flow']<65536
       or plan.get('generation')!=e.generation+1):raise ValueError('Learned principal sequence identity required')
    from native_career_entry_resources import DEDICATED
    dedicated=plan['spell'] in DEDICATED and not e.data['entries'][plan['spell']].get('feique_ground')
    if dedicated or 'bianfu_transition'in plan:raise ValueError('Dedicated career sequence owner retained')

def _closure(e,root):
    todo=[root];seen=set()
    while todo:
        sid=todo.pop()
        if sid in seen:continue
        seen.add(sid)
        if len(seen)>4096:raise ValueError('Original principal closure bound')
        row=e.row(sid)if sid in e.rows else None
        if row:
            todo.extend(row.get('subSkills',{}).get('values',()))
            for frame in row['functions']['LogicFunc'].get('frames',()):
                todo.extend(int(args(op)[2])for op in frame['operations']if op['operation_name']=='CastSkill')
    return seen

def _before(mechanic,e):
    if mechanic is None:return {},{}
    from native_career_mechanic_dispatch import Batch
    if type(mechanic)not in(MechanicPlan,Batch):raise ValueError('Typed career mechanic proposal required')
    if mechanic.profile_sha256!=profile_fingerprint(e.profile)or mechanic.scope[0]!=e.actor:raise ValueError('Career mechanic profile/actor mismatch')
    before=json.loads(mechanic.before_namespace).get(str(e.profile['id']),{})
    after=json.loads(mechanic.after_namespace).get(str(e.profile['id']),{})
    return before,after

def _lease(e,root,scope,now,namespace,*,require_current_scope=True,for_ui=False):
    from native_changsheng_five_source import lease as actual_manual_chain_lease
    manual=actual_manual_chain_lease(e,root,scope,now,own=namespace,for_ui=for_ui)
    if manual is not None:return manual
    from native_changsheng_shadow_owner import enabled as cs_shadow_enabled,lease as cs_shadow_lease
    if root==11152001 and cs_shadow_enabled(e):return cs_shadow_lease(e,scope,now)
    if require_current_scope and e.scope!=scope:return None
    own=namespace
    if own.get('scope')is not None and tuple(own['scope'])!=scope:return None
    if own.get('profile')is not None and own['profile']!=profile_fingerprint(e.profile):return None
    for tag in LEASES.get(e.profile['id'],{}).get(root,()):
        if tag.startswith('@'):
            until=own.get('counters',{}).get(tag[1:])
            if type(until)in(int,float)and math.isfinite(until)and now<until<=now+4:
                return tag,dict(until=until)
            continue
        row=own.get('statuses',{}).get(tag)
        if not row:continue
        if tag in('daquying_second','longgang_second','jihun_second') and row['root']!=root:continue
        until=row.get('until')
        if type(until)not in(int,float)or not math.isfinite(until):continue
        if tag=='core_pending'and root==11151101:
            if now<until:continue
            until+=row.get('stance_seconds',0)
        if now>=until:continue
        if tag=='fengling'and not row.get('zone_remaining'):continue
        if tag=='shouzhong_array'and(row.get('early_used')is True or now>=row['ready_at']):continue
        if tag=='tiandi'and row.get('second_used')is True:continue
        return tag,dict(_clone_plain(row),until=until)
    return None

def allows_recast(e,scope,root):
    if not e or not enabled(e,root)or not e.handles(root)or root not in e.profile.get('skills',()):return False
    from native_wanxiang_original_attack_knacks import allows_recast as original_attack_recast
    if original_attack_recast(e,scope,root):return True
    from native_career_missing_damage import allows_recast as repaired_recast
    if repaired_recast(e,scope,root):return True
    own=(e.state or{}).get(NAMESPACE,{}).get(str(e.profile['id']),{})
    return _lease(e,root,tuple(scope),action_now(e),own)is not None

def _filters(e,root,mechanic,context):
    """Only exact proven original frames/cost operations, never all gates."""
    before,_=_before(mechanic,e);actions=mechanic.actions if mechanic else []
    guard=[];claim=any(a['kind']=='resource_owner_claim'and a.get('suppress_duplicate_cost_extra')is True for a in actions)
    ownchanges=mechanic.power_changes()if mechanic else {}
    paid={i:context['powers'][i][0]-pair[0]for i,pair in ownchanges.items()if pair[0]<context['powers'][i][0]}
    from native_changsheng_shadow_owner import replaces_guard as cs_shadow_replaces_guard
    if root==11152001 and not cs_shadow_replaces_guard(e,context)and any(a['kind']=='allow_recast'and a.get('override_exact_original_status_buff')==260007 for a in actions):
        if not _lease(e,root,tuple(context['scope']),action_now(e),before):raise ValueError('Shadow original guard override lacks committed lease')
        guard.append(('NeedsStatusFunc','IsHaveBuff',['EventSource','ID','260007']))
    if root==13101001 and any(a['kind']=='cast_admission_override'and a.get('original_full_resource_gate')==root for a in actions):
        if tuple(context['powers'].get(9,()))!=(100,100):raise ValueError('Full-LI original gate override snapshot changed')
        guard.append(('NeedsCostExtraFunc','MatchRes',['EventSource','LI','=','100','Number']))
    return guard,claim,paid

def _selection_row(e,row,root):
    if isinstance(row.get('selection'),dict):return row
    sid=row['id'];captured=e.rows.get(sid,{}).get('selection')
    if isinstance(captured,dict):
        row['selection']=_clone_plain(captured)
        row['_career_restored_captured_selection']=dict(source_sha256=_sha(captured),
            reason='current_prefix_None_does_not_override_captured_full_selection')
        return row
    if e.profile.get('branches',{}).get(root)==sid:
        parent=e.row(root).get('selection')
        if not isinstance(parent,dict):raise ValueError('Retained original root selection unavailable')
        row['selection']=_clone_plain(parent)
        row['_career_inherited_selection']=dict(from_root=root,child_source_missing=True,
            policy='offline_retained_root_selection_for_audited_legacy_branch')
        return row
    raise ValueError('Original career phase selection unavailable '+str(sid))

def _source_stage(e,root,sid):
    clone=copy.copy(e);original=clone.row
    def resolved(self,value):return _selection_row(e,original(value),root)
    clone.row=types.MethodType(resolved,clone)
    from native_career_missing_damage import project
    from native_conglong_missing_source import project as conglong_source
    from native_wanxiang_missing_source import project as wanxiang_source
    from native_career_support_damage_source import project as support_damage_source
    from native_wanxiang_liuyun import project as liuyun_source
    from native_wanxiang_original_core_knacks import project as original_wanxiang_source
    return original_wanxiang_source(e,root,liuyun_source(e,root,support_damage_source(e,root,wanxiang_source(e,root,conglong_source(e,root,project(e,root,clone.stage_row(root,sid)))))))

def base_plan(e,spell,flow,direction,context,*,mechanic=None):
    """Real legacy Entry.plan on a detached clone; no controller mutation.

    The parent wrapper retains its original method as_description_legacy_plan
    to avoid recursive wrapper calls. Root guards are source-qualified above.
    """
    if not enabled(e,spell)or not e.handles(spell)or spell not in e.profile.get('skills',()):raise ValueError('Learned principal sequence root required')
    clone=copy.copy(e);clone.state=copy_transient_state(e.state);clone.pending=_clone_plain(e.pending)
    clone._career_mirror_source=e
    clone.rows=dict(e.rows)
    entries=e.data['entries'].copy()
    entries[spell]=_clone_plain(entries[spell])
    clone.data=dict(e.data,entries=entries)
    from native_zhenwu_shouzhong_swords import configure as configure_swords, finish as finish_swords, ROOT as SWORDS
    sword=configure_swords(e,clone,spell,context)
    meta=clone.data['entries'][spell];legacy=meta.get('description_legacy')is True
    if legacy:
        branch=meta.get('original_branch')
        if branch is not None:
            row=_clone_plain(e.row(spell))
            if branch!=e.profile.get('branches',{}).get(spell)or branch not in e.rows:raise ValueError('Original normal branch missing')
            child=e.row(branch)
            if row.get('behaviorID')or not child.get('behaviorID'):raise ValueError('Audited normal entry/branch behavior changed')
            if row.get('subSkills',{}).get('values')and branch not in row['subSkills']['values']:raise ValueError('Normal branch outside declared vector')
            meta['stages']=[branch]
        else:meta['stages']=[spell]
        meta['mode']='variant'
    guards,claim,paid=_filters(e,spell,mechanic,context)
    from native_career_resource_claims import pools as claimed_pools,filter_costs
    claimed=claimed_pools(e.profile,mechanic.actions if mechanic else())
    original_row=clone.row
    def filtered(self,sid):
        original=original_row(SWORDS if sword and sid==spell else sid)
        row=filter_costs(_selection_row(e,original,spell),claimed)
        from native_career_tangmen_channels import source_row as tangmen_source_row
        row=tangmen_source_row(e,spell,row)
        from native_career_umbrella_source import filter_row as umbrella_source_row
        row=umbrella_source_row(e,spell,row)
        from native_tianxiang_current_source import project_row as tianxiang_current_row
        row=tianxiang_current_row(e,spell,row,context,mechanic)
        from native_shenwei_description_source import project_row as shenwei_description_row
        row=shenwei_description_row(e,spell,row,context,mechanic)
        from native_wudu_description_source import project_row as wudu_description_row
        row=wudu_description_row(e,spell,row,context,mechanic)
        from native_shaolin_description_source import project_row as shaolin_description_row
        row=shaolin_description_row(e,spell,row,context,mechanic)
        from native_shendao_description_source import project_row as shendao_description_row
        row=shendao_description_row(e,spell,row,context,mechanic)
        from native_conglong_description_source import project_row as conglong_description_row
        row=conglong_description_row(e,spell,row,context,mechanic)
        from native_wanxiang_description_source import project_row as wanxiang_description_row
        row=wanxiang_description_row(e,spell,row,context,mechanic)
        from native_zhenwu_fusion import project_row as zhenwu_fusion_row
        row=zhenwu_fusion_row(e,spell,row,context,mechanic)
        if spell==18114001 and context.get('target_is_player')is True:
            from native_player_combat_wuji import filter_row as player_wuji_row
            row=player_wuji_row(e,spell,row,context)
        from native_tangmen_fusion import project_row as tangmen_fusion_row
        row=tangmen_fusion_row(e,spell,row,context,mechanic)
        if sid!=spell:return row
        for callback,name,prefix in guards:
            fn=row['functions'][callback];kept=[];removed=0
            for frame in fn.get('frames',()):
                cond=frame.get('conditions',());ops=frame.get('operations',())
                if(len(cond)==1 and cond[0]['operation_name']==name and args(cond[0])[:len(prefix)]==prefix
                   and any(op['operation_name']=='BlockEvent'for op in ops)):
                    removed+=1
                else:kept.append(frame)
            if removed!=1:raise ValueError('Exact original career guard frame not established')
            fn['frames']=kept;fn['career_filtered_original_frame']=True
        if claim and paid:
            fn=row['functions'].get('CostExtraFunc',{})
            for frame in fn.get('frames',()):
                kept=[]
                for op in frame.get('operations',()):
                    a=args(op)
                    if(op['operation_name']=='cost'and len(a)==4 and a[:2]==['EventSource','Add']
                       and a[2]in RESOURCE_INDEX and RESOURCE_INDEX[a[2]]in paid
                       and a[3].isdigit()and int(a[3])==paid[RESOURCE_INDEX[a[2]]]):continue
                    kept.append(op)
                frame['operations']=kept
        return row
    clone.row=types.MethodType(filtered,clone)
    method=getattr(clone,'_description_legacy_plan',clone.plan)
    plan=method(spell,flow,direction,_clone_plain(context));plan['_career_base_serial_after']=clone.serial
    if sword:finish_swords(e,clone,plan,context)
    if legacy:
        plan['mode']='description_legacy';plan['description_legacy']=True
        if spell==16108001 and os.environ.get('TD_FAST_MOVEMENT')=='1':
            # Original SkillLogicalHS 16108001 PreCastFunc unconditionally invokes
            # ChangeSkillBehavior(161081, ST_DEFAULT): 161081 is the single-phase
            # instant slash (usage=1, 500ms bind) without 161080's 1.33s usage=2 charge.
            for stage in plan['stages']:
                stage.update(delay=0,hold=.5,override=161081,open_routine=0x101,
                             default_routine=0x101,strike_type=0)
        else:
            delay=POSTPONE_MS.get(spell,0)
            if delay:
                for stage in plan['stages']:
                    stage.update(delay=delay,hold=max(.8,delay/1000),open_routine=POSTPONE_OPEN_ROUTINE,
                                 default_routine=DEFAULT,career_legacy_postpone=True)
        plan['legacy_motion_root']=spell
        for stage in plan['stages']:
            if stage['row'].get('_career_inherited_selection'):
                plan['precast_unresolved'].append(dict(skill=stage['skill'],reason='original_child_selection_missing_explicitly_inherits_retained_root',executed=False))
    from native_career_missing_damage import seed
    plan=seed(e,plan)
    from native_conglong_missing_source import project as conglong_source
    from native_wanxiang_missing_source import project as wanxiang_source
    from native_career_support_damage_source import project as support_damage_source
    from native_wanxiang_liuyun import project as liuyun_source
    from native_wanxiang_original_core_knacks import project as original_wanxiang_source
    for stage in plan['stages']:stage['row']=original_wanxiang_source(e,spell,liuyun_source(e,spell,support_damage_source(e,spell,wanxiang_source(e,spell,conglong_source(e,spell,stage['row'])))))
    return plan

@dataclass(frozen=True)
class Sequence:
    seal:object
    token:object
    controller:object
    scope:tuple
    before_scope:object
    before_state:object
    before_pending:object
    before_issued:object
    before_generation:int
    before_serial:int
    profile_sha256:str
    plan:dict
    after_serial:int
    recast:bool
    repeat_mana:bool
    cooldown_ms:object
    views:dict
    packets:tuple
    deferred:tuple
    source_rows:dict
    payload_sha256:str
    motion:object=None
    cooldown_multiplier:float=1.
    base_cd_ms:int=0
    cooldown_owner:object=None
    cooldown_delta_ms:int=0
    schedule_sha256:str=''
    payload_snapshot:tuple=field(default=(),repr=False,compare=False)
    schedule_snapshot:tuple=field(default=(),repr=False,compare=False)
    def __deepcopy__(self,memo):return self

def _stage(e,root,sid,*,hold=None,delay=None,source_closure=None):
    closure=_closure(e,root)if source_closure is None else source_closure
    if sid not in closure:raise ValueError('Career selected stage outside original declared root closure')
    if sid not in e.rows:raise ValueError('Original selected phase row unavailable')
    row=_source_stage(e,root,sid);h,d=duration(row)
    effective=d if delay is None else delay
    return dict(skill=sid,row=row,hold=h if hold is None else hold,delay=effective,
                behavior=row['behaviorID'],override=row.get('offline_behavior_override'),open_routine=0x21 if effective else 0x101,
                default_routine=0x101,strike_type=0)

def _row_stamp(e,root,sid,stage=None):
    raw=e.row(sid);rows={sid:_canonical(raw)}
    if root!=sid:rows[root]=_canonical(e.row(root))
    value=dict(original_root=rows[root],original_leaf=rows[sid])
    if raw.get('selection')is None:value['captured_selection']=_canonical(e.rows.get(sid,{}).get('selection'))
    fallback=(stage or{}).get('row',{}).get('_local_career_damage_source')
    if root==19030510 and e.profile['id']==8 and (stage or{}).get('row',{}).get('_tianya_spin'):
        fallback_ids=(19130001,19130201,19120001)
    else:fallback_ids=(fallback['root'],fallback['skill'])if fallback else()
    if fallback_ids:
        for source in fallback_ids:
            if source not in rows:rows[source]=_canonical(e.row(source))
        value['fallback']=[rows[source]for source in fallback_ids]
    return _canonical_sha(value)

def _fallback(e,root,source,context,plan):
    from native_gaibang_fusion import fallback as gaibang_fusion_fallback
    fused=gaibang_fusion_fallback(e,root,source,context,plan)
    if fused is not None:return fused
    if type(source)is not int or source not in e.profile['skills']or not e.handles(source):raise ValueError('Local damage fallback must be an actual learned root')
    possible=base_plan(e,source,plan['flow'],plan['direction'],context)
    positive=[r for r in possible['stages']if damaging(r['row'])]
    if len(positive)!=1:raise ValueError('Local fallback root has no uniquely resolved original damage phase')
    dest=_clone_plain(positive[0])if root==source else _stage(e,root,root)
    dest['row']['words'][24:29]=positive[0]['row']['words'][24:29]
    dest['row']['_local_career_damage_source']=dict(root=source,skill=positive[0]['skill'],policy=POLICY)
    dest['career_local_fallback']=True;return dest

def _stage_actions(e,plan,actions,context,deferred):
    root=plan['spell'];out=_clone_plain(plan['stages']);changed=False
    for a in actions:
        kind=a['kind']
        if kind not in BRANCH_KINDS:continue
        replacement=None
        if kind=='select_stage':replacement=[_stage(e,root,a['skill'])]
        elif kind=='delegate_sequence':
            # Preserve real Basic input mapping; one press must not replay all
            # inputs even if the candidate restates the original vector.
            if e.data['entries'][root].get('basic_attack'):continue
            groups=a.get('original_input_groups')
            if groups:
                if any(type(g)not in(list,tuple)or not g for g in groups):raise ValueError('Original input partition required')
                flattened=[sid for g in groups for sid in g]
                if any(sid not in _closure(e,root)for sid in flattened):raise ValueError('Input partition outside original root')
                cursor=plan['state']['combos'].get(str(root),{'index':0,'until':0})
                index=cursor['index']if action_now(e)<cursor['until']else 0
                replacement=[_stage(e,root,sid)for sid in groups[index%len(groups)]]
                plan['state']['combos'][str(root)]=dict(index=(index+1)%len(groups),until=action_now(e)+3)
            elif a.get('original_children'):replacement=[_stage(e,root,x)for x in a['original_children']]
        elif kind=='sequence_request':
            ids=a.get('original_stages')
            count=a.get('hits',1)
            if type(count)is not int or not 1<=count<=64:raise ValueError('Bounded career hit budget required')
            if ids:
                replacement=[_stage(e,root,x)for x in ids]
                if(e.profile['id'],root,ids)==(3,13115001,[13115101,13115201]):
                    # 当前“追加100%伤害”以本体一击为基数；旧追加叶的更高系数不再叠用。
                    if 13115200 in e.profile.get('_knack_deco_groups',()):
                        # 两条原诀要的组参数为50/550；本地按毫秒安排两击间隔与收招。
                        from native_knack_effects import resources as knack_resources
                        defs=knack_resources()['definitions']
                        for stage,decorator in zip(replacement,('13115200','13115201')):
                            stage['hold']=defs[decorator]['numeric_prefix']['cast_group_param']/1000
                        replacement[1]['qisha_needs_npc_hit']=a['qisha_needs_npc_hit']
                    followup=replacement[1]['row']
                    followup['words'][24:27]=replacement[0]['row']['words'][24:27]
                    followup['_local_career_damage_source']=dict(root=root,skill=13115101,
                        policy='LOCAL 按当前百裂满技100%额外伤害，将追加叶生命伤害类型/常数/系数投影为本体13115101；保留原追加动作、选敌与定力字段')
            else:
                source=a.get('local_fallback_coefficient_root',a.get('coefficient_root'))
                positive=[x for x in out if damaging(x['row'])]
                if source is not None:base=_fallback(e,root,source,context,plan)
                elif len(positive)==1:base=positive[0]
                else:deferred.append(dict(a,reason='no_unique_original_positive_phase_for_hit_budget'));continue
                replacement=[_clone_plain(base)for _ in range(count)]
                for stage in replacement:stage['career_damage_multiplier']=a.get('per_hit_multiplier',1)
        elif(kind=='sequence_variant_request'and e.profile['id']==3 and root==13118001
             and a.get('skill')==root and a.get('variant')=='drunken_fist'):
            from native_gaibang_mechanics import LOCAL_RULES
            if(a['local_hits'],a['local_gap_seconds'])!=(LOCAL_RULES['drunken_fist_hits'],LOCAL_RULES['drunken_fist_gap_seconds']):
                raise ValueError('醉拳明确离线连打参数改变')
            if sum(damaging(s['row'])for s in out)!=1:raise ValueError('醉拳须沿用当前奔雷单式唯一伤害阶段')
            replacement=[]
            for stage in out:
                if not damaging(stage['row']):replacement.append(stage);continue
                first=_clone_plain(stage);second=_clone_plain(stage)
                first.update(career_damage_multiplier=.5,hold=a['local_gap_seconds'],career_minimum_gap=0)
                second.update(career_damage_multiplier=.5,hold=max(0,stage['hold']-a['local_gap_seconds']),
                              delay=0,open_routine=0x101,default_routine=0x101,career_minimum_gap=0)
                for item in(first,second):item['row']['_current_drunken_fist']=dict(policy=a['policy'],source_skill=stage['skill'])
                replacement.extend((first,second))
        elif(kind=='sequence_variant_request'and e.profile['id']==3 and root==13102101
             and a.get('skill')==root and a.get('variant')=='jingangsui'):
            if a['coefficient_leaf']!=13102501:raise ValueError('劈山变招须沿用原重击阶段')
            replacement=[_stage(e,root,13102501)]
            replacement[0]['row']['_current_pishan_variant']=dict(variant=a['variant'],policy=a['policy'])
        elif kind=='channel_schedule':
            interval=_num(a.get('interval_seconds'),'channel interval',.02,30)
            count=a.get('ticks')
            if count is None:count=max(1,int(_num(a.get('seconds'),'channel length',.02,30)/interval))
            if type(count)is not int or not 1<=count<=64:raise ValueError('Bounded channel ticks required')
            repeat=a.get('repeat_leaf')
            if repeat is None:
                positive=[x for x in out if damaging(x['row'])]
                if len(positive)!=1:deferred.append(dict(a,reason='channel_requires_unique_captured_positive_body'));continue
                repeat=positive[0]['skill']
            replacement=[];start=a.get('original_start_leaf',a.get('original_charge_leaf'))
            if start:replacement.append(_stage(e,root,start,hold=interval if a.get('original_start_leaf')else 0,delay=0))
            for n in range(1,count+1):
                st=_stage(e,root,repeat,hold=interval,delay=0);st['semantic_ordinal']=n;replacement.append(st)
            if a.get('original_end_leaf'):
                replacement[-1]['hold']=0
                replacement.append(_stage(e,root,a['original_end_leaf'],hold=0,delay=0))
            for st in replacement:st['career_minimum_gap']=0
        elif kind=='entry_branch':
            sid=a.get('original_leaf',a.get('original_child'))
            if sid is not None:replacement=[_stage(e,root,sid)]
            elif a.get('original_child_row_available')is False or a.get('original_child_verified')is False:
                source=a.get('local_fallback_root',a.get('local_damage_source_root'))
                if source is not None:replacement=[_fallback(e,root,source,context,plan)]
            elif a.get('stage')in('high_four_hits',):
                count=a['ticks'];base=_fallback(e,root,a['local_fallback_coefficient_root'],context,plan)
                if type(count)is not int or not 1<=count<=64:raise ValueError('Bounded local high stage count required')
                replacement=[_clone_plain(base)for _ in range(count)]
                for st in replacement:st['career_damage_multiplier']=a['local_total_multiplier']/count
            elif a.get('stage')=='wu_jinjie':
                replacement=[_stage(e,root,a['coefficient_leaf'])]
                replacement[0]['career_damage_multiplier']=a['local_damage_multiplier']
            elif a.get('stage')in('parry_stance','canghai_activation','additional_duan','right_first'):
                # These restate the root's actual already-captured first
                # behavior. Stance/admission/extra cost stays with the module.
                replacement=out
            elif a.get('stage')in('right_second_source','qiwu'):
                replacement=[_fallback(e,root,a.get('local_coefficient_root')or root,context,plan)]
            elif a.get('stage')=='space_field'and root==11151101 and e.profile['id']==12:
                replacement=[_stage(e,root,root,hold=0,delay=0)]
            elif a.get('local_fallback_coefficient_root')is not None or a.get('local_coefficient_root')is not None:
                replacement=[_fallback(e,root,a.get('local_fallback_coefficient_root',a.get('local_coefficient_root')),context,plan)]
        if replacement is None:deferred.append(dict(a,reason='named_branch_requires_qualified_native_owner'));continue
        if not replacement or len(replacement)>64:raise ValueError('Career sequence stage count bound')
        out=replacement;changed=True
    if changed:
        for stage in out:
            stage.pop('event_modifiers',None)
            stage['career_actual_phase_precast_required']=True
    return out

def prepare(e,plan,mechanic,context,*,cooldowns=None,owner=None):
    if not enabled(e,plan['spell']):return None
    _identity(e,plan,context);before,after=_before(mechanic,e)
    if mechanic is not None:
        keys=[mechanic.event_key]if type(mechanic)is MechanicPlan else[k for event,k,duplicate in mechanic.events if event=='cast'and not duplicate]
        wanted=['cast',plan['spell'],plan['flow'],plan['generation']]
        if(sum(json.loads(k)[:4]==wanted for k in keys)!=1
           or type(mechanic)is MechanicPlan and mechanic.duplicate):raise ValueError('Career cast proposal root/flow/generation mismatch')
    actions=mechanic.actions if mechanic else[];now=action_now(e);root=plan['spell'];scope=tuple(plan['scope'])
    from native_changsheng_five_source import recast_actions as actual_manual_chain_actions
    actions=[*actions,*actual_manual_chain_actions(e,root,context)]
    if mechanic is not None and tuple(mechanic.scope)!=scope:raise ValueError('Career mechanic sequence scope changed')
    out=_clone_plain(plan);deferred=[];recast=False;repeat_mana=False;cd=None
    recast_actions=[a for a in actions if a['kind']in RECAST_KINDS and(a.get('ignore_own_cooldown',a.get('bypass_base_cooldown',True))is not False)]
    recast_actions.extend(a for a in actions if a['kind']=='entry_branch'and(a.get('reuse_root_cd')is True or a.get('bypass_root_cd')is True))
    if recast_actions:
        lease=_lease(e,root,scope,now,before)
        shun_until=after.get('counters',{}).get('shun_until',0)
        fresh_shun=(root==12110001 and any(a.get('stage')=='shun'for a in recast_actions)
                    and type(shun_until)in(int,float)and now<shun_until<=now+4 and cooldowns is not None
                    and now>=cooldowns.get((binding(root)or{}).get('cd_id',root),0))
        if not lease and not fresh_shun:raise ValueError('Career recast requires its committed same-scope finite lease')
        recast=bool(lease);repeat_mana=any(a.get('charge_again')is True or a.get('repeat_mana_cost')is True for a in recast_actions)
        if fresh_shun and not lease:cd=0
    for a in actions:
        if a['kind']=='cooldown_policy'and a.get('skill')==root:cd=int(_num(a['length_ms'],'effective cooldown'))
    out['stages']=_stage_actions(e,out,actions,context,deferred)
    if root==18109501 and e.profile['id']==0 and recast:
        # 提前蓄满是一次即时自体动作，结算仍由本次已经核验的守中事务持有。
        out['stages']=[_stage(e,root,root,hold=0,delay=0)]
    if e.profile['id']==0 and root==18108001:
        from native_player_combat_heguang import (
            EMPOWERED_IMPACT_HEIGHT_CM,EMPOWERED_IMPACT_RANGE_CM,FLAG,routed,NATIVE_BRANCH,WIRE_STAGES,DAMAGE_WORDS,
            POJUN_REPLACEMENT,pojun_replacement_row,
        )
        native=routed(e,scope,plan['flow'])
        empowered=any(a['kind']=='sequence_request' and a.get('feature')=='chongying.heguang_waves' for a in actions)
        if native and not empowered:
            raise ValueError('原冲盈·和光缺少已付款的强化剑气计划')
        if empowered:out[FLAG]=True
        if native==POJUN_REPLACEMENT:
            stage=out['stages'][0]
            stage['row']=pojun_replacement_row(stage['row'])
            stage.update(behavior=182110,wire_skill=POJUN_REPLACEMENT)
            out['stages']=[stage]
        elif empowered:
            for stage,words in zip(out['stages'],DAMAGE_WORDS,strict=True):
                row=stage['row']
                row['selection'].update(distanceMax=EMPOWERED_IMPACT_RANGE_CM,heightMax=EMPOWERED_IMPACT_HEIGHT_CM)
                row['words'][24:29]=words
        if native:
            out.update(ack_spell=native,**{NATIVE_BRANCH:True})
            if native!=POJUN_REPLACEMENT:
                for stage,wire_skill in zip(out['stages'],WIRE_STAGES,strict=True):
                    stage['wire_skill']=wire_skill
    from native_career_missing_damage import adapt as repair_missing_damage
    out,repair_recast=repair_missing_damage(e,out,context)
    recast=recast or repair_recast
    from native_yihua_missing_source import ROOT as SHUYU,project_plan as project_yihua_source
    from native_xueyi_dash_source import ROOT as XUEYI_DASH,project_plan as project_xueyi_dash
    if root==SHUYU:
        out=project_yihua_source(e,out,context)
    elif root==XUEYI_DASH:
        out=project_xueyi_dash(e,out,context)
    from native_career_description_selection import adapt as description_selection
    out=description_selection(e,out,context)
    from native_career_missing_selection import adapt as missing_selection
    out=missing_selection(e,out,context)
    from native_wanxiang_liuyun import adapt as liuyun_schedule
    out=liuyun_schedule(e,out,context)
    from native_wanxiang_original_attack_knacks import adapt as original_attack_schedule
    out=original_attack_schedule(e,out,context)
    recast=recast or bool(out.get('_original_attack_recast'))
    from native_xueyi_guard_channel import adapt as xueyi_guard
    out=xueyi_guard(e,out,context)
    qianji_return=(e.profile['id']==4 and root==14122001 and recast
        and any(a.get('kind')=='delegate_mechanic'and a.get('feature')=='qianji.teleport'for a in actions))
    if qianji_return:
        out['stages']=[_stage(e,root,root,hold=0,delay=0)]
        out['stages'][0]['row']['_career_current_support_root']=root
        out['stages'][0]['row']['_career_support_policy']='actual current Qianji return consumes channel and moves to owned physical puppet anchor;no channel damage replay'
    from native_career_tangmen_channels import adapt as tangmen_channels
    out=tangmen_channels(e,out,context)
    from native_tangmen_fusion import adapt as tangmen_fusion_plan
    out=tangmen_fusion_plan(e,out,context)
    from native_career_described_motion import adapt_direct_counter
    out=adapt_direct_counter(e,out,context)
    from native_career_combat_closure import adapt as combat_closure
    out=combat_closure(e,out,context,actions)
    from native_career_umbrella_source import adapt as owned_umbrella_plan
    out=owned_umbrella_plan(e,out,context)
    from native_wanxiang_original_core_knacks import adapt as original_wanxiang_core
    out=original_wanxiang_core(e,out,context)
    from native_wanxiang_guard_counter import adapt as original_wanxiang_guard
    out=original_wanxiang_guard(e,out,context,actions)
    from native_changsheng_five_source import adapt as original_changsheng_five
    out=original_changsheng_five(e,out,context)
    from native_zhenwu_target_visuals import adapt as zhenwu_target_plan
    out=zhenwu_target_plan(e,out,context)
    from native_yihua_wuyun_charge import project_plan as yihua_charge_plan
    out=yihua_charge_plan(e,out,context)
    from native_shenwei_description_source import project_row as shenwei_description_row
    for stage in out['stages']:
        stage['row']=shenwei_description_row(e,root,stage['row'],context,mechanic)
        from native_wudu_description_source import project_row as wudu_description_row
        stage['row']=wudu_description_row(e,root,stage['row'],context,mechanic)
        from native_shaolin_description_source import project_row as shaolin_description_row
        stage['row']=shaolin_description_row(e,root,stage['row'],context,mechanic)
        from native_shendao_description_source import project_row as shendao_description_row
        stage['row']=shendao_description_row(e,root,stage['row'],context,mechanic)
        from native_conglong_description_source import project_row as conglong_description_row
        stage['row']=conglong_description_row(e,root,stage['row'],context,mechanic)
    from native_shenwei_description_source import adapt as shenwei_description_plan
    out=shenwei_description_plan(e,out,context)
    from native_gaibang_mechanics import adapt_huwei
    out=adapt_huwei(e,out)
    from native_wudu_description_source import adapt as wudu_description_plan
    out=wudu_description_plan(e,out,context)
    from native_shaolin_description_source import adapt as shaolin_description_plan
    out=shaolin_description_plan(e,out,context)
    from native_shendao_description_source import adapt as shendao_description_plan
    out=shendao_description_plan(e,out,context)
    from native_yihua_description_source import adapt as yihua_description_plan
    out=yihua_description_plan(e,out,context)
    from native_conglong_description_source import adapt as conglong_description_plan
    out=conglong_description_plan(e,out,context)
    from native_xueyi_description_source import adapt as xueyi_description_plan
    out=xueyi_description_plan(e,out,context)
    from native_tianxiang_current_source import adapt as tianxiang_current_plan
    out=tianxiang_current_plan(e,out,context,mechanic)
    from native_changsheng_current_source import adapt as changsheng_current_plan
    out=changsheng_current_plan(e,out,context)
    from native_taibai_current_source import adapt as taibai_current_plan
    out=taibai_current_plan(e,out,context,mechanic)
    from native_shenwei_fusion import adapt as shenwei_fusion_plan
    out=shenwei_fusion_plan(e,out,context,mechanic)
    from native_wudu_fusion import adapt as wudu_fusion_plan
    out=wudu_fusion_plan(e,out,context,mechanic)
    from native_shaolin_fusion import adapt as shaolin_fusion_plan
    out=shaolin_fusion_plan(e,out,context,mechanic)
    from native_gaibang_fusion import adapt as gaibang_fusion_plan
    out=gaibang_fusion_plan(e,out,context)
    from native_shendao_fusion import adapt as shendao_fusion_plan
    out=shendao_fusion_plan(e,out,context)
    from native_conglong_fusion import adapt as conglong_fusion_plan
    out=conglong_fusion_plan(e,out,context)
    from native_changsheng_fusion import adapt as changsheng_fusion_plan
    out=changsheng_fusion_plan(e,out,context)
    from native_xueyi_fusion import adapt as xueyi_fusion_plan
    out=xueyi_fusion_plan(e,out,context)
    from native_wanxiang_fusion import adapt as wanxiang_fusion_plan
    out=wanxiang_fusion_plan(e,out,context)
    from native_tianxiang_fusion import adapt as tianxiang_fusion_plan
    out=tianxiang_fusion_plan(e,out,context)
    if e.profile['id']==0 and root==18105001 and any(a['kind']=='selection_range_add'
            and a.get('feature')=='chongying.daosheng_range'for a in actions):
        # 冲盈的五米增距必须同时进入真实选敌与伤害报价使用的阶段行。
        out['_career_zhenwu_daosheng_empowered']=True
        for stage in out['stages']:
            stage['row']['selection']['distanceMax']+=500
    from native_career_resource_claims import pools as claimed_pools,filter_costs
    claimed=claimed_pools(e.profile,actions)
    for stage in out['stages']:stage['row']=filter_costs(stage['row'],claimed)
    if e.profile['id']==12 and root==11151101:
        for stage in out['stages']:
            stage['row']['_career_current_support_root']=root
            stage['row']['_career_support_policy']='current-description charge/stance/space seal has no authored attack;retain original coefficient as source evidence only'
    if mechanic and 'reading_time_ms'in mechanic.modifiers:
        value=int(_num(mechanic.modifiers['reading_time_ms'],'reading time',-20000,20000));s=out['stages'][0]
        delay=max(0,s['delay']+value)if value<0 else value
        s.update(delay=delay,hold=max(0,s['hold']-s['delay']/1000+delay/1000),open_routine=3 if delay else 0x101)
    if root==15307001 and os.environ.get('TD_FAST_MOVEMENT')=='1' and out['stages'] and out['stages'][0]['delay']==0:
        # Instant Tianlong (from 贯甲箭·武曲 / 云龙五现 / 猛虎破·七杀 / 背水<50% / 二段追击):
        # switch to original instant behavior 153081 (from 15307101) so client skips 800ms charge.
        out['stages'][0]['override']=153081
    fast_tianfeng_continue=(
        root==16101001
        and os.environ.get('TD_FAST_MOVEMENT')=='1'
        and out.get('original_manual_chain',{}).get('grouped')is True
        and not out.get('original_manual_chain',{}).get('terminal')
        and out.get('original_manual_chain',{}).get('index',4)<4
    )
    fast_yunlong_continue=(
        root==15301001
        and os.environ.get('TD_FAST_MOVEMENT')=='1'
        and bool(after.get('statuses',{}).get('cloud_combo'))
    )
    keep_roots=((16101001,) if fast_tianfeng_continue else (15301001,) if fast_yunlong_continue else ())
    views,packets=_view_diff(e,scope,after,cooldowns,now,state_status=out['state'].get('status'),
                             keep_roots=keep_roots,casting_root=root)
    sources={}
    for st in out['stages']:
        sid=st['skill']
        if sid not in sources:sources[sid]=_row_stamp(e,root,sid,st)
    result=Sequence(_SEAL,object(),e,scope,e.scope,copy_transient_state(e.state),_clone_plain(e.pending),
       _clone_plain(e.issued),e.generation,e.serial,profile_fingerprint(e.profile),out,
       out.pop('_career_base_serial_after',e.serial),recast,repeat_mana,cd,views,tuple(packets),tuple(deferred),sources,'')
    factor=_num(mechanic.modifiers.get('cooldown_multiplier',1),'cast cooldown multiplier',0,10)if mechanic else 1
    from native_shenwei_team_source import cooldown_factor as longgang_cooldown_factor
    if owner is not None:factor*=longgang_cooldown_factor(owner,e,out,context)
    delta=int(_num(mechanic.modifiers.get('cooldown_delta_ms',0),'cast cooldown delta',-86400000,86400000))if mechanic else 0
    schedule=_meaning(out)
    sched_sig=_sha(schedule)
    result=replace(result,cooldown_multiplier=factor,base_cd_ms=int(_num(e.row(root).get('cdLength',0),'original effective cooldown')),
                   cooldown_owner=cooldowns,cooldown_delta_ms=delta,schedule_sha256=sched_sig)
    fields=_payload_fields(result)
    signature=_sha(fields)
    result=replace(result,payload_snapshot=(_serialized_hash(fields),signature),
                   schedule_snapshot=(_serialized_hash(schedule),result.schedule_sha256))
    return replace(result,payload_sha256=signature)

def _payload_fields(p):
    return dict(plan=p.plan,schedule=p.schedule_sha256,views=p.views,packets=p.packets,deferred=p.deferred,source_rows=p.source_rows,
                recast=p.recast,repeat_mana=p.repeat_mana,cd=p.cooldown_ms,serial=p.after_serial,
                cooldown_multiplier=p.cooldown_multiplier,cooldown_delta_ms=p.cooldown_delta_ms,base_cd_ms=p.base_cd_ms,
                motion=None if p.motion is None else(p.motion.before,p.motion.after))
def _payload(p):return _sha(_payload_fields(p),p.payload_snapshot)
def adapted_plan(p):
    if type(p)is not Sequence or p.seal is not _SEAL or _payload(p)!=p.payload_sha256:raise ValueError('Sealed sequence proposal required')
    out=_clone_plain(p.plan);out['_career_sequence']=p;return out
def _meaning(plan):
    return {key:([ {k:v for k,v in stage.items()if k not in('open','default')}for stage in plan[key]]if key=='stages'else plan[key])
            for key in('spell','flow','direction','scope','generation','mode','stages')}
def _get(plan):return plan.get('_career_sequence')
def validate(e,plan,context=None,*,merge_state=False):
    p=_get(plan)
    if p is None:return True
    if(type(p)is not Sequence or p.seal is not _SEAL or p.controller is not e or _payload(p)!=p.payload_sha256
       or(e.scope!=p.before_scope and not(merge_state and e.scope==p.scope))or e.generation!=p.before_generation
       or(e.serial!=p.before_serial and not(merge_state and e.serial>=p.before_serial))
       or(not merge_state and e.state!=p.before_state)or e.pending!=p.before_pending or e.issued!=p.before_issued
       or profile_fingerprint(e.profile)!=p.profile_sha256):raise ValueError('Career sequence controller/CAS changed')
    if _sha(_meaning(plan),p.schedule_snapshot)!=p.schedule_sha256:raise ValueError('Actual Entry schedule changed after sequence quote')
    if p.token in getattr(e,'_career_sequence_receipts',{}):raise ValueError('Career sequence already committed')
    if context and tuple(context['scope'])!=p.scope:raise ValueError('Career sequence context changed')
    if p.motion is not None and tuple(p.motion.owner.position)!=p.motion.before:raise ValueError('Audited movement prediction changed before commit')
    from native_zhenwu_shouzhong_swords import ROOT as SWORDS, active as active_swords
    if p.plan.get('ack_spell')==SWORDS:
        if plan.get('ack_spell')!=SWORDS or not merge_state and not active_swords(e,e.state,p.scope,e.clock()):
            raise ValueError('道法天地·破军已签发增益在付款前失效')
    if p.recast and not merge_state:
        own=(e.state or{}).get(NAMESPACE,{}).get(str(e.profile['id']),{})
        from native_career_missing_damage import allows_recast as repaired_recast
        from native_wanxiang_original_attack_knacks import allows_recast as original_attack_recast
        if not _lease(e,p.plan['spell'],p.scope,action_now(e),own)and not repaired_recast(e,p.scope,p.plan['spell'])and not original_attack_recast(e,p.scope,p.plan['spell']):raise ValueError('Career recast lease expired before commit')
    return True
def charge_metadata(e,plan,mp,cd,context):
    p=_get(plan)
    if p is None:return mp,cd,False
    validate(e,plan,context)
    root=p.plan['spell']
    if root==19290001 and e.profile['id']==8 and context.get('target'):
        reason=e.range_reason(root,p.plan['stages'][0]['row'],context)
        if reason:raise ValueError(reason)
        if context['position'][3]!=context['target_position'][3]:raise ValueError('target_out_of_layer')
    _fast_range = __import__('os').environ.get('TD_FAST_MOVEMENT') == '1'
    if e.profile['id']==1 and root in (16101001,16107001,16109001) and context.get('target') and not context.get('target_is_player'):
        # 当前段已合并风雷增距及天峰续式。对怪物先验距，再扣费和消费无痕。
        # 客户端测距扣除双方碰撞半径，实机模式对中心距补齐对应碰撞余量。
        selection=p.plan['stages'][0]['row']['selection']
        dmax=selection['distanceMax']
        if _fast_range and dmax>0:
            dmax=dmax+(120 if dmax>=400 else 45)
        if not selection['distanceMin']<=context['distance']<=dmax:
            raise ValueError('target_out_of_range')
    if root in (18103001,18105001,18108001,18114001) and e.profile['id']==0 and context.get('target'):
        # 和光付款仍按原入口射程，强化子段可在付款后追至较远目标。
        from native_player_combat_heguang import FLAG,pojun_area_enabled
        aimed=not (context.get('heguang_implicit_target') and root==18108001
                   and not p.plan.get(FLAG) and pojun_area_enabled(e.profile))
        if aimed:
            selection=(e.row(root) if root==18108001 else p.plan['stages'][0]['row'])['selection']
            dmax=selection['distanceMax']
            if _fast_range and dmax>0:
                dmax=dmax+(120 if dmax>=400 else 45)
            if not selection['distanceMin']<=context['distance']<=dmax:
                raise ValueError('target_out_of_range')
            if 'heightMax' in selection:
                from native_entry_skills import exceeds_selection_height
                if exceeds_selection_height(selection,context['position'],context['target_position']):
                    raise ValueError('target_out_of_height')
    base=p.cooldown_ms if p.cooldown_ms is not None else p.base_cd_ms if p.cooldown_multiplier!=1 or p.cooldown_delta_ms else cd
    # Integer milliseconds truncate under the existing offline policy. Always
    # start from the retained base, so calling this twice never squaresfactor.
    effective=int(max(0,min(2**31-1,(base+p.cooldown_delta_ms)*p.cooldown_multiplier)))
    return(0 if p.recast and not p.repeat_mana else mp,effective,p.recast)
def committed(e,plan,*,merge_state=False):
    p=_get(plan)
    if p is None:return []
    validate(e,plan,merge_state=merge_state);e.serial=max(e.serial,p.after_serial);e._career_recast_views=_clone_plain(p.views)
    if p.cooldown_owner is not None:e._career_cooldown_owner=p.cooldown_owner
    _record_receipt(e,p)
    if p.motion is not None:p.motion.owner.position=p.motion.after
    # Issued phases need the paid plan and token. Keeping the pre-commit
    # snapshots here would retain the previous cast through every new cast.
    plan['_career_sequence']=replace(p,before_state=None,before_pending=None,before_issued=None)
    return list(p.packets)

def _record_receipt(e,p):
    receipts=getattr(e,'_career_sequence_receipts',None)
    if receipts is None:receipts=OrderedDict();e._career_sequence_receipts=receipts
    receipts[p.token]=True
    while len(receipts)>512:receipts.popitem(last=False)

@dataclass(frozen=True)
class _Motion:
    owner:object
    before:tuple
    after:tuple
    def __deepcopy__(self,memo):return self

def encode_legacy_motion(e,plan,movement):
    """After ordinary packet encoding, before its sole Store transaction.

    Reuse exactly native_skill_motion's already-verified signed distances and
    packet selection. Prediction is applied to a clone; actual MovementState
    changes only in committed, never on a rejected cast or failed Store.
    """
    p=_get(plan)
    if p is None or not plan.get('description_legacy'):return plan
    from native_skill_motion import PATH_DISTANCE,apply_rush_path
    root=plan['spell']
    if root not in PATH_DISTANCE:return plan
    if movement is None:raise ValueError('Audited ordinary movement owner missing')
    clone=copy.copy(movement);clone.position=tuple(movement.position)
    packets=[st['default']for st in plan['stages']]
    encoded,result=apply_rush_path(packets,root,plan['direction'],clone,profile=e.profile)
    if result is None:return plan
    for stage,packet in zip(plan['stages'],encoded):
        stage['default']=packet
        if not stage['delay']:stage['open']=packet
    updated=replace(p,motion=_Motion(movement,tuple(movement.position),tuple(clone.position)),payload_sha256='',payload_snapshot=())
    fields=_payload_fields(updated);sig=_canonical_sha(_canonical(fields))
    plan['_career_sequence']=replace(updated,payload_sha256=sig,payload_snapshot=(_serialized_hash(fields),sig));return plan

@dataclass(frozen=True)
class PhaseSource:
    seal:object
    sequence:Sequence
    ordinal:int
    payload_sha256:str
    stage_snapshot:tuple=field(default=(),repr=False,compare=False)
    def __deepcopy__(self,memo):return self

def phase_annotation(plan,ordinal):
    p=_get(plan)
    if p is None:return None
    if type(ordinal)is not int or not 1<=ordinal<=len(p.plan['stages']):raise ValueError('Career actual phase ordinal outside budget')
    stage=p.plan['stages'][ordinal-1];signature=_sha(stage)
    return PhaseSource(_SEAL,p,ordinal,signature,(_serialized_hash(stage),signature))

def resolve_phase_row(e,phase,context):
    source=phase.get('career_sequence')
    if source is None:
        from native_zhenpai_recast import phase_row as town_phase_row
        return town_phase_row(e,phase,e.stage_row(phase['root'],phase['skill']))
    if type(source)is not PhaseSource or source.seal is not _SEAL:raise ValueError('Actual issued career sequence source required')
    p=source.sequence
    scopes=e.__dict__.get('_row_projection_scopes') if os.environ.get('TD_DEFERRED_SAVE')=='1' else None
    fast_hit=False
    if scopes:
        scope_obj=scopes[-1]
        cache_key=(id(scope_obj),e._row_profile_revision,id(source),id(phase),e.generation,e.scope,tuple(context.get('scope',())))
        if e.__dict__.get('_career_resolved_phase_cache')==cache_key:
            fast_hit=True
    if not fast_hit:
        if(p.controller is not e or p.token not in getattr(e,'_career_sequence_receipts',{})
           or p.payload_sha256!=_payload(p)or e.generation!=p.plan['generation']or e.scope!=p.scope
           or tuple(context.get('scope',()))!=p.scope or phase['root']!=p.plan['spell']
           or phase['flow']!=p.plan['flow']or phase['generation']!=p.plan['generation']or phase['ordinal']!=source.ordinal
           or profile_fingerprint(e.profile)!=p.profile_sha256):raise ValueError('Career issued phase source binding changed')
        stage=p.plan['stages'][source.ordinal-1]
        if source.payload_sha256!=_sha(stage,source.stage_snapshot)or phase['skill']!=stage['skill']:raise ValueError('Career issued stage payload changed')
        if _row_stamp(e,phase['root'],phase['skill'],stage)!=p.source_rows[phase['skill']]:raise ValueError('Actual original career row changed')
        if scopes:
            e._career_resolved_phase_cache=cache_key
    else:
        stage=p.plan['stages'][source.ordinal-1]
    from native_changsheng_fusion import phase_row as changsheng_fusion_phase_row
    return changsheng_fusion_phase_row(e,_clone_plain(stage['row']),phase['root'],tuple(context['scope']))

def phase_context(e,phase,context):
    """Retain physical ordinal for receipts; logical channel index for prose."""
    row=resolve_phase_row(e,phase,context);out=_clone_plain(context)
    out.update(root=phase['root'],flow=phase['flow'],generation=phase['generation'],
               phase=phase['skill'],actual_skill_id=phase['skill'])
    if phase.get('literal_stop_source')is not None:
        from fashion_stop_skills import validate_phase
        validate_phase(e,phase,row,e.fresh_state(context['scope']),context)
        out['literal_book_root']=phase['literal_stop_source'].anchor
    source=phase.get('career_sequence')
    if source:
        stage=source.sequence.plan['stages'][source.ordinal-1]
        out['physical_ordinal']=phase['ordinal'];out['ordinal']=stage.get('semantic_ordinal',phase['ordinal'])
        out['sequence_damage_multiplier']=stage.get('career_damage_multiplier',1)
        out['career_actual_phase_precast_required']=stage.get('career_actual_phase_precast_required',False)
    from native_yihua_wuyun_charge import phase_context as yihua_charge_context
    out=yihua_charge_context(e,phase,row,out)
    return row,out

def minimum_gap(stage,legacy=.8):
    """Only source-bound career schedules may shorten old post-charge hold."""
    return _num(stage.get('career_minimum_gap',legacy),'actual phase gap',0,30)

def valid_stage_routines(plan,stage,open_routine,default_routine,strike):
    p=_get(plan)
    if(open_routine==default_routine==0x400 and stage.get('_current_tianxiang_show_close')is True
        and type(p)is Sequence and p.seal is _SEAL and p.controller.profile['id']==7 and plan['spell']==stage['skill']==12115001
        and stage['behavior']==121150 and p.payload_sha256==_payload(p)and _sha(_meaning(plan),p.schedule_snapshot)==p.schedule_sha256):return strike==0
    if open_routine not in(3,0x21,0x101)or type(strike)is not int or not 0<=strike<=6:return False
    if default_routine==0x101:return True
    p=_get(plan)
    return bool(default_routine==0x100 and type(p)is Sequence and p.seal is _SEAL
                and p.payload_sha256==_payload(p)and plan.get('description_legacy')is True
                and p.plan.get('description_legacy')is True and plan['spell']in POSTPONE_MS
                and stage.get('career_legacy_postpone')is True
                and _sha(_meaning(plan),p.schedule_snapshot)==p.schedule_sha256)

def audit_rows(e):
    """All gated principal declared phases, retaining every unresolved gap."""
    report=[]
    for root,meta in e.data['entries'].items():
        if not meta.get('description_semantics')or root not in e.profile['skills']:continue
        wanted=_closure(e,root)
        branch=e.profile.get('branches',{}).get(root)
        if branch is not None:wanted.add(branch)
        for sid in sorted(wanted):
            if sid not in e.rows:
                report.append(dict(root=root,skill=sid,status='uncaptured_row'));continue
            raw=e.row(sid)
            try:row=_selection_row(e,_clone_plain(raw),root)
            except ValueError as error:report.append(dict(root=root,skill=sid,status='unresolved_selection',reason=str(error)));continue
            status=('explicit_offline_root_selection'if row.get('_career_inherited_selection')else
                    'restored_full_captured_selection'if row.get('_career_restored_captured_selection')else'original_selection')
            report.append(dict(root=root,skill=sid,status=status,source_prefix_sha256=_sha(raw)))
    return report
def _restore(e,root,cooldowns,now):
    b=binding(root)
    if b is None:return[]
    end=cooldowns.get(b['cd_id'],cooldowns.get(root,0));remaining=max(0,math.ceil((end-now)*1000))
    from native_career_manual_groups import cooldown_packets
    return[build_skill_cooldown(b,total_ms=max(b['native_cd_ms'],remaining),remaining_ms=remaining),
           *cooldown_packets(e,root,remaining)]

def _yuluo_view_lease(e,scope,now,state_status,*,require_generation=False):
    from native_career_missing_damage import YULUO,NS,enabled as yuluo_enabled
    if not yuluo_enabled(e,YULUO):return None
    row=(state_status or{}).get(NS)
    if(not row or tuple(row.get('scope',()))!=tuple(scope)or row.get('profile')!=profile_fingerprint(e.profile)
        or not now<row['until']):return None
    if require_generation and row.get('generation')!=e.generation and row.get('after_canglong_generation')!=e.generation:return None
    return NS,row

def _view_diff(e,scope,own,cooldowns,now,*,state_status=None,keep_roots=(),casting_root=None):
    original=getattr(e,'_career_recast_views',{});views=_clone_plain(original);packets=[]
    roots=set(original)|set(LEASES.get(e.profile['id'],{}))|set(keep_roots)
    if e.profile['id']==1 and 16113001 in e.profile.get('skills',()):roots.add(16113001)
    from native_changsheng_five_source import view_roots as actual_manual_view_roots
    roots|=set(actual_manual_view_roots(e))
    for root in sorted(roots):
        if root in keep_roots:
            views[root]=dict(scope=scope,until=now+3,profile=profile_fingerprint(e.profile),root=root)
            continue
        if (root in (16101001,15301001) and casting_root is not None and casting_root!=root
            and os.environ.get('TD_FAST_MOVEMENT')=='1'):
            lease=None
        elif root==16113001:
            lease=_yuluo_view_lease(e,scope,now,state_status if state_status is not None else (e.state or{}).get('status'),
                                    require_generation=state_status is None)
        else:
            lease=(_lease(e,root,scope,now,own,require_current_scope=False,for_ui=True)
                   if root in e.profile['skills']and enabled(e,root)else None)
        if lease:
            views[root]=dict(scope=scope,until=lease[1]['until'],profile=profile_fingerprint(e.profile),root=root)
            if root not in original:
                b=binding(root)
                if b:packets.append(build_skill_cooldown(b,total_ms=0,remaining_ms=0))
                from native_career_manual_groups import cooldown_packets
                packets.extend(cooldown_packets(e,root,0))
        elif root in original:
            if cooldowns is None:raise ValueError('Original cooldown owner required to restore recast UI')
            views.pop(root,None);packets.extend(_restore(e,root,cooldowns,now))
    return views,packets

@dataclass(frozen=True)
class Views:
    seal:object
    controller:object
    before:dict
    after:dict
    scope:tuple
    profile_sha256:str
    packets:tuple
    payload_sha256:str
    cooldown_owner:object=None

def prepare_views(e,state_after,context,*,cooldowns):
    """For actual hit/incoming/tick leases opened without a new root cast.

    The parent validates its mechanic batch and commits its single transaction
    first; only then call committed_views. No native CD dictionary is changed.
    """
    if not enabled(e):return None
    scope=tuple(context['scope'])
    if len(scope)!=4 or scope[0]!=e.actor:raise ValueError('Recast UI owned scope required')
    own=state_after.get(NAMESPACE,{}).get(str(e.profile['id']),{})
    after,packets=_view_diff(e,scope,own,cooldowns,action_now(e),state_status=state_after.get('status'))
    before=_clone_plain(getattr(e,'_career_recast_views',{}))
    return Views(_SEAL,e,before,after,scope,profile_fingerprint(e.profile),tuple(packets),_sha((after,packets)),cooldowns)

def validate_views(p):
    if p is None:return True
    if(type(p)is not Views or p.seal is not _SEAL or p.profile_sha256!=profile_fingerprint(p.controller.profile)
       or getattr(p.controller,'_career_recast_views',{})!=p.before or _sha((p.after,p.packets))!=p.payload_sha256):
        raise ValueError('Career recast UI proposal changed')
    return True

def committed_views(p):
    if p is None:return[]
    validate_views(p);p.controller._career_recast_views=_clone_plain(p.after)
    if p.cooldown_owner is not None:p.controller._career_cooldown_owner=p.cooldown_owner
    return list(p.packets)

def revoke_bound(e,*,expired_only=False):
    if not getattr(e,'_career_recast_views',{}):return[]
    owner=getattr(e,'_career_cooldown_owner',None)
    if not isinstance(owner,dict):raise ValueError('Recast UI original cooldown owner unavailable at lifecycle')
    return revoke(e,owner,expired_only=expired_only)
def revoke(e,cooldowns,*,expired_only=False):
    """Transient UI revocation, no cooldown dictionary modification/Store I/O.

    Invoke before lifecycle removes the old scope and after normal transaction
    success on consumed windows; resetting a UI never restarts the serverCD.
    """
    keep,packets=_revoke_diff(e,getattr(e,'_career_recast_views',{}),cooldowns,action_now(e),expired_only=expired_only)
    e._career_recast_views=keep;return packets

def _revoke_diff(e,views,cooldowns,now,*,expired_only):
    keep={};packets=[]
    for root,row in views.items():
        same=tuple(row['scope'])==e.scope and row['profile']==profile_fingerprint(e.profile)
        own=(e.state or{}).get(NAMESPACE,{}).get(str(e.profile['id']),{})
        if expired_only and same and now<row['until']:
            active=(_yuluo_view_lease(e,e.scope,now,(e.state or{}).get('status'),require_generation=True)
                    if root==16113001 else _lease(e,root,e.scope,now,own,for_ui=True))
            if active:keep[root]=row;continue
        packets.extend(_restore(e,root,cooldowns,now))
    return keep,packets

def prepare_revoke(e,cooldowns,*,expired_only=False,at=None):
    """原显示撤销提案，动作边界可显式给出时间，安装复用 committed_views。"""
    before=_clone_plain(getattr(e,'_career_recast_views',{}))
    after,packets=_revoke_diff(e,before,cooldowns,action_now(e)if at is None else at,expired_only=expired_only)
    return Views(_SEAL,e,before,after,e.scope,profile_fingerprint(e.profile),tuple(packets),_sha((after,packets)))
