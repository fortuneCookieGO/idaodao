"""One original-owner transaction for common effects and derived hits.

No writer/socket/task,hidden skill grant or fabricated coefficient. Actual
registered targets and original native_shenbing_hit/dungeon quotes only.
Missing coefficient/phase/other-party/revive requests are explicit deferred.
Caller folds private death/reward through its existing owner before Store;
public after_world_state/quotes are returned for that owner's single install.
"""
from dataclasses import dataclass,replace,asdict
from collections import OrderedDict
import copy,hashlib,math,os,pickle
import native_career_effects as effects
from native_career_state_patch import make,apply,validate_native_instances,_freeze,_serialized_hash,clone_plain as _clone_plain,_rs_hash_py_graph
from native_career_target_registry import bind as bind_registry,selected,validate as validate_target,point
from native_career_mechanic_state import profile_fingerprint
from native_dungeon_damage import player_from_profile,npc_from_node,_resolve,_raw_node,DamageRejected,POLICY
from native_dungeon_packets import build_unit_powers
from npc_terrain import show_committed_damage
from native_longshou_party import SharedNpcTarget
from native_purchase_store import copy_store_draft, State as _PurchaseState
from native_career_damage_modifiers import bind as bind_modifiers
from native_shenbing_hit import quote_player
from world_mob_combat import _context,_mob,apply_quote

_SEAL=object();DAMAGE=frozenset(('counter_attack','followup_damage','owned_periodic_damage','soul_damage','owned_after_defense','remote_image_hp_damage'))
class DeferredAction(ValueError):pass
class StaleOwnerPosition(ValueError):pass
def _hash(v):return hashlib.sha256(repr(_freeze(v)).encode('utf8')).hexdigest()
def _profile_stamp(profile):
    data=dict(identity=profile_fingerprint(profile),fight=profile.get('fight'),branches=profile.get('branches'))
    return _rs_hash_py_graph(data) if _rs_hash_py_graph is not None else _hash(data)
def _view(s):
    # Ephemeral read-only inputs; make() only reads and apply() detaches its result.
    return dict(powers=s.powers,travel=s.travel,world_experience=s.world_experience,
                family_brewing=s.social['brewing'],drunk_challenge=s.social['drunk_challenge'])
def _number(v,label,lo=0,hi=2**31-1):
    if type(v)not in(int,float)or not math.isfinite(v)or not lo<=v<=hi:raise ValueError('Career action '+label+' unavailable')
    return v
def _receipt(scope,context,action,index,target,generation):
    original=action.get('counter_receipt',action.get('empower_receipt',context['event_id']))
    identity=(scope,original,action.get('source_root',context.get('root')),action.get('kind'),index,target,generation)
    return 'career:'+_hash(identity)
def _sample(owner,context,private):
    from native_career_event_read import get
    view=get(owner.c.active[0].entry_skills,context)
    if view is not None:
        if not private or view.window.owner is not owner:raise StaleOwnerPosition('历史点不属于原私有owner')
        return view.position
    from native_career_action_read import get as action_read,active
    action=action_read(owner.c.active[0].entry_skills,context)
    if action is not None:
        if not private or active(owner)is not action:raise StaleOwnerPosition('动作边界不属于原私有owner')
        return point(action.position)
    sample=owner._sample()
    position=tuple(sample[0])if private and sample else tuple(sample['physical_position'])+(sample['position'][3],)if sample else None
    if position is None or point(context.get('position'))!=point(position):
        raise StaleOwnerPosition('Career action fresh owner position changed')
    return point(position)
def _rng_state(rng):
    if not callable(getattr(rng,'getstate',None))or not callable(getattr(rng,'setstate',None)):raise DeferredAction('Pure cloneable original RNG owner required')
    return rng.getstate()
def _coefficient(controller,action,context,source):
    if 'weiming_coattack' in action:
        from native_zhenwu_weiming_coattack import coefficient
        return coefficient(controller,action,context)
    from native_zhenwu_fusion import coefficient as zhenwu_fusion_coefficient
    fusion=zhenwu_fusion_coefficient(controller,action,context,source)
    if fusion is not None:return fusion
    from native_shaolin_fusion import coefficient as shaolin_fusion_coefficient
    fusion=shaolin_fusion_coefficient(controller,action,context,source)
    if fusion is not None:return fusion
    from native_tianxiang_current_source import coefficient as tianxiang_current_coefficient
    tianxiang=tianxiang_current_coefficient(controller,action,context,source)
    if tianxiang is not None:return tianxiang
    from native_tangmen_followups import coefficient as tangmen_followup_coefficient
    tangmen=tangmen_followup_coefficient(controller,action,context,source)
    if tangmen is not None:return tangmen
    from native_zhenwu_array_damage import coefficient as zhenwu_array_coefficient
    zhenwu_array=zhenwu_array_coefficient(controller,action,context,source)
    if zhenwu_array is not None:return zhenwu_array
    from native_changsheng_shadow_chain import coefficient as cs_shadow_chain_coefficient
    cs_chain=cs_shadow_chain_coefficient(controller,action,context,source)
    if cs_chain is not None:return cs_chain
    from native_yihua_dayin_owner import coefficient as yihua_dayin_coefficient
    dayin=yihua_dayin_coefficient(controller,action,context,source)
    if dayin is not None:return dayin
    from native_shaolin_array_owner import coefficient as shaolin_array_coefficient
    array=shaolin_array_coefficient(controller,action,context,source)
    if array is not None:return array
    from native_wudu_parasite_owner import coefficient as wudu_parasite_coefficient
    parasite=wudu_parasite_coefficient(controller,action,context,source)
    if parasite is not None:return parasite
    from native_career_tianxiang_explosions import coefficient as tx_explosion_coefficient
    tx_explosion=tx_explosion_coefficient(controller,action,context,source)
    if tx_explosion is not None:return tx_explosion
    from native_taibai_fenglei_mixed import coefficient as fenglei_mixed_coefficient
    fenglei=fenglei_mixed_coefficient(controller,action,context,source)
    if fenglei is not None:return fenglei
    from native_career_additional_owner import coefficient as additional_coefficient
    additional=additional_coefficient(controller,action,context,source)
    if additional is not None:return additional
    if action.get('kind')=='soul_damage':
        from native_career_wudu_tracking import coefficient
        return coefficient(controller,action,context,source)
    root=action.get('coefficient_from_root',source)
    fallback=False
    if root not in controller.profile.get('skills',()):raise DeferredAction('Coefficient root is not currently learned;no hidden permission')
    leaf=action.get('authorized_leaf')
    if leaf is not None:
        from native_career_action_read import now as action_now
        if type(leaf)is not int or not any(p.get('root')==root and p.get('skill')==leaf and p.get('flow')==context.get('flow')
            and p.get('generation')==context.get('generation')and p.get('valid')is True and action_now(controller)<=p.get('expires',0)
            for p in controller.issued.values()):raise DeferredAction('Exact leaf lacks current original issued-phase authorization')
    caster_data=player_from_profile(controller.profile,controller.actor,position=context['position']).skill_catalog
    def overlay(sid):
        if root in controller.rows and sid in controller.rows:
            node=_raw_node(controller.stage_row(root,sid))
            prior=caster_data['nodes'].get(str(sid),{})
            if node['has_logic']:node['functions']=copy.deepcopy(prior.get('functions',{}))
            caster_data['nodes'][str(sid)]=node
    overlay(root)
    branch=controller.profile.get('branches',{}).get(root)if leaf is None else None
    chosen=leaf if leaf is not None else branch
    if chosen is not None:overlay(chosen)
    spec=context.get('local_root_fallbacks',{}).get(source,context.get('local_root_fallbacks',{}).get(str(source)))
    if action.get('kind')=='owned_periodic_damage'and action.get('amount')is not None and action.get('coefficient_from_root')is None and type(spec)is not dict:
        raise DeferredAction('Absolute periodic amount has no proved coefficient;explicit learned-root fallback required,not raw HP subtraction')
    leaves,_=_resolve(root,caster_data,chosen,False,accepted_branch=branch is not None)
    if not leaves:
        if type(spec)is not dict or spec.get('policy')!='LOCAL source-root damage fallback':raise DeferredAction('No original single-root coefficient;explicit local learned-root fallback required')
        root=spec.get('root')
        if root not in controller.profile.get('skills',()):raise DeferredAction('Local coefficient fallback must be currently learned')
        leaf=None;overlay(root);leaves,_=_resolve(root,caster_data,None,False);fallback=True
    if len(leaves)!=1:raise DeferredAction('Exact single original damage leaf required;no variant/combo aggregation')
    overlay(leaves[0]['skill_id'])
    if action.get('original_child')is not None and leaf is None and action.get('policy')!='LOCAL source-root damage fallback':
        raise DeferredAction('Original followup child is not authorized;explicit current-root fallback policy required')
    return root,leaf,leaves[0]['skill_id'],fallback,caster_data

@dataclass(frozen=True)
class ActionsProposal:
    seal:object
    token:object
    owner:object
    controller:object
    registry:object
    scope:tuple
    before_state:object
    state:dict
    primitive:object
    before_store:object
    store_patch_base:object
    after_store_state:object
    before_world:object
    after_world_state:object
    targets:tuple
    private_nodes:tuple
    quotes:tuple
    packets:tuple
    unexecuted_deferred:tuple
    applied:tuple
    death_requests:tuple
    power_changes:tuple
    rng_before:object
    rng_after:object
    position:tuple
    generation:int
    profile_sha256:str
    payload_sha256:str
    expected_external_targets:tuple=()
    external_bianfu:tuple=()
    external_bianfu_hashes:tuple=()
    expected_external_world_state:object=None
    external_wudu:tuple=()
    jiuchi:object=None
    shichenzhou_retired:tuple=()
    event_read:object=None
    event_bianfu:tuple=()
    action_read:object=None
    payload_snapshot:tuple=()
    shared_cast_quotes:tuple=()
    shared_cast_control_base:object=None

def _snapshot_equal(left,right):
    if left is right:return True
    if type(left)is not type(right):return False
    if hasattr(left,'__dict__')and hasattr(right,'__dict__'):
        # State 等对象按完整属性字典比较，包含 dataclass 未参与 == 的私有字段。
        return vars(left)==vars(right)
    return left==right

try:
    from td_native_rs import hash_py_graph as _rs_hash_py_graph
except ImportError:
    _rs_hash_py_graph = None

def _fast_store_sig(item):
    travel = item.travel
    inst = travel.get('instance') if isinstance(travel, dict) else None
    inst_sig = None if not isinstance(inst, dict) else (
        inst.get('id'), inst.get('map_id'), inst.get('phase'),
        inst.get('hp'), inst.get('dead'),
        tuple(inst['casts'][-4:]) if isinstance(inst.get('casts'), list) else inst.get('casts'),
    )
    social = item.social if isinstance(item.social, dict) else {}
    return ('fast-store-sig', id(item), item.powers, item.ready_at, inst_sig,
            item.shenbing_runtime, item.world_experience,
            social.get('brewing'), social.get('drunk_challenge'))

def _snapshots_digest(snapshots):
    # 内容相同的快照只序列化一次：空闲 tick 的 before_store/store_patch_base/
    # after_store_state 内容一致，逐项序列化会重复编码同一份 1.5MB Store。
    # 键仍是完整内容（同一对象或内容相等的快照才复用），原地修改照常被发现。
    fast_deferred = os.environ.get('TD_DEFERRED_SAVE') == '1'
    unique=[];order=[]
    for item in snapshots:
        projected = _fast_store_sig(item) if fast_deferred and type(item) is _PurchaseState else item
        for index,prior in enumerate(unique):
            if _snapshot_equal(prior,projected):
                order.append(index);break
        else:
            order.append(len(unique));unique.append(projected)
    if _rs_hash_py_graph is not None:
        return _rs_hash_py_graph((unique,tuple(order)))
    return hashlib.sha256(pickle.dumps((unique,tuple(order)),protocol=5)).hexdigest()

def _payload_fields(p):
    # Seal the large detached graphs without expanding every scalar into a
    # sorted repr tuple on every validation. This digest is in-memory only.
    snapshots=(p.before_store,p.store_patch_base,p.after_store_state,p.before_world,
               p.after_world_state,p.expected_external_world_state,p.private_nodes,p.quotes,
               p.shared_cast_quotes,p.shared_cast_control_base)
    snapshots_sha=_snapshots_digest(snapshots)
    return dict(scope=p.scope,before_state=p.before_state,snapshots=snapshots_sha,
        position=p.position,state=_freeze(p.state),
        packets=tuple(b.hex()for b in p.packets),deferred=p.unexecuted_deferred,
        applied=p.applied,deaths=p.death_requests,powers=p.power_changes,rng_after=p.rng_after,
        expected_external_targets=p.expected_external_targets,external_bianfu_hashes=p.external_bianfu_hashes,
        external_wudu=tuple(v.payload for v in p.external_wudu),jiuchi=p.jiuchi.sha256 if p.jiuchi is not None else None,
        shichenzhou_retired=p.shichenzhou_retired,event_read=None if p.event_read is None else p.event_read.signature,
        event_bianfu=tuple(_bianfu_fingerprint(b)for b in p.event_bianfu),
        action_read=None if p.action_read is None else id(p.action_read))

def _fingerprint(p):
    fields=_payload_fields(p)
    if (p.payload_snapshot and p.payload_sha256==p.payload_snapshot[1]
        and _serialized_hash(fields)==p.payload_snapshot[0]):return p.payload_snapshot[1]
    return _rs_hash_py_graph(fields) if _rs_hash_py_graph is not None else _hash(fields)

def _seal_proposal(p):
    fields=_payload_fields(p)
    signature=_rs_hash_py_graph(fields) if _rs_hash_py_graph is not None else _hash(fields)
    return replace(p,payload_sha256=signature,payload_snapshot=(_serialized_hash(fields),signature))

def _bianfu_fingerprint(b):
    t=b.transition
    transition=None if t is None else dict(owner=id(t.owner),key=t.key,before=asdict(t.before),after=asdict(t.after),kind=t.kind,
        expected=t.expected_powers,changes=t.changes,packets=[x.hex()for x in t.packets],unresolved=t.unresolved,
        remaining=t.damage_remaining,absorbed=t.absorbed,control=t.control,control_source=t.control_source,at=t.at)
    return hashlib.sha256(pickle.dumps(dict(controller=id(b.controller),registry_owner=id(b.registry.owner)if b.registry else None,scope=b.scope,key=b.key,
        transition=transition,entry_before=b.entry_before,entry_scope=b.entry_scope_before,generation=b.generation_before,
        serial_before=b.serial_before,serial_after=b.serial_after,state=b.state_after,
        targets=[dict(actor=r.actor,node=id(r.node),before=r.before,after=r.after)for r in b.targets],
        packets=[x.hex()for x in b.packets],powers=b.before_powers,changes=b.changes,intents=b.intents),protocol=5)).hexdigest()

def _merge_target(base,left,right):
    """Exact disjoint writes,with only the approved control-cutoff join."""
    patch=make(base,right);special=[op for op in patch.operations if op.path==('next_attack',)]
    if special and 'next_attack'in left and left.get('next_attack')!=base.get('next_attack'):
        old=_number(base.get('next_attack'),'original NPC cutoff',0,2**53)
        a=_number(left['next_attack'],'composed NPC cutoff',old,2**53)
        b=_number(right['next_attack'],'external NPC cutoff',old,2**53)
        out=apply(left,replace(patch,operations=tuple(op for op in patch.operations if op.path!=('next_attack',))))
        out['next_attack']=max(a,b);return out
    # Identical step=None writes are already idempotent. A changed live step
    # or any unrelated conflicting field remains an ordinary write conflict.
    return apply(left,patch)

def _verify_bianfu_target(p,b,row,snapshot,canonical):
    from native_wudu_bianfu import ENTRY as BIANFU_ENTRY
    same=(type(row.node)is SharedNpcTarget and row.node.member is snapshot.member
        and row.node.generation==snapshot.generation if type(snapshot)is SharedNpcTarget else row.node is snapshot.node)
    if not same or row.before!=snapshot.before:raise ValueError('BF/Action original TargetSnapshot differs')
    allowed={'bianfu_control_until','bianfu_control','step','next_attack','bianfu_threat','bianfu_threat_policy'}
    action_geometry=(p.action_read is not None and b.registry.kind=='private' and bool(row.before.get('step')))
    if action_geometry:
        p.action_read.validate()
        if(p.action_read.owner is not p.owner or p.action_read.entry is not p.controller
           or p.action_read.scope!=p.scope or b.transition.at!=p.action_read.at):
            raise ValueError('BF stop geometry differs from its original action boundary')
        allowed.update(('physical','wire'))
    changed={k for k in set(row.before)|set(row.after)if k not in row.before or k not in row.after or row.before[k]!=row.after[k]}
    if not changed<=allowed:raise ValueError('BF target changes outside proved control/threat fields;HP is quote-only')
    expected=copy.deepcopy(row.before)
    for intent in canonical['controls']+canonical['threat']:
        if snapshot.physical[3]!=p.position[3]or math.dist(snapshot.physical[:3],p.position[:3])>intent['radius_cm']:continue
        if 'kind'in intent:
            if expected.get('control_immune')is True or b.transition.at<expected.get('super_armor_until',0):continue
            until=max(expected.get('bianfu_control_until',0),intent['until'])
            control=dict(until=until,kind=intent['kind'],source=BIANFU_ENTRY,
                scope=p.scope,native_animation_verified=False,policy=canonical['policy'])
            expected.update(bianfu_control_until=until,bianfu_control=control)
            if action_geometry:
                from native_dungeon_units import position as unit_position
                physical,wire=unit_position(row.before,p.action_read.at)
                expected.update(physical=physical,wire=wire)
            if 'step'in expected:expected['step']=None
            if 'next_attack'in expected:expected['next_attack']=max(expected['next_attack'],until)
        else:
            threat=expected.setdefault('bianfu_threat',{});value=threat.get(str(p.controller.actor),1.)
            _number(value,'original BF threat',0,2**53);threat[str(p.controller.actor)]=value*intent['multiplier']
            expected['bianfu_threat_policy']='local-baseline1-when-no-prior-score;retain-only-valid-target'
    if expected!=row.after:raise ValueError('BF target after-state differs from original sealed transition intents')

def precompose_bianfu(p,prepared):
    """BEFORE Store:authorize one exact BF-after target graph and re-seal.

    BF remains its own committed() owner. It must install after the shared
    Store and before this Action proposal. No arbitrary target mutation is
    accepted at install;only the exact approved BF-after state is accepted.
    """
    import native_bianfu_local_bridge as bridge
    from native_bianfu_effects import effects_for_transition
    if p.external_bianfu:raise ValueError('BF target composition already sealed for this action transaction')
    validate(p,cooldowns=p.owner.cooldowns)
    if type(prepared)is not bridge.Prepared or prepared.seal is not bridge._SEAL:raise ValueError('Sealed native BF Prepared required')
    registry_kind=('shared'if p.registry.private and getattr(p.owner,'shared_npc',None)is not None
        else'private'if p.registry.private else'world')
    if(prepared.controller is not p.controller or prepared.scope!=p.scope or prepared.registry is None
        or prepared.registry.owner is not p.owner or prepared.registry.controller is not p.controller
        or prepared.registry.scope!=p.scope or prepared.registry.kind!=registry_kind):
        raise ValueError('BF/Action actual owner/controller/scope differs')
    if(prepared.entry_before!=p.before_state or prepared.entry_scope_before!=p.primitive.before_scope
        or prepared.generation_before!=p.generation or prepared.serial_before!=p.primitive.before_serial):
        raise ValueError('BF/Action original controller snapshot differs')
    bridge.validate(prepared,prepared.before_powers)
    canonical=effects_for_transition(prepared.transition)if prepared.transition is not None else prepared.intents
    if prepared.transition is None and prepared.targets:raise ValueError('BF cleanup cannot invent target changes')
    if canonical!=prepared.intents:raise ValueError('BF original transition intents changed')
    targets={t.actor:t for t in p.targets};external=[];final={}
    world=copy.deepcopy(p.after_world_state);private_nodes=dict(copy.deepcopy(p.private_nodes))
    expected_world=copy.deepcopy(p.before_world)
    primitive_changes={patch.target.actor:patch.changes for patch in p.primitive.targets}
    for row in prepared.targets:
        target=targets.setdefault(row.actor,selected(p.registry,row.actor))
        _verify_bianfu_target(p,prepared,row,target,canonical)
        base=target.before
        current=copy.deepcopy(private_nodes.get(row.actor,base)if p.registry.private else world['mobs'][row.actor if row.actor in world['mobs']else str(row.actor)])
        own=copy.deepcopy(base);own.update(copy.deepcopy(primitive_changes.get(row.actor,{})))
        current=_merge_target(base,current,own)
        combined=_merge_target(base,current,row.after);final[row.actor]=combined
        external.append((row.actor,copy.deepcopy(row.before),copy.deepcopy(row.after)))
        if p.registry.private:private_nodes[row.actor]=combined
        else:
            world['mobs'][row.actor if row.actor in world['mobs']else str(row.actor)]=combined
            expected_world['mobs'][row.actor if row.actor in expected_world['mobs']else str(row.actor)]=copy.deepcopy(row.after)
    state=apply(p.state,make(p.before_state,prepared.state_after));validate_native_instances(state,p.controller.actor)
    # FX install must not lower a precomposed longer BF next_attack deadline.
    primitive_targets=tuple(replace(patch,changes={k:copy.deepcopy(final.get(patch.target.actor,{}).get(k,v))for k,v in patch.changes.items()})
        for patch in p.primitive.targets)
    primitive=replace(p.primitive,targets=primitive_targets,payload_sha256='')
    primitive=replace(primitive,payload_sha256=effects._fingerprint(primitive))
    result=replace(p,state=state,primitive=primitive,targets=tuple(targets.values()),private_nodes=tuple(private_nodes.items()),
        after_world_state=world,expected_external_targets=tuple(external),external_bianfu=(prepared,),
        external_bianfu_hashes=(_bianfu_fingerprint(prepared),),expected_external_world_state=expected_world,payload_sha256='')
    return _seal_proposal(result)

def compose_event_bianfu(p,prepared):
    """原窗口内合并BF辅助；最后由同一ActionsProposal安装，不逐次覆盖Entry。"""
    import native_bianfu_local_bridge as bridge
    validate(p,cooldowns=p.owner.cooldowns)
    if(p.event_read is None or p.event_bianfu or type(prepared)is not bridge.Prepared
       or prepared.registry.career is not p or prepared.registry.event_read is not p.event_read):
        raise ValueError('原职业事件与其原BF辅助来源必需')
    bridge.validate(prepared,prepared.before_powers,shield=False)
    if _bianfu_fingerprint(bridge.replay_window_prepared(prepared))!=_bianfu_fingerprint(prepared):
        raise ValueError('BF辅助与原算法回放不一致')
    targets={t.actor:t for t in p.targets};nodes=dict(copy.deepcopy(p.private_nodes))
    changes={patch.target.actor:copy.deepcopy(patch.changes)for patch in p.primitive.targets}
    for patch in p.primitive.targets:nodes.setdefault(patch.target.actor,copy.deepcopy(patch.target.before)).update(copy.deepcopy(patch.changes))
    for row in prepared.targets:
        target=targets.setdefault(row.actor,selected(p.registry,row.actor))
        nodes[row.actor]=copy.deepcopy(row.after)
        fields={k:copy.deepcopy(row.after[k])for k in row.after if k not in row.before or row.after[k]!=row.before[k]}
        changes.setdefault(row.actor,{}).update(fields)
    patches=tuple(effects.TargetPatch(targets[actor],values)for actor,values in changes.items())
    state=copy.deepcopy(prepared.state_after);validate_native_instances(state,p.controller.actor)
    primitive=replace(p.primitive,state=state,targets=patches,after_serial=prepared.serial_after,payload_sha256='')
    primitive=replace(primitive,payload_sha256=effects._fingerprint(primitive))
    result=replace(p,state=state,primitive=primitive,targets=tuple(targets.values()),private_nodes=tuple(nodes.items()),
        event_bianfu=(prepared,),payload_sha256='')
    return _seal_proposal(result)

def advance_dingli_effects(combat,draft,event_id,changes,rng):
    """Continue the original document HP/Dingli proposal with explicit effects."""
    from native_dungeon_combat import advance
    plans=[]
    for actor,dingli in changes:
        hp=combat.staged_hp(actor)
        plans.append(dict(target=actor,expected_hp=hp,new_hp=hp,
            expected_dingli=combat.staged_dingli(actor),new_dingli=dingli,
            killed=False,dingli_only_effect=True))
    if plans:advance(combat,draft,event_id+':dingli-effects',plans,rng)


def shared_dingli_effects(action):
    """Export only the original sealed primitive's explicit shared Dingli writes."""
    if(type(action)is not ActionsProposal or action.seal is not _SEAL
       or _fingerprint(action)!=action.payload_sha256
       or effects._fingerprint(action.primitive)!=action.primitive.payload_sha256):
        raise ValueError('Original sealed career action required for shared Dingli effects')
    return tuple((patch.target.actor,copy.deepcopy(patch.changes['dingli']))
        for patch in action.primitive.targets
        if type(patch.target)is SharedNpcTarget and 'dingli'in patch.changes)


def prepare_actions(owner,controller,actions,state,context,registry=None,cooldowns=None):
    """Detached proposal. state is the prepared transient controller draft.

    Optional context.store_draft is an existing owner's already prepared Store
    state (e.g.post incoming HP). This adapter never writes it or the Store.
    Context derived_event/career_derived_event forbids every derived child hit.
    """
    if type(actions)not in(list,tuple)or len(actions)>512:raise ValueError('Bounded career actions required')
    if any(type(a)is not dict for a in actions):raise ValueError('Typed career action required')
    if not isinstance(context.get('event_id'),str)or not context['event_id']:raise ValueError('Actual original career event receipt required')
    scope=context.get('scope')
    registry=registry or bind_registry(owner,controller,context)
    if registry.owner is not owner or registry.controller is not controller or registry.scope!=scope:raise ValueError('Action actual target registry binding changed')
    from native_career_action_read import get as action_read
    boundary_view=action_read(controller,context)
    now=_number(boundary_view.at if boundary_view is not None else context.get('now',controller.clock()),'clock',0,2**53)
    position=_sample(owner,context,registry.private)
    from native_career_image_damage import filter_actions as filter_image_actions
    actions,image_deferred=filter_image_actions(owner,controller,context,actions)
    from native_career_sister_passive import filter_status_actions
    actions,sister_passive_handled=filter_status_actions(owner,controller,actions,state)
    import native_career_wudu_tracking as wudu_tracking
    tracking=wudu_tracking.prepare(owner,controller,actions,state,context)
    if tracking is not None:
        actions=list(tracking.actions)
        context=dict(context,store_draft=tracking.store,_career_wudu_tracking=tracking)
    from native_career_tangmen_channels import route_action as tangmen_action
    actions=[tangmen_action(controller,a,context)for a in actions]
    from native_tianxiang_team_source import route as tianxiang_team_route
    actions=tianxiang_team_route(controller,actions,state,context)
    from native_wanxiang_team_source import route as wanxiang_team_route
    actions=wanxiang_team_route(controller,actions,state,context)
    from native_career_additional_owner import validate_actions as validate_additional
    validate_additional(controller,actions,context)
    from native_shaolin_array_owner import validate_actions as validate_shaolin_array
    validate_shaolin_array(controller,actions,context)
    from native_yihua_dayin_owner import validate_actions as validate_yihua_dayin
    validate_yihua_dayin(controller,actions,context)
    primitive_actions=[a for a in actions if a.get('kind')not in DAMAGE and a.get('kind')not in('heal_target','revive_target')]
    from native_career_sequence_immunity import route as sequence_immunity
    state,primitive_actions=sequence_immunity(controller,primitive_actions,state,context)
    primitive=effects.prepare(controller,primitive_actions,state,context,registry=registry,cooldowns=cooldowns,
        allocator_start=context.get('_career_allocator_start'),cooldown_base=context.get('_career_initial_cooldowns'))
    transient=_clone_plain(primitive.state);ledger=transient.setdefault('status',{}).setdefault('career_action_receipts',[])
    before_store=copy_store_draft(owner.store.state)
    # 传入的 store_draft 与已保存 Store 内容一致时，before_store 就是同一份基线，
    # 无需再拷一次；内容不同的草稿（含私有修订）仍按原路径独立分离。
    draft_store=context.get('store_draft')
    store_patch_base=copy_store_draft(draft_store) if draft_store is not None and not _snapshot_equal(draft_store,owner.store.state) else before_store
    after_store=copy_store_draft(store_patch_base)
    if type(after_store)is not type(before_store):raise ValueError('Original Store draft type changed')
    from native_dungeon_combat import begin as begin_jiuchi,action_group as jiuchi_group,advance as advance_document
    from native_dungeon_conglongyu_combat import Combat as ConglongyuCombat
    from native_dungeon_sisters_combat import Combat as SistersCombat
    from native_dungeon_juezhi_combat import Combat as JuezhiCombat
    from native_dungeon_heloumingyue_combat import Combat as HeloumingyueCombat
    from native_dungeon_azhu_combat import Combat as AzhuCombat
    jiuchi=copy.deepcopy(context['_jiuchi_combat'])if context.get('_jiuchi_combat')is not None else begin_jiuchi(owner,after_store)if registry.private else None
    if type(jiuchi)is HeloumingyueCombat and context.get('_heloumingyue_hit')is not None:
        jiuchi.authorize_incoming(context['_heloumingyue_hit'])
    jiuchi_pending=False;jiuchi_key=None;jiuchi_plans=[]
    has_world_mut_actions=any(type(a)is dict and a.get('kind') in DAMAGE for a in actions)
    original_world=None if registry.private else _clone_plain(owner.state)
    if registry.private:
        after_world=None
    elif 'world_draft' in context and context['world_draft'] is not None:
        after_world=_clone_plain(context['world_draft'])
    elif has_world_mut_actions:
        after_world=_clone_plain(original_world)
    else:
        after_world=original_world
    if not registry.private and _context(after_world)!=_context(owner.state):raise ValueError('Prepared public world scope changed')
    targets={p.target.actor:p.target for p in primitive.targets}
    private_nodes={a:_clone_plain(t.before)for a,t in targets.items()}if registry.private else{}
    quotes=[];packets=[];deferred=[dict(a,executed=False)for a in primitive.deferred];applied=list(primitive.applied);deaths=[];powers={}
    shared_cast_quotes=[]
    rng_before=None;rng_after=None;rng=None
    if type(jiuchi)in(JuezhiCombat,ConglongyuCombat,SistersCombat,HeloumingyueCombat,AzhuCombat):
        rng_before=_rng_state(owner.rng);rng=copy.deepcopy(owner.rng)
    staged_rng=context.get('_career_original_rng_after')
    if staged_rng is not None:
        if type(staged_rng)is not tuple:raise ValueError('Original primary quote RNG continuation must be a state tuple')
        rng_before=_rng_state(owner.rng);rng=copy.deepcopy(owner.rng)
        try:rng.setstate(staged_rng)
        except (TypeError,ValueError,OverflowError)as exc:raise ValueError('Invalid original primary quote RNG continuation')from exc
        rng_after=rng.getstate()
    clone=copy.copy(controller);clone.state=transient;clone.scope=scope
    clone._career_mirror_source=controller
    hp=after_store.powers.get(0)
    if type(hp)not in(tuple,list)or len(hp)!=2 or hp[0]<=0:heal_alive=False
    else:heal_alive=True
    for index,action in enumerate(actions):
        if type(action)is not dict:raise ValueError('Typed career action required')
        kind=action.get('kind')
        if kind not in DAMAGE and kind not in('heal_target','revive_target'):continue
        if jiuchi is not None and kind in DAMAGE:
            group=jiuchi_group(action,index,controller,context)
            if group!=jiuchi_key:
                if jiuchi_pending:advance_document(jiuchi,after_store,context['event_id']+':'+repr(jiuchi_key),jiuchi_plans,rng)
                jiuchi_key=group;jiuchi_pending=False;jiuchi_plans=[]
        source=action.get('source_root',context.get('root'))
        if type(source)is not int or source not in controller.profile.get('skills',()):raise ValueError('Action source must be a currently learned authenticated root')
        if kind=='revive_target':deferred.append(dict(action,reason='separate proved revive source/owner required',executed=False));continue
        if kind=='heal_target':
            target=action.get('target',controller.actor)
            if target in('self','source','EventSource'):target=controller.actor
            if target in('party','team'):
                from native_solo_team import SoloTeam
                from native_raid_team import RaidTeam
                team=getattr(owner.c,'team',None)
                own=type(team)is SoloTeam and team.actor==controller.actor and bool(team.team_id)
                if type(team)is RaidTeam and team.c is owner.c and team.actor==controller.actor:
                    own=bool(team.own_membership()[0])
                if not own:
                    deferred.append(dict(action,reason='actual active current self membership required',executed=False));continue
                target=controller.actor
            if target!=controller.actor:deferred.append(dict(action,reason='other real party members not implemented;no fake member',executed=False));continue
            if not heal_alive:deferred.append(dict(action,reason='heal_target cannot revive HP0',executed=False));continue
            current,maximum=after_store.powers[0]
            if action.get('expected_hp')is not None and tuple(action['expected_hp'])!=(current,maximum):raise ValueError('Heal actual staged HP CAS changed')
            amount=action.get('amount')
            if type(amount)is not int or amount<=0:raise ValueError('Positive quoted self heal amount required')
            receipt=_receipt(scope,context,action,index,target,'player')
            if receipt in ledger:continue
            from native_dungeon_healing import received
            amount=received(owner,amount)
            after_store.powers[0]=(min(maximum,current+amount),maximum);powers[0]=after_store.powers[0];ledger.append(receipt)
            applied.append(dict(kind=kind,target=target,receipt=receipt,amount=after_store.powers[0][0]-current,source_root=source));continue
        if context.get('derived_event')is True or context.get('career_derived_event')is True or action.get('trigger_recursive')is True:
            deferred.append(dict(action,reason='derived-event recursion forbidden',executed=False));continue
        target_id=action.get('target',context.get('target'))
        if target_id in('hit','selected','EventTarget'):target_id=context.get('target')
        target=selected(registry,target_id)
        receipt=_receipt(scope,context,action,index,target.actor,target.generation)
        if receipt in ledger:continue
        from native_career_image_periodic import prepare as prepare_remote_periodic
        remote_periodic=prepare_remote_periodic(owner,controller,action,context,target,transient)
        if remote_periodic is not None:
            ledger.append(receipt);applied.append(remote_periodic);continue
        from native_career_image_followup import prepare as prepare_remote_followup,combatant as followup_combatant,enqueue as enqueue_remote_followup
        remote_followup=prepare_remote_followup(owner,controller,action,context,target)
        if remote_followup is not None:
            node=dict(target.before,hp=tuple(remote_followup[2]['plan']['new_hp']))
        elif registry.private:
            targets.setdefault(target.actor,target)
            node=private_nodes.setdefault(target.actor,copy.deepcopy(target.before))
            prior=(context.get('_career_primary_hp_after',{}).get(target.actor)if type(target)is SharedNpcTarget
                else after_store.travel.get('instance',{}).get('hp',{}).get(str(target.actor)))
            if prior is not None:node['hp']=tuple(prior)
            if not any(q['target']==target.actor for q in quotes):
                primary_dingli=context.get('_career_primary_dingli_after',{}).get(target.actor)
                if primary_dingli is not None:node['dingli']=tuple(primary_dingli)
                if type(jiuchi)in(JuezhiCombat,ConglongyuCombat,SistersCombat,HeloumingyueCombat,AzhuCombat):node['dingli']=jiuchi.staged_dingli(target.actor)
        else:
            targets.setdefault(target.actor,target)
            node=after_world['mobs'][target.actor if target.actor in after_world['mobs']else str(target.actor)]
        if node['hp'][0]<=0:deferred.append(dict(action,reason='target already killed by preceding quoted action',executed=False));continue
        maximum_range=action.get('maximum_range_cm')
        if maximum_range is not None and(position[3]!=target.physical[3]or math.dist(position[:3],target.physical[:3])>_number(maximum_range,'maximum range',0,10000)):
            deferred.append(dict(action,reason='actual target outside additional action range',executed=False));continue
        shaolin_fusion_bonuses={};yihua_fusion_bonuses={};wanxiang_fusion_bonuses={}
        if kind=='remote_image_hp_damage':
            from native_career_image_transfer import quote as remote_image_quote
            plan=remote_image_quote(owner,controller,action,context,target,node,transient,document_combat=jiuchi);coef=source;fallback=False
        elif kind=='owned_after_defense':
            from native_career_periodic_owner import quote as periodic_quote
            from native_wudu_blood_area import quote as wudu_blood_quote
            plan=wudu_blood_quote(controller,owner,action,context,target,node)
            if plan is None:plan=periodic_quote(controller,owner,action,context,target,node,document_combat=jiuchi)
            coef=source;fallback=False
        else:
            try:
                coef,leaf,actual_leaf,fallback,catalog=_coefficient(controller,action,context,source)
                if rng is None:rng_before=_rng_state(owner.rng);rng=copy.deepcopy(owner.rng)
                caster=player_from_profile(controller.profile,controller.actor,hp=after_store.powers[0],dingli=context.get('powers',{}).get(3),position=position)
                caster=replace(caster,skill_catalog=catalog)
                from native_tangmen_followups import caster as tangmen_followup_caster
                caster=tangmen_followup_caster(controller,action,context,caster)
                from native_zhenwu_array_damage import caster as zhenwu_array_caster
                from native_zhenwu_fusion import caster as zhenwu_fusion_caster
                caster=zhenwu_fusion_caster(controller,action,context,caster)
                caster=zhenwu_array_caster(controller,action,context,caster)
                from native_career_tianxiang_explosions import caster as tx_explosion_caster
                caster=tx_explosion_caster(controller,action,context,caster)
                from native_shaolin_array_owner import caster as shaolin_array_caster
                caster=shaolin_array_caster(controller,action,context,caster)
                from native_shaolin_fusion import caster as shaolin_fusion_caster
                caster=shaolin_fusion_caster(controller,action,context,caster)
                from native_yihua_dayin_owner import caster as yihua_dayin_caster
                caster=yihua_dayin_caster(controller,action,context,caster)
                from native_changsheng_shadow_chain import caster as cs_shadow_chain_caster
                caster=cs_shadow_chain_caster(controller,action,context,caster)
                if 'weiming_coattack' in action:
                    from native_zhenwu_weiming_coattack import caster as coattack_caster
                    caster=coattack_caster(action,caster)
                caster=effects.modify_combatant(clone,caster)
                npc=(followup_combatant(remote_followup)if remote_followup is not None else
                     npc_from_node(node,position=target.physical,now=context.get('now'))if registry.private
                     else _mob(node,_context(after_world),generation=target.generation,service_actor_ids=registry.service_ids))
                if remote_followup is None:
                    npc=effects.modify_combatant(clone,npc)
                    if jiuchi is not None:npc=jiuchi.project(npc)
                    elif registry.private:
                        from native_dungeon_zhuque import current as zhu_current
                        from native_dungeon_gongsunling import current as gsl_current
                        mechanic=zhu_current(owner) or gsl_current(owner)
                        if mechanic is not None:npc=mechanic.project(npc)
                values=dict(damage_multiplier=_number(action.get('multiplier',1),'derived multiplier',0,1000),
                    dingli_damage_multiplier=_number(action.get('determination_multiplier',1),'derived Dingli multiplier',0,1000))
                if kind=='followup_damage' and source==16107001:
                    from native_taibai_mechanics import attack_passives
                    values.update(attack_passives(controller.profile,context['powers']))
                if kind=='soul_damage'and source==17131101:
                    from native_wudu_mechanics import shaqi_damage_multiplier
                    values['damage_multiplier']*=shaqi_damage_multiplier(
                        controller.profile,context.get('battle'),context['powers'][9])
                from native_zhenwu_fusion import MARK as zhenwu_fusion_mark
                if zhenwu_fusion_mark in action or 'shouzhong_cast' in action or 'weiming_coattack' in action:
                    from native_zhenwu_mechanics import attack_passives
                    values.update((field,value) for _,field,value,_ in attack_passives(
                        controller.profile,context['powers'][10][0]))
                from native_wudu_fusion import soul_bonus as jihun_soul_bonus
                jihun_until=jihun_soul_bonus(controller,state,context)if kind=='soul_damage'else None
                if jihun_until is not None:values['damage_multiplier']*=1.25
                from native_shaolin_fusion import damage_values as shaolin_fusion_damage
                values,shaolin_fusion_bonuses=shaolin_fusion_damage(owner,controller,action,state,context,values)
                from native_shendao_fusion import eagle_damage as tianya_eagle_damage
                values=tianya_eagle_damage(controller,action,context,values)
                from native_yihua_fusion import derived_values as yihua_fusion_damage
                values,yihua_fusion_bonuses=yihua_fusion_damage(owner,controller,state,dict(context,now=now,position=position),target,values)
                from native_career_target_conditions import amplify as target_condition_damage
                values=target_condition_damage(controller,target.actor,values,registry=registry)
                from native_career_internal_injury import derived_modifiers as injury_modifiers
                values=injury_modifiers(clone,context,values)
                from native_tangmen_followups import damage_values as tangmen_damage_values
                values=tangmen_damage_values(controller,target,values)
                from native_tianxiang_current_source import damage_values as tianxiang_current_values
                values=tianxiang_current_values(controller,action,context,values)
                from native_wanxiang_original_core_knacks import derived_modifiers as original_wanxiang_derived
                values=original_wanxiang_derived(controller,context,values)
                from native_wanxiang_fusion import derived as moqian_derived
                values,wanxiang_fusion_bonuses=moqian_derived(controller,state,now,values)
                modifiers=bind_modifiers(values,actor=controller.actor,target=npc.actor_id,root=coef,skill=actual_leaf,scope=scope,
                    flow=context.get('flow'),generation=context.get('generation'),phase='career_derived:'+receipt)
                qctx=dict(context,target=npc.actor_id,target_powers={0:tuple(node['hp'])},derived_event=True,career_derived_event=True)
                # quote_player uses owner.rng only through explicit rng kwargs.
                # Drinking quote_hit internally reads owner.rng,so bind a shallow
                # original owner view with the cloned RNG as well.
                quote_owner=copy.copy(owner);quote_owner.rng=rng
                paid_quote=None
                if(type(target)is SharedNpcTarget and target.member.encounter.azhu_admission
                   and context['event_id'].startswith('cast:')
                   and source==11160101 and coef==11160201 and kind=='followup_damage'):
                    paid_quote=dict(receipt=receipt,root=coef,leaf=leaf,caster=caster,
                        context=copy.deepcopy(qctx),source_state=copy.deepcopy(clone.state),
                        modifiers=modifiers,at=now,rng_before=rng.getstate(),
                        profile=_profile_stamp(controller.profile))
                plan=quote_player(quote_owner,coef,caster,npc,root=coef,resolved_spell=leaf,context=qctx,policy=POLICY,rng=rng,
                    aggregate_combo=False,now=now,career_modifiers=modifiers,document_combat=None if remote_followup is not None else jiuchi,
                    remote_image=remote_followup[1].selection if remote_followup is not None else None)
                if plan.get('non_damaging')is True:raise DeferredAction('Original root has no usable coefficients')
            except (DamageRejected,DeferredAction)as exc:
                deferred.append(dict(action,reason=str(exc),executed=False));continue
        plan=copy.deepcopy(plan);plan.update(derived_event=True,trigger_recursive=False,source_career_root=source,coefficient_from_root=coef,
            coefficient_policy=action.get('coefficient_policy')or(__import__('native_career_periodic_owner').POLICY if kind=='owned_after_defense'else'current original description KNIFE4/.216;LOCAL3800cm source mark envelope'if kind=='soul_damage'else'explicit LOCAL learned-root fallback'if fallback or action.get('policy')=='LOCAL source-root damage fallback'else'original existing learned root/exact issued leaf'))
        if kind=='soul_damage'and jihun_until is not None:plan['jihun_slayer_until']=jihun_until
        plan.update(shaolin_fusion_bonuses)
        plan.update(yihua_fusion_bonuses)
        plan.update(wanxiang_fusion_bonuses)
        from native_shendao_fusion import eagle_metadata
        plan.update(eagle_metadata(controller,action))
        from native_career_tianxiang_explosions import metadata as tx_explosion_metadata
        plan.update(tx_explosion_metadata(action))
        from native_shaolin_array_owner import metadata as shaolin_array_metadata
        plan.update(shaolin_array_metadata(action))
        from native_shaolin_fusion import MARK as SHAOLIN_FUSION_MARK
        if SHAOLIN_FUSION_MARK in action:plan[SHAOLIN_FUSION_MARK]=action[SHAOLIN_FUSION_MARK]
        from native_yihua_dayin_owner import metadata as yihua_dayin_metadata
        plan.update(yihua_dayin_metadata(action))
        from native_changsheng_shadow_chain import metadata as cs_shadow_chain_metadata
        plan.update(cs_shadow_chain_metadata(action))
        if 'weiming_coattack' in action:
            plan.update((key,action[key]) for key in ('weiming_coattack','original_numeric_leaf','damage_source_actor'))
            from native_zhenwu_weiming_coattack import hit_effects
            primitive=hit_effects(primitive,transient,target,plan,context)
        if remote_followup is not None:
            applied.append(enqueue_remote_followup(owner,controller,action,context,remote_followup,plan,transient));ledger.append(receipt);continue
        quote=dict(context=_context(after_world)if not registry.private else dict(owner=controller.actor,map_id=scope[1],scene=scope[2]),
            receipt=receipt,target=target.actor,generation=target.generation,template_id=node.get('template_id'),
            expected_position=target.physical,damage_plan=plan,death_token=f'{scope[2]}:{target.actor}:{target.generation}'if plan['killed']else None,
            resources_consumed=False,rewards=None,derived_event=True)
        if kind not in('remote_image_hp_damage','owned_after_defense') and paid_quote is not None:
            shared_cast_quotes.append(paid_quote)
        if registry.private and type(target)is not SharedNpcTarget:
            ctx=after_store.travel.get('instance')
            if not ctx or(ctx['map_id'],ctx['id'])!=(scope[1],scope[3]):raise ValueError('Actual private Store instance changed')
            prior=ctx['hp'].get(str(target.actor))
            if prior is not None and tuple(prior)!=tuple(plan['expected_hp']):raise ValueError('Private staged target HP CAS changed')
            if prior is None and plan['expected_hp'][0]!=plan['expected_hp'][1]:raise ValueError('Missing nonfull private saved HP')
            if receipt in ctx['casts']:raise ValueError('Private derived receipt already committed')
            ctx['hp'][str(target.actor)]=list(plan['new_hp']);ctx['casts']=(ctx['casts']+[receipt])[-256:]
            node.update(hp=tuple(plan['new_hp']),dingli=tuple(plan['new_dingli']),aggro=True)
        elif type(target)is SharedNpcTarget:
            node.update(hp=tuple(plan['new_hp']),dingli=tuple(plan['new_dingli']),aggro=True)
        else:
            if kind=='remote_image_hp_damage':
                from native_career_image_transfer import apply_world as remote_image_world
                after_world,_=remote_image_world(after_world,quote)
            else:after_world,_=apply_quote(after_world,quote)
        if 'shouzhong_cast' in action:
            from native_zhenwu_array_damage import mark_hit
            if not registry.private:
                mobs=after_world['mobs'];node=mobs[target.actor if target.actor in mobs else str(target.actor)]
            primitive=mark_hit(primitive,target,node,plan,now)
        ledger.append(receipt);quotes.append(quote);applied.append(dict(kind=kind,target=target.actor,receipt=receipt,derived_event=True,source_root=source))
        packets.append(build_unit_powers(target.actor,hp=plan['new_hp'],dingli=plan['new_dingli']))
        if plan['killed']:deaths.append(dict(receipt=receipt,target=target.actor,generation=target.generation,
            private=registry.private and type(target)is not SharedNpcTarget,shared=type(target)is SharedNpcTarget,
            quote=quote,requires_existing_death_owner=True))
        if jiuchi is not None:jiuchi_pending=True;jiuchi_plans.append(plan)
    if jiuchi_pending:advance_document(jiuchi,after_store,context['event_id']+':'+repr(jiuchi_key),jiuchi_plans,rng)
    if type(jiuchi)in(JuezhiCombat,ConglongyuCombat,SistersCombat,HeloumingyueCombat,AzhuCombat):
        advance_dingli_effects(jiuchi,after_store,context['event_id'],
            ((patch.target.actor,patch.changes['dingli'])for patch in primitive.targets
             if 'dingli'in patch.changes),rng)
    if type(jiuchi)is HeloumingyueCombat and context.get('_heloumingyue_guard')is not None:
        jiuchi.record_guard(after_store,context['_heloumingyue_guard'])
    jiuchi_transition=jiuchi.seal(after_store)if jiuchi is not None else None
    if jiuchi_transition is not None:
        for actor in jiuchi.healed:
            target=targets.setdefault(actor,selected(registry,actor))
            node=private_nodes.setdefault(actor,copy.deepcopy(target.before));node['hp']=jiuchi.staged_hp(actor)
    transient['status']['career_action_receipts']=ledger[-512:]
    if powers:packets.append(build_unit_powers(controller.actor,powers=powers))
    if rng is not None:rng_after=rng.getstate()
    validate_native_instances(transient,controller.actor)
    if not registry.private:
        from world_experience_state import capture
        capture(owner,after_store,after_world)
    p=ActionsProposal(_SEAL,object(),owner,controller,registry,scope,_clone_plain(controller.state),transient,primitive,before_store,store_patch_base,after_store,
        original_world,after_world,tuple(targets.values()),tuple((a,n)for a,n in private_nodes.items()),tuple(quotes),tuple(packets),tuple(deferred),
        tuple(applied),tuple(deaths),tuple(sorted(powers.items())),rng_before,rng_after,position,controller.generation,_profile_stamp(controller.profile),'')
    from native_career_event_read import get
    p=replace(p,jiuchi=jiuchi_transition,event_read=get(controller,context),action_read=boundary_view,
              shared_cast_quotes=tuple(shared_cast_quotes))
    if tracking is not None:
        powers.update(tracking.changes);applied.extend(tracking.handled)
        p=replace(p,power_changes=tuple(sorted(powers.items())),applied=tuple(applied),external_wudu=(tracking,))
    if image_deferred:p=replace(p,unexecuted_deferred=(*p.unexecuted_deferred,*image_deferred))
    if sister_passive_handled:p=replace(p,applied=(*p.applied,*sister_passive_handled))
    return _seal_proposal(p)

def _check(p,*,merge=False,after_store=False):
    if type(p)is not ActionsProposal or p.seal is not _SEAL:raise ValueError('Sealed career action proposal required')
    e=p.controller
    if p.event_read is not None:p.event_read.validate(e)
    from native_career_action_read import get as action_read
    if action_read(e,dict(scope=p.scope,position=p.position))is not p.action_read:
        raise ValueError('Career action execution boundary changed')
    if p.token in getattr(e,'_career_action_installed',{}):raise ValueError('Career action already installed')
    if e.generation!=p.generation or _profile_stamp(e.profile)!=p.profile_sha256:raise ValueError('Career action source generation/profile changed')
    if e.scope!=p.primitive.before_scope and not(merge and p.primitive.before_scope is None and e.scope==p.scope):raise ValueError('Career action transient scope changed')
    if _fingerprint(p)!=p.payload_sha256:raise ValueError('Career action proposal payload changed')
    if len(p.external_bianfu)!=len(p.external_bianfu_hashes)or any(_bianfu_fingerprint(b)!=h for b,h in zip(p.external_bianfu,p.external_bianfu_hashes)):
        raise ValueError('Approved BF source proposal changed')
    if not merge and e.state!=p.before_state:raise ValueError('Career action transient source changed')
    if p.rng_before is not None and _rng_state(p.owner.rng)!=p.rng_before:raise ValueError('Career action original RNG changed')
    if not after_store and vars(p.owner.store.state)!=vars(p.before_store):raise ValueError('Career action original Store changed')
    if not after_store and p.before_world is not None and p.owner.state!=p.before_world:raise ValueError('Career action public world changed')
    from native_career_wudu_tracking import validate as validate_tracking
    for tracking in p.external_wudu:validate_tracking(tracking,after_store=after_store)
    if not after_store:
        import native_bianfu_local_bridge as bridge
        for b in p.event_bianfu:bridge.validate(b,b.before_powers,shield=False)
        from native_career_image_periodic import validate_proposal as validate_remote_periodic
        validate_remote_periodic(p)
        from native_career_image_transfer import incoming as remote_image_incoming
        for q in p.quotes:
            row=q['damage_plan'].get('remote_image_request')
            if row is not None and row not in remote_image_incoming(p.owner,e):raise ValueError('Remote image request changed before original HP Store')
        from native_tianxiang_team_source import validate_proposal as validate_tianxiang_team
        validate_tianxiang_team(p)
        from native_wanxiang_team_source import validate_proposal as validate_wanxiang_team
        validate_wanxiang_team(p)
        from native_zhenwu_array_damage import validate_proposal as validate_zhenwu_array
        validate_zhenwu_array(p)
        from native_zhenwu_fusion import validate_proposal as validate_zhenwu_fusion
        validate_zhenwu_fusion(p)
        from native_career_periodic_owner import validate_proposal as validate_periodic
        validate_periodic(p)
        from native_wudu_fusion import validate_derived as validate_jihun_derived
        validate_jihun_derived(p)
        from native_shaolin_array_owner import validate_proposal as validate_shaolin_array_proposal
        validate_shaolin_array_proposal(p)
        from native_shaolin_fusion import validate_proposal as validate_shaolin_fusion_proposal
        validate_shaolin_fusion_proposal(p)
        from native_shendao_fusion import validate_proposal as validate_tianya_proposal
        validate_tianya_proposal(p)
        from native_yihua_dayin_owner import validate_proposal as validate_yihua_dayin_proposal
        validate_yihua_dayin_proposal(p)
        from native_yihua_fusion import validate_derived as validate_yihua_fusion_derived
        validate_yihua_fusion_derived(p)
        from native_xueyi_autonomous import validate_proposal as validate_sister_autonomous
        validate_sister_autonomous(p)
        from native_wanxiang_fusion import validate_proposal as validate_moqian
        validate_moqian(p)
    return True
def validate(p,*,cooldowns=None):
    _check(p);effects.validate(p.primitive,cooldowns=cooldowns)
    from native_dungeon_combat import validate as validate_jiuchi
    validate_jiuchi(p.jiuchi,p.after_store_state)
    for t in p.targets:validate_target(t)
    if p.external_bianfu:
        import native_bianfu_local_bridge as bridge
        for b in p.external_bianfu:bridge.validate(b,b.before_powers)
    from native_career_event_read import KEY
    _sample(p.owner,dict(position=p.position,**{KEY:p.event_read}),p.registry.private)
    return True

def prepare_event_batch(window,*,terminal=None):
    """在原owner内合并已验证的历史环境事件，形成唯一常规安装提案。"""
    from native_career_event_read import EventReadWindow
    from native_combat_effect_pipeline import validate as validate_incoming,_thaw
    if type(window)is not EventReadWindow or not window.events and window.mechanism is None:raise ValueError('原职业事件窗口及完整来袭链必需')
    window.validate();parts=[];powers=window.powers;state=window.entry.fresh_state(window.scope)
    serial=window.entry.serial;cooldowns=copy.deepcopy(window.before_cooldowns)
    store=copy_store_draft(window.before_store);prefix=[];replayed={}
    mechanism=None if window.mechanism is None else window.mechanism.replay(store)
    if window.defense is not None:
        if window.defense.events!=window.events:raise ValueError('原职业/防御事件表不一致')
    targets=copy.deepcopy({actor:row[1]for actor,row in window.targets.items()});changed={}
    from native_dungeon_azhu_gold import Proposal as AzhuGold,replay as replay_gold
    incoming_steps=[step for step in window.steps if type(step)is not AzhuGold]
    gold_steps=[step for step in window.steps if type(step)is AzhuGold]
    if(len(incoming_steps)!=len(window.events)or any(a is not b for a,b in zip(incoming_steps,window.events))
       or len(gold_steps)!=len(window.gold)or any(a is not b for a,b in zip(gold_steps,window.gold))):
        raise ValueError('职业事件表与原逐击计算回放顺序不一致')
    gold_rng=None;gold_quotes=[];gold_deaths=[]
    for event in window.steps:
        if mechanism is not None:
            store=mechanism.before(event,store);mechanism.sync_targets(targets,changed)
        gold=type(event)is AzhuGold
        if gold:
            event.validate();view=event.source.view;p=event.action
            if event.rng_before!=(window.owner.rng.getstate()if gold_rng is None else gold_rng):raise ValueError('金扇原奖励RNG链不连续')
            gold_rng=event.rng_after;gold_quotes.extend(p.quotes);gold_deaths.extend(p.death_requests)
        else:
            if window.defense is None and len(event.stages)!=1:raise ValueError('职业环境批次不能丢弃其他防御阶段')
            validate_incoming(event,window.scope,powers)
            view,p=window.event_effects[event.event_id]
            validate(p,cooldowns=window.owner.cooldowns)
            replay,replay_effects=window.replay_event(event)
            replayed[event.event_id]=replay
            if((event.before,event.after,event.original_damage,event.damage_remaining,event.feedback_damage,event.packets,
                tuple(s.before for s in event.stages),p.payload_sha256)
               !=(replay.before,replay.after,replay.original_damage,replay.damage_remaining,replay.feedback_damage,replay.packets,
                  tuple(s.before for s in replay.stages),replay_effects.payload_sha256)):
                raise ValueError('职业事件资源/气血/反馈须与原逐击计算回放一致')
        if(view.window is not window or view.revision!=len(parts)or view.state!=state or view.serial!=serial or view.cooldowns!=cooldowns
           or vars(view.store)!=vars(store)or view.targets!=targets or type(p)is not ActionsProposal
           or p.owner is not window.owner or p.controller is not window.entry or p.event_read is not view or not gold and(p.quotes or p.death_requests)
           or p.external_bianfu or p.external_wudu or p.jiuchi is not None or p.before_world is not None):
            raise ValueError('职业事件逐次状态/目标链或外部来源未闭合')
        state=copy.deepcopy(p.state);serial=p.primitive.after_serial;cooldowns.update(dict(p.primitive.cooldown_after))
        if gold:
            for actor,node in p.private_nodes:
                changed.setdefault(actor,set()).update(k for k,v in node.items()if targets[actor].get(k)!=v)
        targets.update({actor:copy.deepcopy(node)for actor,node in p.private_nodes})
        for patch in p.primitive.targets:
            targets[patch.target.actor].update(copy.deepcopy(patch.changes))
            changed.setdefault(patch.target.actor,set()).update(patch.changes)
        if not gold:powers=_thaw(event.after);prefix.append(event)
        parts.append(p)
        store=copy_store_draft(p.after_store_state);store.powers.update({i:v for i,v in powers.items()if i in store.powers})
        if window.defense is not None:store.shenbing_runtime=window.defense._runtime(prefix)
    if window.defense is not None:window.defense._check_chain(replayed=replayed)
    if mechanism is not None:
        store=mechanism.finish(store);mechanism.sync_targets(targets,changed)
    if not parts:
        p=window.empty_effects
        if type(p)is not ActionsProposal or p.event_read.window is not window or p.quotes or p.death_requests or p.external_wudu or p.jiuchi is not None:
            raise ValueError('无伤害机制窗口须有原空动作提案')
        validate(p,cooldowns=window.owner.cooldowns)
        replay=window._poll_effects(p.event_read,p.event_read.window.context.get('event_id','')or
            'azhu-empty:'+window.mechanism.before['generation']+':'+str(window.mechanism.before['serial']))
        if p.payload_sha256!=replay.payload_sha256 or vars(p.event_read.store)!=vars(store):raise ValueError('无伤害阿筑窗口原动作与时间轴回放不符')
        state=copy.deepcopy(p.state);serial=p.primitive.after_serial;parts.append(p)
    if(state!=window.working_state or powers!=window.working_powers or targets!=window.working_targets
       or serial!=window.working_serial or cooldowns!=window.working_cooldowns or vars(store)!=vars(window.working_store)):
        raise ValueError('职业批次状态/Store终值与原逐击链不符')
    replay_terminal=window._prepare_terminal(state,powers,serial,store=store)
    if window._terminal_digest(replay_terminal)!=window._terminal_digest(terminal):
        raise ValueError('职业终态清理须继承原逐击链并通过生命周期回放')
    terminal_bianfu=()if terminal is None or terminal['bianfu']is None else(terminal['bianfu'],)
    if terminal is not None:
        state=copy.deepcopy(terminal['state'])
        if terminal_bianfu:serial=terminal_bianfu[0].serial_after
        if terminal['sister']is not None:store=copy_store_draft(terminal['sister'].after_store_state)
    registry=bind_registry(window.owner,window.entry,window.context)
    actual={actor:selected(registry,actor)for actor in changed}
    patches=tuple(effects.TargetPatch(actual[actor],{k:copy.deepcopy(targets[actor][k])for k in keys})for actor,keys in changed.items())
    used={key for p in parts for key,_ in p.primitive.cooldown_after}
    primitive=replace(parts[0].primitive,token=object(),state=state,after_serial=serial,targets=patches,
        packets=tuple(packet for p in parts for packet in p.primitive.packets),
        cooldown_before=tuple(sorted((k,window.before_cooldowns.get(k,0))for k in used)),
        cooldown_after=tuple(sorted((k,cooldowns[k])for k in used)),
        applied=tuple(a for p in parts for a in p.primitive.applied),
        deferred=tuple(a for p in parts for a in p.primitive.deferred),payload_sha256='')
    primitive=replace(primitive,payload_sha256=effects._fingerprint(primitive))
    sample=window.owner._sample()
    if sample is None:raise StaleOwnerPosition('职业批次封存要求本场最新实际位置')
    position=_sample(window.owner,dict(position=tuple(sample[0])),True)
    result=replace(parts[0],token=object(),registry=registry,event_read=None,primitive=primitive,state=state,
        before_store=copy_store_draft(window.before_store),store_patch_base=copy_store_draft(window.before_store),
        after_store_state=copy_store_draft(store),targets=tuple(actual.values()),
        private_nodes=tuple((actor,copy.deepcopy(targets[actor]))for actor in actual),position=position,
        event_bianfu=tuple(b for p in parts for b in p.event_bianfu)+terminal_bianfu,
        quotes=tuple(gold_quotes),death_requests=tuple(gold_deaths),
        rng_before=window.owner.rng.getstate()if gold_rng is not None else None,rng_after=gold_rng,
        packets=tuple(packet for p in parts for packet in p.packets),
        applied=tuple(a for p in parts for a in p.applied),
        unexecuted_deferred=tuple(a for p in parts for a in p.unexecuted_deferred),
        power_changes=tuple(sorted((i,pair)for i,pair in powers.items()if pair!=window.powers[i])),payload_sha256='')
    if mechanism is not None:
        from native_dungeon_azhu_combat import from_history
        result=replace(result,jiuchi=from_history(window.mechanism,store))
    result=_seal_proposal(result)
    validate(result,cooldowns=window.owner.cooldowns);validate_store_draft(result,store,death_owner_prepared=window.death_receipts)
    return result
def _merge_validated_state(p,current_state):
    result=apply(current_state,make(p.before_state,p.state))
    validate_native_instances(result,p.controller.actor)
    return result

def merge_state(p,current_state):
    _check(p,merge=True,after_store=True)
    return _merge_validated_state(p,current_state)
def merge_store_state(p,current_store):
    """Compose touched HP/travel with another disjoint owner Store draft."""
    _check(p,merge=True,after_store=True);view=apply(_view(current_store),make(_view(p.store_patch_base),_view(p.after_store_state)))
    result=copy_store_draft(current_store);result.powers=view['powers'];result.travel=view['travel'];result.world_experience=view['world_experience']
    if result.social is current_store.social:result.social=dict(current_store.social)
    result.social['brewing']=view['family_brewing'];result.social['drunk_challenge']=view['drunk_challenge'];return result
@dataclass(frozen=True)
class OwnerRngDraft:
    seal:object
    token:object
    rng:object
def staged_owner_rng(p):
    """Let existing death/reward owner quote after derived hits,still pure."""
    _check(p)
    rng=copy.deepcopy(p.owner.rng);rng.setstate(p.rng_after if p.rng_after is not None else _rng_state(p.owner.rng))
    return OwnerRngDraft(_SEAL,p.token,rng)
def with_owner_rng(p,draft):
    """Re-seal staged original-owner reward RNG;no new roll/reward writer."""
    _check(p)
    if type(draft)is not OwnerRngDraft or draft.seal is not _SEAL or draft.token is not p.token:raise ValueError('Original action-bound owner RNG draft required')
    result=replace(p,rng_before=p.rng_before if p.rng_before is not None else _rng_state(p.owner.rng),rng_after=_rng_state(draft.rng),payload_sha256='')
    return _seal_proposal(result)
def _validate_store_content(p,draft,death_owner_prepared):
    if type(draft)is not type(p.before_store):raise ValueError('Original action Store draft type changed')
    if p.store_patch_base is not p.after_store_state:
        patch=make(_view(p.store_patch_base),_view(p.after_store_state))
        if patch.operations and apply(_view(draft),patch)!=_view(draft):raise ValueError('Career action exact touched Store state not committed/prepared')
    required={d['receipt']for d in p.death_requests if d['private']}
    if not required<=set(death_owner_prepared):raise ValueError('Private death/reward must be prepared by existing owner before Store')
    dead=set((draft.travel.get('instance')or{}).get('dead',()))
    retired=shichenzhou_retired_hp(p,draft)
    from native_dungeon_combat import retired_hp
    retired.update(retired_hp(p,draft))
    if any(d['private']and d['target']not in dead and not(d['target']in retired and retired[d['target']][0]==0
        and d['quote']['damage_plan']['killed'])for d in p.death_requests):raise ValueError('Original private death journal target not committed/prepared')
    for tracking in p.external_wudu:
        if tracking.context['private']and any(receipt not in draft.travel['instance']['casts']for _,_,receipt in tracking.soul_receipts):
            raise ValueError('Actual Tracking consume receipt missing from same Store')
    return True
def validate_store_draft(p,draft,*,death_owner_prepared=()):
    """Mandatory pre-write final Store/death-content check,no writer."""
    _check(p,merge=True)
    from native_dungeon_combat import validate as validate_jiuchi
    validate_jiuchi(p.jiuchi,draft)
    return _validate_store_content(p,draft,death_owner_prepared)

def with_document_receipt(p,receipt):
    """文档来袭与全部反击结果共一最终草案，保留各自真实合并基线。"""
    validate(p,cooldowns=p.owner.cooldowns)
    after=copy_store_draft(p.after_store_state);ctx=after.travel['instance']
    ctx['casts']=(ctx['casts']+[receipt])[-256:]
    result=replace(p,after_store_state=after,payload_sha256='')
    return _seal_proposal(result)

def precompose_yulingong_powers(p,draft):
    """成长结算在原技能写盘前并入资源上限，保留本次实际消耗。"""
    context=draft.travel['instance']
    if 'yulingong' not in context or context['id']!=p.scope[3]:
        raise ValueError('羽林宫成长资源必须属于本次技能实例')
    return with_projected_powers(p,draft.powers)


def with_projected_powers(p,powers):
    validate(p,cooldowns=p.owner.cooldowns)
    after=copy_store_draft(p.after_store_state)
    after.powers=copy.deepcopy(powers)
    changes=dict(p.power_changes)
    changes.update((i,tuple(pair)) for i,pair in powers.items()
                   if p.after_store_state.powers.get(i)!=pair)
    return _seal_proposal(replace(p,after_store_state=after,
        power_changes=tuple(sorted(changes.items())),payload_sha256=''))

def precompose_zhuque_reflection(p,draft,mechanic,at,event_id):
    if not mechanic.prepare_reflection(draft,at):return p,None
    validate(p,cooldowns=p.owner.cooldowns)
    after=copy_store_draft(p.after_store_state)
    after.powers[0]=draft.powers[0]
    sister_death=None
    if draft.powers[0][0] == 0:
        from native_career_sister_incoming import prepare_owner_death
        sister_death=prepare_owner_death(p.owner,p.controller,draft,state=p.state,event_id=event_id)
        if sister_death is not None:
            after.travel['instance']['casts']=list(sister_death.after_store_state.travel['instance']['casts'])
    changes=dict(p.power_changes)
    changes[0]=draft.powers[0]
    return _seal_proposal(replace(p,after_store_state=after,
        power_changes=tuple(sorted(changes.items())),payload_sha256='')),sister_death

def precompose_jiuchi_death(p,draft):
    validate(p,cooldowns=p.owner.cooldowns)
    from native_dungeon_combat import finish_incoming
    after=copy.deepcopy(draft);transition=finish_incoming(p.owner,p.jiuchi,after)
    result=replace(p,after_store_state=after,jiuchi=transition,payload_sha256='')
    return _seal_proposal(result)

def precompose_heloumingyue(p,draft,hit,proof):
    validate(p,cooldowns=p.owner.cooldowns)
    from native_dungeon_heloumingyue_combat import compose_incoming
    after=copy.deepcopy(draft)
    after.travel=apply({'travel':after.travel},make({'travel':p.store_patch_base.travel},
        {'travel':p.after_store_state.travel}))['travel']
    transition,after=compose_incoming(p.owner,p.jiuchi,after,hit,proof)
    values=dict(after_store_state=after,jiuchi=transition,payload_sha256='')
    if after.powers[0][0]<=0:
        # 本次来袭先致死时撤销同批对首领的输出，原死亡owner因此不会发放奖励。
        actor=hit.controller.boss['actor'];nodes=dict(p.private_nodes)
        if actor in nodes:
            nodes[actor]=dict(nodes[actor],hp=tuple(transition.payload['hp'][str(actor)]),
                dingli=tuple(transition.payload['dp'][str(actor)]))
        values.update(private_nodes=tuple(nodes.items()),quotes=tuple(q for q in p.quotes if q['target']!=actor),
            death_requests=tuple(d for d in p.death_requests if d['target']!=actor),packets=())
    result=replace(p,**values)
    return _seal_proposal(result)

def shichenzhou_retired_hp(p,draft):
    if not p.shichenzhou_retired:return {}
    from native_dungeon_shichenzhou import Shichenzhou
    m=p.owner.document_mechanics;token,epoch,rows=p.shichenzhou_retired
    if type(m)is not Shichenzhou or m.token!=token or m.epoch!=epoch or m.scope()!=p.scope:
        raise ValueError('释沉舟终局退场来源已变化')
    ctx=draft.travel['instance'];retired=dict(rows)
    if not(ctx['hp'][str(m.boss['actor'])][0]<=0 or draft.powers[0][0]<=0):raise ValueError('释沉舟退场缺少本次终局')
    if set(retired)!=set(m.nodes) or any(str(a)in ctx['hp']or a in ctx['dead']for a in retired):
        raise ValueError('释沉舟终局退场单位与最终Store不符')
    return retired

def precompose_shichenzhou_death(p,draft):
    """原反击报价封定后，显式合并释沉舟同Store终局清场。"""
    validate(p,cooldowns=p.owner.cooldowns)
    from native_dungeon_shichenzhou import Shichenzhou
    m=p.owner.document_mechanics
    if type(m)is not Shichenzhou or not p.registry.private or p.scope!=m.scope():raise ValueError('释沉舟当前私有事务必需')
    ctx=p.after_store_state.travel['instance']
    if ctx['hp'][str(m.boss['actor'])][0]>0 and draft.powers[0][0]>0:return p
    rows=p.shichenzhou_retired[2] if p.shichenzhou_retired else tuple((a,tuple(ctx['hp'][str(a)]))for a in m.nodes)
    after=copy.deepcopy(p.after_store_state)
    m._retire(after,m.nodes);m._retire(draft,m.nodes)
    result=replace(p,after_store_state=after,shichenzhou_retired=(m.token,m.epoch,rows),payload_sha256='')
    return _seal_proposal(result)

def precompose_yaoshi_lifesteal(p,heal):
    from native_dungeon_yaoshi_lifesteal import validate as validate_heal
    validate_heal(heal,p.owner)
    if p.scope!=heal.scope:raise ValueError('药师吸血仅属于同一私有来袭事务')
    return precompose_dungeon_npc_recovery(p,heal.boss,heal.staged,heal.after,heal.receipt,'yaoshi_lifesteal')


def precompose_dungeon_npc_recovery(p,boss,staged,restored,receipt,kind):
    """将首领回复并入原反击目标，保留本次伤害、死亡和其他目标。"""
    validate(p,cooldowns=p.owner.cooldowns)
    if not p.registry.private or p.owner.boss is not boss:raise ValueError('首领回复目标不是当前私有首领')
    actor=boss['actor'];key=str(actor);ctx=p.after_store_state.travel['instance']
    if tuple(ctx['hp'][key])!=staged or any(d['target']==actor for d in p.death_requests):raise ValueError('首领回复与原反击生命不一致')
    after=copy.deepcopy(p.after_store_state);after.travel['instance']['hp'][key]=list(restored)
    targets={t.actor:t for t in p.targets};target=targets.setdefault(actor,selected(p.registry,actor))
    if target.node is not boss:raise ValueError('首领回复目标登记不符')
    nodes=dict(copy.deepcopy(p.private_nodes));node=nodes.setdefault(actor,copy.deepcopy(target.before));node['hp']=restored
    if any(patch.target.actor==actor and 'hp'in patch.changes for patch in p.primitive.targets):raise ValueError('首领回复不能覆盖独立生命primitive')
    result=replace(p,after_store_state=after,targets=tuple(targets.values()),private_nodes=tuple(nodes.items()),
        applied=(*p.applied,dict(kind=kind,target=actor,receipt=receipt,amount=restored[0]-staged[0])),payload_sha256='')
    return _seal_proposal(result)

def install_after_store(p,*,cooldowns=None,merge=True,committed_store=None,death_owner_prepared=(),
                        finish_document_targets=True,emit_damage_numbers=True):
    """No writer. Returns packets/world/quotes for original owner's installation."""
    _check(p,merge=merge,after_store=True)
    if committed_store is not None and committed_store is not p.owner.store.state:raise ValueError('Actual current original Store state required after successful commit')
    committed_store=p.owner.store.state
    # Final defense repeats the mandatory pre-Store content check. Existing
    # owner rewards may add fields,but cannot overwrite this action's HP.
    _validate_store_content(p,committed_store,death_owner_prepared)
    from native_dungeon_combat import validate as validate_jiuchi
    validate_jiuchi(p.jiuchi,committed_store,after_store=True)
    world=_clone_plain(p.after_world_state);nodes=({a:_clone_plain(n)for a,n in p.private_nodes}if p.registry.private else world['mobs'])
    approved={actor:after for actor,before,after in p.expected_external_targets}
    for b in p.external_bianfu:
        if b.key not in getattr(p.controller,'_bianfu_local_applied',{}):raise ValueError('Approved same-transaction BF must install before Action owner')
    if p.external_bianfu and not p.registry.private and p.owner.state!=p.expected_external_world_state:
        raise ValueError('Public graph differs from exact approved external BF world state')
    # Preflight all target identity before primitive can change any controller.
    for t in p.targets:
        live=selected(p.registry,t.actor,after_store=True)
        expected=t.before if type(t)is SharedNpcTarget else approved.get(t.actor,t.before)
        identity=(type(live)is SharedNpcTarget and type(t)is SharedNpcTarget and live.member is t.member
            if type(t)is SharedNpcTarget else live.node is t.node)
        if not identity or live.generation!=t.generation or live.before!=expected:raise ValueError('Post-Store actual target graph differs from exact approved external state')
    merged=_merge_validated_state(p,p.controller.state)if merge else _clone_plain(p.state)
    from native_career_counter_motion import settle_after_store as settle_counter_retreat
    packets=settle_counter_retreat(p,merged)
    primitive=p.primitive
    if(p.external_bianfu and primitive.before_serial!=p.controller.serial
       and primitive.after_serial!=primitive.before_serial):
        # Only the exact same-Store BF auxiliary allocator may already have
        # advanced here. Its sealed proposal/receipt was checked above;the
        # career primitive continues after that allocator without a second
        # allocation or relaxing ordinary effects' serial CAS.
        expected=max(b.serial_after for b in p.external_bianfu)
        if(p.controller.serial!=expected or primitive.after_serial<expected
           or any(b.serial_before!=primitive.before_serial for b in p.external_bianfu)):
            raise ValueError('Same-Store BF allocator continuation changed')
        primitive=replace(primitive,before_serial=expected)
    if merge and primitive.before_scope is None and p.controller.scope==p.scope:
        # The enclosing authenticated first-event proposal may already have
        # installed this same scope after the shared Store. Permit only the
        # initial None -> exact bound scope adoption,never foreign scopes.
        primitive=replace(primitive,before_scope=p.scope)
    # 将已验证的完整状态交给效果安装，保留保存后开始计时的受方减益。
    primitive=replace(primitive,state=merged)
    primitive=replace(primitive,payload_sha256=effects._fingerprint(primitive))
    primitive_packets=effects.install(primitive,cooldowns=cooldowns,target_nodes=nodes,merge_state=True)
    if p.registry.private:
        for target in nodes:
            node=nodes[target]
            selected_target=next(t for t in p.targets if t.actor==target)
            if type(selected_target)is SharedNpcTarget:continue # 已封存补丁由唯一NPC owner安装。
            live=selected_target.node
            before=approved.get(target,next(t for t in p.targets if t.actor==target).before)
            # Install only explicit precomposed changes. Never restore the old
            # pre-BF step,next_attack,threat or unchanged HP from a full copy.
            installed=apply(live,make(before,node))
            for key in set(live)-set(installed):live.pop(key,None)
            for key,value in installed.items():
                if key not in live or live[key]!=value:live[key]=copy.deepcopy(value)
    if p.rng_after is not None:p.owner.rng.setstate(p.rng_after)
    receipts=getattr(p.controller,'_career_action_installed',None)
    if receipts is None:receipts=OrderedDict();p.controller._career_action_installed=receipts
    receipts[p.token]=True
    while len(receipts)>512:receipts.popitem(last=False)
    from native_career_image_periodic import installed_action as install_remote_periodic
    install_remote_periodic(p)
    from native_xueyi_autonomous_image import installed_action as install_autonomous_image
    install_autonomous_image(p)
    from native_career_wudu_tracking import installed as install_tracking
    tracking_packets=[]
    for tracking in p.external_wudu:tracking_packets.extend(install_tracking(tracking,committed_store=committed_store,action=p))
    from native_dungeon_combat import installed as install_jiuchi
    jiuchi_packets=install_jiuchi(p.jiuchi)
    from native_dungeon_jiaowang_combat import installed as install_jiaowang
    jiaowang_plans=[q["damage_plan"]for q in p.quotes]+[a["plan"]for a in p.primitive.applied if a["kind"]=="jiaowang_dingli_result"]
    jiuchi_packets.extend(install_jiaowang(p.owner,jiaowang_plans))
    if finish_document_targets:
        from native_dungeon_combat import finish_targets
        jiuchi_packets.extend(finish_targets(p.jiuchi))
    deferred_numbers={row['receipt']for row in p.shared_cast_quotes}
    shown_quotes=tuple(q for q in p.quotes if q['receipt']not in deferred_numbers)
    if emit_damage_numbers and shown_quotes:
        show_committed_damage(p.owner.terrain,p.scope,(q['damage_plan'] for q in shown_quotes),
                              native_packets=(*primitive_packets,*packets))
    return dict(packets=tuple(primitive_packets)+packets+tuple(tracking_packets)+tuple(jiuchi_packets),document_packets=tuple(jiuchi_packets),after_world_state=world,quotes=copy.deepcopy(p.quotes),
        death_requests=copy.deepcopy(p.death_requests),power_changes=dict(p.power_changes),unexecuted_deferred=copy.deepcopy(p.unexecuted_deferred))
