"""琅纹图谱、培养/分解及方案的纯计划，供统一养成事务执行。

原规则证据：2C53130/2C534E0图谱，2C52A46最低正等级，
2C5850A累计银两差，2C58795..7D8按同组一级分解目标。
回收结算按用户已批准的OFFLINE_POLICY执行；标明与未保留的服务端公式差异。
"""
import copy,hashlib,json,re
from collections import Counter
from functools import lru_cache
from pathlib import Path
import xml.etree.ElementTree as ET
from additional_attributes import normalize,definitions,f32
import native_langwen as basic
import langwen_protocol as p
import langwen_advanced_protocol as wire

REQUESTS=wire.REQUESTS
OFFLINE_POLICY={
    'authorization':'用户已确认“全部接受，按上述离线规则补齐”，包含琅纹按原培养量/返还表结算、原表未明确禁止者允许。',
    'smelt':'熔炼消耗所选琅纹并返还琅纹熔炼值：按当前等级累计消耗的一级琅纹数量(nCultivateCost，已含1级自身)与品质档位折算（蓝5/紫17/高级紫与混沌紫28/金48），并按nSuiYinPayback返还碎银；随机获得更高级琅纹暂不实现。',
    'decompose':'分解消耗目标琅纹（含1级与已升级），返还等额同类型琅纹碎片(nDecomposeBackItemId×nCultivateCost)及nSuiYinPayback碎银；镶嵌槽位清空。',
    'scheme':'预设仅记录布局；切换使用现有库存与当前镶嵌总量，缺物拒绝；复制不赠物。',
    'reward_view':'熔炼/分解结算仍以钱包与背包同步为准；435B与438D按stReward_info布局回填结果页条目。',
    'smelt_allow':'资源明确bAllowRonglian=FALSE者禁止；省略标记者在离线规则下允许，原类构造默认尚未恢复。',
}
# 端游1级琅纹熔炼值档位；有等级按nCultivateCost倍率折算（当前等级消耗量+1级自身=累计一级数量）；混沌金原表禁止熔炼。
SMELT_POINTS={432340007:5,432340006:17,432340005:28,432340004:28,432340001:48,432340002:48}


@lru_cache(maxsize=1)
def tables():
    rows={}
    for ref in json.loads((basic.ROOT/'langwen_source_inventory.json').read_bytes())['references']:
        if ref['name']not in ('LangWenChartTable','LangWenChartLevelTable','LangWenAttrScaleTable','LangWenAttrCategoryTable'):continue
        raw=(basic.ROOT/ref['file']).read_bytes()
        if hashlib.sha256(raw).hexdigest()!=ref['sha256']:raise ValueError('Langwen advanced resource changed '+ref['name'])
        root=ET.fromstring(re.sub(rb'\[([A-Za-z0-9_]+)\]',rb'\1',raw))
        rows[ref['name']]=[dict(n.attrib)for n in root.iter()if len(set(n.attrib)-{'IsStaticArray','ArrayCount','XlsProp'})>1 and n.tag.startswith('m_')]
    return dict(charts=rows['LangWenChartTable'],levels=rows['LangWenChartLevelTable'],
                scales={int(r['m_nAttribScaleId']):r for r in rows['LangWenAttrScaleTable']},
                categories={int(r['m_nCategoryId']):r for r in rows['LangWenAttrCategoryTable']})


def resonance(slot,entries,qualities):
    resources=basic.catalog();items=resources['items'];groups=resources['groups']
    current=[items[tid]for _,tid in entries if tid]
    if not current:return None
    types={int(groups[int(row['nGroupId'])]['nTypeId'])for row in current}-{3}
    if len(types)>1:return None
    available=Counter(qualities[int(row['nItemId'])]for row in current)
    charts=[]
    for order,row in enumerate(tables()['charts']):
        if int(row['eEquipPos'])!=slot:continue
        required=Counter(int(q.rsplit('_',1)[1])-1 for q in row['eQuality'].split(';'))
        if all(available[q]>=count for q,count in required.items()):
            charts.append((-int(row['nPriority']),order,row))
    if not charts:return None
    chart=min(charts,key=lambda r:r[:2])[2];level=min(int(row['nLevel'])for row in current)
    candidates=[r for r in tables()['levels']if int(r['nChartId'])==int(chart['nChartId'])and int(r['nLevel'])<=level]
    if not candidates:raise ValueError('Missing original Langwen chart level')
    return dict(chart=chart,level=max(candidates,key=lambda r:int(r['nLevel'])))


def sources(progress,qualities):
    """原属性单位；每件装备自身琅纹及其共鸣，五维只交上层转换一次。"""
    value=basic.state(progress);items=basic.catalog()['items'];result=[];defs=definitions()
    for slot,entries in enumerate(value['schemes'][value['selected']]['slots']):
        individual=[]
        for position,tid in entries:
            if not tid:continue
            row=normalize(int(items[tid]['nAttribId']),source_kind='langwen')
            if row['unresolved_nonzero']:raise ValueError('Unresolved original Langwen rune attributes')
            row['source_key']=f'langwen:{slot}:{position}:{tid}';row['source_kind']='langwen';individual.append(row);result.append(row)
        selected=resonance(slot,entries,qualities)
        if selected is None:continue
        level=selected['level'];key='langwen_chart:'+str(slot)+':'+str(level['nId'])
        flat=normalize(int(level['nAttribId']),source_kind='langwen_chart')
        if flat['unresolved_nonzero']:raise ValueError('Unresolved original Langwen chart attributes')
        flat['source_key']=key;flat['source_kind']='langwen_chart';result.append(flat)
        sid=int(level.get('nAttribScaleId',0))
        if not sid:continue
        scale=tables()['scales'][sid];categories=scale['m_nAttribCategoryId'].split(';');factors=scale['m_fScaleFactor'].split(';')
        if len(categories)!=len(factors):raise ValueError('Langwen category/scale count differs')
        for category_id,factor in zip(categories,factors):
            category=tables()['categories'][int(category_id)];coefficient=f32(float(factor))
            row=dict(source_key=key+':scale:'+category_id,source_kind='langwen_chart_scale',primary=[0]*6,fight=[0]*169,
                     explicit_rating=0,explicit_pve_rating=0,unresolved_nonzero=[])
            for i,flag in enumerate(('bLiDao','bGenGu','bYuanQi','bShenFa','bDongCha','bRenJin')):
                if category[flag]=='TRUE':row['primary'][i]=f32(f32(sum(r['primary'][i]for r in individual))*coefficient)
            for enum in filter(None,category.get('eCommonAttr','').split(';')):
                i=int(defs[enum]['Id'])-1
                row['fight'][i]=f32(f32(sum(r['fight'][i]for r in individual))*coefficient)
            if category['bGongLi']=='TRUE':row['explicit_rating']=f32(sum(r['explicit_rating']for r in individual)*coefficient)
            result.append(row)
    return result


def decode_request(inner,actor):return wire.decode_request(int.from_bytes(inner[4:8],'big'),inner,actor)


def _finish(progress,value,slots):
    proposed=copy.deepcopy(progress)
    updated=[[[position,tid]for position,tid in sorted(row.items())]for row in slots]
    value['schemes'][value['selected']]['slots']=updated
    for row,entries in zip(proposed['slots'],updated):row['langwen']=entries
    proposed['langwen']=value;basic.state(proposed)
    return proposed


def quote(role,progress,command,now):
    return _quote(role,progress,command,now)


def quote_offline_candidate(role,progress,command,now):
    """保留已测试候选API；规则获批后与生产quote完全相同。"""
    return quote(role,progress,command,now)


def _quote(role,progress,command,now):
    value=basic.state(progress);resources=basic.catalog();items=resources['items'];groups=resources['groups']
    slots=[dict(rows)for rows in value['schemes'][value['selected']]['slots']]
    inventory=[[int(tid),int(count)]for tid,count in value['bag']]
    bag=Counter({tid:count for tid,count in inventory})
    action=command['action'];consumes=[];money=0;refund=0;grants=[];smelt_points=0
    def inventory_tid(position):
        if type(position)is not int or not 0<=position<len(inventory):raise ValueError('琅纹库存槽位无效')
        return inventory[position][0]
    def player_row(position):
        row=next((r for r in role['inventory']if r['container']==2 and r['position']==position),None)
        if row is None or 'durability'in row or row.get('subtype',0)!=0 or row['template_id']not in items:
            raise ValueError('指定背包位置不是琅纹')
        return row
    def source(position,in_bag):
        if in_bag not in(0,1):raise ValueError('琅纹来源无效')
        if not in_bag:
            tid=inventory_tid(position)
            if bag[tid]<1:raise ValueError('琅纹库存不足')
            return tid,None
        row=player_row(position)
        if row['count']<1:raise ValueError('背包琅纹数量不足')
        return row['template_id'],row
    def charge(costs):
        funded=Counter();seen=set()
        for cost in costs:
            position,count,in_bag=cost['position'],cost['count'],cost['in_bag']
            if type(count)is not int or count<1 or(position,in_bag)in seen:raise ValueError('琅纹材料明细无效')
            seen.add((position,in_bag));tid,row=source(position,in_bag)
            if row is None:
                if bag[tid]<count:raise ValueError('琅纹库存不足')
                bag[tid]-=count
            else:
                if row['count']<count:raise ValueError('背包琅纹数量不足')
                consumes.append(dict(guid=row['guid'],count=count))
            funded[tid]+=count
        return funded
    def target_source(target):
        if not isinstance(target,dict):raise ValueError('琅纹目标无效')
        position,count,in_bag=target.get('position'),target.get('count'),target.get('in_bag')
        if type(count)is not int or not 1<=count<=9999:raise ValueError('琅纹目标数量无效')
        if in_bag not in(0,1):raise ValueError('琅纹来源无效')
        if not in_bag:
            tid=inventory_tid(position);available=bag[tid]
        else:
            row=player_row(position);tid=row['template_id'];available=row['count']
        if available<count:raise ValueError('琅纹库存不足')
        if not any(c['position']==position and c['in_bag']==in_bag and c['count']>=count for c in command['costs']):
            raise ValueError('培养材料未包含指定来源')
        return tid
    def base(row):
        return next(r for r in items.values()if r['nGroupId']==row['nGroupId']and int(r['nLevel'])==1)
    def next_level(row):
        return next((r for r in items.values()if r['nGroupId']==row['nGroupId']and int(r['nLevel'])==int(row['nLevel'])+1),None)
    def add_grant(tid,count,flags=1):
        if type(count)is not int or count<=0:raise ValueError('琅纹返还数量无效')
        for offset in range(0,count,65535):
            grants.append(dict(template_id=tid,count=min(65535,count-offset),flags=flags))
    def fragment_grant(row,count):
        group=groups.get(int(row['nGroupId']))
        frag=group and group.get('nDecomposeBackItemId')
        if not frag:raise ValueError('琅纹分解碎片配置缺失')
        amount=int(row['nCultivateCost'])*count
        add_grant(int(frag),amount)
        return int(frag),amount
    if action=='langwen_operation':
        if len(command['operations'])!=1:raise ValueError('培养与分解每次处理一个目标')
        op=copy.deepcopy(command['operations'][0]);kind,slot,position,tid,src=(op[k]for k in p.OP_FIELDS)
        if kind not in(3,4)or(slot,position)not in resources['sockets']or not slots[slot].get(position):raise ValueError('培养琅纹目标不存在')
        old_id=slots[slot][position];old=items[old_id];target=items.get(tid)
        if target is None or target['nGroupId']!=old['nGroupId']:raise ValueError('琅纹培养不能改变种类')
        if kind==3:
            if src not in(0,old_id)or int(target['nLevel'])!=int(old['nLevel'])+1:raise ValueError('琅纹升级目标无效')
            funded=charge(command['costs'])
            base_id=int(base(old)['nId']);needed=int(target['nCultivateCost'])-int(old['nCultivateCost'])
            if funded!=Counter({base_id:needed}):raise ValueError('升级一级琅纹材料数量不符')
            money=int(target.get('nSuiYinCost',0))-int(old.get('nSuiYinCost',0))
            slots[slot][position]=tid
        else:
            if command['costs']or src!=old_id or target!=base(old):raise ValueError('琅纹分解目标无效')
            slots[slot][position]=0
            fragment_grant(old,1)
            refund+=int(old.get('nSuiYinPayback')or 0)
        op['source_id']=old_id;reply=p.operation_response([op])
    elif action=='langwen_swap':
        target_command=command['target'];old_id=target_source(target_command);old=items[old_id]
        count=target_command['count'];funded=charge(command['costs'])
        base_row=base(old)
        if command['type']==0:
            target=next_level(old)
            if target is None:raise ValueError('背包升级目标无效')
            base_id=int(base_row['nId'])
            if old_id==base_id:
                needed=Counter({old_id:count*int(target['nCultivateCost'])})
            else:
                needed=Counter({old_id:count})+Counter({base_id:count*(int(target['nCultivateCost'])-int(old['nCultivateCost']))})
            if funded!=needed:raise ValueError('背包升级一级琅纹材料数量不符')
            bag[int(target['nId'])]+=count;money=count*(int(target.get('nSuiYinCost',0))-int(old.get('nSuiYinCost',0)))
            reply=wire.swap_response(command['type'],target_command,int(target['nId']),old_id)
        elif command['type']==1:
            if funded!=Counter({old_id:count}):raise ValueError('背包分解目标无效')
            fragment_grant(old,count)
            refund+=count*int(old.get('nSuiYinPayback')or 0)
            reply=wire.swap_response(command['type'],target_command,int(base_row['nId']),old_id)
        else:raise ValueError('未知背包琅纹培养类型')
    elif action=='langwen_smelt':
        if not command['costs']or len(command['costs'])>24:raise ValueError('熔炼数量无效')
        if any(type(c['count'])is not int or not 1<=c['count']<=9999 for c in command['costs']):raise ValueError('熔炼数量无效')
        funded=charge(command['costs'])
        if not funded:raise ValueError('熔炼数量无效')
        for tid,count in funded.items():
            row=items[tid]
            if row.get('bAllowRonglian','TRUE')=='FALSE':raise ValueError('该琅纹不能熔炼')
            frag=int(groups[int(row['nGroupId'])]['nDecomposeBackItemId'])
            rate=SMELT_POINTS.get(frag)
            if rate is None:raise ValueError('琅纹熔炼档位缺失')
            smelt_points+=rate*int(row['nCultivateCost'])*count
            refund+=int(row.get('nSuiYinPayback')or 0)*count
        entries=[dict(kind='item',item_id=g['template_id'],count=g['count'],bind=g.get('flags',1))for g in grants]
        if refund:entries.append(dict(kind='money',money_type=1,count=refund))
        if smelt_points:entries.append(dict(kind='money',money_type=19,count=smelt_points))
        reply=wire.smelt_response(entries=entries)
    elif action=='langwen_batch_decompose':
        targets=command.get('targets')
        if not isinstance(targets,list)or not 1<=len(targets)<=wire.MAX_BATCH_DECOMPOSE:raise ValueError('分解数量无效')
        seen=set();funded=Counter()
        for target in targets:
            if not isinstance(target,dict):raise ValueError('琅纹分解目标无效')
            position,count,in_bag,tid=(target.get(k)for k in('position','count','in_bag','tid'))
            if type(position)is not int or position<0 or type(count)is not int or not 1<=count<=9999 or in_bag not in(0,1) or type(tid)is not int or tid<=0:
                raise ValueError('琅纹分解目标无效')
            if (position,in_bag)in seen:raise ValueError('琅纹分解来源重复')
            seen.add((position,in_bag))
            src_tid,row=source(position,in_bag)
            if src_tid!=tid:raise ValueError('琅纹分解目标与库存不符')
            if row is None:
                if bag[src_tid]<count:raise ValueError('琅纹库存不足')
                bag[src_tid]-=count
            else:
                if row['count']<count:raise ValueError('背包琅纹数量不足')
                consumes.append(dict(guid=row['guid'],count=count))
            funded[src_tid]+=count
        fragments=Counter()
        for tid,count in funded.items():
            row=items[tid]
            group=groups.get(int(row['nGroupId']))
            frag=group and group.get('nDecomposeBackItemId')
            if not frag:raise ValueError('琅纹分解碎片配置缺失')
            fragments[int(frag)]+=int(row['nCultivateCost'])*count
            refund+=int(row.get('nSuiYinPayback')or 0)*count
        for frag,amount in sorted(fragments.items()):add_grant(frag,amount)
        entries=[dict(kind='item',item_id=frag,count=amount,bind=1)for frag,amount in sorted(fragments.items())]
        if refund:entries.append(dict(kind='money',money_type=1,count=refund))
        reply=wire.batch_decompose_response(entries=entries)
    elif action.startswith('langwen_scheme_'):
        schemes=value['schemes'];selected=value['selected'];suffix=action.removeprefix('langwen_scheme_')
        if suffix in('switch','delete','rename'):
            index=command['index']
            if type(index)is not int or not 0<=index<len(schemes):raise ValueError('琅纹方案不存在')
        if suffix in('create','rename'):
            name=command['name'].strip()
            if not name or len(name.encode('utf8'))>31 or '\0'in name:raise ValueError('琅纹方案名称不合法')
        if suffix=='create':
            origin=command['copy_from']
            if len(schemes)>=5 or type(origin)is not int or origin!=-1 and not 0<=origin<len(schemes):raise ValueError('无法创建该琅纹方案')
            copied=copy.deepcopy(schemes[origin]['slots'])if origin!=-1 else[[[pos,0]for pos,_ in row]for row in schemes[selected]['slots']]
            index=len(schemes);schemes.append(dict(name=name,slots=copied))
            reply=wire.scheme_response(action,index=index,name=name)
        elif suffix=='rename':schemes[index]['name']=name;reply=wire.scheme_response(action,index=index,name=name)
        elif suffix=='delete':
            if index==0 or index==selected:raise ValueError('默认或当前琅纹方案不能删除')
            schemes.pop(index)
            if selected>index:value['selected']-=1
            reply=wire.scheme_response(action)
        elif suffix=='switch':
            pool=bag+Counter(tid for row in slots for tid in row.values()if tid)
            desired=[dict(row)for row in schemes[index]['slots']];needed=Counter(tid for row in desired for tid in row.values()if tid)
            if needed-pool:raise ValueError('琅纹库存不足以装备该方案')
            bag=pool-needed;slots=desired;value['selected']=index
            reply=wire.scheme_response(action,index=index)
        else:raise ValueError('未知琅纹方案操作')
    else:raise ValueError('Unsupported advanced Langwen action')
    value['bag']=[[tid,count]for tid,count in sorted(bag.items())if count]
    proposed=_finish(progress,value,slots)
    wallet_grants={}
    if refund:wallet_grants['bound_silver']=refund
    if smelt_points:wallet_grants['langwen_smelt_points']=smelt_points
    return dict(progress=proposed,consumes=consumes,costs={'bound_silver':money}if money else{},
                wallet_grants=wallet_grants,grants=grants,response=reply)


def failure(command,error):
    action=command['action']
    if action=='langwen_operation':return p.operation_response(command['operations'],-120008)
    if action=='langwen_swap':return wire.swap_response(command['type'],command['target'],0,0,-120008)
    if action=='langwen_smelt':return wire.smelt_response(-120008)
    if action=='langwen_batch_decompose':return wire.batch_decompose_response(-120008)
    return wire.scheme_response(action,index=command.get('index',0),ret=-120008)
