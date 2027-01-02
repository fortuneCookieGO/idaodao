"""Learned original new/old Qinggong selector with a declared offline toggle.

Original1200000 supplies Add19014(-1) and10s cooldown. Repeated-add server
semantics are absent,so a second accepted use explicitly removes19014.
Absence selects new Qinggong;presence selects old. Scene reset clears the
lease. No hidden career producer or flight geometry is invented here.
"""
import copy,hashlib,json,math,struct
from functools import lru_cache
from pathlib import Path
from skill_book_state import SPECIAL
from native_jump import TARGET_RAW

ROOT=1200000;BUFF=19014
RETURN=1200001
ALTERNATE=1101800
ALTERNATE_STAGES=(1101831,1101811,1101812,1101813,1101814)
CAPTURE_PATH='static/movement/0f019e4d879b4eb28fa938ace75a87d0_alternate_light_move_source_v2.json'
CAPTURE_SHA='38ed79cb693ac36d9799e72315bca59094653b0a518dfdedf0e1dc522ffe59ac'
RAW_SHA='6ab4d6a0deb28ad953daed2ef34ee4d612cf4d2823c3e2e41e54d4bf172c8551'
POLICY='offline-special-jump-toggle-scene-v1'
DIFFERENCE='新旧大轻功切换的原服务端叠加规则未恢复；离线使用19014场景租约，再次施放清除，切图重置为新轻功；不补猜腾跃动作。'


def learned(profile):
    career=profile.get('id');skills=set(profile.get('skills',()))
    return bool(type(career)is int and career in SPECIAL and profile.get('level',0)>=50
                and {ROOT,SPECIAL[career]}<=skills)


@lru_cache(maxsize=1)
def alternate_resources():
    raw=(Path(__file__).resolve().parent/CAPTURE_PATH).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=CAPTURE_SHA:
        raise ValueError('Original alternate Qinggong capture changed')
    capture=json.loads(raw)
    skills={row['id']:row for row in capture['active']['rows']}
    buffs={row['id']:row for row in capture['advanced']['rows']}
    if (not capture['active']['capture_complete'] or not capture['advanced']['capture_complete']
        or set(skills)!={ALTERNATE,RETURN,*ALTERNATE_STAGES}
        or tuple(skills[ALTERNATE]['subSkills']['values'])!=ALTERNATE_STAGES
        or set(buffs)!={11009,11012,11013}):
        raise ValueError('Complete original alternate Qinggong capture required')
    for row in skills.values():
        data=bytes.fromhex(row['raw_hex'])
        row['logicFunction']=hex(struct.unpack_from('<Q',data,0x190)[0])
        row['preCastFunction']=hex(struct.unpack_from('<Q',data,0x188)[0])
    return skills,buffs


def alternate_eligible(profile):
    return 1101700 in profile.get('skills',())


def add_alternate(profile,out):
    if not (alternate_eligible(profile) or learned(profile)):
        return
    skills,_=alternate_resources()
    for root,allowed,children in ((ALTERNATE,alternate_eligible(profile),ALTERNATE_STAGES),
                                  (RETURN,learned(profile),())):
        if not allowed:
            continue
        for skill in (root,*children):
            out['rows'][skill]=dict(copy.deepcopy(skills[skill]),common_source=True)
        out['entries'][root]=dict(career=profile['id'],name=str(root),mode='variant',xp=False,
                                  common=True,intrinsic=True,policy=POLICY)


def verify(row):
    raw=bytes.fromhex(row['raw_hex']);s=row['selection']
    logic=row.get('deferred_original_logic',row['functions']['LogicFunc'])
    frames=logic.get('frames',[])
    if(len(raw)!=0x238 or hashlib.sha256(raw).hexdigest()!=RAW_SHA or row['raw_sha256']!=RAW_SHA
       or list(struct.unpack_from('<32I',raw))!=row['words']or row['id']!=ROOT
       or row['group_at8']!=ROOT or row['byte_at28']!=1 or row['words'][15]!=0
       or s['identity']!=4 or s['method']!=5 or s['range']!=0
       or row['behaviorID']!=0 or row['costMP']!=0 or row['cdLength']!=10000
       or len(frames)!=1 or frames[0]['conditions']or len(frames[0]['operations'])!=1):
        raise ValueError('Original special-jump selector source changed')
    op=frames[0]['operations'][0]
    if op['operation_name']!='AddBuff' or [a['value']for a in op['arguments']]!=[
        'EventSource','EventSource','19014','-1','1','0','1','None']:
        raise ValueError('Original special-jump selector operation changed')


def augment(profile,resources):
    out=copy.deepcopy(resources)
    add_alternate(profile,out)
    from native_career_flight import add_entries
    add_entries(profile,out)
    if ROOT not in out['entries']:return out
    if not learned(profile):out['entries'].pop(ROOT);return out
    row=out['rows'][ROOT];verify(row)
    row['deferred_original_logic']=copy.deepcopy(row['functions']['LogicFunc'])
    row['functions']['LogicFunc']=dict(row['functions']['LogicFunc'],frames=[],deferred_until_owned_default=True)
    out['entries'][ROOT]['offline_selector_policy']=POLICY
    out['differences'].append(DIFFERENCE)
    return out


def project(request,inner,actor,profile):
    result=dict(request)
    if result['spell_id']!=ROOT:return result
    if not learned(profile):raise ValueError('Original special-jump selector learning required')
    from native_common_skills import material
    verify(material()['rows'][ROOT])
    if(int.from_bytes(inner[16:24],'big')!=actor or result['sequence_id']!=0
       or not ((result['target_type']==3 and not result['target_raw']) or (result['target_type']==0 and result['target_raw'] in TARGET_RAW))
       or result['interact_positions']or not math.isfinite(result['caster_direction'])):
        raise ValueError('Unproved self special-jump selector request')
    observed=result['selected_target_id']
    if type(observed)is not int or not 0<=observed<2**64:raise ValueError('Invalid selector UI metadata')
    result.update(selected_target_id=0,observed_selected_target_id=observed,effective_target_policy=POLICY)
    return result


def project_alternate(request,inner,actor,profile):
    result=dict(request);skill=result['spell_id']
    allowed=learned(profile) if skill==RETURN else alternate_eligible(profile)
    children=ALTERNATE_STAGES if skill==ALTERNATE else ()
    if (not allowed or int.from_bytes(inner[16:24],'big')!=actor
        or result['sequence_id'] not in (0,skill,*children)
        or result['target_type']!=0 or result['target_raw'] not in TARGET_RAW
        or result['interact_positions'] or not math.isfinite(result['caster_direction'])):
        raise ValueError('Unproved alternate Qinggong self request')
    result.update(observed_selected_target_id=result['selected_target_id'],selected_target_id=0,
                  effective_target_policy='original-alternate-qinggong-self')
    return result


def transition(e,row,state,context,packets):
    if not learned(e.profile):raise ValueError('Original special-jump selector learning required')
    verify(row)
    old=state['buffs'].get(str(e.actor),{}).get(str(BUFF))
    if old and old['until']>e.clock():
        state['buffs'][str(e.actor)].pop(str(BUFF))
        if old.get('native'):
            from native_buff_protocol import build_buff_remove
            packets.append(build_buff_remove(e.actor,BUFF,old['serial']))
        state['status']['special_jump_mode']='new'
    else:
        original=copy.deepcopy(row);original['functions']['LogicFunc']=copy.deepcopy(row['deferred_original_logic'])
        _,costs=e.operations(original,'LogicFunc',state,context,packets)
        if costs:raise ValueError('Unexpected original special-jump selector resource cost')
        state['status']['special_jump_mode']='old'
    state['status']['special_jump_selector_policy']=POLICY
