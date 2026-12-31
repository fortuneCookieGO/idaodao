"""Owned entry phases against original, explicitly selected public monsters.

Uses the same EntrySkills ledger as private instances. Original scalar reach
and point collision follow the existing offline world policy; no nearest
target, quest credit, loot or sibling-vector aggregate is introduced.
"""
import hashlib,math,os,time
from dataclasses import replace
from native_career_state_patch import clone_plain
from native_purchase_store import copy_store_draft
from native_entry_skills import POLICY,damaging
from native_entry_runtime import _metadata,air_rush_cost,checked_snapshot
from native_dungeon_damage import quote_player_attack,_raw_node,DamageRejected,damage_parts
from native_dungeon_packets import build_unit_powers
from native_skill_cooldowns import binding as cd_binding,build_skill_cooldown
from skill_support import build_cast_failure
from world_mob_combat import _context,_mob,request_target,apply_quote,WorldCombatRejected
from static.world_mobs.world_mob_packets import accepted_identity,hit_feedback

def controller(w):
    return getattr(w.c.active[0],'entry_skills',None)

def snapshot(w,request):
    e=controller(w)
    if (e is None or e.actor!=w.mall.actor or e.profile['id']!=w.c.profile['id']
        or not w.active() or w.store.state.powers[0][0]<=0):raise ValueError('entry_world_owner_inactive')
    if not request.get('observe_only')and not e.handles(request['spell']):raise ValueError('entry_world_root_not_learned')
    sample=w._sample()
    if not sample:raise ValueError('fresh_native_position_unavailable')
    cast=w.casts.get((request.get('spell'),request.get('flow')))
    if cast and request.get('spell')==16106001 and cast.get('charged'):
        from native_taibai_player_feiyan import phase_context
        return phase_context(w,cast)
    if cast and cast.get('player_relation')is not None:
        return w.c.player_combat.context(request['spell'],request['flow'],request_target(cast['request']))
    from native_career_image_entry import target as image_target,effective as effective_request,context as image_context
    from native_taibai_current_source import self_cast as taibai_self_cast
    target=0 if taibai_self_cast(e.profile,request.get('spell')) else image_target(cast,request.get('target')or 0)
    from native_career_image_remote import cast_selection as remote_selection
    remote=remote_selection(w,e,request.get('spell'),request.get('flow'))
    if cast:
        try:locked=request_target(effective_request(cast))
        except WorldCombatRejected:locked=0
        if target and locked!=target and target!=cast.get('zhenwu_area_aim'):
            raise ValueError('entry_world_target_changed')
        target=locked
    from native_tianxiang_fusion import stopping as liufeng_stopping
    if liufeng_stopping(e,request.get('spell')):target=0
    from native_wudu_xp_area import handles as xp_area
    if xp_area(e,request.get('spell')):target=0
    from native_bianfu_entry import handles as bianfu_handles
    if bianfu_handles(e,request.get('spell')):target=0
    mob=w.state['mobs'].get(target)if target else None
    from native_zhenpai_recast import input_owned as town_root
    if mob is not None and mob['hp'][0]<=0 and town_root(e,request.get('spell')):
        target=0;mob=None
    from native_career_entity_runtime import friend_target
    friend=friend_target(w,e,request.get('spell'),target,flow=request.get('flow'))
    from native_career_selection_lifetime import retired
    retired_aim=retired(w,e,cast,target,mob)if target else None
    if target and friend is None and remote is None:
        if retired_aim is None:
            req_obj=effective_request(cast) if cast else {}
            sid=request.get('spell')
            sel=(e.row(sid) if sid in e.rows else {}).get('selection',{})
            non_locked=bool(cast and req_obj.get('target_type') not in (1,5) and (sel.get('method',0)!=0 or req_obj.get('target_type')==0))
            if not cast or not mob:
                if non_locked:
                    target=0;mob=None
                else:
                    raise ValueError('entry_world_selected_target_unavailable')
            if target:
                try:
                    _mob(mob,_context(w.state),generation=cast['generation'],service_actor_ids=w.c.npcs.by_actor)
                    if target not in w.visible:raise ValueError('entry_world_target_not_visible')
                except (ValueError,WorldCombatRejected):
                    if non_locked:
                        target=0;mob=None
                    else:
                        raise
    position=tuple(sample['physical_position'])+(sample['position'][3],)
    if request.get('spell')==12104001 and not request.get('observe_only'):
        from native_tianxiang_current_source import blood_enabled,blood_aim
        if blood_enabled(e):
            if cast and cast.get('zhenwu_area_aim'):
                service=w.c.player_combat
                with service.manager.registry.lock:
                    service.c.fashion_youyu.publish_current()
                    grant=service.manager.relations.authorize(service.lease,cast['zhenwu_area_aim'],
                        root=12104001,flow=request['flow'])
                    try:blood_aim(grant)
                    finally:service.manager.relations.grants.pop(grant.token)
            elif mob is None or position[3]!=mob['physical_position'][3] or math.dist(position[:3],mob['physical_position'][:3])>1600:
                raise ValueError('绝命伞需要原根1600cm内同物理层的真实所选目标')
    powers=clone_plain(w.c.active[1].bag.effect_handler.powers);powers.update(w.store.state.powers)
    from native_common_skills import equipment_snapshot
    facts=getattr(w.c,'skill_facts',None)
    scope=(e.actor,w.map_id,w.scene,0)
    context=dict(scope=scope,powers=powers,target=target or None,target_powers={0:tuple(friend['hp'])}if friend else {0:tuple(mob['hp'])}if mob else {},
        target_is_player=False,distance=math.dist(position[:3],friend['position'][:3]if friend else mob['physical_position'][:3])if friend or mob else 0,
        position=position,wire_position=tuple(sample['position']),battle=bool(target),private=False,equipment=equipment_snapshot(w.store.state,now=w.store.wall_clock()),
        native_grounded=bool(facts and facts.grounded(scope,sample)),native_height=facts.height(scope,sample)if facts else None,
        native_status=clone_plain(sample.get('native_status',{})))
    context['native_position_sequence']=sample.get('placement_sequence',0)
    from fashion_moon_rest import ROOT as MOON_REST
    if request.get('spell')==MOON_REST:context['moon_rest_sign_in_total']=w.store.state.welfare['total']
    if friend is not None:context.update(original_owned_sister_target=True,target_position=friend['position'],target_is_enemy=False,target_is_boss=False)
    elif retired_aim is not None:
        context.update(target=None,target_powers={},distance=0,locked_selected_target=target,
            target_aim_position=retired_aim,target_aim_policy='actual retired selected spawn;aim only,no hostile/hit authority')
    elif mob is not None:context['target_position']=tuple(mob['physical_position'])
    context=image_context(cast,context,root=request.get('spell'),flow=request.get('flow'))
    from native_air_fact import project as project_air
    from native_career_cast_bridge import bind_owner
    bind_owner(w,e,context)
    from native_facing_fact import project as project_facing
    from native_follow_mode_fact import project as project_follow
    from fashion_paired_flight import project_idle
    context=project_idle(context,sample)
    return project_follow(project_facing(project_air(context,sample),sample),sample)

def authority(w,action,proposal):
    if action=='dedicated_driver':
        from native_career_driver_parent import cast_authority
        return cast_authority(w,proposal)
    if action=='dedicated_wudu':
        from native_career_dedicated_bridge import wudu_authority
        return wudu_authority(w,proposal)
    if action=='snapshot':request=proposal
    elif action=='commit':request=dict(spell=proposal['spell'],flow=proposal['flow'],target=0)
    else:raise ValueError('Invalid public entry authority action')
    check_groups=proposal['spell']==20162407 or not proposal.get('observe_only')
    context,shared_binding=checked_snapshot(w,controller(w),request,snapshot,check_groups)
    if action=='snapshot':return context
    e=controller(w);sid=proposal['spell'];flow=proposal['flow'];key=(sid,flow)
    if context['scope']!=proposal['scope']:raise ValueError('Entry public scope changed before commit')
    from native_common_skills import validate_mount_replacement_commit
    validate_mount_replacement_commit(e,proposal,context)
    from literal_skill_books import commit_context as cosmetic_commit_context
    context=cosmetic_commit_context(w.terrain,proposal,context)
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
    shenbing_charge=prepare_shenbing_charge(w,proposal,context)
    cast=w.casts.get(key)
    if cast is None or cast['charged']:raise ValueError('Entry public preflight missing or repeated')
    from native_bianfu_entry import charge_metadata,validate_before_store as validate_bianfu,committed as committed_bianfu
    mp,cd=_metadata(e,sid);mp,cd,recast=charge_metadata(e,proposal,mp,cd)
    from native_career_sequence import charge_metadata as career_charge_metadata
    mp,cd,career_recast=career_charge_metadata(e,proposal,mp,cd,context);recast=recast or career_recast
    from native_zhenpai_recast import charge_metadata as town_charge_metadata
    mp,cd,town_recast=town_charge_metadata(e,proposal,mp,cd);recast=recast or town_recast
    binding=cd_binding(sid);cdkey=binding['cd_id']if binding else sid
    if not recast and w.clock()<w.cooldowns.get(cdkey,0):raise ValueError('cooldown')
    from native_career_cast_bridge import check_release_hold
    check_release_hold(e,w,sid,recast=recast)
    changed=clone_plain(proposal['costs'])
    for index in changed:
        if tuple(context['powers'].get(index,()))!=tuple(proposal.get('expected_powers',{}).get(index,())):
            raise ValueError('Entry public resource changed before commit')
    current,maximum=changed.get(1,w.store.state.powers[1])
    if current<mp:raise ValueError('insufficient_mp')
    proposed=copy_store_draft(w.store.state)
    if mp and sid!=1103200:changed[1]=(current-mp,maximum)
    for index,pair in changed.items():
        if index in(0,1,4):proposed.powers[index]=tuple(pair)
    from native_shenbing_passive_entry import prepare as rose_prepare,validate_before_store as rose_validate,committed as rose_committed
    rose=rose_prepare(e,proposal,context,w.store,proposed,changed)
    if rose is not None:proposed,changed=rose.after_state,rose.changes
    packets=[]
    suppress_tianfeng_cd=(
        os.environ.get('TD_FAST_MOVEMENT')=='1' and (
            (sid==16101001 and proposal.get('original_manual_chain',{}).get('grouped')is True)
            or (sid==15301001 and (recast or bool(proposal.get('state',{}).get('career_semantics',{}).get('2',{}).get('statuses',{}).get('cloud_combo'))))
        )
    )
    if binding and cd and 'bianfu_transition'not in proposal and '_town_window'not in proposal and not suppress_tianfeng_cd:
        packets.append(build_skill_cooldown(binding,total_ms=cd))
    resets=[]
    for reset in proposal.get('common_cooldown_resets',[]):
        if(sid!=1105013 or w.c.profile['id']!=3 or reset.get('skill_group')!=13121001
            or reset.get('operation')!='Replace'or type(reset.get('value'))is not int or reset['value']!=0
            or reset.get('source_skill')!=1105013):raise ValueError('Unproved original Common cooldown reset')
        target_binding=cd_binding(13121001);resets.append((13121001,target_binding))
        if target_binding:packets.append(build_skill_cooldown(target_binding,total_ms=0,remaining_ms=0))
    scope=dict(actor=e.actor,map_id=w.map_id,scene=w.scene,instance=0,boss=context['target'],generation=cast['generation'])
    prefix=hashlib.sha256(repr((proposal['scope'],sid,flow,proposal['generation'],cast['serial'])).encode()).hexdigest()
    local_fx=None
    if 'bianfu_transition'in proposal:
        import native_bianfu_local_bridge as local_bridge
        local_fx=local_bridge.prepare(e,proposal['bianfu_transition'],context,
            registry=local_bridge.world_registry(w,e,context),draft_state=proposal['state'])
        proposal['state']=local_fx.state_after
        proposal['packets'].extend(local_fx.packets)
        local_bridge.validate(local_fx,context['powers'])
    validate_bianfu(e,proposal,context['powers'])
    rose_validate(e,rose,proposal,context)
    from native_story_quick_buffs import prepare_skill_out,publish_skill_out
    story_plan=prepare_skill_out(w.c,proposed,sid)
    from native_career_cast_bridge import prepare_commit as prepare_career,installed as install_career
    career=prepare_career(w,e,proposal,context,proposed,changed,bianfu=local_fx,
        initial_cooldowns={cdkey:w.clock()+cd/1000}if not recast else{})
    if career is not None:proposed,changed=career.store,career.changes
    if sid==16107001 and career is not None:
        from native_taibai_current_source import fenglei_followup_groups
        shared_binding=fenglei_followup_groups(shared_binding,proposal)
    # Preserve the original leading resource notification,using the final
    # composed transition exactly once and encoding it before the Store.
    power_packet=build_unit_powers(e.actor,powers=changed)if changed else None
    if sid==17100001 and career is not None and career.speed is None and career.wudu_marker is None and proposed==w.store.state:
        career=replace(career,store=w.store.state)
    elif story_plan is not None or career is not None or rose is not None or 'bianfu_transition'in proposal or any(i in(0,1,4)for i in changed):
        w.store._commit(proposed)
    rose_committed(e,rose)
    committed_bianfu(e,proposal,context['powers'])
    if local_fx is not None:local_bridge.committed(local_fx,context['powers'])
    packets.extend(install_career(w,e,proposal,career))
    packets.extend(publish_skill_out(story_plan))
    if power_packet is not None:packets.insert(0,power_packet)
    w.c.active[1].bag.effect_handler.powers.update(changed)
    if sid==16102001:cast['wuhen_interruption']=e.interruption_serial
    cast.update(charged=True,entry_controller=id(e),entry_generation=proposal['generation'],entry_scope=scope,entry_prefix=prefix)
    if context.get('target')in w.state['mobs']:
        cast['locked_target_pose']=tuple(w.state['mobs'][context['target']]['physical_position'])
    if not recast:w.cooldowns[cdkey]=w.clock()+cd/1000
    if sid==20162407:
        summons=w.c.fashion_summons;now=summons.clock()
        group,=(g for g in binding['groups']if g['id']==0);ms=int(group['duration_ms'])
        until=now+ms/1000
        summons.cooldowns[(e.actor,0)]=until;summons.performance_gcd=(e.actor,until,ms)
        from cooldown_protocol import CooldownRow,build_cooldown_instance
        packets.append(build_cooldown_instance([CooldownRow(0,0,ms,ms)]))
    elif shared_binding:
        group0=[g for g in shared_binding['groups']if g['id']==0 and g['duration_ms']>0]
        if group0:
            summons=w.c.fashion_summons;group,=group0;ms=int(group['duration_ms']);until=summons.clock()+ms/1000
            summons.cooldowns[(e.actor,0)]=until;summons.performance_gcd=(e.actor,until,ms)
            summons.shared_group_sources[(e.actor,0)]=(shared_binding['id'],until,ms)
            from cooldown_protocol import CooldownRow,build_cooldown_instance
            packets.append(build_cooldown_instance([CooldownRow(0,0,ms,ms)]))
    if shared_binding and any(g['id']!=0 for g in shared_binding['groups']):
        summons=w.c.fashion_summons
        packets.extend(summons._install_shared_groups(e.actor,shared_binding,summons.clock()))
    if career is not None:w.cooldowns.update(dict(career.action.primitive.cooldown_after))
    for group,target_binding in resets:
        w.cooldowns.pop(target_binding['cd_id']if target_binding else group,None)
        active=getattr(w,'active_cd_bindings',None)
        if active is not None and target_binding:active.pop(target_binding['cd_id'],None)
    w.emit('career_world_entry_cost_committed',spell=sid,flow=flow,changes=changed,policy=POLICY)
    from native_zhenpai_recast import committed as town_committed
    packets=town_committed(w,e,proposal,packets)
    return scope,committed_shenbing_charge(w,proposal,shenbing_charge,packets)

def owns_visual(w,packet):
    e=controller(w)
    if not(e and len(packet)>=24 and int.from_bytes(packet[4:8],'big')==0x15f
           and int.from_bytes(packet[16:24],'big')==e.actor):
        return False
    from native_taibai_current_source import is_feiyan_interrupt
    from native_shendao_description_source import is_channel_bar_interrupt
    return (packet in e.issued
            or (e.profile['id']==1 and is_feiyan_interrupt(packet))
            or (e.profile['id'] in (8,2) and is_channel_bar_interrupt(packet)))

def accept(w,packet):
    from native_career_phase_guard import invoke
    from fashion_shuangfei import phase_scope
    e=controller(w)
    if e is not None and e.profile['id']==1:
        from native_taibai_current_source import is_feiyan_interrupt,deliver_feiyan_interrupt
        if is_feiyan_interrupt(packet):return deliver_feiyan_interrupt(w,e,packet)
    if e is not None and e.profile['id'] in (8,2):
        from native_shendao_description_source import is_channel_bar_interrupt,deliver_channel_bar_interrupt
        if is_channel_bar_interrupt(packet):return deliver_channel_bar_interrupt(w,e,packet)
    phase=e.authorize(packet) if e is not None else None
    if phase and phase['kind']=='default' and phase.get('done'):return []
    with phase_scope(w,e,phase):
        if phase and phase['kind']=='default' and (e.profile['id']==5 or e.profile.get('_description_semantics_enabled')is True):
            with w.basic_attack_pose():
                return invoke(w,e,packet,_accept)
        return invoke(w,e,packet,_accept)


def _accept(w,packet):
    e=controller(w)
    if not owns_visual(w,packet):return None
    phase=e.authorize(packet)
    if phase is None:return []
    key=(phase['root'],phase['flow']);cast=w.casts.get(key)
    if not cast or cast.get('entry_controller')!=id(e)or cast.get('entry_generation')!=phase['generation']:return []
    from native_player_combat_skills import SHANGSHAN
    from native_player_combat_shangshan_pursuit import MOTION as SHANGSHAN_MOTION
    if cast.get('player_relation')is not None and phase['root'] not in (15322450,16106001) and (phase['root']!=SHANGSHAN or SHANGSHAN_MOTION in phase):
        return w.c.player_combat.accept(packet,phase,cast)
    from native_career_image_transfer import accept as accept_remote_image
    remote_result=accept_remote_image(w,e,packet,phase)
    if remote_result is not None:return remote_result
    try:
        if phase['root']==SHANGSHAN and cast.get('player_relation') is not None:
            w.c.player_combat.bind_shangshan_motion(phase,cast)
        context=snapshot(w,dict(spell=key[0],flow=key[1],target=cast['entry_scope']['boss']or 0,
            observe_only=bool(phase.get('literal_book_anchor')and e.data['entries'][key[0]].get('literal_temporary_sources')
                or phase.get('mount_replacement_serial')and e.data['entries'][key[0]].get('mount_replacement'))))
    except (ValueError,WorldCombatRejected):e.cancel('world_scope_unavailable');return []
    actual=dict(actor=e.actor,map_id=w.map_id,scene=w.scene,instance=0,boss=context.get('locked_selected_target',context['target']),generation=cast['generation'])
    if actual!=cast['entry_scope']:e.cancel('world_target_scope_changed');return []
    if phase['kind']!='default':
        if phase['kind']=='open' and phase['root']==16106001:
            from native_taibai_current_source import feiyan_visual_phase
            # 飞燕的准备动作已随受理回包发出，此处推进读条截止。
            if feiyan_visual_phase(phase):return []
        from native_changsheng_fusion_puppet import open_visual as fusion_puppet_open
        opened=fusion_puppet_open(w,e,phase,packet)
        if opened is not None:return opened
        from native_basic_attack_motion import accept_open as accept_basic_open
        basic_open=accept_basic_open(w,packet,phase,context)
        from native_zhenwu_target_visuals import phase_visual as zhenwu_phase_visual,phase_packets
        return basic_open if basic_open is not None else phase_packets(e,phase,[zhenwu_phase_visual(e,phase,packet,context)])
    receipt='entry:'+cast['entry_prefix']+f':{phase["ordinal"]}:{phase["skill"]}'
    if receipt in w.state['receipts']:return []
    context['_chuanfeng_phase_receipt']=receipt
    from native_changsheng_fusion_puppet import wait_phase as fusion_puppet_wait
    if fusion_puppet_wait(w,e,packet,phase,context):return []
    from native_career_umbrella_source import prepare_context as umbrella_context
    waiting,context=umbrella_context(w,e,packet,phase,context)
    if waiting:return []
    import native_career_motion_bridge as description_motion
    from native_xueyi_sister_command import prepare_context as xueyi_command_context
    if xueyi_command_context(w,e,packet,phase,context):return []
    description_move=None
    from native_career_sister_combat import SISTER_ONLY,source_visual
    sister_only=e.profile.get('_description_semantics_enabled')is True and e.profile['id']==11 and phase['root']in SISTER_ONLY
    if e.profile.get('_description_semantics_enabled')is True and not sister_only:
        description_move=description_motion.begin_or_ready(w,e,packet,phase,context,[])
        if isinstance(description_move,description_motion.Pending):return []
    if key[0]==SHANGSHAN and cast.get('player_relation')is not None:
        from native_career_phase_sources import shangshan_pursuit_landed
        if shangshan_pursuit_landed(description_move):
            return w.c.player_combat.accept(packet,phase,cast,pursuit_motion=description_move)
    from native_entry_motion import prepare,committed
    motion=None if sister_only or description_motion.owns_phase(e,phase,packet)else prepare(w,packet,phase,context)
    if motion and motion['pending']:return []
    if motion and motion.get('shenbing_context') is not None:context=motion['shenbing_context']
    base_packet=description_move.visual if description_move is not None else motion['packet']if motion else packet
    from native_basic_attack_motion import prepare as prepare_basic_motion,committed as committed_basic_motion
    basic_motion=None if sister_only or description_motion.owns_phase(e,phase,packet)else prepare_basic_motion(w,base_packet,phase,context)
    if basic_motion:base_packet=basic_motion['packet']
    if sister_only:base_packet=source_visual(w,e,phase,base_packet,context)
    from native_career_description_selection import MARKER as GUIXUAN_SOURCE,phase_visual as description_phase_visual
    from native_player_combat_skills import DAFA,GUIXUAN
    base_packet=description_phase_visual(e,phase,base_packet,context)
    from native_career_sequence import phase_context
    row,context=phase_context(e,phase,context)
    from native_career_phase_sources import can_damage as career_can_damage,caster as career_caster,shangshan_pursuit_row
    row=shangshan_pursuit_row(row,description_move)
    if e.data['entries'][phase['root']].get('literal_book'):
        context=dict(context,literal_book_root=phase['literal_book_anchor'])
    import native_career_phase_bridge as career_bridge
    worker=career_bridge.working_controller(e,phase)
    import fashion_spirit_formation as spirit
    formation=None
    state=e.fresh_state(context['scope']);status=[];changes={}
    reason=e.range_reason(key[0],row,context)
    if reason is None and motion and (key[0] in (1101800,1103200) or row.get('career_flight_stage') or motion.get('document_motion_blocked')):
        reason=motion.get('reason')
    try:
        if row['id']!=phase['root']and e.data['entries'][phase['root']].get('literal_book'):
            from literal_skill_books import context_now as cosmetic_context
            context=cosmetic_context(row,context)
        if reason is None and row['id']!=key[0]:worker.check(row,state,context)
        if reason is None:
            from native_career_phase_precast import prepare as prepare_actual_precast
            state,context,base_packet,precast_packets,precast_costs=prepare_actual_precast(worker,e,phase,row,state,context,base_packet)
            status.extend(precast_packets);changes.update(precast_costs)
        if reason is None and row['id']!=key[0]:
            _,extra_costs=worker.operations(row,'CostExtraFunc',state,context,status);changes.update(extra_costs)
            if key[0] in spirit.ROOTS:
                formation=spirit.stage(w.c.fashion_summons,worker,key[0],row,state,context,
                                      cast['request']['caster_direction'])
            else:
                casts,extra=worker.operations(row,'LogicFunc',state,context,status);changes.update(extra)
                import fashion_juling_rest as juling
                if key[0]==juling.ROOT:juling.settle(worker,casts,state,context,status)
                if phase.get('literal_stop_source') is not None:
                    from fashion_stop_skills import finish_umbrella
                    finish_umbrella(worker,phase,state,status)
        if reason is None and key[0]==1103200 and motion and motion.get('issued_motion'):
            changes[1]=air_rush_cost(e,context)
    except ValueError as exc:reason=str(exc)
    from native_zhenwu_target_visuals import phase_visual as zhenwu_phase_visual
    base_packet=zhenwu_phase_visual(e,phase,base_packet,context)
    from native_career_prepare_visual import phase_visual as prepare_phase_visual
    base_packet=prepare_phase_visual(e,phase,base_packet,context)
    if reason is None:
        from native_career_image_area import automatic as automatic_image_area
        automatic=automatic_image_area(w,e,packet,phase,row,context,state,changes,base_packet,worker,status,motion=description_move)
        if automatic is not None:
            if basic_motion:committed_basic_motion(w,basic_motion)
            committed(w,phase,motion,accepted=True)
            return automatic
    career_phase=career_bridge.prepare(w,e,phase,row,context,state,changes)if reason is None else None
    newstate=None;quote=None;area_quotes=None;feedback=[base_packet]
    from native_wudu_xp_area import handles as xp_area,quote_phase
    from native_shenbing_penetration_runtime import handles as penetration_handles,quote_phase as penetration_phase
    career_batch=None
    if reason is None and career_phase is not None:
        from native_career_primary_batch import quote as quote_career_batch
        from native_career_action_owner import StaleOwnerPosition
        try:
            from native_player_combat_skills import POJUN,TAIBAI_YULUO,TAIBAI_YULUO_LEAVES,TIANXIANG_BLOOD,CONGLONG_PULAO,CONGLONG_BAXIA,WUDU_FEIQUE_FORM
            from native_zhenwu_shouzhong_swords import MARKER as SWORD_SOURCE
            from native_player_combat_taibai_area import enabled as taibai_yuluo_area
            from native_player_combat_heguang import pojun_area_phase
            scales_with_players=(pojun_area_phase(e,phase) or '_zuiyin_pojun_center' in row or row['id']==WUDU_FEIQUE_FORM or key[0] in (19290001,19170201,TIANXIANG_BLOOD,CONGLONG_PULAO,CONGLONG_BAXIA) or key[0]==POJUN and '_daquying_second' in row or key[0]==DAFA and SWORD_SOURCE in row
                or key[0]==GUIXUAN and GUIXUAN_SOURCE in row and 18112300 in e.profile.get('_knack_deco_groups',())
                or key[0]==TAIBAI_YULUO and phase['skill']==TAIBAI_YULUO_LEAVES[1] and taibai_yuluo_area(e.profile))
            if scales_with_players and getattr(w.c,'player_combat',None) is not None:
                from native_player_combat_zhenwu_area import second_batch,begin_second
                player=w.c.player_combat
                career_batch=second_batch(player,phase,packet)
                if career_batch is None:
                    career_batch=quote_career_batch(w,e,packet,base_packet,phase,row,context,state,changes)
                    if career_batch is not None and career_batch.player_wave is not None:
                        begin_second(player,career_batch,packet,base_packet,row,state,changes,description_move)
                        return []
            else:
                career_batch=quote_career_batch(w,e,packet,base_packet,phase,row,context,state,changes)
            if career_batch is not None:
                draft=career_batch.world
                primary_quotes=list(career_batch.quotes)
                primary_feedback=list(career_batch.feedback)
                if career_batch.player_wave is None:
                    draft,primary_quotes=w._stage_selected_partner_assist(draft,cast,primary_quotes,primary_feedback)
                career_phase=career_batch.phase
                newstate,area_quotes,feedback=draft,primary_quotes,primary_feedback
        except StaleOwnerPosition:raise
        except (ValueError,DamageRejected,WorldCombatRejected)as exc:
            reason=str(exc);career_phase=None;career_batch=None;newstate=None;feedback=[base_packet]
    if career_batch is not None:pass
    elif reason is None and xp_area(e,key[0]):
        try:newstate,area_quotes,feedback=quote_phase(w,e,cast,row,context,receipt,base_packet)
        except (ValueError,DamageRejected,WorldCombatRejected)as exc:reason=str(exc);newstate=None;area_quotes=None;feedback=[base_packet]
    elif reason is None and penetration_handles(e,key[0]):
        try:newstate,area_quotes,feedback=penetration_phase(w,e,cast,row,context,receipt,base_packet)
        except (ValueError,DamageRejected,WorldCombatRejected)as exc:reason=str(exc);newstate=None;area_quotes=None;feedback=[base_packet]
    elif reason is None and context['target']and(career_can_damage(e,row)if career_phase is not None else damaging(row)):
        try:
            sample=w._sample()
            if sample is None:raise ValueError('fresh_native_position_unavailable')
            caster=w._caster(sample)
            if career_phase is not None:caster,_,_=career_caster(e,caster,row)
            else:
                data={**caster.skill_catalog,'nodes':dict(caster.skill_catalog['nodes'])};data['nodes'][str(row['id'])]=_raw_node(row)
                caster=replace(caster,learned_skills=(*caster.learned_skills,row['id']),skill_catalog=data)
            mob=w.state['mobs'][context['target']]
            npc=_mob(mob,_context(w.state),generation=cast['generation'],service_actor_ids=w.c.npcs.by_actor)
            npc=e.modify_combatant(npc)
            from native_shenbing_hit import quote_player as quote_shenbing_hit
            from native_entry_event_bridge import quote_arguments
            from native_career_image_damage import quote_player as quote_image_primary
            plan=quote_image_primary(career_phase,career_bridge.quote_owner(career_phase,w),row['id'],caster,npc,root=key[0],context=context,policy='offline-dungeon-combat-v1',rng=career_bridge.quote_rng(career_phase,w),aggregate_combo=False,
                **career_bridge.quote_arguments(career_phase,quote_arguments(e,phase,context)))
            quote=dict(context=_context(w.state),receipt=receipt,cast_serial=cast['serial'],request_flow=key[1],
                target=mob['actor'],template_id=mob['template_id'],generation=mob['generation'],
                expected_position=tuple(mob['physical_position']),damage_plan=plan,
                death_token=f"{w.scene}:{mob['actor']}:{mob['generation']}"if plan['killed']else None)
            from native_career_image_damage import subject_quote as image_subject_quote
            subject_quote=image_subject_quote(career_phase,quote)
            entry=w.entries[mob['point_id']]
            if entry['actor']!=mob['actor']or entry['generation']!=mob['generation']:raise ValueError('stale_world_entry')
            if plan['damage']:
                feedback=hit_feedback(base_packet,target=mob['actor'],damage=plan['damage'],hp=plan['new_hp'],caster=e.actor,
                    skill_id=row['id'],request_flow=key[1],critical=int(any(h['critical']for h in plan['hits'])),dingli=plan['new_dingli'],parts=damage_parts(plan['hits']),
                    timestamp=int(time.time())if plan['killed']else None)
            from native_career_image_damage import quoted_hit as image_quoted_hit,feedback as image_feedback
            image_hit=image_quoted_hit(career_phase)if career_phase is not None else None
            if image_hit is not None:
                feedback[0]=image_feedback(image_hit,base_packet)
            newstate,_=apply_quote(w.state,subject_quote)
            if image_hit is None:
                newstate,quote=w._stage_partner_assist(newstate,cast,quote,feedback)
        except (ValueError,DamageRejected,WorldCombatRejected)as exc:reason=str(exc);quote=None;newstate=None;feedback=[base_packet]
    proposed=copy_store_draft(w.store.state)
    if reason:state=e.fresh_state(context['scope']);status=[];changes={}
    else:
        from native_entry_effects import apply
        if area_quotes:
            from native_wudu_chuanfeng import entry_effect
            for area_quote in area_quotes:entry_effect(worker,key[0],state,context,area_quote['damage_plan'],status)
        apply(worker,w.c.profile,key[0],row,state,context,quote['damage_plan']if quote else None,status,changes,now=w.clock(),phase=phase)
        if motion and motion.get('issued_motion'):
            state['air_until']=w.clock()+motion.get('air_seconds',0.)
            if motion.get('air_seconds',0)>0:state['status']['owned_air_geometry']=True
    from native_entry_motion import clear_failed_air_state
    clear_failed_air_state(w,phase,motion,state,status)
    from native_career_image_damage import isolate_original_target_effects,sanitize_original_packets
    state,removed_image_effects=isolate_original_target_effects(w,e,context,e.fresh_state(context['scope']),state)
    status,removed_image_wire=sanitize_original_packets(w,e,context,status,removed_image_effects)
    if removed_image_effects or removed_image_wire:w.emit('career_image_original_effects_unexecuted',effects=list(removed_image_effects),packets=list(removed_image_wire))
    from native_basic_attack_hit_effects import prepare as prepare_basic_hit,committed as committed_basic_hit
    basic_hit=prepare_basic_hit(w,phase,row,context,quote['damage_plan']if quote else None)
    for index,pair in changes.items():
        if index in(0,1,4):proposed.powers[index]=tuple(pair)
    career=career_bridge.finish(career_phase,state,context,quote['damage_plan']if quote else None,changes,proposed,
        world_draft=newstate if newstate is not None else w.state,allocator_start=worker.serial,
        resolved=career_batch is not None,motion=description_move,primary_quotes=career_batch.quotes if career_batch is not None else())if reason is None else None
    if career_batch is not None:
        from native_career_primary_batch import validate as validate_career_batch
        validate_career_batch(career_batch)
    if career is not None:proposed,changes=career.store,career.changes
    from native_career_target_runtime import phase_prepare as prepare_target_motion,pending as target_pending,installed as install_target_motion
    target_move=prepare_target_motion(w,e,career,packet,phase)
    if target_pending(target_move):return []
    from world_experience_state import capture
    captured=capture(w,proposed,newstate) if career is None else False
    if reason is None and(phase.get('literal_stop_source')is not None
        or e.data['entries'][phase['root']].get('literal_book')and row['id']!=phase['root']):
        from fashion_speed_skills import stage as stage_cosmetic_speed
        state=stage_cosmetic_speed(e,state,context,status)
    if reason is None and row['id']!=phase['root']and e.data['entries'][phase['root']].get('literal_book'):
        from literal_skill_books import phase_battle_valid
        battle_row,battle_context=(formation.terminal,formation.context)if formation is not None else(row,context)
        if not phase_battle_valid(w.terrain,e,battle_row,phase,battle_context):return [build_cast_failure(phase['root'],phase['flow'])]
    if(key[0]==17100001 and career is not None and career.speed is None
        and not career.action.external_wudu and proposed==w.store.state):
        # The installed phase verifies exact Store object identity, including
        # for an empty effect batch. Bind its verified unchanged draft to it.
        career=replace(career,store=w.store.state)
    elif captured or career is not None or any(i in(0,1,4)for i in changes)or reason is None and(phase.get('literal_stop_source')is not None
        or e.data['entries'][phase['root']].get('literal_book')and row['id']!=phase['root']):
        w.store._commit(proposed)
    career_result=career_bridge.installed(career)
    if career_result is not None:
        state=career_result['state'];status.extend(career_result['packets'])
        newstate=career_result['world']
        if career_result['quotes']:
            area_quotes=[*(area_quotes if area_quotes is not None else[quote]if quote else()),*career_result['quotes']]
    from native_career_image_subject_rebind import prepare_world_install,after_world_install
    image_rebind=prepare_world_install(w,e,newstate,source=career)if career is not None else None
    # All encodings, CAS and durable pool changes precede transient mob/ledger
    # installation. Public monsters already use scene-local HP/receipts.
    if area_quotes is not None:
        _hit_info=accepted_identity(packet)
        w._install_hit(newstate,area_quotes,key,cast,_hit_info)
        status.extend(w._xinfa_after_hit(area_quotes,key,_hit_info))
        assist_defeated=any(q.get('partner_assist') and q['partner_assist'][2][0]==0 for q in area_quotes)
        cast['hit']=bool(phase['last'] or assist_defeated)
        if assist_defeated:e.cancel('world_target_defeated')
    elif quote:
        _hit_info=accepted_identity(packet)
        w._install_hit(newstate,[quote],key,cast,_hit_info)
        status.extend(w._xinfa_after_hit([quote],key,_hit_info))
        assist=quote.get('partner_assist')
        defeated=quote['damage_plan']['killed'] or bool(assist and assist[2][0]==0)
        cast['hit']=bool(phase['last']or defeated)
        if defeated:e.cancel('world_target_defeated')
    else:
        if career_result is not None:w.state=newstate
        _rc_limit=96 if __import__('os').environ.get('TD_FAST_MOVEMENT')=='1' else 512
        w.state['receipts']=[*w.state['receipts'],receipt][-_rc_limit:]
        if phase['last']:cast['hit']=True
    if reason is None:
        from native_career_wudu_baohun import first_stage_committed
        first_stage_committed(e,phase,state)
    from fashion_temporary_skills import changes as temporary_changes
    status.extend(temporary_changes(e,e.state,state))
    if reason is None and worker is not e and career_result is None:e.serial=worker.serial
    e.state=state;w.c.active[1].bag.effect_handler.powers.update(changes);phase['done']=True
    if key[0]==12104001:phase['tianxiang_blood_local_reason']=reason
    if reason is None:
        if phase.get('literal_stop_source') is not None:phase['literal_stop_committed']=True
        from fashion_fan_skills import phase_committed as fan_phase_committed
        fan_phase_committed(e,phase)
        if formation is not None:status.extend(spirit.install(w.c.fashion_summons,key[0],formation))
    after_world_install(image_rebind)
    status.extend(install_target_motion(w,e,target_move))
    state=e.state
    if basic_motion:committed_basic_motion(w,basic_motion)
    committed(w,phase,motion,accepted=reason is None)
    if phase.get('literal_stop_source') is not None and phase['ordinal']==2 and not row['behaviorID']:
        feedback.clear()
    feedback.extend(committed_basic_hit(w,basic_hit))
    if changes:feedback.append(build_unit_powers(e.actor,powers=changes))
    w.emit('career_world_entry_phase_committed',root=key[0],skill=row['id'],flow=key[1],ordinal=phase['ordinal'],reason=reason,policy=POLICY,
           coefficient_policy=__import__('native_career_phase_sources').coefficient_policy(row))
    from native_zhenwu_target_visuals import phase_packets
    from native_xueyi_sister_command import order_packets as order_xueyi_command
    cast_count=len(career_batch.visuals) if career_batch is not None else 1
    if reason is None and career_batch is not None and career_batch.player_wave is not None:
        from native_player_combat_zhenwu_area import installed
        installed(w.c.player_combat,career_batch,packet)
    elif reason is None and feedback and key[0]==GUIXUAN and phase['ordinal']>2 and GUIXUAN_SOURCE in row:
        from npc_terrain import show_committed_damage
        hits=career_batch.quotes if career_batch is not None else (quote,) if quote else ()
        if show_committed_damage(w.terrain,context['scope'],(hit['damage_plan']for hit in hits)):
            feedback[:cast_count]=[base_packet]
            cast_count=0
    if reason is None and feedback:
        from npc_terrain import show_native_damage_if_missing
        source_plans=career_batch.quotes if career_batch is not None else (quote,) if quote else ()
        for cast_packet in feedback[:cast_count]:
            if cast_packet is not base_packet:
                show_native_damage_if_missing(w.terrain,context['scope'],cast_packet,
                                              owned_source=source_plans[0]['damage_plan']['caster'] if source_plans else None)
    if cast.get('partner_assisted'):
        w._show_partner_feedback(cast['partner_entity']['actor'],feedback)
    if key[0]==16106001:
        if career_result is not None and getattr(w.c,'player_combat',None) is not None:
            w.c.fashion_youyu.publish_current()
        if phase['last'] and (career_batch is None or career_batch.player_wave is None):
            from native_taibai_current_source import finish_feiyan_visual
            status.extend(finish_feiyan_visual(e,phase))
    if (e.profile.get('id')==8 and key[0] in (19130001,19108001)) or (e.profile.get('id')==2 and key[0]==15304001):
        from native_shendao_description_source import channel_phase_packets
        has_dmg=bool(quote and quote['damage_plan'].get('damage')) or bool(area_quotes and any(q['damage_plan'].get('damage') for q in area_quotes))
        feedback=channel_phase_packets(e,phase,feedback,has_damage=has_dmg)
    return phase_packets(e,phase,order_xueyi_command(e,phase,[*feedback,*status]),
                         motion=description_move if reason is None else None)
