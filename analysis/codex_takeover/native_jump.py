"""Observed shared jump casts use native client movement prediction.

Rejecting these with17D interrupts the native jump preprocessor and clears its
already built ascending path. Only the two captured, resource-audited IDs are
shared; this does not authorize other careers or invent a server trajectory.
"""
from functools import lru_cache
import json,math
from pathlib import Path

JUMP_IDS=frozenset((1101091,1105013))
# The client target union is an opaque one-byte selector. Observed live jump
# casts use 0x33, 0x34 and 0x39; keep one audited set for request projection
# and later phase preflights so an accepted Entry cannot fail with 0x17d.
TARGET_RAW=frozenset(('33','34','39'))
SOURCE=Path(__file__).resolve().parent/'static/movement/jump_skills.json'

@lru_cache(maxsize=1)
def jump_rows():
    doc=json.loads(SOURCE.read_text(encoding='utf-8'));rows=doc['rows']
    if doc.get('schema_version')!=1 or {r['id'] for r in rows}!=JUMP_IDS:raise ValueError('jump resource audit mismatch')
    expected={1101091:11023,1105013:0}
    for row in rows:
        if (row['words'][0]!=row['id'] or row['group_at8']!=row['id'] or row['byte_at28']!=1 or
            row['behaviorID']!=expected[row['id']] or (row['words'][15]>>16)&255):
            raise ValueError('jump resource layout changed')
    return tuple(rows)

def validate_jump(request,inner,actor):
    if int.from_bytes(inner[16:24],'big')!=actor:raise ValueError('jump belongs to another actor')
    if request['sequence_id']!=0 or request['target_type']!=0 or request['target_raw'] not in TARGET_RAW or request['selected_target_id'] or request['interact_positions']:
        raise ValueError('unverified native jump request variant')
    if not math.isfinite(request['caster_direction']):raise ValueError('nonfinite jump direction')
