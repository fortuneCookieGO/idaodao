"""Detached ordinary-career PreCast proposals after selected Knack overlay.

This helper installs nothing and owns no cast, timer, packet dispatch or Store.
All conditions in one callback see the same copied pre-state/context/time.
Only the existing interpreter's explicitly supported ledger/resource effects
are proposed; original behavior and strike type remain an inseparable pair.
Unknown original operations are retained as unexecuted diagnostics.

Basic attacks and Common have dedicated PreCast owners and are excluded. The
caller prepares each accepted root/selected child once, merges returned costs
into its existing owned transaction, and installs proposed state only after
that transaction succeeds. Supplying ``prepared_keys`` prevents accidental
root-plus-identical-stage double preparation within that one plan.
"""
from __future__ import annotations

import copy
import math

POLICY = 'offline-ordinary-entry-source-bound-precast-v1'
STRIKE = {'ST_DEFAULT': 0, **{'ST_TYPE_' + str(i): i for i in range(1, 7)}}
SUPPORTED = frozenset(('ClearBuff', 'AddBuff', 'cost', 'ChangeSkillBehavior'))


def _values(operation):
    return [a['value'] for a in operation['arguments']]


def _reachable(controller, root, sid):
    """Captured current child/Logic cast edges, never an ID-family guess."""
    from native_zhenpai_recast import main as town_main
    if town_main(controller, root) and sid == controller.profile['_equipment_town']['id']:
        return sid in controller.rows
    meta = controller.data['entries'][root]
    pending = [root, *meta.get('stages', ())]
    if 'original_variant_root' in meta:pending.append(meta['original_variant_root'])
    seen = set()
    while pending:
        current = pending.pop()
        if current in seen: continue
        seen.add(current)
        if len(seen) > 4096: raise ValueError('Ordinary PreCast captured closure bound')
        if current not in controller.rows: continue
        from native_knack_semantics import overlay
        row = overlay(controller.profile, controller.row(current))
        pending.extend(row.get('subSkills', {}).get('values', ()))
        callbacks = ['LogicFunc']
        if town_main(controller, root):callbacks.append('PreCastFunc')
        for callback in callbacks:
            for frame in row.get('functions', {}).get(callback, {}).get('frames', ()):
                for operation in frame.get('operations', ()):
                    values = _values(operation)
                    if operation['operation_name'] == 'CastSkill' and len(values) > 2 and values[2].isdigit():
                        pending.append(int(values[2]))
    return sid in seen and sid in controller.rows


def _original_callback(controller, root, row):
    if type(root) is not int or root not in controller.entries or not controller.handles(root):
        raise ValueError('Ordinary PreCast requires an authorized current root')
    meta = controller.data['entries'][root]
    if meta.get('basic_attack'):
        raise ValueError('Basic PreCast belongs to the dedicated strict adapter')
    if root in getattr(controller, 'common_entries', ()):
        raise ValueError('Common PreCast belongs to its existing dedicated plan adapter')
    if type(row) is not dict or type(row.get('id')) is not int:
        raise ValueError('Ordinary PreCast requires a selected original row')
    sid = row['id']
    if sid != root and not _reachable(controller, root, sid):
        raise ValueError('Ordinary PreCast child is outside the captured root closure')
    # stage_row supplies selected scalar projection. Its fast path does not
    # always check closure, so the relationship is checked separately above.
    # Overlay is idempotent and validates actual
    # committed selected groups and original split-copy source bytes.
    original = controller.row(root) if sid == root else controller.stage_row(root, sid)
    from native_knack_semantics import overlay
    expected = overlay(controller.profile, original)
    from native_career_description_overrides import project_effective_row
    expected = project_effective_row(controller.profile, expected)
    callback = row.get('functions', {}).get('PreCastFunc', dict(null=True, frames=[]))
    if callback != expected.get('functions', {}).get('PreCastFunc', dict(null=True, frames=[])):
        raise ValueError('Ordinary PreCast callback differs from current original/selected overlay')
    return callback


def _validate(operation):
    name = operation['operation_name']; values = _values(operation)
    if name == 'ChangeSkillBehavior':
        if (len(values) != 2 or not values[0].isdigit()
                or not 0 < int(values[0]) < 0x80000000 or values[1] not in STRIKE):
            raise ValueError('Invalid original ordinary behavior/strike pair')
    elif name == 'ClearBuff':
        if (len(values) != 5 or values[2] not in ('EventSource', 'EventTarget')
                or values[3] not in ('ID', 'Group', 'Category', 'Category1', 'Category2', 'Category3', 'Category4')
                or not values[4].isdigit()):
            raise ValueError('Unsupported original ordinary ClearBuff operands')
    elif name == 'AddBuff':
        if (len(values) != 8 or values[0] != 'EventSource'
                or values[1] not in ('EventSource', 'EventTarget')
                or not values[2].isdigit() or not 0 < int(values[2]) < 0x80000000):
            raise ValueError('Unsupported original ordinary AddBuff operands')
        try: duration = float(values[3])
        except (TypeError, ValueError) as error: raise ValueError('Invalid original ordinary Buff lifetime') from error
        if not math.isfinite(duration): raise ValueError('Invalid original ordinary Buff lifetime')
    elif name == 'cost':
        if len(values) != 4 or values[0] != 'EventSource' or values[1] not in ('Add', 'MulUponUplimit'):
            raise ValueError('Unsupported original ordinary resource cost operands')
        try: amount = float(values[3])
        except (TypeError, ValueError) as error: raise ValueError('Invalid original ordinary resource cost') from error
        if not math.isfinite(amount): raise ValueError('Invalid original ordinary resource cost')


def prepare(controller, root, row, state, context, *, serial=None, prepared_keys=()):
    """Return a detached proposal; never mutate caller/controller/state/context.

    Result keys: ``state``, ``context``, ``packets``, ``costs``, ``stage``
    (override/strike_type), ``serial_before/serial_after``, ``prepared_keys``
    and unexecuted ``diagnostics``. The caller may reserve serial_after in its
    plan-local serial chain; no resources are deducted by returning this value.
    A failed condition with unavailable semantics is explicit and marked
    incomplete rather than claimed restored. The owner decides whether its
    separate exact adapter covers that diagnostic or rejects the branch.
    """
    callback = _original_callback(controller, root, row)
    key = (root, row['id'])
    keys = [tuple(value) for value in prepared_keys]
    if key in keys:
        raise ValueError('Ordinary PreCast callback already prepared in this entry plan')
    if serial is None: serial = controller.serial
    if type(serial) is not int or not 0 <= serial <= 0xffffffff:
        raise ValueError('Invalid ordinary proposed Buff serial')
    now = controller.clock()
    if type(now) not in (int, float) or not math.isfinite(now):
        raise ValueError('Invalid ordinary PreCast clock')
    clone = copy.copy(controller)
    clone.clock = lambda: now
    clone.serial = serial
    from native_career_state_patch import clone_plain
    before = clone_plain(state); before_context = clone_plain(context)
    proposed = clone_plain(state); proposed_context = clone_plain(context)
    active = []; diagnostics = []; complete = True; stage = {}
    for number, frame in enumerate(callback.get('frames', ())):
        provenance = clone_plain(frame.get('_knack_source'))
        try:
            enabled = clone.condition(frame.get('conditions', ()), before, before_context)
        except ValueError as error:
            if not str(error).startswith(('Unimplemented original condition ', 'Unknown original resource atom ')):
                raise
            complete = False
            diagnostics.append(dict(kind='unimplemented_original_condition', executed=False,
                frame=frame.get('index', number), source=provenance, reason=str(error), original=clone_plain(frame)))
            continue
        if not enabled: continue
        for operation in frame.get('operations', ()):
            name = operation['operation_name']
            if root == row['id'] == 16106001 and provenance is None and name == 'ModifyEventSkill':
                prop, mode, milliseconds, *options = _values(operation)
                if (prop, mode, options) != ('ReadingTime', 'Replace', ['None', '0']):
                    raise ValueError('飞燕基础起手读条原操作已变化')
                stage.update(delay=int(milliseconds), open_routine=3)
                continue
            if name not in SUPPORTED:
                complete = False
                diagnostics.append(dict(kind='unsupported_original_operation', executed=False,
                    frame=frame.get('index', number), source=provenance, operation=name,
                    arguments=_values(operation), original=clone_plain(operation)))
                continue
            _validate(operation)
            active.append(clone_plain(operation))
    pairs = [(int(_values(op)[0]), STRIKE[_values(op)[1]]) for op in active
             if op['operation_name'] == 'ChangeSkillBehavior']
    if len(set(pairs)) > 1:
        raise ValueError('Original mutually active ordinary behavior/strike overrides')
    non_beh = [op for op in active if op['operation_name'] != 'ChangeSkillBehavior']
    packets = []
    if non_beh:
        selected = dict(row, functions=dict(row['functions'], PreCastFunc=dict(null=False, frames=[dict(conditions=[], operations=non_beh)])))
        casts, costs = clone.operations(selected, 'PreCastFunc', proposed, proposed_context, packets)
        if casts: raise ValueError('Ordinary PreCast must not introduce a new child cast')
    else:
        costs = {}
    if clone.serial < serial:
        raise ValueError('Ordinary proposed Buff serial exhausted')
    if pairs:
        stage.update(override=pairs[0][0], strike_type=pairs[0][1])
    return dict(policy=POLICY, root=root, skill_id=row['id'], callback='PreCastFunc',
        state=proposed, context=proposed_context, packets=packets, costs=costs, stage=stage,
        serial_before=serial, serial_after=clone.serial, callback_key=key,
        prepared_keys=[*keys, key], diagnostics=diagnostics, complete=complete,
        active_operations=[dict(operation=op['operation_name'], arguments=_values(op), original=clone_plain(op)) for op in active])
