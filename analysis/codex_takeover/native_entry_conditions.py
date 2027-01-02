"""Pure source/layer-aware IsHaveBuff candidate, with explicit unknowns.

Saved client predicate1B1EAA0 proves per-record stack>=argument4, source
RID filtering, and membership of all five Category selector tokens through
the same original four fixed categories plus extra array. It also compares
record+A0*1000, but this module does not claim that field is the owned ledger's
expiry. Its optional owned-window substitution is an explicit offline policy.

No gameplay imports, default legacy-source inference, state mutation, packets,
timers, Store or process operations occur here. A tri-state result prevents
missing source/layer/category information from silently granting a branch.
"""
from __future__ import annotations

import copy
import math
import re

POLICY = 'source-bound-buff-membership-stack-source-candidate-v1'
OFFLINE_WINDOW_POLICY = 'offline-owned-until-window-v1'
CATEGORY_SELECTORS = frozenset(('Category', 'Category1', 'Category2', 'Category3', 'Category4'))
SOURCE_SELECTORS = frozenset(('All', 'Self', 'Other', 'EventSource'))


def _integer(value, label, lower=-(2**31), upper=2**31-1):
    if type(value) is int: result = value
    elif isinstance(value, str) and re.fullmatch(r'[+-]?\d+', value): result = int(value)
    else: raise ValueError('Invalid ' + label)
    if not lower <= result <= upper: raise ValueError('Invalid ' + label)
    return result


def _args(cell):
    if isinstance(cell, dict):
        if cell.get('operation_name') != 'IsHaveBuff': raise ValueError('IsHaveBuff cell required')
        return [a['value'] for a in cell['arguments']]
    if not isinstance(cell, (list, tuple)): raise ValueError('IsHaveBuff arguments required')
    return list(cell)


def _diagnostic(kind, **details):
    return dict(kind=kind, **details)


def _membership(row, selector, literal):
    if selector == 'ID':
        if type(row.get('id')) is not int or not 0 < row['id'] < 2**31:
            return None, _diagnostic('buff_identity_missing')
        return row['id'] == literal, None
    known = row.get('definition_captured') is True
    if selector == 'Group':
        if not known and row.get('group_verified') is not True:
            return None, _diagnostic('original_group_metadata_missing')
        if type(row.get('group')) is not int: return None, _diagnostic('original_group_metadata_missing')
        return row['group'] == literal, None
    if selector in CATEGORY_SELECTORS:
        if not known:
            return None, _diagnostic('original_category_metadata_missing')
        fixed = row.get('categories')
        if not isinstance(fixed, (list, tuple)) or any(type(c) is not int for c in fixed):
            return None, _diagnostic('original_category_metadata_missing')
        effective = row.get('effective_categories', fixed)
        if not isinstance(effective, (list, tuple)) or any(type(c) is not int for c in effective):
            return None, _diagnostic('invalid_effective_category_metadata')
        if literal in fixed: return True, None
        if row.get('extra_categories_captured') is True or row.get('categories_complete') is True:
            return literal in effective, None
        # Missing the original extra array cannot establish a negative match.
        return None, _diagnostic('original_extra_category_array_not_proved_complete')
    return None, _diagnostic('unsupported_original_selector', selector=selector)


def _source(row, selector, target, event_source):
    if selector == 'All': return True, None
    if selector not in SOURCE_SELECTORS:
        return None, _diagnostic('unsupported_original_source_selector', selector=selector)
    if type(row.get('source')) is not int or not 0 <= row['source'] < 2**64:
        return None, _diagnostic('buff_source_rid_missing')
    source = row['source']
    if selector == 'Self': return source == target, None
    if selector == 'Other': return source != target, None
    return source == event_source, None


def _tail(values, until, now, record_key, *, remaining_ms_policy, comparison_values):
    diagnostics = [_diagnostic('tenth_argument_not_consumed_by_saved_client_predicate',
        argument=values[9], native_server_meaning='not established')]
    if remaining_ms_policy == OFFLINE_WINDOW_POLICY:
        if values[7:] != ['>=', '0', 'True']:
            diagnostics.append(_diagnostic('offline_window_policy_only_covers_observed_ge_zero_true_suffix', arguments=values[7:]))
            return None, diagnostics
        # Already proved active below. Infinity is a known explicit scene lease,
        # not an assertion that native+A0 uses this representation.
        numeric = math.inf if math.isinf(until) else max(0, (until-now)*1000)
        diagnostics.append(_diagnostic('offline_owned_remaining_window_substitution',
            policy=OFFLINE_WINDOW_POLICY, value_ms=numeric if math.isfinite(numeric) else 'infinity',
            native_record_a0_mapping_proved=False))
        return numeric >= 0, diagnostics
    if remaining_ms_policy == 'explicit-saved-comparison-value':
        if comparison_values is None or record_key not in comparison_values:
            diagnostics.append(_diagnostic('explicit_comparison_value_missing', record_key=record_key))
            return None, diagnostics
        numeric = comparison_values[record_key]
        if type(numeric) is not int or not -(2**31) <= numeric < 2**31:
            raise ValueError('Explicit native comparison value must be signed int32')
        threshold = _integer(values[8], 'original numeric comparison threshold')
        compare = {'=': lambda a,b:a==b, '<':lambda a,b:a<b, '>':lambda a,b:a>b,
                   '<=':lambda a,b:a<=b, '>=':lambda a,b:a>=b}
        if values[7] not in compare:
            diagnostics.append(_diagnostic('unsupported_original_numeric_comparator', operator=values[7]))
            return None, diagnostics
        diagnostics.append(_diagnostic('explicit_comparison_value_supplied', record_key=record_key, numeric=numeric))
        return compare[values[7]](numeric, threshold), diagnostics
    if remaining_ms_policy is not None:
        raise ValueError('Unknown IsHaveBuff remaining comparison policy')
    diagnostics.append(_diagnostic('native_record_a0_numeric_comparison_unresolved',
        arguments=values[7:], saved_native='1B1EDB3..1B1EE1F: int(record+A0 *1000); zero flag substitutes INT_MAX'))
    return None, diagnostics


def evaluate(cell, state, context, *, event_source, now, remaining_ms_policy=None, comparison_values=None):
    """Return value True/False/None and diagnostics; never coerce unknown to true.

    ``buffs[actor]`` may be the current dictionary or a sequence of records.
    Records need id/until, verified group/categories for those selectors,
    explicit ``layers`` for a positive stack threshold, and explicit source
    RID for filtered sources. Layers are tested on each record, never summed.

    ``Self``/``Other`` mean the examined actor, not the casting event source.
    ``comparison_values`` keys are the returned ``actor:record-key`` tokens.
    The optional OFFLINE_WINDOW_POLICY deliberately substitutes owned until
    only for the actually observed >=0/True suffix and labels the difference.
    """
    values = _args(cell)
    if len(values) != 10 or values[3] != 'Stack' or values[5] != 'Source':
        return dict(policy=POLICY, value=None, membership_value=None, native_complete=False,
                    diagnostics=[_diagnostic('unsupported_original_IsHaveBuff_signature', arguments=values)], records=[])
    event_source = _integer(event_source, 'event source RID', 1, 2**64-1)
    if type(now) not in (int, float) or not math.isfinite(now): raise ValueError('Invalid IsHaveBuff clock')
    actors = {'EventSource': event_source, 'EventTarget': context.get('target'),
              'EventInteract': context.get('interaction_host')}
    target = actors.get(values[0])
    if type(target) is not int or not 0 < target < 2**64:
        return dict(policy=POLICY, value=None, membership_value=None, native_complete=False,
                    diagnostics=[_diagnostic('original_checked_actor_unavailable', actor_argument=values[0])], records=[])
    selector = values[1]; literal = _integer(values[2], 'original Buff selector literal', 0)
    minimum = _integer(values[4], 'original minimum Buff stack')
    rows = state.get('buffs', {}).get(str(target), {})
    if isinstance(rows, dict): entries = list(rows.items())
    elif isinstance(rows, (list, tuple)): entries = list(enumerate(rows))
    else: raise ValueError('Invalid owned Buff ledger container')
    outcomes = []; diagnostics = []
    for key, row in entries:
        if type(row) is not dict: raise ValueError('Invalid owned Buff record')
        token = str(target) + ':' + str(key)
        local_marker = row.get('native') is False
        until = row.get('until')
        if type(until) not in (int, float) or math.isnan(until):
            if local_marker: continue
            outcomes.append(dict(record_key=token, membership=None, value=None))
            diagnostics.append(_diagnostic('owned_buff_expiry_missing', record_key=token)); continue
        if until <= now: continue
        matched, reason = _membership(row, selector, literal)
        if matched is False: continue
        # Offline-only marker rows may lack a captured original definition.
        # Unknown group/category metadata must not poison an unrelated native
        # IsHaveBuff gate; only fully identified local rows participate.
        if matched is None and local_marker: continue
        layers = row.get('layers')
        if type(layers) is not int or not 0 <= layers <= 0xffff:
            stack = True if minimum <= 0 else None
            stack_reason = _diagnostic('buff_layer_count_missing', required_minimum=minimum)
        else: stack = layers >= minimum; stack_reason = None
        source, source_reason = _source(row, values[6], target, event_source)
        if stack is False or source is False: continue
        if local_marker and (stack is None or source is None): continue
        parts = (matched, stack, source)
        membership = True if all(part is True for part in parts) else None
        for item in (reason, stack_reason if stack is None else None, source_reason):
            if item: diagnostics.append(dict(item, record_key=token))
        if membership is True:
            value, extra = _tail(values, until, now, token,
                remaining_ms_policy=remaining_ms_policy, comparison_values=comparison_values)
            diagnostics.extend(dict(item, record_key=token) for item in extra)
            if local_marker and value is None: continue
        else: value = None
        outcomes.append(dict(record_key=token, id=row.get('id'), layers=layers,
                             source=row.get('source'), membership=membership, value=value))
    # Native predicate is existential over individual records, not a sum of
    # stacks across a group or across different Buff sources/instances.
    membership = True if any(r['membership'] is True for r in outcomes) else None if outcomes else False
    value = True if any(r['value'] is True for r in outcomes) else None if any(r['value'] is None for r in outcomes) else False
    return dict(policy=POLICY, value=value, membership_value=membership,
        native_complete=value is False and not diagnostics,
        decision_complete=value is not None, remaining_ms_policy=remaining_ms_policy,
        checked_actor=target, required_minimum_stack=minimum, source_selector=values[6],
        diagnostics=diagnostics, records=outcomes)


def qualify_legacy_entry_owned_row(row, actor, *, original_producer_verified=False):
    """Optional detached migration only with caller-proved old producer scope.

    Existing EntrySkills.add_buff emitted161 with source=self.actor and the
    current encoder's literal layer1. This does not qualify arbitrary legacy
    rows, external/native observations, other controllers or future producers.
    No missing source is ever silently treated as Other or Self by evaluate().
    """
    if original_producer_verified is not True:
        raise ValueError('Exact legacy EntrySkills.add_buff/native161 producer proof required')
    if type(row) is not dict: raise ValueError('Legacy owned Buff row required')
    actor = _integer(actor, 'legacy owned producer RID', 1, 2**64-1)
    out = copy.deepcopy(row)
    out.setdefault('source', actor); out.setdefault('layers', 1)
    out['source_layer_provenance'] = 'verified-legacy-EntrySkills.add_buff-native161-source-and-literal1'
    return out
