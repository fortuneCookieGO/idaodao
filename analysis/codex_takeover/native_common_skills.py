"""Source-bound common skills sharing Entry's sole ledger and transaction.

No Store, input, thread, native call or independent resource/Buff authority.
Original compiled callbacks are retained. Scene leases, accumulation selection
and missing-mainquest readiness are explicitly offline rules, not original
server timing. Three camera modes and clientSkill roots stay client-local.
"""
from pathlib import Path
from functools import lru_cache
import copy,hashlib,json,math,struct,time

HERE=Path(__file__).resolve().parent
POLICY='offline-common-shared-entry-v1'
MOUNT_CANCEL_SOURCE=HERE/'static/movement/1108002_resources_20261116.json'
MOUNT_CANCEL_POLICY='original-11017-behavior11028-replacement1108002'
SERVER_ROOTS=frozenset((1101700,1103200,1106001,1107005,1107006,1107007,1107008,
    1108001,1113000,1113100,1114001,1119000,1200000,2101001,2104001,2110001))
INTRINSIC=frozenset((1107002,2102001))
HS_DIRECTIONS={1107001:(11060,1107006),1107002:(11061,1107005),1107003:(11062,1107007),1107004:(11063,1107008)}
NATIVE_ONLY=frozenset((1101000,1105001,2105001,2106001,2107001,2120001))
MOTION=frozenset(('Ascend','Slide','Soar','Smash'))
STRIKE={'ST_DEFAULT':0,**{'ST_TYPE_'+str(i):i for i in range(1,7)}}
DIFFERENCES=(
    '主线缺失补偿仅授予原来源、等级和职业允许的武学，不标记任何主线完成。',
    '原零/负时长姿态Buff采用离线场景租约，直到原取消条件或切图清理；未恢复原服务端默认时长。',
    '大轻功每次授权仅选择一个原蓄力段，重复施放在3秒离线窗口推进一段；不自动循环全部五段。',
    '大轻功11007就绪标记仅对已学根、当前可信地面且无11008时补偿；这不是原任务奖励证据。',
    '打坐只恢复原坐姿，不增加不存在原始字面来源的气血回复。',
    'ResetPowerRestore按原Mana毫秒字面值延后离线自然恢复，不离线累积。',
    'Soar/Slide/Ascend/Smash保留原参数交给运动适配器；未证明的参数不当作距离。',
    '2.5D、3D、FPS和原clientSkill预处理保持原本地分派，不伪造服务端成功回复。')


def args(op):return [a['value']for a in op['arguments']]


@lru_cache(maxsize=1)
def mount_cancel_material():
    raw=MOUNT_CANCEL_SOURCE.read_bytes()
    if hashlib.sha256(raw).hexdigest()!='86692c030d4ddb215a05eb677647780c8add63bd513388e0d2a640491fa6fcd0':
        raise ValueError('Original mount cancel capture changed')
    data=json.loads(raw);captured=data['conditions'];row=captured['rows'][0];definition=bytes.fromhex(row['raw_hex'])
    if (not data['capture_complete']or not captured['stable']or not captured['fixed_capture_complete']
        or captured['requested']!=[1108002]or len(captured['rows'])!=1
        or len(definition)!=0x238 or hashlib.sha256(definition).hexdigest()!=row['raw_sha256']
        or list(struct.unpack_from('<32I',definition))!=row['words']or row['id']!=1108002
        or row['learning_fields']['need_not_learn']or row['learning_fields']['client_skill']
        or (row['selection']['identity'],row['selection']['method'],row['selection']['range'])!=(4,5,0)):
        raise ValueError('Original mount cancel definition mismatch')
    path=HERE/'static/movement/97ee5dbdee424130bfc03c0e3d2b8a7d_buff_resource_events.json';event_raw=path.read_bytes()
    if hashlib.sha256(event_raw).hexdigest()!='17016b461a20fac68b32018f5c4fce367c8047700b864321487ee1ffc51d7c4d':
        raise ValueError('Original mounted replacement source changed')
    event=next(e for e in json.loads(event_raw)['conditions']['mount_resource']['compact_events']if e['type']==41)
    from native_shared_buff_resources import definition as buff_definition
    if (event['source_skill'],event['destination_skill'],event['enabled'])!=(1108001,1108002,1)or buff_definition(11017)['behavior']!=11028:
        raise ValueError('Original mounted replacement identity mismatch')
    return dict(row=row,sources=[dict(path='static/movement/1108002_resources_20261116.json',sha256=hashlib.sha256(raw).hexdigest()),
        dict(path=str(path.relative_to(HERE)),sha256=hashlib.sha256(event_raw).hexdigest())])


def mount_replacement_allowed(e,state):
    if 1108001 not in e.profile['skills']or state is None:return False
    lease=state['buffs'].get(str(e.actor),{}).get('11017')
    return bool(lease and lease['until']>e.clock()and lease['source']==e.actor
        and lease['native']and lease['definition_captured'])


def validate_mount_replacement_commit(e,plan,context):
    if plan['spell']!=1108002:return
    state=e.fresh_state(context['scope'])
    if not mount_replacement_allowed(e,state)or state['buffs'][str(e.actor)]['11017']['serial']!=plan['mount_replacement_serial']:
        raise ValueError('Original mounted replacement source changed before commit')
    e.check(e.row(1108002),state,context)


@lru_cache(maxsize=1)
def material():
    path=HERE/'static/learning/common_conditions.json';raw=path.read_bytes();d=json.loads(raw)
    if d.get('schema')!='original-common107-conditions-v1'or not d.get('stable')or len(d['rows'])!=107:
        raise ValueError('Complete original Common107 capture required')
    rows={};common_ids=set()
    for row in d['rows']:
        data=bytes.fromhex(row['raw_hex'])
        if len(data)!=0x238 or hashlib.sha256(data).hexdigest()!=row['raw_sha256']or list(struct.unpack_from('<32I',data))!=row['words']or row['words'][0]!=row['id']:
            raise ValueError('Original Common raw definition integrity')
        rows[row['id']]=row
    for index,source in enumerate(d['sources']):
        source_raw=(HERE/source['path']).read_bytes()
        if hashlib.sha256(source_raw).hexdigest()!=source['sha256']:
            raise ValueError('Original Common capture source changed')
        # The second successful capture belongs to the Fusion/career-motion
        # owners. Retain it as evidence but never overwrite their enhanced
        # rows from this Common adapter.
        if index!=1:common_ids.update(r['id']for r in json.loads(source_raw)['conditions']['rows'])
    control_path=HERE/'static/mall/fashion_resources/cf2657951e84409c939a87984f5b40c5_fashion_controls_complete.json'
    control_raw=control_path.read_bytes();control=json.loads(control_raw);captured=control['conditions']['skills']
    if not control['capture_complete']or not captured['stable']or not captured['capture_complete']or len(captured['rows'])!=1:
        raise ValueError('Complete original fashion cancel resource required')
    row=captured['rows'][0];definition=bytes.fromhex(row['raw_hex'])
    if (row['id']!=20182906 or len(definition)!=0x238 or hashlib.sha256(definition).hexdigest()!=row['raw_sha256']
        or list(struct.unpack_from('<32I',definition))!=row['words']or row['words'][0]!=20182906
        or row['words'][15]!=0x100 or struct.unpack_from('<i',definition,0xb8)[0]!=5
        or row['selection']['method']!=5 or row['additional_categories']!=[] or row['subSkills']['values']):
        raise ValueError('Original NeedNotLearn self fashion cancel definition mismatch')
    callbacks={name:[([(op['operation_name'],args(op))for op in frame['conditions']],
        [(op['operation_name'],args(op))for op in frame['operations']])for frame in fn['frames']]
        for name,fn in row['functions'].items()if fn['frames']}
    if callbacks!={'NeedsStatusFunc':[([('IsHaveBuff',['EventSource','Category','104','Stack','1','Source','All','>=','0','True']),
        ('Not',[])],[('BlockEvent',['All'])])]}:
        raise ValueError('Original fashion cancel Category104 gate changed')
    rows[20182906]=row;common_ids.add(20182906)
    control_source=dict(path=str(control_path.relative_to(HERE)),sha256=hashlib.sha256(control_raw).hexdigest())
    return dict(rows=rows,common_ids=common_ids,sources=[*copy.deepcopy(d['sources']),control_source],
        fashion_cancel_source=control_source,sha256=hashlib.sha256(raw).hexdigest(),
        dependency_closure_complete=False,deferred_outgoing=copy.deepcopy(d['deferred_outgoing']))


def hs_direction_rows(profile,source=None):
    """Original NeedNotLearn aliases,qualified by the existing forward anchor.

    HS1/3/4 are absent from original Newbie lists;they must not become187 or
    pretend Newbie grants. Their full fields and callbacks match the original
    learned General counterparts,while retaining distinct native root IDs.
    """
    if not profile or 1107002 not in profile.get('_offline_learning',{}).get('intrinsic_ids',()):return{}
    rows=(source or material())['rows'];out={}
    def callbacks(row):
        return{k:[([ (o['operation_name'],args(o))for o in f['conditions']],
                    [ (o['operation_name'],args(o))for o in f['operations']])
            for f in v.get('frames',[])]for k,v in row['functions'].items()}
    for sid,(behavior,peer)in HS_DIRECTIONS.items():
        row=rows[sid];raw=bytes.fromhex(row['raw_hex']);selection=row['selection']
        if(len(raw)!=0x238 or hashlib.sha256(raw).hexdigest()!=row['raw_sha256']
            or list(struct.unpack_from('<32I',raw))!=row['words']or row['words'][0]!=sid
            or row['group_at8']!=sid or row['byte_at28']!=1 or row['behaviorID']!=behavior
            or row['words'][15]!=256 or any(row['words'][24:29])
            or selection['identity']!=4 or selection['method']!=2 or selection['range']!=0
            or row['costMP']!=0 or row['cdLength']!=0 or callbacks(row)!=callbacks(rows[peer])):
            raise ValueError('Original HS direction source changed')
        out[sid]=row
    return out


def common_entry_resources(profile):
    meta=profile.get('_offline_learning',{});learned=set(profile.get('skills',()))
    intrinsic=set(meta.get('intrinsic_ids',()));source=material();entries={}
    # A source-qualified intrinsic does not become a learned187 skill. The
    # original native jump producer receives only its exact validated route.
    # 鹰扬诀也可由原双飞回调执行。未学会时仅接受内部发起的施放。
    for sid in sorted((SERVER_ROOTS&learned)| (INTRINSIC&intrinsic)|{1114001}):
        if sid not in source['rows']:raise ValueError('Missing original Common root')
        entries[sid]=dict(career=profile['id'],name=str(sid),mode='variant',xp=False,common=True,
            intrinsic=sid in intrinsic,policy=POLICY,source_sha256=source['sha256'])
    entries[20182906]=dict(career=profile['id'],name='结束时装姿态',mode='variant',xp=False,common=True,
        intrinsic=True,policy=POLICY,source_sha256=source['fashion_cancel_source']['sha256'],
        permission_source='original-NeedNotLearn-self-Category104-cancel')
    try:directions=hs_direction_rows(profile,source)
    except (ValueError,KeyError,TypeError):directions={}
    for sid in directions.keys()-{1107002}:
        entries[sid]=dict(career=profile['id'],name=str(sid),mode='variant',xp=False,common=True,
            intrinsic=True,policy=POLICY,source_sha256=source['sha256'],
            permission_source='original-NeedNotLearn-direction-family-anchor1107002')
    if 1105001 in intrinsic:
        entries[1105013]=dict(career=profile['id'],name='原本地御风跳跃回复',mode='variant',xp=False,common=True,
            intrinsic=True,native_prediction_ack_only=True,policy=POLICY,source_sha256=source['sha256'])
        from native_jump_cleanup import producer_qualified
        if producer_qualified(profile,source['rows']):
            entries[1105002]=dict(career=profile['id'],name='原御风停止控制',mode='variant',xp=False,common=True,
                intrinsic=True,native_prediction_ack_only=True,policy=POLICY,source_sha256=source['sha256'])
    # Only tokens issued by an allowed root can address these rows. Never add
    # them to profile.skills/script_casts or direct intrinsic permissions.
    rows={sid:dict(copy.deepcopy(row),common_source=True)for sid,row in source['rows'].items()if sid in source['common_ids']}
    if 1108001 in learned:
        cancel=mount_cancel_material();rows[1108002]=dict(copy.deepcopy(cancel['row']),common_source=True)
        entries[1108002]=dict(career=profile['id'],name='骑乘·下马',mode='variant',xp=False,common=True,
            mount_replacement=True,policy=MOUNT_CANCEL_POLICY,source_sha256=cancel['sources'][0]['sha256'])
        source=dict(source,sources=[*source['sources'],*cancel['sources']])
    # Original mount has a reading phase. Preserve the captured callback,
    # but do not install its toggle at the preliminary root acknowledgement.
    mount=rows[1108001]
    mount['deferred_original_logic']=copy.deepcopy(mount['functions']['LogicFunc'])
    mount['functions']['LogicFunc']=dict(copy.deepcopy(mount['functions']['LogicFunc']),frames=[],deferred_until_owned_default=True)
    from native_first_jump import augment_resources
    from native_special_jump import augment as special_jump_resources
    from native_mount_flight import augment as mount_flight_resources
    return mount_flight_resources(profile,special_jump_resources(profile,augment_resources(profile,dict(entries=entries,rows=rows,differences=list(DIFFERENCES),sources=source['sources']))))


def _frames(e,row,name,state,context):
    return [frame for frame in row['functions'].get(name,{}).get('frames',[])
            if not already_interrupts(row,name,frame) and e.condition(frame['conditions'],state,context)]


def already_interrupts(row,name,frame):
    # Entry already cancels the previous action on this air rush. The
    # optional original interrupt-only callback adds no further operation.
    ops=frame['operations']
    return (row['id']==1103200 and name=='LogicFunc' and len(ops)==1
            and ops[0]['operation_name']=='InterruptSkill' and args(ops[0])==['EventSource'])


def _ops(e,row,name,state,context):
    return [op for f in _frames(e,row,name,state,context)for op in f['operations']]


def mark_readiness(e,state,packets):
    # Idle regular-flight eligibility is server-only. The original local
    # dispatcher treats a visible 11007 as an already completed first stage.
    e.add_buff(state,e.actor,11007,0,[],lifetime='scene')
    ready=state['buffs'][str(e.actor)]['11007']
    ready['native']=False
    # This is an offline readiness marker, not a complete original Buff
    # definition. Its known fixed categories are the whole membership view;
    # an unknown extra-category array must not turn unrelated IsHaveBuff
    # checks into "data unavailable" after the player lands.
    ready['categories_complete']=True
    ready['category_policy']='offline-common-readiness-marker-no-unproved-extra-categories'
    state['status']['common_readiness_serial']=ready['serial']
    state['status']['common_readiness_policy']='offline-accumulate-readiness-v1'


def before_check(e,row,state,context,packets):
    if row['id']==1108002 and not mount_replacement_allowed(e,state):
        raise ValueError('Original mounted replacement is not active')
    if row['id']==1114001:
        from fashion_shuangfei import can_recover,receiving
        if receiving(e) or can_recover(state,e.actor,e.clock()):context['shuangfei_air_recovery']=True
    from native_mount_flight import before_check as mount_flight_check
    mount_flight_check(e,row,state,context,packets)
    from native_first_jump import CHAIN,FIRST,clear_chain
    jump=state['status'].get(CHAIN)
    if row['id'] in (FIRST,1103200) and jump and (row['id']==1103200
            or context.get('original_native_is_air') is False or context.get('native_grounded')):
        clear_chain(e,state,packets)
    flight_stage=row.get('career_flight_stage',0)
    if flight_stage and e.profile['id']==11 and context['scope'][1]==13952:
        from story_lingyun import require_snow_sister
        require_snow_sister(state,context['scope'])
    if flight_stage==2 and not state['status'].get('career_flight_active') and context.get('original_native_is_air') is True:
        from native_career_flight import roots
        from native_career_speed_owner import sprint_buff
        # The client can issue its second producer while already airborne
        # from a short jump. Start the actual first phase under that input's ACK.
        if sprint_buff(e,state,context['scope'],e.clock()) or e.members(state,e.actor,'Group',11015,e.clock()):
            context['career_flight_launch_proxy']=roots(e.profile['id'])[0]
    if flight_stage==1 or context.get('career_flight_launch_proxy'):
        # The idle compensation for regular 大轻功 is not an active flight.
        # Remove only our exact readiness instance before the original gate.
        own=state['buffs'].get(str(e.actor),{});ready=own.get('11007')
        if ready and ready['serial']==state['status'].get('common_readiness_serial'):
            from native_buff_protocol import build_buff_remove
            own.pop('11007');state['status'].pop('common_readiness_serial',None)
            if ready.get('native'):packets.append(build_buff_remove(e.actor,11007,ready['serial']))
        state['status']['career_flight_launch_until']=e.clock()+2
        return
    if flight_stage>1 and state['status'].get('career_flight_active')!=flight_stage-1:
        raise ValueError('Original career flight requires its previous committed stage')
    if row['id']==1200000:
        from native_special_jump import learned,verify
        if not learned(e.profile):raise ValueError('Original special-jump selector learning required')
        verify(row)
        return
    from native_first_jump import STAGES, before_check as check_jump
    if row['id'] in STAGES:
        check_jump(e,state,context,row['id'])
        return
    if row['id']==1105002:
        from native_jump_cleanup import require_cleanup
        require_cleanup(e,state,context)
        return
    if row['id']!=1101700:return
    learned=set(e.profile.get('skills',()));meta=e.profile.get('_offline_learning',{})
    if 1101700 not in learned or 1101700 not in meta.get('mainquest_compensation_ids',()):return
    from native_first_jump import chain_stage
    third_hold=chain_stage(e,state,context,2)
    if context.get('native_grounded')is not True and not third_hold:return
    if (e.clock()<state.get('air_until',0) and not third_hold)or e.members(state,e.actor,'ID',11008,e.clock()):return
    if not e.members(state,e.actor,'ID',11007,e.clock()):
        mark_readiness(e,state,packets)


def _motion(e,row,name,state,context):
    flight=row.get('career_flight_stage')
    return [dict(skill_id=row['id'],callback=name,operation=op['operation_name'],arguments=args(op),
        source_raw_sha256=row['raw_sha256'],units_proved=False,**({'career_flight_stage':flight}if flight else{}))
        for op in _ops(e,row,name,state,context)if op['operation_name']in MOTION or (flight and op['operation_name']=='ExportPath')]


def prepare_plan(e,plan,context):
    root=plan['spell'];row=e.row(context.get('career_flight_launch_proxy',root));old=e.fresh_state(context['scope']);state=plan['state'];now=e.clock()
    if root==1108002:plan['mount_replacement_serial']=old['buffs'][str(e.actor)]['11017']['serial']
    # Original PreCast predicates must observe the state before root Logic
    # toggles mount/meditation, not the already-proposed post-Logic state.
    pre=_ops(e,row,'PreCastFunc',old,context)
    if any(op['operation_name']=='BlockEvent'for op in pre):raise ValueError('original_PreCastFunc_blocked')
    selected=copy.deepcopy(row);selected['functions']['PreCastFunc']['frames']=[dict(conditions=[],operations=pre)]
    e.operations(selected,'PreCastFunc',state,context,plan['packets'])
    for op in _ops(e,row,'CostExtraFunc',old,context):
        v=args(op)
        if op['operation_name']=='ResetPowerRestore':
            if len(v)!=3 or v[:2]!=['EventSource','Mana']:raise ValueError('Unknown original restore resource')
            ms=float(v[2])
            if not math.isfinite(ms)or not 0<=ms<=60000:raise ValueError('Original Mana restore delay bound')
            state['status']['mana_restore_at']=max(state['status'].get('mana_restore_at',0),now+ms/1000)
    plan['common_cooldown_resets']=[]
    for op in _ops(e,row,'LogicFunc',old,context):
        v=args(op)
        if op['operation_name']=='ModifyCD':
            if root!=1105013 or v!=['EventSource','SkillGroup','13121001','Replace','0']:
                raise ValueError('Unsupported original Common cooldown mutation')
            plan['common_cooldown_resets'].append(dict(skill_group=13121001,operation='Replace',value=0,
                source_skill=root,source_raw_sha256=row['raw_sha256'],policy='original-common-ModifyCD-literal'))
    if root in (1101700,1101800):
        children=row['subSkills']['values'];cursor=old['combos'].get(str(root),dict(index=0,until=0))
        index=cursor['index']if now<cursor['until']else 0;sid=children[index%len(children)]
        sequence=context.get('source_sequence',0)
        from native_first_jump import chain_stage
        if root==1101700 and sequence in (0,root) and chain_stage(e,old,context,2):
            sid=1101721
            index=children.index(sid)
        if sequence not in(0,root):
            if sequence not in children:raise ValueError('Original accumulate request stage is not a declared child')
            sid=sequence;index=children.index(sid)
        child=e.stage_row(root,sid);plan['stages']=[dict(skill=sid,row=child,hold=.8,delay=0,behavior=child['behaviorID'],override=None)]
        e.check(child,state,context)
        state['combos'][str(root)]=dict(index=(index+1)%len(children),until=now+3)
        plan['common_accumulate_policy']='offline-one-original-segment-per-entry-v1'
    for stage in plan['stages']:
        sr=stage['row'];w=sr['words'];cast_ms=struct.unpack('<f',struct.pack('<I',w[23]))[0]
        if w[21]==1 and math.isfinite(cast_ms)and 0<cast_ms<=20000:
            stage.update(delay=cast_ms,hold=cast_ms/1000+.8,open_routine=3)
        for op in pre:
            v=args(op)
            if op['operation_name']=='ChangeSkillBehavior'and stage['skill']==root:
                stage.update(override=int(v[0]),strike_type=STRIKE[v[1]])
            if op['operation_name']=='ModifyEventSkill'and v[:2]==['ReadingTime','Replace']:
                stage['delay']=float(v[2]);stage['open_routine']=3 if stage['delay']else 0x101
        stage['common_phase_operations']=[dict(operation=op['operation_name'],arguments=args(op),source_raw_sha256=sr['raw_sha256'])
            for op in _ops(e,sr,'LogicFunc',old,context)]
    plan['common_motion_operations']=_motion(e,row,'PreCastFunc',old,context)+_motion(e,row,'LogicFunc',old,context)
    for stage in plan['stages']:
        if stage['skill']!=root:
            plan['common_motion_operations']+=_motion(e,stage['row'],'PreCastFunc',old,context)+_motion(e,stage['row'],'LogicFunc',old,context)
    from native_wudu_chuanfeng import prepare_fast_roll
    plan['stages']=prepare_fast_roll(e,plan,old)['stages']
    plan['common_policy']=POLICY
    if root in(1108001,20201692):
        # Validate existing blockers now,without publishing a dismount while
        # the original reading/default transition is still outstanding.
        apply_skill_out(e,row,copy.deepcopy(state),context,[],prior_state=old)
    else:apply_skill_out(e,row,state,context,plan['packets'],prior_state=old)
    if root in(1105013,1105002):
        from native_jump_cleanup import record_producer,prepare_cleanup
        record_producer(e,plan);prepare_cleanup(e,plan)
    from native_first_jump import STAGES, POLICY as jump_policy
    if root in STAGES:
        # This owned DEFAULT uses original45 alone,not reconstructed31/54.
        plan['common_motion_operations']=[]
        plan['first_jump_policy']=jump_policy


def apply_transition(e,profile,root,row,state,context,damageplan,packets,changes,*,now):
    from native_mount_flight import transition as mount_flight_transition
    mount_flight_transition(e,root,row,state,context,packets)
    from native_first_jump import STAGES, clear_chain, transition as jump_transition
    if root in STAGES and row['id']==root:
        jump_transition(e,root,state,context,packets)
    elif root==1101700 and row['id'] in (1101721,1101731,1101741,1101751):
        clear_chain(e,state,packets)
    elif root==1103200 and row['id']==1103200:
        from native_career_flight import learned_flight
        if (not context.get('battle')
                and (learned_flight(profile) or 1101700 in profile.get('skills',()))
                and not e.members(state,e.actor,'Group',11015,now)):
            # 脱战跳跃穿云后授予3秒11028(Group 11015)衔接窗口，使空中按空格可直接触发大轻功/我意凌云；
            # 落地由 proposed_stop 清理，不触发地面追风步移速投影。
            e.add_buff(state,e.actor,11028,3000,packets,at=now)
    elif root==1101800 or row.get('career_flight_stage'):
        if row.get('career_flight_stage'):
            state['status']['career_flight_active']=row['career_flight_stage']
            state['status']['career_flight_started_at']=now
            state['status'].pop('career_flight_launch_until',None)
            if row.get('career_flight_stage')==1:
                b11028=state.get('buffs',{}).get(str(e.actor),{}).get('11028')
                if b11028 and b11028.get('until',0)<float('inf'):
                    e.add_buff(state,e.actor,11028,0,packets,lifetime='scene',at=now)
        for op in _ops(e,row,'CostExtraFunc',state,context):
            values=args(op)
            if op['operation_name']=='ResetPowerRestore' and values[:2]==['EventSource','Mana']:
                state['status']['mana_restore_at']=max(state['status'].get('mana_restore_at',0),
                                                       now+int(values[2])/1000)
    elif root==1200001:
        state['status']['special_jump_mode']='new'
    if root==1200000 and row['id']==root:
        from native_special_jump import transition as special_jump_transition
        special_jump_transition(e,row,state,context,packets)
    if root==1108001 and row['id']==root:
        previous=copy.deepcopy(state)
        original=copy.deepcopy(row);original['functions']['LogicFunc']=copy.deepcopy(row['deferred_original_logic'])
        _,costs=e.operations(original,'LogicFunc',state,context,packets)
        if costs:raise ValueError('Unexpected original mount resource cost')
        apply_skill_out(e,original,state,context,packets,prior_state=previous)
    # Original self-destruction is applied only when its delayed DEFAULT
    # phase is accepted by the same transaction authority, not on root ACK.
    semantic=copy.deepcopy(row)
    for frame in semantic['functions']['LogicFunc'].get('frames',[]):
        frame['operations']=[op for op in frame['operations']if op['operation_name']in('DoPercentDamage','EnterConcentrate')]
    semantic['functions']['LogicFunc']['frames']=[f for f in semantic['functions']['LogicFunc'].get('frames',[])if f['operations']]
    for op in _ops(e,semantic,'LogicFunc',state,context):
        v=args(op)
        if op['operation_name']=='DoPercentDamage':
            if v!=['EventSource','EventSource','Life','1','0']:raise ValueError('Unsupported original percentage damage')
            current,maximum=changes.get(0,context['powers'][0]);changes[0]=(0,maximum)
            state['status'].update(common_self_dead=True,common_self_dead_at=now)
            from native_dungeon_packets import build_unit_dead
            stamp=int(context.get('server_time',time.time()))
            packets.append(build_unit_dead(e.actor,timestamp=stamp))
        elif op['operation_name']=='EnterConcentrate':
            if not context.get('target_is_player')or context.get('target_is_boss'):raise ValueError('Original concentrate requires player target')
            state['status'].update(concentrate_actor=context['target'],concentrate_until=now+15)
    if root==1105013:state['air_until']=now+.8
    from native_mount_status import stage_speed as stage_mount_speed
    stage_mount_speed(e,state,context,packets)


def mana_restore_blocked(e,state,context,now=None):
    now=e.clock()if now is None else now
    if now<state.get('status',{}).get('mana_restore_at',0):return True
    from native_shared_buff_resources import definition
    for buff in state.get('buffs',{}).get(str(e.actor),{}).values():
        if buff['until']<=now:continue
        original=definition(buff['id'])
        if not original:continue
        function=original['functions'].get('PersistFunc',{})
        if any(any(op['operation_name']=='TurnOffMpRestore' for op in frame['operations'])
               and e.condition(frame['conditions'],state,context) for frame in function.get('frames',[])):
            return True
    return False


def proposed_stop(e,scope,*,owned_serials=None):
    """Pure explicit offline cancellation of run/charge leases on real stop.

    Caller must compare scope/version and commit through the existing writer.
    Does not mutate Entry or grant, charge or restore any resource.
    """
    state=e.fresh_state(scope);packets=[]
    from native_buff_protocol import build_buff_remove
    flight=state['status'].pop('career_flight_active',False)
    state['status'].pop('career_flight_started_at',None)
    state['status'].pop('career_flight_launch_until',None)
    for bid in (11028,11053,11007,11008,11009,*((11110,19016,19019)if flight else())):
        rows=state['buffs'].get(str(e.actor),{});old=rows.get(str(bid))
        if old is None or (owned_serials is not None and old['serial']!=owned_serials.get(bid)):continue
        rows.pop(str(bid))
        if old and old.get('native'):packets.append(build_buff_remove(e.actor,bid,old['serial']))
    state['combos'].pop('1101700',None)
    state['combos'].pop('1101800',None)
    return dict(scope=scope,expected_version=state['version'],state=state,packets=packets,
        policy='offline-run-charge-cancel-on-owned-stop-v1')


def _event_predicate(e,cells,event,state,context):
    from native_shenbing_advanced import entry_categories
    cooked=[];categories=entry_categories(event,fixed=True)
    for cell in cells:
        if cell['operation_name']!='IsEventSkillAttrib':cooked.append(cell);continue
        v=args(cell)
        if v[0]=='ID':value=event['id']==int(v[1])
        elif v[0]=='Group':value=event['group_at8']==int(v[1])
        elif v[0]=='Category':value=int(v[1])in categories or int(v[1])in entry_categories(event)
        elif v[0]in('Category1','Category2','Category3','Category4'):value=categories[int(v[0][-1])-1]==int(v[1])
        else:raise ValueError('Unknown original event-skill attribute')
        cooked.append(dict(operation_name='None',arguments=[]))
        if not value:cooked.append(dict(operation_name='Not',arguments=[]))
    return e.condition(cooked,state,context)


def apply_skill_out(e,event,state,context,packets,*,prior_state=None,recipient=None):
    """Original Buff SkillOut condition/action on the caller's cloned state.

    FullSkill categories+2c/+30/+34/+38 are reflected at49E9BAF..49E9E0C.
    Must be called on the proposed clone before accepted entry's cost commit, or inside the
    existing writer's successful ordinary-cast transition, never speculatively
    installed from Skills' preliminary visual response.

    An allocator clone may name its actual recipient for owned party facts;
    state and AddBuff allocations still belong to the clone's draft.
    """
    recipient=e if recipient is None else recipient
    if recipient.actor!=e.actor or recipient.profile is not e.profile:raise ValueError('Original common recipient changed')
    from native_shared_buff_resources import definition
    from native_buff_protocol import build_buff_remove
    original=copy.deepcopy(state if prior_state is None else prior_state)
    for key,buff in list(state.get('buffs',{}).get(str(e.actor),{}).items()):
        if buff['until']<=e.clock():continue
        previous=original.get('buffs',{}).get(str(e.actor),{}).get(key)
        if previous is None or previous['serial']!=buff['serial']:continue
        from native_first_jump import CHAIN, chain_stage
        next_stage={1101291:1,1101391:2,1101700:2}.get(event['id'])
        jump=original['status'].get(CHAIN,{})
        if (next_stage and buff['id']==11010
            and jump.get('markers',{}).get(11010)==buff['serial']
            and chain_stage(e,original,context,next_stage)):
            # Our local continuation marker permits this exact producer edge;
            # its general outgoing-skill restriction still applies elsewhere.
            continue
        row=definition(buff['id'])
        if not row:continue
        for frame in row['functions'].get('SkillOutFunc',{}).get('frames',[]):
            # Original unknown side effects aren't silently called complete.
            interesting={op['operation_name']for op in frame['operations']}&{'DestructBuff','BlockEvent'}
            if not interesting:continue
            if not _event_predicate(e,frame['conditions'],event,original,context):continue
            if 'BlockEvent'in interesting:raise ValueError('original_owned_Buff_SkillOut_blocked')
            if 'DestructBuff'in interesting:
                state['buffs'][str(e.actor)].pop(key,None)
                if buff.get('native'):packets.append(build_buff_remove(e.actor,buff['id'],buff['serial']))
    # 3000 has no own original callback. It is a companion offline pose lease
    # and is cleared with the sourced meditation1102, not kept forever.
    active=state.get('buffs',{}).get(str(e.actor),{})
    if not any(b['group']==1102 and b['until']>e.clock()for b in active.values()):
        old=active.pop('3000',None)
        if old and old.get('native'):packets.append(build_buff_remove(e.actor,3000,old['serial']))


    from native_conglong_description_source import outgoing as conglong_outgoing
    conglong_outgoing(recipient,state,context)
    from fashion_tea_skills import reconcile as reconcile_tea
    reconcile_tea(e,state,packets)
    from fashion_moon_rest import reconcile as reconcile_moon_rest
    reconcile_moon_rest(e,state,packets)
    from native_mount_status import reconcile_fashion_ride
    reconcile_fashion_ride(e,state,packets)
    from native_mount_flight import sync_equipment as sync_mount_flight
    sync_mount_flight(e,state,context,packets)


def quote_skill_out(e,skill,context):
    row=e.rows.get(skill)or next((r for r in e.profile.get('resources',{}).get('rows',())if r['id']==skill),None)
    if row is None:return None
    scope=context['scope'];state=e.fresh_state(scope);packets=[]
    apply_skill_out(e,row,state,context,packets)
    return dict(scope=scope,expected_version=state['version'],state=state,packets=packets,policy=POLICY)


def equipment_snapshot(state,*,now=None,category_provider=None):
    """Literal original owned-equipment predicates, never an equipment gift.

    Native1B1F850 checks both ordinary position enum and enum+0x37e,
    regardless of the active attribute page. SecretWeapon literal enum is2
    (1B1D1F5);SurfaceMount29 (1B1D5D0) uses original wardrobe component10.
    This preserves the consumer's slot test, not a guess from item names.
    Optional category_provider must supply proved original item categories;
    absent categories are explicitly reported, never treated as all matches.
    """
    from role_fashion_projection import project_role_fashion
    from fashion_sword_duet import heads
    if now is None:
        import time
        now=time.time()
    projection=project_role_fashion(state,now=now);kinds=[];categories={};unknown=[];items={}
    equipped=state.get('equipped',[])if type(state)is dict else state.equipped
    for kind,position in(('SecretWeapon',2),('SurfaceMount',29)):
        if position<16:
            candidates=[i.template_id for i in equipped if i.container in(1,8)and i.position==position]
        else:candidates=[projection['equipment'][position]]if projection['equipment'][position]else[]
        if not candidates:continue
        kinds.append(kind);items[kind]=tuple(sorted(set(candidates)))
        if category_provider is None:categories[kind]=();unknown.append(kind)
        else:
            found=set()
            for item in candidates:
                values=category_provider(item)
                if type(values)not in(tuple,list)or any(type(v)is not int or v<0 for v in values):raise ValueError('Original equipment categories required')
                found.update(values)
            categories[kind]=tuple(sorted(found))
    return dict(kinds=tuple(kinds),categories=categories,unknown_categories=tuple(unknown),items=items,
        heads=heads(equipped,projection['equipment'],now),
        source=dict(consumer='1B1F850',secret_enum=2,mount_enum=29,page_alias=0x37e),
        policy='original-slot-presence-no-item-name-inference')
