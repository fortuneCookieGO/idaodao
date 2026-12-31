"""Strict native book/sheet/material -> potential exchange, with selected GUID costs.

127 original XinFaExchange rows contain exact item/count/value/Xinfa identity,
covering full books (`item_id`/`items`), fragments/pages (`sheet_id`/`sheets`),
and auxiliary exchange materials (`materials`).
"""
import copy
from xinfa_catalog import rows,integer
from xinfa_protocol import bag_update,exchange_response

def _lookup_rule(template_id,xinfa_id,row):
    definitions=[r for r in rows('XinFaExchangeTable') if integer(r,'m_nItemID')==template_id and integer(r,'m_nXinFaID')==xinfa_id]
    if len(definitions)!=1:raise ValueError('该物品不能为此心法兑换潜修值')
    source=definitions[0]
    limit_type=source.get('m_bTupoLimitType')
    if limit_type=='E_ITEM_USE_TUPO_LIMIT_TYPE_BOTH':
        pass
    elif limit_type=='E_ITEM_USE_TUPO_LIMIT_TYPE_ONLY_BEFORE':
        if row.get('awake_level'):raise ValueError('该物品仅限心法突破前用于潜修兑换')
    else:
        raise ValueError('该书的突破前后消耗限制尚未核验')
    unit=integer(source,'m_nItemNum');value=integer(source,'m_nValue')
    if unit<=0 or value<=0:raise ValueError('原兑换成本无效')
    return unit,value

def quote(role,progress,request,wall_now):
    position=request['position'];state=copy.deepcopy(progress);row=state.get('bag',{}).get(str(position))
    if row is None:raise ValueError('请先收藏该心法')
    item_id=request.get('item_id',0);items=request.get('items',[])
    sheet_id=request.get('sheet_id',0);sheets=request.get('sheets',[])
    materials=request.get('materials',[])
    if bool(item_id)!=bool(items):raise ValueError('心法书兑换参数不完整')
    if bool(sheet_id)!=bool(sheets):raise ValueError('心法残页兑换参数不完整')
    if not items and not sheets and not materials:raise ValueError('兑换物品槽位为空')
    inventory=role.get('inventory')
    if type(inventory) is not list:raise ValueError('缺少原背包快照')
    seen_slots=set();consumes=[];totals_by_tid={};primary_tid=item_id or sheet_id
    def consume_group(selected_list,expected_tid):
        nonlocal primary_tid
        for selected in selected_list:
            # Native Xinfa table chooser enumerates ordinary inventory0..763.
            slot=selected['position'];count=selected['count']
            if type(slot) is not int or not 0<=slot<764 or type(count) is not int or not 1<=count<=65535:
                raise ValueError('兑换数量/位置无效')
            if slot in seen_slots:raise ValueError('兑换物品槽位为空或重复')
            seen_slots.add(slot)
            found=[item for item in inventory if item.get('container')==2 and item.get('position')==slot]
            if len(found)!=1:raise ValueError('指定的心法材料不在普通背包')
            item=found[0]
            tid=item['template_id']
            if expected_tid is not None and tid!=expected_tid:raise ValueError('指定的心法材料不匹配或不足')
            if item.get('subtype')!=0 or item.get('count',0)<count:raise ValueError('指定的心法材料不匹配或不足')
            consumes.append({'guid':item['guid'],'count':count})
            totals_by_tid[tid]=totals_by_tid.get(tid,0)+count
            if not primary_tid:primary_tid=tid
    if items:consume_group(items,item_id)
    if sheets:consume_group(sheets,sheet_id)
    if materials:consume_group(materials,None)
    added=0;total_items=0
    for tid,total in totals_by_tid.items():
        unit,value=_lookup_rule(tid,row['id'],row)
        if total%unit:raise ValueError('心法材料数量未达到原兑换倍数')
        added+=total//unit*value;total_items+=total
    old=row.get('peiyang_value',0)
    if type(old) is not int or not 0<=old<=2**31-1 or old+added>2**31-1:raise ValueError('潜修值超出原生范围')
    row['peiyang_value']=old+added
    return dict(progress=state,costs={},materials=[],consumes=consumes,grants=[],skills=[],
        notifications=[bag_update(position,row,0)],response=exchange_response(position,added),
        source={'template_id':primary_tid,'items':total_items,'value':added})
