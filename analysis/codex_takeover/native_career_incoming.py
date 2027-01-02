"""Real combat-owner incoming adapter, before Bianfu and God stages.

NPC original pre-HP-clamp quote is mandatory. Target registry, Builder and
Effects stay the existing owners. quote/validate never change Entry/Store or
target nodes. pipeline.commit only records successful durable receipt;
install_after_store merges effects after Bianfu auxiliary state installation.
"""
from dataclasses import dataclass,replace
from collections import OrderedDict
import copy,hashlib,json,math
from native_purchase_store import copy_store_draft
from native_career_mechanic_dispatch import Builder,_powers
from native_career_mechanic_state import copy_transient_state,profile_fingerprint
from native_career_target_registry import bind as bind_registry,selected,validate as validate_target,point
from native_career_state_patch import compose,validate_native_instances
import native_career_effects as primitive

POLICY='owned-career-incoming-before-bianfu-god-v1';_SEAL=object()
REQUIRED_DEFERRED=frozenset(('counter_attack','followup_damage','heal_target','revive_target',
 'periodic_area_damage','movement','rush_target','scheduled_damage','damage_request','heal_request',
 'shield_target','require_party_mark_claim'))
DIAGNOSTIC=frozenset(('delegate','defer_mechanic','requires_fact','require_fact','prevent_control',
 'cancel_incoming_control','movement_speed_lease'))
MATH_ACTIONS=frozenset(('cancel_incoming_damage','prevent_damage'))
class Deferred(ValueError):
 def __init__(self,actions):
  self.actions=tuple(copy.deepcopy(actions));super().__init__('Career action owner pending: '+','.join(sorted({a['kind']for a in actions})))

def _blob(v):return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)
def _freeze(p):return tuple((i,*pair)for i,pair in sorted(_powers(p).items()))
def _sha(v):return hashlib.sha256(_blob(v).encode('utf8')).hexdigest()
def _real_actions(proposal):
 from native_career_action_owner import ActionsProposal
 return type(proposal)is ActionsProposal
def _integer(v,name):
 if type(v)is not int or not 0<=v<2**31:raise ValueError('Invalid career incoming '+name)
 return v
def _num(v,name,minimum=0,maximum=1000):
 if type(v)not in(int,float)or not math.isfinite(v)or not minimum<=v<=maximum:raise ValueError('Invalid career incoming '+name)
 return v

class PrimitiveOwner:
 @staticmethod
 def prepare_actions(owner,controller,actions,state,context,registry=None,cooldowns=None):
  return primitive.prepare(controller,actions,state,context,registry=registry,cooldowns=cooldowns)
 @staticmethod
 def validate(proposal,*,cooldowns=None):return primitive.validate(proposal,cooldowns=cooldowns)
 @staticmethod
 def install_after_store(proposal,*,cooldowns=None,target_nodes=None,merge_state=True):
  if merge_state and proposal.before_scope is None and proposal.controller.scope==proposal.scope:
   proposal=replace(proposal,before_scope=proposal.scope)
  return primitive.install(proposal,cooldowns=cooldowns,target_nodes=target_nodes,merge_state=merge_state)

@dataclass(frozen=True)
class Transition:
 seal:object
 token:object
 controller:object
 scope:tuple
 event_id:str
 receipt:tuple
 before_powers:tuple
 expected_hp:tuple
 original_damage:int
 damage_remaining:int
 feedback_damage:int
 batch:object
 effects:object
 changes:tuple
 packets:tuple
 modifiers_blob:str
 unexecuted_deferred:tuple
 payload_sha256:str
 policy:str=POLICY
 def power_changes(self):return {i:(v,m)for i,v,m in self.changes}
 @property
 def modifiers(self):return json.loads(self.modifiers_blob)

def _fingerprint(t):
 return _sha(dict(scope=t.scope,event=t.event_id,receipt=t.receipt,powers=t.before_powers,
  expected_hp=t.expected_hp,original=t.original_damage,remaining=t.damage_remaining,
  feedback=t.feedback_damage,batch_before=t.batch.before_namespace,batch_after=t.batch.after_namespace,
  changes=t.changes,actions=t.batch.actions,mods=t.modifiers_blob,
  effects_payload=getattr(t.effects,'payload_sha256',None),packets=[p.hex()for p in t.packets],
  deferred=t.unexecuted_deferred))

def protect_incoming_dingli(plan,transition):
 if transition is None:return plan
 modifiers=transition.modifiers
 liyuan=modifiers.get('liyuan_prevent_dingli_damage')
 if not (liyuan or modifiers.get('shangshan_counter_prevent_dingli_damage')
         or modifiers.get('gaibang_drinking_prevent_dingli_damage')
         or modifiers.get('wudu_ghost_prevent_dingli_damage')
         or modifiers.get('taibai_counter_prevent_dingli_damage')
         or modifiers.get('taibai_yanhui_evade')):
  overflow=modifiers.get('shangshan_ruoshui_dingli_overflow',0)
  if not overflow:return plan
  current,maximum=plan['new_dingli']
  # 若水在此补上此前被定力上限截掉的回复，原来袭的命中与扣除记录仍供后续触发使用。
  return dict(plan,new_dingli=(min(maximum,current+overflow),maximum))
 expected=plan['expected_dingli']
 protected=dict(plan,new_dingli=expected,dingli_damage=0,dingli_broken=False,
  hits=[dict(hit,dingli_damage=0,new_dingli=expected[0]) for hit in plan['hits']])
 if liyuan:protected['liyuan_prevent_dingli_damage']=True
 return protected

class Controller:
 """Bound to one existing NPC attack, never accepts a client-supplied actor."""
 def __init__(self,owner,entry,context,*,attacker,skill,flow,action_owner=None,
              strict_deferred=True,defender_facing=None,facing_origin=None,environment_source=None,player_source=None,shared_npc_source=None,player_drinking=None):
  self.owner=owner;self.entry=entry;self.context=copy.deepcopy(context)
  from native_career_event_read import get
  self.event_read=get(entry,context)
  from native_career_action_read import get as action_read
  self.action_read=None if self.event_read is not None else action_read(entry,context)
  if self.event_read is not None:self.event_read.window.admit_incoming_sources()
  self.context['position']=point(context['position']);self.scope=context.get('scope')
  self.registry=bind_registry(owner,entry,context);self.environment_source=None;self.player_source=None;self.shared_npc_source=None
  self.player_guard=None
  if player_drinking is not None and player_source is None:raise ValueError('道生饮血须附原玩家来袭来源')
  if shared_npc_source is not None:
   if environment_source is not None or player_source is not None:raise ValueError('共享NPC来袭不能混用玩家或机关来源')
   from native_longshou_party_incoming import bind_source,validate_source
   self.shared_npc_source=bind_source(shared_npc_source,registry=self.registry,actor=attacker,skill=skill,flow=flow)
   self.attacker=validate_source(self.shared_npc_source,registry=self.registry)
  elif player_source is not None:
   if environment_source is not None:raise ValueError('真人与机关来袭不能混用来源')
   from native_player_combat_incoming import bind_source
   self.player_source=bind_source(player_source,actor=attacker,skill=skill,flow=flow,drinking=player_drinking)
   if player_source.target.actor!=entry.actor:raise ValueError('真人来袭受方与当前Entry不符')
   self.attacker=selected(self.registry,attacker)
  elif environment_source is None:self.attacker=selected(self.registry,attacker)
  else:
   from native_dungeon_incoming_source import bind as bind_source
   self.environment_source=bind_source(self.registry,environment_source);self.attacker=self.environment_source
   if self.attacker.actor!=attacker:raise ValueError('机关来袭来源与攻击者不符')
  if type(skill)is not int or skill<=0 or type(flow)is not int or not 0<=flow<65536:raise ValueError('Actual incoming skill/flow required')
  if self.context['position'][3]!=self.attacker.physical[3]:raise ValueError('Incoming source layer changed')
  if _powers(context['powers'])[0][0]==0:raise ValueError('Incoming cannot revive a dead actor')
  self.skill=skill;self.flow=flow;self.action_owner=action_owner or PrimitiveOwner
  from native_taibai_yanhui import incoming_context as yanhui_context
  self.context=yanhui_context(self)
  from native_career_mechanic_facts import augment
  self.context=augment(owner,entry,dict(self.context,target=None),root=0,flow=flow,
   generation=self.attacker.generation,phase=0,event_id='bound-owned-npc')
  if type(strict_deferred)is not bool:raise ValueError('Explicit deferred policy required')
  self.strict_deferred=strict_deferred;self.attack_quote=None;self.stat_projection=None
  self.profile_sha256=profile_fingerprint(entry.profile)
  self.position=self.context['position'];self.before_powers=_freeze(context['powers'])
  self._base_state=(entry.fresh_state(self.scope) if self.event_read is None
                    else copy_transient_state(self.event_read.state))
  self._before_live_state=copy_transient_state(entry.state)
  self._facing=None;self._facing_observation=None
  if self.event_read is not None and defender_facing is not None:raise ValueError('历史环境来袭没有已验证历史朝向')
  if self.action_read is not None:
   from native_facing_fact import sample_arguments,BOUNDARY_ORIGIN
   facing=sample_arguments(owner,entry,context)
   if defender_facing is not None and (defender_facing!=facing.get('defender_facing')or facing_origin!=BOUNDARY_ORIGIN):
    raise ValueError('动作朝向必须来自本边界保留的原生观测')
   defender_facing=facing.get('defender_facing');facing_origin=facing.get('facing_origin')
   if defender_facing is not None:self._facing_observation=self.action_read.observation.facts()
  elif defender_facing is None and self.event_read is None:
   from native_facing_fact import sample_arguments
   facing=sample_arguments(owner,entry,context)
   defender_facing=facing.get('defender_facing');facing_origin=facing.get('facing_origin')
  if defender_facing is not None:
   from native_facing_fact import BOUNDARY_ORIGIN
   if facing_origin!=(BOUNDARY_ORIGIN if self.action_read is not None else'actual_current_owned_pose'):
    raise ValueError('Current owned facing provenance required')
   self._facing=_num(defender_facing,'current facing',-math.pi*100,math.pi*100)

 def _actual_powers(self):
  effect=self.owner.c.active[1].bag.effect_handler
  out=dict(effect.powers);out.update(self.owner.store.state.powers);return _powers(out)
 def _facts(self,powers,damage,event_id,*,preview=False):
  if self.action_read is not None:self.action_read.validate()
  from native_leizang_stacks_read import get as stack_read
  stack=stack_read(self.entry,self.context)
  from native_juezhi_event_read import get as juezhi_read
  juezhi=juezhi_read(self.entry,self.context)
  now=self.event_read.at if self.event_read is not None else self.action_read.at if self.action_read is not None else stack.at if stack is not None else juezhi.at if juezhi is not None else self.entry.clock()
  c=copy.deepcopy(self.context);p=self.attacker
  c.update(scope=self.scope,powers=dict(powers),now=now,root=0,phase=0,flow=self.flow,
   generation=p.generation,ordinal=0,event_id=event_id,attacker=p.actor,
   attacker_generation=p.generation,attacker_is_enemy=p.before.get('enemy',True)if self.environment_source is not None else True,attacker_is_player=False,
   attacker_position=p.physical,incoming_damage=damage,damage=damage,incoming_source_is_other=True,
   target=p.actor,target_generation=p.generation,target_alive=True,target_is_enemy=p.before.get('enemy',True)if self.environment_source is not None else True,
   target_is_player=False,target_is_boss=self.registry.private,target_position=p.physical,
   target_powers={0:tuple(p.before['hp'])},target_hp_before=tuple(p.before['hp']),
   distance=math.dist(self.position[:3],p.physical[:3]),distance_cm=math.dist(self.position[:3],p.physical[:3]),
   target_count=1,target_player_count=0,player_target_count=0,
   fact_origins=dict(incoming='sealed actual NPC owner/registry and complete original damage quote',
    attacker_generation='current public spawn generation or private object lifetime',
    incoming_hit_count='actual original complete quote hit rows;not fabricated attack count'))
  from native_dungeon_shenguhong import ShenguhongHit
  source=self.environment_source
  c['incoming_unblockable']=source is not None and type(source.proposal)is ShenguhongHit and source.proposal.unblockable_basic_chain
  c['fact_origins']['incoming_unblockable']='validated document source and exact Shen five-hit skill/job'
  c['incoming_front']=None;c['block_success']=None;c['incoming_is_attack']=False
  c['attack_distance']=c['distance_cm'];c['hit']=False
  if self.entry.profile['id']==6:
   c['native_angry_stance']=self.entry._buff(self._base_state,self.entry.actor,110100,now)
  if self.entry.profile['id']in(7,13):
   marker=121180 if self.entry.profile['id']==7 else 150011
   c['native_healing_stance']=self.entry._buff(self._base_state,self.entry.actor,marker,now)
  if self._facing is not None:
   dx=p.physical[0]-self.position[0];dy=p.physical[1]-self.position[1]
   c['incoming_front']=math.cos(self._facing)*dx+math.sin(self._facing)*dy>=0
   c['fact_origins']['incoming_front']='actual current owned pose angle;LOCAL front half-plane'
   if self._facing_observation is not None:
    observation=self._facing_observation
    c['fact_origins']['incoming_front']='LOCAL last original facing observation held to action boundary;history endpoint front half-plane'
    c['incoming_front_observation']=dict(sample_received_ns=observation['sample_received_ns'],
     observed_position=observation['observed_position'],action_received_ns=self.action_read.boundary.received_ns,
     position_policy='observed native pose is distinct from interpolated action endpoint')
  if not preview and self.attack_quote is not None:
   hits=self.attack_quote['hits'];connected=[h for h in hits if h.get('hit')is True]
   c['incoming_is_attack']=bool(connected);c['block_success']=any(h.get('blocked')is True for h in connected)
   c['hit']=bool(connected);c['block_success_proven']=c['block_success']
   c['incoming_ordinary']=bool(connected);c['incoming_hit_count']=len(connected)
   c['incoming_hits']=copy.deepcopy(hits)
   if self.player_source is None:
    from native_dungeon_control import ordinary_npc_control
    from native_dungeon_heart_sword import HeartSword
    from heart_sword_content import GUARD_CONTROLS,MAPS,panel_maps
    heart=self.owner.document_mechanics if self.registry.private and (self.scope[1] in MAPS or self.scope[1] in panel_maps()) else None
    heart_launch=(type(heart)is HeartSword and self.skill in GUARD_CONTROLS and p.actor in heart.launch.jobs
     and heart.launch.jobs[p.actor]['skill']['skill_id']==self.skill)
    c['incoming_control_ordinary']=bool(connected)and self.registry.private and self.environment_source is None and(heart_launch or ordinary_npc_control(
     self.scope[1],p.before.get('row',{}).get('boss_id'),self.skill))
    c['fact_origins']['incoming_control_ordinary']='LOCAL exact existing dungeon knee/water control source and complete actual hit quote; scripted or unknown controls are not ordinary'
    if heart_launch:c['fact_origins']['incoming_control_ordinary']=f'original{self.skill} control at actual heart guard and active owned motion job; LOCAL schedule'
   if self.attack_quote.get('environmental')is True:
    c.update(incoming_is_attack=False,incoming_ordinary=False,incoming_hit_count=0,
        block_success=False,block_success_proven=False,counterable=False)
  # Native control immunity/elite/armor never inferred from missing fields.
  for source,key in(('is_elite','target_is_elite'),('super_armor','target_super_armor'),('control_immune','target_control_immune')):
   if type(p.before.get(source))is bool:c[key]=p.before[source]
  from native_career_owner_facts import augment as actual_facts
  c=actual_facts(self.owner,self.entry,c,incoming_source=self.environment_source)
  if self.player_source is not None:
   from native_player_combat_incoming import augment_player_source
   if self._facing is not None:c['original_native_facing_radians']=self._facing
   # 目标仍是已发表的真人本体；可信驱影的来袭距离/前后方最后投影，
   # 不被通用目标事实再覆盖成本体坐标，也不改变反击的目标身份。
   c=augment_player_source(self.player_source,c,attack_quote=None if preview else self.attack_quote)
  if self.attack_quote is not None and self.attack_quote.get('environmental')is True:
   c.update(counterable=False,incoming_is_attack=False,incoming_ordinary=False)
  c['attacker_control_immune']=c.get('target_control_immune')
  from native_player_combat_daosheng_wuqu import incoming_facts as daosheng_wuqu_facts
  c=daosheng_wuqu_facts(self,c)
  from native_career_guard_owner import incoming as guard_facts
  c=guard_facts(self.owner,self.entry,c,quote=self.attack_quote if not preview else None)
  from native_career_team_effects import incoming as team_incoming
  c=team_incoming(self.owner,self.entry,c)
  if self.player_source is None:
   from native_career_counter_owner import incoming_facts as counter_facts
   c=counter_facts(self.owner,self.entry,c,skill=self.skill,
    quote=self.attack_quote if not preview else None,state=self._base_state,incoming_source=self.environment_source)
  if self.attack_quote is not None and self.attack_quote.get('environmental')is True:
   c.update(counterable=False,incoming_is_attack=False,incoming_ordinary=False,
       block_success=False,block_success_proven=False)
  from native_taibai_yanhui import incoming_facts as yanhui_incoming_facts
  c=yanhui_incoming_facts(self,c)
  return c

 def pre_quote_stats(self,combatant):
  """Apply defense/tenacity before NPC damage arithmetic, discard all actions."""
  self._validate_owner()
  if(combatant.actor_id!=self.entry.actor or(combatant.hp,combatant.max_hp)!=dict((i,(v,m))for i,v,m in self.before_powers)[0]
     or point(combatant.position)!=self.position):raise ValueError('Original defender snapshot changed')
  c=self._facts(dict((i,(v,m))for i,v,m in self.before_powers),0,'career-pre-stat',preview=True)
  builder=Builder(self.entry.profile,self._base_state,c);builder.add('incoming');mods=builder.finish().modifiers
  from native_career_guard_owner import modifiers as guard_modifiers
  mods=guard_modifiers(self.owner,self.entry,c,mods)
  from native_wanxiang_guard_counter import pre_quote_values as wanxiang_guard_values
  mods=wanxiang_guard_values(self,mods,c)
  from native_tianxiang_team_source import incoming_values as tianxiang_team_values
  mods=tianxiang_team_values(self,c,mods)
  if c['incoming_unblockable']:mods['block_chance_override']=0.
  stats=combatant.stats;fields={}
  aliases={'external_defense':'physical_def_multiplier','internal_defense':'neigong_def_multiplier'}
  for key in('external_defense','internal_defense','tenacity','internal_avoid_level'):
   factor=_num(mods.get(key+'_multiplier',mods.get(aliases.get(key),1)),key+' multiplier')
   fields[key]=min(2**31-1,getattr(stats,key)*factor)
  for mod,key in(('tenacity_add','tenacity'),('evasion_add','evasion_rate'),('block_add','block_rate')):
   if mod in mods:fields[key]=max(0,min(2**31-1,fields.get(key,getattr(stats,key))+_num(mods[mod],mod,-10,100)))
  self.stat_projection=dict(modifiers=mods,before=repr(combatant.stats),after=repr(replace(stats,**fields)))
  return replace(combatant,stats=replace(stats,**fields))

 def quote_arguments(self):
  """Typed pre-HP NPC overrides from this exact owned preview only."""
  self._validate_owner()
  if self.stat_projection is None:raise ValueError('Incoming defense preview required before arguments')
  mods=self.stat_projection['modifiers']
  overrides={key:mods[key]for key in ('block_chance_override','hit_chance_override')if key in mods}
  if not overrides:return {}
  from native_career_damage_modifiers import bind_incoming
  token=bind_incoming(overrides,
   attacker=self.attacker.actor,defender=self.entry.actor,skill=self.skill,
   scope=self.scope,flow=self.flow,generation=self.attacker.generation)
  return dict(incoming_modifiers=token)

 def attach_npc_quote(self,plan):
  """Exact completed original NPC quote, including all unclipped leaf hits."""
  self._validate_owner()
  from native_conglong_targetability import active_entry
  if active_entry(self.entry,self.scope,self.entry.clock()):
   from native_dungeon_damage import DamageRejected
   raise DamageRejected('conglong_wuchen_untargetable_to_others')
  if self.event_read is not None:raise ValueError('历史普通招式仍须原朝向/反击完整批次，不接受环境路径')
  if self.stat_projection is None:raise ValueError('Career defense stats must be projected before original NPC quote')
  if not isinstance(plan,dict)or plan.get('incoming_complete')is not True or plan.get('incoming_quote_mode')is not True:
   raise ValueError('Complete pre-HP-clamp NPC quote required')
  before=dict((i,(v,m))for i,v,m in self.before_powers)
  if(plan.get('caster')!=self.attacker.actor or plan.get('target')!=self.entry.actor
     or plan.get('skill_id')!=self.skill or tuple(plan.get('expected_hp',()))!=before[0]):raise ValueError('Original NPC attack identity/HP changed')
  hits=plan.get('hits')
  if not isinstance(hits,list)or not 1<=len(hits)<=255:raise ValueError('Actual bounded NPC hit rows required')
  total=sum(_integer(h.get('incoming_damage'),'actual leaf incoming')for h in hits)
  if min(2**31-1,total)!=_integer(plan.get('incoming_damage'),'actual total incoming'):raise ValueError('Original NPC total/leaf damage mismatch')
  if any(type(h.get('hit'))is not bool or type(h.get('blocked'))is not bool for h in hits):raise ValueError('Actual hit/block facts required')
  expected_block=self.stat_projection['modifiers'].get('block_chance_override')
  if expected_block is not None and any(h.get('block_chance')!=expected_block for h in hits):
   raise ValueError('Original NPC quote omitted bound guaranteed-block override')
  expected_hit=self.stat_projection['modifiers'].get('hit_chance_override')
  if expected_hit is not None and any(h['hit_chance']!=expected_hit for h in hits):
   raise ValueError('Original incoming quote omitted bound hit-chance override')
  self.attack_quote=copy.deepcopy(plan);return self

 def attach_environment_quote(self,plan):
  """已确认原AI技能来源、离线伤害参数的持续机关；没有普通招式格挡事实。"""
  self._validate_owner()
  before=dict((i,(v,m))for i,v,m in self.before_powers)
  if(self.stat_projection is None or plan.get('policy')!='offline-document-hazard-v1'
     or plan.get('environmental')is not True or plan.get('incoming_complete')is not True
     or plan.get('incoming_quote_mode')is not True or plan.get('caster')!=self.attacker.actor
     or plan.get('target')!=self.entry.actor or plan.get('skill_id')!=self.skill
     or tuple(plan['expected_hp'])!=before[0]):raise ValueError('Actual document hazard identity/HP changed')
  if sum(_integer(h['incoming_damage'],'hazard damage')for h in plan['hits'])!=plan['incoming_damage']:
   raise ValueError('Document hazard damage total differs')
  self.attack_quote=copy.deepcopy(plan);return self

 def attach_player_quote(self,plan):
  """已授权玩家的完整主击；与NPC共用未截断叶/格挡验证。"""
  if self.player_source is None:raise ValueError('真人报价缺少原Relation来源')
  from native_player_combat_incoming import attack_facts,preflight_snapshot,Unsupported
  if plan.get('skill_id')!=self.player_source.skill:
   raise ValueError('真人主击只接受已授权原技能子段')
  relation=self.player_source.relation
  from native_conglong_targetability import active_entry
  if active_entry(self.entry,self.scope,self.entry.clock()):
   raise Unsupported(('conglong_wuchen_untargetable_to_others',))
  result=preflight_snapshot(relation.target_snapshot,self.entry.clock(),dict(attack_facts(relation.root),incoming_quote=plan))
  if result['blocked']:raise Unsupported(result['blocked'])
  # 武曲盾的破盾反控须由原盾stage报价后检查；不会在这里猜测或取消护盾。
  if any(r!='bianfu_wuqu_break_requires_original_shield_quote'for r in result['required_quotes']):
   raise Unsupported(result['required_quotes'])
  return self.attach_npc_quote(plan)

 def _validate_owner(self,*,check_powers=True):
  from native_tianxiang_team_source import validate_incoming as tianxiang_team_validate
  tianxiang_team_validate(self)
  current=bind_registry(self.owner,self.entry,self.context)
  if self.event_read is None:
   from native_career_action_read import get as action_read
   if action_read(self.entry,self.context)is not self.action_read:raise ValueError('Career incoming action boundary changed')
   if self._facing_observation is not None and self.action_read.observation.facts()!=self._facing_observation:
    raise ValueError('Career incoming original facing observation changed')
  if current.scope!=self.scope or profile_fingerprint(self.entry.profile)!=self.profile_sha256:raise ValueError('Career incoming owner changed')
  if self.shared_npc_source is not None:
   from native_longshou_party_incoming import validate_source
   validate_source(self.shared_npc_source,registry=current,check_snapshots=check_powers)
  elif self.player_source is not None:
   from native_player_combat_incoming import validate_source
   validate_source(self.player_source,check_snapshots=check_powers)
   if check_powers:validate_target(self.attacker)
  elif self.environment_source is None:validate_target(self.attacker)
  else:
   from native_dungeon_incoming_source import validate as validate_source
   validate_source(self.environment_source,registry=current,check_proposal=check_powers)
  if self.event_read is not None:self.event_read.validate(self.entry)
  elif check_powers and self._actual_powers()!={i:(v,m)for i,v,m in self.before_powers}:raise ValueError('Career incoming original powers changed')
  if self.entry.state!=self._before_live_state:raise ValueError('Career incoming original ledger changed')
  return True

 def quote_damage(self,scope,event_id,damage,powers,*,expected_hp):
  self._validate_owner();_integer(damage,'damage')
  if(self.attack_quote is None or scope!=self.scope or damage!=self.attack_quote['incoming_damage']
     or _freeze(powers)!=self.before_powers or tuple(expected_hp)!=dict((i,(v,m))for i,v,m in self.before_powers)[0]):
   raise ValueError('Career stage must precede Bianfu/God with original HP/damage')
  if type(event_id)is not str or not 1<=len(event_id)<=256:raise ValueError('Bounded original incoming event ID required')
  receipt=(scope,self.attacker.actor,self.attacker.generation,event_id)
  if receipt in getattr(self.entry,'_career_incoming_receipts',{}):raise ValueError('Career incoming event already committed')
  c=self._facts(powers,damage,event_id)
  if self.player_source is not None and self.entry.profile['id']==0:
   from native_career_counter_owner import guard
   at=self.attack_quote['quoted_at']
   self.player_guard=guard(self.owner,self.entry,c,state=self._base_state,at=at)
   c['shangshan_player_guard_owned']=self.player_guard is not None
   if self.player_guard is not None:c['now']=at
  builder=Builder(self.entry.profile,self._base_state,c)
  builder.add('incoming');batch=builder.finish();mods=batch.modifiers
  incoming_actions=batch.actions
  if self.player_source is not None:
   from native_player_combat_incoming import check_actions
   from native_player_combat_counter import split_actions
   incoming_actions=split_actions(incoming_actions,self.attacker.actor)
   if self.entry.profile['id']==5:
    from native_player_combat_baohun import split_actions as split_baohun
    incoming_actions=split_baohun(self,incoming_actions,c)
   if self.entry.profile['id']==3:
    from native_player_combat_gaibang_counter import split_actions as split_drinking
    incoming_actions=split_drinking(self,incoming_actions,c)
   if self.entry.profile['id']==13:
    from native_player_combat_wanxiang_counter import split_actions as split_wanxiang
    incoming_actions=split_wanxiang(self,incoming_actions,c)
   if self.entry.profile['id']==4:
    from native_player_combat_baoyu import split_actions as split_baoyu
    incoming_actions=split_baoyu(self,incoming_actions,c)
   if self.entry.profile['id']==7:
    from native_player_combat_tianxiang_threshold import split_actions as split_threshold
    incoming_actions=split_threshold(self,incoming_actions,c)
   if self.entry.profile['id']==9:
    from native_player_combat_yihua_huajian import split_actions as split_huajian
    incoming_actions=split_huajian(self,incoming_actions,c)
   check_actions(incoming_actions,actor=self.entry.actor,source_actor=self.attacker.actor)
  from native_zhenpai_combat import immune_control as town_control_immunity
  from native_zhenwu_visual_resources import SHANGSHAN_COUNTER_ARMOR,counter_attacker_buff
  if (town_control_immunity(self.entry,self._base_state,c['now'])
      or counter_attacker_buff(self.entry,self._base_state,SHANGSHAN_COUNTER_ARMOR,c['scope'],c['now'])):
   mods['immune_control']=True
  if 'incoming_damage_override'in mods:
   remaining=mods['incoming_damage_override'];_integer(remaining,'final override')
  else:
   factor=1
   if self.shared_npc_source is not None:
    from native_longshou_party_combat import incoming_multiplier
    factor*=incoming_multiplier(self.shared_npc_source,c['now'])
   from native_career_target_conditions import values as target_conditions
   factor*=target_conditions(self.entry,self.attacker.actor,registry=self.registry,incoming_source=self.environment_source,
    context=self.context if '_leizang_stack_read' in self.context or '_juezhi_event_read' in self.context else None).get('outgoing_damage_multiplier',1)
   for name in('incoming_damage_multiplier','damage_taken_multiplier','damage_multiplier'):
    if name in mods:factor*=_num(mods[name],name,0,1)
   remaining=math.floor(damage*factor)
   if 'incoming_damage_flat_absorb'in mods:remaining=max(0,remaining-_integer(mods['incoming_damage_flat_absorb'],'flat absorb'))
  if c['team_liyuan_ward_active']and c.get('pierces_immunity')is False:
   remaining=0;mods['team_liyuan_source']=c['team_liyuan_source']
   mods['immune_control']=True # 离渊护体原文同时保护阵内小队成员免伤与免控。
   mods['liyuan_prevent_dingli_damage']=True
  if c['conglong_team_mowu_sources']and c['incoming_is_attack']and c['incoming_source_is_other']:
   remaining=0;mods['conglong_team_mowu_sources']=c['conglong_team_mowu_sources']
  if remaining>damage:raise ValueError('Career defense increased incoming damage')
  for action in batch.actions:
   if action['kind']=='prevent_damage':
    remaining=0
    if action.get('feature')=='liyuan.ward':mods['liyuan_prevent_dingli_damage']=True
   elif action['kind']=='cancel_incoming_damage':
    remaining=max(0,remaining-_integer(action.get('amount'),'cancelled damage'))
    if self.entry.profile['id']==3 and action.get('cause_skill')==13110001:
     mods['gaibang_drinking_prevent_dingli_damage']=True
    if self.entry.profile['id']==1 and action.get('cause_skill')in(16102001,16130002):
     mods['taibai_counter_prevent_dingli_damage']=True
   elif (self.player_source is None and action['kind']=='prevent_control'
         and action.get('feature')=='shangshan.guard'):
    mods['shangshan_counter_prevent_dingli_damage']=True
  after=batch.apply_to_state(self._base_state)
  if self.player_source is not None and hasattr(self,'wanxiang_counter'):
   from native_player_combat_wanxiang_counter import continuation
   continuation(self,after)
  actions=[];diagnostics=[]
  for item in incoming_actions:
   action=copy.deepcopy(item);kind=action['kind']
   if action.get('source_root')==0:
    source=action.get('cause_skill',action.get('original_source_root'))
    if type(source)is int and source in self.entry.profile.get('skills',()):action.update(source_root=source,trigger_root=0)
   if kind in MATH_ACTIONS:continue
   if self.action_owner is PrimitiveOwner and(kind in DIAGNOSTIC or(kind=='counter_skill_request'and action.get('no_extra_damage_guessed')is True)):
    diagnostics.append(action);continue
   if self.action_owner is PrimitiveOwner and action.get('source_root',0)<=0:
    diagnostics.append(dict(action,unexecuted_reason='explicit learned effect source unavailable;not guessed'))
    continue
   actions.append(action)
  if self.player_source is not None and c['hit']:
   from native_zhenwu_mechanics import applies_longzhu_external_defense
   root=self.player_source.relation.root
   if applies_longzhu_external_defense(root,self.skill):
    actions.append(dict(kind='target_stat_modifier',feature='longzhu.external_defense',target=self.entry.actor,
     seconds=6,modifiers={'external_defense_multiplier':.91},source_root=root))
  counter=None;qctx=c
  if self.event_read is not None:
   qctx=dict(c,store_draft=copy.deepcopy(self.event_read.store),_career_allocator_start=self.event_read.serial,
    _career_initial_cooldowns=self.event_read.cooldowns)
  environmental=self.attack_quote.get('environmental')is True
  if self.action_owner is not PrimitiveOwner and not(self.player_source is not None and self.entry.profile['id']in(3,13)):
   if self.entry.profile['id']==5:
    from native_wudu_baohun_incoming import prepare as prepare_counter,compose_action as compose_counter
   elif self.entry.profile['id']==13:
    from native_wanxiang_guard_counter import prepare as prepare_counter,compose_action as compose_counter
   else:
    from native_career_counter_owner import prepare as prepare_counter,compose_action as compose_counter
   counter=prepare_counter(self,batch,after,c,actions)if not environmental else None
   if counter is not None:
    if self.entry.profile['id']not in(5,13):
     from native_career_counter_motion import prepare as prepare_counter_motion
     counter=prepare_counter_motion(counter,event_id=event_id)
    # 反击提案已签名。玩家命中的减益在独立草稿上合入，不能改写提案或向元组追加动作。
    after=copy_transient_state(counter.state) if self.player_source is not None else counter.state
    actions=list(counter.actions)
    qctx=dict(c,powers={i:(v,m)for i,v,m in batch.after_powers},store_draft=counter.store,
     _career_original_rng_after=counter.rng_after)
    qctx['powers'].update(counter.powers)
    jiuchi=None
    if self.entry.profile['id']==13:
     jiuchi=counter.jiuchi
    elif self.registry.private:
     from native_dungeon_combat import begin as begin_jiuchi
     jiuchi=begin_jiuchi(self.owner,self.owner.store.state)
    if jiuchi is not None:
     from native_dungeon_heloumingyue_combat import Combat as HeloumingyueCombat
     if type(jiuchi)is HeloumingyueCombat:jiuchi.authorize_incoming(c['_heloumingyue_hit'])
     qctx['store_draft']=copy.deepcopy(counter.store)
     if self.entry.profile['id']!=13 and counter.quotes:
      from native_dungeon_combat import advance
      document_rng=copy.deepcopy(self.owner.rng);document_rng.setstate(counter.rng_after)
      advance(jiuchi,qctx['store_draft'],c['event_id']+':owned-counter',[q['damage_plan']for q in counter.quotes],document_rng)
      qctx['_career_original_rng_after']=document_rng.getstate()
     qctx['_jiuchi_combat']=jiuchi
  from native_wanxiang_team_source import absorb as wanxiang_team_absorb
  after,remaining=wanxiang_team_absorb(self.entry,after,c,remaining)
  if self.player_source is not None:
    from native_player_combat_skills import SHENWEI_TIGER,SHENWEI_ARROW,TANGMEN_XINGYU,TAIBAI_POXUE,CHANGSHENG_BLOOD,TAIBAI_YULUO
    if self.player_source.relation.root==SHENWEI_TIGER:
     from native_shenwei_player_armor import update_receiver_state
     update_receiver_state(self.player_source,c,after,self.attack_quote['quoted_at'])
    elif self.player_source.relation.root==SHENWEI_ARROW:
     from native_shenwei_player_armor import consume_pojun_armor
     consume_pojun_armor(self.player_source.relation,self.player_source.skill,
      self.player_source.relation.target_snapshot.state,after,self.attack_quote['quoted_at'],hit=c['hit'])
    elif self.player_source.relation.root==TANGMEN_XINGYU:
     from native_career_internal_injury import apply_player_xingyu
     apply_player_xingyu(self.player_source,c,after,self.attack_quote['quoted_at'])
    elif self.player_source.relation.root==19290001:
     from native_player_combat_shendao_zhuo import update_receiver_state
     update_receiver_state(self.player_source,c,after,self.attack_quote['quoted_at'])
    elif self.player_source.relation.root==TAIBAI_POXUE:
     from native_taibai_player_poxue import update_receiver_state
     actions.extend(update_receiver_state(self.player_source,c,after,self.attack_quote['quoted_at']))
    elif self.player_source.relation.root==TAIBAI_YULUO:
     from native_player_combat_taibai_area import update_receiver_state
     actions.extend(update_receiver_state(self.player_source,c,after,self.attack_quote['quoted_at']))
    elif self.player_source.relation.root==CHANGSHENG_BLOOD:
     from native_player_combat_changsheng_blood import update_receiver_state
     update_receiver_state(self.player_source,c,after,self.attack_quote['quoted_at'])
  fx=self.action_owner.prepare_actions(self.owner,self.entry,actions,after,qctx,
   registry=self.registry,cooldowns=self.owner.cooldowns if hasattr(self.owner,'cooldowns')else None)
  if counter is not None:fx=compose_counter(counter,fx)
  real=_real_actions(fx)
  if real and self.attack_quote.get('document_receipt')is not None:
   fx=self.action_owner.with_document_receipt(fx,self.attack_quote['document_receipt'])
  if not real and type(fx)is not primitive.Effects:raise TypeError('Known sealed ActionOwner or primitive proposal required')
  deferred=tuple([*copy.deepcopy(fx.unexecuted_deferred if real else fx.deferred),*diagnostics])
  required=[a for a in deferred if a['kind']in REQUIRED_DEFERRED or(a['kind']=='sequence_request'and a.get('local_fallback_coefficient_root'))or(a['kind']=='entry_branch'and a.get('local_coefficient_root'))]
  if required and self.strict_deferred:raise Deferred(required)
  packets=tuple(fx.primitive.packets if real else())+tuple(fx.packets)
  if any(type(p)is not bytes for p in packets):raise ValueError('Pre-Store effect packet encoding required')
  working=_powers(powers);working.update(batch.power_changes())
  for i,pair in dict(fx.power_changes if real else()).items():
   if i not in working or pair[1]!=working[i][1]or working[i][0]==0 and i==0 and pair[0]>0:raise ValueError('Action owner changed maximum or revived HP0')
   working[i]=tuple(pair)
  changes=tuple((i,*p)for i,p in sorted(working.items())if tuple(p)!=tuple(powers[i]))
  t=Transition(_SEAL,object(),self,scope,event_id,receipt,self.before_powers,tuple(expected_hp),
   damage,remaining,remaining,batch,fx,changes,packets,_blob(mods),deferred,'')
  # 原来袭流水线会用同一份资源校验本阶段，再把变化交给下一阶段。
  return replace(t,payload_sha256=_fingerprint(t))

 def validate(self,t,current_powers,*,_after_store=False):
  if type(t)is not Transition or t.seal is not _SEAL or t.controller is not self or t.policy!=POLICY:raise ValueError('Sealed career incoming transition required')
  self._validate_owner(check_powers=not _after_store)
  if _freeze(current_powers)!=t.before_powers or _fingerprint(t)!=t.payload_sha256:raise ValueError('Career incoming transition/resources changed')
  if t.receipt in getattr(self.entry,'_career_incoming_receipts',{}):raise ValueError('Career incoming already committed')
  # Batch 校验只读作用域和资源。只有用到可独立撤销的队友减伤时才重投影事实。
  if not _after_store:
   modifiers=t.modifiers
   if 'team_liyuan_source'in modifiers or 'conglong_team_mowu_sources'in modifiers:
    facts=self._facts(current_powers,t.original_damage,t.event_id)
    if 'team_liyuan_source'in modifiers and _blob(facts.get('team_liyuan_source'))!=_blob(modifiers['team_liyuan_source']):
     raise ValueError('队友离渊阵源在受击提交前已撤销')
    if 'conglong_team_mowu_sources'in modifiers and _blob(facts['conglong_team_mowu_sources'])!=_blob(modifiers['conglong_team_mowu_sources']):
     raise ValueError('从龙陌雾队友来源在受击提交前改变')
  t.batch.validate(self.entry.profile,self._base_state,dict(scope=self.scope,powers=current_powers))
  if _after_store and _real_actions(t.effects):
   # Public merge_state validates seal/payload/profile/generation/RNG without
   # requiring the now-committed Store to equal the pre-Store snapshot.
   self.action_owner.merge_state(t.effects,self.entry.state)
  else:self.action_owner.validate(t.effects,cooldowns=getattr(self.owner,'cooldowns',None))
  validate_native_instances(t.effects.state,self.entry.actor)
  return True

 def precompose(self,t,other_states=()):
  """Run BEFORE Store with Bianfu aux proposals; reject native allocator reuse."""
  states=[t.effects.state,*other_states]
  combined=compose(t.effects.before_state,states)
  validate_native_instances(combined,self.entry.actor);return combined

 def commit(self,t,current_powers):
  """Pipeline callback after Store: receipt only, never overwrite Entry state."""
  if self.event_read is not None:raise ValueError('历史职业来袭只能由完整窗口在唯一Store成功后安装')
  self.validate(t,current_powers,_after_store=True)
  receipts=getattr(self.entry,'_career_incoming_receipts',None)
  if receipts is None:receipts=OrderedDict();self.entry._career_incoming_receipts=receipts
  receipts[t.receipt]=dict(token=t.token,installed=False)
  while len(receipts)>512:receipts.popitem(last=False)
  return t.power_changes()

 def merge_store_proposal(self,t,proposed,*,death_owner_prepared=()):
  """BEFORE Store: compose derived private HP/travel with final pipeline HP.

  HP/MP/XP action changes are already in Transition.power_changes and hence
  the pipeline. Remaining private travel paths are merged, never overwritten.
  A non-disjoint self-heal/final-HP conflict is explicit before any write.
  """
  if not _real_actions(t.effects):return copy_store_draft(proposed)
  from native_career_state_patch import make,apply
  p=t.effects;out=copy_store_draft(proposed)
  out.travel=apply({'travel':out.travel},make({'travel':p.store_patch_base.travel},
   {'travel':p.after_store_state.travel}))['travel']
  before=dict(powers=p.store_patch_base.powers,travel=p.store_patch_base.travel)
  after=dict(powers=p.after_store_state.powers,travel=p.after_store_state.travel)
  view=dict(powers=out.powers,travel=out.travel)
  try:check=apply(view,make(before,after))
  except ValueError as exc:raise Deferred([dict(kind='heal_target',reason='combined incoming HP requires explicit ActionOwner Store rebasing')])from exc
  if check!=view:raise ValueError('ActionOwner touched Store paths not composed before commit')
  required={d['receipt']for d in p.death_requests if d['private']}
  if not required<=set(death_owner_prepared):
   raise Deferred([dict(kind='counter_attack',reason='existing private death/reward owner must prepare journal before Store',receipts=sorted(required))])
  self.action_owner.validate_store_draft(p,out,death_owner_prepared=death_owner_prepared)
  return out

 def with_reward_rng(self,t,draft):
  """Reseal only the existing reward owner's staged RNG continuation."""
  self.validate(t,dict((i,(v,m))for i,v,m in t.before_powers))
  if not _real_actions(t.effects):raise ValueError('Real ActionOwner required for private death journal')
  fx=self.action_owner.with_owner_rng(t.effects,draft)
  result=replace(t,effects=fx,payload_sha256='')
  result=replace(result,payload_sha256=_fingerprint(result))
  self.validate(result,dict((i,(v,m))for i,v,m in result.before_powers));return result

 def compose_auxiliary(self,t,prepared):
  """Reseal exact approved BF target/state writes BEFORE the shared Store.

  Controller and pipeline receipts remain unchanged. The caller replaces the
  sealed stage with this returned transition; no Entry/target is installed.
  """
  self.validate(t,dict((i,(v,m))for i,v,m in t.before_powers))
  if not _real_actions(t.effects):
   self.validate_auxiliary_target_overlap(t,[r.actor for b in prepared for r in b.targets])
   self.precompose(t,[b.state_after for b in prepared]);return t
  fx=t.effects
  for b in prepared:fx=self.action_owner.precompose_bianfu(fx,b)
  result=replace(t,effects=fx,payload_sha256='')
  result=replace(result,payload_sha256=_fingerprint(result))
  self.validate(result,dict((i,(v,m))for i,v,m in result.before_powers));return result

 def compose_event_auxiliary(self,t,prepared):
  if self.event_read is None or not _real_actions(t.effects):raise ValueError('原职业窗口ActionsProposal必需')
  self.validate(t,dict((i,(v,m))for i,v,m in t.before_powers))
  fx=t.effects
  for b in prepared:fx=self.action_owner.compose_event_bianfu(fx,b)
  result=replace(t,effects=fx,payload_sha256='');result=replace(result,payload_sha256=_fingerprint(result))
  self.validate(result,dict((i,(v,m))for i,v,m in result.before_powers));return result

 def precompose_yaoshi_lifesteal(self,t,heal):
  self.validate(t,dict((i,(v,m))for i,v,m in t.before_powers))
  if not _real_actions(t.effects):raise ValueError('药师吸血要求实际ActionOwner')
  fx=self.action_owner.precompose_yaoshi_lifesteal(t.effects,heal)
  result=replace(t,effects=fx,payload_sha256='');result=replace(result,payload_sha256=_fingerprint(result))
  self.validate(result,dict((i,(v,m))for i,v,m in result.before_powers));return result

 def precompose_mingyu_hit(self,t,boss,heal,hp,receipt):
  before={i:(v,m)for i,v,m in t.before_powers}
  self.validate(t,before)
  if not _real_actions(t.effects):raise ValueError('明玉命中要求实际ActionOwner')
  fx=t.effects
  if heal is not None:
   fx=self.action_owner.precompose_dungeon_npc_recovery(fx,boss,*heal,receipt,'yaoyue_mingyu_heal')
  if hp is not None:
   powers=dict(fx.after_store_state.powers);powers[0]=hp
   fx=self.action_owner.with_projected_powers(fx,powers)
  fx=self.action_owner.with_document_receipt(fx,receipt)
  result=replace(t,effects=fx,payload_sha256='');result=replace(result,payload_sha256=_fingerprint(result))
  self.validate(result,before);return result

 def precompose_jiuchi_death(self,t,draft):
  self.validate(t,{i:(v,m)for i,v,m in t.before_powers})
  if not _real_actions(t.effects):raise ValueError('久蚩死亡清场要求实际ActionOwner')
  fx=self.action_owner.precompose_jiuchi_death(t.effects,draft)
  result=replace(t,effects=fx,payload_sha256='');result=replace(result,payload_sha256=_fingerprint(result))
  self.validate(result,{i:(v,m)for i,v,m in result.before_powers});return result

 def precompose_heloumingyue(self,t,draft,hit,proof):
  self.validate(t,{i:(v,m)for i,v,m in t.before_powers})
  if not _real_actions(t.effects):raise ValueError('贺楼真实防御合并要求原ActionOwner')
  fx=self.action_owner.precompose_heloumingyue(t.effects,draft,hit,proof)
  result=replace(t,effects=fx,packets=tuple(fx.primitive.packets)+fx.packets,payload_sha256='')
  result=replace(result,payload_sha256=_fingerprint(result))
  self.validate(result,{i:(v,m)for i,v,m in result.before_powers})
  return result,copy.deepcopy(fx.after_store_state)

 def precompose_shichenzhou_death(self,t,draft):
  self.validate(t,{i:(v,m)for i,v,m in t.before_powers})
  if not _real_actions(t.effects):raise ValueError('释沉舟终局清场要求实际ActionOwner')
  fx=self.action_owner.precompose_shichenzhou_death(t.effects,draft)
  result=replace(t,effects=fx,payload_sha256='');result=replace(result,payload_sha256=_fingerprint(result))
  self.validate(result,{i:(v,m)for i,v,m in result.before_powers});return result

 def precompose_sister_death(self,t,removal):
  """妹妹退场凭据与当前话本致死来袭在提交前合并封印。"""
  from native_career_sister_owner import Proposal,SisterOwner
  self.validate(t,{i:(v,m)for i,v,m in t.before_powers})
  service=getattr(self.owner.c,'sister_owner',None)
  if(type(removal)is not Proposal or type(service)is not SisterOwner or removal.service is not service
     or service.owner is not self.owner or service.e is not self.entry or service.scope!=self.scope
     or removal.event!='remove' or not self.registry.private or removal.after_store_state.powers[0][0]!=0):
   raise ValueError('当前私有来袭的真实妹妹死亡退场提案必需')
  service.validate(removal)
  if not _real_actions(t.effects):raise ValueError('妹妹退场合并要求实际ActionOwner')
  fx=self.action_owner.with_document_receipt(t.effects,removal.token)
  result=replace(t,effects=fx,payload_sha256='');result=replace(result,payload_sha256=_fingerprint(result))
  self.validate(result,{i:(v,m)for i,v,m in result.before_powers});return result

 def validate_auxiliary_target_overlap(self,t,actor_ids):
  """Until common ActionOwner accepts prevalidated same-target patches."""
  if _real_actions(t.effects):
   overlap={p.actor for p in t.effects.targets}&set(actor_ids)
   if overlap:raise Deferred([dict(kind='counter_attack',reason='same-Store auxiliary target merge owner required',targets=sorted(overlap))])
  return True

 def install_after_store(self,t,*,target_nodes=None,death_owner_prepared=()):
  """Call after Bianfu aux install, before publishing final live power pairs."""
  if self.event_read is not None:raise ValueError('历史职业来袭只能由完整窗口在唯一Store成功后安装')
  row=getattr(self.entry,'_career_incoming_receipts',{}).get(t.receipt)
  if row is None or row['token']is not t.token:raise ValueError('Career incoming Store receipt missing')
  if row['installed']:raise ValueError('Career incoming effects already installed')
  if _fingerprint(t)!=t.payload_sha256:raise ValueError('Career incoming payload changed after Store')
  if target_nodes is None:
   target_nodes=({self.owner.boss['actor']:self.owner.boss}if self.registry.private and self.owner.boss else{})if self.registry.private else self.owner.state['mobs']
  if _real_actions(t.effects):
   result=self.action_owner.install_after_store(t.effects,cooldowns=getattr(self.owner,'cooldowns',None),
    merge=True,committed_store=self.owner.store.state,death_owner_prepared=death_owner_prepared)
   if not isinstance(result,dict):raise TypeError('Real ActionOwner install result required')
   if t.effects.before_world is not None:
    from native_career_state_patch import make,apply
    from native_career_image_subject_rebind import prepare_world_install,after_world_install
    new_world=apply(self.owner.state,make(t.effects.before_world,result['after_world_state']))
    image_rebind=prepare_world_install(self.owner,self.entry,new_world,source=t.effects)
    self.owner.state=new_world
    after_world_install(image_rebind)
  else:
   self.action_owner.install_after_store(t.effects,cooldowns=getattr(self.owner,'cooldowns',None),
    target_nodes=target_nodes,merge_state=True)
   result=dict(packets=t.packets,unexecuted_deferred=t.unexecuted_deferred,after_world_state=None,
    quotes=(),death_requests=(),power_changes=t.power_changes())
  row['installed']=True
  from native_player_combat_pojun_field import record as record_pojun_control
  record_pojun_control(self.owner,self.entry,t.batch.actions)
  if self.owner.store.state.powers.get(0,(1,1))[0]==0:
   from native_career_shendao_flaw import owner_death_installed
   owner_death_installed(self.owner,self.entry,committed_store=self.owner.store.state)
  from native_tianxiang_current_source import reduce_sushou_public_cooldown
  cooldown=reduce_sushou_public_cooldown(self.owner,self.entry,t.batch.actions)
  if cooldown:result=dict(result,packets=(*result['packets'],*cooldown))
  return result

def bind(owner,controller,context,**identity):return Controller(owner,controller,context,**identity)
