"""双人时装动作的施放、双方状态提交与动作包交付。

双方屏障完成后安装原Entry阶段。公共零费用不写Store，私有实例沿既有
cost receipt提交一次；DEFAULT只消费已签发阶段，不重跑QS或再次付款。
"""
import copy,hashlib,math
from uuid import uuid4
from collections import deque
from dataclasses import replace
from fashion_youyu_effects import JOIN,LEAVE,SOLO,KAITIAN,FOLLOW_LEAVES,AREA_SKILLS,DelayedChild,skill_row,capture,quote,area_targets,quote_area
from fashion_youyu_effects import DIRECTIONAL_PREVIEWS,INSTANT_AREA_SKILLS,PREVIEW_AREA_SKILLS,hammer_targets,dual_idle_distance
from fashion_youyu_effects import quote_held_phase,quote_held_cancel
from fashion_shangwan import TRAIN_JOIN,TRAIN_LEAVE,TRAIN_BOARD,TRAIN_POSE
from fashion_follow_variants import FISH, RABBIT
from fashion_target_transforms import TRANSFORMS
from fashion_peach_skills import ANIMAL_BUFF_ROOTS
from fashion_youyu_peers import FRESH_SECONDS,INVITATION_SKILLS,PLAYER_TARGET_SKILLS,PAIRED_RELEASES,LAIYI,Packet as PeerPacket,View
from fashion_youyu_peers import ActorCast
from fashion_hufang import ROOT as HUFANG
import fashion_buxiu as buxiu
from fashion_splash import CHILDREN as SPLASH_ROOTS, ROOT_BY_CHILD as SPLASH_ACTIONS
import fashion_hammer as hammer
from fashion_lieai import ROOT as LIEAI,HIT as LIEAI_HIT,MISS as LIEAI_MISS,BIAOYIXIA,BIAO_HIT,LINGRUN
from fashion_sword_duet import ROOT as SWORD,target_point
from fashion_placement_bridge import TARGET_SKILLS
from native_raid_team import TeamRejected
import fashion_youyu_protocol as duet_wire
from fashion_youyu_protocol import cast as encode_cast
from fashion_youyu_transaction import Transactions
from native_career_image_transfer import blocked as image_blocked
from native_entry_skills import FALLBACK_HOLD,duration
from native_skill_cooldowns import binding as cd_binding,build_skill_cooldown
from cooldown_protocol import CooldownRow,build_cooldown_instance
from skill_protocol import build_cast_visual_probe,decode_cast_request
from skill_support import build_cast_failure
from world_mob_combat import request_target
from fashion_youyu_delivery import Delivery
import fashion_holding_hands as hands
import fashion_paired_flight as paired_flight
import fashion_sheyue_flight as cannon_flight
from fashion_sheyue import BarrelCue
import fashion_carry as carry
import fashion_shuangfei as shuangfei
import fashion_follow_motion as follow_motion
import fashion_dual_idle as dual_idle

CAST_SKILLS=PLAYER_TARGET_SKILLS|AREA_SKILLS|PAIRED_RELEASES.keys()|FOLLOW_LEAVES
TONGXIN_ACHIEVEMENT_ACTIONS=frozenset((carry.ROOT,duet_wire.YONGHUAI,duet_wire.HUANJIAN,
    duet_wire.ZHUOXIN,duet_wire.XINTIAN))
NATIVE_COOLDOWNS={JOIN:3000,LEAVE:3000,LAIYI:30000,SWORD:40000,duet_wire.YAOYAN:40000,
    RABBIT.join:3000,RABBIT.leave:3000,
    duet_wire.SONG:50000,duet_wire.FARSHORE:50000,duet_wire.QIANYUAN:10000,
    duet_wire.XINYI:20000,duet_wire.ZHUOXIN:20000,duet_wire.XINTIAN:20000,duet_wire.WANYUE:100000,HUFANG:30000,LIEAI:10000,
    duet_wire.WANGFANHUA:50000,duet_wire.FENGXIE:60000,
    duet_wire.YESHANGHAI:100000,
    duet_wire.JIAOYOU:100000,
    duet_wire.LONGQI:100000,duet_wire.KOUSHU:100000,duet_wire.CHAOYI:40000,duet_wire.LINGZE:40000,duet_wire.KUIJU:40000,
    BIAOYIXIA:8000,KAITIAN:15000,hands.ROOT:0,hands.RELEASE:0,carry.ROOT:0,carry.RELEASE:0,duet_wire.CLOCK_FLOWER:60000,
    LINGRUN:10000,buxiu.ROOT:45000,buxiu.SPREAD:5000,
    **dict.fromkeys(SPLASH_ROOTS,8000),**dict.fromkeys(SPLASH_ACTIONS,0),
    hammer.ROOT:10000,**dict.fromkeys(hammer.CHILDREN,1000),
    duet_wire.SNOW:10000,shuangfei.ROOT:30000,duet_wire.HUANJIAN:10000,duet_wire.YONGHUAI:10000,
    TRAIN_JOIN:1000,TRAIN_LEAVE:1000,duet_wire.FISH_DUET:50000,duet_wire.XIANGSI_TRANSFER:5000,
    duet_wire.FLOWERS:60000,**dict.fromkeys(TRANSFORMS,90000),**dict.fromkeys(dual_idle.SKILLS,dual_idle.COOLDOWN_MS)}


def _host_active(host,scope):
    from fashion_private_scene import contains
    return host.active()or contains(host,scope)


class Casts:
    def __init__(self,peers):
        self.transactions=Transactions(peers);self.frames={};self.delivery=Delivery(peers);self.snapshots={}

    def owner(self,lease,entry,context,*,host):
        from native_gameplay import Skills
        if type(host.c.active[0])is not Skills:raise ValueError('Youyu cast requires actual Skills lifecycle owner')
        return Owner(self,lease,entry,context,host)

    def bind_session(self,c):
        """Use the existing ready role, RaidTeam lease and original snapshot owner."""
        from native_raid_team import RaidTeam
        current=c.fashion_youyu
        with self.transactions.registry.lock:
            host=None
            if(c.connection is not None and c.role is not None and c.scene_ready
               and len(c.active)>=3 and type(c.team)is RaidTeam):
                if c.team.registry is not self.transactions.registry:
                    raise ValueError('Youyu session and RaidTeam registries differ')
                scope=(c.role['actor_id'],c.npcs.map_id,c.npcs.scene,c.instance_id)
                if c.dungeon is not None and _host_active(c.dungeon,scope):host=c.dungeon
                elif c.world_mobs is not None and c.world_mobs.active():host=c.world_mobs
            if host is None:
                if current is not None:c._close_youyu('session_unavailable')
                return None
            entry=c.active[0].entry_skills
            scope=(entry.actor,c.npcs.map_id,c.npcs.scene,c.instance_id)
            if current is not None:
                if current.manager is not self:raise ValueError('Youyu session manager changed')
                if(current.entry is entry and current.host is host and current.tx.lease is c.team.lease
                   and current.session_scope==scope and not current.closed):return current
                c._close_youyu('session_replaced')
            c.team._publish()
            if host is c.world_mobs:
                from native_entry_world import snapshot
            else:
                from native_entry_runtime import _snapshot as snapshot
            def context():
                value=snapshot(host,dict(spell=SOLO,flow=0,target=0,observe_only=True))
                if 'equipment' not in value:
                    from native_common_skills import equipment_snapshot
                    value['equipment']=equipment_snapshot(host.store.state,now=host.store.wall_clock())
                return value
            owner=self.owner(c.team.lease,entry,context,host=host)
            owner.session_scope=scope;c.fashion_youyu=owner
            entry.emit('fashion_youyu_session_bound',actor=entry.actor,scope=scope)
            return owner


class Owner:
    def __init__(self,manager,lease,entry,context,host):
        self.manager=manager;self.entry=entry;self.host=host;self.root=None;self.current=None;self.publication=None
        self.tx=manager.transactions.owner(lease,entry,context,commit=self._charge,speed_owner=host)
        self._reply_iterator=None;self._reply_packets=deque();self._reply_call=0;self._known_phases=deque(maxlen=256)
        self.closed=False
        self._deferred_cast=None;self._deferred_until=None;self._deferred_approval=None
        self._deferred_hand=None
        self._deferred_cancel_peer=None
        self.delayed_child=None
        self.child_placement=None
        self.shuangfei_recovery=None
        self.held_cast=None
        self.held_retry_target=None
        self.target_placement=None
        self.peer_publication_error=None
        self._cleanup=None
        self.follow_state=None

    @property
    def blocked(self):
        with self.tx.manager.registry.lock:
            return self.tx.blocked or self.manager.delivery.blocked(self)

    def run_gameplay(self,callback,*args,**kwargs):
        with self.tx.manager.registry.lock:
            if self.manager.delivery.blocked(self):raise ValueError('Youyu committed feedback pending')
            self.tx._begin_gameplay()
        try:return callback(*args,**kwargs)
        finally:
            with self.tx.manager.registry.lock:
                try:self._refresh_delivery()
                finally:self.tx._end_gameplay()

    def run_steps(self,iterator):
        """逐next加gate；暂停时保留传入iterator，调用方下一轮复用它。"""
        while True:
            with self.tx.manager.registry.lock:
                if self.blocked:return
                self.tx._begin_gameplay()
            try:
                try:packet=self.run_gameplay(next,iterator)
                except StopIteration:return
            finally:
                with self.tx.manager.registry.lock:self.tx._end_gameplay()
            yield packet

    def _refresh_delivery(self):
        if self.publication is not None:
            self.manager.delivery.source_current(self.publication,self)

    def delivery_replies(self):
        with self.tx.manager.registry.lock:
            self.tx._own();self._refresh_delivery()
            return self.manager.delivery.poll(self)

    def send_owned_response(self,connection,packet):
        from fashion_youyu_group_cleanup import Packet as CleanupPacket
        if type(packet)is CleanupPacket:
            from fashion_youyu_effects import _profile_hash_cached
            from native_local_server import wire
            if packet.owner is not self or self.closed:return True
            with self.tx.manager.registry.lock:
                peer=self.tx._own();e=self.entry
                if connection is not peer.connection:raise ValueError('Youyu cleanup response connection changed')
                row=self.tx.manager.groups.retirements.get(packet.group)
                if(packet.sent or row is None or row.group.version!=packet.version
                   or self.tx.lease.token not in row.remaining
                   or packet.binding!=(id(e),e.scope,e.generation,e.cancellation_serial,_profile_hash_cached(e.profile))
                   or not self._reply_packets or self._reply_packets[0]is not packet):return True
                connection.sendall(wire(packet));packet.sent=True
                return True
        if type(packet)is PeerPacket:
            self.tx.manager.peers.send(self.tx.lease,connection,packet.frame)
            return True
        if type(packet)is follow_motion.Packet:
            from native_local_server import wire
            if packet.owner is not self or self.closed:return True
            with self.tx.manager.registry.lock:
                peer=self.tx._own()
                if connection is not peer.connection:raise ValueError('Follow response connection changed')
                if(self.follow_state is packet.before and (packet.group is None or self._follow_mode()==packet.mode)
                   and self.tx.manager.groups.current(self.tx.lease)is packet.group):
                    connection.sendall(wire(packet))
                    self.follow_state=packet.after
                return True
        return self.manager.delivery.send(self,connection,packet)

    def _reply_busy(self):
        tokens=self.tx.manager.reply_busy;token=self.tx.lease.token
        if not self.closed and(self._reply_iterator is not None or self._reply_packets or self._reply_call):tokens.add(token)
        else:tokens.discard(token)

    @property
    def can_dispatch(self):
        return(not self.closed and not self.blocked and self._deferred_cast is None
            and self._reply_iterator is None and not self._reply_packets)

    def dispatch(self,callback,*args):
        from fashion_youyu_effects import _rows
        with self.tx.manager.registry.lock:
            self.tx._own()
            if not self.can_dispatch:raise ValueError('Youyu ordinary reply batch still pending')
            before=self.entry.state
            self._reply_call+=1;self._reply_busy()
        try:
            packets=self.run_gameplay(callback,*args)
            with self.tx.manager.registry.lock:
                if not self.closed:
                    self._reply_packets.extend(packets or())
                    after=self.entry.state
                    if after is not before:
                        actor=self.entry.actor
                        previous,current=_rows(before or {},actor),_rows(after or {},actor)
                        if any(previous.get(str(buff))!=current.get(str(buff)) for buff in ANIMAL_BUFF_ROOTS):
                            self.publish_current()
            return packets
        finally:
            with self.tx.manager.registry.lock:
                self._reply_call-=1;self._reply_busy()

    def _ordinary_step(self,factory):
        if self._reply_iterator is None:self._reply_iterator=iter(factory())
        return next(self._reply_iterator)

    def ordinary_replies(self,factory):
        while True:
            with self.tx.manager.registry.lock:
                self.tx._own()
                if self.closed or self.blocked or self._reply_packets:return
                self._reply_call+=1;self._reply_busy()
            try:
                try:packet=self.run_gameplay(self._ordinary_step,factory)
                except StopIteration:
                    with self.tx.manager.registry.lock:
                        self._reply_iterator=None
                        if not self.closed:self.publish_current()
                    return
                with self.tx.manager.registry.lock:
                    if not self.closed:self._reply_packets.append(packet)
            finally:
                with self.tx.manager.registry.lock:
                    self._reply_call-=1;self._reply_busy()
            yield packet

    def response_sent(self,connection,packet):
        from fashion_fish_views import FishCue
        from fashion_couch_views import CouchCue
        with self.tx.manager.registry.lock:
            peer=self.tx._own()
            if connection is not peer.connection:raise ValueError('Youyu ordinary response connection changed')
            if self._reply_packets and self._reply_packets[0]is packet:
                self._reply_packets.popleft();self._reply_busy()
                self.tx.manager.registry.wenxin_invites.owner_response_sent(self.tx.lease, packet)
                if self._cleanup is not None and self._cleanup[1]is packet:
                    self.tx.manager.groups.cleaned(self.tx.lease,self._cleanup[0]);self._cleanup=None
                if (type(packet) is ActorCast and packet.entry is self.entry
                        and packet.scope == self.entry.scope
                        and packet.cancellation == self.entry.cancellation_serial
                        and (packet.current is None or packet.current()) and self.publish_current()):
                    self.tx.manager.peers.actor_cast(self.tx.lease, packet.scope, packet.visual,
                                                     current=packet.current, pose=packet.pose)
                elif type(packet) is BarrelCue:
                    self.tx.manager.registry.cannon_views.publish_barrel(self.tx.lease, self.entry, packet)
                elif type(packet) is FishCue:
                    if self.publish_current():
                        self.tx.manager.registry.fish_views.publish_action(self.tx.lease,self.entry,packet)
                elif type(packet) is CouchCue:
                    if self.publish_current():
                        self.tx.manager.registry.couch_views.publish_action(self.tx.lease,self.entry,packet)

    def cleanup_replies(self):
        from fashion_youyu_group_cleanup import quote,apply,Packet
        with self.tx.manager.registry.lock:
            if self._cleanup is not None:
                return [p for p in self._reply_packets if type(p)is Packet and not p.sent]
            groups=self.tx.manager.groups
            for group,reason,member in groups.cleanup(self.tx.lease):
                row=groups.retirements[group.token]
                publication=self.publication;pending=self.entry.pending
                keys={(self.entry.actor,b.id,b.serial)for b in member.buffs}
                if(self.can_dispatch and not self._reply_call and publication is not None
                   and publication.source is self.tx.lease and keys.intersection(publication.buffs)
                   and pending is not None and pending['plan']['spell']==group.join
                   and pending['plan']['scope']==member.scope):
                    # Another recipient may already have retired/pruned this
                    # shared publication. Cancel only this source's old JOIN.
                    self.manager.delivery.retire(publication)
                    self.entry.cancel('youyu_group_retired');self.current=None;self.publication=None
                result=quote(self,group,reason,member,row.departed)
                if result.reason=='native_default_retirement_required':
                    for token in result.publications:
                        publication=self.manager.delivery.publications[token]
                        self.manager.delivery.retire(publication)
                        if self.publication is publication:
                            if(self.entry.pending and self.entry.pending['plan']['spell']==group.join
                               and self.entry.pending['plan']['scope']==member.scope):
                                self.entry.cancel('youyu_group_retired')
                            self.current=None;self.publication=None
                    result=quote(self,group,reason,member,row.departed)
                if result.status in('stale','noop'):
                    groups.cleaned(self.tx.lease,group.token);continue
                if result.status!='ready':continue
                packets=[Packet(raw,self,group)for raw in result.draft.packets]
                result=apply(self,result.draft)
                if result.status!='applied':continue
                self._reply_packets.extend(packets);self._reply_busy()
                self._cleanup=(group.token,packets[-1])
                self.publish_current()
                return packets
            return []

    def publish(self,view,*,context=None,battlefield=None):
        with self.tx.manager.registry.lock:
            self.tx._own()
            if self.blocked:raise ValueError('Youyu owner cannot publish tentative state')
            self.tx.manager.peers.publish(self.tx.lease,view)
            snapshot=capture(self.tx.manager.peers,self.tx.lease,self.entry,self.tx.context()if context is None else context,
                             battlefield=battlefield)
            self.manager.snapshots[self.tx.lease.token]=snapshot
            return snapshot

    def publish_current(self):
        from native_air_fact import bc_move
        from native_career_speed_owner import _baseline,decode,encode,KEY,FIELDS
        from native_career_mechanic_state import profile_fingerprint
        from role_fashion_projection import project_role_fashion
        from fashion_youyu_effects import _view_buffs,permissions,_profile_hash_cached
        from fashion_idle_slots import SAVE_KEY as IDLE_SLOTS
        with self.tx.manager.registry.lock:
            self.tx._own()
            dead=self.host.store.state.powers[0][0]<=0
            peers=self.tx.manager.peers
            if dead:peers.dead_participants.add(self.tx.lease.token)
            if self.blocked:return False
            if dead:self.tx.manager.retire_group(self.tx.lease,'dead')
            try:context=self.tx.context()
            except (ValueError,OSError)as error:
                self.manager.snapshots.pop(self.tx.lease.token,None)
                self.tx.manager.peers.publish(self.tx.lease,None)
                if self.peer_publication_error!=str(error):
                    self.entry.emit('fashion_youyu_peer_sample_unavailable',actor=self.entry.actor,reason=str(error))
                self.peer_publication_error=str(error)
                return False
            direction=context.get('original_native_facing_radians')
            if type(direction)not in(int,float)or not math.isfinite(direction):
                self.manager.snapshots.pop(self.tx.lease.token,None)
                self.tx.manager.peers.publish(self.tx.lease,None)
                self.peer_publication_error='actual native facing unavailable'
                return False
            e=self.entry;h=self.host;scope=tuple(context['scope']);state=e.fresh_state(scope)
            buffs=_view_buffs(state,e.actor);groups=self.tx.manager.groups
            if groups.current(self.tx.lease)is not None and groups.changed(self.tx.lease,id(e),scope,_profile_hash_cached(e.profile),buffs):
                self.tx.manager.retire_group(self.tx.lease,'owner_pose_changed')
            baseline=_baseline(h,e,scope);speed=decode(baseline);marker=state.get('status',{}).get(KEY)
            effective=(speed['walk'],speed['back'])
            if marker is not None:
                if(tuple(marker['scope'])!=scope or marker['baseline']!=baseline.hex()
                   or marker['profile']!=profile_fingerprint(e.profile)):
                    raise ValueError('Youyu publication speed projection retired')
                effective=tuple(marker['effective'])
            packet=encode(baseline,e.actor,*effective);speed=decode(packet)
            peer_scope = scope
            battlefield = None
            if h is h.c.world_mobs:
                instance = h.store.state.travel['instance']
                if instance is not None:
                    peer_scope = (*scope[:3], instance['id'])
                    from family_xiaoye import pvp_identity
                    from family_league import pvp_identity as league_identity
                    if 'manor_match' in instance:
                        from family_manor_battle import pvp_identity as manor_identity
                        battlefield = manor_identity(h)
                    else:
                        battlefield = league_identity(h) if 'league_match' in instance else pvp_identity(h)
            native_air=context.get('original_native_is_air')
            native_motion=bc_move(context)
            air_movement=paired_flight.air_movement(state,context,e.clock())
            cannon_in_air = (native_air is not False
                             and cannon_flight.has_active_air_phase(h.c.fashion_summons, e, scope, state))
            if cannon_in_air and air_movement is None:
                air_movement=native_motion
            from wardrobe_title import actor_wire as title_actor_wire
            view=View.create(h.c.role,scope=peer_scope,generation=id(e),physical=context['position'],
                position=context['wire_position'],direction=direction,speed_info=tuple(speed[k]for k in FIELDS),
                powers=context['powers'],equipment=project_role_fashion(h.store.state,now=h.store.wall_clock())['equipment'],
                learned=permissions(e,state),buffs=buffs,speed_packet=packet,
                social=h.c.family.social_view if h.c.family is not None else None,
                idle_slots=h.store.state.skill_books.get(IDLE_SLOTS),
                title_info=title_actor_wire(h.store.state,now=h.store.wall_clock()),
                air_movement=air_movement,
                native_air=native_air,
                passenger_follow=context.get('original_native_paired_flight_link'),
                on_foot_air_movement=native_motion,
                awaiting_air_motion=cannon_in_air and air_movement is None)
            if peer_scope == scope or battlefield is not None:
                self.publish(view,context=context,battlefield=battlefield)
            else:
                # 共享位面的可见性使用传送记录中的实际编号，技能继续由世界战斗逻辑结算。
                self.tx.manager.peers.publish(self.tx.lease, view)
                self.manager.snapshots.pop(self.tx.lease.token, None)
            peers.dead_participants.discard(self.tx.lease.token)
            self.peer_publication_error=None
            return True

    def handle_request(self,mid,packet,*,placement=None,idle_target=None):
        with self.tx.manager.registry.lock:
            self.tx._own()
            if mid in duet_wire.REQUESTS:
                try:self.tx.manager.peers.request(self.tx.lease,mid,packet)
                except TeamRejected as error:
                    value=duet_wire.decode_request(mid,packet,self.entry.actor)
                    self.entry.last_result=dict(accepted=False,spell=value['skill'],reason=str(error))
                    return [duet_wire.notification(duet_wire.RESULT,value['opaque'],value['peer'],value['skill'],1)]
                return []
            if mid!=0x172:return None
            request=decode_cast_request(packet);sid=request['spell_id'];flow=request['request_flow']
            if sid in paired_flight.ENTRIES:
                return self._request_held_flight(packet, request)
            if sid == paired_flight.CANCEL:
                return self._request_held_cancel(packet, request)
            if sid in (1200031, 1200032, 1200033, 1200034, paired_flight.ORDINARY_RISE, paired_flight.ORDINARY_SLIDE):
                return [build_cast_failure(sid,flow)]
            if sid in duet_wire.CHILD_SKILLS|dual_idle.CHILDREN or sid in (LIEAI_HIT,LIEAI_MISS,BIAO_HIT):
                return [build_cast_failure(sid,flow)]
            if sid not in CAST_SKILLS:return None
            if sid==duet_wire.FLOWERS:
                try:target=request_target(request)
                except ValueError:return [build_cast_failure(sid,flow)]
                if (target>>48)&15==2:return None
                summons=self.host.c.fashion_summons
                if (summons._scope(),sid,flow) in summons.seen:return []
            if sid==TRAIN_LEAVE:
                group=self.tx.manager.groups.current(self.tx.lease)
                if group is None or group.join!=TRAIN_JOIN:
                    return [] if (sid,flow) in self.entry.seen else None
            if(sid,flow)in self.entry.seen or self.root is not None:return self.cast(packet,None)
            try:
                if(int.from_bytes(packet[16:24],'big')!=self.entry.actor or not math.isfinite(request['caster_direction'])):
                    raise ValueError('Youyu request actor/direction changed')
                if self._deferred_cast is not None:
                    return []if packet==self._deferred_cast else[build_cast_failure(sid,flow)]
                position_skill=dual_idle.ROUTERS.get(sid,sid)
                if position_skill in TARGET_SKILLS and self.target_placement is not None:
                    return []if packet==self.target_placement['packet'] else[build_cast_failure(sid,flow)]
                if self._waiting_for_replies(request):
                    approval=(self.tx.manager.peers.approval(self.tx.lease,request_target(request),skill=sid)
                              if sid in INVITATION_SKILLS else None)
                    self._deferred_cast=packet
                    self._deferred_until=approval.invite.expires if approval is not None else None
                    self._deferred_approval=approval
                    return []
                source=capture(self.tx.manager.peers,self.tx.lease,self.entry,self.tx.context())
                target=None
                if sid in dual_idle.SKILLS:
                    self._idle_ready(sid)
                    target=self._idle_target(source,sid,idle_target)
                    if self._owners_busy((target.lease,)):
                        self._deferred_cast=packet
                        return []
                elif sid in PLAYER_TARGET_SKILLS:
                    actor=request_target(request);token=self.tx.manager.registry.actors.get(actor)
                    target=self.manager.snapshots.get(token)
                    if target is None:raise ValueError('Youyu target owner snapshot not published')
                elif sid in PAIRED_RELEASES:
                    paired=PAIRED_RELEASES[sid];pose=paired.member(source.state,self.entry.actor)
                    if pose is None:raise ValueError('Original paired release is not active')
                    target=self.manager.snapshots.get(pose[paired.LINK][0])
                    if target is None:raise ValueError('Original paired release partner snapshot unavailable')
                if position_skill in TARGET_SKILLS and placement is None:
                    self._begin_target_placement(sid,position_skill,packet,source,target)
                    return []
                preview=area_targets(source,self.manager.snapshots.values(),request['caster_direction'],
                    skill=sid,entry=self.entry) if sid in PREVIEW_AREA_SKILLS else ()
                if self._owners_busy(candidate.lease for candidate in preview):
                    self._deferred_cast=packet
                    return []
                effects=quote(source,target,skill=sid,entry=self.entry,placement=placement,preview=preview,
                    direction=request['caster_direction'])
                effects=self.tx.manager.groups.exit_effects(effects,self.manager.snapshots)
                return self.cast(packet,effects)
            except (ValueError,OSError)as error:
                self.entry.last_result=dict(accepted=False,spell=sid,flow=flow,reason=str(error))
                return [build_cast_failure(sid,flow)]

    def _request_target_placement(self,skill,source,target,point):
        terrain=self.host.terrain
        if terrain is None:raise ValueError('Duet terrain observation unavailable')
        bridge=terrain.enable_fashion_placement()
        actor,map_id,scene,_=source.context['scope']
        ticket=bridge.request(scene,actor,map_id,skill,point,target_actor=target.lease.actor)
        if ticket is None:raise ValueError('Duet terrain observation unavailable')
        return bridge,ticket

    def _idle_ready(self,skill):
        if skill not in self.host.store.state.skill_books.get('dual_idle',()):
            raise ValueError('此动作尚未设置到双人待机栏')
        summons=self.host.c.fashion_summons
        now=summons.clock();actor=self.entry.actor
        if now<max(summons.cooldowns.get((actor,skill),0),summons.cooldowns.get((actor,dual_idle.GCD_GROUP),0)):
            raise ValueError('双人待机动作尚在冷却')

    def _idle_friend(self,source,target):
        if any(source.context.get(key)!=target.context.get(key) for key in ('league_pvp','manor_pvp','xiaoye_pvp')):
            return False
        combat=self.host.c.player_combat
        if combat is None:return True
        relations=combat.manager.relations
        a,b=source.lease,target.lease
        duel=relations.duels.get(relations.members.get(a.token))
        if duel is not None and duel.started=={a.token,b.token}:return False
        view,other=relations._pair_lifetime(a,b)
        return relations._free_war(a,b,view,other) is None

    def _idle_target(self,source,skill,selected):
        candidates=[]
        for target in self.manager.snapshots.values():
            if target.lease is source.lease or selected is not None and target.lease is not selected:continue
            try:
                distance=dual_idle_distance(source,target,skill)
                if self._idle_friend(source,target):candidates.append((distance,target.lease.actor,target))
            except ValueError:
                continue  # 状态刚变化的角色在下一次待机时重新选取。
        if not candidates:raise ValueError('附近没有满足并蒂条件的友方角色')
        return min(candidates,key=lambda candidate:candidate[:2])[2]

    def _begin_target_placement(self,skill,position_skill,packet,source,target):
        approval=(self.tx.manager.peers.approval(self.tx.lease,target.lease.actor,skill=skill)
                  if skill not in dual_idle.SKILLS else None)
        deadline=self.tx.manager.registry.clock()+3
        bridge,ticket=self._request_target_placement(position_skill,source,target,target_point(target.context))
        self.target_placement=dict(bridge=bridge,ticket=ticket,packet=packet,approval=approval,
            deadline=deadline,cancellation=self.entry.cancellation_serial,
            idle_target=target.lease if skill in dual_idle.SKILLS else None)

    def _resume_target_placement(self):
        job=self.target_placement
        if job is None:return []
        request=decode_cast_request(job['packet']);skill=request['spell_id'];flow=request['request_flow']
        try:
            if job['approval'] is not None:self.tx.manager.peers.validate_approval(self.tx.lease,job['approval'])
            if job['cancellation']!=self.entry.cancellation_serial:
                raise ValueError('Duet source action changed while sampling')
            if self.tx.manager.registry.clock()>=job['deadline']:
                raise ValueError('placement query timeout')
            if (self._deferred_cast is not None or self._waiting_for_replies(request)
                or job['idle_target'] is not None and self._owners_busy((job['idle_target'],))):return []
            placement=job['bridge'].take(job['ticket'])
            if placement is None:return []
            self.target_placement=None
            if not placement['known']:raise ValueError(placement['reason'])
            return self.handle_request(0x172,job['packet'],placement=placement,idle_target=job['idle_target'])
        except (ValueError,OSError)as error:
            job['bridge'].cancel(job['ticket'])
            self.target_placement=None
            self.entry.last_result=dict(accepted=False,spell=skill,flow=flow,reason=str(error))
            return [build_cast_failure(skill,flow)]

    def _waiting_for_replies(self,request):
        registry=self.tx.manager.registry;tokens=[self.tx.lease.token]
        if request['spell_id'] in (PLAYER_TARGET_SKILLS-dual_idle.SKILLS)|{paired_flight.ORDINARY_ENTRY}:
            token=registry.actors.get(request_target(request))
            if token is not None:tokens.append(token)
        elif request['spell_id'] in FOLLOW_LEAVES:
            participants=self.tx.manager.groups.leave_participants(self.tx.lease,snapshots=self.manager.snapshots)
            tokens.extend(lease.token for lease in participants if lease is not self.tx.lease)
        elif (request['spell_id']in PAIRED_RELEASES or request['spell_id']==paired_flight.HELD_ENTRY) and self.entry.state is not None:
            paired=PAIRED_RELEASES.get(request['spell_id'],hands);pose=paired.member(self.entry.state,self.entry.actor)
            if pose is not None and pose[paired.LINK][0] in registry.peers:
                tokens.append(pose[paired.LINK][0])
        elif request['spell_id']==paired_flight.CANCEL:
            binding=paired_flight.cancel_key(self.entry.state,self.entry.actor,registry.clock())
            if binding is not None and binding[1][0] in registry.peers:
                tokens.append(binding[1][0])
        return self._owners_busy(registry.peers[token].lease for token in tokens)

    def _owners_busy(self,leases):
        tx=self.tx.manager
        return any(lease.token in tx.reply_busy or lease.token in tx.ordinary_depth or lease.token in tx.reserved
            or self.manager.delivery.blocked_lease(lease)for lease in leases)

    def next_child_poll_delay(self):
        now=self.entry.clock()
        deadlines=[]
        if self.delayed_child is not None:deadlines.append(self.delayed_child.due)
        if self.shuangfei_recovery is not None:deadlines.append(self.shuangfei_recovery.cue.due)
        if self.held_cast is not None and self.entry.state is not None:
            stamp=self.entry.state['status'].get(paired_flight.CHECKPOINT)
            if stamp is not None:
                deadlines.append(stamp['due'])
                deadlines.extend(at for _,_,at in stamp['callbacks'])
        if self.publication is not None and self.publication.active and self.publication.summon_due is not None:
            deadlines.append(self.publication.summon_due)
        return min((due-now for due in deadlines if due>now),default=None)

    def _clear_delayed_child(self):
        if self.child_placement is not None:
            bridge,ticket,_=self.child_placement
            bridge.cancel(ticket)
            self.child_placement=None
        self.delayed_child=None

    def _child_target_placement(self,skill,source,target):
        point=target_point(target.context)
        if self.child_placement is not None:
            bridge,ticket,previous=self.child_placement
            if point==previous:
                placement=bridge.take(ticket)
                if placement is not None:
                    self.child_placement=None
                    if not placement['known']:raise ValueError(placement['reason'])
                return placement
            bridge.cancel(ticket)
            self.child_placement=None
        bridge,ticket=self._request_target_placement(skill,source,target,point)
        self.child_placement=(bridge,ticket,point)
        return None

    def _resume_child(self):
        child=self.delayed_child;e=self.entry
        if child is None or self.tx.active is not None or e.clock()<child.due:return
        parent=child.parent;source_lease=parent.source.lease
        try:
            if (e.clock()>=child.due+FRESH_SECONDS or (e.generation,e.cancellation_serial)!=(child.generation,child.cancellation)
                or not self._host_current(parent.source.context['scope'])):
                raise ValueError('Original delayed source action retired')
            if self._owners_busy((source_lease,)):return
            source=self.manager.snapshots.get(source_lease.token)
            if source is None:raise ValueError('Original delayed source snapshot unavailable')
            if parent.skill in hammer.ROUTES:
                targets=hammer_targets(source,self.manager.snapshots,child)
                if not targets and parent.common['child']!=hammer.MISS:
                    raise ValueError('Original hammer target no longer in range')
                if self._owners_busy(target.lease for target in targets):return
                effects=quote_area(source,targets,entry=e,continuation=child)
            elif parent.skill in AREA_SKILLS:
                targets=area_targets(source,self.manager.snapshots.values(),child.direction,skill=parent.skill,entry=e)
                if self._owners_busy(target.lease for target in targets):return
                effects=quote_area(source,targets,entry=e,continuation=child)
            else:
                target_lease=parent.target.lease
                self.tx.manager.registry._peer(target_lease)
                if self._owners_busy((target_lease,)):return
                target=self.manager.snapshots.get(target_lease.token)
                if target is None:raise ValueError('Original delayed duet target snapshot unavailable')
                placement=None
                position_skill=parent.common['child']
                if position_skill in TARGET_SKILLS:
                    placement=self._child_target_placement(position_skill,source,target)
                    if placement is None:return
                effects=quote(source,target,skill=parent.skill,entry=e,continuation=child,placement=placement)
            default=child.default;settled_root=()
            if parent.skill in hammer.ROUTES:
                branch=effects.common['branch'];default=None
                if branch==hammer.MISS:
                    default=build_cast_visual_probe(branch,e.actor,child.flow,routine=0x101,caster_direction=child.direction)
                elif child.opened_targets is None:
                    targets=tuple(side.snapshot.lease.actor for side in effects.sides[1:])
                    settled_root=(build_cast_visual_probe(branch,e.actor,child.flow,routine=0x21,
                        caster_direction=child.direction,targets=targets),)
            elif parent.skill in AREA_SKILLS and effects.common['branch'] is not None:
                targets=tuple(side.snapshot.lease.actor for side in effects.sides[1:])
                if parent.skill in SPLASH_ROOTS:
                    default=build_cast_visual_probe(parent.skill,e.actor,child.flow,routine=0x101,
                        caster_direction=child.direction,targets=targets)
                settled_root=(default,)
                default=build_cast_visual_probe(effects.common['branch'],e.actor,child.flow,routine=0x101,
                    caster_direction=child.direction,targets=targets)
            token=self.tx.start(effects)
            self.manager.frames[token]=dict(ack=None,remaining={side.snapshot.lease.token for side in effects.sides},
                effects=effects,default=default,settled_root=settled_root)
        except (ValueError,OSError)as error:
            self._clear_delayed_child()
            e.emit('fashion_delayed_cast_cancelled',spell=parent.skill,reason=str(error))

    def _resume_cast(self):
        if self._deferred_cast is None:return []
        request=decode_cast_request(self._deferred_cast)
        if self._deferred_until is not None and self.tx.manager.registry.clock()>=self._deferred_until:
            self._deferred_cast=None;self._deferred_until=None;self._deferred_approval=None
            self._deferred_hand=None
            self._deferred_cancel_peer=None
            reason=('Original paired flight cancellation peer snapshot unavailable'
                    if request['spell_id']==paired_flight.CANCEL else 'Youyu invitation expired while replies were pending')
            self.entry.last_result=dict(accepted=False,spell=request['spell_id'],flow=request['request_flow'],reason=reason)
            return [build_cast_failure(request['spell_id'],request['request_flow'])]
        if self._waiting_for_replies(request):return []
        previous_peer=self._deferred_cancel_peer
        if previous_peer is not None and self.manager.snapshots.get(previous_peer.lease.token) is previous_peer:
            return []
        if self._deferred_approval is not None:
            try:self.tx.manager.peers.validate_approval(self.tx.lease,self._deferred_approval)
            except ValueError as error:
                self._deferred_cast=None;self._deferred_until=None;self._deferred_approval=None
                self.entry.last_result=dict(accepted=False,spell=request['spell_id'],flow=request['request_flow'],reason=str(error))
                return [build_cast_failure(request['spell_id'],request['request_flow'])]
        packet=self._deferred_cast;self._deferred_cast=None;self._deferred_until=None;self._deferred_approval=None
        deferred_hand,self._deferred_hand=self._deferred_hand,None
        self._deferred_cancel_peer=None
        if deferred_hand is not None:
            e=self.entry
            if (request['spell_id'],request['request_flow']) in e.seen:return []
            if request['spell_id']==paired_flight.CANCEL:
                current=paired_flight.cancel_key(e.state,e.actor,self.tx.manager.registry.clock())
            elif request['spell_id']==paired_flight.ORDINARY_ENTRY:
                current=self._ordinary_flight_key(request)
            else:
                current=self._held_hand_key()
            if current != deferred_hand:
                e.last_result=dict(accepted=False,spell=request['spell_id'],flow=request['request_flow'],
                                   reason='Original queued paired flight instance retired')
                return [build_cast_failure(request['spell_id'],request['request_flow'])]
        if previous_peer is not None:
            return self._request_held_cancel(packet,request,retried=True)
        return self.handle_request(0x172,packet)

    def accepted(self,packets):
        from fashion_youyu_delivery import Packet
        result=[]
        for packet in packets:
            if type(packet)is not Packet and packet in self._known_phases:self.accept(packet)
            else:result.append(packet)
        return result+self.delivery_replies()

    def network_replies(self):
        with self.tx.manager.registry.lock:
            self.tx._own();published=self.publish_current();outcome=self.poll();packets=list(outcome.packets)if outcome is not None else[]
            packets.extend(self.cleanup_replies())
            packets.extend(self._retire_held_flight())
            packets.extend(self._retire_duet_buffs(published=published))
            packets.extend(self._resume_shuangfei_recovery())
            if self.can_dispatch:
                props=self.manager.delivery.prop_replies(self)
                self._reply_packets.extend(props);self._reply_busy()
                packets.extend(props)
            packets.extend(self._resume_cast())
            packets.extend(self._resume_target_placement())
            if outcome is None or outcome.status!='aborted':self._resume_child()
            packets.extend(self._resume_held_flight())
            seen={id(packet)for packet in packets}
            packets.extend(packet for packet in self.delivery_replies()if id(packet)not in seen)
            packets.extend(PeerPacket(frame)for frame in self.tx.manager.peers.poll(self.tx.lease))
            return packets

    def _follow_mode(self):
        from native_follow_mode_fact import selection

        snapshot=self.manager.snapshots.get(self.tx.lease.token)
        if snapshot is None or snapshot.entry_id!=id(self.entry):return None
        if self.tx.manager.registry.clock()-snapshot.observed_at>FRESH_SECONDS:return None
        fact=selection(snapshot.context)
        return fact[2] if fact is not None and fact[1] else None

    def follow_replies(self):
        with self.tx.manager.registry.lock:
            self.tx._own()
            if self.closed or self.blocked:return []
            group=self.tx.manager.groups.current(self.tx.lease)
            if group is None:
                if self.follow_state is None:return []
                return follow_motion.updates(self,self.follow_state,None,self.follow_state.mode,())
            mode=self._follow_mode()
            if mode is None or self.follow_state is not None and self.follow_state.mode!=mode:return []
            views=()
            if group is not None:
                try:views=tuple(self.tx.manager.peers._view(member.lease)for member in group.members)
                except TeamRejected:return []
                start=views[0]
                if any(view.generation!=member.entry or view.scope[:3]!=member.scope[:3]
                       or (view.scope[1],view.scope[3],view.physical[3])!=(start.scope[1],start.scope[3],start.physical[3])
                       or not view.alive for member,view in zip(group.members,views,strict=True)):
                    self.tx.manager.retire_group(self.tx.lease,'follow_scene_changed')
                    group=None
            return follow_motion.updates(self,self.follow_state,group,mode,views)

    def _retire_duet_buffs(self,*,published):
        from native_buff_protocol import build_buff_remove
        if not self.can_dispatch or self.entry.state is None:return []
        state=self.entry.state;actor=self.entry.actor;peers=self.tx.manager.peers
        active=state['buffs'].get(str(actor),{})
        retired=[(key,row)for key,row in active.items()
                 if ('tie_source' in row and not peers.source_active(row['tie_source']))
                 or (hands.LINK in row and self._partner_departed(row,hands))
                 or (carry.LINK in row and self._partner_departed(row,carry))
                 or (shuangfei.LINK in row and self._partner_departed(row,shuangfei))]
        pose=carry.member(state,actor);gate=active.get(str(carry.GATE))
        if (gate is not None and 'carry_pose_serial' in gate
            and (not carry.gate_matches(gate,pose) or any(row is pose for _,row in retired))):
            retired.append((str(carry.GATE),gate))
        if not retired:return []
        restore_carry_speed=any(carry.LINK in row and row['id'] in carry.CARRIERS for _,row in retired)
        if restore_carry_speed:
            if self.host.store.state.powers[0][0]<=0:
                speed_context=dict(scope=self.entry.scope)
            else:
                snapshot=self.manager.snapshots.get(self.tx.lease.token) if published else None
                if snapshot is None:return []
                speed_context=snapshot.context
        flight=shuangfei.member(state,actor)
        if flight is not None and flight.get('shuangfei_default_sent') and any(row is flight for _,row in retired):
            cue=shuangfei.cue_for(self,flight)
            if cue is not None:
                self.shuangfei_recovery=shuangfei.PendingRecovery(cue,flight[shuangfei.LINK][:2],
                    self.entry.generation,self.entry.cancellation_serial)
        packets=[build_buff_remove(actor,row['id'],row['serial'])for _,row in retired]
        if restore_carry_speed:
            state=copy.deepcopy(state);active=state['buffs'][str(actor)]
        for key,_ in retired:del active[key]
        state['version']+=1
        if restore_carry_speed:
            from fashion_speed_skills import stage
            self.entry.state=stage(self.entry,state,speed_context,packets)
        self._reply_packets.extend(packets);self._reply_busy()
        self.publish_current()
        return packets

    def _retire_held_flight(self):
        e = self.entry
        if not self.can_dispatch or e.state is None:
            return []
        stamp = e.state['status'].get(paired_flight.CHECKPOINT)
        if stamp is None:
            return []
        peers = self.tx.manager.peers
        index = 0 if stamp['participants'][0][0] == self.tx.lease.token else 1
        own = stamp['participants'][index]
        token, partner_id, scope, generation, cancellation = stamp['participants'][1-index]
        partner = self.manager.snapshots.get(token)
        leader = self.manager.snapshots.get(stamp['participants'][0][0])
        now = peers.registry.clock()
        landed = ('slide_sample' in stamp and now >= stamp['due'] and leader is not None
                  and now-leader.observed_at <= FRESH_SECONDS
                  and leader.context.get('original_native_is_air') is False
                  and leader.context['native_position_sequence'] > stamp['slide_sample'])
        retired = (own != (self.tx.lease.token, id(e), e.scope, e.generation, e.cancellation_serial)
                   or self.host.store.state.powers[0][0] <= 0 or token in peers.dead_participants
                   or not peers.source_active((token, scope))
                   or partner is not None and (partner.entry_id, partner.generation, partner.cancellation)
                   != (partner_id, generation, cancellation) or landed
                   or self._partners_out_of_view(token, now))
        if not retired:
            return []
        packets = paired_flight.clear_owned(e.state,e.actor,index)
        self.held_cast = None
        self.held_retry_target = None
        self._reply_packets.extend(packets)
        self._reply_busy()
        self.publish_current()
        return packets

    def _resume_shuangfei_recovery(self):
        job=self.shuangfei_recovery;e=self.entry;now=e.clock()
        if job is None or now<job.cue.due or not self.can_dispatch:return []
        self.shuangfei_recovery=None
        if ((e.generation,e.cancellation_serial)!=(job.generation,job.cancellation)
            or not self.tx.manager.peers.source_active(job.source)):
            return []
        try:
            if not self._host_current(job.cue.target[1]):return []
            return self.dispatch(shuangfei.execute_recovery,self) or []
        except (ValueError,OSError) as error:
            e.emit('fashion_shuangfei_recovery_rejected',reason=str(error))
            return []

    def _partners_out_of_view(self, token, now):
        peers = self.tx.manager.peers
        own = peers.views.get(self.tx.lease.token)
        other = peers.views.get(token)
        return (own is not None and other is not None
                and 0 <= now-own[1] <= FRESH_SECONDS and 0 <= now-other[1] <= FRESH_SECONDS
                and not peers._visible(own[0], other[0]))

    def _partner_departed(self,row,paired):
        peers=self.tx.manager.peers
        token,scope,generation,buff,serial=row[paired.LINK]
        if not peers.source_active((token,scope)):return True
        if paired in (hands,carry):
            if token in peers.dead_participants or self.host.store.state.powers[0][0]<=0:return True
        if paired is hands:
            now=peers.registry.clock()
            if self._partners_out_of_view(token,now):return True
            stamp=self.entry.state['status'].get(paired_flight.CHECKPOINT)
            if (stamp is not None and stamp['phase']==1 and now<=stamp['due']+FRESH_SECONDS
                and stamp['participants'][1][:3]==(token,generation,scope)
                and (str(row['id']),row['serial']) in stamp['anchors'][0]):
                committed=peers.committed_buffs.get(token)
                snapshot=self.manager.snapshots.get(token)
                other=peers.views.get(token)
                buffs=committed[1] if committed is not None else other[0].buffs if other is not None else ()
                if (snapshot is not None and snapshot.entry_id==generation
                    and any((str(b.id),b.serial) in stamp['anchors'][1] and b.until>now for b in buffs)):
                    return False
        snapshot=self.manager.snapshots.get(token)
        if snapshot is None:return False
        if snapshot.entry_id!=generation or not snapshot.context['powers'][0][0]:return True
        committed=peers.committed_buffs.get(token)
        if committed is not None and committed[0]==snapshot.view_key:
            return not any(b.id==buff and b.serial==serial for b in committed[1])
        partner=paired.member(snapshot.state,row['source'])
        return (partner is None or partner['id']!=buff or partner['serial']!=serial
                or not hands.matches(partner[paired.LINK],self.tx.lease,id(self.entry),self.entry.scope,row['id'],row['serial']))

    def _host_identity(self,scope):
        h=self.host;e=self.entry
        from fashion_private_scene import contains
        scene=h.c.npcs.scene if contains(h,scope)else h.scene
        return(not self.closed and _host_active(h,scope)and h.c.active[0].entry_skills is e and h.c.profile is e.profile
            and h.mall.actor==e.actor and h.c.role['actor_id']==e.actor
            and h.c.connection is self.tx.manager.registry._peer(self.tx.lease).connection
            and(h.c.npcs.map_id,scene)==(scope[1],scope[2]))

    def _host_current(self,scope):
        return self._host_identity(scope)and tuple(self.tx.context()['scope'])==scope

    def _ready(self,root):
        e=self.entry;h=self.host;p=root['plan'];key=root['cd']['cd_id']
        if self.manager.delivery.blocked(self):raise ValueError('Youyu committed feedback pending')
        if (image_blocked(e)or e.pending is not root['pending']or e.pending!=root['pending_value']
            or e.issued is not root['issued']or e.issued!=root['issued_value']
            or e.seen!=root['seen']):raise ValueError('Youyu previous action changed')
        if not self._host_current(p['scope']):
            raise ValueError('Youyu source owner retired')
        if p['spell'] in dual_idle.SKILLS:
            self._idle_ready(p['spell'])
            effects=root['effects']
            if not self._idle_friend(effects.source,effects.target):raise ValueError('并蒂的友方关系已改变')
        elif p['spell']==duet_wire.FLOWERS:
            summons=h.c.fashion_summons
            if summons.clock()<summons.cooldowns.get((e.actor,key),0):raise ValueError('cooldown')
        elif e.clock()<h.cooldowns.get(key,0):raise ValueError('cooldown')
        if p['spell'] in (duet_wire.FLOWERS,duet_wire.XIANGSI_TRANSFER):
            summons=h.c.fashion_summons
            if summons.clock()<summons.cooldowns.get((e.actor,0),0):
                raise ValueError('时装动作尚在公共冷却')
        summons=h.c.fashion_summons
        checked_groups=({0}if p['spell'] in dual_idle.SKILLS|{duet_wire.FLOWERS,duet_wire.XIANGSI_TRANSFER}else set())
        for group in root['cd']['groups']:
            if (group['id'] not in checked_groups and group['duration_ms']>0
                and summons.clock()<summons.cooldowns.get((e.actor,group['id']),0)):
                raise ValueError('时装动作尚在公共或共享冷却')
        if e.pending and e.pending['plan']['spell']==p['spell']and e.clock()<e.pending['next_at']:
            raise ValueError('offline_action_hold')

    def cast(self,packet,effects):
        with self.tx.manager.registry.lock:
            self.tx._own()
            req=decode_cast_request(packet);sid=req['spell_id'];flow=req['request_flow'];e=self.entry
            if(type(packet)is not bytes or int.from_bytes(packet[16:24],'big')!=e.actor
               or sid not in CAST_SKILLS or not math.isfinite(req['caster_direction'])):
                raise ValueError('Youyu typed request owner/root/direction mismatch')
            # 只在完整请求及owner校验后沿Entry原seen去重。
            if(sid,flow)in e.seen:return []
            if self.root is not None:
                return []if packet==self.root['request']else[build_cast_failure(sid,flow)]
            try:
                if effects.skill!=sid or effects.source.lease is not self.tx.lease:
                    raise ValueError('Youyu request/effects source mismatch')
                target=None
                if sid in dual_idle.SKILLS:
                    target=effects.target.lease.actor
                elif sid in PLAYER_TARGET_SKILLS:
                    target=request_target(req)
                    if effects.target is None or effects.target.lease.actor!=target:
                        raise ValueError('Youyu request/effects target mismatch')
                if sid in DIRECTIONAL_PREVIEWS and effects.common['area_direction']!=req['caster_direction']:
                    raise ValueError('Original area direction changed')
                if any(self.manager.delivery.blocked_lease(side.snapshot.lease)for side in effects.sides):
                    raise ValueError('Youyu participant committed feedback pending')
                row=skill_row(sid);cd=cd_binding(sid)
                if(row['costMP']!=0 or not row['functions']['CostExtraFunc']['null']
                   or row['subSkills']['values']or cd['cd_id']!=sid or cd['native_cd_ms']!=NATIVE_COOLDOWNS[sid]):
                    raise ValueError('Original fashion root cost/CD contract changed')
                if sid in dual_idle.SKILLS and [(item['id'],item['duration_ms']) for item in cd['groups']]!=[(0,0),(dual_idle.GCD_GROUP,dual_idle.GCD_MS)]:
                    raise ValueError('并蒂原表公共冷却已改变')
                child=effects.common['child']
                stage_row=row if child is None else skill_row(child)
                opening=None
                if sid in AREA_SKILLS:
                    direction=effects.source.context['original_native_facing_radians'] if sid in (HUFANG,KAITIAN) else req['caster_direction']
                    ack=build_cast_visual_probe(sid,e.actor,flow,routine=1,caster_direction=direction)
                    targets=tuple(side.snapshot.lease.actor for side in effects.sides[1:])
                    if sid not in INSTANT_AREA_SKILLS|{buxiu.ROOT,hammer.ROOT}:
                        opening=build_cast_visual_probe(sid,e.actor,flow,routine=0x21,caster_direction=direction,targets=targets)
                    default=build_cast_visual_probe(sid,e.actor,flow,routine=0x101,caster_direction=direction,
                        targets=targets if sid in INSTANT_AREA_SKILLS else ())
                elif sid in dual_idle.SKILLS:
                    direction=req['caster_direction']
                    ack=build_cast_visual_probe(sid,e.actor,flow,routine=1,caster_direction=direction)
                    default=build_cast_visual_probe(stage_row['id'],e.actor,flow,routine=0x101,caster_direction=direction,target=target)
                else:
                    direction=req['caster_direction']
                    ack=encode_cast(sid,e.actor,target,flow,routine=1,direction=direction)
                    default=encode_cast(stage_row['id'],e.actor,target,flow,routine=0x101,direction=direction)
                    if sid in hammer.CHILDREN:
                        opening=build_cast_visual_probe(sid,e.actor,flow,routine=0x21,caster_direction=direction,target=target)
                if effects.common['behavior_override'] is not None:
                    from skill_behavior_protocol import with_behavior
                    default=with_behavior(default,effects.common['behavior_override'])
                stage=dict(skill=stage_row['id'],row=stage_row,behavior=stage_row['behaviorID'],hold=FALLBACK_HOLD,
                    delay=0,open_routine=0x101,default_routine=0x101,strike_type=0,open=default,default=default)
                plan=dict(spell=sid,flow=flow,sequence_id=req['sequence_id'],direction=direction,
                    scope=tuple(effects.source.context['scope']),generation=e.generation+1,
                    state=None,packets=[],ack=ack,stages=[] if effects.common['child_delay'] else [stage],mode='youyu-source',
                    costs={},expected_powers=copy.deepcopy(effects.source.context['powers']),
                    literal_book_anchor=sid,common_motion_operations=[])
                root=dict(plan=plan,cd=cd,request=packet,pending=e.pending,pending_value=copy.deepcopy(e.pending),
                    issued=e.issued,issued_value=copy.deepcopy(e.issued),seen=copy.deepcopy(e.seen),
                    effects=effects,default=default,opening=opening,reply=[build_skill_cooldown(cd)] if cd['native_cd_ms'] else [])
                self._ready(root)
                self.root=root
                token=self.tx.start(effects)
                self.manager.frames[token]=dict(ack=ack,remaining={s.snapshot.lease.token for s in effects.sides},opening=opening)
                return []
            except (ValueError,OSError)as error:
                self.root=None;e.last_result=dict(accepted=False,spell=sid,flow=flow,reason=str(error))
                return [build_cast_failure(sid,flow)]

    def _charge(self,effects):
        if effects.skill == paired_flight.CANCEL:
            return
        if effects.skill in paired_flight.ENTRIES:
            costs = effects.common['costs']
            if costs:
                draft = copy.deepcopy(self.host.store.state)
                draft.powers.update(costs)
                host = self.host
                if host is host.c.world_mobs:
                    host.store._commit(draft)
                else:
                    host._commit(draft)
                host.c.active[1].bag.effect_handler.powers.update(costs)
            self.manager.frames[self.tx.active.token]['accepted_at'] = self.tx.manager.registry.clock()
            return
        child=effects.continuation
        if child is not None:
            if (child is not self.delayed_child
                or not self._host_current(child.parent.source.context['scope'])
                or (self.entry.generation,self.entry.cancellation_serial)!=(child.generation,child.cancellation)):
                raise ValueError('Original delayed cast retired')
            return
        root=self.root
        if root is None or effects is not root['effects']:raise ValueError('Youyu source cast missing')
        self._ready(root);p=root['plan'];h=self.host;scope=p['scope'];accepted_at=self.entry.clock()
        prefix=hashlib.sha256(repr((scope,p['spell'],p['flow'],p['generation'])).encode()).hexdigest()
        if effects.skill in TONGXIN_ACHIEVEMENT_ACTIONS:
            from native_purchase_store import transaction_lock
            with transaction_lock(h.store):
                draft=None;store_changed=False
                if scope[3]:
                    context=h.store.state.travel.get('instance')
                    if(context is None or context['id']!=scope[3]or context['map_id']!=scope[1]
                       or context['phase']not in('active','complete')):raise ValueError('Youyu private instance retired')
                    receipt='entry:'+prefix+':cost'
                    if receipt in context['casts']:raise ValueError('entry_cost_receipt_duplicate')
                    draft=copy.deepcopy(h.store.state)
                    draft.travel['instance']['casts']=(context['casts']+[receipt])[-256:]
                    store_changed=True
                elif h.store.state.travel.get('instance')is not None:
                    raise ValueError('Youyu public/private context mismatch')
                relation=h.store.state.social['tongxin']
                if relation is not None and relation['partner']==effects.target.lease.actor:
                    if draft is None:draft=copy.deepcopy(h.store.state)
                    previous=draft.achievements
                    from achievement_events import record
                    record(draft,411,(effects.skill,))
                    store_changed=store_changed or draft.achievements!=previous
                if store_changed:
                    h.store.assert_current_save()
                    if h is h.c.world_mobs:
                        h.store._commit(draft)
                    else:
                        h._commit(draft)
        elif scope[3]:
            context=h.store.state.travel.get('instance')
            if(context is None or context['id']!=scope[3]or context['map_id']!=scope[1]
               or context['phase']not in('active','complete')):raise ValueError('Youyu private instance retired')
            receipt='entry:'+prefix+':cost'
            if receipt in context['casts']:raise ValueError('entry_cost_receipt_duplicate')
            draft=copy.deepcopy(h.store.state)
            draft.travel['instance']['casts']=(context['casts']+[receipt])[-256:]
            h._commit(draft)
        elif h.store.state.travel.get('instance')is not None:
            raise ValueError('Youyu public/private context mismatch')
        # 接受点与原authority一致；成功I/O后不再按过期位置重判。
        cd=root['cd']
        summons=h.c.fashion_summons
        if p['spell'] in dual_idle.SKILLS|{duet_wire.FLOWERS}:
            summons.cooldowns[(self.entry.actor,cd['cd_id'])]=summons.clock()+cd['native_cd_ms']/1000
        elif cd['native_cd_ms']:
            h.cooldowns[cd['cd_id']]=(accepted_at if scope[3]else self.entry.clock())+cd['native_cd_ms']/1000
        if p['spell'] in dual_idle.SKILLS:
            summons=h.c.fashion_summons
            group=dual_idle.GCD_GROUP
            ms=dual_idle.GCD_MS
            summons.cooldowns[(self.entry.actor,group)]=summons.clock()+ms/1000
            root['reply'].append(build_cooldown_instance([CooldownRow(0,group,ms,ms)]))
        if p['spell'] in (duet_wire.FLOWERS,duet_wire.XIANGSI_TRANSFER):
            group,=cd['groups'];ms=int(group['duration_ms'])
            until=summons.clock()+ms/1000
            summons.cooldowns[(self.entry.actor,group['id'])]=until
            summons.performance_gcd=(self.entry.actor,until,ms)
            root['reply'].append(build_cooldown_instance([CooldownRow(0,group['id'],ms,ms)]))
        if p['spell'] not in dual_idle.SKILLS|{duet_wire.FLOWERS,duet_wire.XIANGSI_TRANSFER}:
            group0=[g for g in cd['groups']if g['id']==0 and g['duration_ms']>0]
            if group0:
                group,=group0;ms=int(group['duration_ms']);until=summons.clock()+ms/1000
                summons.cooldowns[(self.entry.actor,0)]=until;summons.performance_gcd=(self.entry.actor,until,ms)
                root['reply'].append(build_cooldown_instance([CooldownRow(0,0,ms,ms)]))
        root['reply'].extend(summons._install_shared_groups(self.entry.actor,cd,summons.clock()))
        root['accepted_at']=accepted_at
        root['binding']=dict(charged=True,entry_controller=id(self.entry),entry_generation=p['generation'],
            entry_scope=scope,entry_prefix=prefix)

    def _release(self,token):
        frame=self.manager.frames[token];frame['remaining'].discard(self.tx.lease.token)
        frame['remaining'].intersection_update(self.tx.manager.registry.peers)
        if not frame['remaining']:self.manager.frames.pop(token)
        return frame

    def _held_hand_key(self):
        e=self.entry
        if e.state is None:return None
        pose=hands.member(e.state,e.actor)
        mode=e.state['buffs'].get(str(e.actor),{}).get(str(paired_flight.MODE))
        if pose is None or pose['id']!=paired_flight.HELD_SOURCE or mode is None:return None
        return (e.scope,pose['serial'],pose[hands.LINK],mode['serial'])

    def _ordinary_flight_key(self, request):
        e=self.entry
        if e.state is None:return None
        mode=e.state['buffs'].get(str(e.actor),{}).get(str(paired_flight.MODE))
        if mode is None:return None
        token=self.tx.manager.registry.actors.get(request_target(request))
        target=self.manager.snapshots.get(token)
        if target is None:return None
        return e.scope,token,target.entry_id,mode['serial']

    def _request_held_flight(self, packet, request):
        root, flow = request['spell_id'], request['request_flow']
        e = self.entry
        try:
            direction = request['caster_direction']
            if int.from_bytes(packet[16:24], 'big') != e.actor or not math.isfinite(direction):
                raise ValueError('Original paired flight request owner or direction changed')
            if (root, flow) in e.seen:
                return []
            if self.held_cast is not None:
                return [] if packet == self.held_cast.request else [build_cast_failure(root, flow)]
            if self._deferred_cast is not None:
                return [] if packet == self._deferred_cast else [build_cast_failure(root, flow)]
            ordinary=root==paired_flight.ORDINARY_ENTRY
            binding = self._ordinary_flight_key(request) if ordinary else self._held_hand_key()
            if binding is None:
                raise ValueError('Original paired flight requires a current partner and enabled mode')
            if self._waiting_for_replies(request):
                self._deferred_cast = packet
                self._deferred_hand = binding
                return []
            target = self.manager.snapshots.get(binding[1] if ordinary else binding[2][0])
            if target is None:
                raise ValueError('Original paired flight passenger snapshot unavailable')
            cast = paired_flight.HeldCast(uuid4().hex, packet, flow, direction, target.lease, e.scope, root)
            self.start_held_phase(target, cast.token, 0, cast=cast)
            self.held_cast = cast
            return []
        except (ValueError,OSError) as error:
            e.last_result = dict(accepted=False, spell=root, flow=flow, reason=str(error))
            return [build_cast_failure(root,flow)]

    def _request_held_cancel(self, packet, request, *, retried=False):
        root, flow = paired_flight.CANCEL, request['request_flow']
        e = self.entry
        try:
            direction = request['caster_direction']
            if int.from_bytes(packet[16:24], 'big') != e.actor or not math.isfinite(direction):
                raise ValueError('Original paired flight cancellation owner or direction changed')
            if (root, flow) in e.seen:
                return []
            if self._deferred_cast is not None:
                return [] if packet == self._deferred_cast else [build_cast_failure(root, flow)]
            peers = self.tx.manager.peers
            binding = paired_flight.cancel_key(e.state,e.actor,peers.registry.clock())
            if binding is None:
                raise ValueError('Original paired flight cancellation requires the current passenger')
            if self._waiting_for_replies(request):
                self._deferred_cast,self._deferred_hand=packet,binding
                return []
            leader = self.manager.snapshots.get(binding[1][0])
            if leader is None:
                raise ValueError('Original linked flight leader snapshot unavailable')
            passenger = capture(peers,self.tx.lease,e,self.tx.context())
            effects = quote_held_cancel(passenger,leader,entry=e,binding=binding)
            token = self.tx.start(effects)
            self.manager.frames[token] = dict(held_cancel=effects, cancel_request=(flow,direction),
                                              cancel_retry=None if retried else (packet,binding),
                                              remaining={s.snapshot.lease.token for s in effects.sides})
            return []
        except (ValueError,OSError) as error:
            e.last_result = dict(accepted=False, spell=root, flow=flow, reason=str(error))
            return [build_cast_failure(root,flow)]

    def _resume_held_flight(self):
        cast = self.held_cast
        if cast is None or not self.can_dispatch or self._owners_busy((cast.passenger,)):
            return []
        e = self.entry
        stamp = e.state['status'].get(paired_flight.CHECKPOINT) if e.state is not None else None
        if stamp is None:
            self.held_cast = None
            self.held_retry_target = None
            return []
        now = self.tx.manager.registry.clock()
        callback = min(((at,skill) for _,skill,at in stamp['callbacks'] if now >= at),default=None)
        if callback is None and ('slide_sample' in stamp or now < stamp['due']):
            return []
        target = self.manager.snapshots.get(cast.passenger.token)
        source = self.manager.snapshots.get(self.tx.lease.token)
        due = callback[0] if callback is not None else stamp['due']
        published = all(snapshot is not None and 0<=now-snapshot.observed_at<=FRESH_SECONDS
                        for snapshot in (source,target)) and target is not self.held_retry_target
        if not published and now < due+FRESH_SECONDS:
            return []
        try:
            if not published or not self._host_current(cast.scope):
                raise ValueError('Original paired flight source or passenger retired')
            self.start_held_phase(target, cast.token, stamp['phase'], cast=cast,
                                  callback=callback[1] if callback is not None else None)
            self.held_retry_target = None
            return []
        except (ValueError,OSError) as error:
            return self._abort_held_flight(cast, str(error))

    def _abort_held_flight(self, cast, reason):
        e = self.entry
        self.held_cast = None
        self.held_retry_target = None
        if e.state is not None and paired_flight.CHECKPOINT in e.state['status']:
            e.cancel('held_flight_aborted')
        e.last_result = dict(accepted=False, spell=cast.root, flow=cast.flow, reason=reason)
        return [build_cast_failure(cast.root, cast.flow)]

    def start_held_phase(self, target, flight, phase, *, cast=None, callback=None):
        with self.tx.manager.registry.lock:
            self.tx._own()
            source = capture(self.tx.manager.peers, self.tx.lease, self.entry, self.tx.context())
            root=cast.root if cast is not None else paired_flight.HELD_ENTRY
            effects = quote_held_phase(source, target, entry=self.entry, flight=flight, phase=phase, callback=callback, root=root)
            token = self.tx.start(effects)
            self.manager.frames[token] = dict(held_phase=effects, held_cast=cast,
                                              remaining={s.snapshot.lease.token for s in effects.sides})
            return effects

    def _publish_held(self, frame, result, effects, visuals):
        publication = frame.get('publication')
        if publication is None:
            publication = self.manager.delivery.begin(result.token,effects,None,None,speed_packets=result.speeds)
            frame['publication'] = publication
            publication.retire_after_roots = bool(visuals)
        packets = self.manager.delivery.root(publication,self,(*result.packets,*visuals))
        if not publication.retire_after_roots and not frame['remaining']:
            self.manager.delivery.retire(publication)
        return replace(result,packets=packets)

    def _record_held_success(self, skill, flow):
        e=self.entry
        e.seen[(skill,flow)] = True
        while len(e.seen)>256:e.seen.popitem(last=False)
        e.last_result = dict(accepted=True, spell=skill, flow=flow)

    def poll(self):
        with self.tx.manager.registry.lock:
            result=self.tx.poll()
            if result is None or result.status=='pending':return result
            frame=self._release(result.token)
            if 'held_cancel' in frame:
                effects=frame['held_cancel']
                requester=effects.source.lease is self.tx.lease
                flow,direction=frame['cancel_request']
                if result.status=='aborted':
                    if requester:
                        retry=frame['cancel_retry']
                        if (retry is not None and result.error=='Youyu owner changed before effects commit'
                            and self._deferred_cast in (None,retry[0])):
                            self._deferred_cast,self._deferred_hand=retry
                            self._deferred_until=self.tx.manager.registry.clock()+FRESH_SECONDS
                            self._deferred_cancel_peer=effects.target
                            return result
                        self.entry.last_result=dict(accepted=False,spell=paired_flight.CANCEL,flow=flow,reason=result.error)
                        return replace(result,packets=(build_cast_failure(paired_flight.CANCEL,flow),))
                    return result
                self.held_cast=None
                self.held_retry_target=None
                if requester:self._record_held_success(paired_flight.CANCEL,flow)
                visuals=paired_flight.cancel_packets(effects,flow,direction,requester=requester)
                return self._publish_held(frame,result,effects,visuals)
            if 'held_phase' in frame:
                effects = frame['held_phase']
                cast = frame['held_cast']
                initiator = effects.source.lease is self.tx.lease
                if result.status == 'aborted':
                    if cast is not None and initiator:
                        stamp = self.entry.state['status'].get(paired_flight.CHECKPOINT)
                        if stamp is not None and (result.source_write_failed
                                                  or result.error == 'Youyu owner changed before effects commit'):
                            due = next((at for _,skill,at in stamp['callbacks'] if skill==effects.common['callback']),
                                       stamp['due'])
                            # 写盘或快照复核失败后，等待对端发布回滚后的状态再重试同一段。
                            if self.tx.manager.registry.clock() < due+FRESH_SECONDS:
                                self.held_retry_target = effects.target
                                return result
                        return replace(result, packets=tuple(self._abort_held_flight(cast, result.error)))
                    return result
                state = self.entry.state
                accepted_at = frame['accepted_at']
                stamp = state['status'][paired_flight.CHECKPOINT]
                if effects.common['callback'] is None:
                    stamp['due'] = accepted_at+effects.common['hold_ms']/1000
                    stamp['callbacks'] += tuple(
                        (effects.source.lease.actor if caster=='EventSource' else effects.target.lease.actor,
                         skill, accepted_at+delay/1000) for caster, _, skill, delay in effects.common['callbacks'])
                if initiator and effects.common['restore_ms']:
                    until = accepted_at+effects.common['restore_ms']/1000
                    state['status']['mana_restore_at'] = max(until, state['status'].get('mana_restore_at', 0))
                visuals = ()
                if cast is not None and effects.common['callback'] is None:
                    visuals=paired_flight.phase_packets(effects,cast,initiator=initiator)
                    if initiator and stamp['phase'] == 1:
                        self._record_held_success(effects.skill,cast.flow)
                return self._publish_held(frame,result,effects,visuals)
            effects=frame.get('effects')
            child=effects.continuation if effects is not None else None
            if child is not None and child.parent.source.lease is self.tx.lease:
                if result.status=='aborted':
                    if effects.skill in AREA_SKILLS:
                        # 下一轮从新发布的快照重选。事务已回滚，且原引导仍只结算一次。
                        return result
                    self._clear_delayed_child()
                    self.entry.emit('fashion_delayed_cast_cancelled',spell=child.parent.skill,reason=result.error)
                    return result
                self._clear_delayed_child()
                if (child.parent.skill==hammer.ROOT and child.opened_targets is None
                    and effects.common['branch'] in hammer.CHILDREN):
                    hold=duration(skill_row(effects.common['branch']))[1]
                    self.delayed_child=replace(child,due=self.entry.clock()+hold/1000,
                        opened_targets=tuple(side.snapshot for side in effects.sides[1:]))
                self.manager.delivery.retire(self.publication)
                default=frame['default']
                self.publication=self.manager.delivery.begin(result.token,effects,None,default,speed_packets=result.speeds)
                frame['publication']=self.publication
                packets=self.manager.delivery.root(self.publication,self,(*frame['settled_root'],*result.packets))
                if default is not None:
                    self.manager.delivery.phase(self.publication,self,default,dict(expires=self.entry.clock()+5))
                self.current=None
                return replace(result,packets=packets)
            if result.status=='aborted':
                if self.root is not None:
                    p=self.root['plan'];self.entry.last_result=dict(accepted=False,spell=p['spell'],flow=p['flow'],reason=result.error)
                    self.root=None
                    return replace(result,packets=(build_cast_failure(p['spell'],p['flow']),))
                return result
            if self.root is None:
                e=self.entry
                if e.pending:
                    pose={SOLO:str(FISH.solo_pose),RABBIT.solo:str(RABBIT.solo_pose),
                          TRAIN_BOARD:str(TRAIN_POSE)}.get(e.pending['plan']['spell'])
                    if pose is not None and pose not in e.state['buffs'].get(str(e.actor),{}):
                        e.cancel('new_entry')
                replies=result.packets if frame['ack'] is None else (*result.packets,frame['ack'])
                if child is not None:replies=(*frame['settled_root'],*replies)
                elif frame['opening'] is not None:replies=(*replies,frame['opening'])
                packets=self.manager.delivery.root(frame['publication'],self,replies)
                return replace(result,packets=packets)
            root=self.root;p=root['plan']
            # 屏障已合入本方速度；不能用原Effects覆盖最终state。
            p['state']=self.entry.state;p['packets']=list(result.packets)
            packets=self.entry.install_entry(p,root['binding'],root['reply'])
            packets=self.host.c.active[0].finish_entry(p['spell'],p['flow'],packets)
            if root['opening'] is not None:packets.append(root['opening'])
            if self.publication is not None:self.manager.delivery.retire(self.publication)
            effects=root['effects'];delay=effects.common['child_delay']
            default=None if delay else root['default']
            self.publication=self.manager.delivery.begin(result.token,effects,p['ack'],default,speed_packets=result.speeds)
            frame['publication']=self.publication
            packets=self.manager.delivery.root(self.publication,self,packets)
            self.current=(p['scope'],p['generation'],p['ack'],default)
            self._known_phases.append(p['ack'])
            self._clear_delayed_child()
            if delay:
                self.delayed_child=DelayedChild(effects,self.entry.generation,self.entry.cancellation_serial,
                    root['accepted_at']+delay/1000,root['default'],p['flow'],p['direction'],
                    (effects.target,) if effects.skill in hammer.CHILDREN else None)
            else:
                self._known_phases.append(default)
            self.root=None
            return replace(result,packets=tuple(packets))

    def accept(self,packet):
        with self.tx.manager.registry.lock:
            self.tx._own();e=self.entry
            if self.blocked or self.current is None:return False
            scope,generation,ack,default=self.current
            try:available=self._host_current(scope)
            except ValueError:
                self.current=None
                return False
            if not available:
                self.current=None
                return False
            if e.scope!=scope or e.generation!=generation or packet not in(ack,default):return False
            phase=e.authorize(packet)
            if phase is None or phase.get('done'):return False
            phase['done']=True
            if packet==default:self.manager.delivery.phase(self.publication,self,packet,phase)
            return True

    def close(self,reason='Youyu source owner disconnected'):
        with self.tx.manager.registry.lock:
            self.closed=True
            self.held_cast=None
            self.held_retry_target=None
            self._deferred_cast=None;self._deferred_until=None;self._deferred_approval=None
            self._deferred_hand=None
            self._deferred_cancel_peer=None
            self._clear_delayed_child()
            self.shuangfei_recovery=None
            if self.target_placement is not None:
                job=self.target_placement
                job['bridge'].cancel(job['ticket'])
                self.target_placement=None
            job=self.tx.active or self.tx.manager.reserved.get(self.tx.lease.token)
            self.tx.close(reason)
            if job is not None:self._release(job.token)
            self.manager.delivery.close(self)
            self.manager.snapshots.pop(self.tx.lease.token,None)
            self.tx.manager.peers.dead_participants.discard(self.tx.lease.token)
            self.tx.manager.peers.publish(self.tx.lease,None)
            self._reply_iterator=None;self._reply_packets.clear();self._reply_busy()
            self.publication=None
            self._cleanup=None
            self.root=None;self.current=None
