"""Atomic transaction plans for low-grade evolution, identification and refining.

All policies tagged OFFLINE are local reconstruction of unavailable server
algorithms. The caller owns atomic inventory updates and pending-state persistence.
"""
import copy,hashlib,struct
from native_lingshi_catalog import tables,enum_quality,enum_slot,RandomStream,draw,weighted_index,validate_template_item,forge_id_for_enums,_initial_item
from skill_protocol import response,request_body
from lingshi_gold_protocol import notify_body,result_body

POLICY={
 'version':'gold-offline-v1',
 'entry_selection':'original quality pools; iDefaultWeight at creation/iIdentifyWeight at identify; without replacement by group',
 'sub_refine':'select one entry by original iRefineWeight; uniform discrete delta in original +/-iSubRefineRange, original iSubStep; clamp0..300',
 'bonus':'original numerator, local denominator100',
 'scope':'free or directed first identify; orange entry replacement; single refine preview/keep/discard; evolve same-slot identified green/blue/purple with zero purple subentries only',
}
REIDENTIFY_REQ,REIDENTIFY_RSP=0x2080,0x2081
REQUESTS=(0x206c,0x206e,0x2070,0x2076,0x2078,REIDENTIFY_REQ)

def decode_request(inner,actor):
    if int.from_bytes(inner[16:24],'big')!=actor:raise ValueError('外部角色灵势请求')
    mid=int.from_bytes(inner[4:8],'big');body=request_body(mid,inner)
    if mid==0x206c:
        if len(body)!=7:raise ValueError('化灵请求长度无效')
        binding,quality,slot,count=struct.unpack('>BBBi',body)
        if binding!=1 or quality!=3:raise ValueError('高级独立模块仅支持绑定紫色化灵')
        return dict(mid=mid,action='forge',forge_id=forge_id_for_enums(quality,slot),count=count)
    if mid==0x206e:
        # 3B54280 iMats_num<=5, each3B54000 iBag_slot_cnt<=4+
        # bag_slot_arr. Support one batch only, no partial-batch success.
        if len(body)!=24:raise ValueError('仅支持单组四件蕴灵')
        batches,count,*slots=struct.unpack('>6i',body)
        # Decoder only enforces native structural bounds. The quote uses the
        # authoritative role capacity before selecting any material instances.
        from original_bag_layout import MAX_ORDINARY_SLOTS
        if batches!=1 or count!=4 or len(set(slots))!=4 or any(not 0<=s<MAX_ORDINARY_SLOTS for s in slots):raise ValueError('蕴灵材料背包位置无效')
        return dict(mid=mid,action='evolve',material_slots=slots)
    if mid==0x2070:
        if len(body)!=12:raise ValueError('鉴定请求长度无效')
        slot,entry,quality=struct.unpack('>iii',body)
        return dict(mid=mid,action='identify',container=2,slot=slot,selected_entry=entry,entry_quality=quality)
    if mid==REIDENTIFY_REQ:
        if len(body)!=12:raise ValueError('词条更换请求长度无效')
        slot,old_entry,new_entry=struct.unpack('>Iii',body)
        return dict(mid=mid,action='reidentify',container=2,slot=slot,old_entry=old_entry,new_entry=new_entry)
    if mid in (0x2076,0x2078):
        if len(body)!=9:raise ValueError('淬灵请求长度无效')
        container,slot,flag=struct.unpack('>iiB',body)
        if flag not in (0,1):raise ValueError('淬灵请求标志无效')
        row=dict(mid=mid,action='refine_start' if mid==0x2076 else 'refine_confirm',container=container,slot=slot)
        row['multi' if mid==0x2076 else 'use_new']=bool(flag)
        return row
    raise ValueError('未恢复的灵势高级协议')

def _request_guid(role,request):
    if 'guid' in request:return request['guid']
    container=request.get('container');slot=request.get('slot')
    if type(container) is not int or type(slot) is not int or container not in (2,52) or not 0<=slot<(role.get('bag_slots',32) if container==2 else 12):raise ValueError('灵势请求位置无效')
    rows=[r for r in _items(role) if r.get('container')==container and r.get('position')==slot]
    if len(rows)!=1:raise ValueError('请求位置没有灵势实例')
    return rows[0]['guid']

def _template(tid):
    rows=[r for r in tables()['LingshiTable'] if int(r['iItemId'])==tid]
    if len(rows)!=1:raise ValueError('未知灵势模板')
    return rows[0]

def _entry(eid):
    return next(r for r in tables()['LingshiEntryTable'] if int(r['iEntryId'])==eid)

def _items(role):return [*role.get('inventory',[]),*role.get('equipped',[])]

def _owned(role,guid,*,allow_unbound=False):
    rows=[r for r in _items(role) if r.get('guid')==guid]
    if len(rows)!=1:raise ValueError('灵势实例不存在或重复')
    row=rows[0]
    if row['flags'] not in ((0,1) if allow_unbound else (1,)) or row['container'] not in (2,52) or 'count' in row:
        raise ValueError('灵势绑定状态或容器不支持此操作')
    validate_template_item(row['template_id'],row.get('lingshi'))
    return row

def _expect(row):return dict(template_id=row['template_id'],container=row['container'],slot=row['position'],lingshi=copy.deepcopy(row['lingshi']))
def _update(row,ext):return dict(guid=row['guid'],expected=_expect(row),lingshi=copy.deepcopy(ext))

def _power(role,tid,ext):
    resolver=role.get('lingshi_power_for_item')
    if not callable(resolver):raise ValueError('原属性功力计算器尚未加载')
    value=resolver(tid,copy.deepcopy(ext))
    if type(value) is not int or not 0<=value<2**31:raise ValueError('灵势功力计算无效')
    return value

def _ext(tid,identified=0):
    return dict(main_attr=int(_template(tid)['iMainAttrId']),refine=0,identified=identified,lingli=0,refining=0,entries=[])

def _draw_entries(template,stream,weight_key,*,selected=None):
    counts=[int(v) for v in template['iSubEntryInitFixedNum'].split(';')]
    for _ in range(int(template['iSubEntryInitRandomNum'])):
        quality=draw(int(template['iSubEntryInitRandomPoolId']),stream)
        if not 1<=quality<=5:raise ValueError('原词条品质池无效')
        counts[quality-1]+=1
    if len(counts)!=5 or any(n<0 for n in counts) or not 0<sum(counts)<=5:raise ValueError('原词条总数无效')
    allowed={int(x) for x in template['iSubEntryGroupAllow'].split(';')}
    selected_quality=0 if selected is None else enum_quality(selected['eEntryQuality'],True)
    used=set() if selected is None else {int(selected['iEntryGroupId'])}
    result=[]
    for quality in range(5,0,-1):
        chosen=int(quality==selected_quality)
        if chosen:
            result.append(dict(id=int(selected['iEntryId']),refine=0))
        for _ in range(counts[quality-1]-chosen):
            choices=[r for r in tables()['LingshiEntryTable'] if int(r['iEntryGroupId']) in allowed-used and enum_quality(r['eEntryQuality'],True)==quality and int(r[weight_key])>0]
            weights=[int(r[weight_key]) for r in choices]
            if not choices:raise ValueError('原词条池已耗尽')
            row=choices[weighted_index(weights,stream.below(sum(weights)))];used.add(int(row['iEntryGroupId']))
            result.append(dict(id=int(row['iEntryId']),refine=0))
    return result


def unidentified_reward(tid):
    ext=_ext(tid)
    validate_template_item(tid,ext)
    return ext


def identified_draw_reward(tid,stream,power_for_item):
    ext=_ext(tid,identified=1)
    ext['entries']=_draw_entries(_template(tid),stream,'iDefaultWeight')
    ext['lingli']=_power({'lingshi_power_for_item':power_for_item},tid,ext)
    validate_template_item(tid,ext)
    return ext

def _base_plan(progress):
    return dict(progress=copy.deepcopy(progress),costs={},materials=[],grants=[],skills=[],response=[],equipment_updates=[],equipment_consumes=[],offline_policy=copy.deepcopy(POLICY))

def _stream(role,out,wall_now):
    serial=out.get('gold_serial',0)
    if type(serial) is not int or not 0<=serial<2**63-1:raise ValueError('灵势随机事务序号无效')
    seed=role.get('lingshi_seed')
    if seed is None:seed=hashlib.sha256(f"{role.get('actor_id',0)}:{wall_now!r}:{serial}".encode()).digest()
    else:
        if not isinstance(seed,bytes) or not seed:raise ValueError('内部随机种子无效')
        seed=hashlib.sha256(seed+serial.to_bytes(8,'big')).digest()
    out['gold_serial']=serial+1
    return RandomStream(seed)

def _idle(progress,guid=None):
    pending=progress.get('pending_refine')
    if pending and (guid is None or pending['guid']==guid):raise ValueError('请先保留或放弃待确认的淬灵结果')

def _identify(role,out,request,stream):
    row=_owned(role,request['guid'],allow_unbound=True);_idle(out,row['guid'])
    if row['container']!=2:raise ValueError('请先将待鉴定灵势放入普通背包')
    old=row['lingshi']
    if old['identified'] or old['refining'] or old['refine'] or old['entries']:raise ValueError('该灵势已过首次鉴灵阶段')
    template=_template(row['template_id'])
    entry_id=request.get('selected_entry',0)
    quality=request.get('entry_quality',1)
    selected=None
    costs={}
    if entry_id:
        counts=[int(v) for v in template['iSubEntryInitFixedNum'].split(';')]
        allowed={int(v) for v in template['iSubEntryGroupAllow'].split(';')}
        selected=next((r for r in tables()['LingshiEntryTable'] if int(r['iEntryId'])==entry_id),None)
        if (quality not in (4,5) or selected is None or enum_quality(selected['eEntryQuality'],True)!=quality
                or not counts[quality-1] or int(selected['iEntryGroupId']) not in allowed
                or int(selected['iIdentifyWeight'])<=0):
            raise ValueError('此灵势无法指定该品质或词条')
        cost=next((int(r['iMoneyCostCnt']) for r in tables()['LingshiIdentifyTable']
                   if (int(r['iGoldNum']),int(r['iOrangeNum']))==tuple(counts[3:5])),None)
        if cost is None:raise ValueError('此灵势词条组合缺少原定向鉴灵价格')
        costs['silver']=cost
    ext=copy.deepcopy(old);ext['identified']=1
    ext['entries']=_draw_entries(template,stream,'iIdentifyWeight',selected=selected)
    ext['lingli']=_power(role,row['template_id'],ext);validate_template_item(row['template_id'],ext)
    update=_update(row,ext)
    if row['flags']==0:update['bind']=True
    return [update],response(0x2071,struct.pack('>iiii',0,row['position'],entry_id,quality)),costs

def _reidentify(role,progress,request,plan):
    row=_owned(role,request['guid'],allow_unbound=True)
    _idle(progress,row['guid'])
    old=row['lingshi']
    if row['container']!=2 or old['identified']!=1 or old['refining']:
        raise ValueError('词条更换需要普通背包中已鉴定且未处于淬灵确认的灵势')

    old_id,new_id=request['old_entry'],request['new_entry']
    positions=[i for i,entry in enumerate(old['entries']) if entry['id']==old_id]
    choices={int(entry['iEntryId']):entry for entry in tables()['LingshiEntryTable']
             if enum_quality(entry['eEntryQuality'],True)==5}
    if len(positions)!=1 or old_id not in choices or new_id not in choices or new_id==old_id:
        raise ValueError('词条更换需要两个不同的有效神品词条')
    position,=positions
    occupied={int(_entry(entry['id'])['iEntryGroupId'])
              for i,entry in enumerate(old['entries']) if i!=position}
    group=int(choices[new_id]['iEntryGroupId'])
    allowed={int(v) for v in _template(row['template_id'])['iSubEntryGroupAllow'].split(';')}
    if group not in allowed or group in occupied:
        raise ValueError('该灵势不支持新神品词条，或已经拥有同组词条')

    ext=copy.deepcopy(old)
    ext['entries'][position]['id']=new_id
    ext['lingli']=_power(role,row['template_id'],ext)
    validate_template_item(row['template_id'],ext)
    plan['equipment_updates']=[_update(row,ext)]
    plan['costs']={'silver':int(tables()['LingshiCommTable'][0]['iReidentityCostMoney'])}
    plan['response']=response(REIDENTIFY_RSP,struct.pack('>iI',0,row['position']))
    return plan


def quote(role,progress,request,wall_now):
    if role.get('level',0)<120:raise ValueError('灵势需要角色120级')
    plan=_base_plan(progress);out=plan['progress'];request=copy.deepcopy(request);action=request.get('action')
    if action in ('identify','refine_start','refine_confirm','reidentify'):request['guid']=_request_guid(role,request)
    if action=='reidentify':
        return _reidentify(role,out,request,plan)
    if action=='refine_confirm':
        pending=out.get('pending_refine')
        if not pending or pending['guid']!=request['guid']:raise ValueError('没有对应的待确认淬灵结果')
        row=_owned(role,request['guid'])
        if _expect(row)!=pending['expected']:raise ValueError('待确认灵势原状态已变化')
        keep=request['use_new']
        if type(keep) is not bool:raise ValueError('淬灵确认标志无效')
        if keep:
            final=dict(pending['new'],refining=0)
            plan['equipment_updates']=[_update(row,final)]
        else:
            plan['equipment_updates']=[_update(row,dict(row['lingshi'],refining=0))]
        out.pop('pending_refine')
        plan['response']=response(0x2079,result_body(row['container'],row['position'],keep,row['guid']))
        return plan
    stream=_stream(role,out,wall_now)
    if action=='identify':
        plan['equipment_updates'],plan['response'],plan['costs']=_identify(role,out,request,stream)
    elif action=='forge':
        _idle(out)
        rows=[r for r in tables()['LingshiForgeTable'] if int(r['iId'])==request['forge_id']]
        if len(rows)!=1:raise ValueError('未知原化灵选项')
        forge=rows[0];count=request.get('count',1)
        if enum_quality(forge['eQualityType'])!=3:raise ValueError('此独立高级模块仅补紫色化灵入口')
        if type(count) is not int or not 1<=count<=30:raise ValueError('化灵数量无效')
        for _ in range(count):
            tid=draw(int(forge['iForgeRandomPoolId']),stream);ext=_ext(tid)
            # Original identified=0 rendering derives fixed/random placeholder
            # counts from template,29090D6+, not invented entryID0 placeholders.
            plan['grants'].append(dict(template_id=tid,count=1,flags=1,lingshi=ext))
        parameter=int(forge['iForgeXushizhifuProb'])
        bonus=sum(stream.below(100)<parameter for _ in range(count))
        if bonus:plan['grants'].append(dict(template_id=3333031,count=bonus,flags=1))
        plan['costs']={'silver_total':int(forge['iForgeCostMoney'])*count}
        plan['materials']=[dict(template_id=int(forge['iForgeCostItemId']),count=int(forge['iForgeCostItemCnt'])*count)]
        plan['response_after_grants']=dict(kind='lingshi_forge',equipment_count=count,bonus_count=bonus)
    elif action=='evolve':
        _idle(out)
        if 'material_slots' in request:
            guids=[]
            if type(request['material_slots']) is not list or any(type(slot) is not int or not 0<=slot<role.get('bag_slots',32) for slot in request['material_slots']):
                raise ValueError('蕴灵材料位置超出当前普通背包容量')
            for slot in request['material_slots']:
                matches=[r for r in role.get('inventory',[]) if r.get('container')==2 and r.get('position')==slot]
                if len(matches)!=1:raise ValueError('蕴灵材料位置不存在或重复')
                guids.append(matches[0]['guid'])
        else:guids=request['guids']
        if type(guids) is not list or len(guids)!=4 or len(set(guids))!=4:raise ValueError('蕴灵需要四件不同实例')
        rows=[_owned(role,guid) for guid in guids];definitions=[_template(r['template_id']) for r in rows]
        if any(r['container']!=2 or r['lingshi']['identified']!=1 or r['lingshi']['refining'] or r['lingshi']['refine'] or any(e['refine'] for e in r['lingshi']['entries']) for r in rows):raise ValueError('仅支持普通背包中已鉴定且未淬灵的蕴灵材料')
        quality=enum_quality(definitions[0]['eQualityType'])
        if quality not in (1,2,3) or any(enum_quality(t['eQualityType'])!=quality for t in definitions) or len({t['eSlotType'] for t in definitions})!=1:raise ValueError('低阶聚灵需要四件同品质、同槽位的绿、蓝或紫色灵势')
        if any(enum_quality(_entry(e['id'])['eEntryQuality'],True)>=3 for r in rows for e in r['lingshi']['entries']):raise ValueError('紫词条增加的原蕴灵权重算法尚未核验')
        evolve=next(r for r in tables()['LingshiEvolveTable'] if enum_quality(r['eQualityType'])==quality)
        if int(evolve['iEvolveCostCnt'])!=4 or int(evolve['iEvolveLingli'])!=0:raise ValueError('原蕴灵消耗分支尚未核验')
        ids=[int(v) for v in evolve['iEvolveOutputId'].split(';')];slot=enum_slot(definitions[0]['eSlotType'])
        options=next(r for r in tables()['LingshiEvolveOutputTable'] if int(r['iId'])==ids[slot])
        tids=[int(v) for v in options['iItemId'].split(';')];weights=[int(v) for v in options['iWeight'].split(';')]
        tid=tids[weighted_index(weights,stream.below(sum(weights)))]
        if enum_quality(_template(tid)['eQualityType'])!=quality+1 or enum_slot(_template(tid)['eSlotType'])!=slot:raise ValueError('原蕴灵产物品质或槽位不符合预期')
        # 蓝色产物沿用基础灵势的已鉴定属性；紫、金产物仍须后续鉴灵。
        ext=_initial_item(tid,stream,role.get('lingshi_power_for_skills'))[0] if quality==1 else _ext(tid)
        plan['equipment_consumes']=[dict(guid=r['guid'],expected=_expect(r)) for r in rows]
        plan['grants']=[dict(template_id=tid,count=1,flags=1,lingshi=ext)]
        bonus=int(stream.below(100)<int(evolve['iEvolveXushizhifuProb']))
        if bonus:plan['grants'].append(dict(template_id=3333031,count=bonus,flags=1))
        plan['response_after_grants']=dict(kind='lingshi_evolve',equipment_count=1,bonus_count=bonus)
    elif action=='refine_start':
        row=_owned(role,request['guid']);old=row['lingshi'];template=_template(row['template_id'])
        pending=out.get('pending_refine')
        if pending is not None:
            if pending['guid']!=row['guid']:raise ValueError('请先保留或放弃待确认的淬灵结果')
            if _expect(row)!=pending['expected']:raise ValueError('待确认灵势原状态已变化')
        # multi=1 表示五次淬灵；预览在 pending_refine 中保存，装备上保留 refining=1 待确认。
        # 同件灵势处于淬灵中再次收到 refine_start（点击「继续淬灵」）视为放弃上一次未确认预览并直接重骰新预览。
        # 旧档可能残留 refining=1 但无 pending_refine，不能因此永久锁死淬灵。
        if enum_quality(template['eQualityType'])!=4 or old['identified']!=1 or len(old['entries'])!=5:raise ValueError('淬灵需要已鉴定绝品灵势')
        multi=bool(request.get('multi',False));times=5 if multi else 1
        ext=copy.deepcopy(old);ext['refining']=0
        cost_map={}
        for _ in range(times):
            configs=[r for r in tables()['LingshiRefineTable'] if r['eQualityType']==template['eQualityType'] and int(r['iRefineVal'])==ext['refine']]
            if len(configs)!=1:raise ValueError('当前淬灵阶段无原配置')
            config=configs[0];maximum=int(config['iFullRefineVal'])
            if not 0<=ext['refine']<=maximum:raise ValueError('主属性淬灵阶段无效')
            step_gain=int(draw(int(config['iStepRandomPoolId']),stream))
            step=int(config['iSubStep']);radius=int(config['iSubRefineRange'])
            if step<=0 or radius<0 or radius%step:raise ValueError('原子词条淬灵区间无效')
            if step_gain<=0:step_gain=step
            ext['refine']=min(maximum,ext['refine']+step_gain)
            weights=[int(_entry(e['id'])['iRefineWeight']) for e in ext['entries']]
            if any(w<0 for w in weights) or sum(weights)<=0:raise ValueError('原子词条淬灵权重无效')
            selected=weighted_index(weights,stream.below(sum(weights)))
            # 离线正向进度：保证本次预览中选中词条进度可见增长，界面可明确标出该条属性。
            delta=(stream.below(radius//step)+1)*step if radius>0 else step
            ext['entries'][selected]['refine']=max(0,min(maximum,ext['entries'][selected]['refine']+delta))
            cid=int(config['iCostItemId']);cost_map[cid]=cost_map.get(cid,0)+int(config['iCostItemCnt'])
        ext['lingli']=_power(role,row['template_id'],ext);validate_template_item(row['template_id'],ext)
        active_item=copy.deepcopy(old);active_item['refining']=1
        plan['equipment_updates']=[_update(row,active_item)]
        out['pending_refine']=dict(guid=row['guid'],expected=dict(_expect(row),lingshi=copy.deepcopy(active_item)),new=ext,multi=multi,policy=copy.deepcopy(POLICY))
        plan['materials']=[dict(template_id=cid,count=cnt) for cid,cnt in sorted(cost_map.items())]
        plan['response']=response(0x2077,notify_body(row['container'],row['position'],multi,row['guid'],dict(ext,refining=1)))
    else:raise ValueError('未恢复的灵势高级操作')
    return plan

def pending_notification(role,progress):
    pending=progress.get('pending_refine')
    if not pending:return []
    row=_owned(role,pending['guid'])
    if _expect(row)!=pending['expected']:raise ValueError('待确认灵势原状态已变化')
    return [response(0x2077,notify_body(row['container'],row['position'],bool(pending.get('multi',False)),row['guid'],dict(pending['new'],refining=1)))]

def evolve_response(sids,bonus_count=0,ret=0):
    from lingshi_protocol import forge_response
    if len(sids)>5:raise ValueError('蕴灵结果数量无效')
    return response(0x206f,forge_response(sids,bonus_count,ret)[12:])

def failure(request,error):
    mid=request.get('mid');slot=request.get('slot',0);container=request.get('container',2);ret=-120008
    if mid==0x206e:return evolve_response([],0,ret)
    if mid==REIDENTIFY_REQ:return response(REIDENTIFY_RSP,struct.pack('>iI',ret,slot))
    if mid==0x2070:return response(0x2071,struct.pack('>iiii',ret,slot,request.get('selected_entry',0),request.get('entry_quality',0)))
    if mid==0x2076:
        ext=dict(main_attr=0,refine=0,identified=0,lingli=0,refining=0,entries=[])
        return response(0x2077,notify_body(container,slot,False,0,ext,ret))
    if mid==0x2078:return response(0x2079,result_body(container,slot,False,0,ret))
    return []
