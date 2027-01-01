"""有鱼已提交动作的本连接发送回执；不读另一owner的活Entry。

每个接收者先完成自己的原效果/START批次，再交付唯一DEFAULT。
已失效或已交付的封装仍由本层消费，不能退回普通socket发送。
"""
from dataclasses import dataclass,field
from fashion_youyu_effects import _profile_hash_cached
from fashion_youyu_props import AttachedProp,GroundSummon
import fashion_fish_duet as fish_duet
from fashion_target_transforms import BUFF_ROOTS, TRANSFORMS
import fashion_holding_hands as hands
import fashion_paired_flight as paired_flight
import fashion_carry as carry
import fashion_shuangfei as shuangfei
from native_raid_team import TeamRejected
from native_local_server import wire

_SEAL=object()


class Packet(bytes):
    def __new__(cls,raw,ticket):
        value=super().__new__(cls,raw);value.ticket=ticket
        return value


@dataclass
class Publication:
    token:str
    source:object
    scopes:dict
    keys:dict
    ack:bytes|None
    default:bytes|None
    buffs:dict
    pose_pair:tuple=()
    prop:AttachedProp|None=None
    prop_until:float=0.
    summon:GroundSummon|None=None
    summon_due:float|None=None
    summon_query:tuple|None=None
    active:bool=True
    retire_after_roots:bool=False
    bindings:dict=field(default_factory=dict)
    roots:dict=field(default_factory=dict)
    sent:dict=field(default_factory=dict)
    phase:dict=field(default_factory=dict)
    phase_until:float=0.
    closed:set=field(default_factory=set)


@dataclass(frozen=True)
class Ticket:
    seal:object
    publication:Publication
    recipient:object
    binding:tuple
    kind:str
    index:int
    raw:bytes


class Delivery:
    def __init__(self,peers):
        self.peers=peers;self.registry=peers.registry;self.publications={};self.props={}

    def begin(self,token,effects,ack,default,*,speed_packets=()):
        from fashion_youyu_effects import _view_buffs
        snapshots=[side.snapshot for side in effects.sides]
        publication=Publication(token,effects.source.lease,
            {s.lease.token:s.context['scope']for s in snapshots},
            {s.lease.token:s.view_key for s in snapshots},ack,default,
            {(side.snapshot.lease.actor,row.id,row.serial):row for side in effects.sides
                for row in _view_buffs(side.state,side.snapshot.lease.actor)if row.packet is not None})
        if effects.skill in (hands.ROOT,carry.ROOT):
            variants=hands.BUFFS if effects.skill==hands.ROOT else carry.POSES
            publication.pose_pair=tuple((s.lease,row) for s in snapshots
                for (actor,buff,_),row in publication.buffs.items() if actor==s.lease.actor and buff in variants)
        elif effects.skill in paired_flight.ENTRIES:
            record=effects.sides[0].state['status'][paired_flight.CHECKPOINT]
            publication.pose_pair=tuple((side.snapshot.lease,row)
                for side,anchors in zip(effects.sides,record['anchors'],strict=True)
                for row in _view_buffs(side.state,side.snapshot.lease.actor) if (str(row.id),row.serial) in anchors)
        elif effects.skill==shuangfei.ROOT:
            publication.pose_pair=tuple((side.snapshot.lease,row) for side in effects.sides
                for row in _view_buffs(side.state,side.snapshot.lease.actor) if row.id==shuangfei.BUFF)
        elif effects.skill==fish_duet.ROOT:
            publication.pose_pair=tuple((side.snapshot.lease,row) for side in effects.sides
                for row in _view_buffs(side.state,side.snapshot.lease.actor) if row.id==fish_duet.TRANSFORM)
        elif effects.skill in TRANSFORMS:
            target=effects.target.lease
            buff,_=TRANSFORMS[effects.skill]
            publication.pose_pair=tuple((target,row) for (actor,bid,_),row in publication.buffs.items()
                                        if actor==target.actor and bid==buff)
        publication.prop=effects.common.get('prop')
        if publication.prop is not None:
            publication.prop_until=self.registry.clock()+publication.prop.seconds
        publication.summon=effects.common.get('summon')
        if publication.summon is not None:
            publication.summon_due=self.registry.clock()+publication.summon.delay_ms/1000
        self.peers.commit_buffs(effects.sides,speed_packets=speed_packets)
        self.publications[token]=publication
        return publication

    def _binding(self,owner):
        e=owner.entry
        return(id(e),e.scope,e.generation,e.cancellation_serial,_profile_hash_cached(e.profile))

    def root(self,publication,owner,packets):
        lease=owner.tx.lease;token=lease.token
        if token not in publication.scopes or token in publication.roots:
            raise ValueError('Youyu root delivery already installed or wrong participant')
        binding=self._binding(owner);publication.bindings[token]=binding
        result=tuple(Packet(raw,Ticket(_SEAL,publication,lease,binding,'root',i,raw))for i,raw in enumerate(packets))
        publication.roots[token]=result;publication.sent[token]=0
        return result

    def retire(self,publication):
        publication.active=False
        self._prune(publication)

    def _prune(self,publication):
        if publication.source.token not in self.registry.peers:publication.active=False
        complete=all(token in publication.closed or token not in self.registry.peers
                     or token in publication.roots and publication.sent[token]==len(publication.roots[token])
                     for token in publication.scopes)
        if complete and publication.retire_after_roots:publication.active=False
        if publication.active:return
        if publication.summon_query is not None:
            terrain,ticket,_,_=publication.summon_query
            terrain.cancel_height(ticket)
            publication.summon_query=None
        if complete:self.publications.pop(publication.token,None)

    def blocked(self,owner):
        return self.blocked_lease(owner.tx.lease)

    def blocked_lease(self,lease):
        token=lease.token
        return any(token not in p.closed and token in p.roots and p.sent[token]<len(p.roots[token])
            for p in self.publications.values())

    def source_current(self,publication,owner):
        if not publication.active:return False
        if(owner.tx.lease is not publication.source
           or self._binding(owner)!=publication.bindings.get(publication.source.token)):
            self.retire(publication);return False
        try:available=owner._host_current(publication.scopes[publication.source.token])
        except ValueError:available=False
        if not available:self.retire(publication)
        return available

    def phase(self,publication,owner,packet,issued):
        if not self.source_current(publication,owner):return
        if packet!=publication.default or publication.phase:return
        publication.phase_until=issued['expires']
        # 接收方可能尚未消费committed outcome；它在自己的root安装后封装。
        publication.phase={token:None for token in publication.scopes}

    def _resume_summon(self,publication,owner):
        if (publication.summon_due is None or publication.prop is not None
            or publication.phase.get(publication.source.token) is not False
            or self.registry.clock()<publication.summon_due):return
        try:
            terrain=owner.host.terrain
            if publication.summon_query is None:
                if terrain is None:raise ValueError('Duet summon terrain unavailable')
                context=owner.tx.context();actor,map_id,scene,_=context['scope']
                point=publication.summon.point(context)
                sender=terrain.sender
                ticket=terrain.request(scene,actor,map_id,[point],context['wire_position'][2])
                if ticket is None:raise ValueError('Duet summon terrain unavailable')
                publication.summon_query=(terrain,ticket,sender,point)
                return
            bridge,ticket,sender,point=publication.summon_query
            if terrain is not bridge or terrain.sender is not sender:
                raise ValueError('Duet summon terrain source changed')
            answer=bridge.take(ticket)
            if answer is None:return
            publication.summon_query=None
            points=answer['points']
            if not points or not points[0]['ok']:raise ValueError('Duet summon has no confirmed ground')
            prop=publication.summon.attach(publication,point,points[0]['wire_z'])
            publication.prop=prop
            publication.prop_until=self.registry.clock()+prop.seconds
        except (ValueError,OSError)as error:
            if publication.summon_query is not None:
                bridge,ticket,_,_=publication.summon_query
                bridge.cancel_height(ticket)
                publication.summon_query=None
            publication.summon_due=None
            owner.entry.emit('fashion_duet_summon_cancelled',summon=publication.summon.template,reason=str(error))

    def _queue_summon(self,publication,owner):
        lease=owner.tx.lease;token=lease.token;prop=publication.prop
        if (publication.summon_due is None or prop is None or publication.phase.get(token) is not False
            or self.registry.clock()>=publication.prop_until or prop.spawn in publication.roots[token]):return
        try:self._committed_view(publication,lease)
        except TeamRejected:return
        # DEFAULT已送达。召唤物属于场景，接收方此时可能已切换本地动作。
        roots=publication.roots[token];binding=self._binding(owner)
        publication.roots[token]=roots+tuple(Packet(raw,Ticket(_SEAL,publication,lease,binding,'root',i,raw))
            for i,raw in enumerate(prop.packets,len(roots)))

    def poll(self,owner):
        lease=owner.tx.lease;result=[]
        for publication in tuple(self.publications.values()):
            self._prune(publication)
            token=lease.token
            if token in publication.closed:continue
            if publication.active and publication.phase and self.registry.clock()<=publication.phase_until:
                if lease is publication.source:self._resume_summon(publication,owner)
                self._queue_summon(publication,owner)
            if token in publication.roots:
                result.extend(publication.roots[token][publication.sent[token]:])
            if not publication.active:
                self._prune(publication)
                continue
            if token not in publication.phase or token not in publication.bindings:continue
            if self.registry.clock()>publication.phase_until:
                self.retire(publication);continue
            if publication.sent[token]!=len(publication.roots[token]):continue
            packet=publication.phase[token]
            if packet is False:continue
            if packet is None:
                raw=publication.default
                packet=Packet(raw,Ticket(_SEAL,publication,lease,publication.bindings[token],'default',0,raw))
                publication.phase[token]=packet
            result.append(packet)
        return result

    def _committed_view(self,publication,lease):
        peer=self.registry._peer(lease);current=self.peers.views.get(lease.token)
        if current is None:raise TeamRejected('Youyu committed peer view withdrawn')
        view,at=current
        if(not peer.ready or view.scope!=(lease.actor,peer.member['map_id'],peer.scene,peer.member.get('instance',0))
           or view.scope!=publication.scopes[lease.token]or view.key(lease)!=publication.keys[lease.token]):
            raise TeamRejected('Youyu committed peer changed role or scene')
        return view

    def _pose_pair_current(self,publication,*,root=False):
        if publication.retire_after_roots and any(token in self.peers.dead_participants
            or not self.peers.source_active((token,scope)) for token,scope in publication.scopes.items()):
            return False
        hand_view=None
        for lease,buff in publication.pose_pair:
            scope=publication.scopes[lease.token]
            if buff.until<=self.registry.clock() or not self.peers.source_active((lease.token,scope)):
                return False
            holding=buff.id in hands.BUFFS
            if (holding or buff.id in carry.POSES or publication.retire_after_roots) and lease.token in self.peers.dead_participants:
                return False
            if root and not holding and buff.id not in BUFF_ROOTS and not publication.retire_after_roots:continue
            try:view=self.peers._view(lease,fresh=not root)
            except TeamRejected:
                if not root:raise
                return False
            if not view.alive or buff not in view.buffs:
                return False
            if holding or publication.retire_after_roots:
                if hand_view is not None and not self.peers._visible(hand_view,view):return False
                hand_view=view
        return True

    def prop_replies(self,owner):
        token=owner.tx.lease.token;active=self.props.get(token)
        if active is None:return []
        now=self.registry.clock();out=[]
        for actor,(anchor,scope,until,removals) in list(active.items()):
            if now>=until or not self.peers.source_active(anchor):
                del active[actor]
                if owner._host_identity(scope):out.extend(removals)
        if not active:self.props.pop(token)
        return out

    def send(self,owner,connection,packet):
        if type(packet)is not Packet:return False
        with self.registry.lock:
            lease=owner.tx.lease;peer=self.registry._peer(lease,owner=True);ticket=packet.ticket
            if connection is not peer.connection:raise TeamRejected('Youyu delivery must use own actual socket')
            if(type(ticket)is not Ticket or ticket.seal is not _SEAL or ticket.recipient is not lease
               or bytes(packet)!=ticket.raw):raise ValueError('Youyu delivery packet binding mismatch')
            publication=ticket.publication;token=lease.token
            if(self.publications.get(publication.token)is not publication or token in publication.closed):return True
            if ticket.kind!='root'and not publication.active:return True
            if self._binding(owner)!=ticket.binding:return True
            try:
                if ticket.kind=='root':
                    if not owner._host_identity(publication.scopes[token]):return True
                    own=self._committed_view(publication,lease)
                else:
                    if not owner._host_current(publication.scopes[token]):return True
                    if not self._pose_pair_current(publication):
                        self.retire(publication)
                        return True
                    source=self.peers._view(publication.source);own,wanted=self.peers._wanted(lease)
            except ValueError:return True
            if own.key(lease)!=publication.keys[token]:return True
            if ticket.kind!='root'and(source.key(publication.source)!=publication.keys[publication.source.token]
               or not source.alive or not own.alive):return True
            if ticket.kind!='root'and lease is not publication.source:
                key=source.key(publication.source)
                if(key not in self.peers.shown.get(token,{})
                   or ticket.kind!='root'and key not in wanted):return True
            mid=int.from_bytes(ticket.raw[4:8],'big')
            root_cast=ticket.kind=='root'and mid==0x15f
            prop=publication.prop
            prop_packet=ticket.kind=='root' and prop is not None and ticket.raw in prop.packets
            if ticket.kind=='root':
                packets=publication.roots[token]
                if ticket.index!=publication.sent[token]or packets[ticket.index]is not packet:return True
                # 换场后丢弃仍在排队的双人起手、姿态和速度，放行原移除及回执。
                requires_pair=mid in (0x15f,0x161) or mid==0xda3 and not publication.retire_after_roots
                if requires_pair and not self._pose_pair_current(publication,root=True):
                    publication.sent[token]+=1
                    self.retire(publication)
                    return True
                if prop_packet and (publication.summon_due is not None and not publication.active
                                    or self.registry.clock()>=publication.prop_until or not self.peers.source_active(prop.anchor)
                                    or not self._pose_pair_current(publication,root=True)):
                    publication.sent[token]+=1;self._prune(publication)
                    return True
                if root_cast:
                    if not publication.active:
                        publication.sent[token]+=1;self._prune(publication)
                        return True
                    try:
                        source=self._committed_view(publication,publication.source)
                    except ValueError:
                        publication.sent[token]+=1;self._prune(publication)
                        return True
                    if lease is not publication.source and source.key(publication.source)not in self.peers.shown.get(token,{}):
                        publication.sent[token]+=1;self._prune(publication)
                        return True
            elif ticket.kind=='default':
                if(publication.phase.get(token)is not packet or self.registry.clock()>publication.phase_until
                   or publication.sent[token]!=len(publication.roots[token])):return True
            else:raise ValueError('Youyu delivery phase kind changed')
            # 源普通回调结束后才复核动作寿命；保留原待发凭据，已提交Buff/Speed不受阻。
            if (ticket.kind=='default'or root_cast)and publication.source.token in owner.tx.manager.ordinary_depth:
                return True
            connection.sendall(wire(packet))
            if prop_packet:
                # 只清理本连接成功看到的实体及表现。即使动作后续作废，实体仍有独立期限。
                added=prop.packets.index(ticket.raw)
                removals=(*(remove for _,remove in prop.effects[:added]),prop.leave)
                self.props.setdefault(token,{})[prop.actor]=(prop.anchor,publication.scopes[token],
                    publication.prop_until,removals)
            if ticket.kind=='root':
                keys={scope[0]:publication.keys[lease]for lease,scope in publication.scopes.items()}
                self.peers.note_root(lease,bytes(packet),keys,publication.buffs)
            if ticket.kind=='root':publication.sent[token]+=1
            else:
                publication.phase[token]=False
                for participant,buff in publication.pose_pair:
                    if participant is lease and buff.id==shuangfei.BUFF:shuangfei.mark_started(owner.entry,buff)
            self._prune(publication)
            return True

    def close(self,owner):
        lease=owner.tx.lease
        self.props.pop(lease.token,None)
        for publication in tuple(self.publications.values()):
            if lease.token in publication.scopes:publication.closed.add(lease.token)
            if lease is publication.source:self.retire(publication)
            elif lease.token in publication.scopes:
                publication.phase.pop(lease.token,None)
            self._prune(publication)
