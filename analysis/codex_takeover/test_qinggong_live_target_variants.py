"""Live WeGame target-union 0x39 coverage across Qinggong entry paths."""
import os
import unittest

from native_common_skills import mark_readiness
from native_jump_request import project_self_jump_request
from native_offline_learning import decorate_profile
from skill_protocol import decode_cast_request
from static.combat import audit_normal_skill_routes as audit
from test_three_jump_qianjinzhui import _self_cast_packet, _set_air


class TestLiveTargetQinggongVariants(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        audit.fixture.RuntimeTests.setUpClass()

    def setUp(self):
        self._old_fast = os.environ.get('TD_FAST_MOVEMENT')
        os.environ['TD_FAST_MOVEMENT'] = '1'

    def tearDown(self):
        if self._old_fast is None:
            os.environ.pop('TD_FAST_MOVEMENT', None)
        else:
            os.environ['TD_FAST_MOVEMENT'] = self._old_fast

    def _case(self, career, known_unlocks=()):
        profile = decorate_profile(audit.load_profiles(130)[career], known_unlocks=known_unlocks)
        case = audit.RouteCase(profile)
        self.addCleanup(case.close)
        case.c.dungeon = case.r
        return case

    def _send(self, case, spell, flow, *, advance=0.0, target=0x39):
        if advance:
            case.clock.advance(advance)
        raw = _self_cast_packet(case.skills.actor, spell, flow, target_byte=target)
        pre = case.r.preflight(0x172, raw)
        out = pre if pre is not None else case.skills.handle_request(0x172, raw)
        final = case.r.accepted(out or []) if out is not None else []
        case.outputs.extend(final or [])
        return final or []

    @staticmethod
    def _no_cast_failure(testcase, packets):
        testcase.assertFalse(
            any(int.from_bytes(packet[4:8], 'big') == 0x17D for packet in packets),
            'accepted Qinggong entry must not emit the 0x17d cast failure',
        )

    def test_special_selector_and_return_accept_live_target_39(self):
        case = self._case(5, [1200000, 1109460])
        entry = case.skills.entry_skills

        start = len(case.outputs)
        self._send(case, 1200000, 1)
        case.drain()
        self._no_cast_failure(self, case.outputs[start:])
        self.assertTrue(entry.members(entry.state, entry.actor, 'ID', 19014, case.clock()))
        self.assertEqual(entry.state['status']['special_jump_mode'], 'old')

        start = len(case.outputs)
        self._send(case, 1200001, 2)
        case.drain()
        self._no_cast_failure(self, case.outputs[start:])
        self.assertFalse(entry.members(entry.state, entry.actor, 'ID', 19014, case.clock()))
        self.assertEqual(entry.state['status']['special_jump_mode'], 'new')

        start = len(case.outputs)
        self._send(case, 1200000, 3, advance=11)
        case.drain()
        self._no_cast_failure(self, case.outputs[start:])
        self.assertTrue(entry.members(entry.state, entry.actor, 'ID', 19014, case.clock()))

    def test_all_audited_target_variants_commit_first_jump_phase(self):
        for target in (0x33, 0x34, 0x39):
            with self.subTest(target=hex(target)):
                case = self._case(1)
                _set_air(case, is_air=False, height=0.0, grounded=True)
                start = len(case.outputs)
                self._send(case, 1101091, 1, target=target)
                self._no_cast_failure(self, case.outputs[start:])
                entry = case.skills.entry_skills
                self.assertTrue(entry.last_result['accepted'], entry.last_result)
                chain = entry.state['status']['native_jump_chain']
                self.assertEqual(chain['stage'], 1)

    def test_speed_jump_and_old_alternate_accept_live_target_39(self):
        case = self._case(1)
        entry = case.skills.entry_skills

        start = len(case.outputs)
        self._send(case, 1105013, 1)
        self._no_cast_failure(self, case.outputs[start:])
        self.assertTrue(entry.members(entry.state, entry.actor, 'ID', 11028, case.clock()))

        start = len(case.outputs)
        self._send(case, 1105002, 2)
        self._no_cast_failure(self, case.outputs[start:])
        self.assertFalse(entry.members(entry.state, entry.actor, 'ID', 11028, case.clock()))

        # The original alternate Qinggong gate requires its 11008 state and
        # no 11009. Seed that owned state after initializing the Entry.
        entry.add_buff(entry.state, entry.actor, 11008, 5000, [])
        start = len(case.outputs)
        self._send(case, 1101800, 3)
        self._no_cast_failure(self, case.outputs[start:])
        self.assertTrue(entry.last_result['accepted'], entry.last_result)

    def test_ordinary_big_qinggong_and_short_hop_accept_live_target_39(self):
        case = self._case(5, [1200000, 1109460])
        entry = case.skills.entry_skills
        self._send(case, 1105013, 1)
        mark_readiness(entry, entry.state, [])

        start = len(case.outputs)
        self._send(case, 1101700, 2)
        self._no_cast_failure(self, case.outputs[start:])
        self.assertTrue(entry.last_result['accepted'], entry.last_result)

        hop = self._case(1)
        start = len(hop.outputs)
        self._send(hop, 1115101, 3)
        hop.drain()
        self._no_cast_failure(self, hop.outputs[start:])
        self.assertTrue(hop.skills.entry_skills.last_result['accepted'])

    def test_mount_flight_and_cancel_accept_live_target_39(self):
        actor = 0x10000034FA033
        profile = {'skills': [1108001]}
        for spell, policy in (
            (20201907, 'original-event68-airhorse-offline-equipment-binding-v1'),
            (1108002, 'original-11017-behavior11028-replacement1108002'),
        ):
            raw = _self_cast_packet(actor, spell, 4, target_byte=0x39)
            projected = project_self_jump_request(
                decode_cast_request(raw), raw, actor, profile
            )
            self.assertEqual(projected['effective_target_policy'], policy)


if __name__ == '__main__':
    unittest.main(verbosity=2)
