"""Pure proposals for description-bound career effects, never a game owner.

Each career writes only its own namespaced, scene-local ledger. Contexts must
come from the existing authenticated combat owner. The owner validates the
proposal, commits HP/MP/XP once, then installs its namespace and effects.
No listener, native call, timer thread, file I/O or automatic skill learning.
"""
from dataclasses import dataclass
from functools import lru_cache
import copy
import hashlib
import json
import marshal
import math
import os
import pickle

NAMESPACE='career_semantics'
POLICY='description-bound-career-transaction-v1'
_NS_BLOB_CACHE={}
_PROFILE_FP_HASH_CACHE={}


def _blob(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)


def copy_transient_state(state):
    """Detach in-memory Entry state."""
    from native_career_state_patch import clone_plain
    return clone_plain(state)


@lru_cache(maxsize=32)
def _namespace_blob(snapshot):
    return _blob(marshal.loads(snapshot))


def namespace_blob(namespace):
    # The same ledger is checked several times between hit events. Key the
    # canonical JSON by its current contents so in-place edits are visible.
    from native_career_state_patch import _rs_hash_py_graph
    if _rs_hash_py_graph is not None:
        key=_rs_hash_py_graph(namespace)
        cached=_NS_BLOB_CACHE.get(key)
        if cached is not None:return cached
        blob=_blob(namespace)
        if len(_NS_BLOB_CACHE)>=64:_NS_BLOB_CACHE.clear()
        _NS_BLOB_CACHE[key]=blob
        return blob
    return _namespace_blob(marshal.dumps(namespace,2))


def _number(value,label):
    if type(value)not in(int,float)or not math.isfinite(value):raise ValueError('Invalid mechanic '+label)
    return value


def _pair(value):
    if type(value)not in(tuple,list)or len(value)!=2 or any(type(v)is not int for v in value):
        raise ValueError('Invalid mechanic resource pair')
    if not 0<=value[0]<=value[1]<2**31:raise ValueError('Invalid mechanic resource bounds')
    return tuple(value)


@lru_cache(maxsize=32)
def _profile_digest(snapshot):
    return hashlib.sha256(_blob(marshal.loads(snapshot)).encode('utf8')).hexdigest()


def profile_fingerprint(profile):
    fields={k:profile.get(k)for k in('id','level','skills','skill_entries','deco_ids','_knack_deco_groups',
        'primary','fight','powers','_longzhu_effects','_fusion','_shenbing_active','_description_semantics_enabled')}
    if '_manor_imprint_selection' in profile:
        fields['_manor_imprint_selection']=profile['_manor_imprint_selection']
    # Snapshot the selected values on every validation so in-place changes
    # cannot reuse the earlier canonical digest.
    from native_career_state_patch import _rs_hash_py_graph
    if _rs_hash_py_graph is not None:
        key=_rs_hash_py_graph(fields)
        cached=_PROFILE_FP_HASH_CACHE.get(key)
        if cached is not None:return cached
        digest=hashlib.sha256(_blob(fields).encode('utf8')).hexdigest()
        if len(_PROFILE_FP_HASH_CACHE)>=64:_PROFILE_FP_HASH_CACHE.clear()
        _PROFILE_FP_HASH_CACHE[key]=digest
        return digest
    return _profile_digest(marshal.dumps(fields,2))


def selected_knack(profile,gid):
    if gid not in profile.get('_knack_deco_groups',()):return False
    from native_knack_effects import expand_groups
    if not set(expand_groups([gid]))<=set(profile.get('deco_ids',())):
        raise ValueError('Uncommitted mechanic Knack')
    return True


@dataclass(frozen=True)
class MechanicPlan:
    career:int
    scope:tuple
    event_key:str
    before_namespace:str
    after_namespace:str
    profile_sha256:str
    expected_powers:tuple
    changes:tuple
    actions_blob:str
    modifiers_blob:str
    handled:tuple
    duplicate:bool=False
    policy:str=POLICY

    def power_changes(self):return {i:(cur,maximum)for i,cur,maximum in self.changes}
    @property
    def actions(self):return json.loads(self.actions_blob)
    @property
    def modifiers(self):return json.loads(self.modifiers_blob)
    def validate(self,profile,state,context):
        if tuple(context.get('scope',()))!=self.scope:raise ValueError('Mechanic scope changed')
        if profile_fingerprint(profile)!=self.profile_sha256:raise ValueError('Mechanic profile changed')
        if namespace_blob(state.get(NAMESPACE,{}))!=self.before_namespace:raise ValueError('Mechanic ledger changed')
        for i,current,maximum in self.expected_powers:
            if _pair(context['powers'].get(i))!=(current,maximum):raise ValueError('Mechanic resource changed')
        return True
    def install(self,state):
        if namespace_blob(state.get(NAMESPACE,{}))!=self.before_namespace:raise ValueError('Mechanic installation stale')
        out=copy_transient_state({key:None if key==NAMESPACE else value for key,value in state.items()})
        out[NAMESPACE]=json.loads(self.after_namespace)
        return out


class Draft:
    """Local mutable builder; finish returns a detached immutable proposal.

    Career modules implement evaluate(event,profile,state,context)->plan.
    Required context: scope(actor,map,scene,instance), powers, now, root,
    flow,generation,ordinal. Target facts are optional and never inferred.
    """
    def __init__(self,event,profile,state,context):
        if type(event)is not str or not event:raise ValueError('Mechanic event required')
        # Event facts are read-only. The draft owns its state and resource changes below.
        self.profile=profile;self.context=dict(context)
        self.scope=tuple(context.get('scope',()))
        if len(self.scope)!=4 or type(self.scope[0])is not int:raise ValueError('Mechanic owned scope required')
        self.actor=self.scope[0];self.now=_number(context.get('now'),'clock')
        self.root=context.get('root');self.event=event
        self.before=namespace_blob(state.get(NAMESPACE,{}));self.data=json.loads(self.before)
        self.own=self.data.setdefault(str(profile['id']),dict(statuses={},once=[],counters={}))
        self.original={i:_pair(v)for i,v in context.get('powers',{}).items()}
        self.powers=dict(self.original);self.actions=[];self.modifiers={};self.handled=set()
        parts=(event,self.root,context.get('flow',0),context.get('generation',0),
               context.get('ordinal',0),context.get('target',0),context.get('event_id',''))
        self.key=_blob(parts);self.duplicate=self.key in self.own['once']
        for tag,value in list(self.own['statuses'].items()):
            if self.now>=value['until']:del self.own['statuses'][tag]

    def selected(self,gid):
        return selected_knack(self.profile,gid)

    def once(self,key):
        token='once:'+str(key)
        if token in self.own['once']:return False
        _limit=96 if __import__('os').environ.get('TD_FAST_MOVEMENT')=='1' else 512
        self.own['once'].append(token);self.own['once']=self.own['once'][-_limit:]
        return True

    def status(self,tag):
        value=self.own['statuses'].get(tag)
        return copy_transient_state(value)if value and self.now<value['until']else None

    def set_status(self,tag,seconds,**values):
        seconds=_number(seconds,'duration')
        if not 0<seconds<=86400:raise ValueError('Mechanic duration outside bounds')
        self.own['statuses'][tag]=dict(values,until=self.now+seconds,source=self.root)
        self.handled.add(tag)

    def remove_status(self,tag):
        return self.own['statuses'].pop(tag,None)

    def pair(self,index):
        if index not in self.powers:raise ValueError('Owned mechanic pool unavailable '+str(index))
        return self.powers[index]

    def change(self,index,delta,*,nonlethal=False):
        delta=_number(delta,'resource delta');current,maximum=self.pair(index)
        if index==0 and current==0:return 0
        if index==0 and delta>0:
            from native_dungeon_healing import from_context
            delta=from_context(self.context,int(delta))
        after=max(1 if nonlethal and index==0 else 0,min(maximum,current+int(delta)))
        self.powers[index]=(after,maximum);return after-current

    def spend(self,index,amount,*,nonlethal=False):
        amount=_number(amount,'resource cost')
        if amount<0:raise ValueError('Negative mechanic cost')
        if self.pair(index)[0]<math.ceil(amount):raise ValueError('Insufficient mechanic resource '+str(index))
        return self.change(index,-math.ceil(amount),nonlethal=nonlethal)

    def change_percent(self,index,percent,*,nonlethal=False):
        percent=_number(percent,'resource percentage')
        amount=math.floor(self.pair(index)[1]*abs(percent)/100)
        return self.change(index,amount if percent>=0 else-amount,nonlethal=nonlethal)

    def heal(self,percent):return self.change_percent(0,percent)

    def action(self,kind,**values):
        if type(kind)is not str or not kind:raise ValueError('Mechanic action required')
        source=values.pop('source_root',self.root)
        action=dict(values,kind=kind,source_root=source)
        _blob(action);self.actions.append(action)

    def modify(self,field,value,*,operation='add'):
        value=_number(value,'event modifier')
        if operation not in('add','multiply','replace'):raise ValueError('Mechanic modifier operation')
        previous=self.modifiers.get(field,1 if operation=='multiply'else 0)
        self.modifiers[field]=previous+value if operation=='add'else previous*value if operation=='multiply'else value

    def cooldown(self,skill,*,delta_ms=None,reset=False):
        if type(skill)is not int or skill not in self.profile.get('skills',()):
            raise ValueError('Mechanic cooldown requires a learned root')
        source=self.root if self.root in self.profile.get('skills',())else skill
        if reset:self.action('cooldown',skill=skill,reset=True,source_root=source,trigger_root=self.root)
        else:
            value=_number(delta_ms,'cooldown milliseconds')
            self.action('cooldown',skill=skill,delta_ms=int(value),source_root=source,trigger_root=self.root)

    def finish(self):
        if self.duplicate:
            after=self.before;changes=();actions=[];modifiers={}
        else:
            _limit=96 if __import__('os').environ.get('TD_FAST_MOVEMENT')=='1' else 512
            self.own['once']=(self.own['once']+[self.key])[-_limit:]
            after=namespace_blob(self.data)
            changes=tuple((i,*v)for i,v in sorted(self.powers.items())if v!=self.original[i])
            actions=self.actions;modifiers=self.modifiers
        return MechanicPlan(self.profile['id'],self.scope,self.key,self.before,after,
                            profile_fingerprint(self.profile),tuple((i,*v)for i,v in sorted(self.original.items())),
                            changes,_blob(actions),_blob(modifiers),tuple(sorted(self.handled)),self.duplicate)
