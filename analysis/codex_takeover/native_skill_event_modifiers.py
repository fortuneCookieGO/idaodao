"""Unwired candidate: immutable selected PreCast event arithmetic.

Only the 16 retained Knack ModifyEventSkill statements are eligible. Conditions
for one actual root/phase see one detached pre-callback state/context/time.
This module has no Store/process/packet/timer/replay mutation. The existing
phase owner must quote, CAS/commit, then publish/mark its receipt exactly once.

Local policies are explicit: baseline critical chance keeps the existing .8
cap; selected CritRatio ADD is applied after that cap and clips at1. ReadingTime
REPLACE is the original integer milliseconds, like current Common. ONLY exact
Wudu physical19003200 TotalDamage/Mul/1 uses x(1+1)=2, corroborated by both
original tips saying '对霸体敌人造成双倍伤害'. This is not global native Mul.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass
import math
from typing import Optional

POLICY = 'offline-selected-precast-event-modifiers-v1'


@dataclass(frozen=True)
class Identity:
    actor: int
    target: int
    root: int
    skill: int
    scope: tuple
    flow: int
    generation: int
    phase: str


@dataclass(frozen=True)
class Operand:
    row_id: int
    group_id: int
    frame: int
    operation: int
    property: str
    mode: str
    value: str
    arguments: tuple
    flags: tuple

    @property
    def key(self):
        # Same physical callback inherited by root+child is one event operand.
        return self.row_id, 68, self.frame, self.operation


@dataclass(frozen=True)
class Diagnostic:
    kind: str
    row_id: int
    frame: int
    operation: int
    reason: str


@dataclass(frozen=True)
class EventModifiers:
    identity: Identity
    crit_add: float = 0.
    reading_ms: Optional[int] = None
    damage_factor: float = 1.
    operands: tuple = ()
    diagnostics: tuple = ()
    policy: str = POLICY

    @property
    def complete(self):
        """Complete for these event operands only, not the entire skill."""
        return not self.diagnostics


def _number(value, name, *, maximum=2**31 - 1):
    try:
        out = float(value)
    except (ValueError, TypeError) as error:
        raise ValueError('invalid event ' + name) from error
    if type(value) is bool or not math.isfinite(out) or not 0 <= out <= maximum:
        raise ValueError('invalid event ' + name)
    return out


def _row(controller, sid):
    if sid in getattr(controller, 'rows', {}):
        return controller.row(sid)
    row = next((r for r in controller.profile['resources']['rows'] if r['id'] == sid), None)
    if row is None:
        raise ValueError('event original skill row unavailable')
    return copy.deepcopy(row)


def _reachable(controller, root, child):
    from native_changsheng_fusion import proxy_member
    if proxy_member(controller,root,child):return True
    if (root,child)==(17104001,17104404):
        from native_wudu_description_source import feique_pojun
        if feique_pojun(controller.profile):return True
    pending = [root]
    from native_zhenwu_shouzhong_swords import DAFA, ROOT as SWORDS, LEAVES as SWORD_LEAVES
    if root==DAFA and child in SWORD_LEAVES and SWORDS in controller.rows:
        pending.append(SWORDS)
    seen = set()
    while pending:
        sid = pending.pop()
        if sid in seen:
            continue
        seen.add(sid)
        if len(seen) > 4096:
            raise ValueError('event original skill closure bound')
        if sid == child:
            return True
        try:
            row = _row(controller, sid)
        except ValueError:
            continue
        pending.extend(row.get('subSkills', {}).get('values', ()))
        # The existing normal damage/visual owner accepts this exact captured
        # career-profile branch even when that resource's subSkills is empty.
        # Reuse only that same current mapping, not all script permissions.
        branch = controller.profile.get('branches', {}).get(sid)
        if type(branch) is int and 0 < branch < 2**31:
            pending.append(branch)
        for frame in row.get('functions', {}).get('LogicFunc', {}).get('frames', ()):
            for op in frame.get('operations', ()):
                values = [a['value'] for a in op.get('arguments', ())]
                if (op['operation_name'] == 'CastSkill' and len(values) > 2
                    and op['arguments'][2].get('flag') == 0 and values[2].isdigit()):
                    pending.append(int(values[2]))
    return False


def _frames(controller, row):
    """Authenticate each selected source frame against retained original AST."""
    from native_knack_semantics import resources, selected
    selected_rows = {d['id']: (d, tail) for d, tail in selected(controller.profile, row)}
    for frame in row.get('functions', {}).get('PreCastFunc', {}).get('frames', ()):
        source = frame.get('_knack_source')
        if not source:
            # Unselected/base callbacks remain owned by their existing paths.
            continue
        did = source.get('row_id')
        if (did not in selected_rows or source.get('field') != 68
            or source.get('group_id') != selected_rows[did][0]['group_id']):
            raise ValueError('event callback is outside current committed selection')
        definition, tail = selected_rows[did]
        if 68 not in definition['fields']:
            raise ValueError('event source does not declare PreCast')
        original = next((f for f in tail['functions']['PreCastFunc']['frames']
                         if f['index'] == source.get('frame_index')), None)
        if (original is None or frame.get('conditions', ()) != original['conditions']
            or frame.get('operations', ()) != original['operations']):
            raise ValueError('event callback differs from retained original operands')
        if any(op['operation_name'] == 'ModifyEventSkill' for op in original['operations']):
            yield definition, original


def prepare(controller, root, skill, state, context, *, flow, generation, phase):
    """Prepare only this actual authorized phase, never all declared children.

    Caller supplies the appropriate pre-callback snapshot for the actual phase.
    Root and child expressions both see that same snapshot; no loop accumulates
    modifiers across sibling phases. Re-preparing/re-quoting is deterministic
    and consumes nothing. Receipt replay prevention stays with the phase owner.
    """
    if root not in controller.profile.get('skills', ()):
        raise ValueError('event modifiers require learned original root')
    if type(skill) is not int or not _reachable(controller, root, skill):
        raise ValueError('event phase is outside original root closure')
    if (type(flow) is not int or not 0 <= flow <= 0xffff
        or type(generation) is not int or generation < 0
        or type(phase) is not str or not 1 <= len(phase) <= 256):
        raise ValueError('invalid event phase identity')
    scope = context.get('scope')
    if not isinstance(scope, tuple) or len(scope) != 4 or scope[0] != controller.actor:
        raise ValueError('event owned scope mismatch')
    if any(type(v) not in (int, str) for v in scope):
        raise ValueError('event scope must contain immutable original identities')
    target = context.get('target') or 0
    if type(target) is not int or not 0 <= target < 2**64:
        raise ValueError('invalid event target')
    now = controller.clock()
    if type(now) not in (int, float) or not math.isfinite(now):
        raise ValueError('invalid event clock')
    clone = copy.copy(controller)
    clone.clock = lambda: now
    operands = []
    diagnostics = []
    seen = set()
    crit = 0.
    reading = None
    factor = 1.
    rows = [_row(controller, root)]
    if skill != root:
        rows.append(_row(controller, skill))
    frames = [(definition, frame) for row in rows for definition, frame in _frames(controller, row)]
    if frames:
        from native_career_state_patch import clone_plain
        before, before_context = clone_plain(state), clone_plain(context)
    else:
        before = before_context = None
    for definition, frame in frames:
        if True:
            did = definition['id']
            try:
                active = clone.condition(frame['conditions'], before, before_context)
            except ValueError as error:
                diagnostics.append(Diagnostic('unimplemented_condition', did, frame['index'], -1, str(error)))
                continue
            if not active:
                continue
            for index, operation in enumerate(frame['operations']):
                if operation['operation_name'] != 'ModifyEventSkill':
                    continue
                arguments = tuple(a['value'] for a in operation['arguments'])
                flags = tuple(a['flag'] for a in operation['arguments'])
                key = did, 68, frame['index'], index
                if key in seen:
                    continue
                seen.add(key)
                if len(arguments) != 5 or arguments[3:] != ('None', '0'):
                    diagnostics.append(Diagnostic('unimplemented_operands', did, frame['index'], index, repr(arguments)))
                    continue
                prop, mode, literal = arguments[:3]
                operand = Operand(did, definition['group_id'], frame['index'], index,
                                  prop, mode, literal, arguments, flags)
                try:
                    value = _number(literal, prop)
                except ValueError as error:
                    diagnostics.append(Diagnostic('invalid_operand', did, frame['index'], index, str(error)))
                    continue
                if prop == 'CritRatio' and mode == 'Add' and value <= 1:
                    crit += value
                elif prop == 'ReadingTime' and mode == 'Replace' and value <= 20000 and int(value) == value:
                    if reading is not None and reading != int(value):
                        diagnostics.append(Diagnostic('conflicting_reading_time', did, frame['index'], index, literal))
                        continue
                    reading = int(value)
                elif (prop == 'TotalDamage' and mode == 'Mul' and literal == '1'
                      and did == 19003200 and controller.profile['id'] == 5):
                    # This one local interpretation is explicitly corroborated
                    # by both exact current original tips, not guessed globally.
                    from native_knack_semantics import resources
                    tips = resources()['tails'][str(did)]['tips']
                    if '狂蜂追命对霸体敌人造成双倍伤害' not in tips:
                        raise ValueError('original Wudu double-damage corroboration changed')
                    factor *= 1 + value
                else:
                    diagnostics.append(Diagnostic('unimplemented_event_property', did, frame['index'], index, prop + '/' + mode + '/' + literal))
                    continue
                operands.append(operand)
    return EventModifiers(Identity(controller.actor, target, root, skill, tuple(scope), flow,
                                   generation, phase), crit, reading, factor,
                          tuple(operands), tuple(diagnostics))


def require_complete(modifiers):
    if type(modifiers) is not EventModifiers or modifiers.policy != POLICY:
        raise ValueError('invalid event modifier object')
    if not modifiers.complete:
        raise ValueError('event modifier conditions/operands remain unimplemented')
    return modifiers


def critical_chance(baseline, modifiers=None):
    """Called AFTER the unchanged .8 baseline clamp, before its actual roll."""
    value = _number(baseline, 'baseline critical chance', maximum=1)
    if modifiers is None:
        return value
    require_complete(modifiers)
    return min(1., max(0., value + modifiers.crit_add))


def damage_amount(amount, modifiers=None):
    """One pre-integer amount adjustment before HP/dingli caps, never HP×factor."""
    value = _number(amount, 'unrounded damage amount', maximum=1e30)
    if modifiers is None:
        return value
    require_complete(modifiers)
    out = value * modifiers.damage_factor
    if not math.isfinite(out) or out > 1e30:
        raise ValueError('event damage amount overflow')
    return out


def stage_timing(stage, modifiers):
    """Detached current-Common-compatible ReadingTime assignment."""
    require_complete(modifiers)
    out = copy.deepcopy(stage)
    if modifiers.reading_ms is not None:
        out['delay'] = modifiers.reading_ms
        out['open_routine'] = 3 if modifiers.reading_ms else 0x101
    return out


def validate_quote(modifiers, skill_id, caster, target, *, leaf_ids):
    """A modifier cannot cross actor/target/phase or aggregate sibling hits."""
    if modifiers is None:
        return
    require_complete(modifiers)
    identity = modifiers.identity
    if (caster.actor_id != identity.actor or target.actor_id != identity.target
        or skill_id not in (identity.root, identity.skill)):
        raise ValueError('event quote actor/target/skill identity changed')
    if len(tuple(leaf_ids)) != 1:
        raise ValueError('event modifiers require one actual resolved damage phase')


def validate_binding(modifiers, *, actor, target, root, skill, scope, flow, generation, phase):
    """Caller checks its live issued-phase token before invoking pure quote."""
    require_complete(modifiers)
    expected = Identity(actor, target, root, skill, tuple(scope), flow, generation, phase)
    if modifiers.identity != expected:
        raise ValueError('event issued-phase/flow/generation/scope binding changed')
    return modifiers


def summary(modifiers):
    """Detached audit data; no claim that an uncommitted quote was applied."""
    if modifiers is None:
        return None
    from dataclasses import asdict
    out = asdict(modifiers)
    out.update(complete=modifiers.complete, original_server_formula=False,
               status='pure-event-proposal-not-a-commit',
               local_policies=('baseline-critical-cap.8-plus-selected-ADD-cap1',
                               'original-integer-ReadingTime-ms',
                               'only-Wudu19003200-Mul1-interpreted-as-double'))
    return out


def preview_normal(skills, spell, flow, target=0, *, phase, generation=0):
    """Narrow normal-route PreCast preview, with no new cast permissions.

    Called after existing learned/request validation and before publishing the
    accepted open/reading phase. Stores no result. Damage authority must bind
    the immutable result to its actual resolved phase and current receipt.
    No selected event cells means no authority snapshot or behavioral change.
    """
    profile = getattr(skills, 'profile', None)
    if profile is None:
        return None
    row = next((r for r in profile.get('resources', {}).get('rows', ()) if r.get('id') == spell), None)
    if row is None or not any(f.get('_knack_source') and any(o['operation_name'] == 'ModifyEventSkill'
        for o in f.get('operations', ())) for f in row.get('functions', {}).get('PreCastFunc', {}).get('frames', ())):
        return None
    controller = getattr(skills, 'entry_skills', None)
    if (spell not in profile.get('skills', ()) or spell not in getattr(skills, 'spells', ())
        or controller is None or controller.profile is not profile
        or controller.actor != getattr(skills, 'actor', None) or not callable(controller.authority)):
        raise ValueError('normal event preview requires current learned socket owner')
    context = controller.authority('snapshot', dict(spell=spell, flow=flow, target=target, observe_only=True))
    return prepare(controller, spell, spell, controller.fresh_state(context['scope']), context,
                   flow=flow, generation=generation, phase=phase)
