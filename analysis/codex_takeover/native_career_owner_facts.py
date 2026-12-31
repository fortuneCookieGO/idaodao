"""Read-only aliases and explicit local simulation facts from actual owners.

No UI selection becomes combat, no fake ally/image/sister/native status and no
effect/permission/Store/RNG mutation. Original metadata and offline NPC policy
have separate origins. Actual selected event operands alone claim ownership.
"""
import copy,math
from native_career_target_registry import bind,selected,within,point
from native_solo_team import SoloTeam
from native_raid_team import RaidTeam
from native_skill_event_modifiers import EventModifiers,require_complete
from native_career_puppet_bridge import PuppetBridge

POLICY='offline-actual-owner-facts-and-aliases-v1'
EVENT_OWNERS={
 (14114101,14114100,'CritRatio','Add','0.25'):('already_applied_features','fenghua.wuqu_crit'),
 (15305300,15305300,'CritRatio','Add','0.5'):('native_event_crit_groups',15305300),
 (19003200,19003200,'TotalDamage','Mul','1'):('native_event_damage_groups',19003200),
}

def _pair(value,name):
 if(type(value)not in(tuple,list)or len(value)!=2 or any(type(v)is not int for v in value)
    or not 0<=value[0]<=value[1]<2**31):raise ValueError('Actual owner '+name+' pair required')
 return tuple(value)

def _kind(target):
 node=target.before
 raw=(node.get('original_definition')or{}).get('attributes')
 if raw is None:raw=(node.get('row',{}).get('original_definition')or{}).get('attributes')
 symbol=raw.get('enumNpcType')if type(raw)is dict else None
 if symbol in('ET_NORMAL','ET_ELITE','ET_BOSS'):
  return symbol=='ET_ELITE',symbol=='ET_BOSS','original registered enumNpcType='+symbol
 elite=node.get('is_elite')if type(node.get('is_elite'))is bool else None
 boss=node.get('is_boss')if type(node.get('is_boss'))is bool else None
 return elite,boss,('actual registered explicit rank boolean;original enum unavailable'
     if elite is not None or boss is not None else None)

def _controls(e,scope,target,now,leases_by_target):
 """Same explicit local NPC rule as Effects; not original Native predicates."""
 node=target.before;armor=False;immune=False;origins=[]
 for key in('super_armor','superarmor'):
  if type(node.get(key))is bool:
   armor=armor or node[key];origins.append('registered explicit '+key)
 until=node.get('super_armor_until',0)
 if type(until)in(int,float)and math.isfinite(until)and now<until:
  armor=True;origins.append('registered super_armor_until lease')
 if type(node.get('control_immune'))is bool:
  immune=node['control_immune'];origins.append('registered explicit control_immune')
 from native_career_sequence_immunity import active as sequence_immunity_active
 for lease in leases_by_target.get(target.actor,()):
  if(tuple(lease.get('scope',()))!=scope
     or lease.get('generation')not in(None,target.generation)
     or not lease.get('sequence_owner')and now>=lease.get('until',0)):continue
  if not sequence_immunity_active(e,lease,now):continue
  if lease.get('kind')=='superarmor':armor=True;origins.append('owned same-generation superarmor lease')
  if lease.get('modifiers',{}).get('immune_control')==1:immune=True;origins.append('owned same-generation immunity lease')
 immune=immune or armor
 origin=('LOCAL existing offline NPC control simulation;no implicit armor/immunity;native original status unknown'
         +('; '+', '.join(origins)if origins else''))
 return armor,immune,origin

def event_ownership(e,context,event):
 """Exact filtered/condition-active operands only; selection alone grants none."""
 if event is None:return context
 from native_career_state_patch import clone_plain
 out=clone_plain(context)
 require_complete(event);identity=event.identity
 actual_row=context.get('effective_row',{}).get('id',context.get('phase'))
 if(identity.actor!=e.actor or identity.scope!=tuple(context['scope'])or identity.root!=context.get('root')
    or identity.target!=(context.get('target')or 0)or identity.flow!=context.get('flow')
    or identity.generation!=context.get('generation')or type(actual_row)is int and identity.skill!=actual_row):
  raise ValueError('Actual event fact identity changed')
 from native_knack_effects import expand_groups
 from native_knack_semantics import resources
 resources_=resources();provenance=[]
 for operand in event.operands:
  if(operand.group_id not in e.profile.get('_knack_deco_groups',())
     or operand.row_id not in expand_groups([operand.group_id])
     or not set(expand_groups([operand.group_id]))<=set(e.profile.get('deco_ids',()))):
   raise ValueError('Event ownership requires actual committed physical source')
  tail=resources_['tails'][str(operand.row_id)];frames=tail['functions']['PreCastFunc']['frames']
  frame=next((f for f in frames if f['index']==operand.frame),None)
  if frame is None or not 0<=operand.operation<len(frame['operations']):raise ValueError('Actual event original frame unavailable')
  op=frame['operations'][operand.operation]
  if(op['operation_name']!='ModifyEventSkill'or tuple(a['value']for a in op['arguments'])!=operand.arguments
     or tuple(a['flag']for a in op['arguments'])!=operand.flags
     or operand.arguments[:3]!=(operand.property,operand.mode,operand.value)):
   raise ValueError('Actual event operand provenance changed')
  key=(operand.row_id,operand.group_id,operand.property,operand.mode,operand.value)
  owner=EVENT_OWNERS.get(key)
  if owner is None and(operand.property,operand.mode)==('CritRatio','Add'):
   owner=('native_event_crit_groups',operand.group_id)
  if owner is None and(operand.property,operand.mode)==('ReadingTime','Replace'):
   owner=('native_event_reading_groups',operand.group_id)
  if owner:
   field,value=owner;out[field]=list(dict.fromkeys((*out.get(field,()),value)))
   if operand.row_id==19003200:
    out['already_applied_features']=list(dict.fromkeys((*out.get('already_applied_features',()),'knack.50603')))
   if operand.property=='ReadingTime':out['native_event_reading_ms']=event.reading_ms
  provenance.append(dict(row=operand.row_id,group=operand.group_id,frame=operand.frame,operation=operand.operation,
   property=operand.property,mode=operand.mode,value=operand.value,
   ownership_field=owner[0]if owner else None,ownership_value=owner[1]if owner else None))
 out['original_event_ownership']=provenance
 out.setdefault('fact_origins',{})['original_event_ownership']='exact actual filtered EventModifiers original selected frame/operand;not merely selected Knack'
 return out

def augment(owner,e,context,*,row=None,event_modifiers=None,incoming_source=None,planning_player_target=None,
            detached=False,nearby_by_pose=None):
 """Build the owner facts, reusing the caller's scratch context when detached."""
 from native_career_state_patch import clone_plain
 out=context if detached else clone_plain(context)
 if e.profile.get('_description_semantics_enabled')is not True:return out
 from native_career_event_read import values
 state,now,_=values(e,out)
 scope=out.get('scope');registry=bind(owner,e,out);position=point(out.get('position'))
 if incoming_source is not None:
  from native_dungeon_incoming_source import validate as validate_source
  validate_source(incoming_source,registry=registry)
 if type(now)not in(int,float)or not math.isfinite(now):raise ValueError('Actual owner fact clock invalid')
 origins=out.setdefault('fact_origins',{});kinds=out.setdefault('fact_kinds',{});unknown=out.setdefault('fact_unknowns',{})
 leases_by_target={}
 for lease in(state or{}).get('status',{}).get('career_effect_leases',{}).values():
  leases_by_target.setdefault(lease.get('target'),[]).append(lease)
 # Fresh physical sample,CAS/Store remain original caller's responsibility;
 # this read helper neither samples an unbound native process nor installs it.
 if row is not None:
  from native_skill_event_modifiers import _reachable
  from native_bianfu_entry import owns_cancel_phase
  root=out.get('root')
  if(type(row)is not dict or root not in e.profile.get('skills',())
     or not (_reachable(e,root,row.get('id')) or owns_cancel_phase(e,out,row))):
   raise ValueError('Effective row must belong to actual learned root closure')
  from native_career_state_patch import clone_plain
  out['effective_row']=clone_plain(row)
  from native_career_phase_sources import resolution
  leaves,_=resolution(e,row)
  if len(leaves)>1:raise ValueError('Actual skill alias needs single original damage leaf')
  out['actual_skill_id']=leaves[0]if leaves else row['id']
  origins['effective_row']='actual owner-supplied current projected root/phase row;no child permission granted'
  origins['actual_skill_id']='single original current row/compiled unconditional Logic damage leaf or actual visual row'
 target=None
 from native_career_entity_runtime import friend_target
 friend=friend_target(owner,e,out.get('root'),out.get('target')or 0,flow=out.get('flow'))
 if friend is not None:
  out.update(target_position=friend['position'],target_generation=friend['generation'],target_hp_before=tuple(friend['hp']),
   target_hp=tuple(friend['hp']),target_alive=True,target_is_enemy=False,target_is_player=False,target_is_boss=False,target_is_elite=False)
  origins['target_hp_before']=origins['target_hp']=friend['source']+';owned friend only,not hostile damage authority'
 elif out.get('target'):
  if incoming_source is not None and out['target']==incoming_source.actor:target=incoming_source
  elif planning_player_target is not None:
   from native_player_combat_targets import reuse_for_plan
   target=reuse_for_plan(planning_player_target,registry,out['target'])
  else:target=selected(registry,out['target'],snapshot=False)
  hp=_pair(target.before['hp'],'target HP')
  if target.physical[3]!=position[3]:raise ValueError('Actual target fact is on another physical layer')
  out.update(target_generation=target.generation,target_position=target.physical,
   target_hp_before=hp,target_hp=hp,target_is_player=False,target_alive=True,target_is_enemy=target.before.get('enemy',True)if incoming_source is target else True)
  powers=out.setdefault('target_powers',{});powers[0]=hp
  origins['target_hp_before']=origins['target_hp']='actual registered current hostile HP before quote/Store'
  distance=math.dist(position[:3],target.physical[:3]);out.update(distance=distance,distance_cm=distance,target_distance=distance,attack_distance=distance)
  origins['distance']=origins['distance_cm']=origins['attack_distance']='actual physical3D owner/target coordinates;same registry scope'
  if 'dingli'in target.before:
   dp=_pair(target.before['dingli'],'target Dingli');powers[3]=dp
   out['target_broken']=dp[0]==0 if dp[1]>0 else None
   out.setdefault('target_dingli_broken',out['target_broken'])
   origins['target_broken']='actual pre-quote Dingli current/max;zero maximum leaves break state unknown'
  elite,boss,symbol=_kind(target);out.update(target_is_elite=elite,target_is_boss=boss,target_is_head=boss)
  origins['target_is_elite']=origins['target_is_boss']=str(symbol)+';never guessed from image/name/private map'
  if elite is None or boss is None:unknown['target_rank']='Original enum/explicit registered boolean unavailable for one or more rank facts'
  armor,immune,origin=_controls(e,scope,target,now,leases_by_target)
  out.update(target_super_armor=armor,target_superarmor=armor,target_control_immune=immune,
   native_target_super_armor=None,native_target_control_immune=None)
  for key in('target_super_armor','target_superarmor','target_control_immune'):origins[key]=origin;kinds[key]='offline_simulation'
  unknown['native_target_control']='Original native armor/immunity not sampled by this helper'
  from native_player_combat_targets import project_facts as player_facts
  out=player_facts(target,out)
 if out.get('attacker'):
  attacker=incoming_source if incoming_source is not None and out['attacker']==incoming_source.actor else selected(registry,out['attacker'],snapshot=False)
  armor,immune,origin=_controls(e,scope,attacker,now,leases_by_target)
  out.update(attacker_super_armor=armor,attacker_superarmor=armor,attacker_control_immune=immune)
  for key in('attacker_super_armor','attacker_superarmor','attacker_control_immune'):origins[key]=origin;kinds[key]='offline_simulation'
 # 一次同步范围报价内可共用本连接的坐标枚举。每个目标仍独立读取时效状态和气血。
 pose=None
 if (nearby_by_pose is not None and not registry.remote_geometry and registry.event_read is None
     and (not registry.private or registry.npc_position_at is not None and getattr(owner,'shared_npc',None)is None)):
  pose=(scope,position,registry.npc_position_at,registry.service_ids)
 nearby=nearby_by_pose.get(pose) if pose is not None else None
 if nearby is None:
  nearby=within(registry,position,10000,snapshot=False)
  if pose is not None:nearby_by_pose[pose]=nearby
 if registry.private:
  encounter=owner.boss
  if encounter is not None and registry.event_read is not None:
   encounter=registry.event_read.targets[encounter['actor']]
  elif encounter is None and registry.event_read is None:
   member=getattr(owner,'shared_npc',None)
   if member is not None:
    with member.manager.registry.lock:
     if (member.ready and not member.closed and not member.encounter.closed
         and member.delivered==member.encounter.generation):
      encounter=member.encounter.npc
  battle=encounter.get('aggro')if encounter and type(encounter.get('aggro'))is bool else None
  origin='actual current private combat owner aggro state;offline simulation,not native battle status'
  if encounter is not None and (encounter['hp'][0]==0 or encounter.get('enemy')is False or encounter.get('service')is True):
   battle=False
  if battle is not True and any(t.before.get('aggro')is True for t in nearby):
   battle=True;origin='aggro of a living registered hostile in the current encounter'
 else:
  values=[t.before.get('aggro')for t in nearby]
  battle=True if True in values else False if values and all(type(v)is bool for v in values)else None
  origin='actual registered public aggro booleans only;UI selected target never means battle'
  from native_career_public_combat import value as public_combat,POLICY as combat_policy
  lease=public_combat(e,scope,now)
  if lease is not None:
   battle=battle is True or lease
   origin=combat_policy+';current Entry scene-local lease,not original Native status'
 kind='offline_simulation'if battle is not None else'unknown'
 out['owned_combat']=battle
 native=out.get('native_status',{}).get('battle',{})
 # The client samples the same field set by DA3 type 27. Our own state 2
 # must expire with the last impact or aggro, including while the exit is in flight.
 echo=native.get('value') is True and e._battle_sync_state is not None
 if native.get('known')is True and not echo and (battle is None or native['value'] is True):
  battle=native['value']
  origin='current owner native battle sample'
  kind='native_sample'
 out.update(battle=battle,in_battle=battle,in_combat=battle)
 for key in('battle','in_battle','in_combat'):origins[key]=origin;kinds[key]=kind
 if battle is None:unknown['battle']='No actual registered combat owner aggro fact;selection ignored'
 team=getattr(owner.c,'team',None);verified=False;team_id=0;team_type=1
 if type(team)is SoloTeam and team.actor==e.actor:
  nonce=getattr(owner.c,'session_nonce',None)
  if nonce is not None and team.nonce!=nonce:raise ValueError('Actual SoloTeam connection nonce changed')
  verified=True;team_id,team_type=team.team_id,team.team_type
 elif type(team)is RaidTeam and team.c is owner.c and team.actor==e.actor:
  team_id,team_type=team.own_membership();verified=True
 members=[]
 if verified and team_id:
  hp=_pair(out['powers'][0],'owner HP')
  members=[dict(actor=e.actor,scope=scope,hp=hp,position=position,generation=id(e),is_self=True,
   alive=hp[0]>0,team_verified=True,is_party=True,is_team_member=True,distance_cm=0)]
 out.update(team_roster_verified=verified,team=copy.deepcopy(members),party_authorized=bool(verified and team_id),party_id=team_id,
  party_members=copy.deepcopy(members),trusted_party=copy.deepcopy(members),
  team_authorized=bool(verified and team_id and team_type==2),
  trusted_team=copy.deepcopy(members)if verified and team_id and team_type==2 else[])
 origins['team_roster']=('actual bound '+type(team).__name__+' current self membership;self-only Store view,other peers settle on their own connections'
  if verified else'actual bound team unavailable;roster unverified')
 origins['party']=origins['team_roster']
 enemies=[]
 for t in nearby:
  armor,immune,origin=_controls(e,scope,t,now,leases_by_target);elite,boss,symbol=_kind(t)
  enemies.append(dict(actor=t.actor,scope=scope,position=t.physical,hp=tuple(t.before['hp']),generation=t.generation,
   target_generation=t.generation,alive=True,enemy=True,visible=True,hostile_verified=True,
   control_immune=immune,super_armor=armor,target_is_player=False,target_is_elite=elite,target_is_boss=boss,
   simulation_control_origin=origin))
 out.update(hostile_roster_verified=True,hostiles=enemies,hostile_roster_radius_cm=10000)
 origins['hostile_roster']='only current living visible registered same-layer hostiles within10000cm;service/caster/dead/foreign excluded'
 puppet=getattr(owner.c,'puppet_bridge',None)
 if puppet is not None:
  if type(puppet)is not PuppetBridge or puppet.controller is not e or puppet.owner.c is not owner.c:
   raise ValueError('Actual original puppet bridge binding required')
  from native_career_event_read import get
  view=get(e,out)
  if view is None:out=puppet.augment(out)
  else:
   from native_career_event_puppet_source import augment as historical_puppet
   out=historical_puppet(view.window.puppet_source,view,out)
  out.setdefault('fact_origins',{})['puppet']='actual original bridge transport-confirmed wire/physical ground mapping;not client physics ACK'
 if out.get('career_motion_preparation_only')is True:
  out['motion_preparation_available']=True
  out.setdefault('motion_active',None);out.setdefault('motion_arrival_verified',None)
  out.setdefault('fact_origins',{})['motion_preparation_available']='actual ground preparation capability only;no active motion or native arrival inferred'
  out.setdefault('fact_unknowns',{})['motion_active']='Preparation alone proves neither active motion nor physical arrival'
 out['owner_facts_policy']=POLICY
 return event_ownership(e,out,event_modifiers)if event_modifiers is not None else out
