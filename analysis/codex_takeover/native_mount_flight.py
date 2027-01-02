"""原飞行坐骑event68/StatusAirHorse；装备→原飞行叶接线是明确离线规则。"""
from functools import lru_cache
from pathlib import Path
import copy,hashlib,json,math,struct
from native_jump import TARGET_RAW

HERE=Path(__file__).resolve().parent
ROOT=20201907;STOP=20201692;FLIGHT=402045
MARKERS=(402081,402394,402635,402737)
LEAVES=(20201691,20201905,20202055,20202092)
POLICY='original-event68-airhorse-offline-equipment-binding-v1'


@lru_cache(maxsize=1)
def resources():
    catalog=json.loads((HERE/'static/movement/mount_flight_catalog.json').read_bytes())
    if catalog['schema']!='original-airhorse-mount-coverage-v1' or len(catalog['rows'])!=62:
        raise ValueError('完整62坐骑飞行资格来源缺失')
    for path,sha in catalog['sources'].items():
        if hashlib.sha256((HERE/path).read_bytes()).hexdigest()!=sha:raise ValueError('原坐骑飞行来源变化 '+path)
    source=json.loads((HERE/'static/movement/4ef8838c5ac04bf8b94594476be930b3_mount_flight_resources.json').read_bytes())
    if not source['capture_complete']:raise ValueError('原坐骑飞行采证不完整')
    captured=source['conditions']['resources'];rows={r['id']:r for r in captured['rows']}
    old=json.loads((HERE/'static/movement/0533abcae3f145b3a6918a1908ba74e2_special_jump_jump_sources.json').read_bytes())
    rows[ROOT]=next(r for r in old['conditions']['rows']if r['id']==ROOT)
    buffs={}
    for original in captured['buff_rows']:
        row=copy.deepcopy(original);raw=bytes.fromhex(row['raw_hex'])
        row.update(param=struct.unpack_from('<i',raw,0xa8)[0],level=struct.unpack_from('<i',raw,0x74)[0],
            all_categories=sorted(set(row['categories']+row['extra_categories'])),extra_categories_captured=True)
        if row['param']!=0:raise ValueError('原飞行Buff参数布局未实现')
        buffs[row['id']]=row
    return dict(catalog=catalog,rows=rows,buffs=buffs)


def buff_definition(buff_id):
    return copy.deepcopy(resources()['buffs'][buff_id])if buff_id in(*MARKERS,FLIGHT)else None


def augment(profile,out):
    if 1108001 not in profile.get('skills',()):return out
    data=resources()
    for sid in(ROOT,STOP,*LEAVES):
        row=copy.deepcopy(data['rows'][sid]);row['common_source']=True
        raw=bytes.fromhex(row['raw_hex'])
        row['logicFunction']=hex(struct.unpack_from('<Q',raw,0x190)[0])
        row['preCastFunction']=hex(struct.unpack_from('<Q',raw,0x188)[0])
        if sid!=ROOT:
            row['deferred_original_logic']=copy.deepcopy(row['functions']['LogicFunc'])
            row['functions']['LogicFunc']=dict(row['functions']['LogicFunc'],frames=[],deferred_until_owned_default=True)
        out['rows'][sid]=row
    for sid in(ROOT,STOP):
        out['entries'][sid]=dict(career=profile['id'],name='原坐骑起飞'if sid==ROOT else'原坐骑落地',
            mode='variant',xp=False,common=True,intrinsic=True,policy=POLICY)
    return out


def project(request,inner,actor,profile):
    sid=request['spell_id']
    if sid not in(ROOT,STOP):return dict(request)
    row=resources()['rows'][sid];s=row['selection']
    if (s['identity'],s['method'],s['range'])!=(4,5,0):raise ValueError('原飞行坐骑self选敌变化')
    if (1108001 not in profile.get('skills',())or int.from_bytes(inner[16:24],'big')!=actor
        or request['sequence_id']not in(0,sid)or request['interact_positions']
        or not math.isfinite(request['caster_direction'])
        or not((request['target_type']==3 and not request['target_raw'])
            or(request['target_type']==0 and request['target_raw'] in TARGET_RAW))):
        raise ValueError('原飞行坐骑self请求形状不符')
    return dict(request,selected_target_id=0,observed_selected_target_id=request['selected_target_id'],effective_target_policy=POLICY)


def equipped(e,state,context,store=None):
    from native_mount_status import FASHION_RIDE
    if FASHION_RIDE in state['status']:return None
    owner=getattr(e,'_career_cast_owner',None)
    if owner is None:raise ValueError('坐骑飞行缺少当前角色衣柜事务来源')
    from role_fashion_projection import project_role_fashion
    tid=project_role_fashion(owner.store.state if store is None else store,
        now=context.get('wall_now',owner.store.wall_clock()))['equipment'][29]
    row=resources()['catalog']['rows'].get(str(tid))
    lease=state.get('buffs',{}).get(str(e.actor),{}).get('11017')
    if not row or not row['airhorse']or not lease or lease['until']<=e.clock():return None
    if lease.get('source')!=e.actor or not lease.get('native'):raise ValueError('原骑乘租约身份不符')
    return row


def sync_equipment(e,state,context,packets,store=None):
    """在调用方已有Store事务中投影；不赠送坐骑，也不增加学习权限。"""
    if getattr(e,'_career_cast_owner',None)is None:return
    own=state.get('buffs',{}).get(str(e.actor),{})
    if not any(str(bid)in own for bid in(11017,*MARKERS,FLIGHT))and not state['status'].get('mount_flight'):return
    row=equipped(e,state,context,store);own=state.get('buffs',{}).get(str(e.actor),{})
    for bid in MARKERS:
        old=own.get(str(bid))
        if old and(row is None or row['marker']!=bid):
            from native_buff_protocol import build_buff_remove
            own.pop(str(bid))
            if old['native']:packets.append(build_buff_remove(e.actor,bid,old['serial']))
    active=state.get('status',{}).get('mount_flight')
    if active and(row is None or row['id']!=active['template']or str(FLIGHT)not in own):
        from skill_protocol import build_cast_visual_probe
        from common_motion_protocol import append_events,build_airhorse_event
        cleanup=[append_events(build_cast_visual_probe(STOP,e.actor,0,routine=0x101),[build_airhorse_event(1,active['config'])])]
        removed=[p for p in packets if int.from_bytes(p[4:8],'big')==0x162
            and int.from_bytes(p[12:20],'big')==e.actor and int.from_bytes(p[-4:],'big')==FLIGHT]
        for packet in removed:packets.remove(packet)
        cleanup.extend(removed)
        clear_flight(e,state,cleanup)
        index=next((i for i,p in enumerate(packets)if int.from_bytes(p[4:8],'big')==0x162 and int.from_bytes(p[-4:],'big')==11017),len(packets))
        packets[index:index]=cleanup
    if row and str(row['marker'])not in own:
        e.add_buff(state,e.actor,row['marker'],0,packets,lifetime='scene')


def before_check(e,row,state,context,packets):
    if row['id']==1108001 and state['status'].get('mount_flight'):
        raise ValueError('飞行坐骑请先按R落地再下马')
    if row['id']not in(ROOT,STOP):return
    sync_equipment(e,state,context,packets)
    current=equipped(e,state,context)
    if current is None:raise ValueError('当前骑乘不是原说明可飞行坐骑')
    flying=state['status'].get('mount_flight')
    if row['id']==ROOT and flying:raise ValueError('原飞行坐骑已在空中')
    if row['id']==STOP and not flying:raise ValueError('当前没有已提交的坐骑飞行')


def clear_flight(e,state,packets):
    old=state.get('buffs',{}).get(str(e.actor),{}).pop(str(FLIGHT),None)
    if old and old['native']:
        from native_buff_protocol import build_buff_remove
        packets.append(build_buff_remove(e.actor,FLIGHT,old['serial']))
    state['status'].pop('mount_flight',None)


def before_clear(e):
    """现有Entry清场的第一批包：原飞行结束，然后移除StatusAirHorse62。"""
    active=(e.state or{}).get('status',{}).get('mount_flight')
    if not active:return[]
    from skill_protocol import build_cast_visual_probe
    from common_motion_protocol import append_events,build_airhorse_event
    packets=[append_events(build_cast_visual_probe(STOP,e.actor,0,routine=0x101),[build_airhorse_event(1,active['config'])])]
    clear_flight(e,e.state,packets)
    return packets


def transition(e,root,row,state,context,packets):
    if root not in(ROOT,STOP):return
    if root==ROOT:
        current=equipped(e,state,context)
        if current is None or row['id']!=current['leaf']:raise ValueError('原飞行坐骑叶与当前衣柜不符')
        original=dict(row,functions=dict(row['functions'],LogicFunc=row['deferred_original_logic']))
        _,costs=e.operations(original,'LogicFunc',state,context,packets)
        if costs:raise ValueError('原飞行坐骑无资源消耗')
        state['status']['mount_flight']=dict(template=current['id'],config=current['config'],leaf=row['id'],policy=POLICY)
    else:clear_flight(e,state,packets)


def prepare_motion(r,packet,phase,context):
    if phase['root']not in(ROOT,STOP)or phase['kind']!='default':return None
    from native_entry_motion import controller
    e=controller(r)
    if e is None or e.authorize(packet)is not phase:raise ValueError('原飞行坐骑阶段未授权')
    current=equipped(e,e.state,context)
    if current is None or phase['root']==ROOT and phase['skill']!=current['leaf']:
        raise ValueError('坐骑飞行阶段资格已变化')
    from common_motion_protocol import append_events,build_airhorse_event
    return dict(pending=False,packet=append_events(packet,[build_airhorse_event(0 if phase['root']==ROOT else 1,current['config'])]),
        issued_motion=False,air_seconds=0.,mount_flight_native=True,policy=POLICY)
