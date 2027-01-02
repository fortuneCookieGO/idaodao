"""Pure current-version Tianxiang descriptions, with explicitly LOCAL gaps.

No I/O, native operation or second Store. Only career_semantics['7'] changes.
Heal/party/control actions require the existing authority to validate all HP,
scope/generation and target facts and commit once before installing effects.
Jianxiang125105 layers are solely native_skill_buff_layers: never Custom0.
"""
import math
from native_career_mechanic_state import Draft
import native_tianxiang_fusion as fusion

CAREER=7
SUSHOU=12101001;SPRING=12102001;BLOOD=12104001;CURTAIN=12105001
EMPOWER=12106001;QIN=12107001;SPIN=12108001;WALL=12109001
BURST=12110001;RETREAT=12111001;BASIC=12112001;REVIVE=12113001
MARK=12114001;SHOW=12115001;HOT=12116001;RAIN=12117001
STANCE=12118001;RECOVER=12119001;SONG=12120001;RUSH=12121001
PASSIVE=12302001;XP=12400001
ROOTS=(SUSHOU,SPRING,BLOOD,CURTAIN,EMPOWER,QIN,SPIN,WALL,BURST,RETREAT,
 BASIC,REVIVE,MARK,SHOW,HOT,RAIN,STANCE,RECOVER,SONG,RUSH,PASSIVE,XP,*sorted(fusion.ROOTS))
HEAL_ONLY=frozenset((SPRING,REVIVE,HOT,RAIN,RECOVER))
CHANNELS=frozenset((SPRING,CURTAIN,SPIN,MARK,RAIN,RECOVER))
LAYER_ATTACK_PAIRS=frozenset(((BLOOD,BLOOD),(QIN,QIN),(SPIN,SPIN),
 (BASIC,12112101),(BASIC,12112201),(BASIC,12112301),(MARK,MARK),(XP,XP)))
FAMILIES=((12110201,12110301,12110101),(12104201,12104301,12104101),
 (12102201,12102301,12102101),(12114301,12114101,12114201),
 (12106301,12106101,12106201),(12109001,12109101,12109201))
POLICY='human-approved-tianxiang-description-pure-v1'
POLICY_VALUES=dict(sushou_heal_max_hp_percent=10,spring_tick_heal_percent=2,
 spring_channel_seconds=3,curtain_channel_seconds=3,spin_channel_seconds=3,
 mark_channel_seconds=3,rain_tick_heal_percent=5,rain_spring_stack_seconds=12,
 blood_elite_heal_percent=30,blood_elite_xiang_percent=30,
 blood_pojun_additional_hits=2,blood_pojun_interval_seconds=.5,
 spring_qisha_speed_multiplier=1.2,sushou_counter_seconds=.8,
 sushou_counter_source='retainedRUSH coefficient;LOCAL reaction',
 sushou_counter_ready_seconds=10,sushou_counter_armor_seconds=1,
 sushou_wuqu_cost=0,sushou_wuqu_cooldown_ms=15000,
 qi_disorder_seconds=5,qi_disorder_resource_recovery_multiplier=.5,
 qi_disorder_movement_speed_percent=-30,
 spring_stack_bonus_formula='1+1.7*stacks/3;stacks0..3;LOCAL interpolation',
 hot_tick_heal_percent=1,empower_heal_percent=30,revive_hp_percent=30,
 stance_xiang_restore_per_second=1,recover_seconds=4,recover_mana_per_second=10,
 recover_xiang_per_mana=1,retreat_cm=300,control_seconds=2,area_radius_cm=500,
 spin_extra_target_add=.1,spin_extra_target_cap=.5,wall_qisha_nonplayer_multiplier=2,
 blood_pojun_extra_target_add=.1,blood_pojun_extra_target_cap=.5,
 mark_pojun_extra_target_add=.1,mark_pojun_extra_target_cap=.5,
 empower_pojun_crit_add=.35,empower_pojun_heal_max_hp_percent=10,
 empower_pojun_single_ally_multiplier=1.5,
  burst_shun_seconds=4,
 mark_extra_target_cd_ms=1000,mark_longzhu_dingli_per_hit=6,
 passive_immunity_seconds=3,passive_base_lockout_seconds=90,passive_description_lockout_seconds=65,party_near_radius_cm=3000,
 longzhu_speed_multiplier=1.5,curtain_periodic_source='LOCAL original first BASIC12112101 positive coefficient,1tick/s;all original CURTAIN leaves are zero',
 curtain_named_resource_percent_basis='LOCALmaximum;only after confirmed bind success',
 no_backlog=True,stance='121180 exact native marker; no unconditional treatment-driver window',
 sword_incense='sole125105 owner SET2/12s or selectedSET5/LOCAL5s,+23% accepted callback;never resource9')

FEATURES=(
 ('sushou.lowest',SUSHOU,'自身及真实队内最低气血成员治疗','new'),
 ('sushou.spring',SUSHOU,'消耗全部春光至多治疗+170%','new'),
 ('sushou.refund',SUSHOU,'春光消费最高返30香意','new'),
 ('sushou.cost',SUSHOU,'20点香意/原owner已扣不重扣；武曲形态不消耗香意','new'),
 ('sushou.jianxiang',SUSHOU,'非治疗实际回血SET2/12秒剑香','native_skill_buff_layers'),
 ('spring.channel',SPRING,'自身及真实队内持续群疗/轻功及击飞击倒压制打断','new'),
 ('blood.damage',BLOOD,'原绝命伞伤害/范围/原阶段','native_gameplay'),
 ('blood.mark_cd',BLOOD,'每次真实命中香意痕CD-1秒','new'),
 ('blood.execute',BLOOD,'20%以下双倍且必会心','new'),
 ('blood.elite',BLOOD,'精英终结回血回香刷新CD','new'),
 ('curtain.channel',CURTAIN,'环绕引导及被打断不困人','new'),
 ('curtain.player_defense',CURTAIN,'玩家内外防降低5%','new'),
 ('curtain.npc_dot',CURTAIN,'非玩家环绕持续伤害','new'),
 ('curtain.bind',CURTAIN,'结束困5秒，成功后耗指定职业资源20%','new'),
 ('empower.gate',EMPOWER,'仅五种真实引导/伞旋命中窗口','new'),
 ('empower.spring',EMPOWER,'春风瞬间大量群疗','new'),
 ('empower.mark',EMPOWER,'香痕击飞/不可格挡/单非玩家双倍','new'),
 ('empower.mark_team',EMPOWER,'命中霸体全队外功+5%40秒','new'),
 ('empower.curtain',EMPOWER,'玉帘即刻困5秒','new'),
 ('empower.rain',EMPOWER,'沐雨瞬间单疗/30点香意','new'),
 ('empower.spin',EMPOWER,'伞旋真实命中后到伞位/不检查或启动意决CD','new'),
 ('qin.chain',QIN,'原三段编号和伤害','native_entry_skills'),
 ('qin.control',QIN,'真实命中压制/明确低空可用','new'),
 ('spin.area',SPIN,'前方聚怪多段范围伤害','new'),
 ('spin.more',SPIN,'命中越多伤害越高','new'),
 ('spin.blink',SPIN,'命中后真实伞位窗口','new'),
 ('wall.block',WALL,'随身风墙4秒阻敌攻击','new'),
 ('wall.gust',WALL,'接下来15秒三次疾风/前向吹飞','new'),
 ('burst.area',BURST,'原前方伤害定力/选区','new'),
 ('burst.longzhu',BURST,'当前描述命中3秒移速+50%','new'),
 ('retreat.cleanse',RETREAT,'压制击飞中解控/后撤','new'),
 ('retreat.return',RETREAT,'10秒内回到可信原伞位/一次消费','new'),
 ('retreat.wall',RETREAT,'返回后1.5秒风墙','new'),
 ('basic.area',BASIC,'原前方连段范围伤害','new'),
 ('revive.party',REVIVE,'仅倒地真实团队成员复活','new'),
 ('mark.channel',MARK,'前向引导群伤/轻功或控制打断','new'),
 ('mark.spin_cd',MARK,'多目标香痕命中降低原伞舞旋CD最多6秒','new'),
 ('mark.longzhu',MARK,'当前描述命中回复定力总上限36','new'),
 ('show.toggle',SHOW,'打伞行走开关','new'),
 ('hot.tick',HOT,'自身及真实队内目标每秒回血10秒','new'),
 ('hot.cost',HOT,'5点香意一次，覆盖自身及队内目标','new'),
 ('rain.channel',RAIN,'自身或真实队内单体目标3秒/移动控制打断','new'),
 ('rain.cost',RAIN,'每半秒2香意/不足停止不白奶','new'),
 ('rain.refresh',RAIN,'刷新目标清心10秒','new'),
 ('rain.spring',RAIN,'春光普照逐次最高3层','new'),
 ('stance.toggle',STANCE,'治疗姿态121180显式开关','new'),
 ('stance.restore',STANCE,'治疗姿态获得香意恢复','new'),
 ('recover.convert',RECOVER,'有限引导内息换香意/可打断','new'),
 ('song.party',SONG,'附近真实队伍外功外防+1%30分钟','new'),
 ('rush.distance',RUSH,'战斗10米/治疗15米向前群伤','new'),
 ('rush.gate',RUSH,'战斗仅素手武曲可用','new'),
 ('rush.launch',RUSH,'敌方明确未格挡才击飞','new'),
 ('rush.second',RUSH,'战斗真命中6秒内二次斩击压制','new'),
 ('passive.threshold',PASSIVE,'低于20%香环免伤并击飞周围','new'),
 ('passive.lock',PASSIVE,'触发后有限冷却防重复','new'),
 ('passive.longzhu',PASSIVE,'当前描述触发+10香意/CD-25秒','new'),
 ('xp.damage',XP,'原500杀意费用和多段范围伤害','native_entry_skills'),
 ('jianxiang.consume',BASIC,'八种精确原攻击回调消费层数/+23%','native_skill_buff_layers'),
 ('knack.46102',BURST,'武曲命中控制改为压制；原蓄劲缩短未建模','new'),
 ('knack.46103',BURST,'七杀仅非玩家伤害提升200%','new'),
 ('knack.46104',BURST,'破军瞬状态免调息/结束12秒','new'),
 ('knack.46302',BLOOD,'武曲同批恰一实际玩家命中才由受方击飞；NPC不计','new'),
 ('knack.46303',BLOOD,'七杀对确认非玩家目标伤害+50%','new'),
 ('knack.46304',BLOOD,'破军范围两次追加爆炸，并按实际命中人数LOCAL增伤','new'),
 ('knack.46702',SPRING,'武曲引导霸体','new'),
 ('knack.46703',SPRING,'七杀引导移速','new'),
 ('knack.46704',SUSHOU,'武曲无香意不回血15秒调息，反制成功1秒霸体并开10秒窗口','new'),
 ('knack.46902',MARK,'武曲真气紊乱并降低目标移速LOCAL-30%','new'),
 ('knack.46903',MARK,'七杀仅非玩家伤害提升30%','new'),
 ('knack.46904',MARK,'破军多目标减伞旋CD最多6秒，并按人数LOCAL增伤最多50%','new'),
 ('knack.47102',EMPOWER,'武曲玉帘控制+1秒且闪到目标身前','new'),
 ('knack.47103',EMPOWER,'七杀强化春风直接加1400治疗','new'),
 ('knack.47104',EMPOWER,'破军强化香痕会心+35%，范围内真实队友治疗且单队友+50%LOCAL','new'),
 ('knack.47202',WALL,'武曲非治疗SET5剑香/+23%','native_skill_buff_layers'),
 ('knack.47203',WALL,'七杀非玩家多倍伤害','new'),
 ('knack.47204',WALL,'破军CD-3秒','new'))

def _key(c):return f"{c.get('root')}:{c.get('flow',0)}:{c.get('generation',0)}"
def _hit(c):return(c.get('hit')is True and type(c.get('damage'))is int and c['damage']>=(0 if c['root']==BLOOD else 1) and type(c.get('target'))is int and c['target']>0 and type(c.get('killed'))is bool)
def _count(c):
 n=c.get('target_count');return n if type(n)is int and n>=0 else None
def _action(d,root,kind,**kw):
 d.action(kind,**kw);d.actions[-1].update(source_root=root,trigger_root=d.root)
def _cd(d,root,delta=None):
 if root in d.profile.get('skills',()):d.cooldown(root,delta_ms=delta,reset=delta is None)
def _control(d,mode,feature,seconds=2,target=None):
 d.action('control',target=d.context.get('target')if target is None else target,control=mode,
  seconds=seconds,require_trusted_hostile=True,require_not_control_immune=True,native_animation_verified=False)
 d.handled.add(feature)
def _paid(d,index,amount):
 paid=d.context.get('paid_costs',{}).get(index,0)
 if type(paid)is not int or paid<0:raise ValueError('Invalid existing cost receipt')
 d.spend(index,max(0,amount-paid))
def _projected(d,gid,field):
 for row in d.profile.get('resources',{}).get('rows',()):
  if row['id']==d.root and any(x.get('row_id')==gid and x.get('field')==field for x in row.get('_knack_semantics',{}).get('applied',())):return True
 return False
def _position(v):return type(v)in(tuple,list)and len(v)==4 and all(type(x)in(int,float)and math.isfinite(x)for x in v)
def _hostile(c):
 return(c.get('target_alive')is True and c.get('target_is_enemy')is True and type(c.get('target'))is int
  and c['target']>0 and type(c.get('target_generation'))is int and c['target_generation']>0)
def longxin_teji_active(profile):
 """当前已激活的珑铸「伞舞旋·长辛」原61201行为装饰行。"""
 return any(isinstance(row,dict)and any(isinstance(deco,dict)and deco.get('mID')==61201
  for deco in row.get('behavior_decorators',()))
  for row in profile.get('_longzhu_effects',()))
def _party(d,*,dead=False,radius_cm=5000,team=False):
 c=d.context
 raid=team and c.get('team_authorized')is True
 if not raid and c.get('party_authorized')is not True:return []
 out=[];seen=set()
 for p in c.get('trusted_team'if raid else'trusted_party',()):
  if type(p)is not dict or p.get('is_team_member'if raid else'is_party')is not True or tuple(p.get('scope',()))[1:]!=d.scope[1:]:continue
  actor=p.get('actor');hp=p.get('hp')
  if type(actor)is not int or actor<=0 or actor in seen:continue
  if tuple(p.get('scope',()))!=(actor,*d.scope[1:]):continue
  if type(p.get('generation'))is not int or p['generation']<=0:continue
  distance=p.get('distance_cm')
  if type(distance)not in(int,float)or not math.isfinite(distance)or not 0<=distance<=radius_cm:continue
  if type(hp)not in(tuple,list)or len(hp)!=2 or any(type(x)is not int for x in hp)or not 0<=hp[0]<=hp[1]or hp[1]<=0:continue
  if p.get('alive')is not (not dead)or (hp[0]==0)!=dead:continue
  seen.add(actor);out.append(dict(p,hp=tuple(hp)))
 return out
def _target(d,*,dead=False,team=False):
 return next((p for p in _party(d,dead=dead,team=team)if p['actor']==d.context.get('target')),None)
def _self(d):return dict(actor=d.actor,hp=d.pair(0),scope=d.scope,alive=d.pair(0)[0]>0,is_party=True)
def _amount(d,p,percent,multiplier=1,flat=0):
 original=d.context.get('original_heal_amount')
 if original is not None and(type(original)is not int or original<0):raise ValueError('Invalid owned original healing quote')
 base=original if original is not None else math.floor(p['hp'][1]*percent/100)
 return max(0,math.floor(base*multiplier)+flat)
def _heal(d,root,p,percent,*,multiplier=1,flat=0):
 if not p or p['hp'][0]<=0:return 0
 if p['actor']==d.actor:p=_self(d)
 if p['hp'][0]>=p['hp'][1]:return 0
 amount=_amount(d,p,percent,multiplier,flat)
 if amount<=0:return 0
 if p['actor']==d.actor:amount=d.change(0,amount)
 else:
  delivered=amount if d.context.get('actual_team_delivery_owner')is True else min(p['hp'][1]-p['hp'][0],amount)
  _action(d,root,'heal_target',target=p['actor'],expected_hp=list(p['hp']),amount=delivered,
   target_generation=p['generation'],require_authenticated_party=True,require_same_scope=True,require_alive=True,
   require_range_revalidation=True)
  amount=min(p['hp'][1]-p['hp'][0],amount)
 return amount
def _group_heal(d,root,percent,*,multiplier=1,flat=0,self_always=False):
 rows=_party(d,radius_cm=600 if root==SPRING else 3000)
 if self_always and not any(p['actor']==d.actor for p in rows):rows=[_self(d),*rows]
 return sum(_heal(d,root,p,percent,multiplier=multiplier,flat=flat)for p in rows)
def _hot_targets(d):
 """原清心悬玉群体持续治疗：自身及原行5000cm范围内真实队伍成员。"""
 rows=_party(d)
 if not any(p['actor']==d.actor for p in rows):rows=[_self(d),*rows]
 return rows
def _rain_target(d,ch):
 """沐雨含光是单体目标，但自身可作为无队伍时的合法目标。"""
 if ch.get('target')==d.actor:return _self(d)if d.pair(0)[0]>0 else None
 return next((p for p in _party(d,radius_cm=1500)
  if p['actor']==ch.get('target')and p.get('generation')==ch.get('target_generation')),None)
def _channel(d,root,seconds,interval):
 d.remove_status('channel')
 d.set_status('channel',seconds+(1.001 if root==CURTAIN else .001),root=root,target=d.context.get('target'),
  target_generation=d.context.get('target_generation'),next_tick=d.now+interval,
  end_at=d.now+seconds,interval=interval,receipt=_key(d.context),origin=d.context.get('position'))
def _interrupt(d,why):
 old=d.remove_status('channel')
 if old:
  _action(d,old['root'],'interrupt_channel',reason=why,receipt=old['receipt'])
  if old['root']==SPRING:
   d.remove_status('spring_armor')
   _action(d,SPRING,'end_sequence_control_immunity',cause_skill=SPRING)
   _action(d,SPRING,'revoke_effect_lease',tag='spring_qisha',owned_caster=d.actor)
  if old['root']==CURTAIN:
   _action(d,CURTAIN,'revoke_effect_lease',tag='curtain_defense',target=old['target'],
    target_generation=old['target_generation'],owned_caster=d.actor)
 return old
def _bind(d,seconds,feature,target=None):
 _control(d,'bind',feature,seconds,target)
 d.actions[-1].update(source_root=CURTAIN,trigger_root=d.root)
 d.actions[-1].update(on_control_success_resource_drain_percent=20,
  allowed_resource_labels=['霸气','香意','禅意','龙芒'],
  require_target_career_original_resource_binding=True,local_percent_basis='maximum',
  no_resource_drain_before_control_success=True)
def _area(d,feature):
 d.action('attack_shape',replace_target_set=True,shape='original_front_or_circle',
  fallback_radius_cm=500,require_trusted_registry=True,no_extra_damage=True);d.handled.add(feature)
def _layer(d,operation,**kw):
 d.action('delegate',owner='native_skill_buff_layers',operation=operation,buff=125105,
  no_custom0_exchange=True,receipt=d.key,**kw)

def evaluate(event,profile,state,context):
 if profile.get('id')!=7:return None
 if event not in('cast','hit','incoming','tick','before_damage','reset'):raise ValueError('Unknown Tianxiang event')
 c=dict(context)
 if event=='tick'and not c.get('event_id'):c['event_id']='tick:'+str(math.floor(c['now']*1000))
 d=Draft(event,profile,state,c)
 if d.own.get('scope')!=list(d.scope):
  d.own.clear();d.own.update(scope=list(d.scope),statuses={},once=[],counters={});d.duplicate=False
 if d.duplicate:return d.finish()
 for family in FAMILIES:
  if sum(d.selected(g)for g in family)>1:raise ValueError('Exclusive Tianxiang forms')
 if event=='reset'or(event=='tick'and d.pair(0)[0]==0):
  d.own['statuses'].clear();d.own['counters'].clear()
  d.action('revoke_owned_effects',namespace='tianxiang',do_not_touch_jianxiang_owner=True)
  return d.finish()
 counts=d.own['counters'];healing=counts.get('healing_stance')
 old_cast_counts=[k for k in counts if k.startswith(('mark_cd:','mark_dingli:'))]
 for key in sorted(old_cast_counts)[:-128]:del counts[key]
 if healing is None:
  healing=c.get('native_healing_stance')is True;counts['healing_stance']=healing
 root=d.root;now=d.now
 if event=='cast':
  if c.get('accepted')is not True:return d.finish()
  if d.pair(0)[0]==0:raise ValueError('Dead actor cannot cast')
  if root not in ROOTS or root==PASSIVE or root not in profile.get('skills',()):raise ValueError('Unlearned/passive Tianxiang cast')
  if not d.once('cast:'+_key(c)):return d.finish()
  if fusion.cast(d,healing):
   _interrupt(d,'fusion_cast');return d.finish()
  if root in HEAL_ONLY and not healing:raise ValueError('Healing stance required')
  if root==CURTAIN and healing:raise ValueError('Original Curtain requires combat stance')
  if root==RECOVER and d.pair(1)[0]<60:raise ValueError('Original recovery requires60 Mana')
  if root==CURTAIN and not _hostile(c):raise ValueError('Original Curtain requires owned living hostile')
  if(root,c.get('phase'))in LAYER_ATTACK_PAIRS:
   _layer(d,'tianxiang_attack_cost',skill=c['phase'],no_extra_layer_consume=True)
  if root in(SUSHOU,SPRING,HOT,RAIN,EMPOWER):
   d.modify('replace_builtin_heal',1,operation='replace')
  # A new normal skill interrupts the prior cast, except the authored enhancer.
  if root!=EMPOWER:_interrupt(d,'new_skill')
  if root==STANCE:
   healing=not healing;counts['healing_stance']=healing;counts['next_restore']=now+1
   d.action('stance',stance='healing'if healing else'combat',native_buff=121180,
    operation='set'if healing else'remove',replace_legacy_unconditional_treatment_driver=True)
   d.handled.add('stance.toggle')
  if root==SUSHOU:
   wuqu=d.selected(12102101)
   if wuqu:
    _action(d,SUSHOU,'resource_owner_claim',pools=[9],
     suppress_duplicate_cost_extra=True,original_pool_snapshot_required=True)
    d.handled.add('knack.46704')
   else:
    _paid(d,9,20);d.handled.add('sushou.cost')
   spring=d.remove_status('spring_layers');stacks=spring['layers']if spring else 0
   multiplier=1+1.7*stacks/3
   if stacks:d.change(9,stacks*10);d.handled.update(('sushou.spring','sushou.refund'))
   if not wuqu:
    targets=[p for p in _party(d,radius_cm=2000)if p['actor']!=d.actor]
    p=min(targets,key=lambda p:(p['hp'][0]/p['hp'][1],p['actor']))if targets else None
    self_healed=_heal(d,SUSHOU,_self(d),10,multiplier=multiplier)
    other_healed=_heal(d,SUSHOU,p,10,multiplier=multiplier)
    healed=self_healed+(0 if c.get('actual_team_delivery_owner')is True else other_healed)
    d.handled.add('sushou.lowest')
    if not healing and healed>0:_layer(d,'tianxiang_heal_success',healing_stance=False,quoted_healed_amount=healed,require_positive_committed_heal=True)
   else:
    d.modify('allow_while_suppressed',1,operation='replace');d.handled.add('knack.46704')
    d.set_status('sushou_counter',.8)
  if root in(SPRING,CURTAIN,SPIN,MARK,RAIN,RECOVER):
   seconds={SPRING:3,CURTAIN:3,SPIN:3,MARK:3,RAIN:3,RECOVER:4}[root]
   if root==RAIN and c.get('target')!=d.actor and not any(p['actor']==c.get('target')for p in _party(d,radius_cm=1500)):
    raise ValueError('Owned living party or self Rain target required')
   _channel(d,root,seconds,.5 if root==RAIN else 1)
   d.handled.add({SPRING:'spring.channel',CURTAIN:'curtain.channel',SPIN:'spin.area',MARK:'mark.channel',RAIN:'rain.channel',RECOVER:'recover.convert'}[root])
   if root==CURTAIN and c.get('target_is_player')is True:
    d.action('debuff',tag='curtain_defense',target=c.get('target'),duration=3,external_defense_multiplier=.95,
     internal_defense_multiplier=.95,require_trusted_hostile=True);d.handled.add('curtain.player_defense')
   if root==SPRING:
    if d.selected(12102201):
     d.set_status('spring_armor',3);d.action('superarmor_request',seconds=3);d.handled.add('knack.46702')
    if d.selected(12102301):
     d.action('stat_lease',tag='spring_qisha',duration=3,speed_multiplier=1.2)
     d.handled.add('knack.46703')
  if root==EMPOWER:
   blink=d.status('spin_blink');ch=d.status('channel')
   if blink:
    d.remove_status('spin_blink');d.action('entry_branch',stage='spin_blink',reuse_root_cd=True,
     bypass_root_cd=True,charge_again=False,do_not_start_root_cd=True)
    d.action('movement',mode='teleport_to_owned_umbrella',position=blink['position'],
     require_terrain_validation=True,require_same_scope=True);d.handled.add('empower.spin')
   elif not ch or ch['root']not in(SPRING,MARK,CURTAIN,RAIN):raise ValueError('No actual empowered channel/window')
   else:
    source=ch['root'];_interrupt(d,'empowered');d.handled.add('empower.gate')
    if source==SPRING:
     flat=1400 if d.selected(12106101)else 0
     _group_heal(d,EMPOWER,30,flat=flat,self_always=True);d.handled.add('empower.spring')
     if flat:d.handled.add('knack.47103')
    elif source==RAIN:
     p=_rain_target(d,ch)
     if p is None:raise ValueError('Rain empowered target changed')
     _paid(d,9,30);_heal(d,EMPOWER,p,30);d.handled.add('empower.rain')
    elif source==CURTAIN:
     if not _hostile(c)or c['target']!=ch['target']or c['target_generation']!=ch['target_generation']:raise ValueError('Curtain empowered target changed')
     seconds=6 if d.selected(12106301)else 5;_bind(d,seconds,'empower.curtain',ch['target'])
     if seconds==6:
      d.action('movement',mode='to_target_front',target=ch['target'],stop_distance_cm=150,
       require_terrain_validation=True,require_trusted_registry=True);d.handled.add('knack.47102')
    else:
     token=_key(c);d.set_status('empowered_mark',2,receipt=token)
     d.action('followup_damage',coefficient_from_root=MARK,multiplier=1.,empower_receipt=token,
      use_current_trusted_strike_set=True,charge_again=False,trigger_recursive=False)
     d.handled.add('empower.mark')
  if root==WALL:
   d.set_status('windwall',4);d.set_status('gust_uses',15,uses=3)
   d.handled.update(('wall.block','wall.gust'))
   if not healing and d.selected(12109001):_layer(d,'tianxiang_umbrella_wuqu',healing_stance=False)
   if d.selected(12109201):
    if not _projected(d,12109201,64):_cd(d,WALL,-3000)
    d.handled.add('knack.47204')
  if root==BASIC:
   gust=d.status('gust_uses')
   if gust and gust['uses']>0:
    gust['uses']-=1
    if gust['uses']:d.own['statuses']['gust_uses']=gust
    else:d.remove_status('gust_uses')
    d.set_status('gust_cast',2,receipt=_key(c),qisha=d.selected(12109101))
    d.action('entry_branch',stage='gust',remaining=gust['uses'],original_source_root=BASIC,original_leaf=12112101,
     original_native_child_verified=False,local_damage_fallback='retained basic coefficient;replace normal chain')
    d.handled.add('wall.gust')
  if root==RETREAT:
   back=d.remove_status('umbrella_return')
   d.action('cleanse',target=d.actor,control=True,usable_while_suppressed=True,usable_while_launched=True)
   d.modify('allow_while_suppressed',1,operation='replace');d.modify('allow_while_launched',1,operation='replace')
   if back:
    d.action('entry_branch',stage='return',reuse_root_cd=True,charge_again=False)
    d.action('movement',mode='teleport_to_owned_umbrella',position=back['position'],require_terrain_validation=True,require_same_scope=True)
    wall=d.status('windwall')
    d.set_status('windwall',max(1.5,wall['until']-d.now)if wall else 1.5)
    d.handled.update(('retreat.return','retreat.wall'))
   else:
    if c.get('requested_stage')=='return':raise ValueError('Return window closed')
    if not _position(c.get('position')):raise ValueError('Owned umbrella origin required')
    d.set_status('umbrella_return',10,position=c['position'])
    d.action('movement',mode='retreat',distance_cm=300,direction='negative_owner_facing',require_terrain_validation=True)
    d.handled.add('retreat.cleanse')
  if root==REVIVE:
   p=_target(d,dead=True,team=True)
   if p is None:raise ValueError('Actual exhausted party member required')
   d.action('revive_target',target=p['actor'],expected_hp=list(p['hp']),hp_after=max(1,p['hp'][1]*30//100),
    target_generation=p['generation'],require_authenticated_team=True,require_exhausted=True,require_same_scope=True)
   d.handled.add('revive.party')
  if root==SHOW:
   counts['umbrella_walk']=not counts.get('umbrella_walk',False)
   d.action('presentation_stance',umbrella_walk=counts['umbrella_walk']);d.handled.add('show.toggle')
  if root==HOT:
   targets=_hot_targets(d)
   if not targets:raise ValueError('Actual living self or party HOT target required')
   _paid(d,9,5)
   for p in targets:
    d.set_status('hot:'+str(p['actor']),10.001,target=p['actor'],target_generation=p.get('generation',0),
     next_tick=now+1,end_at=now+10,receipt=_key(c))
   d.handled.update(('hot.tick','hot.cost'))
  if root==SONG:
   d.action('team_aura',duration=1800,radius_cm=3000,external_attack_multiplier=1.01,
    external_defense_multiplier=1.01,require_authenticated_party=True,do_not_stack_same_caster=True)
   d.handled.add('song.party')
  if root==RUSH:
   if not healing and not d.selected(12102101):raise ValueError('Combat rush requires committed Sushou Wuqu')
   second=d.remove_status('rush_second')if not healing else None
   if second:
    d.set_status('rush_second_cast',2,receipt=_key(c));d.action('entry_branch',stage='second_slash',original_leaf=RUSH,reuse_root_cd=True,charge_again=False,
     coefficient_policy='LOCAL second slash reuses original RUSH positive body;no second forward motion')
    d.handled.add('rush.second')
   else:d.action('movement',mode='rush_forward',distance_cm=1500 if healing else 1000,direction='owner_facing',require_terrain_validation=True)
   d.handled.update(('rush.gate','rush.distance'))
  if root==BURST:
   if d.selected(12110201):d.handled.add('knack.46102')
   if d.selected(12110101):
    until=counts.get('shun_until',0)
    if now>=until:counts['shun_until']=now+4;counts['shun_cd_pending']=True
    d.action('entry_branch',stage='shun',original_leaf=BURST,bypass_root_cd=True,do_not_start_root_cd=True,
     charge_again=True,until=counts['shun_until']);d.handled.add('knack.46104')
  if root==QIN and c.get('low_airborne')is True:d.modify('allow_low_airborne',1,operation='replace');d.handled.add('qin.control')
  if root in(SPIN,WALL)and longxin_teji_active(profile):
   _action(d,root,'client_visual_buff',buff_id=121401,target=d.actor,seconds=3 if root==SPIN else 4,
    policy='LOCAL original EquipTeJiBehaviorDecoTable61201 mBuffsArray121401 for equipped heart26201;client playback unverified')
 elif event=='before_damage':
  if root in(BASIC,BURST,SPIN,MARK):_area(d,{BASIC:'basic.area',BURST:'burst.area',SPIN:'spin.area',MARK:'mark.channel'}[root])
  if root==BURST and d.selected(12110301)and c.get('target_is_player')is False:
   d.modify('damage_multiplier',3,operation='multiply');d.handled.add('knack.46103')
  if root==MARK and d.selected(12114101)and c.get('target_is_player')is False:
   d.modify('damage_multiplier',1.3,operation='multiply');d.handled.add('knack.46903')
  if root==MARK and d.selected(12114201):
   n=_count(c)
   if n is not None and n>1:
    d.modify('damage_multiplier',1+min(POLICY_VALUES['mark_pojun_extra_target_cap'],
     POLICY_VALUES['mark_pojun_extra_target_add']*(n-1)),operation='multiply')
    d.handled.add('knack.46904')
  if root==SPIN:
   n=_count(c)
   if n is not None and n>1:d.modify('damage_multiplier',1+min(.5,.1*(n-1)),operation='multiply');d.handled.add('spin.more')
  if root==BLOOD:
   if d.selected(12104301)and c.get('target_is_player')is False:
    d.modify('damage_multiplier',1.5,operation='multiply');d.handled.add('knack.46303')
   if d.selected(12104101):
    n=_count(c)
    if n is not None and n>1:
     d.modify('damage_multiplier',1+min(POLICY_VALUES['blood_pojun_extra_target_cap'],
      POLICY_VALUES['blood_pojun_extra_target_add']*(n-1)),operation='multiply')
     d.handled.add('knack.46304')
   hp=c.get('target_hp_before')
   if type(hp)in(tuple,list)and len(hp)==2 and all(type(x)is int for x in hp)and hp[1]>0 and 0<hp[0]*5<=hp[1]:
    if 'tianxiang_blood_execute'not in c.get('existing_effects',()):
     d.modify('damage_multiplier',2,operation='multiply');d.modify('force_crit',1,operation='replace')
    d.handled.add('blood.execute')
  em=d.status('empowered_mark')
  if root==MARK and em and em['receipt']==c.get('empower_receipt'):
   d.modify('unblockable',1,operation='replace');d.handled.add('empower.mark')
   if c.get('target_is_player')is False and _count(c)==1:d.modify('damage_multiplier',2,operation='multiply')
   if d.selected(12106201):d.modify('crit_add',POLICY_VALUES['empower_pojun_crit_add']);d.handled.add('knack.47104')
  gust=d.status('gust_cast')
  if root==BASIC and gust and gust['receipt']==_key(c)and gust['qisha']and c.get('target_is_player')is False:
   d.modify('damage_multiplier',2,operation='multiply');d.handled.add('knack.47203')
 elif event=='hit'and _hit(c):
  hit_receipt=f"hit:{_key(c)}:{c.get('phase')}:{c.get('ordinal',0)}:{c['target']}"
  if not d.once(hit_receipt):return d.finish()
  if root==BLOOD:
   _cd(d,MARK,-1000);d.handled.add('blood.mark_cd')
   if c['killed']and c.get('target_is_elite')is True and d.once('elite:'+_key(c)):
    if 'tianxiang_blood_elite'not in c.get('existing_effects',()):d.heal(30);d.change_percent(9,30);_cd(d,BLOOD)
    d.handled.add('blood.elite')
   # 武曲仅由真实受方在同批恰一玩家命中后随伤害Store安装；NPC无此授权。
   if d.selected(12104201):d.handled.add('knack.46302')
   if d.selected(12104101)and c['damage']>0 and d.once('blood_explosions:'+_key(c)):
    d.action('periodic_area_damage',target=c['target'],coefficient_from_root=BLOOD,
     additional_hits=2,interval_seconds=.5,require_trusted_registry=True,
     trigger_recursive=False,charge_again=False,policy='LOCAL two additional original-coefficient explosions')
    d.handled.add('knack.46304')
  if root==QIN:_control(d,'suppress','qin.control')
  if root==SPIN:
   d.action('movement',mode='pull_targets',target=c['target'],anchor='trusted_umbrella_position',require_trusted_registry=True,require_terrain_validation=True)
   d.handled.add('spin.area')
   if _position(c.get('umbrella_position')):
    d.set_status('spin_blink',3,position=c['umbrella_position']);d.handled.add('spin.blink')
  if root==BASIC:
   gust=d.status('gust_cast')
   if gust and gust['receipt']==_key(c):_control(d,'blowaway','wall.gust')
  if root==BURST:
   if d.selected(12110201):_control(d,'suppress','knack.46102')
   d.action('stat_lease',tag='fanghua_longzhu',duration=3,speed_multiplier=1.5,refresh=True)
   d.handled.add('burst.longzhu')
  if root==MARK:
   n=_count(c)
   if n is not None and n>1:
    total=min(6000,(n-1)*1000);key='mark_cd:'+_key(c);old=counts.get(key,0)
    if total>old:_cd(d,SPIN,-(total-old));counts[key]=total
    d.handled.add('mark.spin_cd')
    if d.selected(12114201):d.handled.add('knack.46904')
   key='mark_dingli:'+_key(c);old=counts.get(key,0);gain=min(6,36-old)
   if gain>0:d.change(3,gain);counts[key]=old+gain
   d.handled.add('mark.longzhu')
   if d.selected(12114301):
    d.action('debuff',target=c['target'],tag='qi_disorder',duration=5,
     local_resource_recovery_multiplier=.5,
     movement_speed_percent=POLICY_VALUES['qi_disorder_movement_speed_percent'],
     require_trusted_hostile=True);d.handled.add('knack.46902')
   em=d.status('empowered_mark')
   if em and em['receipt']==c.get('empower_receipt'):
    _control(d,'launch','empower.mark')
    if c.get('target_super_armor')is True and d.once('empowered_team:'+em['receipt']):
     d.action('team_aura',duration=40,radius_cm=3000,external_attack_multiplier=1.05,require_authenticated_party=True)
     d.handled.add('empower.mark_team')
  if root==RUSH:
   second=d.status('rush_second_cast')
   if second and second['receipt']==_key(c):_control(d,'suppress','rush.second')
   else:
    if c.get('target_blocked',c.get('blocked'))is False:_control(d,'launch','rush.launch')
    if not healing:d.set_status('rush_second',6);d.handled.add('rush.second')
 elif event=='incoming':
  following=d.own['counters'].get(fusion.FOLLOW)
  if following and following['root']==fusion.POJUN:
   d.action('prevent_control',source_root=fusion.POJUN,target=d.actor)
  if c.get('control_applied')is True and c.get('control_kind')in('launch','knockdown','suppress'):
   _interrupt(d,'confirmed_enemy_control');d.remove_status('spring_armor')
  if d.status('spring_armor')and c.get('incoming_control_ordinary')is True:d.modify('immune_control',1,operation='replace');d.handled.add('knack.46702')
  if d.status('windwall')and c.get('incoming_ordinary')is True:d.modify('incoming_damage_multiplier',0,operation='replace');d.handled.add('wall.block')
  if d.status('sushou_counter')and c.get('incoming_ordinary')is True:
   d.modify('incoming_damage_multiplier',0,operation='replace')
   d.modify('immune_control',1,operation='replace')
   d.remove_status('sushou_counter')
   d.set_status('sushou_counter_ready',POLICY_VALUES['sushou_counter_ready_seconds'])
   d.set_status('sushou_counter_armor',POLICY_VALUES['sushou_counter_armor_seconds'])
   _action(d,SUSHOU,'superarmor_request',seconds=POLICY_VALUES['sushou_counter_armor_seconds'])
   _action(d,SUSHOU,'reduce_public_cooldown',groups=[0],to='now',
    local_missing_original_amount=True)
   if c.get('attacker_is_enemy')is True:
    _action(d,SUSHOU,'counter_attack',target=c.get('attacker'),coefficient_from_root=RUSH,
     require_trusted_hostile=True,trigger_recursive=False)
   d.handled.add('knack.46704')
  hp,mx=d.pair(0);incoming=c.get('incoming_damage')
  if (hp>0 and mx>0 and type(incoming)is int and incoming>0 and hp-incoming<mx*.2
      and d.modifiers.get('incoming_damage_multiplier',1)!=0
      and not d.status('passive_lock')and PASSIVE in profile.get('skills',())
      and 'tianxiang_junxulianwo'not in c.get('existing_effects',())):
   d.set_status('passive_immunity',3);d.set_status('passive_lock',65)
   d.own['statuses']['passive_immunity']['source']=PASSIVE;d.own['statuses']['passive_lock']['source']=PASSIVE
   _action(d,PASSIVE,'control_area',control='launch',seconds=2,radius_cm=500,require_trusted_registry=True,native_animation_verified=False)
   d.handled.update(('passive.threshold','passive.lock'))
   d.change(9,10);d.handled.add('passive.longzhu')
  if d.status('passive_immunity'):d.modify('incoming_damage_multiplier',0,operation='replace');d.handled.add('passive.threshold')
 elif event=='tick':
  fusion.tick(d,healing)
  interrupt=c.get('movement_accepted')is True or c.get('qinggong_accepted')is True
  ch=d.status('channel')
  if ch and(c.get('channel_control_interrupted')is True or c.get('channel_other_cast')is True
   or interrupt and(ch['root']==RAIN or c.get('qinggong_accepted')is True)):_interrupt(d,'accepted_movement_or_control');ch=None
  if counts.get('shun_cd_pending')and now>=counts.get('shun_until',0):
   _action(d,BURST,'cooldown_set',skill=BURST,milliseconds=max(0,round((counts['shun_until']+12-now)*1000)),from_now=True)
   counts['shun_cd_pending']=False;d.handled.add('knack.46104')
  if healing:
   due=counts.setdefault('next_restore',now+1)
   if now>=due:
    if 'tianxiang_stance_restore'not in c.get('existing_effects',()):d.change(9,1)
    counts['next_restore']=now+1;d.handled.add('stance.restore')
  if ch and now>=ch['next_tick']and(now<=ch['end_at']or ch['root']==CURTAIN and now<=ch['end_at']+ch['interval']):
   source=ch['root'];d.own['statuses']['channel']['next_tick']=now+ch['interval']
   if source==SPRING:
    _group_heal(d,SPRING,2,self_always=True);d.modify('replace_builtin_heal',1,operation='replace');d.handled.add('spring.channel')
   elif source==RAIN:
    p=_rain_target(d,ch)
    if p is None or d.pair(9)[0]<2:_interrupt(d,'target_or_resource_unavailable')
    else:
     d.spend(9,2);spring=d.status('spring_layers');layers=min(3,1+(spring['layers']if spring else 0))
     d.set_status('spring_layers',12,layers=layers);_heal(d,RAIN,p,5,multiplier=1+1.7*layers/3)
     d.own['statuses']['spring_layers']['source']=RAIN
     hot=d.status('hot:'+str(p['actor']))
     if hot:
      d.set_status('hot:'+str(p['actor']),10.001,target=p['actor'],target_generation=p.get('generation',0),next_tick=hot['next_tick'],end_at=now+10,receipt=hot['receipt'])
      d.own['statuses']['hot:'+str(p['actor'])]['source']=HOT;d.handled.add('rain.refresh')
     d.handled.update(('rain.channel','rain.cost','rain.spring'))
     d.modify('replace_builtin_heal',1,operation='replace')
   elif source==RECOVER:
    mana=d.pair(1)[0];cur,mx=d.pair(9);amount=min(10,mana,mx-cur)
    if amount>0:d.spend(1,amount);d.change(9,amount);d.handled.add('recover.convert')
    else:_interrupt(d,'conversion_complete_or_no_mana')
   elif source==CURTAIN:
    if _hostile(c)and c['target']==ch['target']and c['target_generation']==ch['target_generation']:
     if c.get('target_is_player')is False:
      _action(d,CURTAIN,'periodic_area_damage',target=ch['target'],coefficient_from_root=CURTAIN,
       additional_hits=1,trigger_recursive=False,require_trusted_registry=True,replace_existing_periodic_schedule=True,
       coefficient_policy='LOCAL 玉帘原根与全部子段零伤害字段；沿用原寒林第一式12112101正系数每秒一次，无原服数值声明')
      d.handled.add('curtain.npc_dot')
   elif source in(SPIN,MARK):
    _action(d,source,'periodic_area_damage',coefficient_from_root=source,
     additional_hits=1,require_trusted_registry=True,trigger_recursive=False,
     replace_existing_periodic_schedule=True)
  if ch and ch['root']==CURTAIN and now>=ch['end_at']:
   if _hostile(c)and c['target']==ch['target']and c['target_generation']==ch['target_generation']:_bind(d,5,'curtain.bind',ch['target'])
   _interrupt(d,'completed')
  for tag,value in list(d.own['statuses'].items()):
   if tag.startswith('hot:')and now>=value['next_tick']and now<=value['end_at']:
    if value['target']==d.actor:p=_self(d)
    else:p=next((p for p in _party(d)if p['actor']==value['target']and p['generation']==value['target_generation']),None)
    if p:
     _heal(d,HOT,p,1);d.modify('replace_builtin_heal',1,operation='replace');d.handled.add('hot.tick')
    d.own['statuses'][tag]['next_tick']=now+1
 return d.finish()

def feature_matrix():
 return [dict(feature=f,root=r,description=t,owner=o,
  status='pure_candidate_owner_adapter_pending'if o=='new'else'delegated_existing_owner_not_reverified',runtime_verified=False)
  for f,r,t,o in FEATURES]
