"""Xinfa active skills (all 15) & combat/resource passive skills (all 17 mechanics).

Data-driven from static/xinfa/xinfa_combat_catalog.json (extracted directly from
TableBin.sfc SkillLogical_JHXF.bin + BuffLogical_JHXF.bin).
Zero idle overhead: poll() exits in O(1) when no active timers/channels/HoTs/DoTs exist.
"""
from dataclasses import replace
from functools import lru_cache
import json
import math
from pathlib import Path
import random
import time

ROOT = Path(__file__).resolve().parent
CATALOG_PATH = ROOT / 'static' / 'xinfa' / 'xinfa_combat_catalog.json'

# Known dart / 飞镖 skill IDs (江湖暗器/飞镖)
DART_SKILL_IDS = frozenset((1106001, 1106002, 1106003, 1106004, 1106005, 1106006, 1106007, 1106008, 1106009, 1106010))
# Qinggong skills reduced by 无休
ZHUIFENG_SKILL_IDS = frozenset((1103001, 1103002, 1105001, 1105002))
RUYAN_SKILL_IDS = frozenset((1101001, 1101002, 1101003, 1101004, 1101700, 1103200))
WUNIAN_BUFF_ID = 3302

# 飞仙满 50 层后按门派替换杀意技的原 BuffLogical_JHXF ID（客户端原生切换杀意栏为 杀意·天外飞仙）
FEIXIAN_REPLACE_BUFF_BY_CAREER = {
    0: 1902219,   # 真武
    1: 1902212,   # 太白
    2: 1902213,   # 神威
    3: 1902214,   # 丐帮
    4: 1902215,   # 唐门
    5: 1902216,   # 五毒
    6: 1902217,   # 少林
    7: 1902218,   # 天香
    8: 1902220,   # 神刀
    9: 1902221,   # 移花
    10: 1902248,  # 从龙
    11: 1902249,  # 血衣
    12: 1902250,  # 长生
    13: 1902251,  # 万象
}
# 客户端替换杀意栏后发送的 杀意·天外飞仙 技能 ID（SkillLogical_JHXF）
FEIXIAN_SHAYI_SKILLS = frozenset((
    19002511, 19002518, 19002525, 19002532, 19002539,
    19002546, 19002553, 19002560, 19002567, 19002574,
    190025130, 190025131, 190025132, 190025133,
))
FEIXIAN_OPEN_SKILL = 19002575          # beh=19002501..19002506 (0..5重起手剑气 XF_TIANWAI_DAOQI)
FEIXIAN_OPEN_BEH_BASE = 19002501
FEIXIAN_VISUAL_TICK_SKILL = 19002576   # beh=19002513 杀意·天外飞仙多段打击表现
FEIXIAN_VISUAL_FINISHER_SKILL = 19002577  # beh=19002514..19002519 (0..5重终结爆炸 XF_TIANWAI_BOMB_01)
FEIXIAN_FINISHER_BEH_BASE = 19002514
FEIXIAN_VFX_BUFF_BASE = 1902222        # 1902222..1902227 (0..5重飞仙剑阵 Buff; 5重=1902227 XF_TIANWAI_JIAN02)
FEIXIAN_ACTIVE_VISIBLE_BUFF = 1902237  # show=True 杀意·天外飞仙持续中可见图标
FEIXIAN_RADIUS_CM_BY_TIER = {0: 350.0, 1: 400.0, 2: 450.0, 3: 550.0, 4: 600.0, 5: 700.0}
FEIXIAN_TICKS_BY_TIER = {0: 6, 1: 9, 2: 12, 3: 15, 4: 18, 5: 21}

FENGWU_EFFECT_SKILL = 19002320         # beh=19102313 凤舞实际效果（震荡波+飘字）
FENGWU_VFX_BY_TIER = {                 # SkillBehaviorJHXF: BOSS_LXF_FHGONGJI + BOSS_LXF_BODY02
    0: 19002322,                       # 凤舞1档特效 (beh=19002311)
    1: 19002322,
    2: 19002322,
    3: 19002323,                       # 凤舞2档特效 (beh=19002312, 三重/四重)
    4: 19002323,
    5: 19002324,                       # 凤舞3档满潜修特效 (beh=19002313, 五重满潜修)
}
FENGWU_BUFF_BY_TIER = {                # tier -> (buff_id, duration_ms, waigong_add)
    1: (1902012, 33000, 200),
    2: (1902013, 49500, 400),
    3: (1902014, 66000, 600),
    4: (1902015, 82500, 800),
    5: (1902016, 99000, 1000),
}
FENGWU_RADIUS_MUL_BY_TIER = {0: 1.0, 1: 1.0, 2: 1.0, 3: 1.75, 4: 1.75, 5: 2.5}
FENGWU_VISIBLE_BUFF = 1902016          # 向后兼容别名（满潜修5重凤舞Buff）


@lru_cache(maxsize=1)
def _peiyang_level_sets() -> dict[int, list[tuple[int, int, tuple[int, ...]]]]:
    """Load XinFaPeiYangLevelSetTable: xinfa_id -> [(tier 1..5, min_level, deco_ids), ...]."""
    from xinfa_catalog import rows
    out: dict[int, list[tuple[int, int, tuple[int, ...]]]] = {}
    for row in rows('XinFaPeiYangLevelSetTable'):
        xfid = int(row.get('iXinFaId') or 0)
        if not xfid:
            continue
        entries: list[tuple[int, int, tuple[int, ...]]] = []
        for idx, info in enumerate(row.get('stLevelSetInfo') or (), 1):
            req = int(info.get('iSetLevel') or 0)
            decos = tuple(int(x) for x in str(info.get('iDecoId') or '').split(';') if x.strip().isdigit())
            if req > 0:
                entries.append((idx, req, decos))
        if entries:
            out[xfid] = entries
    return out


def _equipped_bag_rows(xinfa_progress: dict | None) -> list[dict]:
    """Return equipped legacy bag rows (from both old pages and V2 pages_new source_id/source_position)."""
    prog = _xinfa_state(xinfa_progress)
    if not prog:
        return []
    page = str(prog.get('page', 0))
    bag = prog.get('bag', {}) or {}
    new_bag = prog.get('new_bag', {}) or {}
    pages = (prog.get('pages', {}) or {}).get(page, {}) or {}
    pages_new = (prog.get('pages_new', {}) or {}).get(page, {}) or {}

    seen_ids: set[int] = set()
    result: list[dict] = []

    def add_row(row: dict | None):
        if not isinstance(row, dict):
            return
        xfid = int(row.get('id', 0) or 0)
        if xfid and xfid not in seen_ids:
            seen_ids.add(xfid)
            result.append(row)

    for skey in sorted(pages.keys(), key=lambda x: int(x)):
        add_row(bag.get(str(pages[skey])))

    for skey in sorted(pages_new.keys(), key=lambda x: int(x)):
        nrow = new_bag.get(str(pages_new[skey]))
        if not isinstance(nrow, dict):
            continue
        src_pos = nrow.get('source_position')
        src_id = int(nrow.get('source_id', 0) or 0)
        brow = bag.get(str(src_pos)) if src_pos is not None else None
        if isinstance(brow, dict) and (not src_id or int(brow.get('id', 0) or 0) == src_id):
            add_row(brow)
        elif src_id:
            for b in bag.values():
                if isinstance(b, dict) and int(b.get('id', 0) or 0) == src_id:
                    add_row(b)
                    break
    return result


def equipped_potential_tiers(xinfa_progress: dict | None) -> dict[int, int]:
    """Return {xinfa_id: tier (0..5)} for equipped Xinfa with XinFaPeiYangLevelSetTable entries."""
    sets = _peiyang_level_sets()
    tiers: dict[int, int] = {}
    for row in _equipped_bag_rows(xinfa_progress):
        xfid = int(row.get('id', 0) or 0)
        entries = sets.get(xfid)
        if not entries:
            continue
        levels = [int(v) for v in (row.get('primary_levels') or ())[:5]]
        min_lv = min(levels) if len(levels) >= 5 else 0
        tier = 0
        for idx, req, _ in entries:
            if min_lv >= req:
                tier = idx
        tiers[xfid] = tier
    return tiers


def xinfa_potential_deco_ids(xinfa_progress: dict | None) -> tuple[int, ...]:
    """Return XFPY_ET_REPLACE skill decorator IDs for equipped Xinfa potential tiers (synced via 0x1b8)."""
    sets = _peiyang_level_sets()
    tiers = equipped_potential_tiers(xinfa_progress)
    decos: set[int] = set()
    for xfid, tier in tiers.items():
        if tier <= 0:
            continue
        for idx, _, ids in sets.get(xfid, ()):
            if idx == tier:
                decos.update(ids)
                break
    return tuple(sorted(decos))


@lru_cache(maxsize=1)
def catalog() -> dict:
    raw = json.loads(CATALOG_PATH.read_text(encoding='utf-8'))
    active = {int(k): v for k, v in raw.get('active', {}).items()}
    passive = {int(k): v for k, v in raw.get('passive', {}).items()}
    by_group: dict[int, list[dict]] = {}
    for spec in active.values():
        by_group.setdefault(int(spec['group']), []).append(spec)
    return {'active': active, 'passive': passive, 'active_by_group': by_group}


@lru_cache(maxsize=1)
def _cw_skill_map() -> dict[tuple[int, int], int]:
    from xinfa_catalog import rows, integer
    out: dict[tuple[int, int], int] = {}
    for r in rows('XinFa2ChengwuSkillMapTable'):
        out[(integer(r, 'm_nSrcXinfaID'), integer(r, 'm_nEfficiencyLevel'))] = integer(r, 'm_nSkillID')
    return out


def is_active_xinfa_skill(skill_id: int) -> bool:
    sid = int(skill_id)
    return sid in catalog()['active'] or sid in FEIXIAN_SHAYI_SKILLS


def is_shayi_skill(skill_id: int) -> bool:
    sid = int(skill_id)
    return (sid // 10000) % 10 == 4 or sid in (16400000, 16400001, 13400001, 11400001, 12400001, 14400001, 15400001, 17400001, 18400001, 19400001, 20400001)


def _xinfa_state(progress: dict | None) -> dict:
    if not isinstance(progress, dict):
        return {}
    if 'xinfa' in progress and isinstance(progress['xinfa'], dict) and not any(
        k in progress for k in ('bag', 'new_bag', 'pages', 'pages_new')
    ):
        return progress['xinfa']
    return progress


def equipped_xinfa_skill_ids(xinfa_progress: dict | None) -> list[int]:
    """Collect ALL equipped Xinfa skill IDs across slots 0..3 (old bag + V2 source + V2 Chengwu)."""
    prog = _xinfa_state(xinfa_progress)
    if not prog:
        return []
    page = str(prog.get('page', 0))
    bag = prog.get('bag', {}) or {}
    new_bag = prog.get('new_bag', {}) or {}
    pages = (prog.get('pages', {}) or {}).get(page, {}) or {}
    pages_new = (prog.get('pages_new', {}) or {}).get(page, {}) or {}

    seen: set[int] = set()
    result: list[int] = []

    def add(sid: int):
        if sid and sid not in seen:
            seen.add(sid)
            result.append(sid)

    for skey in sorted(pages.keys(), key=lambda x: int(x)):
        row = bag.get(str(pages[skey]))
        if not row:
            continue
        for sid in row.get('skills', ()):
            add(int(sid))

    cw_map = _cw_skill_map() if pages_new else {}
    for skey in sorted(pages_new.keys(), key=lambda x: int(x)):
        row = new_bag.get(str(pages_new[skey]))
        if not row:
            continue
        src_id = int(row.get('source_id', 0) or 0)
        if src_id:
            for b in bag.values():
                if int(b.get('id', 0) or 0) == src_id and b.get('skills'):
                    for sid in b['skills']:
                        add(int(sid))
                    break
        for cwid, eff in zip(row.get('cw_ids', ()), row.get('cw_efficiency', ())):
            if not cwid:
                continue
            msid = cw_map.get((int(cwid), int(eff)))
            if msid:
                add(msid)
    return result


def _passive_rank_key(spec: dict) -> tuple:
    # Prefer Chengwu Lv4 顿悟 or higher numeric effect
    sid = int(spec['skill_id'])
    is_cw = 1 if sid >= 100000000 else 0
    eff = sid % 10 if is_cw else 0
    return (
        spec.get('dmg_mul_add', 0.0),
        spec.get('crit_damage_add', 0.0),
        spec.get('max_dmg_mul_add', 0.0),
        spec.get('damage_reduction', 0.0),
        spec.get('shield_cap', 0),
        spec.get('total_heal', 0),
        spec.get('dingli_restore', 0),
        spec.get('xp_restore', 0),
        spec.get('atk_factor', 0.0),
        spec.get('tick_atk_factor', 0.0),
        spec.get('finisher_atk_factor', 0.0),
        spec.get('tick_flat', 0),
        spec.get('heal_mul_add', 0.0),
        spec.get('hp_pct_per_s', 0.0),
        spec.get('zhuifeng_flat', 0),
        -spec.get('cd_s', 0) if spec.get('kind') == 'liebiao_dart_knockdown' else 0,
        is_cw,
        eff,
        sid,
    )


def active_passives_by_kind(xinfa_progress: dict | None) -> dict[str, dict]:
    """Return best equipped combat/resource passive per kind (respects 刑天 vs 饮武 mutual exclusion)."""
    pcat = catalog()['passive']
    best: dict[str, dict] = {}
    for sid in equipped_xinfa_skill_ids(xinfa_progress):
        spec = pcat.get(sid)
        if spec is None:
            continue
        kind = spec['kind']
        prev = best.get(kind)
        if prev is None or _passive_rank_key(spec) > _passive_rank_key(prev):
            best[kind] = spec
    if 'xingtian_crit_shield' in best and 'yinwu_crit_hot' in best:
        best.pop('yinwu_crit_hot', None)
    return best


class XinfaCombatRuntime:
    """Single-session runtime for Xinfa active skills, timed buffs, HoTs, DoTs, shields & passives."""

    def __init__(self, coordinator, *, clock=None):
        self.c = coordinator
        self.clock = clock or time.monotonic
        self._serial = 700000
        self._cooldowns: dict[int, float] = {}          # active group -> ready_at
        self._passive_cds: dict[str, float] = {}        # passive kind -> ready_at
        self._active_buffs: dict[str, dict] = {}        # key -> {buff_id, serial, until, params, ...}
        self._shield: dict | None = None                # {amount, cap, until, buff_id, serial}
        self._channel: dict | None = None               # 调息: {next_at, remaining, tick_heal, tick_xp_cost}
        self._hots: dict[str, dict] = {}                # key -> {next_at, remaining, per_tick, buff_id, serial, stop_on_hit}
        self._dots: list[dict] = []                     # 僵滞: [{target, next_at, remaining, dmg, buff_id, serial, world_mobs, dungeon}]
        self._puppets: list[dict] = []                  # 安身: [{at, pos, radius_cm, atk_factor, skill_id}]
        self._feixian_stacks: int = 0
        self._feixian_serial: int = 0
        self._feixian_until: float = 0.0
        self._feixian_refreshed_at: float = 0.0
        self._feixian_replace_buff: tuple[int, int] | None = None  # (buff_id, serial)
        self._feixian_bursts: list[dict] = []           # 天外飞仙: [{next_at, remaining, interval_s, radius_cm, tick_factor, finisher_factor, skill_id}]
        self._target_debuffs: dict[tuple[int, int], float] = {}

    def _next_serial(self) -> int:
        self._serial += 1
        return self._serial

    def _actor(self) -> int:
        role = getattr(self.c, 'role', None)
        if isinstance(role, dict) and role.get('actor_id'):
            return int(role['actor_id'])
        return int(getattr(self.c, 'actor', 0) or 0)

    def _profile(self) -> dict:
        return getattr(self.c, 'profile', None) or {}

    def _store(self):
        active = getattr(self.c, 'active', None)
        if active and len(active) > 2 and getattr(active[2], 'store', None) is not None:
            return active[2].store
        return getattr(self.c, 'store', None)

    def _effect(self):
        active = getattr(self.c, 'active', None)
        if active and len(active) > 1:
            bag = getattr(active[1], 'bag', None)
            if bag is not None and getattr(bag, 'effect_handler', None) is not None:
                return bag.effect_handler
        return getattr(self.c, 'effect', None)

    def _entry_skills(self):
        active = getattr(self.c, 'active', None)
        if active and len(active) > 0 and getattr(active[0], 'entry_skills', None) is not None:
            return active[0].entry_skills
        return getattr(self.c, 'entry_skills', None)

    def _xinfa_progress(self) -> dict:
        store = self._store()
        if store is not None:
            cult = getattr(store.state, 'cultivation', None)
            if isinstance(cult, dict):
                return cult.get('xinfa', {}) or {}
        return getattr(self.c, 'xinfa_progress', {}) or {}

    def _passives(self) -> dict[str, dict]:
        return active_passives_by_kind(self._xinfa_progress())

    def _has_active_work(self) -> bool:
        return bool(
            self._active_buffs
            or self._shield
            or self._channel
            or self._hots
            or self._dots
            or self._puppets
            or self._feixian_bursts
            or self._feixian_until > 0.0
            or self._target_debuffs
        )

    def _expire_feixian_if_due(self, now: float) -> list[bytes]:
        if self._feixian_until <= 0.0 or now < self._feixian_until:
            return []
        from native_buff_protocol import build_buff_remove
        actor = self._actor()
        packets: list[bytes] = []
        if actor and self._feixian_serial:
            packets.append(build_buff_remove(actor, 1902211, self._feixian_serial))
        if actor and self._feixian_replace_buff is not None:
            rep_bid, rep_serial = self._feixian_replace_buff
            packets.append(build_buff_remove(actor, rep_bid, rep_serial))
        self._feixian_stacks = 0
        self._feixian_serial = 0
        self._feixian_until = 0.0
        self._feixian_refreshed_at = 0.0
        self._feixian_replace_buff = None
        return packets

    def _get_power(self, idx: int) -> tuple[int, int]:
        store = self._store()
        if store is not None and idx in store.state.powers:
            p = store.state.powers[idx]
            return int(p[0]), int(p[1])
        eff = self._effect()
        if eff is not None and idx in eff.powers:
            p = eff.powers[idx]
            return int(p[0]), int(p[1])
        if idx == 0:
            return (10000, 10000)
        if idx == 1:
            return (1000, 1000)
        if idx == 3:
            return (1000, 1000)
        return (1000, 1000)

    def _commit_powers(self, updates: dict[int, tuple[int, int]]) -> list[bytes]:
        if not updates:
            return []
        from native_dungeon_packets import build_unit_powers
        from native_purchase_store import copy_store_draft
        store = self._store()
        if store is not None:
            proposed = copy_store_draft(store.state)
            for idx, pair in updates.items():
                proposed.powers[idx] = (int(pair[0]), int(pair[1]))
            store._commit(proposed)
        eff = self._effect()
        if eff is not None:
            for idx, pair in updates.items():
                eff.powers[idx] = (int(pair[0]), int(pair[1]))
        actor = self._actor()
        if not actor:
            return []
        return [build_unit_powers(actor, powers={k: (int(v[0]), int(v[1])) for k, v in updates.items()})]

    def _attack_power(self) -> tuple[float, float]:
        fight = self._profile().get('fight') or ()
        neigong = (float(fight[2]) + float(fight[3])) / 2.0 if len(fight) > 3 else 500.0
        waigong = (float(fight[7]) + float(fight[8])) / 2.0 if len(fight) > 8 else 500.0
        now = self.clock()
        fx = self._active_buffs.get('fenxue')
        if fx and now < fx['until']:
            neigong += float(fx['params'].get('neigong_atk_add', 0))
        tx = self._active_buffs.get('tianxing')
        if tx and now < tx['until']:
            mul = 1.0 + float(tx['params'].get('atk_mul', 0.0))
            neigong *= mul
            waigong *= mul
        fw_b = self._active_buffs.get('fengwu')
        if fw_b and now < fw_b['until']:
            waigong += float(fw_b['params'].get('waigong_atk_add', 0))
        return waigong, neigong

    def _potential_tier(self, xinfa_id: int) -> int:
        return int(equipped_potential_tiers(self._xinfa_progress()).get(int(xinfa_id), 0))

    def _resolve_active(self, spell_id: int) -> dict | None:
        cat = catalog()
        spec = cat['active'].get(int(spell_id))
        if spec is None:
            return None
        equipped = set(equipped_xinfa_skill_ids(self._xinfa_progress()))
        profile_skills = set(self._profile().get('skills', ()))
        allowed = equipped | profile_skills
        group = int(spec['group'])
        # Prefer highest equipped rank in the same group
        best = None
        for cand in cat['active_by_group'].get(group, ()):
            if int(cand['skill_id']) in allowed:
                if best is None or (cand['cw_eff'], cand['level'], cand['skill_id']) > (best['cw_eff'], best['level'], best['skill_id']):
                    best = cand
        if best is not None:
            return best
        return spec if int(spell_id) in allowed else None

    def _try_dismount(self, packets: list[bytes]):
        entry = self._entry_skills()
        if entry is None:
            return
        try:
            from native_mount_status import apply_mount_skill_out
            scope = getattr(entry, 'scope', None)
            if not scope:
                return
            state = entry.fresh_state(scope)
            if apply_mount_skill_out(entry, {}, state, {'scope': scope}, packets, prior_state=state):
                entry.state = state
        except Exception:
            pass

    def _player_position(self) -> tuple[float, float, float, int]:
        wm = getattr(self.c, 'world_mobs', None)
        if wm is not None and hasattr(wm, '_sample'):
            try:
                sample = wm._sample()
                if sample and 'physical_position' in sample:
                    pp = sample['physical_position']
                    layer = sample['position'][3] if 'position' in sample else 0
                    return (float(pp[0]), float(pp[1]), float(pp[2]), int(layer))
            except Exception:
                pass
        return (0.0, 0.0, 0.0, 0)

    def _damage_hostiles_aoe(self, center: tuple[float, float, float, int], radius_cm: float,
                             atk_factor: float, *, dingli_factor: float = 0.0,
                             slow_buff_id: int = 0, slow_ms: int = 0,
                             skill_id: int = 0, pve_mult: float = 1.0,
                             flat_bonus: int = 0, visual_skill_id: int = 0) -> list[bytes]:
        from native_buff_protocol import build_buff_add
        from native_dungeon_packets import append_damage_feedback, build_unit_powers, build_unit_dead
        from skill_protocol import build_cast_visual_probe
        packets: list[bytes] = []
        damages: list[tuple] = []
        waigong, neigong = self._attack_power()
        base_dmg = max(1, int(round((flat_bonus + (waigong + neigong) * atk_factor) * pve_mult)))
        actor = self._actor()
        now_ts = int(time.time())
        vsid = int(visual_skill_id or skill_id or 0)

        wm = getattr(self.c, 'world_mobs', None)
        if wm is not None and getattr(wm, 'state', None):
            mobs = wm.state.get('mobs') or {}
            visible = getattr(wm, 'visible', None)
            cand_ids = list(visible) if visible is not None else list(mobs.keys())
            for mid in cand_ids:
                mob = mobs.get(mid)
                if not mob or not mob.get('alive') or not mob.get('enemy'):
                    continue
                hp = mob.get('hp')
                if not hp or hp[0] <= 0:
                    continue
                pos = mob.get('physical_position') or (0.0, 0.0, 0.0, 0)
                if math.hypot(float(pos[0]) - center[0], float(pos[1]) - center[1]) > radius_cm:
                    continue
                new_hp = (max(0, int(hp[0]) - base_dmg), int(hp[1]))
                dealt = int(hp[0]) - new_hp[0]
                mob['hp'] = new_hp
                dp = mob.get('dingli') or (0, 0)
                new_dp = dp
                if dingli_factor > 0 and dp[0] > 0:
                    dloss = max(1, int(round(base_dmg * 0.5 * dingli_factor)))
                    new_dp = (max(0, int(dp[0]) - dloss), int(dp[1]))
                    mob['dingli'] = new_dp
                mactor = int(mob['actor'])
                if dealt > 0:
                    damages.append((mactor, dealt, new_hp[0], 0))
                packets.append(build_unit_powers(mactor, hp=new_hp, dingli=new_dp if dp[1] > 0 else None))
                if slow_buff_id and slow_ms > 0 and new_hp[0] > 0:
                    packets.append(build_buff_add(mactor, slow_buff_id, actor, self._next_serial(), slow_ms))
                if new_hp[0] == 0:
                    mob['alive'] = False
                    mob['dead'] = True
                    packets.append(build_unit_dead(mactor, timestamp=now_ts))

        dungeon = getattr(self.c, 'dungeon', None)
        boss = getattr(dungeon, 'boss', None) if dungeon is not None else None
        if boss is not None and boss.get('alive') and boss.get('hp', (0, 0))[0] > 0:
            bpos = boss.get('position') or (0.0, 0.0, 0.0, 0)
            if math.hypot(float(bpos[0]) - center[0], float(bpos[1]) - center[1]) <= radius_cm:
                bhp = boss['hp']
                new_bhp = (max(0, int(bhp[0]) - base_dmg), int(bhp[1]))
                dealt = int(bhp[0]) - new_bhp[0]
                boss['hp'] = new_bhp
                bdp = boss.get('dingli') or (0, 0)
                new_bdp = bdp
                if dingli_factor > 0 and bdp[0] > 0:
                    dloss = max(1, int(round(base_dmg * 0.5 * dingli_factor)))
                    new_bdp = (max(0, int(bdp[0]) - dloss), int(bdp[1]))
                    boss['dingli'] = new_bdp
                bactor = int(boss.get('actor', 0) or 0)
                if bactor:
                    if dealt > 0:
                        damages.append((bactor, dealt, new_bhp[0], 0))
                    packets.append(build_unit_powers(bactor, hp=new_bhp, dingli=new_bdp if bdp[1] > 0 else None))
                    if slow_buff_id and slow_ms > 0 and new_bhp[0] > 0:
                        packets.append(build_buff_add(bactor, slow_buff_id, actor, self._next_serial(), slow_ms))
                    if new_bhp[0] == 0:
                        boss['alive'] = False
                        packets.append(build_unit_dead(bactor, timestamp=now_ts))

        if actor and vsid and (damages or visual_skill_id):
            flow = self._next_serial() & 0xffff
            vis = build_cast_visual_probe(vsid, actor, flow, routine=0x100, target=damages[0][0] if damages else None)
            if damages:
                vis = append_damage_feedback(vis, damages, caster=actor, skill_id=vsid, request_flow=flow)
                if wm is not None and getattr(wm, 'terrain', None) is not None and getattr(wm, 'scene', None):
                    try:
                        from npc_terrain import show_native_damage_if_missing
                        show_native_damage_if_missing(wm.terrain, (actor, wm.map_id, wm.scene, 0), vis)
                    except Exception:
                        pass
            packets.insert(0, vis)
        return packets

    def _damage_single_target(self, target_actor: int, damage: int, *,
                              debuff_id: int = 0, debuff_ms: int = 0,
                              max_hp_mul: float = 0.0, world_mobs=None, dungeon=None) -> list[bytes]:
        from native_buff_protocol import build_buff_add
        from native_dungeon_packets import build_unit_powers, build_unit_dead
        packets: list[bytes] = []
        actor = self._actor()
        now_ts = int(time.time())
        wm = world_mobs if world_mobs is not None else getattr(self.c, 'world_mobs', None)
        mob = None
        if wm is not None and getattr(wm, 'state', None):
            mobs = wm.state.get('mobs') or {}
            mob = mobs.get(target_actor) or mobs.get(str(target_actor))
        if mob is not None and mob.get('alive') and mob.get('hp', (0, 0))[0] > 0:
            cur, mx = int(mob['hp'][0]), int(mob['hp'][1])
            if max_hp_mul < 0:
                eff_mx = max(1, int(round(mx * (1.0 + max_hp_mul))))
                cur = min(cur, eff_mx)
            new_cur = max(0, cur - max(0, int(damage)))
            mob['hp'] = (new_cur, mx)
            packets.append(build_unit_powers(int(mob['actor']), hp=mob['hp']))
            if debuff_id and debuff_ms > 0 and new_cur > 0:
                packets.append(build_buff_add(int(mob['actor']), debuff_id, actor, self._next_serial(), debuff_ms))
                self._target_debuffs[(int(mob['actor']), debuff_id)] = self.clock() + debuff_ms / 1000.0
            if new_cur == 0:
                mob['alive'] = False
                mob['dead'] = True
                packets.append(build_unit_dead(int(mob['actor']), timestamp=now_ts))
            return packets

        dg = dungeon if dungeon is not None else getattr(self.c, 'dungeon', None)
        boss = getattr(dg, 'boss', None) if dg is not None else None
        if boss is not None and int(boss.get('actor', 0) or 0) == target_actor and boss.get('alive'):
            cur, mx = int(boss['hp'][0]), int(boss['hp'][1])
            new_cur = max(0, cur - max(0, int(damage)))
            boss['hp'] = (new_cur, mx)
            packets.append(build_unit_powers(target_actor, hp=boss['hp']))
            if debuff_id and debuff_ms > 0 and new_cur > 0:
                packets.append(build_buff_add(target_actor, debuff_id, actor, self._next_serial(), debuff_ms))
            if new_cur == 0:
                boss['alive'] = False
                packets.append(build_unit_dead(target_actor, timestamp=now_ts))
        return packets

    # ------------------------------------------------------------------
    # 1. Active skill cast on 0x172
    # ------------------------------------------------------------------
    def handle_cast(self, inner: bytes) -> list[bytes] | None:
        from skill_protocol import decode_cast_request, build_cast_visual_probe
        from skill_support import build_cast_failure
        from native_skill_cooldowns import build_skill_cooldown
        from native_system_chat import build_system_chat
        from native_buff_protocol import build_buff_add, build_buff_remove

        try:
            req = decode_cast_request(inner)
        except Exception:
            return None
        spell = int(req.get('spell_id', 0))
        if not is_active_xinfa_skill(spell):
            return None

        flow = int(req.get('request_flow', 0))
        if spell in FEIXIAN_SHAYI_SKILLS:
            return self._handle_feixian_shayi_cast(spell, flow, req)

        spec = self._resolve_active(spell)
        if spec is None:
            return [build_cast_failure(spell, flow), build_system_chat('尚未装备或学习该心法技能', server_time=int(time.time()))]

        now = self.clock()
        group = int(spec['group'])
        if now < self._cooldowns.get(group, 0.0):
            return [build_cast_failure(spell, flow), build_system_chat(f'{spec["name"]} 冷却中', server_time=int(time.time()))]

        xp_cost = int(spec.get('xp_cost', 0))
        xp_cur, xp_max = self._get_power(4)
        if xp_cost > 0 and xp_cur < xp_cost:
            return [build_cast_failure(spell, flow), build_system_chat('杀意不足', server_time=int(time.time()))]

        packets: list[bytes] = []
        actor = self._actor()
        self._try_dismount(packets)

        power_updates: dict[int, tuple[int, int]] = {}
        if xp_cost > 0:
            xp_cur -= xp_cost
            power_updates[4] = (xp_cur, xp_max)

        cd_ms = int(spec.get('cd_ms', 0))
        if cd_ms > 0:
            self._cooldowns[group] = now + cd_ms / 1000.0
            packets.append(build_skill_cooldown(dict(id=int(spec['skill_id']), cd_id=int(spec['skill_id']), native_cd_ms=cd_ms), total_ms=cd_ms))

        # Emit cast visual 0x15f
        direction = float(req.get('caster_direction', 0.0) or 0.0)
        target_id = int(req.get('selected_target_id', 0) or 0)
        if not target_id and req.get('target_type') in (1, 5) and req.get('target_raw'):
            try:
                target_id = int(req['target_raw'], 16)
            except ValueError:
                target_id = 0
        if actor:
            packets.append(build_cast_visual_probe(
                int(spec['skill_id']), actor, flow, routine=0x101,
                caster_direction=direction, target=target_id if target_id else None,
            ))

        kind = spec['kind']
        params = spec.get('params', {}) or {}
        buff_id = int(spec.get('buff_id', 0) or 0)
        dur_ms = int(spec.get('duration_ms', 0) or 0)

        if kind == 'self_buff':
            bkey = {'焚血': 'fenxue', '天行': 'tianxing', '强破': 'qiangpo', '天威': 'tianwei'}.get(spec['name'], f'buff_{group}')
            old = self._active_buffs.get(bkey)
            if old:
                packets.append(build_buff_remove(actor, old['buff_id'], old['serial']))
            serial = self._next_serial()
            self._active_buffs[bkey] = {
                'buff_id': buff_id, 'serial': serial, 'until': now + dur_ms / 1000.0, 'params': dict(params),
            }
            if buff_id:
                packets.append(build_buff_add(actor, buff_id, actor, serial, dur_ms))

        elif kind == 'xp_max_buff':
            add_xp_max = int(params.get('xp_max_add', 200))
            old = self._active_buffs.get('tiancheng')
            base_max = xp_max - int(old['params'].get('xp_max_add', 0)) if old else xp_max
            if old:
                packets.append(build_buff_remove(actor, old['buff_id'], old['serial']))
            new_max = max(1, base_max + add_xp_max)
            power_updates[4] = (min(xp_cur, new_max), new_max)
            serial = self._next_serial()
            self._active_buffs['tiancheng'] = {
                'buff_id': buff_id, 'serial': serial, 'until': now + dur_ms / 1000.0,
                'params': {'xp_max_add': add_xp_max, 'base_xp_max': base_max},
            }
            if buff_id:
                packets.append(build_buff_add(actor, buff_id, actor, serial, dur_ms))

        elif kind == 'jieming_hp_buff':
            add_hp = int(params.get('max_hp_add', 1000))
            hp_cur, hp_max = self._get_power(0)
            old = self._active_buffs.get('jieming')
            if old:
                old_add = int(old['params'].get('max_hp_add', 0))
                hp_max = max(1, hp_max - old_add)
                hp_cur = max(1, hp_cur - old_add) if hp_cur > 0 else 0
                packets.append(build_buff_remove(actor, old['buff_id'], old['serial']))
            new_max = hp_max + add_hp
            new_cur = min(new_max, hp_cur + add_hp)
            power_updates[0] = (new_cur, new_max)
            serial = self._next_serial()
            self._active_buffs['jieming'] = {
                'buff_id': buff_id, 'serial': serial, 'until': now + dur_ms / 1000.0,
                'params': {'max_hp_add': add_hp},
            }
            if buff_id:
                packets.append(build_buff_add(actor, buff_id, actor, serial, dur_ms))

        elif kind == 'instant_heal':
            hp_cur, hp_max = self._get_power(0)
            heal = self.scale_received_heal(int(params.get('heal_flat', 350)))
            power_updates[0] = (min(hp_max, hp_cur + heal), hp_max)

        elif kind == 'inner_atk_heal':
            hp_cur, hp_max = self._get_power(0)
            _, neigong = self._attack_power()
            raw_heal = int(params.get('heal_flat', 600) + neigong * float(params.get('neigong_factor', 1.0)))
            heal = self.scale_received_heal(raw_heal)
            power_updates[0] = (min(hp_max, hp_cur + heal), hp_max)

        elif kind == 'channeled_heal':
            ticks = int(params.get('ticks', 10))
            self._channel = {
                'next_at': now + 1.0,
                'remaining': ticks,
                'tick_heal': int(params.get('tick_heal', 100)),
                'tick_xp_cost': int(params.get('tick_xp_cost', 10)),
            }

        elif kind == 'mana_restore':
            mp_cur, mp_max = self._get_power(1)
            gain = int(params.get('mana_restore', 200))
            power_updates[1] = (min(mp_max, mp_cur + gain), mp_max)

        elif kind == 'clear_buff':
            clear_id = int(params.get('clear_buff_id', WUNIAN_BUFF_ID))
            entry = self._entry_skills()
            removed = False
            if entry is not None and getattr(entry, 'state', None):
                own = entry.state.get('buffs', {}).get(str(actor), {})
                b = own.pop(str(clear_id), None)
                if b is not None:
                    packets.append(build_buff_remove(actor, clear_id, int(b.get('serial', 0))))
                    removed = True
            if not removed:
                packets.append(build_buff_remove(actor, clear_id, 0))

        elif kind == 'aoe_shihou':
            packets.extend(self._damage_hostiles_aoe(
                self._player_position(),
                float(params.get('radius_cm', 1000.0)),
                float(params.get('atk_factor', 0.6)),
                dingli_factor=float(params.get('dingli_factor', 1.5)),
                slow_buff_id=int(params.get('slow_buff_id', 1900071)),
                slow_ms=int(params.get('slow_ms', 6000)),
                skill_id=int(spec['skill_id']),
            ))

        elif kind == 'target_dianxue':
            waigong, neigong = self._attack_power()
            dmg = max(1, int(round((waigong + neigong) * float(params.get('atk_factor', 0.8)))))
            if target_id and target_id != actor:
                packets.extend(self._damage_single_target(
                    target_id, dmg,
                    debuff_id=buff_id, debuff_ms=dur_ms or 30000,
                    max_hp_mul=float(params.get('max_hp_mul', -0.05)),
                ))

        elif kind == 'summon_puppet_boom':
            self._puppets.append({
                'at': now + float(params.get('delay_s', 2.5)),
                'pos': self._player_position(),
                'radius_cm': float(params.get('radius_cm', 800.0)),
                'atk_factor': float(params.get('atk_factor', 1.2)),
                'skill_id': int(spec['skill_id']),
            })

        packets.extend(self._commit_powers(power_updates))
        return packets

    # ------------------------------------------------------------------
    # 2. Combatant projection (called inside native_entry_skills.modify_combatant)
    # ------------------------------------------------------------------
    def project_combatant(self, combatant):
        now = self.clock()
        passives = self._passives()
        stats = combatant.stats
        changed_stats = False

        # Active buff: 焚血 (+NeigongAtkMin/Max)
        fx = self._active_buffs.get('fenxue')
        if fx and now < fx['until']:
            add_atk = float(fx['params'].get('neigong_atk_add', 0))
            if add_atk:
                stats = replace(stats, internal_attack=(stats.internal_attack[0] + add_atk, stats.internal_attack[1] + add_atk))
                changed_stats = True

        # Active buff: 天行 (*Waigong & *Neigong Atk)
        tx = self._active_buffs.get('tianxing')
        if tx and now < tx['until']:
            mul = 1.0 + float(tx['params'].get('atk_mul', 0.0))
            stats = replace(
                stats,
                external_attack=(stats.external_attack[0] * mul, stats.external_attack[1] * mul),
                internal_attack=(stats.internal_attack[0] * mul, stats.internal_attack[1] * mul),
            )
            changed_stats = True

        # Active buff: 凤舞九天潜修状态 (+WaigongAtkMin/Max)
        fw_b = self._active_buffs.get('fengwu')
        if fw_b and now < fw_b['until']:
            add_wg = float(fw_b['params'].get('waigong_atk_add', 0))
            if add_wg:
                stats = replace(
                    stats,
                    external_attack=(stats.external_attack[0] + add_wg, stats.external_attack[1] + add_wg),
                )
                changed_stats = True

        # Passive: 无惜 (+Waigong/Neigong Atk when 无念 buff 3302 is active)
        wuxi = passives.get('wuxi_wunian_atk')
        if wuxi is not None:
            entry = self._entry_skills()
            in_wunian = False
            if entry is not None and getattr(entry, 'state', None):
                b = entry.state.get('buffs', {}).get(str(combatant.actor_id), {}).get(str(WUNIAN_BUFF_ID))
                if b and b.get('until', 0) > now:
                    in_wunian = True
            if in_wunian:
                add_atk = float(wuxi['atk_add'])
                stats = replace(
                    stats,
                    external_attack=(stats.external_attack[0] + add_atk, stats.external_attack[1] + add_atk),
                    internal_attack=(stats.internal_attack[0] + add_atk, stats.internal_attack[1] + add_atk),
                )
                changed_stats = True

        kwargs = {}
        if changed_stats:
            kwargs['stats'] = stats

        # Passive: 绝杀 (low-HP outgoing damage boost)
        juesha = passives.get('juesha_low_hp_dmg')
        if juesha is not None and combatant.max_hp > 0:
            missing_ratio = max(0.0, min(1.0, 1.0 - combatant.hp / combatant.max_hp))
            if missing_ratio > 0:
                bonus = float(juesha['max_dmg_mul_add']) * missing_ratio
                kwargs['outgoing_hp_multiplier'] = combatant.outgoing_hp_multiplier * (1.0 + bonus)

        # Passive: 蓄锐 (HP < 50% incoming damage reduction)
        xurui = passives.get('xurui_low_hp_dr')
        if xurui is not None and combatant.max_hp > 0 and combatant.hp * 2 < combatant.max_hp:
            dr = max(0.0, min(0.8, float(xurui['damage_reduction'])))
            kwargs['hp_damage_multiplier'] = combatant.hp_damage_multiplier * (1.0 - dr)

        # Target-dependent & skill-dependent mods for quote_attack()
        mods = {}
        chengruo = passives.get('chengruo_low_hp_crit')
        if chengruo is not None:
            mods['chengruo_crit_add'] = float(chengruo['crit_damage_add'])
        sunxin = passives.get('sunxin_broken_dingli_dmg')
        if sunxin is not None:
            mods['sunxin_dmg_mul'] = float(sunxin['dmg_mul_add'])
        qp = self._active_buffs.get('qiangpo')
        if qp and now < qp['until']:
            mods['qiangpo_dingli_mul'] = float(qp['params'].get('dingli_mul_add', 0.0))
        tw = self._active_buffs.get('tianwei')
        if tw and now < tw['until']:
            mods['tianwei_shayi_mul'] = float(tw['params'].get('shayi_dmg_mul_add', 0.0))

        if mods and hasattr(combatant, 'xinfa_combat_mods'):
            kwargs['xinfa_combat_mods'] = mods

        return replace(combatant, **kwargs) if kwargs else combatant

    # ------------------------------------------------------------------
    # 3. Post-hit outgoing procs
    # ------------------------------------------------------------------
    def on_player_hit(self, skill_id: int, plan: dict, *, target_actor: int = 0,
                      world_mobs=None, dungeon=None, is_shayi: bool = False, rng=None) -> list[bytes]:
        from native_buff_protocol import build_buff_add, build_buff_remove

        packets: list[bytes] = []
        now = self.clock()
        actor = self._actor()
        passives = self._passives()
        hits = plan.get('hits', ()) if isinstance(plan, dict) else ()
        any_hit = bool(plan.get('damage', 0) > 0 or any(h.get('hit') for h in hits))
        any_crit = bool(any(h.get('critical') for h in hits))
        total_damage = int(plan.get('damage', 0) or 0)
        shayi = bool(is_shayi or is_shayi_skill(skill_id))

        # Consume 天威 buff on Shayi cast
        if shayi and 'tianwei' in self._active_buffs:
            old = self._active_buffs.pop('tianwei')
            packets.append(build_buff_remove(actor, old['buff_id'], old['serial']))

        # 刑天 (crit shield, mutually exclusive with 饮武)
        xt = passives.get('xingtian_crit_shield')
        if any_crit and total_damage > 0 and xt is not None:
            gain = max(1, int(round(total_damage * float(xt['damage_to_shield']))))
            cap = int(xt['shield_cap'])
            cur_amt = self._shield['amount'] if (self._shield and now < self._shield['until']) else 0
            new_amt = min(cap, cur_amt + gain)
            serial = self._shield['serial'] if (self._shield and now < self._shield['until']) else self._next_serial()
            dur_s = float(xt.get('duration_s', 30.0))
            bid = int(xt.get('buff_id', 3376))
            self._shield = {'amount': new_amt, 'cap': cap, 'until': now + dur_s, 'buff_id': bid, 'serial': serial}
            packets.append(build_buff_add(actor, bid, actor, serial, int(dur_s * 1000)))

        # 饮武 (crit 10s HoT, if 刑天 not active)
        yw = passives.get('yinwu_crit_hot')
        if any_crit and yw is not None:
            dur_s = max(1, int(round(float(yw.get('duration_s', 10.0)))))
            per_tick = max(1, int(round(int(yw['total_heal']) / dur_s)))
            bid = int(yw.get('buff_id', 1900191))
            serial = self._next_serial()
            self._hots['yinwu'] = {
                'next_at': now + 1.0, 'remaining': dur_s, 'per_tick': per_tick,
                'buff_id': bid, 'serial': serial, 'stop_on_hit': False,
            }
            packets.append(build_buff_add(actor, bid, actor, serial, dur_s * 1000))

        # 凤舞 (hit proc AoE burst, 300s CD, tiered potential phoenix VFX 19002322..19002324 + 凤舞状态 Buff 1902012..1902016)
        fw = passives.get('fengwu_hit_aoe')
        if any_hit and fw is not None and now >= self._passive_cds.get('fengwu_hit_aoe', 0.0):
            r = (rng.random() if rng is not None else random.random())
            if r < float(fw.get('proc_chance', 0.25)):
                from skill_protocol import build_cast_visual_probe
                self._passive_cds['fengwu_hit_aoe'] = now + float(fw.get('cd_s', 300.0))
                fw_tier = self._potential_tier(523)
                vfx_sid = FENGWU_VFX_BY_TIER.get(fw_tier, 19002322)
                if actor:
                    packets.append(build_cast_visual_probe(vfx_sid, actor, self._next_serial() & 0xffff, routine=0x101))
                buff_spec = FENGWU_BUFF_BY_TIER.get(fw_tier)
                if buff_spec is not None and actor:
                    fw_bid, fw_dur_ms, fw_wg = buff_spec
                    old_fw = self._active_buffs.get('fengwu')
                    if old_fw:
                        packets.append(build_buff_remove(actor, old_fw['buff_id'], old_fw['serial']))
                    fw_serial = self._next_serial()
                    self._active_buffs['fengwu'] = {
                        'buff_id': fw_bid, 'serial': fw_serial, 'until': now + fw_dur_ms / 1000.0,
                        'params': {'waigong_atk_add': fw_wg},
                    }
                    packets.append(build_buff_add(actor, fw_bid, actor, fw_serial, fw_dur_ms))
                radius_cm = float(fw.get('radius_cm', 600.0)) * FENGWU_RADIUS_MUL_BY_TIER.get(fw_tier, 1.0)
                packets.extend(self._damage_hostiles_aoe(
                    self._player_position(),
                    radius_cm,
                    float(fw.get('atk_factor', 1.67)),
                    pve_mult=float(fw.get('pve_mult', 2.0)),
                    flat_bonus=25000,
                    skill_id=int(fw['skill_id']),
                    visual_skill_id=FENGWU_EFFECT_SKILL,
                ))

        # 飞仙 / 天外飞仙 (60s duration refreshed on hit; expires cleanly on both client & server)
        packets.extend(self._expire_feixian_if_due(now))
        fx = passives.get('feixian_stack_shayi')
        if any_hit and fx is not None and not shayi and now >= self._passive_cds.get('feixian_stack_shayi', 0.0):
            max_s = int(fx.get('max_stacks', 50))
            bid = int(fx.get('stack_buff_id', 1902211))
            dur_ms = 60000
            if self._feixian_stacks < max_s:
                self._feixian_stacks += 1
                if not self._feixian_serial:
                    self._feixian_serial = self._next_serial()
                self._feixian_until = now + dur_ms / 1000.0
                self._feixian_refreshed_at = now
                packets.append(build_buff_add(actor, bid, actor, self._feixian_serial, dur_ms, layers=self._feixian_stacks))
                if self._feixian_stacks >= max_s and self._feixian_replace_buff is None:
                    career_id = int(self._profile().get('id', 1))
                    rep_bid = FEIXIAN_REPLACE_BUFF_BY_CAREER.get(career_id, 1902212)
                    rep_serial = self._next_serial()
                    self._feixian_replace_buff = (rep_bid, rep_serial)
                    packets.append(build_buff_add(actor, rep_bid, actor, rep_serial, dur_ms))
            else:
                # Already at 50 stacks while actively hitting: refresh 60s timer (throttled to every 5s)
                self._feixian_until = now + dur_ms / 1000.0
                if now - self._feixian_refreshed_at >= 5.0:
                    self._feixian_refreshed_at = now
                    if self._feixian_serial:
                        packets.append(build_buff_add(actor, bid, actor, self._feixian_serial, dur_ms, layers=self._feixian_stacks))
                    if self._feixian_replace_buff is not None:
                        rep_bid, rep_serial = self._feixian_replace_buff
                        packets.append(build_buff_add(actor, rep_bid, actor, rep_serial, dur_ms))

        # Dart passives: 僵滞 (DoT) & 烈镖 (knockdown)
        if any_hit and target_actor and int(skill_id) in DART_SKILL_IDS:
            jz = passives.get('jiangzhi_dart_dot')
            if jz is not None:
                waigong, neigong = self._attack_power()
                tick_dmg = max(1, int(round(int(jz['tick_flat']) + (waigong + neigong) * float(jz['tick_atk_pct']))))
                dur_s = int(jz.get('duration_s', 10))
                bid = int(jz.get('buff_id', 1900261))
                serial = self._next_serial()
                self._dots = [d for d in self._dots if d['target'] != target_actor]
                self._dots.append({
                    'target': target_actor, 'next_at': now + 1.0, 'remaining': dur_s,
                    'dmg': tick_dmg, 'buff_id': bid, 'serial': serial,
                    'world_mobs': world_mobs, 'dungeon': dungeon,
                })
                packets.append(build_buff_add(target_actor, bid, actor, serial, dur_s * 1000))

            lb = passives.get('liebiao_dart_knockdown')
            if lb is not None and now >= self._passive_cds.get('liebiao_dart_knockdown', 0.0):
                self._passive_cds['liebiao_dart_knockdown'] = now + float(lb.get('cd_s', 105.0))
                ctrl_s = float(lb.get('control_s', 2.0))
                wm = world_mobs if world_mobs is not None else getattr(self.c, 'world_mobs', None)
                if wm is not None and getattr(wm, 'state', None):
                    mobs = wm.state.get('mobs') or {}
                    mob = mobs.get(target_actor) or mobs.get(str(target_actor))
                    if mob is not None and not mob.get('control_immune'):
                        mob['bianfu_control_until'] = max(float(mob.get('bianfu_control_until', 0.0)), now + ctrl_s)
                        mob['next_attack'] = max(float(mob.get('next_attack', 0.0)), now + ctrl_s)
                packets.append(build_buff_add(target_actor, int(lb.get('buff_id', 1900140)), actor, self._next_serial(), int(ctrl_s * 1000)))

        # 饮杀 (on mob kill restore XP)
        ys = passives.get('yinsha_kill_xp')
        if plan.get('killed') and ys is not None:
            xp_cur, xp_max = self._get_power(4)
            gain = int(ys['xp_restore'])
            new_xp = min(xp_max, xp_cur + gain)
            if new_xp != xp_cur:
                packets.extend(self._commit_powers({4: (new_xp, xp_max)}))

        return packets

    # ------------------------------------------------------------------
    # 4. Incoming damage intercept (刑天 shield, 复定 block, 龟息 cheat-death, 复苏 <20% HoT)
    # ------------------------------------------------------------------
    def apply_incoming(self, damage: int, hp_pair: tuple[int, int], *,
                       blocked: bool = False, is_yin_xue: bool = False) -> tuple[int, tuple[int, int] | None, list[bytes]]:
        from native_buff_protocol import build_buff_add, build_buff_remove

        packets: list[bytes] = []
        now = self.clock()
        actor = self._actor()
        passives = self._passives()
        remaining = max(0, int(damage))
        cur_hp, max_hp = int(hp_pair[0]), max(1, int(hp_pair[1]))
        hp_override: tuple[int, int] | None = None
        power_updates: dict[int, tuple[int, int]] = {}

        # 1) 复定: on block restore dingli (+ Lv4 顿悟 XP), 1s CD
        fd = passives.get('fuding_block_dingli')
        if blocked and fd is not None and now >= self._passive_cds.get('fuding_block_dingli', 0.0):
            self._passive_cds['fuding_block_dingli'] = now + float(fd.get('cd_s', 1.0))
            dp_cur, dp_max = self._get_power(3)
            if dp_max > 0:
                new_dp = min(dp_max, dp_cur + int(fd['dingli_restore']))
                if new_dp != dp_cur:
                    power_updates[3] = (new_dp, dp_max)
            xp_bonus = int(fd.get('xp_restore', 0))
            if xp_bonus > 0:
                xp_cur, xp_max = self._get_power(4)
                new_xp = min(xp_max, xp_cur + xp_bonus)
                if new_xp != xp_cur:
                    power_updates[4] = (new_xp, xp_max)

        # 2) 刑天 shield absorption
        if self._shield is not None:
            if now >= self._shield['until']:
                packets.append(build_buff_remove(actor, self._shield['buff_id'], self._shield['serial']))
                self._shield = None
            elif remaining > 0 and self._shield['amount'] > 0:
                absorbed = min(self._shield['amount'], remaining)
                remaining -= absorbed
                self._shield['amount'] -= absorbed
                if self._shield['amount'] <= 0:
                    packets.append(build_buff_remove(actor, self._shield['buff_id'], self._shield['serial']))
                    self._shield = None

        # 3) 龟息: taking damage cancels active 龟息 HoT early
        if remaining > 0 and 'guixi' in self._hots:
            gh = self._hots.pop('guixi')
            packets.append(build_buff_remove(actor, gh['buff_id'], gh['serial']))

        # 4) 龟息: fatal non-饮血 hit -> cheat death at 1 HP + 5s HoT (1800s CD)
        gx = passives.get('guixi_cheat_death')
        if (
            remaining >= cur_hp
            and cur_hp > 0
            and not is_yin_xue
            and gx is not None
            and now >= self._passive_cds.get('guixi_cheat_death', 0.0)
        ):
            self._passive_cds['guixi_cheat_death'] = now + float(gx.get('cd_s', 1800.0))
            remaining = max(0, cur_hp - 1)
            hp_override = (1, max_hp)
            dur_s = max(1, int(round(float(gx.get('duration_s', 5.0)))))
            per_tick = max(1, int(round(max_hp * float(gx.get('hp_pct_per_s', 0.05)))))
            bid = int(gx.get('buff_id', 1900121))
            serial = self._next_serial()
            self._hots['guixi'] = {
                'next_at': now + 1.0, 'remaining': dur_s, 'per_tick': per_tick,
                'buff_id': bid, 'serial': serial, 'stop_on_hit': True,
            }
            packets.append(build_buff_add(actor, bid, actor, serial, dur_s * 1000, statuses=((1, 1),)))
        else:
            # 5) 复苏: hit drops HP below 20% (still alive) -> 15s HoT (120s CD)
            resulting_hp = max(0, cur_hp - remaining)
            fs = passives.get('fusu_low_hp_hot')
            if (
                remaining > 0
                and resulting_hp > 0
                and resulting_hp < max_hp * float(fs.get('hp_threshold', 0.20)) if fs else False
            ) and now >= self._passive_cds.get('fusu_low_hp_hot', 0.0):
                self._passive_cds['fusu_low_hp_hot'] = now + float(fs.get('cd_s', 120.0))
                dur_s = max(1, int(round(float(fs.get('duration_s', 15.0)))))
                per_tick = max(1, int(round(int(fs['total_heal']) / dur_s)))
                bid = int(fs.get('buff_id', 19002271))
                serial = self._next_serial()
                self._hots['fusu'] = {
                    'next_at': now + 1.0, 'remaining': dur_s, 'per_tick': per_tick,
                    'buff_id': bid, 'serial': serial, 'stop_on_hit': False,
                }
                packets.append(build_buff_add(actor, bid, actor, serial, dur_s * 1000))

        if power_updates:
            packets.extend(self._commit_powers(power_updates))
        return remaining, hp_override, packets

    # ------------------------------------------------------------------
    # 5. Received healing multiplier (去病) & Qinggong Mana reduction (无休)
    # ------------------------------------------------------------------
    def scale_received_heal(self, amount: int) -> int:
        if amount <= 0:
            return amount
        qb = self._passives().get('qubing_heal_received')
        if qb is None:
            return amount
        return int(round(amount * (1.0 + float(qb['heal_mul_add']))))

    def adjust_qinggong_mana(self, skill_id: int, cost: int) -> int:
        if cost <= 0:
            return cost
        wx = self._passives().get('wuxiu_qinggong_mana')
        if wx is None:
            return cost
        sid = int(skill_id)
        if sid in ZHUIFENG_SKILL_IDS:
            return max(0, int(cost) - int(wx['zhuifeng_flat']))
        if sid in RUYAN_SKILL_IDS:
            return max(0, int(round(int(cost) * (1.0 - float(wx['ruyan_mul'])))))
        return cost

    def interrupt_channel(self) -> None:
        self._channel = None

    # ------------------------------------------------------------------
    # 6. Periodic poll (O(1) fast path when idle)
    # ------------------------------------------------------------------
    def _trigger_feixian_burst(self, fx: dict, now: float, *, direction: float = 0.0) -> list[bytes]:
        from native_buff_protocol import build_buff_add, build_buff_remove
        from skill_behavior_protocol import with_behavior
        from skill_protocol import build_cast_visual_probe
        actor = self._actor()
        packets: list[bytes] = []
        bid = int(fx.get('stack_buff_id', 1902211))
        self._feixian_stacks = 0
        self._feixian_until = 0.0
        self._feixian_refreshed_at = 0.0
        if self._feixian_serial:
            packets.append(build_buff_remove(actor, bid, self._feixian_serial))
            self._feixian_serial = 0
        if self._feixian_replace_buff is not None:
            rep_bid, rep_serial = self._feixian_replace_buff
            packets.append(build_buff_remove(actor, rep_bid, rep_serial))
            self._feixian_replace_buff = None
        self._passive_cds['feixian_stack_shayi'] = now + float(fx.get('cd_s', 60.0))

        tier = self._potential_tier(525)
        interval_s = float(fx.get('interval_s', 0.5))
        ticks = FEIXIAN_TICKS_BY_TIER.get(tier, int(fx.get('ticks', 6)))
        radius_cm = max(float(fx.get('radius_cm', 350.0)), FEIXIAN_RADIUS_CM_BY_TIER.get(tier, 350.0))
        dur_ms = int(round(ticks * interval_s * 1000))

        vfx_buff_id = FEIXIAN_VFX_BUFF_BASE + tier
        vfx_buff_serial = 0
        active_buff_serial = 0
        if actor:
            # Stage 1: Opening sword-qi cast with tiered ChangeSkillBehavior (19002501..19002506)
            open_pkt = build_cast_visual_probe(
                FEIXIAN_OPEN_SKILL, actor, self._next_serial() & 0xffff,
                routine=0x101, caster_direction=direction,
            )
            packets.append(with_behavior(open_pkt, FEIXIAN_OPEN_BEH_BASE + tier))
            # Stage 2: Sustained flying-sword array VFX Buff (1902222..1902227; 5重=1902227 XF_TIANWAI_JIAN02)
            vfx_buff_serial = self._next_serial()
            packets.append(build_buff_add(actor, vfx_buff_id, actor, vfx_buff_serial, dur_ms))
            # Visible active icon Buff (杀意·天外飞仙持续中)
            active_buff_serial = self._next_serial()
            packets.append(build_buff_add(actor, FEIXIAN_ACTIVE_VISIBLE_BUFF, actor, active_buff_serial, dur_ms))

        self._feixian_bursts.append({
            'next_at': now,
            'remaining': ticks,
            'interval_s': interval_s,
            'radius_cm': radius_cm,
            'tick_factor': float(fx.get('tick_atk_factor', 0.8)),
            'finisher_factor': float(fx.get('finisher_atk_factor', 0.0)),
            'skill_id': int(fx['skill_id']),
            'tier': tier,
            'vfx_buff': (vfx_buff_id, vfx_buff_serial) if vfx_buff_serial else None,
            'active_buff': (FEIXIAN_ACTIVE_VISIBLE_BUFF, active_buff_serial) if active_buff_serial else None,
        })
        packets.extend(self._step_feixian_bursts(now))
        return packets

    def _handle_feixian_shayi_cast(self, spell: int, flow: int, req: dict) -> list[bytes]:
        from native_skill_cooldowns import build_skill_cooldown
        from native_system_chat import build_system_chat
        from skill_protocol import build_cast_visual_probe
        from skill_support import build_cast_failure
        now = self.clock()
        expired_pkts = self._expire_feixian_if_due(now)
        fx = self._passives().get('feixian_stack_shayi')
        if fx is None or self._feixian_stacks < int(fx.get('max_stacks', 50)):
            return [*expired_pkts, build_cast_failure(spell, flow), build_system_chat('飞仙层数未满50层', server_time=int(time.time()))]
        if now < self._passive_cds.get('feixian_stack_shayi', 0.0):
            return [build_cast_failure(spell, flow), build_system_chat('杀意·天外飞仙 冷却中', server_time=int(time.time()))]
        packets: list[bytes] = []
        self._try_dismount(packets)
        actor = self._actor()
        direction = float(req.get('caster_direction', 0.0) or 0.0)
        cd_ms = int(float(fx.get('cd_s', 60.0)) * 1000)
        packets.append(build_skill_cooldown(dict(id=spell, cd_id=spell, native_cd_ms=cd_ms), total_ms=cd_ms))
        if actor:
            packets.append(build_cast_visual_probe(spell, actor, flow, routine=0x101, caster_direction=direction))
        packets.extend(self._trigger_feixian_burst(fx, now, direction=direction))
        return packets

    def _step_feixian_bursts(self, now: float) -> list[bytes]:
        from native_buff_protocol import build_buff_remove
        from skill_behavior_protocol import with_behavior
        from skill_protocol import build_cast_visual_probe
        actor = self._actor()
        packets: list[bytes] = []
        keep = []
        for b in self._feixian_bursts:
            while b['remaining'] > 0 and now >= b['next_at']:
                packets.extend(self._damage_hostiles_aoe(
                    self._player_position(), max(b['radius_cm'], 500.0), b['tick_factor'],
                    skill_id=b['skill_id'], visual_skill_id=FEIXIAN_VISUAL_TICK_SKILL,
                ))
                b['remaining'] -= 1
                b['next_at'] += b['interval_s']
            if b['remaining'] <= 0:
                tier = int(b.get('tier', 0))
                if actor:
                    fin_pkt = build_cast_visual_probe(
                        FEIXIAN_VISUAL_FINISHER_SKILL, actor, self._next_serial() & 0xffff, routine=0x101,
                    )
                    packets.append(with_behavior(fin_pkt, FEIXIAN_FINISHER_BEH_BASE + tier))
                if b['finisher_factor'] > 0:
                    packets.extend(self._damage_hostiles_aoe(
                        self._player_position(), max(b['radius_cm'], 500.0), b['finisher_factor'],
                        skill_id=b['skill_id'], visual_skill_id=FEIXIAN_VISUAL_TICK_SKILL,
                    ))
                if actor and b.get('vfx_buff'):
                    packets.append(build_buff_remove(actor, b['vfx_buff'][0], b['vfx_buff'][1]))
                if actor and b.get('active_buff'):
                    packets.append(build_buff_remove(actor, b['active_buff'][0], b['active_buff'][1]))
            else:
                keep.append(b)
        self._feixian_bursts = keep
        return packets

    def poll(self) -> list[bytes]:
        if not self._has_active_work():
            return []
        from native_buff_protocol import build_buff_remove
        now = self.clock()
        actor = self._actor()
        packets: list[bytes] = []
        power_updates: dict[int, tuple[int, int]] = {}

        # 1) Expire active buffs (including 借命 & 天惩 cleanup)
        for bkey in list(self._active_buffs.keys()):
            b = self._active_buffs[bkey]
            if now < b['until']:
                continue
            self._active_buffs.pop(bkey, None)
            if b.get('buff_id'):
                packets.append(build_buff_remove(actor, b['buff_id'], b['serial']))
            if bkey == 'jieming':
                add_hp = int(b['params'].get('max_hp_add', 0))
                hp_cur, hp_max = power_updates.get(0, self._get_power(0))
                new_max = max(1, hp_max - add_hp)
                new_cur = max(1, min(new_max, hp_cur - add_hp)) if hp_cur > 0 else 0
                power_updates[0] = (new_cur, new_max)
            elif bkey == 'tiancheng':
                base_max = int(b['params'].get('base_xp_max', 1000))
                xp_cur, _ = power_updates.get(4, self._get_power(4))
                power_updates[4] = (min(xp_cur, base_max), base_max)

        # 2) Expire shield
        if self._shield is not None and now >= self._shield['until']:
            packets.append(build_buff_remove(actor, self._shield['buff_id'], self._shield['serial']))
            self._shield = None

        # 3) 调息 channel ticks
        if self._channel is not None and now >= self._channel['next_at']:
            ch = self._channel
            xp_cur, xp_max = power_updates.get(4, self._get_power(4))
            hp_cur, hp_max = power_updates.get(0, self._get_power(0))
            if ch['remaining'] <= 0 or xp_cur < ch['tick_xp_cost'] or hp_cur <= 0:
                self._channel = None
            else:
                xp_cur -= ch['tick_xp_cost']
                heal = self.scale_received_heal(ch['tick_heal'])
                hp_cur = min(hp_max, hp_cur + heal)
                power_updates[4] = (xp_cur, xp_max)
                power_updates[0] = (hp_cur, hp_max)
                ch['remaining'] -= 1
                ch['next_at'] += 1.0
                if ch['remaining'] <= 0:
                    self._channel = None

        # 4) HoTs (饮武 / 复苏 / 龟息)
        for hkey in list(self._hots.keys()):
            h = self._hots[hkey]
            if now < h['next_at']:
                continue
            hp_cur, hp_max = power_updates.get(0, self._get_power(0))
            if hp_cur <= 0 or h['remaining'] <= 0:
                self._hots.pop(hkey, None)
                continue
            heal = self.scale_received_heal(h['per_tick'])
            power_updates[0] = (min(hp_max, hp_cur + heal), hp_max)
            h['remaining'] -= 1
            h['next_at'] += 1.0
            if h['remaining'] <= 0:
                self._hots.pop(hkey, None)

        # 5) 僵滞 DoTs
        if self._dots:
            keep_dots = []
            for d in self._dots:
                if now >= d['next_at']:
                    packets.extend(self._damage_single_target(
                        d['target'], d['dmg'], world_mobs=d['world_mobs'], dungeon=d['dungeon'],
                    ))
                    d['remaining'] -= 1
                    d['next_at'] += 1.0
                if d['remaining'] > 0:
                    keep_dots.append(d)
            self._dots = keep_dots

        # 6) 安身 puppet detonations
        if self._puppets:
            keep_p = []
            for p in self._puppets:
                if now >= p['at']:
                    packets.extend(self._damage_hostiles_aoe(
                        p['pos'], p['radius_cm'], p['atk_factor'], skill_id=p['skill_id'],
                    ))
                else:
                    keep_p.append(p)
            self._puppets = keep_p

        # 7) 飞仙 AoE ticks & 60s stack/override expiry
        packets.extend(self._expire_feixian_if_due(now))
        if self._feixian_bursts:
            packets.extend(self._step_feixian_bursts(now))

        # 8) Clean expired target debuff markers
        if self._target_debuffs:
            self._target_debuffs = {k: v for k, v in self._target_debuffs.items() if now < v}

        if power_updates:
            packets.extend(self._commit_powers(power_updates))
        return packets
