"""已装用心法自带被动技能对应的原 Buff 常驻属性投影。

- 原 bag 心法读取已学习的 row['skills']；V2（誊心/无象衍心 new_bag）按其源心法
  source_id 继承原心法已学被动技能（缺省时取源心法各被动组最高级常驻技能）。
- 同 Buff group 原生 maxstack=1，不叠加多个等级，只取最高等级。
- ModifyProperty/ModifyPrimeProperty Add 作为平面来源；Mul 百分比在全部成长平面
  汇总后按当前主属性总值计算一次（与 native_consumable_buffs 的投影方式一致）。
"""
import json,re
from functools import lru_cache
from pathlib import Path
ROOT=Path(__file__).resolve().parent
PRIMES=('LiDao','GenGu','YuanQi','ShenFa','DongCha','RenJin')
PERSIST_RE=re.compile(r'^Modify(Prime)?Property\((\w+),(Add|Mul),(-?[\d.]+)\)$')
CAMEL_RE=re.compile(r'(?<=[A-Z])(?=[A-Z][a-z])|(?<=[a-z0-9])(?=[A-Z])')


def _xinfa_state(progress):
    if not isinstance(progress,dict):return {}
    if 'xinfa' in progress and isinstance(progress['xinfa'],dict) and not any(k in progress for k in ('bag','new_bag','pages','pages_new')):
        return progress['xinfa']
    return progress


def _attr_suffix(name):
    return CAMEL_RE.sub('_',name).upper()


@lru_cache(maxsize=1)
def _map():
    p=ROOT/'static/xinfa/passive_buff_map.json'
    if not p.is_file():return {}
    return json.loads(p.read_text(encoding='utf-8'))


_CW_EMBED = {'190004301': {'buff': 1902580, 'group': 1902580, 'level': 1, 'persist': ['ModifyPrimeProperty(LiDao,Mul,0.051)'], 'xinfa2_src': 516}, '190004302': {'buff': 1902581, 'group': 1902580, 'level': 2, 'persist': ['ModifyPrimeProperty(LiDao,Mul,0.102)'], 'xinfa2_src': 516}, '190004303': {'buff': 1902582, 'group': 1902580, 'level': 3, 'persist': ['ModifyPrimeProperty(LiDao,Mul,0.17)'], 'xinfa2_src': 516}, '190004304': {'buff': 1902583, 'group': 1902580, 'level': 4, 'persist': ['ModifyPrimeProperty(LiDao,Mul,0.17)', 'ModifyPrimeProperty(LiDao,Add,320)'], 'xinfa2_src': 516}, '190004401': {'buff': 1902585, 'group': 1902585, 'level': 1, 'persist': ['ModifyPrimeProperty(YuanQi,Mul,0.051)'], 'xinfa2_src': 517}, '190004402': {'buff': 1902586, 'group': 1902585, 'level': 2, 'persist': ['ModifyPrimeProperty(YuanQi,Mul,0.102)'], 'xinfa2_src': 517}, '190004403': {'buff': 1902587, 'group': 1902585, 'level': 3, 'persist': ['ModifyPrimeProperty(YuanQi,Mul,0.17)'], 'xinfa2_src': 517}, '190004404': {'buff': 1902588, 'group': 1902585, 'level': 4, 'persist': ['ModifyPrimeProperty(YuanQi,Mul,0.17)', 'ModifyPrimeProperty(YuanQi,Add,320)'], 'xinfa2_src': 517}, '190004501': {'buff': 1902590, 'group': 1902590, 'level': 1, 'persist': ['ModifyPrimeProperty(GenGu,Mul,0.051)'], 'xinfa2_src': 518}, '190004502': {'buff': 1902591, 'group': 1902590, 'level': 2, 'persist': ['ModifyPrimeProperty(GenGu,Mul,0.102)'], 'xinfa2_src': 518}, '190004503': {'buff': 1902592, 'group': 1902590, 'level': 3, 'persist': ['ModifyPrimeProperty(GenGu,Mul,0.17)'], 'xinfa2_src': 518}, '190004504': {'buff': 1902593, 'group': 1902590, 'level': 4, 'persist': ['ModifyPrimeProperty(GenGu,Mul,0.17)', 'ModifyPrimeProperty(GenGu,Add,320)'], 'xinfa2_src': 518}, '190004101': {'buff': 1902570, 'group': 1902570, 'level': 1, 'persist': ['ModifyPrimeProperty(DongCha,Mul,0.051)'], 'xinfa2_src': 519}, '190004102': {'buff': 1902571, 'group': 1902570, 'level': 2, 'persist': ['ModifyPrimeProperty(DongCha,Mul,0.102)'], 'xinfa2_src': 519}, '190004103': {'buff': 1902572, 'group': 1902570, 'level': 3, 'persist': ['ModifyPrimeProperty(DongCha,Mul,0.17)'], 'xinfa2_src': 519}, '190004104': {'buff': 1902573, 'group': 1902570, 'level': 4, 'persist': ['ModifyPrimeProperty(DongCha,Mul,0.17)', 'ModifyPrimeProperty(DongCha,Add,320)'], 'xinfa2_src': 519}, '190004201': {'buff': 1902575, 'group': 1902575, 'level': 1, 'persist': ['ModifyPrimeProperty(ShenFa,Mul,0.051)'], 'xinfa2_src': 520}, '190004202': {'buff': 1902576, 'group': 1902575, 'level': 2, 'persist': ['ModifyPrimeProperty(ShenFa,Mul,0.102)'], 'xinfa2_src': 520}, '190004203': {'buff': 1902577, 'group': 1902575, 'level': 3, 'persist': ['ModifyPrimeProperty(ShenFa,Mul,0.17)'], 'xinfa2_src': 520}, '190004204': {'buff': 1902578, 'group': 1902575, 'level': 4, 'persist': ['ModifyPrimeProperty(ShenFa,Mul,0.17)', 'ModifyPrimeProperty(ShenFa,Add,320)'], 'xinfa2_src': 520}}


@lru_cache(maxsize=1)
def _cw_map():
    # 内嵌默认映射保证 git clone / Release 增量包在无静态 JSON 时同样生效；本地同名 JSON 可覆盖。
    p=ROOT/'static/xinfa/chengwu_passive_buff_map.json'
    if p.is_file():
        try:
            return json.loads(p.read_text(encoding='utf-8'))
        except Exception:
            pass
    return _CW_EMBED


def chengwu_passive_specs(progress):
    from xinfa_catalog import rows,integer
    progress=_xinfa_state(progress)
    mapping=_cw_map()
    if not mapping:return []
    page=str(progress.get('page',0))
    new_bag=progress.get('new_bag',{})
    attached=progress.get('pages_new',{}).get(page,{})
    cw_skills=set()
    for pos in attached.values():
        row=new_bag.get(str(pos))
        if not row:continue
        for sid,level in zip(row.get('cw_ids',[]),row.get('cw_efficiency',[])):
            if not sid:continue
            found=[r for r in rows('XinFa2ChengwuSkillMapTable') if integer(r,'m_nSrcXinfaID')==sid and integer(r,'m_nEfficiencyLevel')==level]
            if len(found)==1:cw_skills.add(integer(found[0],'m_nSkillID'))
    by_group={}
    for skill_id in sorted(cw_skills):
        spec=mapping.get(str(skill_id))
        if spec is None:continue
        g=spec['group']
        prev=by_group.get(g)
        if prev is None or spec['level']>prev['level']:by_group[g]=spec
    return [by_group[g] for g in sorted(by_group)]


def _v2_self_skill_ids(progress, row, mapping):
    source_id=row.get('source_id',0)
    for b in progress.get('bag',{}).values():
        if b.get('id')==source_id and b.get('skills'):
            return list(b['skills'])
    best={}
    for k,spec in mapping.items():
        if spec.get('xinfa')!=source_id:continue
        g=spec['group']
        if g not in best or spec['level']>best[g][0]:best[g]=(spec['level'],int(k))
    return [sid for _,sid in sorted(best.values())]


def equipped_buff_ids(progress):
    progress=_xinfa_state(progress)
    mapping=_map()
    page=str(progress.get('page',0))
    bag=progress.get('bag',{})
    new_bag=progress.get('new_bag',{})
    attached=progress.get('pages',{}).get(page,{})
    new_attached=progress.get('pages_new',{}).get(page,{})
    by_group={}
    def take_ids(ids):
        for sid in ids:
            spec=mapping.get(str(sid))
            if spec is None:continue
            g=spec['group']
            prev=by_group.get(g)
            if prev is None or spec['level']>prev['level']:by_group[g]=spec
    for pos in attached.values():take_ids(bag.get(str(pos),{}).get('skills',[]))
    for pos in new_attached.values():
        row=new_bag.get(str(pos))
        if row is not None:take_ids(_v2_self_skill_ids(progress,row,mapping))
    return [by_group[g] for g in sorted(by_group)]


def _merged_specs(progress):
    """Merge old-bag and V2 Chengwu permanent passive specs, maxstack=1 per Buff group."""
    by_group={}
    for spec in equipped_buff_ids(progress):
        by_group[spec['group']]=spec
    for spec in chengwu_passive_specs(progress):
        g=spec['group']
        prev=by_group.get(g)
        # Chengwu takes precedence on same group if it has more effects (e.g. Lv4 顿悟) or higher/equal tier.
        if prev is None or len(spec.get('persist',()))>=len(prev.get('persist',())):
            by_group[g]=spec
    return [by_group[g] for g in sorted(by_group)]


def add_sources(progress):
    from additional_attributes import definitions,f32
    from native_attribute_units import wire_precision
    defs=definitions();result=[]
    for spec in _merged_specs(progress):
        row=dict(source_key=f'xinfa_passive_buff:{spec["buff"]}',source_kind='xinfa_passive_buff',
                 primary=[0]*6,fight=[0]*169,explicit_rating=0,explicit_pve_rating=0,unresolved_nonzero=[])
        used=False
        for persist in spec['persist']:
            m=PERSIST_RE.match(persist)
            if m is None:continue
            prime,name,op,value=m.groups();value=float(value)
            if op!='Add':continue
            if prime:
                idx=PRIMES.index(name);row['primary'][idx]+=int(value);used=True
            else:
                suffix=_attr_suffix(name)
                definition=defs.get('E_RES_ATTR_'+suffix)
                if definition is None:raise ValueError('未核验的心法被动属性枚举 '+name)
                index=int(definition['Id'])-1
                precision=float(wire_precision(index,definition['m_fPrecision']))
                row['fight'][index]+=int(f32(f32(value)*f32(1/precision)));used=True
        if used:result.append(row)
    return result


def project(profile,progress):
    """Apply persistent Mul percentage buffs once on composed primary/fight totals."""
    from native_growth_profile import apply_sources
    from additional_attributes import definitions,f32
    mul_primary={};mul_fight={}
    for spec in _merged_specs(progress):
        for persist in spec['persist']:
            m=PERSIST_RE.match(persist)
            if m is None:continue
            prime,name,op,value=m.groups();value=float(value)
            if op!='Mul':continue
            if prime:mul_primary[name]=mul_primary.get(name,0.0)+value
            else:mul_fight[name]=mul_fight.get(name,0.0)+value
    if not mul_primary and not mul_fight:return profile
    if mul_primary:
        row=dict(primary=[0]*6,fight=[0]*169,explicit_rating=0,explicit_pve_rating=0,
                 source_key='xinfa_passive_mul_primary')
        for name,ratio in mul_primary.items():
            idx=PRIMES.index(name)
            row['primary'][idx]=int(f32(f32(float(profile['primary'][idx]))*f32(ratio)))
        profile=apply_sources(profile,[row])
    if mul_fight:
        defs=definitions()
        row=dict(primary=[0]*6,fight=[0]*169,explicit_rating=0,explicit_pve_rating=0,
                 source_key='xinfa_passive_mul_fight')
        for name,ratio in mul_fight.items():
            suffix=_attr_suffix(name)
            definition=defs['E_RES_ATTR_'+suffix]
            index=int(definition['Id'])-1
            row['fight'][index]=int(f32(f32(float(profile['fight'][index]))*f32(ratio)))
        profile=apply_sources(profile,[row])
    return profile


def sources(progress,base_primary):
    """Legacy entry kept for callers; returns flat Add sources only (Mul via project())."""
    return add_sources(progress)
