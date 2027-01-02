"""Unimported, explicitly local Tianxiang125105 layer quotes for next release.

This is a narrow offline candidate, not an interpretation of AddBuff argument4
or DelBuffLayer argument1. Buff125105 is locally bound to Jianxiang because
eight exact attack CostExtra callbacks consume it; its definition and producer
callbacks were not captured. Original text supplies2 uses/12s or selected5
uses/+23%. The latter's missing duration explicitly uses existing5000ms policy.

Quotes are immutable snapshots. No ledger, resource, process, Store, packet
encoder or controller is modified here. An owner must preflight its actual
effect/commit, apply the quoted state only after durable success, and separately
prove the original native layer-update wire before claiming client UI parity.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass
import hashlib
import math

BUFF = 125105
POLICY = 'offline-tianxiang-jianxiang125105-scoped-layers-v1'
WUQU_GROUP = 12109001
ATTACK_PAIRS = frozenset(((12104001,12104001),(12107001,12107001),
    (12108001,12108001),(12112001,12112101),(12112001,12112201),
    (12112001,12112301),(12114001,12114001),(12400001,12400001)))
KINDS = frozenset(('tianxiang_heal_success','tianxiang_umbrella_wuqu','tianxiang_attack_cost'))
CAP = 5
RECEIPTS_MAX = 256


class LayerRejected(ValueError): pass


def _freeze(value):
    if type(value) is dict:
        return ('dict',tuple((_freeze(k),_freeze(v))for k,v in sorted(value.items(),key=lambda kv:(type(kv[0]).__name__,repr(kv[0])))))
    if type(value) is list:return ('list',tuple(_freeze(v)for v in value))
    if type(value) is tuple:return ('tuple',tuple(_freeze(v)for v in value))
    if value is None or type(value) in (str,int,bool):return ('scalar',value)
    if type(value) is float and not math.isnan(value):return ('scalar',value)
    raise LayerRejected('Unsupported or NaN transient snapshot value')


def _thaw(value):
    kind,payload=value
    if kind=='dict':return {_thaw(k):_thaw(v)for k,v in payload}
    if kind=='list':return [_thaw(v)for v in payload]
    if kind=='tuple':return tuple(_thaw(v)for v in payload)
    if kind=='scalar':return payload
    raise LayerRejected('Invalid immutable layer snapshot')


def _fingerprint(state):return hashlib.sha256(repr(_freeze(state)).encode('utf8')).hexdigest()


def _uint(value,maximum,label,*,positive=False):
    if type(value) is not int or not (1 if positive else 0)<=value<=maximum:
        raise LayerRejected('Invalid '+label)
    return value


@dataclass(frozen=True)
class LayerEffect:
    action:str
    buff_id:int
    source:int
    instance:int
    previous_instance:int
    old_layers:int
    new_layers:int
    until:float
    lifetime_policy:str


@dataclass(frozen=True)
class LayerQuote:
    policy:str
    expected_version:int
    before_fingerprint:str
    _state:tuple
    effects:tuple
    event_key:tuple
    duplicate:bool
    damage_bonus_percent:int
    original_server_layer_algorithm_recovered:bool=False

    @property
    def state(self):return _thaw(self._state)


def _metadata(row,actor):
    if type(row) is not dict or row.get('id')!=BUFF:
        raise LayerRejected('Exact125105 row required')
    if type(row.get('source')) is not int or row['source']!=actor:
        raise LayerRejected('Active125105 source missing or different;never merge or overwrite')
    layers=_uint(row.get('layers'),CAP,'owned125105 layers',positive=True)
    serial=_uint(row.get('serial'),0xffffffff,'owned125105 instance',positive=True)
    if 'instance'in row and row['instance']!=serial:raise LayerRejected('Conflicting125105 instance metadata')
    until=row.get('until')
    if type(until)not in(int,float)or not math.isfinite(until):
        raise LayerRejected('Owned125105 finite lifetime required')
    return layers,serial,float(until)


def _authorize(profile,event,state,now):
    if profile.get('id')!=7:raise LayerRejected('125105 local candidate is Tianxiang only')
    kind=event.get('kind');root=event.get('root');skill=event.get('skill')
    if kind not in KINDS:raise LayerRejected('Unregistered local stack event;other Buffs retain their existing refresh rule')
    if root not in profile.get('skills',()):raise LayerRejected('Current learned root required')
    if event.get('success')is not True:raise LayerRejected('Owning accepted effect proposal required')
    if kind in('tianxiang_heal_success','tianxiang_umbrella_wuqu'):
        stance=state.get('buffs',{}).get(str(event['actor']),{}).get('121180')
        if stance is not None:
            until=stance.get('until')if type(stance)is dict else None
            if type(until)not in(int,float)or math.isnan(until):raise LayerRejected('Healing stance metadata missing')
            if until>now:raise LayerRejected('Owned healing stance marker contradicts non-healing reward')
    if kind=='tianxiang_heal_success':
        if root!=12101001 or skill!=12101001:raise LayerRejected('Exact Sushou root effect required')
        if event.get('healing_stance')is not False:raise LayerRejected('Jianxiang requires proved non-healing stance')
        if type(event.get('healed_amount'))is not int or event['healed_amount']<=0:
            raise LayerRejected('Positive actual healing result required,not a cast animation')
        return 2,12000,'original-current-description-2uses-12seconds'
    if kind=='tianxiang_umbrella_wuqu':
        if root!=12109001 or skill!=12109001:raise LayerRejected('Exact umbrella-shield root required')
        if event.get('healing_stance')is not False:raise LayerRejected('Selected umbrella Wuqu requires proved non-healing stance')
        if WUQU_GROUP not in profile.get('_knack_deco_groups',())or WUQU_GROUP not in profile.get('deco_ids',()):
            raise LayerRejected('Actual committed umbrella Wuqu selection required')
        return 5,5000,'offline-existing-missing-lifetime-fallback5000ms;not-in-original-description'
    if (root,skill)not in ATTACK_PAIRS:raise LayerRejected('No captured125105 DelBuffLayer callback for this accepted root/stage')
    return None,None,'consume-one-per-accepted-original-cost-callback-local-rule'


def plan(profile,state,event,*,now,new_instance=None):
    """Create immutable layer proposal from an already owned accepted effect.

    Event fields: kind/actor/root/skill/flow/cast_serial/scope/success, plus
    actual heal amount and a proved healing_stance flag for reward events.
    cast_serial is the owner's monotonic cast identity,not a client flow ID.
    The namespace deduplicates the whole accepted cast,not individual damage
    ticks. All grants are SET2/SET5,not additive. A refreshed grant reserves a
    new supplied instance; consumption preserves existing source/instance/TTL.
    """
    if type(state)is not dict or type(event)is not dict:raise LayerRejected('Owned state/event dictionaries required')
    if type(now)not in(int,float)or not math.isfinite(now):raise LayerRejected('Finite owner clock required')
    actor=_uint(event.get('actor'),2**64-1,'actor',positive=True)
    if event.get('buff_id',BUFF)!=BUFF:raise LayerRejected('Unregistered Buff ID for local layer candidate')
    root=_uint(event.get('root'),2**31-1,'root',positive=True)
    flow=_uint(event.get('flow'),0xffff,'flow')
    cast=_uint(event.get('cast_serial'),2**63-1,'owner cast serial',positive=True)
    scope=event.get('scope')
    if not isinstance(scope,(tuple,list))or len(scope)!=4 or scope[0]!=actor:
        raise LayerRejected('Exact current actor/map/scene/instance scope required')
    scope=tuple(scope);_freeze(scope)
    version=_uint(state.get('version'),2**63-1,'proposed ledger version')
    grant,lifetime,life_policy=_authorize(profile,event,state,now)
    original_fingerprint=_fingerprint(state)
    proposed=copy.deepcopy(state)
    receipt=proposed.setdefault('_skill_buff_layers',dict(schema=1,scope=scope,high_water=0,receipts=[]))
    if receipt.get('schema')!=1 or tuple(receipt.get('scope',()))!=scope:
        raise LayerRejected('Layer scope changed;owner must clear its previous transient scene state')
    if type(receipt.get('receipts'))is not list or type(receipt.get('high_water'))is not int:
        raise LayerRejected('Invalid owner layer receipt metadata')
    key=(cast,root,flow,BUFF)
    seen=[tuple(item)for item in receipt['receipts']]
    if key in seen:
        return LayerQuote(POLICY,version,original_fingerprint,_freeze(state),(),key,True,0)
    if cast<=receipt['high_water']:
        raise LayerRejected('Stale or conflicting owner cast serial')
    buffs=proposed.setdefault('buffs',{}).setdefault(str(actor),{})
    if type(buffs)is not dict:raise LayerRejected('Current Entry Buff dictionary required')
    old=buffs.get(str(BUFF));active=None
    if old is not None:
        until=old.get('until')if type(old)is dict else None
        if type(until)not in(int,float)or not math.isfinite(until):raise LayerRejected('125105 expiry metadata missing')
        if until>now:
            layers,serial,until=_metadata(old,actor);active=(layers,serial,until)
    effects=[];damage=0
    if grant is not None:
        instance=_uint(new_instance,0xffffffff,'new local reward instance',positive=True)
        if active and instance==active[1]:raise LayerRejected('Refreshed grant requires newly reserved instance')
        row=copy.deepcopy(old)if active else dict(id=BUFF,group=BUFF,group_verified=True,
            categories=[],effective_categories=[],definition_captured=False,extra_categories_captured=False,native=False)
        row.update(source=actor,layers=grant,serial=instance,until=float(now+lifetime/1000),
            local_layer_policy=POLICY,layers_cap=CAP,lifetime_policy=life_policy,
            categories_complete=True,
            local_buff_binding='Jianxiang125105-candidate;original-producer-definition-not-captured')
        if 'instance'in row:row['instance']=instance
        buffs[str(BUFF)]=row
        effects.append(LayerEffect('replace'if active else'add',BUFF,actor,instance,active[1]if active else 0,
            active[0]if active else 0,grant,row['until'],life_policy))
    elif active:
        layers,instance,until=active;remaining=layers-1;damage=23
        if remaining:
            buffs[str(BUFF)]['layers']=remaining
            effects.append(LayerEffect('layer_update',BUFF,actor,instance,instance,layers,remaining,until,life_policy))
        else:
            del buffs[str(BUFF)]
            effects.append(LayerEffect('remove',BUFF,actor,instance,instance,layers,0,until,life_policy))
    # Even a cost with no active stack gets a receipt. Retrying that old cast
    # after a later grant must not consume the newly granted reward.
    receipt['high_water']=cast;receipt['receipts']=[list(k)for k in [*seen,key][-RECEIPTS_MAX:]]
    return LayerQuote(POLICY,version,original_fingerprint,_freeze(proposed),tuple(effects),key,False,damage)


def materialize(current_state,quote):
    """Revalidate detached precondition;owner installs only after its IO succeeds."""
    if type(quote)is not LayerQuote:raise LayerRejected('Actual immutable LayerQuote required')
    if current_state.get('version')!=quote.expected_version or _fingerprint(current_state)!=quote.before_fingerprint:
        raise LayerRejected('Owner state changed since layer preflight')
    return quote.state


def deferred_yihua_charge_spec():
    """Audit proposal only. This function never accepts a charge or alters state."""
    return dict(buff_id=20003032,career=9,root=20001001,charge_stage=20001401,damage_stage=20001501,
        original_max_layers=11,enabled=False,requires='fresh owned actual charge elapsed proof;input count is not proof',
        proposed_window_ms=3000,proposed_window_source='existing offline combo window,not original charge timing',
        proposed_formula='min(11,1+floor(clamp(elapsed_ms,0,3000)*11/3000))',
        original_step_time_recovered=False,original_consumption_time_recovered=False,
        not_equivalent_to='10-layer Mingyu internal-force resource described by Huasha Yinian')
