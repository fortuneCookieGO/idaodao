"""真实角色、Skills和临时存档：跨级领奖、中断恢复与不重复发奖。"""
import copy
from pathlib import Path
import struct
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parents[2]), str(Path(__file__).resolve().parent.parent)]
import test_career_session_integration as fixtures
from actor_experience_state import credit, view
from actor_experience_rewards import KIND, validate_journals
from gm_online_level import xp_thresholds
from native_items import NormalItem
from native_purchase_store import Offer
from native_role_store import load_roles, save_roles

NOW = 1794400000


class ExperienceArithmetic(unittest.TestCase):
    def test_exact_threshold_multiple_levels_and_extra_values(self):
        state = SimpleNamespace(actor_experience=dict(level=1, current=500, extra=17, extra_ratio=4), gm_history={})
        role = dict(level=1, career=5)
        credit(state, role, 500)
        self.assertEqual(state.actor_experience, dict(level=2, current=0, extra=17, extra_ratio=4))
        state.actor_experience = dict(level=1, current=500, extra=17, extra_ratio=4)
        credit(state, role, 3677)
        self.assertEqual(state.actor_experience, dict(level=3, current=177, extra=17, extra_ratio=4))

    def test_cap_and_pending_or_mismatched_role_keep_old_experience(self):
        state = SimpleNamespace(actor_experience=dict(level=200, current=0, extra=0, extra_ratio=0), gm_history={})
        before = copy.deepcopy(state.actor_experience)
        with self.assertRaises(ValueError):
            credit(state, dict(level=200, career=5), xp_thresholds()[(5, 200)])
        self.assertEqual(state.actor_experience, before)
        with self.assertRaises(ValueError):
            view(state, dict(level=199, career=5))
        state.gm_history = {'pending': dict(result={'_pending_role_write': True})}
        with self.assertRaises(ValueError):
            credit(state, dict(level=200, career=5), 1)
        self.assertEqual(state.actor_experience, before)


class ExperienceTransactions(unittest.TestCase):
    def setUp(self):
        self.base = fixtures.CareerSessionTests()
        self.base.setUp()
        self.addCleanup(self.base.tearDown)
        role = dict(self.base.session.roles.roles[0], career=5, level=110)
        save_roles(self.base.root / 'offline_roles.json', [role])
        self.c = self.base.fresh()
        self.base.login(self.c)
        self.base.select(self.c, self.c.roles.roles[0])
        self.c.scene_ready = True
        self.mall = self.c.active[2]
        self.mall.store.wall_clock = lambda: NOW
        for service in (self.c.calendar.daily, self.c.calendar.weekly, self.c.calendar.force_quick,
                        self.c.calendar.force, self.c.calendar.activity):
            service.clock = lambda: NOW
        self.c.calendar.initial()
        proposed = copy.deepcopy(self.mall.store.state)
        self.mall.store._deliver(proposed, Offer('xp-test', 9554047, 3, 'points', 0, 1), 1)
        proposed.actor_experience = dict(level=110, current=xp_thresholds()[(5, 110)] - 100, extra=23, extra_ratio=7)
        proposed.powers = {key: (maximum // (2 if key == 0 else 3), maximum)
                           for key, (_, maximum) in proposed.powers.items()}
        self.mall.store._commit(proposed)
        self.mall._restore()
        self.slot = next(i.position for i in self.mall.store.state.items if type(i) is NormalItem and i.template_id == 9554047)
        self.old = copy.deepcopy(self.mall.store.state)
        self.old_powers = copy.deepcopy(self.old.powers)

    def daily_request(self, sequence=1):
        body = struct.pack('>BBHBIHHHi', 3, 2, self.slot, 0, 0, 1, 0, 0, 77)
        return struct.pack('>IIIIQI', 28 + len(body), 0x3e80, 0, sequence, self.mall.actor, 0x3e80) + body

    def use(self):
        return self.c.handle_request(0x3e80, self.daily_request())

    def assert_upgraded(self, level=111, current=399900):
        self.assertEqual(self.c.role['level'], level)
        self.assertEqual(load_roles(self.base.root / 'offline_roles.json')[0]['level'], level)
        self.assertEqual(self.c.active[0].profile['level'], level)
        self.assertEqual(self.c.active[0].entry_skills.profile['level'], level)
        self.assertEqual(self.c.active[1].profile['level'], level)
        self.assertEqual(self.mall.store.state.actor_experience, dict(level=level, current=current, extra=23, extra_ratio=7))
        self.assertFalse(self.c.experience.pending)
        self.assertEqual(next(i.count for i in self.mall.store.state.items if type(i) is NormalItem and i.template_id == 9554047), 2)

    def test_daily_upgrade_preserves_remaining_xp_caps_and_original_handlers(self):
        handlers = list(self.c.active)
        packets = self.use()
        self.assert_upgraded()
        self.assertEqual(self.c.active, handlers)
        level = next(p for p in packets if fixtures.op(p) == 0x551)
        self.assertEqual(struct.unpack('>iQiiQQQ', level[12:]),
                         (0, self.mall.actor, 111, 110, 399900, xp_thresholds()[(5, 111)], 0))
        xp = next(p for p in packets if fixtures.op(p) == 0xd35)
        self.assertEqual(struct.unpack('>iQQQi', xp[12:]), (111, 399900, xp_thresholds()[(5, 111)], 23, 7))
        self.assertNotIn(0x343, [fixtures.op(p) for p in packets])
        self.assertEqual(self.mall.store.state.daily_calendar['level'], 111)
        self.assertEqual(self.mall.store.state.daily_calendar['exp_pool'][5], 0)
        self.assertEqual(self.mall.store.state.weekly_calendar['level_max'], self.old.weekly_calendar['level_max'])
        for key in (0, 1):
            current, maximum = self.old_powers[key]
            target = self.mall.store.state.powers[key]
            self.assertEqual(target[0], (current * target[1] + maximum // 2) // maximum)
        saved = self.mall.store.path.read_bytes()
        self.use()
        self.assertEqual(self.mall.store.path.read_bytes(), saved)

    def test_weekly_reward_crosses_level_and_replay_does_not_award_again(self):
        weekly = self.c.calendar.weekly
        proposed = copy.deepcopy(self.mall.store.state)
        progress = weekly.prepare(proposed)
        reward = min(weekly.levels(progress), key=lambda row: row['from'])
        self.assertGreater(reward['ExpReward'], 100)
        progress['experience'] = reward['from']
        self.mall.store._commit(proposed)
        inner = struct.pack('>IIIIQIi', 32, 0x2014, 0, 1, self.mall.actor, 0x2014, reward['iId'])
        packets = self.c.handle_request(0x2014, inner)
        self.assertEqual(self.c.role['level'], 111)
        self.assertEqual(self.mall.store.state.actor_experience['current'], reward['ExpReward'] - 100)
        self.assertIn(reward['iId'], self.mall.store.state.weekly_calendar['rewards'])
        self.assertTrue(any(fixtures.op(p) == 0x551 for p in packets))
        saved = self.mall.store.path.read_bytes()
        self.c.handle_request(0x2014, inner)
        self.assertEqual(self.mall.store.path.read_bytes(), saved)

    def test_crossing_weekly_grade_refreshes_band_and_level200_rejects_whole_reward(self):
        from weekly_calendar_state import initial
        self.c.gm.level_handler(self.mall,self.c.role,dict(action='set_level',level=150),'d'*32)
        proposed=copy.deepcopy(self.mall.store.state)
        proposed.weekly_calendar=initial()
        proposed.actor_experience=dict(level=150,current=xp_thresholds()[(5,150)]-100,extra=23,extra_ratio=7)
        self.mall.store._commit(proposed)
        self.c.calendar.initial()
        self.use()
        self.assertEqual(self.c.role['level'],151)
        proposed=copy.deepcopy(self.mall.store.state)
        self.c.calendar.weekly.prepare(proposed)
        self.mall.store._commit(proposed)
        self.assertEqual((self.mall.store.state.weekly_calendar['level_min'],self.mall.store.state.weekly_calendar['level_max']),(151,155))
        self.c.gm.level_handler(self.mall,self.c.role,dict(action='set_level',level=200),'c'*32)
        proposed=copy.deepcopy(self.mall.store.state)
        proposed.actor_experience=dict(level=200,current=xp_thresholds()[(5,200)]-1,extra=23,extra_ratio=7)
        proposed.daily_calendar['exp_pool'][5]=10000
        self.mall.store._commit(proposed)
        self.c.calendar.daily.clock=lambda:NOW+1
        before=self.mall.store.path.read_bytes()
        packets=self.c.handle_request(0x3e80,self.daily_request(sequence=2))
        result=next(p for p in packets if fixtures.op(p)==0x3e81)
        self.assertNotEqual(struct.unpack_from('>i',result,13)[0],0)
        self.assertEqual(self.mall.store.path.read_bytes(),before)
        self.assertEqual(self.c.role['level'],200)

    def test_preflight_and_first_save_failure_keep_all_rewards_and_roles_untouched(self):
        raw = self.mall.store.path.read_bytes()
        roles = (self.base.root / 'offline_roles.json').read_bytes()
        with patch('native_level_projection.prepare', side_effect=ValueError('test profile failure')):
            self.use()
        self.assertEqual(self.mall.store.path.read_bytes(), raw)
        with patch('native_purchase_store.os.replace', side_effect=OSError('test first save failure')):
            self.use()
        self.assertEqual(self.mall.store.state, self.old)
        self.assertEqual(self.mall.store.path.read_bytes(), raw)
        self.assertEqual((self.base.root / 'offline_roles.json').read_bytes(), roles)
        self.use()
        self.assert_upgraded()

    def test_role_write_failure_commits_award_once_then_new_role_list_recovers(self):
        import os
        role_path = self.base.root / 'offline_roles.json'
        roles_before = role_path.read_bytes()
        replace = os.replace
        failed_replacements = []
        def fail_role_replace(source, target):
            if Path(target) == role_path:
                self.assertTrue(Path(source).is_file())
                failed_replacements.append((Path(source), Path(target)))
                raise OSError('test role atomic replace failure')
            return replace(source, target)
        with patch('native_role_store.os.replace', side_effect=fail_role_replace):
            self.use()
        self.assertEqual(len(failed_replacements), 1)
        self.assertEqual(role_path.read_bytes(), roles_before)
        from native_purchase_store import PurchaseStore
        cold = PurchaseStore(self.mall.store.path, self.mall.store.actor, self.mall.store.policies).state
        self.assertEqual(cold, self.mall.store.state)
        self.assertEqual(self.c.role['level'], 110)
        self.assertEqual(self.mall.store.state.actor_experience['level'], 111)
        self.assertTrue(self.c.experience.pending)
        powers = copy.deepcopy(self.mall.store.state.powers)
        new = self.base.fresh()
        roles = self.base.login(new)['roles']
        self.assertEqual(roles[0]['level'], 111)
        self.base.select(new, new.roles.roles[0])
        self.assertEqual(new.profile['level'], 111)
        self.assertEqual(new.active[2].store.state.powers, powers)
        self.assertEqual(new.active[2].store.state.actor_experience['current'], 399900)
        self.assertFalse(new.experience.pending)
        self.assertEqual(next(i.count for i in new.active[2].store.state.items if type(i) is NormalItem and i.template_id == 9554047), 2)

    def test_pending_clear_and_runtime_failure_recover_without_rescaling_or_regranting(self):
        commit = self.mall.store._commit
        def fail_clear(proposed):
            if any(row['result'].get('_kind') == KIND and not row['result']['_pending_role_write']
                   for row in proposed.gm_history.values()):
                raise OSError('test pending clear failure')
            return commit(proposed)
        with patch.object(self.mall.store, '_commit', side_effect=fail_clear):
            self.use()
        self.assertEqual(load_roles(self.base.root / 'offline_roles.json')[0]['level'], 111)
        self.assertTrue(self.c.experience.pending)
        powers = copy.deepcopy(self.mall.store.state.powers)
        with patch.object(self.c.active[0], 'update_profile', side_effect=ValueError('test runtime failure')):
            self.c.experience.poll()
        self.assertTrue(self.c.experience.pending)
        packets=self.c.experience.recover()
        level=next(p for p in packets if fixtures.op(p)==0x551)
        self.assertEqual(struct.unpack('>iQiiQQQ',level[12:])[2:4],(111,110))
        self.assert_upgraded()
        self.assertEqual(self.mall.store.state.powers, powers)

    def test_committed_upgrade_then_later_gm_and_old_reward_retry_keep_latest_level(self):
        with patch('actor_experience_rewards.save_roles', side_effect=OSError('test role write failure')):
            self.use()
        self.c.gm.level_handler(self.mall, self.c.role, dict(action='set_level', level=130), 'f' * 32)
        self.c.experience.recover()
        self.use()
        self.assertEqual(self.c.role['level'], 130)
        self.assertEqual(self.mall.store.state.actor_experience, {})
        self.assertEqual(next(i.count for i in self.mall.store.state.items if type(i) is NormalItem and i.template_id == 9554047), 2)
        self.assertFalse(self.c.experience.pending)

    def test_conflicting_role_and_corrupt_journal_cannot_be_recovered_as_success(self):
        with patch('actor_experience_rewards.save_roles', side_effect=OSError('test role write failure')):
            self.use()
        roles = load_roles(self.base.root / 'offline_roles.json')
        save_roles(self.base.root / 'offline_roles.json', [dict(roles[0], level=120)])
        self.c.handle_request(0xbe6, b'not a role detail request')
        self.assertEqual(load_roles(self.base.root / 'offline_roles.json')[0]['level'], 120)
        self.assertTrue(self.c.experience.pending)
        damaged = copy.deepcopy(self.mall.store.state)
        row = next(row for row in damaged.gm_history.values() if row['result'].get('_kind') == KIND)
        row['command']['token'] = 'a' * 32 + '.' + 'b' * 64
        with self.assertRaises(ValueError):
            validate_journals(damaged, self.mall.actor)

    def test_preexisting_role_conflict_refuses_entire_award_before_commit(self):
        roles=load_roles(self.base.root/'offline_roles.json')
        save_roles(self.base.root/'offline_roles.json',[dict(roles[0],level=120)])
        before=self.mall.store.path.read_bytes()
        self.use()
        self.assertEqual(self.mall.store.path.read_bytes(),before)
        self.assertEqual(self.mall.store.state,self.old)
        self.assertEqual(load_roles(self.base.root/'offline_roles.json')[0]['level'],120)

    def test_interrupted_explicit_gm_is_recovered_before_role_list_and_xp_initialization(self):
        commit=self.mall.store._commit
        def fail_final(proposed):
            if 'b'*32 in proposed.gm_history and not proposed.gm_history['b'*32]['result']['_pending_role_write']:
                raise OSError('test explicit GM final save failure')
            return commit(proposed)
        with patch.object(self.mall.store,'_commit',side_effect=fail_final),self.assertRaises(OSError):
            self.c.gm.level_handler(self.mall,self.c.role,dict(action='set_level',level=130),'b'*32)
        self.assertEqual(load_roles(self.base.root/'offline_roles.json')[0]['level'],130)
        self.assertEqual(self.mall.store.state.actor_experience['level'],110)
        new=self.base.fresh()
        self.assertEqual(self.base.login(new)['roles'][0]['level'],130)
        self.base.select(new,new.roles.roles[0])
        self.assertEqual(new.active[2].store.state.actor_experience,{})
        xp=next(p for p in new.calendar.initial()if fixtures.op(p)==0xd35)
        self.assertEqual(struct.unpack('>iQQQi',xp[12:])[:2],(130,0))
        new.scene_ready=True
        result,_=new.gm.level_handler(new.active[2],new.role,dict(action='set_level',level=130),'b'*32)
        self.assertFalse(result['requires_relogin'])


if __name__ == '__main__':
    unittest.main()
