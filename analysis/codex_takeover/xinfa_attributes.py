"""Pure normalized Xinfa attribute sources, with auditable slot weights.

Additional IDs refer to EquipAdditionalTable, never SkillData.
Old completed-stage AddAttrIDs replace history-node contributions; only the
current topology's active nodes remain separate. Collection is applied once.
"""
import json
from pathlib import Path
from functools import lru_cache
from decimal import Decimal
import xinfa_catalog as catalog
from xinfa_nodes import attributes_for_row
from jingmai_catalog import node_tables

ROOT=Path(__file__).resolve().parent/'static'
@lru_cache(None)
def globals_row():
    tables=json.loads((ROOT/'jingmai/resource_tables.json').read_text('utf-8'))
    table=next(t for t in tables if t['source']['name'].endswith('AcupointGlobalTable'))
    return next(e['attributes'] for e in table['rows'] if 'm_fMajorAttrRate' in e['attributes'])
@lru_cache(None)
def additional_rows():
    rows=json.loads((ROOT/'xinfa/additional_attribute_rows.json').read_text('utf-8'))
    result={r['id']:r for r in rows}
    if len(result)!=len(rows):raise ValueError('重复原始额外属性ID')
    return result
def slot_weights(jingmai_progress,xinfa_progress=None):
    # 与客户端槽位效率函数 0xd16830 / 0xd16e20 一致：
    # Global基础(m_fMajorAttrRate / m_fAssis1..4AttrRate) + 已激活穴位的 m_fXinFaAssis1..4AttrRate 累加 + slot_growth/100。
    # 注意：客户端累加的是 m_fXinFaAssis*（心法槽效率加成），不是 m_fAssis*（基础槽位比率）。
    source=globals_row()
    rates=[Decimal(source['m_fMajorAttrRate'])]+[Decimal(source[f'm_fAssis{i}AttrRate']) for i in range(1,5)]
    if jingmai_progress is not None:
        levels,topology=node_tables()
        for node in jingmai_progress.get('nodes',[]):
            place=topology.get((node['channel'],node['position']))
            if place is None:raise ValueError('未知经脉倍率节点')
            value=levels.get((int(place['m_nAcupointGroup']),node['level']))
            if value is None:raise ValueError('未知经脉倍率等级')
            for slot in range(1,5):rates[slot]+=Decimal(value.get(f'm_fXinFaAssis{slot}AttrRate') or '0')
    # 若已有客户端实测基础校准值（来自运行时原表与激活穴位列表），优先用其保证服务端与客户端完全一致。
    try:
        from xinfa_slot_growth import _runtime_base_overrides
        ov=_runtime_base_overrides()
        if ov is not None:
            rates=[Decimal(v)/Decimal(100) for v in ov]
    except Exception:
        pass
    if xinfa_progress and xinfa_progress.get('slot_growth'):
        from xinfa_slot_growth import MAX_EFFICIENCY,slot_growths
        growths=slot_growths(xinfa_progress)
        for slot,g in enumerate(growths):
            if slot==0:
                continue
            rates[slot]=min(Decimal(MAX_EFFICIENCY[slot])/Decimal(100),rates[slot]+Decimal(g)/Decimal(100))
    return [str(rate) for rate in rates]
@lru_cache(None)
def _channel_rows_by_topo():
    tables=json.loads((ROOT/'jingmai/resource_tables.json').read_text('utf-8'))
    channel=next(t for t in tables if t['source']['name'].endswith('AcupointChannelTable'))
    out={}
    for e in channel['rows']:
        r=e['attributes']
        if 'm_nChannelID' not in r:continue
        out.setdefault(int(r['m_nChannelID']),[]).append(r)
    return out
@lru_cache(None)
def _node_max_levels():
    levels,_=node_tables();byg={}
    for (g,l) in levels:byg.setdefault(g,[]).append(l)
    return {g:max(ls) for g,ls in byg.items()}
@lru_cache(None)
def xinfa2_base_spec(xinfa2_id):
    """V2 (誊心/无象衍心) book base attribute bundle matching its client tooltip.

    Tooltip main attribute line = XinFa2UpgradeTable.m_nAddAttrID + source xinfa
    TuPo cycles>=1 m_nAttrID + last topology max-level node attributes. Example
    2006 (镇派·裂宇流星): 15.30% + 30.92% + 12.80% = 59.02% crit.
    """
    ups=[r for r in catalog.rows('XinFa2UpgradeTable') if catalog.integer(r,'m_nXinfa2ID')==xinfa2_id]
    if len(ups)!=1:raise ValueError('新心法升级定义缺失或不唯一')
    u=ups[0];xid=catalog.integer(u,'m_nXinfaID')
    tupo=sorted([r for r in catalog.rows('XinFaTuPoTable') if catalog.integer(r,'m_nID')==xid],
                key=lambda r:catalog.integer(r,'m_nCycle'))
    ar=additional_rows();attr_ids=[];seen=set()
    for aid in [catalog.integer(u,'m_nAddAttrID')]+[catalog.integer(r,'m_nAttrID') for r in tupo if catalog.integer(r,'m_nCycle')>=1]:
        if aid and aid not in seen and aid in ar:seen.add(aid);attr_ids.append(aid)
    node_attrs={}
    if tupo:
        last=tupo[-1];tid=catalog.integer(last,'m_nTopologyID')
        levels,_=node_tables();maxl=_node_max_levels()
        for place in _channel_rows_by_topo().get(tid,[]):
            g=int(place['m_nAcupointGroup']);ml=maxl.get(g)
            if ml is None:continue
            row=levels.get((g,ml),{})
            for k,v in row.items():
                if not k.startswith(('m_n','m_f')):continue
                try:num=float(v or 0)
                except (TypeError,ValueError):continue
                node_attrs[k]=node_attrs.get(k,0.0)+num
    return {'attr_ids':attr_ids,'node_attributes':node_attrs,'source_xinfa_id':xid}

def sources(progress,jingmai_progress):
    effects=catalog.effect_ids(progress);weights=slot_weights(jingmai_progress,progress)
    result=[]
    for aid in effects['collection']:result.append({'source':'collection','attr_id':aid,'weight':'1'})
    page=str(progress.get('page',0))
    v2_attached=progress.get('pages_new',{}).get(page,{})
    for slot,ids in effects['equipped'].items():
        vkey=str(slot)
        if vkey in v2_attached:
            row=progress.get('new_bag',{}).get(str(v2_attached[vkey]))
            if row:
                spec=xinfa2_base_spec(row['id']);base_set=set(spec['attr_ids']);seen_rem=set()
                for aid in ids:
                    if aid in base_set or aid in seen_rem:continue
                    seen_rem.add(aid);result.append({'source':'equipped','slot':int(slot),'attr_id':aid,'weight':weights[int(slot)]})
                if spec['attr_ids'] or any(spec['node_attributes'].values()):
                    result.append({'source':'xinfa2_base','slot':int(slot),'attr_ids':list(spec['attr_ids']),
                                   'node_attributes':dict(spec['node_attributes']),'weight':weights[int(slot)]})
                continue
        for aid in ids:result.append({'source':'equipped','slot':int(slot),'attr_id':aid,'weight':weights[int(slot)]})
    old_attached=progress.get('pages',{}).get(page,{})
    old_positions={str(pos) for pos in old_attached.values()}
    for slot,pos in old_attached.items():
        row=progress.get('bag',{}).get(str(pos))
        if not row:continue
        node_values=attributes_for_row(row)
        if node_values:result.append({'source':'current_nodes','slot':int(slot),'raw_attributes':node_values,'weight':weights[int(slot)]})
        from xinfa_potential import common_attributes,primary_attributes
        primary=primary_attributes(row)
        if any(primary):result.append({'source':'cultivated_primary','slot':int(slot),'primary':list(primary),'weight':weights[int(slot)]})
        # 522/523/525/526 潜修给的是多属性分组里的通用属性，不是五维数组。
        common=[(name,value) for name,value in common_attributes(row) if value]
        if common:result.append({'source':'cultivated_common','slot':int(slot),'common':common,'weight':weights[int(slot)]})
    for slot,pos in v2_attached.items():
        v2_row=progress.get('new_bag',{}).get(str(pos))
        if not v2_row:continue
        src_pos=v2_row.get('source_position')
        if src_pos is not None and str(src_pos) in old_positions:continue
        src_row=catalog.v2_source_row(progress,v2_row)
        if not src_row:continue
        from xinfa_potential import common_attributes,primary_attributes
        primary=primary_attributes(src_row)
        if any(primary):result.append({'source':'cultivated_primary','slot':int(slot),'primary':list(primary),'weight':weights[int(slot)]})
        common=[(name,value) for name,value in common_attributes(src_row) if value]
        if common:result.append({'source':'cultivated_common','slot':int(slot),'common':common,'weight':weights[int(slot)]})
    return {'slot_weights':weights,'sources':result}
def attributes(progress,jingmai_progress):
    """Primary-only normalized values for parent common composition.

    Other additional-row fields must use the common original reflection map.
    This function is intentionally not a substitute for secondary derivation.
    """
    plan=sources(progress,jingmai_progress);total=[Decimal(0)]*8;raw={}
    names=('Lidao','Gengu','Qijin','Shenfa','Dongcha','Renjin','Gongli','Jianxin')
    for source in plan['sources']:
        weight=Decimal(source['weight'])
        if 'attr_id' in source:
            row=additional_rows().get(source['attr_id'])
            if row is None:raise ValueError('原额外属性ID缺失')
            for i,name in enumerate(names):total[i]+=Decimal(row['primary'].get(name,0))*weight
        elif 'attr_ids' in source:
            from additional_attributes import normalize_additional_bundle
            b=normalize_additional_bundle(source['attr_ids'],source.get('node_attributes'),scale=1)
            fields=b['fields']
            for i,nm in enumerate(('nLidao','nGengu','nYuanqi','nShenfa','nDongcha','nRenjin')):total[i]+=Decimal(str(fields[nm]))*weight
        elif 'primary' in source:
            for i,value in enumerate(source['primary']):total[i]+=Decimal(value)*weight
        elif 'raw_attributes' in source:
            for key,value in source['raw_attributes'].items():raw[key]=raw.get(key,Decimal(0))+Decimal(value)*weight
        # cultivated_common 是通用属性(169 槽)，不属于本函数的主属性汇总。
    for i,name in enumerate(names):total[i]+=raw.pop('m_n'+name,Decimal(0))
    return {'primary':[str(v) for v in total],'raw_attributes':{k:str(v) for k,v in raw.items()},'source_plan':plan}
