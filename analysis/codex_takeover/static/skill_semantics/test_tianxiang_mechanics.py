"""Current-version Tianxiang per-clause pure proposals; no live character IO."""
from pathlib import Path
import copy
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from career_profiles import load_profiles
from native_knack_effects import expand_groups
from native_career_mechanic_state import NAMESPACE
import native_tianxiang_mechanics as t
ACTOR=281475032260659;ALLY=ACTOR+1;OTHER=ACTOR+2;ENEMY=(2<<48)+991
SCOPE=(ACTOR,10001,'tianxiang',0)

class TianxiangTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.base=load_profiles(130)[7]
 def setUp(self):
  self.profile=copy.deepcopy(self.base);self.state={'kept':[1],NAMESPACE:{'6':{'kept':True}}}
  self.powers={0:(500,1000),1:(100,100),3:(20,100),4:(500,1000),9:(50,100)}
  self.now=100.;self.serial=0;self.plans=[]
  self.party=[dict(actor=a,hp=hp,scope=(a,*SCOPE[1:]),alive=True,is_party=True,generation=1,distance_cm=500)
   for a,hp in((ACTOR,(500,1000)),(ALLY,(100,1000)),(OTHER,(600,1000)))]
 def select(self,g):self.profile['_knack_deco_groups']=[g];self.profile['deco_ids']=expand_groups([g])
 def context(self,root,**kw):
  self.serial+=1
  c=dict(scope=SCOPE,powers=copy.deepcopy(self.powers),now=self.now,root=root,
   phase=root,flow=self.serial,generation=1,ordinal=1,event_id=str(self.serial),
   target=ALLY if root in(t.HOT,t.RAIN,t.REVIVE)else ENEMY,target_generation=1,
   target_alive=True,target_is_enemy=True,target_is_player=False,target_super_armor=False,
   target_hp_before=(1000,1000),target_is_elite=False,target_count=1,
   hit=True,damage=100,killed=False,accepted=True,native_healing_stance=False,
   party_authorized=True,trusted_party=copy.deepcopy(self.party),position=(1000,1000,1000,0))
  c.update(kw);return c
 def apply(self,event,root,**kw):
  c=self.context(root,**kw);before=copy.deepcopy((self.profile,self.state,self.powers))
  p=t.evaluate(event,self.profile,self.state,c)
  self.assertEqual((self.profile,self.state,self.powers),before)
  p.validate(self.profile,self.state,c);self.state=p.install(self.state);self.powers.update(p.power_changes());self.plans.append(p)
  self.assertEqual(self.state['kept'],[1]);self.assertEqual(self.state[NAMESPACE]['6'],{'kept':True})
  return p
 def actions(self,kind=None):
  rows=[a for p in self.plans for a in p.actions];return rows if kind is None else[a for a in rows if a['kind']==kind]
 def step(self,seconds=1,**kw):self.now+=seconds;return self.apply('tick',0,**kw)
 def healing(self):self.apply('cast',t.STANCE)
 def rain_stacks(self):
  self.healing();self.apply('cast',t.RAIN)
  for _ in range(3):self.step(.5)
 def empower(self,source,**kw):
  self.apply('cast',source,native_healing_stance=source in t.HEAL_ONLY)
  return self.apply('cast',t.EMPOWER,**kw)
 def feature(self,f):
  groups={46102:12110201,46103:12110301,46104:12110101,46302:12104201,46303:12104301,
   46304:12104101,46702:12102201,46703:12102301,46704:12102101,46902:12114301,
   46903:12114101,46904:12114201,47102:12106301,47103:12106101,47104:12106201,
   47203:12109101,47204:12109201}
  if f.startswith('knack.'):self.select(groups[int(f.split('.')[1])])
  if f in('sushou.lowest','sushou.cost'):self.apply('cast',t.SUSHOU)
  elif f in('sushou.spring','sushou.refund'):self.rain_stacks();self.apply('cast',t.SUSHOU)
  elif f=='spring.channel':self.apply('cast',t.SPRING,native_healing_stance=True);self.step()
  elif f=='blood.mark_cd':self.apply('hit',t.BLOOD)
  elif f=='blood.execute':self.apply('before_damage',t.BLOOD,target_hp_before=(200,1000))
  elif f=='blood.elite':self.apply('hit',t.BLOOD,killed=True,target_is_elite=True)
  elif f in('curtain.channel','curtain.player_defense','curtain.npc_dot','curtain.bind'):
   self.apply('cast',t.CURTAIN,target_is_player=f=='curtain.player_defense')
   if f=='curtain.npc_dot':self.step(target=ENEMY)
   if f=='curtain.bind':
    for _ in range(3):self.step(target=ENEMY)
  elif f=='empower.gate':self.empower(t.MARK)
  elif f=='empower.spring':self.empower(t.SPRING)
  elif f in('empower.mark','empower.mark_team'):
   self.empower(t.MARK,flow=81)
   self.apply('before_damage'if f=='empower.mark'else'hit',t.MARK,
    empower_receipt=f'{t.EMPOWER}:81:1',target_super_armor=True)
  elif f=='empower.curtain':self.empower(t.CURTAIN)
  elif f=='empower.rain':self.empower(t.RAIN,target=ALLY)
  elif f in('empower.spin','spin.blink'):
   self.apply('hit',t.SPIN,umbrella_position=(1100,1000,1000,0))
   if f=='empower.spin':self.apply('cast',t.EMPOWER)
  elif f=='qin.control':self.apply('hit',t.QIN)
  elif f=='spin.area':self.apply('hit',t.SPIN)
  elif f=='spin.more':self.apply('before_damage',t.SPIN,target_count=4)
  elif f=='wall.block':self.apply('cast',t.WALL);self.apply('incoming',0,incoming_ordinary=True)
  elif f=='wall.gust':self.apply('cast',t.WALL);self.apply('cast',t.BASIC,flow=81);self.apply('hit',t.BASIC,flow=81)
  elif f in('burst.area','basic.area'):self.apply('before_damage',t.BURST if f=='burst.area'else t.BASIC)
  elif f=='burst.longzhu':self.apply('hit',t.BURST,longzhu_earned=True)
  elif f in('retreat.cleanse','retreat.return','retreat.wall'):
   self.apply('cast',t.RETREAT)
   if f!='retreat.cleanse':self.apply('cast',t.RETREAT)
  elif f=='revive.party':
   self.party[1].update(hp=(0,1000),alive=False);self.apply('cast',t.REVIVE,native_healing_stance=True)
  elif f=='mark.channel':self.apply('cast',t.MARK)
  elif f=='mark.spin_cd':self.apply('hit',t.MARK,target_count=8)
  elif f=='mark.longzhu':self.apply('hit',t.MARK,longzhu_earned=True)
  elif f=='show.toggle':self.apply('cast',t.SHOW)
  elif f in('hot.tick','hot.cost'):
   self.apply('cast',t.HOT,native_healing_stance=True)
   if f=='hot.tick':self.step()
  elif f.startswith('rain.'):
   self.healing()
   if f=='rain.refresh':self.apply('cast',t.HOT)
   self.apply('cast',t.RAIN)
   if f!='rain.channel':self.step(.5)
  elif f=='stance.toggle':self.healing()
  elif f=='stance.restore':self.healing();self.step()
  elif f=='recover.convert':self.apply('cast',t.RECOVER,native_healing_stance=True);self.step()
  elif f=='song.party':self.apply('cast',t.SONG)
  elif f in('rush.gate','rush.distance','rush.second','rush.launch'):
   self.select(12102101);self.apply('cast',t.RUSH,flow=80)
   if f=='rush.launch':self.apply('hit',t.RUSH,flow=80,target_blocked=False)
   if f=='rush.second':
    self.apply('hit',t.RUSH,flow=80);self.apply('cast',t.RUSH,flow=81);self.apply('hit',t.RUSH,flow=81)
  elif f.startswith('passive.'):
   self.apply('incoming',0,incoming_damage=400,longzhu_earned=f=='passive.longzhu')
  elif f in('knack.46102','knack.46103','knack.46104'):
   self.apply('cast',t.BURST)
   if f=='knack.46102':self.apply('hit',t.BURST)
   if f=='knack.46103':self.apply('before_damage',t.BURST)
   if f=='knack.46104':self.step(4)
  elif f=='knack.46302':self.apply('hit',t.BLOOD)
  elif f=='knack.46304':
   self.apply('hit',t.BLOOD);self.apply('before_damage',t.BLOOD,target_count=8)
  elif f=='knack.46303':self.apply('before_damage',t.BLOOD)
  elif f in('knack.46702','knack.46703'):
   self.apply('cast',t.SPRING,native_healing_stance=True)
   if f=='knack.46702':self.apply('incoming',0,incoming_control_ordinary=True)
  elif f=='knack.46704':self.apply('cast',t.SUSHOU);self.apply('incoming',0,incoming_ordinary=True,attacker=ENEMY,attacker_is_enemy=True)
  elif f=='knack.46902':self.apply('hit',t.MARK,target_count=8)
  elif f=='knack.46904':
   self.apply('hit',t.MARK,target_count=8);self.apply('before_damage',t.MARK,target_count=8)
  elif f=='knack.46903':self.apply('before_damage',t.MARK)
  elif f=='knack.47102':self.empower(t.CURTAIN)
  elif f=='knack.47103':self.empower(t.SPRING)
  elif f=='knack.47104':
   self.empower(t.MARK,flow=81);self.apply('before_damage',t.MARK,empower_receipt=f'{t.EMPOWER}:81:1')
  elif f=='knack.47203':
   self.apply('cast',t.WALL);self.apply('cast',t.BASIC,flow=81);self.apply('before_damage',t.BASIC,flow=81)
  elif f=='knack.47204':self.apply('cast',t.WALL)
  else:raise AssertionError('Missing '+f)

 def test_blood_zero_damage_hit_reduces_mark_cooldown_once_without_explosions_or_control(self):
  for player in(False,True):
   with self.subTest(target_is_player=player):
    self.select(12104101)
    c=self.context(t.BLOOD,hit=True,damage=0,target_is_player=player)
    p=t.evaluate('hit',self.profile,self.state,c)
    self.assertEqual([(a['kind'],a.get('skill'),a.get('delta_ms'))for a in p.actions],
     [('cooldown',t.MARK,-1000)])
    self.assertFalse(p.power_changes())
    installed=p.install(self.state)
    repeated=t.evaluate('hit',self.profile,installed,c)
    self.assertTrue(repeated.duplicate);self.assertFalse(repeated.actions)
    self.assertFalse(repeated.power_changes())
 def test_blood_miss_and_other_root_zero_damage_do_not_emit_hit_effects(self):
  for root,hit in((t.BLOOD,False),(t.MARK,True)):
   with self.subTest(root=root,hit=hit):
    p=t.evaluate('hit',self.profile,self.state,self.context(root,hit=hit,damage=0))
    self.assertFalse(p.actions);self.assertFalse(p.power_changes())

 def test_no_party_no_virtual_heal_or_revive(self):
  p=self.apply('cast',t.SUSHOU,party_authorized=False)
  self.assertEqual(p.power_changes()[0],(600,1000));self.assertFalse(self.actions('heal_target'))
  self.healing()
  with self.assertRaises(ValueError):self.apply('cast',t.REVIVE,party_authorized=False)
 def test_sushou_guards_service_or_unknown_source_without_counterattack(self):
  for enemy in(False,None):
   self.select(12102101);self.apply('cast',t.SUSHOU)
   p=self.apply('incoming',0,incoming_ordinary=True,attacker=ENEMY,attacker_is_enemy=enemy)
   self.assertEqual(p.modifiers['incoming_damage_multiplier'],0)
   self.assertFalse(any(a['kind']=='counter_attack'for a in p.actions))
 def test_party_requires_scope_identity_alive_distance_and_generation(self):
  self.party[1]['scope']=(ALLY,99999,'wrong',0);self.party[2]['distance_cm']=999999
  p=self.apply('cast',t.SUSHOU);self.assertFalse(any(a['kind']=='heal_target'for a in p.actions))
  self.party[1]['scope']=(ALLY,*SCOPE[1:]);self.party[1]['generation']=None
  self.assertEqual(t._party(t.Draft('tick',self.profile,self.state,self.context(0))),[self.party[0]])
 def test_rain_six_ticks_exact_cost_and_no_backlog(self):
  self.apply('cast',t.RAIN,native_healing_stance=True)
  for _ in range(6):self.step(.5,existing_effects=['tianxiang_stance_restore'])
  self.assertEqual(self.powers[9],(38,100));self.assertEqual(len(self.actions('heal_target')),6)
  self.step(100,existing_effects=['tianxiang_stance_restore']);self.assertEqual(self.powers[9],(38,100))
 def test_rain_cannot_heal_when_resource_insufficient(self):
  self.powers[9]=(1,100);self.apply('cast',t.RAIN,native_healing_stance=True)
  p=self.step(.5,existing_effects=['tianxiang_stance_restore'])
  self.assertFalse(p.power_changes());self.assertFalse(self.actions('heal_target'));self.assertFalse(self.state[NAMESPACE]['7']['statuses'].get('channel'))
 def test_sushou_does_not_double_charge_owner_cost_receipt(self):
  p=self.apply('cast',t.SUSHOU,paid_costs={9:20});self.assertNotIn(9,p.power_changes())
 def test_rain_hot_refresh_is_target_specific_and_generation_bound(self):
  self.apply('cast',t.HOT,native_healing_stance=True);self.apply('cast',t.RAIN)
  self.step(.5);hot=self.state[NAMESPACE]['7']['statuses']['hot:'+str(ALLY)]
  self.assertEqual(hot['end_at'],110.5)
  self.party[1]['generation']=2;p=self.step(.5)
  self.assertFalse(any(a['kind']=='heal_target'and a['target']==ALLY for a in p.actions))
 def test_hot_is_original_group_heal_including_self_and_party(self):
  self.apply('cast',t.HOT,native_healing_stance=True)
  statuses=self.state[NAMESPACE]['7']['statuses']
  self.assertTrue(all('hot:'+str(actor)in statuses for actor in(ACTOR,ALLY,OTHER)))
  self.assertNotIn('hot:'+str(ENEMY),statuses)
  p=self.step()
  self.assertEqual(self.powers[0],(510,1000))
  self.assertEqual({a['target']for a in p.actions if a['kind']=='heal_target'},{ALLY,OTHER})
 def test_hot_solo_applies_to_self_without_party_or_friendly_target(self):
  self.apply('cast',t.HOT,native_healing_stance=True,party_authorized=False,target=ENEMY)
  statuses=self.state[NAMESPACE]['7']['statuses']
  self.assertIn('hot:'+str(ACTOR),statuses)
  self.assertFalse(any(tag.startswith('hot:')and tag!='hot:'+str(ACTOR)for tag in statuses))
  self.step(1,party_authorized=False,target=ENEMY)
  self.assertEqual(self.powers[0],(510,1000))
 def test_lightfoot_and_confirmed_control_cancel_channels(self):
  self.apply('cast',t.CURTAIN);self.step(qinggong_accepted=True)
  self.step(3,target=ENEMY);self.assertFalse(self.actions('control'))
  self.apply('cast',t.MARK);self.apply('incoming',0,control_applied=True,control_kind='launch')
  self.assertFalse(self.state[NAMESPACE]['7']['statuses'].get('channel'))
 def test_ordinary_walking_only_interrupts_rain_not_spring(self):
  self.apply('cast',t.SPRING,native_healing_stance=True);self.step(movement_accepted=True)
  self.assertIsNotNone(self.state[NAMESPACE]['7']['statuses'].get('channel'))
  self.apply('cast',t.RAIN);self.step(.5,movement_accepted=True)
  self.assertIsNone(self.state[NAMESPACE]['7']['statuses'].get('channel'))
 def test_umbrella_three_uses_and_no_regrant_same_cast_new_eventid(self):
  self.apply('cast',t.WALL,flow=50)
  for flow in range(3):self.apply('cast',t.BASIC,flow=flow)
  p=self.apply('cast',t.BASIC,flow=99);self.assertFalse(p.actions)
  self.apply('cast',t.WALL,flow=50,event_id='new-id');self.assertFalse(self.state[NAMESPACE]['7']['statuses'].get('gust_uses'))
 def test_return_exact_ten_seconds_and_no_unbounded_second(self):
  self.apply('cast',t.RETREAT);self.now=109.999
  p=self.apply('cast',t.RETREAT);self.assertEqual(self.actions('movement')[-1]['position'],[1000,1000,1000,0])
  self.assertFalse(self.state[NAMESPACE]['7']['statuses'].get('umbrella_return'))
  self.now=110
  with self.assertRaises(ValueError):self.apply('cast',t.RETREAT,requested_stage='return')
 def test_empower_only_actual_channel_and_no_implicit_three_step_heal(self):
  with self.assertRaises(ValueError):self.apply('cast',t.EMPOWER)
  self.healing()
  with self.assertRaises(ValueError):self.apply('cast',t.EMPOWER)
 def test_empower_uses_original_channel_target_not_new_target(self):
  self.apply('cast',t.RAIN,native_healing_stance=True,target=ALLY)
  p=self.apply('cast',t.EMPOWER,target=OTHER)
  self.assertEqual(next(a for a in p.actions if a['kind']=='heal_target')['target'],ALLY)
 def test_emphasis_mark_receipt_is_required_not_arbitrary_flag(self):
  self.empower(t.MARK,flow=81)
  p=self.apply('before_damage',t.MARK,empower_receipt='fake')
  self.assertNotIn('unblockable',p.modifiers);self.assertNotIn('damage_multiplier',p.modifiers)
 def test_shun_window_not_refreshed_every_cast_and_cd_once(self):
  self.select(12110101);self.apply('cast',t.BURST);self.step(1)
  self.apply('cast',t.BURST);self.assertEqual(self.state[NAMESPACE]['7']['counters']['shun_until'],104)
  self.step(3);self.step(1);self.assertEqual(len(self.actions('cooldown_set')),1)
 def test_mark_cd_and_dingli_caps_not_per_target_duplicate(self):
  for n in range(12):self.apply('hit',t.MARK,flow=42,ordinal=n,target=ENEMY+n,target_count=10,longzhu_earned=True)
  self.assertEqual(self.powers[3],(56,100))
  self.assertEqual(sum(-a.get('delta_ms',0)for a in self.actions('cooldown')),6000)
 def test_unknown_player_elite_armor_blocked_never_assumed(self):
  self.apply('hit',t.BLOOD,killed=True,target_is_elite=None);self.assertEqual(self.powers[0],(500,1000))
  self.apply('hit',t.RUSH,target_blocked=None);self.assertFalse(self.actions('control'))
  self.select(12109101);self.apply('cast',t.WALL);self.apply('cast',t.BASIC,flow=81)
  p=self.apply('before_damage',t.BASIC,flow=81,target_is_player=None);self.assertNotIn('damage_multiplier',p.modifiers)
 def test_passive_strict_threshold_lockout_and_wall_no_wasted_trigger(self):
  p=self.apply('incoming',0,incoming_damage=300);self.assertNotIn('incoming_damage_multiplier',p.modifiers)
  self.apply('cast',t.WALL);p=self.apply('incoming',0,incoming_damage=900,incoming_ordinary=True)
  self.assertNotIn('passive.threshold',p.handled)
  self.now+=4;p=self.apply('incoming',0,incoming_damage=900)
  self.assertEqual(p.modifiers['incoming_damage_multiplier'],0)
  self.now+=3;p=self.apply('incoming',0,incoming_damage=900);self.assertNotIn('incoming_damage_multiplier',p.modifiers)
 def test_dead_actor_no_passive_revive_and_reset_namespace_only(self):
  self.apply('cast',t.WALL);self.powers[0]=(0,1000)
  with self.assertRaises(ValueError):self.apply('cast',t.SUSHOU)
  p=self.apply('tick',0);self.assertFalse(p.power_changes());self.assertEqual(self.state[NAMESPACE]['7']['statuses'],{})
 def test_jianxiang_never_created_consumed_or_given_resource9_here(self):
  self.apply('cast',t.SUSHOU);self.select(12109001);self.apply('cast',t.WALL)
  self.assertEqual(self.powers[9],(30,100));self.assertTrue(all(a['owner']=='native_skill_buff_layers'for a in self.actions('delegate')))
  self.assertFalse(any('125105'in str(v)for v in self.state[NAMESPACE]['7']['statuses'].values()))
 def test_jianxiang_precise_original_attack_callback_delegated_once(self):
  self.apply('cast',t.BASIC,flow=42,phase=12112101)
  self.apply('cast',t.BASIC,flow=42,phase=12112101,event_id='retry')
  self.apply('cast',t.BASIC,flow=43,phase=t.BASIC)
  delegates=[a for a in self.actions('delegate')if a['operation']=='tianxiang_attack_cost']
  self.assertEqual(len(delegates),1);self.assertEqual(delegates[0]['skill'],12112101)
  self.assertEqual(self.powers[9],(50,100))
 def test_interrupt_spring_removes_armor_and_speed_lease(self):
  self.select(12102201);self.apply('cast',t.SPRING,native_healing_stance=True)
  self.apply('cast',t.SUSHOU)
  p=self.apply('incoming',0,incoming_control_ordinary=True)
  self.assertNotIn('immune_control',p.modifiers);self.assertTrue(self.actions('revoke_effect_lease'))
 def test_stale_party_self_hp_does_not_create_phantom_healing(self):
  self.powers[0]=(1000,1000)
  p=self.apply('cast',t.SUSHOU,party_authorized=False)
  self.assertFalse(p.power_changes().get(0));self.assertFalse(self.actions('delegate'))
 def test_tick_and_passive_actions_keep_their_actual_source_root(self):
  self.apply('cast',t.CURTAIN)
  for _ in range(3):self.step(target=ENEMY)
  self.assertEqual(self.actions('control')[-1]['source_root'],t.CURTAIN)
  p=self.apply('incoming',0,incoming_damage=900)
  self.assertEqual(next(a for a in p.actions if a['kind']=='control_area')['source_root'],t.PASSIVE)
 def test_rain_original_amount_preferred_spring_cap_and_low_air_fact(self):
  self.apply('cast',t.RAIN,native_healing_stance=True)
  for _ in range(5):self.step(.5,original_heal_amount=30)
  self.assertEqual(self.state[NAMESPACE]['7']['statuses']['spring_layers']['layers'],3)
  self.assertEqual(self.actions('heal_target')[-1]['amount'],81)
  p=self.apply('cast',t.QIN,low_airborne=True);self.assertEqual(p.modifiers['allow_low_airborne'],1)
 def test_revive_living_unknown_and_outsider_rejected(self):
  with self.assertRaises(ValueError):self.apply('cast',t.REVIVE,native_healing_stance=True)
  self.party[1].update(hp=(0,1000),alive=False,is_party=False)
  with self.assertRaises(ValueError):self.apply('cast',t.REVIVE,native_healing_stance=True)
 def test_revive_can_use_explicit_raid_member_without_healing_other_party(self):
  row=copy.deepcopy(self.party[1]);row.update(hp=(0,1000),alive=False,is_party=False,is_team_member=True)
  p=self.apply('cast',t.REVIVE,native_healing_stance=True,party_authorized=False,
   team_authorized=True,trusted_team=[row])
  self.assertEqual(p.actions[0]['target'],ALLY);self.assertTrue(p.actions[0]['require_authenticated_team'])
 def test_unchanged_root_hit_receipt_cannot_reapply_on_new_event_label(self):
  self.apply('hit',t.BLOOD,flow=42,event_id='a');p=self.apply('hit',t.BLOOD,flow=42,event_id='b')
  self.assertFalse(p.actions)
 def test_spring_source_lease_replacement_stops_old_periodic_schedule(self):
  self.apply('cast',t.MARK);p=self.step()
  self.assertTrue(next(a for a in p.actions if a['kind']=='periodic_area_damage')['replace_existing_periodic_schedule'])
 def test_same_scope_duplicate_scene_reuse_and_cas(self):
  c=self.context(t.SUSHOU,event_id='same');p=t.evaluate('cast',self.profile,self.state,c)
  before=copy.deepcopy(self.state);self.state=p.install(self.state);self.powers.update(p.power_changes());c['powers']=self.powers
  q=t.evaluate('cast',self.profile,self.state,c);self.assertTrue(q.duplicate);self.assertFalse(q.power_changes())
  c['scope']=(ACTOR,10001,'new-scene',0);q=t.evaluate('cast',self.profile,self.state,c);self.assertFalse(q.duplicate)
  with self.assertRaises(ValueError):p.validate(self.profile,self.state,c)
  with self.assertRaises(ValueError):p.install(self.state)
 def test_real_temp_store_failed_heal_preserves_namespace_then_retry_once(self):
  from native_purchase_store import PurchaseStore
  c=self.context(t.BLOOD,killed=True,target_is_elite=True);p=t.evaluate('hit',self.profile,self.state,c)
  before=copy.deepcopy(self.state)
  with tempfile.TemporaryDirectory()as folder:
   store=PurchaseStore(Path(folder)/'tianxiang.json',ACTOR,{},initial_powers={0:self.powers[0],1:self.powers[1]})
   store._commit(store.state);saved=store.path.read_bytes();proposed=copy.deepcopy(store.state);proposed.powers[0]=p.power_changes()[0]
   with patch('native_purchase_store.os.replace',side_effect=OSError('full')):
    with self.assertRaises(OSError):store._commit(proposed)
   self.assertEqual(self.state,before);self.assertEqual(store.path.read_bytes(),saved);self.assertEqual(self.powers[0],(500,1000))
   store._commit(proposed);self.state=p.install(self.state);self.powers.update(p.power_changes());c['powers']=self.powers
   q=t.evaluate('hit',self.profile,self.state,c);self.assertTrue(q.duplicate);self.assertFalse(q.power_changes())
 def test_sushou_wuqu_waives_cost_and_heal_then_consumes_counter_and_grants_armor_window(self):
  self.select(12102101);cast=self.apply('cast',t.SUSHOU)
  self.assertEqual(self.powers[9],(50,100));self.assertEqual(self.powers[0],(500,1000))
  self.assertFalse(self.actions('heal_target'))
  claim=next(a for a in cast.actions if a['kind']=='resource_owner_claim')
  self.assertEqual((claim['pools'],claim['source_root'],claim['suppress_duplicate_cost_extra']),([9],t.SUSHOU,True))
  self.assertEqual(self.state[NAMESPACE]['7']['statuses']['sushou_counter']['until'],100.8)
  p=self.apply('incoming',0,incoming_ordinary=True,incoming_control_ordinary=True,
   attacker=ENEMY,attacker_is_enemy=True)
  self.assertEqual(p.modifiers['incoming_damage_multiplier'],0);self.assertEqual(p.modifiers['immune_control'],1)
  self.assertTrue(any(a['kind']=='counter_attack'and a['source_root']==t.SUSHOU for a in p.actions))
  armor=[a for a in p.actions if a['kind']=='superarmor_request']
  self.assertEqual([(a['seconds'],a['source_root'])for a in armor],[(1,t.SUSHOU)])
  statuses=self.state[NAMESPACE]['7']['statuses']
  self.assertNotIn('sushou_counter',statuses)
  self.assertEqual(statuses['sushou_counter_ready']['until'],110)
  self.assertEqual(statuses['sushou_counter_armor']['until'],101)
  q=self.apply('incoming',0,incoming_ordinary=True,attacker=ENEMY+1,attacker_is_enemy=True)
  self.assertNotIn('incoming_damage_multiplier',q.modifiers)
  self.assertFalse(any(a['kind']=='counter_attack'for a in q.actions))
 def test_blood_and_mark_pojun_damage_scales_with_actual_target_count_with_local_caps(self):
  for root,group in((t.BLOOD,12104101),(t.MARK,12114201)):
   with self.subTest(root=root,group=group):
    self.select(group)
    for count,expected in((1,None),(2,1.1),(3,1.2),(6,1.5),(8,1.5),(None,None)):
     p=self.apply('before_damage',root,target_count=count)
     if expected is None:self.assertNotIn('damage_multiplier',p.modifiers)
     else:self.assertAlmostEqual(p.modifiers['damage_multiplier'],expected)
     self.assertFalse(any(a['kind']=='cooldown'for a in p.actions))
 def test_mark_wuqu_slow_is_attached_to_current_target_condition(self):
  self.select(12114301);p=self.apply('hit',t.MARK,target_count=8)
  deb=next(a for a in p.actions if a['kind']=='debuff')
  self.assertEqual((deb['target'],deb['tag'],deb['movement_speed_percent']), (ENEMY,'qi_disorder',-30))
  self.assertEqual(deb['local_resource_recovery_multiplier'],.5)
 def test_empower_pojun_crit_changes_from_fifty_to_thirty_five_percent(self):
  self.select(12106201)
  self.empower(t.MARK,flow=81)
  p=self.apply('before_damage',t.MARK,empower_receipt=f'{t.EMPOWER}:81:1')
  self.assertAlmostEqual(p.modifiers['crit_add'],.35)

ACTION_EXPECT={
 'sushou.lowest':('heal_target',dict(target=ALLY,amount=100)),
 'spring.channel':('heal_target',dict(amount=20)),
 'blood.mark_cd':('cooldown',dict(skill=t.MARK,delta_ms=-1000)),
 'curtain.player_defense':('debuff',dict(external_defense_multiplier=.95,internal_defense_multiplier=.95)),
 'curtain.npc_dot':('periodic_area_damage',dict(source_root=t.CURTAIN)),
 'curtain.bind':('control',dict(control='bind',seconds=5,on_control_success_resource_drain_percent=20)),
 'empower.spring':('heal_target',dict(amount=300)),
 'empower.mark':('followup_damage',dict(coefficient_from_root=t.MARK,charge_again=False)),
 'empower.mark_team':('team_aura',dict(duration=40,external_attack_multiplier=1.05)),
 'empower.curtain':('control',dict(control='bind',seconds=5)),
 'empower.rain':('heal_target',dict(amount=300,target=ALLY)),
 'empower.spin':('entry_branch',dict(do_not_start_root_cd=True,charge_again=False)),
 'qin.control':('control',dict(control='suppress')),
 'spin.area':('movement',dict(mode='pull_targets')),
 'wall.gust':('control',dict(control='blowaway')),
 'burst.area':('attack_shape',dict(no_extra_damage=True)),
 'burst.longzhu':('stat_lease',dict(duration=3,speed_multiplier=1.5)),
 'retreat.cleanse':('movement',dict(distance_cm=300,direction='negative_owner_facing')),
 'retreat.return':('movement',dict(mode='teleport_to_owned_umbrella')),
 'basic.area':('attack_shape',dict(replace_target_set=True)),
 'revive.party':('revive_target',dict(target=ALLY,hp_after=300,require_exhausted=True)),
 'mark.spin_cd':('cooldown',dict(skill=t.SPIN,delta_ms=-6000)),
 'show.toggle':('presentation_stance',dict(umbrella_walk=True)),
 'hot.tick':('heal_target',dict(amount=10)),
 'stance.toggle':('stance',dict(native_buff=121180,operation='set')),
 'song.party':('team_aura',dict(duration=1800,external_attack_multiplier=1.01,external_defense_multiplier=1.01)),
 'rush.distance':('movement',dict(distance_cm=1000)),
 'rush.launch':('control',dict(control='launch')),
 'rush.second':('control',dict(control='suppress')),
 'passive.threshold':('control_area',dict(control='launch')),
 'knack.46102':('control',dict(control='suppress')),
 'knack.46104':('cooldown_set',dict(milliseconds=12000)),
 'knack.46304':('periodic_area_damage',dict(additional_hits=2,trigger_recursive=False)),
 'knack.46703':('stat_lease',dict(speed_multiplier=1.2)),
 'knack.46704':('counter_attack',dict(coefficient_from_root=t.RUSH)),
 'knack.46902':('debuff',dict(tag='qi_disorder',local_resource_recovery_multiplier=.5,movement_speed_percent=-30)),
 'knack.46904':('cooldown',dict(skill=t.SPIN,delta_ms=-6000)),
 'knack.47102':('control',dict(control='bind',seconds=6)),
 'knack.47103':('heal_target',dict(amount=900)),
 'knack.47204':('cooldown',dict(skill=t.WALL,delta_ms=-3000))}
MOD_EXPECT={'blood.execute':('force_crit',1),'spin.more':('damage_multiplier',1.3),
 'wall.block':('incoming_damage_multiplier',0),'knack.46103':('damage_multiplier',3),
 'knack.46702':('immune_control',1),'knack.46903':('damage_multiplier',1.3),
   'knack.46303':('damage_multiplier',1.5),
   'knack.46304':('damage_multiplier',1.5),'knack.46904':('damage_multiplier',1.5),
   'knack.47104':('crit_add',.35),'knack.47203':('damage_multiplier',2)}
def _feature_test(feature):
 def test(self):
  self.feature(feature);self.assertTrue(any(feature in p.handled for p in self.plans),feature)
  if feature in ACTION_EXPECT:
   kind,fields=ACTION_EXPECT[feature]
   self.assertTrue(any(all(a.get(k)==v for k,v in fields.items())for a in self.actions(kind)),(feature,self.actions()))
  if feature in MOD_EXPECT:
   key,value=MOD_EXPECT[feature]
   self.assertTrue(any(key in p.modifiers and abs(p.modifiers[key]-value)<1e-9 for p in self.plans),(feature,[p.modifiers for p in self.plans]))
  if feature=='sushou.cost':self.assertEqual(self.powers[9],(30,100))
  if feature=='sushou.spring':self.assertEqual(self.powers[0],(770,1000))
  if feature=='sushou.refund':self.assertEqual(self.powers[9],(55,100))
  if feature=='blood.elite':self.assertEqual(self.powers[0],(800,1000));self.assertEqual(self.powers[9],(80,100))
  if feature=='knack.46302':self.assertFalse(self.actions('control'))
  if feature=='knack.46704':
   self.assertEqual(self.powers[9],(50,100));self.assertFalse(self.actions('heal_target'))
   claim=next(a for a in self.actions('resource_owner_claim')if a['source_root']==t.SUSHOU)
   self.assertEqual(claim['pools'],[9])
   statuses=self.state[NAMESPACE]['7']['statuses']
   self.assertNotIn('sushou_counter',statuses)
   self.assertEqual(statuses['sushou_counter_ready']['until'],110)
   self.assertEqual(statuses['sushou_counter_armor']['until'],101)
   self.assertTrue(any(a.get('kind')=='superarmor_request'and a.get('seconds')==1 for a in self.actions()))
  if feature=='mark.longzhu':self.assertEqual(self.powers[3],(26,100))
  if feature=='hot.cost':self.assertEqual(self.powers[9],(45,100))
  if feature=='rain.cost':self.assertEqual(self.powers[9],(48,100))
  if feature=='stance.restore':self.assertEqual(self.powers[9],(51,100))
  if feature=='recover.convert':self.assertEqual(self.powers[1],(90,100))
  if feature=='passive.longzhu':self.assertEqual(self.powers[9],(60,100));self.assertEqual(self.state[NAMESPACE]['7']['statuses']['passive_lock']['until'],165)
  if feature=='retreat.wall':self.assertEqual(self.state[NAMESPACE]['7']['statuses']['windwall']['until'],101.5)
  if feature=='rain.refresh':self.assertEqual(self.state[NAMESPACE]['7']['statuses']['hot:'+str(ALLY)]['end_at'],110.5)
  if feature=='rain.spring':self.assertEqual(self.state[NAMESPACE]['7']['statuses']['spring_layers']['layers'],1)
  if feature=='spin.blink':self.assertEqual(self.state[NAMESPACE]['7']['statuses']['spin_blink']['position'],[1100,1000,1000,0])
  if feature=='passive.lock':self.assertEqual(self.state[NAMESPACE]['7']['statuses']['passive_lock']['until'],165)
  if feature in('curtain.channel','rain.channel','mark.channel'):
   source={'curtain.channel':t.CURTAIN,'rain.channel':t.RAIN,'mark.channel':t.MARK}[feature]
   self.assertEqual(self.state[NAMESPACE]['7']['statuses']['channel']['root'],source)
  if feature=='empower.gate':self.assertIsNone(self.state[NAMESPACE]['7']['statuses'].get('channel'))
  if feature=='rush.gate':self.assertTrue(self.actions('movement'))
 return test
for f,root,description,owner in t.FEATURES:
 if owner=='new':setattr(TianxiangTests,'test_feature_'+f.replace('.','_'),_feature_test(f))
if __name__=='__main__':unittest.main(verbosity=2)
