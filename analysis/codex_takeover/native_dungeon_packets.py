"""Pure original-wire dungeon feedback; no combat, reward or save authority.

The caller commits its accepted cast/HP/death/loot transaction first. Replace
the unsent accepted 15F with append_damage_feedback's result; never send both.
Only generated event layouts audited here are accepted, unknown tags reject.
"""
import math
import struct

from native_items import response
from native_item_effects import build_power_sync as _power_sync
from npc_protocol import build_npc_leave, build_npc_turn
from skill_protocol import build_cast_visual_probe

SOURCES = {
    '15f_decoder': 0x3BEFEF0,
    'event31_decoder': 0x3BEA7C0,
    'event35_decoder': 0x3BEB030,
    'event35_consumer': 0x2CC3FA3,
    'event36_decoder': 0x3BEB220,
    'event37_decoder': 0x3BEB7A0,
    'event37_consumer': 0x2CC52C4,
    'actor_indices': (0x371A975, 0x371A99C, 0x3718A10),
    'da3_decoder': 0x3ADE570,
    'power26_decoder': 0x396BE40,
    'power3_consumer': 0x1D815C0,
    '533_decoder': 0x38F5FD0,
    '533_consumer': 0x1D14E80,
    'event13_decoder': 0x3BEE43A,
    'event13_consumer': 0x2CC6580,
    '53d_decoder': 0x3AD1530,
    '53d_position_decoder': 0x3922B50,
    '597_decoder': 0x38E8430,
    '7_decoder': 0x393EC40,
    '7_consumer': 0x1D129E0,
    '7_ground_path': 0x2F4D3E0,
    '7_stop_fallback': (0x2F4E77C,0x2F52A10,0x2F4D180),
    '53d_consumer': 0x1D19230,
    'main_player_alive': 0x1A21FE0,
}


def _int(value, low, high, field):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(field)
    return value


def _unit(actor, kind=None):
    _int(actor, 1, 2**64-1, 'unit RID')
    unit_kind = (actor >> 48) & 15
    if unit_kind not in (1, 2) or (kind is not None and unit_kind != kind):
        raise ValueError('player/ordinary NPC RID type')
    return actor


def _cast_layout(packet, *, health_events=None):
    """Strictly walk supported original event unions, preserving their bytes.

    Caster/cooperator stay indices0/1. Existing target indices never shift.
    Native decoration selector0 is the established8-byte tail. Supporting a
    new event requires an explicit schema and original-decoder test first.
    """
    if type(packet) is not bytes or len(packet) < 46:
        raise ValueError('15F length')
    if struct.unpack_from('>III', packet) != (len(packet), 0x15f, 0x15f):
        raise ValueError('15F envelope')
    _unit(int.from_bytes(packet[16:24], 'big'))
    cooperator = int.from_bytes(packet[24:32], 'big')
    if cooperator:
        _unit(cooperator)
    count = packet[32]
    if count > 64 or len(packet) < 46 + count*8:
        raise ValueError('15F target count')
    targets = list(struct.unpack_from('>'+str(count)+'Q', packet, 33))
    for actor in targets:
        _unit(actor)
    if len(set(targets)) != len(targets):
        raise ValueError('15F duplicate targets')
    count_at = 37 + count*8
    events = packet[count_at]
    off = count_at + 1
    tags = []

    def need(n):
        if off+n > len(packet)-8:
            raise ValueError('15F truncated event')

    for _ in range(events):
        need(1)
        tag = packet[off]
        tags.append(tag)
        if tag == 1:  # stStartPos: three BE24 wire coordinates; no layer byte
            need(10)
            off += 10
        elif tag == 8:  # wFlyTime: BEu16 milliseconds, descriptor+A8
            need(3)
            off += 3
        elif tag == 35:  # stEffectChangeHurtBehavior: bTargetIdx, iBehaviorID(BEi32), bStrikeType(u8)
            need(7)
            if packet[off+1] >= count+2:
                raise ValueError('15F hurt behavior target index')
            if packet[off+6] > 6:
                raise ValueError('15F hurt behavior strike override bound')
            off += 7
        elif tag == 36:  # bTargetIdx, fDirection, bForce
            need(7)
            if packet[off+1] >= count+2:
                raise ValueError('15F direction target index')
            if not math.isfinite(struct.unpack_from('>f',packet,off+2)[0]):
                raise ValueError('15F nonfinite direction')
            off += 7
        elif tag == 31:  # move target,heading,points,per-point descriptors
            need(5)
            if packet[off+1] >= count+2:
                raise ValueError('15F movement target index')
            points = packet[off+4]
            if not 2 <= points <= 17:
                raise ValueError('15F movement point count')
            need(5+10*points)
            off += 5+10*points
            for _ in range(points):
                need(2)
                mode, blocked = packet[off:off+2]
                if mode not in (0,1,2) or blocked not in (0,1):
                    raise ValueError('15F movement descriptor')
                off += 2
                if mode == 1:
                    need(2)
                    off += 2
        elif tag == 10:  # stEffectDamage; exact result, no HP amount
            need(17)
            _unit(int.from_bytes(packet[off+1:off+9], 'big'))
            off += 17
        elif tag == 13:  # stEffectKill: original target index
            need(2)
            if packet[off+1] >= count+2:
                raise ValueError('15F kill target index')
            off += 2
        elif tag == 59:  # original pre-construction behavior override
            need(5)
            if struct.unpack_from('>i',packet,off+1)[0]<=0:raise ValueError('15F behavior override bound')
            off += 5
        elif tag == 58:  # original strike type override
            need(2)
            if packet[off+1]>6:raise ValueError('15F strike override bound')
            off += 2
        elif tag == 57:  # ChangeSkillCoop, mode 1: use the original caster's puppet slot
            need(3)
            if packet[off+1]!=1 or packet[off+2]>16:raise ValueError('15F cooperator slot mode/index')
            off += 3
        elif tag == 55:  # stEffectStartExportPath
            need(6)
            if packet[off+5]not in(0,1):raise ValueError('15F ExportPath Boolean')
            off += 6
        elif tag == 37:  # targetidx,count,18B power entries
            need(3)
            if packet[off+1] >= count+2 or packet[off+2] > 15:
                raise ValueError('15F power target/count')
            size = 3 + 18*packet[off+2]
            need(size)
            if health_events is not None and packet[off+1]>=2 and packet[off+2:off+4]==b'\x01\x00':
                health_events.append(off)
            off += size
        else:
            raise ValueError(f'unsupported existing15F event {tag}')
    if off != len(packet)-8 or packet[off:off+4] != bytes(4):
        raise ValueError('15F unsupported decoration/trailing bytes')
    return targets, count_at, off, tags


def npc_damage_feedback(packet, caster):
    """Read an authorized caster's NPC health rows that the native observer can pair."""
    if (len(packet)<46 or packet[4:8]!=b'\x00\x00\x01\x5f'
            or int.from_bytes(packet[16:24],'big')!=caster):
        return []
    offsets=[]
    try:
        targets,_,_,_=_cast_layout(packet,health_events=offsets)
    except ValueError:
        # Only supported original layouts are eligible for presentation fallback.
        return []
    hits=[]
    for off in offsets:
        target=targets[packet[off+1]-2]
        amount,extra,weather,critical,current_hp=struct.unpack_from('>iiiBi',packet,off+4)
        if ((target>>48)&15==2 and amount>0 and critical<=1 and current_hp>=0
                and 0<=extra<=amount and 0<=weather<=amount-extra):
            hit=dict(target=str(target),amount=amount,current_hp=current_hp,critical=bool(critical))
            if extra or weather:hit.update(extra=extra,weather=weather)
            hits.append(hit)
    return hits


# Official TableBin.sfc (SkillBehaviorTable 0x5f880b1) generic super-armor hurt behavior:
# mElementUsage=1 (EU_DEFAULT), all sex/sizes, zero MoveBehavior/Move3DBehavior/AnimationBehavior,
# PC/HIT/bati SFX, and 1.0x immediate CDamageBehavior matching normal combat skills.
BATI_HURT_BEHAVIOR_ID = 8004


def with_hurt_behavior(packet, overrides):
    """Append native 15F tag 35 (stEffectChangeHurtBehavior) for matching target actors.

    overrides maps target actor RID -> behavior_id (strike_type=0) or (behavior_id, strike_type).
    Idempotent: skips any target index that already carries a tag 35 override.
    """
    if not overrides:
        return packet
    targets, count_at, end, tags = _cast_layout(packet)
    if not targets:
        return packet
    # Scan existing events to avoid duplicating tag 35 on the same target index.
    existing_35 = set()
    off = count_at + 1
    for tag in tags:
        if tag == 1:
            off += 10
        elif tag == 8:
            off += 3
        elif tag == 35:
            existing_35.add(packet[off + 1])
            off += 7
        elif tag == 36:
            off += 7
        elif tag == 31:
            points = packet[off + 4]
            off += 5 + 10 * points
            for _ in range(points):
                mode = packet[off]
                off += 4 if mode == 1 else 2
        elif tag == 10:
            off += 17
        elif tag == 13:
            off += 2
        elif tag == 59:
            off += 5
        elif tag == 58:
            off += 2
        elif tag == 57:
            off += 3
        elif tag == 55:
            off += 6
        elif tag == 37:
            off += 3 + 18 * packet[off + 2]
    additions = bytearray()
    added = 0
    for i, actor in enumerate(targets):
        spec = overrides.get(actor)
        idx = 2 + i
        if spec is None or idx in existing_35:
            continue
        if isinstance(spec, (tuple, list)):
            behavior_id, strike_type = int(spec[0]), int(spec[1])
        else:
            behavior_id, strike_type = int(spec), 0
        _int(behavior_id, 0, 2**31 - 1, 'hurt behavior ID')
        _int(strike_type, 0, 6, 'hurt strike type')
        additions += struct.pack('>BBiB', 35, idx, behavior_id, strike_type)
        added += 1
    if not added or len(tags) + added > 255:
        return packet
    result = response(
        0x15f,
        packet[12:count_at]
        + bytes((len(tags) + added,))
        + packet[count_at + 1:end]
        + bytes(additions)
        + packet[end:],
    )
    _cast_layout(result)
    return result


def with_cooperator_slot(packet, slot):
    """Select a registered caster slot through the original 15F mode-1 event."""
    _int(slot,0,16,'cooperator slot')
    _,count_at,end,tags=_cast_layout(packet)
    if 57 in tags or len(tags)>=255:
        raise ValueError('15F cooperator event already set or event limit')
    event=bytes((57,1,slot))
    return response(0x15f,packet[12:count_at]+bytes((len(tags)+1,))+packet[count_at+1:end]+event+packet[end:])


def _damage_feedback_layout(packet, skill_id, caster, request_flow):
    targets, count_at, end, tags = _cast_layout(packet)
    flow_at = 33 + 8*len(targets)
    for expected, actual, field in (
        (skill_id, int.from_bytes(packet[12:16],'big'), 'skill'),
        (caster, int.from_bytes(packet[16:24],'big'), 'caster'),
        (request_flow, int.from_bytes(packet[flow_at:flow_at+2],'big'), 'flow'),
    ):
        if expected is not None and (type(expected) is not int or expected != actual):
            raise ValueError('accepted15F '+field+' mismatch')
    if 37 in tags:
        raise ValueError('15F already carries HP feedback')
    if 13 in tags:
        raise ValueError('15F already carries death feedback')
    return targets, count_at, end, tags


def append_damage_feedback(packet, damages, *, skill_id=None, caster=None,
                           request_flow=None):
    """Replace an accepted15F, adding target HP/hit37 without a second cast.

    damages: (RID, positive appliedDamage, absoluteCurrentHP, critical0or1[, extra, weather]).
    Both optional parts are already included in appliedDamage.
    Preserves direction, movement, existing target list, flow, routine and
    decoration. Rejects packets already carrying HP or death feedback, so an
    existing death cannot precede HP feedback or be emitted twice.
    Optional expected identifiers bind a packet to the caller's accepted cast.
    """
    targets, count_at, end, tags = _damage_feedback_layout(packet, skill_id, caster, request_flow)
    rows = list(damages)
    if not 1 <= len(rows) <= 64 or len(tags)+len(rows) > 255:
        raise ValueError('15F damage/event count')
    original_targets = len(targets)
    all_units = [int.from_bytes(packet[16:24],'big'),
                 int.from_bytes(packet[24:32],'big')] + targets
    hit_targets = set()
    additions = bytearray()
    kill_count = 0
    for row in rows:
        actor, damage, current, critical = row[:4]
        extra, weather = row[4:] or (0, 0)
        _unit(actor)
        _int(damage, 1, 2**31-1, 'positive applied damage')
        _int(current, 0, 2**31-1, 'absolute current HP')
        _int(critical, 0, 1, 'critical flag')
        _int(extra, 0, damage, 'extra damage part')
        _int(weather, 0, damage-extra, 'weather damage part')
        if actor in hit_targets:
            raise ValueError('duplicate damage target')
        hit_targets.add(actor)
        if actor not in all_units:
            targets.append(actor)
            all_units.append(actor)
        idx = all_units.index(actor)
        additions += struct.pack('>BBBBiiiBi',37,idx,1,0,damage,extra,weather,critical,current)
        if current == 0:
            additions += bytes((13,idx))
            kill_count += 1
    if len(targets) > 64:
        raise ValueError('15F native target bound')
    if len(tags)+len(rows)+kill_count > 255:
        raise ValueError('15F damage/kill event count')
    # Move the exact original flow/routine/event block after the enlarged array.
    body = (packet[12:32]+bytes([len(targets)])+
            b''.join(struct.pack('>Q',t) for t in targets)+
            packet[33+8*original_targets:count_at]+
            bytes([len(tags)+len(rows)+kill_count])+packet[count_at+1:end]+
            additions+packet[end:])
    result = response(0x15f,body)
    _cast_layout(result)
    return result


def build_damage_feedback_packets(packet, damages, *, skill_id=None, caster=None, request_flow=None):
    """Use the accepted action once and carry overflow hits in routine0 frames."""
    rows = list(damages)
    if not rows:
        return (packet,)
    targets, _, _, tags = _damage_feedback_layout(packet, skill_id, caster, request_flow)
    if len(targets) + len(rows) <= 64 and len(tags) + 2 * len(rows) <= 255:
        return (append_damage_feedback(packet, rows),)
    if len({row[0] for row in rows}) != len(rows):
        raise ValueError('duplicate damage target')
    bound = set(targets)
    bound.update(struct.unpack_from('>QQ', packet, 16))
    targets_left = 64 - len(targets)
    events_left = 255 - len(tags)
    first = 0
    for actor, _, hp, *_ in rows[:64]:
        needs_target = actor not in bound
        events = 1 + (hp == 0)
        if targets_left < needs_target or events_left < events:
            break
        targets_left -= needs_target
        events_left -= events
        first += 1
    packets = [append_damage_feedback(packet, rows[:first]) if first else packet]
    if first < len(rows):
        skill, source = struct.unpack_from('>IQ', packet, 12)
        flow = struct.unpack_from('>H', packet, 33 + 8 * len(targets))[0]
        plain = build_cast_visual_probe(skill, source, flow, routine=0)
        packets.extend(append_damage_feedback(plain, rows[i:i+64]) for i in range(first, len(rows), 64))
    return tuple(packets)


def build_unit_powers(actor, *, hp=None, dingli=None, powers=None, reason=0):
    """DA3/type26 absolute powers. HP0 and native定力3; no inferred amounts."""
    _unit(actor)
    _int(reason,0,255,'power reason')
    values = dict(powers or {})
    for index, pair in ((0,hp),(3,dingli)):
        if pair is not None:
            if index in values:
                raise ValueError('duplicate power index')
            values[index] = pair
    for index,pair in values.items():
        _int(index,0,14,'power index')
        if not isinstance(pair,(tuple,list)) or len(pair)!=2:
            raise ValueError('current/max pair')
        current, maximum = pair
        _int(maximum,0,2**31-1,'maximum power')
        _int(current,0,maximum,'current power')
    return _power_sync(actor,values,reason)


def build_unit_dead(actor, *, timestamp):
    """533: timestamp i32 + RID. Does not award kills, remove or save unit."""
    return response(0x533,struct.pack('>iQ',
        _int(timestamp,-2**31,2**31-1,'death timestamp'),_unit(actor)))


def build_npc_attack(skill_id, npc, request_flow, *, routine, direction,
                     target, damage, current_hp, maximum_hp, critical=0):
    """One original NPC15F with direction/target37, followed by absoluteDA3.

    Caller supplies a verified loaded skill/behavior and accepted offline AI
    action. This does not schedule, select, calculate or automatically kill.
    """
    _unit(npc,2)
    _unit(target)
    _int(skill_id,1,2**32-1,'NPC loaded skill')
    _int(request_flow,0,65535,'NPC cast flow')
    _int(routine,0,65535,'NPC cast routine')
    if type(direction) not in (int,float) or not math.isfinite(direction):
        raise ValueError('explicit finite NPC direction')
    visual = build_cast_visual_probe(skill_id,npc,request_flow,routine=routine,
                                    caster_direction=direction)
    visual = append_damage_feedback(visual,[(target,damage,current_hp,critical)])
    power = build_unit_powers(target,hp=(current_hp,maximum_hp))
    return (visual,power)


def build_player_alive(actor, *, hp, mp, position):
    """53D original29B body: actor,HP,MP,native XYZ i32 +layer u8.

    Consumer1D19230 invokes MainPlayer OnAlive and direct physical setter;
    positionZ is the native physical-height input, not automatically half-Z.
    Its original terrain branch may project to ground. Eligibility remains
    caller-owned, and runtime usability is not established by codec tests.
    """
    _unit(actor,1)
    _int(hp,1,2**31-1,'revived HP')
    _int(mp,0,2**31-1,'revived MP')
    if not isinstance(position,(tuple,list)) or len(position)!=4:
        raise ValueError('explicit native XYZ/layer required')
    x,y,z,layer = position
    for v in (x,y,z):
        _int(v,-2**31,2**31-1,'revive native coordinate')
    _int(layer,0,255,'revive layer')
    return response(0x53d,struct.pack('>Q5iB',actor,hp,mp,x,y,z,layer))


def _compact_position(position):
    if not isinstance(position,(tuple,list)) or len(position)!=4:
        raise ValueError('compact XYZ/layer tuple required')
    x,y,z,layer=position
    # Original39253C0 compact coordinates are unsigned24, not signed i32.
    xyz=b''.join(_int(v,0,0xffffff,'compact coordinate').to_bytes(3,'big')
                 for v in (x,y,z))
    return xyz+bytes([_int(layer,0,127,'signed-consumer layer')])


def _npc_ground_path(actor, positions, direction, *, speed, acceleration=0,
                     behavior_param=0):
    """Original7 ordinary ground-mode0; caller owns path/AI reconstruction."""
    _unit(actor,2)
    if type(direction) not in (int,float) or not math.isfinite(direction):
        raise ValueError('finite ground-path direction')
    positions=tuple(positions)
    if not 1<=len(positions)<=20:
        raise ValueError('BC_MOVE native path count1..20')
    speed=_int(speed,0,65535,'native wSpeed')
    acceleration=_int(acceleration,-32768,32767,'native nAcceleration')
    behavior_param=_int(behavior_param,0,255,'native behavior parameter')
    # wSpeed_v,wSpeed_v_max,wGravity are0 for the chosen ground path.
    body=struct.pack('>Q4HhB',actor,speed,0,0,0,acceleration,len(positions))
    body+=b''.join(_compact_position(p) for p in positions)
    # chMode0 selects2F4D3E0; dir_sync1 requests supplied fDir.
    body+=struct.pack('>bbfB',0,1,float(direction),behavior_param)
    return response(7,body)


def build_npc_move(actor, from_position, to_position, direction, *, speed,
                   acceleration=0, behavior_param=0):
    """Original BC_MOVE7 with two compact waypoints and native ground mode0.

    This is a real walking-controller packet, not a skill animation. The
    offline chase schedule, reachable waypoints and speed policy are rebuilt
    by the caller. Native ground walking projects XY/layer through terrain;
    compactZ is preserved but is not a forced physical-height correction.
    Speed/acceleration are native fields; actual movement also uses the unit's
    established base speed and native movement/status gates. No live claim.
    """
    if from_position==to_position:
        raise ValueError('use build_npc_stop for a stationary endpoint')
    _int(speed,1,65535,'positive native move speed')
    return _npc_ground_path(actor,(from_position,to_position),direction,
        speed=speed,acceleration=acceleration,behavior_param=behavior_param)


def build_npc_walk_speed(actor, speed):
    """DA3/type11 sets the ordinary NPC's native ground-controller speed."""
    _unit(actor,2)
    _int(speed,1,65535,'positive native NPC walk speed')
    return response(0xda3,struct.pack('>QBBBHHHHB',actor,1,0,11,speed,0,0,0,0))


def build_npc_stop(actor, position, direction):
    """BC_MOVE7 one point: degenerate ground path -> native stop fallback.

    Original mode0 cannot form a segment from one point, so it projects the
    supplied endpoint through controller+280 and calls native MoveMode Stop.
    Not opcodeD, which affects only mainPlayer. Runtime result remains to test.
    """
    return _npc_ground_path(actor,(position,),direction,speed=0)


def build_same_scene_revive(actor, *, hp, mp, position, dingli=None,
                            powers=None, direction=None):
    """Committed same-scene retry feedback: DA3 powers ->53D OnAlive ->turn.

    HP/MP fields in53D are not consumed by1D19230, so separate DA3 is required.
    The owning state machine must actually reset its current boss/aggro/flow
    state before this feedback. It may separately597->58D respawn that boss
    using its original spawn record and fresh HP; this function cannot infer
    a boss identity, rewards, completion or which actors should be reset.
    """
    _unit(actor,1)
    values=dict(powers or {})
    if 0 in values or 1 in values:
        raise ValueError('HP/MP must use explicit parameters')
    if not isinstance(hp,(tuple,list)) or len(hp)!=2:
        raise ValueError('positive revived HP pair')
    _int(hp[0],1,2**31-1,'positive revived HP')
    if not isinstance(mp,(tuple,list)) or len(mp)!=2:
        raise ValueError('revived MP pair')
    values[1]=mp
    packets=[build_unit_powers(actor,hp=hp,dingli=dingli,powers=values),
             build_player_alive(actor,hp=hp[0],mp=mp[0],position=position)]
    if direction is not None:
        # Same BC_TURN schema supports player and NPC; existing NPC wrapper
        # intentionally rejects player identities, so build the exact body.
        if type(direction) not in (int,float) or not math.isfinite(direction):
            raise ValueError('finite revived direction')
        packets.append(response(0xb,struct.pack('>Qf',actor,direction)))
    return tuple(packets)


# Loot uses the existing committed Inventory transaction/create/update packets.
# No guessed ground-loot, pickup request, toast or clear/kill UI is emitted.
