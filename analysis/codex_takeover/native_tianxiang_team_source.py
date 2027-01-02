"""天香真实队友治疗：源方提交请求，接收连接自身Store消费一次。"""
import copy,math
from native_raid_team import RaidTeam
from native_career_mechanic_state import profile_fingerprint
from native_career_sequence import _sha
import native_tianxiang_mechanics as tx

POLICY='LOCAL authenticated real party receiver-owned healing;instant delivery5s;periodic delivery one current interval;fresh peer1s;same map/instance/layer;no historical ticks'
KEY='tianxiang_team_deliveries';ACK='tianxiang_team_received';AURAS='tianxiang_team_auras'
def enabled(e):return e.profile.get('_description_semantics_enabled')is True and e.profile['id']==7
def peers(owner,e,scope,position,*,context=None):
 if context is not None:
  from native_career_event_read import get
  view=get(e,context)
  if view is not None:
   from native_career_event_team_source import peers as historical_peers
   return historical_peers(view.window.team_source,view,scope,position)
 team=getattr(owner.c,'team',None)
 if type(team)is not RaidTeam or team.c is not owner.c or team.actor!=e.actor or team.detached:return ()
 rows=[]
 for p in team.registry.combat_peers(team.lease):
  ps=p['scope'];age=team.registry.clock()-p['published_at']
  if ps[1]!=scope[1]or ps[3]!=scope[3]or p['position'][3]!=position[3]or not 0<=age<=1:continue
  rows.append(p)
 return tuple(rows)
def _scope(owner,e):
 c=owner.c;private=getattr(owner,'context',None)
 return(e.actor,private['map_id']if private else owner.map_id,c.npcs.scene,private['id']if private else 0)
def friend_target(owner,e,root,actor,flow):
 if not enabled(e):return None
 if root==tx.EMPOWER:
  from native_tianxiang_current_source import channel
  ch=channel(e,dict(now=e.clock(),scope=_scope(owner,e)))
  if not ch or ch['root']not in(tx.SPRING,tx.RAIN):return None
 elif root not in(tx.HOT,tx.RAIN,tx.REVIVE,12121201,12121204):return None
 if not actor and flow is not None:
  cast=owner.casts.get((root,flow))
  if cast:actor=cast['request']['selected_target_id']
 if not actor:return None
 sample=owner._sample()
 if not sample:return None
 position=tuple(sample[0])if getattr(owner,'context',None)else(*sample['physical_position'],sample['position'][3])
 scope=_scope(owner,e);team=getattr(owner.c,'team',None)
 if actor==e.actor and root in(tx.HOT,tx.RAIN,tx.EMPOWER):
  hp=tuple(owner.store.state.powers[0]);return dict(actor=actor,position=position,hp=hp,
   generation=id(e),is_real_party=True,alive=hp[0]>0,source=POLICY)
 if type(team)is not RaidTeam or team.detached:return None
 team_id,team_type=team.own_membership()
 if not team_id or root==tx.REVIVE and team_type!=2:return None
 if actor==e.actor:
  hp=tuple(owner.store.state.powers[0]);return dict(actor=actor,position=position,hp=hp,
   generation=id(e),is_real_party=True,alive=hp[0]>0,source=POLICY)
 for p in peers(owner,e,scope,position):
  if p['scope'][0]==actor:return dict(actor=actor,position=tuple(p['position']),hp=tuple(p['hp']),generation=p['generation'],is_real_party=True,alive=p['hp'][0]>0,source=POLICY)
 return None
def facts(owner,e,context):
 if not enabled(e):return context
 out=copy.deepcopy(context);scope=tuple(context['scope']);position=context['position'];team=getattr(owner.c,'team',None)
 if type(team)is not RaidTeam:return out
 team_id,team_type=team.own_membership()
 if not team_id:return out
 rows=list(out['trusted_party'])
 for p in peers(owner,e,scope,position,context=context):
  rows.append(dict(actor=p['scope'][0],scope=(p['scope'][0],*scope[1:]),peer_scope=tuple(p['scope']),
   lease_token=p['lease_token'],generation=p['generation'],hp=tuple(p['hp']),position=tuple(p['position']),
   is_party=True,is_team_member=True,alive=p['hp'][0]>0,distance_cm=math.dist(position[:3],p['position'][:3])))
 out.update(trusted_party=rows,party_members=copy.deepcopy(rows),team=copy.deepcopy(rows),party_authorized=True,
  team_authorized=team_type==2,trusted_team=copy.deepcopy(rows)if team_type==2 else [],actual_team_delivery_owner=True)
 out['fact_origins']['party']='actual authenticated Registry peers;their own scene scope preserved as peer_scope;logical common map/instance'
 from native_career_event_read import values
 state,_,_=values(e,context)
 ch=(state or{}).get('career_semantics',{}).get('7',{}).get('statuses',{}).get('channel')
 if context['root']==0 and ch and ch['root']==tx.RAIN:
  out.update(target=ch['target'],target_generation=ch['target_generation'])
 return out
def _origin(e,action,context,state):
 root=action['source_root']
 if context['root']:
  return dict(root=context['root'],flow=context['flow'],generation=context['generation'])
 from native_career_event_read import values
 current,_,_=values(e,context)
 status=(current or{}).get('career_semantics',{}).get('7',{}).get('statuses',{})
 if root in(12121201,12121204):
  from native_tianxiang_fusion import current
  source=current(state)
  if not source or source['root']!=root:raise ValueError('Liufeng periodic healing needs actual follow source')
  return {k:source[k]for k in('root','flow','generation')}
 source=status.get('hot:'+str(action['target']))if root==tx.HOT else status.get('channel')
 if not source:raise ValueError('治疗周期必须有真实原施放来源')
 sid,flow,generation=map(int,source['receipt'].split(':'))
 if sid!=root:raise ValueError('治疗周期根来源不符')
 return dict(root=sid,flow=flow,generation=generation)
def route(e,actions,state,context):
 if not enabled(e):return actions
 return [dict(a,kind='tianxiang_team_delivery',delivery_kind=a['kind'])if a['kind']in('heal_target','revive_target')and a['target']!=e.actor else a for a in actions]
def effect(e,a,state,context):
 if not enabled(e):return None
 kind=a['kind'];root=a.get('source_root')
 if kind=='tianxiang_team_delivery':
  target=next((p for p in context['trusted_party']if p['actor']==a['target']),None)
  if(target is None or target['generation']!=a['target_generation']or tuple(target['hp'])!=tuple(a['expected_hp'])
   or 'lease_token'not in target):raise ValueError('治疗必须对应本次真实队友HP/连接/生命期快照')
  revive=a['delivery_kind']=='revive_target'
  if revive and(context.get('team_authorized')is not True or target['alive']or root!=tx.REVIVE):raise ValueError('醉墨只接受真实团队倒地成员')
  if not revive and not target['alive']:raise ValueError('治疗不能复活倒地成员')
  source=_origin(e,a,context,state);key=_sha((e.actor,context['scope'],context['event_id'],root,target['actor'],target['generation'],kind))
  rows=state.setdefault('status',{}).setdefault(KEY,{})
  for old,value in list(rows.items()):
   if context['now']>=value['until']:del rows[old]
  if len(rows)>=256:raise ValueError('当前天香未过期治疗请求超过上限')
  lifetime=(.5 if root==tx.RAIN else 1)if context['root']==0 else 5
  rows[key]=dict(key=key,root=root,source=source,scope=tuple(context['scope']),profile=profile_fingerprint(e.profile),
   target=target['actor'],target_scope=target['peer_scope'],target_lease=target['lease_token'],target_generation=target['generation'],
   maximum=target['hp'][1],expected_hp=tuple(target['hp']),amount=a['hp_after']if revive else a['amount'],kind='revive'if revive else'heal',
   radius=5000 if revive or root==tx.HOT else 1500 if root==tx.RAIN else 600 if root in(tx.SPRING,12121201)else 2000 if root==tx.SUSHOU else 3000,
   created=context['now'],until=context['now']+lifetime,origin=context['position'],policy=POLICY,
   sword_incense=bool(root==tx.SUSHOU and context.get('native_healing_stance')is False))
  return dict(kind=kind,source_root=root,target=target['actor'],key=key,delivery='committed request;recipient Store owns final HP')
 if kind=='team_aura'and root in(tx.SONG,tx.EMPOWER):
  modifiers={k:a[k]for k in('external_attack_multiplier','external_defense_multiplier')if k in a}
  if root==tx.SONG and(modifiers!=dict(external_attack_multiplier=1.01,external_defense_multiplier=1.01)or a['duration']!=1800):raise ValueError('低吟原文1%/30分钟数值不符')
  if root==tx.EMPOWER and(modifiers!=dict(external_attack_multiplier=1.05)or a['duration']!=40):raise ValueError('强化香痕原文5%/40秒数值不符')
  source=dict(root=context['root'],flow=context['flow'],generation=context['generation'])
  key=str(root);rows=state.setdefault('status',{}).setdefault(AURAS,{})
  recipients=[dict(actor=p['actor'],scope=tuple(p['peer_scope']),lease=p['lease_token'],generation=p['generation'])
   for p in context['trusted_party']if p['actor']!=e.actor and p['alive']and p['distance_cm']<=a['radius_cm']]
  rows[key]=dict(key=key,root=root,source=source,scope=tuple(context['scope']),profile=profile_fingerprint(e.profile),modifiers=modifiers,
   created=context['now'],until=context['now']+a['duration'],radius=a['radius_cm'],recipients=recipients,policy=POLICY)
  state['status'].setdefault('career_effect_leases',{})[str(e.actor)+':tianxiang:'+key]=dict(target=e.actor,source=root,
   scope=tuple(context['scope']),until=rows[key]['until'],modifiers=modifiers,kind='stats',policy=POLICY)
  return dict(kind=kind,source_root=root)
 return None
def _paid(owner,e,row,scope):
 source=row['source'];cast=owner.casts.get((source['root'],source['flow']))
 if(not cast or cast.get('charged')is not True or cast.get('entry_controller')!=id(e)
  or cast.get('entry_generation')!=source['generation']):return False
 actual=cast['entry_scope'];return tuple(actual[k]for k in('actor','map_id','scene','instance'))==tuple(scope)

def record_aura(prepared):
 e=prepared.action.controller
 if not enabled(e):return
 from native_career_cast_bridge import Commit,_SEAL
 if(type(prepared)is not Commit or prepared.seal is not _SEAL
  or prepared.action.token not in e._career_action_installed):raise ValueError('天香增益来源须为成功Store后的本次Cast')
 rows=e.state.get('status',{}).get(AURAS,{})
 source=prepared.cast.mechanic_context
 for key,row in rows.items():
  if row['source']!={k:source[k]for k in('root','flow','generation')}:continue
  ready=getattr(e,'_tianxiang_committed_auras',None)
  if ready is None:ready={};e._tianxiang_committed_auras=ready
  ready[key]=(prepared.action.owner,copy.deepcopy(row))

def _aura_paid(owner,e,row):
 ready=getattr(e,'_tianxiang_committed_auras',{}).get(row['key'])
 return ready is not None and ready[0]is owner and ready[1]==row
def publish(c,e,value):
 if e.scope!=value['scope']:return value
 status=(e.state or{}).get('status',{})
 value['tianxiang_heal_receipts']=copy.deepcopy(status.get(ACK,{}))
 if not enabled(e):return value
 from native_career_tick_owner import _owner
 owner=_owner(e)
 if owner is None or owner.c is not c or not owner.active():return value
 from native_tianxiang_fusion import publish as publish_follow
 value=publish_follow(owner,e,value)
 for row in status.get(KEY,{}).values():
  if(row['scope']==value['scope']and row['profile']==profile_fingerprint(e.profile)and e.clock()<row['until']
   and _paid(owner,e,row,value['scope'])):value.setdefault('tianxiang_deliveries',[]).append(copy.deepcopy(row))
 for row in status.get(AURAS,{}).values():
  if(row['scope']==value['scope']and row['profile']==profile_fingerprint(e.profile)and e.clock()<row['until']
   and _aura_paid(owner,e,row)):value['sources'].append(dict(row,position=value['position']))
 return value
def deliveries(owner,e,context,kind='heal'):
 team=getattr(owner.c,'team',None);rows=[]
 if type(team)is not RaidTeam:return ()
 for p in peers(owner,e,context['scope'],context['position'],context=context):
  if p['hp'][0]<=0:continue
  for value in p.get('tianxiang_deliveries',()):
   if(value['kind']!=kind or value['target']!=e.actor or value['target_lease']!=team.lease.token
    or value['target_generation']!=id(e)or tuple(value['target_scope'])!=tuple(context['scope'])
    or not value['created']<=context['now']<value['until']or math.dist(value['origin'][:3],context['position'][:3])>value['radius']):continue
   rows.append(dict(value,source_lease=p['lease_token'],source_scope=p['scope']))
 return tuple(rows)
def tick(owner,e,context,state,changes):
 from native_career_state_patch import clone_plain
 current=deliveries(owner,e,context);offers=aura_sources(owner,e,context)
 context['tianxiang_received_aura_sources']=offers
 if not current and not offers and ACK in state.get('status',{}) and 'career_effect_leases' in state.get('status',{}):
  return state,{}
 out=clone_plain(state);seen=out.setdefault('status',{}).setdefault(ACK,{})
 leases=out['status'].setdefault('career_effect_leases',{})
 for source in offers:
  key=str(e.actor)+':tianxiang:'+str(source['root']);previous=leases.get(key)
  if previous and previous['until']>=source['until']:continue
  leases[key]=dict(target=e.actor,source=source['root'],scope=tuple(context['scope']),until=source['until'],
   modifiers=source['modifiers'],kind='stats',policy=POLICY,received_tianxiang_aura=True)
 hp=tuple(changes.get(0,context['powers'][0]));cur,mx=hp;used=[]
 for row in current:
  if row['key']in seen or cur<=0 or mx!=row['maximum']:continue
  from native_wanxiang_team_source import received_heal as wanxiang_received_heal
  amount=min(mx-cur,wanxiang_received_heal(owner,e,context,(cur,mx),row['amount']));cur+=amount
  seen[row['key']]=dict(key=row['key'],source_lease=row['source_lease'],source_scope=row['source_scope'],scope=tuple(context['scope']),
   source=row['source'],target_generation=id(e),healed_amount=amount,at=context['now'])
  used.append(row)
 while len(seen)>512:seen.pop(next(iter(seen)))
 context['tianxiang_team_delivery_sources']=tuple(used)
 return out,({0:(cur,mx)}if cur!=hp[0]else{})

def due(owner,e,now):
 team=getattr(owner.c,'team',None)
 if type(team)is not RaidTeam or team.detached:return False
 sample=owner._sample()
 if not sample:return False
 position=tuple(sample[0])if getattr(owner,'context',None)else(*sample['physical_position'],sample['position'][3])
 context=dict(scope=_scope(owner,e),position=position,now=now);status=(e.state or{}).get('status',{})
 return(any(r['key']not in status.get(ACK,{})for r in deliveries(owner,e,context))
  or any(status.get('career_effect_leases',{}).get(str(e.actor)+':tianxiang:'+str(r['root']),{}).get('until',0)<r['until']for r in aura_sources(owner,e,context))
  or any(r['key']not in status.get('tianxiang_sword_ack_receipts',())for r in sword_acks(owner,e,context)))
def validate_tick(owner,e,context,actual):
 used=context.get('tianxiang_team_delivery_sources',())
 if used and any(row not in deliveries(owner,e,actual)for row in used):raise ValueError('真实治疗来源在接收者Store提交前改变')
 promised=context.get('tianxiang_sword_acks',())
 if promised and any(row not in sword_acks(owner,e,actual)for row in promised):raise ValueError('素手队友实际回血回执在提交前改变')
 offered=context.get('tianxiang_received_aura_sources',())
 if offered and aura_sources(owner,e,actual)!=offered:raise ValueError('天香增益在接收者Store前施放来源改变')
def validate_proposal(p):
 e=p.controller
 if not enabled(e):return
 before=(p.before_state or{}).get('status',{}).get(KEY,{})
 added=[r for k,r in p.state.get('status',{}).get(KEY,{}).items()if k not in before]
 if not added:return
 current=peers(p.owner,e,p.scope,p.position)
 for row in added:
  if not any(v['lease_token']==row['target_lease']and tuple(v['scope'])==tuple(row['target_scope'])
   and v['generation']==row['target_generation']and tuple(v['hp'])==tuple(row['expected_hp'])for v in current):raise ValueError('天香治疗目标在源方提交前改变')
def sword_acks(owner,e,context):
 if not enabled(e):return ()
 source=(e.state or{}).get('status',{}).get(KEY,{});out=[]
 for peer in peers(owner,e,context['scope'],context['position'],context=context):
  for ack in peer.get('tianxiang_heal_receipts',{}).values():
   row=source.get(ack['key'])
   if(not row or not row['sword_incense']or ack['healed_amount']<=0 or ack.get('revived')
    or row['target_generation']!=peer['generation']or row['target_lease']!=peer['lease_token']
    or tuple(row['target_scope'])!=tuple(peer['scope'])or tuple(ack['scope'])!=tuple(peer['scope'])
    or ack['source_lease']!=owner.c.team.lease.token or tuple(ack['source_scope'])!=tuple(context['scope'])
    or not row['created']<=ack['at']<row['until']or not context['now']<row['until']):continue
   out.append(dict(ack,delivery=row))
 return tuple(out)
def prepare_sword(e,owner,state,context):
 acks=sword_acks(owner,e,context)
 if not acks:return state,None
 import native_skill_buff_layers as layers
 from native_tianxiang_layer_owner import _event,_active_guard
 out=copy.deepcopy(state);_active_guard(e,out,context['now']);serial=e.serial
 consumed=out['status'].setdefault('tianxiang_sword_ack_receipts',[])
 used=[]
 for ack in acks:
  if ack['key']in consumed:continue
  row=ack['delivery'];source=row['source'];event,_=_event(e,dict(context,root=tx.SUSHOU,flow=source['flow'],generation=source['generation']),
   'tianxiang_heal_success',tx.SUSHOU,healing_stance=False,healed_amount=ack['healed_amount'])
  q=layers.plan(e.profile,out,event,now=context['now'],new_instance=serial+1)
  out=layers.materialize(out,q)
  if not q.duplicate:serial+=1
  mark=out.get('buffs',{}).get(str(e.actor),{}).get('125105')
  if mark:mark.update(native=False,definition_captured=False)
  consumed=out['status'].setdefault('tianxiang_sword_ack_receipts',[]);consumed.append(ack['key']);used.append(ack)
 del consumed[:-512];context['tianxiang_sword_acks']=tuple(used)
 return out,serial if serial!=e.serial else None
def aura_sources(owner,e,context):
 team=getattr(owner.c,'team',None)
 if type(team)is not RaidTeam:return ()
 result=[]
 for p in peers(owner,e,context['scope'],context['position'],context=context):
  for source in p['sources']:
   if source['root']not in(tx.SONG,tx.EMPOWER)or not source['created']<=context['now']<min(source['until'],source['created']+5):continue
   if not any(r==dict(actor=e.actor,scope=tuple(context['scope']),lease=team.lease.token,generation=id(e))for r in source['recipients']):continue
   result.append(dict(source,actor=p['scope'][0],lease_token=p['lease_token'],source_scope=tuple(p['scope'])))
 return tuple(result)

def _has_aura(state,e,context,root):
 row=state.get('status',{}).get('career_effect_leases',{}).get(str(e.actor)+':tianxiang:'+str(root))
 return bool(row and tuple(row['scope'])==tuple(context['scope'])and context['now']<row['until'])
def damage_values(owner,e,context,values,state):
 sources=aura_sources(owner,e,context)
 if not sources:return values
 context['tianxiang_team_aura_sources']=sources;out=dict(values)
 for root in(tx.SONG,tx.EMPOWER):
  if not any(s['root']==root for s in sources):continue
  if _has_aura(state,e,context,root):continue
  out['external_attack_multiplier']=out.get('external_attack_multiplier',1)*(1.01 if root==tx.SONG else 1.05)
 return out
def validate_damage(owner,e,context):
 sources=context.get('tianxiang_team_aura_sources')
 if sources is not None and aura_sources(owner,e,dict(context,now=e.clock()))!=sources:raise ValueError('真实天香队伍增益来源在提交前改变')
def incoming_values(controller,context,values):
 sources=aura_sources(controller.owner,controller.entry,context)
 controller._tianxiang_team_sources=sources
 if not any(s['root']==tx.SONG for s in sources):return values
 if _has_aura(controller._base_state,controller.entry,context,tx.SONG):return values
 out=dict(values);out['external_defense_multiplier']=out.get('external_defense_multiplier',1)*1.01
 return out
def validate_incoming(controller):
 sources=getattr(controller,'_tianxiang_team_sources',None)
 from native_career_event_read import values
 _,now,_=values(controller.entry,controller.context)
 if sources is not None and aura_sources(controller.owner,controller.entry,dict(controller.context,now=now))!=sources:
  raise ValueError('真实低吟队友防御来源在受击提交前改变')
def revive_poll(e):
 from native_career_tick_owner import _owner
 owner=_owner(e)
 if owner is None or owner.store.state.powers[0][0]>0 or not owner.c.scene_ready or not owner.active():return []
 from native_dungeon_mechanics import failed as dungeon_failed
 if dungeon_failed(owner):return []
 sample=owner._sample()
 if not sample:return []
 private=bool(getattr(owner,'context',None));position=tuple(sample[0])if private else(*sample['physical_position'],sample['position'][3])
 scope=_scope(owner,e);context=dict(scope=scope,position=position,now=e.clock());sources=deliveries(owner,e,context,'revive')
 if not sources:return []
 before=copy.deepcopy(e.state);state=e.fresh_state(scope);seen=state.setdefault('status',{}).setdefault(ACK,{})
 rows=[r for r in sources if r['key']not in seen and r['maximum']==owner.store.state.powers[0][1]]
 if not rows:return []
 row=rows[0];draft=copy.deepcopy(owner.store.state);draft.powers[0]=(min(row['amount'],row['maximum']),row['maximum'])
 from native_dungeon_packets import build_unit_powers,build_player_alive
 wire=tuple(owner.entry_sample(scope[2],e.actor,scope[1])['position'])if private else tuple(sample['position'])
 packets=[build_unit_powers(e.actor,hp=draft.powers[0]),build_player_alive(e.actor,hp=draft.powers[0][0],mp=draft.powers[1][0],position=wire)]
 seen[row['key']]=dict(key=row['key'],source_lease=row['source_lease'],source_scope=row['source_scope'],scope=scope,
  source=row['source'],target_generation=id(e),healed_amount=draft.powers[0][0],at=context['now'],revived=True)
 if row not in deliveries(owner,e,dict(context,now=e.clock()),'revive')or e.state!=before:raise ValueError('醉墨复活来源/倒地状态改变')
 owner.store._commit(draft);e.state=state;e.scope=scope;owner.c.active[1].bag.effect_handler.powers[0]=draft.powers[0]
 if private:owner.dead_at=None
 owner.emit('tianxiang_team_revive_committed',source=row['source_scope'][0],target=e.actor,hp=draft.powers[0],key=row['key'],policy=POLICY)
 return packets
