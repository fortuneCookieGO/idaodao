"""Comprehensive regression tests for all 8 Shenwei live-mode (TD_FAST_MOVEMENT=1) fixes:
1. BaqiRestore passive custom0 (power index 9) regeneration + Backwater lock + max repair
2. Backwater (15311001) real native client Buff (0x161: 151110/151113/151114/151115)
3. Yunlong Wuxian (15301001) full 5-stage combo without group-79 10.8s lock or 18s CD flash
4. Fulong Qiang (15306001) authentic stage GCD (430ms / 450ms + group-4 1000ms)
5. Duanlong Qiang (15303001) followup animations (153042/153043/153049) & unblocked followup GCD
6. Menghu Po (15305001) rush_to_target displacement (event 31) + Menghu->Duanlong combo hit
7. Guanjia Jian Wuqu (15308001) -> Tianlong Puyue (15307001) instant behavior override (153081)
8. Jifeng Qiang (15304001) real 15304301 life+dingli damage & non-restarting tick wire_skill
"""
import copy
import os
import struct
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from cooldown_protocol import decode_cooldown
from native_career_enhancements import enhance_profile
from native_knack_effects import expand_groups
from native_mana_restore import BaqiRestore
from static.combat import audit_normal_skill_routes as fixture
from static.skill_semantics.audit_description_forms import pump, route


def _cd_rows(packets):
    return [
        (r.type, r.id, r.left, r.total)
        for p in packets
        if len(p) >= 12 and int.from_bytes(p[4:8], 'big') == 0x4269
        for r in decode_cooldown(p)[1]
    ]


def _buff_adds(packets):
    out = []
    for p in packets:
        if len(p) >= 46 and int.from_bytes(p[4:8], 'big') == 0x161:
            # 12B hdr + 8B target + 4B count(1) + 4B buff_id + 8B source + 4B instance + 1B flags + 4B lifetime_ms
            buff_id = struct.unpack_from('>I', p, 24)[0]
            life_ms = struct.unpack_from('>I', p, 41)[0]
            out.append((buff_id, life_ms))
    return out


def _buff_removes(packets):
    out = []
    for p in packets:
        if len(p) >= 32 and int.from_bytes(p[4:8], 'big') == 0x162:
            # 12B hdr + 8B target + 4B count(1) + 4B instance + 4B buff_id
            out.append(struct.unpack_from('>I', p, 28)[0])
    return out


def _cast_15f_info(packets):
    out = []
    for p in packets:
        if len(p) >= 38 and int.from_bytes(p[4:8], 'big') == 0x15f:
            spell = struct.unpack_from('>I', p, 12)[0]
            tgts = p[32]
            off = 33 + tgts * 8
            routine = struct.unpack_from('>H', p, off + 2)[0]
            out.append((spell, routine, tgts, p))
    return out


def _has_behavior_event(packet, behavior_id):
    needle = bytes([59]) + struct.pack('>i', behavior_id)
    return needle in packet


def _has_move_event(packet):
    # Event type 31 (0x1f) MovePath inside 0x15f
    tgts = packet[32]
    off = 33 + tgts * 8
    ev_cnt = packet[off + 4]
    pos = off + 5
    # Scan event markers safely using common_motion_protocol._one
    from common_motion_protocol import _one
    block = packet[pos:-8]
    cur = 0
    for _ in range(ev_cnt):
        if cur >= len(block):
            break
        if block[cur] == 31:
            return True
        cur = _one(block, cur)
    return False


class TestShenweiLiveFixes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture.fixture.RuntimeTests.setUpClass()
        cls.profiles_170 = fixture.load_profiles(170)

    def setUp(self):
        self._old_fast = os.environ.get('TD_FAST_MOVEMENT')
        os.environ['TD_FAST_MOVEMENT'] = '1'

    def tearDown(self):
        if self._old_fast is None:
            os.environ.pop('TD_FAST_MOVEMENT', None)
        else:
            os.environ['TD_FAST_MOVEMENT'] = self._old_fast

    def _ready(self, groups=()):
        p = copy.deepcopy(self.profiles_170[2])
        p['_description_semantics_enabled'] = True
        if groups:
            p.update(_knack_deco_groups=list(groups), deco_ids=expand_groups(groups))
            p = enhance_profile(p)
        f = fixture.RouteCase(p)
        self.addCleanup(f.close)
        return f, f.r, f.skills.entry_skills

    def test_01_baqi_passive_restore_and_backwater_lock(self):
        f, r, e = self._ready([15311001])
        maximum = f.effect.powers[9][1]
        self.assertEqual(maximum, 7980)
        self.assertEqual(f.c.profile['fight'][75], 286)

        scope_fn = lambda: dict(actor=e.actor, map_id=10001, scene='a' * 32, instance=f.r.instance)
        br = BaqiRestore(r.store, f.effect, lambda: f.c.profile, scope_fn, lambda: e, f.emit, clock=f.clock)

        # Simulate stale Taibai custom0 max (5, 5) after dual-career switch -> auto-repaired!
        f.effect.powers[9] = (5, 5)
        pkts = br.poll()
        self.assertEqual(len(pkts), 1)
        self.assertEqual(f.effect.powers[9], (5, 7980))

        # Advance 1s -> restores +286
        f.clock.advance(1.0)
        pkts = br.poll()
        self.assertEqual(len(pkts), 1)
        self.assertEqual(int.from_bytes(pkts[0][4:8], 'big'), 0xda3)
        self.assertEqual(f.effect.powers[9], (291, 7980))

        # Cast Backwater (15311001) -> refills to 7980, emits native buff 151113, locks regen
        cast_pkts = route(f, 15311001, 5101)
        self.assertTrue(e.last_result['accepted'], e.last_result)
        self.assertEqual(f.effect.powers[9], (7980, 7980))
        self.assertIn((151113, 17000), _buff_adds(cast_pkts))

        # Drain some Baqi during Backwater, advance 1s -> MUST NOT passively regen!
        f.effect.powers[9] = (4000, 7980)
        f.clock.advance(1.0)
        self.assertEqual(br.poll(), [])
        self.assertEqual(f.effect.powers[9], (4000, 7980))

        # Expire Backwater -> passive regen resumes (+286/s)
        bw_until = e.state['career_semantics']['2']['statuses']['backwater']['until']
        f.clock.now = bw_until + 0.1
        br.poll()  # resets credit window after gap
        f.clock.advance(1.0)
        pkts = br.poll()
        self.assertEqual(len(pkts), 1)
        self.assertEqual(f.effect.powers[9], (4286, 7980))

    def test_02_backwater_all_variants_emit_proven_native_buff(self):
        for groups, expected_buff, expected_ms in (
            ((), 151110, 17000),
            ((15311001,), 151113, 17000),
            ((15311101,), 151114, 25000),
            ((15311201,), 151115, 17000),
        ):
            with self.subTest(groups=groups):
                f, r, e = self._ready(groups)
                pkts = route(f, 15311001, 5201)
                self.assertTrue(e.last_result['accepted'], e.last_result)
                adds = _buff_adds(pkts)
                # Pojun (151115) may also control the boss and extend +3s (20000ms)
                self.assertTrue(
                    any(bid == expected_buff and ms >= expected_ms for bid, ms in adds),
                    f'Expected buff {expected_buff} (>={expected_ms}ms), got {adds}',
                )

    def test_03_yunlong_full_five_hits_no_group79_no_cd_flash(self):
        f, r, e = self._ready()
        x, y, z, l = f.f.terrain.point
        f.r.boss.update(physical=(x + 220, y, z, l), wire=(x + 220, y, 10, l))

        expected_gcds = (700, 700, 1300, 500, 1100)
        stages_hit = []
        for i, gcd_ms in enumerate(expected_gcds):
            if i >= 1:
                # Mid-combo overshoot beyond root 300cm (480cm within 500/600cm continuation range)
                f.r.boss.update(physical=(x + 480, y, z, l), wire=(x + 480, y, 10, l))
            pkts = route(f, 15301001, 5301 + i)
            self.assertTrue(e.last_result['accepted'], f'Hit {i+1} rejected: {e.last_result}')
            cds = _cd_rows(pkts)
            # CRITICAL: Group 79 (10800ms) MUST NEVER be emitted!
            self.assertFalse(any(t == 0 and cid == 79 for t, cid, _, _ in cds), f'Hit {i+1} emitted group 79: {cds}')
            self.assertIn((0, 0, gcd_ms, gcd_ms), cds)
            if i < 4:
                self.assertFalse(
                    any(t == 1 and cid == 15301001 and left > 0 for t, cid, left, _ in cds),
                    f'Hit {i+1} flashed 18s CD: {cds}',
                )
            else:
                # Terminal Hit 5 restores remaining 18s CD cleanly
                yl_cds = [(left, tot) for t, cid, left, tot in cds if t == 1 and cid == 15301001 and left > 0]
                self.assertEqual(len(yl_cds), 1, cds)
                self.assertEqual(yl_cds[0][1], 18000)
            pump(f, gcd_ms / 1000.0 + 0.05)
            stages_hit.append(i + 1)

        hits = [v['resolved'] for k, v in f.events if k == 'dungeon_player_hit' and v['spell'] == 15301001]
        self.assertEqual(hits, [15301101, 15301201, 15301301, 15301401, 15301501])
        self.assertNotIn('cloud_combo', e.state['career_semantics']['2']['statuses'])

    def test_04_fulong_authentic_stage_gcd_and_combo_pause(self):
        f, r, e = self._ready()
        # Hit 1: emits group 0 = 430ms
        pkts1 = route(f, 15306001, 5401)
        self.assertTrue(e.last_result['accepted'], e.last_result)
        self.assertIn((0, 0, 430, 430), _cd_rows(pkts1))
        pump(f, 0.20)
        # Pressing Hit 2 too early (0.20s < 0.43s - 0.15s tolerance) is rejected!
        route(f, 15306001, 5402)
        self.assertFalse(e.last_result['accepted'])
        # Advance to 0.43s -> Hit 2 succeeds and sets group 0 = 450ms + group 4 = 1000ms
        f.clock.advance(0.24)
        pkts2 = route(f, 15306001, 5403)
        self.assertTrue(e.last_result['accepted'], e.last_result)
        cds2 = _cd_rows(pkts2)
        self.assertIn((0, 0, 450, 450), cds2)
        self.assertIn((0, 4, 1000, 1000), cds2)
        pump(f, 0.50)
        # At +0.50s after Hit 2, 伏龙枪 is still paused by group 4 (1000ms),
        # BUT 断龙枪 (15303001) CAN immediately follow up!
        route(f, 15306001, 5404)
        self.assertFalse(e.last_result['accepted'])
        route(f, 15303001, 5405)
        self.assertTrue(e.last_result['accepted'], e.last_result)
        # After 1.0s Duanlong GCD (aligned with Xiaoai), 伏龙枪 Hit 1 is ready again
        f.clock.advance(1.02)
        route(f, 15306001, 5406)
        self.assertTrue(e.last_result['accepted'], e.last_result)

    def test_05_menghu_rush_to_target_and_duanlong_followup_hit_and_animations(self):
        # Test Menghu Po (15305001) from 1200cm away -> rushes to 200cm in front of boss -> Duanlong (15303001) hits!
        f, r, e = self._ready([15305100])
        x, y, z, l = f.f.terrain.point
        f.r.boss.update(physical=(x + 1200, y, z, l), wire=(x + 1200, y, 10, l))
        pkts = route(f, 15305001, 5501)
        self.assertTrue(e.last_result['accepted'], e.last_result)
        poll_out = []
        for _ in range(30):
            f.clock.advance(0.05)
            out = f.skills.poll_replies()
            if out:
                poll_out.extend(f.r.accepted(out))
            if f.f.terrain.calls:
                f.f.terrain.complete()
                out2 = f.skills.poll_replies()
                if out2:
                    poll_out.extend(f.r.accepted(out2))
        # Verify real motion event 31 was issued in 0x15f and player arrived near boss!
        tiger_15f = [p for sp, rt, _, p in _cast_15f_info(poll_out) if sp == 15305001 and rt == 0x101]
        self.assertTrue(tiger_15f, 'No 15305001 DEFAULT 0x15f issued')
        self.assertTrue(any(_has_move_event(p) for p in tiger_15f), 'Menghu Po missing event 31 MovePath!')
        # Verify phase committed with real motion_issued=True
        moved_events = [v for k, v in f.events if k == 'career_description_phase_committed' and v.get('root') == 15305001 and v.get('motion_issued') is True]
        self.assertTrue(moved_events, 'motion_issued=True not recorded for Menghu Po')

        # Now immediately cast Duanlong (15303001) -> should play beh=153043 (猛虎+断龙) and HIT boss!
        # Update terrain sample to arrived endpoint (x + 1000) so Duanlong checks from post-dash position
        f.f.terrain.point = (x + 1000, y, z, l)
        f.f.terrain.pos = (x + 1000, y, 10, l)
        dl_pkts = route(f, 15303001, 5502)
        self.assertTrue(e.last_result['accepted'], e.last_result)
        dl_15f = _cast_15f_info(dl_pkts)
        self.assertTrue(any(_has_behavior_event(p, 153043) for _, _, _, p in dl_15f), 'Menghu+Duanlong ack missing beh 153043')
        pump(f, 0.5)
        self.assertTrue(any(k == 'dungeon_player_hit' and v['spell'] == 15303001 and v['damage'] > 0 for k, v in f.events))

        # Also verify Jifeng+Duanlong (153042) and Liefeng+Duanlong (153049) behavior overrides
        for parent, expected_beh in ((15304001, 153042), (15314001, 153049)):
            with self.subTest(parent=parent):
                f2, r2, e2 = self._ready([15304100])
                route(f2, parent, 5510)
                self.assertTrue(e2.last_result['accepted'], e2.last_result)
                pump(f2, 0.55)
                dl2 = route(f2, 15303001, 5511)
                self.assertTrue(e2.last_result['accepted'], e2.last_result)
                self.assertTrue(
                    any(_has_behavior_event(p, expected_beh) for _, _, _, p in _cast_15f_info(dl2)),
                    f'{parent}+Duanlong ack missing beh {expected_beh}',
                )

    def test_06_arrow_wuqu_hit_triggers_instant_tianlong_behavior_153081(self):
        f, r, e = self._ready([15308100])
        route(f, 15308001, 5601)
        self.assertTrue(e.last_result['accepted'], e.last_result)
        pump(f, 0.8)
        self.assertTrue(e.state['career_semantics']['2']['counters'].get('arrow_instant_sky'))

        # Cast Tianlong (15307001) -> delay=0, NO routine 0x3, and BOTH ack & default carry beh 153081!
        tl_pkts = route(f, 15307001, 5602)
        self.assertTrue(e.last_result['accepted'], e.last_result)
        self.assertEqual(e.pending['plan']['stages'][0]['delay'], 0)
        self.assertEqual(e.pending['plan']['stages'][0].get('override'), 153081)
        self.assertTrue(any(_has_behavior_event(p, 153081) for _, _, _, p in _cast_15f_info(tl_pkts)))
        poll_pkts = []
        for _ in range(15):
            f.clock.advance(0.05)
            out = f.skills.poll_replies()
            if out:
                poll_pkts.extend(f.r.accepted(out))
            if f.f.terrain.calls:
                f.f.terrain.complete()
                out2 = f.skills.poll_replies()
                if out2:
                    poll_pkts.extend(f.r.accepted(out2))
        all_15f = _cast_15f_info([*tl_pkts, *poll_pkts])
        self.assertFalse(any(rt == 3 for sp, rt, _, _ in all_15f if sp == 15307001), 'Instant Tianlong emitted charge routine 0x3!')
        self.assertTrue(any(rt == 0x101 and _has_behavior_event(p, 153081) for sp, rt, _, p in all_15f if sp == 15307001))
        self.assertTrue(any(rt == 0x101 and _has_move_event(p) for sp, rt, _, p in all_15f if sp == 15307001))

    def test_07_jifeng_real_15304301_damage_and_non_restarting_channel_ticks(self):
        f, r, e = self._ready()
        before_dingli = r.boss['dingli'][0]
        before_hp = r.boss['hp'][0]
        route(f, 15304001, 5701)
        self.assertTrue(e.last_result['accepted'], e.last_result)
        stages = e.pending['plan']['stages']
        self.assertEqual(len(stages), 6)
        self.assertEqual(stages[0].get('wire_skill', 15304001), 15304001)
        for st in stages[1:]:
            self.assertEqual(st.get('wire_skill'), 15304301)

        poll_pkts = []
        for _ in range(70):
            f.clock.advance(0.05)
            out = f.skills.poll_replies()
            if out:
                poll_pkts.extend(f.r.accepted(out))
        hit_15f = [sp for sp, rt, _, _ in _cast_15f_info(poll_pkts) if rt == 0x101 and sp in (15304001, 15304301)]
        self.assertEqual(hit_15f[0], 15304001)
        self.assertEqual(hit_15f[1:], [15304301] * 5)
        # Must emit native channel progress bar opener (rt=0x0003 with event2=3000ms) and FINISH closer (rt=0x0400)!
        bar_opens = [p for sp, rt, _, p in _cast_15f_info(poll_pkts) if sp == 15304001 and rt == 0x0003]
        self.assertEqual(len(bar_opens), 1, 'Jifeng Qiang missing channel progress bar opener (0x0003)!')
        self.assertIn(struct.pack('>Bi', 2, 3000), bar_opens[0])
        bar_ends = [p for sp, rt, _, p in _cast_15f_info(poll_pkts) if sp == 15304001 and rt == 0x0400]
        self.assertEqual(len(bar_ends), 1, 'Jifeng Qiang missing channel progress bar FINISH (0x0400)!')
        self.assertLess(r.boss['hp'][0], before_hp)
        self.assertLess(r.boss['dingli'][0], before_dingli, 'Jifeng Qiang must deal substantial Dingli damage!')

        # Qisha (15304200): 5000ms bar, and interrupting early with Duanlong (15303001) emits INTERRUPT (0x0200) to close bar!
        f2, r2, e2 = self._ready([15304200])
        route(f2, 15304001, 5702)
        self.assertTrue(e2.last_result['accepted'], e2.last_result)
        early = []
        for _ in range(15):  # 0.75s -> bar opened, mid-channel
            f2.clock.advance(0.05)
            out = f2.skills.poll_replies()
            if out:
                early.extend(f2.r.accepted(out))
        opens2 = [p for sp, rt, _, p in _cast_15f_info(early) if sp == 15304001 and rt == 0x0003]
        self.assertEqual(len(opens2), 1)
        self.assertIn(struct.pack('>Bi', 2, 5000), opens2[0])
        dl_cancel = route(f2, 15303001, 5703)
        self.assertTrue(e2.last_result['accepted'], e2.last_result)
        self.assertTrue(
            any(sp == 15304001 and rt == 0x0200 for sp, rt, _, _ in _cast_15f_info(dl_cancel)),
            'Interrupting Jifeng Qiang with Duanlong must close progress bar via INTERRUPT (0x0200)!',
        )

    def _pump_with_terrain(self, f, steps=25, dt=0.05):
        out = []
        for _ in range(steps):
            f.clock.advance(dt)
            pkts = f.skills.poll_replies()
            if pkts:
                out.extend(f.r.accepted(pkts))
            if f.f.terrain.calls:
                f.f.terrain.complete()
                pkts2 = f.skills.poll_replies()
                if pkts2:
                    out.extend(f.r.accepted(pkts2))
        return out

    def _move_points(self, packet):
        from common_motion_protocol import _one
        tgts = packet[32]
        off = 33 + tgts * 8
        ev_cnt = packet[off + 4]
        block = packet[off + 5:-8]
        cur = 0
        for _ in range(ev_cnt):
            if cur >= len(block):
                break
            tag = block[cur]
            if tag == 31:
                end = _one(block, cur)
                ev = block[cur:end]
                # tag(1) + target(1) + heading(2) + count(1) + count*(3B x, 3B y, 3B z, 1B layer = 10B)
                cnt = ev[4]
                pts = []
                p = 5
                for _i in range(cnt):
                    x = int.from_bytes(ev[p:p+3], 'big')
                    y = int.from_bytes(ev[p+3:p+6], 'big')
                    z = int.from_bytes(ev[p+6:p+9], 'big')
                    layer = ev[p+9]
                    pts.append((x, y, z, layer))
                    p += 10
                return pts
            try:
                cur = _one(block, cur)
            except ValueError:
                break
        return None

    def test_08_shiziqiang_cross_spear_combos_and_fulong_followups(self):
        # 1) 伏龙枪两段 -> 烈风枪 -> 断龙枪 triggers 十字枪 (2 stages: 15302201/beh 154093 横扫 -> 15302301/beh 154094 敲头, double Baqi cost!)
        f, r, e = self._ready()
        f.effect.powers[9] = (7980, 7980)
        route(f, 15306001, 5801)
        self.assertTrue(e.last_result['accepted'], e.last_result)
        pump(f, 0.5)
        route(f, 15306001, 5809)
        self.assertTrue(e.last_result['accepted'], e.last_result)
        pump(f, 0.5)
        route(f, 15314001, 5802)
        self.assertTrue(e.last_result['accepted'], e.last_result)
        pump(f, 0.4)
        baqi_before = f.effect.powers[9][0]
        dl_pkts = route(f, 15303001, 5803)
        self.assertTrue(e.last_result['accepted'], e.last_result)
        self.assertTrue(any(_has_behavior_event(p, 154093) for _, _, _, p in _cast_15f_info(dl_pkts)), 'Cross-spear ack missing beh 154093 (横扫)')
        # Spends 2x 20% = 40% Baqi (3192)
        self.assertEqual(baqi_before - f.effect.powers[9][0], 3192)
        # Stage 1 (横扫 15302201 / beh 154093) fires immediately; Stage 2 (敲头 15302301 / beh 154094) fires at +0.5s
        poll_dl = self._pump_with_terrain(f, 20, 0.05)
        dl_cast_info = _cast_15f_info(poll_dl)
        self.assertTrue(any(sp == 15302201 and _has_behavior_event(p, 154093) for sp, _, _, p in dl_cast_info), 'Cross-spear missing stage 1 (15302201 / beh 154093 横扫)')
        self.assertTrue(any(sp == 15302301 and _has_behavior_event(p, 154094) for sp, _, _, p in dl_cast_info), 'Cross-spear missing stage 2 (15302301 / beh 154094 敲头)')
        dl_hits = [v for k, v in f.events if k == 'dungeon_player_hit' and v['spell'] == 15303001 and v['damage'] > 0]
        self.assertEqual(len(dl_hits), 2, f'Cross-spear must deal 2 hits (横扫 + 敲头), got {len(dl_hits)}')

        # 2) 烈风枪 -> 疾风枪 -> 断龙枪 ALSO triggers 十字枪 (横扫 154093 + 敲头 154094) and hits even when facing away!
        f2, r2, e2 = self._ready([15304100])
        f2.effect.powers[9] = (7980, 7980)
        x2, y2, z2, l2 = f2.f.terrain.point
        # Boss is at +X (x2+200), while route() uses caster_direction=pi (-X, facing away!)
        f2.r.boss.update(physical=(x2 + 200, y2, z2, l2), wire=(x2 + 200, y2, 10, l2))
        route(f2, 15314001, 5810)
        self.assertTrue(e2.last_result['accepted'], e2.last_result)
        pump(f2, 0.50)
        route(f2, 15304001, 5811)
        self.assertTrue(e2.last_result['accepted'], e2.last_result)
        pump(f2, 0.55)
        hp2_before = r2.boss['hp'][0]
        dl2 = route(f2, 15303001, 5812)
        self.assertTrue(e2.last_result['accepted'], e2.last_result)
        self.assertTrue(any(_has_behavior_event(p, 154093) for _, _, _, p in _cast_15f_info(dl2)), 'Liefeng->Jifeng->Duanlong missing beh 154093 (横扫)')
        poll_dl2 = self._pump_with_terrain(f2, 20, 0.05)
        self.assertTrue(any(sp == 15302301 and _has_behavior_event(p, 154094) for sp, _, _, p in _cast_15f_info(poll_dl2)), 'Liefeng->Jifeng->Duanlong missing beh 154094 (敲头)')
        self.assertLess(r2.boss['hp'][0], hp2_before, 'Liefeng->Jifeng->Duanlong Cross Spear must not be clipped by front_halfplane!')

        # 3) 伏龙枪按1下不得衔接断龙枪(不重置断龙CD、不触发153045)；连按2下(15306101->15306201)才重置CD、触发153045(0x21+EV31 150cm -> 0x101)且无锁定可命中!
        f3, r3, e3 = self._ready()
        # First put Duanlong (15303001) on CD by casting it directly (Duanlong has 1.0s GCD)
        dl0 = route(f3, 15303001, 5819)
        self.assertTrue(e3.last_result['accepted'], e3.last_result)
        self.assertFalse(any(_has_behavior_event(p, 153045) for _, _, _, p in _cast_15f_info(dl0)))
        pump(f3, 1.05)
        f3.clock.advance(0.20)
        # Single tap of Fulong (stage 1) must NOT reset Duanlong CD and must NOT set dragon_followup!
        route(f3, 15306001, 5820)
        self.assertTrue(e3.last_result['accepted'], e3.last_result)
        pump(f3, 0.5)
        self.assertIsNone(e3.state['career_semantics']['2']['statuses'].get('dragon_followup'))
        self.assertGreater(r3.cooldowns.get(15303001, 0), f3.clock(), 'Duanlong CD must NOT reset after 1 Fulong press!')
        dl_blocked = route(f3, 15303001, 5821)
        self.assertTrue(any(len(p) >= 8 and int.from_bytes(p[4:8], 'big') == 0x17D for p in dl_blocked),
                        'Duanlong must be rejected with 0x17D while on CD after only 1 Fulong press!')

        # Second press of Fulong (stage 2) resets Duanlong CD & enables 153045 (with forward EV31 +150cm on 0x21) even without locked target!
        route(f3, 15306001, 5822, target=0)
        self.assertTrue(e3.last_result['accepted'], e3.last_result)
        pump(f3, 0.5)
        self.assertEqual(e3.state['career_semantics']['2']['statuses']['dragon_followup']['from_skill'], 15306001)
        self.assertEqual(e3.state['career_semantics']['2']['statuses']['dragon_followup']['fulong_stage'], 2)
        hp3_1 = r3.boss['hp'][0]
        dl4 = route(f3, 15303001, 5824, target=0)
        self.assertTrue(e3.last_result['accepted'], e3.last_result)
        self.assertTrue(any(_has_behavior_event(p, 153045) for _, _, _, p in _cast_15f_info(dl4)))
        st4 = e3.pending['plan']['stages'][0]
        self.assertEqual(st4['open_routine'], 0x21)
        self.assertEqual(st4['delay'], 0.0)
        self.assertTrue(st4.get('split_open'))
        poll4 = self._pump_with_terrain(f3, 20, 0.05)
        open4 = [p for sp, rt, _, p in _cast_15f_info(poll4) if sp == 15303101 and rt == 0x21 and _has_behavior_event(p, 153045)]
        self.assertTrue(open4, 'Missing 153045 0x21 open packet')
        pts4 = self._move_points(open4[0])
        self.assertIsNotNone(pts4, '153045 0x21 open packet missing forward EV31 (+150cm)!')
        # route() uses direction=pi (-X), so forward +150cm moves -150 in X!
        self.assertAlmostEqual(pts4[1][0] - pts4[0][0], -150, delta=3)
        self.assertTrue(any(rt == 0x101 and _has_behavior_event(p, 153045) for sp, rt, _, p in _cast_15f_info(poll4) if sp == 15303101))
        self.assertLess(r3.boss['hp'][0], hp3_1, 'Unlocked Fulong-2 -> Duanlong must still deal real damage!')

    def test_09_menghu_two_point_full_dash_and_close_range_no_degenerate_move(self):
        f, r, e = self._ready([15305100])
        x, y, z, l = f.f.terrain.point
        f.r.boss.update(physical=(x + 1200, y, z, l), wire=(x + 1200, y, 10, l))
        route(f, 15305001, 5901)
        self.assertTrue(e.last_result['accepted'], e.last_result)
        poll_out = self._pump_with_terrain(f, 25)
        tiger_15f = [p for sp, rt, _, p in _cast_15f_info(poll_out) if sp == 15305001 and rt == 0x101]
        self.assertTrue(tiger_15f)
        pts = self._move_points(tiger_15f[0])
        self.assertIsNotNone(pts)
        # Single-group 2-point path directly from x to x + 1000 (1200 - 200 stop)
        self.assertEqual(len(pts), 2, f'Expected 2-point single-group dash, got {pts}')
        self.assertAlmostEqual(pts[1][0] - pts[0][0], 1000, delta=10)

        # Close-range (< 200cm): skips degenerate zero-length MovePath while still dealing damage!
        f2, r2, e2 = self._ready([15305100])
        x2, y2, z2, l2 = f2.f.terrain.point
        f2.r.boss.update(physical=(x2 + 120, y2, z2, l2), wire=(x2 + 120, y2, 10, l2))
        route(f2, 15305001, 5902)
        poll_out2 = self._pump_with_terrain(f2, 25)
        tiger2 = [p for sp, rt, _, p in _cast_15f_info(poll_out2) if sp == 15305001 and rt == 0x101]
        self.assertTrue(tiger2)
        self.assertIsNone(self._move_points(tiger2[0]), 'Close-range Menghu should not emit zero-length MovePath')
        self.assertTrue(any(k == 'dungeon_player_hit' and v['spell'] == 15305001 and v['damage'] > 0 for k, v in f2.events))

    def test_10_guanjia_arrow_500ms_charge_bar_and_hit(self):
        f, r, e = self._ready([15308100])
        hp0 = r.boss['hp'][0]
        route(f, 15308001, 6001)
        self.assertTrue(e.last_result['accepted'], e.last_result)
        st = e.pending['plan']['stages'][0]
        self.assertEqual(st['delay'], 500.0)
        self.assertEqual(st['open_routine'], 3)
        # open packet carries event 2 (duration = 500ms)
        self.assertIn(struct.pack('>Bi', 2, 500), st['open'])
        # Before 500ms -> no hit yet
        pump(f, 0.35)
        self.assertEqual(r.boss['hp'][0], hp0)
        # After 500ms -> hits!
        pump(f, 0.30)
        self.assertLess(r.boss['hp'][0], hp0)

    def test_11_tianlong_charged_800ms_bar_and_forward_1800cm_dash(self):
        f, r, e = self._ready()
        hp0 = r.boss['hp'][0]
        route(f, 15307001, 6101)
        self.assertTrue(e.last_result['accepted'], e.last_result)
        st = e.pending['plan']['stages'][0]
        self.assertEqual(st['delay'], 800.0)
        self.assertEqual(st['open_routine'], 3)
        self.assertIn(struct.pack('>Bi', 2, 800), st['open'])
        # Before 800ms -> still charging, no hit
        self._pump_with_terrain(f, 10, 0.05)  # 0.5s
        self.assertEqual(r.boss['hp'][0], hp0)
        # Complete 800ms charge + terrain -> emits 2-point forward 1800cm MovePath and hits!
        poll_out = self._pump_with_terrain(f, 15, 0.05)
        tl_15f = [p for sp, rt, _, p in _cast_15f_info(poll_out) if sp == 15307001 and rt == 0x101]
        self.assertTrue(tl_15f)
        pts = self._move_points(tl_15f[0])
        self.assertIsNotNone(pts)
        self.assertEqual(len(pts), 2, f'Expected 2-point Tianlong dash, got {pts}')
        # audit route() sends caster_direction=math.pi (-X), so forward 1800cm moves -1800 in X!
        self.assertAlmostEqual(pts[1][0] - pts[0][0], -1800, delta=15)
        self.assertLess(r.boss['hp'][0], hp0)

    def test_12_yunlong_snaps_to_target_at_range(self):
        f, r, e = self._ready()
        x, y, z, l = f.f.terrain.point
        f.r.boss.update(physical=(x + 280, y, z, l), wire=(x + 280, y, 10, l))
        route(f, 15301001, 6201)
        self.assertTrue(e.last_result['accepted'], e.last_result)
        poll_out = self._pump_with_terrain(f, 20, 0.05)
        yl_15f = [p for sp, rt, _, p in _cast_15f_info(poll_out) if sp == 15301101 and rt == 0x101]
        self.assertTrue(yl_15f)
        pts = self._move_points(yl_15f[0])
        self.assertIsNotNone(pts)
        self.assertEqual(len(pts), 2)
        # Snaps from x to x + 140 (280 - 140 stop)
        self.assertAlmostEqual(pts[1][0] - pts[0][0], 140, delta=10)
        self.assertTrue(any(k == 'dungeon_player_hit' and v['spell'] == 15301001 and v['damage'] > 0 for k, v in f.events))

    def test_13_fulong_basic_attack_emits_forward_ev31_move_path(self):
        # 伏龙枪1段 (15306101) & 2段 (15306201) must emit forward event31 MovePath (+116.82cm / +130.03cm)
        # along caster_direction (route() uses direction=pi -> -X forward) so client never drifts backward!
        f, r, e = self._ready()
        route(f, 15306001, 6301)
        self.assertTrue(e.last_result['accepted'], e.last_result)
        out1 = self._pump_with_terrain(f, 10, 0.05)
        pkts1 = [p for sp, rt, _, p in _cast_15f_info(out1) if sp == 15306101 and rt == 0x101]
        self.assertTrue(pkts1, 'Missing 15306101 default 0x15f')
        pts1 = self._move_points(pkts1[0])
        self.assertIsNotNone(pts1, '15306101 missing event31 MovePath!')
        self.assertAlmostEqual(pts1[1][0] - pts1[0][0], -117, delta=3)

        route(f, 15306001, 6302)
        self.assertTrue(e.last_result['accepted'], e.last_result)
        out2 = self._pump_with_terrain(f, 10, 0.05)
        pkts2 = [p for sp, rt, _, p in _cast_15f_info(out2) if sp == 15306201 and rt == 0x101]
        self.assertTrue(pkts2, 'Missing 15306201 default 0x15f')
        pts2 = self._move_points(pkts2[0])
        self.assertIsNotNone(pts2, '15306201 missing event31 MovePath!')
        self.assertAlmostEqual(pts2[1][0] - pts2[0][0], -130, delta=3)

    def test_14_tianlong_kuanglong_liefeng_and_duanlong_aligned_gcds(self):
        # 1) 蓄力天龙扑月下发 800ms 组0（对齐小爱 completion_ms=800ms），防止 380ms 自断蓄力
        f, r, e = self._ready()
        tl_pkts = route(f, 15307001, 6401)
        self.assertTrue(e.last_result['accepted'], e.last_result)
        self.assertIn((0, 0, 800, 800), _cd_rows(tl_pkts))

        # 2) 狂龙震下发 800ms 组0（武曲 500ms），不再卡 1500ms 硬直
        f2, r2, e2 = self._ready()
        kl_pkts = route(f2, 15309001, 6402)
        self.assertTrue(e2.last_result['accepted'], e2.last_result)
        self.assertIn((0, 0, 800, 800), _cd_rows(kl_pkts))

        f2w, _, e2w = self._ready([15309100])
        klw_pkts = route(f2w, 15309001, 6403)
        self.assertTrue(e2w.last_result['accepted'], e2w.last_result)
        self.assertIn((0, 0, 500, 500), _cd_rows(klw_pkts))

        # 3) 烈风枪恢复原表 460ms 组0 + 350ms 组9（对齐小爱 437ms 拒/669ms 放行）
        f3, _, e3 = self._ready()
        lf_pkts = route(f3, 15314001, 6404)
        self.assertTrue(e3.last_result['accepted'], e3.last_result)
        cds_lf = _cd_rows(lf_pkts)
        self.assertIn((0, 0, 460, 460), cds_lf)
        self.assertIn((0, 9, 350, 350), cds_lf)

    def test_15_instant_tianlong_emits_and_clears_native_zhanyi_buffs(self):
        # 1) 贯甲箭·武曲命中 -> 0x161 战意 Buff 153028 (run_forever=True, ms=0) -> 天龙扑月瞬发消耗 -> 0x162 移除 153028
        f, r, e = self._ready([15308100])
        route(f, 15308001, 6501)
        self.assertTrue(e.last_result['accepted'], e.last_result)
        arrow_out = self._pump_with_terrain(f, 20, 0.05)
        self.assertIn((153028, 0), _buff_adds(arrow_out), '贯甲箭·武曲命中未下发 153028 战意 Buff')
        # 持有 153028 战意 Buff 时一段跳 (1101091) 必须能正常通过 IsHaveBuff Category 104 校验
        f.clock.advance(0.6)
        route(f, 1101091, 6509)
        self.assertTrue(e.last_result['accepted'], f'持有 153028 战意 Buff 时一段跳被拒: {e.last_result}')
        f.clock.advance(0.6)
        tl_pkts = route(f, 15307001, 6502)
        self.assertTrue(e.last_result['accepted'], e.last_result)
        self.assertIn(153028, _buff_removes(tl_pkts), '瞬发天龙扑月施放后未移除 153028 Buff')
        self.assertTrue(any(_has_behavior_event(p, 153081) for _, _, _, p in _cast_15f_info(tl_pkts)))

        # 2) 云龙五现命中 -> 0x161 战意 Buff 153031 (5000ms) -> 天龙扑月瞬发消耗 -> 0x162 移除 153031，且不走 800ms 蓄力组0
        f2, r2, e2 = self._ready()
        route(f2, 15301001, 6511)
        self.assertTrue(e2.last_result['accepted'], e2.last_result)
        yl_out = self._pump_with_terrain(f2, 12, 0.05)
        self.assertTrue(any(bid == 153031 and ms == 5000 for bid, ms in _buff_adds(yl_out)), '云龙五现命中未下发 153031 战意 Buff')
        f2.clock.advance(1.0)
        tl2_pkts = route(f2, 15307001, 6512)
        self.assertTrue(e2.last_result['accepted'], e2.last_result)
        self.assertIn(153031, _buff_removes(tl2_pkts), '云龙后瞬发天龙扑月未移除 153031 Buff')
        self.assertNotIn((0, 0, 800, 800), _cd_rows(tl2_pkts), '云龙后瞬发天龙扑月不应下发 800ms 蓄力组0')

        # 3) 猛虎破·七杀施放 -> 0x161 战意 Buff 153031 (25000ms)，施放天龙不提前移除
        f3, r3, e3 = self._ready([15305200])
        mh_pkts = route(f3, 15305001, 6521)
        self.assertTrue(e3.last_result['accepted'], e3.last_result)
        self.assertTrue(any(bid == 153031 and ms == 25000 for bid, ms in _buff_adds(mh_pkts)), '猛虎破·七杀未下发 25s 153031 战意 Buff')
        f3.clock.advance(1.0)
        tl3_pkts = route(f3, 15307001, 6522)
        self.assertTrue(e3.last_result['accepted'], e3.last_result)
        self.assertNotIn(153031, _buff_removes(tl3_pkts), '猛虎破·七杀 25s 持续期内施放天龙不应移除 153031')

    def test_16_gm_dummy_receives_tag35_bati_hurt_and_zero_snapback(self):
        from native_dungeon_packets import (
            BATI_HURT_BEHAVIOR_ID, _cast_layout, append_damage_feedback,
            npc_damage_feedback, with_hurt_behavior,
        )
        from native_world_mob_runtime import WorldMobRuntime
        from native_yanwu import resources as yanwu_resources
        from skill_protocol import build_cast_visual_probe

        caster = (1 << 48) | 0x223344
        dummy = (2 << 48) | 0x990001
        ydata = yanwu_resources()

        # 1) Both normal (10112320) and boss (10112322) GM dummies emit 1002 with E_ST_BIND (12, 1) and stay control_immune
        for tid in (10112320, 10112322):
            mob = dict(actor=dummy, point_id='990001', template_id=tid,
                       original_definition=ydata['definitions'][str(tid)], alive=True, generation=1)
            pkts = WorldMobRuntime._dummy_born_buffs(mob)
            self.assertTrue(mob['control_immune'])
            buff_1002 = [p for p in pkts if struct.unpack_from('>I', p, 24)[0] == 1002]
            self.assertEqual(len(buff_1002), 1)
            self.assertIn(b'\x01\x0c\x00\x01', buff_1002[0][46:])
            self.assertEqual(bool(mob.get('super_armor')), tid == 10112322)

        # 2) WorldMobRuntime._apply_control_immune_hurt_behavior injects native tag 35 (8004, strike_type=0)
        #    for control_immune / GM dummy targets while preserving event 37 damage + 灼魂 extra split
        fake_w = WorldMobRuntime.__new__(WorldMobRuntime)
        fake_w.state = {'mobs': {dummy: {'actor': dummy, 'point_id': '990001', 'control_immune': True, 'alive': True, 'generation': 1}}}
        fake_w._dummy_pos_resync = {}
        fake_w._schedule_dummy_pos_resync(fake_w.state['mobs'][dummy], 100.0)
        self.assertEqual(fake_w._dummy_pos_resync, {}, 'GM dummy must not schedule 0x7 rubber-band snapback')

        raw15f = append_damage_feedback(
            build_cast_visual_probe(15303101, caster, 77, targets=[dummy], routine=0x101, caster_direction=1.0),
            [(dummy, 67442, 49454964, 0, 8014, 0)],
            caster=caster, skill_id=15303101, request_flow=77,
        )
        out = fake_w._apply_control_immune_hurt_behavior([raw15f])
        self.assertEqual(len(out), 1)
        targets, count_at, end, tags = _cast_layout(out[0])
        self.assertEqual(targets, [dummy])
        self.assertIn(35, tags)
        self.assertIn(37, tags)
        self.assertIn(struct.pack('>BBiB', 35, 2, BATI_HURT_BEHAVIOR_ID, 0), out[0][count_at + 1:end])
        # Idempotent on second pass
        self.assertEqual(with_hurt_behavior(out[0], {dummy: BATI_HURT_BEHAVIOR_ID}), out[0])
        # Damage + 灼魂 extra feedback intact
        self.assertEqual(
            npc_damage_feedback(out[0], caster),
            [{'target': str(dummy), 'amount': 67442, 'current_hp': 49454964, 'critical': False, 'extra': 8014, 'weather': 0}],
        )


if __name__ == '__main__':
    unittest.main()
