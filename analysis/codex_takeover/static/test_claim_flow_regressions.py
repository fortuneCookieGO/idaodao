"""回归：周目标状态同步、天涯有礼签到回执、会员/月福利事务及新赛季战令领取。"""
from pathlib import Path
from datetime import datetime, timedelta
import copy
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from native_purchase_store import Offer, PurchaseStore
from native_items import NormalItem, item_wire
from native_mall_catalog import MallCatalog
from native_mall import Mall as NativeMall
from native_weekly_calendar import WeeklyCalendar
from weekly_calendar_state import record_stat, LOCAL_TIME
import calendar_protocol as calendar_wire
from native_welfare import Welfare
from native_membership import Membership
from native_monthly_welfare import MonthlyWelfare
import welfare_protocol as welfare_wire
import membership_protocol as member_wire
import monthly_welfare_protocol as monthly_wire
import welfare_state
import native_medals
import medal_protocol as medal_wire
import native_medal_challenges as challenges

ACTOR = 0x10000034fa033
NOW = 1794400000


def weekly_request(mid, value, seq=1, actor=ACTOR):
    return struct.pack('>IIIIQIi', 32, mid, 0, seq, actor, mid, value)


def welfare_request(mid, seq=1, actor=ACTOR, arg=0):
    return struct.pack('>IIIIQIi', 32, mid, 0, seq, actor, mid, arg)


def body_request(mid, body, seq=1, actor=ACTOR):
    return struct.pack('>IIIIQI', 28 + len(body), mid, 0, seq, actor, mid) + body


class Mall:
    consume = NativeMall.consume

    def __init__(self, store):
        self.store = store
        self.actor = store.actor

    def snapshot_packets(self):
        return []

    def money(self):
        return b'money'

    def _restore(self):
        pass


class PacketMall(Mall):
    """使用真实钱包/背包同步包构造，供核对领取奖励明细的回归用例。"""

    def __init__(self, store):
        super().__init__(store)
        from money_protocol import build_money_sync
        self.money_template = build_money_sync(self.actor, (0,) * 38)

    def snapshot_packets(self, state=None, *, clear_slots=None):
        return NativeMall.snapshot_packets(self, state, clear_slots=clear_slots)

    def money(self):
        return NativeMall.money(self)


def parse_weekly(packet):
    body = packet[12:]
    off = 0
    count, = struct.unpack_from('>i', body, off)
    off += 4
    statuses = {}
    for _ in range(count):
        identity, status = struct.unpack_from('>iB', body, off)
        off += 5
        statuses[identity] = status
    count, = struct.unpack_from('>i', body, off)
    off += 4
    levels = {}
    for _ in range(count):
        identity, status = struct.unpack_from('>iB', body, off)
        off += 5
        levels[identity] = status
    fields = struct.unpack_from('>8i', body, off)
    off += 32
    quests, = struct.unpack_from('>i', body, off)
    return statuses, levels, fields, quests


class ClaimFlowRegressions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.policies = MallCatalog().policies

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'role.json'

    def test_weekly_goal_status_tracks_completed_and_claimed_with_sync(self):
        store = PurchaseStore(self.path, ACTOR, self.policies,
                              initial_wallets={'points': 1000, 'bound_points': 1000, 'score': 1000},
                              wall_clock=lambda: NOW)
        service = WeeklyCalendar(Mall(store), {'level': 150, 'career': 5}, 'a' * 32,
                                 lambda *a, **k: None, clock=lambda: NOW)
        packets = service.handle_request(calendar_wire.WEEKLY_REQ,
                                         weekly_request(calendar_wire.WEEKLY_REQ, 0))
        reply = next(p for p in packets if len(p) >= 8 and p[4:8] == struct.pack('>I', calendar_wire.WEEKLY_RSP))
        statuses, levels, fields, quests = parse_weekly(reply)
        self.assertEqual(statuses[20251], 0)
        self.assertEqual(fields[5], 0)

        proposed = copy.deepcopy(store.state)
        record_stat(proposed, 7500, 1, 150, NOW, service.catalog)
        store._commit(proposed)
        packets = service.handle_request(calendar_wire.WEEKLY_REQ,
                                         weekly_request(calendar_wire.WEEKLY_REQ, 111, seq=2))
        reply = next(p for p in packets if len(p) >= 8 and p[4:8] == struct.pack('>I', calendar_wire.WEEKLY_RSP))
        statuses, levels, fields, quests = parse_weekly(reply)
        self.assertEqual(statuses[20251], 1)
        self.assertEqual(fields[7], 111)

        packets = service.handle_request(calendar_wire.WEEKLY_COMPLETE_REQ,
                                         weekly_request(calendar_wire.WEEKLY_COMPLETE_REQ, 20251))
        result = next(p for p in packets if len(p) >= 8 and p[4:8] == struct.pack('>I', calendar_wire.WEEKLY_COMPLETE_RSP))
        self.assertEqual(struct.unpack_from('>ii', result, 12), (20251, 0))
        self.assertEqual(store.state.weekly_calendar['experience'], 25)
        self.assertEqual(store.state.weekly_calendar['claimed'], [20251])

        packets = service.handle_request(calendar_wire.WEEKLY_REQ,
                                         weekly_request(calendar_wire.WEEKLY_REQ, 222, seq=3))
        reply = next(p for p in packets if len(p) >= 8 and p[4:8] == struct.pack('>I', calendar_wire.WEEKLY_RSP))
        statuses, levels, fields, quests = parse_weekly(reply)
        self.assertEqual(statuses[20251], 2)
        self.assertEqual(fields[5], 25)
        self.assertEqual(fields[7], 222)

        before = self.path.read_bytes()
        packets = service.handle_request(calendar_wire.WEEKLY_COMPLETE_REQ,
                                         weekly_request(calendar_wire.WEEKLY_COMPLETE_REQ, 20251, seq=4))
        result = next(p for p in packets if len(p) >= 8 and p[4:8] == struct.pack('>I', calendar_wire.WEEKLY_COMPLETE_RSP))
        self.assertLess(struct.unpack_from('>i', result, 16)[0], 0)
        self.assertEqual(self.path.read_bytes(), before)

        # 已达阈值但历史存档未发奖：查询0x2018自动补发100档并落盘，状态由0变1。
        proposed = copy.deepcopy(store.state)
        service.prepare(proposed)['experience'] = 100
        store._commit(proposed)
        packets = service.handle_request(calendar_wire.WEEKLY_REQ,
                                         weekly_request(calendar_wire.WEEKLY_REQ, 333, seq=5))
        reply = next(p for p in packets if len(p) >= 8 and p[4:8] == struct.pack('>I', calendar_wire.WEEKLY_RSP))
        _, levels, fields, _ = parse_weekly(reply)
        self.assertEqual(levels[2110], 1)
        self.assertEqual(store.state.weekly_calendar['rewards'], [2110])
        self.assertEqual(store.state.wallets['native_money_6'], 2000)
        self.assertEqual(store.state.wallets['tiankui'], 2000)
        self.assertEqual(store.state.actor_experience['current'], 600000)
        self.assertEqual(fields[5], 100)
        # 再次查询幂等；旧0x2014档位领取请求按已发放拒绝且不改存档。
        saved = self.path.read_bytes()
        service.handle_request(calendar_wire.WEEKLY_REQ,
                               weekly_request(calendar_wire.WEEKLY_REQ, 333, seq=6))
        self.assertEqual(self.path.read_bytes(), saved)
        rejected = service.handle_request(calendar_wire.WEEKLY_REWARD_REQ,
                                          weekly_request(calendar_wire.WEEKLY_REWARD_REQ, 2110, seq=7))
        result = next(p for p in rejected if len(p) >= 8
                      and p[4:8] == struct.pack('>I', calendar_wire.WEEKLY_REWARD_RSP))
        self.assertEqual(struct.unpack_from('>ii', result, 12), (2110, -120008))
        self.assertEqual(self.path.read_bytes(), saved)

    def test_weekly_level_reward_band_refresh_threshold_content_entry_and_sync(self):
        store = PurchaseStore(self.path, ACTOR, self.policies,
                              initial_wallets={'points': 1000, 'bound_points': 1000, 'score': 1000,
                                               'native_money_6': 0, 'tiankui': 0, 'bound_silver': 0},
                              wall_clock=lambda: NOW)
        role = {'level': 1, 'career': 5}
        service = WeeklyCalendar(PacketMall(store), role, 'a' * 32,
                                 lambda *a, **k: None, clock=lambda: NOW)

        def query(value, seq):
            packets = service.handle_request(calendar_wire.WEEKLY_REQ,
                                             weekly_request(calendar_wire.WEEKLY_REQ, value, seq=seq))
            reply = next(p for p in packets if len(p) >= 8 and p[4:8] == struct.pack('>I', calendar_wire.WEEKLY_RSP))
            return packets, parse_weekly(reply)

        def tiers():
            return store.state.weekly_calendar['rewards']

        def items():
            counts = {}
            for item in store.state.items:
                counts[item.template_id] = counts.get(item.template_id, 0) + item.count
            return counts

        # 初始以1级建档，档位为(1,73)；角色升至170后必须刷新为(166,170)，客户端按level_min展示对应奖励表。
        _, (_, levels, fields, _) = query(1, 1)
        self.assertEqual(fields[:4], (1, 73, 0, 700))
        self.assertEqual(sorted(levels), [2001, 2002, 2003, 2004, 2005, 2006, 2007])

        # 历史存档经验140未发奖：查询0x2018按阈值自动补发100档2170（不越档发2171）。
        proposed = copy.deepcopy(store.state)
        proposed.weekly_calendar['experience'] = 140
        proposed.actor_experience = dict(level=170, current=55000, extra=0, extra_ratio=0)
        store._commit(proposed)
        role['level'] = 170
        packets, (_, levels, fields, _) = query(2, 2)
        self.assertEqual(fields, (166, 170, 0, 1500, fields[4], 140, 0, 2))
        self.assertEqual(sorted(levels), list(range(2170, 2185)))
        self.assertEqual((levels[2170], levels[2171]), (1, 0))
        self.assertEqual([i for i, status in levels.items() if status], [2170])
        self.assertEqual(tiers(), [2170])
        self.assertEqual((store.state.wallets['native_money_6'], store.state.wallets['tiankui']), (2000, 2000))
        self.assertEqual(store.state.actor_experience['current'], 55000 + 600000)
        self.assertEqual(store.state.actor_experience['level'], 170)
        mids = [int.from_bytes(p[4:8], 'big') for p in packets if len(p) >= 8]
        for mid in (0x3e82, 0x6cd, 0xd39, 0xd35):
            self.assertIn(mid, mids)
        money = next(p for p in packets if p[4:8] == struct.pack('>I', 0x6cd))
        self.assertEqual(struct.unpack_from('>Q', money, 20 + 6 * 8)[0], 2000)
        self.assertEqual(struct.unpack_from('>Q', money, 20 + 9 * 8)[0], 2000)
        exp_sync = next(p for p in packets if p[4:8] == struct.pack('>I', 0xd35))
        self.assertEqual(struct.unpack_from('>iQ', exp_sync, 12), (170, 55000 + 600000))
        self.assertEqual((store.state.weekly_calendar['level_min'],
                          store.state.weekly_calendar['level_max']), (166, 170))

        # 幂等：再次查询不改存档、不重复发奖；旧0x2014领取已发档位被拒绝。
        saved = self.path.read_bytes()
        query(3, 3)
        self.assertEqual(self.path.read_bytes(), saved)
        self.assertEqual(tiers(), [2170])
        rejected = service.handle_request(calendar_wire.WEEKLY_REWARD_REQ,
                                          weekly_request(calendar_wire.WEEKLY_REWARD_REQ, 2170, seq=4))
        result = next(p for p in rejected if len(p) >= 8
                      and p[4:8] == struct.pack('>I', calendar_wire.WEEKLY_REWARD_RSP))
        self.assertEqual(struct.unpack_from('>ii', result, 12), (2170, -120008))
        self.assertEqual(self.path.read_bytes(), saved)

        # 阈值边界：经验199时200档仍为0；达到200自动发2171（物品2100151x10、1001707x1）并同步。
        proposed = copy.deepcopy(store.state)
        proposed.weekly_calendar['experience'] = 199
        store._commit(proposed)
        _, (_, levels, fields, _) = query(4, 5)
        self.assertEqual((levels[2171], levels[2172]), (0, 0))
        self.assertEqual(tiers(), [2170])
        proposed = copy.deepcopy(store.state)
        proposed.weekly_calendar['experience'] = 200
        store._commit(proposed)
        packets, (_, levels, fields, _) = query(5, 6)
        self.assertEqual((levels[2170], levels[2171], levels[2172]), (1, 1, 0))
        self.assertEqual(tiers(), [2170, 2171])
        counts = items()
        self.assertEqual((counts.get(2100151), counts.get(1001707)), (10, 1))
        self.assertTrue(all(item.flags & 1 for item in store.state.items
                            if item.template_id in (2100151, 1001707)))
        bag_packets = [p for p in packets if p[4:8] == struct.pack('>I', 0x3e82)]
        for template_id in (2100151, 1001707):
            item = next(item for item in store.state.items if item.template_id == template_id)
            self.assertTrue(any(item_wire(item) in packet for packet in bag_packets))
        self.assertEqual(store.state.actor_experience['current'], 55000 + 600000 * 2)
        self.assertEqual(fields[:7], (166, 170, 0, 1500, fields[4], 200, 0))

        # 300档在experience=399时自动补发2172（物品532353x6、150263x30），400档仍为0。
        proposed = copy.deepcopy(store.state)
        proposed.weekly_calendar['experience'] = 399
        store._commit(proposed)
        packets, (_, levels, _, _) = query(6, 7)
        self.assertEqual((levels[2172], levels[2173]), (1, 0))
        self.assertEqual(tiers(), [2170, 2171, 2172])
        counts = items()
        self.assertEqual((counts.get(532353), counts.get(150263)), (6, 30))
        self.assertEqual(store.state.actor_experience['current'], 55000 + 600000 * 3)

        # 达到400时自动发2173并计入4294；落盘失败整份回滚，重试才发放。
        proposed = copy.deepcopy(store.state)
        proposed.weekly_calendar['experience'] = 400
        store._commit(proposed)
        saved = self.path.read_bytes()
        before = copy.deepcopy(store.state)
        with patch('native_inventory_store.atomic_replace', side_effect=OSError('weekly reward disk failed')):
            failed = service.handle_request(calendar_wire.WEEKLY_REQ,
                                            weekly_request(calendar_wire.WEEKLY_REQ, 7, seq=8))
        self.assertFalse(any(len(p) >= 8 and p[4:8] == struct.pack('>I', calendar_wire.WEEKLY_RSP)
                             for p in failed))
        self.assertEqual(self.path.read_bytes(), saved)
        self.assertEqual(store.state, before)
        self.assertEqual(tiers(), [2170, 2171, 2172])
        packets, (_, levels, _, _) = query(8, 9)
        self.assertEqual((levels[2173], levels[2174]), (1, 0))
        self.assertEqual(tiers(), [2170, 2171, 2172, 2173])
        self.assertEqual(store.state.wallets['bound_silver'], 10000000)
        self.assertEqual(store.state.weekly_calendar['statistics']['4294'], 10000000)
        counts = items()
        self.assertEqual(counts.get(45110001), 50)
        self.assertEqual(store.state.actor_experience['current'], 55000 + 600000 * 4)

        # 活跃度总分达到本档上限1500后，后续周目标的活跃度不再超过active_limit。
        proposed = copy.deepcopy(store.state)
        proposed.weekly_calendar['experience'] = 1500
        proposed.weekly_calendar['rewards'] = sorted(levels)
        record_stat(proposed, 7500, 1, 170, NOW, service.catalog)
        store._commit(proposed)
        packets = service.handle_request(calendar_wire.WEEKLY_COMPLETE_REQ,
                                         weekly_request(calendar_wire.WEEKLY_COMPLETE_REQ, 20251, seq=10))
        result = next(p for p in packets if len(p) >= 8
                      and p[4:8] == struct.pack('>I', calendar_wire.WEEKLY_COMPLETE_RSP))
        self.assertEqual(struct.unpack_from('>ii', result, 12), (20251, 0))
        self.assertEqual(store.state.weekly_calendar['experience'], 1500)

    def test_weekly_activity_auto_grant_on_query_and_goal_claim_with_sync(self):
        store = PurchaseStore(self.path, ACTOR, self.policies,
                              initial_wallets={'points': 1000, 'bound_points': 1000, 'score': 1000,
                                               'native_money_6': 0, 'tiankui': 0, 'bound_silver': 0},
                              wall_clock=lambda: NOW)
        role = {'level': 170, 'career': 5}
        service = WeeklyCalendar(PacketMall(store), role, 'a' * 32,
                                 lambda *a, **k: None, clock=lambda: NOW)
        proposed = copy.deepcopy(store.state)
        progress = service.prepare(proposed)
        progress['experience'] = 220
        progress['claimed'] = [20021, 20191, 20022, 20371, 20372, 20373]
        proposed.actor_experience = dict(level=170, current=1607702, extra=0, extra_ratio=0)
        store._commit(proposed)

        def query(seq):
            packets = service.handle_request(calendar_wire.WEEKLY_REQ,
                                             weekly_request(calendar_wire.WEEKLY_REQ, seq, seq=seq))
            reply = [p for p in packets if len(p) >= 8 and p[4:8] == struct.pack('>I', calendar_wire.WEEKLY_RSP)][-1]
            return packets, parse_weekly(reply)

        packets, (_, levels, fields, _) = query(1)
        self.assertEqual(fields[:7], (166, 170, 0, 1500, fields[4], 220, 0))
        self.assertEqual((levels[2170], levels[2171], levels[2172]), (1, 1, 0))
        self.assertEqual([i for i, status in levels.items() if status], [2170, 2171])
        self.assertEqual(store.state.weekly_calendar['rewards'], [2170, 2171])
        self.assertEqual((store.state.wallets['native_money_6'], store.state.wallets['tiankui']), (2000, 2000))
        self.assertEqual(store.state.actor_experience['current'], 1607702 + 600000 * 2)
        mids = [int.from_bytes(p[4:8], 'big') for p in packets if len(p) >= 8]
        for mid in (0x3e82, 0x6cd, 0xd39, 0xd35):
            self.assertIn(mid, mids)
        money = next(p for p in packets if p[4:8] == struct.pack('>I', 0x6cd))
        self.assertEqual(struct.unpack_from('>Q', money, 20 + 6 * 8)[0], 2000)
        self.assertEqual(struct.unpack_from('>Q', money, 20 + 9 * 8)[0], 2000)
        bag_packets = [p for p in packets if p[4:8] == struct.pack('>I', 0x3e82)]
        for template_id in (2100151, 1001707):
            item = next(item for item in store.state.items if item.template_id == template_id)
            self.assertTrue(any(item_wire(item) in packet for packet in bag_packets))
        exp_sync = next(p for p in packets if p[4:8] == struct.pack('>I', 0xd35))
        self.assertEqual(struct.unpack_from('>iQ', exp_sync, 12), (170, 1607702 + 600000 * 2))

        # 重复查询幂等；重载后仍为已发状态1。
        saved = self.path.read_bytes()
        query(2)
        self.assertEqual(self.path.read_bytes(), saved)
        reloaded = PurchaseStore(self.path, ACTOR, self.policies, wall_clock=lambda: NOW)
        self.assertEqual(reloaded.state.weekly_calendar['rewards'], [2170, 2171])
        self.assertEqual(reloaded.state.weekly_calendar['experience'], 220)

        # 活跃度增加路径：完成周目标20831使活跃度220→300，同事务自动补发300档2172并带物品/阅历同步。
        proposed = copy.deepcopy(store.state)
        record_stat(proposed, 4180, 1, 170, NOW, service.catalog)
        store._commit(proposed)
        saved = self.path.read_bytes()
        before = copy.deepcopy(store.state)
        with patch('native_inventory_store.atomic_replace', side_effect=OSError('weekly goal disk failed')):
            failed = service.handle_request(calendar_wire.WEEKLY_COMPLETE_REQ,
                                            weekly_request(calendar_wire.WEEKLY_COMPLETE_REQ, 20831, seq=30))
        failed_result = next(p for p in failed if len(p) >= 8
                             and p[4:8] == struct.pack('>I', calendar_wire.WEEKLY_COMPLETE_RSP))
        self.assertEqual(struct.unpack_from('>ii', failed_result, 12), (20831, -120008))
        self.assertEqual(self.path.read_bytes(), saved)
        self.assertEqual(store.state, before)
        self.assertEqual(store.state.weekly_calendar['experience'], 220)
        self.assertEqual(store.state.weekly_calendar['rewards'], [2170, 2171])
        packets = service.handle_request(calendar_wire.WEEKLY_COMPLETE_REQ,
                                         weekly_request(calendar_wire.WEEKLY_COMPLETE_REQ, 20831, seq=3))
        result = next(p for p in packets if len(p) >= 8
                      and p[4:8] == struct.pack('>I', calendar_wire.WEEKLY_COMPLETE_RSP))
        self.assertEqual(struct.unpack_from('>ii', result, 12), (20831, 0))
        self.assertEqual(store.state.weekly_calendar['experience'], 300)
        self.assertEqual(store.state.weekly_calendar['rewards'], [2170, 2171, 2172])
        sync = [p for p in packets if len(p) >= 8 and p[4:8] == struct.pack('>I', calendar_wire.WEEKLY_RSP)][-1]
        _, levels, fields, _ = parse_weekly(sync)
        self.assertEqual((levels[2170], levels[2171], levels[2172], levels[2173]), (1, 1, 1, 0))
        self.assertEqual(fields[:7], (166, 170, 0, 1500, fields[4], 300, 0))
        counts = {}
        for item in store.state.items:
            counts[item.template_id] = counts.get(item.template_id, 0) + item.count
        self.assertEqual((counts.get(532353), counts.get(150263)), (6, 30))
        bag_packets = [p for p in packets if p[4:8] == struct.pack('>I', 0x3e82)]
        for template_id in (532353, 150263):
            item = next(item for item in store.state.items if item.template_id == template_id)
            self.assertTrue(any(item_wire(item) in packet for packet in bag_packets))
        self.assertEqual(store.state.actor_experience['current'], 1607702 + 600000 * 3)

        # 旧0x2014档位领取请求按已发放拒绝且不改存档。
        saved = self.path.read_bytes()
        for identity, seq in ((2170, 4), (2171, 5), (2172, 6)):
            rejected = service.handle_request(calendar_wire.WEEKLY_REWARD_REQ,
                                              weekly_request(calendar_wire.WEEKLY_REWARD_REQ, identity, seq=seq))
            res = next(p for p in rejected if len(p) >= 8
                       and p[4:8] == struct.pack('>I', calendar_wire.WEEKLY_REWARD_RSP))
            self.assertEqual(struct.unpack_from('>ii', res, 12), (identity, -120008))
            self.assertEqual(len(rejected), 1)
            self.assertEqual(self.path.read_bytes(), saved)

    def test_welfare_claim_commits_and_replays_daily_receipt_after_retry_and_reload(self):
        store = PurchaseStore(self.path, ACTOR, self.policies, initial_wallets={'points': 100, 'bound_points': 0})
        now = datetime(2026, 11, 11, 12, tzinfo=welfare_state.ZONE)
        role = {'level': 150, 'career': 5}
        service = Welfare(Mall(store), role, 'a' * 32, lambda *a, **k: None, clock=lambda: now.timestamp())
        service.initial()
        first = service.handle_request(welfare_wire.SIGNIN, welfare_request(welfare_wire.SIGNIN, 1))
        signin = next(p for p in first if len(p) >= 8 and p[4:8] == struct.pack('>I', welfare_wire.SIGNIN_RSP))
        error, count = struct.unpack_from('>ii', signin, 12)
        self.assertEqual(error, 0)
        self.assertGreaterEqual(count, 1)
        data = next(p for p in first if len(p) >= 8 and p[4:8] == struct.pack('>I', welfare_wire.DATA_RSP))
        self.assertEqual(struct.unpack_from('>i', data, 12 + 20)[0], 1)
        self.assertEqual(store.state.wallets['bound_points'], 60)
        self.assertEqual(sum(i.count for i in store.state.items if i.template_id == 1002392), 1)
        self.assertEqual(store.state.welfare['claimed_day'], 20261111)

        before = self.path.read_bytes()
        second = service.handle_request(welfare_wire.SIGNIN, welfare_request(welfare_wire.SIGNIN, 2))
        replay = next(p for p in second if len(p) >= 8 and p[4:8] == struct.pack('>I', welfare_wire.SIGNIN_RSP))
        self.assertEqual(replay, signin)
        self.assertEqual(self.path.read_bytes(), before)

        reloaded = PurchaseStore(self.path, ACTOR, self.policies)
        restarted = Welfare(Mall(reloaded), role, 'b' * 32, lambda *a, **k: None, clock=lambda: now.timestamp())
        third = restarted.handle_request(welfare_wire.SIGNIN, welfare_request(welfare_wire.SIGNIN, 3))
        replay = next(p for p in third if len(p) >= 8 and p[4:8] == struct.pack('>I', welfare_wire.SIGNIN_RSP))
        self.assertEqual(replay, signin)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(reloaded.state.welfare, store.state.welfare)

    def test_welfare_failed_save_rolls_back_and_retry_grants_once(self):
        store = PurchaseStore(self.path, ACTOR, self.policies, initial_wallets={'points': 100, 'bound_points': 0})
        now = datetime(2026, 11, 11, 12, tzinfo=welfare_state.ZONE)
        service = Welfare(Mall(store), {'level': 150, 'career': 5}, 'a' * 32,
                          lambda *a, **k: None, clock=lambda: now.timestamp())
        service.initial()
        saved = self.path.read_bytes()
        with patch('native_inventory_store.atomic_replace', side_effect=OSError('disk failed')):
            failed = service.handle_request(welfare_wire.SIGNIN, welfare_request(welfare_wire.SIGNIN, 1))
        signin = next(p for p in failed if len(p) >= 8 and p[4:8] == struct.pack('>I', welfare_wire.SIGNIN_RSP))
        self.assertEqual(struct.unpack_from('>ii', signin, 12), (-120008, 0))
        self.assertEqual(self.path.read_bytes(), saved)
        loaded = PurchaseStore(self.path, ACTOR, self.policies)
        self.assertEqual(loaded.state.welfare['claimed_day'], 0)
        self.assertEqual(loaded.state.wallets['bound_points'], 0)
        self.assertEqual(loaded.state.items, [])
        retry = service.handle_request(welfare_wire.SIGNIN, welfare_request(welfare_wire.SIGNIN, 1))
        signin = next(p for p in retry if len(p) >= 8 and p[4:8] == struct.pack('>I', welfare_wire.SIGNIN_RSP))
        self.assertEqual(struct.unpack_from('>i', signin, 12)[0], 0)
        self.assertEqual(store.state.wallets['bound_points'], 60)
        self.assertEqual(store.state.welfare['claimed_day'], 20261111)

    def test_membership_and_monthly_claims_commit_and_replay(self):
        store = PurchaseStore(self.path, ACTOR, self.policies,
                              initial_wallets={'points': 3000000, 'bound_points': 100})
        now = datetime(2026, 11, 11, 12, tzinfo=welfare_state.ZONE)
        mall = Mall(store)
        member = Membership(mall, 'a' * 32, lambda *a, **k: None, clock=lambda: now.timestamp())
        monthly = MonthlyWelfare(mall, 'a' * 32, lambda *a, **k: None, clock=lambda: now.timestamp())
        member.initial()
        store.purchase(Offer('actual.mall', 1002371, 1, 'points', 200000, flags=1), 1, 'buy')
        mall_member_daily = member.handle_request(member_wire.DAILY_REQ,
                                                  body_request(member_wire.DAILY_REQ, struct.pack('>Q', ACTOR)))
        daily_reply = next(p for p in mall_member_daily
                           if len(p) >= 8 and p[4:8] == struct.pack('>I', member_wire.DAILY_RSP))
        self.assertEqual(struct.unpack_from('>i', daily_reply, 12)[0], 0)
        self.assertEqual(sum(i.count for i in store.state.items if i.template_id == 1002371), 3)
        before = self.path.read_bytes()
        member.handle_request(member_wire.DAILY_REQ, body_request(member_wire.DAILY_REQ, struct.pack('>Q', ACTOR), 2))
        self.assertEqual(self.path.read_bytes(), before)
        level_packets = member.handle_request(member_wire.LEVEL_REQ,
                                              body_request(member_wire.LEVEL_REQ, struct.pack('>i', 0), 3))
        level_reply = next(p for p in level_packets
                           if len(p) >= 8 and p[4:8] == struct.pack('>I', member_wire.LEVEL_RSP))
        self.assertEqual(struct.unpack_from('>ii', level_reply, 12), (0, 0))
        self.assertEqual(sum(i.count for i in store.state.items if i.template_id == 1002372), 1)
        self.assertEqual(store.state.membership['levels'], [0])
        self.assertEqual(list(member.info(store.state.membership)[41:46]), [2, 1, 0, 0, 0])

        claim0 = monthly.handle_request(monthly_wire.CLAIM_REQ, body_request(monthly_wire.CLAIM_REQ, bytes([0])))
        claim1 = monthly.handle_request(monthly_wire.CLAIM_REQ, body_request(monthly_wire.CLAIM_REQ, bytes([1]), 2))
        reply0 = next(p for p in claim0 if len(p) >= 8 and p[4:8] == struct.pack('>I', monthly_wire.CLAIM_RSP))
        reply1 = next(p for p in claim1 if len(p) >= 8 and p[4:8] == struct.pack('>I', monthly_wire.CLAIM_RSP))
        self.assertEqual(struct.unpack_from('>iB', reply0, 12), (0, 0))
        self.assertEqual(struct.unpack_from('>iB', reply1, 12), (0, 1))
        self.assertEqual(store.state.wallets['bound_points'], 1400)
        saved = self.path.read_bytes()
        monthly.handle_request(monthly_wire.CLAIM_REQ, body_request(monthly_wire.CLAIM_REQ, bytes([0]), 3))
        monthly.handle_request(monthly_wire.CLAIM_REQ, body_request(monthly_wire.CLAIM_REQ, bytes([1]), 4))
        self.assertEqual(self.path.read_bytes(), saved)
        reloaded = PurchaseStore(self.path, ACTOR, self.policies)
        self.assertEqual(reloaded.state.membership, store.state.membership)
        self.assertEqual(reloaded.state.monthly_welfare, store.state.monthly_welfare)

    def test_medal_new_seasons_query_batch_claim_and_challenge_recovery(self):
        store = PurchaseStore(self.path, ACTOR, self.policies, initial_wallets={'bound_points': 0})
        now = datetime(2027, 1, 1, 12, tzinfo=LOCAL_TIME).timestamp()
        store.wall_clock = lambda: now
        mall = Mall(store)
        for sid, mid in ((39, 0), (1014, 1001)):
            packets = native_medals.handle_request(
                mall, medal_wire.QUERY_REQ,
                body_request(medal_wire.QUERY_REQ, struct.pack('>ii', sid, mid)))
            reply = next(p for p in packets if len(p) >= 8 and p[4:8] == struct.pack('>I', medal_wire.QUERY_RSP))
            self.assertEqual(struct.unpack_from('>iii', reply, 12), (sid, mid, 0))

        proposed = copy.deepcopy(store.state)
        proposed.medals['39.0'] = dict(tier=2, experience=1000, claimed={})
        store._commit(proposed)
        size_before = len(store.state.items)
        wallets_before = copy.deepcopy(store.state.wallets)
        packets = native_medals.handle_request(
            mall, medal_wire.REWARD_REQ,
            body_request(medal_wire.REWARD_REQ, struct.pack('>iiiBBB', 39, 0, 0, 1, 1, 1)))
        rewards = [p for p in packets if len(p) >= 8 and p[4:8] == struct.pack('>I', medal_wire.REWARD_RSP)]
        self.assertGreaterEqual(len(rewards), 1)
        self.assertTrue(all(struct.unpack_from('>i', p, 20)[0] == 0 for p in rewards))
        self.assertTrue(store.state.medals['39.0']['claimed'])
        self.assertTrue(len(store.state.items) > size_before or store.state.wallets != wallets_before)
        native_medals.validate(store.state.medals)
        saved = self.path.read_bytes()
        repeat = native_medals.handle_request(
            mall, medal_wire.REWARD_REQ,
            body_request(medal_wire.REWARD_REQ, struct.pack('>iiiBBB', 39, 0, 0, 1, 1, 1), 2))
        repeat_rewards = [p for p in repeat if len(p) >= 8 and p[4:8] == struct.pack('>I', medal_wire.REWARD_RSP)]
        self.assertEqual(len(repeat_rewards), len(rewards))
        self.assertEqual(self.path.read_bytes(), saved)
        PurchaseStore(self.path, ACTOR, self.policies)

        native_medals.validate({'39.0': dict(tier=3, experience=0, claimed={})})
        with self.assertRaises(ValueError):
            native_medals.validate({'1012.1001': dict(tier=3, experience=0, claimed={})})

        proposed = copy.deepcopy(store.state)
        proposed.welfare = welfare_state.initial()
        welfare_state.register(proposed.welfare, datetime(2027, 1, 1).date())
        proposed.welfare['claimed_day'] = 20270101
        proposed.welfare['history']['calendar.signin.20270101'] = welfare_wire.build_signin().hex()
        store._commit(proposed)
        challenges.initial(store)
        self.assertEqual(store.state.medal_challenges.get('6288'), challenges.COMPLETE)
        self.assertEqual(store.state.medal_challenges.get('6327'), challenges.COMPLETE)
        saved = self.path.read_bytes()
        with patch('native_inventory_store.atomic_replace', side_effect=OSError('disk failed')):
            with self.assertRaisesRegex(OSError, 'disk failed'):
                challenges.handle_request(
                    mall, challenges.REWARD_REQ,
                    body_request(challenges.REWARD_REQ, struct.pack('>i', 6288)))
        self.assertEqual(self.path.read_bytes(), saved)
        self.assertEqual(store.state.medal_challenges['6288'], challenges.COMPLETE)
        self.assertNotIn('1014.1001', store.state.medals)
        packets = challenges.handle_request(
            mall, challenges.REWARD_REQ,
            body_request(challenges.REWARD_REQ, struct.pack('>i', 6288)))
        reply = next(p for p in packets if len(p) >= 8 and p[4:8] == struct.pack('>I', challenges.REWARD_RSP))
        self.assertEqual(struct.unpack_from('>ii', reply, 12), (6288, 0))
        self.assertEqual(store.state.medal_challenges['6288'], challenges.CLAIMED)
        self.assertEqual(store.state.medals['1014.1001']['experience'], 50)
        saved = self.path.read_bytes()
        challenges.handle_request(
            mall, challenges.REWARD_REQ,
            body_request(challenges.REWARD_REQ, struct.pack('>i', 6288), 2))
        self.assertEqual(self.path.read_bytes(), saved)

    def test_medal_batch_claim_succeeds_for_first_level_free_track_and_rolls_back(self):
        store = PurchaseStore(self.path, ACTOR, self.policies, initial_wallets={'bound_silver': 0})
        now = datetime(2027, 1, 1, 12, tzinfo=LOCAL_TIME).timestamp()
        store.wall_clock = lambda: now
        mall = Mall(store)
        proposed = copy.deepcopy(store.state)
        proposed.medals['39.0'] = dict(tier=0, experience=50, claimed={})
        proposed.medals['1014.1001'] = dict(tier=0, experience=50, claimed={})
        store._commit(proposed)
        request = body_request(medal_wire.REWARD_REQ, struct.pack('>iiiBBB', 39, 0, 0, 1, 1, 1))
        wallets_before = copy.deepcopy(store.state.wallets)
        items_before = copy.deepcopy(store.state.items)
        packets = native_medals.handle_request(mall, medal_wire.REWARD_REQ, request)
        rewards = [p for p in packets if len(p) >= 8 and p[4:8] == struct.pack('>I', medal_wire.REWARD_RSP)]
        self.assertEqual([struct.unpack_from('>iiiiBBB', p, 12) for p in rewards],
                         [(39, 0, 0, 1, 1, 0, 0)])
        self.assertEqual(store.state.medals['39.0']['claimed'], {'1': 1})
        self.assertTrue(store.state.wallets != wallets_before or store.state.items != items_before)
        native_medals.validate(store.state.medals)
        saved = self.path.read_bytes()
        repeat = native_medals.handle_request(
            mall, medal_wire.REWARD_REQ,
            body_request(medal_wire.REWARD_REQ, struct.pack('>iiiBBB', 39, 0, 0, 1, 1, 1), 2))
        repeat_rewards = [p for p in repeat if len(p) >= 8 and p[4:8] == struct.pack('>I', medal_wire.REWARD_RSP)]
        self.assertEqual([struct.unpack_from('>iiiiBBB', p, 12) for p in repeat_rewards],
                         [(39, 0, 0, 1, 1, 0, 0)])
        self.assertEqual(self.path.read_bytes(), saved)

        failure_request = body_request(medal_wire.REWARD_REQ, struct.pack('>iiiBBB', 1014, 1001, 0, 1, 1, 1))
        with patch('native_inventory_store.atomic_replace', side_effect=OSError('batch write failed')):
            with self.assertRaisesRegex(OSError, 'batch write failed'):
                native_medals.handle_request(mall, medal_wire.REWARD_REQ, failure_request)
        self.assertEqual(self.path.read_bytes(), saved)
        self.assertEqual(store.state.medals['1014.1001']['claimed'], {})
        packets = native_medals.handle_request(mall, medal_wire.REWARD_REQ, failure_request)
        rewards = [p for p in packets if len(p) >= 8 and p[4:8] == struct.pack('>I', medal_wire.REWARD_RSP)]
        self.assertEqual([struct.unpack_from('>iiiiBBB', p, 12) for p in rewards],
                         [(1014, 1001, 0, 1, 1, 0, 0)])
        self.assertEqual(store.state.medals['1014.1001']['claimed'], {'1': 1})
        self.assertEqual(PurchaseStore(self.path, ACTOR, self.policies).state.medals, store.state.medals)

    def test_medal_initial_level_one_tracks_and_experience_boundaries(self):
        now = datetime(2027, 1, 1, 12, tzinfo=LOCAL_TIME).timestamp()

        def new_store(name):
            store = PurchaseStore(Path(self.temp.name) / (name + '.json'), ACTOR, self.policies,
                                  initial_wallets={'bound_silver': 0})
            store.wall_clock = lambda: now
            return store

        def claim_all(store, sid, mid, seq=1):
            return native_medals.handle_request(
                Mall(store), medal_wire.REWARD_REQ,
                body_request(medal_wire.REWARD_REQ,
                             struct.pack('>iiiBBB', sid, mid, 0, 1, 1, 1), seq))

        def rewards(packets):
            return [struct.unpack_from('>iiiiBBB', p, 12) for p in packets
                    if len(p) >= 31 and p[4:8] == struct.pack('>I', medal_wire.REWARD_RSP)]

        self.assertEqual(native_medals.required_experience('39.0', 1), 0)
        self.assertEqual(native_medals.required_experience('1014.1001', 1), 0)
        self.assertEqual([native_medals.current_level('39.0', value) for value in (0, 99, 100, 199, 200, 5000)],
                         [1, 1, 2, 2, 3, 50])
        self.assertEqual([native_medals.current_level('1014.1001', value) for value in (0, 199, 200, 399, 400)],
                         [1, 1, 2, 2, 3])

        # 存档里没有任何战令记录：0经验按1级处理，可领1级免费档。
        store = new_store('missing')
        out = claim_all(store, 39, 0)
        self.assertEqual(rewards(out), [(39, 0, 0, 1, 1, 0, 0)])
        self.assertEqual(store.state.medals['39.0'], dict(tier=0, experience=0, claimed={'1': 1}))
        native_medals.validate(store.state.medals)
        self.assertEqual(rewards(claim_all(store, 39, 0, 2)), [(39, 0, 0, 1, 1, 0, 0)])

        # 只有0经验、没有1级已领记录（claimed为空）时同样可领；三档标志分别结算已解锁档位。
        for tier, mask in ((0, 1), (2, 3), (3, 7)):
            with self.subTest(tier=tier):
                store = new_store(f'tier{tier}')
                proposed = copy.deepcopy(store.state)
                proposed.medals['39.0'] = dict(tier=tier, experience=0, claimed={})
                store._commit(proposed)
                native_medals.validate(store.state.medals)
                out = claim_all(store, 39, 0)
                self.assertEqual(rewards(out),
                                 [(39, 0, 0, 1, mask & 1, (mask >> 1) & 1, (mask >> 2) & 1)])
                self.assertEqual(store.state.medals['39.0']['claimed'], {'1': mask})
                native_medals.validate(store.state.medals)

        # 0经验、三档全解锁时，单独只选免费/付费/精英任一档也能在一键领取中发出1级对应奖励。
        for flags, mask in (((1, 0, 0), 1), ((0, 1, 0), 2), ((0, 0, 1), 4)):
            with self.subTest(flags=flags):
                store = new_store('single_' + ''.join(map(str, flags)))
                proposed = copy.deepcopy(store.state)
                proposed.medals['39.0'] = dict(tier=3, experience=0, claimed={})
                store._commit(proposed)
                out = native_medals.handle_request(
                    Mall(store), medal_wire.REWARD_REQ,
                    body_request(medal_wire.REWARD_REQ,
                                 struct.pack('>iiiBBB', 39, 0, 0, *flags)))
                self.assertEqual(rewards(out),
                                 [(39, 0, 0, 1, mask & 1, (mask >> 1) & 1, (mask >> 2) & 1)])
                self.assertEqual(store.state.medals['39.0']['claimed'], {'1': mask})
                native_medals.validate(store.state.medals)

        # 达到上一级levelExp进入下一级：阈值等于与刚超过时都不提前放行下一级。
        cases = (('39.0', 39, 0, ((99, [1]), (100, [1, 2]), (199, [1, 2]), (200, [1, 2, 3]))),
                 ('1014.1001', 1014, 1001, ((199, [1]), (200, [1, 2]), (399, [1, 2]), (400, [1, 2, 3]))))
        for key, sid, mid, rows in cases:
            for experience, expected_levels in rows:
                with self.subTest(key=key, experience=experience):
                    store = new_store(f'{sid}_{mid}_{experience}')
                    proposed = copy.deepcopy(store.state)
                    proposed.medals[key] = dict(tier=0, experience=experience, claimed={})
                    store._commit(proposed)
                    out = claim_all(store, sid, mid)
                    self.assertEqual([row[3] for row in rewards(out)], expected_levels)
                    self.assertEqual(store.state.medals[key]['claimed'],
                                     {str(level): 1 for level in expected_levels})
                    native_medals.validate(store.state.medals)

        # validate 认可0经验1级已领，拒绝未达到2级阈值却记录2级已领。
        native_medals.validate({'39.0': dict(tier=0, experience=0, claimed={'1': 1}),
                                '1014.1001': dict(tier=2, experience=0, claimed={'1': 3})})
        with self.assertRaises(ValueError):
            native_medals.validate({'39.0': dict(tier=0, experience=99, claimed={'2': 1})})
        with self.assertRaises(ValueError):
            native_medals.validate({'1014.1001': dict(tier=0, experience=199, claimed={'2': 1})})


    def test_welfare_gift_three_categories_first_claim_idempotent_and_sync(self):
        store = PurchaseStore(self.path, ACTOR, self.policies,
                              initial_wallets={'points': 1000, 'bound_points': 0})
        clock = [datetime(2027, 1, 1, 16, 16, tzinfo=welfare_state.ZONE).timestamp()]
        store.wall_clock = lambda: clock[0]
        from achievement_state import record_login
        proposed = copy.deepcopy(store.state)
        for day in (30, 31, 1):
            record_login(proposed, datetime(2026 + (day == 1), 12 if day != 1 else 1, day, 12,
                                            tzinfo=welfare_state.ZONE).timestamp())
        store._commit(proposed)
        self.assertEqual(store.state.achievements['login_days'], 3)
        role = {'level': 170, 'career': 5}
        service = Welfare(Mall(store), role, 'a' * 32, lambda *a, **k: None, clock=lambda: clock[0])

        def counts():
            result = {}
            for item in store.state.items:
                result[item.template_id] = result.get(item.template_id, 0) + item.count
            return result

        def claim(gift_id, seq):
            return service.handle_request(welfare_wire.GIFT_CLAIM,
                                          welfare_request(welfare_wire.GIFT_CLAIM, seq, arg=gift_id))

        def result(packets):
            replies = [p for p in packets if len(p) >= 20
                       and p[4:8] == struct.pack('>I', welfare_wire.GIFT_CLAIM_RSP)]
            self.assertEqual(len(replies), 1)
            return struct.unpack_from('>ii', replies[0], 12), replies[0]

        service.initial()
        self.assertEqual(store.state.welfare_gifts['session'], 'a' * 32)

        # 登录礼·壹：累计登录第3天可领，首领会进事务并同步背包/货币/签到状态。
        packets = claim(17, 1)
        self.assertEqual(result(packets)[0], (17, 0))
        self.assertEqual(store.state.welfare_gifts['claimed'], [17])
        self.assertEqual(counts(), {9554009: 1, 18025000: 1, 2490057: 30})
        self.assertTrue(all(item.flags == 1 for item in store.state.items))
        mids = {int.from_bytes(p[4:8], 'big') for p in packets if len(p) >= 8}
        self.assertTrue({welfare_wire.GIFT_CLAIM_RSP, welfare_wire.DATA_RSP,
                         welfare_wire.IS_RSP} <= mids)
        self.assertIn(b'money', packets)

        # 相同请求重发回放原回执且不再发奖、不重存；换序号重复点同一礼包返回错误且不变更存档。
        saved = self.path.read_bytes()
        granted = counts()
        replay = service.handle_request(welfare_wire.GIFT_CLAIM,
                                        welfare_request(welfare_wire.GIFT_CLAIM, 1, arg=17))
        self.assertEqual(result(replay)[0], (17, 0))
        self.assertEqual(result(replay)[1], result(packets)[1])
        self.assertEqual(counts(), granted)
        self.assertEqual(self.path.read_bytes(), saved)
        duplicate = claim(17, 2)
        self.assertEqual(result(duplicate)[0], (17, -120008))
        self.assertEqual(counts(), granted)
        self.assertEqual(self.path.read_bytes(), saved)

        # 见面礼：在线0秒未达60秒拒绝；累计在线达60秒领壹，300秒领贰。
        self.assertEqual(result(claim(3, 3))[0], (3, -120008))
        self.assertEqual(counts(), granted)
        clock[0] += 60
        self.assertEqual(result(claim(3, 4))[0], (3, 0))
        after_first = counts()
        self.assertEqual(after_first[9554009] - granted[9554009], 1)
        self.assertEqual(after_first[40103050] - granted.get(40103050, 0), 4)
        self.assertEqual(result(claim(4, 5))[0], (4, -120008))
        clock[0] += 240
        self.assertEqual(result(claim(4, 6))[0], (4, 0))
        after_second = counts()
        self.assertEqual(after_second[88006] - after_first.get(88006, 0), 1)
        self.assertEqual(after_second[18010100] - after_first.get(18010100, 0), 1)
        self.assertEqual(after_second[3000392] - after_first.get(3000392, 0), 38)

        # 等级礼按 GCT_LEVEL_RANGE 下限/上限识别：74~200档73级拒绝、74级首领成功。
        self.assertEqual(result(claim(51, 7))[0], (51, 0))
        role['level'] = 73
        self.assertEqual(result(claim(52, 8))[0], (52, -120008))
        role['level'] = 74
        self.assertEqual(result(claim(52, 9))[0], (52, 0))
        role['level'] = 200
        self.assertEqual(result(claim(68, 10))[0], (68, 0))
        self.assertEqual(store.state.welfare_gifts['claimed'], [3, 4, 17, 51, 52, 68])

        # 未配置的礼包类型（如周末礼）与未知编号一律拒绝。
        self.assertEqual(result(claim(8, 11))[0], (8, -120008))
        self.assertEqual(result(claim(999, 12))[0], (999, -120008))

        # 存档可重载通过校验，重登后重复领取仍幂等为错误且不再发奖。
        reloaded = PurchaseStore(self.path, ACTOR, self.policies)
        self.assertEqual(reloaded.state.welfare_gifts, store.state.welfare_gifts)
        restarted = Welfare(Mall(reloaded), role, 'b' * 32, lambda *a, **k: None,
                            clock=lambda: clock[0])
        repeat = restarted.handle_request(welfare_wire.GIFT_CLAIM,
                                          welfare_request(welfare_wire.GIFT_CLAIM, 1, arg=17))
        self.assertEqual(result(repeat)[0], (17, -120008))
        self.assertEqual(len(reloaded.state.welfare_gifts['claimed']), 6)

    def test_welfare_gift_condition_boundaries_and_failed_save_rollback(self):
        store = PurchaseStore(self.path, ACTOR, self.policies,
                              initial_wallets={'points': 1000, 'bound_points': 0})
        clock = [datetime(2027, 1, 1, 16, 16, tzinfo=welfare_state.ZONE).timestamp()]
        store.wall_clock = lambda: clock[0]
        from achievement_state import record_login
        proposed = copy.deepcopy(store.state)
        record_login(proposed, clock[0])
        store._commit(proposed)
        self.assertEqual(store.state.achievements['login_days'], 1)
        role = {'level': 170, 'career': 5}
        service = Welfare(Mall(store), role, 'a' * 32, lambda *a, **k: None, clock=lambda: clock[0])
        service.initial()

        def claim(gift_id, seq):
            return service.handle_request(welfare_wire.GIFT_CLAIM,
                                          welfare_request(welfare_wire.GIFT_CLAIM, seq, arg=gift_id))

        def result(packets):
            replies = [p for p in packets if len(p) >= 20
                       and p[4:8] == struct.pack('>I', welfare_wire.GIFT_CLAIM_RSP)]
            self.assertEqual(len(replies), 1)
            return struct.unpack_from('>ii', replies[0], 12)

        # 登录礼第1天只能领壹，第贰天礼需累计登录达到2天。
        self.assertEqual(result(claim(18, 1)), (18, -120008))
        proposed = copy.deepcopy(store.state)
        record_login(proposed, clock[0] + 86400)
        store._commit(proposed)
        self.assertEqual(result(claim(18, 2)), (18, 0))
        self.assertEqual(store.state.welfare_gifts['claimed'], [18])

        # 磁盘保存失败整笔回滚：不记账、不发物品、不写盘；同包重试只发一次。
        proposed = copy.deepcopy(store.state)
        record_login(proposed, clock[0] + 2 * 86400)
        store._commit(proposed)
        saved = self.path.read_bytes()
        with patch('native_inventory_store.atomic_replace', side_effect=OSError('disk failed')):
            failed = claim(17, 3)
        self.assertEqual(result(failed), (17, -120008))
        self.assertEqual(store.state.welfare_gifts['claimed'], [18])
        self.assertEqual(sum(i.count for i in store.state.items if i.template_id == 9554009), 0)
        self.assertEqual(self.path.read_bytes(), saved)
        retry = claim(17, 3)
        self.assertEqual(result(retry), (17, 0))
        self.assertEqual(store.state.welfare_gifts['claimed'], [17, 18])
        self.assertEqual(sum(i.count for i in store.state.items if i.template_id == 9554009), 1)
        granted = sorted((i.template_id, i.count, i.flags) for i in store.state.items)

        # 满包时整笔回滚，不写已领标记；腾出空间后重试成功。
        store.state.items = [NormalItem(9554009, 100 + i, 1, i, flags=1)
                             for i in range(store.state.bag_slots)]
        full_saved = self.path.read_bytes()
        full = claim(19, 4)
        self.assertEqual(result(full), (19, -120008))
        self.assertEqual(store.state.welfare_gifts['claimed'], [17, 18])
        self.assertEqual(self.path.read_bytes(), full_saved)
        store.state.items = []
        ok = claim(19, 5)
        self.assertEqual(result(ok), (19, 0))
        self.assertEqual(store.state.welfare_gifts['claimed'], [17, 18, 19])
        self.assertIn((18025000, 1, 1), [(i.template_id, i.count, i.flags) for i in store.state.items])
        self.assertTrue(granted)
        valid = PurchaseStore(self.path, ACTOR, self.policies)
        self.assertEqual(valid.state.welfare_gifts['claimed'], [17, 18, 19])


    def test_welfare_gift_state_sync_login_panel_claim_reload_and_role_switch(self):
        store = PurchaseStore(self.path, ACTOR, self.policies,
                              initial_wallets={'points': 1000, 'bound_points': 0})
        clock = [datetime(2027, 1, 1, 16, 16, tzinfo=welfare_state.ZONE).timestamp()]
        store.wall_clock = lambda: clock[0]
        from achievement_state import record_login
        proposed = copy.deepcopy(store.state)
        for day in (30, 31, 1):
            record_login(proposed, datetime(2026 + (day == 1), 12 if day != 1 else 1, day, 12,
                                            tzinfo=welfare_state.ZONE).timestamp())
        store._commit(proposed)
        role = {'level': 170, 'career': 5}
        service = Welfare(Mall(store), role, 'a' * 32, lambda *a, **k: None, clock=lambda: clock[0])

        def gift_claim(gift_id, seq):
            return service.handle_request(welfare_wire.GIFT_CLAIM,
                                          welfare_request(welfare_wire.GIFT_CLAIM, seq, arg=gift_id))

        def sync_state(packets):
            rows = [p for p in packets if len(p) >= 8
                    and p[4:8] == struct.pack('>I', welfare_wire.GIFT_STATE_SYNC)]
            self.assertEqual(len(rows), 1)
            body = rows[0][12:]
            self.assertEqual(len(body), welfare_wire.GIFT_RECORDS * 5 + 28)
            records = [struct.unpack_from('>Bi', body, i * 5) for i in range(welfare_wire.GIFT_RECORDS)]
            fields = struct.unpack_from('>7i', body, welfare_wire.GIFT_RECORDS * 5)
            return records, fields, rows[0]

        def panel_open(name=welfare_wire.PANEL_NAME):
            text = name + b'\x00'
            body = struct.pack('>I', len(text)) + text + b'\x00' * 16
            return struct.pack('>IIIIQI', 28 + len(body), welfare_wire.PANEL_OPEN, 0, 500,
                               ACTOR, welfare_wire.PANEL_OPEN) + body

        # 登录进入：下发全量0x514b，全部未领，进度字段带登录天数/在线秒数。
        initial = service.initial()
        records, fields, _ = sync_state(initial)
        self.assertTrue(all(flag == 0 for flag, _ in records))
        self.assertEqual(fields[1], 0)
        self.assertEqual(fields[2], 3)
        self.assertEqual(fields[4], int(clock[0]))

        # 领取登录礼·壹后，回包含新0x514b：17已领，18未领（混杂状态）。
        claimed = gift_claim(17, 1)
        records, fields, _ = sync_state(claimed)
        self.assertEqual(records[17][0], 1)
        self.assertEqual(records[18][0], 0)
        self.assertEqual(records[3][0], 0)

        # 打开天涯有礼面板0x402：主动回灌0x514b；其它面板请求不拦截。
        panel = service.handle_request(welfare_wire.PANEL_OPEN, panel_open())
        self.assertIsNotNone(panel)
        records, fields, _ = sync_state(panel)
        self.assertEqual(records[17][0], 1)
        self.assertEqual(records[18][0], 0)
        self.assertIsNone(service.handle_request(welfare_wire.PANEL_OPEN, panel_open(b'QSUIOtherPanel')))

        # 再领见面礼·壹与等级礼礼包后，混杂状态正确；在线秒数进入同步包。
        clock[0] += 60
        claimed = gift_claim(3, 2)
        records, fields, _ = sync_state(claimed)
        self.assertEqual(records[3][0], 1)
        self.assertEqual(records[4][0], 0)
        self.assertEqual(fields[1], 60)
        claimed = gift_claim(51, 3)
        records, fields, _ = sync_state(claimed)
        self.assertEqual(records[51][0], 1)
        self.assertEqual(records[52][0], 0)
        self.assertEqual(records[17][0], 1)
        self.assertEqual(records[3][0], 1)
        expected = {3, 17, 51}

        # 重载存档且新会话（切换角色回来/重登）：initial 下发同一已领集合。
        reloaded = PurchaseStore(self.path, ACTOR, self.policies)
        restarted = Welfare(Mall(reloaded), role, 'b' * 32, lambda *a, **k: None,
                            clock=lambda: clock[0])
        records, fields, _ = sync_state(restarted.initial())
        self.assertEqual({i for i, (flag, _) in enumerate(records) if flag}, expected)
        self.assertTrue(all(records[i][0] == 0 for i in (4, 18, 52, 68)))
        self.assertEqual(fields[2], 3)

        # 切到其他角色再切回（再次新会话载入同一角色存档）：initial 仍保持已领状态。
        switched = Welfare(Mall(reloaded), role, 'c' * 32, lambda *a, **k: None,
                           clock=lambda: clock[0])
        records, _, _ = sync_state(switched.initial())
        self.assertEqual({i for i, (flag, _) in enumerate(records) if flag}, expected)
        panel = switched.handle_request(welfare_wire.PANEL_OPEN, panel_open())
        records, _, _ = sync_state(panel)
        self.assertEqual({i for i, (flag, _) in enumerate(records) if flag}, expected)


if __name__ == '__main__':
    unittest.main()
