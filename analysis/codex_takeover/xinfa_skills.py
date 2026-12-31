"""Original heart skill IDs, native ranks and paid learning requirements."""
import json,copy
from pathlib import Path
from functools import lru_cache
from native_skill_entries import entry_from_resource
from xinfa_catalog import rows,integer,use_reset_credit
from xinfa_protocol import bag_update,skill_response
ROOT=Path(__file__).resolve().parent/'static/xinfa'
@lru_cache(None)
def metadata():
    snapshot=json.loads((ROOT/'skill_metadata_runtime.json').read_text('utf-8'))
    return {r['id']:entry_from_resource(r) for r in snapshot['rows'] if 19000000<=r['id']<=191000000}
@lru_cache(None)
def cost_rows():
    path=ROOT/'skill_client_rows.json'
    if not path.exists():raise ValueError('心法技能原始消耗表尚未采集')
    return {r['id']:r for r in json.loads(path.read_text('utf-8'))}

def equipped_skills(progress):
    """Learned skills exposed by equipped hearts: all equipped old hearts + V2 source skills + V2 Chengwu skills."""
    from xinfa_catalog import v2_source_row
    page=str(progress.get('page',0))
    old_attached=progress.get('pages',{}).get(page,{}) or {}
    modern_attached=progress.get('pages_new',{}).get(page,{}) or {}
    if '0' in old_attached and '0' in modern_attached:raise ValueError('主心法槽来源冲突')
    known=metadata();result=[];seen=set()
    def _add(sid):
        if sid not in known:raise ValueError('心法技能身份缺失')
        if sid not in seen:seen.add(sid);result.append(sid)
    bag=progress.get('bag',{}) or {}
    for skey in sorted(old_attached.keys(),key=lambda x:int(x)):
        row=bag.get(str(old_attached[skey]))
        if row is None:raise ValueError('已装用心法未收藏')
        for sid in row.get('skills',[]):
            _add(sid)
    nb=progress.get('new_bag',{}) or {}
    for skey in sorted(modern_attached.keys(),key=lambda x:int(x)):
        row=nb.get(str(modern_attached[skey]))
        if row is None:raise ValueError('已装用的新心法背包项缺失')
        src_row=v2_source_row(progress,row)
        if src_row is not None:
            for sid in src_row.get('skills',[]):
                _add(sid)
        for sid,level in zip(row.get('cw_ids',[]),row.get('cw_efficiency',[])):
            if not sid:continue
            found=[r for r in rows('XinFa2ChengwuSkillMapTable') if integer(r,'m_nSrcXinfaID')==sid and integer(r,'m_nEfficiencyLevel')==level]
            if len(found)!=1:raise ValueError('承武技能映射未核验')
            _add(integer(found[0],'m_nSkillID'))
    return result
def quote(role,progress,request,wall_now):
    new=copy.deepcopy(progress);pos=request['position'];sid=request['skill_id']
    row=new.get('bag',{}).get(str(pos))
    if row is None:raise ValueError('该位置没有心法')
    original=[r for r in rows('XinFaSkillTable') if integer(r,'m_nXinFaID')==row['id'] and integer(r,'m_nSkillID')==sid]
    if len(original)!=1:raise ValueError('该技能不属于此心法')
    gate=original[0];entry=metadata().get(sid);cost=cost_rows().get(sid)
    if entry is None or cost is None:raise ValueError('原技能身份/费用缺失')
    effective_awake=row.get('awake_level',0)
    if not row.get('is_awake',0):
        for aw in rows('XinFaAwakeTable'):
            if integer(aw,'m_nXinFaID')==row['id'] and integer(aw,'m_nCycle')<=row.get('cycle',0):
                effective_awake=max(effective_awake,integer(aw,'m_nAwakeLevel'))
    for current,required in [(row.get('level',0),integer(gate,'m_nXinFaLevel')),(row.get('cycle',0),integer(gate,'m_nXinFaCycle')),(effective_awake,integer(gate,'m_nAwakeLevel')),(role['level'],cost['required_actor_level'])]:
        if current<required:raise ValueError('心法技能等级/突破/觉醒前置不足')
    if effective_awake>row.get('awake_level',0):row['awake_level']=effective_awake
    learned=row.setdefault('skills',[]);old=[s for s in learned if metadata().get(s) and metadata()[s].group_id==entry.group_id]
    rank=max((metadata()[s].level for s in old),default=0)
    if entry.level!=rank+1:raise ValueError('心法技能须逐级学习')
    amount=cost['cost_xiuwei']
    if type(amount) is not int or amount<0:raise ValueError('非法原技能费用')
    credit=use_reset_credit(new,amount)
    row['skills']=[s for s in learned if s not in old]+[sid]
    if len(row['skills'])>5:raise ValueError('心法技能槽超出原生上限')
    return dict(progress=new,costs={'xiuwei':amount-credit} if amount>credit else {},materials=[],grants=[],skills=[sid],
        notifications=[bag_update(pos,row,0)],response=skill_response(pos,sid,new.get('reset_xiuwei',0)),source={'skill_id':sid,'native_group':entry.group_id,'rank':entry.level,'xiuwei':amount,'reset_credit_used':credit})
