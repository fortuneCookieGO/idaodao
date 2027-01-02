"""Three original ordinary jump stages through the shared Entry transaction.

Use the original height field and neutral values for the unresolved native45
parameters. The two-second continuation markers are local timing policy.
"""
from pathlib import Path
from functools import lru_cache
import copy,hashlib,json,os,struct
from common_motion_protocol import append_events,build_soar_event
from native_jump import TARGET_RAW

FIRST=1101091;PRODUCERS=(1101000,1101011)
STAGES=(FIRST,1101291,1101391)
MARKERS=(11010,11012)
CHAIN='native_jump_chain'
WINDOW_MS=2500
POLICY='source-qualified-three-stage-jump-native45-v2'
SOURCE=Path(__file__).resolve().parent/'static/movement/native_jump_full_rows.json'
CAPTURE_SHA='9cef06d6241b508b52738058fbca85826a2932ee3d9e558414f76137229d3696'
CANONICAL_SHA='149d6263c3f94af38f43062a44676cc59dc6d784d8c32c5b61236ceba70f4af8'
FIXED={1101091:(11023,('200','250','0','1')),1101291:(11024,('300','450','0','1')),1101391:(11025,('240','560','0','1'))}


@lru_cache(maxsize=1)
def source():
    raw=SOURCE.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=CANONICAL_SHA:raise ValueError('Canonical original jump resource changed')
    doc=json.loads(raw);origin=doc['source']
    if(doc.get('schema')!='original-native-fixed-three-jump-rows-v1'or origin.get('sha256')!=CAPTURE_SHA
        or not origin.get('capture_complete')or not origin.get('read_only')or origin.get('process_writes')):
        raise ValueError('Original fixed jump capture provenance')
    if{r['id']for r in doc['rows']}!=set(FIXED):raise ValueError('Original fixed jump resource scope')
    rows={}
    for row in doc['rows']:
        data=bytes.fromhex(row['raw_hex']);sid=row['id'];behavior,literal=FIXED[sid]
        if(len(data)!=0x238 or hashlib.sha256(data).hexdigest()!=row['raw_sha256']
            or list(struct.unpack_from('<32I',data))!=row['words']or row['words'][0]!=sid
            or row['behaviorID']!=behavior):raise ValueError('Original full jump raw integrity')
        ops=[op for f in row['functions']['LogicFunc']['frames']for op in f['operations']if op['operation_name']=='Soar']
        if len(ops)!=1 or tuple(a['value']for a in ops[0]['arguments'])!=literal:raise ValueError('Original fixed Soar literal')
        rows[sid]=row
    return dict(rows=rows,sha256=hashlib.sha256(raw).hexdigest(),capture_sha256=CAPTURE_SHA)


def _edge(row,child):
    found=[frame for frame in row['functions']['LogicFunc']['frames']for op in frame['operations']
        if op['operation_name']=='CastSkill'and[a['value']for a in op['arguments']]==['EventSource','EventSource',str(child),'0','0']]
    if len(found)!=1:raise ValueError('Missing exact original first-jump producer edge')
    return found[0]


def producer_material(profile,common=None,*,skill=FIRST):
    if not profile or 1101000 not in profile.get('_offline_learning',{}).get('intrinsic_ids',()):
        raise ValueError('Original intrinsic jump source permission missing')
    if common is None:
        import native_common_skills as common
    parents=[common.material()['rows'][sid]for sid in PRODUCERS]
    if any(row['words'][15]&255!=1 for row in parents):raise ValueError('Original local producer source changed')
    edges=(_edge(parents[0],1101011),_edge(parents[1],skill));row=copy.deepcopy(source()['rows'][skill])
    if(row['costMP']!=(10,12,15)[STAGES.index(skill)] or row['selection']['identity']!=4 or row['selection']['range']!=0
        or any(row['words'][i]for i in range(24,29))):raise ValueError('Original first-jump scalar source changed')
    return dict(row=row,parents=parents,edges=edges)


def qualified(profile):
    try:producer_material(profile)
    except (ValueError,KeyError,TypeError,OSError):return False
    return True


def augment_resources(profile,base):
    try:rows={skill:producer_material(profile,skill=skill)['row'] for skill in STAGES}
    except (ValueError,KeyError,TypeError,OSError):return base
    for number,(skill,row) in enumerate(rows.items(),1):
        base['rows'][skill]=dict(row,common_source=True)
        base['entries'][skill]=dict(career=profile['id'],name=f'踏风揽云第{number}段',mode='variant',xp=False,
            common=True,intrinsic=True,native_prediction_ack_only=True,policy=POLICY)
    return base


def before_check(entry,state,context,skill=FIRST):
    original=producer_material(entry.profile,skill=skill)
    if skill!=FIRST:
        previous=STAGES.index(skill)
        if not chain_stage(entry,state,context,previous):
            raise ValueError('Original jump continuation requires previous airborne stage')
    for parent,edge in zip(original['parents'],original['edges']):
        entry.check(parent,state,context)
        if not entry.condition(edge['conditions'],state,context):raise ValueError('Original first-jump producer conditions blocked')


def prepare(runtime,packet,phase,context):
    entry=runtime.c.active[0].entry_skills
    skill=phase['root']
    if(phase['kind']!='default'or phase['skill']!=skill or skill not in STAGES
        or entry.authorize(packet)is not phase or phase.get('done')or not entry.handles(skill)):
        raise ValueError('Unowned jump DEFAULT')
    producer_material(entry.profile,skill=skill)
    cast=runtime.casts.get((skill,phase['flow']))
    if cast is None:raise ValueError('Missing first-jump preflight')
    request=cast['request']
    if(request['selected_target_id']or request['target_type']!=0 or request['target_raw'] not in TARGET_RAW
        or request['sequence_id']!=0):raise ValueError('First-jump effective self request changed')
    # Original2CC4629..4636 consumes only height in the audited45 body.
    return dict(pending=False,packet=soar_packet(packet,int(FIXED[skill][1][1])),issued_motion=False,
        air_seconds=0.,first_jump_native45=True,policy=POLICY,physical_success_verified=False)


def soar_packet(packet,height):
    event=build_soar_event(height=height,distance=0,soar_time=0,slide_velocity=0,
        slide_velocity_max=0,slide_gravity=0,slide_speed_factor=1.)
    return append_events(packet,[event])


def chain_stage(entry,state,context,number):
    record=state['status'].get(CHAIN,{})
    stage=record.get('stage')
    stage_ok=(stage==number) if os.environ.get('TD_FAST_MOVEMENT')!='1' else (isinstance(stage,int) and stage>=number)
    if (not stage_ok or record.get('scope')!=context['scope']
        or entry.clock()>=record.get('until',0)):
        return False
    air=context.get('original_native_is_air')
    if os.environ.get('TD_FAST_MOVEMENT')=='1' and air is not False:
        return True
    return air is True or (air is None and not context.get('native_grounded')
                           and entry.clock()<state['air_until'])


def clear_chain(entry,state,packets):
    from native_buff_protocol import build_buff_remove
    record=state['status'].pop(CHAIN,None)
    if not record:
        return
    rows=state['buffs'].get(str(entry.actor),{})
    for buff,serial in record['markers'].items():
        row=rows.get(str(buff))
        if row and row['serial']==serial:
            rows.pop(str(buff))
            if row['native']:
                packets.append(build_buff_remove(entry.actor,buff,serial))
    from fashion_shangwan import SNOWBALL_JUMP_MARKER, reconcile_snowball_air
    if SNOWBALL_JUMP_MARKER in record['markers']:
        reconcile_snowball_air(entry,state,entry.actor,packets)
    state['air_until']=0.


def transition(entry,skill,state,context,packets):
    """Publish the original next-stage marker from the accepted physical phase."""
    from native_buff_protocol import build_buff_add
    from native_shared_buff_resources import material
    stage=STAGES.index(skill)+1
    markers=copy.deepcopy(state['status'].get(CHAIN,{}).get('markers',{}))
    if stage==1:
        clear_chain(entry,state,packets)
        markers={}
    elif stage==3:
        clear_chain(entry,state,packets)
        if os.environ.get('TD_FAST_MOVEMENT')=='1':
            state['air_until']=entry.clock()+WINDOW_MS/1000
        return
    buff=MARKERS[stage-1]
    original=material(buff)
    if not original['native_id_present'] or original['actual_group']!=buff:
        raise ValueError('Original jump continuation marker unavailable')
    statuses=()
    if buff==11010:
        frames=original['definition']['functions']['PersistFunc']['frames']
        ops=[(op['operation_name'],[arg['value'] for arg in op['arguments']])
             for frame in frames if not frame['conditions'] for op in frame['operations']]
        if ops!=[('ModifyStatus',['StatusSoar','1'])]:
            raise ValueError('Original StatusSoar marker changed')
        statuses=((11,1),)
    entry.add_buff(state,entry.actor,buff,WINDOW_MS,[])
    installed=state['buffs'][str(entry.actor)][str(buff)]
    installed['native']=True
    installed['group_verified']=True
    packets.append(build_buff_add(entry.actor,buff,entry.actor,installed['serial'],WINDOW_MS,statuses=statuses))
    markers[buff]=installed['serial']
    now=entry.clock()
    if stage==1:
        from fashion_shangwan import SNOWBALL_JUMP_MARKER, SNOWBALL_ROLL, snowball_state
        if (snowball_state(entry,context['scope'],SNOWBALL_ROLL) is not None
            and not entry._buff(state,entry.actor,SNOWBALL_JUMP_MARKER,now)):
            # Offline: the accepted first jump supplies the original rolling BuffIn trigger.
            entry.add_buff(state,entry.actor,SNOWBALL_JUMP_MARKER,WINDOW_MS,packets,at=now)
            markers[SNOWBALL_JUMP_MARKER]=state['buffs'][str(entry.actor)][str(SNOWBALL_JUMP_MARKER)]['serial']
    state['air_until']=now+WINDOW_MS/1000
    state['status'][CHAIN]=dict(stage=stage,scope=context['scope'],markers=markers,
        started=now,until=state['air_until'])
