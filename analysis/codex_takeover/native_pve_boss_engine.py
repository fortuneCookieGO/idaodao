"""Unified data-driven PvE Boss/Elite Super-Armor, Phase & Active Skill Engine.

Covers ALL PvE modes from static/combat/unified_pve_skill_catalog.json:
- Dungeons / Raids (65 maps, 235 bosses)
- Tianbofu (500 elite floors + 95 boss floors + 50 expedition)
- Shensi Battle (180 levels, 1,277 NPCs)
- Yulingong & Hunyuan (20 routes + 10 waves)
- World Mobs (elites)

Design goals:
1. Proper Super-Armor (霸体) coverage:
   - Bosses: spawn & maintain official 2122 super-armor (client gold aura + control_immune/super_armor),
     allowing career anti-super-armor talents to proc; breaking Dingli triggers a 7s Weak Window
     (drops 2122, interrupts telegraphed casts, enables control/combos, +25% damage taken), then
     restores Dingli + 2122 after 7s with a 15s anti-stunlock cooldown.
   - Elites: Dingli-linked 2122 super-armor (active while Dingli > 0, drops on Dingli break,
     recovers after 10s) plus temporary windup super-armor when charging telegraphed skills.
2. Active, Phased, Counterable Skill Casting:
   - Replaces passive basic-attack fallback with 3-phase (100% -> 70% -> 35%) active rotation
     using each boss/elite's real client visual skills (behaviorID > 0).
   - Every heavy skill (directional rect/sector, ring, circle AoE, ultimate) has a readable
     telegraph windup (1.2s–2.8s), system hint, and fair counterplay (side roll, inner-safe ring,
     outer-safe retreat, jump/roll i-frames, or Dingli break interrupt).
"""
from functools import lru_cache
from pathlib import Path
import copy
import json
import math
import os

from native_buff_protocol import build_buff_add, build_buff_remove
from native_dungeon_packets import build_unit_powers, build_cast_visual_probe
from native_all_dungeon_attacks import inside_npc_shape
from native_dungeon_damage import _raw_node, quote_npc_attack as _quote_npc_attack, POLICY as DAMAGE_POLICY

HERE = Path(__file__).resolve().parent
CATALOG_PATH = HERE / 'static/combat/unified_pve_skill_catalog.json'
DUNG_SKILLS_PATH = HERE / 'static/combat/all_dungeon_npc_skills.json'
EXTRA_SKILLS_PATH = HERE / 'static/combat/all_mode_skills_capture.json'

BATI_BUFF_ID = 2122
BATI_SERIAL = 0x50564501  # 'PVE\x01' — non-colliding buff serial
WINDUP_BATI_SERIAL = 0x50564502

TIANBOFU_MAPS = frozenset((750000, 754000, 758000, 756000))
ROLL_SKILL_IDS = frozenset((1107001, 1107002, 1107003, 1107004, 1107005, 1107006, 1107007, 1107008))

BOSS_WEAK_SECONDS = 7.0
BOSS_WEAK_COOLDOWN_SECONDS = 15.0
BOSS_WEAK_DAMAGE_MULTIPLIER = 1.25
ELITE_DINGLI_RECOVER_SECONDS = 10.0
ROLL_IFRAME_WINDOW_SECONDS = 0.75


def enabled():
    """Opt-in via TD_PVE_BOSS_AI=1 (enabled by default in offline_prototype.py)."""
    val = os.environ.get('TD_PVE_BOSS_AI', '')
    return val.lower() in ('1', 'true', 'yes', 'on')


@lru_cache(maxsize=1)
def unified_catalog():
    if not CATALOG_PATH.exists():
        return None
    return json.loads(CATALOG_PATH.read_bytes())


@lru_cache(maxsize=1)
def _merged_raw_nodes():
    """Merge all 7,642 captured FullSkill rows into native_dungeon_damage node format once."""
    nodes = {}
    for path in (DUNG_SKILLS_PATH, EXTRA_SKILLS_PATH):
        if not path.exists():
            continue
        data = json.loads(path.read_bytes())
        rows = data.get('resources', {}).get('rows') if 'resources' in data else data.get('rows', ())
        for row in rows:
            node = _raw_node(row)
            if node is not None:
                nodes[str(row['id'])] = node
    return nodes


def skill_meta(skill_id):
    cat = unified_catalog()
    if not cat:
        return None
    return cat['skills'].get(str(skill_id))


@lru_cache(maxsize=2048)
def _cached_damage_node(skill_id):
    """Build and cache a read-only damage node without loading 20MB raw JSONs
    when unified_pve_skill_catalog already has the skill's balanced metadata."""
    sid_int = int(skill_id)
    sid_str = str(sid_int)
    meta = skill_meta(sid_int)
    if meta is None:
        raw_node = _merged_raw_nodes().get(sid_str)
        return raw_node
    dmg = meta['damage']
    geom = meta['geometry']
    max_range = max(int(meta['max_range']), 5000)
    geom_range = max(float(geom['range']), 5000.0)
    return {
        'id': sid_int,
        'behavior_id': meta['behavior_id'] or 1,
        'cost_mp': 0,
        'cooldown': {'length_ms': meta['effective_cd_ms']},
        'selection': {
            'cooperatorType': 0,
            'refPoint': 0,
            'method': geom['method'],
            'connectivity': 1,
            'modelType': geom['model_type'],
            'range': geom_range,
            'identity': 0,
            'distanceMin': 0,
            'distanceMax': max_range,
        },
        'sub_skills': (),
        'declared_subskills': (),
        'has_logic': False,
        'functions': {},
        'fields': {
            'm_eLifeDamageType': int(dmg['type']) or 1,
            'm_nLifeDamageValue': 0,
            'm_fLifeDamageFactor': float(dmg['effective_factor']),
            'm_fLifeDamageParam': 1.0,
            'm_fGongLiDamageFactor': 0.0,
        },
        'source': 'unified_pve_skill_catalog',
    }


def damage_node_for_skill(skill_id):
    """Return a clean, balanced damage node for ANY skill in unified_pve_skill_catalog."""
    node = _cached_damage_node(int(skill_id))
    return copy.deepcopy(node) if node is not None else None


def quote_unified_npc_attack(skill_id, caster, target, *, policy=DAMAGE_POLICY, rng=None,
                             now=None, incoming=False, incoming_modifiers=None):
    node = _cached_damage_node(int(skill_id))
    if node is None:
        raise ValueError(f'unified_skill_unavailable_{skill_id}')
    mini_catalog = {'nodes': {str(int(skill_id)): node}, 'source': {'read_only': True}}
    return _quote_npc_attack(
        int(skill_id), caster, target,
        policy=policy, rng=rng, catalog_data=mini_catalog,
        aggregate_combo=False, now=now, incoming=incoming,
        incoming_modifiers=incoming_modifiers,
    )


def _rank_from_attrs(attrs, default='normal'):
    et = (attrs or {}).get('enumNpcType', '')
    if et == 'ET_BOSS':
        return 'boss'
    if et == 'ET_ELITE':
        return 'elite'
    if et == 'ET_NORMAL':
        return 'normal'
    return default


def resolve_profile(runtime, node):
    """Resolve the unified PvE combat profile for a live Dungeon/Tianbofu/Shensi/Yulingong unit."""
    cat = unified_catalog()
    if not cat or not node:
        return None
    ctx = getattr(runtime, 'context', None) or {}
    row = node.get('row') or {}
    tid_s = str(row.get('template_id') or 0)
    attrs = (row.get('original_definition') or {}).get('attributes') or {}
    modes = cat['modes']

    if 'yulingong' in ctx or 'hunyuan' in ctx:
        prof = modes['yulingong'].get(tid_s)
        if prof is not None:
            return prof
        rank = _rank_from_attrs(attrs, 'boss' if node.get('target_is_boss') else 'normal')
        if rank == 'elite':
            return modes['tianbofu']['elite_default']
        if rank == 'boss':
            return next(iter(modes['tianbofu']['bosses'].values()))
        return {'rank': 'normal', 'born_bati': False, 'dingli_bati': False,
                'kit': {'p1': [26420001], 'p2': [26420001], 'p3': [26420001], 'all_selected': [26420001]}}

    if 'shensi' in ctx:
        prof = modes['shensi'].get(tid_s)
        if prof is not None:
            return prof
        rank = _rank_from_attrs(attrs, 'normal')
        return {'rank': rank, 'born_bati': rank == 'boss', 'dingli_bati': rank == 'elite',
                'kit': modes['tianbofu']['elite_default']['kit'] if rank != 'normal'
                else {'p1': [26420001], 'p2': [26420001], 'p3': [26420001], 'all_selected': [26420001]}}

    if ctx.get('map_id') in TIANBOFU_MAPS:
        boss_prof = modes['tianbofu']['bosses'].get(tid_s)
        if boss_prof is not None:
            return boss_prof
        return modes['tianbofu']['elite_default']

    # Regular dungeon / raid boss
    key = f"{ctx.get('map_id', 0)}:{row.get('boss_id', 0)}"
    prof = modes['dungeons'].get(key)
    if prof is not None:
        return prof
    return None


def resolve_world_mob_profile(template_id, attrs=None):
    cat = unified_catalog()
    if not cat:
        return None
    prof = cat['modes']['world_mobs'].get(str(template_id))
    if prof is not None:
        return prof
    rank = _rank_from_attrs(attrs, 'normal')
    return {'rank': rank, 'born_bati': rank == 'boss', 'dingli_bati': rank == 'elite',
            'kit': cat['modes']['tianbofu']['elite_default']['kit'] if rank != 'normal'
            else {'p1': [26420001], 'p2': [26420001], 'p3': [26420001], 'all_selected': [26420001]}}


def _skip_super_armor_management(runtime, node):
    """Respect bosses whose hand-crafted puzzle/mechanic explicitly owns control_immune."""
    if not enabled() or node is None:
        return True
    if node.get('control_immune_source') not in (None, 'pve_boss_engine'):
        return True
    mech = getattr(runtime, 'document_mechanics', None)
    if mech is not None:
        cls_name = type(mech).__name__
        if cls_name in ('KuileiArena', 'Heiwugong', 'ZhanMengHun', 'NightPalace', 'HeartSword'):
            return True
    return False


def should_use_unified_skills(runtime, node):
    """Decide whether the unified 3-phase active skill engine drives this unit's skill rotation."""
    if not enabled() or node is None:
        return False
    ctx = getattr(runtime, 'context', None) or {}
    # Always drive Tianbofu, Shensi, Yulingong, Hunyuan (previously hardcoded to 62105!)
    if ctx.get('map_id') in TIANBOFU_MAPS or 'shensi' in ctx or 'yulingong' in ctx or 'hunyuan' in ctx:
        return True
    if 'heart_sword' in ctx:
        return False
    mech = getattr(runtime, 'document_mechanics', None)
    # Drive all unscripted dungeon bosses AND Wanxiangsheng (upgrading its 2-skill filter to full 3-phase kit)
    if mech is None or type(mech).__name__ == 'Wanxiangsheng':
        return resolve_profile(runtime, node) is not None
    # Also enrich scripted dungeon bosses ONLY if their current rotation had zero real original attacks
    if getattr(runtime, 'attack_provider', None) is not None:
        try:
            rec = runtime.attack_provider.recommendation(ctx['map_id'], node['row']['boss_id'])
            if not rec.get('safe_direct_attacks'):
                return resolve_profile(runtime, node) is not None
        except Exception:
            pass
    return False


def init_unit(runtime, node, now):
    """Initialize super-armor & phase tracking on unit spawn. Returns packets to emit."""
    if not enabled() or node is None:
        return []
    profile = resolve_profile(runtime, node)
    node['pve_profile'] = profile
    node.setdefault('pve_phase', 1)
    node.setdefault('pve_weak_until', 0.0)
    node.setdefault('pve_weak_cd_until', 0.0)
    node.setdefault('pve_basics_since_special', 0)
    node.setdefault('pve_last_special_at', 0.0)
    node.setdefault('pve_special_cursor', 0)
    node.setdefault('pve_force_special', False)
    node.setdefault('pve_bati_active', False)
    node.setdefault('pve_last_notice_at', {})

    if _skip_super_armor_management(runtime, node) or profile is None:
        return []

    rank = profile.get('rank', 'normal')
    actor = node['actor']
    dp_cur, dp_max = node.get('dingli', (0, 0))
    if rank == 'boss':
        node['control_immune'] = True
        node['super_armor'] = True
        node['control_immune_source'] = 'pve_boss_engine'
        node['pve_bati_active'] = True
        return [build_buff_add(actor, BATI_BUFF_ID, actor, BATI_SERIAL, 0, run_forever=True)]
    if rank == 'elite' and dp_max > 0 and dp_cur > 0:
        node['control_immune'] = True
        node['super_armor'] = True
        node['control_immune_source'] = 'pve_boss_engine'
        node['pve_bati_active'] = True
        return [build_buff_add(actor, BATI_BUFF_ID, actor, BATI_SERIAL, 0, run_forever=True)]
    return []


def init_world_mob(mob):
    """Initialize dingli-linked super-armor for elite world mobs. Returns buff packets."""
    if not enabled() or mob is None:
        return []
    attrs = (mob.get('original_definition') or {}).get('attributes') or {}
    profile = resolve_world_mob_profile(mob.get('template_id', 0), attrs)
    mob['pve_profile'] = profile
    if not profile or profile.get('rank') not in ('boss', 'elite'):
        return []
    dp_cur, dp_max = mob.get('dingli', (0, 0))
    if profile['rank'] == 'boss' or (dp_max > 0 and dp_cur > 0):
        mob['control_immune'] = True
        mob['super_armor'] = True
        mob['control_immune_source'] = 'pve_boss_engine'
        mob['pve_bati_active'] = True
        actor = mob['actor']
        return [build_buff_add(actor, BATI_BUFF_ID, actor, BATI_SERIAL, 0, run_forever=True)]
    return []


def sync_world_mob_super_armor(mob, now):
    """Drop world elite super-armor immediately when Dingli hits 0; restore after recovery."""
    if not enabled() or mob is None or not mob.get('alive', True):
        return []
    profile = mob.get('pve_profile')
    if not profile or profile.get('rank') != 'elite':
        return []
    dp_cur, dp_max = mob.get('dingli', (0, 0))
    if dp_max <= 0:
        return []
    actor = mob['actor']
    is_gm_dummy = mob.get('point_id') == '990001'
    if dp_cur <= 0 and mob.get('pve_bati_active'):
        mob['super_armor'] = False
        mob['pve_bati_active'] = False
        mob['pve_elite_recover_at'] = now + ELITE_DINGLI_RECOVER_SECONDS
        if is_gm_dummy:
            # GM training dummy stays rooted (control_immune=True -> 15F tag 35 bati hurt),
            # while still dropping client 2122 on normal mode (10112320) so Dingli break is visible.
            mob['control_immune'] = True
        else:
            mob['control_immune'] = False
        return [build_buff_remove(actor, BATI_BUFF_ID, BATI_SERIAL)]
    if dp_cur <= 0 and not mob.get('pve_bati_active') and now >= mob.get('pve_elite_recover_at', 1e18):
        rec = max(1, int(dp_max * 0.6))
        mob['dingli'] = (rec, dp_max)
        mob['control_immune'] = True
        mob['super_armor'] = True
        mob['pve_bati_active'] = True
        mob.pop('pve_elite_recover_at', None)
        return [
            build_unit_powers(actor, dingli=(rec, dp_max)),
            build_buff_add(actor, BATI_BUFF_ID, actor, BATI_SERIAL, 0, run_forever=True),
        ]
    return []


def _emit_notice(runtime, node, key, text, now, min_gap=2.0):
    last = node.setdefault('pve_last_notice_at', {})
    if now - last.get(key, -1e9) < min_gap:
        return []
    last[key] = now
    return list(runtime._notice(text))


def tick_unit(runtime, node, now):
    """Tick super-armor state machine (Dingli break -> 7s weak window -> recovery) and HP phase shifts."""
    if not enabled() or node is None or node['hp'][0] <= 0:
        return []
    profile = node.get('pve_profile')
    if profile is None:
        profile = resolve_profile(runtime, node)
        node['pve_profile'] = profile
    if profile is None:
        return []

    packets = []
    rank = profile.get('rank', 'normal')
    actor = node['actor']
    name = (node.get('row') or {}).get('name') or profile.get('name') or '首领'

    # 1. Super-armor & Dingli-break counterplay state machine
    if not _skip_super_armor_management(runtime, node):
        dp_cur, dp_max = node.get('dingli', (0, 0))
        if rank == 'boss':
            weak_until = node.get('pve_weak_until', 0.0)
            weak_cd_until = node.get('pve_weak_cd_until', 0.0)
            if weak_until > 0.0 and now >= weak_until:
                # End weak window -> restore Dingli & re-apply 2122 super-armor
                node['pve_weak_until'] = 0.0
                node['pve_weak_cd_until'] = now + BOSS_WEAK_COOLDOWN_SECONDS
                if dp_max > 0:
                    node['dingli'] = (dp_max, dp_max)
                    packets.append(build_unit_powers(actor, dingli=(dp_max, dp_max)))
                node['control_immune'] = True
                node['super_armor'] = True
                node['pve_bati_active'] = True
                packets.append(build_buff_add(actor, BATI_BUFF_ID, actor, BATI_SERIAL, 0, run_forever=True))
                packets.extend(_emit_notice(runtime, node, 'bati_recover',
                                            f'【霸体恢复】{name}重聚定力，恢复霸体状态！', now, min_gap=4.0))
            elif weak_until == 0.0 and dp_max > 0 and dp_cur <= 0 and now >= weak_cd_until and node.get('aggro'):
                # Dingli broken! Enter 7s vulnerability window & interrupt active telegraphed skill!
                node['pve_weak_until'] = now + BOSS_WEAK_SECONDS
                node['control_immune'] = False
                node['super_armor'] = False
                node['super_armor_until'] = 0.0
                node['pve_bati_active'] = False
                packets.append(build_buff_remove(actor, BATI_BUFF_ID, BATI_SERIAL))
                job = node.get('battle_sequence')
                interrupted = False
                if job is not None and job.get('unified_pve'):
                    packets.extend(runtime._interrupt_boss_stage(node, now))
                    interrupted = True
                tag = '破定破招' if interrupted else '破定虚弱'
                packets.extend(_emit_notice(
                    runtime, node, 'bati_break',
                    f'【{tag}】{name}定力告破、霸体溃散！陷入 {int(BOSS_WEAK_SECONDS)} 秒虚弱（可压制连控、受到伤害+25%）！',
                    now, min_gap=3.0))
                runtime.emit('pve_boss_dingli_break', actor=actor, boss_name=name, interrupted=interrupted,
                             duration=BOSS_WEAK_SECONDS)
            elif weak_until == 0.0 and not node.get('pve_bati_active'):
                # Ensure boss always keeps 2122 super-armor outside weak window
                node['control_immune'] = True
                node['super_armor'] = True
                node['pve_bati_active'] = True
                packets.append(build_buff_add(actor, BATI_BUFF_ID, actor, BATI_SERIAL, 0, run_forever=True))

        elif rank == 'elite':
            windup_active = now < node.get('super_armor_until', 0.0)
            if windup_active:
                node['control_immune'] = True
                node['super_armor'] = True
            elif dp_max > 0:
                if dp_cur <= 0 and node.get('pve_bati_active'):
                    node['control_immune'] = False
                    node['super_armor'] = False
                    node['pve_bati_active'] = False
                    node['pve_elite_recover_at'] = now + ELITE_DINGLI_RECOVER_SECONDS
                    packets.append(build_buff_remove(actor, BATI_BUFF_ID, BATI_SERIAL))
                elif dp_cur <= 0 and not node.get('pve_bati_active') and now >= node.get('pve_elite_recover_at', 1e18):
                    rec = max(1, int(dp_max * 0.6))
                    node['dingli'] = (rec, dp_max)
                    node['control_immune'] = True
                    node['super_armor'] = True
                    node['pve_bati_active'] = True
                    node.pop('pve_elite_recover_at', None)
                    packets.append(build_unit_powers(actor, dingli=(rec, dp_max)))
                    packets.append(build_buff_add(actor, BATI_BUFF_ID, actor, BATI_SERIAL, 0, run_forever=True))
                elif dp_cur > 0 and not node.get('pve_bati_active'):
                    node['control_immune'] = True
                    node['super_armor'] = True
                    node['pve_bati_active'] = True
                    packets.append(build_buff_add(actor, BATI_BUFF_ID, actor, BATI_SERIAL, 0, run_forever=True))
            else:
                node['control_immune'] = False
                node['super_armor'] = False

    # 2. HP-threshold Phase Transitions (Bosses driven by unified engine)
    if rank == 'boss' and node.get('aggro') and should_use_unified_skills(runtime, node):
        hp_cur, hp_max = node['hp']
        if hp_max > 0:
            pct = hp_cur * 100.0 / hp_max
            cur_phase = node.get('pve_phase', 1)
            new_phase = 3 if pct <= 35.0 else 2 if pct <= 70.0 else 1
            if new_phase > cur_phase:
                node['pve_phase'] = new_phase
                node['pve_force_special'] = True
                # Refresh newly unlocked skills so the boss immediately casts a signature phase skill!
                kit = profile.get('kit') or {}
                old_set = set(kit.get(f'p{cur_phase}', ()))
                for sid in kit.get(f'p{new_phase}', ()):
                    if sid not in old_set:
                        node.setdefault('skill_ready', {}).pop(sid, None)
                if new_phase == 2:
                    msg = f'【二阶段 · 70%】{name}战意暴涨，解锁进阶招式！注意观察蓄力预警及时规避！'
                else:
                    msg = f'【三阶段 · 决战】{name}全力爆发！把握破定虚弱反击，灵活躲避终结技！'
                # Avoid duplicate banner when Wanxiangsheng already emits its bespoke phase notice
                if type(getattr(runtime, 'document_mechanics', None)).__name__ != 'Wanxiangsheng':
                    packets.extend(_emit_notice(runtime, node, f'phase_{new_phase}', msg, now, min_gap=5.0))
                import native_dungeon_story as dungeon_story
                packets.extend(dungeon_story.on_boss_phase(runtime, node, new_phase))
                runtime.emit('pve_boss_phase_shift', actor=actor, boss_name=name, phase=new_phase, hp_pct=round(pct, 1))

    return packets


def is_weak(node, now):
    return node is not None and now < node.get('pve_weak_until', 0.0)


def active_kit_for_node(runtime, node):
    profile = node.get('pve_profile') or resolve_profile(runtime, node)
    if not profile:
        return []
    phase = max(1, min(3, int(node.get('pve_phase', 1))))
    kit = profile.get('kit') or {}
    return list(kit.get(f'p{phase}') or kit.get('p1') or ())


def desired_spacing(runtime, node, distance, now):
    """Compute desired combat engagement distance from the unit's current active skill kit."""
    sids = active_kit_for_node(runtime, node)
    metas = [skill_meta(s) for s in sids]
    metas = [m for m in metas if m is not None]
    if not metas:
        return 200.0, 450.0, 50.0
    max_reach = max(m['max_range'] for m in metas)
    # Prefer walking close enough to weave basic attacks cleanly (180-280cm)
    basics = [m for m in metas if m['role'] == 'basic']
    if basics:
        best = basics[0]
        desired = min(max(best['min_range'] + 120.0, 200.0), min(best['max_range'], 320.0))
        tol = min(60.0, max(25.0, (best['max_range'] - best['min_range']) * 0.25))
    else:
        desired = min(300.0, max_reach * 0.5)
        tol = 50.0
    return desired, max_reach, tol


def select_next_skill(runtime, node, distance, now):
    """Pick the next skill actively: weaves basics and prioritizes telegraphed specials/ultimates."""
    sids = active_kit_for_node(runtime, node)
    if not sids:
        return None
    ready_map = node.setdefault('skill_ready', {})
    basics = []
    specials = []
    for sid in sids:
        m = skill_meta(sid)
        if m is None:
            continue
        if now < ready_map.get(sid, 0.0):
            continue
        if not (m['min_range'] <= distance <= m['max_range']):
            continue
        if m['role'] == 'basic':
            basics.append(m)
        else:
            specials.append(m)

    force_special = bool(node.get('pve_force_special'))
    basics_since = int(node.get('pve_basics_since_special', 0))
    since_last_special = now - float(node.get('pve_last_special_at', 0.0))
    want_special = force_special or (basics_since >= 1 and since_last_special >= 4.5)

    if specials and (want_special or not basics):
        if force_special:
            # On phase shift, prioritize ultimate > ring > directional > aoe_circle
            order = {'ultimate': 0, 'ring': 1, 'directional': 2, 'aoe_circle': 3}
            specials.sort(key=lambda m: (order.get(m['role'], 9), m['skill_id']))
            chosen = specials[0]
        else:
            cursor = int(node.get('pve_special_cursor', 0)) % len(specials)
            chosen = specials[cursor]
            node['pve_special_cursor'] = cursor + 1
        node['pve_force_special'] = False
        node['pve_basics_since_special'] = 0
        node['pve_last_special_at'] = now
        return chosen

    if basics:
        idx = int(node.get('skill_index', 0)) % len(basics)
        chosen = basics[idx]
        node['skill_index'] = idx + 1
        node['pve_basics_since_special'] = basics_since + 1
        return chosen

    return None


def begin_telegraph(runtime, node, meta, player_pos, now):
    """Open a telegraphed cast: lock aim, play 0x21 charge visual, grant windup super-armor, emit hint."""
    origin = node['physical']
    dx, dy = player_pos[0] - origin[0], player_pos[1] - origin[1]
    direction = math.atan2(dy, dx)
    tel_ms = int(meta['telegraph_ms'])
    sid = int(meta['skill_id'])
    runtime.flow = (runtime.flow + 1) & 65535
    vflow = runtime.flow

    job = {
        'root': sid,
        'index': 0,
        'open': True,
        'unified_pve': True,
        'skill_meta': meta,
        'origin': tuple(origin),
        'direction': direction,
        'cooldown_ms': int(meta['effective_cd_ms']),
        'next_skill_index': (int(node.get('skill_index', 0)) + 1),
        'visual_flow': vflow,
        'stages': ({'skill_id': sid, 'cast_ms': tel_ms, 'damaging': True},),
    }
    node['battle_sequence'] = job
    node['next_attack'] = now + tel_ms / 1000.0
    node.update(owned_facing_radians=direction, owned_facing_verified=True,
                owned_facing_origin='unified PvE telegraph direction')

    packets = []
    # Grant windup super-armor during charge so light hits can't trivially cancel heavy moves
    # (Dingli break in tick_unit CAN still break & interrupt it!)
    if not _skip_super_armor_management(runtime, node) and now >= node.get('pve_weak_until', 0.0):
        dur_ms = tel_ms + 400
        node['super_armor_until'] = max(node.get('super_armor_until', 0.0), now + dur_ms / 1000.0)
        if not node.get('pve_bati_active'):
            packets.append(build_buff_add(node['actor'], BATI_BUFF_ID, node['actor'], WINDUP_BATI_SERIAL, dur_ms))

    packets.append(build_cast_visual_probe(sid, node['actor'], vflow, routine=0x21, caster_direction=direction))
    if getattr(runtime, 'terrain', None) is not None and getattr(runtime, 'context', None):
        from native_dungeon_voice import attack as voice_attack
        try:
            voice_attack(runtime, node, sid)
        except Exception:
            pass
    hint = meta.get('counterplay_hint')
    if hint:
        name = (node.get('row') or {}).get('name') or '首领'
        packets.extend(_emit_notice(runtime, node, f'tel_{sid}', f'【预警】{name}：{hint}', now, min_gap=2.5))
    return packets


def check_counterplay_dodged(runtime, job, player_pos, now):
    """Evaluate fair counterplay at impact time: roll i-frames, jump height, or geometric safe zone."""
    meta = job.get('skill_meta')
    if not meta:
        return False, ''
    dodge_rule = meta.get('dodge_rule', 'none')
    if dodge_rule == 'none':
        return False, ''

    origin = job.get('origin') or runtime.boss['physical']
    if origin[3] != player_pos[3]:
        return True, 'other_layer'

    # 1. Roll i-frames (player rolled within the last 0.75s)
    last_roll = getattr(runtime, 'player_last_roll_at', -1e9)
    if now - last_roll <= ROLL_IFRAME_WINDOW_SECONDS:
        return True, 'roll_iframe'

    geom = meta['geometry']
    dist = math.hypot(player_pos[0] - origin[0], player_pos[1] - origin[1])
    z_lift = player_pos[2] - origin[2]

    # 2. Jump / airborne evasion for huge ground-wave ultimates
    if dodge_rule == 'jump_or_roll':
        if z_lift >= 160.0:
            return True, 'jump_evade'
        outer = geom['range'] if 0 < geom['range'] <= 4500 else 3500.0
        if dist > outer:
            return True, 'out_of_range'
        return False, ''

    # 3. Ring (donut) safe inner circle or outside outer rim
    if dodge_rule == 'inner_safe':
        outer = max(800.0, min(geom['range'] or 2500.0, 3500.0))
        inner = min(max(450.0, geom['width'] or 550.0), outer * 0.55)
        if dist < inner or dist > outer:
            return True, 'ring_safe_zone'
        return False, ''

    # 4. Circle AoE — stepping outside fair readable radius dodges cleanly
    if dodge_rule == 'outer_safe':
        radius = min(max(450.0, geom['range'] or 900.0), 1500.0)
        if dist > radius:
            return True, 'outside_circle'
        return False, ''

    # 5. Directional rectangle / sector — side-rolling or getting behind Boss dodges cleanly
    if dodge_rule == 'side_roll':
        model = geom['model_type']
        shape = {
            'modelType': model,
            'range': min(max(450.0, geom['range'] or 1000.0), 3500.0),
            'width': min(max(320.0, geom['width'] or 450.0), 900.0),
            'angle': min(max(45.0, geom['angle'] or 90.0), 150.0),
            'distanceOffset': geom['distance_offset'],
            'height': geom['height'] if geom['height'] > 0 else 450.0,
            'directionOffset': 0.0,
        }
        if not inside_npc_shape(shape, origin, player_pos, job['direction']):
            return True, 'outside_directional'
        return False, ''

    return False, ''


def finish_unified_attack(node, meta, now):
    """Apply clean post-cast cooldown & pacing gap."""
    phase = int(node.get('pve_phase', 1))
    cd_s = max(1.8, float(meta['effective_cd_ms']) / 1000.0)
    # Slightly tighten cooldowns in P2/P3 without ever becoming unfair spam
    if phase == 2:
        cd_s *= 0.90
    elif phase >= 3:
        cd_s *= 0.80
    # Pace gap between attacks: brisk but readable
    base_gap = 1.6 if meta['role'] == 'basic' else 2.2
    gap = max(1.1, base_gap - 0.15 * (phase - 1))
    node['next_attack'] = max(now + gap, node.get('bianfu_control_until', 0.0))
    node.setdefault('skill_ready', {})[int(meta['skill_id'])] = now + max(gap, cd_s)
    node.pop('battle_sequence', None)
