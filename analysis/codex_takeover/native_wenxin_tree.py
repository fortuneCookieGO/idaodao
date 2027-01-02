"""文心研讨的原房间、席位、来访及持久修炼进度。"""
from collections import deque
from contextlib import nullcontext
from copy import deepcopy
from dataclasses import dataclass, replace
import json
import math
import struct
import uuid

import fashion_multi_interact as multi
from fusion_protocol import wuxing_added
from native_buff_protocol import build_buff_add, build_buff_remove
from native_fusion import normalize
from native_inventory_store import SCHEMA as LEGACY_SCHEMA, no_duplicate_keys
from native_items import NormalItem, build_used
from native_purchase_store import MAX_BYTES, MAX_MONEY, SCHEMA, Offer, PurchaseError, transaction_lock
from native_skill_target_point import decode as target_point
from native_system_chat import build_system_chat
from npc_protocol import NpcSpawn, build_npc_leave, build_npc_spawn
from skill_protocol import build_cast_visual_probe, decode_cast_request, request_body, response
from skill_support import build_cast_failure
from weekly_calendar_state import week_start
from wenxin_training import common, empty, nodes


@dataclass(frozen=True)
class Rule:
    kind: int
    item: int
    name: str
    npc: int
    birth: int
    eligibility: int
    pose: int
    join: int
    leave: int
    cap: int
    ink: int
    counter: str


RULES = {
    202207143: Rule(322, 33350002, '坐而论文', 201080284, 1299235, 1299241,
                    1299244, 202207144, 202207142, 1500, 33350032, 'purple'),
    202207148: Rule(323, 33350001, '墨洒千秋', 201080283, 1299234, 1299239,
                    1299242, 202207149, 202207147, 3000, 33350031, 'gold'),
}
BY_KIND = {rule.kind: (spell, rule) for spell, rule in RULES.items()}
HOST_ACTIONS = {skill: rule for rule in RULES.values() for skill in (rule.join, rule.leave)}
GUEST_ACTIONS = {202207145: (322, 2), 202207150: (323, 2), 202207151: (323, 3),
                 202207152: (323, 4), 202207153: (323, 5)}
GUEST_CAPACITY = {322: 1, 323: 4}
INVITE_MULTI = 0x7AB6
ACTOR_DATA = 0x7AB7
WEEK_LIMITS = {'purple': 2, 'gold': 2, 'gold_guest': 1}
ROOM_MS = 600_000
POLL_MS = 5000
PAGES = 33350033
HIDE_HP = 2307
ELIGIBILITY_INSTANCE = 0x60000000
POSE_INSTANCE = 0x60000001


def player(value):
    return type(value) is int and 0 < value < 2**64 and (value >> 48) & 15 == 1


def npc(value):
    return type(value) is int and 0 < value < 2**64 and (value >> 48) & 15 == 2


def natural_ms(run):
    return 900_000 if run['kind'] == 323 and 'master' in run else ROOM_MS


def insight_cap(run):
    return 1000 if run['kind'] == 323 and 'master' in run else BY_KIND[run['kind']][1].cap


def eligibility(run):
    return 1299240 if run['kind'] == 323 and 'master' in run else BY_KIND[run['kind']][1].eligibility


def validate_progress(tree):
    if type(tree) is not dict or set(tree) - {'visits', 'rooms'} != {'week', 'uses', 'run'}:
        raise ValueError('文心研讨存档字段错误')
    week = tree['week']
    if type(week) is not int or not 0 < week < 2**31 or week_start(week) != week:
        raise ValueError('文心研讨周刷新时间错误')
    uses = tree['uses']
    if (type(uses) is not dict or uses.keys() - WEEK_LIMITS.keys()
            or any(type(value) is not int or not 1 <= value <= WEEK_LIMITS[key] for key, value in uses.items())):
        raise ValueError('文心研讨周次数错误')
    for field in ('visits', 'rooms'):
        history = tree.get(field, {})
        if type(history) is not dict or any(not isinstance(key, str) or not key.isdecimal()
                                           or not npc(int(key)) or str(int(key)) != key for key in history):
            raise ValueError('文心研讨房间凭证错误')
        if field == 'visits' and any(not player(actor) for actor in history.values()):
            raise ValueError('文心研讨到访凭证错误')
        if field == 'rooms' and any(type(count) is not int or not 1 <= count <= 5 for count in history.values()):
            raise ValueError('文心研讨人数存档错误')
    run = tree['run']
    if run is None:
        return
    fields = {'host', 'kind', 'opened', 'settled', 'effort', 'gained', 'attended', 'full'}
    if type(run) is not dict or set(run) - {'master', 'room_ends', 'visitors'} != fields:
        raise ValueError('文心研讨修炼记录错误')
    if any(type(run[key]) is not int for key in ('host', 'kind', 'opened', 'settled', 'effort', 'gained')):
        raise ValueError('文心研讨修炼数据类型错误')
    if not npc(run['host']) or run['kind'] not in BY_KIND:
        raise ValueError('文心研讨房间标识错误')
    duration = natural_ms(run)
    if (not 0 < run['opened'] <= run['settled'] <= run['opened'] + duration
            or not 0 <= run['effort'] <= duration):
        raise ValueError('文心研讨持续时间错误')
    if type(run['attended']) is not bool or type(run['full']) is not bool:
        raise ValueError('文心研讨参与标记错误')
    if run['gained'] != run['effort'] * insight_cap(run) // duration:
        raise ValueError('文心研讨已领悟数量错误')
    if 'master' in run:
        if (not player(run['master']) or type(run.get('room_ends')) is not int
                or not run['opened'] < run['room_ends'] <= run['opened'] + ROOM_MS
                or 'visitors' in run or not run['attended'] or run['full']
                or tree.get('visits', {}).get(str(run['host'])) != run['master']):
            raise ValueError('文心研讨来访凭证错误')
    else:
        visitors = run.get('visitors', [])
        if ('room_ends' in run or type(visitors) is not list
                or len(visitors) > GUEST_CAPACITY[run['kind']]
                or not all(map(player, visitors)) or len(set(visitors)) != len(visitors)
                or (run['full'] and (run['kind'] != 323 or run['effort']))):
            raise ValueError('文心研讨主持记录错误')


def active_progress(training, now):
    run = training.get('tree', {}).get('run')
    return run if run is not None and now < run['opened'] + natural_ms(run) else None


def peer_progress(store, actor):
    from role_appearance_store import store_path

    path = store_path(store.path.parent, actor)
    try:
        with path.open('rb') as stream:
            data = stream.read(MAX_BYTES + 1)
    except FileNotFoundError:
        return {}
    if len(data) > MAX_BYTES:
        raise PurchaseError('文心访客存档超出长度限制')
    doc = json.loads(data, object_pairs_hook=no_duplicate_keys)
    if type(doc) is not dict or doc.get('actor_id') != actor:
        raise PurchaseError('文心访客存档角色不符')
    if doc.get('schema') == LEGACY_SCHEMA:
        return {}
    if doc.get('schema') != SCHEMA:
        raise PurchaseError('文心访客存档格式不符')
    tree = doc.get('cultivation', {}).get('fusion', {}).get('training', {}).get('tree')
    if tree is None:
        return {}
    validate_progress(tree)
    return tree


def room_attendance(store, actor, tree, run):
    host = str(run['host'])
    if 'master' in run:
        actor = run['master']
        tree = peer_progress(store, actor)
        if host in tree.get('rooms', {}):
            return tree['rooms'][host]
        run = tree.get('run')
        if run is None or str(run['host']) != host or 'master' in run:
            raise PurchaseError('暂时无法读取文心主持记录')
    return int(run['attended']) + sum(peer_progress(store, guest).get('visits', {}).get(host) == actor
                                      for guest in run.get('visitors', []))


def cumulative_training(training):
    rules = nodes()
    spent = sum(amount // rules[int(tid)]['step'] * rules[int(tid)]['cost']
                for tid, amount in training['nodes'].items())
    return training['wuxing'] + spent


class WenxinTrees:
    def __init__(self, coordinator, terrain, emit):
        self.c = coordinator
        self.terrain = terrain
        self.emit = emit
        self.pending = None
        self.room = None
        self.room_view = None
        self.guest = None
        self.visible = {}
        self.seen = deque(maxlen=32)
        self.next_poll = 0

    def scope(self):
        c = self.c
        if c.scene_ready and c.role is not None and c.npcs is not None and len(c.active) >= 3:
            return c.role['actor_id'], c.npcs.map_id, c.npcs.scene, c.instance_id
        return None

    def team(self):
        from native_raid_team import RaidTeam

        team = self.c.team
        return team if type(team) is RaidTeam and not team.detached else None

    def shared_room(self, team, scope, host, now):
        registry = team.registry
        group = registry.wenxin_rooms.get(host)
        if group is None or group['closed'] is not None or now >= group['ends']:
            return None
        guest = registry._peer(team.lease, owner=True)
        owner = registry.peers.get(group['owner'].token)
        if (owner is None or owner.connection.fileno() < 0 or not owner.ready
                or not guest.ready or owner.scene != group['scope'][2] or guest.scene != scope[2]
                or (owner.member['map_id'], owner.member.get('instance', 0)) != (scope[1], scope[3])
                or (guest.member['map_id'], guest.member.get('instance', 0)) != (scope[1], scope[3])):
            return None
        return group

    @staticmethod
    def occupancy_packets(previous, wire, actor, now):
        empty = set()
        before = set(previous.occupants()[1:]) - {0, actor} if previous is not None else empty
        after = set(wire.occupants()[1:]) - {0, actor} if wire is not None else empty
        room = wire if wire is not None else previous
        rule = BY_KIND[room.kind][1]
        def pose(player_actor):
            return 1299243 if room.kind == 323 and player_actor != room.master else rule.pose
        packets = [build_buff_remove(other, pose(other), POSE_INSTANCE) for other in sorted(before-after)]
        remaining = max(1, room.expires*1000 - now)
        packets.extend(build_buff_add(other, pose(other), room.host, POSE_INSTANCE, remaining)
                       for other in sorted(after-before))
        return packets

    def public_rooms(self, team, scope, now):
        if team is None:
            return []
        packets = []
        seen = {}
        for host in team.registry.wenxin_rooms:
            group = self.shared_room(team, scope, host, now)
            if group is None:
                continue
            wire = group['wire']
            owned = group['owner'] is team.lease
            previous = self.room_view if owned else self.visible.get(host)
            if previous is None and not owned:
                packets.extend(group['spawn'])
            if previous != wire:
                packets.extend((*self.occupancy_packets(previous, wire, scope[0], now), wire.sync()))
            if owned:
                self.room_view = wire
            else:
                seen[host] = wire
        for host in self.visible.keys() - seen.keys():
            previous = self.visible[host]
            packets.extend((*self.occupancy_packets(previous, None, scope[0], now),
                            previous.close(), build_npc_leave(host)))
        self.visible = seen
        return packets

    def sample(self, scope):
        store = self.c.active[2].store
        if store.state.powers[0][0] <= 0 or store.state.travel['pending'] is not None:
            raise PurchaseError('当前无法进行文心研讨')
        if self.c.role['level'] < 92:
            raise PurchaseError('少侠等级不足92级，无法进行文心研讨')
        sample = self.terrain.player_sample(scope[2], scope[0], scope[1]) if self.terrain else None
        battle = sample.get('native_status', {}).get('battle', {}) if sample else {}
        if battle.get('known') is not True:
            raise PurchaseError('暂时无法确认研讨位置和战斗状态')
        if battle['value']:
            raise PurchaseError('战斗中无法进行文心研讨')
        return sample

    def creation_check(self, state, rule, now):
        training = state.cultivation['fusion'].get('training', {})
        tree = training.get('tree', {})
        if tree.get('run') is not None:
            raise PurchaseError('当前文心修炼尚未结算')
        if tree.get('week') == week_start(now / 1000) and tree['uses'].get(rule.counter, 0) >= WEEK_LIMITS[rule.counter]:
            raise PurchaseError('本周已无法再使用该文心修炼道具')
        # Consume the ordinary bound-first stack from the same authoritative state.
        candidates = [item for item in state.items if type(item) is NormalItem
                      and item.template_id == rule.item and item.subtype == 0
                      and (not item.expire_time or item.expire_time > now // 1000)]
        if not candidates:
            raise PurchaseError('背包没有'+rule.name)
        return min(candidates, key=lambda item: (not bool(item.flags & 1), item.position))

    def reject(self, spell, flow, reason):
        self.emit('wenxin_tree_rejected', spell=spell, flow=flow, reason=str(reason))
        now = int(self.c.active[2].store.wall_clock())
        return [build_cast_failure(spell, flow), build_system_chat(str(reason), server_time=now)]

    def invite(self, team, scope, packet):
        body = request_body(INVITE_MULTI, packet)
        if len(body) < 14:
            raise PurchaseError('文心研讨邀请内容不完整')
        host, friends_only, count = struct.unpack_from('>QBi', body)
        team_only = body[-1]
        if friends_only > 1 or team_only > 1 or not 0 <= count <= 25 or len(body) != 14 + 12*count:
            raise PurchaseError('文心研讨邀请参数有误')
        invited = []
        for actor, asked in struct.iter_unpack('>Qi', body[13:-1]):
            if asked != 1 or not player(actor) or actor == scope[0] or actor in invited:
                raise PurchaseError('文心研讨邀请对象有误')
            invited.append(actor)
        now = int(self.c.active[2].store.wall_clock() * 1000)
        team._publish()
        registry = team.registry
        with registry.lock:
            group = self.shared_room(team, scope, host, now)
            if group is not self.room or group is None or group['owner'] is not team.lease:
                raise PurchaseError('只有研讨主持人可以发送邀请')
            wire = group['wire']
            if count > GUEST_CAPACITY[wire.kind]:
                raise PurchaseError('文心研讨邀请人数超过座位数量')
            settings = (bool(friends_only), bool(team_only), frozenset(invited))
            if group['invitation'] == settings:
                return []
            old_attendance = group['visitors']
            sender = registry._peer(team.lease, owner=True)
            notice = response(ACTOR_DATA, struct.pack('>QQiii', host, scope[0], wire.expires, wire.kind, 0))
            deliveries = []
            for actor in invited:
                peer = registry.peers.get(registry.actors.get(actor))
                if (peer is not None and peer.ready and peer.connection.fileno() >= 0
                        and actor not in old_attendance
                        and (not team_only or sender.team_id and sender.team_id == peer.team_id)):
                    deliveries.append((peer.lease, [notice]))
            registry._deliver(deliveries)
            group['invitation'] = settings
        return []

    def handle(self, mid, packet):
        if mid == INVITE_MULTI:
            scope = self.scope()
            team = self.team()
            if (scope is None or team is None or self.room is None
                    or int.from_bytes(packet[16:24], 'big') != scope[0]):
                return None
            try:
                return self.invite(team, scope, packet)
            except ValueError as error:
                now = int(self.c.active[2].store.wall_clock())
                return [build_system_chat(str(error), server_time=now)]
        if mid == multi.QUERY:
            try:
                host = multi.query_host(packet)
            except ValueError:
                return None
            group = self.room if self.room is not None and self.room['wire'].host == host else None
            scope = self.scope()
            team = self.team()
            if scope is not None and int.from_bytes(packet[16:24], 'big') == scope[0]:
                now = int(self.c.active[2].store.wall_clock() * 1000)
                if group is not None:
                    return [group['wire'].query_reply()] if group['scope'] == scope and now < group['ends'] else []
                if team is not None:
                    with team.registry.lock:
                        group = self.shared_room(team, scope, host, now)
                        if group is not None:
                            return [group['wire'].query_reply()]
            elif group is not None:
                return []
            return None
        if mid != 0x172 or len(packet) < 39:
            return None
        spell = int.from_bytes(packet[32:36], 'big')
        if spell not in RULES and spell not in HOST_ACTIONS and spell not in GUEST_ACTIONS:
            return None
        scope = self.scope()
        if scope is None or int.from_bytes(packet[16:24], 'big') != scope[0]:
            return []
        flow = int.from_bytes(packet[36:38], 'big')
        try:
            request = decode_cast_request(packet)
            if not math.isfinite(request['caster_direction']):
                raise PurchaseError('文心研讨施放方向无效')
            key = (scope[0], spell, flow, packet[8:16])
            if key in self.seen or (self.pending is not None and self.pending['key'] == key):
                return []
            if spell in HOST_ACTIONS or spell in GUEST_ACTIONS:
                team = self.team()
                with team.registry.lock if team is not None else nullcontext():
                    packets = (self.seat_guest(team, scope, spell, request) if spell in GUEST_ACTIONS
                               or self.guest is not None else self.seat(scope, spell, request))
                if packets:
                    self.seen.append(key)
                return packets
            if self.pending is not None:
                raise PurchaseError('上一笔文心研讨正在确认落点')
            rule = RULES[spell]
            point = target_point(request)
            sample = self.sample(scope)
            store = self.c.active[2].store
            now = int(store.wall_clock() * 1000)
            self.creation_check(store.state, rule, now)
            if (sample['position'][3] != point['terrain_layer']
                    or math.hypot(point['x'] - sample['physical_position'][0],
                                  point['y'] - sample['physical_position'][1]) > 700):
                raise PurchaseError('文心研讨落点超出施放范围')
            target = dict(key='tree', x=point['x'], y=point['y'], layer=point['terrain_layer'])
            ticket = self.terrain.request(scope[2], scope[0], scope[1], [target], sample['position'][2])
            if ticket is None:
                raise PurchaseError('暂时无法确认文心研讨落点')
            entry = self.c.active[0].entry_skills
            self.pending = dict(scope=scope, key=key, spell=spell, flow=flow, rule=rule, store=store, entry=entry,
                                cancel_serial=entry.cancellation_serial, sender=self.terrain.sender, target=target,
                                direction=request['caster_direction'], ticket=ticket, space=None)
            return []
        except OSError:
            return self.reject(spell, flow, '文心研讨暂时无法保存，请重试')
        except ValueError as error:
            return self.reject(spell, flow, error)

    def poll_creation(self, scope):
        job = self.pending
        if job is None:
            return []
        try:
            if (scope != job['scope'] or self.c.active[2].store is not job['store']
                    or self.c.active[0].entry_skills is not job['entry']
                    or job['entry'].cancellation_serial != job['cancel_serial']
                    or self.terrain.sender is not job['sender']):
                raise PurchaseError('角色或场景已改变')
            sample = self.sample(scope)
            target = job['target']
            if job['space'] is None:
                answer = self.terrain.take(job['ticket'])
                if answer is None:
                    return []
                rows = answer['points']
                if len(rows) != 1 or not rows[0]['ok'] or rows[0]['layer'] != target['layer']:
                    raise PurchaseError('所选位置没有可用地面')
                height = rows[0]
                job['point'] = target['x'], target['y'], height['physical_z']
                job['position'] = target['x'], target['y'], height['wire_z'], target['layer']
            if (sample['position'][3] != target['layer']
                    or math.dist(sample['physical_position'], job['point']) > 700):
                raise PurchaseError('文心研讨落点超出施放范围')
            bridge = self.terrain.enable_fashion_placement()
            if job['space'] is None:
                job['space'] = bridge.request(scope[2], scope[0], scope[1], job['spell'], job['point'])
                if job['space'] is None:
                    raise PurchaseError('暂时无法确认文心研讨空间')
                return []
            result = bridge.take(job['space'])
            if result is None:
                return []
            if not result['known'] or not result['cylinder_ok']:
                raise PurchaseError('所选位置无法放置文心研讨')
            reply = self.create(job)
        except OSError:
            reply = self.reject(job['spell'], job['flow'], '文心研讨暂时无法保存，请重试')
        except ValueError as error:
            reply = self.reject(job['spell'], job['flow'], error)
        self.pending = None
        return reply

    def create(self, job):
        c, store, rule, scope = self.c, job['store'], job['rule'], job['scope']
        mall = c.active[2]
        now = int(store.wall_clock() * 1000)
        host = (2 << 48) | (uuid.uuid4().int & ((1 << 48) - 1))
        wire = multi.Room(rule.kind, host, scope[0], now // 1000, (now + ROOM_MS) // 1000)
        x, y, z, layer = job['position']
        born = [build_buff_add(host, bid, host, index, 0, run_forever=True)
                for index, bid in enumerate((rule.birth, HIDE_HP), 1)]
        spawn = build_npc_spawn(NpcSpawn(host, rule.npc, x, y, z, layer=layer, name='文心',
            direction=job['direction'], level=90, hp=(1000, 1000), camp=14, nature=3,
            instance_id=scope[3], lord_rid=scope[0]))
        visual = build_cast_visual_probe(job['spell'], scope[0], job['flow'], routine=1,
                                        caster_direction=job['direction'])
        with transaction_lock(store):
            store.assert_current_save()
            source = self.creation_check(store.state, rule, now)
            proposed = deepcopy(store.state)
            state = normalize(proposed.cultivation['fusion'], c.role['career'])
            training = state.setdefault('training', empty(now // 1000))
            week = week_start(now / 1000)
            tree = training.get('tree')
            if tree is None or tree['week'] != week:
                tree = training['tree'] = dict(tree or {}, week=week, uses={}, run=None)
            full = rule.kind == 323 and cumulative_training(training) >= int(common()['full_wuxing_val'])
            proposed.items.remove(source)
            if source.count > 1:
                proposed.items.append(replace(source, count=source.count - 1))
            if full:
                store._deliver(proposed, Offer('wenxin.full', PAGES, 1, 'points', 0, 1),
                               int(common()['full_wuxing_reward_num']))
            tree['uses'][rule.counter] = tree['uses'].get(rule.counter, 0) + 1
            tree['run'] = dict(host=host, kind=rule.kind, opened=now, settled=now, effort=0, gained=0,
                               attended=False, full=full)
            proposed.cultivation['fusion'] = state
            updates = mall.snapshot_packets(proposed)
            store._commit(proposed)
        mall._restore()
        job['entry'].cancel('other_accepted_cast')
        self.room = dict(scope=scope, wire=wire, point=job['point'], layer=layer, rule=rule,
                         spawn=(spawn, *born), visitors=set(), closed=None, ends=now + ROOM_MS,
                         invitation=(False, False, frozenset()))
        self.room_view = wire
        team = self.team()
        if team is not None:
            registry = team.registry
            with registry.lock:
                self.room['owner'] = team.lease
                self.room['store'] = store
                registry.wenxin_rooms[host] = self.room
        self.seen.append(job['key'])
        self.next_poll = now + POLL_MS
        self.emit('wenxin_tree_created', actor=scope[0], host=host, item=rule.item, full=full)
        buff = build_buff_add(scope[0], rule.eligibility, host, ELIGIBILITY_INSTANCE, ROOM_MS)
        return [*updates, build_used(rule.item, 1, source.flags & 1), visual, spawn, *born, buff, wire.sync()]

    def advance(self, now, *, seated, seated_until=None, attending=False, finish=False):
        seated_until = now if seated_until is None else seated_until
        mall = self.c.active[2]
        store = mall.store
        with transaction_lock(store):
            before = store.state.cultivation['fusion'].get('training', {})
            run = before.get('tree', {}).get('run')
            if run is None:
                return []
            _, rule = BY_KIND[run['kind']]
            duration = natural_ms(run)
            cap = insight_cap(run)
            until = run['opened'] + duration
            at = min(until, max(run['settled'], now))
            can_gain = not run['full'] and run['effort'] < duration and at > run['settled']
            settling = finish and at == until
            if not (can_gain or attending and not run['attended'] or settling):
                return []
            store.assert_current_save()
            proposed = deepcopy(store.state)
            training = proposed.cultivation['fusion']['training']
            tree = training['tree']
            run = tree['run']
            # The published seated duration is about two minutes for each role.
            if not run['full']:
                elapsed = at - run['settled']
                seated_elapsed = max(0, min(at, seated_until) - run['settled']) if seated else 0
                accelerated = (seated_elapsed * (duration - 120_000)) // 120_000
                run['effort'] = min(duration, run['effort'] + elapsed + accelerated)
            gained = run['effort'] * cap // duration
            amount = min(gained - run['gained'], MAX_MONEY - training['wuxing'])
            run.update(settled=at, gained=gained, attended=run['attended'] or attending)
            training['wuxing'] += amount
            packets = [wuxing_added(amount, training['wuxing'], from_buff=gained)] if amount else []
            reward_count = 0
            if settling:
                if 'master' not in run or rule.kind == 322:
                    reward_count = room_attendance(store, mall.actor, tree, run)
                if reward_count:
                    reward = PAGES if run['full'] else rule.ink
                    store._deliver(proposed, Offer('wenxin.tree', reward, 1, 'points', 0, 1), reward_count * 5)
                    packets.extend(mall.snapshot_packets(proposed))
                    if 'master' not in run:
                        tree.setdefault('rooms', {})[str(run['host'])] = reward_count
                tree['run'] = None
                packets.append(build_buff_remove(mall.actor, eligibility(run), ELIGIBILITY_INSTANCE))
            store._commit(proposed)
        if reward_count:
            mall._restore()
        return packets

    def seat(self, scope, spell, request):
        group = self.room
        rule = HOST_ACTIONS[spell]
        if group is None or group['scope'] != scope or group['rule'] is not rule:
            raise PurchaseError('当前没有本角色召出的文心研讨')
        wire = group['wire']
        store = self.c.active[2].store
        now = int(store.wall_clock() * 1000)
        if now // 1000 >= wire.expires:
            raise PurchaseError('本次文心研讨已结束')
        starting = spell == rule.join
        if starting == bool(wire.owner_slot):
            return []
        direction = request['caster_direction']
        if starting:
            sample = self.sample(scope)
            explicit = int(request['target_raw'], 16) if request['target_type'] in (1, 5) else 0
            target = request['selected_target_id'] or explicit
            if (target != wire.host or explicit not in (0, wire.host)
                    or request['target_type'] in (2, 4, 7) or sample['position'][3] != group['layer']
                    or math.dist(sample['physical_position'], group['point']) > 5000):
                raise PurchaseError('请选中本次召出的文心研讨')
            run = active_progress(store.state.cultivation['fusion']['training'], now)
            if run is None or run['host'] != wire.host or (not run['full'] and run['gained'] >= rule.cap):
                raise PurchaseError('本次文心研讨已领悟完毕')
        packets = self.advance(now, seated=not starting, attending=starting)
        group['wire'] = wire.seat(scope[0], 1 if starting else 0)
        if starting:
            effect = build_buff_add(scope[0], rule.pose, wire.host, POSE_INSTANCE,
                                    max(1, wire.expires * 1000 - now))
        else:
            effect = build_buff_remove(scope[0], rule.pose, POSE_INSTANCE)
        self.c.active[0].entry_skills.cancel('other_accepted_cast')
        return [*packets, build_cast_visual_probe(spell, scope[0], request['request_flow'], routine=0x101,
            caster_direction=direction, target=wire.host if starting else None), effect, group['wire'].sync()]

    def seat_guest(self, team, scope, spell, request):
        if team is None:
            raise PurchaseError('当前没有可用的文心研讨场地')
        actor = scope[0]
        store = self.c.active[2].store
        now = int(store.wall_clock() * 1000)
        if spell not in GUEST_ACTIONS:
            group = self.guest
            if group is None or spell != group['rule'].leave:
                raise PurchaseError('请先退出当前文心研讨')
            return self.leave_guest(now, request=request)
        kind, slot = GUEST_ACTIONS[spell]
        sample = self.sample(scope)
        explicit = int(request['target_raw'], 16) if request['target_type'] in (1, 5) else 0
        target = request['selected_target_id'] or explicit
        group = self.shared_room(team, scope, target, now)
        if (group is None or group['owner'] is team.lease or group['rule'].kind != kind
                or explicit not in (0, target) or request['target_type'] in (2, 4, 7)
                or sample['position'][3] != group['layer']
                or math.dist(sample['physical_position'], group['point']) > 5000):
            raise PurchaseError('请靠近并选中可参加的文心研讨')
        wire = group['wire']
        if actor not in group['visitors']:
            friends_only, team_only, invited = group['invitation']
            if friends_only and actor not in invited:
                raise PurchaseError('本次文心研讨仅向主持选中的好友开放')
            if team_only:
                registry = team.registry
                host_peer = registry._peer(group['owner'])
                guest_peer = registry._peer(team.lease, owner=True)
                if not host_peer.team_id or host_peer.team_id != guest_peer.team_id:
                    raise PurchaseError('本次文心研讨仅限主持队伍参与')
        if self.guest is group and wire.slot_of(actor) == slot:
            return []
        if self.guest is not None or wire.occupants()[slot]:
            raise PurchaseError('当前已在研讨中或该座位已被占用')
        run = store.state.cultivation['fusion'].get('training', {}).get('tree', {}).get('run')
        packets = []
        if run is not None:
            if (run.get('master') != wire.master or run['host'] != wire.host
                    or run['gained'] >= insight_cap(run)):
                raise PurchaseError('当前文心修炼尚未结束或本场已领悟完毕')
            packets.extend(self.advance(now, seated=False))
        else:
            if len(group['visitors']) >= GUEST_CAPACITY[kind]:
                raise PurchaseError('本次文心研讨来访人数已满')
            packets.extend(self.admit_guest(group, store, now))
        group['wire'] = wire.seat(actor, slot)
        self.guest = group
        self.c.active[0].entry_skills.cancel('other_accepted_cast')
        pose = 1299243 if kind == 323 else group['rule'].pose
        effect = build_buff_add(actor, pose, wire.host, POSE_INSTANCE, group['ends'] - now)
        direction = request['caster_direction']
        return [*packets, build_cast_visual_probe(spell, actor, request['request_flow'], routine=0x101,
            caster_direction=direction, target=wire.host), effect, group['wire'].sync()]

    def admit_guest(self, group, store, now):
        wire, rule, owner_store = group['wire'], group['rule'], group['store']
        mall = self.c.active[2]
        counter = 'gold_guest' if rule.kind == 323 else 'purple'
        with transaction_lock(owner_store), transaction_lock(store):
            owner_store.assert_current_save()
            store.assert_current_save()
            proposed = deepcopy(store.state)
            progress = normalize(proposed.cultivation['fusion'], self.c.role['career'])
            training = progress.setdefault('training', empty(now // 1000))
            tree = training.get('tree')
            week = week_start(now / 1000)
            if tree is None or tree['week'] != week:
                tree = training['tree'] = dict(tree or {}, week=week, uses={}, run=None)
            if tree['run'] is not None or str(wire.host) in tree.get('visits', {}):
                raise PurchaseError('当前文心研讨已经计入')
            uses = tree['uses'].get(counter, 0)
            if uses >= WEEK_LIMITS[counter]:
                raise PurchaseError('本周文心研讨参与次数已用完')
            packets = []
            if rule.kind == 322:
                source = self.creation_check(store.state, rule, now)
                proposed.items.remove(source)
                if source.count > 1:
                    proposed.items.append(replace(source, count=source.count - 1))
                packets.extend((*mall.snapshot_packets(proposed), build_used(rule.item, 1, source.flags & 1)))
            tree['uses'][counter] = uses + 1
            run = dict(host=wire.host, kind=wire.kind, opened=now, settled=now, effort=0,
                       gained=0, attended=True, full=False, master=wire.master, room_ends=group['ends'])
            tree['run'] = run
            tree.setdefault('visits', {})[str(wire.host)] = wire.master
            proposed.cultivation['fusion'] = progress
            store._validate(proposed)
            # The host records the intended admission before the guest's atomic debit.
            # A reservation alone earns nothing. Settlement matches the guest's receipt.
            owner_state = deepcopy(owner_store.state)
            owner_run = owner_state.cultivation['fusion']['training']['tree']['run']
            if owner_run is None or owner_run['host'] != wire.host:
                raise PurchaseError('文心主持房间已经变更')
            owner_run['visitors'] = sorted(group['visitors'] | {mall.actor})
            owner_store._commit(owner_state)
            store._commit(proposed)
        group['visitors'].add(mall.actor)
        if packets:
            mall._restore()
        packets.append(build_buff_add(mall.actor, eligibility(run), wire.host, ELIGIBILITY_INSTANCE, natural_ms(run)))
        self.emit('wenxin_tree_guest_admitted', actor=mall.actor, host=wire.host, kind=wire.kind)
        return packets

    def leave_guest(self, now, *, request=None):
        group = self.guest
        wire, rule = group['wire'], group['rule']
        actor = self.c.active[2].actor
        until = group['ends'] if group['closed'] is None else min(group['ends'], group['closed'])
        packets = self.advance(now, seated=True, seated_until=until)
        self.guest = None
        group['wire'] = wire.seat(actor, 0)
        pose = 1299243 if rule.kind == 323 else rule.pose
        if request is not None:
            packets.append(build_cast_visual_probe(rule.leave, actor, request['request_flow'], routine=0x101,
                                                   caster_direction=request['caster_direction']))
        return [*packets, build_buff_remove(actor, pose, POSE_INSTANCE), group['wire'].sync()]

    def poll(self):
        scope = self.scope()
        if scope is None:
            return []
        store = self.c.active[2].store
        now = int(store.wall_clock() * 1000)
        out = []
        team = self.team()
        with team.registry.lock if team is not None else nullcontext():
            guest = self.guest
            group = self.room
            if group is not None and group['scope'] != scope:
                out.extend(self.clear())
                group = None
            if now >= self.next_poll:
                self.next_poll = now + POLL_MS
                try:
                    if guest is not None and (team is None or self.shared_room(team, scope, guest['wire'].host, now) is None):
                        out.extend(self.leave_guest(now))
                        guest = None
                    seated = guest is not None or bool(group and group['wire'].owner_slot)
                    cutoff = guest['ends'] if guest is not None else group['ends'] if group is not None else now
                    out.extend(self.advance(now, seated=seated, seated_until=cutoff))
                    run = store.state.cultivation['fusion'].get('training', {}).get('tree', {}).get('run')
                    if run is not None and now >= run['opened'] + natural_ms(run):
                        if group is not None:
                            out.extend(self.clear(flush=False))
                        out.extend(self.advance(now, seated=False, finish=True))
                    elif store.state.powers[0][0] <= 0:
                        if guest is not None:
                            out.extend(self.leave_guest(now))
                        elif group is not None and group['wire'].owner_slot:
                            group['wire'] = group['wire'].seat(scope[0], 0)
                            out.extend((build_buff_remove(scope[0], group['rule'].pose, POSE_INSTANCE), group['wire'].sync()))
                except (OSError, ValueError) as error:
                    self.emit('wenxin_tree_settlement_pending', actor=scope[0], reason=str(error))
            out.extend(self.public_rooms(team, scope, now))
        return [*out, *self.poll_creation(scope)]

    def sync(self):
        mall = self.c.active[2]
        now = int(mall.store.wall_clock() * 1000)
        run = active_progress(mall.store.state.cultivation['fusion'].get('training', {}), now)
        if run is None:
            return []
        return [build_buff_add(mall.actor, eligibility(run), run['host'], ELIGIBILITY_INSTANCE,
                               run['opened'] + natural_ms(run) - now)]

    def clear(self, *, flush=True):
        if self.pending is not None:
            if self.pending['space'] is not None:
                self.terrain.enable_fashion_placement().cancel(self.pending['space'])
            self.pending = None
        team = self.team()
        packets = []
        with team.registry.lock if team is not None else nullcontext():
            group, self.room = self.room, None
            if self.guest is not None:
                guest = self.guest
                actor = self.c.active[2].actor
                try:
                    packets.extend(self.leave_guest(int(self.c.active[2].store.wall_clock() * 1000)))
                except (OSError, ValueError) as error:
                    self.guest = None
                    guest['wire'] = guest['wire'].seat(actor, 0)
                    pose = 1299243 if guest['rule'].kind == 323 else guest['rule'].pose
                    packets.append(build_buff_remove(actor, pose, POSE_INSTANCE))
                    self.emit('wenxin_tree_seat_checkpoint_failed', actor=actor, reason=str(error))
            now = int(self.c.active[2].store.wall_clock() * 1000) if self.visible or group is not None else 0
            for host, previous in self.visible.items():
                packets.extend((*self.occupancy_packets(previous, None, self.c.active[2].actor, now),
                                previous.close(), build_npc_leave(host)))
            self.visible.clear()
            if group is None:
                return packets
            wire, rule = group['wire'], group['rule']
            packets.extend(self.occupancy_packets(self.room_view, None, wire.master, now))
            self.room_view = None
            group['closed'] = now
            if team is not None:
                team.registry.wenxin_rooms.pop(wire.host, None)
            if flush and self.scope() == group['scope'] and wire.owner_slot:
                try:
                    packets.extend(self.advance(now, seated=True, seated_until=group['ends']))
                except (OSError, ValueError) as error:
                    self.emit('wenxin_tree_seat_checkpoint_failed', actor=wire.master, reason=str(error))
            if wire.owner_slot:
                packets.append(build_buff_remove(wire.master, rule.pose, POSE_INSTANCE))
            return [*packets, wire.close(), build_npc_leave(wire.host)]
