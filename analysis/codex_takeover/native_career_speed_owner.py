"""Detached self-speed projection from the actual role scene DA3/type11.

No sender, timer, movement predictor, Store writer or invented back speed.
Original packet codec: static/protocol/da3_speed_codec.txt,3ac2d10;
actual Coordinator.decorate retains the union and only remaps the RID.
LOCAL composition is (scene baseline + owned additions) * owned multipliers.
Native Buff260002 already owns its captured +100/+100 property operation.
"""
from dataclasses import dataclass,replace
from collections import OrderedDict
import copy,hashlib,math,os,pickle,struct
from functools import lru_cache
from native_career_mechanic_state import profile_fingerprint
from native_career_state_patch import _freeze,make,apply

POLICY='offline-current-role-scene-speed-transaction-v1'
SOURCE_BEFORE_SHA256='2dbd6f006fff930f3a6889917b0b553479f85efc31136a5ab60ca45dee184f9d'
KEY='career_speed_projection';_SEAL=object()
FIELDS=('walk','back','acceleration','acceleration_down','sync')
SPEED=frozenset(('speed_multiplier','speed_walk_add','speed_back_add'))


def _hash(value):return hashlib.sha256(repr(_freeze(value)).encode('utf8')).hexdigest()


def decode(packet):
    if(type(packet)is not bytes or len(packet)!=32
       or struct.unpack_from('>III',packet)!=(32,0xda3,0xda3)
       or packet[20]!=1 or packet[22]!=11):
        raise ValueError('Exact original32-byte single-union DA3/type11 required')
    actor,count,reason,kind,*values=struct.unpack_from('>QBBBHHHHB',packet,12)
    if actor<=0:raise ValueError('Original speed RID required')
    return dict(actor=actor,reason=reason,**dict(zip(FIELDS,values)))


def encode(template,actor,walk,back):
    decode(template)
    if type(actor)is not int or not 0<actor<2**64:raise ValueError('Current actor RID required')
    if any(type(v)is not int or not 0<=v<=65535 for v in(walk,back)):
        raise ValueError('Original speed u16 range exceeded')
    result=template[:12]+actor.to_bytes(8,'big')+template[20:23]+struct.pack('>HH',walk,back)+template[27:]
    decode(result);return result


def fill_missing_back_speed(packet):
    """The offline replay's probe omitted back speed; use 60% of walk."""
    if len(packet)!=32 or packet[4:8]!=b'\x00\x00\x0d\xa3' or packet[20]!=1 or packet[22]!=11:
        return packet
    source=decode(packet)
    if source['back'] or not source['walk']:
        return packet
    return encode(packet,source['actor'],source['walk'],max(1,source['walk']*3//5))


def manor_baseline(packet,profile,actor):
    base=decode(packet)
    bonus=profile.get('_manor_imprint_speed',0)
    back=round(bonus*base['back']/base['walk']) if base['walk'] else 0
    return encode(packet,actor,base['walk']+bonus,base['back']+back)


@lru_cache(maxsize=1)
def _sprint_amount():
    from native_shared_buff_resources import definition
    row=definition(11028)
    frames=row['functions']['PersistFunc']['frames']
    values=[tuple(a['value'] for a in op['arguments'])
            for frame in frames if not frame['conditions'] for op in frame['operations']
            if op['operation_name']=='ModifyProperty']
    if row['group']!=11015 or values!=[('SpeedWalk','Add','500')]:
        raise ValueError('Original pursuit step speed changed')
    return int(values[0][2])


def sprint_buff(e,state,scope,now):
    from native_jump_cleanup import STATUS_KEY, START, BUFF, GROUP
    token=state.get('status',{}).get(STATUS_KEY,{})
    row=state.get('buffs',{}).get(str(e.actor),{}).get(str(BUFF),{})
    if (token.get('source_skill')==START and token.get('scope')==scope
        and row.get('group')==GROUP and row.get('source')==e.actor
        and row.get('native') is True and row.get('serial')==token.get('serial')
        and row.get('until',0)>now):
        return row
    return None


def _baseline(owner,e,scope,*,pursuit=False):
    from native_roles import Roles
    from fashion_private_scene import contains as fashion_room_contains
    cosmetic_room=fashion_room_contains(owner,scope)
    c=owner.c;roles=getattr(c,'roles',None)
    if(type(roles)is not Roles or c.active[0].entry_skills is not e or c.profile is not e.profile
       or not c.role or c.role['actor_id']!=e.actor or owner.mall.actor!=e.actor
       or c.scene_ready is not True or (not pursuit and not owner.active()and not cosmetic_room) or c.npcs.scene!=scope[2]):
        raise ValueError('Actual ready Coordinator/Roles speed baseline required')
    if not pursuit and not cosmetic_room:
        from native_career_target_registry import bind
        bind(owner,e,dict(scope=scope))
    packets=[p for p in roles.scene_packets if type(p)is bytes and len(p)>=23
             and int.from_bytes(p[4:8],'big')==0xda3 and p[22]==11]
    if len(packets)!=1:raise ValueError('Unique actual role-scene speed baseline unavailable')
    if e.profile.get('_manor_imprint_speed'):
        return manor_baseline(packets[0],e.profile,e.actor)
    decode(packets[0]);return packets[0]


def _native260002(e,state,root,scope,now):
    from native_shared_buff_resources import definition
    original=definition(260002)
    if not original or original.get('raw_sha256')!='1d61c62397393a2928a9dae66434c629aad9007a4e45059d531172ea4c9efb17':
        raise ValueError('Captured Buff260002 property source changed')
    operations=[op for frame in original['functions']['PersistFunc']['frames']
                if not frame['conditions']for op in frame['operations']]
    actual=[(op['operation_name'],tuple(v['value']for v in op['arguments']))for op in operations]
    if actual!=[('ModifyProperty',('SpeedWalk','Add','100')),('ModifyProperty',('SpeedBack','Add','100'))]:
        raise ValueError('Original Buff260002 speed operations changed')
    row=state.get('buffs',{}).get(str(e.actor),{}).get('260002',{})
    return(row.get('native')is True and row.get('definition_captured')is True
           and row.get('source')==e.actor and row.get('career_effect_source')==root
           and tuple(row.get('career_effect_scope',()))==scope and now<row.get('until',0))


@dataclass(frozen=True)
class Speed:
    seal:object
    token:object
    owner:object
    controller:object
    scope:tuple
    generation:int
    profile_sha256:str
    baseline:bytes
    before_store:object
    store_object:object
    expected_store:object
    before_state:object
    state:dict
    patch:object
    packets:tuple
    applied:tuple
    unexecuted_deferred:tuple
    effective:tuple
    payload_sha256:str
    pursuit:bool=False
    document:object=None
    policy:str=POLICY
    action_read:object=None
    action_at:float=None


def _store_sig(s):
    if s is None:return None
    if os.environ.get('TD_DEFERRED_SAVE')=='1':
        inst=s.travel.get('instance') if isinstance(getattr(s,'travel',None),dict) else None
        casts=tuple(inst['casts'][-2:]) if isinstance(inst,dict) and isinstance(inst.get('casts'),list) else ()
        return (id(s),s.powers,casts)
    return hashlib.sha256(pickle.dumps(s,protocol=5)).hexdigest()

def _payload(p):
    if os.environ.get('TD_DEFERRED_SAVE')=='1':
        stores=_hash((_store_sig(p.before_store),_store_sig(p.expected_store)))
    else:
        stores=hashlib.sha256(pickle.dumps((p.before_store,p.expected_store),protocol=5)).hexdigest()
    return _hash(dict(scope=p.scope,generation=p.generation,profile=p.profile_sha256,
        baseline=p.baseline.hex(),stores=stores,
        before_state=p.before_state,state=p.state,packets=[v.hex()for v in p.packets],
        applied=p.applied,deferred=p.unexecuted_deferred,effective=p.effective,pursuit=p.pursuit,
        document=p.document.signature if p.document is not None else None,
        action_read=None if p.action_read is None else id(p.action_read),action_at=p.action_at,
        patch=(p.patch.root_created,tuple((v.path,v.before,v.after,v.ensure_dictionary)for v in p.patch.operations))))


def prepare(owner,e,state,context,*,actions=(),store_draft=None,pursuit=False,document_override=None):
    """Quote after common Effects, then bind to the owner's final Store draft.

    Only this actor's actual tagged leases are projected. Other-party movement
    has no known scene baseline and remains an explicit unexecuted request.
    Expiry uses the same function on the existing Entry poll; no catch-up loop.
    """
    from native_career_action_read import get as action_read
    from native_leizang_stacks_read import get as stack_read
    from native_juezhi_event_read import get as juezhi_read
    boundary_view=action_read(e,context) or stack_read(e,context) or juezhi_read(e,context)
    if boundary_view is not None and boundary_view.owner is not owner:
        raise ValueError('Speed action belongs to another owner')
    scope=context.get('scope')
    now=context.get('now',e.clock()) if boundary_view is None else boundary_view.at
    if(type(scope)is not tuple or len(scope)!=4 or scope[0]!=e.actor
       or e.scope not in(None,scope)or type(now)not in(int,float)or not math.isfinite(now)):
        raise ValueError('Actual speed effect scope/clock required')
    if e.profile.get('_description_semantics_enabled')is not True:return None
    if type(state)is not dict:raise ValueError('Detached common-effects state required')
    import native_dungeon_speed as document_speed
    document=document_speed.bind(owner,document_override)
    expected_store=owner.store.state if store_draft is None else store_draft
    document_speed.validate(document,owner,store_draft=expected_store)
    baseline=_baseline(owner,e,scope,pursuit=pursuit);base=decode(baseline)
    input_state=state;state=copy.deepcopy(state);mount_packets=[]
    from native_mount_status import reconcile_fashion_ride, speed_source as mount_speed_source
    from native_mount_flight import sync_equipment as sync_mount_flight
    reconcile_fashion_ride(e,state,mount_packets)
    sync_mount_flight(e,state,context,mount_packets,expected_store)
    from native_career_state_patch import clone_plain
    before=clone_plain(e.state);old=(before or{}).get('status',{}).get(KEY)
    previous=state.get('status',{}).get(KEY)
    if old is not None and(previous!=old or tuple(old.get('scope',()))!=scope
       or old.get('baseline')!=baseline.hex()or old.get('profile')!=profile_fingerprint(e.profile)):
        raise ValueError('Speed projection lifecycle/baseline changed')
    suppress={};applied=[];deferred=[];mul=walk_mul=1.;walk_add=back_add=0.
    mount=mount_speed_source(e,state,scope,now,expected_store,
        wall_now=context.get('wall_now',owner.store.wall_clock()))
    if mount is not None:
        walk_add+=mount['speed']+mount.get('walk_add',0)
        back_add+=round(mount['speed']*base['back']/base['walk'])if base['walk']else 0
        applied.append(mount)
    if sprint_buff(e,state,scope,now):
        # DA3 is an absolute physics speed update. Compose from scene speed,
        # never from a sampled speed that might already include this Buff.
        walk_add=_sprint_amount()
        applied.append(dict(lease='pursuit_step_11028',kind='source_bound_walk_speed',
                            source_root=1105013,modifiers={'speed_walk_add':walk_add}))
    from fashion_speed_skills import sources as cosmetic_speed_sources
    literal=cosmetic_speed_sources(e,state,scope=scope)
    for source in literal:
        walk_add+=source['modifiers'].get('speed_walk_add',0)
        back_add+=source['modifiers'].get('speed_back_add',0)
        applied.append(source)
    from native_bianfu_local_bridge import speed_source as bianfu_speed_source
    bianfu=bianfu_speed_source(e,state,scope,now)
    if bianfu is not None:
        walk_mul*=bianfu['modifiers']['speed_walk_multiplier']
        applied.append(bianfu)
    flags={}
    for a in actions:
        if a.get('suppress_duplicate_buff260002_property')is True:
            tag=str(e.actor)+':'+str(a.get('source_root'))+':'+str(a.get('feature',a.get('tag',a.get('kind'))))
            flags[tag]=True
    prior=(old or{}).get('suppress260002',{})
    leases=state.get('status',{}).get('career_effect_leases',{})
    if type(leases)is not dict or len(leases)>1024:raise ValueError('Bounded actual speed leases required')
    for tag,row in sorted(leases.items()):
        from native_wudu_description_source import shaqi_lease_active
        if not shaqi_lease_active(e,row,context):continue
        values={k:v for k,v in row.get('modifiers',{}).items()if k in SPEED}
        if not values:continue
        if tuple(row.get('scope',()))!=scope:continue
        until=row.get('until')
        if type(until)not in(int,float)or not math.isfinite(until):raise ValueError('Speed lease expiry invalid')
        if now>=until:continue
        root=row.get('source')
        from native_taibai_player_poxue_effects import receiver_speed_lease
        if root not in e.profile.get('skills',()) and not receiver_speed_lease(tag,row,e.actor,scope,now):
            raise ValueError('Speed lease learned causal root or authenticated Poxue receiver required')
        if row.get('target')!=e.actor:
            deferred.append(dict(kind='movement_speed_lease',lease=tag,target=row.get('target'),
                source_root=root,executed=False,reason='Other target actual role-scene baseline unavailable'))
            continue
        if row.get('generation')is not None:raise ValueError('Self speed lease cannot borrow NPC generation')
        for k,v in values.items():
            if type(v)not in(int,float)or not math.isfinite(v)or not(-10000<=v<=10000):
                raise ValueError('Finite bounded speed modifier required')
            if k=='speed_multiplier'and v<0:raise ValueError('Nonnegative speed multiplier required')
        if flags.get(tag)or prior.get(tag):
            if values.get('speed_walk_add')!=100 or values.get('speed_back_add')!=100:
                raise ValueError('Buff260002 suppression only covers exact original +100/+100')
            if not _native260002(e,state,root,scope,now):
                raise ValueError('Speed suppression requires its installed/proposed original native Buff260002')
            values.pop('speed_walk_add');values.pop('speed_back_add');suppress[tag]=True
            applied.append(dict(lease=tag,source_root=root,kind='native_property_already_owned',buff=260002,
                suppress_duplicate_buff260002_property=True))
        mul*=values.get('speed_multiplier',1);walk_add+=values.get('speed_walk_add',0);back_add+=values.get('speed_back_add',0)
        applied.append(dict(lease=tag,source_root=root,kind='scene_speed_projection',modifiers=copy.deepcopy(values),until=until))
    from native_shaolin_team_source import speed_sources as shaolin_team_speed
    peer_sources=shaolin_team_speed(owner,e,state,context)
    if peer_sources:
        mul*=1.2
        applied.append(dict(lease='shaolin_team_wusheng',source_root=11013002,kind='actual_party_speed',
            modifiers={'speed_multiplier':1.2},until=min(s['until']for s in peer_sources),
            team_sources=peer_sources,team_context=dict(scope=scope,position=context['position'])))
    if document is not None:
        frame=document_speed.frame(document)
        mist=type(frame)is document_speed.WanMistFrame
        jar=type(frame)is document_speed.GaoJarFrame
        if mist or jar:walk_mul*=frame.multiplier
        else:mul*=frame.multiplier
        conglong=type(frame)is document_speed.CongLongFrame
        if jar:
            document_value={'slow':frame.slow}
            applied.append(dict(lease='gaolaoda_jar:'+frame.token,kind='document_jar_walk_speed',
                modifiers={'speed_walk_multiplier':frame.multiplier},scope=frame.scope,boss=frame.boss,**document_value))
        elif mist:
            document_value={'dose':frame.dose}
            applied.append(dict(lease='wanrentu_mist:'+frame.token,kind='document_mist_walk_speed',
                modifiers={'speed_walk_multiplier':frame.multiplier},scope=frame.scope,boss=frame.boss,**document_value))
        elif conglong:
            walk_add+=frame.addition;back_add+=frame.addition
            document_value={'until_ms':frame.until_ms,'addition':frame.addition}
            applied.append(dict(lease='conglong_water:'+frame.token,kind='document_water_addition',
                modifiers={'speed_walk_add':frame.addition,'speed_back_add':frame.addition},
                scope=frame.scope,boss=frame.boss,**document_value))
        else:
            quwuyi=type(frame)is document_speed.QuwuyiFrame
            jiuchi=type(frame)is document_speed.JiuchiFrame
            document_value={'slow':frame.slow}if quwuyi or jiuchi else{'frost':frame.frost}
            applied.append(dict(lease=('jiuchi_water:'if jiuchi else'quwuyi_xuanwu:'if quwuyi else'jiangshan_frost:')+frame.token,
                kind='document_water_speed'if jiuchi else'document_xuanwu_speed'if quwuyi else'document_frost_speed',
                modifiers={'speed_multiplier':frame.multiplier},scope=frame.scope,boss=frame.boss,**document_value))
    walk=round((base['walk']+walk_add)*mul*walk_mul);back=round((base['back']+back_add)*mul)
    # 离线组合规则：姿态减速可以降至静止，DA3的u16不能表达负速度。
    if literal or document is not None and conglong:walk=max(0,walk);back=max(0,back)
    packet=encode(baseline,e.actor,walk,back);effective=(walk,back)
    last=tuple(old['effective'])if old else(base['walk'],base['back'])
    out=clone_plain(state)
    if applied or old:
        new_marker=dict(scope=scope,baseline=baseline.hex(),profile=profile_fingerprint(e.profile),
            effective=effective,suppress260002=suppress,policy=POLICY,mount=mount,
            literal_buffs=[v['lease']for v in literal],
            mount_baseline=mount is not None or bool((old or{}).get('mount_baseline')),
            document=None if document is None else dict(token=frame.token,scope=frame.scope,boss=frame.boss,multiplier=frame.multiplier,**document_value),
            composition='LOCAL additions then multipliers;original native260002 excluded')
        out.setdefault('status',{})[KEY]=new_marker
    else:
        new_marker=None
    if not applied and not old and not deferred and not mount_packets:return None
    if (not deferred and not mount_packets and effective==last
            and old is not None and new_marker==old and __import__('os').environ.get('TD_FAST_MOVEMENT')=='1'):
        return None
    from native_purchase_store import copy_store_draft
    p=Speed(_SEAL,object(),owner,e,scope,e.generation,profile_fingerprint(e.profile),baseline,
        copy_store_draft(owner.store.state),owner.store.state,copy_store_draft(owner.store.state if store_draft is None else store_draft),
        before,out,make(input_state,out),tuple(mount_packets)+((packet,)if effective!=last else()),tuple(applied),tuple(deferred),effective,'',pursuit,document,
        action_read=boundary_view,action_at=None if boundary_view is None else now)
    return replace(p,payload_sha256=_payload(p))


def _check(p,*,after_store=False,tentative=False):
    if type(p)is not Speed or p.seal is not _SEAL or p.payload_sha256!=_payload(p):raise ValueError('Sealed original speed proposal required')
    e=p.controller
    from native_leizang_stacks_read import StackRead
    from native_juezhi_event_read import JuezhiRead
    if p.action_read is None:
        now=e.clock()
    elif type(p.action_read) in (StackRead, JuezhiRead):
        p.action_read.validate()
        if p.action_read.owner is not p.owner or p.action_read.entry is not e or p.action_at!=p.action_read.at:
            raise ValueError('速度租约时间与原话本事件不符')
        now=p.action_at
    else:
        from native_career_action_read import get as action_read
        if (action_read(e,dict(scope=p.scope,now=p.action_at)) is not p.action_read
            or p.action_read.owner is not p.owner
            or p.action_at!=p.action_read.boundary.received_ns/1_000_000_000):
            raise ValueError('Speed action time no longer belongs to its original boundary')
        now=p.action_at
    if p.token in getattr(e,'_career_speed_receipts',{}):raise ValueError('Speed proposal already installed')
    if(e.generation!=p.generation or e.scope not in(None,p.scope)or profile_fingerprint(e.profile)!=p.profile_sha256
       or _baseline(p.owner,e,p.scope,pursuit=p.pursuit)!=p.baseline):raise ValueError('Speed owner lifecycle changed')
    from native_dungeon_speed import validate as validate_document
    validate_document(p.document,p.owner,store_draft=p.expected_store,after_store=after_store)
    if not after_store and any('until'in v and now>=v['until']for v in p.applied):raise ValueError('Speed lease expired before shared commit;requote on original poll')
    if not after_store:
        from native_shaolin_team_source import sources as shaolin_sources
        for row in p.applied:
            if 'team_sources'in row and shaolin_sources(p.owner,e,dict(row['team_context'],now=now))!=row['team_sources']:
                raise ValueError('真实无生队友速度来源在提交前改变')
    if any(v['lease']=='pursuit_step_11028' for v in p.applied):
        actual=sprint_buff(e,e.state or {},p.scope,now)
        expected=sprint_buff(e,p.state,p.scope,now)
        if expected is None or (after_store and actual!=expected):
            raise ValueError('Original pursuit step Buff changed before speed publication')
    if after_store and any(v['lease']=='mount_equipment_11017'for v in p.applied):
        from native_mount_status import speed_source as mount_speed_source
        expected=next(v for v in p.applied if v['lease']=='mount_equipment_11017')
        actual=mount_speed_source(e,e.state or{},p.scope,now,p.owner.store.state,wall_now=expected['wall_now'])
        if actual!=expected:raise ValueError('当前骑乘或原坐骑装备在速度提交前改变')
    if after_store:
        if p.owner.store.state is p.store_object or p.owner.store.state!=p.expected_store:
            raise ValueError('Exact successful shared Store required before speed install')
        live=(e.state or{}).get('status',{}).get('career_effect_leases',{})
        quoted=p.state.get('status',{}).get('career_effect_leases',{})
        for tag in {v['lease']for v in p.applied}:
            if live.get(tag)!=quoted.get(tag):raise ValueError('Exact common speed lease must install before its native speed packet')
            if any(v['lease']==tag and v.get('suppress_duplicate_buff260002_property')for v in p.applied):
                actual=(e.state or{}).get('buffs',{}).get(str(e.actor),{}).get('260002')
                expected=p.state.get('buffs',{}).get(str(e.actor),{}).get('260002')
                if actual!=expected:raise ValueError('Exact original native Buff260002 must install before speed suppression')
        for source in p.applied:
            if source.get('kind')=='literal_book_buff':
                actual=(e.state or{}).get('buffs',{}).get(str(e.actor),{}).get(str(source['buff']))
                if actual!=source['buff_row']:raise ValueError('Exact cosmetic Buff must install before its speed packet')
            if source.get('kind')=='bianfu_speed_buff':
                actual=(e.state or{}).get('buffs',{}).get(str(e.actor),{}).get(str(source['buff']))
                marker=(e.state or{}).get('status',{}).get('bianfu_native_speed')
                if actual!=source['buff_row'] or marker!=source['marker']:
                    raise ValueError('Exact owned Qisha Buff must install before its speed packet')
    elif(p.owner.store.state is not p.store_object or p.owner.store.state!=p.before_store
         or e.state!=(p.state if tentative else p.before_state)):
        raise ValueError('Speed pre-Store snapshots changed')
    return True


def validate(p):return _check(p)


def validate_tentative(p):
    """双方提交屏障中，本方暂装精确草稿、尚未执行源方唯一writer。"""
    return _check(p,tentative=True)


def bind_store(p,final_store_draft):
    """Call before the single write after all HP/cost/reward producers joined."""
    validate(p);q=replace(p,expected_store=copy.deepcopy(final_store_draft),payload_sha256='')
    return replace(q,payload_sha256=_payload(q))


def bind_shared_store(p,final_store_draft,transition):
    """Re-seal after this exact shared NPC commit advanced the owner's Store."""
    if type(p)is not Speed or p.seal is not _SEAL or p.payload_sha256!=_payload(p):
        raise ValueError('Sealed original speed proposal required')
    from native_longshou_party_combat import validate_source_store_transition
    current=validate_source_store_transition(transition,p,final_store_draft)
    q=replace(p,store_object=current,before_store=copy.deepcopy(current),
        expected_store=copy.deepcopy(final_store_draft),payload_sha256='')
    q=replace(q,payload_sha256=_payload(q))
    validate(q)
    return q


def merge_state(p,current):
    if type(p)is not Speed or p.seal is not _SEAL or p.payload_sha256!=_payload(p):raise ValueError('Sealed speed projection required')
    return apply(current,p.patch)


def stage_pursuit(owner,e,plan,context):
    """Attach speed to the paid common cast so running cannot starve its tick."""
    from native_roles import Roles
    if type(getattr(owner.c,'roles',None)) is not Roles:
        return
    projection=prepare(owner,e,plan['state'],context,pursuit=True)
    if projection is not None:
        validate(projection)
        plan['state']=merge_state(projection,plan['state'])
        plan['packets'].extend(projection.packets)


def claim_deferred(p,rows):
    """Claim only exact self lease receipts actually projected by this quote.

    A generic speed request, another member/NPC, different value or different
    lifetime stays deferred. Caller need not label all movement as completed.
    """
    if type(p)is not Speed or p.seal is not _SEAL or p.payload_sha256!=_payload(p):raise ValueError('Sealed speed projection required')
    leases=p.state.get('status',{}).get('career_effect_leases',{})
    tags={v['lease']for v in p.applied};claimed=[];remaining=[]
    for a in rows:
        row=leases.get(a.get('lease'))if type(a)is dict else None
        if(type(a)is dict and a.get('kind')=='movement_speed_lease'and a.get('lease')in tags
           and row and a.get('target')==p.controller.actor and a.get('source_root')==row['source']
           and a.get('until')==row['until']
           and a.get('modifiers')=={k:v for k,v in row['modifiers'].items()if k in SPEED}):
            claimed.append(dict(copy.deepcopy(a),executed=True,policy=POLICY,native_physics_speed_verified=False))
        else:remaining.append(copy.deepcopy(a))
    return tuple(claimed),tuple(remaining)


def prepare_revoke(owner,e,context,*,store_draft=None):
    """Before lifecycle profile/scene changes while its old owner is valid.

    The lifecycle owns native Buff removal. This helper clears only this
    projection's speed components and restores the actual scene baseline;
    the caller must fold the same state diff into its original one Store.
    A new scene's ordinary scene packet already resets speed independently.
    """
    if e.state is None:return None
    state=copy.deepcopy(e.state);scope=context.get('scope')
    for row in state.get('status',{}).get('career_effect_leases',{}).values():
        if row.get('target')==e.actor and tuple(row.get('scope',()))==scope:
            for key in SPEED:row.get('modifiers',{}).pop(key,None)
    p=prepare(owner,e,state,context,store_draft=store_draft)
    if p is None:return None
    # Include the explicit revocation of speed components, unlike ordinary
    # prepare's narrow marker-only delta. No HP/native Buff changes occur.
    p=replace(p,patch=make(e.state,p.state),payload_sha256='')
    return replace(p,payload_sha256=_payload(p))


def install_after_store(p,*,committed_store):
    _check(p,after_store=True)
    if committed_store is not p.owner.store.state:raise ValueError('Current actual committed Store required')
    # Only our small marker diff is installed; never restore old HP, leases,
    # removed native Buffs or another producer's career namespace.
    state=merge_state(p,p.controller.state);p.controller.state=state
    receipts=getattr(p.controller,'_career_speed_receipts',None)
    if receipts is None:receipts=OrderedDict();p.controller._career_speed_receipts=receipts
    receipts[p.token]=True
    while len(receipts)>256:receipts.popitem(last=False)
    return dict(packets=p.packets,applied=p.applied,unexecuted_deferred=p.unexecuted_deferred,
        effective=p.effective,native_physics_speed_verified=False,policy=POLICY)
