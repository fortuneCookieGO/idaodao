"""Socket-owner adapter for explicitly reconstructed career entry families.

Only original leaf coefficients enter the existing damage calculator. Entry
and phase Store proposals commit before owned transient statuses advance.
No hidden child is learned, no arbitrary client child becomes an authority.
"""
import copy,hashlib,math,os,struct,time
from dataclasses import replace
from native_entry_skills import POLICY,CONTROL,fields,damaging,healing
from native_dungeon_damage import quote_player_attack,catalog_from_profile,DamageRejected,damage_row
from native_dungeon_packets import append_damage_feedback,build_unit_powers,build_unit_dead,build_npc_stop
from native_skill_cooldowns import binding as cd_binding,build_skill_cooldown
from skill_support import build_cast_failure
from native_purchase_store import copy_store_draft
import dungeon_journal
from native_career_action_read import active as action_read,now as action_now

def controller(r):
    active=getattr(r.c,'active',())or[]
    return getattr(active[0],'entry_skills',None)if active else None
def _snapshot(r,request,*,npc_position_at=None,self_only=False):
    e=controller(r)
    if e is None or e.actor!=r.mall.actor or r.c.profile['id']!=e.profile['id']or not r.c.scene_ready:raise ValueError('entry_role_scene_unavailable')
    if not request.get('observe_only')and not e.handles(request['spell']):raise ValueError('entry_not_learned')
    if r.store.state.powers[0][0]<=0:raise ValueError('player_dead')
    private=r.active();ctx=r.context if private else None;cosmetic=None
    if r.context and not private:
        from fashion_private_scene import context as fashion_room_context
        cosmetic=fashion_room_context(r,e,request)
        if cosmetic is None:raise ValueError('entry_instance_loading')
        ctx=cosmetic;private=True
    location=r.store.state.travel.get('location')or{}
    mid=ctx['map_id']if ctx else location.get('map_id');scene=r.c.npcs.scene
    if not mid and not private and r.c.scene_ready:
        travel=getattr(r.c,'travel',None);current=getattr(travel,'location',None)
        candidate=current.get('map_id')if isinstance(current,dict)else None
        if type(candidate)is int and candidate>0 and candidate==getattr(r.c.npcs,'map_id',None):mid=candidate
    if not mid:raise ValueError('entry_map_unavailable')
    action_view=action_read(r)
    native=r.entry_sample(scene,r.mall.actor,mid)
    if not native:raise ValueError('fresh_native_position_unavailable')
    cosmetic_battle=None
    if cosmetic is not None:
        from fashion_private_scene import battle as fashion_room_battle
        cosmetic_battle=fashion_room_battle(e,request['spell'],native,observe_only=request.get('observe_only')is True)
    image_cast=r.casts.get((request.get('spell'),request.get('flow')))
    from native_career_image_entry import target as image_target,context as image_context
    requested_target=image_target(image_cast,request.get('target',0))
    from native_dungeon_units import target as unit_target,request_target,position as unit_position
    if not requested_target and image_cast is not None:
        requested_target=request_target(image_cast['request'])
    # 自身拆招、回内息和解控后撤，不以界面选中或隐式首领为目标。
    from native_taibai_current_source import self_cast as taibai_self_cast
    taibai_self=taibai_self_cast(e.profile,request.get('spell'))
    if taibai_self:requested_target=0
    from native_dungeon_shenwumen_bamen import ShenwumenBamen
    bamen=(r.document_mechanics if type(r.document_mechanics)is ShenwumenBamen else None)
    if bamen is not None:
        node=bamen.nodes.get(requested_target)
        if node is not None and (not node['visible'] or node['hp'][0]<=0):
            raise ValueError('八门护法已离场，不能继续作为攻击目标')
    if (request.get('spell')==18103001 and e.profile['id']==0 and e.profile.get('_description_semantics_enabled')is True
        and not request.get('observe_only') and not requested_target):
        raise ValueError('target_required')
    from native_career_image_remote import cast_selection as remote_selection
    remote=remote_selection(r,e,request.get('spell'),request.get('flow'))
    from native_tianxiang_fusion import stopping as liufeng_stopping
    if liufeng_stopping(e,request.get('spell')):requested_target=0
    from native_longshou_party_combat import service as shared_service,entry_target as shared_entry_target
    shared=shared_service(r)if private else None
    shared_npc=shared.member.encounter.npc if shared is not None else None
    observing_empty=shared_npc is not None and shared_npc['hp'][0]<=0 and request.get('observe_only') and not requested_target
    shared_actor=shared_npc['actor']if shared_npc is not None and not observing_empty else 0
    from native_zhenwu_self_request import owns as self_request_owned
    self_owned=self_only or self_request_owned(e,image_cast,request.get('spell')) or taibai_self
    training_wave=False
    training_cast=False
    training_hint=''
    if private and mid==12303:
        from story_tangmen import PUPPET_XP,puppet_wave
        training_wave=puppet_wave(r) is not None
        training_cast=training_wave and request.get('spell')==PUPPET_XP
        training_hint='傀儡试炼请使用万点繁星'
    if private and mid==13555:
        from story_yushan import XP
        training_wave=r.school_event.training()
        training_cast=training_wave and request.get('spell')==XP
        training_hint='玉山授招请使用沧溟九歌'
    if private and mid==13901:
        from story_chonghua import XP
        training_wave=r.school_event.training()
        training_cast=training_wave and request.get('spell')==XP
        training_hint='杀意教学请使用重华乱舞'
    if private and mid==14302:
        from story_wuyue import XP
        training_wave=r.school_event.training()
        training_cast=training_wave and request.get('spell')==XP
        training_hint='杀意教学请使用五仙灭地'
    # 归玄原SD_SELF入口：界面选中不成为持续剑气的目标锁。
    self_owned=self_owned or training_cast or (e.profile['id']==0 and request.get('spell')==18112101
        and e.profile.get('_description_semantics_enabled')is True)
    selected_npc=None
    if self_owned:
        requested_target=0;b=None
        encounter=shared.member.encounter.npc if shared is not None else r.boss
        encounter_battle=bool(encounter and encounter.get('aggro'))
    else:
        if shared_actor:selected_npc=shared_entry_target(r,requested_target or shared_actor)
        b=selected_npc.before if selected_npc is not None else unit_target(r,requested_target)if private and shared is None else None
    from native_zhenpai_recast import input_owned as town_root
    if b is not None and b['hp'][0]<=0 and town_root(e,request.get('spell')):requested_target=0;b=None
    target=b['actor']if b and b['hp'][0]>0 else None
    from native_dungeon_huawuque import current as wuque_current
    wuque=wuque_current(r) if private else None
    if wuque is not None and b is wuque.boss and wuque.realm.hidden:target=None
    if private and target and not requested_target:
        from native_dungeon_rongsuwen import current as rong_current
        if rong_current(r) is not None and rong_current(r).saved['phase'] in ('done','closed'):target=None
        from native_dungeon_wanchunliu import current as wan_current
        if wan_current(r) is not None and wan_current(r).saved['phase'] in ('done','closed'):target=None
        from native_dungeon_tujiaojiao import current as tu_current
        if tu_current(r) is not None and tu_current(r).saved['phase'] in ('done','closed'):target=None
        from native_dungeon_yannantian import current as yan_current
        if yan_current(r) is not None and yan_current(r).saved['phase'] in ('done','closed'):target=None
        from native_dungeon_jiangxiaoyu import current as jiang_current
        if jiang_current(r) is not None and jiang_current(r).saved['phase'] in ('done','closed'):target=None
        from native_dungeon_zhangjing import current as zhang_current
        zhang = zhang_current(r)
        if zhang is not None and zhang.saved['phase'] in ('done','closed'):target=None
        from native_dungeon_liqinglian import current as li_current
        if li_current(r) is not None and li_current(r).saved['phase'] in ('done','closed'):target=None
        from native_dungeon_quwuyi import Quwuyi
        mechanic=getattr(r,'document_mechanics',None)
        if type(mechanic)is Quwuyi and not mechanic.target_allowed(b):target=None
        from native_dungeon_zhuque import ZhuQue
        if type(mechanic)is ZhuQue and not mechanic.planes.target_allowed(b['actor']):target=None
        from native_dungeon_xianhe import Xianhe
        if type(mechanic)is Xianhe and not b['visible']:target=None
        from native_dungeon_jiaowang import Jiaowang
        from native_dungeon_conglongyu import Conglongyu
        from native_dungeon_sisters import Sisters
        from native_dungeon_heloumingyue import Heloumingyue
        if type(mechanic)in(Jiaowang,Conglongyu,Sisters,Heloumingyue):
            projected=r._npc(b)
            if not projected.visible or not projected.enemy:target=None
    from native_dungeon_jiangxiaoyu import current as jiang_target_current
    from native_dungeon_zhangjing import current as zhang_target_current
    from native_dungeon_weiwuya import current as wei_target_current
    from native_dungeon_yannantian import current as yan_target_current
    if private and target and (yan_target_current(r) is not None or jiang_target_current(r) is not None or zhang_target_current(r) is not None
                               or wei_target_current(r) is not None):
        if not r._npc(b).enemy:target=None
    from native_dungeon_juezhi import unfinished as juezhi_unfinished
    if private and not self_owned and not observing_empty and b is not r.boss and r.boss and r.boss['hp'][0]<=0 and not juezhi_unfinished(r):raise ValueError('boss_encounter_complete')
    from native_career_entity_runtime import friend_target
    friend=friend_target(r,e,request.get('spell'),0 if liufeng_stopping(e,request.get('spell'))else request.get('target',0),flow=request.get('flow'))
    if r.intros and r.boss and r.intros.blocked(r.boss['row']['boss_id']):raise ValueError('boss_introduction')
    if requested_target and (target or private)and requested_target!=target and friend is None and remote is None:raise ValueError('foreign_selected_target')
    if friend is not None:target=friend['actor']
    powers=copy.deepcopy(r.effect.powers);powers.update(r.store.state.powers)
    physical=tuple(native['physical_position'])+(native['position'][3],)
    context=dict(scope=(r.mall.actor,mid,scene,ctx['id']if ctx else 0),powers=powers,target=target,target_is_player=False,target_is_boss=bool(b and b.get('target_is_boss',True)),
        distance=0,position=physical,
        wire_position=tuple(native['position']),battle=cosmetic_battle if cosmetic is not None else encounter_battle if self_owned else bool(b and b.get('aggro')),private=private)
    if action_view is not None:context=action_view.context(context)
    if private and target and request.get('spell')==18108001 and image_cast is not None and not request_target(image_cast['request']):
        context['heguang_implicit_target']=True
    if training_cast:context['story_training_cast']=True
    elif training_wave:context['story_training_hint']=training_hint
    if target:
        dest=friend['position'] if friend else selected_npc.physical if selected_npc is not None else unit_position(b,action_now(r) if action_view is not None or npc_position_at is None else npc_position_at)[0]
        context.update(target_powers={0:tuple(friend['hp']if friend else b['hp'])},target_position=dest,
                       distance=math.dist(physical[:3],dest[:3]))
    if private and npc_position_at is not None:context['_npc_position_at']=npc_position_at
    if friend is not None:context.update(original_owned_sister_target=True,target_is_enemy=False,target_is_boss=False)
    context=image_context(image_cast,context,root=request.get('spell'),flow=request.get('flow'))
    if e.common and e.common_entries:context['equipment']=e.common.equipment_snapshot(r.store.state,now=r.store.wall_clock())
    if action_view is not None:
        from native_career_cast_bridge import bind_owner
        bind_owner(r,e,context)
        # Historical geometry is not a newly received native posture proof.
        # Retain observed facts under their own original time/position only.
        if action_view.observation is not None:
            observed=action_view.observation.facts()
            context['action_native_observation']=observed
            if observed['available']:
                for key in ('original_native_is_air','native_height','native_position_sequence','native_air_landing_sequence','native_air_takeoff_at'):
                    if key in observed['values']:context[key]=observed['values'][key]
        return context
    context['native_status']=copy.deepcopy(native.get('native_status',{}))
    context['native_position_sequence']=native.get('placement_sequence',0)
    from fashion_moon_rest import ROOT as MOON_REST
    if request.get('spell')==MOON_REST:context['moon_rest_sign_in_total']=r.store.state.welfare['total']
    facts=getattr(r.c,'skill_facts',None)
    if facts is not None:
        context['native_grounded']=facts.grounded(context['scope'],native)
        if hasattr(facts,'height'):context['native_height']=facts.height(context['scope'],native)
    from native_air_fact import project as project_air
    from native_career_cast_bridge import bind_owner
    bind_owner(r,e,context)
    from native_facing_fact import project as project_facing
    from native_follow_mode_fact import project as project_follow
    from fashion_paired_flight import project_idle
    context=project_idle(context,native)
    return project_follow(project_facing(project_air(context,native),native),native)
def _metadata(e,spell):
    row=e.row(spell);cd=row.get('cdLength',0);mp=row.get('costMP',0)
    if type(cd)not in(int,float)or not math.isfinite(cd)or cd<0:raise ValueError('Original cooldown invalid')
    if type(mp)is not int or mp<0:raise ValueError('Original MP cost invalid')
    return mp,int(min(2**31-1,cd))


def air_rush_cost(e,context):
    amount,_=_metadata(e,1103200)
    current,maximum=context['powers'][1]
    if current<amount:raise ValueError('insufficient_mp')
    return current-amount,maximum

def shared_entry_binding(owner, entry, binding, context, flow=None):
    from native_bianfu_entry import allows_recast as bianfu_cancel
    if bianfu_cancel(entry, context['scope'], binding['id']):
        return dict(binding, groups=[])
    from native_skill_cooldowns import effective_gcd_groups
    groups = effective_gcd_groups(entry.row(binding['id']), binding['groups'])
    if binding['id'] == 18108001:
        from native_player_combat_heguang import routed, ORIGINAL_GCD, POJUN_REPLACEMENT, POJUN_REPLACEMENT_GCD
        native = routed(entry, context['scope'], flow)
        if native:
            selected = POJUN_REPLACEMENT_GCD if native == POJUN_REPLACEMENT else ORIGINAL_GCD
            groups = [dict(id=group, duration_ms=ms, factor=factor)
                      for group, ms, factor in selected]
    root = binding['id']
    if root == 16101001:
        from native_career_manual_groups import lease, spec
        manual = spec(entry, root)
        if manual is not None:
            continuation = lease(entry, root, context['scope'], action_now(entry))
            index = continuation[1]['next_index'] if continuation else 0
            child, = manual['groups'][index]
            extra = {}
            if continuation and os.environ.get('TD_FAST_MOVEMENT') == '1':
                # 天峰续段预输入容差：覆盖子段动作解锁到公共调息到期的衔接窗，避免2~5段被误拒。
                from native_career_cast_bridge import TIANFENG_PRECAST_TOLERANCE
                extra['precast_tolerance'] = TIANFENG_PRECAST_TOLERANCE
            return dict(binding, id=child, groups=effective_gcd_groups(entry.stage_row(root, child), []), martial=True, **extra)
    from native_career_sequence import allows_recast
    recast = bool(groups) and allows_recast(entry, context['scope'], root)
    if root == 16113001 and os.environ.get('TD_FAST_MOVEMENT') == '1':
        # 雨落云飞：根行组 0 为 0ms，实时模式下发子段真实公共调息（一段 860ms/武曲 600ms + 组9 400/500ms；二段 1100ms + 组9 460ms），对齐小爱实测。
        child = 16113201 if recast else 16113101
        stage_groups = effective_gcd_groups(entry.stage_row(root, child), [])
        return dict(binding, id=child, groups=stage_groups, martial=True)
    if root == 15301001:
        # 云龙五现：实时模式下不发送入口组 79 (10800ms) 以免客户端 10.8s 锁键打不出后四段；
        # 非实时模式保留原合同测试行为。
        index = entry.state['career_semantics']['2']['statuses']['cloud_combo']['index'] if recast else 0
        child = entry.row(root)['subSkills']['values'][index]
        stage_groups = effective_gcd_groups(entry.stage_row(root, child), [])
        if not recast and os.environ.get('TD_FAST_MOVEMENT') != '1':
            stage_ids = {g['id'] for g in stage_groups}
            stage_groups.extend(g for g in groups if g['id'] not in stage_ids)
        return dict(binding, id=child if recast or os.environ.get('TD_FAST_MOVEMENT') == '1' else root, groups=stage_groups, martial=True)
    if root == 15306001 and os.environ.get('TD_FAST_MOVEMENT') == '1':
        # 伏龙枪：使用子段原表公共调息（一段 430ms，二段 450ms + 组4 1000ms），
        # 避免根行全 0ms 导致无限连发自断动画且二段后无回气间隔。
        fulong = (entry.state or {}).get('career_semantics', {}).get('2', {}).get('statuses', {}).get('fulong_combo')
        now_t = action_now(entry)
        stage_idx = fulong['index'] if fulong and now_t < fulong.get('until', 0) else 0
        if stage_idx == 0:
            return dict(binding, id=15306101, martial=True, groups=[
                dict(id=0, duration_ms=430.0, factor=1.0),
                dict(id=4, duration_ms=0.0, factor=1.0),
            ])
        return dict(binding, id=15306201, martial=True, groups=[
            dict(id=0, duration_ms=450.0, factor=1.0),
            dict(id=4, duration_ms=1000.0, factor=1.0),
        ])
    if root == 15303001 and os.environ.get('TD_FAST_MOVEMENT') == '1':
        # 断龙枪追加释放：保留不被前驱组1/组3卡住特性，对齐原表及小爱实测（组0 1000ms、系数 0.8，组9 360ms）。
        followup = (entry.state or {}).get('career_semantics', {}).get('2', {}).get('statuses', {}).get('dragon_followup')
        if followup and action_now(entry) < followup.get('until', 0):
            return dict(binding, id=15303101, martial=True, groups=[
                dict(id=0, duration_ms=1000.0, factor=0.8),
                dict(id=9, duration_ms=360.0, factor=0.0),
            ])
    if root == 15307001 and not recast and os.environ.get('TD_FAST_MOVEMENT') == '1':
        # 天龙扑月蓄力释放（非瞬发/非二段）：组0 补齐至 800ms 对齐蓄力时长与小爱实测，防止 380ms 抢跑自断蓄力。
        sw = (entry.state or {}).get('career_semantics', {}).get('2', {})
        counters = sw.get('counters', {})
        statuses = sw.get('statuses', {})
        now_t = action_now(entry)
        is_instant = (
            bool(counters.get('arrow_instant_sky'))
            or any(now_t < statuses.get(k, {}).get('until', 0) for k in ('instant_sky', 'tiger_qisha_instant_sky'))
            or (now_t < statuses.get('backwater', {}).get('until', 0) and bool(statuses.get('backwater', {}).get('instant_sky')))
        )
        if not is_instant:
            return dict(binding, id=15307001, martial=True, groups=[
                dict(id=0, duration_ms=800.0, factor=1.0),
                dict(id=5, duration_ms=1200.0, factor=1.0),
                dict(id=9, duration_ms=380.0, factor=0.0),
            ])
    if root == 15309001 and os.environ.get('TD_FAST_MOVEMENT') == '1':
        # 狂龙震：对齐原表 CastLength 800ms（武曲减 300ms）与小爱实测，消除原表 1500ms 组0 冗长硬直。
        kuanglong_ms = 500.0 if 15309100 in entry.profile.get('_knack_deco_groups', ()) else 800.0
        return dict(binding, id=15309001, martial=True, groups=[
            dict(id=0, duration_ms=kuanglong_ms, factor=1.0),
            dict(id=9, duration_ms=350.0, factor=0.0),
        ])
    if entry.profile.get('id') == 8 and os.environ.get('TD_FAST_MOVEMENT') == '1':
        now_t = action_now(entry)
        sd_statuses = (entry.state or {}).get('career_semantics', {}).get('8', {}).get('statuses', {})
        canghai = sd_statuses.get('canghai')
        canghai_on = bool(canghai and now_t < canghai.get('until', 0))
        if root == 19107001:
            # 浪子三唱：下发子段真实组 0/9 公共调息（500/700/600ms，沧海状态下 0.7x），
            # 避免根行全 0ms 导致无调息狂按自断或三段触发 offline_action_hold。
            cursor = (entry.state or {}).get('combos', {}).get('19107001')
            idx = cursor['index'] % 3 if cursor and now_t < cursor.get('until', 0) else 0
            child, g0, g9 = ((19107101, 500.0, 300.0), (19107201, 700.0, 300.0), (19107301, 600.0, 400.0))[idx]
            scale = 0.7 if canghai_on else 1.0
            return dict(binding, id=child, martial=True, groups=[
                dict(id=0, duration_ms=round(g0 * scale), factor=1.0),
                dict(id=9, duration_ms=round(g9 * scale), factor=0.0),
            ])
        if root == 19108001:
            # 狂风刀：下发引导调息并允许 200ms 后翻滚（组 9 = 200ms）。
            qisha = 19113200 in entry.profile.get('_knack_deco_groups', ())
            return dict(binding, id=19108101, martial=True, groups=[
                dict(id=0, duration_ms=600.0 if qisha else 1000.0, factor=1.0),
                dict(id=9, duration_ms=200.0, factor=0.0),
            ])
        if root == 19130001:
            # 天地风火：下发转圈主调息，允许随时翻滚（组 9 = 0ms）并在 500ms 后追加断中流（组 23 = 500ms）。
            return dict(binding, id=19130101, martial=True, groups=[
                dict(id=0, duration_ms=1000.0, factor=1.0),
                dict(id=9, duration_ms=0.0, factor=0.0),
                dict(id=23, duration_ms=500.0, factor=0.0),
            ])
        if root == 19120001:
            fenghuo = sd_statuses.get('fenghuo')
            if fenghuo and now_t < fenghuo.get('until', 0):
                # 天地风火旋转中可随时追加断中流，不被天地风火的组 0/组 23 卡住。
                return dict(binding, id=19120001, martial=True, groups=[
                    dict(id=0, duration_ms=600.0, factor=0.0),
                    dict(id=9, duration_ms=100.0, factor=0.0),
                    dict(id=23, duration_ms=600.0, factor=0.0),
                ])
    if os.environ.get('TD_FAST_MOVEMENT') == '1' and entry.data['entries'].get(root, {}).get('basic_attack'):
        # 全门派编号普攻统一修复（真武/太白/丐帮/五毒/少林/天香/移花/从龙/雪衣/长生/万象）：
        # 根技能 GCD 全为 0ms，真实逐段公共调息在子段上；保留根行校验系数（组 0 恒为 1.0）与子段时长，
        # 防止全职业普攻无调息无限连按自断动画。
        meta = entry.data['entries'][root]
        input_groups = meta.get('input_groups') or ()
        if input_groups:
            from native_basic_attacks import combo_input_index
            idx = combo_input_index(entry.state, root, action_now(entry)) % len(input_groups)
            child = input_groups[idx][0]
            child_bind = cd_binding(child)
            child_groups = effective_gcd_groups(
                entry.stage_row(root, child),
                child_bind['groups'] if child_bind else [],
            )
            root_factors = {g['id']: g['factor'] for g in groups}
            stage_groups = [
                dict(
                    id=g['id'],
                    duration_ms=g['duration_ms'],
                    factor=1.0 if g['id'] == 0 else root_factors.get(g['id'], 0.0),
                )
                for g in child_groups if g['duration_ms'] > 0
            ]
            if stage_groups:
                return dict(binding, id=child, martial=True, groups=stage_groups)
    if recast:
        from native_career_daquying_request import SHOUZHONG,SHANGSHAN,SHOUZHONG_SECOND,SHANGSHAN_PURSUIT,routed_second
        # 原 18109901 与 18110201 各自读取并写入自己的组。旧快捷键同样消费已付款的二段。
        if binding['id'] in (SHOUZHONG,SHANGSHAN):
            second=routed_second(entry,context['scope'],binding['id'],flow)
            if second is None:
                second=SHOUZHONG_SECOND if binding['id']==SHOUZHONG else SHANGSHAN_PURSUIT
            lengths=((0,0),(1,0)) if second==SHOUZHONG_SECOND else ((0,300),(9,200))
            return dict(binding,id=second,martial=True,groups=[
                dict(id=group,duration_ms=ms,factor=1.) for group,ms in lengths])
        from native_skill_cooldowns import RECAST_GCD_ROWS
        if root in RECAST_GCD_ROWS:
            second, vectors = RECAST_GCD_ROWS[root]
            if root == 11151301:
                counter = entry.state['career_semantics']['12']['statuses'].get('guard_counter')
                if counter and counter['until'] > action_now(entry):
                    second, vectors = 11151303, ((0, 1000, 1), (9, 1000, 1))
            return dict(binding, id=second, martial=True, groups=[
                dict(id=g, duration_ms=ms, factor=factor) for g, ms, factor in vectors])
        summons = owner.c.fashion_summons
        retained = []
        for group in groups:
            key = (entry.actor, group['id'])
            source = (binding['id'], summons.cooldowns.get(key), int(group['duration_ms']))
            own_full_cd = (group['id'] not in (0, 9)
                           and group['duration_ms'] == entry.row(binding['id'])['cdLength']
                           and summons.shared_group_sources.get(key) == source)
            if not own_full_cd:
                retained.append(group)
        groups = retained
    return dict(binding, groups=groups, martial=True)


def check_shared_entry(summons, entry, binding, now):
    from native_career_cast_bridge import PRECAST_TOLERANCE
    base_tol = binding.get('precast_tolerance', PRECAST_TOLERANCE)
    fast_live = os.environ.get('TD_FAST_MOVEMENT') == '1'
    cur_id = binding.get('id')
    for group in binding['groups']:
        if group['factor'] <= 0:
            continue
        actor, group_id = entry.actor, group['id']
        until = summons.cooldowns.get((actor, group_id), 0)
        if now >= until:
            continue
        if not binding.get('martial'):
            raise ValueError('时装动作尚在公共或共享冷却')
        tol = base_tol
        if fast_live and group_id in (0, 9):
            prev_src = summons.shared_group_sources.get((actor, group_id))
            prev_id = prev_src[0] if prev_src else None
            # 实机跨技能连招：服务端处理上个技能约晚 30~50ms 写 GCD + 客户端 ~35ms 预输入，
            # 跨技能允许 90ms 容差（全 14 门派通用），同技能连按保持原 30ms 防误跳过。
            if prev_id != cur_id:
                tol = max(tol, 0.09)
        record = (summons.performance_gcd_records.get(actor) if group_id == 0
                  else summons.shared_group_records.get((actor, group_id)))
        if record and record[0] == until:
            total = record[1]
            interval, = struct.unpack('<f', struct.pack('<f', total * group['factor']))
            # 客户端预输入可略早送达；到期前容差内按到期受理。
            if now + tol + 1e-9 >= until + (interval - total) / 1000:
                continue
        if record and summons.shared_group_sources.get((actor, group_id)) == (16103001, until, record[1]):
            raise ValueError('苍龙出水公共调息中')
        raise ValueError('门派招式尚在公共调息')


def checked_snapshot(owner, entry, request, take_snapshot, check_groups):
    if not check_groups or entry is None:
        return take_snapshot(owner, request), None
    binding = cd_binding(request['spell'])
    if binding is None:
        from native_roll_completion import ROLLS
        if os.environ.get('TD_FAST_MOVEMENT') == '1' and request['spell'] in ROLLS:
            roll_row = entry.data.get('rows', {}).get(request['spell'])
            if roll_row is not None:
                from native_skill_cooldowns import effective_gcd_groups
                roll_groups = effective_gcd_groups(roll_row, [])
                binding = dict(id=request['spell'], cd_id=request['spell'], native_cd_ms=0, groups=roll_groups, martial=True)
        if binding is None:
            return take_snapshot(owner, request), None
    from native_career_cast_bridge import enabled
    from native_bianfu_entry import handles as is_bianfu
    if enabled(entry, request['spell']) or is_bianfu(entry, request['spell']):
        context = take_snapshot(owner, request)
        binding = shared_entry_binding(owner, entry, binding, context, request['flow'])
    else:
        context = None
        if not binding.get('martial'):
            binding = dict(binding, groups=[g for g in binding['groups'] if g['duration_ms'] > 0])
    from native_basic_attacks import own_repeat
    if binding['groups'] and (os.environ.get('TD_FAST_MOVEMENT') == '1' or not own_repeat(entry, request['spell'])):
        summons = owner.c.fashion_summons
        now = action_now(owner) if action_read(owner) is not None else summons.clock()
        check_shared_entry(summons, entry, binding, now)
    if context is None:
        context = take_snapshot(owner, request)
    return context, binding


def authority(r,action,proposal):
    world=getattr(r.c,'world_mobs',None)
    world_owns=world is not None and world.active()
    if action=='dedicated_driver':
        from native_career_driver_parent import cast_authority
        return cast_authority(world if world_owns else r,proposal)
    if action=='dedicated_wudu':
        from native_career_dedicated_bridge import wudu_authority
        return wudu_authority(world if world_owns else r,proposal)
    from native_entry_owned_authority import dispatch_owned_entry_authority,NOT_OWNED
    owned=dispatch_owned_entry_authority(r.c,action,proposal)
    if owned is not NOT_OWNED:return owned
    if world_owns:
        from native_entry_world import authority as world_authority
        return world_authority(world,action,proposal)
    e=controller(r)
    if action=='snapshot':request=proposal
    elif action=='commit' and e is not None:
        request=dict(spell=proposal['spell'],flow=proposal['flow'],target=0)
    else:raise ValueError('Invalid entry authority action')
    context,shared_binding=checked_snapshot(r,e,request,_snapshot,not proposal.get('observe_only'))
    if action=='snapshot':return context
    sid=proposal['spell'];flow=proposal['flow'];key=(sid,flow)
    if context['scope']!=proposal['scope']:raise ValueError('Entry scope changed before commit')
    from native_common_skills import validate_mount_replacement_commit
    validate_mount_replacement_commit(e,proposal,context)
    from literal_skill_books import commit_context as cosmetic_commit_context
    context=cosmetic_commit_context(r.terrain,proposal,context)
    from fashion_weather_skills import validate_commit as validate_weather
    validate_weather(e,proposal,context)
    from fashion_spatial_skills import validate_commit as validate_fashion_spatial
    validate_fashion_spatial(e,proposal,context)
    from fashion_peach_skills import validate_commit as validate_peach
    validate_peach(e,proposal,context)
    from fashion_wear_skills import validate_mode
    validate_mode(e,proposal['spell'])
    from fashion_prologue_skills import validate_commit as validate_prologue
    validate_prologue(e,proposal,context)
    from native_shenbing_active_dispatch import charge_prepare as prepare_shenbing_charge,charge_committed as committed_shenbing_charge
    shenbing_charge=prepare_shenbing_charge(r,proposal,context)
    for index in proposal['costs']:
        if tuple(context['powers'].get(index,()))!=tuple(proposal['expected_powers'].get(index,())):raise ValueError('Entry resource changed before commit')
    # Revalidate current resource pairs,MP/CD and expected controller version.
    from native_bianfu_entry import charge_metadata,validate_before_store as validate_bianfu,committed as committed_bianfu
    mp,cd=_metadata(e,sid);mp,cd,recast=charge_metadata(e,proposal,mp,cd)
    from native_career_sequence import charge_metadata as career_charge_metadata
    mp,cd,career_recast=career_charge_metadata(e,proposal,mp,cd,context);recast=recast or career_recast
    from native_zhenpai_recast import charge_metadata as town_charge_metadata
    mp,cd,town_recast=town_charge_metadata(e,proposal,mp,cd);recast=recast or town_recast;now=action_now(r)
    if mp>0 and getattr(e,'xinfa_combat',None) is not None:
        mp=e.xinfa_combat.adjust_qinggong_mana(sid,mp)
    if not recast and now<r.cooldowns.get(r._cd_key(sid),0):raise ValueError('cooldown')
    from native_career_cast_bridge import check_release_hold
    check_release_hold(e,r,sid,recast=recast)
    cast=r.casts.get(key)
    if cast and(cast['accepted']or cast['charged']):raise ValueError('entry_flow_already_accepted')
    if not cast:
        cast=dict(request=dict(selected_target_id=0,target_raw='',target_type=3,caster_direction=proposal['direction']),charged=False,hit=False,accepted=False)
        r.casts[key]=cast
    prefix=hashlib.sha256(repr((proposal['scope'],sid,flow,proposal['generation'])).encode()).hexdigest()
    receipt='entry:'+prefix+':cost';private=context['private']
    if private and receipt in r.context['casts']:raise ValueError('entry_cost_receipt_duplicate')
    proposed=copy_store_draft(r.store.state);changes=copy.deepcopy(proposal['costs'])
    current,maximum=proposed.powers[1]
    # Compiled Mana costs and original costMP share a single proposal.
    current=changes.get(1,(current,maximum))[0]
    if current<mp:raise ValueError('insufficient_mp')
    if mp and sid!=1103200:changes[1]=(current-mp,maximum)
    for index,pair in changes.items():
        if index in(0,1,4):proposed.powers[index]=tuple(pair)
    if private:proposed.travel['instance']['casts']=(proposed.travel['instance']['casts']+[receipt])[-256:]
    from native_shenbing_passive_entry import prepare as rose_prepare,validate_before_store as rose_validate,committed as rose_committed
    rose=rose_prepare(e,proposal,context,r.store,proposed,changes)
    if rose is not None:proposed,changes=rose.after_state,rose.changes
    packets=[]
    binding=cd_binding(sid)
    suppress_tianfeng_cd=(
        os.environ.get('TD_FAST_MOVEMENT')=='1' and (
            (sid==16101001 and proposal.get('original_manual_chain',{}).get('grouped')is True)
            or (sid==15301001 and (recast or bool(proposal.get('state',{}).get('career_semantics',{}).get('2',{}).get('statuses',{}).get('cloud_combo'))))
        )
    )
    if cd and binding and 'bianfu_transition'not in proposal and '_town_window'not in proposal and not suppress_tianfeng_cd:
        packets.append(build_skill_cooldown(binding,total_ms=cd))
    if sid==20162407:
        from cooldown_protocol import CooldownRow,build_cooldown_instance
        group,=(g for g in binding['groups']if g['id']==0);group_ms=int(group['duration_ms'])
        packets.append(build_cooldown_instance([CooldownRow(0,0,group_ms,group_ms)]))
    resets=[]
    for reset in proposal.get('common_cooldown_resets',[]):
        if(sid!=1105013 or r.c.profile['id']!=3 or reset.get('skill_group')!=13121001
            or reset.get('operation')!='Replace'or type(reset.get('value'))is not int or reset['value']!=0
            or reset.get('source_skill')!=1105013):raise ValueError('Unproved original Common cooldown reset')
        target_binding=cd_binding(13121001);resets.append((13121001,target_binding))
        if target_binding:packets.append(build_skill_cooldown(target_binding,total_ms=0,remaining_ms=0))
    local_fx=None
    if 'bianfu_transition'in proposal:
        import native_bianfu_local_bridge as local_bridge
        registry=(local_bridge.private_registry(r,e,context)if private and(r.boss is not None or getattr(r,'shared_npc',None)is not None)
                  else local_bridge.empty_registry(r,e,context))
        local_fx=local_bridge.prepare(e,proposal['bianfu_transition'],context,
            registry=registry,draft_state=proposal['state'])
        proposal['state']=local_fx.state_after
        proposal['packets'].extend(local_fx.packets)
        local_bridge.validate(local_fx,context['powers'])
    try:
        validate_bianfu(e,proposal,context['powers'])
        rose_validate(e,rose,proposal,context)
        from native_story_quick_buffs import prepare_skill_out,publish_skill_out
        story_plan=prepare_skill_out(r.c,proposed,sid)
        from native_career_cast_bridge import prepare_commit as prepare_career,installed as install_career
        career=prepare_career(r,e,proposal,context,proposed,changes,bianfu=local_fx,
            initial_cooldowns={r._cd_key(sid):now+cd/1000}if not recast else{})
        if career is not None:proposed,changes=career.store,career.changes
        if sid==16107001 and career is not None:
            from native_taibai_current_source import fenglei_followup_groups
            shared_binding=fenglei_followup_groups(shared_binding,proposal)
        from native_dungeon_jiuchi import Jiuchi
        if type(getattr(r,'document_mechanics',None))is Jiuchi:r.document_mechanics.gate_proposal(proposal,context,career)
        # One final pool transition owns one SYNC1. Encode before the Store;
        # the earlier draft may differ after description/passive composition.
        power_packet=build_unit_powers(r.mall.actor,powers=changes)if changes else None
        if private and sid==11013500 and context['scope'][1]==13811 and r.context['plane_id']==517211:
            from story_shaolin_array import demonstrated
            demonstrated(proposed.story_opening)
        if private and 'anuan' in r.context:r.document_control.stage_anuan_escape(proposed,e,sid)
        if story_plan is not None or career is not None or rose is not None or private or 'bianfu_transition'in proposal or any(index in(0,1,4)for index in changes):r._commit(proposed)
        rose_committed(e,rose)
    except (ValueError,OSError):r.casts.pop(key,None);raise
    # Custom0 is an existing non-saved career pool. Virtual named atoms and
    # buffs are scene transient;none is silently assigned a guessed wire ID.
    committed_bianfu(e,proposal,context['powers'])
    if local_fx is not None:local_bridge.committed(local_fx,context['powers'])
    packets.extend(install_career(r,e,proposal,career))
    packets.extend(publish_skill_out(story_plan))
    if power_packet is not None:packets.insert(0,power_packet)
    r.effect.powers.update(changes)
    interruption=e.interruption_serial
    r._cancel_followups('career_entry',except_key=key,packets=packets)
    if e.profile['id']==1 and e.interruption_serial!=interruption:
        wuhen=proposal['state'].get('career_semantics',{}).get('1',{}).get('statuses',{}).get('wuhen')
        if wuhen is not None:
            source=r.casts.get((16102001,wuhen['flow']))
            if source is not None and source.get('wuhen_interruption')==interruption:
                # The paid replacement stopped the old action, while its Wuhen lease survived.
                source['wuhen_interruption']=e.interruption_serial
    scope=dict(actor=r.mall.actor,scene=context['scope'][2],map_id=context['scope'][1],instance=context['scope'][3],boss=context['target'])
    cast.update(accepted=True,charged=True,hit=False,entry_controller=id(e),entry_generation=proposal['generation'],entry_scope=scope,
        entry_prefix=prefix,instance=r.instance,scene=r.scene)
    if sid==16102001:cast['wuhen_interruption']=e.interruption_serial
    if sid==20162407:
        summons=r.c.fashion_summons
        group_now=action_now(r) if action_read(r) is not None else summons.clock();until=group_now+group_ms/1000
        summons.cooldowns[(e.actor,0)]=until;summons.performance_gcd=(e.actor,until,group_ms)
    elif shared_binding:
        group0=[g for g in shared_binding['groups']if g['id']==0 and g['duration_ms']>0]
        if group0:
            summons=r.c.fashion_summons
            group,=group0;group_ms=int(group['duration_ms'])
            group_now=summons.clock() if sid==16101001 or action_read(r) is None else action_now(r)
            until=group_now+group_ms/1000
            summons.cooldowns[(e.actor,0)]=until;summons.performance_gcd=(e.actor,until,group_ms)
            summons.shared_group_sources[(e.actor,0)]=(shared_binding['id'],until,group_ms)
            from cooldown_protocol import CooldownRow,build_cooldown_instance
            packets.append(build_cooldown_instance([CooldownRow(0,0,group_ms,group_ms)]))
    if shared_binding and any(g['id']!=0 for g in shared_binding['groups']):
        summons=r.c.fashion_summons
        group_now=summons.clock() if sid==16101001 or action_read(r) is None else action_now(r)
        packets.extend(summons._install_shared_groups(e.actor,shared_binding,group_now))
        # 烟霞满天的自身调息与同次回包的第 95 组共用起点。
        if sid==16111001:now=group_now
    if not recast:r.cooldowns[r._cd_key(sid)]=now+cd/1000
    if career is not None:r.cooldowns.update(dict(career.action.primitive.cooldown_after))
    if binding and cd:r.active_cd_bindings[binding['cd_id']]=binding
    for group,target_binding in resets:
        r.cooldowns.pop(r._cd_key(group),None)
        if target_binding:r.active_cd_bindings.pop(target_binding['cd_id'],None)
    r.emit('career_entry_cost_committed',spell=sid,flow=flow,policy=POLICY,changes=changes,receipt=receipt if private else None)
    from native_zhenpai_recast import committed as town_committed
    packets=town_committed(r,e,proposal,packets,active_bindings=r.active_cd_bindings)
    return dict(scope),committed_shenbing_charge(r,proposal,shenbing_charge,packets)

def owns_visual(r,packet):
    e=controller(r)
    if not(e and len(packet)>=24 and int.from_bytes(packet[4:8],'big')==0x15f and int.from_bytes(packet[16:24],'big')==e.actor):
        return False
    from native_taibai_current_source import is_feiyan_interrupt
    from native_shendao_description_source import is_channel_bar_interrupt
    return (packet in e.issued
            or (e.profile['id']==1 and is_feiyan_interrupt(packet))
            or (e.profile['id'] in (8,2) and is_channel_bar_interrupt(packet)))

def accept(r,packet):
    from native_career_phase_guard import invoke
    from fashion_shuangfei import phase_scope
    e=controller(r)
    if e is not None and e.profile['id']==1:
        from native_taibai_current_source import is_feiyan_interrupt,deliver_feiyan_interrupt
        if is_feiyan_interrupt(packet):return deliver_feiyan_interrupt(r,e,packet)
    if e is not None and e.profile['id'] in (8,2):
        from native_shendao_description_source import is_channel_bar_interrupt,deliver_channel_bar_interrupt
        if is_channel_bar_interrupt(packet):return deliver_channel_bar_interrupt(r,e,packet)
    phase=e.authorize(packet)if e is not None else None
    with phase_scope(r,e,phase):
        if phase and phase['kind']=='default' and r.active() and (e.profile['id']==5 or e.profile.get('_description_semantics_enabled')is True):
            callback=_accept
            if (phase['root'],phase['skill'])==(18112101,18112201) and 18112200 in e.profile.get('_knack_deco_groups',()):
                callback=_accept_guixuan
            with r.wudu_entry_pose():
                return invoke(r,e,packet,callback)
        return invoke(r,e,packet,_accept)


def _accept_guixuan(r,packet):
    from npc_terrain import TerrainBridge
    from native_career_target_runtime import phase_waiting
    from native_career_target_motion_bridge import ATTR
    e=controller(r)
    if not isinstance(r.terrain,TerrainBridge) or phase_waiting(e):return _accept(r,packet)
    tickets=[]
    try:return _accept(r,packet,ground_hints=tickets)
    finally:
        if tickets:
            motion=getattr(e,ATTR,{}).get(id(r))
            claimed={request.ticket for row in motion.rows.values() if row['pending'].raw==packet
                     for request in row['pending'].job.requests} if motion is not None else set()
            r.terrain.cancel_heights(ticket for ticket in tickets if ticket not in claimed)


def _accept(r,packet,*,ground_hints=None):
    from native_dungeon_juezhi import JuezhiPuppets
    if type(r.document_mechanics)is JuezhiPuppets and r.document_mechanics.pending_phase is not None:
        return r.document_mechanics.resume_phase(controller(r),packet)
    started=time.perf_counter()
    e=controller(r)
    if e is None or not owns_visual(r,packet):return None
    phase=e.authorize(packet)
    if phase is None:return []
    key=(phase['root'],phase['flow']);cast=r.casts.get(key)
    if not cast or cast.get('entry_controller')!=id(e)or cast.get('entry_generation')!=phase['generation']:return []
    if phase['kind']=='default'and phase.get('done'):return []
    from native_longshou_party_combat import gate_phase
    if gate_phase(r,e,packet,phase):return []
    from native_career_image_transfer import accept as accept_remote_image
    remote_result=accept_remote_image(r,e,packet,phase)
    if remote_result is not None:return remote_result
    base_request=dict(spell=key[0],flow=key[1],target=cast['entry_scope']['boss']or 0,
        observe_only=bool(phase.get('literal_book_anchor')and e.data['entries'][key[0]].get('literal_temporary_sources')
            or phase.get('mount_replacement_serial')and e.data['entries'][key[0]].get('mount_replacement')))
    try:
        if key[0]==16400000 and cast.get('entry_target_lost'):
            context=_snapshot(r,dict(base_request,target=0),self_only=True)
        else:context=_snapshot(r,base_request)
    except ValueError:
        if key[0]!=16400000:e.cancel('scope_unavailable');cast['hit']=True;return []
        try:context=_snapshot(r,dict(base_request,target=0),self_only=True)
        except ValueError:e.cancel('scope_unavailable');cast['hit']=True;return []
        cast['entry_target_lost']=True
    actual=dict(actor=e.actor,map_id=context['scope'][1],scene=context['scope'][2],instance=context['scope'][3],boss=context['target'])
    expected=cast['entry_scope']
    same_place=actual['actor']==expected['actor']and actual['map_id']==expected['map_id']and actual['scene']==expected['scene']and actual['instance']==expected['instance']
    if actual!=expected:
        if key[0]==16400000 and same_place:
            # 剑履山河释放后目标死亡或离场，不截断余下段，改为仅自身作用域继续。
            if not cast.get('entry_target_lost'):
                try:context=_snapshot(r,dict(base_request,target=0),self_only=True)
                except ValueError:e.cancel('scope_unavailable');cast['hit']=True;return []
                cast['entry_target_lost']=True
            expected['boss']=None
        else:e.cancel('scope_changed');cast['hit']=True;return []
    elif cast.get('entry_target_lost'):expected['boss']=None
    if phase['kind']!='default':
        if phase['kind']=='open' and phase['root']==16106001:
            from native_taibai_current_source import feiyan_visual_phase
            # 飞燕的准备动作已随受理回包发出，此处推进读条截止。
            if feiyan_visual_phase(phase):return []
        from native_changsheng_fusion_puppet import open_visual as fusion_puppet_open
        opened=fusion_puppet_open(r,e,phase,packet)
        if opened is not None:return opened
        from native_basic_attack_motion import accept_open as accept_basic_open
        basic_open=accept_basic_open(r,packet,phase,context)
        from native_zhenwu_target_visuals import phase_visual as zhenwu_phase_visual,phase_packets
        return basic_open if basic_open is not None else phase_packets(e,phase,[zhenwu_phase_visual(e,phase,packet,context)])
    receipt='entry:'+cast['entry_prefix']+f':{phase["ordinal"]}:{phase["skill"]}'
    if context['private']and receipt in r.context['casts']:return []
    context['_chuanfeng_phase_receipt']=receipt
    from native_changsheng_fusion_puppet import wait_phase as fusion_puppet_wait
    if fusion_puppet_wait(r,e,packet,phase,context):return []
    from native_xueyi_sister_command import prepare_context as xueyi_command_context
    if xueyi_command_context(r,e,packet,phase,context):return []
    from native_career_umbrella_source import prepare_context as umbrella_context
    waiting,context=umbrella_context(r,e,packet,phase,context)
    if waiting:return []
    import native_career_motion_bridge as description_motion
    description_move=None
    from native_career_sister_combat import SISTER_ONLY,source_visual
    sister_only=e.profile.get('_description_semantics_enabled')is True and e.profile['id']==11 and phase['root']in SISTER_ONLY
    if e.profile.get('_description_semantics_enabled')is True and not sister_only:
        description_move=description_motion.begin_or_ready(r,e,packet,phase,context,[])
        if isinstance(description_move,description_motion.Pending):return []
    from native_entry_motion import prepare as prepare_motion,committed as commit_entry_motion
    motion=None if sister_only or description_motion.owns_phase(e,phase,packet)else prepare_motion(r,packet,phase,context)
    if motion and motion.get('pending'):return []
    if motion and motion.get('shenbing_context') is not None:context=motion['shenbing_context']
    visual=description_move.visual if description_move is not None else motion['packet']if motion else packet
    from native_basic_attack_motion import prepare as prepare_basic_motion,committed as committed_basic_motion
    basic_motion=None if sister_only or description_motion.owns_phase(e,phase,packet)else prepare_basic_motion(r,visual,phase,context)
    if basic_motion:visual=basic_motion['packet']
    if sister_only:visual=source_visual(r,e,phase,visual,context)
    from native_career_description_selection import MARKER as GUIXUAN_PULSE,phase_visual as description_phase_visual
    visual=description_phase_visual(e,phase,visual,context)
    from native_career_sequence import phase_context
    row,context=phase_context(e,phase,context)
    from native_career_phase_sources import can_damage as career_can_damage,caster as career_caster,shangshan_pursuit_row
    row=shangshan_pursuit_row(row,description_move)
    if e.data['entries'][phase['root']].get('literal_book'):
        context=dict(context,literal_book_root=phase['literal_book_anchor'])
    import native_career_phase_bridge as career_bridge
    worker=career_bridge.working_controller(e,phase)
    if worker is not e:worker._career_mirror_source=e
    import fashion_spirit_formation as spirit
    formation=None
    state=e.fresh_state(context['scope']);status_packets=[];changes={};reason=None
    reason=e.range_reason(key[0],row,context)
    if context.get('story_training_hint') and (damaging(row) or career_can_damage(e,row)):
        reason=context['story_training_hint']
    if reason is None and motion and (key[0] in (1101800,1103200) or row.get('career_flight_stage') or motion.get('document_motion_blocked')):
        reason=motion.get('reason')
    if reason is None and row.get('career_flight_stage') and context['scope'][1]==13952:
        from story_lingyun import require_snow_sister
        # 地形查询期间妹妹可能离场，移动真正发出前再按同一角色状态判定。
        try:require_snow_sister(state,context['scope'])
        except ValueError as error:
            reason=str(error)
            visual=packet
    try:
        if row['id']!=phase['root']and e.data['entries'][phase['root']].get('literal_book'):
            from literal_skill_books import context_now as cosmetic_context
            context=cosmetic_context(row,context)
        if reason is None and phase['skill']!=key[0]:worker.check(row,state,context)
        if reason is None:
            from native_career_phase_precast import prepare as prepare_actual_precast
            state,context,visual,precast_packets,precast_costs=prepare_actual_precast(worker,e,phase,row,state,context,visual)
            status_packets.extend(precast_packets);changes.update(precast_costs)
        if reason is None and phase['skill']!=key[0]:
            _,extra_costs=worker.operations(row,'CostExtraFunc',state,context,status_packets);changes.update(extra_costs)
            if key[0] in spirit.ROOTS:
                formation=spirit.stage(r.c.fashion_summons,worker,key[0],row,state,context,
                                      cast['request']['caster_direction'])
            else:
                casts,extra=worker.operations(row,'LogicFunc',state,context,status_packets);changes.update(extra)
                import fashion_juling_rest as juling
                if key[0]==juling.ROOT:juling.settle(worker,casts,state,context,status_packets)
                if phase.get('literal_stop_source') is not None:
                    from fashion_stop_skills import finish_umbrella
                    finish_umbrella(worker,phase,state,status_packets)
        if reason is None and key[0]==1103200 and motion and motion.get('issued_motion'):
            changes[1]=air_rush_cost(e,context)
    except ValueError as exc:reason=str(exc)
    from native_zhenwu_target_visuals import phase_visual as zhenwu_phase_visual
    visual=zhenwu_phase_visual(e,phase,visual,context)
    from native_career_prepare_visual import phase_visual as prepare_phase_visual
    visual=prepare_phase_visual(e,phase,visual,context)
    if reason is None:
        from native_career_image_area import automatic as automatic_image_area
        automatic=automatic_image_area(r,e,packet,phase,row,context,state,changes,visual,worker,status_packets,motion=description_move)
        if automatic is not None:
            if basic_motion:committed_basic_motion(r,basic_motion)
            if motion:commit_entry_motion(r,phase,motion,accepted=True)
            return automatic
    career_phase=career_bridge.prepare(r,e,phase,row,context,state,changes)if reason is None else None
    from native_dungeon_units import target as unit_target,stage_hits,committed_hp,position as unit_position
    from native_longshou_party_combat import service as shared_service,entry_target as shared_entry_target
    shared=shared_service(r)if context['private']else None
    plan=None;reply=visual;damage_rows=()
    if shared is not None:b=shared_entry_target(r,context['target']).before if context['target']else None
    else:b=unit_target(r,context['target']) if context['private'] else None
    career_batch=None
    from native_player_combat_skills import DAFA,GUIXUAN,ZHENWU_XP,WUDU_BLACK,TAIBAI_HUIFENG
    from native_zhenwu_fusion import ROOTS as DAQUYING
    from native_player_combat_heguang import pojun_area_phase
    from native_wudu_feique_ground import ROOT as FEIQUE, FORM as FEIQUE_GROUND
    if reason is None and career_phase is not None and (
        shared is None or key[0] in (DAFA,GUIXUAN,ZHENWU_XP,*DAQUYING)
        or pojun_area_phase(e,phase)
        or (key[0],phase['skill']) in ((FEIQUE,FEIQUE_GROUND),(WUDU_BLACK,WUDU_BLACK),(TAIBAI_HUIFENG,TAIBAI_HUIFENG))
    ):
        from native_career_primary_batch import quote as quote_career_batch
        from native_career_action_owner import StaleOwnerPosition
        try:
            career_batch=quote_career_batch(r,e,packet,visual,phase,row,context,state,changes,
                                            ground_hints=ground_hints if shared is None else None)
            if career_batch is not None:
                career_phase=career_batch.phase;plan=career_batch.primary
                if plan is not None:
                    actor=career_batch.quotes[0]['target']
                    b=shared_entry_target(r,actor).before if shared is not None else unit_target(r,actor)
        except StaleOwnerPosition:raise
        except (ValueError,DamageRejected)as exc:reason=str(exc);career_phase=None
    if career_batch is not None:pass
    elif reason is None and b and(career_can_damage(e,row)if career_phase is not None else damaging(row)):
        try:
            caster=r._player(context['position'])
            if career_phase is not None:caster,_,_=career_caster(e,caster,row)
            else:
                data={**caster.skill_catalog,'nodes':dict(caster.skill_catalog['nodes'])}
                from native_dungeon_damage import _raw_node
                data['nodes'][str(row['id'])]=_raw_node(row)
                # The exact selected leaf is quoted,never the entry's full graph.
                caster=replace(caster,learned_skills=(*caster.learned_skills,row['id']),skill_catalog=data)
            if shared is None:npc=r._npc(b)
            else:
                from native_dungeon_damage import npc_from_node
                npc=npc_from_node(b,now=r.clock())
                npc=e.modify_combatant(npc)
            if b.get('step'):
                npc=replace(npc,position=context['target_position'])
            from native_shenbing_hit import quote_player as quote_shenbing_hit
            from native_entry_event_bridge import quote_arguments
            from native_career_image_damage import quote_player as quote_image_primary
            plan=quote_image_primary(career_phase,career_bridge.quote_owner(career_phase,r),row['id'],caster,npc,root=key[0],context=context,policy='offline-dungeon-combat-v1',rng=career_bridge.quote_rng(career_phase,r),aggregate_combo=False,
                **career_bridge.quote_arguments(career_phase,quote_arguments(e,phase,context)))
            if plan['damage']:
                damage_rows=(damage_row(b['actor'],plan),)
                reply=append_damage_feedback(visual,damage_rows)
            from native_career_image_damage import quoted_hit as image_quoted_hit,feedback as image_feedback
            image_hit=image_quoted_hit(career_phase)if career_phase is not None else None
            if image_hit is not None:reply=image_feedback(image_hit,visual)
        except (DamageRejected,ValueError) as exc:reason=getattr(exc,'code',str(exc))
    proposed=copy_store_draft(r.store.state)
    if reason:
        state=e.fresh_state(context['scope']);status_packets=[];changes={};plan=None
    else:
        from native_entry_effects import apply
        apply(worker,r.c.profile,key[0],row,state,context,plan,status_packets,changes,now=action_now(r),phase=phase)
        if motion and motion.get('issued_motion'):
            state['air_until']=action_now(r)+motion.get('air_seconds',0)
            if motion.get('air_seconds',0)>0:state['status']['owned_air_geometry']=True
    from native_entry_motion import clear_failed_air_state
    clear_failed_air_state(r,phase,motion,state,status_packets)
    from native_career_image_damage import isolate_original_target_effects,sanitize_original_packets
    state,removed_image_effects=isolate_original_target_effects(r,e,context,e.fresh_state(context['scope']),state)
    status_packets,removed_image_wire=sanitize_original_packets(r,e,context,status_packets,removed_image_effects)
    if removed_image_effects or removed_image_wire:r.emit('career_image_original_effects_unexecuted',effects=list(removed_image_effects),packets=list(removed_image_wire))
    from native_basic_attack_hit_effects import prepare as prepare_basic_hit,committed as committed_basic_hit
    basic_hit=prepare_basic_hit(r,phase,row,context,plan)
    for index,pair in changes.items():
        if index in(0,1,4):proposed.powers[index]=tuple(pair)
    from native_career_image_damage import subject_plan
    settlement_plan=subject_plan(career_phase,plan)if plan and career_batch is None else plan
    private_hits=(career_batch.quotes if career_batch is not None else (dict(target=b['actor'],damage_plan=settlement_plan),)if plan else ())
    if context['private'] and key[0] in (18117001,16400000,15400001) and any(q['damage_plan']['damage']>0 for q in private_hits):
        lesson=proposed.story_opening
        training=(key[0],context['scope'][1],r.context['plane_id'],lesson.get('quest'))
        if ((training==(18117001,13703,517303,30613) and 2<=lesson['bits']<62)
                or (training==(15400001,10300,501301,1909) and 2<=lesson['bits']<18)
                or (training==(16400000,10501,502301,3612) and 24<=lesson['bits']<50)):
            lesson['bits'] |= 1
    from native_dungeon_combat import begin as begin_jiuchi,validate as validate_jiuchi,installed as install_jiuchi
    jiuchi=(career_phase.heloumingyue if career_phase is not None and career_phase.heloumingyue is not None
        else begin_jiuchi(r,proposed)if context['private']else None)
    primary_deaths=stage_hits(r,proposed,private_hits,career_bridge.quote_rng(career_phase,r),jiuchi=jiuchi,
        impact_receipt=career_batch.selection.receipt if career_batch is not None else receipt,root=key[0])if context['private']and shared is None else ()
    if context['private']:proposed.travel['instance']['casts']=(proposed.travel['instance']['casts']+[receipt])[-256:]
    from native_dungeon_xingliujian import current as xing_current
    xing=xing_current(r)
    if xing is not None and reason is None and motion:
        xing.traces.stage(proposed,key[0],motion,context,e.state,state)
    from native_dungeon_shenwumen_bamen import ShenwumenBamen
    bamen=(r.document_mechanics if type(r.document_mechanics)is ShenwumenBamen else None)
    bamen_transition=bamen.stage_hits(proposed,private_hits) if bamen is not None and context['private'] and shared is None else None
    # Even a whiff gets one phase receipt;retry after a failed commit is safe.
    career=career_bridge.finish(career_phase,state,context,plan,changes,proposed,
        allocator_start=worker.serial,primary_deaths=primary_deaths,
        resolved=career_batch is not None,motion=description_move,primary_quotes=career_batch.quotes if career_batch is not None else(),
        jiuchi=jiuchi,bamen_transition=bamen_transition)if reason is None else None
    if career_batch is not None:
        from native_career_primary_batch import validate as validate_career_batch
        validate_career_batch(career_batch)
    if career is not None:
        proposed,changes=career.store,career.changes
        bamen_transition=career.bamen_transition
    yulingong_phase=context['private'] and 'yulingong' in proposed.travel['instance']
    yulingong_profile=career.yulingong_profile if career is not None else None
    if yulingong_phase and career is None and r.yulingong_transaction is not None:
        yulingong_profile=r.yulingong_transaction[0](proposed)
        if yulingong_profile is not None:
            changes.update((i,tuple(pair)) for i,pair in proposed.powers.items()
                           if r.store.state.powers.get(i)!=pair)
    jiuchi_transition=jiuchi.seal(proposed)if jiuchi is not None and career is None else None
    if (context['private'] and reason is None and row.get('career_flight_stage') and motion and motion.get('issued_motion')
            and context['scope'][1] in (521721,13952,13960,13832,13896)):
        from story_lingyun import credit_flight
        if credit_flight(proposed,state['status'],row['career_flight_stage'],changes,career=e.profile['id']):
            from native_system_chat import build_system_chat
            if context['scope'][1] in (13832,13896):
                hint = '【意凌云】已连续施展四段大轻功。'
            else:
                destination = {13952:'飞至血衣墓场，寻找信娘与咒哥。',13960:'飞至大荒台，寻找李青莲。',521721:'飞至摘星亭，寻找云中君。'}[context['scope'][1]]
                hint = '【一飞冲天】'+destination
            status_packets.append(build_system_chat(hint,server_time=int(r.store.wall_clock())))
    validate_jiuchi(jiuchi_transition,proposed)
    if career is None:
        from native_dungeon_peidaoshi import current as pei_current
        pei=pei_current(r)
        if pei is not None:pei.prepare_stage(proposed)
        from native_dungeon_xuanjia import current as xuanjia_current
        xuan = xuanjia_current(r)
        if xuan is not None:xuan.prepare_stage(proposed)
        from native_dungeon_xuezi import current as xuezi_current
        xuezi=xuezi_current(r)
        if xuezi is not None:xuezi.prepare_stage(proposed)
        from native_dungeon_ximen import current as ximen_current
        ximen = ximen_current(r)
        if ximen is not None:
            ximen.prepare_stage(proposed)
        from native_dungeon_luxiaofeng import current as lu_current
        lu = lu_current(r)
        if lu is not None:
            lu.prepare_quoted_books(proposed, {q['target']: q['damage_plan']['new_dingli'] for q in private_hits})
            lu.prepare_stage(proposed)
        from native_dungeon_conglongxuan import current as clx_current
        clx = clx_current(r)
        if clx is not None:clx.prepare_stage(proposed)
        from native_dungeon_huamanlou import current as hua_current
        hua = hua_current(r)
        if hua is not None:hua.prepare_stage(proposed,rng=career_bridge.quote_rng(career_phase,r))
        from native_dungeon_rongsuwen import current as rong_current
        rong = rong_current(r)
        if rong is not None:rong.prepare_stage(proposed,rng=career_bridge.quote_rng(career_phase,r))
        from native_dungeon_suyelai import current as su_current
        su = su_current(r)
        if su is not None:su.prepare_stage(proposed,rng=career_bridge.quote_rng(career_phase,r))
        from native_dungeon_liqinglian import current as li_current
        li = li_current(r)
        if li is not None:li.prepare_stage(proposed,rng=career_bridge.quote_rng(career_phase,r))
        from native_dungeon_gongsunling import current as gsl_current
        gsl = gsl_current(r)
        if gsl is not None:gsl.prepare_stage(proposed)
        from native_dungeon_zhuque import current as zhu_current
        zhu = zhu_current(r)
        if zhu is not None:
            at=zhu.at_ms()
            if zhu.prepare_reflection(proposed,at):changes[0]=proposed.powers[0]
            zhu.prepare_quoted_phantom(proposed,{q['target']: q['damage_plan']['new_dingli'] for q in private_hits},at=at)
            zhu.prepare_stage(proposed,captured_ms=at)
        from native_dungeon_wanchunliu import current as wan_current
        wan = wan_current(r)
        if wan is not None:wan.prepare_stage(proposed,rng=career_bridge.quote_rng(career_phase,r))
        from native_dungeon_tujiaojiao import current as tu_current
        tu = tu_current(r)
        if tu is not None:tu.prepare_stage(proposed,rng=career_bridge.quote_rng(career_phase,r))
        from native_dungeon_yannantian import current as yan_current
        yan = yan_current(r)
        if yan is not None:yan.prepare_stage(proposed,rng=career_bridge.quote_rng(career_phase,r))
        from native_dungeon_jiangxiaoyu import current as jiang_current
        jiang = jiang_current(r)
        if jiang is not None:jiang.prepare_stage(proposed,rng=career_bridge.quote_rng(career_phase,r))
        from native_dungeon_zhangjing import current as zhang_current
        zhang = zhang_current(r)
        if zhang is not None:zhang.prepare_stage(proposed,rng=career_bridge.quote_rng(career_phase,r))
    from native_career_target_runtime import phase_prepare as prepare_target_motion,pending as target_pending,installed as install_target_motion
    target_move=prepare_target_motion(r,e,career,packet,phase,shared_hits=private_hits if shared is not None and key[0]==GUIXUAN else None)
    if target_pending(target_move):return []
    from native_career_image_damage import prepare_subject_settlement,validate_subject_settlement
    image_settlement=prepare_subject_settlement(career_phase,plan)if plan else None
    if image_settlement is not None:validate_subject_settlement(image_settlement)
    if reason is None and(phase.get('literal_stop_source')is not None
        or e.data['entries'][phase['root']].get('literal_book')and row['id']!=phase['root']):
        from fashion_speed_skills import stage as stage_cosmetic_speed
        state=stage_cosmetic_speed(e,state,context,status_packets)
    if reason is None and row['id']!=phase['root']and e.data['entries'][phase['root']].get('literal_book'):
        from literal_skill_books import phase_battle_valid
        battle_row,battle_context=(formation.terminal,formation.context)if formation is not None else(row,context)
        if not phase_battle_valid(r.terrain,e,battle_row,phase,battle_context):return [build_cast_failure(phase['root'],phase['flow'])]
    sealed_motion=None
    def finish_phase(state=state,shared_store_transition=None):
        nonlocal proposed
        ready_career=career
        store_ms=None
        if shared_store_transition is not None:
            from native_career_phase_bridge import bind_shared_store
            ready_career=bind_shared_store(career,proposed,shared_store_transition)
        if career is not None or context['private']or any(i in(0,1,4)for i in changes)or reason is None and(phase.get('literal_stop_source')is not None
            or e.data['entries'][phase['root']].get('literal_book')and row['id']!=phase['root']):
            if bamen_transition is not None and bamen_transition['failed']:
                proposed=bamen.prepare_failure(proposed,bamen_transition)
            store_started=time.perf_counter()
            if yulingong_phase:r._commit(proposed,yulingong_prepared=True)
            else:r._commit(proposed)
            store_ms=round((time.perf_counter()-store_started)*1000,1)
        # 同一份首领伤害已写盘。仅在安装对应位移时使用这次结算的时限。
        if sealed_motion is not None:
            from native_career_phase_guard import Settlement
            from native_entry_motion import COMMIT_SECONDS
            e._career_phase_settlement=Settlement(packet,phase,sealed_motion.proposal.job,e.clock()+COMMIT_SECONDS)
            try:
                career_result=career_bridge.installed(ready_career)
            finally:
                del e._career_phase_settlement
        else:
            career_result=career_bridge.installed(ready_career)
        document_packets=install_jiuchi(jiuchi_transition)
        if career_result is not None:state=career_result['state'];status_packets.extend(career_result['packets'])
        if reason is None:
            from native_career_wudu_baohun import first_stage_committed
            first_stage_committed(e,phase,state)
        from fashion_temporary_skills import changes as temporary_changes
        status_packets.extend(temporary_changes(e,e.state,state))
        if reason is None and worker is not e and career_result is None:e.serial=worker.serial
        e.state=state;r.effect.powers.update(changes);phase['done']=True
        if reason is None:
            if phase.get('literal_stop_source') is not None:phase['literal_stop_committed']=True
            from fashion_fan_skills import phase_committed as fan_phase_committed
            fan_phase_committed(e,phase)
            if formation is not None:status_packets.extend(spirit.install(r.c.fashion_summons,key[0],formation))
        if basic_motion:committed_basic_motion(r,basic_motion)
        if motion:commit_entry_motion(r,phase,motion,accepted=reason is None)
        # 仅清状态的原二段不向客户端发送技能动作。
        logical_stop=phase.get('literal_stop_source') is not None and phase['ordinal']==2 and not row['behaviorID']
        committed_visual=visual
        committed_motion=description_move if reason is None else None
        cast_feedback=career_batch.visuals if career_batch is not None else (reply,)
        if career_result is not None and career_result['motion_cancelled']:
            committed_motion=None
            committed_visual=packet
            cast_feedback=(append_damage_feedback(packet,damage_rows) if damage_rows else packet,)
        result=list(status_packets) if logical_stop else [*cast_feedback,*status_packets]
        if key[0]==16106001 and phase['last']:
            from native_taibai_current_source import finish_feiyan_visual
            result.extend(finish_feiyan_visual(e,phase))
        if ((e.profile.get('id')==8 and key[0] in (19130001,19108001)) or (e.profile.get('id')==2 and key[0]==15304001)) and not logical_stop:
            from native_shendao_description_source import channel_phase_packets
            has_dmg=bool(plan and plan.get('damage')) or bool(career_batch and any(q['damage_plan'].get('damage') for q in career_batch.quotes))
            cast_list=channel_phase_packets(e,phase,list(cast_feedback),has_damage=has_dmg)
            result=[*cast_list,*status_packets]
        if bamen_transition is not None:
            result.extend(bamen.install_hits(bamen_transition))
        if reason is None:
            from native_dungeon_mechanics import action_committed as document_action_committed
            result.extend(document_action_committed(r))
        if b and shared is None and e.controlled(b['actor']):
            b['aggro']=True
            if b.get('step'):
                b['physical'],b['wire']=unit_position(b,action_now(r));b['step']=None
                result.append(build_npc_stop(b['actor'],b['wire'],0.))
            if b is r.boss and r.pending_height and r.pending_height['kind']=='move':r.pending_height=None
        if changes:result.append(build_unit_powers(e.actor,powers=changes))
        if plan and shared is None:
            if career_result is not None:
                final_plan=next((q['damage_plan']for q in reversed(career_result['quotes'])if q['target']==b['actor']),plan)
                final_hp=committed_hp(r,b,final_plan)
                final_dingli=final_plan['new_dingli']
                if any(p.target.actor==b['actor']and 'dingli'in p.changes for p in career.action.primitive.targets):
                    # 同事务的定力效果已接续原伤害并安装，不能再用效果前报价覆盖。
                    final_dingli=b['dingli']
                if image_settlement is not None:final_dingli=image_settlement.expected_dingli
                b['hp']=tuple(final_hp);b['dingli']=tuple(final_dingli)
            else:b['hp']=committed_hp(r,b,plan);b['dingli']=tuple(plan['new_dingli'])
            b['aggro']=True
            result.append(build_unit_powers(b['actor'],hp=b['hp'],dingli=b['dingli']))
            from native_dungeon_yaoyue import current as yaoyue_current
            yaoyue = yaoyue_current(r)
            if yaoyue is not None and b is yaoyue.boss:
                result.extend(yaoyue.hit_committed())
            from native_dungeon_nightpalace import NightPalace
            if type(r.document_mechanics) is NightPalace:
                result.extend(r.document_mechanics.hit_committed(b))
            if b is r.boss and r.wudu_tracking and not(career is not None and career.action.external_wudu):result.extend(r.wudu_tracking.after_hit(key[0],plan))
            r.emit('dungeon_player_hit',instance=r.instance,stage=r.index+1,spell=key[0],resolved=row['id'],damage=plan['damage'],hp=b['hp'],policy=POLICY)
            if plan['killed']:
                if type(r.document_mechanics)is not JuezhiPuppets:
                    result.append(build_unit_dead(b['actor'],timestamp=int(time.time())))
                if b is r.boss:r.next_stage=r.clock()+3
                from native_career_wudu_baohun import keep_roll_after_kill
                if key[0]==16400000:
                    # 剑履山河为服务端驱动的7段杀意连段，目标首段死亡不截断后续段。
                    cast['hit']=True
                elif not context.get('story_training_cast')and not(key[0]==GUIXUAN and GUIXUAN_PULSE in row):
                    if not keep_roll_after_kill(r,e,phase):e.cancel('boss_defeated')
                    cast['hit']=True
        for hit in private_hits if shared is None else():
            node=unit_target(r,hit['target'])
            if node is b:continue
            quote=hit['damage_plan']
            final_plan=next((q['damage_plan']for q in reversed(career_result['quotes'])if q['target']==node['actor']),quote)if career_result is not None else quote
            node['hp']=committed_hp(r,node,final_plan)
            final_dingli=final_plan['new_dingli']
            if career is None or not any(p.target.actor==node['actor']and 'dingli'in p.changes for p in career.action.primitive.targets):node['dingli']=tuple(final_dingli)
            node['aggro']=True
            result.append(build_unit_powers(node['actor'],hp=node['hp'],dingli=node['dingli']))
            if quote['killed']:
                if type(r.document_mechanics)is not JuezhiPuppets:
                    result.append(build_unit_dead(node['actor'],timestamp=int(time.time())))
                if node is r.boss:r.next_stage=r.clock()+3
        if xing is not None and shared is None and private_hits:
            result.extend(xing.hit_committed())
        if phase['last']:cast['hit']=True
        from native_dungeon_jiaowang_combat import installed as install_jiaowang
        result.extend(install_jiaowang(r,([plan]if plan else[])+[q['damage_plan']for q in private_hits]))
        result.extend(document_packets)
        result.extend(install_target_motion(r,e,target_move))
        result.extend(committed_basic_hit(r,basic_hit))
        from native_dungeon_combat import finish_targets
        result.extend(finish_targets(career.action.jiuchi if career is not None else jiuchi_transition))
        from story_school_step_wave import configured_wave
        wave=configured_wave(r) if context['private'] else None
        if wave is not None:
            wave.select_live()
        elif context['private'] and (r.context['map_id'],r.context['plane_id']) in ((10042,10101),(10041,10100),(10043,10102),(10044,10103),(13700,517300),(14602,522302)):
            r.jiuhua_wave.select_live()
        r.emit('career_entry_phase_committed',root=key[0],skill=row['id'],flow=key[1],ordinal=phase['ordinal'],reason=reason,receipt=receipt if context['private']else None,policy=POLICY,
               coefficient_policy=__import__('native_career_phase_sources').coefficient_policy(row),
               elapsed_ms=round((time.perf_counter()-started)*1000,1),store_ms=store_ms)
        from native_zhenwu_target_visuals import phase_packets
        from native_xueyi_sister_command import order_packets as order_xueyi_command
        if context['private'] and reason is None and not logical_stop:
            direct_number=shared is None and key[0]==GUIXUAN and phase['ordinal']>2 and GUIXUAN_PULSE in row
            # 无动作的持续伤害由跳字通道负责。气血、定力和死亡已有独立回包。
            numbers_sent=False
            if direct_number:
                from npc_terrain import show_committed_damage
                numbers_sent=show_committed_damage(r.terrain,context['scope'],(hit['damage_plan'] for hit in private_hits))
            if numbers_sent:
                result[:len(cast_feedback)]=[committed_visual]
            else:
                from npc_terrain import show_native_damage_if_missing
                for cast_packet in cast_feedback:
                    if cast_packet is not committed_visual:
                        show_native_damage_if_missing(r.terrain,context['scope'],cast_packet,
                                                      owned_source=plan['caster'] if plan is not None else None)
        result=phase_packets(e,phase,order_xueyi_command(e,phase,result),
                             motion=committed_motion)
        action=action_read(r)
        if action is not None:
            action.record_phase(phase,receipt)
            from native_longshou_party_combat import azhu_owner_threat
            azhu_owner_threat(action,receipt,ready_career.phase.builder.actions if ready_career is not None else ())
        if yulingong_profile is not None:result.extend(r.yulingong_transaction[1](yulingong_profile))
        return result

    if shared is not None and shared.pending is not None:
        from native_longshou_party_combat import stage_phase
        from native_career_target_motion_bridge import release_shared
        shared_motion=release_shared(target_move)
        if shared_motion is not None:target_move=None
        return stage_phase(r,phase,packet,context,plan,career,private_hits,proposed,finish_phase,target_motion=shared_motion)
    from native_dungeon_juezhi import JuezhiPuppets
    if type(r.document_mechanics)is JuezhiPuppets:
        return r.document_mechanics.stage_phase(e,packet,phase,proposed,finish_phase)
    from native_dungeon_xuewumei import current as xue_current
    xue=xue_current(r)
    if xue is not None:return xue.stage_phase(e,packet,phase,proposed,finish_phase)
    from native_dungeon_peidaoshi import current as pei_current
    pei=pei_current(r)
    if pei is not None:return pei.stage_phase(e,packet,phase,proposed,finish_phase)
    from native_dungeon_xuanjia import current as xuanjia_current
    xuan = xuanjia_current(r)
    if xuan is not None:return xuan.stage_phase(e,packet,phase,proposed,finish_phase)
    from native_dungeon_ximen import current as ximen_current
    ximen = ximen_current(r)
    if ximen is not None:return ximen.stage_phase(e,packet,phase,proposed,finish_phase)
    from native_dungeon_huamanlou import current as hua_current
    hua = hua_current(r)
    if hua is not None:return hua.stage_phase(e,packet,phase,proposed,finish_phase)
    from native_dungeon_gongsunling import current as gsl_current
    gsl = gsl_current(r)
    if gsl is not None:return gsl.stage_phase(e,packet,phase,proposed,finish_phase)
    from native_dungeon_zhuque import current as zhu_current
    zhu = zhu_current(r)
    if zhu is not None:return zhu.stage_phase(e,packet,phase,proposed,finish_phase)
    from native_dungeon_wanchunliu import current as wan_current
    wan = wan_current(r)
    if wan is not None:return wan.stage_phase(e,packet,phase,proposed,finish_phase)
    from native_dungeon_tujiaojiao import current as tu_current
    from native_dungeon_jiangxiaoyu import current as jiang_current
    from native_dungeon_yannantian import current as yan_current
    from native_dungeon_xuezi import current as xuezi_current
    from native_dungeon_luxiaofeng import current as lu_current
    from native_dungeon_liqinglian import current as li_current
    from native_dungeon_conglongxuan import current as clx_current
    from native_dungeon_rongsuwen import current as rong_current
    from native_dungeon_suyelai import current as su_current
    encounter = (tu_current(r) or jiang_current(r) or yan_current(r) or xuezi_current(r)
                 or lu_current(r) or li_current(r) or clx_current(r) or rong_current(r) or su_current(r))
    if encounter is not None:
        try:
            return encounter.stage_phase(e,packet,phase,proposed,finish_phase)
        except OSError:
            # 首次写盘失败后，首领只会重试持有的原技能阶段和原存档。
            sealed_motion=career.motion if career is not None else None
            raise
    from native_dungeon_zhangjing import current as zhang_current
    zhang = zhang_current(r)
    if zhang is not None:return zhang.stage_phase(e,packet,phase,proposed,finish_phase)
    return finish_phase()
