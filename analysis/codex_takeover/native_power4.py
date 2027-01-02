"""Original XP/杀意 pool4, with an explicitly reconstructed online tick.

Original: power4/cache120+124, fight64 maximum/fight65 restore literal.
OFFLINE POLICY: interpret that literal once per continuous active second.
The original positive producer/tick unit remains unrecovered. No login refill,
offline elapsed time, per-hit grant, cast handling or custom-resource changes.
"""
import copy,math,re

POLICY='offline-active-second-xp-v1'
MAX_POLL_GAP=2.0
INDEX=4


def validated_pair(pair):
    if type(pair)not in(list,tuple) or len(pair)!=2:raise ValueError('Invalid XP4 current/maximum pair')
    current,maximum=pair
    if type(current)is not int or type(maximum)is not int or not 0<=current<=maximum<=0x7fffffff or maximum<1:
        raise ValueError('Invalid XP4 integer bounds')
    return current,maximum


def original_spec(profile):
    fight=profile.get('fight')if type(profile)is dict else None
    if type(fight)not in(list,tuple) or len(fight)<66:raise ValueError('Original XP4 fight64/65 required')
    maximum,restore=fight[64:66]
    if type(maximum)is not int or not 1<=maximum<=0x7fffffff or type(restore)is not int or not 0<=restore<=0x7fffffff:
        raise ValueError('Invalid original XP4 max/restore literal')
    return maximum,restore


def aligned_pair(profile,previous=None):
    maximum,_=original_spec(profile)
    current=0 if previous is None else validated_pair(previous)[0]
    return min(current,maximum),maximum


def inventory_powers(powers):
    """Original HP/MP unchanged; optional XP4 has its own strict pair validation."""
    result={i:powers[i]for i in(0,1)}
    if INDEX in powers:result[INDEX]=validated_pair(powers[INDEX])
    return result


def append_aligned(result,previous,profile):
    """Add/clamp4 after the existing HP/MP alignment; never scale its current.

    Legacy HP/MP-only callers can supply a partial profile without fight64/65.
    Preserve an existing validated4 in that case; do not fabricate a maximum.
    A full original profile with positive XP_MAX establishes missing current0.
    """
    result=dict(result);fight=profile.get('fight')
    if type(fight)in(list,tuple)and len(fight)>=66 and fight[64]!=0:
        result[INDEX]=aligned_pair(profile,previous.get(INDEX))
    elif INDEX in previous:
        result[INDEX]=validated_pair(previous[INDEX])
    return result


def _scope(value,actor):
    if value is None or value is False:return None
    if type(value)is not dict:return None
    rid=value.get('actor');scene=value.get('scene');mid=value.get('map_id');instance=value.get('instance',0)
    if type(rid)is not int or rid!=actor or type(mid)is not int or not 0<mid<2**31 or type(instance)is not int or not 0<=instance<2**64:
        return None
    if type(scene)is not str or re.fullmatch('[0-9a-f]{32}',scene)is None:return None
    return rid,mid,scene,instance


class Power4Ticker:
    """Single socket-owner-thread adapter; no threads/timers/HTTP/native calls.

    active_provider must return current {actor:int,scene:32hex,map_id:int,
    instance:int(optional)} only after a fresh native MainPlayer sample and
    loaded/living/not-loading checks. False/None/exception resets the baseline.
    The provider is mandatory for recovery: a stale bool True is never enough.
    """
    def __init__(self,store,effect,profile_provider,active_provider,emit=lambda *a,**k:None,*,clock=None):
        if not callable(profile_provider)or not callable(active_provider):raise ValueError('XP4 scoped providers required')
        if getattr(effect,'actor_id',None)!=store.actor:raise ValueError('XP4 Store/effect actor mismatch')
        self.store=store;self.effect=effect;self.profile_provider=profile_provider;self.active_provider=active_provider
        self.emit=emit;self.clock=clock or effect.clock;self.reset();self.initialize()

    def reset(self):
        self.last=None;self.credit=0.;self.key=None;self.spec=None

    def initialize(self):
        """One zero-current migration/maximum clamp; never a resource grant."""
        pair=aligned_pair(self.profile_provider(),self.store.state.powers.get(INDEX))
        if self.store.state.powers.get(INDEX)!=pair:
            proposed=copy.deepcopy(self.store.state);proposed.powers[INDEX]=pair
            self.store._commit(proposed)
        self.effect.powers[INDEX]=pair
        return pair

    def poll(self,*,action=None):
        if action is None:now=self.clock()
        else:
            from native_career_action_read import ActionRead
            if type(action)is not ActionRead or action.owner.c.active[1].power4 is not self:
                raise ValueError('XP4 restoration requires its original action owner')
            action.validate();now=action.at
        if type(now)not in(int,float)or not math.isfinite(now)or now<0:
            self.reset();raise ValueError('XP4 monotonic clock required')
        try:key=_scope(self.active_provider(),self.store.actor)
        except Exception:key=None
        if key is None or self.store.state.powers[0][0]<=0:
            self.reset();return []
        profile=self.profile_provider();spec=original_spec(profile)
        saved=self.store.state.powers.get(INDEX);pair=aligned_pair(profile,saved)
        if action is not None and saved!=pair:
            raise ValueError('Original XP4 profile maximum must be installed before an action tick')
        before=(self.last,self.key,self.credit,self.spec)
        seconds=0
        if self.last is None or self.key!=key or self.spec!=spec or now<self.last or now-self.last>MAX_POLL_GAP:
            self.credit=0.
        else:
            self.credit+=now-self.last
            seconds=int(self.credit+1e-9)
            self.credit=max(0.,self.credit-seconds)
        self.last=now;self.key=key;self.spec=spec
        current,maximum=pair
        # Full pools never bank time for a future cost. Preserve only the
        # fractional current active second; no whole seconds are retained.
        updated=min(maximum,current+seconds*spec[1])
        pair=(updated,maximum)
        if saved==pair:
            self.effect.powers[INDEX]=pair
            return []
        from native_item_effects import build_power_sync
        packet=build_power_sync(self.store.actor,{INDEX:pair})
        from native_purchase_store import resource_power_draft
        proposed=resource_power_draft(self.store,INDEX,pair)
        from native_resource_tick_receipt import commit as commit_tick
        try:commit_tick(self,proposed)
        except Exception:
            # Failed seconds are discarded, never banked for recovery after
            # disconnect/I/O retry. Durable/effect state remains untouched.
            if action is None:self.reset()
            else:self.last,self.key,self.credit,self.spec=before
            raise
        self.effect.powers[INDEX]=pair
        if action is not None:action.record_resource(self,self.store._resource_tick_receipts[-1])
        self.emit('offline_xp4_changed',actor=self.store.actor,policy=POLICY,before=saved,after=pair,
                  active_seconds=seconds,restore_literal=spec[1],original_tick_proven=False)
        return [packet]
