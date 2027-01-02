"""周目标使用真实临时背包存档，验证领取、迁移、重送与失败回滚。"""
from pathlib import Path
import copy
from datetime import datetime
import json
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1]), str(HERE.parent / 'mall')]
from native_purchase_store import PurchaseStore
from native_mall_catalog import MallCatalog
from native_weekly_calendar import WeeklyCalendar
from weekly_calendar_state import record_stat, week_start, LOCAL_TIME
import calendar_protocol as wire
from emulate_empty_actor import CPU, OUTPUT

ACTOR = 281475032260659
NOW = 1794400000


def request(mid, value, sequence=1, actor=ACTOR):
    return struct.pack('>IIIIQIi', 32, mid, 0, sequence, actor, mid, value)


class Mall:
    def __init__(self, store):
        self.store = store
        self.actor = store.actor

    def _restore(self):
        pass

    def snapshot_packets(self):
        return []

    def money(self):
        return wire.response(0x6cd, bytes(8))


class WeeklyService(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.policies = MallCatalog().policies

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'role.json'
        self.store = PurchaseStore(self.path, ACTOR, self.policies,
                                   initial_wallets={'points': 1000, 'bound_points': 1000, 'score': 1000},
                                   wall_clock=lambda: NOW)
        self.events = []
        self.service = WeeklyCalendar(Mall(self.store), {'level': 150, 'career': 5}, 'a' * 32,
                                      lambda kind, **kw: self.events.append((kind, kw)), clock=lambda: NOW)

    def fund_fishing(self, amount):
        proposed = copy.deepcopy(self.store.state)
        record_stat(proposed, 7500, amount, 150, NOW, self.service.catalog)
        self.store._commit(proposed)

    def test_query_original_decoder_and_current_level_bracket(self):
        packets = self.service.handle_request(wire.WEEKLY_REQ, request(wire.WEEKLY_REQ, 77))
        reply = next(p for p in packets if int.from_bytes(p[4:8], 'big') == wire.WEEKLY_RSP)
        cpu = CPU(reply[12:])
        self.assertEqual(cpu.run(0x3abb3e0), (0, len(reply) - 12))
        self.assertEqual(self.store.state.weekly_calendar['level_min'], 146)
        self.assertEqual(self.store.state.weekly_calendar['level_max'], 150)
        self.assertEqual(self.store.state.weekly_calendar['week'], week_start(NOW))
        self.assertTrue(self.path.exists())
        self.service.role['level'] = 151
        self.service.handle_request(wire.WEEKLY_REQ, request(wire.WEEKLY_REQ, 88))
        self.assertEqual(self.store.state.weekly_calendar['level_min'], 151)
        self.assertEqual(self.store.state.weekly_calendar['level_max'], 155)
        reloaded = PurchaseStore(self.path, ACTOR, self.policies, wall_clock=lambda: NOW)
        self.assertEqual((reloaded.state.weekly_calendar['level_min'],
                          reloaded.state.weekly_calendar['level_max']), (151, 155))

    def test_unassigned_guhong_goals_are_hidden_and_cannot_be_claimed(self):
        proposed = copy.deepcopy(self.store.state)
        progress = self.service.prepare(proposed)
        row = self.service.catalog['goals']['20391']
        self.assertEqual((row['iSGuhong'], row['IsWeeklyDefault']), (1, False))
        for stat in row['iRelatedSttArray']:
            record_stat(proposed, stat, row['iSttReqValue'], 150, NOW, self.service.catalog)
        self.store._commit(proposed)
        self.assertNotIn(20391, {r['iId'] for r in self.service.goals(progress)})
        before = self.path.read_bytes()
        packets = self.service.handle_request(wire.WEEKLY_COMPLETE_REQ, request(wire.WEEKLY_COMPLETE_REQ, 20391))
        self.assertLess(struct.unpack_from('>i', packets[0], 16)[0], 0)
        self.assertEqual(self.path.read_bytes(), before)

    def test_original_four_defaults_are_assigned_with_exact_native_reward_mapping(self):
        packets = self.service.handle_request(wire.WEEKLY_REQ, request(wire.WEEKLY_REQ, 0))
        packet = next(p for p in packets if int.from_bytes(p[4:8], 'big') == wire.WEEKLY_RSP)
        cpu = CPU(packet[12:])
        self.assertEqual(cpu.run(0x3abb3e0), (0, len(packet) - 12))
        self.assertEqual(cpu.read(OUTPUT + 0xdd4, 4), 4)
        rows = [(cpu.read(OUTPUT + 0xdd8 + i * 8, 4), cpu.read(OUTPUT + 0xddc + i * 8, 4)) for i in range(4)]
        self.assertEqual(rows, [(20771, 1803102), (20811, 1803110), (20831, 1803582), (20841, 1803108)])
        goals = {r['iId'] for r in self.service.goals(self.store.state.weekly_calendar)}
        self.assertTrue({row[0] for row in rows} <= goals)
        self.assertNotIn(20631, goals)
        self.assertNotIn(20391, goals)
        before = self.path.read_bytes()
        for identity, _ in rows:
            packets = self.service.handle_request(wire.WEEKLY_COMPLETE_REQ, request(wire.WEEKLY_COMPLETE_REQ, identity))
            self.assertLess(struct.unpack_from('>i', packets[0], 16)[0], 0)
        self.assertEqual(self.path.read_bytes(), before)

    def test_default_reward_save_failure_rolls_back_item_experience_and_claim_receipt(self):
        proposed = copy.deepcopy(self.store.state)
        record_stat(proposed, 4180, 1, 150, NOW, self.service.catalog)
        self.store._commit(proposed)
        before, saved = copy.deepcopy(self.store.state), self.path.read_bytes()
        raw = request(wire.WEEKLY_COMPLETE_REQ, 20831)
        with patch('native_inventory_store.atomic_replace', side_effect=OSError('test default disk failure')):
            self.service.handle_request(wire.WEEKLY_COMPLETE_REQ, raw)
        self.assertEqual(self.store.state, before)
        self.assertEqual(self.path.read_bytes(), saved)
        self.service.handle_request(wire.WEEKLY_COMPLETE_REQ, raw)
        self.assertEqual(self.store.state.weekly_calendar['experience'], 80)
        self.assertIn(20831, self.store.state.weekly_calendar['claimed'])
        self.assertEqual(sum(i.count for i in self.store.state.items if i.template_id == 18020005 and i.flags & 1), 100)

    def test_query_save_failure_returns_notice_without_changing_state(self):
        before = copy.deepcopy(self.store.state)
        with patch('native_purchase_store.os.replace', side_effect=OSError('test query disk failure')):
            packets = self.service.handle_request(wire.WEEKLY_REQ, request(wire.WEEKLY_REQ, 0))
        self.assertTrue(packets)
        self.assertEqual(self.store.state, before)
        self.assertFalse(self.path.exists())

    def test_date_windows_match_client_and_reject_inactive_goal_rewards(self):
        proposed = copy.deepcopy(self.store.state)
        progress = self.service.prepare(proposed)
        for identity in (20051, 20851):
            row = self.service.catalog['goals'][str(identity)]
            for stat in row['iRelatedSttArray']:
                record_stat(proposed, stat, row['iSttReqValue'], 150, NOW, self.service.catalog)
        self.store._commit(proposed)
        ids = {r['iId'] for r in self.service.goals(progress)}
        self.assertNotIn(20051, ids)
        self.assertNotIn(20851, ids)
        before = self.path.read_bytes()
        for identity in (20051, 20851):
            packets = self.service.handle_request(wire.WEEKLY_COMPLETE_REQ, request(wire.WEEKLY_COMPLETE_REQ, identity))
            self.assertLess(struct.unpack_from('>i', packets[0], 16)[0], 0)
        self.assertEqual(self.path.read_bytes(), before)
        start = datetime(2030, 1, 1, tzinfo=LOCAL_TIME).timestamp()
        for epoch, visible in ((start - 1, False), (start, True), (start + 86400, True), (start + 86401, False)):
            self.service.clock = lambda: epoch
            self.assertEqual(20851 in {r['iId'] for r in self.service.goals(progress)}, visible)

    def test_claim_persists_and_duplicate_never_awards_twice(self):
        self.fund_fishing(1)
        inner = request(wire.WEEKLY_COMPLETE_REQ, 20251)
        packets = self.service.handle_request(wire.WEEKLY_COMPLETE_REQ, inner)
        reply = next(p for p in packets if int.from_bytes(p[4:8], 'big') == wire.WEEKLY_COMPLETE_RSP)
        cpu = CPU(reply[12:])
        self.assertEqual(cpu.run(0x38f3320), (0, 8))
        self.assertEqual([cpu.read(OUTPUT + i * 4, 4) for i in range(2)], [20251, 0])
        self.assertEqual(self.store.state.weekly_calendar['experience'], 25)
        before = self.path.read_bytes()
        self.service.handle_request(wire.WEEKLY_COMPLETE_REQ, inner)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.store.state.weekly_calendar['experience'], 25)
        loaded = PurchaseStore(self.path, ACTOR, self.policies, wall_clock=lambda: NOW)
        self.assertEqual(loaded.state.weekly_calendar['claimed'], [20251])
        packets = self.service.handle_request(wire.WEEKLY_COMPLETE_REQ, request(wire.WEEKLY_COMPLETE_REQ, 20251, 2))
        self.assertLess(struct.unpack_from('>i', packets[0], 16)[0], 0)

    def test_insufficient_progress_and_disk_failure_do_not_claim(self):
        self.service.handle_request(wire.WEEKLY_REQ, request(wire.WEEKLY_REQ, 0))
        before = self.path.read_bytes()
        self.service.handle_request(wire.WEEKLY_COMPLETE_REQ, request(wire.WEEKLY_COMPLETE_REQ, 20251))
        self.assertEqual(self.path.read_bytes(), before)
        self.fund_fishing(1)
        before = self.path.read_bytes()
        with patch('native_inventory_store.atomic_replace', side_effect=OSError('disk failed')):
            packets = self.service.handle_request(wire.WEEKLY_COMPLETE_REQ, request(wire.WEEKLY_COMPLETE_REQ, 20251))
        self.assertLess(struct.unpack_from('>i', packets[0], 16)[0], 0)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.store.state.weekly_calendar['claimed'], [])
        self.assertEqual(self.store.state.weekly_calendar['experience'], 0)

    def test_schema27_migrates_only_in_memory(self):
        self.store._commit(self.store.state)
        doc = json.loads(self.path.read_bytes())
        doc['version'] = 27
        fields27 = {'schema', 'version', 'actor_id', 'bag_slots', 'saved_at', 'items', 'powers',
                    'cooldowns', 'wallets', 'receipts', 'next_guid', 'equipped', 'fashion_owned',
                    'fashion_sets', 'fashion_active', 'gm_history', 'shenbing', 'shenbing_history',
                    'cultivation', 'cultivation_history', 'travel', 'identity', 'installed_bags',
                    'bag_expansion_history', 'skill_books', 'shenbing_runtime', 'xinfa_fragments',
                    'fitting_lottery', 'fashion_encore'}
        doc = {key: value for key, value in doc.items() if key in fields27}
        del doc['cultivation']['affix']
        self.path.write_text(json.dumps(doc), encoding='utf8')
        before = self.path.read_bytes()
        loaded = PurchaseStore(self.path, ACTOR, self.policies, wall_clock=lambda: NOW)
        self.assertEqual(loaded.state.weekly_calendar['week'], 0)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(loaded.state.wallets, self.store.state.wallets)
        self.assertEqual(loaded.state.fashion_encore, self.store.state.fashion_encore)

    def test_level_reward_includes_original_currencies_and_actor_experience(self):
        proposed = copy.deepcopy(self.store.state)
        self.service.prepare(proposed)['experience'] = 100
        self.store._commit(proposed)
        inner = request(wire.WEEKLY_REWARD_REQ, 2110)
        packets = self.service.handle_request(wire.WEEKLY_REWARD_REQ, inner)
        self.assertEqual(self.store.state.weekly_calendar['rewards'], [2110])
        self.assertEqual(self.store.state.wallets['native_money_6'], 2000)
        self.assertEqual(self.store.state.wallets['tiankui'], 2000)
        self.assertNotIn('4294', self.store.state.weekly_calendar['statistics'])
        self.assertEqual(self.store.state.actor_experience['current'], 600000)
        exp = next(p for p in packets if int.from_bytes(p[4:8], 'big') == 0xd35)
        cpu = CPU(exp[12:])
        self.assertEqual(cpu.run(0x3a8e7d0), (0, 32))
        self.assertEqual(cpu.read(OUTPUT, 4), 150)
        self.assertEqual(cpu.read(OUTPUT + 4, 8), 600000)
        before = self.path.read_bytes()
        self.service.handle_request(wire.WEEKLY_REWARD_REQ, inner)
        self.assertEqual(self.path.read_bytes(), before)
        loaded = PurchaseStore(self.path, ACTOR, self.policies, wall_clock=lambda: NOW)
        later = copy.deepcopy(loaded.state)
        from weekly_calendar_state import prepare
        prepare(later, 150, NOW + 7 * 86400, self.service.catalog)
        self.assertEqual(later.actor_experience['current'], 600000)

    def test_unbound_level_projection_rejects_entire_reward(self):
        from gm_online_level import xp_thresholds
        proposed = copy.deepcopy(self.store.state)
        self.service.prepare(proposed)['experience'] = 100
        proposed.actor_experience = dict(level=150, current=xp_thresholds()[(5, 150)]-1, extra=0, extra_ratio=0)
        self.store._commit(proposed)
        before = self.path.read_bytes()
        packets = self.service.handle_request(wire.WEEKLY_REWARD_REQ, request(wire.WEEKLY_REWARD_REQ, 2110))
        self.assertLess(struct.unpack_from('>i', packets[0], 16)[0], 0)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.store.state.weekly_calendar['rewards'], [])

    def test_cross_week_retransmission_never_reclaims_new_week(self):
        self.fund_fishing(1)
        inner = request(wire.WEEKLY_COMPLETE_REQ, 20251)
        self.service.handle_request(wire.WEEKLY_COMPLETE_REQ, inner)
        self.service.clock = lambda: NOW + 7 * 86400
        self.service.handle_request(wire.WEEKLY_COMPLETE_REQ, inner)
        self.assertEqual(self.store.state.weekly_calendar['experience'], 0)
        self.assertEqual(self.store.state.weekly_calendar['claimed'], [])
        self.assertEqual(self.store.state.weekly_calendar['week'], week_start(NOW + 7 * 86400))
        self.assertEqual(len(self.store.state.weekly_calendar['history']), 1)
        self.assertEqual(self.service.poll_replies(), [])


if __name__ == '__main__':
    unittest.main()
