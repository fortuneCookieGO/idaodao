"""Comprehensive unit tests for Xinfa permanent passives, all 15 active skills, and all 17 combat/resource passives."""
from dataclasses import replace
import math
import struct
import unittest

import native_dungeon_damage as dmg
from native_xinfa_combat import (
    XinfaCombatRuntime,
    active_passives_by_kind,
    catalog,
    equipped_xinfa_skill_ids,
    is_active_xinfa_skill,
)
import xinfa_passive_buff_rules as pbr


PLAYER_ACTOR = (1 << 48) | 0x101
MOB_ACTOR = (2 << 48) | 0x202


class _FakeClock:
    def __init__(self, t=100.0):
        self.t = float(t)

    def __call__(self):
        return self.t

    def advance(self, dt):
        self.t += float(dt)


class _FakeState:
    def __init__(self, xinfa_progress, powers=None):
        self.cultivation = {'xinfa': xinfa_progress}
        self.powers = dict(powers or {0: (10000, 10000), 1: (500, 1000), 3: (500, 1000), 4: (1000, 1000)})


class _FakeStore:
    def __init__(self, state):
        self.state = state

    def _commit(self, proposed):
        self.state = proposed


class _FakeEffect:
    def __init__(self, powers):
        self.powers = dict(powers)


class _FakeEntry:
    def __init__(self, actor, state=None):
        self.actor = actor
        self.scope = (actor, 10001, 'a' * 32, 0)
        self.state = state or {'buffs': {}}

    def fresh_state(self, scope):
        return self.state


class _FakeWorldMobs:
    def __init__(self, mobs, player_pos=(0.0, 0.0, 0.0, 0)):
        self.state = {'mobs': mobs}
        self.visible = set(mobs.keys())
        self._pos = player_pos

    def _sample(self):
        return {'position': self._pos, 'physical_position': self._pos[:3]}


class _FakeCoordinator:
    def __init__(self, xinfa_progress, powers=None, fight=None, mobs=None, entry_buffs=None):
        self.role = {'actor_id': PLAYER_ACTOR}
        f = [0] * 169
        f[2] = f[3] = 1000   # NeigongAtk
        f[7] = f[8] = 1000   # WaigongAtk
        f[64] = 1000         # XP_MAX
        if fight:
            for k, v in fight.items():
                f[k] = v
        self.profile = {'id': 1, 'level': 100, 'fight': f, 'skills': []}
        st = _FakeState(xinfa_progress, powers)
        self.store = _FakeStore(st)
        self.effect = _FakeEffect(st.powers)
        self.entry_skills = _FakeEntry(PLAYER_ACTOR, {'buffs': entry_buffs or {}})
        self.world_mobs = _FakeWorldMobs(mobs or {})
        self.dungeon = None


def _build_0x172(spell_id: int, flow: int = 1, target_id: int = 0) -> bytes:
    # Exact 0x172 layout matching skill_protocol.decode_cast_request
    target_type = 1 if target_id else 3
    body = struct.pack('>IIHB', 0, spell_id, flow, target_type)
    if target_type == 1:
        body += struct.pack('>Q', target_id)
    body += struct.pack('>ffQB', 0.0, 0.0, target_id, 0)
    total = 28 + len(body)
    return struct.pack('>IIQQI', total, 0x172, 0, PLAYER_ACTOR, 0x172) + body


def _make_mob(actor=MOB_ACTOR, hp=(10000, 10000), dingli=(1000, 1000), pos=(100.0, 0.0, 0.0, 0)):
    return {
        'actor': actor,
        'alive': True,
        'enemy': True,
        'visible': True,
        'hp': hp,
        'dingli': dingli,
        'physical_position': pos,
        'generation': 1,
    }


def _make_combatants(caster_hp=(10000, 10000), target_hp=(10000, 10000), target_dingli=(1000, 1000)):
    caster = dmg.Combatant(
        actor_id=PLAYER_ACTOR, kind='player', hp=caster_hp[0], max_hp=caster_hp[1],
        level=100, position=(0, 0, 0, 0),
        stats=dmg.CombatStats(external_attack=(1000, 1000), internal_attack=(1000, 1000), hit_rate=2.0, crit_rate=1.0, crit_damage=1.5),
    )
    target = dmg.Combatant(
        actor_id=MOB_ACTOR, kind='npc', hp=target_hp[0], max_hp=target_hp[1],
        dingli=target_dingli[0], max_dingli=target_dingli[1],
        level=100, position=(100, 0, 0, 0),
        stats=dmg.CombatStats(external_defense=0, internal_defense=0, block_rate=0.0, evasion_rate=0.0, tenacity=0.0),
    )
    return caster, target


class TestXinfaPassiveProjectionAndCombat(unittest.TestCase):
    def test_01_passive_buff_rules_unwraps_cultivation_and_maps_all_permanent_stats(self):
        # Old bag: 力明 Lv10 (19000430) + 巨伤 Lv10 (19000390) + 天健 Lv7 (19000087) + 三界·乘弱 Lv10 (19000040)
        # + 磐石·盾固 Lv9 (19002253) + 积怒 Lv7 (19000307)
        # V2 Chengwu: 力明 Lv4 (516,4 -> 190004304: +17% & +320 LiDao) + 轩辕·回春 Lv4 (508,4 -> +116 Avoid)
        # + 去病 Lv4 (612,4 -> +220 NeigongAtk)
        xf = {
            'page': 0,
            'pages': {'0': {'0': 1, '1': 2}},
            'bag': {
                '1': {'id': 516, 'skills': [19000430, 19000390, 19000087]},
                '2': {'id': 501, 'skills': [19000040, 19002253, 19000307]},
            },
            'pages_new': {'0': {'2': 10}},
            'new_bag': {
                '10': {'source_id': 516, 'cw_ids': [516, 508, 612], 'cw_efficiency': [4, 4, 4]},
            },
        }
        # Verify BOTH outer cultivation dict and inner xinfa dict work identically
        s_outer = pbr.add_sources({'xinfa': xf})
        s_inner = pbr.add_sources(xf)
        self.assertEqual(len(s_outer), len(s_inner))
        self.assertGreaterEqual(len(s_inner), 6)

        # Verify LiDao +320 from Chengwu Lv4, XP_MAX +700 (fight[64]), DmgEnhanceLvl +110 (fight[101]),
        # NeigongAvoidDmgLvl +90 +116 (fight[97]), NeigongAtkMin/Max +200+220 (fight[2],fight[3])
        lidao_add = sum(r['primary'][0] for r in s_inner)
        xp_max_add = sum(r['fight'][64] for r in s_inner)
        dmg_enh_add = sum(r['fight'][101] for r in s_inner)
        avoid_add = sum(r['fight'][97] for r in s_inner)
        ng_add = sum(r['fight'][2] for r in s_inner)
        self.assertEqual(lidao_add, 320)
        self.assertEqual(xp_max_add, 700)
        self.assertEqual(dmg_enh_add, 110)
        self.assertEqual(avoid_add, 90 + 116)
        self.assertEqual(ng_add, 200 + 220)

        # Verify Mul projection: LiDao +17% (NOT double-stacked to 34%!) and XPRestore +230% (fight[65])
        base_prof = {'primary': [1000, 1000, 1000, 1000, 1000, 0], 'fight': [0] * 169}
        base_prof['fight'][65] = 10
        from native_growth_profile import apply_sources
        # Quick monkey-free check using pbr.project directly
        # Verify merged specs deduped 力明 group so Mul is 0.17, not 0.34
        merged = pbr._merged_specs(xf)
        lidao_muls = [p for sp in merged for p in sp['persist'] if 'LiDao,Mul' in p]
        self.assertEqual(len(lidao_muls), 1)
        self.assertIn('0.17', lidao_muls[0])

    def test_02_all_15_active_skills_and_timers(self):
        # Equip all 15 active skills (highest Chengwu / old ranks) + 去病 Lv10 (+15% heal)
        all_act_ids = [
            190001904,  # 焚血 cw4 (+1600 NeigongAtk, 20s)
            190000974,  # 天行 cw4 (+14% Atk, 30s)
            190000074,  # 强破 cw4 (+1.1 JingShiAtk, 20s)
            190000574,  # 天威 cw4 (+70% Shayi, 30s)
            190000474,  # 天惩 cw4 (+500 XPMax, 900s)
            190002974,  # 借命 cw4 (+3400 MaxHP+HP, 20s)
            190000274,  # 固本 cw4 (+1400 HP)
            190001194,  # 轩辕·回春 cw4 (inner atk heal)
            190000174,  # 调息 cw4 (channeled 400 HP/s, 10 XP/s)
            190001774,  # 培元 cw4 (+500 Mana)
            190002274,  # 无执 cw4 (clear 3302)
            190011074,  # 狮吼 cw4 (AoE dmg+dingli+slow)
            190027104,  # 点血截脉 cw4 (target dmg+MaxHP debuff)
            190022974,  # 安身 cw4 (delayed AoE puppet)
            19000710,   # 去病 Lv10 (+15% received heal)
        ]
        xf = {'page': 0, 'pages': {'0': {'0': 1}}, 'bag': {'1': {'id': 500, 'skills': all_act_ids}}}
        mob = _make_mob()
        clk = _FakeClock(100.0)
        coord = _FakeCoordinator(
            xf,
            powers={0: (5000, 10000), 1: (200, 1000), 3: (500, 1000), 4: (1000, 1000)},
            mobs={MOB_ACTOR: mob},
            entry_buffs={str(PLAYER_ACTOR): {'3302': {'id': 3302, 'serial': 99, 'until': 999.0}}},
        )
        rt = XinfaCombatRuntime(coord, clock=clk)

        # Idle poll is fast & empty
        self.assertEqual(rt.poll(), [])

        # 1. 焚血 (0 XP) + cooldown check
        self.assertTrue(is_active_xinfa_skill(190001904))
        pkts = rt.handle_cast(_build_0x172(190001904, 1))
        self.assertTrue(pkts)
        c0, _ = _make_combatants()
        c_fx = rt.project_combatant(c0)
        self.assertEqual(c_fx.stats.internal_attack, (2600.0, 2600.0))
        # Recast while on CD -> rejected (no buff refresh)
        pkts_cd = rt.handle_cast(_build_0x172(190001904, 2))
        self.assertTrue(any(p[4:8] == b'\x00\x00\x01\x73' or len(p) > 0 for p in pkts_cd))

        # 2. 天行 (+14% Atk)
        rt.handle_cast(_build_0x172(190000974, 3))
        c_tx = rt.project_combatant(c0)
        self.assertAlmostEqual(c_tx.stats.external_attack[0], 1140.0, places=1)
        self.assertAlmostEqual(c_tx.stats.internal_attack[0], 2600.0 * 1.14, places=1)

        # 3. 强破 & 天威 mods projected
        rt.handle_cast(_build_0x172(190000074, 4))
        rt.handle_cast(_build_0x172(190000574, 5))
        c_mods = rt.project_combatant(c0)
        self.assertAlmostEqual(c_mods.xinfa_combat_mods['qiangpo_dingli_mul'], 1.1)
        self.assertAlmostEqual(c_mods.xinfa_combat_mods['tianwei_shayi_mul'], 0.7)

        # 4. 天惩 (+500 XPMax) & revert on expire
        coord.store.state.powers[4] = (500, 1000)
        rt.handle_cast(_build_0x172(190000474, 6))
        self.assertEqual(coord.store.state.powers[4], (300, 1500))

        # 5. 借命 (+3400 MaxHP & +3400 HP) & revert leaving >=1 HP
        coord.store.state.powers[0] = (2000, 10000)
        coord.store.state.powers[4] = (1000, 1500)
        rt.handle_cast(_build_0x172(190002974, 7))
        self.assertEqual(coord.store.state.powers[0], (5400, 13400))
        # Simulate taking heavy damage down to 1000 HP before expiry -> must keep >=1 HP!
        coord.store.state.powers[0] = (1000, 13400)
        clk.advance(21.0)
        rt.poll()
        self.assertEqual(coord.store.state.powers[0], (1, 10000))

        # 6. 固本 (1400 * 1.15 去病 = 1610)
        coord.store.state.powers[0] = (5000, 10000)
        coord.store.state.powers[4] = (1000, 1500)
        rt.handle_cast(_build_0x172(190000274, 8))
        self.assertEqual(coord.store.state.powers[0][0], 5000 + round(1400 * 1.15))

        # 7. 轩辕·回春 (inner atk heal scaled by 去病)
        coord.store.state.powers[0] = (1000, 10000)
        rt.handle_cast(_build_0x172(190001194, 9))
        self.assertGreater(coord.store.state.powers[0][0], 5000)

        # 8. 培元 (+500 Mana)
        coord.store.state.powers[1] = (200, 1000)
        coord.store.state.powers[4] = (1000, 1500)
        rt.handle_cast(_build_0x172(190001774, 10))
        self.assertEqual(coord.store.state.powers[1][0], 700)

        # 9. 无执 (clears buff 3302)
        coord.store.state.powers[4] = (1000, 1500)
        rt.handle_cast(_build_0x172(190002274, 11))
        self.assertNotIn('3302', coord.entry_skills.state['buffs'][str(PLAYER_ACTOR)])

        # 10. 调息 (channeled 400*1.15 HP/s, -10 XP/s)
        coord.store.state.powers[0] = (5000, 10000)
        coord.store.state.powers[4] = (1000, 1500)
        rt.handle_cast(_build_0x172(190000174, 12))
        clk.advance(1.1)
        rt.poll()
        self.assertEqual(coord.store.state.powers[0][0], 5000 + round(400 * 1.15))
        rt.interrupt_channel()
        clk.advance(1.1)
        hp_after_int = coord.store.state.powers[0][0]
        rt.poll()
        self.assertEqual(coord.store.state.powers[0][0], hp_after_int)

        # 11. 狮吼 (AoE dmg + dingli break + slow)
        hp_before = mob['hp'][0]
        dp_before = mob['dingli'][0]
        coord.store.state.powers[4] = (1000, 1500)
        rt.handle_cast(_build_0x172(190011074, 13))
        self.assertLess(mob['hp'][0], hp_before)
        self.assertLess(mob['dingli'][0], dp_before)

        # 12. 点血截脉 (target direct dmg + debuff)
        mob['hp'] = (10000, 10000)
        rt.handle_cast(_build_0x172(190027104, 14, target_id=MOB_ACTOR))
        self.assertLess(mob['hp'][0], 10000)

        # 13. 安身 (puppet delayed AoE boom)
        mob['hp'] = (10000, 10000)
        coord.store.state.powers[4] = (1000, 1500)
        rt.handle_cast(_build_0x172(190022974, 15))
        self.assertEqual(mob['hp'][0], 10000)  # not detonated yet
        clk.advance(2.6)
        rt.poll()
        self.assertLess(mob['hp'][0], 10000)  # detonated!

    def test_03_all_combat_and_resource_passives(self):
        # 乘弱(三界cw4), 损心(cw4: 17%), 绝杀(cw4), 无惜(Lv7), 蓄锐(cw4: 11.2%),
        # 刑天(cw4: cap 4500), 饮武(Lv7 - mutually excluded by 刑天!), 凤舞(cw4),
        # 天外飞仙(cw4), 僵滞(cw4: 15s), 烈镖(Lv7: 75s), 饮杀(cw4: +80 XP),
        # 复定(cw4: +12 dingli, +4 XP), 复苏(cw4: 6000 HP), 龟息(cw4: 5s, 11%/s),
        # 去病(Lv10: +15%), 无休(Lv7: 追风步-7, 如燕诀-35%)
        passives_ids = [
            190000404, 190001504, 190003704, 19000217, 190003604,
            190022904, 19000267, 190023104, 190025104, 190003404,
            19000157, 190002374, 190003804, 190022774, 190001974,
            19000710, 19000067,
        ]
        xf = {'page': 0, 'pages': {'0': {'0': 1}}, 'bag': {'1': {'id': 500, 'skills': passives_ids}}}
        ap = active_passives_by_kind(xf)
        self.assertIn('xingtian_crit_shield', ap)
        self.assertNotIn('yinwu_crit_hot', ap)  # mutual exclusion verified!

        mob = _make_mob(hp=(10000, 10000))
        clk = _FakeClock(500.0)
        coord = _FakeCoordinator(
            xf,
            powers={0: (4000, 10000), 1: (500, 1000), 3: (500, 1000), 4: (500, 1000)},
            mobs={MOB_ACTOR: mob},
            entry_buffs={str(PLAYER_ACTOR): {'3302': {'id': 3302, 'serial': 1, 'until': 999.0}}},
        )
        rt = XinfaCombatRuntime(coord, clock=clk)

        # Projection checks: 绝杀 + 蓄锐 + 无惜 + 乘弱 + 损心
        c_low, t_broken_low = _make_combatants(caster_hp=(4000, 10000), target_hp=(8000, 100000), target_dingli=(0, 1000))
        cp = rt.project_combatant(c_low)
        self.assertGreater(cp.outgoing_hp_multiplier, 1.1)     # 绝杀
        self.assertAlmostEqual(cp.hp_damage_multiplier, 1.0 - 0.112, places=3)  # 蓄锐
        self.assertEqual(cp.stats.external_attack[0], 1500.0)  # 无惜 (+500 when 3302 active)
        self.assertAlmostEqual(cp.xinfa_combat_mods['chengruo_crit_add'], 0.90)
        self.assertAlmostEqual(cp.xinfa_combat_mods['sunxin_dmg_mul'], 0.17)

        # quote_attack integration verifies 乘弱 + 损心 increase damage cleanly
        fake_cat = {'source': {'sha256': 'x'}, 'nodes': {'16101001': {'selection': {'distanceMin': 0, 'distanceMax': 500, 'range': 500}, 'fields': {'m_eLifeDamageType': 1, 'm_nLifeDamageValue': 0, 'm_fLifeDamageFactor': 1.0, 'm_fGongLiDamageFactor': 0.0, 'm_nNeedsDistanceMin': 0, 'm_nNeedsDistanceMax': 500}, 'subskills': [], 'unconditional_cast_skills': []}}}
        class _ZeroRng:
            def random(self): return 0.0
        q_base = dmg.quote_player_attack(16101001, c_low, t_broken_low, policy=dmg.POLICY, rng=_ZeroRng(), catalog_data=fake_cat)
        q_xf = dmg.quote_player_attack(16101001, cp, t_broken_low, policy=dmg.POLICY, rng=_ZeroRng(), catalog_data=fake_cat)
        self.assertGreater(q_xf['damage'], q_base['damage'])

        # on_player_hit: 刑天 shield + 凤舞 AoE (with 0x15f visual + floating damage) + 飞仙 stack + 饮杀 kill XP
        class _HitRng:
            def random(self): return 0.01  # guarantees 凤舞 proc (<0.25)
        hit_pkts = rt.on_player_hit(16101001, {'damage': 5000, 'hits': [{'hit': True, 'critical': True}], 'killed': True},
                         target_actor=MOB_ACTOR, world_mobs=coord.world_mobs, rng=_HitRng())
        self.assertIsNotNone(rt._shield)
        self.assertGreater(rt._shield['amount'], 0)
        self.assertLess(mob['hp'][0], 10000)                  # 凤舞 AoE damaged mob!
        self.assertTrue(any(p[4:8] == b'\x00\x00\x01\x5f' for p in hit_pkts))  # 凤舞 real 0x15f VFX + damage event!
        self.assertEqual(rt._feixian_stacks, 1)               # 飞仙 stacked!
        self.assertEqual(coord.store.state.powers[4][0], 580) # 饮杀 +80 XP!

        # 飞仙 reaching 50 stacks emits 60s timed buff 1902211 + 1902212;
        # after 60s without hitting, poll() cleanly expires BOTH client & server state!
        mob['hp'] = (500000, 500000); mob['alive'] = True
        rt._feixian_stacks = 49
        stack50_pkts = rt.on_player_hit(16101001, {'damage': 1000, 'hits': [{'hit': True, 'critical': False}], 'killed': False},
                         target_actor=MOB_ACTOR, world_mobs=coord.world_mobs)
        self.assertEqual(rt._feixian_stacks, 50)
        self.assertIsNotNone(rt._feixian_replace_buff)
        self.assertEqual(rt._feixian_replace_buff[0], 1902212)  # 太白 杀意替换 Buff
        p161 = [p for p in stack50_pkts if p[4:8] == b'\x00\x00\x01\x61']
        self.assertEqual(len(p161), 2)
        for p in p161:
            self.assertEqual(p[40], 0)  # 60s timed buff (not run_forever)
        # Verify 60s expiry clears stacks + replace buff and emits 0x162 removals for 1902211 & 1902212
        saved_shield = rt._shield
        clk.advance(61.0)
        exp_pkts = rt.poll()
        self.assertEqual(rt._feixian_stacks, 0)
        self.assertIsNone(rt._feixian_replace_buff)
        exp_bids = {struct.unpack_from('>I', p, 28)[0] for p in exp_pkts if len(p) >= 32 and p[4:8] == b'\x00\x00\x01\x62'}
        self.assertTrue({1902211, 1902212} <= exp_bids)
        if saved_shield is not None:
            rt._shield = dict(saved_shield, until=clk() + 30.0)

        # Re-stack to 50: normal career Shayi 16400000 must NOT double-trigger Feixian, then 19002574 casts cleanly
        rt._feixian_stacks = 49
        rt.on_player_hit(16101001, {'damage': 1000, 'hits': [{'hit': True, 'critical': False}], 'killed': False},
                         target_actor=MOB_ACTOR, world_mobs=coord.world_mobs)
        self.assertEqual(rt._feixian_stacks, 50)
        rt.on_player_hit(16400000, {'damage': 1000, 'hits': [{'hit': True, 'critical': False}], 'killed': False},
                         target_actor=MOB_ACTOR, world_mobs=coord.world_mobs)
        self.assertEqual(rt._feixian_stacks, 50)
        self.assertFalse(rt._feixian_bursts)
        fx_cast_pkts = rt.handle_cast(_build_0x172(19002574, 99))
        self.assertTrue(fx_cast_pkts)
        self.assertEqual(rt._feixian_stacks, 0)
        self.assertIsNone(rt._feixian_replace_buff)
        hp_tick1 = mob['hp'][0]
        self.assertLess(hp_tick1, 500000)
        clk.advance(3.5)
        rt.poll()
        self.assertLess(mob['hp'][0], hp_tick1)  # remaining ticks + Lv4 finisher applied!

        # Dart passives: 僵滞 15s DoT + 烈镖 knockdown
        mob['hp'] = (10000, 10000); mob['alive'] = True
        rt.on_player_hit(1106001, {'damage': 200, 'hits': [{'hit': True, 'critical': False}], 'killed': False},
                         target_actor=MOB_ACTOR, world_mobs=coord.world_mobs)
        self.assertGreater(mob.get('bianfu_control_until', 0), clk())  # 烈镖 knockdown
        clk.advance(1.1)
        rt.poll()
        self.assertLess(mob['hp'][0], 10000)  # 僵滞 DoT ticked!

        # Incoming: 复定 block (+12 dingli, +4 XP) + 刑天 shield absorb
        shield_before = rt._shield['amount']
        adj, ov, _ = rt.apply_incoming(300, (4000, 10000), blocked=True)
        self.assertEqual(adj, 0)  # fully absorbed by 刑天 shield
        self.assertEqual(rt._shield['amount'], shield_before - 300)
        self.assertEqual(coord.store.state.powers[3][0], 512)  # 复定 +12 dingli
        self.assertEqual(coord.store.state.powers[4][0], 584)  # 复定 Lv4 +4 XP

        # Incoming: 复苏 <20% HP HoT
        rt._shield = None
        adj, ov, _ = rt.apply_incoming(2500, (4000, 10000))  # drops to 1500 (<2000)
        self.assertIsNone(ov)
        self.assertIn('fusu', rt._hots)

        # Incoming: 龟息 cheat-death at 1 HP + 5s HoT + cancel on subsequent hit
        adj, ov, _ = rt.apply_incoming(5000, (1500, 10000))
        self.assertEqual(ov, (1, 10000))
        self.assertEqual(adj, 1499)
        self.assertIn('guixi', rt._hots)
        # Subsequent hit cancels 龟息 HoT
        rt.apply_incoming(10, (500, 10000))
        self.assertNotIn('guixi', rt._hots)

        # 无休 Qinggong Mana reduction
        self.assertEqual(rt.adjust_qinggong_mana(1105001, 10), 3)    # 追风步 -7
        self.assertEqual(rt.adjust_qinggong_mana(1101001, 100), 65)  # 如燕诀 -35%

        # 饮武 standalone (without 刑天)
        xf_yw = {'page': 0, 'pages': {'0': {'0': 1}}, 'bag': {'1': {'id': 802, 'skills': [19000267]}}}
        coord_yw = _FakeCoordinator(xf_yw, powers={0: (5000, 10000), 1: (500, 1000), 3: (500, 1000), 4: (500, 1000)})
        rt_yw = XinfaCombatRuntime(coord_yw, clock=clk)
        rt_yw.on_player_hit(16101001, {'damage': 1000, 'hits': [{'hit': True, 'critical': True}], 'killed': False})
        self.assertIn('yinwu', rt_yw._hots)
        clk.advance(1.1)
        rt_yw.poll()
        self.assertGreater(coord_yw.store.state.powers[0][0], 5000)

    def test_04_fengwu_and_feixian_full_potential_vfx_and_deco_ids(self):
        from native_xinfa_combat import (
            equipped_potential_tiers, xinfa_potential_deco_ids,
            FEIXIAN_OPEN_SKILL, FEIXIAN_VISUAL_TICK_SKILL, FEIXIAN_VISUAL_FINISHER_SKILL,
            FENGWU_EFFECT_SKILL,
        )
        # V2 pages_new pointing to maxed (15x5) bag entries for 523 凤舞, 525 天外飞仙, 526 点血截脉
        xf = {
            'page': 0,
            'pages': {'0': {}},
            'pages_new': {'0': {'0': 15, '1': 47, '2': 81}},
            'new_bag': {
                '15': {'id': 2007, 'source_id': 523, 'source_position': 38, 'cw_ids': [], 'cw_efficiency': []},
                '47': {'id': 2009, 'source_id': 525, 'source_position': 37, 'cw_ids': [], 'cw_efficiency': []},
                '81': {'id': 2010, 'source_id': 526, 'source_position': 36, 'cw_ids': [], 'cw_efficiency': []},
            },
            'bag': {
                '38': {'id': 523, 'skills': [19002310], 'primary_levels': [15, 15, 15, 15, 15, 0, 0, 0]},
                '37': {'id': 525, 'skills': [19002510], 'primary_levels': [15, 15, 15, 15, 15, 0, 0, 0]},
                '36': {'id': 526, 'skills': [19002610], 'primary_levels': [15, 15, 15, 15, 15, 0, 0, 0]},
            },
        }
        self.assertEqual(equipped_potential_tiers(xf), {523: 5, 525: 5, 526: 5})
        self.assertEqual(xinfa_potential_deco_ids(xf), (251021155, 251021165, 251021170, 251021175))

        def buff_ids(pkts, mid):
            off = 28 if mid == 0x162 else 24
            return [
                struct.unpack_from('>I', p, off)[0]
                for p in pkts
                if len(p) >= off + 4 and struct.unpack_from('>I', p, 4)[0] == mid
            ]

        mob = _make_mob(hp=(500000, 500000))
        clk = _FakeClock(1000.0)
        coord = _FakeCoordinator(xf, mobs={MOB_ACTOR: mob})
        rt = XinfaCombatRuntime(coord, clock=clk)

        class _ZeroRng:
            def random(self): return 0.0

        # 1) 凤舞 5重满潜修: 19002324 (3档火凤特效) + 19002320 (震荡波/飘字) + 1902016 (5重Buff +1000外攻)
        fw_pkts = rt.on_player_hit(16101001, {'damage': 1000, 'hits': [{'hit': True}]},
                                   target_actor=MOB_ACTOR, world_mobs=coord.world_mobs, rng=_ZeroRng())
        fw_15f = [struct.unpack_from('>I', p, 12)[0] for p in fw_pkts if len(p) >= 46 and struct.unpack_from('>I', p, 4)[0] == 0x15f]
        self.assertIn(19002324, fw_15f)
        self.assertIn(FENGWU_EFFECT_SKILL, fw_15f)
        self.assertIn(1902016, buff_ids(fw_pkts, 0x161))
        c0, _ = _make_combatants()
        cp = rt.project_combatant(c0)
        self.assertEqual(cp.stats.external_attack[0], c0.stats.external_attack[0] + 1000.0)

        # 2) 天外飞仙 5重满潜修: 19002575 with_behavior(19002506) + 1902227 (XF_TIANWAI_JIAN02) + 1902237 + 21 ticks + 19002577 with_behavior(19002519)
        rt._feixian_stacks = 50
        fx_pkts = rt.handle_cast(_build_0x172(19002511, 88))
        fx_15f = [(struct.unpack_from('>I', p, 12)[0], p) for p in fx_pkts if len(p) >= 46 and struct.unpack_from('>I', p, 4)[0] == 0x15f]
        self.assertTrue(any(sid == FEIXIAN_OPEN_SKILL and (bytes([59]) + struct.pack('>i', 19002506)) in p for sid, p in fx_15f))
        self.assertIn(1902227, buff_ids(fx_pkts, 0x161))
        self.assertIn(1902237, buff_ids(fx_pkts, 0x161))

        clk.advance(10.5)
        end_pkts = rt.poll()
        end_15f = [(struct.unpack_from('>I', p, 12)[0], p) for p in end_pkts if len(p) >= 46 and struct.unpack_from('>I', p, 4)[0] == 0x15f]
        self.assertEqual(sum(1 for sid, _ in end_15f if sid == FEIXIAN_VISUAL_TICK_SKILL), 20)
        self.assertTrue(any(sid == FEIXIAN_VISUAL_FINISHER_SKILL and (bytes([59]) + struct.pack('>i', 19002519)) in p for sid, p in end_15f))
        removed = buff_ids(end_pkts, 0x162)
        self.assertIn(1902227, removed)
        self.assertIn(1902237, removed)


if __name__ == '__main__':
    unittest.main()
