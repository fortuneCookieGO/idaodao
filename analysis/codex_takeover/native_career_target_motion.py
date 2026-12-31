"""Grounded registered-NPC displacement on the original BC_MOVE7 owner path.

No caster event31, NPC spawn replacement, input, independent Store writer or
saved-position edit. Terrain is read through the existing four-point ticket
protocol. Only a successful caller Store allows NPC Move/Stop and ephemeral
motion installation. Native knockback animation/arrival is NOT established.
"""
from dataclasses import dataclass,replace,asdict,field
from collections import OrderedDict
import copy,hashlib,math,os,pickle,struct
from native_career_state_patch import make,apply,_freeze,clone_plain as _clone_plain
from native_purchase_store import copy_store_draft
from native_career_mechanic_state import profile_fingerprint
from native_career_target_registry import Target,bind,selected,within,validate as validate_target,point
from native_career_motion_owner import Authority,_authority
from native_entry_motion import sample as player_sample,MAX_STEP,MAX_DRIFT,QUERY_SECONDS,COMMIT_SECONDS
from native_dungeon_packets import _npc_ground_path,build_npc_stop
from native_longshou_party import SharedNpcTarget
from native_player_combat_skills import GUIXUAN
from native_career_action_read import now as action_now, active as active_action
from npc_terrain import TerrainBridge

_SEAL=object();POLICY='offline-owned-npc-target-ground-motion-v1'
MAX_TARGETS=32;MAX_JOBS=4;PULL_FRONT_CM=150;KNOCKBACK_CM=300
_MOVED_PATH='target_moved_since_ground_query'
class TargetMotionRejected(ValueError):pass

def target_identity(target):
 return target.member if type(target)is SharedNpcTarget else target.node

def _fast_target_answer(authority, ticket, points, target, sample):
 """Under TD_FAST_MOVEMENT=1, synthesize grounded 4-point height for NPC knockback/pull/gather
 across all 14 careers when target is on the same layer within 250cm vertical delta."""
 if os.environ.get('TD_FAST_MOVEMENT') != '1':
  return None
 if target.physical[3] != sample['position'][3] or abs(float(target.physical[2]) - float(sample['physical_position'][2])) > 250:
  return None
 z = float(target.physical[2])
 twz = int(target.wire[2])
 if not 0 <= twz <= 0xffffff:
  return None
 zf = sample.get('z_factor')
 if type(zf) is not int or zf not in (1, 2) or math.trunc(z / zf) != twz:
  zf = next((cand for cand in (2, 1) if math.trunc(z / cand) == twz), None)
 if zf is None:
  return None
 return dict(
  scene=authority.scope[2], request_id=ticket,
  actor=str(authority.scope[0]), map_id=authority.scope[1],
  points=[
   dict(key=q['key'], x=q['x'], y=q['y'], layer=q['layer'], ok=True,
        physical_z=z, wire_z=twz, z_factor=zf)
   for q in points
  ],
 )


def _hash(v):return hashlib.sha256(repr(_freeze(v)).encode()).hexdigest()
def _snapshot_hash(v):return hashlib.sha256(pickle.dumps(v,protocol=5)).hexdigest()
def _number(v,label,lo=-2**31,hi=2**31-1):
 if type(v)not in(int,float)or not math.isfinite(v)or not lo<=v<=hi:raise TargetMotionRejected('Invalid target motion '+label)
 return v
@dataclass(frozen=True)
class EffectAuthority:
 seal:object
 owner:object
 controller:object
 scope:tuple
 root:int
 flow:int
 generation:int
 ordinal:int
 direction:object
 source:object
 source_payload:str
 actions:tuple
 allowed_targets:tuple
 resisted_targets:tuple
 before_generation:int
 expires:float
 signature:str
 kind:str='effect'
 packet:bytes=b''
 phase:object=None
 def __deepcopy__(self,memo):return self

def _effect_signature(a):
 return _snapshot_hash(dict(owner=id(a.owner),controller=id(a.controller),scope=a.scope,root=a.root,flow=a.flow,
  generation=a.generation,ordinal=a.ordinal,direction=a.direction,source_token=id(a.source.token),
  source_payload=a.source_payload,actions=a.actions,
  targets=[dict(actor=t.actor,node=id(target_identity(t)),generation=t.generation,before=t.before)for t in a.allowed_targets],
  resisted=a.resisted_targets,before_generation=a.before_generation,expires=a.expires))

def authorize_effect(owner,controller,source,actions,context):
 """Use the REAL sealed ActionOwner for incoming/tick-derived displacement.

 No fake Cast/DEFAULT15F is created. Direct deferred requests must exactly
 match that sealed source; applied knockbacks require its actual new control
 patch/target set. Source effects must install after Store before motion.
 """
 import native_career_action_owner as action_owner
 if type(source)is not action_owner.ActionsProposal or source.owner is not owner or source.controller is not controller:
  raise TargetMotionRejected('Actual sealed ActionOwner source required for NPC effect motion')
 action_owner.validate(source,cooldowns=owner.cooldowns)
 if source.scope!=tuple(context.get('scope',()))or point(context['position'])!=source.position:raise TargetMotionRejected('Effect motion scope/pose differs from original ActionOwner')
 if type(actions)not in(list,tuple)or not actions:raise TargetMotionRejected('Exact source effect actions required')
 s=_pose(owner,source.scope);origin=point((*s['physical_position'],s['position'][3]))
 if origin!=source.position:raise TargetMotionRejected('Effect source no longer has its actual native pose')
 selected_actions=[];targets={};resisted=set();expires=action_now(controller)+COMMIT_SECONDS
 metadata={'reason','executed','unexecuted_reason'}
 deferred=source.unexecuted_deferred
 for action in actions:
  if type(action)is not dict or _operation(action)is None:continue
  root=action.get('source_root')
  if type(root)is not int or root not in controller.profile.get('skills',()):raise TargetMotionRejected('Effect displacement requires its exact learned source root')
  actual=_action_targets(source.registry,action,origin,context)
  if any(type(t)is SharedNpcTarget for t in actual):
   from native_zhenwu_fusion import ROOTS as FUSION_ROOTS
   shared_gather=root in (GUIXUAN,*FUSION_ROOTS) and _operation(action)=='gather' and 'shared_target_hp'in context
   if not shared_gather and not(_operation(action)=='push'and _shaolin_hear_knockback(controller,root,action)):
    raise TargetMotionRejected('Shared NPC motion requires its staged damage quote or original Shaolin Hear control')
  if any({k:v for k,v in row.items()if k not in metadata or k in action}==action for row in deferred):
   source_targets={t.actor:t for t in source.targets}
   for target in actual:
    old=source_targets.get(target.actor)
    if old is not None:
     if target_identity(target)is not target_identity(old)or target.generation!=old.generation or target.before!=old.before:raise TargetMotionRejected('Original deferred target snapshot differs')
    else:
     generation=context.get('target_generation_map',{}).get(target.actor)
     if generation is None and context.get('target')==target.actor:generation=context.get('target_generation')
     if generation!=target.generation:raise TargetMotionRejected('Deferred target movement lacks actual source spawn generation')
  else:
   if action.get('kind')not in('control','control_request','control_area')or action.get('control')not in('knockback','push'):
    raise TargetMotionRejected('Displacement absent from the sealed original effect source')
   from native_zhenwu_mechanics import WUJI_POJUN_KNOCKBACK_CM
   pojun=_wuji_pojun_knockback(controller,root,action,context)
   distance=WUJI_POJUN_KNOCKBACK_CM if pojun else KNOCKBACK_CM
   if action.get('distance_cm',KNOCKBACK_CM)!=distance:raise TargetMotionRejected('Applied control displacement differs from its selected LOCAL rule')
   controls=source.primitive.state.get('status',{}).get('career_controls',{})
   changed={p.target.actor:p.target for p in source.primitive.targets}
   rejected={(a.get('target'),a.get('source_root'))for a in source.primitive.applied if a.get('kind')=='control_resisted'}
   for target in actual:
    if(target.actor,root)in rejected:resisted.add(target.actor);continue
    lease=controls.get(str(target.actor));snapshot=changed.get(target.actor)
    if(not lease or snapshot is None or lease.get('source')!=root or lease.get('control')!=action['control']
       or tuple(lease.get('scope',()))!=source.scope or lease.get('generation')!=target.generation
       or action_now(controller)>=lease['until']or target_identity(target)is not target_identity(snapshot)
       or target.before!=snapshot.before):
     raise TargetMotionRejected('Actual same-event NPC knockback control/target proof unavailable')
    expires=min(expires,lease['until'])
  for target in actual:targets[target.actor]=target
  selected_actions.append(copy.deepcopy(action))
 if not selected_actions:raise TargetMotionRejected('No original effect displacement actions')
 flow=context.get('flow');ordinal=context.get('ordinal',0)
 if type(flow)is not int or not 0<=flow<65536 or type(ordinal)is not int or ordinal<0:raise TargetMotionRejected('Actual incoming/effect flow identity required')
 a=EffectAuthority(_SEAL,owner,controller,source.scope,selected_actions[0]['source_root'],flow,controller.generation,ordinal,
  s.get('original_native_facing_radians'),source,source.payload_sha256,tuple(selected_actions),tuple(targets.values()),tuple(sorted(resisted)),controller.generation,expires,'')
 return replace(a,signature=_effect_signature(a))

def _source_authority(authority,*,after_store=False):
 if type(authority)is EffectAuthority:
  import native_career_action_owner as action_owner
  a=authority;e=a.controller
  if(a.seal is not _SEAL or _effect_signature(a)!=a.signature or type(a.source)is not action_owner.ActionsProposal
     or a.source_payload!=a.source.payload_sha256 or action_owner._fingerprint(a.source)!=a.source_payload):
   raise TargetMotionRejected('Sealed original effect-motion authority changed')
  if(e is not a.owner.c.active[0].entry_skills or e.profile is not a.owner.c.profile or e.actor!=a.owner.mall.actor
     or e.generation!=a.generation or action_owner._profile_stamp(e.profile)!=a.source.profile_sha256):
   raise TargetMotionRejected('Original effect-motion role/profile/generation changed')
  if action_now(e)>=a.expires:raise TargetMotionRejected('Original effect-control displacement window expired')
  if after_store:
   if a.source.token not in getattr(e,'_career_action_installed',{}):raise TargetMotionRejected('Original ActionOwner must install before NPC effect motion')
  else:
   try:action_owner.validate(a.source,cooldowns=a.owner.cooldowns)
   except ValueError as error:raise TargetMotionRejected(str(error))from error
  return e
 try:
  result=_authority(authority,after_store=after_store)
  if authority.kind=='phase':
   cast=authority.owner.casts.get((authority.root,authority.flow))
   direction=(cast or{}).get('request',{}).get('caster_direction')
   if direction!=authority.direction:raise ValueError('Original decoded cast-facing float changed')
  elif authority.cast_plan.get('direction')!=authority.direction:raise ValueError('Original detached cast direction changed')
  return result
 except ValueError as error:raise TargetMotionRejected(str(error))from error

def _store(s):return asdict(s)

def _store_includes_motion(p,store):
 after=p.after_store_state
 if _snapshot_hash(store)==_snapshot_hash(after):return True
 # Composed actions may add their own writes. All motion HP and receipts
 # must still match the parts of the original draft that this action owns.
 current=_store(store)
 return apply(current,make(_store(p.job.before_store),_store(after)))==current
def _pose(owner,scope,*,allow_missing=False):
 s=player_sample(owner,scope,allow_missing=allow_missing)
 if s is None:return None
 from native_facing_fact import project
 facing=project(dict(scope=scope),s)
 out=dict(position=point(s['position']),physical_position=tuple(s['physical_position']),z_factor=s.get('z_factor'))
 for key in('original_native_facing','original_native_facing_radians','original_native_facing_origin'):
  if key in facing:out[key]=facing[key]
 return out
def _powers(owner):
 p=copy.deepcopy(owner.c.active[1].bag.effect_handler.powers);p.update(owner.store.state.powers);return p

def _native_speed(target):
 source=target.before.get('row',target.before);attrs=source.get('original_definition',{}).get('attributes',{})
 speed=attrs.get('nBattleSpeed',300)
 if type(speed)is str:
  try:speed=int(speed)
  except ValueError as error:raise TargetMotionRejected('Original NPC battle speed literal invalid')from error
 _number(speed,'original NPC nBattleSpeed',0,2**31-1)
 return max(100,min(900,int(speed))) # Same existing Dungeon NPC chase policy.

def _operation(action):
 k=action.get('kind');control=action.get('control')
 if k=='pull_target':return 'pull'
 if k in('knockback','push'):return 'push'
 if k=='target_displacement_request'and action.get('mode')=='pull_to_player':return 'pull'
 if k=='target_displacement_request'and action.get('mode')=='pull_to_effect_center':return 'gather'
 if k=='umbrella_gather_request':return 'umbrella_gather'
 if k=='target_displacement_request'and action.get('mode')=='pull_to_wanxiang_center':return 'wanxiang_gather'
 if k in('control','control_request','control_area')and control in('knockback','push'):return 'push'
 return None

def _wuji_pojun_knockback(controller,root,action,context):
 from native_career_mechanic_state import selected_knack
 return(controller.profile['id']==0 and root==18114001 and action.get('feature')=='wuji.pojun_knockback'
  and context.get('target_is_player')is False and selected_knack(controller.profile,18114300))

def _shaolin_hear_knockback(controller,root,action):
 return(controller.profile['id']==6 and root==11010000 and action.get('kind')=='control_area'
  and action.get('control')=='knockback' and action.get('radius_cm')==400
  and action.get('distance_cm')==300 and action.get('seconds')==2
  and action.get('direction')=='away_from_caster')

def _action_targets(registry,action,origin,context):
 target=action.get('target',context.get('target'))
 if action.get('kind')=='control_area'and action.get('target')is None:target='nearby'
 if target in('nearby','area'):
  radius=_number(action.get('radius_cm'),'explicit actual target area',0,10000)
  return within(registry,origin,radius)
 if target in('hit','selected','EventTarget'):target=context.get('target')
 return(selected(registry,target),)

@dataclass(frozen=True)
class PathRequest:
 target:object
 action:dict
 operation:str
 points:tuple
 ticket:object
 direction:float|None
 speed:int
 policy:str
 reason:str=''
@dataclass(frozen=True)
class GroundJob:
 seal:object
 authority:object
 registry:object
 state:dict
 before_state:object
 before_scope:object
 before_store:object
 before_store_object:object
 store_base:object
 world_base:object
 original_world:object
 before_powers:dict
 begin:dict
 requests:tuple
 context:dict
 terrain:object
 deadline:float
 commit_deadline:float
 epoch:int
 signature:str
 receipt_owner:str='standalone_motion'
 token:object=field(default_factory=object)
 geometry_inputs:tuple=()
 def __deepcopy__(self,memo):return self
@dataclass(frozen=True)
class TargetPath:
 target:object
 action:dict
 wire_path:tuple
 physical_path:tuple
 expected_hp:tuple
 direction:float|None
 speed:int
 duration:float
 reason:str=''
@dataclass(frozen=True)
class MotionProposal:
 seal:object
 token:object
 job:GroundJob
 state_base:dict
 state:dict
 after_store_state:object
 paths:tuple
 packets:tuple
 receipt:str
 payload_sha256:str
 def __deepcopy__(self,memo):return self

def _job_hash(j):
 a=j.authority
 return _snapshot_hash(dict(scope=a.scope,root=a.root,flow=a.flow,generation=a.generation,ordinal=a.ordinal,
  original_packet=a.packet.hex(),effect_token=id(a.source.token)if type(a)is EffectAuthority else None,effect_source=a.source_payload if type(a)is EffectAuthority else None,state=j.state,before_state=j.before_state,before_scope=j.before_scope,
  before_store=j.before_store,store_identity=id(j.before_store_object),store_base=j.store_base,
  world=j.world_base,original_world=j.original_world,powers=j.before_powers,begin=j.begin,context=j.context,
  registry=dict(owner=id(j.registry.owner),controller=id(j.registry.controller),scope=j.registry.scope,private=j.registry.private,services=sorted(j.registry.service_ids)),
  receipt_owner=j.receipt_owner,job_token=id(j.token),terrain=id(j.terrain),epoch=j.epoch,deadline=j.deadline,commit_deadline=j.commit_deadline,
  geometry_inputs=j.geometry_inputs,
  requests=[dict(actor=r.target.actor,generation=r.target.generation,node=id(target_identity(r.target)),before=r.target.before,
   action=r.action,operation=r.operation,points=r.points,ticket=r.ticket,direction=r.direction,speed=r.speed,policy=r.policy,reason=r.reason)for r in j.requests]))
def _payload(p):
 return _snapshot_hash(dict(job=p.job.signature,state_base=p.state_base,state=p.state,store=p.after_store_state,
  paths=[dict(actor=r.target.actor,generation=r.target.generation,wire=r.wire_path,physical=r.physical_path,
   action=r.action,hp=r.expected_hp,direction=r.direction,speed=r.speed,duration=r.duration,reason=r.reason)for r in p.paths],
  packets=[v.hex()for v in p.packets],receipt=p.receipt))

def _expected_hp(job,target):
 if type(target)is SharedNpcTarget:
  pair=job.context.get('shared_target_hp',{}).get(target.actor,target.before['hp'])
 elif job.registry.private:
  ctx=job.store_base.travel.get('instance')
  if not ctx or(ctx['id'],ctx['map_id'])!=(job.authority.scope[3],job.authority.scope[1]):raise TargetMotionRejected('Target motion original staged instance changed')
  pair=ctx['hp'].get(str(target.actor))
 else:
  row=job.world_base['mobs'].get(target.actor,job.world_base['mobs'].get(str(target.actor)))
  if not row or row.get('generation')!=target.generation:raise TargetMotionRejected('Staged world target lifetime unavailable')
  if point(row['physical_position'])!=target.physical or point(row['wire_position'])!=target.wire:raise TargetMotionRejected('Staged target motion already has another position writer')
  pair=row.get('hp')
 if pair is None:
  if target.before['hp'][0]!=target.before['hp'][1]:raise TargetMotionRejected('Missing nonfull private NPC HP persistence')
  pair=target.before['hp']
 if(type(pair)not in(list,tuple)or len(pair)!=2 or any(type(v)is not int for v in pair)
    or not 0<=pair[0]<=pair[1]<2**31 or pair[1]!=target.before['hp'][1]):raise TargetMotionRejected('Original staged NPC HP CAS unavailable')
 return tuple(pair)

def _geometry_inputs(job):
 begin=job.begin
 return (tuple(begin['physical_position']),tuple(begin['position']),
         'original_native_facing_radians' in begin,begin.get('original_native_facing_radians'),
         tuple(_expected_hp(job,r.target)for r in job.requests))

def _guixuan_gather(job):
 return job.authority.root==GUIXUAN and all(request.operation=='gather' for request in job.requests)

def _partial_guixuan_gather(job):
 return (len(job.requests)>1 and _guixuan_gather(job)
         and all(type(request.target)is Target for request in job.requests))

def _same_walk_step(node,before,now):
 """目标仍在自身已提交的原行走段上（或该段已自然走完）。"""
 step=before.get('step')if type(before)is dict else None
 if type(step)is not dict or type(node)is not dict:return False
 current=node.get('step')
 if current is not None:return current==step
 end_at=step.get('end_at')
 return type(end_at)in(int,float)and now>=end_at

def _own_walk_progress(node,before):
 """目标姿态只是自身原行走路径上的推进，未被其他持有者改动。

 原行走插值随动作边界时间前进；同一结算写入的中间位也落在这段原路径上。
 归玄聚怪以报价位置和原地形为准，不因此取消。
 """
 step=before.get('step')if type(before)is dict else None
 if type(step)is not dict or type(node)is not dict or 'physical'not in node or 'wire'not in node:return False
 current=node.get('step')
 if current is not None and current!=step:return False
 start=step.get('start');end=step.get('end')
 if type(start)not in(tuple,list)or type(end)not in(tuple,list):return False
 if any(type(v)not in(int,float)for v in (*start[:3],*end[:3])):return False
 delta=tuple(end[i]-start[i]for i in range(3));length2=sum(v*v for v in delta)
 if length2<=0:return False
 p=point(node['physical']);fraction=sum((p[i]-start[i])*delta[i]for i in range(3))/length2
 if not -1e-9<=fraction<=1+1e-9:return False
 fraction=max(0.,min(1.,fraction))
 if any(abs(p[i]-(start[i]+delta[i]*fraction))>1e-6 for i in range(3)):return False
 u=step.get('wire_start',before.get('wire'));v=step.get('wire_end')
 if type(u)in(tuple,list)and type(v)in(tuple,list)and len(u)>=3 and len(v)>=3:
  w=point(node['wire'])
  if any(abs(w[i]-(u[i]+(v[i]-u[i])*fraction))>1 for i in range(3)):return False
 return True

def ground_points(origin,delta,serial,target):
 return tuple(dict(key=f'career-npc:{serial}:{target}:{i}',x=round(origin[0]+delta[0]*i/3),
  y=round(origin[1]+delta[1]*i/3),layer=origin[3])for i in range(4))

def _cancel_ground_requests(job,*,retained=()):
 tickets=[r.ticket for r in job.requests if r.ticket is not None and r.ticket not in retained]
 if isinstance(job.terrain,TerrainBridge):
  job.terrain.cancel_heights(tickets)
 else:
  for ticket in tickets:job.terrain.cancel_height(ticket)


class TargetMotionOwner:
 def __init__(self,owner,controller):
  self.owner=owner;self.controller=controller;self.jobs={};self.answers={};self.active={};self.installed=OrderedDict();self.revoked=OrderedDict();self.effect_settled=OrderedDict();self.epoch=0
 def begin(self,authority,actions,state,context,*,registry=None,receipt_owner='standalone_motion',_geometry=None):
  """Read-only terrain begin; context drafts belong to the existing owner.

  store_draft/world_draft may include its already quoted primary HP and other
  effects. They are retained and validated,never calculated in this module.
  """
  _source_authority(authority)
  if receipt_owner not in('standalone_motion','actual_action_owner')or receipt_owner=='actual_action_owner'and type(authority)is not EffectAuthority:raise TargetMotionRejected('Actual sealed ActionOwner required for shared receipt mode')
  if _geometry is not None:self._geometry_source(_geometry,authority)
  if authority.owner is not self.owner or authority.controller is not self.controller:raise TargetMotionRejected('Actual target-motion authority owner differs')
  if tuple(context.get('scope',()))!=authority.scope:raise TargetMotionRejected('Target-motion source scope differs')
  s=_pose(self.owner,authority.scope);origin=point((*s['physical_position'],s['position'][3]))
  if point(context['position'])!=origin:raise TargetMotionRejected('Fresh native player pose changed before target motion')
  registry=registry or bind(self.owner,self.controller,context)
  if registry.owner is not self.owner or registry.controller is not self.controller or registry.scope!=authority.scope:raise TargetMotionRejected('Target motion registry owner differs')
  if type(actions)not in(list,tuple):raise TargetMotionRejected('Typed target displacement actions required')
  admitted={}
  for action in actions:
   if type(action)is not dict:raise TargetMotionRejected('Typed target motion action required')
   operation=_operation(action)
   if operation is None:continue
   if type(authority)is EffectAuthority:
    if action not in authority.actions:raise TargetMotionRejected('Target movement differs from its sealed effect action')
   elif action.get('source_root',authority.root)!=authority.root:raise TargetMotionRejected('Target motion source root differs from actual cast')
   if action.get('direction')is not None and action['direction']not in('away_from_caster','outward','front'):
    raise TargetMotionRejected('Unknown target direction;actor enum is not a facing marker')
   for target in _action_targets(registry,action,origin,context):
    if type(authority)is EffectAuthority:
     source_target=next((t for t in authority.allowed_targets if t.actor==target.actor),None)
     if source_target is None or target_identity(source_target)is not target_identity(target)or source_target.before!=target.before:raise TargetMotionRejected('Effect motion target outside its actual source set')
    if((target.actor>>48)&15)!=2:raise TargetMotionRejected('Original NPC motion requires an ordinary NPC RID')
    if target.physical[3]!=origin[3]:raise TargetMotionRejected('Target displacement crosses layer')
    maximum=_number(action.get('maximum_range_cm',3000),'existing bounded target range',0,10000)
    if math.dist(origin[:3],target.physical[:3])>maximum:raise TargetMotionRejected('Actual hostile outside target motion range')
    if target.actor in admitted:
     if admitted[target.actor][1]!=action:raise TargetMotionRejected('Ambiguous stacked NPC displacements in one source phase')
     continue
    admitted[target.actor]=(target,copy.deepcopy(action),operation)
  if not admitted:raise TargetMotionRejected('No supported actual hostile target displacement')
  if len(admitted)>MAX_TARGETS:raise TargetMotionRejected('Bounded target motion set exceeded')
  key=(authority.scope,authority.root,authority.flow,authority.generation,authority.ordinal,_hash(actions),authority.source_payload if type(authority)is EffectAuthority else None)
  key=(*key,receipt_owner,id(authority.source.token)if type(authority)is EffectAuthority else None)
  if key in self.jobs:
   self._validate_job(self.jobs[key]);return self.jobs[key]
  for old in list(self.jobs.values()):
   try:self._validate_job(old)
   except (ValueError,OSError):self.discard(old,reuse_ground=old is _geometry)
  if len(self.jobs)>=MAX_JOBS:raise TargetMotionRejected('Bounded target ground-job queue full')
  store_base=copy.deepcopy(context.get('store_draft',self.owner.store.state))
  if type(store_base)is not type(self.owner.store.state):raise TargetMotionRejected('Actual owner Store draft type required')
  world=None if registry.private else copy.deepcopy(context.get('world_draft',self.owner.state))
  if not registry.private and any(world.get(k)!=self.owner.state.get(k)for k in('map_id','scene','owner')):raise TargetMotionRejected('Original staged world identity differs')
  now=action_now(self.owner);io_now=self.owner.clock();requests=[];serial=_hash(key)[:16];guixuan_areas={}
  from native_taibai_player_poxue_effects import suppresses_control_output
  output_suppressed=suppresses_control_output(state,self.controller.actor,authority.scope,now)
  terrain=self.owner.terrain
  partial_rebind=_geometry is not None and _partial_guixuan_gather(_geometry)
  if _geometry is not None and _guixuan_gather(_geometry):
   # 目标自身行走的推进不属于外部位移；归玄聚怪继续沿用原报价位置与已查地形。
   for actor,(target,action,operation)in list(admitted.items()):
    old=next((r for r in _geometry.requests if r.target.actor==actor),None)
    if (operation!='gather' or old is None or type(old.target)is not Target
        or(old.target.physical,old.target.wire)==(target.physical,target.wire)):continue
    if _own_walk_progress(target.node,old.target.before):admitted[actor]=(old.target,action,operation)
  for index,(actor,(target,action,operation))in enumerate(sorted(admitted.items())):
   reason='';node=target.before
   if type(authority)is EffectAuthority and actor in authority.resisted_targets:reason='original_effect_owner_control_resisted'
   from native_dungeon_heart_sword_fire import blocks_control as heart_sword_blocks_control
   if node.get('control_immune')is True or node.get('super_armor')is True or node.get('superarmor')is True or now<node.get('super_armor_until',0)or heart_sword_blocks_control(node,self.controller.actor,now):reason='explicit_existing_NPC_control_immunity'
   if store_base.powers[0][0]==0:reason='source_dead_in_same_settlement'
   if output_suppressed:reason='source_control_output_suppressed'
   direction=s.get('original_native_facing_radians')if type(authority)is EffectAuthority else s.get('original_native_facing_radians',authority.direction)
   if operation=='gather':
    from native_zhenwu_guixuan_gather import center as guixuan_center
    center=guixuan_center(authority,action,areas=guixuan_areas)
    if center is None:
     from native_wanxiang_original_attack_knacks import gather_center as wanxiang_attack_gather
     center=wanxiang_attack_gather(authority,action)
    if center is None:
     from native_yihua_dayin_owner import gather_center as dayin_gather_center
     center=dayin_gather_center(authority,action)
    if center is None:
     from native_xueyi_landing_owner import gather_center as xueyi_landing_center
     center=xueyi_landing_center(authority,action)
    if center is None:
     from native_zhenwu_fusion import gather_center as zhenwu_fusion_center
     center=zhenwu_fusion_center(authority,action)
    if center is None:
     from native_shaolin_fusion import gather_center as shaolin_fusion_center
     center=shaolin_fusion_center(authority,action)
    if center is None or center[3]!=target.physical[3]:raise TargetMotionRejected('Original same-layer energy gather center required')
    end=center[:2];policy=action.get('policy','LOCAL actual source-owned effect center;no native projectile/arrival claim')
   elif operation=='umbrella_gather':
    from native_career_umbrella_source import gather_center
    center=gather_center(authority,action)
    if center is None or center[3]!=target.physical[3]:raise TargetMotionRejected('Actual same-source umbrella anchor required')
    end=center[:2];policy='LOCAL true issued umbrella native4point source;not native arrival'
   elif operation=='wanxiang_gather':
    from native_wanxiang_original_core_knacks import gather_center
    center=gather_center(authority,action)
    if center[3]!=target.physical[3]:raise TargetMotionRejected('Actual same-layer Qian gather center required')
    end=center[:2];policy='LOCAL actual original Qian Pojun spin center;no native arrival claim'
   elif operation=='pull'and action.get('relative')=='gaibang_target_line':
    if(authority.root!=13101001 or self.controller.profile['id']!=3 or type(authority)is not EffectAuthority
       or action['distance_cm']!=100 or action['maximum_range_cm']!=200):raise TargetMotionRejected('满力龙吟实际首击拉近来源改变')
    dx=target.physical[0]-origin[0];dy=target.physical[1]-origin[1];length=math.hypot(dx,dy)
    ratio=min(1,100/length)if length else 0
    end=(origin[0]+dx*ratio,origin[1]+dy*ratio)
    direction=math.atan2(dy,dx)if length else 0
    policy=action['policy']
   elif operation=='pull':
    if direction is None:raise TargetMotionRejected('Current original native facing required for source-less effect front pull')
    offset=_number(action.get('distance_cm',PULL_FRONT_CM),'front stop distance',0,3000)
    relative=action.get('relative','front')
    if relative!='front':raise TargetMotionRejected('Only original cast-facing front pull is owned')
    end=(origin[0]+math.cos(direction)*offset,origin[1]+math.sin(direction)*offset)
    policy=('original guarded current actor-facing vector;LOCAL existing front150cm default'if 'original_native_facing_radians'in s
     else'LOCAL existing cast-facing front150cm default;decoded authorized caster_direction float,not native orientation enum')
   else:
    distance=_number(action.get('distance_cm',KNOCKBACK_CM),'knockback distance',0,3000)
    pojun=type(authority)is EffectAuthority and _wuji_pojun_knockback(
     self.controller,authority.root,action,context)
    dx=target.physical[0]-origin[0];dy=target.physical[1]-origin[1]
    if dx or dy:direction=math.atan2(dy,dx)
    if direction is None:raise TargetMotionRejected('Current original native facing required for coincident effect push')
    end=(target.physical[0]+math.cos(direction)*distance,target.physical[1]+math.sin(direction)*distance)
    policy=(f'LOCAL Wuji Pojun knockback{distance:g}cm;outward real caster-target vector;NPC ground movement,not recovered knockback animation'
            if pojun else 'LOCAL existing knockback300cm default;outward real caster-target vector;NPC ground movement,not recovered knockback animation')
   delta=(end[0]-target.physical[0],end[1]-target.physical[1])
   if delta!=(0.,0.):direction=math.atan2(delta[1],delta[0])
   elif direction is None and not reason:reason='target_already_at_effect_center'
   speed=_native_speed(target);ticket=None
   guixuan_gather=operation=='gather' and authority.root==GUIXUAN
   group=None
   if guixuan_gather:
    # 共享话本还需跨连接完成伤害与位移交接，为下一道剑气预留这段时间。
    speed=max(speed,800 if type(target)is SharedNpcTarget else 600)
    if registry.private and isinstance(terrain,TerrainBridge):
     from native_zhenwu_guixuan_gather import ground_group
     group=ground_group(authority.scope,authority.flow,authority.generation,context.get('physical_ordinal',authority.ordinal))
   points=ground_points(target.physical,delta,group or serial,target.actor if group is not None else index)
   if _geometry is not None:
    old=next((r for r in _geometry.requests if r.target.actor==target.actor),None)
    if (old is None or old.operation!=operation or old.action!=action or old.target.generation!=target.generation
        or registry.private and target_identity(old.target)is not target_identity(target)):
     raise TargetMotionRejected('Fresh quote target/action/pose differs from cached geometry')
    if old.reason==_MOVED_PATH:reason=_MOVED_PATH
    if old.reason!=reason:raise TargetMotionRejected('Fresh quote target/action/pose differs from cached geometry')
    if (old.target.physical,old.target.wire)!=(target.physical,target.wire):
     if not partial_rebind:raise TargetMotionRejected('Fresh quote target/action/pose differs from cached geometry')
     reason=_MOVED_PATH
    if reason!=_MOVED_PATH:
     direction_changed=(old.direction!=direction and
                        (old.direction is None or direction is None or abs(old.direction-direction)>1e-6))
     if direction_changed or [(q['x'],q['y'],q['layer'])for q in old.points]!=[(q['x'],q['y'],q['layer'])for q in points]:
      raise TargetMotionRejected('Fresh quote endpoint/facing differs from original terrain geometry')
     points=old.points;ticket=old.ticket
   elif not reason:
    fast_ticket=f'fast-target:{serial}:{index}:{target.actor}'
    fast_ans=_fast_target_answer(authority,fast_ticket,points,target,s)
    if fast_ans is not None:
     ticket=fast_ticket
     self.answers[ticket]=fast_ans
    else:
     args=(authority.scope[2],authority.scope[0],authority.scope[1],list(points),round(target.wire[2]))
     if group is not None:ticket=terrain.request(*args,gather_group=group)
     else:ticket=terrain.request(*args)
     if not ticket:raise TargetMotionRejected('Original NPC four-point terrain query unavailable')
   requests.append(PathRequest(target,action,operation,points,ticket,direction,speed,policy,reason))
  facts=dict(scope=authority.scope,position=origin,target=context.get('target'),powers=_clone_plain(context.get('powers',{})))
  if 'shared_target_hp'in context:facts['shared_target_hp']=_clone_plain(context['shared_target_hp'])
  j=GroundJob(_SEAL,authority,registry,_clone_plain(state),_clone_plain(self.controller.state),self.controller.scope,
   copy_store_draft(self.owner.store.state),self.owner.store.state,store_base,world,None if registry.private else _clone_plain(self.owner.state),
   _powers(self.owner),s,tuple(requests),facts,self.owner.terrain,io_now+QUERY_SECONDS,io_now+COMMIT_SECONDS,self.epoch,'')
  if _geometry is not None:
   if {r.target.actor for r in requests}!={r.target.actor for r in _geometry.requests}:raise TargetMotionRejected('Fresh quoted target set differs from original ground set')
   j=replace(j,deadline=_geometry.deadline,commit_deadline=_geometry.commit_deadline)
  j=replace(j,receipt_owner=receipt_owner,geometry_inputs=_geometry_inputs(j))
  j=replace(j,signature=_job_hash(j));self.jobs[key]=j;return j
 def _geometry_source(self,j,authority):
  if(type(j)is not GroundJob or j.seal is not _SEAL or _job_hash(j)!=j.signature or j.authority.owner is not self.owner
    or j.terrain is not self.owner.terrain or j.epoch!=self.epoch or j.token in self.revoked or self.owner.clock()>=j.commit_deadline):raise TargetMotionRejected('Original source-qualified ground geometry revoked')
  old=j.authority
  if type(old)is EffectAuthority:
   import native_career_action_owner as action_owner
   if _effect_signature(old)!=old.signature or old.source_payload!=old.source.payload_sha256 or action_owner._fingerprint(old.source)!=old.source_payload:raise TargetMotionRejected('Original cached geometry source seal changed')
  if(type(old)is not EffectAuthority or type(authority)is not EffectAuthority or(old.scope,old.flow,old.generation,old.ordinal)!=(authority.scope,authority.flow,authority.generation,authority.ordinal)
    or old.source.profile_sha256!=authority.source.profile_sha256):raise TargetMotionRejected('Fresh quote is another effect event/profile;no geometry permission reuse')
  if _guixuan_gather(j):
   # The paid energy center anchors the path. Rebind still compares the
   # target and every waypoint against the geometry that was queried.
   self._current_pose(j)
  else:
   current=_pose(self.owner,authority.scope)
   if point((*current['physical_position'],current['position'][3]))!=point((*j.begin['physical_position'],j.begin['position'][3])):raise TargetMotionRejected('Fresh quote source origin differs from cached ground geometry')
 def rebind(self,j,authority,actions,state,context,*,registry=None):
  """Fresh full quote authority;reuse ONLY identical old terrain tickets.

  Old HP,Store,powers,namespace,control and ActionOwner token are never copied.
  Recheck endpoints, cast and target poses, spawn, actions and deadlines.
  """
  self._geometry_source(j,authority);saved={r.ticket:copy.deepcopy(self.answers[r.ticket])for r in j.requests if r.ticket in self.answers}
  result=self.begin(authority,actions,state,context,registry=registry,receipt_owner=j.receipt_owner,_geometry=j)
  if result is not j:
   # begin may prune the stale full quote;retain only its proved read replies.
   retained={r.ticket for r in result.requests if r.ticket is not None}
   _cancel_ground_requests(j,retained=retained)
   self.discard(j,reuse_ground=True)
   self.answers.update({ticket:answer for ticket,answer in saved.items()if ticket in retained})
  return result
 def geometry_poll(self,j):
  """Read query answers without reusing an obsolete effect/damage proposal.

  This produces readiness only. A new full ActionOwner must rebind before
  validate/Store/install;no packet or gameplay proposal is returned here.
  """
  if (type(j)is not GroundJob or j.seal is not _SEAL or j.epoch!=self.epoch
      or j.token in self.revoked or self.owner.terrain is not j.terrain or self.owner.clock()>=j.commit_deadline
      or not any(j is active for active in self.jobs.values()) or _geometry_inputs(j)!=j.geometry_inputs):
   raise TargetMotionRejected('Current original terrain geometry required')
  requests=[r for r,hp in zip(j.requests,j.geometry_inputs[-1])if not r.reason and hp[0]>0]
  partial=_partial_guixuan_gather(j)
  if _guixuan_gather(j):
   try:
    self._current_pose(j,allow_missing=True)
    if j.registry.private:
     from native_dungeon_units import rows,position
     if any(type(r.target)is Target for r in requests):
      nodes=dict(rows(self.owner));now=action_now(self.owner);stable=[]
      for request in requests:
       target=request.target
       if type(target)is not Target:stable.append(request);continue
       node=nodes.get(target.actor)
       if node is not target.node or node['hp'][0]<=0:
        raise TargetMotionRejected('Fresh quote target/action/pose differs from cached geometry')
       if position(node,now)!=(target.physical,target.wire):
        if partial:continue
        if _same_walk_step(node,target.before,now)or _own_walk_progress(node,target.before):stable.append(request);continue
        raise TargetMotionRejected('Fresh quote target/action/pose differs from cached geometry')
       stable.append(request)
      requests=stable
    elif partial:
     nodes=self.owner.state['mobs'];stable=[]
     for request in requests:
      target=request.target;node=nodes.get(target.actor)
      if node is None or node['generation']!=target.generation or not node['alive']:
       raise TargetMotionRejected('Fresh quote target/action/pose differs from cached geometry')
      if (tuple(node['physical_position']),tuple(node['wire_position']))==(target.physical,target.wire):
       stable.append(request)
     requests=stable
   except TargetMotionRejected:
    _cancel_ground_requests(j)
    raise
  waiting=False
  for r in requests:
   if r.ticket not in self.answers:
    answer=j.terrain.take(r.ticket)
    if answer is not None:self.answers[r.ticket]=copy.deepcopy(answer)
    else:waiting=True
  if waiting and self.owner.clock()<j.deadline:return False
  if _job_hash(j)!=j.signature:raise TargetMotionRejected('Current original terrain geometry required')
  if not waiting or partial:return True
  _cancel_ground_requests(j)
  raise TargetMotionRejected('Original target terrain query timeout')
 def discard(self,j,*,reuse_ground=False):
  if not reuse_ground and isinstance(j.terrain,TerrainBridge):_cancel_ground_requests(j)
  self.revoked[j.token]=True
  while len(self.revoked)>512:self.revoked.popitem(last=False)
  for key,job in list(self.jobs.items()):
   if job is j:self.jobs.pop(key,None)
  for r in j.requests:self.answers.pop(r.ticket,None)
 def cancel_pending(self,reason='new_cast'):
  """Existing accepted-cast/scene owner invokes this;never rolls back Store."""
  self.epoch+=1
  for j in list(self.jobs.values()):self.discard(j)
 def _validate_job(self,j):
  if type(j)is not GroundJob or j.seal is not _SEAL or _job_hash(j)!=j.signature or j.epoch!=self.epoch or j.token in self.revoked:raise TargetMotionRejected('Sealed current target terrain job required')
  _source_authority(j.authority)
  if type(j.authority)is EffectAuthority and any((j.authority.source.token,r.target.actor)in self.effect_settled for r in j.requests):raise TargetMotionRejected('Original effect already settled NPC displacement')
  if j.authority.owner is not self.owner or self.owner.terrain is not j.terrain or self.owner.clock()>=j.commit_deadline:raise TargetMotionRejected('Target terrain owner/deadline changed')
  if self.controller.state!=j.before_state or self.controller.scope!=j.before_scope or self.owner.store.state!=j.before_store or _powers(self.owner)!=j.before_powers:raise TargetMotionRejected('Original target motion Store/controller/powers changed')
  if not j.registry.private and self.owner.state!=j.original_world:raise TargetMotionRejected('Original target world changed during ground query')
  s=self._current_pose(j)
  for request in j.requests:validate_target(request.target)
  return s
 def _current_pose(self,j,*,allow_missing=False):
  s=_pose(self.owner,j.authority.scope,allow_missing=allow_missing)
  if s is None:return None
  if(s['position'][3]!=j.begin['position'][3]or math.dist(s['physical_position'][:2],j.begin['physical_position'][:2])>MAX_DRIFT
     or abs(s['physical_position'][2]-j.begin['physical_position'][2])>MAX_STEP):raise TargetMotionRejected('Fresh player pose drifted during target query')
  if 'original_native_facing_radians'in j.begin and any(r.operation=='pull'for r in j.requests):
   current=s.get('original_native_facing_radians')
   if current is None or abs(math.atan2(math.sin(current-j.begin['original_native_facing_radians']),math.cos(current-j.begin['original_native_facing_radians'])))>1e-6:
    raise TargetMotionRejected('Current native facing changed during target ground query')
  return s
 def poll_prepare(self,j):
  self._validate_job(j);paths=[];waiting=False;timed_out=False
  for request in j.requests:
   hp=_expected_hp(j,request.target);reason=request.reason
   if hp[0]==0:reason='target_killed_in_same_settlement'
   if not reason and request.ticket not in self.answers:
    answer=j.terrain.take(request.ticket)
    if answer is None:
     if self.owner.clock()<j.deadline:waiting=True;continue
     if not _partial_guixuan_gather(j):raise TargetMotionRejected('Original target ground query timeout')
     reason='target_ground_query_timeout';timed_out=True
    else:self.answers[request.ticket]=copy.deepcopy(answer)
   if reason:
    paths.append(TargetPath(request.target,request.action,(),(),hp,request.direction,request.speed,0,reason));continue
   answer=self.answers[request.ticket];a=j.authority
   if(type(answer)is not dict or answer.get('scene')!=a.scope[2]or type(answer.get('points'))not in(list,tuple)or len(answer['points'])!=4):raise TargetMotionRejected('Target ground reply scope/count mismatch')
   if answer.get('request_id',request.ticket)!=request.ticket or answer.get('actor',str(a.scope[0]))!=str(a.scope[0])or answer.get('map_id',a.scope[1])!=a.scope[1]:raise TargetMotionRejected('Target terrain ticket actor/map identity differs')
   if any(type(q)is not dict or type(q.get('key'))is not str for q in answer['points']):raise TargetMotionRejected('Malformed NPC ground point')
   rows={q['key']:q for q in answer['points']};wire=[];physical=[];previous=None
   if len(rows)!=4:raise TargetMotionRejected('Target terrain point key collision')
   for i,q in enumerate(request.points):
    r=rows.get(q['key'])
    if not r or r.get('ok')is not True or any(r.get(k)!=q[k]for k in('x','y'))or r.get('layer',q['layer'])!=q['layer']:raise TargetMotionRejected('Target terrain exact point binding differs')
    z=_number(r.get('physical_z'),'queried target physical Z');wz=_number(r.get('wire_z'),'queried target compact Z',0,0xffffff)
    if type(r.get('z_factor'))is not int or r['z_factor']not in(1,2)or int(wz)!=wz or math.trunc(z/r['z_factor'])!=wz:raise TargetMotionRejected('Original target ground wire/physical factor unavailable')
    if i==0 and abs(z-request.target.physical[2])>MAX_STEP or previous is not None and abs(z-previous)>MAX_STEP:raise TargetMotionRejected('Target terrain grounded/step limit')
    previous=z;wire.append((q['x'],q['y'],int(wz),q['layer']));physical.append((q['x'],q['y'],z,q['layer']))
   length=sum(math.dist(physical[i-1][:2],physical[i][:2])for i in range(1,4));duration=max(.1,length/request.speed)
   if request.direction is None and set(physical)=={request.target.physical}and set(wire)=={request.target.wire}:
    reason='already_at_endpoint'
   paths.append(TargetPath(request.target,request.action,tuple(wire),tuple(physical),hp,request.direction,request.speed,duration,reason))
  if waiting:return None
  if all(path.reason for path in paths):
   if timed_out:raise TargetMotionRejected('Original target ground query timeout')
   if any(path.reason==_MOVED_PATH for path in paths):raise TargetMotionRejected('Fresh quote target/action/pose differs from cached geometry')
  receipt='npc-motion:'+_hash((j.authority.scope,j.authority.root,j.authority.flow,j.authority.generation,j.authority.ordinal,[r.action for r in j.requests],j.authority.source_payload if type(j.authority)is EffectAuthority else None))
  state=_clone_plain(j.state);ledger=state.setdefault('status',{}).setdefault('career_target_motion_receipts',[])
  if receipt in ledger or receipt in self.installed:raise TargetMotionRejected('Target displacement event already settled')
  _tlimit=64 if os.environ.get('TD_FAST_MOVEMENT')=='1' else 256
  state['status']['career_target_motion_receipts']=(ledger+[receipt])[-_tlimit:]
  store=copy_store_draft(j.store_base)
  if j.registry.private and j.receipt_owner=='standalone_motion':
   ctx=store.travel['instance']
   if receipt in ctx['casts']:raise TargetMotionRejected('Target displacement durable receipt already committed')
   ctx['casts']=(ctx['casts']+[receipt])[-256:]
  packets=[]
  for path in paths:
   if path.reason:continue
   packets.append(build_npc_stop(path.target.actor,path.wire_path[0],path.direction))
   if path.wire_path[0]!=path.wire_path[-1]:packets.append(_npc_ground_path(path.target.actor,path.wire_path,path.direction,speed=path.speed))
  p=MotionProposal(_SEAL,object(),j,_clone_plain(j.state),state,store,tuple(paths),tuple(packets),receipt,'')
  return replace(p,payload_sha256=_payload(p))
 def validate(self,p):
  if type(p)is not MotionProposal or p.seal is not _SEAL or _payload(p)!=p.payload_sha256 or p.receipt in self.installed:raise TargetMotionRejected('Sealed unconsumed target motion proposal required')
  self._validate_job(p.job);return True
 def validate_store_draft(self,p,store):
  self.validate(p)
  # Includes the caller's staged original HP/costs,not merely our receipt.
  if not _store_includes_motion(p,store):raise TargetMotionRejected('Target motion HP/receipt not in the same Store draft')
  return True
 def merge_state(self,p,current):return apply(current,make(p.state_base,p.state))
 def _live_node(self,path,scope):
  j=path.target.registry;current=bind(self.owner,self.controller,dict(scope=scope));target=path.target
  if current.scope!=j.scope:raise TargetMotionRejected('NPC motion scope changed')
  if j.private:
   from native_dungeon_units import target as unit_target
   node=unit_target(self.owner,target.actor)
  else:node=self.owner.state.get('mobs',{}).get(target.actor,self.owner.state.get('mobs',{}).get(str(target.actor)))
  if not node or node.get('actor')!=target.actor or j.private and node is not target.node or not j.private and node.get('generation')!=target.generation:raise TargetMotionRejected('NPC motion respawn/lifetime changed')
  if target.actor in current.service_ids or node.get('service',False if j.private else None)is not False or node.get('enemy',True if j.private else None)is not True:raise TargetMotionRejected('NPC motion hostile/service eligibility changed')
  before_template=target.before.get('row',target.before).get('template_id')
  if node.get('row',node).get('template_id')!=before_template:raise TargetMotionRejected('NPC motion original template changed')
  if node.get('visible',True if j.private else None)is not True:raise TargetMotionRejected('NPC motion target no longer visible')
  if not j.private and(target.actor not in self.owner.visible or node.get('visible')is not True or node.get('map_id')!=scope[1]or node.get('scene')!=scope[2]):raise TargetMotionRejected('NPC motion visibility/map changed')
  return node
 def _commit_proof(self,p,committed_store):
  if type(p)is not MotionProposal or p.seal is not _SEAL or _payload(p)!=p.payload_sha256 or p.receipt in self.installed:raise TargetMotionRejected('Sealed unconsumed target motion install required')
  job=p.job;store=self.owner.store.state
  if committed_store is not store or store is job.before_store_object:raise TargetMotionRejected('Actual successful shared Store boundary required before NPC movement')
  if not _store_includes_motion(p,store):raise TargetMotionRejected('Actual committed NPC motion HP/receipt differs')
  if job.registry.private and job.receipt_owner=='standalone_motion'and p.receipt not in(store.travel.get('instance')or{}).get('casts',()):raise TargetMotionRejected('Original private NPC motion receipt not committed')
  return job
 def _targets_after_store(self,p,job,merge):
  _source_authority(job.authority,after_store=True)
  if type(job.authority)is EffectAuthority and any((job.authority.source.token,r.target.actor)in self.effect_settled for r in job.requests):raise TargetMotionRejected('Original effect already settled NPC displacement')
  if job.epoch!=self.epoch or job.token in self.revoked or self.owner.terrain is not job.terrain:raise TargetMotionRejected('NPC motion cancelled/replaced')
  self._current_pose(job)
  s=self.controller.state
  from native_taibai_player_poxue_effects import suppresses_control_output
  output_suppressed=suppresses_control_output(s,self.controller.actor,job.authority.scope,action_now(self.owner))
  state=self.merge_state(p,s)if merge else copy.deepcopy(p.state)
  rows=[]
  for path in p.paths:
   node=self._live_node(path,job.authority.scope)
   if tuple(node['hp'])!=path.expected_hp:raise TargetMotionRejected('Same-Store NPC HP was not installed by the original combat owner')
   if path.reason or node['hp'][0]==0 or node.get('alive',True)is not True:rows.append((path,node,path.reason or'target_no_longer_alive'));continue
   if output_suppressed:rows.append((path,node,'source_control_output_suppressed'));continue
   if point(node['physical'if job.registry.private else'physical_position'])!=path.target.physical or point(node['wire'if job.registry.private else'wire_position'])!=path.target.wire:
    if not(job.registry.private and _guixuan_gather(job)
           and _own_walk_progress(node,path.target.before)):
     raise TargetMotionRejected('NPC motion pre-install pose changed')
   from native_dungeon_heart_sword_fire import blocks_control as heart_sword_blocks_control
   if node.get('control_immune')is True or node.get('super_armor')is True or node.get('superarmor')is True or action_now(self.owner)<node.get('super_armor_until',0)or heart_sword_blocks_control(node,self.controller.actor,action_now(self.owner)):rows.append((path,node,'latest_explicit_immunity'));continue
   rows.append((path,node,''))
  return state,rows
 def validate_after_store(self,p,*,committed_store=None,merge=True):
  """Read-only final receipt/target check,after original HP installation."""
  job=self._commit_proof(p,committed_store)
  self._targets_after_store(p,job,merge);return True
 def install_after_store(self,p,*,committed_store=None,merge=True):
  job=self._commit_proof(p,committed_store)
  try:state,rows=self._targets_after_store(p,job,merge)
  except(ValueError,OSError)as error:
   self.installed[p.receipt]=False
   while len(self.installed)>256:self.installed.popitem(last=False)
   self.discard(job)
   return dict(packets=(),cancelled=True,reason=str(error),arrival_verified=False,policy=POLICY)
  now=action_now(self.owner);packets=[]
  for path,node,reason in rows:
   if reason:continue
   private=job.registry.private;pk='physical'if private else'physical_position';wk='wire'if private else'wire_position'
   node[pk]=path.physical_path[0];node[wk]=path.wire_path[0]
   if 'step'in node:
    node['step']=(dict(begin=now,end_at=now+path.duration,path=path.physical_path,wires=path.wire_path,
     career_target_motion=True)if active_action(self.owner)is not None else None)
   old_next_attack=node.get('next_attack')
   if old_next_attack is not None:node['next_attack']=max(old_next_attack,now+path.duration)
   self.active[path.target.actor]=dict(path=path,node=node,scope=job.authority.scope,begin=now,end_at=now+path.duration,
    root=job.authority.root,flow=job.authority.flow,generation=job.authority.generation,
    allowed_generations={job.authority.before_generation,job.authority.generation}if job.authority.kind=='cast'else{job.authority.generation},
    profile=profile_fingerprint(self.controller.profile),source_phase=job.authority.phase,old_next_attack=old_next_attack,attack_guard=node.get('next_attack'),last_physical=path.physical_path[0],last_wire=path.wire_path[0],epoch=job.epoch)
   packets.append(build_npc_stop(path.target.actor,path.wire_path[0],path.direction))
   if path.wire_path[0]!=path.wire_path[-1]:
    encoded=_npc_ground_path(path.target.actor,path.wire_path,path.direction,speed=path.speed);packets.append(encoded)
    node.update(owned_facing_radians=struct.unpack('>f',encoded[-5:-1])[0],owned_facing_verified=True,owned_facing_origin='actual original BC_MOVE7 encoded direction;server simulation,not native observation')
  if type(job.authority)is EffectAuthority:
   for path,node,reason in rows:self.effect_settled[(job.authority.source.token,path.target.actor)]=True
   while len(self.effect_settled)>256:self.effect_settled.popitem(last=False)
  self.controller.state=state;self.controller.scope=job.authority.scope;self.installed[p.receipt]=True
  while len(self.installed)>256:self.installed.popitem(last=False)
  self.discard(job)
  handled=list({_hash(path.action):copy.deepcopy(path.action)for path,node,reason in rows}.values())
  return dict(packets=tuple(packets),cancelled=False,arrival_verified=False,policy=POLICY,
   handled_actions=handled,applied=[dict(kind='npc_ground_displacement',target=path.target.actor,
    generation=path.target.generation,source_root=path.action.get('source_root',job.authority.root),flow=job.authority.flow,
    endpoint=path.physical_path[-1],policy=job.requests[i].policy,arrival_verified=False)
    for i,(path,node,reason)in enumerate(rows)if not reason],
   skipped=[dict(actor=path.target.actor,reason=reason or path.reason)for path,node,reason in rows if reason])
 def blocks_ai(self,actor):return actor in self.active
 def on_new_cast(self):
  """Call before the new cast's target snapshot;stop only prior live paths."""
  self.cancel_pending('new_cast');return self.poll()
 def prepare_poll(self,now):
  """纯准备原已安装路径的插值、终止与攻击期限恢复。"""
  rows=[];packets=[]
  for actor,lease in self.active.items():
   path=lease['path'];scope=lease['scope'];private=path.target.registry.private
   try:
    if self.owner.c.active[0].entry_skills is not self.controller:raise TargetMotionRejected('NPC motion role owner changed')
    if self.owner.c.profile is not self.controller.profile:
     from native_cultivation_expiry_profile import owns_profile_change
     if not owns_profile_change(self.owner,self.controller):raise TargetMotionRejected('NPC motion profile owner changed')
    node=self._live_node(path,scope)
    if node['hp'][0]<=0 or node.get('alive',True)is not True:raise TargetMotionRejected('NPC motion target died')
    pk='physical'if private else'physical_position';wk='wire'if private else'wire_position'
    if point(node[pk])!=lease['last_physical']or point(node[wk])!=lease['last_wire']:raise TargetMotionRejected('Original NPC pose was changed by another owner')
   except(ValueError,OSError):
    rows.append((actor,lease,None,None,None,False))
    continue
   after=copy.deepcopy(node);updated=dict(lease)
   cancelled=(lease['epoch']!=self.epoch or self.owner.store.state.powers[0][0]<=0
    or profile_fingerprint(self.controller.profile)!=lease['profile']or self.controller.generation not in lease['allowed_generations']
    or lease['source_phase']is not None and lease['source_phase'].get('valid')is not True)
   if cancelled:
    action=active_action(self.owner)
    if action is not None:
     after[pk],after[wk]=self.position(lease,action.at)
    packets.append(build_npc_stop(actor,tuple(round(v)for v in after[wk]),path.direction))
    keep=False
   else:
    if self.controller.generation==lease['generation']:updated['allowed_generations']={lease['generation']}
    physical,wire=self.position(lease,now)
    after[pk]=physical;after[wk]=wire
    updated.update(last_physical=physical,last_wire=wire,node=node)
    keep=now<lease['end_at']
    if not keep:packets.append(build_npc_stop(actor,path.wire_path[-1],path.direction))
   if not keep:
    if lease['old_next_attack']is not None and node.get('next_attack')==lease['attack_guard']:
     after['next_attack']=max(now,lease['old_next_attack'])
    step=after.get('step')
    if step is not None and step.get('career_target_motion'):
     after['step']=None
   rows.append((actor,lease,node,after,updated,keep))
  return tuple(rows),tuple(packets)
 def position(self,lease,now):
  path=lease['path']
  fraction=max(0,min(1,(now-lease['begin'])/path.duration));slot=min(2,int(fraction*3));local=fraction*3-slot
  old=path.physical_path[slot];end=path.physical_path[slot+1];wold=path.wire_path[slot];wend=path.wire_path[slot+1]
  physical=tuple(old[i]+(end[i]-old[i])*local for i in range(3))+(old[3],)
  wire=tuple(round(wold[i]+(wend[i]-wold[i])*local)for i in range(3))+(wold[3],)
  return physical,wire
 def install_poll(self,rows):
  for actor,lease,node,after,updated,keep in rows:
   if node is not None:
    node.clear();node.update(after)
   if keep:
    lease.clear();lease.update(updated)
   else:self.active.pop(actor,None)
 def poll(self):
  """沿原时刻推进已发出的临时路径，到达后发原 Stop，零 Store。"""
  rows,packets=self.prepare_poll(action_now(self.owner))
  self.install_poll(rows)
  return packets
