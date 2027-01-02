"""Exact custom-pool CostExtra ownership for the reviewed adapters.

Keep all original status/admission predicates and unrelated operations. Only
their claimed source-owned custom resource fee/gain is removed; the accepted
career proposal quotes that pool once against the original actual snapshot.
"""
import copy
from native_entry_skills import RESOURCE_INDEX,args


def pools(profile,actions):
 allowed={0:{9},3:{9,10},8:{9},12:{9}}.get(profile['id'],set());result=set()
 for action in actions:
  if action.get('kind')!='resource_owner_claim':continue
  if action.get('suppress_duplicate_cost_extra')is not True:continue
  values=action.get('pools')
  if profile['id']==7:
    if(action.get('source_root')!=12101001
       or 12102101 not in profile.get('_knack_deco_groups',())
       or values!=[9]or action.get('original_pool_snapshot_required')is not True):
      raise ValueError('Tianxiang Wuqu cost waiver requires the exact selected Sushou Wuqu owner')
    allowed={9}
  if profile['id']==0 and action.get('source_root')!=18114001:
    raise ValueError('Zhenwu hit gain claim requires Wuji')
  if type(values)not in(list,tuple)or not set(values)<=allowed:
    raise ValueError('Career custom resource claim outside reviewed owner')
  result.update(values)
 return result


def filter_costs(row,claimed):
    if not claimed:return row
    out=copy.deepcopy(row)
    for frame in out.get('functions',{}).get('CostExtraFunc',{}).get('frames',()):
        kept=[]
        for operation in frame.get('operations',()):
            values=args(operation)
            if (operation.get('operation_name')=='cost'and len(values)==4
                and values[0]=='EventSource'and RESOURCE_INDEX.get(values[2])in claimed):
                if values[1]not in('Add','MulUponUplimit'):raise ValueError('Unknown claimed original custom fee mode')
                continue
            kept.append(operation)
        frame['operations']=kept
    out['_career_claimed_cost_pools']=sorted(claimed)
    return out


def yihua_gain_facts(e,context,row=None):
    """Transfer two absent legacy grants,never infer an already paid gain."""
    root=context.get('root')
    if (e.profile.get('_description_semantics_enabled')is not True
        or e.profile['id']!=9 or root not in(20002001,20007001)):return context
    rows=[e.row(root)]+([row]if row is not None else[])
    for r in rows:
        for name in('PreCastFunc','CostExtraFunc','LogicFunc'):
            for frame in r.get('functions',{}).get(name,{}).get('frames',()):
                for operation in frame.get('operations',()):
                    values=args(operation)
                    if(operation.get('operation_name')=='cost'and len(values)==4
                        and values[0]=='EventSource'and RESOURCE_INDEX.get(values[2])==9):
                        return context
    # EntryEffects/apply_transition have no Yihua grant path under this gate;
    # these actual projected callbacks contain no custom-pool writer either.
    out=copy.deepcopy(context)
    out['legacy_yuling_gain_applied']=False
    out.setdefault('fact_origins',{})['legacy_yuling_gain_applied']='reviewed EntryEffects/transition has no Yihua grant;actual root/phase callbacks have no pool9 writer;current career proposal is sole grant owner'
    return out
