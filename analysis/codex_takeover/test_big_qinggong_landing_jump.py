"""Regression: local landing markers must not poison the first-jump gate."""
import os
import unittest

from native_common_skills import mark_readiness
from native_entry_conditions import OFFLINE_WINDOW_POLICY, evaluate
from native_offline_learning import decorate_profile
from static.combat import audit_normal_skill_routes as audit
from test_three_jump_qianjinzhui import _self_cast_packet, _set_air


def _is_have_buff(selector, literal):
    return {
        'operation_name': 'IsHaveBuff',
        'arguments': [
            {'value': value}
            for value in ('EventSource', selector, str(literal), 'Stack', '1',
                          'Source', 'All', '>=', '0', 'True')
        ],
    }


class TestBigQinggongLandingJump(unittest.TestCase):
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

    def _case(self):
        profile = decorate_profile(audit.load_profiles(130)[7], known_unlocks=[1200000, 1109450])
        case = audit.RouteCase(profile)
        self.addCleanup(case.close)
        case.c.dungeon = case.r
        return case

    def _cast(self, case, spell, flow):
        raw = _self_cast_packet(case.skills.actor, spell, flow, target_byte=0x39)
        pre = case.r.preflight(0x172, raw)
        out = pre if pre is not None else case.skills.handle_request(0x172, raw)
        final = case.r.accepted(out or []) if out is not None else []
        case.outputs.extend(final or [])
        return final or []

    def test_landing_readiness_marker_has_complete_category_view(self):
        case = self._case()
        entry = case.skills.entry_skills
        state = entry.fresh_state(entry.scope)
        mark_readiness(entry, state, [])
        row = state['buffs'][str(entry.actor)]['11007']
        self.assertTrue(row['categories_complete'])
        self.assertFalse(row['native'])
        # Before the marker fix this raised "IsHaveBuff data unavailable"
        # because 11007 had no captured extra-category array.
        self.assertFalse(entry.condition([_is_have_buff('Category', 50)], state,
                                         {'scope': entry.scope, 'target': entry.actor}))

    def test_unidentified_local_marker_does_not_block_first_jump(self):
        case = self._case()
        entry = case.skills.entry_skills
        _set_air(case, is_air=False, height=0.0, grounded=True)
        self._cast(case, 1105013, 1)
        entry.state['buffs'][str(entry.actor)].pop('11028', None)
        # A local-only marker without a captured group/category definition.
        # It must not make every Group IsHaveBuff condition indeterminate.
        entry.state['buffs'][str(entry.actor)]['999999'] = dict(
            id=999999, group=999999, until=case.clock() + 10, layers=1, serial=1,
            source=entry.actor, native=False, categories=[],
            effective_categories=[], definition_captured=False,
            extra_categories_captured=False,
        )
        out = self._cast(case, 1101091, 2)
        self.assertTrue(entry.last_result['accepted'], entry.last_result)
        self.assertFalse(any(int.from_bytes(p[4:8], 'big') == 0x17D for p in out))

    def test_local_marker_without_expiry_is_ignored(self):
        case = self._case()
        entry = case.skills.entry_skills
        state = {'buffs': {str(entry.actor): {'999998': dict(
            id=999998, group=999998, group_verified=True, categories_complete=True,
            layers=1, source=entry.actor, native=False,
        )}}}
        result = evaluate(_is_have_buff('Group', 11015), state, {'target': entry.actor},
                          event_source=entry.actor, now=1.0,
                          remaining_ms_policy=OFFLINE_WINDOW_POLICY)
        self.assertIs(result['value'], False)


if __name__ == '__main__':
    unittest.main(verbosity=2)
