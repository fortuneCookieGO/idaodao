"""Read-only, issued-phase target sets for description-bound primary attacks.

This replaces a selected primary hit; it never adds an extra primary hit.
FullSkill enums/dimensions are retained. Center-point collision, total sector
angle in degrees, conservative 3D reach and accepted-request facing for SD_SELF
are explicit local policies, not recovered server collision/LOS arithmetic.
Prefix-only rows stay selected-only; absent dimensions never become an AoE.
No damage, RNG draw, timer, packet, authority grant or Store write lives here.
"""
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path
import hashlib, json, math, os, pickle
from native_career_target_registry import bind, within, selected, validate as validate_target, point, in_horizontal_rectangle, HEADING_TOLERANCE_CM
from native_career_state_patch import _freeze, clone_plain as _clone_plain, _rs_hash_py_graph
from native_career_mechanic_state import profile_fingerprint
from world_mob_targeting import decode_geometry
import native_career_sequence as sequence

POLICY='offline-issued-original-centerpoint-area-v1'
_SEAL=object()
_PREFIX=('cooperatorType','refPoint','method','connectivity','modelType','range','identity','distanceMin','distanceMax')
_SHAPES={2:'round',3:'sector',4:'rectangle'}
_MAX_REACH=10000
_RETAINED=Path(__file__).resolve().parent/'static/world_mobs/targeting_resources.json'

class DeferredGeometry(ValueError):
    """An original selector cannot yet be executed; never silently widen it."""

def _hash(value):
    """In-memory tamper seal; the Rust graph hash detects any in-place edit."""
    if _rs_hash_py_graph is not None:return _rs_hash_py_graph(value)
    return hashlib.sha256(repr(_freeze(value)).encode('utf8')).hexdigest()
def _num(value,name,lo=-10000,hi=10000):
    if type(value)not in(int,float)or not math.isfinite(value)or not lo<=value<=hi:
        raise DeferredGeometry('Invalid original area '+name)
    return value

def _sample(owner,context,private):
    from native_career_action_read import get as action_read,active
    action=action_read(owner.c.active[0].entry_skills,context)
    if action is not None:
        if not private or active(owner)is not action:
            from native_career_action_owner import StaleOwnerPosition
            raise StaleOwnerPosition('Area action boundary belongs to another owner')
        return point(action.position)
    sample=owner._sample()
    position=tuple(sample[0])if private and sample else tuple(sample['physical_position'])+(sample['position'][3],)if sample else None
    if position is None or point(position)!=point(context.get('position')):
        from native_career_action_owner import StaleOwnerPosition
        raise StaleOwnerPosition('Area fresh owner physical position changed')
    return point(position)

@lru_cache(maxsize=1)
def _retained():
    """Only the old World targeting owner's six saved, original FullSkills."""
    raw=_RETAINED.read_bytes();data=json.loads(raw)
    if(data.get('schema')!='original-world-mob-targeting-resources'
       or data.get('source_sha256')!='3925675877d790131bbb793dcb9e95d368fed1d0c3e78be894ad501f4b479abf'
       or {r['id']for r in data['rows']}!={17104001,17104101,17104201,17104301,17106001,17106501}):
        raise DeferredGeometry('Retained original World geometry source changed')
    return {r['id']:r for r in data['rows']},hashlib.sha256(raw).hexdigest()

def geometry(row,*,current_tianxiang_blood=False):
    """Detached effective dimensions, preserving the original raw provenance.

    The prefix contains selected scalar overlays; complete raw contains width,
    angle, offsets and direction omitted by that prefix. Selected scalar values
    override only the same captured fields, once. Raw bytes remain unchanged.
    """
    from native_zhenwu_shouzhong_swords import MARKER as SWORD_SOURCE, geometry as sword_geometry
    if SWORD_SOURCE in row:return sword_geometry(row)
    selection=row.get('selection')
    if type(selection)is not dict or any(k not in selection for k in _PREFIX):
        raise DeferredGeometry('Original phase selection prefix unavailable')
    raw=row.get('raw_hex','')
    if type(raw)is not str:raise DeferredGeometry('Original area raw type unavailable')
    source='actual_issued_row_raw';retained_sha=None
    if len(raw)<0x110*2:
        records,retained_sha=_retained();saved=records.get(row['id'])
        if saved:
            raw=saved['raw_hex'];source='retained_original_world_targeting_row'
            # No cross-skill reuse, native pointer match or fabricated child.
            if int.from_bytes(bytes.fromhex(raw)[8:12],'little')!=row['group_at8']:
                raise DeferredGeometry('Retained original area skill group disagrees')
    full=len(raw)>=0x110*2
    if full:
        try:
            g=decode_geometry(raw)
            if int.from_bytes(bytes.fromhex(raw)[:4],'little')!=row['id']:
                raise DeferredGeometry('Original area raw skill identity changed')
        except (ValueError,TypeError)as exc:raise DeferredGeometry('Original area raw decode failed')from exc
    else:g={}
    original=_clone_plain(g)
    # Existing selected scalar operation30 can change SelectMethod; operation36
    # changes reach. Other relation/model enums have no such proved overlay.
    if full and any(g[k]!=selection[k]for k in('cooperatorType','refPoint','connectivity','modelType','identity')):
        raise DeferredGeometry('Original raw/prefix area structural enums disagree')
    g.update({k:_clone_plain(selection[k])for k in _PREFIX})
    from native_changsheng_current_source import geometry as changsheng_current_geometry
    g=changsheng_current_geometry(row,g)
    for k in('cooperatorType','refPoint','method','connectivity','modelType','identity'):
        if type(g[k])is not int:raise DeferredGeometry('Invalid original area enum '+k)
    blood_policy=bool(current_tianxiang_blood and row['id']in(12104101,12104201)and g['cooperatorType']==1)
    if g['cooperatorType']!=0 and not blood_policy:raise DeferredGeometry('Unresolved original cooperator selector')
    if g['refPoint']!=0:raise DeferredGeometry('Unresolved original refPoint selector')
    if g['identity']!=0:raise DeferredGeometry('Original selector is not proved hostile identity0')
    if g['connectivity']not in(0,1,2):raise DeferredGeometry('Unresolved original connectivity enum')
    for k in('range','distanceMin','distanceMax'):_num(g[k],k,0,_MAX_REACH)
    notes=['LOCAL center-point collision; no recovered official volume/LOS/ground connectivity',
           'LOCAL same physical layer and 3D scalar reach intersection']
    if blood_policy:notes.append('LOCAL current Tianxiang blood attack description targets registered hostiles;original cooperatorType1 enum retained,not reinterpreted globally')
    maximum=g['distanceMax']or g['range']
    if not maximum:
        maximum=500
        notes.append('LOCAL existing offline 500cm reach when original scalar reach is zero')
    if g['distanceMin']>maximum:raise DeferredGeometry('Original area minimum exceeds maximum')
    g.update(scalar_max=maximum,source_raw_sha256=hashlib.sha256(bytes.fromhex(raw)).hexdigest(),
             original=original,complete_raw=full,source_kind=source,
             retained_file_sha256=retained_sha if source=='retained_original_world_targeting_row'else None,
             official_collision_formula=False)
    # These enums retain their shape meaning even when dimensions are missing.
    # A partial rectangle/sector cannot be substituted with a 500cm circle.
    if g['method']==0 and g['modelType']==1:
        shape='selected_point'
    elif g['method']in(2,5)and g['modelType']in _SHAPES:
        if not full:
            shape='prefix_selected_only'
            notes.append('LOCAL degraded selected-only fallback: original shape dimensions/direction uncaptured')
        else:
            shape=_SHAPES[g['modelType']]
            for k in('directionParam','directionOffset'):
                if g[k]!=0:raise DeferredGeometry('Unresolved original angular offset units '+k)
            if type(g['direction'])is not int or g['direction']not in(0,1,2):
                raise DeferredGeometry('Unresolved original direction enum')
            for k in('width','defendRange'):_num(g[k],k,0,_MAX_REACH)
            _num(g['distanceOffset'],'distanceOffset');_num(g['angle'],'angle',0,360)
            if type(g['height'])is not int or not 0<=g['height']<=_MAX_REACH:
                raise DeferredGeometry('Invalid original height')
            if not g['range']:
                # A known zero-radius support/root marker is not enlarged into
                # a damaging area. A parent fallback must remain selected-only.
                shape='zero_original_area'
            elif shape=='rectangle'and not g['width']:
                raise DeferredGeometry('Original rectangle width is zero')
            elif shape=='sector'and not g['angle']:
                raise DeferredGeometry('Original sector angle is zero')
            if shape=='sector':notes.append('LOCAL original angle interpreted as total sector degrees')
            if g['height']==0:notes.append('LOCAL height0 uses bounded 3D scalar envelope, never infinite vertical reach')
    elif g['method']==5 and g['modelType']==0:
        shape='self_no_hostile_area'
    else:
        raise DeferredGeometry('Unresolved original method/model '+str((g['method'],g['modelType'])))
    g['shape']=shape;g['policy_notes']=tuple(notes)
    return g

def _phase(owner,e,packet,context):
    phase=e.authorize(packet)
    if phase is None:raise ValueError('Current authorized issued area phase required')
    if not sequence.enabled(e,phase['root']):return None
    if(phase.get('kind')!='default'or phase.get('done')or phase.get('career_sequence')is None
       or phase.get('valid')is not True):raise ValueError('Sealed default area phase required')
    if len(packet)<24 or int.from_bytes(packet[16:24],'big')!=e.actor:
        raise ValueError('Actual issued area packet actor changed')
    row=sequence.resolve_phase_row(e,phase,context)
    registry=bind(owner,e,context)
    cast=owner.casts.get((phase['root'],phase['flow']))
    if(type(cast)is not dict or cast.get('charged')is not True or cast.get('entry_controller')!=id(e)
       or cast.get('entry_generation')!=phase['generation']):raise ValueError('Committed actual area cast required')
    if type(cast.get('entry_prefix'))is not str or not cast['entry_prefix']:
        raise ValueError('Actual area cast receipt prefix unavailable')
    actual=dict(actor=e.actor,map_id=registry.scope[1],scene=registry.scope[2],instance=registry.scope[3],boss=context.get('locked_selected_target',context.get('target')))
    if not registry.private:actual['generation']=cast.get('generation')
    if actual!=cast.get('entry_scope'):raise ValueError('Area actual cast scope/selected target changed')
    origin=_sample(owner,context,registry.private)
    if '_baohun_hit_position' in row:
        origin=point(row['_baohun_hit_position'])
    if not registry.private:
        locks=cast.get('generation_map')
        if(type(locks)is not dict or len(locks)>4096 or any(type(a)is not int or type(g)is not int or g<=0 for a,g in locks.items())):
            raise ValueError('Actual accepted public area generation locks unavailable')
    return phase,row,registry,cast,origin

def _direction(g,cast,origin,registry,target,*,retired_aim=None):
    mode=g.get('direction')
    notes=[]
    if mode==0:
        if not target and retired_aim is None:raise DeferredGeometry('Original SD_TARGET requires actual selected hostile or committed retired aim')
        aim=selected(registry,target).physical if target else point(retired_aim)
        if aim[3]!=origin[3]:raise DeferredGeometry('Selected direction target is on another layer')
        dx=aim[0]-origin[0];dy=aim[1]-origin[1]
        if not target:notes.append('LOCAL continue original committed cast toward last observed retired selection;no new selected hostile')
        if dx==dy==0:raise DeferredGeometry('Selected direction has zero horizontal vector')
        direction=math.atan2(dy,dx)
    else:
        direction=cast.get('request',{}).get('caster_direction')
        _num(direction,'accepted request caster_direction',-1e6,1e6)
        if mode==1:notes.append('LOCAL SD_SELF uses locked accepted request direction; native self heading uncaptured')
    return direction,tuple(notes)


def inside_shape(g,center,direction,point):
    dx=point[0]-center[0];dy=point[1]-center[1];dz=point[2]-center[2]
    inside=not g['height']or abs(dz)<=g['height']
    from native_zhenwu_shouzhong_swords import SHAPE as SWORD_SHAPE
    radius=g['range']
    if g.get('distanceOffset'):
        radius+=HEADING_TOLERANCE_CM
    if g['shape']=='round':return inside and dx*dx+dy*dy<=radius**2
    if g['shape'] in (SWORD_SHAPE,'rectangle'):
        height_ok=abs(dz)<=g['height']+1e-7 if g['shape']==SWORD_SHAPE else inside
        return height_ok and in_horizontal_rectangle(center,point,direction,g['range'],g['width'])
    inside=inside and dx*dx+dy*dy<=radius**2
    if g['shape']=='sector' and dx*dx+dy*dy>0:
        forward=dx*math.cos(direction)+dy*math.sin(direction)
        inside=inside and math.cos(math.radians(g['angle']/2))*math.hypot(dx,dy)<=forward+HEADING_TOLERANCE_CM
    return inside

@dataclass(frozen=True)
class TargetSet:
    seal:object
    owner:object
    controller:object
    packet:bytes
    phase:object
    cast:object
    context:dict
    profile_sha256:str
    cast_stamp:str
    source_geometry:dict
    origin:tuple
    targets:tuple
    excluded:tuple
    receipt:str
    payload_sha256:str
    replace_selected_primary:bool=True
    action_read:object=None
    @property
    def actors(self):return tuple(t.actor for t in self.targets)
    def __deepcopy__(self,memo):return self

def _cast_stamp(cast):
    return _hash({k:_clone_plain(cast.get(k))for k in('request','generation_map','generation','serial',
        'charged','entry_controller','entry_generation','entry_scope','entry_prefix','instance','scene','locked_target_pose','remote_image_locks','own_image_lock')})

def _payload(p):
    targets=tuple((t.actor,t.generation,t.before,t.physical,t.wire)for t in p.targets)
    targets_sha256=_rs_hash_py_graph(targets) if _rs_hash_py_graph is not None else hashlib.sha256(pickle.dumps(targets,protocol=5)).hexdigest()
    return _hash(dict(context=p.context,profile=p.profile_sha256,cast=p.cast_stamp,geometry=p.source_geometry,
        origin=p.origin,targets=targets_sha256,
        excluded=p.excluded,receipt=p.receipt,replace_selected_primary=p.replace_selected_primary,
        action_read=None if p.action_read is None else id(p.action_read)))

def select_targets(owner,e,packet,context):
    """Return all actual eligible targets, replacing selected-primary entirely.

    ``None`` retains the existing path only when this feature is gated off.
    An empty TargetSet is an actual whiff and must not fall back to old target.
    Caller quotes each returned target exactly once using the phase's actual
    coefficient/PrimaryHit/RNG, then validates and persists its one transaction.
    """
    if e.profile.get('_description_semantics_enabled')is not True:return None
    data=_phase(owner,e,packet,context)
    if data is None:return None
    phase,row,registry,cast,origin=data
    if registry.private and registry.event_read is None and registry.npc_position_at is None:
        # 同一命中阶段按一次采样计算路径插值，复核时仍检查实际路径和目标状态。
        sampled_at=owner.clock()
        context=dict(context,_npc_position_at=sampled_at)
        data=phase,row,replace(registry,npc_position_at=sampled_at),cast,origin
    from native_zhenwu_fusion import select_targets as zhenwu_fusion_selection
    fusion=zhenwu_fusion_selection(owner,e,packet,context,data)
    if fusion is not None:return fusion
    from native_shenwei_fusion import select_targets as shenwei_fusion_selection
    fusion=shenwei_fusion_selection(owner,e,packet,context,data)
    if fusion is not None:return fusion
    from native_gaibang_fusion import select_targets as gaibang_fusion_selection
    fusion=gaibang_fusion_selection(owner,e,packet,context,data)
    if fusion is not None:return fusion
    from native_tangmen_fusion import select_targets as tangmen_fusion_selection
    fusion=tangmen_fusion_selection(owner,e,packet,context,data)
    if fusion is not None:return fusion
    from native_shaolin_fusion import select_targets as shaolin_fusion_selection
    fusion=shaolin_fusion_selection(owner,e,packet,context,data)
    if fusion is not None:return fusion
    from native_shendao_fusion import select_targets as shendao_fusion_selection
    fusion=shendao_fusion_selection(owner,e,packet,context,data)
    if fusion is not None:return fusion
    from native_conglong_fusion import select_targets as conglong_fusion_selection
    fusion=conglong_fusion_selection(owner,e,packet,context,data)
    if fusion is not None:return fusion
    from native_tianxiang_current_source import select_targets as tianxiang_selection
    current=tianxiang_selection(owner,e,packet,context,data)
    if current is not None:return current
    from native_career_bound_selectors import select_targets as bound_selector
    bound=bound_selector(owner,e,packet,context,data)
    if bound is not None:return bound
    from native_career_described_motion import select_direct_counter
    direct=select_direct_counter(owner,e,packet,context,data)
    if direct is not None:return direct
    from native_wanxiang_liuyun import select_targets as liuyun_selection
    liuyun=liuyun_selection(owner,e,packet,context,data)
    if liuyun is not None:return liuyun
    from native_career_description_selection import select_targets as description_selection
    described=description_selection(owner,e,packet,context,data)
    if described is not None:return described
    from native_career_missing_selection import select_targets as missing_selection
    described=missing_selection(owner,e,packet,context,data)
    if described is not None:return described
    from native_xueyi_guard_channel import select_targets as xueyi_guard_targets
    guard=xueyi_guard_targets(owner,e,packet,context,data)
    if guard is not None:return guard
    from native_career_tangmen_channels import select_targets as tangmen_selection
    owned=tangmen_selection(owner,e,packet,context,data)
    if owned is not None:return owned
    from native_conglong_missing_source import selection as conglong_selection
    owned=conglong_selection(owner,e,packet,context,data)
    if owned is not None:return owned
    phase,row,registry,cast,origin=data
    from native_changsheng_fusion_puppet import select_targets as fusion_puppet_targets
    puppet=fusion_puppet_targets(owner,e,packet,context,data)
    if puppet is not None:return puppet
    from native_career_image_damage import selected_only as image_selected_source
    if image_selected_source(owner,e,phase,context):return None
    from native_yihua_missing_source import selected_only as yihua_selected_source
    if yihua_selected_source(e,phase,row):return None
    from native_wanxiang_missing_source import selected_only as wanxiang_selected_source
    from native_wanxiang_path_selection import select_targets as wanxiang_path_selection
    path_targets=wanxiang_path_selection(owner,e,packet,context,data)
    if path_targets is not None:return path_targets
    from native_wanxiang_original_attack_knacks import selected_only as original_attack_source
    if original_attack_source(e,phase,row):return None
    if wanxiang_selected_source(e,phase,row):return None
    from native_career_support_damage_source import selected_only as support_selected_source
    if support_selected_source(e,phase,row):return None
    blood=(e.profile['id']==7 and phase['root']==12104001 and row['id']in(12104101,12104201))
    g=geometry(row,current_tianxiang_blood=blood);shape=g['shape'];target=context.get('target')
    receipt='entry:'+cast['entry_prefix']+f':{phase["ordinal"]}:{phase["skill"]}'
    receipts=owner.context['casts']if registry.private else owner.state['receipts']
    if receipt in receipts:raise ValueError('Area actual phase already receipted')
    excluded=[];result=[];direction=None;center=origin
    # Target selection grants no coefficient. Some genuine roots have zero
    # direct damage and an original unconditional Logic CastSkill damage leaf;
    # the primary coefficient owner authenticates that separately. Conversely
    # a zero-damage enter visual cannot damage merely because targets exist.
    if shape not in('self_no_hostile_area','zero_original_area'):
        if shape in('selected_point','prefix_selected_only'):
            candidates=(selected(registry,target),)if target else()
        else:
            direction,notes=_direction(g,cast,origin,registry,target,retired_aim=context.get('target_aim_position')if context.get('locked_selected_target')else None)
            g['policy_notes']+=notes
            center=(origin[0]+math.cos(direction)*g['distanceOffset'],
                    origin[1]+math.sin(direction)*g['distanceOffset'],origin[2],origin[3])
            candidates=within(registry,origin,g['scalar_max'])
        _sel_max=g['scalar_max']
        if shape in('selected_point','prefix_selected_only') and os.environ.get('TD_FAST_MOVEMENT')=='1' and _sel_max>0:
            _sel_max=_sel_max+(120 if _sel_max>=400 else 45)
        for t in candidates:
            if not registry.private and cast['generation_map'].get(t.actor)!=t.generation:
                excluded.append((t.actor,'not_in_accepted_generation_lock'));continue
            q=t.physical;distance=math.dist(origin[:3],q[:3])
            if q[3]!=origin[3]or not g['distanceMin']<=distance<=_sel_max:
                excluded.append((t.actor,'outside_same_layer_3d_scalar_reach'));continue
            inside=shape in('selected_point','prefix_selected_only')or inside_shape(g,center,direction,q)
            if inside:result.append(t)
            else:excluded.append((t.actor,'outside_original_shape_height_scalar_intersection'))
    g['damage_authority_granted']=False
    result.sort(key=lambda t:t.actor);excluded.sort()
    if len(result)>255:raise ValueError('Actual area target vector exceeds255')
    g.update(center=tuple(center),direction_radians=direction,source_skill=row['id'],source_root=phase['root'])
    p=TargetSet(_SEAL,owner,e,packet,phase,cast,_clone_plain(context),profile_fingerprint(e.profile),
        _cast_stamp(cast),g,origin,tuple(result),tuple(excluded),receipt,'',action_read=registry.action_read)
    return replace(p,payload_sha256=_payload(p))

def validate(p):
    """Recheck original issued source, pose, cast and target membership/HP CAS.

    Run before the existing owner's single Store. This does not mark a receipt;
    the owner must retain its ordinary phase receipt and installed/done checks.
    """
    if(type(p)is not TargetSet or p.seal is not _SEAL or p.replace_selected_primary is not True
       or _payload(p)!=p.payload_sha256):raise ValueError('Sealed unchanged actual area target set required')
    from native_career_action_read import get as action_read
    if action_read(p.controller,p.context)is not p.action_read:
        raise ValueError('Actual area action boundary changed')
    if(p.controller.authorize(p.packet)is not p.phase or p.cast is not p.owner.casts.get((p.phase['root'],p.phase['flow']))
       or profile_fingerprint(p.controller.profile)!=p.profile_sha256 or _cast_stamp(p.cast)!=p.cast_stamp):
        raise ValueError('Actual area issued phase/cast/profile changed')
    for t in p.targets:validate_target(t)
    current=select_targets(p.owner,p.controller,p.packet,p.context)
    if current is None or current.payload_sha256!=p.payload_sha256:
        raise ValueError('Actual area geometry/target membership changed')
    return True
