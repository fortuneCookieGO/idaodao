"""Regression tests for 3-stage jump (1101091->1101291->1101391) followed by Qianjinzhui (1106001)."""
import os
import struct
import unittest
from types import SimpleNamespace

from native_air_fact import POLICY as AIR_POLICY
from native_first_jump import CHAIN, WINDOW_MS
from native_skill_facts import SkillFacts
from static.combat import audit_normal_skill_routes as audit


def _self_cast_packet(actor, spell, flow, direction=1.0, target_byte=0x39):
    # 0x39 is the target-union byte emitted by the current WeGame client for
    # ordinary jump requests. 0x33/0x34 are older captured variants.
    body = struct.pack('>IIHBBffQB', 0, spell, flow, 0, target_byte, float(direction), 0.0, 0, 0)
    return struct.pack('>IIIIQI', 28 + len(body), 0x172, 0, 0, actor, 0x172) + body


def _set_air(case, *, is_air, height=None, grounded=False):
    case.c.skill_facts = SimpleNamespace(
        height=lambda *_: height,
        grounded=lambda *_: grounded,
    )
    base_sample = getattr(case.f.terrain, '_base_player_sample', None)
    if base_sample is None:
        base_sample = case.f.terrain.player_sample
        case.f.terrain._base_player_sample = base_sample

    def _air_sample(scene, actor, map_id, *args, **kwargs):
        sample = base_sample(scene, actor, map_id, *args, **kwargs)
        if sample is None:
            return None
        return dict(
            sample,
            actor=str(actor),
            map_id=map_id,
            scene=scene,
            native_air={
                'policy': AIR_POLICY,
                'known': True,
                'flags': 0x40000 if is_air else 0,
                'forced': 0,
                'extra': 0,
                'value': is_air,
            },
        )

    case.f.terrain.player_sample = _air_sample


class TestThreeJumpQianjinzhui(unittest.TestCase):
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

    def _make_case(self):
        from native_offline_learning import decorate_profile
        profile = decorate_profile(audit.load_profiles(130)[1])  # 太白 + 通用/轻功技能
        case = audit.RouteCase(profile)
        self.addCleanup(case.close)
        case.c.dungeon = case.r
        return case

    def _cast(self, case, spell, flow, *, direction=1.0):
        raw = _self_cast_packet(case.skills.actor, spell, flow, direction=direction)
        pre = case.r.preflight(0x172, raw)
        if pre is not None:
            return pre
        out = case.skills.handle_request(0x172, raw)
        return case.r.accepted(out or [])

    def _do_three_jumps(self, case):
        entry = case.skills.entry_skills
        # Stage 1 from ground
        _set_air(case, is_air=False, height=0.0, grounded=True)
        out1 = self._cast(case, 1101091, 101)
        self.assertTrue(entry.last_result['accepted'], entry.last_result)
        self.assertTrue(out1)
        self.assertFalse(any(int.from_bytes(p[4:8], 'big') == 0x17D for p in out1))

        # Stage 2 in air
        case.clock.advance(0.4)
        _set_air(case, is_air=True, height=None, grounded=False)
        out2 = self._cast(case, 1101291, 102)
        self.assertTrue(entry.last_result['accepted'], entry.last_result)
        self.assertTrue(out2)
        self.assertFalse(any(int.from_bytes(p[4:8], 'big') == 0x17D for p in out2))

        # Stage 3 in air
        case.clock.advance(0.3)
        _set_air(case, is_air=True, height=None, grounded=False)
        out3 = self._cast(case, 1101391, 103)
        self.assertTrue(entry.last_result['accepted'], entry.last_result)
        self.assertTrue(out3)
        self.assertFalse(any(int.from_bytes(p[4:8], 'big') == 0x17D for p in out3))
        return entry

    def test_00_live_target_39_three_stage_chain_has_no_cast_failure(self):
        case = self._make_case()
        entry = self._do_three_jumps(case)
        self.assertNotIn(CHAIN, entry.state['status'])
        self.assertGreater(entry.state['air_until'], case.clock())

    def test_01_qianjinzhui_succeeds_immediately_after_three_stage_jump(self):
        case = self._make_case()
        entry = self._do_three_jumps(case)
        now = case.clock()

        # 3rd jump still cleared continuation chain & markers, while keeping airborne lease
        self.assertNotIn(CHAIN, entry.state['status'])
        own_buffs = entry.state['buffs'].get(str(entry.actor), {})
        self.assertNotIn('11010', own_buffs)
        self.assertNotIn('11012', own_buffs)
        self.assertGreater(entry.state['air_until'], now)

        # 4th jump is still rejected
        case.clock.advance(0.2)
        self._cast(case, 1101391, 104)
        self.assertFalse(entry.last_result['accepted'])

        # Qianjinzhui (1106001) while airborne with height=None (moving vertically) succeeds
        case.clock.advance(0.1)
        _set_air(case, is_air=True, height=None, grounded=False)
        out = self._cast(case, 1106001, 105)
        self.assertTrue(entry.last_result['accepted'], entry.last_result)
        self.assertFalse(any(int.from_bytes(p[4:8], 'big') == 0x17D for p in out))
        acks = [p for p in out if int.from_bytes(p[4:8], 'big') == 0x15F]
        self.assertTrue(acks)
        self.assertEqual(int.from_bytes(acks[0][12:16], 'big'), 1106001)

    def test_02_qianjinzhui_succeeds_after_long_glide_and_blocks_low_or_grounded(self):
        case = self._make_case()
        entry = self._do_three_jumps(case)

        # Advance past WINDOW_MS (e.g. gliding off a cliff/roof for 4s), still airborne with height=None
        case.clock.advance(WINDOW_MS / 1000.0 + 1.5)
        _set_air(case, is_air=True, height=None, grounded=False)
        self._cast(case, 1106001, 201)
        self.assertTrue(entry.last_result['accepted'], entry.last_result)

        # Grounded -> blocked
        case2 = self._make_case()
        entry2 = case2.skills.entry_skills
        _set_air(case2, is_air=False, height=None, grounded=True)
        self._cast(case2, 1106001, 202)
        self.assertFalse(entry2.last_result['accepted'])
        self.assertEqual(entry2.last_result['reason'], 'original_NeedsStatusFunc_blocked')

        # Explicitly measured low height (< 270cm) -> still blocked
        case3 = self._make_case()
        entry3 = case3.skills.entry_skills
        _set_air(case3, is_air=True, height=150.0, grounded=False)
        self._cast(case3, 1106001, 203)
        self.assertFalse(entry3.last_result['accepted'])
        self.assertEqual(entry3.last_result['reason'], 'original_NeedsStatusFunc_blocked')

    def test_03_early_landing_clears_height_and_air_until(self):
        case = self._make_case()
        entry = self._do_three_jumps(case)
        now = case.clock()
        self.assertGreater(entry.state['air_until'], now)

        # Even before SkillFacts._apply runs, CompareHeight > 300 sees 0 when native_air is False
        cond = [{'operation_name': 'CompareHeight', 'arguments': [{'value': 'EventSource'}, {'value': '>'}, {'value': '300'}]}]
        self.assertFalse(
            entry.condition(cond, entry.state, {'scope': entry.scope, 'original_native_is_air': False})
        )

        # SkillFacts._apply with grounded=True and airborne=False resets air_until to 0
        facts = SkillFacts(case.c, case.f.terrain, case.emit, clock=case.clock)
        facts._apply(entry.scope, case.clock(), grounded=True, airborne=False)
        self.assertEqual(entry.state['air_until'], 0.0)

    def test_04_strict_replay_mode_keeps_zero_air_until_on_stage3(self):
        os.environ.pop('TD_FAST_MOVEMENT', None)
        case = self._make_case()
        entry = self._do_three_jumps(case)
        self.assertEqual(entry.state['air_until'], 0.0)


if __name__ == '__main__':
    unittest.main(verbosity=2)
