"""Regression tests for Taibai Huifeng Luoyan (16108001 -> 161081 instant cast) and Knack auto-switch."""
import os
import struct
import unittest

import knack_protocol
import knack_state
import native_knack
from native_local_server import wire
from native_taibai_mechanics import HUIFENG
from static.skill_semantics import test_taibai_huifeng_contract as pub
from static.skill_semantics.test_taibai_fenglei_bind import binding


class TestTaibaiHuifengInstantCastAndKnack(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pub.HuifengContractTests.setUpClass()

    def setUp(self):
        self._old_fast = os.environ.get('TD_FAST_MOVEMENT')
        os.environ['TD_FAST_MOVEMENT'] = '1'

    def tearDown(self):
        if self._old_fast is None:
            os.environ.pop('TD_FAST_MOVEMENT', None)
        else:
            os.environ['TD_FAST_MOVEMENT'] = self._old_fast

    def test_01_huifeng_uses_original_161081_instant_behavior_without_charge(self):
        for label, gid in (('base', None), ('wuqu', 16108100), ('qisha', 16108200), ('pojun', 16108300)):
            with self.subTest(variant=label):
                case = pub.HuifengContractTests()
                helper, f, w, e = case.ready(gid)
                try:
                    mobs_before = {a: m['hp'][0] for a, m in w.state['mobs'].items()}
                    t = f.f.clock()
                    pkts = f.route(HUIFENG, 9201)

                    # Instant hit at t=0ms (no 20ms/1s charge)
                    mobs_after = {a: m['hp'][0] for a, m in w.state['mobs'].items()}
                    damaged = [a for a in mobs_before if mobs_after[a] < mobs_before[a]]
                    self.assertEqual(len(damaged), 2)

                    # All 0x15F frames carry ChangeSkillBehavior(161081, ST_DEFAULT) and NO 0x21 CHANT_ALTERNATE
                    p15f = [
                        p for p in pkts
                        if len(p) >= 46
                        and int.from_bytes(p[4:8], 'big') == 0x15F
                        and int.from_bytes(p[12:16], 'big') == HUIFENG
                    ]
                    self.assertGreaterEqual(len(p15f), 2)
                    routines = []
                    beh_tag = bytes([59]) + struct.pack('>i', 161081)
                    for p in p15f:
                        self.assertIn(beh_tag, p)
                        routines.append(struct.unpack_from('>H', p, 35 + 8 * p[32])[0])
                    self.assertNotIn(0x21, routines)
                    self.assertIn(0x101, routines)

                    # Self-root 1002 matches 161081's 500ms duration
                    b = binding(e.state, e.actor)
                    self.assertIsNotNone(b)
                    self.assertAlmostEqual(b['until'] - t, 0.5, places=6)

                    # Mob hitstun 1011 (300ms) and sword intent (+1) intact
                    for a in damaged:
                        m1011 = e.state['buffs'].get(str(a), {}).get('1011')
                        self.assertIsNotNone(m1011)
                        self.assertAlmostEqual(m1011['until'] - t, 0.3, places=6)
                    self.assertEqual(f.effect.powers[9], (1, 5))

                    # Wuqu 5s CD vs 6s base CD
                    expected_cd = 5.0 if gid == 16108100 else 6.0
                    self.assertAlmostEqual(w.cooldowns.get(HUIFENG, 0) - t, expected_cd, places=6)

                    # No deferred 0x15F on subsequent poll
                    f.f.clock.now = t + 0.05
                    extra = w.accepted(f.skills.poll_replies())
                    self.assertFalse(any(len(p) >= 46 and int.from_bytes(p[4:8], 'big') == 0x15F for p in extra))
                finally:
                    case.doCleanups()

    def test_02_knack_select_on_recommended_page_auto_switches_to_custom_page(self):
        role = {'actor_id': 281475032260660, 'career': 1, 'level': 170}
        defaults = [{'name': p['name'], 'is_default': 1} for p in knack_state.catalog().default_plans(1)]
        prog = knack_state.change(role, {}, {'action': 'batch_create', 'pages': defaults + [{'name': '诀要配置1', 'is_default': 0}]})
        prog = knack_state.change(role, prog, {'action': 'switch', 'page': 1})  # 论剑配置 (is_default=1)

        # Selecting 七杀 (36103) while on 论剑配置 auto-switches to 诀要配置1, seeds other slots, and applies 36103
        q = native_knack.quote(role, prog, {'action': 'select', 'slot': 0, 'knack_id': 36103}, 1798266700)
        new_state = q['progress']
        self.assertEqual(new_state['active'], 3)
        self.assertEqual(new_state['pages'][3]['knack_ids'], [36103, 36302, 36502, 36702, 36902, 37002])
        self.assertEqual(new_state['pages'][1]['knack_ids'][0], 36102)  # Recommended page remains untouched

        for pkt in [q['response'], *q['notifications']]:
            wire(pkt)
        mids = [int.from_bytes(p[4:8], 'big') for p in q['notifications']]
        self.assertIn(0x1968, mids)
        self.assertIn(0x1966, mids)
        decoded = knack_protocol.decode_info(next(p for p in q['notifications'] if int.from_bytes(p[4:8], 'big') == 0x1966))
        self.assertEqual(decoded['active'], 3)
        self.assertIn(16108200, decoded['deco_group_ids'])

        # Auto-creates 诀要配置1 if no custom page exists
        only_defaults = {'active': 0, 'pages': prog['pages'][:3]}
        q2 = native_knack.quote(role, only_defaults, {'action': 'select', 'slot': 0, 'knack_id': 36102}, 1798266700)
        ns2 = q2['progress']
        self.assertEqual(ns2['active'], 3)
        self.assertEqual(ns2['pages'][3]['name'], '诀要配置1')
        self.assertEqual(ns2['pages'][3]['knack_ids'], [36102, 36303, 36503, 36703, 36903, 37003])

    def test_03_knack_strict_rejection_preserved_when_fast_movement_off(self):
        os.environ.pop('TD_FAST_MOVEMENT', None)
        role = {'actor_id': 281475032260660, 'career': 1, 'level': 170}
        defaults = [{'name': p['name'], 'is_default': 1} for p in knack_state.catalog().default_plans(1)]
        prog = knack_state.change(role, {}, {'action': 'batch_create', 'pages': defaults})
        with self.assertRaises(ValueError):
            knack_state.change(role, prog, {'action': 'select', 'slot': 0, 'knack_id': 36103})

    def test_04_feiyan_normal_one_to_five_swords_fires_first_hit_immediately(self):
        import native_taibai_mechanics as tb
        from native_skill_cooldowns import binding as cd_binding
        from skill_cast_routines import DEFAULT, FINISH, PREPARE, START
        from static.skill_semantics import test_taibai_feiyan_timing as ft

        ft.FeiyanTimingTests.setUpClass()
        for sword, count in enumerate((2, 3, 4, 6, 11), 1):
            with self.subTest(sword=sword):
                case = ft.FeiyanTimingTests()
                try:
                    h, f, e = case.ready(sword=sword, group=False, empowered=False)
                    times = case.record(f)
                    start = f.clock()
                    packets = h.cast(f, e, tb.FEIYAN)

                    # Hit #1 MUST fire immediately at t=0ms with no 320/480/800/1600ms pre-cast dead wait
                    self.assertEqual(ft.feiyan_routines(packets, e.actor, 1), [START | PREPARE, START | DEFAULT])
                    self.assertEqual(times, [start])
                    self.assertEqual(e.pending['mode'], 'open')
                    self.assertAlmostEqual(e.pending['next_at'] - start, 0.16, places=6)
                    self.assertTrue(all(s['delay'] == 0 for s in e.pending['plan']['stages']))
                    self.assertIn('161060', e.state['buffs'].get(str(e.actor), {}))

                    outgoing = []
                    while e.pending:
                        outgoing.extend(f.r.accepted(case.next(f, e, accept=False)))
                    self.assertEqual(
                        ft.feiyan_routines(outgoing, e.actor, 1),
                        [START | DEFAULT] * (count - 1) + [FINISH],
                    )
                    self.assertEqual(len(times), count)
                    for i, at in enumerate(times):
                        self.assertAlmostEqual(at - start, i * 0.16, places=5)
                    self.assertEqual(f.effect.powers[9], (0, 5))
                    self.assertAlmostEqual(
                        f.r.cooldowns[cd_binding(tb.FEIYAN)['cd_id']],
                        start + e.row(tb.FEIYAN)['cdLength'] / 1000 - sword,
                        places=5,
                    )
                finally:
                    case.doCleanups()

    def test_05_feiyan_wuhen_pojun_twenty_two_hits_instant_start_and_immunity(self):
        import native_taibai_mechanics as tb
        from native_career_sequence_immunity import active as immunity_active
        from skill_cast_routines import DEFAULT, FINISH, PREPARE, START
        from static.skill_semantics import test_taibai_feiyan_timing as ft

        ft.FeiyanTimingTests.setUpClass()
        case = ft.FeiyanTimingTests()
        try:
            h, f, e = case.ready(sword=5, group=True, empowered=True)
            times = case.record(f)
            start = f.clock()
            packets = h.cast(f, e, tb.FEIYAN)
            lease = case.lease(e)

            # Hit #1 fires at t=0ms (instead of waiting 3200ms) and immunity covers all 22 hits
            self.assertEqual(ft.feiyan_routines(packets, e.actor, 1), [START | PREPARE, START | DEFAULT])
            self.assertEqual(times, [start])
            self.assertEqual(e.pending['plan']['_current_taibai_feiyan_timing']['channel_ms'], 3200)
            self.assertIsNotNone(lease)
            self.assertAlmostEqual(lease['until'] - start, 22 * 0.16, places=5)
            self.assertTrue(immunity_active(e, lease, f.clock()))

            outgoing = []
            while len(times) < 21:
                outgoing.extend(f.r.accepted(case.next(f, e, accept=False)))
            self.assertTrue(immunity_active(e, lease, f.clock()))
            outgoing.extend(f.r.accepted(case.next(f, e, accept=False)))

            self.assertEqual(len(times), 22)
            self.assertAlmostEqual(times[-1] - start, 21 * 0.16, places=5)
            self.assertEqual(ft.feiyan_routines(outgoing, e.actor, 1), [START | DEFAULT] * 21 + [FINISH])
            self.assertIsNone(case.lease(e))
            self.assertEqual(f.effect.powers[9], (0, 5))
        finally:
            case.doCleanups()

    def test_06_feiyan_public_mobs_five_swords_instant_start(self):
        import native_taibai_mechanics as tb
        from static.skill_semantics import test_taibai_current_area as public_fixture

        public_fixture.CurrentAreaTests.setUpClass()
        h = public_fixture.CurrentAreaTests()
        try:
            f, w, e, _ = h.ready(16122300)
            f.effect.powers[9] = (5, 5)
            times = []
            original = w.emit

            def emit(kind, **values):
                original(kind, **values)
                if kind == 'world_mob_hit' and values['spell'] == tb.FEIYAN:
                    times.append((f.f.clock(), values['actor']))

            w.emit = emit
            start = f.f.clock()
            h.cast(f, w, e, tb.FEIYAN, 9301)

            # Hit #1 damages immediately at t=0ms before any pump()
            self.assertTrue(any(abs(t - start) < 1e-6 for t, _ in times))
            h.pump(f, w, 2.0)
            self.assertEqual(len(times), 11)
            self.assertLessEqual(times[-1][0] - start, 1.70)
            self.assertIsNone(e.pending)
        finally:
            h.doCleanups()

    def test_07_precast_tolerance_huifeng_yuntai_and_yuluo_stage_gcd(self):
        from cooldown_protocol import decode_cooldown
        from native_career_cast_bridge import PRECAST_TOLERANCE
        from static.skill_semantics import test_taibai_current_area as public_fixture

        self.assertEqual(PRECAST_TOLERANCE, 0.03)
        public_fixture.CurrentAreaTests.setUpClass()
        h = public_fixture.CurrentAreaTests()
        try:
            f, w, e, _ = h.ready(None)
            def try_cast(root, flow):
                raw = public_fixture.spatial.public.fixture.request(root, flow, f.f.target(), direction=0)
                w.preflight(0x172, raw)
                pkts = f.skills.handle_request(0x172, raw) or []
                if e.last_result['accepted']:
                    w.accepted(pkts)
                return pkts

            # 1) 回风落雁 (g0=400ms): 300ms 抢跑必须被拒，400ms 正常放行
            try_cast(HUIFENG, 9401)
            self.assertTrue(e.last_result['accepted'], e.last_result)
            f.f.clock.now += 0.30
            try_cast(16105001, 9402)
            self.assertFalse(e.last_result['accepted'])
            f.f.clock.now += 0.10
            try_cast(16105001, 9403)
            self.assertTrue(e.last_result['accepted'], e.last_result)

            # 2) 云台三落一段 (g0=600ms): 580ms 在 30ms 预输入容差内，不得因 _yuntai_repeat_at 报 offline_action_hold
            h.pump(f, w, 0.55)
            f.f.clock.now += 0.03
            try_cast(16105001, 9404)
            self.assertTrue(e.last_result['accepted'], e.last_result)

            # 3) 雨落云飞: 一段下发 860ms+组9 400ms，800ms 提前续二段被拒，860ms 放行并下发 1100ms+组9 460ms
            h.pump(f, w, 1.0)
            out1 = try_cast(16113001, 9405)
            self.assertTrue(e.last_result['accepted'], e.last_result)
            cds1 = [(r.type, r.id, r.total) for p in out1 if len(p) >= 12 and int.from_bytes(p[4:8], 'big') == 0x4269 for r in decode_cooldown(p)[1]]
            self.assertIn((0, 0, 860), cds1)
            self.assertIn((0, 9, 400), cds1)
            h.pump(f, w, 0.80)
            try_cast(16113001, 9406)
            self.assertFalse(e.last_result['accepted'])
            f.f.clock.now += 0.06
            out2 = try_cast(16113001, 9407)
            self.assertTrue(e.last_result['accepted'], e.last_result)
            cds2 = [(r.type, r.id, r.total) for p in out2 if len(p) >= 12 and int.from_bytes(p[4:8], 'big') == 0x4269 for r in decode_cooldown(p)[1]]
            self.assertIn((0, 0, 1100), cds2)
            self.assertIn((0, 9, 460), cds2)
        finally:
            h.doCleanups()

    def test_08_taibai_jianlv_xp_live_motion_attaches_forward_ev31(self):
        from unittest.mock import patch
        from native_career_motion_owner import _events
        from static.skill_semantics import test_taibai_current_description as desc_fixture

        with patch.dict(os.environ, {'TD_FAST_MOVEMENT': '1'}):
            desc_fixture.CurrentDescriptionTests.setUpClass()
            case = desc_fixture.CurrentDescriptionTests()
            try:
                f, e = case.ready()
                x, y, z, l = f.f.terrain.point
                f.r.boss['physical'] = (x + 5000, y, z, l)
                f.r.boss['wire'] = (x + 5000, y, 10, l)
                f.effect.powers[4] = (1000, 1000)
                f.f.store.state.powers[4] = (1000, 1000)
                packets = list(f.route(16400000, 9501))
                self.assertTrue(e.last_result['accepted'], e.last_result)
                for _ in range(75):
                    f.clock.advance(0.1)
                    packets.extend(f.r.accepted(f.skills.poll_replies()))

                by_skill = {}
                for p in packets:
                    if len(p) >= 46 and int.from_bytes(p[4:8], 'big') == 0x15f and int.from_bytes(p[35:37], 'big') == 0x101:
                        by_skill[int.from_bytes(p[12:16], 'big')] = p

                expected_dx = {16400003: 249, 16400004: 96, 16400013: 466}
                for sid, exp_dx in expected_dx.items():
                    self.assertIn(sid, by_skill, f'missing 0x15f for {sid}: {sorted(by_skill)}')
                    move_evs = [ev for ev in _events(by_skill[sid]) if ev[0] == 31]
                    self.assertEqual(len(move_evs), 1, f'sid={sid} expected 1 ev31, got {len(move_evs)}')
                    ev31 = move_evs[0]
                    self.assertEqual(ev31[4], 2)
                    x0 = int.from_bytes(ev31[5:8], 'big')
                    x1 = int.from_bytes(ev31[15:18], 'big')
                    self.assertEqual(x1 - x0, exp_dx, f'sid={sid} dx={x1 - x0} != {exp_dx}')

                self.assertIn(16400014, by_skill)
                self.assertEqual([ev for ev in _events(by_skill[16400014]) if ev[0] == 31], [])
            finally:
                case.doCleanups()

    def test_09_tianfeng_five_hit_prebuffer_and_world_combo(self):
        from unittest.mock import patch
        from native_career_cast_bridge import PRECAST_TOLERANCE, TIANFENG_PRECAST_TOLERANCE
        from static.skill_semantics import test_taibai_current_area as public_fixture

        self.assertEqual(PRECAST_TOLERANCE, 0.03)
        self.assertEqual(TIANFENG_PRECAST_TOLERANCE, 0.17)
        with patch.dict(os.environ, {'TD_FAST_MOVEMENT': '1'}):
            public_fixture.CurrentAreaTests.setUpClass()
            h = public_fixture.CurrentAreaTests()
            try:
                f, w, e, place = h.ready(None)
                f.c.fashion_summons.clock = f.f.clock
                target = f.f.target()
                steps = (0.667 - 0.16, 0.433 - 0.07, 0.533 - 0.09, 0.767 - 0.16)
                for i in range(5):
                    place(w, target, f.f.terrain.pos, 200 if i == 0 else 480, 0)
                    raw = public_fixture.spatial.public.fixture.request(16101001, 9601 + i, target, direction=0.0)
                    self.assertIsNone(w.preflight(0x172, raw), f'Hit {i+1} preflight rejected')
                    pkts = f.skills.handle_request(0x172, raw)
                    w.accepted(pkts)
                    w.accepted(f.skills.poll_replies())
                    self.assertTrue(e.last_result['accepted'], f'Hit {i+1} rejected: {e.last_result}')
                    if i < 4:
                        f.f.clock.now += steps[i]
                        w.accepted(f.skills.poll_replies())

                # 清冷却后再测提前 467ms（超过 170ms 容差）必须被拒
                f.f.clock.now += 25.0
                w.accepted(f.skills.poll_replies())
                place(w, target, f.f.terrain.pos, 200, 0)
                raw1 = public_fixture.spatial.public.fixture.request(16101001, 9611, target, direction=0.0)
                self.assertIsNone(w.preflight(0x172, raw1))
                w.accepted(f.skills.handle_request(0x172, raw1))
                w.accepted(f.skills.poll_replies())
                self.assertTrue(e.last_result['accepted'])

                f.f.clock.now += 0.20
                place(w, target, f.f.terrain.pos, 480, 0)
                raw2 = public_fixture.spatial.public.fixture.request(16101001, 9612, target, direction=0.0)
                pref = w.preflight(0x172, raw2)
                if pref is None:
                    f.skills.handle_request(0x172, raw2)
                    self.assertFalse(e.last_result['accepted'])
            finally:
                h.doCleanups()

    def test_10_mounted_career_skill_cast_dismounts_and_clears_mount_buffs(self):
        from unittest.mock import patch
        from static.skill_semantics import test_taibai_current_area as public_fixture

        with patch.dict(os.environ, {'TD_FAST_MOVEMENT': '1'}):
            public_fixture.CurrentAreaTests.setUpClass()
            h = public_fixture.CurrentAreaTests()
            try:
                f, w, e, _ = h.ready(None)
                scope = (e.actor, w.map_id, w.scene, 0)
                for spell, flow in ((16108001, 9801), (16105001, 9802), (16103001, 9803)):
                    e.scope = scope
                    st = e.fresh_state(scope)
                    pk = []
                    e.add_buff(st, e.actor, 11017, 0, pk, lifetime='scene')
                    ride_ser = st['buffs'][str(e.actor)]['11017']['serial']
                    e.add_buff(st, e.actor, 11018, 10000, pk)
                    st['buffs'][str(e.actor)]['11018']['gallop_ride_serial'] = ride_ser
                    e.add_buff(st, e.actor, 402394, 0, pk, lifetime='scene')
                    e.state = st
                    raw = public_fixture.spatial.public.fixture.request(spell, flow, f.f.target(), direction=0.0)
                    self.assertIsNone(w.preflight(0x172, raw))
                    out = f.skills.handle_request(0x172, raw)
                    w.accepted(out)
                    self.assertTrue(e.last_result['accepted'], f'spell {spell}: {e.last_result}')
                    rem = [int.from_bytes(p[-4:], 'big') for p in out
                           if len(p) >= 28 and int.from_bytes(p[4:8], 'big') == 0x162]
                    own_after = e.state['buffs'].get(str(e.actor), {})
                    for bid in (11017, 11018, 402394):
                        self.assertIn(bid, rem, f'spell {spell} did not emit 0x162 for {bid}: {rem}')
                        self.assertNotIn(str(bid), own_after)
                    f.f.clock.now += 2.0
                    w.accepted(f.skills.poll_replies())
            finally:
                h.doCleanups()


if __name__ == '__main__':
    unittest.main()
