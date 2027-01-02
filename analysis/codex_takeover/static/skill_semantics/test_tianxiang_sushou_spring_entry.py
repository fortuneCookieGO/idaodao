"""Real RAIN-earned Spring stacks consumed by an isolated SUSHOU Entry."""
import copy
import math
import unittest
from unittest.mock import patch

from static.skill_semantics import test_tianxiang_team_source as team_tests
import native_tianxiang_mechanics as tx


class SushouSpringEntryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        team_tests.TianxiangTeamTests.setUpClass()

    def ready_with_spring(self):
        team = team_tests.TianxiangTeamTests()
        source, target = team.ready()
        self.addCleanup(team.doCleanups)
        target_hp = target[1].store.state.powers[0]
        team.powers(target, {0: (1, target_hp[1])})
        team.cast(tx.STANCE)
        team.advance(1)
        team.cast(tx.RAIN, 2, target[2].actor)
        for _ in range(6):
            team.advance(.5)
            team.poll(source)
            team.poll(target)
        status = source[2].state['career_semantics']['7']['statuses']['spring_layers']
        self.assertEqual(status['layers'], 3)
        self.assertEqual(status['source'], tx.RAIN)
        return team, source, target

    def prepare_sushou(self, team, source):
        f, world, entry = source
        peer_hp = source[1].store.state.powers[0]
        team.powers(source, {0: (peer_hp[1] // 10, peer_hp[1])})
        other = team.target[1].store.state.powers[0]
        team.powers(team.target, {0: (other[1], other[1])})
        _, maximum = f.effect.powers[9]
        self.assertGreaterEqual(maximum, 20)
        f.effect.powers[9] = (20, maximum)
        return f, world, entry

    def test_actual_entry_consumes_three_spring_stacks_caps_heal_and_refund_and_replay(self):
        team, source, _ = self.ready_with_spring()
        f, world, entry = self.prepare_sushou(team, source)
        hp_before = world.store.state.powers[0]
        resource_before = f.effect.powers[9]
        maximum_hp = hp_before[1]
        expected_heal = math.floor(math.floor(maximum_hp * 10 / 100) * 2.7)

        team.cast(tx.SUSHOU, 3)

        self.assertEqual(world.store.state.powers[0][0], hp_before[0] + expected_heal)
        self.assertEqual(f.effect.powers[9], (min(resource_before[1], 30), resource_before[1]))
        self.assertNotIn('spring_layers', entry.state['career_semantics']['7']['statuses'])

        committed = copy.deepcopy((world.store.state, entry.state, entry.serial,
                                   entry.generation, f.effect.powers, world.cooldowns))
        f.route(tx.SUSHOU, 3)
        self.assertEqual((world.store.state, entry.state, entry.serial,
                          entry.generation, f.effect.powers, world.cooldowns), committed)

    def test_sushou_store_failure_preserves_spring_heal_resource_and_same_flow_retries_once(self):
        team, source, _ = self.ready_with_spring()
        f, world, entry = self.prepare_sushou(team, source)
        before = copy.deepcopy((world.store.state, entry.state, entry.serial,
                                entry.generation, f.effect.powers, world.cooldowns, entry.pending))
        disk = world.store.path.read_bytes()

        with patch.object(world.store, '_commit', side_effect=OSError('Sushou Spring Store failure')):
            f.route(tx.SUSHOU, 4)

        self.assertFalse(entry.last_result['accepted'])
        self.assertEqual((world.store.state, entry.state, entry.serial,
                          entry.generation, f.effect.powers, world.cooldowns, entry.pending), before)
        self.assertEqual(world.store.path.read_bytes(), disk)

        hp_before = world.store.state.powers[0]
        maximum_hp = hp_before[1]
        expected_heal = math.floor(math.floor(maximum_hp * 10 / 100) * 2.7)
        f.route(tx.SUSHOU, 4)
        self.assertTrue(entry.last_result['accepted'], entry.last_result)
        self.assertEqual(world.store.state.powers[0][0], hp_before[0] + expected_heal)
        self.assertEqual(f.effect.powers[9][0], 30)
        self.assertNotIn('spring_layers', entry.state['career_semantics']['7']['statuses'])

    def test_remote_spring_bonus_waits_for_recipient_store_and_does_not_refund_twice(self):
        team, source, target = self.ready_with_spring()
        f, world, entry = source
        maximum_hp = target[1].store.state.powers[0][1]
        team.powers(target, {0: (maximum_hp // 10, maximum_hp)})
        _, maximum = f.effect.powers[9]
        f.effect.powers[9] = (20, maximum)
        before = copy.deepcopy((target[1].store.state, target[2].state, target[0].effect.powers))
        disk = target[1].store.path.read_bytes()

        team.cast(tx.SUSHOU, 5)
        self.assertEqual(f.effect.powers[9][0], 30)
        self.assertNotIn('spring_layers', entry.state['career_semantics']['7']['statuses'])
        self.assertEqual((target[1].store.state, target[2].state, target[0].effect.powers), before)

        team.advance(.26)
        with patch.object(target[1].store, '_commit', side_effect=OSError('recipient Sushou Spring Store failure')) as writes:
            self.assertEqual(team.poll(target), [])
        self.assertEqual(writes.call_count, 1)
        self.assertEqual((target[1].store.state, target[2].state, target[0].effect.powers), before)
        self.assertEqual(target[1].store.path.read_bytes(), disk)

        team.poll(target)
        expected_heal = math.floor(math.floor(maximum_hp * 10 / 100) * 2.7)
        self.assertEqual(target[1].store.state.powers[0][0], maximum_hp // 10 + expected_heal)
        received = copy.deepcopy((target[1].store.state, target[2].state, target[0].effect.powers))
        team.poll(target)
        self.assertEqual((target[1].store.state, target[2].state, target[0].effect.powers), received)
        committed = copy.deepcopy((world.store.state, entry.state, entry.serial, f.effect.powers))
        f.route(tx.SUSHOU, 5)
        self.assertEqual((world.store.state, entry.state, entry.serial, f.effect.powers), committed)


if __name__ == '__main__':
    unittest.main()
