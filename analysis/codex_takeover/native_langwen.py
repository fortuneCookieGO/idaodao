"""琅纹已恢复的开孔、镶嵌、卸下与替换计划。

沿用longzhu共享槽；langwen字段保存管理库存和方案，Cultivation拥有
扣材料及落盘。升级、分解、熔炼和方案操作由langwen_advanced处理。
"""
import copy,hashlib,json,re
from collections import Counter
from functools import lru_cache
from pathlib import Path
import xml.etree.ElementTree as ET
import langwen_protocol as p

ROOT=Path(__file__).resolve().parent/'static/equipment_growth'
REQUESTS=p.REQUESTS
OFFLINE_POLICY={
    'managed_inventory':'保存未装配数量；普通背包琅纹首次镶入后转为系统持有，卸下保留于琅纹库存。',
    'binding':'管理库存原消息无绑定字段；转入后不生成可交易的普通背包物品。',
    'native_verification':'已验证消息结构；管理库存数量语义仍需本版本客户端核验。',
}


@lru_cache(maxsize=1)
def catalog():
    inventory=json.loads((ROOT/'langwen_source_inventory.json').read_bytes())
    rows={}
    for ref in inventory['references']:
        if ref['name']not in ('WenLuTable','LangWenCultivateTable','LangWenGroupTable'):continue
        raw=(ROOT/ref['file']).read_bytes()
        if hashlib.sha256(raw).hexdigest()!=ref['sha256']:raise ValueError('Langwen source changed '+ref['name'])
        root=ET.fromstring(re.sub(rb'\[([A-Za-z0-9_]+)\]',rb'\1',raw))
        rows[ref['name']]=[dict(n.attrib)for n in root.iter()if len(set(n.attrib)-{'IsStaticArray','ArrayCount','XlsProp'})>1 and n.tag.startswith('m_')]
    return dict(sockets={(int(r['eEquipPos']),int(r['nWenLuPos'])):r for r in rows['WenLuTable']},
                items={int(r['nId']):r for r in rows['LangWenCultivateTable']},
                groups={int(r['nGroupId']):r for r in rows['LangWenGroupTable']})


def state(progress):
    active=[copy.deepcopy(row.get('langwen',[]))for row in progress['slots']]
    current=progress.get('langwen')
    if current is None:return dict(bag=[],schemes=[dict(name='方案一',slots=active)],selected=0)
    if type(current)is not dict or set(current)!={'bag','schemes','selected'}:raise ValueError('Invalid saved Langwen state')
    value=copy.deepcopy(current)
    p.data(value['bag'],value['schemes'],value['selected'])
    selected=value['selected'];schemes=value['schemes']
    if type(selected)is not int or not 0<=selected<len(schemes):raise ValueError('Invalid selected Langwen scheme')
    if schemes[selected]['slots']!=active:raise ValueError('Langwen active scheme differs from shared slots')
    items=catalog()['items'];seen=set()
    for tid,count in value['bag']:
        if type(tid)is not int or tid not in items or tid in seen or type(count)is not int or not 1<=count<2**31:
            raise ValueError('Invalid saved Langwen inventory')
        seen.add(tid)
    for scheme in schemes:
        if len(scheme['slots'])!=13:raise ValueError('Langwen scheme requires13 slots')
        for slot,rows in enumerate(scheme['slots']):
            positions=set()
            for position,tid in rows:
                if (slot,position)not in catalog()['sockets']or position in positions or tid and tid not in items:
                    raise ValueError('Invalid saved Langwen socket')
                positions.add(position)
    return value


def initial(actor,progress):
    value=state(progress)
    return [p.data(value['bag'],value['schemes'],value['selected'])]


@lru_cache(maxsize=1)
def initial_open_sockets():
    """All original Langwen sockets opened for a new character."""
    sockets=sorted(catalog()['sockets'])
    if sockets!=[(slot,position)for slot in range(13)for position in range(5)]:
        raise ValueError('Original Langwen socket layout differs')
    return tuple(sockets)


def preset_open(progress):
    """纯函数：为新建存档补齐全部已开启空孔；保留既有镶嵌、库存与选中方案。"""
    value=state(progress)
    positions=tuple(sorted({position for _,position in initial_open_sockets()}))
    def padded(row):
        merged={position:tid for position,tid in row}
        if len(merged)!=len(row):raise ValueError('Duplicate saved Langwen socket')
        for position in positions:merged.setdefault(position,0)
        return [[position,merged[position]]for position in sorted(merged)]
    for scheme in value['schemes']:
        if len(scheme['slots'])!=13:raise ValueError('Langwen scheme requires13 slots')
        scheme['slots']=[padded(row)for row in scheme['slots']]
    proposed=copy.deepcopy(progress)
    for slot_row,row in zip(proposed['slots'],value['schemes'][value['selected']]['slots']):
        slot_row['langwen']=copy.deepcopy(row)
    proposed['langwen']=value
    state(proposed)
    return proposed


def decode_request(inner,actor):return p.decode_request(int.from_bytes(inner[4:8],'big'),inner,actor)


def failure(command,error):
    if command['action']=='langwen_unlock':return p.unlock_response(command['slot'],command['position'],-120008)
    if command['action']=='langwen_operation':return p.operation_response(command['operations'],-120008)
    return []


def quote(role,progress,command,now):
    value=state(progress);proposed=copy.deepcopy(progress)
    if command['action']=='langwen_info':return dict(progress=proposed,response=initial(role['actor_id'],progress))
    resources=catalog();slots=[dict(rows)for rows in value['schemes'][value['selected']]['slots']]
    def socket(slot,position):
        row=resources['sockets'].get((slot,position))
        if row is None:raise ValueError('琅纹孔位置不存在')
        if role['level']<int(row['nUnlockLevel']):raise ValueError('未达到琅纹开放等级')
        return row
    if command['action']=='langwen_unlock':
        slot=command['slot'];position=command['position'];socket(slot,position)
        if position in slots[slot]:return dict(progress=proposed,response=p.unlock_response(slot,position))
        slots[slot][position]=0
        reply=p.unlock_response(slot,position);consumes=[];bag=dict(value['bag'])
    elif command['action']=='langwen_operation':
        operations=command['operations']
        if not operations:raise ValueError('琅纹操作为空')
        before=Counter(tid for row in slots for tid in row.values()if tid)
        for operation in operations:
            kind,slot,position,tid,source=(operation[k]for k in p.OP_FIELDS)
            row=socket(slot,position)
            if position not in slots[slot]:raise ValueError('琅纹孔尚未开启')
            if source!=0:raise ValueError('此琅纹来源字段尚未恢复')
            old=slots[slot][position]
            if kind==1:
                if not old or tid not in(0,old):raise ValueError('卸下的琅纹已变化')
                slots[slot][position]=0
            elif kind in (0,2):
                if (kind==0 and old)or(kind==2 and not old):raise ValueError('琅纹孔状态已变化')
                item=resources['items'].get(tid)
                if item is None:raise ValueError('琅纹资源不存在')
                group=resources['groups'][int(item['nGroupId'])]
                if str(group['nTypeId'])not in row['nAllowLangwenTypeId'].split(';'):raise ValueError('此孔不能镶嵌该类型琅纹')
                slots[slot][position]=tid
            else:raise ValueError('此琅纹升级或分解规则尚未恢复')
        after=Counter(tid for row in slots for tid in row.values()if tid)
        required=after-before;returned=before-after;funded=Counter();consumes=[];bag=dict(value['bag']);seen=set()
        for cost in command['costs']:
            position,count,in_bag=cost['position'],cost['count'],cost['in_bag']
            if count<=0 or in_bag not in(0,1)or(position,in_bag)in seen:raise ValueError('琅纹材料明细无效')
            seen.add((position,in_bag))
            if in_bag:
                item=next((r for r in role['inventory']if r['container']==2 and r['position']==position),None)
                if item is None or 'durability'in item or item.get('subtype',0)!=0 or item['count']<count:
                    raise ValueError('背包琅纹材料不存在或数量不足')
                tid=item['template_id'];consumes.append(dict(guid=item['guid'],count=count))
            else:
                # 客户端在管理库存(0x8AC2)里按槽位索引引用琅纹，模板id在operation行；
                # position是0-based库存槽位，不是模板id(原实现误当id导致永远查不到)。
                if type(position)is not int or not 0<=position<len(value['bag']):
                    raise ValueError('琅纹库存槽位无效')
                tid=value['bag'][position][0]
                if bag.get(tid,0)<count:raise ValueError('琅纹库存数量不足')
                bag[tid]-=count
            if tid not in resources['items']:raise ValueError('材料不是琅纹')
            funded[tid]+=count
        if funded!=required:raise ValueError('琅纹材料与镶嵌变更不一致')
        for tid,count in returned.items():bag[tid]=bag.get(tid,0)+count
        reply=p.operation_response(operations)
    else:raise ValueError('Unsupported Langwen action')
    updated=[[[position,tid]for position,tid in sorted(row.items())]for row in slots]
    value['bag']=[[tid,count]for tid,count in sorted(bag.items())if count]
    value['schemes'][value['selected']]['slots']=updated
    for row,entries in zip(proposed['slots'],updated):row['langwen']=entries
    proposed['langwen']=value;state(proposed)
    return dict(progress=proposed,consumes=consumes,response=reply)


def base_attribute_ids(progress):
    """已镶琅纹自身属性；共鸣由单独的原图谱规则负责。"""
    value=state(progress);items=catalog()['items']
    return [int(items[tid]['nAttribId'])for row in value['schemes'][value['selected']]['slots']for _,tid in row if tid]
