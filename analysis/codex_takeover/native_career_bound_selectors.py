"""Exact current-description hostile selectors for captured TM/TX phases.

Original cooperator/refPoint/raw enums stay intact. This is not a global enum
mapping:only listed learned parent/actual issued native-child pairs enter.
Complete original dimensions and current scalar overlays remain authoritative.
"""
from dataclasses import replace
import copy,hashlib,math,os
from native_career_mechanic_state import profile_fingerprint
from native_career_target_registry import within,selected,point
from world_mob_targeting import decode_geometry

SOURCES={(4,14101001,14101301):(1,0,0,1),
 (4,14400001,14400101):(1,0,2,4),(4,14400001,14400701):(1,0,2,2),(4,14400001,14400801):(1,0,2,4),
 (7,12108001,12108101):(4,0,2,4),(7,12108001,12108201):(4,1,5,2),
 (7,12111001,12111101):(3,0,2,2)}
POLICY='LOCAL exact current-description hostile source;original full dimensions/current scalars retained'
def enabled(e,root,sid):return bool(e.profile.get('_description_semantics_enabled')is True
    and(e.profile['id'],root,sid)in SOURCES and root in e.profile.get('skills',())and e.handles(root))
def geometry(e,phase,row):
    root=phase['root'];sid=row['id']
    if not enabled(e,root,sid):return None
    if sid not in e.row(root).get('subSkills',{}).get('values',()):raise ValueError('Original exact parent/child selector closure required')
    raw=row.get('raw_hex','');g=decode_geometry(raw);selection=row['selection'];expected=SOURCES[(e.profile['id'],root,sid)]
    if tuple(g[k]for k in('cooperatorType','refPoint','method','modelType'))!=expected:
        raise ValueError('Captured exact source selector structural enums changed')
    if any(g[k]!=selection[k]for k in('cooperatorType','refPoint','connectivity','modelType','identity')):
        raise ValueError('Captured source selector raw/current structural enums disagree')
    original=copy.deepcopy(g);g.update(copy.deepcopy(selection))
    if g['identity']!=0 or g['connectivity']not in(0,1,2)or g['direction']not in(0,1,2):raise ValueError('Unknown exact source selector predicate')
    for k in('range','distanceMin','distanceMax','width','height','defendRange'):
        v=g[k]
        if type(v)not in(int,float)or not math.isfinite(v)or not 0<=v<=10000:raise ValueError('Invalid exact original selector dimension')
    if any(g[k]for k in('directionParam','directionOffset')):raise ValueError('Uncaptured original source angular offset units')
    shape='selected_point'if(g['method'],g['modelType'])==(0,1)else'round'if g['modelType']==2 else'rectangle'if g['modelType']==4 else None
    maximum=g['distanceMax']or g['range']
    if shape is None or not maximum or g['distanceMin']>maximum or shape=='rectangle'and not g['width']:
        raise ValueError('Original exact source shape/reach unavailable')
    g.update(shape=shape,scalar_max=maximum,source_root=root,source_skill=sid,original=original,
        source_raw_sha256=hashlib.sha256(bytes.fromhex(raw)).hexdigest(),complete_raw=True,
        original_cooperator_enum=g['cooperatorType'],official_collision_formula=False,damage_authority_granted=False,policy=POLICY)
    return g

def origin(owner,e,phase,row,context):
    root=phase['root'];sid=row['id']
    if(root,sid)in((12108001,12108101),(12108001,12108201),(12111001,12111101)):
        from native_career_umbrella_source import phase_origin
        return phase_origin(owner,e,phase,row,context)
    return point(context['position'])

def select_targets(owner,e,packet,context,data):
    phase,row,registry,cast,body=data;g=geometry(e,phase,row)
    if g is None:return None
    import native_career_area_owner as area
    source_origin=point(origin(owner,e,phase,row,context));target=context.get('target')
    shape=g['shape'];direction=None;center=source_origin
    if shape=='selected_point':candidates=(selected(registry,target),)if target else()
    else:
        direction,notes=area._direction(g,cast,source_origin,registry,target,
            retired_aim=context.get('target_aim_position')if context.get('locked_selected_target')else None)
        g['direction_policy_notes']=notes
        center=(source_origin[0]+math.cos(direction)*g['distanceOffset'],source_origin[1]+math.sin(direction)*g['distanceOffset'],source_origin[2],source_origin[3])
        candidates=within(registry,source_origin,g['scalar_max'])
    _sel_max=g['scalar_max']
    if shape=='selected_point' and os.environ.get('TD_FAST_MOVEMENT')=='1' and _sel_max>0:
        _sel_max=_sel_max+(120 if _sel_max>=400 else 45)
    kept=[];excluded=[]
    for t in candidates:
        q=t.physical;reason=None;distance=math.dist(source_origin[:3],q[:3])
        if not registry.private and cast['generation_map'].get(t.actor)!=t.generation:reason='not_in_accepted_generation_lock'
        elif q[3]!=source_origin[3]or not g['distanceMin']<=distance<=_sel_max:reason='outside_same_layer_original_scalar_envelope'
        elif shape!='selected_point' and not area.inside_shape(g,center,direction,q):
            reason='outside_original_full_shape'
        if reason:excluded.append((t.actor,reason))
        else:kept.append(t)
    receipt='entry:'+cast['entry_prefix']+f':{phase["ordinal"]}:{phase["skill"]}'
    receipts=owner.context['casts']if registry.private else owner.state['receipts']
    if receipt in receipts:raise ValueError('Actual bound selector phase already receipted')
    g.update(center=center,direction_radians=direction,actual_source_origin=source_origin)
    p=area.TargetSet(area._SEAL,owner,e,packet,phase,cast,copy.deepcopy(context),profile_fingerprint(e.profile),
        area._cast_stamp(cast),g,source_origin,tuple(sorted(kept,key=lambda t:t.actor)),tuple(sorted(excluded)),receipt,'',
        action_read=registry.action_read)
    return replace(p,payload_sha256=area._payload(p))

def phase_facts(owner,e,phase,row,facts):
    from native_changsheng_five_source import phase_facts as manual_chain_facts
    facts=manual_chain_facts(owner,e,phase,row,facts)
    if not enabled(e,phase['root'],row['id']):return facts
    out=copy.deepcopy(facts);out['current_bound_selector_policy']=POLICY
    out['current_bound_source_origin']=origin(owner,e,phase,row,facts)
    return out
def adjust_caster(phase,caster):
    if phase is None or 'current_bound_source_origin'not in phase.facts:return caster
    return replace(caster,position=point(phase.facts['current_bound_source_origin']),
        attack_source_actor=0 if phase.issued['skill']in(12108201,12111101)else caster.attack_source_actor,
        adapter_notes=(*caster.adapter_notes,POLICY))
