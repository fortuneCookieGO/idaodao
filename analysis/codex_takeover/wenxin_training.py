"""Original Wenxin pills, training, breakthroughs and resonance."""
from collections import Counter
from functools import cache
import json
from pathlib import Path
import re
from secrets import randbelow

import fusion_protocol as wire
from wenxin_item import realm_levels,realm_rows

ROOT=Path(__file__).resolve().parent/'static'
PILL_EFFECT=re.compile(r'LuaActorIncWenxinWuxing\(([1-9]\d*)\*GetItemBatchUseCount\(\)\)')


@cache
def common():
    row,=json.loads((ROOT/'learning/WenxinCommTable_rows.json').read_bytes())
    return row


def reset_material():
    return int(common()['wenmai_reset_cost_item_id'])


@cache
def potion_rules():
    rows=json.loads((ROOT/'gifts/item_gift_rows.json').read_bytes())['items']
    rules={}
    for tid,row in rows.items():
        match=PILL_EFFECT.fullmatch(row['other_effect'])
        if match is None:continue
        if (row['use_num']!=1 or row['sex']!=[1,2,3] or row['careers']!=[-1]
                or any(row[k] for k in ('condition','other_batch_effect','client_effect','preprocess','skill','quest',
                                        'cost_item','cost_item_id','cost_item_counts','reward_id','use_rewards',
                                        'gift_drop_ctrl','extra_type','extra_param','multi_select','choose_num'))):
            raise ValueError('Unexpected original Wenxin pill use contract')
        rules[int(tid)]=dict(amount=int(match[1]),min_level=row['min_level'],max_level=row['max_level'],
                             batch_max=row['batch_max'],cooldown=row['cooldown']/1000)
    return rules


@cache
def nodes():
    realms={int(tid):int(row['id']) for row in realm_rows() for tid in row['wenmai_id'].split(';') if tid}
    rows=json.loads((ROOT/'learning/WenxinWenmaiTable_rows.json').read_bytes())
    result={int(row['id']):dict(realm=realms[int(row['id'])],cost=int(row['xiulian_cost_wuxing']),
        step=int(row['fixed_xiulian_point']),attribute=int(row['basic_addit_id']),tupo_prob=int(row['tupo_init_prob']),
        reset_rate=int(row['reset_wuxing_percent']),tupo_increment=int(row['tupo_fail_inc_prob']),
        tupo_attribute=int(row['tupo_addit_id']),tupo_material=int(row['tupo_cost_item_id']),
        tupo_cost=int(row['tupo_cost_item_num']),stable_cost=int(row['stable_tupo_cost_item_num']))
        for row in rows}
    if set(result)!=set(realms) or any(100%row['step'] for row in result.values()):
        raise ValueError('Invalid original Wenxin node coverage or progress step')
    return result


@cache
def breakthrough_material():
    tid,={row['tupo_material'] for row in nodes().values()}
    return tid


@cache
def resonance():
    rules=nodes()
    groups=[]
    for row in json.loads((ROOT/'learning/WenxinWenmaiGongmingTable_rows.json').read_bytes()):
        realm=int(row['xinjing_id']);members=tuple(map(int,row['wenmai_id'].split(';')))
        if len(set(members))!=len(members) or any(rules[tid]['realm']!=realm for tid in members):
            raise ValueError('Invalid original Wenxin resonance group')
        groups.append((realm,frozenset(map(str,members)),int(row['addit_id'])))
    return groups


def breakthrough_chance(rule,attempts):
    return min(10000,rule['tupo_prob']+rule['tupo_increment']*attempts)


@cache
def extract_rules():
    row=common()
    return dict(level=int(row['open_actor_level']),rate=int(row['wuxing_extract_cost_xiuwei_rate']),
                step=int(row['wuxing_inc_val']),interval=int(row['wuxing_inc_time']),cap=int(row['wuxing_acc_max_val']))


def accrual(training,now):
    """Return (accrued pool, settled refresh time) for 1B32/1B35.

    The pool is anchored at pool_at and accrues wuxing_inc_val every
    wuxing_inc_time seconds up to wuxing_acc_max_val. Missing pool_at in
    legacy saves is the original zero epoch, so elapsed offline time is
    counted and immediately capped at 2000.
    """
    rules=extract_rules()
    now=int(now)
    if training is None:
        return rules['cap'],now
    anchor=training.get('pool_at',0)
    ticks=max(0,now-anchor)//rules['interval']
    amount=min(rules['cap'],rules['step']*ticks)
    return amount,now if amount==rules['cap'] else anchor+ticks*rules['interval']


def extractable(training,now):
    """3621B50 resolves llWuxing_cap_val/iWuxing_cap_update_time exactly this way."""
    return accrual(training,now)[0]


def extract_status(state,now):
    """Current balance and refresh anchor returned on every 1B36 reply."""
    training=state.get('training') if isinstance(state,dict) else None
    balance=0 if training is None else training['wuxing']
    return balance,accrual(training,now)[1]


def has_extracted(training):
    """Whether the client should leave its first-time Wenxin panel state."""
    if not training:
        return False
    if 'extracted' in training:
        return bool(training['extracted'])
    # Legacy progress predates the explicit flag: any existing Wenxin state
    # was already usable before the flag existed, so do not hide its values.
    return True


def quote_extract(role,progress,state,now):
    """1B35 长按领悟 extracts the accrued insight for the original xiuwei cost."""
    now=int(now)
    rules=extract_rules()
    balance,refresh=extract_status(state,now)
    if role['level']<rules['level']:
        return dict(progress=progress,response=[wire.extract_result(-7822701,balance=balance,refresh_time=refresh)])
    training=state.get('training')
    amount=extractable(training,now)
    if not amount:
        return dict(progress=progress,response=[wire.extract_result(-7822719,balance=balance,refresh_time=refresh)])
    cost=amount*rules['rate']
    if role['wallets'].get('xiuwei',0)<cost:
        return dict(progress=progress,response=[wire.extract_result(-7822723,balance=balance,refresh_time=refresh)])
    if training is None:
        training=empty(now);state['training']=training
    training['wuxing']+=amount
    training['pool_at']=now
    training['extracted']=True
    return dict(progress=state,costs={'xiuwei':cost},
                response=[wire.extract_result(gained=amount,balance=training['wuxing'],refresh_time=now)])


def empty(now):
    return dict(wuxing=0,nodes={},pool_at=int(now),extracted=False)


def validate(state):
    if type(state) is not dict or set(state)-{'breakthroughs','tree','pool_at','extracted'}!={'wuxing','nodes'}:
        raise ValueError('Invalid 文心修习 progress')
    if type(state['wuxing']) is not int or not 0<=state['wuxing']<2**63:
        raise ValueError('Invalid 文心悟性 balance')
    if 'pool_at' in state and (type(state['pool_at']) is not int or not 0<=state['pool_at']<2**31):
        raise ValueError('Invalid 文心悟性 extractable refresh time')
    if 'extracted' in state and type(state['extracted']) is not bool:
        raise ValueError('Invalid 文心悟性 first extract flag')
    rules={str(tid):row for tid,row in nodes().items()}
    progress=state['nodes']
    if type(progress) is not dict or not progress.keys()<=rules.keys():
        raise ValueError('Invalid 文心文脉 nodes')
    for tid,points in progress.items():
        if type(points) is not int or not 0<points<=100 or points%rules[tid]['step']:
            raise ValueError('Invalid 文心文脉 training points')
    if 'tree' in state:
        from native_wenxin_tree import validate_progress
        validate_progress(state['tree'])
    breakthroughs=state.get('breakthroughs',{})
    if type(breakthroughs) is not dict or not breakthroughs.keys()<=progress.keys():
        raise ValueError('Invalid 文心文脉突破 records')
    for tid,entry in breakthroughs.items():
        if (progress[tid]!=100 or type(entry) is not dict or set(entry)!={'success','stable','spent'}
                or type(entry['success']) is not bool or type(entry['stable']) is not bool
                or type(entry['spent']) is not list or len(entry['spent'])!=2
                or any(type(v) is not int or v<0 for v in entry['spent'])):
            raise ValueError('Invalid 文脉突破 history')
        rule=rules[tid];cost=sum(entry['spent'])
        if entry['stable']:
            if not entry['success'] or cost!=rule['stable_cost']:
                raise ValueError('Invalid direct 文脉突破 history')
        else:
            attempts,remainder=divmod(cost,rule['tupo_cost'])
            failures=attempts-int(entry['success'])
            if remainder or not attempts or (failures and breakthrough_chance(rule,failures-1)==10000):
                raise ValueError('Invalid graduated 文脉突破 attempts')


def quote_breakthrough(role,progress,state,command):
    node=command['node'];realm=command['realm'];stable=command['stable']
    rule=nodes().get(node);training=state.get('training')
    if rule is None or rule['realm']!=realm:
        return dict(progress=progress,response=[wire.breakthrough_result(-7822708,node=node)])
    if role['level']<realm_levels()[realm]:
        return dict(progress=progress,response=[wire.breakthrough_result(-7822706,node=node)])
    key=str(node)
    if training is None or training['nodes'].get(key)!=100:
        return dict(progress=progress,response=[wire.breakthrough_result(-7822708,node=node)])
    records=training.setdefault('breakthroughs',{})
    prior=records.get(key)
    if prior is not None and (prior['success'] or stable):
        return dict(progress=progress,response=[wire.breakthrough_result(-7822708,node=node)])

    needed=rule['stable_cost'] if stable else rule['tupo_cost']
    eligible=sorted((row for row in role['inventory']
        if row['template_id']==rule['tupo_material'] and row.get('subtype')==0),
        key=lambda row:(not bool(row['flags']&1),row['position']))
    spent=[0,0] if prior is None else prior['spent'].copy()
    attempts=sum(spent)//rule['tupo_cost']
    consumes=[]
    for row in eligible:
        take=min(needed,row['count'])
        consumes.append(dict(guid=row['guid'],count=take))
        spent[row['flags']&1]+=take
        needed-=take
        if not needed:break
    if needed:return dict(progress=progress,response=[wire.breakthrough_result(-7822708,node=node)])
    success=stable or randbelow(10000)<breakthrough_chance(rule,attempts)
    records[key]=dict(stable=stable,success=success,spent=spent)
    return dict(progress=state,consumes=consumes,response=[wire.breakthrough_result(success=success,node=node)])


def realm_records(progress,level):
    records={}
    levels=realm_levels()
    trained=progress['nodes']
    breakthroughs=progress.get('breakthroughs',{})
    for tid,row in nodes().items():
        realm=row['realm']
        if level>=levels[realm]:
            members,spent_wuxing=records.setdefault(realm,([],0))
            points=trained.get(str(tid),0)
            entry=breakthroughs.get(str(tid))
            success=False if entry is None else entry['success']
            spent=0 if entry is None else sum(entry['spent'])
            prob=row['tupo_prob'] if success else breakthrough_chance(row,spent//row['tupo_cost'])
            members.append((tid,points,success,prob,spent//row['tupo_cost']))
            records[realm]=(members,spent_wuxing+(points//row['step'])*row['cost'])
    return records


def sources(progress,level):
    from additional_attributes import normalize
    levels=realm_levels()
    rules=nodes()
    passed={tid for tid,entry in progress.get('breakthroughs',{}).items()
            if entry['success'] and level>=levels[rules[int(tid)]['realm']]}
    counts=Counter(rules[int(tid)]['realm'] for tid in passed)
    sizes=Counter(rule['realm'] for rule in rules.values())
    complete=sum(counts[realm]==size for realm,size in sizes.items())
    multiplier=(100+complete*int(common()['tupo_full_addit_rate']))/100
    result=[]
    for tid,points in sorted(progress['nodes'].items()):
        rule=rules[int(tid)]
        if level<levels[rule['realm']]:continue
        result.append(normalize(rule['attribute'],scale=(points/100,multiplier),source_kind='wenxin_training'))
        if tid in passed:
            result.append(normalize(rule['tupo_attribute'],scale=multiplier,source_kind='wenxin_breakthrough'))
    for _,members,attribute in resonance():
        if members<=passed:
            result.append(normalize(attribute,source_kind='wenxin_resonance'))
    return result
