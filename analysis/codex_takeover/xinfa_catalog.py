"""Original TableBin-backed Xinfa costs and effects; no runtime or save access.

Native evidence: 1F63FC0 next-level cost minus WITHIN-LEVEL saved exp;
1F640B0 loops1..target and sums each original level cost;1F64325..3C
subtracts the current-level cumulative sum and current within-level exp.
1F64350 checks requested experience against Category1+0x215 xiuwei;
that is the same field the ordinary D39 sync updates, not a second currency.
1F6B720 stage cap=(cycle+3)*10; 3048E30 Yanxi item and wallet costs.
"""
import json,struct
from pathlib import Path
from functools import lru_cache

ROOT=Path(__file__).resolve().parent/'static/xinfa'
@lru_cache(None)
def tables():return json.loads((ROOT/'catalog.json').read_text(encoding='utf-8'))['tables']
def rows(name):return tables()[name]['rows']
def integer(row,key,default=0):return int(row.get(key,default))
def array(row,key):return [int(x['v']) for x in row.get(key+'Array',[])]
def f32(value):return struct.unpack('<f',struct.pack('<f',float(value)))[0]
def definition(sid):
    found=[r for r in rows('XinFaTable') if integer(r,'m_nID')==sid]
    if len(found)!=1:raise ValueError('未知心法')
    return found[0]
def cycle_row(sid,cycle):
    found=[r for r in rows('XinFaTuPoTable') if integer(r,'m_nID')==sid and integer(r,'m_nCycle')==cycle]
    if len(found)!=1:raise ValueError('没有该心法突破层数')
    return found[0]
def threshold(sid,level):
    """Legacy API name: cost to enter this level, NOT a cumulative threshold."""
    if level==0:return 0
    found=[r for r in rows('XinFaLevelTable') if integer(r,'m_nLevel')==level]
    if len(found)!=1:raise ValueError('心法等级超过原表范围')
    rate=f32(definition(sid)['m_fUpgradeRate'])
    # Native cvtdq2ps / mulss / cvttss2si, not Python double multiplication.
    return int(f32(f32(integer(found[0],'m_nExp'))*rate))
def old_cap(row):return min(integer(definition(row['id']),'m_nMaxLevel'),(row.get('cycle',0)+3)*10)

def cumulative_cost(sid,level):
    """Native1F640B0: sum individually float32-scaled per-level costs."""
    if type(level) is not int or level<0:raise ValueError('心法目标等级无效')
    return sum(threshold(sid,n) for n in range(1,level+1))

def remaining_to_cap(row):
    sid=row['id'];level=row.get('level',0);exp=row.get('exp',0);cap=old_cap(row)
    if type(level) is not int or not 0<=level<=cap or type(exp) is not int or exp<0:
        raise ValueError('心法本级等级或经验无效')
    if level==cap:
        if exp:raise ValueError('已到本层上限但仍有本级经验，拒绝覆盖')
        return 0
    if exp>=threshold(sid,level+1):raise ValueError('心法本级经验超过下一等级费用')
    return cumulative_cost(sid,cap)-cumulative_cost(sid,level)-exp
def cultivation_limits(sid,cycle):
    """TuPo five-axis values are Peiyang level caps, NOT flat primary stats.

    302A160 ->3021900 ->302A0D0 reads parsed TuPo+28..2D as u8;
    UI labels mLiMaxLevel/mQiMaxLevel prove the distinction.
    """
    source=cycle_row(sid,cycle)
    return [integer(source,'m_n'+key) for key in ('Lidao','Gengu','Qijin','Shenfa','Dongcha','Renjin','Gongli','Jianxin')]

# static/attr_qxt_enum_registration.txt enumerates QianXiuAttrsType: ordinal0..7
# are the PrimeAttr enum and match the wire primary slot order. The four new
# books (522/523/525/526) keep their five axis ranks in primary_levels/exp[0..4]
# and additionally mirror them onto the wire attr_positions array.
QIANXIU_PRIME={name:slot for slot,name in enumerate(('LIDAO','GENGU','YUANQI','SHENFA','DONGCHA','RENJIN','GONGLI','JIANXIN'))}
def potential_row(sid,awake_level):
    """New multi-attribute-group potential row; None for legacy five-axis books."""
    found=[r for r in rows('XinFaAwakePeiyangNewTable')
           if integer(r,'m_nXinFaID')==sid and integer(r,'m_nAwakeLevel')==awake_level]
    if len(found)>1:raise ValueError('新版潜修配置不唯一')
    return found[0] if found else None
def potential_groups(sid,awake_level):
    """Five QianXiuAttrsType groups with their per-rank values, or None."""
    source=potential_row(sid,awake_level)
    if source is None:return None
    result=[]
    for axis in range(5):
        names=[entry['v'] for entry in source.get(f'm_eQianXiuAttrTypeGroup{axis}Array',[])]
        values=[f32(float(entry['v'])) for entry in source.get(f'm_fQianXiuAttrValueNum{axis}Array',[])]
        if not names or len(names)!=len(values):raise ValueError('新版潜修属性分组无效')
        result.append(list(zip(names,values)))
    return result
def potential_limits(sid,cycle):
    """XinFaAwakePeiyangLevelLimitNewTable rank caps of the five positions."""
    found=[r for r in rows('XinFaAwakePeiyangLevelLimitNewTable')
           if integer(r,'m_nID')==sid and integer(r,'m_nCycle')==cycle]
    if len(found)!=1:raise ValueError('没有该心法新版潜修层数上限')
    return [integer(found[0],f'm_nPos{axis}') for axis in range(5)]
def potential_rank_exp(axis,level):
    """XinFaAwakePeiyangExpNewTable cost of one position's next rank."""
    found=[r for r in rows('XinFaAwakePeiyangExpNewTable')
           if integer(r,'m_nPos')==axis and integer(r,'m_nXinfaLevel')==level]
    if len(found)!=1:raise ValueError('新版潜修费用不存在或不唯一')
    return integer(found[0],'m_nExp')
def potential_positions(row):
    """old_row attr_positions: the five iPos/iLevel/iExp rows of the new books.

    Decoder3983510 reads at most five 12-byte rows and printer39830B0 names
    their fields iPos/iLevel/iExp. Legacy books leave this array empty and
    send the same five ranks inside primary_levels/primary_exp.
    """
    if potential_row(row['id'],row.get('awake_level',0)) is None:return []
    ranks,partial=row.get('primary_levels',[0]*8),row.get('primary_exp',[0]*8)
    if len(ranks)!=8 or len(partial)!=8:raise ValueError('心法潜修等级/经验数组无效')
    return [{'position':axis,'level':ranks[axis],'exp':partial[axis]} for axis in range(5)]
def potential_contributions(row):
    """(primary[8], [(QianXiuAttrsType, value)]) of the new groups at saved ranks."""
    groups=potential_groups(row['id'],row.get('awake_level',0))
    if groups is None:return None
    ranks,partial=row.get('primary_levels',[0]*8),row.get('primary_exp',[0]*8)
    if len(ranks)!=8 or len(partial)!=8 or any(ranks[5:]) or any(partial[5:]):
        raise ValueError('新版潜修只使用前五项属性位置')
    primary=[0]*8;common={}
    for axis,group in enumerate(groups):
        rank=ranks[axis]
        if type(rank) is not int or rank<0:raise ValueError('心法潜修等级数组无效')
        for name,per_rank in group:
            value=per_rank*rank
            if not value:continue
            if name.startswith('ESU_QXT_PRIME_ATTR_'):
                slot=QIANXIU_PRIME.get(name[len('ESU_QXT_PRIME_ATTR_'):])
                if slot is None:raise ValueError('未核验的新版潜修主属性 '+name)
                primary[slot]=f32(primary[slot]+value)
            elif name.startswith('ESU_QXT_ATTR_'):
                common[name]=common.get(name,0)+value
            else:raise ValueError('未核验的新版潜修属性类型 '+name)
    return primary,[(name,f32(value)) for name,value in sorted(common.items())]
def old_upgrade(row,amount):
    if type(amount) is not int or amount<=0:raise ValueError('心法修为投入须为正整数')
    sid=row['id'];level=row.get('level',0);cap=old_cap(row);remaining=remaining_to_cap(row)
    if not remaining:raise ValueError('心法已到当前突破层数等级上限')
    if amount>remaining:raise ValueError('投入经验超过当前层数上限')
    exp=row.get('exp',0)+amount
    while level<cap and exp>=threshold(sid,level+1):
        exp-=threshold(sid,level+1);level+=1
    new=dict(row,level=level,exp=exp)
    return new

def use_reset_credit(progress,amount):
    balance=progress.get('reset_xiuwei',0)
    if type(balance) is not int or not 0<=balance<2**64:
        raise ValueError('心法返还修为余额无效')
    used=min(balance,amount)
    if used:progress['reset_xiuwei']=balance-used
    return used

def awakening_row(sid, *, cycle=None, level=None):
    matches = [entry for entry in rows('XinFaAwakeTable') if integer(entry,'m_nXinFaID') == sid
               and (cycle is None or integer(entry,'m_nCycle') == cycle)
               and (level is None or integer(entry,'m_nAwakeLevel') == level)]
    if len(matches)>1:raise ValueError('心法觉醒原配置不唯一')
    return matches[0] if matches else None

def awakening_materials(source):
    ids=array(source,'m_nAwakeItemID');counts=array(source,'m_nAwakeItemNum')
    if not ids or len(ids)!=len(counts) or any(t<=0 or n<=0 for t,n in zip(ids,counts)):
        raise ValueError('心法觉醒材料原配置无效')
    return [{'template_id':t,'count':n} for t,n in zip(ids,counts)]

def old_breakthrough(row):
    """Current GFX3030900 ->30356F0 requirements, not retired Lua65020.

    Current UI gates on full native topology and the next TuPo record, NOT
    row.level/row.exp. Legacy459D remains supported independently.
    """
    sid=row['id'];cycle=row.get('cycle',0)
    if type(cycle) is not int or cycle<0:raise ValueError('心法突破层数无效')
    awake_level=row.get('awake_level',0)
    # Each TuPo AttrID is the complete preceding topology's snapshot (original
    # rows1201/1202 exactly match all full1010/1011 node attributes). Requiring
    # a completed topology prevents granting unpaid node stats at a stage jump.
    from xinfa_nodes import full_current_topology
    if not full_current_topology(row):raise ValueError('须先完成本层全部心法穴位')
    cycle_row(sid,cycle+1)
    going=awakening_row(sid,cycle=cycle+1)
    if row.get('is_awake',0):
        # 30353B0 checks the awakening topology and 3035580 checks its materials
        # at completion. 301CB52 recognizes +1 cycle and is_awake 1 -> 0.
        if going is None or integer(going,'m_nAwakeLevel')!=awake_level+1:
            raise ValueError('已开启的心法觉醒层数无效')
        if integer(going,'m_nPeiYangPercent')!=1000:
            raise ValueError('该心法觉醒重算潜修的倍率尚未核验')
        from xinfa_potential import total_standard_potential
        new=dict(row,cycle=cycle+1,is_awake=0,awake_level=awake_level+1,active=[],
                 primary=[0]*8,primary_levels=[0]*8,primary_exp=[0]*8,
                 peiyang_value=total_standard_potential(row))
        return new,awakening_materials(going)
    unlocked=awakening_row(sid,level=awake_level+1)
    if unlocked is not None and integer(unlocked,'m_nCycle')<=cycle:
        raise ValueError('此旧记录已越过觉醒入口，需先重置心法')
    if going:
        # 303590A..3035A10: before entering the awakening stage the current
        # native skill list must include the highest learned stage skills.
        from xinfa_skills import metadata
        by_family={};known=metadata()
        for skill in rows('XinFaSkillTable'):
            if integer(skill,'m_nXinFaID')!=sid or integer(skill,'m_nXinFaCycle')>cycle or integer(skill,'m_nAwakeLevel')>awake_level:continue
            skill_id=integer(skill,'m_nSkillID');entry=known.get(skill_id)
            if entry is None:raise ValueError('觉醒前置技能身份尚未核验')
            previous=by_family.get(entry.group_id)
            if previous is None or known[previous].level<entry.level:by_family[entry.group_id]=skill_id
        required=set(by_family.values())
        need=integer(going,'m_nNeedSkillId')
        if need:required.add(need)
        if not required.issubset(set(row.get('skills',[]))):raise ValueError('进入觉醒阶段前须先学满当前心法技能')
        return dict(row,is_awake=1,active=[]),[]
    return dict(row,cycle=cycle+1,active=[]),[]
def yanxi_rows(sid,cycle):
    result={integer(r,'m_nAcupointIdx'):r for r in rows('XinFa2YanxiTable') if integer(r,'m_nXinfa2ID')==sid and integer(r,'m_nCycle')==cycle}
    if not result:raise ValueError('没有该新心法研习层数')
    return result
def yanxi_quote(row,node):
    if type(node) is not int:raise ValueError('研习节点编号无效')
    options=yanxi_rows(row['id'],row.get('cycle',0));source=options.get(node)
    if source is None:raise ValueError('研习节点不存在')
    bitmap=list(row.get('bitmap',[]))
    if len(bitmap)>40 or any(x not in (0,1) for x in bitmap):raise ValueError('研习激活数据无效')
    if node<len(bitmap) and bitmap[node]:raise ValueError('研习节点已激活')
    ids=array(source,'m_nCostItemID');counts=array(source,'m_nCostItemNum')
    if len(ids)!=len(counts) or any(t<=0 or c<=0 for t,c in zip(ids,counts)):raise ValueError('原研习材料表无效')
    money_type=integer(source,'m_nMoneyType');money=integer(source,'m_nMoneyNum')
    if money_type not in (0,1) or money<0:raise ValueError('未核验的研习货币类型')
    bitmap.extend([0]*(max(options)+1-len(bitmap)));bitmap[node]=1
    costs={} if not money else {('silver' if money_type==0 else 'silver_or_bound_silver'):money}
    return dict(row,bitmap=bitmap),costs,[{'template_id':t,'count':c} for t,c in zip(ids,counts)],integer(source,'m_nAddAttrID')
def yanxi_breakthrough(row):
    options=yanxi_rows(row['id'],row.get('cycle',0));bitmap=row.get('bitmap',[])
    if any(i>=len(bitmap) or bitmap[i]!=1 for i in options):raise ValueError('须先完成本层全部研习节点')
    nxt=yanxi_rows(row['id'],row.get('cycle',0)+1)
    return dict(row,cycle=row.get('cycle',0)+1,bitmap=[0]*(max(nxt)+1))
def v2_source_row(progress,v2_row):
    """Resolve the underlying old-bag source heart for a V2 (誊心/无象衍心) row."""
    if not isinstance(v2_row,dict):return None
    bag=progress.get('bag',{})
    src_id=v2_row.get('source_id')
    src_pos=v2_row.get('source_position')
    if src_pos is not None:
        row=bag.get(str(src_pos))
        if row is not None and (not src_id or row.get('id')==src_id):
            return row
    if src_id:
        for row in bag.values():
            if row.get('id')==src_id:
                return row
    return None

def effect_ids(progress):
    """Resource IDs for common effect engine, grouped by ownership/equipped slot.

    Slot weights must be applied by the shared composition engine, never treat
    every equipped book as a full-strength main heart. IDs are not primary enums.
    """
    result={'collection':[],'equipped':{},'primary_by_slot':{},'common_by_slot':{}}
    for row in progress.get('bag',{}).values():
        attr=integer(cycle_row(row['id'],row.get('cycle',0)),'m_nHoldAttrID')
        if attr:result['collection'].append(attr)
    page=str(progress.get('page',0))
    for slot,pos in progress.get('pages',{}).get(page,{}).items():
        row=progress.get('bag',{}).get(str(pos))
        if not row:continue
        sid=row['id']
        completed=row.get('cycle',0)+int(bool(row.get('is_awake',0)))
        attrs=[integer(cycle_row(sid,cycle),'m_nAttrID') for cycle in range(1,completed+1)]
        for level in range(1,row.get('awake_level',0)+1):
            awake=awakening_row(sid,level=level)
            if awake is None:raise ValueError('缺少已完成觉醒的原属性配置')
            attrs.append(integer(awake,'m_nAttrID'))
        result['equipped'][str(slot)]=[attr for attr in attrs if attr]
        # Native303E3F0/3037EF5: fixed base comes from the original
        # XinFaAwakePeiyangTable, NOT the wire row's cached primary array.
        from xinfa_potential import common_attributes,primary_attributes
        result['primary_by_slot'][str(slot)]=primary_attributes(row)
        result['common_by_slot'][str(slot)]=common_attributes(row)
    for slot,pos in progress.get('pages_new',{}).get(page,{}).items():
        row=progress.get('new_bag',{}).get(str(pos))
        if not row:continue
        definition_rows=[r for r in rows('XinFa2UpgradeTable') if integer(r,'m_nXinfa2ID')==row['id']]
        if len(definition_rows)!=1:raise ValueError('新心法定义不唯一')
        attrs=[integer(definition_rows[0],'m_nAddAttrID')]
        # Every prior completed cycle and current activated byte contributes.
        for source in rows('XinFa2YanxiTable'):
            if integer(source,'m_nXinfa2ID')!=row['id']:continue
            cycle=integer(source,'m_nCycle');node=integer(source,'m_nAcupointIdx')
            bitmap=row.get('bitmap',[])
            if cycle<row.get('cycle',0) or (cycle==row.get('cycle',0) and node<len(bitmap) and bitmap[node]==1):attrs.append(integer(source,'m_nAddAttrID'))
        attrs.extend(a for a in row.get('nx_attrs',[]) if a)
        result['equipped'][str(slot)]=[a for a in attrs if a]
        src_row=v2_source_row(progress,row)
        if src_row is not None:
            from xinfa_potential import common_attributes,primary_attributes
            result['primary_by_slot'][str(slot)]=primary_attributes(src_row)
            result['common_by_slot'][str(slot)]=common_attributes(src_row)
    result['collection']=sorted(set(result['collection']))
    return result
