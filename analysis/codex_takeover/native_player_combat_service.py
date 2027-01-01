"""原切磋关系和真实Entry主击的会话桥；不把真人写进NPC池。"""
from dataclasses import asdict,replace
import copy
import family_free_war
import family_league as league
import family_manor_battle as manor_battle
from native_dungeon_damage import damage_row
from native_raid_team import TeamRejected
from native_player_combat_relation import Relations,ROOT,Rejected
from native_social import free_war_combat_sides
from native_purchase_store import purchase_save_guard
from native_player_combat_transfer import Transfers,Prepared,TransferRejected,UncommittedStoreError,Packet as TransferPacket
from fashion_youyu_effects import _profile_hash,_profile_hash_cached
from native_player_combat_phase import preflight_source,prepare_source,validate_source,finish_source,validate_result
from native_player_combat_skills import CHANGSHENG_HIGH, WUDU_PHOENIX, LEAVES, SHENDAO_XIAO
from native_player_combat_incoming import preflight_snapshot,attack_facts,Unsupported
from native_player_combat_skills import TAIBAI_TIANFENG,WUDU_BASIC,WUDU_BLACK,WUDU_KUANGFENG,WEIMING,DRIVER,DAOSHENG,WUJI,SHANGSHAN,DAFA,RUMENG,HEGUANG,ZHENWU_AREA_KEYS,CHANGSHENG_BURST,CHANGSHENG_RIGHT,CONGLONG_TAOTIE,XUEYI_WEIMAN,SHENWEI_DRAGON,SHENWEI_LIEFENG,SHENWEI_ARROW
from native_player_combat_skills import TANGMEN_XINGYU,TANGMEN_BIND,YIHUA_WUYUN,CONGLONG_HUALONG
from native_player_combat_skills import CHANGSHENG_CORE,CHANGSHENG_BASIC,SHENWEI_POJUN
from native_player_combat_rumeng import BIND_PHASE as RUMENG_BIND, KEY_PREFIX as RUMENG_KEY
from native_tianxiang_mechanics import CURTAIN
from native_taibai_mechanics import FENGLEI
from native_taibai_player_tianfeng import TARGET_TAG_BLOCKED

PENDING_VISIBILITY_SECONDS=.5 # LOCAL：等待主击回执时真实姿态的最小发布间隔。


def _encode_source(source):
    return dict(caster=asdict(source.caster),career=asdict(source.career_modifiers),
                event=asdict(source.event_modifiers)if source.event_modifiers is not None else None,
                facts=copy.deepcopy(source.facts))


def _decode_source(data):
    from native_dungeon_damage import Combatant,CombatStats
    from native_career_damage_modifiers import PhaseModifiers
    from native_skill_event_modifiers import EventModifiers,Identity,Operand,Diagnostic
    caster=copy.deepcopy(data['caster']);caster['stats']=CombatStats(**caster['stats'])
    event=data['event']
    if event is not None:
        event=copy.deepcopy(event);event['identity']=Identity(**event['identity'])
        event['operands']=tuple(Operand(**item)for item in event['operands'])
        event['diagnostics']=tuple(Diagnostic(**item)for item in event['diagnostics'])
        event=EventModifiers(**event)
    return Combatant(**caster),PhaseModifiers(**data['career']),event


class Service:
    def __init__(self,casts):
        self.casts=casts;self.relations=Relations(casts);self.transfers=Transfers(self.relations.registry)
        self.relations.transfers=self.transfers
        self.registry=self.relations.registry
        self.tianxiang_thresholds={}
        self.yihua_huajian={}

    def bind_session(self,c):
        from family_xiaoye import FINAL, routes

        current=c.player_combat;youyu=c.fashion_youyu
        ready=(youyu is not None and not youyu.closed and c.world_mobs is youyu.host
                   and c.scene_ready and c.world_mobs.active()
                   and (c.instance_id==0 or c.world_mobs.league_instance is not None or c.world_mobs.manor_instance is not None
                        or c.world_mobs.xiaoye_scope is not None
                        and c.world_mobs.map_id in routes(FINAL)[0]))
        if not ready:
            if current is not None:current.close('session_unavailable');c.player_combat=None
            return None
        if current is not None:
            if(current.manager is self and current.entry is youyu.entry and current.host is youyu.host
               and current.lease is youyu.tx.lease and not current.closed):return current
            current.close('session_replaced');c.player_combat=None
        with self.registry.lock:
            # 原有鱼owner负责同一连接姿态和已发送579的发布，尚无有效姿态时继续等待。
            if not youyu.publish_current():return None
            current=Owner(self,c,youyu);c.player_combat=current
            return current


class Owner:
    def __init__(self,manager,c,youyu):
        self.manager=manager;self.c=c;self.host=youyu.host;self.entry=youyu.entry;self.lease=youyu.tx.lease
        self.closed=False;self.relations={};self.sources={};self.raw={};self.wuji_qisha={};self.wuji_area=None
        self.changsheng_pojun=None;self.changsheng_burst=None;self.changsheng_right=None;self.changsheng_high=None;self.taotie_area=None;self.hualong_area=None;self.xueyi_area=None
        self.zhenwu_area=None;self.zhenwu_gather=None;self.shenwei_pojun=None
        self.wuji_motion=None
        self.pojun_sample=None
        self.liyuan_contacts={}
        self.counter_pending=None;self.counter_ground=None;self.counter_sources={}
        self.weiming_shadows={}
        self.fenglei_areas={}
        self.fenglei_npcs={}
        self.wudu_souls={}
        self.wanxiang_counters=[];self.wanxiang_sources={};self.wanxiang_last_hits=frozenset()
        self.retry_at=0.;self.retry_error=None
        self.baoyu_reaction=None
        self.baohun_reaction=None
        self.curtain_completed=None
        self.tx=manager.transfers.bind(self.lease,self.host,self.entry,snapshot=self._snapshot,
            validate_request=self._validate_request,prepare_target=self._prepare_target,prepare_source=self._prepare_source)
        manager.relations.stores[self.lease.token] = self.host.store
        self._publish_battlefield()

    def _publish_battlefield(self):
        travel=self.host.store.state.travel
        scene=travel['instance'];side=None
        binding=self.tx.binding
        if(scene is not None and scene['phase']=='active' and not travel['pending']
           and scene['id']==binding.scope[3] and scene['map_id']==binding.scope[1]):
            if 'league_match'in scene:
                side=league.CombatSide.from_context(scene,self.host.store.state.social['alliance_id'])
            elif 'manor_match'in scene:
                side=manor_battle.CombatSide.from_context(scene)
            elif 'xiaoye_family'in scene:
                side=(scene['map_id'],scene['created'],scene['xiaoye_family'],
                      self.host.store.state.social['alliance_id'])
        self.manager.relations.publish_battlefield(binding,self.host.store.path.parent,side)

    @property
    def blocked(self):
        return (self.baohun_reaction is not None and self.baohun_reaction.motion_visual is None
                or bool(self.fenglei_areas) or bool(self.wanxiang_counters) or self.counter_pending is not None or self.wuji_area is not None or self.zhenwu_area is not None or self.taotie_area is not None or self.hualong_area is not None or self.xueyi_area is not None
                or self.changsheng_pojun is not None or self.changsheng_burst is not None and self.changsheng_burst.phase is not None or self.changsheng_right is not None or self.changsheng_high is not None or self.shenwei_pojun is not None or self.tx.blocked)

    def relation_for(self,actor):return self.relations.get(actor)

    def bind_shangshan_motion(self,phase,cast):
        if 'player_motion_relation' in phase:return
        previous=cast['player_relation'];target=cast['entry_scope']['boss']
        self.c.fashion_youyu.publish_current()
        service=self.manager.relations
        current=service.authorize(self.lease,target,root=SHANGSHAN,flow=phase['flow'])
        if (current.target is not previous.target
            or current.target_snapshot.entry_id!=previous.target_snapshot.entry_id
            or current.target_snapshot.context['scope']!=previous.target_snapshot.context['scope']
            or (current.duel,current.battlefield)!=(previous.duel,previous.battlefield)):
            service.grants.pop(current.token,None)
            raise ValueError('上善追打原攻击者或交战范围已经改变')
        service.grants.pop(previous.token,None)
        self.relations[target]=current
        cast['player_relation']=current
        phase['player_motion_relation']=current.token

    def _snapshot(self):
        e=self.entry;w=self.host;powers=dict(w.c.active[1].bag.effect_handler.powers);powers.update(w.store.state.powers)
        # 不把自然流逝的clock或新地形采样计入保留态；技能状态、资源与RNG必须保持。
        return dict(scope=(e.actor,w.map_id,w.scene,self.c.instance_id),profile_sha=_profile_hash_cached(e.profile),
            entry_id=id(e),generation=e.generation,serial=e.serial,cancellation=e.cancellation_serial,
            state_sha=_profile_hash(e.state),powers=copy.deepcopy(powers),rng=w.rng.getstate(),
            cooldowns=dict(w.cooldowns))

    def request(self,mid,raw):
        if mid == league.MINIMAP_REQ:
            return self._league_minimap(raw)
        return self.manager.relations.request(self.lease,mid,raw)

    def _league_minimap(self, raw):
        from skill_protocol import request_body

        try:
            body = request_body(league.MINIMAP_REQ, raw)
        except ValueError:
            return []
        if len(body) != 8 or int.from_bytes(raw[16:24], 'big') != self.lease.actor:
            return []
        store = self.host.store
        travel, social = store.state.travel, store.state.social
        scene = travel['instance']
        if (not scene or 'league_match' not in scene or scene['phase'] != 'active'
                or travel['pending'] or self.host.map_id != league.MAP):
            return []
        match = league.CombatSide.from_context(scene, social['alliance_id'])
        if (match.guild != social['family_id'] or match.guild != int.from_bytes(body, 'big')
                or not league.round_phase(match.week, int(store.wall_clock()), match.round_no)):
            return []

        views = self.league_views(match)
        rows = {guild: [(view.scope[0], view.role[1], *view.position[:2], guild) for view in members
                        if view.scope[0] != self.lease.actor] for guild, members in views.items()}
        return [league.build_minimap(rows[match.guild], rows[match.pair[2 - match.side]])]

    def league_views(self, match):
        peers = self.manager.relations.peers
        registry = self.manager.registry
        rows = {guild: [] for guild in match.pair}
        with registry.lock:
            for token, (view, _) in peers.views.items():
                if (view.scope[1], view.scope[3]) != (league.MAP, match.instance):
                    continue
                peer = registry.peers.get(token)
                if peer is None:
                    continue
                guild = peer.member.get('family_id')
                if guild not in rows:
                    continue
                try:
                    current = peers._view(peer.lease)
                except TeamRejected:
                    continue
                if current.alive:
                    rows[guild].append(current)
        return rows

    def poll(self):
        self._publish_battlefield()
        out=[]
        from native_player_combat_shenwei_pojun import advance as resume_shenwei_pojun
        out.extend(resume_shenwei_pojun(self))
        from native_player_combat_changsheng_pojun import advance as resume_changsheng_pojun
        out.extend(resume_changsheng_pojun(self))
        from native_player_combat_changsheng_burst import advance as resume_changsheng
        out.extend(resume_changsheng(self))
        from native_player_combat_changsheng_right import advance as resume_changsheng_right
        out.extend(resume_changsheng_right(self))
        from native_player_combat_changsheng_high import advance as resume_changsheng_high
        out.extend(resume_changsheng_high(self))
        from native_player_combat_conglong_taotie import advance as resume_taotie
        out.extend(resume_taotie(self))
        from native_player_combat_conglong_hualong import advance as resume_hualong
        out.extend(resume_hualong(self))
        from native_player_combat_xueyi_area import advance as resume_xueyi
        out.extend(resume_xueyi(self))
        from native_player_combat_zhenwu_area import resume as resume_area
        out.extend(resume_area(self))
        if self.manager.registry.clock()>=self.retry_at:
            try:
                out.extend(self.tx.poll())
                if self.tx.combat_achievement_updated:
                    self.c.active[2]._restore();self.tx.combat_achievement_updated=False
                self.retry_error=None
            except UncommittedStoreError as error:
                self.retry_at=self.manager.registry.clock()+.25
                if self.retry_error!=str(error):
                    self.host.emit('player_combat_store_retry',actor=self.entry.actor,error=str(error),delay=.25)
                self.retry_error=str(error)
        if self.tx.pojun_contact is None:self.pojun_sample=None
        with self.manager.registry.lock:
            now=self.manager.registry.clock()
            contact=self.tx.pojun_contact
            waiting=contact is not None and now<contact.deadline
            if self.tx.active is not None:
                job=self.manager.transfers.jobs[self.tx.active]
                waiting|=job.status in('pending','target_committing') and now<job.request.deadline
            if waiting:
                published=self.manager.relations.peers.views.get(self.lease.token)
                if published is not None and now-published[1]>=PENDING_VISIBILITY_SECONDS:
                    # 等待多人命中结算时也更新受方当前姿态，原接触回执保持封存。
                    # 缺少新鲜Terrain时撤销视图，不刷新旧样本。
                    self.c.fashion_youyu.publish_current()
            out.extend(self.manager.relations.poll(self.lease))
            from native_player_combat_gaibang_counter import poll as poll_gaibang_counter
            out.extend(poll_gaibang_counter(self))
            from native_player_combat_zhenwu_area import poll_guixuan_knockdown
            out.extend(poll_guixuan_knockdown(self))
            if self.baoyu_reaction is not None:
                from native_player_combat_baoyu import poll as poll_baoyu
                out.extend(poll_baoyu(self))
            dueling=self.lease.token in self.manager.relations.members
            from native_player_combat_tianxiang_curtain import poll as poll_curtain
            out.extend(poll_curtain(self))
            from native_player_combat_tianxiang_threshold import poll as poll_threshold
            out.extend(poll_threshold(self))
            from native_player_combat_yihua_huajian import poll as poll_huajian
            out.extend(poll_huajian(self))
            if dueling or self.c.instance_id or self.manager.relations._can_have_family(self.lease):
                from native_player_combat_control import poll_liyuan,poll_shouzhong_counter
                out.extend(poll_liyuan(self))
                out.extend(poll_shouzhong_counter(self))
                from native_player_combat_heguang_pojun_control import poll as poll_heguang_pojun_control
                out.extend(poll_heguang_pojun_control(self))
                from native_player_combat_pojun_field import poll as poll_pojun_control,poll_pull as poll_pojun_pull
                out.extend(poll_pojun_control(self))
                poll_pojun_pull(self)
        if self.baohun_reaction is not None:
            from native_player_combat_baohun import poll as poll_baohun
            out.extend(poll_baohun(self))
        from native_player_combat_counter import poll as poll_counter
        out.extend(poll_counter(self))
        from native_player_combat_wanxiang_counter import poll as poll_wanxiang
        out.extend(poll_wanxiang(self))
        from native_player_combat_zhenwu_area import poll_gather
        out.extend(poll_gather(self))
        from native_player_combat_weiming_shadow import poll as poll_weiming_shadow
        poll_weiming_shadow(self)
        from native_taibai_fenglei_mixed import poll_npcs as poll_fenglei_npcs
        out.extend(poll_fenglei_npcs(self))
        from native_player_combat_fenglei_area import poll as poll_fenglei_area
        poll_fenglei_area(self)
        from native_player_combat_wudu_soul import poll as poll_wudu_soul
        poll_wudu_soul(self)
        from native_player_combat_wuji_motion import poll as poll_wuji_motion
        with self.manager.registry.lock:out.extend(poll_wuji_motion(self))
        return out

    def send(self,connection,packet):
        from native_player_combat_relation import Packet as RelationPacket
        if type(packet)is TransferPacket:
            with self.manager.registry.lock:
                pending=bool(self.tx.outbox and self.tx.outbox[0]is packet)
                handled=self.tx.send(connection,packet)
                if pending and packet[8:16]==b'\x00\x00\x01\x5f'+SHANGSHAN.to_bytes(4,'big'):
                    motion=self.entry.state['status'].get('career_counter_motion_issued')
                    if(motion is not None and motion.get('source_event')==packet.request
                       and motion['generation']==self.entry.generation and motion['scope']==self.tx.binding.scope):
                        # 金刚碎后撤在源方结算才生成；本人成功发送后再交付可见连接。
                        self.manager.relations.peers.actor_cast(self.lease,motion['scope'],bytes(packet))
                return handled
        if type(packet)is RelationPacket:return self.manager.relations.send(self.lease,connection,packet)
        return False

    def preflight(self,request):
        from world_mob_combat import request_target,WorldCombatRejected
        try:target=request_target(request)
        except WorldCombatRejected as error:
            if request['spell_id']!=DRIVER or str(error)!='explicit_world_mob_target_required':raise
            target=0
        driver=None
        # 切磋中点选施展道法会保留受方身份，实际命中仍按原前方选区判断。
        requires_selection=request['spell_id']!=DAFA
        if request['spell_id']==DRIVER:
            from native_player_combat_driver import preflight_window,requires_selection as driver_requires_selection
            driver=preflight_window(self.host,self.entry)
            requires_selection=driver_requires_selection(driver)
            if target not in(0,driver.target):raise ValueError('驱影只能攻击原父技能目标')
            target=driver.target
        if (target>>48)&15!=1:return None
        if self.blocked:raise ValueError('前一真人命中尚未完成')
        if self.host.league_instance is not None:
            from family_league import pvp_identity
            if pvp_identity(self.host, verify_result=True) is None:
                raise ValueError('天地风云联赛当前不在交战时段。')
        from native_player_combat_skills import POJUN
        if request['spell_id']==POJUN:
            raise ValueError('大驱影阵须从原自身阵法入口施放')
        pursuit=request['spell_id']==SHANGSHAN
        if pursuit:
            from native_career_counter_owner import pursuit_lease
            lease=pursuit_lease(self.entry)
            if lease is None or lease['target']!=target:
                raise ValueError('上善真人追打需要有效的原来袭目标')
        published=self.c.fashion_youyu.publish_current()
        published_source_snapshot=(self.manager.relations.casts.snapshots.get(self.lease.token)
            if published and driver is None and not pursuit and request['spell_id'] not in(RUMENG,CURTAIN) else None)
        relation=self.manager.relations.authorize(self.lease,target,root=request['spell_id'],flow=request['request_flow'],
            driver=driver,driver_owner=self if driver is not None else None,
            published_source_snapshot=published_source_snapshot,requires_selection=requires_selection)
        try:
            self.tx.preflight(relation.target)
            if relation.root==RUMENG:
                from native_player_combat_rumeng import preflight as rumeng_preflight
                rumeng_preflight(relation)
            if relation.root==TANGMEN_BIND:
                from native_player_combat_tangmen_bind import preflight as bind_preflight
                bind_preflight(self,relation)
            if relation.root==CURTAIN:
                from native_player_combat_tianxiang_curtain import preflight as curtain_preflight
                curtain_preflight(relation)
        except TransferRejected:
            self.manager.relations.grants.pop(relation.token,None);raise
        previous=self.relations.get(target)
        if previous is not None:self.manager.relations.grants.pop(previous.token,None)
        self.relations[target]=relation
        from native_player_combat_skills import WANXIANG_GUARD
        if relation.root==WANXIANG_GUARD:
            from native_player_combat_wanxiang_counter import preflight_guard
            preflight_guard(self)
            return relation
        if pursuit or relation.root in(RUMENG,TANGMEN_BIND,CURTAIN):return relation
        check=preflight_snapshot(relation.target_snapshot,self.manager.registry.clock(),attack_facts(request['spell_id']))
        required=tuple(reason for reason in check['required_quotes']
                       if reason!='tianxiang_threshold_requires_complete_incoming_quote')
        if check['blocked']or required:raise Unsupported((*check['blocked'],*required))
        context=self.context(request['spell_id'],request['request_flow'],target)
        if relation.root==16106001:
            from native_taibai_player_feiyan import check_anchor
            check_anchor(context)
        elif relation.root==SHENWEI_POJUN:
            from native_player_combat_shenwei_pojun import enabled
            if not enabled(self.entry):raise Unsupported(('shenwei_pojun_player_effects_unavailable',))
            if context['position'][3]!=context['target_position'][3] or context['distance']>2500:
                raise ValueError('龙罡破军真人落点超出25米或物理层')
        elif relation.root==WUDU_BLACK:
            context['black_direction']=request['caster_direction']
            preflight_source(self.host,self.entry,context)
        elif relation.root==SHENWEI_ARROW:
            context['shenwei_arrow_direction']=request['caster_direction']
            preflight_source(self.host,self.entry,context)
        elif relation.root==YIHUA_WUYUN:
            from native_player_combat_yihua_wuyun import preflight
            preflight(self,relation,context)
        elif request['spell_id']==CHANGSHENG_BASIC:
            from native_player_combat_changsheng_pojun import preflight as preflight_wujin
            preflight_wujin(self)
        elif request['spell_id']==CHANGSHENG_BURST:
            from native_player_combat_changsheng_burst import enabled as changsheng_burst_enabled
            if not changsheng_burst_enabled(self.entry):raise Unsupported(('changsheng_burst_player_effects_unavailable',))
        elif request['spell_id']==CHANGSHENG_RIGHT:
            from native_player_combat_changsheng_right import enabled as changsheng_right_enabled
            if not changsheng_right_enabled(self.entry):raise Unsupported(('changsheng_right_player_effects_unavailable',))
        elif request['spell_id']==CHANGSHENG_HIGH:
            from native_player_combat_changsheng_high import enabled as changsheng_high_enabled
            if not changsheng_high_enabled(self.entry):raise Unsupported(('changsheng_high_player_effects_unavailable',))
        elif driver is None:preflight_source(self.host,self.entry,context)
        return relation

    def context(self,root,flow,target):
        relation=self.relation_for(target)
        if relation is None:raise ValueError('原真人cast关系不可用')
        self.manager.relations.validate(relation,self.lease)
        own=self.c.fashion_youyu.tx.context()
        other=relation.target_snapshot if target==relation.target.actor else relation.source_snapshot
        out=dict(own,root=root,spell=root,flow=flow,target=target,target_powers=copy.deepcopy(other.context['powers']),
            target_position=tuple(other.context['position']),target_is_player=True,target_is_enemy=True,
            target_is_boss=False,target_is_head=False,target_is_elite=False,battle=True)
        if root==FENGLEI:
            from native_taibai_player_fenglei import drinking_qualified
            out['fenglei_drinking_qualified']=drinking_qualified(self.host.store.state.shenbing,
                self.entry.profile.get('deco_ids',()),other,self.entry.clock())
        if root==WUDU_KUANGFENG:
            from native_player_combat_wudu import drinking_qualified
            out['wudu_drinking_qualified']=drinking_qualified(self.host.store.state.shenbing,
                self.entry.profile.get('deco_ids',()),other,self.entry.clock())
        if root==SHENWEI_DRAGON:
            from native_shenwei_description_source import target_backwater_wuqu
            out['target_backwater_wuqu']=target_backwater_wuqu(other.profile,other.state,self.entry.clock(),other.context['scope'])
        import math
        out['distance']=math.dist(out['position'][:3],out['target_position'][:3])
        if root==WUJI:
            from native_player_combat_wuji import cast_facts
            cast=self.host.casts.get((root,flow))
            if cast is None or cast.get('charged')is not True:out=cast_facts(self.entry,out)
        return out

    def accept(self,packet,phase,cast,*,pursuit_motion=None):
        if cast.get('player_relation')is None:return None
        if phase['kind']!='default':return [packet]
        from native_player_combat_skills import WANXIANG_GUARD
        if phase['root']==WANXIANG_GUARD:
            from native_player_combat_wanxiang_counter import accept_guard
            return accept_guard(self,packet,phase,cast)
        if phase['root']==CURTAIN:
            phase['done']=True
            return [packet]
        if phase['root']==CHANGSHENG_BURST and phase['skill']==11150402:
            phase['done']=True
            return [packet]
        if phase['root']==CONGLONG_HUALONG and phase['skill']==11132006:
            phase['done']=True
            return [packet]
        key=f"player:{phase['root']}:{phase['flow']}:{phase['generation']}:{phase['ordinal']}"
        if key in self.sources or phase.get('done'):return []
        if phase['root']==WUJI and phase['ordinal']==2 and cast.get('player_wuji_lead')is not True:
            raise ValueError('无迹必须先完成原追空起手')
        if phase['root']==RUMENG and phase['skill']!=RUMENG_BIND:
            phase['done']=True
            return [packet]
        target=cast['entry_scope']['boss']
        if phase['root']==FENGLEI and 'player_motion_relation'in phase and 'player_fenglei_prepared'not in phase:
            bridge=self.entry._career_motion_bridge
            for row in tuple(bridge.rows.values()):
                if row['pending'].phase is phase:bridge.refresh_row(row)
        # 付款已经改变源Entry的generation/state；主击只能绑定当前正式发布的快照。
        relation=(self.manager.relations.grants[phase['player_motion_relation']]
                  if 'player_motion_relation'in phase else None)
        if relation is None:
            self.c.fashion_youyu.publish_current()
            try:
                relation=self.manager.relations.authorize(self.lease,target,root=phase['root'],flow=phase['flow'],
                    requires_selection=cast['player_relation'].requires_selection)
            except (ValueError, TeamRejected) as error:
                if phase['root']==TAIBAI_TIANFENG and isinstance(error,(Rejected,TeamRejected)):
                    from native_taibai_player_tianfeng import release_without_target
                    return release_without_target(self,packet,phase,cast)
                if(phase['root']!=ROOT or phase['ordinal']<=1
                   or str(error)not in('有鱼当前角色尚未发布原生快照','双方尚未确认送达原玩家入场通知')):raise
                from native_player_combat_heguang import phase_facts
                _,facts=phase_facts(self.entry,phase,dict(scope=self.entry.scope))
                with self.manager.registry.lock:
                    continuity=self.manager.relations.heguang_continuations.get(self.lease.token)
                if(not facts['zhenwu_empowered_heguang']or cast.get('hit')
                   or cast.get('player_heguang_completed')!=phase['ordinal']-1 or continuity is None
                   or continuity[3]!=phase['ordinal']or self.manager.registry.clock()>=continuity[4]):raise
                from native_career_action_owner import StaleOwnerPosition
                # 慢受方Store撤销过期姿态后，等其本人下一轮重发新样本；
                # 只复用原已付款phase的有界重试，不读取远端Entry或接受旧位置。
                raise StaleOwnerPosition(str(error))from error
            if phase['root']in(TANGMEN_XINGYU,YIHUA_WUYUN):
                original=cast['player_relation']
                if relation.duel!=original.duel or relation.target is not original.target:
                    self.manager.relations.grants.pop(relation.token,None)
                    raise ValueError('星雨飞花主击需要原施放的切磋及目标')
            previous=self.relations.get(target)
            if previous is not None:self.manager.relations.grants.pop(previous.token,None)
            self.relations[target]=relation
            if phase['root']in(WEIMING,DAOSHENG,SHENDAO_XIAO,FENGLEI)or phase['root']==WUJI and phase['ordinal']==1:
                phase['player_motion_relation']=relation.token
        if phase['root']==TANGMEN_BIND:
            from native_player_combat_tangmen_bind import submit as submit_bind
            return submit_bind(self,packet,phase,cast,relation)
        if phase['root']==RUMENG:
            from native_player_combat_rumeng import submit as submit_rumeng
            return submit_rumeng(self,packet,phase,cast,relation)
        context=self.context(phase['root'],phase['flow'],target)
        if phase['root']==WUJI and phase['ordinal']==1:
            from native_player_combat_wuji import prepare_phase
            prepared=prepare_phase(self,packet,phase,context)
            return []if prepared is None else[prepared[0],*prepared[1]]
        if phase['root'] in(WEIMING,DAOSHENG,SHANGSHAN,SHENDAO_XIAO,FENGLEI):
            if phase['root']==SHANGSHAN:
                from native_player_combat_shangshan_pursuit import prepare as prepare_pursuit
                packet=prepare_pursuit(self,packet,phase,pursuit_motion)
            else:
                if phase['root']==WEIMING:from native_player_combat_weiming import prepare_phase
                elif phase['root']==FENGLEI:from native_taibai_player_fenglei import prepare_phase
                elif phase['root']==SHENDAO_XIAO:from native_player_combat_shendao_xiao import prepare_phase
                else:from native_player_combat_daosheng import prepare_phase
                prepared=prepare_phase(self,packet,phase,context)
                if prepared is None:return []
                packet,_=prepared
            self.c.fashion_youyu.publish_current()
            previous=relation
            relation=self.manager.relations.authorize(self.lease,target,root=phase['root'],flow=phase['flow'])
            self.manager.relations.grants.pop(previous.token,None);self.relations[target]=relation
            phase['player_motion_relation']=relation.token
            context=self.context(phase['root'],phase['flow'],target)
        if phase['root']==WUJI:
            from native_player_combat_wuji import prepare_phase
            packet,_=prepare_phase(self,packet,phase,context)
        if phase['root']==DAFA and self.entry.profile.get('_description_semantics_enabled')is True:
            from native_player_combat_zhenwu_area import begin_selected_daofa
            area_packets=begin_selected_daofa(self,packet,phase,context,relation)
            if area_packets is not None:return area_packets
        if phase['root']==CHANGSHENG_BASIC:
            from native_player_combat_changsheng_pojun import begin as begin_wujin
            return begin_wujin(self,packet,phase,cast,relation,context)
        if phase['root']==CHANGSHENG_BURST:
            from native_player_combat_changsheng_burst import begin as begin_changsheng
            area_packets=begin_changsheng(self,packet,phase,cast,relation,context)
            if area_packets is not None:return area_packets
        if phase['root']==CHANGSHENG_RIGHT:
            from native_player_combat_changsheng_right import begin as begin_changsheng_right
            return begin_changsheng_right(self,packet,phase,cast,relation,context)
        if phase['root']==CHANGSHENG_HIGH:
            from native_player_combat_changsheng_high import begin as begin_changsheng_high
            return begin_changsheng_high(self,packet,phase,cast,relation,context)
        if phase['root']==SHENWEI_POJUN:
            return []
        if phase['root']==CONGLONG_TAOTIE:
            from native_player_combat_conglong_taotie import begin as begin_taotie
            area_packets=begin_taotie(self,packet,phase,cast,relation,context)
            if area_packets is not None:return area_packets
        if phase['root']==CONGLONG_HUALONG and phase['skill']==11132007:
            from native_player_combat_conglong_hualong import begin as begin_hualong
            area_packets=begin_hualong(self,packet,phase,cast,relation,context)
            if area_packets is not None:return area_packets
        if phase['root']==XUEYI_WEIMAN:
            from native_player_combat_xueyi_area import begin as begin_xueyi
            area_packets=begin_xueyi(self,packet,phase,cast,relation,context)
            if area_packets is not None:return area_packets
        if phase['root']==YIHUA_WUYUN and phase['skill']==20001101:
            from native_player_combat_yihua_wuyun import submit_first
            return submit_first(self,packet,phase,cast,relation,context)
        if phase['root']==WUDU_PHOENIX and phase['skill']==LEAVES[WUDU_PHOENIX][-2]:
            from native_career_sequence import resolve_phase_row
            from native_career_phase_sources import can_damage
            row=resolve_phase_row(self.entry,phase,context)
            if not can_damage(self.entry,row):
                phase['done']=True
                return [packet]
        source=prepare_source(self.host,self.entry,phase,context)
        data=_encode_source(source)
        payload=dict(relation=relation.token,source_snapshot=relation.source_snapshot.signature,
                     source=data,rng=self.host.rng.getstate(),key=key)
        self.sources[key]=source;self.raw[key]=packet
        try:self.tx.submit(key,relation.target,payload,deadline=phase['expires'])
        except Exception:
            self.sources.pop(key);self.raw.pop(key);raise
        with self.manager.registry.lock:
            self.manager.relations.heguang_continuations.pop(self.lease.token,None)
            if hasattr(self.entry,'_player_heguang_continuation'):del self.entry._player_heguang_continuation
        return list(prepared[1])if phase['root']in(WEIMING,DAOSHENG,SHENDAO_XIAO)else[]

    def _validate_request(self,request):
        from family_league import CombatSide, pvp_identity

        relation=self.manager.relations.grants.get(request.payload['relation'])
        if relation is None:raise TransferRejected('真人阶段关系已撤销')
        if relation.battlefield is not None and isinstance(relation.battlefield[0],CombatSide):
            own=relation.battlefield[0 if self.lease is relation.source else 1]
            if pvp_identity(self.host, verify_result=True)!=own:raise TransferRejected('天地风云联赛当前场次或战斗时段已变更。')
        if relation.battlefield is not None and isinstance(relation.battlefield[0],manor_battle.CombatSide):
            own=relation.battlefield[0 if self.lease is relation.source else 1]
            if manor_battle.pvp_identity(self.host)!=own:raise TransferRejected('领地战当前场次或战斗时段已变更。')
        try:self.manager.relations.validate(relation,self.lease,check_snapshots=self.lease is relation.source)
        except Rejected as error:raise TransferRejected(str(error))from error
        if(request.source.lease_token!=relation.source.token or request.target.lease_token!=relation.target.token
           or request.payload['key']!=request.key):raise ValueError('真人阶段连接或身份改变')
        if request.key.startswith('fenglei-area:'):
            from native_player_combat_fenglei_area import validate_request as validate_fenglei
            return validate_fenglei(self,relation,request)
        if request.key.startswith('wudu-soul:'):
            from native_player_combat_wudu_soul import validate_request as validate_wudu_soul
            return validate_wudu_soul(self,relation,request)
        if relation.wanxiang_counter is not None:
            from native_player_combat_wanxiang_counter import validate_request as validate_wanxiang
            return validate_wanxiang(self,relation,request)
        if relation.root==DRIVER and(request.payload.get('driver')!=relation.driver or relation.driver is None):
            raise ValueError('真人驱影Request必须绑定原已签发影子段')
        if relation.counter is not None:
            from native_player_combat_counter import validate_request as validate_counter_request
            validate_counter_request(self,relation,request)
        if relation.root==YIHUA_WUYUN and request.payload['source']['facts']['phase']==20001101:
            from native_player_combat_yihua_wuyun import validate_first
            return validate_first(self,relation,request)
        if relation.root==RUMENG:
            from native_player_combat_rumeng import validate_request as validate_rumeng
            return validate_rumeng(self,relation,request)
        if relation.root==TANGMEN_BIND:
            from native_player_combat_tangmen_bind import validate_request as validate_bind
            return validate_bind(self,relation,request)
        if request.key.startswith(ZHENWU_AREA_KEYS):
            from native_player_combat_zhenwu_area import validate_request as validate_area
            validate_area(self,relation,request)
        elif request.key.startswith(('changsheng-core:','changsheng-wujin:')):
            from native_player_combat_changsheng_pojun import validate_request as validate_core_pojun
            validate_core_pojun(self,relation,request)
        elif request.key.startswith('changsheng-burst:'):
            from native_player_combat_changsheng_burst import validate_request as validate_changsheng
            validate_changsheng(self,relation,request)
        elif request.key.startswith('changsheng-right:'):
            from native_player_combat_changsheng_right import validate_request as validate_changsheng_right
            validate_changsheng_right(self,relation,request)
        elif request.key.startswith('shenwei-pojun-player:'):
            from native_player_combat_shenwei_pojun import validate_request as validate_pojun
            validate_pojun(self,relation,request)
        elif request.key.startswith('changsheng-high:'):
            from native_player_combat_changsheng_high import validate_request as validate_changsheng_high
            validate_changsheng_high(self,relation,request)
        elif request.key.startswith('taotie-player:'):
            from native_player_combat_conglong_taotie import validate_request as validate_taotie
            validate_taotie(self,relation,request)
        elif request.key.startswith('xueyi-weiman-player:'):
            from native_player_combat_xueyi_area import validate_request as validate_xueyi
            validate_xueyi(self,relation,request)
        elif request.key.startswith('hualong-player:'):
            from native_player_combat_conglong_hualong import validate_request as validate_hualong
            validate_hualong(self,relation,request)
        elif relation.weiming_shadow is not None and self.lease is relation.source:
            from native_player_combat_weiming_shadow import validate_source as validate_shadow
            validate_shadow(self,relation,request)
        elif self.lease is relation.source and relation.counter is None:
            source=self.sources[request.key];validate_source(source)
            if request.payload['source']!=_encode_source(source)or request.payload['rng']!=self.host.rng.getstate():
                raise ValueError('真人主击原数值或RNG已改变')
            if request.payload['source_snapshot']!=relation.source_snapshot.signature:
                raise ValueError('真人主击已封存来源快照改变')
        elif self.lease is relation.target:self.relations[relation.source.actor]=relation

    def _prepare_target(self,request):
        from native_player_combat_receiver import prepare
        relation=self.manager.relations.grants[request.payload['relation']]
        try:
            if not self.c.fashion_youyu.publish_current():raise TransferRejected('原切磋受方当前姿态不可用')
            current=self.manager.casts.snapshots.get(self.lease.token)
            if current is None:raise TransferRejected('受方当前战斗快照不可用')
            relation=self.manager.relations.refresh_target(relation,self.lease,current,request)
            self.relations[relation.source.actor]=relation
            commit = None
            options = {}
            if relation.battlefield is not None and isinstance(relation.battlefield[1], family_free_war.CombatSide):
                store = self.host.store
                map_id = current.context['scope'][1]

                def commit(proposed):
                    with purchase_save_guard:
                        sides = free_war_combat_sides(store.path.parent, relation.source.actor,
                                                     relation.target.actor, map_id, store.wall_clock)
                        if sides != relation.battlefield:
                            raise TransferRejected('帮派自由宣战在命中提交前结束或角色交战资格已变更。')
                        store._commit(proposed)
            elif relation.battlefield is not None and isinstance(relation.battlefield[1], manor_battle.CombatSide):
                store = self.host.store
                social = self.c.social
                side = relation.battlefield[1]
                actors = relation.source.actor, relation.target.actor
                guards = self.host.manor_guard_combat

                def commander():
                    target = social.manor_hit_target(actors, relation.battlefield, int(store.wall_clock()))
                    if target is None or manor_battle.pvp_identity(self.host) != side:
                        raise TransferRejected('领地战已结束或角色参战资格已变更。')
                    return actors[1] in target['commanders']

                with social.lock, purchase_save_guard:
                    was_commander = commander()
                    defended = guards is not None and guards.defending(side, current.context['position'])
                options['manor_commander'] = was_commander
                options['manor_guard_defence'] = defended

                def commit(proposed):
                    with social.lock, purchase_save_guard:
                        if commander() != was_commander and not proposed.powers[0][0]:
                            raise TransferRejected('领地战指挥官任命已变更。')
                        guarded_now = guards is not None and guards.defending(side, current.context['position'])
                        if guarded_now != defended:
                            raise TransferRejected('领地战医师支援状态已变更。')
                        store._commit(proposed)

            if relation.root==YIHUA_WUYUN and request.payload['source']['facts']['phase']==20001101:
                from native_player_combat_yihua_wuyun import prepare_first_target
                return replace(prepare_first_target(self,relation,request),commit=commit)
            if relation.root==CHANGSHENG_CORE:
                from native_player_combat_changsheng_pojun import prepare_core_target
                return replace(prepare_core_target(self,relation,request),commit=commit)
            if relation.root==RUMENG:
                from native_player_combat_rumeng import prepare_target as prepare_rumeng
                return replace(prepare_rumeng(self,relation,request), commit=commit)
            if relation.root==TANGMEN_BIND:
                from native_player_combat_tangmen_bind import prepare_target as prepare_bind
                return replace(prepare_bind(self,relation,request), commit=commit)
            if relation.root==CHANGSHENG_BURST and request.key.endswith(':wuqu'):
                from native_player_combat_changsheng_burst import prepare_single_target
                return replace(prepare_single_target(self,relation,request), commit=commit)
            caster,career,event=_decode_source(request.payload['source'])
            probe=request.payload.get('pojun_probe') is True
            apply=request.payload.get('pojun_apply')
            if probe:
                options['second_probe']=True
            elif apply is not None:
                token,contact=self.pojun_sample
                if token!=apply:raise ValueError('破军二段必须使用本受方保留的原接触')
                options['second_contact']=contact
            outcome=prepare(self.host,self.entry,relation,caster=caster,event_modifiers=event,
                career_modifiers=career,rng_state=request.payload['rng'],event_id=request.token,
                source_facts=request.payload['source']['facts'],**options)
            if probe:
                draft,contact=outcome
                def retain_contact():
                    if contact.hit:self.pojun_sample=(request.token,contact)
                value=dict(hit=contact.hit,after_rng=draft.value['after_rng'])
                if relation.driver is not None and 'heguang_player_geometry' in relation.driver:
                    value['heguang_contact']=(tuple(contact.defender.position),tuple(current.context['wire_position']),
                        current.generation,relation.duel,relation.battlefield_facts)
                return Prepared(None,draft.validate,retain_contact,value)
            draft=outcome
            from native_player_combat_skills import WUDU_SOUL_ROOTS
            if relation.root in WUDU_SOUL_ROOTS:
                from native_player_combat_wudu import prepare_target as prepare_wudu_target
                draft=prepare_wudu_target(self.entry,relation,request,draft)
                if relation.battlefield_memberships is not None:
                    from native_social import structured_battlefield_memberships
                    store=self.host.store
                    original_commit=commit
                    def commit(proposed):
                        # 与成员变更共用原存档锁，核验和本次HP落盘属于同一提交边界。
                        with self.c.social.lock,purchase_save_guard:
                            current=structured_battlefield_memberships(store.path.parent,
                                (relation.source.actor,relation.target.actor),relation.battlefield,int(store.wall_clock()))
                            if current!=relation.battlefield_memberships:
                                raise TransferRejected('五毒战场在命中提交前结束或成员代次已改变。')
                            if original_commit is None:store._commit(proposed)
                            else:original_commit(proposed)
            if relation.root==CHANGSHENG_BASIC:
                from native_player_combat_changsheng_pojun import bind_wujin_target
                draft=bind_wujin_target(self,relation,request,draft)
            value=dict(draft.value,quotation=dict(request=request.token,key=request.key,relation=relation.token,
                quotation_id=relation.quotation_id,source=vars(request.source),target=vars(request.target),
                source_snapshot=relation.source_snapshot.signature,target_snapshot=current.signature,
                target_scope=current.view_key[1],target_entry=current.entry_id))
            def install():
                draft.install()
                if 'baohun_reaction' in value:
                    from native_player_combat_baohun import register
                    register(self,relation,value['baohun_reaction'])
                if value.get('gaibang_counter') is not None:
                    from native_player_combat_gaibang_counter import register as register_gaibang_counter
                    register_gaibang_counter(self,relation,value['gaibang_counter'])
                if value.get('wanxiang_counter') is not None:
                    from native_player_combat_wanxiang_counter import register as register_wanxiang
                    register_wanxiang(self,relation,value['wanxiang_counter'])
                if value['counter'] is not None:
                    from native_zhenwu_mechanics import SHORT
                    self.counter_pending=dict(origin=value['counter'],deadline=self.entry.clock()+SHORT,
                                              duel=relation.duel,battlefield=relation.battlefield)
                    if relation.duel is not None:
                        self.manager.relations.counter_continuations[relation.duel]=self.counter_pending
                if value.get('guixuan_gather') is not None:
                    from native_player_combat_zhenwu_area import Gather
                    self.zhenwu_gather=Gather(**value['guixuan_gather'],until=self.entry.clock()+1)
                # 与实际安装和ACK同一临界区发表新状态，锁外写盘不暴露半提交视图。
                self.c.fashion_youyu.publish_current()
            return replace(draft,value=value,install=install,commit=commit)
        except (Unsupported,Rejected)as error:raise TransferRejected(str(error))from error

    def _prepare_source(self,request,ack):
        draft=self._phase_source(request,ack)
        if not ack.accepted:return draft
        if 'baoyu_wuqu' in ack.value:
            from native_player_combat_baoyu import retain
            draft=retain(self,request,ack,draft)
        from family_league import PVP_POLICY, EVENT, KILL_NOTICE
        plan=ack.value.get('plan')
        if plan and plan.get('receiver_policy')==PVP_POLICY and plan['killed']:
            from dataclasses import replace
            from intro_protocol import build_generic_event
            draft=replace(draft,packets=(*draft.packets,build_generic_event(1,EVENT,KILL_NOTICE)))
        return draft

    def _phase_source(self,request,ack):
        if request.key.startswith('fenglei-area:'):
            from native_player_combat_fenglei_area import settle as settle_fenglei
            return settle_fenglei(self,request,ack)
        if request.key.startswith('wudu-soul:'):
            from native_player_combat_wudu_soul import settle as settle_wudu_soul
            return settle_wudu_soul(self,request,ack)
        if request.key.startswith('wanxiang-guard:'):
            from native_player_combat_wanxiang_counter import settle as settle_wanxiang
            return settle_wanxiang(self,request,ack)
        if request.key.startswith(RUMENG_KEY):
            from native_player_combat_rumeng import settle as settle_rumeng
            return settle_rumeng(self,request,ack)
        if request.key.startswith('tangmen-bind:'):
            from native_player_combat_tangmen_bind import settle as settle_bind
            return settle_bind(self,request,ack)
        if request.key in self.counter_sources:
            from native_player_combat_counter import settle as settle_counter
            return settle_counter(self,request,ack)
        if request.key.startswith(ZHENWU_AREA_KEYS):
            from native_player_combat_zhenwu_area import settle as settle_area
            return settle_area(self,request,ack)
        if request.key.startswith(('changsheng-core:','changsheng-wujin:')):
            from native_player_combat_changsheng_pojun import settle as settle_core_pojun
            return settle_core_pojun(self,request,ack)
        if request.key.startswith('changsheng-burst:'):
            from native_player_combat_changsheng_burst import settle as settle_changsheng
            return settle_changsheng(self,request,ack)
        if request.key.startswith('changsheng-right:'):
            from native_player_combat_changsheng_right import settle as settle_changsheng_right
            return settle_changsheng_right(self,request,ack)
        if request.key.startswith('shenwei-pojun-player:'):
            from native_player_combat_shenwei_pojun import settle as settle_shenwei_pojun
            return settle_shenwei_pojun(self,request,ack)
        if request.key.startswith('changsheng-high:'):
            from native_player_combat_changsheng_high import settle as settle_changsheng_high
            return settle_changsheng_high(self,request,ack)
        if request.key.startswith('taotie-player:'):
            from native_player_combat_conglong_taotie import settle as settle_taotie
            return settle_taotie(self,request,ack)
        if request.key.startswith('hualong-player:'):
            from native_player_combat_conglong_hualong import settle as settle_hualong
            return settle_hualong(self,request,ack)
        if request.key.startswith('xueyi-weiman-player:'):
            from native_player_combat_xueyi_area import settle as settle_xueyi
            return settle_xueyi(self,request,ack)
        from native_player_combat_weiming_shadow import KEY as WEIMING_SHADOW_KEY,settle as settle_weiming_shadow
        if request.key.startswith(WEIMING_SHADOW_KEY):return settle_weiming_shadow(self,request,ack)
        if request.payload['source']['facts']['root']==YIHUA_WUYUN and request.payload['source']['facts']['phase']==20001101:
            from native_player_combat_yihua_wuyun import settle_first
            return settle_first(self,request,ack)
        if request.key.endswith(':contact') and request.payload.get('pojun_probe') is True:
            if request.payload['source']['facts']['root']==DRIVER:
                from native_player_combat_heguang_driver_area import settle_contact
                return settle_contact(self,self.sources[request.key],request,ack)
        source=self.sources[request.key];e=self.entry;w=self.host
        self.tx.validate_ack(request,ack)
        # 受方Store已成功的ACK可跨切磋结束/受方离线；不重新借用已撤销关系授权。
        extra_effects=None;driver_visual=None;driver_window=None
        fenglei_areas={}
        fenglei_npcs=None
        if ack.accepted:
            receipt=ack.value['quotation']
            if(receipt['request']!=request.token or receipt['key']!=request.key
               or receipt['relation']!=request.payload['relation']or not receipt['quotation_id']
               or receipt['source']!=vars(request.source)or receipt['target']!=vars(request.target)
               or receipt['source_snapshot']!=request.payload['source_snapshot']or not receipt['target_snapshot']
               or receipt['target_scope']!=request.target.scope or receipt['target_entry']!=request.target.entry_id):
                raise ValueError('玩家当前状态命中回执与原Request身份不符')
            result=finish_source(source,ack.value['plan'],target_facts=ack.value['target_facts'],
                mingyu_receipt=ack.value.get('mingyu_absorption'),request_token=request.token,
                target_committed_at=ack.target_committed_at);changes=dict(result.changes)
            from native_dungeon_packets import append_damage_feedback,build_unit_dead,build_unit_powers
            plan=ack.value['plan'];raw=self.raw[request.key]
            hit=plan['hits'][0]
            if hit['hit']and plan['damage']>0:
                raw=append_damage_feedback(raw,[damage_row(plan['target'],plan)])
            packets=[raw,build_unit_powers(plan['target'],hp=plan['new_hp'],dingli=plan['new_dingli'])]
            if plan['killed']:
                packets.append(build_unit_dead(plan['target'],timestamp=int(w.store.wall_clock())))
            if source.facts['root']==DRIVER:
                from native_player_combat_driver import visuals,feedback
                visual_packets,driver_visual=visuals(source,result.facts)
                packets=[*visual_packets,feedback(raw),*packets[1:]]
            if changes:packets.append(build_unit_powers(e.actor,powers=changes))
            if source.facts['root']==WEIMING:
                from native_player_combat_weiming import source_effects
                extra_effects=source_effects(result,plan['quoted_at'])
                packets.extend(extra_effects.packets)
            elif source.facts['root']==SHANGSHAN:
                from native_career_effects import prepare as prepare_effects
                from native_player_combat_shangshan_pursuit import MOTION
                from native_zhenwu_visual_resources import pursuit_attacker_actions
                actions=pursuit_attacker_actions(source.phase[MOTION])
                extra_effects=prepare_effects(e,actions,result.state,dict(result.facts,now=e.clock()))
                packets.extend(extra_effects.packets)
            elif source.facts['root']==WUDU_KUANGFENG:
                attack_buff=[action for action in result.batch.actions if action['kind']=='stat_lease']
                if attack_buff:
                    from native_career_effects import prepare as prepare_effects
                    extra_effects=prepare_effects(e,attack_buff,result.state,dict(result.facts,now=plan['quoted_at']),cooldowns=w.cooldowns)
            elif source.facts['root'] in (TAIBAI_TIANFENG,SHENWEI_ARROW,WUDU_BASIC,SHENDAO_XIAO,16107001):
                source_actions=[a for a in result.batch.actions if a['kind']=='cooldown']
                if source.facts['root']==FENGLEI:
                    from native_taibai_current_source import fenglei_bind_action
                    source_actions.append(fenglei_bind_action(source.phase))
                if source_actions:
                    from native_career_effects import prepare as prepare_effects
                    extra_effects=prepare_effects(e,source_actions,result.state,
                        dict(result.facts,now=plan['quoted_at']),cooldowns=w.cooldowns)
                    packets.extend(extra_effects.packets)
            if source.facts['root']==16107001:
                from native_player_combat_fenglei_area import prepare as prepare_fenglei_area
                fenglei_areas=prepare_fenglei_area(self,source,request,ack,result)
                from native_taibai_fenglei_mixed import prepare_player as prepare_fenglei_npcs
                fenglei_npcs=prepare_fenglei_npcs(self,source,request,ack,result)
            def validate():
                validate_result(result)
                if extra_effects is not None:
                    from native_career_effects import validate as validate_effects
                    validate_effects(extra_effects,cooldowns=w.cooldowns)
        else:
            from skill_support import build_cast_failure
            result=None;changes={}
            daofa_wave=source.phase['root']==DRIVER and 'daofa_targets' in source.job
            reply_skill=source.phase['root']
            if reply_skill==SHANGSHAN:
                from native_career_daquying_request import SHANGSHAN_PURSUIT
                reply_skill=SHANGSHAN_PURSUIT
            elif reply_skill==WEIMING:
                from native_player_combat_weiming import NATIVE,ORIGINAL_ROOT
                if source.facts.get(NATIVE) is True:reply_skill=ORIGINAL_ROOT
            elif reply_skill==HEGUANG:
                from native_player_combat_heguang import NATIVE_BRANCH
                if source.facts.get(NATIVE_BRANCH) is True:
                    reply_skill=source.phase['career_sequence'].sequence.plan['ack_spell']
            packets=[] if daofa_wave else [build_cast_failure(reply_skill,source.phase['flow'])]
            def validate():validate_source(source,stage='settle')
            if source.facts['root']==TAIBAI_TIANFENG and ack.error!=TARGET_TAG_BLOCKED:
                from native_taibai_player_tianfeng import finish_released
                from native_career_effects import prepare as prepare_effects,validate as validate_effects
                from native_dungeon_packets import build_unit_powers
                result=finish_released(source);changes=dict(result.changes)
                cooldown_actions=[a for a in result.batch.actions if a['kind']=='cooldown']
                extra_effects=prepare_effects(e,cooldown_actions,result.state,result.facts,cooldowns=w.cooldowns)
                packets.extend(extra_effects.packets)
                if changes:packets.append(build_unit_powers(e.actor,powers=changes))
                def validate():
                    validate_result(result)
                    validate_effects(extra_effects,cooldowns=w.cooldowns)
        from native_player_combat_driver import PARENTS as driver_parents,window_change
        if source.facts['root']in driver_parents:
            driver_window,window_packets=window_change(self,source,request,ack)
            packets.extend(window_packets)
        def install():
            if result is not None:
                if extra_effects is None:e.state=copy.deepcopy(result.state)
                else:
                    from native_career_effects import install as install_effects
                    install_effects(extra_effects,cooldowns=w.cooldowns)
                w.c.active[1].bag.effect_handler.powers.update(changes)
                if ack.accepted:w.rng.setstate(ack.value['after_rng'])
                if source.facts['root']==HEGUANG:
                    from native_player_combat_heguang_pojun_control import record_player
                    record_player(self,result,request)
            if source.facts['root']==DRIVER:
                from native_player_combat_driver import install as install_driver
                install_driver(self,source,ack,driver_visual)
                from native_player_combat_wuji import record_qisha
                record_qisha(self,source,request,ack,result)
            else:
                source.phase['done']=True
                source.cast['hit']=source.phase['last']or not ack.accepted or ack.value['defeat']
                if source.facts['root']==ROOT:
                    source.cast['player_heguang_completed']=source.phase['ordinal']
                    grant=self.manager.relations.grants.get(request.payload['relation'])
                    if(ack.accepted and not source.phase['last']and not ack.value['defeat']
                       and grant is not None and grant.duel is not None):
                        self.manager.relations.retain_heguang(request)
                        if self.lease.token in self.manager.relations.heguang_continuations:
                            e._player_heguang_continuation=(self.manager.relations,self.lease.token)
                    if not ack.accepted or ack.value['defeat']:e.cancel('player_heguang_terminated')
            if source.facts['root']in driver_parents or source.facts['root']in(TAIBAI_TIANFENG,TANGMEN_XINGYU,YIHUA_WUYUN,WUDU_PHOENIX):
                from native_player_combat_weiming import record
                record(self,source,request,ack)
            if source.facts['root']in driver_parents:
                if source.facts['root']==WEIMING:
                    from native_player_combat_weiming_shadow import schedule
                    schedule(self,source,request,ack)
                if driver_window is not None:
                    driver,window,marker=driver_window
                    driver.window=window;driver.marker=marker
            from native_player_combat_skills import WUDU_SOUL_ROOTS
            if source.facts['root']in WUDU_SOUL_ROOTS:
                from native_player_combat_wudu_soul import schedule as schedule_wudu_soul
                schedule_wudu_soul(self,request,ack)
            self.fenglei_areas.update(fenglei_areas)
            from native_taibai_fenglei_mixed import install_player as install_fenglei_npcs
            install_fenglei_npcs(self,fenglei_npcs)
            self.sources.pop(request.key);self.raw.pop(request.key)
            self.manager.relations.grants.pop(request.payload['relation'],None)
            if ack.accepted and ack.value['plan']['duel_defeat']:
                self.manager.relations.finish(self.lease,'LOCAL_duel_defeat')
            # 源收益安装与释放保留态之间发表，其他连接不能清理中间旧视图。
            self.c.fashion_youyu.publish_current()
        return Prepared(None,validate,install,{},tuple(packets),changes)

    def close(self,reason):
        if self.closed:return
        from native_player_combat_tianxiang_threshold import close as close_threshold
        from native_player_combat_wuji_motion import close as close_wuji_motion
        from native_player_combat_yihua_huajian import close as close_huajian
        close_wuji_motion(self)
        self.tx.close(reason);self.manager.relations.close(self.lease)
        close_threshold(self)
        close_huajian(self)
        if self.wuji_area is not None:
            self.wuji_area.phase['done']=True;self.wuji_area.cast['hit']=True
        self.wuji_area=None
        self.zhenwu_area=None;self.zhenwu_gather=None;self.taotie_area=None
        if self.hualong_area is not None:
            self.hualong_area.phase['done']=True;self.hualong_area.cast['hit']=True
        self.hualong_area=None
        if self.changsheng_burst is not None:
            if self.changsheng_burst.phase is not None:self.changsheng_burst.phase['done']=True
            self.changsheng_burst.cast['hit']=True
        self.changsheng_burst=None
        if self.changsheng_right is not None:
            self.changsheng_right.phase['done']=True
            self.changsheng_right.cast['hit']=True
        self.changsheng_right=None
        if self.shenwei_pojun is not None:
            wave=self.shenwei_pojun
            wave.phase['done']=True;wave.cast['hit']=True;self.shenwei_pojun=None
        if self.changsheng_high is not None:
            from native_player_combat_changsheng_high import end_sequence
            self.changsheng_high.phase['done']=True
            self.changsheng_high.cast['hit']=True
            end_sequence(self.entry,self.changsheng_high.cast,self.changsheng_high.phase)
        self.changsheng_high=None
        self.changsheng_pojun=None
        self.pojun_sample=None
        self.baoyu_reaction=None
        self.counter_pending=self.counter_ground=None;self.counter_sources.clear()
        from native_player_combat_baohun import discard as discard_baohun
        discard_baohun(self)
        self.wanxiang_counters.clear();self.wanxiang_sources.clear()
        self.sources.clear();self.raw.clear();self.relations.clear();self.weiming_shadows.clear();self.closed=True
        self.wudu_souls.clear()
        self.fenglei_areas.clear()
        self.fenglei_npcs.clear()
