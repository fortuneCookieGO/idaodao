"""神威菜单射程与背水实际控制结算；共用原始事务，不另写存档。"""
import copy,math,os,struct
from native_career_mechanic_state import profile_fingerprint,selected_knack

TIGER=15305001;DRAGON=15303001;BACKWATER=15311001;POJUN=15311201
ARROW=15308001
ARROW_LENGTH=2300
FRONT_HEIGHT=300
# 原SkillLogicalBD行，单位厘米，顺序为长度、全宽、前向起点偏移。
FRONT_RECTANGLES={15307001:(2300,500,-100),ARROW:(ARROW_LENGTH,450,0),15309001:(950,600,-50)}
MARKER='_shenwei_current_description_range'
POLICY='LOCAL current Shenwei description;original selector and transaction retained'


def target_backwater_wuqu(profile,state,now,scope):
 if profile.get('id')!=2 or not selected_knack(profile,BACKWATER):return False
 own=state.get('career_semantics',{}).get('2')
 if own is None:return False
 if own['profile_sha']!=profile_fingerprint(profile)or tuple(own['scope'])!=tuple(scope):
  raise ValueError('Signed Shenwei target state belongs to another profile or scope')
 active=own['statuses'].get('backwater')
 return bool(active and active['source']==BACKWATER and active['variant']==BACKWATER
             and now<active['until'])


def project_profile(profile):
 """最终属性合成后应用已学铁血征尘；重复投影先还原本层。"""
 key='_shenwei_tiexue_dingli';out=copy.deepcopy(profile);old=out.pop(key,None)
 if old:
  if(out['fight'][62],out['powers'][3])!=(old['after'],old['after']):
   raise ValueError('Shenwei passive must follow fresh final attribute composition')
  out['fight'][62]=old['before_fight'];out['powers'][3]=old['before_power']
 if(out.get('_description_semantics_enabled')is not True or out['id']!=2
  or 15313001 not in out['skills']):return out
 base=out['fight'][62]
 if type(base)is not int or not 0<=base<2**31:raise ValueError('Actual final determination maximum required')
 maximum=base*120//100
 if maximum>=2**31:raise ValueError('Shenwei passive determination maximum overflow')
 out[key]=dict(source=15313001,before_fight=base,before_power=out['powers'][3],after=maximum,
  percent=20,policy='LOCAL current learned20% after final level/equipment/growth composition;integer truncation once')
 out['fight'][62]=out['powers'][3]=maximum
 return out


def arrow_width(profile):
 # 原行宽450。武曲原修饰指定替换宽度，具体数值未恢复，沿用本地550。
 return 550 if selected_knack(profile,15308100) else 450


def frontal_selection(profile,root,selection):
 # 普通伤害报价使用三维距离。包住最远角点，最终仍按前方矩形裁定。
 length,width,offset=FRONT_RECTANGLES[root]
 if (selection['modelType'],selection['range'])!=(4,length):
  raise ValueError('Original Shenwei rectangle required')
 if root==ARROW:width=arrow_width(profile)
 radius=math.ceil(math.hypot(max(abs(offset),abs(offset+length)),width/2,FRONT_HEIGHT))
 return dict(selection,distanceMax=max(length,radius))


def project_row(e,root,row,context,mechanic):
 if root in FRONT_RECTANGLES and row['id']==root and e.profile.get('_description_semantics_enabled') is True and e.profile['id']==2:
  return dict(row,selection=frontal_selection(e.profile,root,row['selection']))
 if(e.profile.get('_description_semantics_enabled')is not True or e.profile['id']!=2
  or root not in(TIGER,DRAGON)or mechanic is None):return row
 if root not in e.profile['skills']or mechanic.profile_sha256!=profile_fingerprint(e.profile):
  raise ValueError('Actual learned Shenwei range proposal required')
 tiger=root==TIGER and mechanic.modifiers.get('description_distance_max_cm')==2500
 dragon=root==DRAGON and mechanic.modifiers.get('description_range_add_cm')==90
 if not(tiger or dragon):return row
 if row['id']not in((TIGER,)if tiger else(DRAGON,15303101)):
  raise ValueError('Exact original Shenwei range root/leaf required')
 if MARKER in row:return row
 out=copy.deepcopy(row);selection=out['selection'];before=copy.deepcopy(selection)
 if tiger:
  if(selection['method'],selection['modelType'])!=(0,1):raise ValueError('Original Tiger selected target shape changed')
  selection['distanceMax']=2500
 else:
  if selection['modelType']!=2:raise ValueError('Original Dragon round shape changed')
  maximum=selection['distanceMax']or selection['range']
  selection['range']+=90;selection['distanceMax']=maximum+90
 out[MARKER]=dict(root=root,flow=context['flow'],generation=context['generation'],
  original=before,policy=POLICY,clause='backwater.fixed25m'if tiger else'longzhu.direct_dragon.plus0.9m')
 return out


def select_targets(owner,e,packet,context,data):
 phase,row,registry,cast,origin=data
 if e.profile.get('_description_semantics_enabled')is not True or e.profile['id']!=2:return None
 if phase['root']in(15304001,15307001,15308001,15309001)and row['id']==phase['root']:
  return _front_targets(owner,e,packet,context,data)
 if phase['root']!=DRAGON or row['id']!=15303101:return None
 own=e.state['career_semantics']['2'];mark=own['statuses'].get(f'cast:{DRAGON}:{phase["flow"]}')
 if not mark or e.clock()>=mark['until']:raise ValueError('Actual committed Dragon followup state required')
 source=mark['from_skill']
 live_fast=os.environ.get('TD_FAST_MOVEMENT')=='1'
 live_cross=live_fast and bool(mark.get('cross_combo') or mark.get('cross_wuqu'))
 live_fulong=live_fast and source==15306001
 front=source==15304001 and not live_cross
 qisha=source==15314001 and 15314200 in e.profile.get('_knack_deco_groups',())
 if source and not(front or qisha or live_cross or live_fulong):return None
 from native_career_target_registry import within
 from native_career_description_selection import _result
 selection=row['selection']
 if tuple(selection[k]for k in('cooperatorType','refPoint','method','modelType','identity'))!=(0,0,2,2,0):
  raise ValueError('Exact inherited original Dragon round selector required')
 radius=590 if source==0 else 500
 if selection['range']!=radius:raise ValueError('Exact current Dragon described radius required')
 effective_radius=750 if live_fulong else (650 if live_cross else radius)
 kept=[];excluded=[];direction=cast['request']['caster_direction']
 for target in within(registry,origin,effective_radius):
  if not registry.private and cast['generation_map'].get(target.actor)!=target.generation:
   excluded.append((target.actor,'not_in_accepted_generation_lock'));continue
  dx=target.physical[0]-origin[0];dy=target.physical[1]-origin[1]
  if front and dx*math.cos(direction)+dy*math.sin(direction)<-1e-9:
   excluded.append((target.actor,'outside_current_front_halfplane'));continue
  kept.append(target)
 return _result(owner,e,packet,context,data,kept,origin,
  dict(shape='LOCAL_Shenwei_front_half_round'if front else'LOCAL_Shenwei_round',radius=effective_radius,
   original_selection=copy.deepcopy(selection),followup_source=source,lie_feng_qisha=qisha),excluded,
  policy='LOCAL described Dragon area;retained original500cm circle,same-layer3D envelope;direct menu+90cm;Jifeng forward halfplane;unknown original offset/collision not claimed')


def in_front(origin,position,direction,length,width,offset=0):
 from native_career_target_registry import in_horizontal_rectangle
 return abs(position[2]-origin[2])<=FRONT_HEIGHT and in_horizontal_rectangle(origin,position,direction,length,width,offset)


def _front_targets(owner,e,packet,context,data):
 phase,row,registry,cast,origin=data
 from world_mob_targeting import decode_geometry
 from native_career_target_registry import within
 from native_career_description_selection import _result
 root=phase['root']
 if root in FRONT_RECTANGLES:
  length,width,offset=FRONT_RECTANGLES[root]
  if root==ARROW:width=arrow_width(e.profile)
  radius=row['selection']['distanceMax']
  source=15308101 if root==ARROW and width==550 else root
  policy='Original SkillLogicalBD rectangle; Wuqu Arrow width replacement uses LOCAL 550cm'
 else:
  original=decode_geometry(e.row(15306101)['raw_hex'])
  if(original['range'],original['width'],original['height'])!=(750,550,300):
   raise ValueError('Exact original adjacent Fulong local-width reference changed')
  length=700;width=original['width'];offset=0;radius=length;source=15306101
  policy='LOCAL Jifeng menu rectangle with adjacent Fulong width and height'
 if row['selection']['range']!=length:raise ValueError('Original Shenwei frontal length changed')
 direction=cast['request']['caster_direction'];kept=[];excluded=[]
 for target in within(registry,origin,radius):
  if not registry.private and cast['generation_map'].get(target.actor)!=target.generation:
   excluded.append((target.actor,'not_in_accepted_generation_lock'));continue
  if not in_front(origin,target.physical,direction,length,width,offset):
   excluded.append((target.actor,'outside_forward_rectangle'));continue
  kept.append(target)
 return _result(owner,e,packet,context,data,kept,origin,
  dict(shape='LOCAL_Shenwei_forward_rectangle',length=length,width=width,height=FRONT_HEIGHT,forward_offset=offset,
   selection=copy.deepcopy(row['selection']),width_source=source),excluded,policy=policy)


def adapt(e,plan,context):
 if e.profile.get('_description_semantics_enabled')is not True or e.profile['id']!=2:return plan
 if plan['spell']in(15310001,BACKWATER):
  out=copy.deepcopy(plan)
  for stage in out['stages']:
   if stage['skill']!=plan['spell']:raise ValueError('Exact original Shenwei utility phase required')
   stage['row']['_career_current_support_root']=plan['spell']
   stage['row']['_career_support_policy']='current description control/resource/self status only;old unmentioned HP coefficient retained as evidence'
  return out
 if plan['spell']==15301001 and os.environ.get('TD_FAST_MOVEMENT')=='1':
  out=copy.deepcopy(plan)
  from native_skill_cooldowns import effective_gcd_groups
  for stage in out['stages']:
   if stage['skill'] in (15301101,15301201,15301301,15301401):
    g0=next((g['duration_ms'] for g in effective_gcd_groups(stage['row'],[]) if g['id']==0),0)
    if g0>0:stage['hold']=g0/1000
  return out
 if plan['spell']==15304001 and os.environ.get('TD_FAST_MOVEMENT')=='1' and len(plan['stages'])>=2:
  out=copy.deepcopy(plan)
  qisha=15304200 in e.profile.get('_knack_deco_groups',())
  out['_shendao_channel_bar']=dict(
   skill=15304001,
   duration_ms=5000 if qisha else 3000,
   first_ordinal=1,
   end_ordinal=len(out['stages']),
   keep_middle_feedback=True,
  )
  return out
 if plan['spell']==DRAGON and os.environ.get('TD_FAST_MOVEMENT')=='1':
  out=copy.deepcopy(plan)
  own=out['state'].get('career_semantics',{}).get('2',{})
  mark=own.get('statuses',{}).get(f'cast:{DRAGON}:{out["flow"]}') or {}
  from_skill=mark.get('from_skill',0)
  if mark.get('cross_combo') or mark.get('cross_wuqu'):
   # Official SkillLogicalBD 15302101 Cross Spear (十字枪):
   # Stage 1: 15302201 (beh=154093, 横扫, m_fCastGroupParam=500ms)
   # Stage 2: 15302301 (beh=154094, 敲头, m_fCastGroupParam=800ms)
   if len(out['stages'])==1:
    sweep=copy.deepcopy(out['stages'][0])
    slam=copy.deepcopy(out['stages'][0])
    sweep.update(wire_skill=15302201,override=154093,delay=0,hold=0.5,
                 open_routine=0x101,default_routine=0x101,
                 career_minimum_gap=0,career_damage_multiplier=0.5)
    slam.update(wire_skill=15302301,override=154094,delay=0,hold=0.8,
                open_routine=0x101,default_routine=0x101,
                career_minimum_gap=0,career_damage_multiplier=0.5)
    out['stages']=[sweep,slam]
   else:
    for stage in out['stages']:
     stage['override']=154094
   return out
  elif from_skill==15306001:
   # SkillLogicalBD 15303001.LogicFunc F2 -> 15303401 (beh=153045, CastType=2, CastLength=560ms).
   # SkillBehaviorBD: 153047 is empty (0 anims); 153045 puts its attacker animation in usage=2 (open_routine=0x21) and hit VFX in usage=1 (0x101).
   followup_beh=153045
  else:
   followup_beh={15304001:153042,15305001:153043,15314001:153049}.get(from_skill)
  if followup_beh:
   for stage in out['stages']:
    stage['override']=followup_beh
    if followup_beh==153045:
     stage.update(delay=0.0,split_open=True,hold=max(stage['hold'],0.7),open_routine=0x21)
  return out
 if plan['spell']==ARROW and os.environ.get('TD_FAST_MOVEMENT')=='1':
  own=plan['state'].get('career_semantics',{}).get('2',{})
  mark=own.get('statuses',{}).get(f'cast:{ARROW}:{plan["flow"]}') or {}
  if not mark.get('arrow_repeat'):
   out=copy.deepcopy(plan);stage=out['stages'][0];row=e.row(ARROW)
   if row['words'][21]==1 and len(out['stages'])==1 and stage['skill']==ARROW:
    delay=struct.unpack('<f',struct.pack('<I',row['words'][23]))[0]
    if 0<delay<=20000:
     stage.update(delay=delay,hold=max(.8,stage['hold']+delay/1000),open_routine=3,
      shenwei_charge_policy='current charged Arrow uses its original CastLength')
     return out
  return plan
 if plan['spell']!=15307001:return plan
 out=copy.deepcopy(plan);stage=out['stages'][0];row=e.row(15307001)
 if row['words'][21]!=1 or len(out['stages'])!=1 or stage['skill']!=15307001:
  raise ValueError('Exact original Tianlong charge source required')
 delay=struct.unpack('<f',struct.pack('<I',row['words'][23]))[0]
 if not 0<delay<=20000:raise ValueError('Original Tianlong CastLength required')
 stage.update(delay=delay,hold=max(.8,stage['hold']+delay/1000),open_routine=3,
  shenwei_charge_policy='current charged cast uses its original CastLength;instant modifier subsequently removes charge')
 return out


def damage_values(owner,e,facts,values):
 if(e.profile.get('_description_semantics_enabled')is not True or e.profile['id']!=2
  or facts['root']!=TIGER or facts['actual_skill_id']!=TIGER):return values
 if facts['private']:caster=owner._player(facts['position'])
 else:
  sample=owner._sample()
  if sample is None:raise ValueError('Actual Tiger caster sample required')
  caster=owner._caster(sample)
 stats=caster.stats;total=(sum(stats.external_attack)+sum(stats.internal_attack))/2
 result=dict(values);result['damage_flat_add']=result.get('damage_flat_add',0)+total*.1
 facts['shenwei_longzhu_attack']=dict(percent=10,total_attack=total,raw_add=total*.1,
  policy='LOCAL total attack=mean(current external min/max)+mean(current internal min/max);original10% before shared mitigation')
 return result


def after_control(e,action,state,context,actors):
 """只认此动作刚成功控制的目标；不把已选目标或免控目标计为命中。"""
 if(e.profile.get('_description_semantics_enabled')is not True or e.profile['id']!=2
  or action.get('source_root')!=BACKWATER or action.get('control')!='suppress'
  or context.get('root')!=BACKWATER or context.get('ordinal')!=0):return ()
 from native_knack_effects import expand_groups
 if POJUN not in e.profile.get('_knack_deco_groups',()):return ()
 if not set(expand_groups([POJUN]))<=set(e.profile.get('deco_ids',())):
  raise ValueError('Actual selected Backwater Pojun required')
 own=state['career_semantics']['2'];active=own['statuses']['backwater']
 if(tuple(own['scope'])!=tuple(context['scope'])or own['profile_sha']!=profile_fingerprint(e.profile)
  or active['source']!=BACKWATER or active['variant']!=POJUN
  or context['event_id']!=f'cast:{BACKWATER}:{context["flow"]}:{context["generation"]}'):
  raise ValueError('Exact current Backwater cast state required')
 receipt=f'once:backwater_control:{context["flow"]}:{context["generation"]}'
 if receipt in own['once']:return ()
 own['once']=[*own['once'],receipt][-512:];count=len(set(actors))
 active.update(until=min(context['now']+40,active['until']+count*3),
  controlled_targets=list(actors),control_hit_count=count,
  extension_policy='LOCAL +3s per actually controlled target,cap40s;original count relation has no numeric rate')
 extra=[]
 if os.environ.get('TD_FAST_MOVEMENT')=='1' and count>0:
  extra.append(dict(kind='shenwei_backwater_buff',buff=151115,seconds=max(1.0,active['until']-context['now']),target='self',source_root=BACKWATER))
 if count>=3:
  extra.append(dict(kind='cooldown',skill=15310001,reset=True,source_root=BACKWATER))
 return tuple(extra)
