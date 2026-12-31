"""原骑乘和疾驰的状态、速度与下马清理。

Original selector1 is bStatus(u8),wLayer(BEu16). Native ADD increments this
instance's status count; native DEL subtracts the retained parameter. Equipment,
cast completion and publication remain the caller's existing transaction gates.
Evidence: static/movement/mount_status_parameter_original.json.
"""
from functools import lru_cache

FASHION_RIDE = 'shangwan_mount'
SNOW_SLED_POSE = 400838
MOUNT_GALLOP = 11018


def bind_fashion_ride(e, state, style):
    from fashion_shangwan import ROOT

    own = state['buffs'][str(e.actor)]
    ride = own.get('11017')
    poses = [own[str(buff)] for buff in style.riding_buffs if str(buff) in own]
    if len(poses) != 1 or ride is None or ride['serial'] != e.serial:
        raise ValueError('赏玩缺少本次原骑乘和外观状态')
    pose = poses[0]
    if (pose['source'] != e.actor or pose['literal_book_source'] != style.summon
            or pose['literal_book_anchor'] != ROOT or ride['serial'] != ((pose['serial'] + 1) & 0xffffffff)):
        raise ValueError('赏玩原骑乘与外观状态来源不一致')
    state['status'][FASHION_RIDE] = (int(pose['id']), pose['serial'], ride['serial'])


def reconcile_fashion_ride(e, state, packets, *, dismount=False, stop_gallop=False):
    """在同一骑乘状态的退出事务中结束该实例上的疾驰。"""
    pair = state['status'].get(FASHION_RIDE)
    from native_buff_protocol import build_buff_remove

    own = state['buffs'].get(str(e.actor), {})
    ride = own.get('11017')
    if pair is not None:
        bid, pose_serial, ride_serial = pair
        present = [(key, serial) for key, serial in ((str(bid), pose_serial), ('11017', ride_serial))
                   if key in own and own[key]['serial'] == serial]
        stop_gallop = stop_gallop or len(present) != 2
    gallop = own.get(str(MOUNT_GALLOP))
    if gallop is not None and 'gallop_ride_serial' in gallop and (
            stop_gallop or dismount or ride is None or ride['until'] <= e.clock()
            or gallop['gallop_ride_serial'] != ride['serial']):
        del own[str(MOUNT_GALLOP)]
        packets.append(build_buff_remove(e.actor, MOUNT_GALLOP, gallop['serial']))
    if pair is None or len(present) == 2 and not dismount:
        return
    del state['status'][FASHION_RIDE]
    for key, serial in present:
        row = own.pop(key)
        if row['native']:
            packets.append(build_buff_remove(e.actor, row['id'], serial))


@lru_cache(maxsize=1)
def gallop_speed():
    from native_common_skills import args
    from native_shared_buff_resources import definition

    frames = definition(MOUNT_GALLOP)['functions']['PersistFunc']['frames']
    speed, = (args(op) for frame in frames for op in frame['operations']
              if op['operation_name'] == 'ModifySpeed' and not frame['conditions'])
    mode, bonus, third, fourth = speed
    if (mode, third, fourth) != ('Add', '1100', '0'):
        raise ValueError('原疾驰速度参数不符')
    return int(bonus)


def source_status_parameters(buff,definition):
    if buff == MOUNT_GALLOP:
        from native_common_skills import args
        frames = definition['functions']['PersistFunc']['frames']
        statuses = [args(op) for frame in frames for op in frame['operations']
                    if op['operation_name'] == 'ModifyStatus' and not frame['conditions']]
        if statuses != [['StatusRestrictTurn', '1']]:
            raise ValueError('原疾驰状态参数不符')
        # StatusTypeTemplate 0x1b1da23 registers StatusRestrictTurn as 22.
        return ((22, 1),)
    if buff==402045:
        from native_mount_flight import buff_definition
        original=buff_definition(buff)
        # 两次原采集的QS指针不同；比较原操作和值，不能比较堆指针hash。
        frames=definition['functions']['PersistFunc']['frames']
        ops=[(op['operation_name'],[a['value']for a in op['arguments']])for fr in frames for op in fr['operations']]
        if (any(definition[k]!=original[k]for k in('id','group','behavior','param'))
            or len(frames)!=1 or frames[0]['conditions']or ops!=[('ModifyStatus',['StatusAirHorse','1'])]):
            raise ValueError('原飞行坐骑Buff来源不符')
        return((62,1),)
    if buff!=11017:return()
    if not isinstance(definition,dict)or any(definition.get(k)!=v for k,v in
            (('id',11017),('behavior',11028),('group',11017),('param',0))):
        raise ValueError('Missing original mount Buff definition')
    persist=definition.get('functions',{}).get('PersistFunc',{})
    matches=[]
    for frame in persist.get('frames',[]):
        for operation in frame.get('operations',[]):
            if operation.get('operation_name')!='ModifyStatus':continue
            values=[argument.get('value')for argument in operation.get('arguments',[])]
            if frame.get('conditions')or values!=['StatusRide','1']:
                raise ValueError('Original mount StatusRide source not proved')
            matches.append((23,1))
    if matches!=[(23,1)]:raise ValueError('Original mount StatusRide source not proved')
    return tuple(matches)


def speed_source(e,state,scope,now,store,*,wall_now=None):
    """仅当前角色的原骑乘租约和当前衣柜29/30部位提供速度。"""
    buff=state.get('buffs',{}).get(str(e.actor),{}).get('11017')
    if not buff or buff['until']<=now:return None
    if buff.get('native')is not True or buff.get('source')!=e.actor or buff.get('group')!=11017:
        raise ValueError('骑乘速度缺少当前角色原11017状态')
    if wall_now is None:
        owner=getattr(e,'_career_cast_owner',None)
        if owner is not None:wall_now=owner.store.wall_clock()
    gallop = state['buffs'][str(e.actor)].get(str(MOUNT_GALLOP))
    boost = {}
    if (gallop is not None and gallop['until'] > now and gallop.get('gallop_ride_serial') == buff['serial']):
        boost = dict(gallop_serial=gallop['serial'], walk_add=gallop_speed())
    pair = state['status'].get(FASHION_RIDE)
    if pair is not None and pair[2] == buff['serial']:
        # 原外观状态的 IgnoreFashionEquipAttr 排除普通坐骑和马具的属性。
        return dict(lease='mount_equipment_11017',kind='original_fashion_mount',serial=buff['serial'],
                    speed=0,sources=[],scope=scope,wall_now=wall_now,pose=pair[:2],**boost)
    from role_fashion_projection import project_role_fashion
    from native_mount_speed_resources import resources
    equipment=project_role_fashion(store,now=wall_now)['equipment'];rows=resources()['items'];sources=[]
    if not equipment[29]:raise ValueError('骑乘速度缺少当前已穿戴坐骑')
    for position in(29,30):
        tid=equipment[position]
        if not tid:continue
        row=rows.get(str(tid))
        if row is None:
            continue
        base_row=rows.get(str(equipment[29]))
        if position not in row['positions']or any(any(c)for c in row['conditions']):
            raise ValueError('骑乘速度来源部位或原属性条件未核验')
        if position==30 and (base_row is None or not(set(row['categories'])&set(base_row['categories'])-{20000})):
            continue
        sources.append(dict(template=tid,position=position,attributes=row['attributes']))
    return dict(lease='mount_equipment_11017',kind='original_mount_equipment_speed',serial=buff['serial'],
        speed=sum(a['speed']for r in sources for a in r['attributes']),sources=sources,scope=scope,
        wall_now=wall_now,**boost)


def stage_speed(e,state,context,packets):
    """共通施法已有原子事务发布速度，读条确认不提前上马。"""
    owner=getattr(e,'_career_cast_owner',None)
    if owner is None:return False
    from native_mount_flight import sync_equipment
    sync_equipment(e,state,context,packets)
    from native_career_speed_owner import KEY,stage_pursuit
    if ('11017'not in state.get('buffs',{}).get(str(e.actor),{})
        and state.get('status',{}).get(KEY,{}).get('mount')is None):return False
    plan=dict(state=state,packets=packets)
    stage_pursuit(owner,e,plan,context)
    if plan['state']is not state:
        state.clear();state.update(plan['state'])
    return True


def apply_mount_skill_out(e,row,state,context,packets,*,prior_state=None):
    """门派/非公共招式在骑乘状态下按原 11017 SkillOutFunc 规则自动下马并清理伴生坐骑状态。"""
    own=state.get('buffs',{}).get(str(e.actor),{})
    ride=own.get('11017')
    status=state.get('status',{})
    if ride is None and FASHION_RIDE not in status and not status.get('mount_flight'):
        return False
    if ride is None or ride['until']<=e.clock():
        return False
    from native_shared_buff_resources import definition
    from native_common_skills import _event_predicate
    from native_buff_protocol import build_buff_remove
    buff_row=definition(11017)
    if not buff_row:
        return False
    predicate_state=state if prior_state is None else prior_state
    dismounted=False
    for frame in buff_row['functions'].get('SkillOutFunc',{}).get('frames',[]):
        interesting={op['operation_name']for op in frame['operations']}&{'DestructBuff','BlockEvent'}
        if not interesting:
            continue
        if not _event_predicate(e,frame['conditions'],row,predicate_state,context):
            continue
        if 'BlockEvent' in interesting:
            raise ValueError('original_owned_Buff_SkillOut_blocked')
        if 'DestructBuff' in interesting:
            own.pop('11017',None)
            if ride.get('native'):
                packets.append(build_buff_remove(e.actor,11017,ride['serial']))
            dismounted=True
            break
    if not dismounted:
        return False
    reconcile_fashion_ride(e,state,packets,dismount=True,stop_gallop=True)
    from native_mount_flight import sync_equipment as sync_mount_flight
    sync_mount_flight(e,state,context,packets)
    return True
