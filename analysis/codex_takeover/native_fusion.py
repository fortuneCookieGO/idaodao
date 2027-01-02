"""Explicit, role-owned Wenxin fusion selection and pure profile/hotbar views.

Persistence/CAS, cast cancellation and notification ordering belong to the
existing Cultivation/PurchaseStore owner. No file or native writes occur here.
"""
from pathlib import Path
from functools import lru_cache
from random import SystemRandom
from time import time as wall_time
from types import SimpleNamespace
import copy,json
import fusion_protocol as wire
from skillbar_protocol import decode_config_payload,build_config_payload
from wenxin_item import COLLECTION_CONTAINER,COLLECTION_SLOTS,plan_item_error,without_owned_items,fixed_identification_rules,realm_levels

POLICY='offline-local-fusion-no-quest-claim-v1'
PATH=Path(__file__).resolve().parent/'static/learning/fusion_catalog.json'
BASE_FIELDS=('skills','script_casts','main_slots','skill_entries','branches')
SAVED_FIELDS={'version','selected_serial','backup'}
OPTIONAL_FIELDS={'loadout','fixed_identify_seen','training'}

@lru_cache(maxsize=1)
def catalog():
    d=json.loads(PATH.read_text('utf8'))
    if d.get('schema')!='original-wenxin-fusion-bindings-v1'or len(d['rows'])!=28:raise ValueError('Original28 fusion catalog required')
    return d

def _int(v,a,b,label):
    if type(v)is not int or not a<=v<=b:raise ValueError('Invalid fusion '+label)
    return v

def options(career):
    _int(career,0,13,'career');return copy.deepcopy([r for r in catalog()['rows']if r['career']==career])

def binding(serial,career=None):
    _int(serial,1,28,'original serial');r=next((r for r in catalog()['rows']if r['serial']==serial),None)
    if not r or career is not None and r['career']!=career:raise ValueError('融合武学与当前职业不符')
    return copy.deepcopy(r)

def normalize(progress,career):
    opts=options(career);allowed=set(opts[0]['source_skills'])
    if progress=={}:return dict(version=1,selected_serial=0,backup=[])
    if type(progress)is not dict or set(progress)-OPTIONAL_FIELDS!=SAVED_FIELDS or type(progress['version'])is not int or progress['version']!=1:raise ValueError('Invalid fusion progress fields')
    selected=_int(progress['selected_serial'],0,28,'selection')
    if selected:binding(selected,career)
    backup=progress['backup'];out=[];seen=set()
    if type(backup)is not list or len(backup)>300:raise ValueError('Fusion shortcut backup bounds')
    for r in backup:
        if type(r)is not dict or set(r)!={'bar','slot','skill_id','kind'}:raise ValueError('Fusion shortcut backup fields')
        bar=_int(r['bar'],0,2,'bar');slot=_int(r['slot'],0,99,'slot');kind=_int(r['kind'],0,255,'shortcut kind')
        if type(r['skill_id'])is not int or r['skill_id']not in allowed or kind!=3 or(bar,slot)in seen:raise ValueError('Fusion backup is not a unique original skill position')
        seen.add((bar,slot));out.append(dict(bar=bar,slot=slot,skill_id=r['skill_id'],kind=kind))
    result=dict(version=1,selected_serial=selected,backup=sorted(out,key=lambda r:(r['bar'],r['slot'])))
    if 'loadout' in progress:
        wire.validate_loadout(progress['loadout'])
        result['loadout']=copy.deepcopy(progress['loadout'])
    if 'training' in progress:
        from wenxin_training import validate as validate_training
        validate_training(progress['training'])
        result['training']=copy.deepcopy(progress['training'])
    if 'fixed_identify_seen' in progress:
        seen=progress['fixed_identify_seen']
        rules,chapters=fixed_identification_rules()
        realms={str(tid):rule[0] for tid,rule in rules.items()}
        if type(seen) is not dict or not seen.keys()<=realms.keys():
            raise ValueError('Invalid fixed Wenxin identification history')
        result['fixed_identify_seen']={}
        for tid,attrs in seen.items():
            first,second=chapters[realms[tid]]
            if type(attrs) is not list or not 1<=len(attrs)<=len(first)+len(second) or any(type(attr) is not int for attr in attrs):
                raise ValueError('Invalid fixed Wenxin identification chapters')
            if len(set(attrs))!=len(attrs) or not set(attrs)<=(first.keys()|second.keys()):
                raise ValueError('Fixed Wenxin identification chapter outside original domain')
            result['fixed_identify_seen'][tid]=sorted(attrs)
    return result

def validate_saved(progress):
    """Global Store validation before the owning career profile is available."""
    if progress=={}:return {}
    if type(progress)is not dict or set(progress)-OPTIONAL_FIELDS!=SAVED_FIELDS:raise ValueError('Invalid saved fusion fields')
    selected=_int(progress['selected_serial'],0,28,'saved selection')
    if selected:career=binding(selected)['career']
    else:
        backup=progress['backup']
        if type(backup)is not list:raise ValueError('Saved fusion backup list required')
        owners={r['career']for r in catalog()['rows']for b in backup
            if type(b)is dict and b.get('skill_id')in r['source_skills']}
        if len(owners)>1:raise ValueError('Saved fusion backup spans different careers')
        career=next(iter(owners),0)
    return normalize(progress,career)

def _base(profile):
    out=copy.deepcopy(profile);saved=out.pop('_fusion_base',None);out.pop('_fusion',None)
    if saved is not None:
        for k in BASE_FIELDS:
            if k in saved:out[k]=copy.deepcopy(saved[k])
            else:out.pop(k,None)
    return out

def _slot_projection(values,sources,target):
    found=False;out=[]
    for s in values:
        if s in sources:out.append(target if not found else 0);found=True
        else:out.append(s)
    return out

def compose_profile(profile,progress):
    base=_base(profile);career=base['id'];level=base['level'];state=normalize(progress,career)
    out=copy.deepcopy(base);out['_fusion_base']={k:copy.deepcopy(base[k])for k in BASE_FIELDS if k in base}
    allfusion={r['target']for r in catalog()['rows']};selected=state['selected_serial'];active=bool(selected and level>=155)
    r=binding(selected,career)if selected else None;disabled=set(r['source_skills'])if active else set()
    learned=[s for s in base['skills']if s not in allfusion]
    if active:
        if not disabled<=set(learned):raise ValueError('融合前须学会原本的两个门派武学')
        first=min(learned.index(s)for s in disabled);learned=[s for s in learned if s not in disabled];learned.insert(first,r['target'])
    out['skills']=learned
    blocked=set(disabled)
    index={row['id']:row for row in base['resources']['rows']};queue=list(disabled)
    while queue:
        s=queue.pop()
        for c in index.get(s,{}).get('subSkills',{}).get('values',[]):
            if c not in blocked:blocked.add(c);queue.append(c)
        if len(blocked)>2048:raise ValueError('Original replaced skill closure bound')
    if 17111001 in disabled:blocked.update((17111101,17111201,17111301,17111401))
    if 'script_casts'in out:out['script_casts']=[s for s in out['script_casts']if s not in blocked and s not in allfusion]
    out['branches']={k:v for k,v in out.get('branches',{}).items()if k not in disabled and k not in allfusion}
    if 'main_slots'in out:
        out['main_slots']=[0 if s in allfusion else s for s in out['main_slots']]
        if active:out['main_slots']=_slot_projection(out['main_slots'],disabled,r['target'])
    if 'skill_entries'in out:
        entries=[x for x in out['skill_entries']if x['skill_id']not in allfusion|disabled]
        if active:entries.append(dict(group_id=r['target'],level=1,skill_id=r['target'],type=0))
        out['skill_entries']=entries
    if active:
        required={r['target'],*r['cast_plan']['stages']};missing=[catalog()['definitions'][str(s)]for s in required if s not in index]
        out['resources']=dict(out['resources'],rows=[*out['resources']['rows'],*copy.deepcopy(missing)])
        out['skill_names']=dict(out.get('skill_names',{}),**{str(r['target']):r['name']})
    out['_fusion']=dict(policy=POLICY,saved_serial=selected,effective_serial=selected if active else 0,
        target=r['target']if active else None,disabled_roots=sorted(disabled),blocked_script_casts=sorted(blocked),
        original_quest_completed_claimed=False,required_level=155,cast_plan=copy.deepcopy(r['cast_plan'])if active else None)
    return out

def project_hotbar(payload,progress,*,career,level):
    """Only project existing source/fusion skill positions; preserve user edits."""
    state=normalize(progress,career);_int(level,1,200,'level');parsed=decode_config_payload(payload)
    bars=copy.deepcopy(parsed['bars']);opts=options(career);fusionids={r['target']for r in opts}
    active=state['selected_serial']and level>=155
    if active:
        r=binding(state['selected_serial'],career);sources=set(r['source_skills']);target=r['target']
        already=any(kind==3 and s==target for init,slots in bars for s,kind in slots)
        # Old alternate fusion is also a mutually exclusive replacement.
        already=already or any(kind==3 and s in fusionids for init,slots in bars for s,kind in slots)
        placed=False
        for _,slots in bars:
            for i,(sid,kind)in enumerate(slots):
                if kind==3 and sid in fusionids:slots[i]=(target,kind)
                elif kind==3 and sid in sources:
                    slots[i]=(target,3)if not already and not placed else(0,0);placed=True
    else:
        present=any(kind==3 and s in fusionids for init,slots in bars for s,kind in slots)
        if not present:return payload
        for _,slots in bars:
            for i,(sid,kind)in enumerate(slots):
                if kind==3 and sid in fusionids:slots[i]=(0,0)
        for b in state['backup']:
            slots=bars[b['bar']][1]
            if b['slot']<len(slots)and slots[b['slot']][0]==0:slots[b['slot']]=(b['skill_id'],b['kind'])
    return build_config_payload(parsed['global_keys'],bars,parsed['trailer'])

def quote(role,profile,progress,command,*,hotbar_payload=None,policy=POLICY,now=0):
    if role['career']!=profile['id']or role['level']!=profile['level']:raise ValueError('Fusion role/profile scope mismatch')
    action=command['action']
    if action=='decompose':
        return quote_decompose(role,progress,command)
    state=normalize(progress,role['career'])
    if action=='extract':
        from wenxin_training import quote_extract
        return quote_extract(role,progress,state,now)
    if action=='train':
        from wenxin_training import empty,nodes
        node=command['node'];realm=command['realm'];count=command['count'];rule=nodes().get(node)
        if rule is None or rule['realm']!=realm or not 1<=count<=100//rule['step']:
            return dict(progress=progress,response=[wire.training_result(-7822708,node=node)])
        if role['level']<realm_levels()[realm]:
            return dict(progress=progress,response=[wire.training_result(-7822706,node=node)])
        training=state.setdefault('training',empty(now))
        old=training['nodes'].get(str(node),0)
        points=rule['step']*count
        cost=rule['cost']*count
        if old+points>100 or training['wuxing']<cost:
            return dict(progress=progress,response=[wire.training_result(-7822708,node=node)])
        training['wuxing']-=cost
        training['nodes'][str(node)]=old+points
        return dict(progress=state,response=[wire.training_result(points=points,node=node)])
    if action=='breakthrough':
        from wenxin_training import quote_breakthrough
        return quote_breakthrough(role,progress,state,command)
    if action=='reset_training':
        from wenxin_training import breakthrough_material,nodes,reset_material
        realm=command['realm'];required=realm_levels().get(realm)
        if required is None:return dict(progress=progress,response=[wire.reset_training_result(-7822708)])
        if role['level']<required:return dict(progress=progress,response=[wire.reset_training_result(-7822706)])
        training=state.get('training')
        rules=nodes()
        reset=[] if training is None else [tid for tid in training['nodes'] if rules[int(tid)]['realm']==realm]
        if not reset:return dict(progress=progress,response=[wire.reset_training_result(-7822708)])
        refund=0;refund_items=[0,0];breakthroughs=training.get('breakthroughs',{})
        for tid in reset:
            rule=rules[int(tid)]
            refund+=(training['nodes'].pop(tid)//rule['step'])*rule['cost']*rule['reset_rate']//10000
            record=breakthroughs.pop(tid,None)
            if record is not None:
                for bound,count in enumerate(record['spent']):refund_items[bound]+=count
        if not breakthroughs:training.pop('breakthroughs',None)
        training['wuxing']+=refund
        return dict(progress=state,materials=[dict(template_id=reset_material(),count=1)],
                    grants=[dict(template_id=breakthrough_material(),count=count,flags=bound)
                            for bound,count in enumerate(refund_items) if count],
                    response=[wire.reset_training_result()])
    if action=='identify':
        return quote_identify(role,progress,state,command)
    if action=='save_loadout':
        loadout=command['loadout']
        try:wire.validate_loadout(loadout)
        except ValueError:return dict(progress=progress,response=[wire.loadout_result(-7822722)])
        templates={item['guid']:item['template_id'] for item in role['wenxin_collection']}
        error=plan_item_error(loadout,templates,level=role['level'])
        if error:return dict(progress=progress,response=[wire.loadout_result(error)])
        state['loadout']=loadout
        return dict(progress=state,response=[wire.loadout_result()])
    if action=='info':
        effective=state['selected_serial']if role['level']>=155 else 0;r=binding(effective,role['career'])if effective else None
        training=state.get('training')
        from_buff=0
        from wenxin_training import accrual,extract_rules,has_extracted
        if training is None:
            wuxing=0;realms=None
            pool,refresh=accrual(None,now)if role['level']>=extract_rules()['level']else(0,0)
        else:
            from wenxin_training import realm_records
            wuxing=training['wuxing'];realms=realm_records(training,role['level'])
            pool,refresh=accrual(training,now)
            run=training.get('tree',{}).get('run')
            if run is not None:from_buff=run['gained']
        # Query must not turn the legacy/migrated empty{} into a persisted
        # canonical selection. Only an explicit mutation creates that state.
        return dict(progress=copy.deepcopy(progress),response=[wire.snapshot(effective,r['source_skills']if r else(),
            state.get('loadout'),wuxing=wuxing,realms=realms,from_buff=from_buff,
            extract_pool=pool,extract_refresh=refresh,extracted=has_extracted(training))])
    base=_base(profile)
    r=binding(command['serial'],role['career'])
    if action=='merge':
        if policy!=POLICY:raise ValueError('明确的离线融合规则尚未启用')
        if role['level']<155:raise ValueError('文心交融需要155级')
        if not set(r['source_skills'])<=set(base['skills']):raise ValueError('须先学会原本的两个门派武学')
        if state['selected_serial']not in(0,r['serial']):raise ValueError('请先分离当前融合武学，再选择另一种融合')
        if not state['selected_serial']:
            current=project_hotbar(hotbar_payload,state,career=role['career'],level=role['level'])if hotbar_payload is not None else None
            state['backup']=[]
            if current is not None:
                for bar,(_,slots)in enumerate(decode_config_payload(current)['bars']):
                    for slot,(sid,kind)in enumerate(slots):
                        if kind==3 and sid in r['source_skills']:state['backup'].append(dict(bar=bar,slot=slot,skill_id=sid,kind=kind))
            state['selected_serial']=r['serial']
    elif action=='separate':
        if state['selected_serial']not in(0,r['serial']):raise ValueError('请求分离的融合武学不是当前选择')
        state['selected_serial']=0
    else:raise ValueError('Unknown fusion action')
    state=normalize(state,role['career']);prepared=compose_profile(base,state)
    return dict(progress=state,response=[wire.result(r['serial'],0 if action=='merge'else 1)],
        prepared_profile=prepared,projected_hotbar=project_hotbar(hotbar_payload,state,career=role['career'],level=role['level'])if hotbar_payload is not None else None,
        cancel_casts=True,policy=POLICY,original_quest_completed_claimed=False,costs={})

def quote_identify(role,progress,state,command):
    from wenxin_item import catalog
    from wenxin_identification import draw,rules as ordinary_rules
    rules,chapters=fixed_identification_rules()
    rules=rules|ordinary_rules()
    bag={item['position']:item for item in role['inventory'] if item['position']<role['bag_slots']}
    selected=[];slots=set();cost=0;count=0;released=0
    for row in command['rows']:
        slot=row['slot'];quantity=row['count'];item=bag.get(slot)
        if slot in slots or not 0<=slot<role['bag_slots'] or not 1<=quantity<=wire.MAX_IDENTIFY_QUANTITY:
            return dict(progress=progress,response=[wire.identify_result(-7822711)])
        if item is None or item.get('subtype')!=0 or item['count']<quantity:
            return dict(progress=progress,response=[wire.identify_result(-7822714)])
        rule=rules.get(item['template_id'])
        if rule is None or rule[0]!=row['realm']:
            return dict(progress=progress,response=[wire.identify_result(-7822714)])
        if role['level']<realm_levels()[rule[0]]:
            return dict(progress=progress,response=[wire.identify_result(-7822706)])
        slots.add(slot);selected.append((item,quantity,rule))
        cost+=rule[4]*quantity
        count+=quantity
        released+=item['count']==quantity
    # 鉴定产物直接进入文心背包（容器54），容量按文心背包剩余空位判定而非普通背包。
    collection_positions={it['position'] for it in role.get('wenxin_collection',[]) if it.get('container',COLLECTION_CONTAINER)==COLLECTION_CONTAINER}
    if COLLECTION_SLOTS-len(collection_positions)<count:
        return dict(progress=progress,response=[wire.identify_result(-7822725)])
    if role['wallets'].get('silver',0)<cost:
        return dict(progress=progress,response=[wire.identify_result(-7822708)])

    techniques={row:tid for tid,row in catalog()[3].items()}
    rng=SystemRandom()
    consumes=[];grants=[]
    for item,quantity,(realm,template,rate,bonus,_) in selected:
        consumes.append(dict(guid=item['guid'],count=quantity))
        if rate is None:
            for _ in range(quantity):
                grants.append(dict(template_id=template,count=1,flags=item['flags'],wenxin=draw(template,rng)))
            continue
        history=state.setdefault('fixed_identify_seen',{})
        source=str(item['template_id'])
        first,second=chapters[realm]
        pool=first|second
        seen=set(history.get(source,()))
        for _ in range(quantity):
            eligible={attr:weight for attr,weight in pool.items() if attr not in seen} or pool
            target,=rng.choices(tuple(eligible),weights=tuple(eligible.values()))
            seen.add(target)
            # Two copies of the target chapter supply the configured fixed-power technique contribution.
            other=second if target in first else first
            pair=rng.choices(tuple(other),weights=tuple(other.values()),k=2)
            attrs=[target,target,*pair] if target in first else [*pair,target,target]
            extension=dict(xinjing_id=realm,attr_ids=attrs,teji_id=techniques[realm,target,bonus],attr_rate=rate)
            grants.append(dict(template_id=template,count=1,flags=item['flags'],wenxin=extension))
        history[source]=sorted(seen)
    return dict(progress=state,costs={'silver':cost},consumes=consumes,grants=grants,
                response_after_grants=dict(kind='wenxin_identify',equipment_count=count))

def quote_decompose(role,progress,command):
    from wenxin_item import decompose_rules
    container=command['container']
    if container==2:
        inventory=role['inventory'];limit=role['bag_slots']
    elif container==COLLECTION_CONTAINER:
        inventory=role['wenxin_collection'];limit=COLLECTION_SLOTS
    else:
        return dict(progress=progress,response=[wire.decompose_result(-7822717)])
    slots=command['slots']
    if len(set(slots))!=len(slots) or any(not 0<=slot<limit for slot in slots):
        return dict(progress=progress,response=[wire.decompose_result(-7822711)])
    bag={item['position']:item for item in inventory}
    selected=[bag.get(slot) for slot in slots]
    if any(item is None or item.get('wenxin') is None for item in selected):
        return dict(progress=progress,response=[wire.decompose_result(-7822715)])
    ink_ids,yields=decompose_rules()
    counts=[0,0]
    for item in selected:
        counts[item['flags']&1]+=yields[item['template_id']]
    removed={item['guid'] for item in selected}
    updated=without_owned_items(progress,removed) if container==COLLECTION_CONTAINER else progress
    return dict(progress=updated,wenxin_consumes=sorted(removed),
                grants=[dict(template_id=tid,count=count,flags=bound)
                        for bound,(tid,count) in enumerate(zip(ink_ids,counts)) if count],
                response=[wire.decompose_result()])

def quote_collection_transfer(role,progress,command,now):
    from native_items import build_result
    from wenxin_item import realm_levels
    action=command['transfer_action']
    ordinary=[item for item in role['inventory'] if item.get('container',2)==2]
    collection=list(role['wenxin_collection'])
    lists={2:ordinary,COLLECTION_CONTAINER:collection}
    limits={2:role['bag_slots'],COLLECTION_CONTAINER:COLLECTION_SLOTS}
    occupied={c:{item['position'] for item in lists[c]} for c in (2,COLLECTION_CONTAINER)}
    moves=[];used_positions=set();used_guids=set();removed_guids=set();tid=0
    if action not in (1,6) or not command['rows']:
        return dict(progress=progress,response=[build_result(action,-7822717,0,command['callback'])])
    for row in command['rows']:
        sc,dc=row['source'],row['destination']
        if (sc,dc) not in ((2,COLLECTION_CONTAINER),(COLLECTION_CONTAINER,2)):
            return dict(progress=progress,response=[build_result(action,-7822717,0,command['callback'])])
        into=dc==COLLECTION_CONTAINER
        start=row['source_slot'];end=row['destination_slot']
        item=next((i for i in lists[sc] if i['position']==start),None)
        tid=item['template_id'] if item else 0
        if (not 0<=start<limits[sc] or not 0<=end<limits[dc]
                or (sc,start) in used_positions or row['count'] not in (0,1)):
            error=-7822711
        elif item is None or item.get('wenxin') is None or item['guid'] in used_guids:
            error=-7822715
        elif end in occupied[dc]:
            error=-7822725 if into else -120008
        elif into and role['level']<realm_levels()[item['wenxin']['xinjing_id']]:
            error=-7822706
        else:
            used_positions.add((sc,start));used_guids.add(item['guid'])
            occupied[dc].add(end)
            moves.append(dict(guid=item['guid'],from_container=sc,from_slot=start,to_container=dc,to_slot=end))
            if not into:removed_guids.add(item['guid'])
            continue
        return dict(progress=progress,response=[build_result(action,error,tid,command['callback'])])
    updated=without_owned_items(progress,removed_guids) if removed_guids else progress
    return dict(progress=updated,wenxin_moves=moves,
                response=[build_result(action,0,tid,command['callback'])])

def fusion_entry_resources(profile):
    meta=profile.get('_fusion',{});serial=meta.get('effective_serial',0)
    if not serial:return dict(entries={},rows={},differences=[])
    r=binding(serial,profile['id']);plan=r['cast_plan'];rows={}
    queue=[r['target'],*plan['stages']];index={x['id']:x for x in profile['resources']['rows']}
    while queue:
        sid=queue.pop(0)
        if sid in rows:continue
        row=copy.deepcopy(index.get(sid,catalog()['definitions'].get(str(sid))))
        if row is None:raise ValueError('Original fusion cast resource missing')
        original=catalog()['definitions'].get(str(sid),{})
        if 'functions'in original:
            row['functions']=copy.deepcopy(original['functions']);row['function_source']=copy.deepcopy(original['function_source'])
        row['functions_unknown']='functions'not in row;rows[sid]=row;queue.extend(row['subSkills']['values'])
    entries={}if plan['mode']=='direct'else{r['target']:dict(career=r['career'],name=r['name'],mode=plan['mode'],xp=False,
        stages=plan['stages'],source_skills=r['source_skills'],fusion_serial=serial,policy=plan['policy'],functions_unknown=rows[r['target']]['functions_unknown'])}
    return dict(entries=entries,rows=rows,differences=catalog()['differences'])

def adapter(role,*,profile_provider,hotbar_provider=lambda:None,clock=wall_time):
    def initial(actor,progress):
        if actor!=role['actor_id']:raise ValueError('Foreign fusion snapshot actor')
        return quote(role,profile_provider(),progress,dict(action='info',query=0),now=clock())['response']
    def quotation(current_role,progress,command,now):
        return quote(current_role,profile_provider(),progress,command,hotbar_payload=hotbar_provider(),now=now)
    def failure(command,error,progress=None,*_):
        if command['action']=='info':return []
        if command['action']=='decompose':
            return [wire.decompose_result(-7822725 if error=='Bag is full' else -7822708)]
        if command['action']=='identify':
            return [wire.identify_result(-7822725 if error=='Bag is full' else -7822708)]
        if command['action']=='train':
            return [wire.training_result(-7822708,node=command['node'])]
        if command['action']=='extract':
            from wenxin_training import extract_status
            balance,refresh=extract_status(progress or {},clock())
            return [wire.extract_result(-7822708,balance=balance,refresh_time=refresh)]
        if command['action']=='breakthrough':
            return [wire.breakthrough_result(-7822708,node=command['node'])]
        if command['action']=='reset_training':
            return [wire.reset_training_result(-7822708)]
        if command['action']=='save_loadout':
            return [wire.loadout_result(-7822708)]
        return [wire.result(command['serial'],command['op'],-120008)]
    return SimpleNamespace(REQUESTS=wire.REQUESTS,initial=initial,quote=quotation,failure=failure,
        decode_request=lambda raw,actor:wire.decode_request(int.from_bytes(raw[4:8],'big'),raw,actor))
