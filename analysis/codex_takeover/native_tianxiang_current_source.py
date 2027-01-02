"""天香当前说明的真实施放/引导来源；沿用原阶段和唯一Store提交。"""
import copy,math
from functools import lru_cache
from native_career_sequence import _sha
from native_career_target_registry import bind,within,selected
import native_tianxiang_mechanics as tx

POLICY='LOCAL current Tianxiang empowered Mark reuses original last Mark coefficient;forward500cm/300cm half width;singleNPCx2;one actual hit per target'
CAP='tianxiang_empower_source'
BLOOD_LEAF=12104101
BLOOD_AREA_LEAF=12104201
BLOOD_SHAPE='LOCAL_tianxiang_blood_target_round'
BLOOD_POLICY='LOCAL original12104201 ref1 round350/height300 selects the target group for current12104101 single damage phase;root1600/child3000 retained;selected46302 retains its single-player launch condition;native scheduler and collision unverified'
BLOOD_CONTROL_SECONDS=2  # LOCAL retained duration; the long description supplies no duration.

def _blood_original(e):
 from world_mob_targeting import decode_geometry
 row=e.row(BLOOD_AREA_LEAF);g=decode_geometry(row['raw_hex'])
 expected=dict(cooperatorType=1,refPoint=1,method=5,modelType=2,range=350,distanceMax=3000,height=300)
 if (row['id']!=BLOOD_AREA_LEAF or any(g[k]!=v for k,v in expected.items())
  or BLOOD_AREA_LEAF not in e.row(tx.BLOOD)['subSkills']['values']
  or e.row(tx.BLOOD)['selection']['distanceMax']!=1600
  or e.row(BLOOD_LEAF)['selection']['distanceMax']!=3000):raise ValueError('绝命伞原根1600/伤害子3000/目标中心350来源改变')
 return g

def blood_aim(grant):
 origin=grant.source_snapshot.context['position'];center=grant.target_snapshot.context['position']
 if origin[3]!=center[3] or math.dist(origin[:3],center[:3])>1600:
  from native_player_combat_relation import Rejected
  raise Rejected('绝命伞所选玩家超出原根1600cm施放距离或物理层')
 return tuple(center)

def blood_contains(g,origin,position):
 center=g['center']
 return (position[3]==origin[3]==center[3]
  and g['distanceMin']<=math.dist(origin[:3],position[:3])<=g['distanceMax']
  and abs(position[2]-center[2])<=g['height']
  and math.dist(position[:2],center[:2])<=g['range'])

def select_targets(owner,e,packet,context,data):
 phase,row,registry,cast,origin=data
 if not enabled(e) or phase['root']!=tx.BLOOD:return None
 if row['id']!=BLOOD_LEAF or phase['ordinal']!=1:raise ValueError('绝命伞须保留唯一原12104101伤害段')
 # 非武曲形态只扩展已确认的NPC伤害目标集合；玩家分流仍只沿用武曲的
 # 独立受方/接触事务，避免把未验收的多玩家命中接入普通过程。
 if not blood_enabled(e) and context.get('target_is_player') is True:return None
 original=_blood_original(e);aim=cast.get('zhenwu_area_aim')
 if aim:
  if not blood_enabled(e):return None
  service=owner.c.player_combat
  with service.manager.registry.lock:
   service.c.fashion_youyu.publish_current()
   grant=service.manager.relations.authorize(service.lease,aim,root=tx.BLOOD,flow=phase['flow'])
   try:center=blood_aim(grant);anchor=(aim,grant.target_snapshot.entry_id,grant.target.token)
   finally:service.manager.relations.grants.pop(grant.token)
 else:
  if not context.get('target'):raise ValueError('绝命伞范围必须有本次实际所选目标')
  target=selected(registry,context['target']);center=target.physical;anchor=(target.actor,target.generation)
  if center[3]!=origin[3] or math.dist(origin[:3],center[:3])>1600:raise ValueError('绝命伞所选目标超出原根1600cm')
 g=dict(original,shape=BLOOD_SHAPE,original=original,geometry_source_skill=BLOOD_AREA_LEAF,
  root_distance_max=1600,center=tuple(center),anchor=anchor,native_collision_verified=False,policy=BLOOD_POLICY)
 targets=[];excluded=[]
 for target in within(registry,center,350,height_cm=300):
  if not registry.private and cast['generation_map'].get(target.actor)!=target.generation:
   excluded.append((target.actor,'not_in_accepted_generation_lock'));continue
  if not blood_enabled(e):
   from native_player_combat_targets import is_player
   if is_player(target):
    excluded.append((target.actor,'player_target_keeps_wuqu_receiver_path'));continue
  if blood_contains(g,origin,target.physical):targets.append(target)
  else:excluded.append((target.actor,'outside_original_scalar_height_layer'))
 if len(targets)>255:raise ValueError('绝命伞实际NPC向量超过255')
 from native_career_description_selection import _result
 return _result(owner,e,packet,context,data,targets,tuple(center),g,excluded,policy=BLOOD_POLICY)

def blood_wuqu_requested(profile,facts):
 from native_career_mechanic_state import selected_knack
 return (selected_knack(profile,12104201) and facts['tianxiang_blood_stage']=='apply'
  and facts['tianxiang_blood_players']==(facts['target'],))

def validate_blood_facts(relation,facts):
 from native_career_mechanic_state import selected_knack
 g=facts['area_geometry']
 if (relation.source_snapshot.profile['id']!=7 or not selected_knack(relation.source_snapshot.profile,12104201) or facts['phase']!=BLOOD_LEAF
  or facts['ordinal']!=1 or facts['physical_ordinal']!=1 or facts['target_is_player']is not True
  or g['shape']!=BLOOD_SHAPE or g['geometry_source_skill']!=BLOOD_AREA_LEAF
  or g['policy']!=BLOOD_POLICY or g['root_distance_max']!=1600
  or any(g[k]!=v or g['original'][k]!=v for k,v in
   dict(cooperatorType=1,refPoint=1,method=5,modelType=2,range=350,distanceMax=3000,height=300).items())
  or facts['position']!=facts['area_origin'] or facts['last_phase']is not True):
  raise ValueError('绝命伞真人原阶段/目标中心范围来源改变')
 players=facts['tianxiang_blood_players']
 if facts['tianxiang_blood_stage']=='contact':
  if players or facts['tianxiang_blood_contacts']:raise ValueError('绝命伞候选接触不能伪称已命中玩家')
 elif facts['tianxiang_blood_stage']=='apply':
  if (type(players)is not tuple or players!=tuple(sorted(set(players))) or not players
   or relation.target.actor not in players or len(players)!=facts['target_player_count']
   or facts['player_target_count']!=len(players)
   or len(facts['tianxiang_blood_contacts'])!=len(players)):
   raise ValueError('绝命伞最终人数必须为同批已确认的去重玩家集合')
 else:raise ValueError('绝命伞接触/结算阶段不符')

def enabled(e):return e.profile.get('_description_semantics_enabled')is True and e.profile['id']==7
def blood_enabled(e):
 from native_career_mechanic_state import selected_knack
 return enabled(e) and selected_knack(e.profile,12104201)
def own(state):return(state or{}).get('career_semantics',{}).get('7',{})
EMPOWER_READY_BUFF=121061
EMPOWER_READY_POLICY='LOCAL client-cast readiness only:original Buff121061 Category17;no server stat/effect'
def _empower_ready_end(state,now):
 statuses=own(state).get('statuses',{})
 ends=[];ch=statuses.get('channel')
 if ch and ch.get('root')in(tx.SPRING,tx.CURTAIN,tx.MARK,tx.RAIN)and now<ch.get('end_at',0):
  ends.append(ch['end_at'])
 blink=statuses.get('spin_blink')
 if blink and now<blink.get('until',0):ends.append(blink['until'])
 return max(ends)if ends else None
def sync_empower_ready(e,state,now,packets):
 """Only real empowered windows carry original Category17 readiness to the client.

 The server admission remains the five-source check in project_row/mechanics;
 this buff exists solely so the unmodified client can pass its original
 NeedsStatusFunc and send the real 12106001 request. No value is applied from it.
 """
 if not enabled(e):return None
 actor=e.actor;rows=state.get('buffs',{}).get(str(actor),{})
 old=rows.get(str(EMPOWER_READY_BUFF))
 ours=old is not None and old.get('career_empower_ready')is True
 if old is not None and not ours and now<old.get('until',0):
  raise ValueError('天香意决原Category17就绪Buff与外部121061冲突')
 end=_empower_ready_end(state,now)
 if end is None:
  if not ours:return None
  rows=state.setdefault('buffs',{}).setdefault(str(actor),{})
  rows.pop(str(EMPOWER_READY_BUFF),None)
  if now<old.get('until',0):
   from native_buff_protocol import build_buff_remove
   packets.append(build_buff_remove(actor,EMPOWER_READY_BUFF,old['serial']))
   return dict(kind='empower_ready_off',source_root=tx.EMPOWER,buff=EMPOWER_READY_BUFF,target=actor)
  return None
 if ours and now<old.get('until',0)and old['until']+.002>=end:return None
 milliseconds=max(1,math.ceil((end-now)*1000))
 e.add_buff(state,actor,EMPOWER_READY_BUFF,milliseconds,packets,at=now)
 row=state['buffs'][str(actor)][str(EMPOWER_READY_BUFF)]
 if row.get('definition_captured')is not True:raise ValueError('天香意决原Category17就绪Buff定义缺失')
 row.update(career_empower_ready=True,career_effect_source=tx.EMPOWER,
  career_effect_scope=tuple(e.scope)if e.scope else(),career_effect_policy=EMPOWER_READY_POLICY)
 return dict(kind='empower_ready_on',source_root=tx.EMPOWER,buff=EMPOWER_READY_BUFF,target=actor,
  milliseconds=milliseconds)
def channel(e,context):
 ch=own(e.state).get('statuses',{}).get('channel')
 if not ch or context['now']>ch['end_at']:return None
 root,flow,generation=map(int,ch['receipt'].split(':'));owner=e._career_cast_owner
 cast=owner.casts.get((root,flow))
 if(not cast or cast.get('charged')is not True or cast.get('entry_controller')!=id(e)
  or cast.get('entry_generation')!=generation or e.generation!=generation):return None
 scope=cast.get('entry_scope',{})
 if tuple(scope.get(k)for k in('actor','map_id','scene','instance'))!=tuple(context['scope']):return None
 if cancelled(e,dict(root=root,flow=flow,generation=generation)):return None
 return ch
def facts(e,context):
 if not enabled(e):return context
 out=copy.deepcopy(context);ch=own(e.state).get('statuses',{}).get('channel')
 if not ch:return out
 from native_movement_state import MovementState
 movement=e._career_cast_owner.c.active[0].movement
 if type(movement)is not MovementState or movement.actor!=e.actor:raise ValueError('天香移动必须来自本角色已校验4/C输入')
 out['movement_accepted']=movement.moving or tuple(ch['origin'])!=tuple(context['position'])
 control=(e.state or{}).get('status',{}).get('career_controls',{}).get(str(e.actor))
 from native_player_combat_control import POLICY as player_control_policy,controlled as player_controlled
 out['channel_control_interrupted']=(player_controlled(e,state=e.state,scope=tuple(context['scope']),now=context['now'])
  if control and control.get('policy')==player_control_policy else bool(control and context['now']<control['until']
  and control['control']in('launch','airborne','knockup','knockdown','suppress','suppression')))
 out['channel_other_cast']=getattr(e,'_tianxiang_other_cast',None)==ch['receipt']
 out['fact_origins']['movement_accepted']='actual validated4/C movement or fresh native physical displacement from accepted channel origin'
 return out
def other_cast(e):
 if enabled(e):
  ch=own(e.state).get('statuses',{}).get('channel')
  if ch:e._tianxiang_other_cast=ch['receipt']

def channel_tick_due(e,now):
 if not enabled(e):return False
 from native_tianxiang_fusion import interruption_due as following_interruption
 if following_interruption(e):return True
 ch=own(e.state).get('statuses',{}).get('channel')
 return bool(ch and (ch['next_tick'] <= now <= ch['end_at'] or getattr(e,'_tianxiang_other_cast',None)==ch['receipt']))
def cancelled(e,phase):
 if not enabled(e):return False
 key=f'{phase["root"]}:{phase["flow"]}:{phase["generation"]}'
 return key in(e.state or{}).get('status',{}).get('tianxiang_interrupted_channels',())
def cancel_interrupted(e):
 if e.pending and cancelled(e,dict(root=e.pending['plan']['spell'],flow=e.pending['plan']['flow'],generation=e.pending['plan']['generation'])):
  e.cancel('current_tianxiang_channel_interrupted_after_store')
def effect(e,action,state,context):
 if not enabled(e):return None
 kind=action['kind'];root=action.get('source_root')
 from native_player_combat_tianxiang_curtain import effect as curtain_effect
 curtain=curtain_effect(e,action,state,context)
 if curtain is not None:return curtain
 if kind=='presentation_stance'and root==tx.SHOW:
  opened=own(state)['counters']['umbrella_walk']
  if context['root']!=tx.SHOW or action['umbrella_walk']is not opened:raise ValueError('表演开关必须来自本次真实Cast')
  return dict(kind=kind,source_root=root,umbrella_walk=opened,policy='LOCAL 原121150动作开启/原FINISH事件关闭；客户端伞姿未验收')
 if kind=='interrupt_channel':
  ch=own(e.state).get('statuses',{}).get('channel')
  if not ch or ch['receipt']!=action['receipt']or ch['root']!=root:raise ValueError('天香打断必须对应本次真实旧引导')
  rows=state.setdefault('status',{}).setdefault('tianxiang_interrupted_channels',[])
  if action['receipt']not in rows:rows.append(action['receipt'])
  del rows[:-64]
  return dict(kind=kind,source_root=root,receipt=action['receipt'],native_animation_verified=False)
 if kind=='revoke_effect_lease'and root in(tx.SPRING,tx.CURTAIN):
  leases=state.setdefault('status',{}).setdefault('career_effect_leases',{})
  for key,value in list(leases.items()):
   if value['source']==root and key.endswith(':'+action['tag']):del leases[key]
  return dict(kind=kind,source_root=root)
 return None
def project_row(e,root,row,context,mechanic):
 if not enabled(e)or root!=tx.EMPOWER or row['id']!=root or own(e.state).get('statuses',{}).get('spin_blink'):return row
 ch=channel(e,context)
 if not ch or ch['root']not in(tx.SPRING,tx.CURTAIN,tx.MARK,tx.RAIN):return row
 from native_entry_skills import args
 out=copy.deepcopy(row);fn=out['functions']['NeedsStatusFunc'];removed=[]
 for frame in fn['frames']:
  conditions=frame['conditions']
  if(len(conditions)==2 and conditions[0]['operation_name']=='IsHaveBuff'
   and args(conditions[0])==['EventSource','Category','17','Stack','1','Source','All','>=','0','True']
   and conditions[1]['operation_name']=='Not'and any(o['operation_name']=='BlockEvent'for o in frame['operations'])):removed.append(frame)
 if len(removed)!=1:raise ValueError('天香意决原Category17限制来源不符')
 fn['frames']=[f for f in fn['frames']if f not in removed]
 out['_current_tianxiang_channel_gate']=dict(receipt=ch['receipt'],source=ch['root'],original=removed)
 return out

def adapt(e,plan,context,mechanic):
 if not enabled(e):return plan
 root=plan['spell'];out=copy.deepcopy(plan)
 if root==tx.BLOOD and blood_enabled(e):
  original=_blood_original(e)
  if len(out['stages'])!=1 or out['stages'][0]['skill']!=BLOOD_LEAF:raise ValueError('绝命伞不得把兄弟子技能增加为第二击')
  stage=out['stages'][0]
  stage['row']['selection']['distanceMax']=3000
  stage['row']['_current_tianxiang_blood_area']=dict(original=original,policy=BLOOD_POLICY,coefficient_leaf=BLOOD_LEAF)
 if(root==tx.EMPOWER and 12106301 in e.profile.get('_knack_deco_groups',())
  and any(a['kind']=='movement'and a.get('mode')=='to_target_front'for a in mechanic.actions)):
  if tx.RETREAT not in e.profile['skills']or e.row(12111201)['behaviorID']!=121112:raise ValueError('意决武曲需要本职业已学柳暗返回原动作')
  if len(out['stages'])!=1 or out['stages'][0]['skill']!=tx.EMPOWER:raise ValueError('意决武曲原单阶段来源不符')
  s=out['stages'][0];s.update(override=121112,career_actual_phase_precast_required=False)
  s['row']['_current_tianxiang_curtain_blink']=dict(original_return_row_sha256=_sha(e.row(12111201)),
   policy='LOCAL 意决玉帘武曲沿已学柳暗121112返回动作；真实目标朝向前150cm四点地面路径，无原服闪现动画声明')
 if root==tx.SHOW and own(out['state'])['counters']['umbrella_walk']is False:
  if len(out['stages'])!=1 or out['stages'][0]['skill']!=tx.SHOW or out['stages'][0]['behavior']!=121150:raise ValueError('原打伞表演动作来源改变')
  out['stages'][0].update(open_routine=0x400,default_routine=0x400,_current_tianxiang_show_close=True)
  out['stages'][0]['row']['_current_tianxiang_show_close']=True
 if root==tx.XP:
  from native_career_area_owner import geometry
  for stage in out['stages']:
   g=geometry(stage['row'])
   if g['original']['distanceMax']==0:
    reach=g['range']+abs(g['distanceOffset'])
    stage['row']['selection']['distanceMax']=reach
    stage['row']['_current_tianxiang_xp_reach']=dict(reach=reach,original_max=0,policy='LOCAL original phase shape reach plus captured center offset;remove inherited root600cm which made stage7 impossible')
 return out

def show_finishing(e,packet,phase,context):
 if not enabled(e)or phase['root']!=tx.SHOW or phase['skill']!=tx.SHOW or int.from_bytes(packet[35:37],'big')!=0x400:return False
 if e.authorize(packet)is not phase:raise ValueError('表演关闭须为当前实际已发阶段')
 from native_career_sequence import resolve_phase_row
 row=resolve_phase_row(e,phase,context)
 if row.get('_current_tianxiang_show_close')is not True or own(e.state)['counters']['umbrella_walk']is not False:raise ValueError('表演关闭阶段与真实开关不符')
 return True
def cast_actions(e,proposal,actions,context):
 if not enabled(e)or proposal['spell']!=tx.EMPOWER:return actions
 requests=[a for a in actions if a['kind']=='followup_damage'and a.get('coefficient_from_root')==tx.MARK]
 if not requests:return actions
 ch=channel(e,context)
 if not ch or ch['root']!=tx.MARK or len(requests)!=1:raise ValueError('强化香痕须有唯一真实已付款引导')
 owner=e._career_cast_owner;cast=owner.casts[(tx.EMPOWER,proposal['flow'])];origin=context['position'];direction=cast['request']['caster_direction']
 registry=bind(owner,e,context);targets=[]
 for t in within(registry,origin,500):
  if not registry.private and cast['generation_map'].get(t.actor)!=t.generation:continue
  dx=t.physical[0]-origin[0];dy=t.physical[1]-origin[1]
  if 0<=dx*math.cos(direction)+dy*math.sin(direction)and abs(-dx*math.sin(direction)+dy*math.cos(direction))<=300:targets.append(t)
 data=dict(receipt=ch['receipt'],event=context['event_id'],scope=list(context['scope']),count=len(targets),targets=[(t.actor,t.generation)for t in targets],flow=proposal['flow'],generation=proposal['generation'],policy=POLICY)
 out=[a for a in actions if a not in requests]
 for t in targets:out.append(dict(requests[0],target=t.actor,target_generation=t.generation,source_root=tx.EMPOWER,**{CAP:data},coefficient_policy=POLICY))
 return out

@lru_cache(maxsize=1)
def rush_source():
 import hashlib,json
 from native_career_described_motion import SOURCE,SOURCE_SHA
 raw=SOURCE.read_bytes()
 if hashlib.sha256(raw).hexdigest()!=SOURCE_SHA:raise ValueError('天香突进原动作捕获改变')
 row=next(r for r in json.loads(raw)['rows']if r['skill']==tx.RUSH)
 if row['behavior']!=121211 or row['status']!='excluded'or len(row['events'])!=1:raise ValueError('原天香突进动作形状改变')
 event=row['events'][0]
 if any(event[k]!=v for k,v in dict(type=6,dashType=5,target=1,distance=900,rotateAngle=0,verticalApproach=0,verticalToTarget=0,refPosType=1).items()):raise ValueError('原天香突进900cm/ref1来源不符')
 return row

def ground_spec(authority,action):
 e=authority.controller
 if not enabled(e)or authority.root!=tx.RUSH or authority.skill!=tx.RUSH or authority.ordinal!=1:return None
 from native_career_described_motion import _cast,SOURCE_SHA
 cast=_cast(authority)
 if cast is None:return None
 source=rush_source();matches=[a for a in cast.batch.actions if a['kind']=='movement'and a.get('mode')=='rush_forward']
 if len(matches)!=1 or action!=matches[0]or action['distance_cm']not in(1000,1500)or authority.behavior!=source['behavior']:raise ValueError('天香突进必须来自本次真实姿态Cast')
 return dict(signed_distance_cm=action['distance_cm'],source_root=tx.RUSH,source_sha256=SOURCE_SHA,
  original_distance_cm=900,original_ref_position_type=1,allow_exact_excluded=True,native_arrival_verified=False,
  policy='LOCAL 当前天香描述战斗10m/治疗15m，以原121211动作和四点地面路径结算；原900cm/ref1物理语义未恢复')
def coefficient(e,action,context,source):
 if enabled(e)and source==tx.CURTAIN and action['kind']=='owned_periodic_damage':
  ch=own(e.state).get('statuses',{}).get('channel')
  if(not ch or ch['root']!=tx.CURTAIN or context['root']!=0 or context['now']>ch['end_at']+ch['interval']
   or action['target']!=ch['target']or action['target_generation']!=ch['target_generation']):raise ValueError('玉帘周期必须来自当前已付款引导目标')
  checked=channel(e,dict(context,now=min(context['now'],ch['end_at'])))
  if checked is None:raise ValueError('玉帘周期原引导来源失效')
  from native_career_phase_sources import catalog
  data,leaves,_=catalog(e,e.stage_row(tx.BASIC,12112101))
  if leaves!=(12112101,):raise ValueError('玉帘LOCAL周期缺少原寒林第一式正系数')
  leaf=copy.deepcopy(data['nodes']['12112101']);leaf.update(id=tx.CURTAIN,group=tx.CURTAIN,has_logic=False,functions={},declared_subskills=[],selection=dict(distanceMin=0,distanceMax=3000,range=3000))
  data=copy.deepcopy(data);data['nodes']={str(tx.CURTAIN):leaf}
  return tx.CURTAIN,None,tx.CURTAIN,True,data
 meta=action.get(CAP)
 if meta is None:return None
 if(not enabled(e)or source!=tx.EMPOWER or context['root']!=tx.EMPOWER or meta['event']!=context['event_id']
  or meta['scope']!=list(context['scope'])or meta['flow']!=context['flow']or meta['generation']!=e.generation+1
  or (action['target'],action['target_generation'])not in meta['targets']or meta['count']!=len(meta['targets'])):raise ValueError('真实强化香痕本次Cast身份不符')
 ch=channel(e,context)
 if not ch or ch['receipt']!=meta['receipt']:raise ValueError('强化香痕真实原引导已失效')
 from native_career_phase_sources import catalog
 data,leaves,_=catalog(e,e.stage_row(tx.MARK,12114301))
 if leaves!=(12114301,):raise ValueError('原香痕末段正系数不符')
 leaf=copy.deepcopy(data['nodes']['12114301']);leaf.update(id=tx.MARK,group=tx.MARK,has_logic=False,functions={},declared_subskills=[],selection=dict(distanceMin=0,distanceMax=500,range=500))
 data=copy.deepcopy(data);data['nodes']={str(tx.MARK):leaf}
 return tx.MARK,None,tx.MARK,False,data
def damage_values(e,action,context,values):
 meta=action.get(CAP)
 if meta is None:return values
 out=dict(values,unblockable=1);out['damage_multiplier']*=2 if meta.get('actual_hit_count')==1 else 1
 if 12114101 in e.profile.get('_knack_deco_groups',()):
  from native_player_combat_targets import is_player
  if not is_player(selected(bind(e._career_cast_owner,e,context),action['target'])):out['damage_multiplier']*=1.3
 if 12106201 in e.profile.get('_knack_deco_groups',()):
  out['crit_add']=tx.POLICY_VALUES['empower_pojun_crit_add']
 return out

def _pojun_team_heals(e,context,origin,direction):
 """真实伤害区内的可信队友治疗；基数与单一队友+50%为明确LOCAL规则。"""
 if 12106201 not in e.profile.get('_knack_deco_groups',()):return []
 if context.get('party_authorized')is not True:return []
 rows=[]
 for p in context.get('trusted_party',()):
  if type(p)is not dict or p.get('actor')==e.actor or p.get('is_party')is not True or p.get('is_self')is True:continue
  if p.get('alive')is not True or 'lease_token'not in p:continue
  actor=p.get('actor');hp=p.get('hp');pos=p.get('position');scope=p.get('scope')
  if(type(actor)is not int or actor<=0 or type(p.get('generation'))is not int or p['generation']<=0
     or type(hp)not in(tuple,list)or len(hp)!=2 or any(type(v)is not int for v in hp)
     or not 0<hp[0]<hp[1]):
   continue
  if(not tx._position(pos)or tuple(scope or())[1:]!=tuple(context['scope'])[1:]
     or pos[3]!=origin[3]or math.dist(pos[:3],origin[:3])>500):
   continue
  dx=pos[0]-origin[0];dy=pos[1]-origin[1]
  forward=dx*math.cos(direction)+dy*math.sin(direction)
  lateral=abs(-dx*math.sin(direction)+dy*math.cos(direction))
  if 0<=forward<=500 and lateral<=300:rows.append(p)
 if not rows:return []
 percent=tx.POLICY_VALUES['empower_pojun_heal_max_hp_percent']
 multiplier=tx.POLICY_VALUES['empower_pojun_single_ally_multiplier']if len(rows)==1 else 1
 out=[]
 for p in rows:
  amount=math.floor(p['hp'][1]*percent/100*multiplier)
  if amount<=0:continue
  out.append(dict(kind='heal_target',source_root=tx.EMPOWER,target=p['actor'],
   expected_hp=list(p['hp']),amount=amount,target_generation=p['generation'],
   require_authenticated_party=True,require_same_scope=True,require_alive=True,
   require_range_revalidation=True,policy='LOCAL actual damage-region teammate heal;single teammate x1.5'))
 return out

def finish_cast(e,proposal,action,context,routed):
 if not enabled(e)or proposal['spell']!=tx.EMPOWER:return action
 routed_cap=any(CAP in a for a in routed)
 owner=e._career_cast_owner;cast=owner.casts.get((tx.EMPOWER,proposal['flow']))
 heal_actions=[]
 if cast is not None and 12106201 in e.profile.get('_knack_deco_groups',()):
  ch=channel(e,context)
  if ch and ch['root']==tx.MARK:
   heal_actions=_pojun_team_heals(e,context,context['position'],cast['request']['caster_direction'])
 if not routed_cap and not heal_actions:return action
 from native_career_action_owner import prepare_actions
 actual_hit_count=sum(any(hit['hit']for hit in q['damage_plan']['hits'])for q in action.quotes
  if q['damage_plan']['source_career_root']==tx.EMPOWER)if routed_cap else 0
 if actual_hit_count==1:
  routed=copy.deepcopy(routed)
  for target_action in routed:
   meta=target_action.get(CAP)
   if meta is not None:meta['actual_hit_count']=1
 from native_career_owner_facts import _controls
 additional=[];registry=action.registry;team=False
 if routed_cap:
  for q in action.quotes:
   plan=q['damage_plan']
   if plan['source_career_root']!=tx.EMPOWER or plan['damage']<=0:continue
   target=selected(registry,q['target']);armor,immune,_=_controls(e,context['scope'],target,context['now'],proposal['state'])
   additional.append(dict(kind='control',source_root=tx.EMPOWER,target=target.actor,control='launch',seconds=2))
   team=team or armor
 if team:
  additional.append(dict(kind='team_aura',source_root=tx.EMPOWER,duration=40,radius_cm=3000,external_attack_multiplier=1.05,require_authenticated_party=True))
 additional.extend(heal_actions)
 if not additional and actual_hit_count!=1:return action
 # Recompute with the same detached original RNG; one final Store and one hit.
 return prepare_actions(e._career_cast_owner,e,[*routed,*additional],proposal['state'],context,registry=registry,cooldowns=e._career_cast_owner.cooldowns)

def reduce_sushou_public_cooldown(owner,e,actions):
 """成功反制后减少反制公共调息：仅缩短本次素手武曲写入的第0组。"""
 if not enabled(e) or not any(a.get('kind')=='reduce_public_cooldown'
     and a.get('source_root')==tx.SUSHOU and a.get('groups')==[0]for a in actions):return []
 summons=getattr(owner.c,'fashion_summons',None)
 if summons is None:return []
 actor=e.actor;key=(actor,0);now=e.clock();until=summons.cooldowns.get(key,0)
 if until<=now:return []
 source=summons.shared_group_sources.get(key)
 if source is None or source[0]!=tx.SUSHOU or source[1]!=until:return []
 # 原服具体缩短值未从材料恢复；这里取LOCAL最小剩余值0，让10秒反制
 # 窗口内的既有反制招式不必继续等待本次素手写入的公共调息。
 summons.cooldowns[key]=now
 summons.performance_gcd=(actor,now,0)
 summons.shared_group_sources[key]=(tx.SUSHOU,now,0)
 summons.shared_group_records[key]=(now,0)
 from cooldown_protocol import CooldownRow,build_cooldown_instance
 return [build_cooldown_instance([CooldownRow(0,0,0,0)])]
