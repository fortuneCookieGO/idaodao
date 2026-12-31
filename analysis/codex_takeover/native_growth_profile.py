"""Fresh offline character composition from original growth resources.

The server stacking algorithm is absent. Local policy: add original level
additional rows, then Shenbing expressions, then current cultivation flats;
convert each primary delta once using the original career coefficients.
"""
import copy,json,time
try:
    from td_native_rs import clone_plain as _rs_clone_plain
except ImportError:
    _rs_clone_plain = None
from decimal import Decimal,localcontext
from dataclasses import asdict
from pathlib import Path
from functools import lru_cache
from native_attribute_units import wire_precision
from additional_attributes import normalize,level_primary_source,normalize_node_attributes,normalize_qianxiu
from native_shenbing_profile import compose_profile as shenbing_profile,resources,PRIMES

ROOT=Path(__file__).resolve().parent/'static'

def derived(profile,primary):
    _,_,_,table,_,careers=resources();result=[Decimal(0)]*169
    career=careers[profile['id']]
    for i,name in enumerate(PRIMES):
        for key,coefficient in table['coefficients_by_career'][career][name].items():
            definition=table['attribute_definitions'].get('E_RES_'+key.upper())
            if not coefficient or Decimal(str(coefficient))==0:continue
            if definition is None:raise ValueError('Missing original primary derivation')
            index=int(definition['Id'])-1
            result[index]+=Decimal(str(primary[i]))*Decimal(str(coefficient))/wire_precision(index,definition['m_fPrecision'])
    return result

def apply_sources(base,sources):
    result=_rs_clone_plain(base) if _rs_clone_plain is not None else copy.deepcopy(base);p=[Decimal(0)]*6;f=[Decimal(0)]*169;score=Decimal(0);pve=Decimal(0)
    for row in sources:
        for i,v in enumerate(row['primary']):p[i]+=Decimal(str(v))
        for i,v in enumerate(row['fight']):f[i]+=Decimal(str(v))
        score+=Decimal(str(row.get('explicit_rating',0)))
        pve+=Decimal(str(row.get('explicit_pve_rating',0)))
    d=derived(base,p)
    original=list(base.get('primary_cache',base['primary']))+[0]*8
    result['primary']=[int(Decimal(original[i])+p[i]) for i in range(6)]
    result['primary_cache']=[*result['primary'],original[6]+int(score),original[7]+int(pve)]
    result['fight']=[int(Decimal(v)+f[i]+d[i]) for i,v in enumerate(base['fight'])]
    if any(not -2**31<=v<2**31 for v in [*result['primary_cache'],*result['fight']]):raise ValueError('Growth attribute overflow')
    result['powers'][0]=result['fight'][0];result['powers'][1]=result['fight'][1]
    return result

def _lingshi_echo_sources(equipped):
    """星仪共鸣：按每组绝品词条数激活最高档，并缩放目标组灵势基础属性。"""
    from native_lingshi_catalog import tables,enum_quality,enum_slot,validate_template_item
    from additional_attributes import f32
    t=tables()
    templates={int(r['iItemId']):r for r in t['LingshiTable']}
    entries={int(r['iEntryId']):r for r in t['LingshiEntryTable']}
    groups=('SUNRISE','SUNSET','NIGHT')
    items_by_group={g:[] for g in groups}
    gold_counts={g:0 for g in groups}
    for item in equipped:
        extension=item.get('lingshi') if isinstance(item,dict) else getattr(item,'lingshi',None)
        if extension is None:continue
        template_id=item['template_id'] if isinstance(item,dict) else item.template_id
        template=templates.get(template_id)
        if template is None:continue
        validate_template_item(template_id,extension)
        try:slot=enum_slot(template['eSlotType'])
        except ValueError:continue
        group=groups[slot//4]
        items_by_group[group].append((item,extension))
        for part in extension['entries']:
            entry=entries.get(int(part['id']))
            if entry is not None and enum_quality(entry['eEntryQuality'],True)>=4:
                gold_counts[group]+=1
    result=[]
    for group in groups:
        candidates=[r for r in t['LingshiEchoTable']
                    if str(r['eSlotGroupType']).endswith('_'+group) and gold_counts[group]>=int(r['iReqEntryNum'])]
        if not candidates:continue
        row=max(candidates,key=lambda r:int(r['iEchoLevel']))
        result.append(normalize(int(row['iAttrId']),source_kind='lingshi_echo'))
        ratio=int(row['iEchoSlotRatio'])
        if ratio<=0:continue
        target=str(row['eEchoSlotGroupType']).rsplit('_',1)[-1]
        coefficient=f32(ratio/100)
        base=[]
        for item,extension in items_by_group.get(target,()):
            base.append(normalize(extension['main_attr'],scale=1+extension['refine']/1000,source_kind='lingshi_echo_main'))
            for part in extension['entries']:
                base.append(normalize(int(entries[int(part['id'])]['iAttrId']),scale=1+part['refine']/1000,source_kind='lingshi_echo_entry'))
        if not base:continue
        result.append(dict(source_key=f'lingshi_echo_ratio:{group}:{target}:{ratio}',source_kind='lingshi_echo_ratio',
                           primary=[f32(f32(sum(r['primary'][i] for r in base))*coefficient) for i in range(6)],
                           fight=[int(f32(f32(sum(r['fight'][i] for r in base))*coefficient)) for i in range(169)],
                           explicit_rating=f32(f32(sum(r.get('explicit_rating',0) for r in base))*coefficient),
                           explicit_pve_rating=f32(f32(sum(r.get('explicit_pve_rating',0) for r in base))*coefficient),
                           unresolved_nonzero=[]))
    return result


@lru_cache(maxsize=1)
def _yanxi_add_attr_ids():
    from xinfa_catalog import rows,integer
    return frozenset(integer(r,'m_nAddAttrID') for r in rows('XinFa2YanxiTable') if integer(r,'m_nAddAttrID'))


@lru_cache(maxsize=2048)
def _bundle_safe_row(aid):
    # Only group rows whose standalone bundle result is byte-identical to single-row normalize;
    # this excludes rows with unresolved/unmapped fields while keeping their legacy per-row path.
    from additional_attributes import normalize_additional_bundle
    aid=int(aid)
    n=normalize(aid,scale=1)
    if n['unresolved_nonzero']:return False
    b=normalize_additional_bundle([aid],{},scale=1)
    return n['primary']==b['primary'] and n['fight']==b['fight'] and n['explicit_rating']==b['explicit_rating'] and n['explicit_pve_rating']==b['explicit_pve_rating']


def cultivation_sources(progress,equipped=(),xinfa_fragments=(),*,career):
    import xinfa_attributes,jingmai_catalog,jingmai_gems,native_jingwei_catalog
    sources=[];xinfa=progress.get('xinfa',{});jingmai=progress.get('jingmai',{})
    from additional_attributes import normalize_additional_bundle
    # Native client 0x336d5f0/0x3359d10 merges scaled rows in float32 first and truncates once;
    # grouping Yanxi and canpian prime/sub rows per slot avoids per-row wire/int truncation eating
    # 1~4% of the slot efficiency (e.g. 30% slot previously yielded only ~28.7% Yanxi gongli).
    v2_slots={str(k) for k in xinfa.get('pages_new',{}).get(str(xinfa.get('page',0)),{})}
    yanxi_ids=_yanxi_add_attr_ids();yanxi_groups={}
    for source in xinfa_attributes.sources(xinfa,jingmai)['sources']:
        weight=source['weight']
        if ('attr_id' in source and source['source']=='equipped' and str(source.get('slot')) in v2_slots
                and source['attr_id'] in yanxi_ids and _bundle_safe_row(source['attr_id'])):
            yanxi_groups.setdefault((int(source['slot']),str(weight)),[]).append(source['attr_id'])
        elif 'attr_ids' in source:
            sources.append(normalize_additional_bundle(source['attr_ids'],source.get('node_attributes'),scale=weight,source_key='xinfa2_base:'+str(source.get('slot',0))))
        elif 'attr_id' in source:sources.append(normalize(source['attr_id'],scale=weight,source_kind='xinfa_'+source['source']))
        elif 'raw_attributes' in source:sources.append(normalize_node_attributes(source['raw_attributes'],scale=weight,source_key='xinfa_nodes:'+str(source['slot'])))
        elif 'common' in source:sources.append(normalize_qianxiu(source['common'],scale=weight,source_key='xinfa_potential:'+str(source['slot'])))
        else:
            p=source['primary'];sources.append(dict(primary=[int(Decimal(str(v))*Decimal(weight)) for v in p[:6]],fight=[0]*169,explicit_rating=int(Decimal(str(p[6]))*Decimal(weight))))
    for (slot,weight),aids in yanxi_groups.items():
        sources.append(normalize_additional_bundle(aids,{},scale=weight,source_key=f'xinfa_yanxi:{slot}'))
    from native_canpian import attribute_sources as canpian_sources
    canpian_groups={}
    for source in canpian_sources(xinfa,[asdict(item)for item in xinfa_fragments],jingmai)['sources']:
        if source['source'] in ('canpian_prime','canpian_sub') and _bundle_safe_row(source['attr_id']):
            canpian_groups.setdefault((source['source'],int(source['slot']),str(source['weight'])),[]).append(source['attr_id'])
        else:
            sources.append(normalize(source['attr_id'],scale=source['weight'],source_kind=source['source']))
    for (kind,slot,weight),aids in canpian_groups.items():
        sources.append(normalize_additional_bundle(aids,{},scale=weight,source_key=f'{kind}:{slot}'))
    sources.append(normalize_node_attributes(jingmai_catalog.attributes(jingmai),source_key='jingmai_nodes'))
    sources.append(normalize_node_attributes(jingmai_gems.attributes(jingmai),source_key='jingmai_gems'))
    sources.extend(native_jingwei_catalog.attribute_sources(progress.get('jingwei',{})))
    from native_lingshi_catalog import tables,validate_template_item
    entries={int(r['iEntryId']):r for r in tables()['LingshiEntryTable']}
    for item in equipped:
        extension=getattr(item,'lingshi',None)
        if extension is None:continue
        validate_template_item(item.template_id,extension)
        sources.append(normalize(extension['main_attr'],scale=1+extension['refine']/1000,source_kind='lingshi_main'))
        for entry in extension['entries']:
            sources.append(normalize(int(entries[entry['id']]['iAttrId']),scale=1+entry['refine']/1000,source_kind='lingshi_entry'))
    from lingshi_features import feature_effect_ids
    for aid in feature_effect_ids(progress.get('lingshi',{}),[asdict(item) for item in equipped]):
        sources.append(normalize(aid,source_kind='lingshi_feature'))
    sources.extend(_lingshi_echo_sources(equipped))
    longzhu=progress.get('longzhu',{})
    if longzhu.get('slots'):
        from native_longzhu import normalize as normalize_longzhu
        longzhu=normalize_longzhu(longzhu,career)
        from native_equipment_growth import jinggong_sources,zhuomo_white_candidate
        from equipment_attributes import select_equipment
        from equipment_state import active_container
        from native_equipment_catalog import catalog as equipment_catalog
        worn=select_equipment(equipped,active_container(progress.get('equipment',{})))
        pvp_positions={item.position for item in worn if equipment_catalog().row(item.template_id)['equip_type']==2}
        sources.extend(row for row in jinggong_sources(longzhu)if row['slot']in pvp_positions)
        sources.extend(zhuomo_white_candidate(longzhu,equipped,active_container=active_container(progress.get('equipment',{}))))
        from native_fumo import sources as fumo_sources
        sources.extend(fumo_sources(longzhu,equipped,career,active_container=active_container(progress.get('equipment',{}))))
        if any(tid for row in longzhu['slots']for _,tid in row['langwen']):
            from langwen_advanced import sources as langwen_sources
            from native_langwen_quality import qualities
            sources.extend(langwen_sources(longzhu,qualities()))
    from native_longzhu import effects as longzhu_effects
    for effect in longzhu_effects(longzhu,career):
        sources.extend(normalize(aid,source_kind='legacy_longzhu') for aid in effect['attr_ids'])
    return sources

@lru_cache(maxsize=1)
def heart_metadata():
    return json.loads((ROOT/'xinfa/skill_metadata_runtime.json').read_text(encoding='utf-8'))['rows']

def compose_profile(base,state,*,cultivation=None,shenbing=None,equipped=None,identity=None,music_now_ms=None,xinfa_fragments=None,
                    fashion_now=None,manor_imprints=(),manor_commander=(),title_primary=True):
    if base.get('_growth_composed') or base.get('_shenbing_composed'):raise ValueError('Growth composition requires fresh career profile')
    from native_career_description_gate import project as description_release_profile
    base=description_release_profile(base)
    progress=state.cultivation if cultivation is None else cultivation
    weapon=state.shenbing if shenbing is None else shenbing
    level=level_primary_source(base['id'],base['level'])
    scoring_enhanced=apply_sources(base,[level])
    from story_opening import tutorial_base_profile
    enhanced=tutorial_base_profile(scoring_enhanced,state)
    profile=shenbing_profile(enhanced,weapon)
    worn=state.equipped if equipped is None else equipped
    fragments=getattr(state,'xinfa_fragments',())if xinfa_fragments is None else xinfa_fragments
    sources=cultivation_sources(progress,worn,fragments,career=base['id'])
    _attr_now=time.time() if fashion_now is None else fashion_now
    from gift_attr_food_mobao_rules import state_sources as gift_state_sources
    sources.extend(gift_state_sources(state,_attr_now,profile['primary']))
    from xinfa_passive_buff_rules import add_sources as xinfa_passive_add_sources
    sources.extend(xinfa_passive_add_sources(progress.get('xinfa',{})))
    achievement_attributes=set();title_refs={};primary_title_refs={}
    if getattr(state,'achievements',None):
        from achievement_progress import attribute_sources
        awards=attribute_sources(state)
        sources.extend(awards)
        achievement_attributes={row['row_id']for row in awards}
        from native_title_attributes import references as title_references,sources as title_sources
        title_now=time.time()if fashion_now is None else fashion_now
        title_refs=title_references(state,title_now)
        if title_refs:sources.extend(title_sources(title_refs))
        if title_primary:
            from native_title_attributes import primary_references
            primary_title_refs=primary_references(state,title_now)
    from native_cloud_city_bag import exchange_count
    yunshu = exchange_count(getattr(state,'gm_history',{}))
    if yunshu:
        sources.append(dict(primary=[yunshu]*5+[0],fight=[0]*169,source_key='cloud_city_yunshu'))
    bookshelf = getattr(state, 'legacy_house', {}).get('bookshelf')
    if bookshelf and (bookshelf['collected'] or bookshelf.get('studied')):
        from housing_legacy_bookshelf import collection_attributes
        values = collection_attributes(bookshelf['collected'], bookshelf.get('studied'))
        sources.append(dict(primary=values, fight=[0]*169, source_key='legacy_house_bookshelf'))
    training=progress.get('fusion',{}).get('training')
    if training is not None:
        from wenxin_training import sources as wenxin_training_sources
        sources.extend(wenxin_training_sources(training,base['level']))
    loadout=progress.get('fusion',{}).get('loadout')
    if loadout is not None:
        from wenxin_item import attribute_sources as wenxin_sources
        sources.extend(wenxin_sources(loadout,state.wenxin_collection,level=base['level']))
    from native_zhenpai import attribute_sources as zhenpai_attributes,passive_sources as zhenpai_passives
    sources.extend(zhenpai_attributes(progress.get('zhenpai',{}),base['id'],claimed_attributes=achievement_attributes))
    from native_affix import attribute_sources as affix_attributes
    sources.extend(affix_attributes(progress.get('affix',{})))
    from equipment_attributes import sources as equipment_sources
    from equipment_state import active_container
    sources.extend(equipment_sources(worn,base['id'],base['level'],active_container=active_container(progress.get('equipment',{}))))
    children=getattr(state,'children',None)
    partners=getattr(state,'partners',None)
    if partners is not None:
        from native_partner_growth import attribute_sources as partner_attributes
        sources.extend(partner_attributes(partners))
    if children is not None:
        from child_skill_books import collection_attributes, equipped_attributes
        sources.extend(equipped_attributes(children))
        if children['skills']['collect_value']>0:
            sources.append(collection_attributes(children['skills']['collect_value']))
    identity_progress=getattr(state,'identity',{}) if identity is None else identity
    identity_core=identity_progress.get('core',{})
    identity_mods=None;rating_sources=list(sources)
    sources.extend(zhenpai_passives(progress.get('zhenpai',{}),base['id']))
    if any(r.get('talents') for r in identity_core.get('identities',())):
        from identity_effects import compose_sources
        identity_mods=compose_sources(identity_core)
        sources.extend(identity_mods['sources']);rating_sources.extend(identity_mods['rating_sources'])
    # Completed solo performances are temporary role leases. Project them into
    # this profile once; they never become permanent growth/rating input.
    music_gain=identity_progress.get('activities',{}).get('music_local_gain')
    if music_gain:
        from identity_music_local_gain import for_scene
        now_ms=int(time.time()*1000) if music_now_ms is None else music_now_ms
        music=for_scene(music_gain,actor=music_gain['actor'],scene='profile-composition',now_ms=now_ms)
        sources.extend(music['sources'])
    profile=apply_sources(profile,sources)
    from xinfa_passive_buff_rules import project as xinfa_passive_project
    profile=xinfa_passive_project(profile,progress.get('xinfa',{}))
    if title_refs:profile['_title_wear_buffs']=title_refs
    from xinfa_skills import equipped_skills
    learned=equipped_skills(progress.get('xinfa',{}))
    if learned or identity_mods:
        from native_skill_entries import entries_for_skills
        _,effects,*_=resources()
        rows=[*profile['resources']['rows'],*heart_metadata()]
        identity_skills=identity_mods['skills'] if identity_mods else []
        if identity_skills:
            from identity_effects import metadata_rows,resources as identity_resources
            rows.extend(metadata_rows(identity_skills))
            effects={**effects,**identity_resources()['skills']}
        entries=entries_for_skills([*profile['skills'],*learned,*identity_skills],effect_skills=effects,career_resources={'rows':rows})
        profile['skills']=[e.skill_id for e in entries];profile['skill_entries']=[asdict(e) for e in entries]
        profile['resources']=dict(profile['resources'],rows=rows)
    profile['_growth_composed']=True
    profile['_growth_policy']='level-additional_then-shenbing_then-cultivation_primary-once-v1'
    profile['_growth_sources']=[dict(source_key=r.get('source_key'),row_id=r.get('row_id'),unresolved=r.get('unresolved_nonzero',[])) for r in [level,*sources]]
    # Skill decorators are distinct from learned skills and appearance FX.
    #1B8 replaces the full set; retain base sources and add owned hearts only.
    from native_longzhu import effects as longzhu_effects
    from deco_protocol import merge_deco_ids
    hearts=longzhu_effects(progress.get('longzhu',{}),base['id'])
    from knack_state import active_deco_ids
    from native_knack_effects import expand_groups
    knack_groups=active_deco_ids(progress.get('knack',{}),base['id'],base['level'])
    knack=expand_groups(knack_groups)
    identity_deco=()
    if identity_core.get('identities'):
        from identity_effects import deco_ids
        identity_deco=deco_ids(identity_core)
    from native_xinfa_combat import xinfa_potential_deco_ids
    xinfa_deco=xinfa_potential_deco_ids(progress.get('xinfa',{}))
    profile['deco_ids']=list(merge_deco_ids(base.get('deco_ids',()),*[row['deco_ids'] for row in hearts],knack,identity_deco,xinfa_deco))
    profile['_xinfa_potential_deco_ids']=list(xinfa_deco)
    profile['_identity_deco_ids']=list(identity_deco)
    profile['_identity_active_skills']=identity_mods['active_pending'] if identity_mods else []
    profile['_knack_deco_ids']=knack
    profile['_knack_deco_groups']=knack_groups
    profile['_longzhu_effects']=hearts
    profile['_legacy_longzhu_deco_groups']=sorted({gid for r in hearts for gid in r.get('deco_groups',())})
    # Score only the original eligible Shenbing operations; combat effects
    # marked NotAffectZhanli remain in gameplay but never enter score inputs.
    scored=apply_sources(shenbing_profile(scoring_enhanced,weapon,rating_only=True),rating_sources)
    from native_ratings import make_basis,add_source
    profile['_rating_basis']=add_source(make_basis([0]*6,[0]*169),name='level-and-current-growth',primary=scored['primary'],
        fight=scored['fight'],gongli=scored['primary_cache'][6],zhanli=scored['primary_cache'][7])
    from native_ratings import ratings,apply_ratings
    # Numeric effects follow only committed, currently selected decorators.
    # This derives skill rows once; character statistics and learning remain
    # owned by their original composition paths.
    from native_career_enhancements import enhance_profile
    from native_offline_learning import decorate_profile
    from native_fusion import compose_profile as fusion_profile
    from career_transfer_skills import flight_unlocks
    book_progress=getattr(state,'skill_books',{})
    story=getattr(state,'story_opening',{})
    from story_skill_rewards import project as project_story_skills
    profile=project_story_skills(profile,story)
    from story_opening import story_path
    from travel_state import school_flight_career
    lesson={11:(2666,1),12:(17956,2),13:(17171,2)}.get(profile['id'])
    story_flight=school_flight_career(getattr(state,'travel',{}).get('instance'))==profile['id']
    if story and lesson:
        quest=story['quest']
        path=story_path(quest,story.get('route'))
        stage,trained=lesson
        story_flight=quest==stage and story['bits']>=trained or stage in path[:path.index(quest)]
    learned=decorate_profile(enhance_profile(apply_ratings(profile,ratings(profile))),
                             known_unlocks=flight_unlocks(state,profile['id']),story_flight=story_flight)
    from native_story_quick import completed_ids as quick_completed_ids
    finished=set(quick_completed_ids(getattr(state,'story_quick',{})))
    if story and 'route' in story:
        path=story_path(story['quest'],story['route'])
        finished.update(path[:path.index(story['quest'])])
    # 原杭州5421发放修为表51的一级“高跳-入口”。
    if 5421 in finished and 1102090 not in learned['skills']:
        from skill_protocol import SkillEntry
        learned['skills'].append(1102090)
        learned['skill_entries'].append(asdict(SkillEntry(1102090,1,1102090)))
        learned['skill_names']['1102090']='高跳-入口'
    from native_shenbing_entry import profile_decorators
    from native_shenbing_active import project as project_shenbing_active
    from native_changsheng_primary_balance import project as project_changsheng_primary
    from native_equipment_effects import project as project_equipment
    learned=project_equipment(learned,worn,active_container(progress.get('equipment',{})),zhenpai=progress.get('zhenpai',{}))
    result=project_changsheng_primary(project_shenbing_active(profile_decorators(fusion_profile(learned,progress.get('fusion',{})),weapon),weapon))
    from native_shenwei_description_source import project_profile as project_shenwei_passive
    from literal_skill_books import project as project_literal_books
    result=project_literal_books(project_shenwei_passive(result),book_progress,state=state,now=fashion_now)
    # 原 SkillData 900006 的组号、等级和技能号。离线只同步归属，实际劫镖仍需时装和其他玩家镖车。
    if 9001 in finished and all(entry['group_id']!=900006 for entry in result['skill_entries']):
        from skill_protocol import SkillEntry
        result['skill_entries'].append(asdict(SkillEntry(900006,1,900006)))
    if manor_imprints:
        from family_manor_imprints import project_profile
        result=project_profile(result,manor_imprints)
    if manor_commander:
        from family_tech import commander_attributes
        result=apply_sources(result,[commander_attributes(manor_commander)])
        result['_manor_commander_ranks']=manor_commander
    if title_primary:
        from native_title_attributes import project_primary
        result=project_primary(result,primary_title_refs)
    from skill_grant_extras import apply_profile_extras
    result=apply_profile_extras(result,getattr(state,'children',None))
    return result

def lingshi_power(profile,attr_ids):
    """Item score uses the same original career coefficients as character UI."""
    sources=[normalize(aid,source_kind='lingshi_score') for aid in attr_ids]
    return _item_source_power(profile,sources)

def _item_source_power(profile,sources):
    empty=_rs_clone_plain(profile) if _rs_clone_plain is not None else copy.deepcopy(profile);empty['primary']=[0]*6;empty['primary_cache']=[0]*8
    empty['fight']=[0]*169;empty['powers']=[0]*15
    score_profile=apply_sources(empty,sources)
    score_profile['_rating_basis']={'policy':'source-aware-v1','primary':score_profile['primary'],
        'fight':score_profile['fight'],'gongli':score_profile['primary_cache'][6],'zhanli':score_profile['primary_cache'][7]}
    from native_ratings import ratings
    return ratings(score_profile)['gongli']

def lingshi_item_power(profile,template_id,extension):
    from native_lingshi_catalog import validate_template_item,tables
    validate_template_item(template_id,extension)
    entries={int(row['iEntryId']):row for row in tables()['LingshiEntryTable']}
    parts=[(extension['main_attr'],extension['refine'])]
    parts.extend((int(entries[part['id']]['iAttrId']),part['refine']) for part in extension['entries'])
    sources=[normalize(aid,scale=(1000+refine)/1000,source_kind='lingshi_item_score') for aid,refine in parts]
    return _item_source_power(profile,sources)
