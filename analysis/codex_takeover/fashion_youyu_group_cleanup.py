"""退组补偿单只清本连接仍匹配的原Buff实例；不写Store或操作另一Entry。"""
from dataclasses import dataclass,replace
import copy
from fashion_youyu_effects import _profile_hash_cached
from fashion_follow_variants import POSE_ANCHORS
from native_career_speed_owner import KEY,_hash,prepare,validate,merge_state
from native_career_mechanic_state import profile_fingerprint
from native_buff_protocol import build_buff_remove
from fashion_speed_skills import YOUYU_CAUSES,sources
from fashion_temporary_skills import changes
from fashion_shangwan import TRAIN_JOIN,TRAIN_EFFECTS

_SEAL=object()


class Packet(bytes):
    def __new__(cls,raw,owner,group):
        value=super().__new__(cls,raw);e=owner.entry
        value.owner=owner;value.group=group.token;value.version=group.version;value.sent=False
        value.binding=(id(e),e.scope,e.generation,e.cancellation_serial,_profile_hash_cached(e.profile))
        return value


@dataclass(frozen=True)
class Draft:
    owner:object
    group:str
    version:int
    reason:str
    departed:str
    identity:tuple
    state:dict
    packets:tuple
    removed:tuple
    projection:object
    retirement:object
    seal:object
    signature:str


@dataclass(frozen=True)
class Outcome:
    status:str
    reason:str
    draft:Draft|None=None
    packets:tuple=()
    publications:tuple=()


def _identity(owner):
    e=owner.entry;lease=owner.tx.lease
    return(id(owner),id(lease),lease.token,lease.actor,id(e),e.scope,e.generation,
        e.cancellation_serial,e.serial,_profile_hash_cached(e.profile),id(e.state),_hash(e.state))


def _payload(draft):
    return _hash((id(draft.owner),draft.group,draft.version,draft.reason,draft.departed,
        draft.identity,draft.state,tuple(p.hex()for p in draft.packets),draft.removed,
        id(draft.projection),id(draft.retirement)))


def _lifetime(owner,member):
    e=owner.entry
    return(member.lease is owner.tx.lease and member.entry==id(e)
        and owner.tx.entry is e and member.scope==e.scope and e.actor==member.lease.actor
        and owner._host_identity(member.scope))


def _busy(owner,member):
    if owner.blocked:return Outcome('deferred','owner_feedback_or_transaction_pending')
    if(owner._reply_iterator is not None or owner._reply_packets or owner._reply_call
       or owner._deferred_cast is not None or owner.root is not None):
        return Outcome('deferred','ordinary_or_source_reply_pending')
    # Retire only after the accepted Root batch has finished. The caller owns
    # Delivery.retire and Entry.cancel; this module cannot invalidate feedback.
    keys={(owner.entry.actor,b.id,b.serial)for b in member.buffs}
    pending=tuple(p.token for p in owner.manager.delivery.publications.values()
        if p.active and keys.intersection(p.buffs))
    if pending:return Outcome('deferred','native_default_retirement_required',publications=pending)
    if owner.entry.pending is not None:return Outcome('deferred','entry_phase_pending')
    return None


def _matches(row,binding):
    return(row is not None and (binding.anchor in POSE_ANCHORS.get(binding.id,())
                               or binding.id in TRAIN_EFFECTS and binding.anchor==TRAIN_JOIN)
        and binding.packet is not None and row['id']==binding.id
        and row.get('source')==binding.source and row['serial']==binding.serial
        and row.get('native')is True and row.get('literal_book_anchor')==binding.anchor
        and row.get('literal_book_source')==binding.anchor
        and row.get('literal_native_add')==binding.packet.hex() and row['until']==binding.until)


def quote(owner,group,reason,member,departed):
    """Return ready/noop/stale/deferred; only ready contains an installable draft."""
    with owner.tx.manager.registry.lock:
        if owner.closed:return Outcome('stale','owner_closed')
        owner.tx._own()
        retirement=owner.tx.manager.groups.retirements.get(group.token)
        if(retirement is None or retirement.group is not group or retirement.reason!=reason
           or retirement.departed is not departed or owner.tx.lease.token not in retirement.remaining):
            return Outcome('stale','retirement_consumed_or_replaced')
        if member not in group.members:raise ValueError('Youyu cleanup member does not belong to retirement')
        if not _lifetime(owner,member):return Outcome('stale','member_entry_or_scope_retired')
        busy=_busy(owner,member)
        if busy is not None:return busy
        if owner.host.store.state.powers[0][0]<=0:
            context=dict(scope=member.scope)
        else:
            try:context=owner.tx.context()
            except(ValueError,OSError)as error:return Outcome('deferred','context_unavailable: '+str(error))
        if tuple(context['scope'])!=member.scope:return Outcome('stale','member_scene_retired')
        e=owner.entry;identity=_identity(owner);state=copy.deepcopy(e.state)
        rows=state.get('buffs',{}).get(str(e.actor),{});packets=[];removed=[]
        causes=state.get('status',{}).get(YOUYU_CAUSES,{})
        for binding in member.buffs:
            row=rows.get(str(binding.id))
            if not _matches(row,binding):continue
            removed.append((row['id'],row['source'],row['serial']))
            del rows[str(binding.id)]
            packets.append(build_buff_remove(e.actor,row['id'],row['serial']))
            cause=causes.get(str(row['id']))
            if cause is not None and cause['buff']==row:del causes[str(row['id'])]
        if not removed:return Outcome('noop','bound_instances_already_absent_or_replaced')
        old=(e.state or{}).get('status',{}).get(KEY)
        if old is not None and old['profile']!=profile_fingerprint(e.profile):
            return Outcome('deferred','profile_speed_retirement_required')
        packets.extend(changes(e,e.state,state));projection=None
        if(old and old.get('literal_buffs'))or sources(e,state,scope=member.scope):
            try:
                projection=prepare(owner.tx.speed_owner,e,state,context)
                if projection is None:raise ValueError('Current role cosmetic speed transaction unavailable')
                validate(projection)
            except(ValueError,OSError)as error:
                return Outcome('deferred','speed_projection_unavailable: '+str(error))
            state=merge_state(projection,state);packets.extend(projection.packets)
        draft=Draft(owner,group.token,group.version,reason,departed.token,identity,state,
            tuple(packets),tuple(removed),projection,retirement,_SEAL,'')
        return Outcome('ready','exact_own_instances',replace(draft,signature=_payload(draft)))


def apply(owner,draft):
    """Recheck the detached own draft on its owner thread; never writes Store."""
    with owner.tx.manager.registry.lock:
        if(type(draft)is not Draft or draft.seal is not _SEAL or draft.owner is not owner
           or draft.signature!=_payload(draft)):
            raise ValueError('Sealed own Youyu cleanup draft required')
        if owner.closed:return Outcome('stale','owner_closed')
        owner.tx._own()
        retirement=owner.tx.manager.groups.retirements.get(draft.group)
        if(retirement is not draft.retirement or retirement.group.version!=draft.version
           or owner.tx.lease.token not in retirement.remaining):
            return Outcome('stale','retirement_consumed_or_replaced')
        if _identity(owner)!=draft.identity:return Outcome('stale','own_state_changed_requote')
        # These fields were checked before quote. Recheck the same lifecycle
        # without depending on another member's Entry or mutable profile.
        if not owner._host_identity(owner.entry.scope):return Outcome('stale','own_host_retired')
        if owner.blocked or not owner.can_dispatch or owner._reply_call or owner.root is not None:
            return Outcome('deferred','owner_feedback_or_transaction_pending')
        if owner.entry.pending is not None:return Outcome('deferred','entry_phase_pending')
        keys={(owner.entry.actor,bid,serial)for bid,source,serial in draft.removed}
        pending=tuple(p.token for p in owner.manager.delivery.publications.values()
            if p.active and keys.intersection(p.buffs))
        if pending:return Outcome('deferred','native_default_retirement_required',publications=pending)
        if owner.host.store.state.powers[0][0]>0:
            try:context=owner.tx.context()
            except(ValueError,OSError)as error:return Outcome('deferred','context_unavailable: '+str(error))
            if tuple(context['scope'])!=owner.entry.scope:return Outcome('stale','own_scene_retired')
        if draft.projection is not None:
            try:validate(draft.projection)
            except(ValueError,OSError)as error:
                return Outcome('deferred','speed_projection_changed: '+str(error))
        owner.entry.state=copy.deepcopy(draft.state)
        return Outcome('applied','exact_own_instances',packets=draft.packets)
