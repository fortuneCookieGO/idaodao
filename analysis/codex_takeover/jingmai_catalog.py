"""Original ACUPOINT slot unlock gates; unknown quest gates remain refused."""
from functools import lru_cache
from pathlib import Path
import copy,json
from jingmai_protocol import build_info,build_unlock,build_upgrade,build_page_switch,build_page_name,build_level_condition_refresh
HERE=Path(__file__).resolve().parent/'static/jingmai'

@lru_cache(maxsize=1)
def lock_rows():
    tables=json.loads((HERE/'resource_tables.json').read_text(encoding='utf-8'))
    table=next(t for t in tables if t['source']['name'].endswith('AcupointLockTable'))
    return {int(r['attributes']['m_nLockID']):r['attributes'] for r in table['rows'] if 'm_nLockID' in r['attributes']}

@lru_cache(maxsize=1)
def gem_slot_locks():
    """Original lock IDs indexed by their explicit meridian slot coordinates."""
    result={}
    for lock_id,row in lock_rows().items():
        if 'm_nLockChannel' not in row or 'm_nLockPos' not in row:continue
        key=(int(row['m_nLockChannel']),int(row['m_nLockPos']))
        if key in result:raise ValueError('经脉槽位锁配置重复')
        place=node_tables()[1].get(key)
        if not place or place.get('m_eTopologyType')!='AcupointTopology_Gem':raise ValueError('经脉锁与原砭石槽不匹配')
        result[key]=lock_id
    return result

@lru_cache(maxsize=1)
def initial_gem_unlocked_locks():
    """Gem-slot locks granted to a new character, derived from original tables."""
    return tuple(sorted(gem_slot_locks().values()))

def require_gem_slot_unlocked(role,progress,channel,position):
    lock_id=gem_slot_locks().get((channel,position))
    if lock_id is None:return
    row=lock_rows()[lock_id]
    _level_conditions(role,row)
    if lock_id not in progress.get('unlocked_locks',[]):raise ValueError('请先解锁此砭石槽')

def _level_conditions(role,row):
    for index in range(1,9):
        cond=int(row.get(f'm_nCondID{index}',0));param=int(row.get(f'm_nCondParam{index}',0))
        if not cond:continue
        if cond!=1:raise ValueError('该位置还需要完成原配置中的见闻或其他前置条件')
        if role['level']<param:raise ValueError(f'角色等级须达到{param}级')

@lru_cache(maxsize=1)
def node_tables():
    tables=json.loads((HERE/'resource_tables.json').read_text(encoding='utf-8'))
    normal=next(t for t in tables if t['source']['name'].endswith('AcupointNormalTable'))
    rows=[r['attributes'] for r in normal['rows'] if 'm_nAcupointID' in r['attributes']]
    if len(rows)!=12543:raise ValueError('Original normal node count differs')
    levels={(int(r['m_nAcupointGroup']),int(r['m_nAcupointLevel'])):r for r in rows}
    channel=next(t for t in tables if t['source']['name'].endswith('AcupointChannelTable'))
    topology={}
    for entry in channel['rows']:
        r=entry['attributes']
        # Runtime233919's native channel index includes editor-marked deleted
        # rows (e.g1:0 group101). m_bDeleted is not a gameplay exclusion.
        if 'm_nChannelID' not in r:continue
        c,p=int(r['m_nChannelID']),int(r['m_nPosID'])
        if not 0<=c<=255 or not 0<=p<=255:continue
        if (c,p) in topology:raise ValueError('Ambiguous original topology')
        topology[c,p]=r
    return levels,topology

def node_quote(role,progress,request,wall_now):
    if request['type']!=0 or request['cost_bag'] or request['cost_position']:raise ValueError('该冲穴类型或道具消耗方式尚未核验')
    levels,topology=node_tables();key=(request['channel'],request['position']);place=topology.get(key)
    if not place or int(place['m_nAcupointGroup'])==0:raise ValueError('当前穴位未配置可升级的原始节点')
    state=copy.deepcopy(progress);nodes=state.setdefault('nodes',[])
    current=next((r['level'] for r in nodes if (r['channel'],r['position'])==key),0)
    target=levels.get((int(place['m_nAcupointGroup']),current+1))
    if target is None:raise ValueError('穴位已达到原始配置上限')
    if role['level']<int(target.get('m_nLevelCond',0)):raise ValueError('冲穴所需角色等级不足')
    if int(target.get('m_nPreXinfaLevel',0)):raise ValueError('该穴位的心法等级前置尚未实现')
    if int(place.get('m_nMistID',0)):raise ValueError('该穴位的迷雾前置尚未核验')
    if float(target.get('fCDLength',0)):raise ValueError('该穴位的冲穴冷却规则尚未核验')
    active={(r['channel'],r['position']) for r in nodes if r['level']>0}
    if not current and place.get('m_bDefault')!='true':
        connected=[(int(place.get(f'm_nConnectID{i}',0)),int(place.get(f'm_nConnectPos{i}',0))) for i in range(1,13)]
        if not any(k in active for k in connected if k!=(0,0)):raise ValueError('请先打通相连穴位')
    required_group=int(target.get('m_nPreGroupID',0));required_level=int(target.get('m_nPreGroupLevel',0))
    if required_group:
        achieved=max((r['level'] for r in nodes if int(topology.get((r['channel'],r['position']),{}).get('m_nAcupointGroup',-1))==required_group),default=0)
        if achieved<required_level:raise ValueError('前置经脉穴位等级不足')
    cost=int(target.get('m_nExp',0));point_cost=int(place.get('m_nActivePoint',0)) if current==0 else 0
    if cost<0 or point_cost<0:raise ValueError('非法原始冲穴成本')
    if state.get('point',0)<point_cost:raise ValueError('冲穴点不足')
    state['point']=state.get('point',0)-point_cost
    nodes[:]=[r for r in nodes if (r['channel'],r['position'])!=key]
    nodes.append(dict(channel=key[0],position=key[1],level=current+1));nodes.sort(key=lambda r:(r['channel'],r['position']))
    return dict(progress=state,costs={'xiuwei':cost} if cost else {},materials=[],grants=[],skills=[],
        response=build_upgrade(request,error=0,node_id=int(target['m_nAcupointID']),point_left=state['point']),
        source=dict(group=int(place['m_nAcupointGroup']),node_id=int(target['m_nAcupointID']),level=current+1,exp=cost))

def attributes(progress):
    """Raw additive original values, excluding all display text/formula guesses."""
    from decimal import Decimal
    levels,topology=node_tables();total={}
    for node in progress.get('nodes',[]):
        place=topology.get((node['channel'],node['position']))
        if place is None:raise ValueError('Unknown saved node topology')
        row=levels.get((int(place['m_nAcupointGroup']),node['level']))
        if row is None:raise ValueError('Unknown saved node level')
        for key,value in row.items():
            if key.startswith(('m_nWaigong','m_nNeigong')) or key in ('m_nHpMax','m_nMpMax','m_nLidao','m_nQijin','m_nGengu','m_nDongcha','m_nShenfa','m_nRenjin','m_nGongli','m_nPoding','m_nShouding','m_nDingliMax','m_fHitPCT','m_fDodgePCT','m_fCritPCT','m_fCritDamage','m_fCritResistancePCT'):
                total[key]=total.get(key,Decimal(0))+Decimal(value)
    return {key:str(value) for key,value in total.items() if value}

def initial(actor,progress):
    state=copy.deepcopy(progress);mask=[0]*160
    for lock_id in state.get('unlocked_locks',[]):
        if type(lock_id) is not int or not 1<=lock_id<=1280:raise ValueError('Invalid unlocked lock ID')
        # Native1F5BFCE..1F5BFF7: positive unlock sets bit(lockID-1).
        index=lock_id-1;mask[index//8]|=1<<(index%8)
    state['locks']=mask
    return [build_info(state),build_level_condition_refresh()]

def quote(role,progress,request,wall_now):
    if request['action']=='gem_upgrade':
        from jingmai_gems import upgrade_quote
        return upgrade_quote(role,progress,request,wall_now)
    if request['action']=='batch_upgrade':
        from jingmai_protocol import build_batch_upgrade
        items=request.get('items',())
        if not items:raise ValueError('一键冲穴列表为空')
        cur=progress;total_xiuwei=0;xiuwei_avail=role.get('wallets',{}).get('xiuwei')
        step_responses=[];done=0
        for item in items:
            try:step=node_quote(role,cur,item,wall_now)
            except ValueError:
                if done:break
                raise
            step_cost=step['costs'].get('xiuwei',0)
            if xiuwei_avail is not None and total_xiuwei+step_cost>xiuwei_avail:
                if done:break
                raise ValueError('修为不足')
            cur=step['progress'];total_xiuwei+=step_cost;done+=1
            step_responses.append(step['response'])
        return dict(progress=cur,costs={'xiuwei':total_xiuwei} if total_xiuwei else {},materials=[],grants=[],skills=[],
            notifications=step_responses,response=build_batch_upgrade(error=0))
    if request['action'] in ('gem_place','gem_take'):
        from jingmai_gems import quote as gem_quote
        return gem_quote(role,progress,request,wall_now)
    if request['action'] in ('page_switch','page_name'):
        if request['type']!=0:raise ValueError('该页面属于心法，需要心法事务处理')
        state=copy.deepcopy(progress);pages=state.setdefault('pages',['经脉一']);page=request['page']
        if type(page) is not int or not 0<=page<len(pages):raise ValueError('此经脉页尚未开放')
        if request['action']=='page_switch':
            state['page']=page;packet=build_page_switch(0,page)
        else:
            # Codec rechecks native36-byte NUL name bound before state is returned.
            packet=build_page_name(0,page,request['name']);pages[page]=request['name']
        return dict(progress=state,costs={},materials=[],grants=[],skills=[],response=packet,notifications=[build_info(state)])
    if request['action']=='upgrade':return node_quote(role,progress,request,wall_now)
    if request['action']!='unlock':raise ValueError('经脉此操作尚需原生交互与成本核验')
    lock_id=request['value'];row=lock_rows().get(lock_id)
    if row is None or row.get('m_bOpen')!='1':raise ValueError('此经脉锁未开放')
    heart_slot=row.get('m_bXinfaSlot','').upper()=='TRUE'
    slot=(int(row.get('m_nLockChannel',0)),int(row.get('m_nLockPos',0)))
    if not heart_slot and gem_slot_locks().get(slot)!=lock_id:
        raise ValueError('该位置需要原见闻或其他前置，不能仅按角色等级解锁')
    _level_conditions(role,row)
    state=copy.deepcopy(progress)
    locks=state.setdefault('unlocked_locks',[])
    if lock_id in locks:raise ValueError('该位置已解锁')
    locks.append(lock_id);locks.sort()
    if heart_slot:
        slots=state.setdefault('unlocked_slots',[])
        value=int(row['m_nXinfaSlot'])
        if value not in slots:slots.append(value)
        slots.sort()
    return dict(progress=state,costs={},materials=[],grants=[],skills=[],response=build_unlock(lock_id,0))
