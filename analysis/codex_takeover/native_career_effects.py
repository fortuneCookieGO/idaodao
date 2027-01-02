"""Detached materialization of common career effect primitives.

The combat owner must validate before its single Store write and install only
after success. Sequence, movement, area damage and specialized pet/image
requests remain explicit deferred actions for their corresponding owners.
No request is silently reported as implemented. Native control animations are
not guessed: local action locks use the established NPC Stop packet.
"""
from dataclasses import dataclass,replace
import copy,math,hashlib,json
from collections import OrderedDict
from native_dungeon_packets import build_npc_stop
from native_skill_cooldowns import binding,build_skill_cooldown
from native_career_target_registry import Target,point,selected,within,validate as validate_target
from native_career_mechanic_state import profile_fingerprint
from native_longshou_party import SharedNpcTarget

_SEAL=object()
POLICY='offline-career-effects-transaction-v1'
STATS=frozenset(('external_attack_multiplier','internal_attack_multiplier','external_defense_multiplier',
    'internal_defense_multiplier','external_defense_add','internal_defense_add','internal_avoid_level_multiplier','crit_add','crit_damage_add','hit_add','hit_rate_add','evasion_add',
    'tenacity_add','tenacity_multiplier','speed_multiplier','speed_walk_add','speed_back_add','dingli_absorb_add','block_rate_add'))


def _number(value,name,minimum=0,maximum=86400):
    if type(value)not in(int,float)or not math.isfinite(value)or not minimum<=value<=maximum:
        raise ValueError('Invalid career effect '+name)
    return value


def _seconds(action,default=None):
    value=action.get('seconds',action.get('duration_seconds',action.get('duration',default)))
    milliseconds=action.get('milliseconds',action.get('duration_ms'))
    if milliseconds is not None:
        milliseconds=_number(milliseconds,'milliseconds',1,86400000)
        explicit=any(k in action for k in('seconds','duration_seconds','duration'))
        if explicit and value!=milliseconds/1000:raise ValueError('Conflicting career effect lifetime units')
        value=milliseconds/1000
    return _number(value,'duration',.001,86400)


@dataclass(frozen=True)
class TargetPatch:
    target:object
    changes:dict


@dataclass(frozen=True)
class Effects:
    seal:object
    token:object
    controller:object
    scope:tuple
    before_state:object
    before_scope:object
    before_generation:int
    before_serial:int
    after_serial:int
    state:dict
    packets:tuple
    targets:tuple
    cooldown_before:tuple
    cooldown_after:tuple
    deferred:tuple
    applied:tuple
    profile_sha256:str
    payload_sha256:str
    policy:str=POLICY


def _actors(action,controller,context,registry):
    target=action.get('target','self')
    if target in('self','source','EventSource',controller.actor):return (controller.actor,)
    if target in('nearby','area'):
        if registry is None:raise ValueError('Career area effect requires owned target registry')
        return tuple(t.actor for t in within(registry,action.get('origin',context['position']),
            _number(action.get('radius_cm',500),'local control radius',0,10000)))
    if target in('hit','selected','EventTarget',None):target=context.get('target')
    if type(target)is not int or target<=0:raise ValueError('Career effect target required')
    if target!=controller.actor:
        if registry is None:raise ValueError('Career effect requires owned target registry')
        selected(registry,target)
    return (target,)


def prepare(controller,actions,state,context,*,registry=None,cooldowns=None,allocator_start=None,cooldown_base=None):
    scope=context.get('scope');now=context.get('now',controller.clock())
    if type(scope)is not tuple or len(scope)!=4 or scope[0]!=controller.actor:raise ValueError('Career effects owned scope required')
    _number(now,'clock',0,2**53)
    if not isinstance(actions,(tuple,list))or len(actions)>512:raise ValueError('Bounded career actions required')
    from native_career_state_patch import clone_plain
    out=clone_plain(state);status=out.setdefault('status',{})
    leases=status.setdefault('career_effect_leases',{})
    controls=status.setdefault('career_controls',{})
    from native_taibai_player_poxue_effects import suppresses_control_output
    output_suppressed=suppresses_control_output(out,controller.actor,scope,now)
    packets=[];patches={};deferred=[];applied=[];cd_before={};cd_after={}
    clone=copy.copy(controller);clone.serial=controller.serial
    if allocator_start is not None:
        if type(allocator_start)is not int or not controller.serial<=allocator_start<=controller.serial+8192:
            raise ValueError('Career original PreCast allocator continuation invalid')
        clone.serial=allocator_start
    action_queue=list(actions)
    for action in action_queue:
        if type(action)is not dict or type(action.get('kind'))is not str:raise ValueError('Typed career action required')
        kind=action['kind'];root=action.get('source_root',context.get('root'))
        from native_shendao_fusion import effect as tianya_effect
        ended=tianya_effect(controller,action,out,context)
        if ended is not None:
            applied.append(ended);continue
        from native_tianxiang_fusion import effect as tianxiang_fusion_effect
        follow=tianxiang_fusion_effect(controller,action,out,context)
        if follow is not None:
            applied.append(follow);continue
        if type(root)is not int or root<=0:raise ValueError('Career effect source root required')
        from native_shendao_description_source import eagle_visibility
        eagle=eagle_visibility(controller,action,context,packets)
        if eagle is not None:
            applied.append(eagle);continue
        from native_zhenwu_fusion import effect as zhenwu_fusion_effect
        fusion_effect=zhenwu_fusion_effect(clone,action,out,context,packets)
        if fusion_effect is not None:
            applied.append(fusion_effect);continue
        from native_conglong_description_source import effect as conglong_description_effect
        conglong=conglong_description_effect(controller,action,out,context)
        if conglong is not None:
            applied.append(conglong);continue
        from native_tianxiang_current_source import effect as tianxiang_current_effect
        tx_effect=tianxiang_current_effect(controller,action,out,context)
        if tx_effect is not None:
            applied.append(tx_effect);continue
        from native_tianxiang_team_source import effect as tianxiang_team_effect
        tx_team=tianxiang_team_effect(controller,action,out,context)
        if tx_team is not None:
            applied.append(tx_team);continue
        from native_wanxiang_team_source import effect as wanxiang_team_effect
        wx_team=wanxiang_team_effect(controller,action,out,context)
        if wx_team is not None:
            applied.append(wx_team);continue
        from native_zhenwu_visual_resources import materialize as zhenwu_visual
        if zhenwu_visual(clone,action,out,context,packets):
            if kind=='zhenwu_shangshan_pursuit_buffs' and action.get('brace_target_control') and not output_suppressed:
                from native_zhenwu_visual_resources import SHANGSHAN_BRACE_TARGET_BUFFS,SHANGSHAN_COUNTER_MARKER
                marker=out['buffs'][str(clone.actor)].get(str(SHANGSHAN_COUNTER_MARKER))
                if marker and marker.get('shangshan_counter_event')==context['event_id']:
                    actor=action['counter_target'];target=selected(registry,actor);node=target.before
                    from native_dungeon_heart_sword_fire import blocks_control as heart_sword_blocks_control
                    if not (node.get('control_immune') is True or node.get('super_armor') is True
                            or node.get('superarmor') is True or now<node.get('super_armor_until',0)
                            or heart_sword_blocks_control(node,controller.actor,now)):
                        patch=patches.setdefault(actor,[target,{}])[1]
                        shared=type(target) is SharedNpcTarget
                        owner=patch.setdefault('career_shared_control',{}) if shared else patch
                        deadlines=owner.setdefault('shangshan_brace_until',{})
                        for buff,duration in SHANGSHAN_BRACE_TARGET_BUFFS:
                            clone.add_buff(out,actor,buff,duration,packets,at=now)
                            row=out['buffs'][str(actor)][str(buff)]
                            row.update(career_effect_source=root,career_effect_scope=scope)
                            deadlines[str(buff)]=row['until']
                        if not shared:
                            applied.append(dict(kind='local_control_stop',target=actor,
                                until=max(deadlines.values()),source_root=root))
            applied.append(dict(kind=kind,source_root=root));continue
        if kind=='shenwei_backwater_buff':
            buff_id=action.get('buff')
            if controller.profile['id']!=2 or buff_id not in (151110,151113,151114,151115):
                raise ValueError('Exact proven Shenwei backwater Buff ID required')
            seconds=_seconds(action,17)
            rows=out.setdefault('buffs',{}).setdefault(str(controller.actor),{})
            from native_buff_protocol import build_buff_remove
            for old_id in (151110,151113,151114,151115):
                old_row=rows.pop(str(old_id),None)
                if old_row and old_row.get('native'):
                    packets.append(build_buff_remove(controller.actor,old_id,old_row['serial']))
            clone.add_buff(out,controller.actor,buff_id,max(1000,round(seconds*1000)),packets,at=now)
            mark=out['buffs'][str(controller.actor)][str(buff_id)]
            mark.update(career_effect_source=root,career_effect_scope=scope,career_effect_policy=POLICY)
            applied.append(dict(kind=kind,buff=buff_id,seconds=seconds,source_root=root));continue
        if kind=='client_visual_buff':
            from native_buff_protocol import build_buff_add,build_buff_remove
            from native_tianxiang_mechanics import longxin_teji_active
            buff=action.get('buff_id')
            if buff!=121401 or not longxin_teji_active(controller.profile):
                raise ValueError('仅已装备长辛伞舞旋/盾特技时允许原121401客户端视觉Buff')
            actor=action.get('target',controller.actor)
            if actor!=controller.actor:raise ValueError('原121401客户端视觉Buff只能属于施法者')
            milliseconds=max(1,math.ceil(_seconds(action)*1000))
            if milliseconds>10000:raise ValueError('原121401客户端视觉Buff期限超出LOCAL上限')
            rows=out.setdefault('buffs',{}).setdefault(str(actor),{})
            old=rows.get(str(buff))
            if old and now<old.get('until',0):
                if old.get('client_visual_only')is not True or old.get('career_effect_source')!=root:
                    raise ValueError('外部原121401 Buff碰撞')
                if old.get('native'):packets.append(build_buff_remove(actor,buff,old['serial']))
            clone.serial=(clone.serial+1)&0xffffffff
            serial=clone.serial
            packets.append(build_buff_add(actor,buff,controller.actor,serial,milliseconds))
            rows[str(buff)]=dict(id=buff,group=buff,category=0,categories=[0,0,0,0],serial=serial,
                until=now+milliseconds/1000,native=True,original_lifetime_literal=milliseconds,
                lifetime_policy='offline literal ms',effective_categories=[0,0,0,0],
                extra_categories_captured=False,definition_captured=False,source=controller.actor,layers=1,
                client_visual_only=True,career_effect_source=root,career_effect_scope=scope,career_effect_policy=POLICY)
            applied.append(dict(kind=kind,source_root=root,buff=buff,target=actor,
                milliseconds=milliseconds,client_visual_only=True));continue
        if kind=='shenwei_instant_sky_buff':
            buff_id=action.get('buff')
            op=action.get('operation','add')
            if controller.profile['id']!=2 or buff_id not in (153031,153028,151111) or op not in ('add','remove'):
                raise ValueError('Exact proven Shenwei instant-sky Buff ID required')
            rows=out.setdefault('buffs',{}).setdefault(str(controller.actor),{})
            from native_buff_protocol import build_buff_add,build_buff_remove
            old_row=rows.pop(str(buff_id),None)
            if old_row and old_row.get('native'):
                packets.append(build_buff_remove(controller.actor,buff_id,old_row['serial']))
            if op=='add':
                run_forever=action.get('run_forever') is True
                seconds=0.0 if run_forever else _seconds(action,5)
                ms=0 if run_forever else max(1000,round(seconds*1000))
                clone.serial=(clone.serial+1)&0xffffffff
                serial=clone.serial
                rows[str(buff_id)]=dict(
                    id=buff_id,group=buff_id,category=0,categories=[0,0,0,0],effective_categories=[],
                    serial=serial,until=float('inf') if run_forever else now+ms/1000,
                    native=True,source=controller.actor,layers=1,
                    definition_captured=True,extra_categories_captured=True,
                    career_effect_source=root,career_effect_scope=scope,career_effect_policy=POLICY,
                )
                packets.append(build_buff_add(controller.actor,buff_id,controller.actor,serial,ms,run_forever=run_forever))
            applied.append(dict(kind=kind,buff=buff_id,operation=op,source_root=root));continue
        if kind=='resource_regeneration_lock' and controller.profile['id']==2:
            applied.append(dict(kind=kind,index=action.get('index',9),seconds=_seconds(action,17),source_root=root));continue
        if kind=='stance':
            buff=action.get('native_buff');operation=action.get('operation')
            allowed={6:(110100,{11015001,11010000}),7:(121180,{12118001}),13:(150011,{11170060})}
            expected=allowed.get(controller.profile['id'])
            if not expected or buff!=expected[0]or root not in expected[1]or root not in controller.profile.get('skills',()):
                raise ValueError('Exact learned career native stance source required')
            if operation not in('set','remove'):raise ValueError('Known career stance transition required')
            rows=out.setdefault('buffs',{}).setdefault(str(controller.actor),{})
            old=rows.get(str(buff))
            if old and(old.get('source')!=controller.actor or old.get('career_effect_source',root)!=root):
                raise ValueError('Foreign original stance marker collision')
            if operation=='remove':
                if old:
                    if old.get('native'):
                        from native_buff_protocol import build_buff_remove
                        packets.append(build_buff_remove(controller.actor,buff,old['serial']))
                    rows.pop(str(buff))
            else:
                if old is None or now>=old.get('until',0):clone.add_buff(out,controller.actor,buff,0,packets,lifetime='scene',at=now)
                mark=out['buffs'][str(controller.actor)][str(buff)]
                if mark.get('definition_captured')is not True:raise ValueError('Original stance definition unavailable')
                mark.update(career_effect_source=root,career_effect_scope=scope,career_effect_policy=POLICY)
        elif kind in('cooldown','set_cooldown'):
            skill=action.get('skill',action.get('root'))
            if type(skill)is not int or skill not in controller.profile.get('skills',()):raise ValueError('Career cooldown root must be learned')
            if cooldowns is None:raise ValueError('Career cooldown owner required')
            bind=binding(skill);key=bind['cd_id']if bind else skill
            before=cooldowns.get(key,0);cd_before.setdefault(key,before)
            _number(before,'existing cooldown',0,2**53)
            initial=(cooldown_base or{}).get(key,before)
            _number(initial,'initial quoted cooldown',0,2**53)
            previous=cd_after.get(key,initial)
            after=(now+_number(action.get('total_ms'),'cooldown length',0,86400000)/1000 if kind=='set_cooldown'
                   else now if action.get('reset')is True else max(now,previous+_number(action.get('delta_ms'),'cooldown delta',-86400000,86400000)/1000))
            cd_after[key]=after
            if bind:
                remaining=max(0,math.ceil((after-now)*1000))
                total=bind['native_cd_ms']
                if root==17104001 and skill in (17104001,17111001) and remaining:
                    # 飞雀破军缩短剩余时间，图标总时长沿用本次诀要的施放配置。
                    from native_dungeon_damage import skill_metadata
                    total=skill_metadata(skill,controller.profile)['cooldown_ms']
                packets.append(build_skill_cooldown(bind,total_ms=max(remaining,total) if remaining else 0,remaining_ms=remaining))
        elif kind in('control','control_request','control_area'):
            if output_suppressed:
                applied.append(dict(kind='control_output_suppressed',source_root=root));continue
            control=action.get('control',action.get('effect'))
            if type(control)is not str or not control:raise ValueError('Career control kind required')
            seconds=_seconds(action,2);controlled_actors=[]
            for actor in _actors(dict(action,target=action.get('target','nearby'if kind=='control_area'else'hit')),controller,context,registry):
                if actor==controller.actor:
                    deferred.append(dict(action,reason='self control requires original incoming control owner'));continue
                target=selected(registry,actor);node=target.before
                from native_player_combat_targets import PlayerTarget
                if type(target)is PlayerTarget:
                    relation=target.relation
                    if(controller.profile['id']==4 and root==14112001
                       and action.get('source_root')==14112001 and action.get('feature')=='bind.start'
                       and relation.root==14112001 and relation.source.actor==controller.actor
                       and relation.target.actor==actor and relation.flow==context['flow']):
                        deferred.append(dict(action,executed=False,
                            owner='native_player_combat_tangmen_bind receiver transaction',
                            reason='真人控制由原切磋受方Store/ACK事务安装'))
                        continue
                    raise ValueError('真人控制必须由已接入的受方事务处理')
                liyuan=controller.profile['id']==0 and root==18106001 and action.get('feature')in('liyuan.control','liyuan.finish')
                from native_dungeon_heart_sword_fire import blocks_control as heart_sword_blocks_control
                if(node.get('control_immune')is True or node.get('super_armor')is True
                    or node.get('superarmor')is True or now<node.get('super_armor_until',0)
                    or heart_sword_blocks_control(node,controller.actor,now)):
                    # 原181555（Category4=16）轻功封禁独立于压制和浮空免疫。
                    if liyuan and action.get('disable_qinggong')is True:
                        from native_career_target_conditions import materialize as target_condition
                        target_condition(controller,dict(kind='debuff',source_root=root,target=actor,
                            status='liyuan_seal',disable_qinggong=True,seconds=seconds),out,context,registry)
                        patches.setdefault(actor,[target,{}])
                    applied.append(dict(kind='control_resisted',target=actor,source_root=root));continue
                pursuit=controller.profile['id']==0 and root in (18110001,18150001) and action.get('feature')=='zhenwu.pursuit_control'
                counter=(controller.profile['id']==0 and root==18110001 and action.get('feature')=='shangshan.counter_control'
                    and action.get('original_counter_defender')is True)
                airborne=control in ('airborne','knockup','launch')
                canglong=root==16103001 and action.get('feature')=='canglong.defender'
                feiyan=root==16106001 and action.get('feature')=='feiyan.defender'
                fenglei=root==16107001
                poxue=root==16109001 and control=='seal_move_and_skills'
                input_bind=root in (16105001,16108001,16113001) and action.get('feature')=='taibai.input_defender'
                movement_only=(fenglei or input_bind) and control=='bind'
                weiming=controller.profile['id']==0 and root==18103001 and action.get('feature')=='weiming.final_body'
                wuyun=(controller.profile['id']==9 and root==20001001 and action.get('feature')=='wuyun.suppression'
                    and context['phase']==20001601 and context['last_phase']is True)
                conglong_counter=controller.profile['id']==10 and root==11131001 and control=='knockdown'
                feique_stun=root==17104001 and action.get('control')=='hit_stun' and context['phase']==17104404
                wanxiang_fifth=(type(target)is SharedNpcTarget and target.member.encounter.azhu_admission
                    and controller.profile['id']==13 and root==11160101
                    and action.get('feature')=='wanxiang.fifth_control')
                # 真武、太白压制与击倒同样由共享受方保存后复核免控。
                shared_control=type(target)is SharedNpcTarget and (controller.profile['id']in(0,1)
                    or airborne or wuyun or conglong_counter or feique_stun or wanxiang_fifth)
                native_suppression=feiyan or (pursuit or counter) and (
                    type(target)is SharedNpcTarget or type(target)is Target and (not registry.private or target.node is registry.owner.boss))
                finish=liyuan and action['feature']=='liyuan.finish'
                companion_delivery=next((a for a in reversed(applied)
                    if a['kind']=='liyuan_finish_delivery' and a['target']==actor),None)if(
                    not finish and not shared_control and not native_suppression)else None
                if finish and not shared_control:
                    # 保存后可能跨过阵末交付时限；只撤回本次阵末新增的字段和回包。
                    paths=(('status','career_controls',str(actor)),
                        ('status','career_effect_leases',str(actor)+':zhenwu.longzhu.external_defense'),
                        ('buffs',str(actor),'1004'))
                    previous_rows=[copy.deepcopy(out.get(a,{}).get(b,{}).get(c))for a,b,c in paths]
                    previous_patch={key:copy.deepcopy(patches.get(actor,[None,{}])[1].get(key,node.get(key)))
                        for key in ('career_control_until','next_attack')}
                    packet_start=len(packets)
                if liyuan and not shared_control:
                    # 离渊没有伤害报价；仅真实范围控制命中刷新菜单珑铸减益。
                    leases[str(actor)+':zhenwu.longzhu.external_defense']=dict(target=actor,until=now+6,
                        source=root,scope=scope,generation=target.generation,
                        modifiers={'external_defense_multiplier':.91},kind='stats',policy=POLICY)
                # Existing offline NPC policy has no implicit immunity. Only
                # explicit owner immunity/armor can resist this local lock.
                tianfeng=controller.profile['id']==1 and root==16101001
                if tianfeng:
                    from native_taibai_current_source import tianfeng_defender_statuses
                    defender=tianfeng_defender_statuses(context['ordinal'],context.get('actual_stage_precast'))
                    if airborne:
                        # 末式沿用现行浮空期限，使用原生浮空组供追空与解控读取。
                        defender+=((1004,round(seconds*1000)),)
                elif poxue:
                    defender=((161090,round(seconds*1000)),)
                elif feiyan or input_bind:
                    defender=action['defender_statuses']
                elif fenglei:
                    from native_taibai_current_source import FENGLEI_BIND
                    defender=((FENGLEI_BIND,action['fenglei_bind_ms']),) if 'fenglei_bind_ms' in action else ()
                control_seconds=defender[0][1]/1000 if tianfeng and not airborne else seconds
                until=now+control_seconds
                if not movement_only and not native_suppression and not(wuyun and shared_control):
                    # 共享NPC拒绝的旧提案不能延长下一次实际控制。
                    previous=(node.get('career_control_until',0)if shared_control and controller.profile['id']in(0,1)
                        else controls.get(str(actor),{}).get('until',0))
                    until=max(until,previous)
                    controls[str(actor)]=dict(control=control,until=until,source=root,scope=scope,
                        generation=target.generation,native_animation_verified=False,policy=POLICY)
                if action.get('disable_qinggong')is True:
                    from native_career_target_conditions import materialize as target_condition
                    target_condition(controller,dict(kind='debuff',source_root=root,target=actor,
                        status='liyuan_seal',disable_qinggong=True,seconds=seconds),out,context,registry)
                if control in('knockup','launch'):
                    # 原始1004“浮空”是无迹等追空入口检查的Group。
                    duration_ms=round(seconds*1000) if canglong or until==now+seconds else math.ceil((until-now)*1000)
                    clone.add_buff(out,actor,1004,duration_ms,packets,at=now)
                    out['buffs'][str(actor)]['1004'].update(career_effect_source=root,career_effect_scope=scope)
                if pursuit or canglong:
                    if canglong:
                        from native_taibai_current_source import CANGLONG_SUPPRESSION as buff,CANGLONG_SUPPRESSION_MS as ms
                    else:
                        from native_zhenwu_visual_resources import SHANGSHAN_PURSUIT_BUFF as buff,SHANGSHAN_PURSUIT_CONTROL_MS as ms
                    clone.add_buff(out,actor,buff,ms,packets,at=now)
                    out['buffs'][str(actor)][str(buff)].update(career_effect_source=root,career_effect_scope=scope)
                patch=patches.setdefault(actor,[target,{}])[1]
                if canglong:
                    applied.append(dict(kind='taibai_canglong_defender_start',target=actor,shared=shared_control))
                if tianfeng or feiyan or fenglei or input_bind or poxue:
                    statuses=[]
                    # 1011 随回风或雨落命中下发，只有普通怪物满足 PersistFunc 与 SkillOutFunc。
                    from native_career_owner_facts import _kind
                    monster_bind=root in (16108001,16113001) and _kind(target)[:2]==(False,False)
                    for buff,ms in defender:
                        serial_before=clone.serial
                        native_statuses=()
                        if buff==1004 or buff==1011 and monster_bind:
                            from literal_skill_books import NATIVE_STATUSES
                            native_statuses=((NATIVE_STATUSES['StatusBind'],1),)
                        clone.add_buff(out,actor,buff,ms,packets,at=now,native_statuses=native_statuses)
                        if clone.serial==serial_before:continue
                        out['buffs'][str(actor)][str(buff)].update(career_effect_source=root,career_effect_scope=scope)
                        statuses.append((buff,ms,clone.serial))
                    receipt_key=('poxue_seal_received_statuses' if poxue else
                                 'taibai_input_received_statuses' if input_bind else
                                 'tianfeng_received_statuses' if tianfeng else
                                 'fenglei_received_statuses' if fenglei else 'feiyan_received_statuses')
                    control_span=0 if feiyan or movement_only else control_seconds
                    if shared_control:
                        patch.setdefault('career_shared_control',{})['taibai_defender']=dict(
                            source=controller.actor,statuses=tuple(statuses),seconds=control_span,
                            airborne=airborne,receipt_key=receipt_key,monster_bind=monster_bind)
                    applied.append(dict(kind='taibai_defender_start',target=actor,shared=shared_control,
                        statuses=tuple(statuses),seconds=control_span,receipt_key=receipt_key,monster_bind=monster_bind))
                if root==13103001 and airborne and 'lixian_suppression_seconds' in action:
                    expiry=now+_number(action['lixian_suppression_seconds'],'离弦腿压制',.001,86400)
                    if shared_control:
                        patch.setdefault('career_shared_control',{})['lixian_suppression_until']=expiry
                    else:
                        patch['lixian_suppression_until']=max(node.get('lixian_suppression_until',0),expiry)
                downed=None
                if weiming:
                    from native_player_combat_weiming import final_body_status_ms
                    _,downed=final_body_status_ms(context)
                elif (controller.profile['id']==0 and root==18108001
                      and action.get('feature')=='chongying.heguang_last'):
                    from native_player_combat_heguang import LAST_HITUP_MS
                    _,downed=LAST_HITUP_MS
                if downed is not None:
                    from native_zhenwu_visual_resources import SHANGSHAN_COUNTER_DOWN
                    clone.add_buff(out,actor,SHANGSHAN_COUNTER_DOWN,downed,packets,at=now)
                    row=out['buffs'][str(actor)][str(SHANGSHAN_COUNTER_DOWN)]
                    row.update(career_effect_source=root,career_effect_scope=scope)
                    if shared_control:patch.setdefault('career_shared_control',{})['bound_until']=row['until']
                    else:patch['shangshan_bound_until']=max(node.get('shangshan_bound_until',0),row['until'])
                if counter:
                    from native_zhenwu_visual_resources import SHANGSHAN_COUNTER_DOWN,SHANGSHAN_COUNTER_TARGET_BUFFS
                    for buff,duration in SHANGSHAN_COUNTER_TARGET_BUFFS:
                        clone.add_buff(out,actor,buff,duration,packets,at=now)
                        row=out['buffs'][str(actor)][str(buff)]
                        row.update(career_effect_source=root,career_effect_scope=scope)
                        if buff==SHANGSHAN_COUNTER_DOWN:
                            if shared_control:patch.setdefault('career_shared_control',{})['bound_until']=row['until']
                            else:patch['shangshan_bound_until']=row['until']
                expiry=until
                if (native_suppression and not feiyan) or canglong:
                    from native_zhenwu_visual_resources import SHANGSHAN_PURSUIT_BUFF
                    expiry=out['buffs'][str(actor)][str(SHANGSHAN_PURSUIT_BUFF)]['until']
                    if shared_control:
                        shared=patch.setdefault('career_shared_control',{})
                        if canglong:shared['canglong_source']=controller.actor
                        else:shared['suppression']=(controller.actor,expiry)
                    else:
                        previous=patch.get('shangshan_suppression',node.get('shangshan_suppression',{}))
                        patch['shangshan_suppression']={source:at for source,at in previous.items()if now<at}
                        patch['shangshan_suppression'][str(controller.actor)]=expiry
                if shared_control:
                    if not movement_only and not native_suppression:
                        shared=patch.setdefault('career_shared_control',{})
                        if finish:shared=shared.setdefault('liyuan_finish',{})
                        shared['until']=max(shared.get('until',0),until)
                        if wuyun:shared['wuyun_suppression_seconds']=seconds
                        if airborne:
                            airborne_until=now+seconds if canglong or tianfeng else until
                            shared['airborne_until']=max(shared.get('airborne_until',0),airborne_until)
                        if liyuan:shared['longzhu_seconds']=6
                        if finish:shared['delivery_until']=action['delivery_until']
                else:
                    if liyuan:
                        applied.append(dict(kind='zhenwu_longzhu_start',target=actor,seconds=6,
                            control_until=until,source_root=root,
                            **({'delivery_until':action['delivery_until']}if finish else{})))
                    if not movement_only and not native_suppression:
                        patch['career_control_until']=until
                        if 'next_attack'in node:patch['next_attack']=max(patch.get('next_attack',node['next_attack']),until)
                    if controller.profile['id']in(0,1):
                        applied.append(dict(kind='local_control_stop',target=actor,
                            until=max(expiry if native_suppression or canglong else until,
                                patch.get('shangshan_bound_until',0)),source_root=root,
                            **({'delivery_until':action['delivery_until']}if finish else{})))
                    else:
                        if registry.private and node.get('step'):
                            patch.update(physical=target.physical,wire=target.wire)
                        if 'step'in node:patch['step']=None
                        packets.append(build_npc_stop(actor,tuple(round(v)for v in target.wire[:3])+(target.wire[3],),0.))
                if finish and not shared_control:
                    applied.append(dict(kind='liyuan_finish_delivery',target=actor,until=action['delivery_until'],
                        without_finish_until=previous_rows[0]['until']if previous_rows[0]else 0,
                        without_finish_next_attack=previous_patch['next_attack']or 0,
                        rows=[(path,old,copy.deepcopy(out[path[0]][path[1]][path[2]]))
                            for path,old in zip(paths,previous_rows)],
                        fields=[(key,old,copy.deepcopy(patch[key]))for key,old in previous_patch.items()if key in patch],
                        packets=[p.hex()for p in packets[packet_start:]]))
                elif companion_delivery is not None:
                    # 独立短控制可能继承本批阵末的较长截止；取消阵末时还原其自身有效期。
                    retained_until=max(now+seconds,companion_delivery['without_finish_until'])
                    retained_next=max(retained_until,companion_delivery['without_finish_next_attack'])
                    quoted=controls[str(actor)]
                    rows=[(('status','career_controls',str(actor)),
                        dict(quoted,until=retained_until),copy.deepcopy(quoted))]
                    if control in('knockup','launch'):
                        quoted=out['buffs'][str(actor)]['1004']
                        rows.append((('buffs',str(actor),'1004'),
                            dict(quoted,until=retained_until),copy.deepcopy(quoted)))
                    applied.append(dict(kind='liyuan_finish_delivery',target=actor,until=companion_delivery['until'],
                        without_finish_until=retained_until,without_finish_next_attack=retained_next,
                        rows=rows,fields=[(key,value,copy.deepcopy(patch[key]))for key,value in(
                            ('career_control_until',retained_until),('next_attack',retained_next))if key in patch],
                        packets=[]))
                controlled_actors.append(actor)
            from native_shenwei_description_source import after_control as shenwei_control_result
            action_queue.extend(shenwei_control_result(controller,action,out,context,controlled_actors))
        elif kind in('clear_control','cleanse_control_request','cleanse_self_control','cleanse'):
            for actor in _actors(dict(action,target=action.get('target','self')),controller,context,registry):
                if controller.profile['id']==0 and actor==controller.actor and (root,action.get('feature'))in(
                    (18109501,'shouzhong.start'),(18105001,'daosheng.pojun'),
                    (18110001,'shangshan.ruoshui'),(18110001,'shangshan.pursuit')):
                    from native_career_self_conditions import consume_clear as clear_self_break
                    self_clear=clear_self_break(controller,action,out,context)
                    if self_clear:applied.append(dict(kind='source_self_break_cleanse',source_root=root,**self_clear))
                    if root==18109501:
                        control=controls.get(str(actor))
                        from native_player_combat_control import clear_action
                        cleared=clear_action(controller,action,out,context,packets)
                        if(cleared is None and control and control['source']==20011001 and control['control']=='bind'
                           and tuple(control['scope'])==scope):controls.pop(str(actor))
                        continue
                    if self_clear:continue
                    deferred.append(dict(action,target=actor,reason='native source-bound broken-determination/Rumeng Buff consumer unavailable'))
                    continue
                from native_player_combat_control import clear_action as player_control_clear
                player_clear=player_control_clear(controller,action,out,context,packets)if actor==controller.actor else None
                if actor==controller.actor:
                    from native_dungeon_heart_sword_control import clear_martial_controls
                    if clear_martial_controls(controller,action,out,context,packets)and player_clear is None:player_clear=True
                yanhui=actor==controller.actor and ((controller.profile['id']==1 and root==16112001)
                    or (controller.profile['id']==0 and root in(18150001,18150010)))
                suppression_only=actor==controller.actor and(controller.profile['id']==1 and root in(16130001,16130002)
                    or controller.profile['id']==3 and root in(13130001,13130003)
                    or controller.profile['id']==9 and root in(20013011,20013016)
                    or controller.profile['id']==8 and root==19290001 and action.get('kinds')==['suppression'])
                control=controls.get(str(actor))
                clear_owned=player_clear is not False and(not (yanhui or suppression_only)or bool(control and tuple(control['scope'])==scope
                    and control['control']in(('suppression',)if suppression_only else('suppression','airborne','knockup','launch'))))
                if clear_owned and player_clear is not True:controls.pop(str(actor),None)
                floating=out.get('buffs',{}).get(str(actor),{}).get('1004')
                if (floating and not floating.get('player_control_cap')and floating.get('career_effect_source')and tuple(floating.get('career_effect_scope',()))==scope
                    and(not (yanhui or suppression_only)or clear_owned and control and control['control']in('airborne','knockup','launch')
                        and floating['career_effect_source']==control['source'])):
                    from native_buff_protocol import build_buff_remove
                    packets.append(build_buff_remove(actor,1004,floating['serial']))
                    del out['buffs'][str(actor)]['1004']
                if actor!=controller.actor:
                    from native_career_tangmen_channels import bind_cleanup as tangmen_bind_cleanup
                    release=tangmen_bind_cleanup(controller,action,context,registry,actor)
                    if release:
                        target=selected(registry,actor)
                        patches.setdefault(actor,[target,{}])[1].update(release)
                if actor==controller.actor:
                    from native_career_target_conditions import clear_supported_negative
                    cleared=clear_supported_negative(controller,action,out,context)
                    if cleared is not None:applied.append(dict(kind='supported_negative_cleanse',source_root=root,**cleared))
                    from native_player_combat_daosheng_wuqu import clear_action as clear_daosheng_wuqu
                    if clear_daosheng_wuqu(controller,action,out,context):
                        applied.append(dict(kind='daosheng_wuqu_cleared',source_root=root))
                    from native_career_self_conditions import consume_clear as clear_self_break
                    self_clear=clear_self_break(controller,action,out,context)
                    if self_clear:applied.append(dict(kind='source_self_break_cleanse',source_root=root,**self_clear))
                    from native_career_known_self_buffs import clear_known as clear_known_self_buffs
                    known_clear=clear_known_self_buffs(controller,action,out,context,packets)
                    if known_clear:applied.append(dict(kind='known_self_buff_cleanse',source_root=root,**known_clear))
                    if not (yanhui or suppression_only)and status.get('control_actor')==actor:
                        status.pop('control_actor',None);status.pop('control_until',None)
                    # Native Buff removal requires an exact source/template;
                    # it stays an explicit request, never delete every Buff.
                    if player_clear is True:applied.append(dict(kind='player_control_cleared',source_root=root))
                    else:deferred.append(dict(action,target=actor,reason='native control-source cleanse owner required'))
        elif kind in('control_immunity','control_immunity_request','superarmor_request'):
            if action.get('_sequence_immunity_unresolved'):
                deferred.append(dict(action,reason=action['_sequence_immunity_unresolved']));continue
            seconds=_seconds(action,2)
            tag='immunity:'+str(root)+':'+str(context.get('flow',0))
            leases[tag]=dict(target=controller.actor,until=now+seconds,source=root,scope=scope,
                modifiers={'immune_control':1},kind='superarmor'if kind=='superarmor_request'else'immunity',policy=POLICY)
            if action.get('_sequence_immunity'):
                leases[tag].update(sequence_owner=copy.deepcopy(action['_sequence_immunity']),cast_key=action['cast_key'])
        elif kind=='dingli_damage_request':
            amount=action.get('amount')
            if type(amount)is not int or not 0<amount<2**31:raise ValueError('Positive described Dingli-only amount required')
            from native_dungeon_packets import build_unit_powers
            for actor in _actors(dict(action,target=action.get('target','hit')),controller,context,registry):
                if actor==controller.actor:raise ValueError('Hostile Dingli-only target required')
                target=selected(registry,actor);before=target.before.get('dingli')
                if type(before)not in(tuple,list)or len(before)!=2:raise ValueError('Actual target Dingli snapshot required')
                staged=context.get('_career_primary_dingli_after',{}).get(actor,before)
                if(type(staged)not in(tuple,list)or len(staged)!=2 or staged[1]!=before[1]or not 0<=staged[0]<=before[0]):raise ValueError('Actual primary Dingli continuation required')
                patch=patches.setdefault(actor,[target,{}])[1];current=patch.get('dingli',staged)
                from native_dungeon_jiaowang_combat import dingli_effect as jiaowang_dingli
                guarded=jiaowang_dingli(registry,context,root,target,current,amount)
                if guarded is None:
                    from native_dungeon_conglongyu_combat import dingli_effect
                    guarded=dingli_effect(registry,context,root,target,current,amount)
                if guarded is None:
                    from native_dungeon_sisters_combat import dingli_effect as sisters_dingli
                    guarded=sisters_dingli(registry,context,root,target,current,amount)
                if guarded is None:
                    from native_dungeon_heloumingyue_combat import dingli_effect as heloumingyue_dingli
                    guarded=heloumingyue_dingli(registry,context,root,target,current,amount)
                after=guarded['new_dingli']if guarded is not None else(max(0,current[0]-amount),current[1]);patch['dingli']=after
                if guarded is not None:applied.append(dict(kind='jiaowang_dingli_result',plan=guarded))
                # 共享NPC定力由目标提交后统一广播。
                if type(target)is not SharedNpcTarget:packets.append(build_unit_powers(actor,dingli=after))
        elif kind in('target_status','remove_parasite_status'):
            from native_wudu_parasite_owner import materialize as wudu_parasite
            target=wudu_parasite(controller,action,out,context,registry,clone,packets)
            if target is None:
                deferred.append(copy.deepcopy(action));continue
            patches.setdefault(target.actor,[target,{}])
        elif kind in('target_status_request','target_status_change','target_debuff','debuff'):
            if kind=='debuff' and (root,action.get('feature')) in (
                    (18108001,'chongying.heguang_slow'),(18102001,'heguang.pojun_shadow_slow')):
                from native_player_combat_heguang import FIRST_SLOW_BUFF,FIRST_SLOW_MS
                from native_buff_protocol import build_buff_add,build_buff_remove
                actor=action['target'];target=selected(registry,actor);node=target.before
                fields=patches.setdefault(actor,[target,{}])[1]
                if now<node.get('heguang_slow_until',0):
                    packets.append(build_buff_remove(actor,FIRST_SLOW_BUFF,node['heguang_slow_serial']))
                clone.serial=(clone.serial+1)&0xffffffff
                fields.update(heguang_slow_until=now+FIRST_SLOW_MS/1000,heguang_slow_serial=clone.serial)
                packets.append(build_buff_add(actor,FIRST_SLOW_BUFF,controller.actor,clone.serial,FIRST_SLOW_MS))
                if type(target) is not SharedNpcTarget and 'start' in (node.get('step') or {}):
                    fields.update(physical=target.physical,wire=target.wire,step=None)
                    packets.append(build_npc_stop(actor,tuple(round(v)for v in target.wire[:3])+(target.wire[3],),0.))
                applied.append(dict(kind=kind,source_root=root))
                continue
            if kind=='debuff' and root==18105001 and action.get('feature')=='daosheng.wuqu' and action.get('effect')=='cannot_block':
                target=selected(registry,action['target'])
                if (target.actor>>48)&15!=2:raise ValueError('道生武曲NPC禁格挡目标不符')
                fields=patches.setdefault(target.actor,[target,{}])[1]
                fields.setdefault('career_zhenwu_debuffs',{})['cannot_block']=_seconds(action)
                applied.append(dict(kind=kind,source_root=root))
                continue
            from native_career_target_conditions import materialize as target_condition
            target=target_condition(controller,action,out,context,registry)
            if target is None:
                deferred.append(copy.deepcopy(action));continue
            patches.setdefault(target.actor,[target,{}])
            if controller.profile['id']==1 and root==16109001:
                fields=patches[target.actor][1]
                seconds=_seconds(action)
                serial=clone.serial
                clone.add_buff(out,target.actor,160030,round(seconds*1000),packets,at=now)
                if clone.serial!=serial:
                    out['buffs'][str(target.actor)]['160030'].update(career_effect_source=root,career_effect_scope=scope)
                    shared=type(target)is SharedNpcTarget
                    if shared:fields['career_poxue_marker']=(controller.actor,clone.serial)
                    applied.append(dict(kind='taibai_defender_start',target=target.actor,shared=shared,
                        statuses=((160030,round(seconds*1000),clone.serial),),seconds=0,
                        receipt_key='poxue_received_statuses',monster_bind=False))
                if type(target)is SharedNpcTarget:
                    fields.setdefault('career_taibai_debuffs',{})['poxue']=seconds
                else:
                    applied.append(dict(kind='taibai_debuff_start',ledger='career_target_conditions',
                        tag=f'{target.actor}:{root}:target_status_request',seconds=_seconds(action),source_root=root))
                    if registry.private and target.node is registry.owner.boss:
                        fields['taibai_poxue_until']=now+_seconds(action)
                        if target.before['step'] is None or 'start'in target.before['step']:
                            fields.update(physical=target.physical,wire=target.wire,step=None)
                            packets.append(build_npc_stop(target.actor,tuple(round(v)for v in target.wire[:3])+(target.wire[3],),0.))
        elif kind=='taibai_debuff_start':
            seconds=_seconds(action)
            # 雨落二式保留原接触报价，重试时新授予的减益不能按旧接触时间清除。
            out['status'][action['ledger']][action['tag']]['until']=now+seconds
            start=dict(kind=kind,ledger=action['ledger'],tag=action['tag'],seconds=seconds,source_root=root)
            if root==16109001:
                buff=action['poxue_buff']
                serial=clone.serial
                clone.add_buff(out,controller.actor,buff,round(seconds*1000),packets,source=action['source_actor'],at=now)
                if clone.serial!=serial:
                    out['buffs'][str(controller.actor)][str(buff)].update(career_effect_source=root,career_effect_scope=scope)
                    start['poxue_buff']=buff
            applied.append(start)
            continue
        elif kind=='end_sequence_control_immunity':
            from native_career_sequence_immunity import end as end_sequence_immunity
            end_sequence_immunity(leases,action,scope)
        elif kind=='internal_injury':
            from native_career_internal_injury import materialize as injury_materialize
            target=injury_materialize(controller,action,context,registry,leases)
            patches.setdefault(target.actor,[target,{}])
        elif kind=='reverse_internal_injury':
            from native_career_internal_injury import reverse as injury_reverse
            injury_reverse(controller,action,out,context,leases)
        elif kind in('stat_lease','combat_stat_modifier','target_stat_modifier','target_stat'):
            values=copy.deepcopy(action.get('modifiers',action.get('stats',{})))
            values.update({k:v for k,v in action.items()if k in STATS})
            if 'movement_speed_multiplier'in values:
                if 'speed_multiplier'in values:raise ValueError('Duplicate movement speed multiplier aliases')
                values['speed_multiplier']=values.pop('movement_speed_multiplier')
            if kind=='target_stat':
                field=action.get('field');value=action.get('multiplier')
                if field not in('external_defense','internal_defense','external_attack','internal_attack'):raise ValueError('Unknown career target stat')
                values[field+'_multiplier']=value
            if not values or any(key not in STATS for key in values):raise ValueError('Known career stat modifiers required')
            for key,value in values.items():
                if key in('external_defense_add','internal_defense_add'):_number(value,key,-2**31+1,2**31-1)
                else:_number(value,key,-10000 if key in('speed_walk_add','speed_back_add')else-10 if key.endswith('_add')else 0,10000 if key in('speed_walk_add','speed_back_add')else 100)
            seconds=_seconds(action)
            for actor in _actors(action,controller,context,registry):
                target=selected(registry,actor)if actor!=controller.actor else None
                generation=target.generation if target is not None else None
                if target is not None:patches.setdefault(actor,[target,{}])
                if (controller.profile['id']==1 and root==16113001 and action.get('feature')=='longzhu.hit_rate'
                    and type(target)is SharedNpcTarget):
                    patches[actor][1].setdefault('career_taibai_debuffs',{})['yuluo']=seconds
                    continue
                tag=str(actor)+':'+str(root)+':'+str(action.get('feature',action.get('tag',kind)))
                if (root==18103001 and action.get('feature')=='longzhu.hit_rate'
                    and actor==controller.actor and registry is not None
                    and (not registry.private or registry.owner.shared_npc is None)):
                    # 本地NPC伤害与自身增益同次提交；远程命中的原期限由原回执持有。
                    applied.append(dict(kind='zhenwu_weiming_hit_rate_start',tag=tag,
                        seconds=seconds,source_root=root))
                if root==16113001 and action.get('feature')=='longzhu.hit_rate':
                    applied.append(dict(kind='taibai_debuff_start',ledger='career_effect_leases',
                        tag=tag,seconds=seconds,source_root=root))
                if root in(18101001,18112101)and action.get('feature')=='longzhu.external_defense':
                    # 相同9%条款刷新六秒，不把三个招式叠乘为额外减防。
                    tag=str(actor)+':zhenwu.longzhu.external_defense'
                    if type(target)is SharedNpcTarget:
                        patches[actor][1].setdefault('career_zhenwu_debuffs',{})['longzhu']=seconds
                        continue
                    applied.append(dict(kind='zhenwu_longzhu_start',target=actor,seconds=seconds,source_root=root))
                if controller.profile['id']==3 and (root,action.get('feature'))in(
                    (13112001,'gaibang.jiujin'),(13110001,'gaibang.jiujin'),
                    (13106001,'gaibang.sprint'),(13110001,'gaibang.sprint')):
                    # 同一酒劲层数/疾奔状态只有一个有效值；切换来源刷新而非叠乘。
                    tag=str(actor)+':'+action['feature']
                leases[tag]=dict(target=actor,until=now+seconds,source=root,scope=scope,generation=generation,
                    modifiers=copy.deepcopy(values),kind='stats',policy=POLICY)
                if any(k in values for k in('speed_multiplier','speed_walk_add','speed_back_add')):
                    deferred.append(dict(kind='movement_speed_lease',lease=tag,target=actor,
                        modifiers={k:v for k,v in values.items()if k in('speed_multiplier','speed_walk_add','speed_back_add')},until=now+seconds,source_root=root))
        elif kind in ('taibai_canglong_bind','taibai_fenglei_bind','taibai_huifeng_bind','taibai_yanhui_actor_buffs'):
            from native_taibai_current_source import CANGLONG_BIND,CANGLONG_BIND_MS,FENGLEI_BIND,FENGLEI_ACTOR_MS,HUIFENG_BIND_MS,HUIFENG_INSTANT_BIND_MS,yanhui_source
            if kind=='taibai_yanhui_actor_buffs':
                grants=yanhui_source()['cases'][0]['grants']
            else:
                huifeng_ms=HUIFENG_INSTANT_BIND_MS if action.get('behavior')==161081 else HUIFENG_BIND_MS
                grants=({'taibai_canglong_bind':(CANGLONG_BIND,CANGLONG_BIND_MS),
                         'taibai_fenglei_bind':(FENGLEI_BIND,FENGLEI_ACTOR_MS),
                         'taibai_huifeng_bind':(1002,huifeng_ms)}[kind],)
            actor=clone.actor
            for buff,ms in grants:
                before=clone.serial
                clone.add_buff(out,actor,buff,ms,packets,at=now)
                if clone.serial==before:continue
                row=out['buffs'][str(actor)][str(buff)]
                row.update(career_effect_source=root,career_effect_scope=scope,career_effect_policy=POLICY)
                applied.append(dict(kind='taibai_dash_bind_start',target=actor,buff=buff,
                                    seconds=ms/1000,source_root=root))
            continue
        elif kind=='taibai_feiyan_actor_buffs':
            from native_taibai_current_source import feiyan_actor_grants
            for buff,ms in feiyan_actor_grants():
                clone.add_buff(out,clone.actor,buff,ms,packets,at=now)
                row=out['buffs'][str(clone.actor)][str(buff)]
                row.update(career_effect_source=root,career_effect_scope=scope,career_effect_policy=POLICY)
                applied.append(dict(kind='taibai_feiyan_actor_buff_start',target=clone.actor,buff=buff,
                                    seconds=ms/1000,source_root=root))
            continue
        elif kind=='buff_lease_request':
            buff=action.get('buff_id',action.get('buff'))
            if type(buff)is not int or buff<=0:raise ValueError('Original Buff ID required')
            for actor in _actors(action,controller,context,registry):
                old=out.get('buffs',{}).get(str(actor),{}).get(str(buff))
                if old and now<old.get('until',0)and(old.get('source')!=controller.actor
                    or old.get('career_effect_source',root)!=root):raise ValueError('Foreign career Buff collision')
                clone.add_buff(out,actor,buff,math.ceil(_seconds(action)*1000),packets,at=now)
                row=out['buffs'][str(actor)][str(buff)]
                if row.get('definition_captured')is not True:raise ValueError('Original career Buff definition unavailable')
                row.update(career_effect_source=root,career_effect_scope=scope,career_effect_policy=POLICY)
        else:
            deferred.append(copy.deepcopy(action));continue
        applied.append(dict(kind=kind,source_root=root))
    from native_career_sequence_immunity import active as sequence_lease_active
    status['career_effect_leases']={k:v for k,v in leases.items()if now<v['until']
        or v.get('sequence_owner')and sequence_lease_active(controller,v,now)}
    status['career_controls']={k:v for k,v in controls.items()if now<v['until']}
    from native_tianxiang_current_source import sync_empower_ready
    ready=sync_empower_ready(clone,out,now,packets)
    if ready is not None:applied.append(ready)
    from native_wudu_soul_shared import stage as stage_shared_soul
    stage_shared_soul(controller,context,patches)
    from native_career_state_patch import clone_plain
    prepared=Effects(_SEAL,object(),controller,scope,clone_plain(controller.state),controller.scope,
        controller.generation,controller.serial,clone.serial,out,tuple(packets),
        tuple(TargetPatch(*v)for _,v in sorted(patches.items())),tuple(sorted(cd_before.items())),
        tuple(sorted(cd_after.items())),tuple(deferred),tuple(applied),profile_fingerprint(controller.profile),'')
    return replace(prepared,payload_sha256=_fingerprint(prepared))


def _fingerprint(proposal):
    value=dict(scope=proposal.scope,serial=proposal.after_serial,state=proposal.state,
        packets=[p.hex()for p in proposal.packets],targets=[dict(actor=p.target.actor,
            generation=p.target.generation,changes=p.changes)for p in proposal.targets],
        cooldown_after=proposal.cooldown_after,deferred=proposal.deferred,applied=proposal.applied)
    from native_career_state_patch import _rs_hash_py_graph
    if _rs_hash_py_graph is not None:
        return _rs_hash_py_graph(value)
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode('utf8')).hexdigest()


def _validate_ledger(proposal,*,merge_state=False):
    if type(proposal)is not Effects or proposal.seal is not _SEAL:raise ValueError('Sealed career effects required')
    e=proposal.controller
    if proposal.token in getattr(e,'_career_effect_receipts',{}):raise ValueError('Career effects already installed')
    serial_changed=e.serial!=proposal.before_serial
    if merge_state and proposal.after_serial==proposal.before_serial:serial_changed=False
    scope_changed=e.scope!=proposal.before_scope
    if merge_state and proposal.before_scope is None and e.scope==proposal.scope:scope_changed=False
    if((not merge_state and e.state!=proposal.before_state)or scope_changed
       or e.generation!=proposal.before_generation or serial_changed
       or profile_fingerprint(e.profile)!=proposal.profile_sha256):
        raise ValueError('Career effects ledger changed')
    if _fingerprint(proposal)!=proposal.payload_sha256:raise ValueError('Career effect proposal payload changed')


def validate(proposal,*,cooldowns=None):
    _validate_ledger(proposal)
    for patch in proposal.targets:validate_target(patch.target)
    if proposal.cooldown_before:
        if cooldowns is None:raise ValueError('Career cooldown owner required')
        if any(cooldowns.get(k,0)!=v for k,v in proposal.cooldown_before):raise ValueError('Career cooldown changed')
    return True


def _restore_liyuan_rows(after,action):
    restored_control=restored_airborne=False
    for (a,b,c),previous,quoted in action['rows']:
        rows=after[a].setdefault(b,{})
        if rows.get(c)!=quoted:continue
        if previous is None:rows.pop(c,None)
        else:rows[c]=copy.deepcopy(previous)
        if b=='career_controls':restored_control=True
        if a=='buffs':restored_airborne=True
    return restored_control,restored_airborne


def _start_longzhu(proposal,after,action,now):
    if 'delivery_until'in action and now>=action['delivery_until']:return
    tag=str(action['target'])+':zhenwu.longzhu.external_defense'
    leases=after['status']['career_effect_leases']
    if 'control_until'in action and now>=action['control_until']:
        previous=(proposal.before_state or{}).get('status',{}).get('career_effect_leases',{}).get(tag)
        if previous is None:leases.pop(tag,None)
        else:leases[tag]=copy.deepcopy(previous)
    else:leases[tag]['until']=now+action['seconds']


def window_install_state(proposal,state):
    """受击时间轴保留原报价，回执按同一次效果安装的时刻复算离渊和珑铸。"""
    if not any(a['kind'] in ('liyuan_finish_delivery','zhenwu_longzhu_start') for a in proposal.applied):
        return state
    now=proposal.controller._career_effect_receipts[proposal.token]
    after=copy.deepcopy(state)
    for action in proposal.applied:
        if action['kind']=='liyuan_finish_delivery' and now>=action['until']:
            _restore_liyuan_rows(after,action)
    for action in proposal.applied:
        if action['kind']=='zhenwu_longzhu_start':_start_longzhu(proposal,after,action,now)
    return after


def install(proposal,*,cooldowns=None,target_nodes=None,merge_state=False):
    """After successful owner Store; targets may be its new damage-state copy.

    validate() must run before Store and before the owner replaces its target
    graph. Install only explicit effect fields so damage HP and spawn metadata
    from that same transaction remain intact.
    """
    _validate_ledger(proposal,merge_state=merge_state)
    if proposal.cooldown_after and cooldowns is None:raise ValueError('Career cooldown owner required')
    nodes={}
    for patch in proposal.targets:
        node=patch.target.node if target_nodes is None else target_nodes.get(patch.target.actor)
        if type(node)is not dict or node.get('actor')!=patch.target.actor:
            raise ValueError('Career effect committed target unavailable')
        if not patch.target.registry.private and node.get('generation')!=patch.target.generation:
            raise ValueError('Career effect committed target lifetime changed')
        nodes[patch.target.actor]=node
    from native_career_state_patch import clone_plain
    e=proposal.controller;after=clone_plain(proposal.state)
    if merge_state:
        from native_career_state_patch import make,apply,validate_native_instances
        after=apply(e.state,make(proposal.before_state,proposal.state))
        validate_native_instances(after,e.actor)
    # 需要完整时长的状态由各自的提交记录起算。
    now=e.clock();rejected_packets=set()
    changes={p.target.actor:clone_plain(p.changes)for p in proposal.targets}
    for action in proposal.applied:
        if action['kind']!='liyuan_finish_delivery' or now<action['until']:continue
        restored_control,restored_airborne=_restore_liyuan_rows(after,action)
        fields=changes[action['target']]
        for key,previous,quoted in action['fields']:
            if not restored_control or fields.get(key)!=quoted:continue
            if previous is None:fields.pop(key,None)
            else:fields[key]=copy.deepcopy(previous)
        if restored_airborne:rejected_packets.update(action['packets'])
    for action in proposal.applied:
        if action['kind']=='zhenwu_weiming_hit_rate_start':
            after['status']['career_effect_leases'][action['tag']]['until']=now+action['seconds']
            continue
        if action['kind']=='taibai_debuff_start':
            until=now+action['seconds']
            after['status'][action['ledger']][action['tag']]['until']=until
            if 'poxue_buff' in action:
                after['buffs'][str(e.actor)][str(action['poxue_buff'])]['until']=until
            continue
        if action['kind'] in ('taibai_dash_bind_start','taibai_feiyan_actor_buff_start'):
            after['buffs'][str(action['target'])][str(action['buff'])]['until']=now+action['seconds']
            continue
        if action['kind']=='taibai_canglong_defender_start':
            from native_taibai_current_source import CANGLONG_SUPPRESSION
            actor=action['target']
            buffs=after['buffs'][str(actor)]
            floating,suppression=buffs['1004'],buffs[str(CANGLONG_SUPPRESSION)]
            for row in (floating,suppression):
                row['until']=now+row['original_lifetime_literal']/1000
            control=after['status']['career_controls'][str(actor)]
            control['until']=max(control['until'],floating['until'])
            # 共享受方的期限由唯一 NPC owner 在自己的 Store 后安装。
            if not action['shared']:
                fields=changes[actor]
                fields['career_control_until']=control['until']
                if 'next_attack' in fields:
                    fields['next_attack']=max(fields['next_attack'],control['until'])
                fields['shangshan_suppression'][str(e.actor)]=suppression['until']
            continue
        if action['kind']=='taibai_defender_start':
            from native_taibai_current_source import TIANFENG_PRESSURE,TIANFENG_RELATED,FENGLEI_BIND
            actor=action['target'];fields=changes[actor];node=nodes[actor]
            if action['seconds']:
                control=after['status']['career_controls'][str(actor)]
                if not action['shared'] or action['receipt_key']!='poxue_seal_received_statuses':
                    control['until']=max(control['until'],now+action['seconds'])
            if action['shared']:
                from native_longshou_party_combat import committed_defender_statuses
                target=next(p.target for p in proposal.targets if p.target.actor==actor)
                installed=committed_defender_statuses(target,action['receipt_key'])
                previous=(proposal.before_state or {}).get('buffs',{}).get(str(actor),{})
                buffs=after['buffs'].get(str(actor),{})
                for buff,_,serial in action['statuses']:
                    key=str(buff);row=buffs[key]
                    receipt=installed.get(buff)
                    if receipt is not None and receipt[:2]==(e.actor,serial):
                        row['until']=receipt[2]
                        if buff==161090:
                            control['until']=max(control['until'],receipt[2])
                        elif buff==160030:
                            after['status']['career_target_conditions'][f'{actor}:16109001:target_status_request']['until']=receipt[2]
                        continue
                    if buff==161090:
                        # 共享首领在保存期间获得霸体时，保留命中前的控制记录。
                        controls=after['status']['career_controls']
                        prior=(proposal.before_state or {}).get('status',{}).get('career_controls',{}).get(str(actor))
                        if prior is None:controls.pop(str(actor))
                        else:controls[str(actor)]=copy.deepcopy(prior)
                    if key in previous:
                        buffs[key]=copy.deepcopy(previous[key])
                    else:
                        buffs.pop(key)
                continue
            if action['seconds']:
                fields['career_control_until']=control['until']
                if 'next_attack' in fields:
                    fields['next_attack']=max(fields['next_attack'],control['until'])
            for buff,ms,_ in action['statuses']:
                until=now+ms/1000
                after['buffs'][str(actor)][str(buff)]['until']=until
                if buff==TIANFENG_PRESSURE:
                    fields['shangshan_suppression']={source:at for source,at in node.get('shangshan_suppression',{}).items()if now<at}
                    fields['shangshan_suppression'][str(e.actor)]=until
                elif buff in (TIANFENG_RELATED,FENGLEI_BIND,1054) or buff==1011 and action['monster_bind']:
                    brace=fields.setdefault('shangshan_brace_until',dict(node.get('shangshan_brace_until',{})))
                    brace[str(buff)]=until
            continue
        if action['kind']=='zhenwu_longzhu_start':_start_longzhu(proposal,after,action,now)
    e.state=after;e.scope=proposal.scope
    e.serial=max(e.serial,proposal.after_serial)
    for patch in proposal.targets:
        node=nodes[patch.target.actor]
        for key,value in changes[patch.target.actor].items():
            if key!='career_zhenwu_debuffs':node[key]=copy.deepcopy(value)
        if type(patch.target)is not SharedNpcTarget:
            node.pop('career_zhenwu_debuffs',None)
            for name,seconds in patch.changes.get('career_zhenwu_debuffs',{}).items():
                # 与实际伤害一起安装，保存耗时不占用受方减益的有效期。
                if name=='cannot_block':node['cannot_block_until']=max(node.get('cannot_block_until',0),now+seconds)
        if 'heguang_slow_until' in patch.changes and type(patch.target)is not SharedNpcTarget:
            from native_player_combat_heguang import FIRST_SLOW_MS
            node['heguang_slow_until']=e.clock()+FIRST_SLOW_MS/1000
        if 'taibai_poxue_until' in patch.changes and patch.target.node is patch.target.registry.owner.boss:
            node['taibai_poxue_until']=after['status']['career_target_conditions'][
                f'{patch.target.actor}:16109001:target_status_request']['until']
            patch.target.registry.owner._cancel_walk_query()
        refs=getattr(e,'_career_control_registries',None)
        if refs is None:refs={};e._career_control_registries=refs
        refs[patch.target.actor]=patch.target.registry
        refs=getattr(e,'_career_effect_target_registries',None)
        if refs is None:refs={};e._career_effect_target_registries=refs
        refs[patch.target.actor]=patch.target.registry
    packets=[];stopped=set()
    local_controls={a['target']for a in proposal.applied if a['kind']=='local_control_stop'}
    from native_buff_protocol import buff_add_with_remaining_lifetime
    for packet in proposal.packets:
        if packet.hex()in rejected_packets:continue
        if int.from_bytes(packet[4:8],'big')==0x161:
            actor=int.from_bytes(packet[12:20],'big');buff=int.from_bytes(packet[24:28],'big')
            if actor in local_controls and buff in(1001,1002,1004,1005,1006,1011,1049,1050,1054,1129):
                row=after['buffs'].get(str(actor),{}).get(str(buff))
                if row is None or row['serial']!=int.from_bytes(packet[36:40],'big') or now>=row['until']:continue
                packet=buff_add_with_remaining_lifetime(packet,max(1,round((row['until']-now)*1000)))
        packets.append(packet)
    for action in proposal.applied:
        if action['kind']!='local_control_stop':continue
        if action['source_root'] not in (16101001,16103001,16105001,16106001,16107001,16108001,16109001,16113001) and now>=action['until']:continue
        if 'delivery_until'in action and now>=action['delivery_until']:continue
        actor=action['target'];node=nodes[actor]
        if actor in stopped or node['hp'][0]<=0:continue
        from native_zhenwu_visual_resources import npc_shangshan_move_until
        control=after['status']['career_controls'].get(str(actor))
        if not(control and now<control['until'])and now>=npc_shangshan_move_until(node):continue
        target=next(p.target for p in proposal.targets if p.target.actor==actor)
        if target.registry.private:
            from native_dungeon_units import position
            physical,wire=position(node,now)
            node.update(physical=physical,wire=wire)
        else:wire=node['wire_position']
        if 'step'in node:node['step']=None
        packets.append(build_npc_stop(actor,tuple(round(v)for v in wire[:3])+(wire[3],),0.))
        stopped.add(actor)
    if proposal.cooldown_after:
        cooldowns.update(dict(proposal.cooldown_after))
    receipts=getattr(e,'_career_effect_receipts',None)
    if receipts is None:receipts=OrderedDict();e._career_effect_receipts=receipts
    receipts[proposal.token]=now
    while len(receipts)>512:receipts.popitem(last=False)
    return tuple(packets)


def current_local_control_packets(owner,packets):
    # 同次返回前可能结算多次Store；较早的浮空包不能覆盖最新实例。
    entry=getattr(owner.c.active[0],'entry_skills',None)
    if entry is None or entry.profile['id']!=0 or not entry.state or getattr(owner,'shared_npc',None)is not None:
        return packets
    registries=getattr(entry,'_career_control_registries',{})
    buffs=entry.state.get('buffs',{});now=entry.clock();result=[]
    from native_buff_protocol import buff_add_with_remaining_lifetime
    for packet in packets:
        if (int.from_bytes(packet[4:8],'big')==0x161 and int.from_bytes(packet[24:28],'big')==1004
            and int.from_bytes(packet[28:36],'big')==entry.actor):
            actor=int.from_bytes(packet[12:20],'big');registry=registries.get(actor)
            if registry is not None and registry.owner is owner:
                row=buffs.get(str(actor),{}).get('1004')
                if row is None or row['serial']!=int.from_bytes(packet[36:40],'big') or now>=row['until']:continue
                packet=buff_add_with_remaining_lifetime(packet,max(1,round((row['until']-now)*1000)))
        result.append(packet)
    return result


def controlled(controller,actor,*,context=None,include_npc_suppression=True):
    from native_career_event_read import values,get
    state,now,scope=values(controller,context or{})
    if actor==controller.actor:
        from native_player_combat_control import controlled as player_controlled
        if player_controlled(controller,state=state,scope=scope,now=now):return True
    row=(state or{}).get('status',{}).get('career_controls',{}).get(str(actor))
    generic=row and tuple(row.get('scope',()))==scope and now<row['until']
    if not generic and (not include_npc_suppression or actor==controller.actor):return False
    registry=getattr(controller,'_career_control_registries',{}).get(actor)
    view=get(controller,context or{})
    if view is not None:
        from native_career_target_registry import bind
        registry=bind(view.window.owner,controller,context)
    if registry is None or registry.scope!=scope:return False
    try:target=selected(registry,actor)
    except ValueError:return False
    if generic and target.generation==row.get('generation'):
        if type(target)is SharedNpcTarget and controller.profile['id']in(0,1):
            # 本人账本保留报价，实际控制是否安装以唯一NPC提交结果为准。
            generic=now<target.before.get('career_control_until',0)
        if row.get('source')==18106001 and row['control']=='suppression':
            from native_zhenwu_mechanics import liyuan_npc_inside
            generic=generic and liyuan_npc_inside(state,now,target.physical)
        if generic:return True
    if not include_npc_suppression:return False
    if type(target)is SharedNpcTarget and now<target.before.get('wuyun_suppression_until',0):return True
    from native_zhenwu_visual_resources import npc_shangshan_suppression_until
    return now<npc_shangshan_suppression_until(target.before)


def modify_combatant(controller,combatant,*,context=None):
    """Owned transient stat leases, with no permanent profile mutation."""
    from native_career_event_read import values as event_values,get
    state,now,scope=event_values(controller,context or{});stats=combatant.stats;values={}
    for lease in(state or{}).get('status',{}).get('career_effect_leases',{}).values():
        if lease['target']!=combatant.actor_id or tuple(lease.get('scope',()))!=scope or now>=lease['until']:continue
        from native_wudu_description_source import shaqi_lease_active
        if not shaqi_lease_active(controller,lease,context):continue
        if lease.get('generation')is not None:
            registry=getattr(controller,'_career_effect_target_registries',{}).get(combatant.actor_id)
            view=get(controller,context or{})
            if view is not None:
                from native_career_target_registry import bind
                registry=bind(view.window.owner,controller,context)
            if registry is None:continue
            try:
                if selected(registry,combatant.actor_id).generation!=lease['generation']:continue
            except ValueError:continue
        for key,value in lease.get('modifiers',{}).items():
            if key not in STATS:continue
            if(controller.profile['id']==5 and lease.get('source')==17131101
                and key=='external_attack_multiplier'):continue
            values[key]=(values.get(key,1)*value)if key.endswith('_multiplier')else values.get(key,0)+value
    from native_career_target_conditions import values as target_conditions
    registry=None
    if get(controller,context or{})is not None:
        from native_career_target_registry import bind
        registry=bind(controller._career_cast_owner,controller,context)
    condition_values=target_conditions(controller,combatant.actor_id,registry=registry)
    for key in('external_defense_multiplier','internal_defense_multiplier'):
        if key in condition_values:values[key]=values.get(key,1)*condition_values[key]
    for field in('external_attack','internal_attack'):
        if field+'_multiplier'in values:stats=replace(stats,**{field:tuple(min(2**31-1,v*values[field+'_multiplier'])for v in getattr(stats,field))})
    for field in('external_defense','internal_defense','tenacity','internal_avoid_level'):
        if field+'_multiplier'in values:stats=replace(stats,**{field:min(2**31-1,getattr(stats,field)*values[field+'_multiplier'])})
    for key,field in(('crit_add','crit_rate'),('crit_damage_add','crit_damage'),('hit_add','hit_rate'),
                      ('hit_rate_add','hit_rate'),('evasion_add','evasion_rate'),('block_rate_add','block_rate'),('tenacity_add','tenacity'),('dingli_absorb_add','dingli_absorb'),
                      ('external_defense_add','external_defense'),('internal_defense_add','internal_defense')):
        if key in values:stats=replace(stats,**{field:max(0,min(1 if field=='dingli_absorb'else 2**31-1,getattr(stats,field)+values[key]))})
    seal=(state or{}).get('buffs',{}).get(str(combatant.actor_id),{}).get('161090')
    if (condition_values.get('poxue_seal') or seal and seal.get('career_effect_source')==16109001
        and tuple(seal['career_effect_scope'])==scope and now<seal['until']):
        from native_taibai_current_source import poxue_source
        stats=replace(stats,block_rate=max(0,stats.block_rate+poxue_source()['block_rate']['raw_add']))
    from native_changsheng_current_source import block_denied as changsheng_block_denied
    if changsheng_block_denied(controller,combatant.actor_id,context):stats=replace(stats,block_rate=0)
    from native_dungeon_mechanics import project
    return project(getattr(controller,'_career_cast_owner',None),replace(combatant,stats=stats))
