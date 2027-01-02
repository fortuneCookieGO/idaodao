"""当前天香门派原文：真实入口、临时Store、实际NPC命中；无客户端验收。"""
import copy,random,unittest
from unittest.mock import patch
from static.combat import audit_normal_skill_routes as fixture
from native_knack_effects import expand_groups
from native_career_enhancements import enhance_profile
import native_tianxiang_mechanics as tx
from native_career_motion_owner import _events
from native_dungeon_packets import _cast_layout

def _behavior59(packet):
 return [int.from_bytes(v[1:5],'big')for v in _events(packet)if v[0]==59]
def _cast_tags(packet):return _cast_layout(packet)[3]
def _buff_adds(packets,buff):
 out=[]
 for packet in packets:
  if len(packet)<49 or int.from_bytes(packet[4:8],'big')!=0x161:continue
  body=packet[12:];target=int.from_bytes(body[:8],'big');found=int.from_bytes(body[12:16],'big')
  if found==buff:out.append(dict(target=target,buff=found,source=int.from_bytes(body[16:24],'big'),
   instance=int.from_bytes(body[24:28],'big'),milliseconds=int.from_bytes(body[29:33],'big')))
 return out
def _buff_removes(packets,buff):
 out=[]
 for packet in packets:
  if len(packet)<32 or int.from_bytes(packet[4:8],'big')!=0x162:continue
  body=packet[12:];found=int.from_bytes(body[16:20],'big')
  if found==buff:out.append(dict(target=int.from_bytes(body[:8],'big'),buff=found,
   instance=int.from_bytes(body[12:16],'big')))
 return out
def _hp_syncs(packets):
 out=[]
 for packet in packets:
  if len(packet)<32 or int.from_bytes(packet[4:8],'big')!=0xda3 or packet[22]!=26:continue
  body=packet[12:];mask=int.from_bytes(body[11:15],'big')
  if mask&1:out.append(dict(actor=int.from_bytes(body[:8],'big'),
   current=int.from_bytes(body[16:20],'big',signed=True),
   maximum=int.from_bytes(body[20:24],'big',signed=True)))
 return out

class CurrentDescriptionTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  fixture.fixture.RuntimeTests.setUpClass();cls.profiles=fixture.load_profiles(130)
  from pathlib import Path
  from native_buff_extra_categories import ExtraCategories
  from native_shared_buff_resources import bind_extra_categories
  bind_extra_categories(ExtraCategories(Path(__file__).resolve().parents[2]/
   'static/combat/extra_buff_categories_bound.json'))
 def ready(self,groups=(),common=False,heart=None):
  p=dict(copy.deepcopy(self.profiles[7]),_description_semantics_enabled=True)
  if groups:p.update(_knack_deco_groups=list(groups),deco_ids=expand_groups(groups))
  if heart is not None:
   from native_longzhu import catalog
   position,current=heart;p['_longzhu_effects']=catalog().effects(
    [dict(position=position,current=current,exp=0)],7)
  if common:
   from native_offline_learning import decorate_profile
   p=decorate_profile(p)
  p=enhance_profile(p)
  f=fixture.RouteCase(p);self.addCleanup(f.close);e=f.skills.entry_skills;body=f.f.terrain.point
  f.r.boss['physical']=(body[0]+100,*body[1:]);f.r.boss['wire']=(body[0]+100,body[1],10,body[3])
  return f,e
 def powers(self,f,changes):
  draft=copy.deepcopy(f.store.state);draft.powers.update({i:v for i,v in changes.items()if i in(0,1,4)});f.store._commit(draft);f.effect.powers.update(changes)
 def pump(self,f,seconds=3.5):
  for _ in range(round(seconds/.05)):
   f.r.accepted(f.skills.poll_replies());f.clock.advance(.05)
 def cast(self,f,e,root,flow=1):
  out=f.route(root,flow);self.assertTrue(e.last_result['accepted'],e.last_result);self.assertEqual((e.last_result['spell'],e.last_result['flow']),(root,flow));return out
 def hit_events(self,f,root):return [v for k,v in f.events if k=='dungeon_player_hit'and v['spell']==root]
 def test_actual_fanghua_hit_grants_current_three_second_speed_without_fabricated_gate(self):
  f,e=self.ready();self.cast(f,e,tx.BURST);self.pump(f,1.2)
  self.assertTrue(self.hit_events(f,tx.BURST))
  leases=[v for v in e.state['status']['career_effect_leases'].values()if v.get('source')==tx.BURST and v.get('modifiers',{}).get('speed_multiplier')==1.5]
  self.assertEqual(len(leases),1)
  self.assertGreater(leases[0]['until'],f.clock())
  self.pump(f,3);self.assertFalse([v for v in e.state['status']['career_effect_leases'].values()if v.get('source')==tx.BURST])
 def test_actual_xiangyi_three_hits_restore_determination_without_fabricated_gate(self):
  f,e=self.ready();self.powers(f,{3:(0,100)});self.cast(f,e,tx.MARK);self.pump(f)
  hits=self.hit_events(f,tx.MARK);self.assertEqual(len(hits),3)
  self.assertEqual(f.effect.powers[3],(18,100))
 def attack(self,f,e):
  import native_career_incoming as incoming
  f.r.boss['attack_is_ranged']=True;f.r.rng=random.Random(1);seen=[];original=incoming.Controller.quote_damage
  def capture(controller,*args,**kw):
   result=original(controller,*args,**kw);seen.append(result);return result
  with patch.object(incoming.Controller,'quote_damage',capture):f.r._attack(tuple(f.f.terrain.point))
  self.assertEqual(len(seen),1);self.assertGreater(seen[0].original_damage,0);return seen[0]
 def test_actual_junxu_trigger_restores_ten_and_locks_for_sixty_five_seconds(self):
  f,e=self.ready();maximum=f.store.state.powers[0][1];self.powers(f,{0:(maximum//10,maximum),9:(0,100)})
  hit=self.attack(f,e);self.assertEqual(hit.damage_remaining,0)
  s=e.state['career_semantics']['7']['statuses']
  self.assertEqual(f.effect.powers[9],(10,100));self.assertEqual(s['passive_lock']['until'],f.clock()+65)
 def test_original_roll_acceptance_cancels_channel_and_old_default(self):
  f,e=self.ready(common=True);self.cast(f,e,tx.MARK);old=e.pending['plan']['stages'][-1]['default'];self.pump(f,.1)
  self.cast(f,e,1107005,2);self.pump(f,1.1)
  self.assertNotIn('channel',e.state['career_semantics']['7']['statuses']);hp=f.r.boss['hp']
  self.assertIsNone(e.authorize(old));f.r.accepted([old]);self.assertEqual(f.r.boss['hp'],hp)
 def test_failed_roll_store_keeps_original_channel_and_schedule(self):
  f,e=self.ready(common=True);self.cast(f,e,tx.MARK);self.pump(f,.1);before=copy.deepcopy((e.state,e.pending,f.effect.powers));disk=f.store.path.read_bytes()
  with patch.object(f.store,'_commit',side_effect=OSError('roll Store')):f.route(1107005,2)
  self.assertFalse(e.last_result['accepted']);self.assertEqual((e.state,e.pending,f.effect.powers),before);self.assertEqual(f.store.path.read_bytes(),disk)
  self.pump(f,3);self.assertEqual(len(self.hit_events(f,tx.MARK)),3)
 def test_curtain_actual_periodic_damage_and_late_poll_binds_once(self):
  f,e=self.ready();self.cast(f,e,tx.CURTAIN);hp=f.r.boss['hp'][0];self.pump(f,3.3)
  self.assertLess(f.r.boss['hp'][0],hp);control=e.state['status']['career_controls'][str(f.r.boss['actor'])]
  self.assertEqual((control['source'],control['control']),(tx.CURTAIN,'bind'));self.assertAlmostEqual(control['until']-f.clock(),4.85,places=2)
  self.assertNotIn('channel',e.state['career_semantics']['7']['statuses']);self.assertFalse([a for k,v in f.events for a in v.get('unexecuted',())if a.get('source_root')==tx.CURTAIN])
 def test_curtain_interrupted_by_roll_has_no_end_bind(self):
  f,e=self.ready(common=True);self.cast(f,e,tx.CURTAIN);self.pump(f,.1);self.cast(f,e,1107005,2);self.pump(f,4)
  self.assertNotIn(str(f.r.boss['actor']),e.state['status']['career_controls'])
 def test_empowered_mark_actual_unblockable_single_npc_double_and_pojun_crit(self):
  import native_career_action_owner as action
  for group in(None,12106201):
   with self.subTest(group=group):
    f,e=self.ready(()if group is None else(group,));self.cast(f,e,tx.MARK);self.pump(f,.1);old=e.pending['plan']['stages'][-1]['default'];quotes=[];original=action.quote_player
    def capture(*args,**kw):
     result=original(*args,**kw);quotes.append((kw['career_modifiers'],result));return result
    with patch.object(action,'quote_player',capture):self.cast(f,e,tx.EMPOWER,2)
    self.assertTrue(quotes);q=quotes[-1][1];self.assertGreater(q['damage'],0)
    self.assertTrue(quotes[-1][0].unblockable);self.assertEqual(quotes[-1][0].damage_factor,2)
    self.assertEqual(quotes[-1][0].crit_add,.35 if group else 0)
    self.assertIsNone(e.authorize(old));self.assertNotIn('channel',e.state['career_semantics']['7']['statuses'])
    self.assertEqual(e.state['status']['career_controls'][str(f.r.boss['actor'])]['control'],'launch')
    self.assertFalse([a for k,v in f.events for a in v.get('unexecuted',())if a.get('source_root')==tx.EMPOWER]);self.doCleanups()
 def test_empowered_mark_failed_store_keeps_channel_hp_rng_and_retries_once(self):
  f,e=self.ready();self.cast(f,e,tx.MARK);self.pump(f,.1);before=copy.deepcopy((e.state,e.pending,f.effect.powers,f.r.boss,f.r.rng.getstate(),f.r.cooldowns));disk=f.store.path.read_bytes()
  with patch.object(f.store,'_commit',side_effect=OSError('empower Store')):f.route(tx.EMPOWER,2)
  self.assertFalse(e.last_result['accepted']);self.assertEqual((e.state,e.pending,f.effect.powers,f.r.boss,f.r.rng.getstate(),f.r.cooldowns),before);self.assertEqual(f.store.path.read_bytes(),disk)
  self.cast(f,e,tx.EMPOWER,3);hp=f.r.boss['hp'];f.route(tx.EMPOWER,3);self.assertEqual(f.r.boss['hp'],hp)
 def test_empower_without_actual_channel_is_rejected(self):
  f,e=self.ready();before=f.store.path.read_bytes();f.route(tx.EMPOWER,1);self.assertFalse(e.last_result['accepted']);self.assertEqual(f.store.path.read_bytes(),before)
 def test_actual_qisha_keeps_targets_outside_original_selector_unhit(self):
  for root,group,distance in((tx.BURST,12110301,1400),(tx.MARK,12114101,1700)):
   for selected in(False,True):
    with self.subTest(root=root,selected=selected):
     f,e=self.ready((group,)if selected else());x,y,z,l=f.f.terrain.point;f.r.boss['physical']=(x+distance,y,z,l);f.r.boss['wire']=(x+distance,y,10,l)
     self.cast(f,e,root);hp=f.r.boss['hp'][0];self.pump(f,3.5)
     self.assertEqual(f.r.boss['hp'][0],hp);self.assertFalse([v for v in self.hit_events(f,root)if v['damage']>0]);self.doCleanups()
 def qisha_damage(self,root,group,factor,phase_count):
  import native_career_phase_bridge as bridge
  from static.skill_semantics.test_tianxiang_mark_cooldown import FixedRolls
  samples=[];original=bridge.resolved_hit
  for selected in(False,True):
   with self.subTest(root=root,selected=selected):
    f,e=self.ready((group,)if selected else());f.r.rng=FixedRolls(0.);quotes=[]
    f.r.boss['hp']=(10000000,10000000);draft=copy.deepcopy(f.store.state)
    draft.travel['instance']['hp'][str(f.r.boss['actor'])]=list(f.r.boss['hp']);f.store._commit(draft)
    hp=f.r.boss['hp'][0]
    def capture(phase,primary,**kw):
     if phase.controller is e and phase.issued['root']==root:quotes.append((phase.math.damage_factor,copy.deepcopy(primary)))
     return original(phase,primary,**kw)
    with patch.object(bridge,'resolved_hit',side_effect=capture):self.cast(f,e,root);self.pump(f)
    self.assertEqual(len(quotes),phase_count);self.assertEqual(len(self.hit_events(f,root)),phase_count)
    self.assertTrue(all(value==(factor if selected else 1)and q['damage']>0 for value,q in quotes))
    self.assertEqual(hp-f.r.boss['hp'][0],sum(q['damage']for _,q in quotes))
    self.assertEqual(f.store.state.travel['instance']['hp'][str(f.r.boss['actor'])],list(f.r.boss['hp']))
    samples.append(quotes);self.doCleanups()
  for (_,plain),(_,selected)in zip(*samples):
   self.assertEqual([hit['raw_damage']for hit in plain['hits']],[hit['raw_damage']for hit in selected['hits']])
   self.assertAlmostEqual(selected['damage'],plain['damage']*factor,delta=2*len(plain['hits']))
 def test_actual_burst_qisha_nonplayer_triple_damage_on_original_phase(self):
  self.qisha_damage(tx.BURST,12110301,3,1)
 def test_actual_mark_qisha_nonplayer_thirty_percent_on_all_original_phases(self):
  self.qisha_damage(tx.MARK,12114101,1.3,3)
 def test_qisha_first_phase_store_failure_retries_same_damage_once(self):
  import native_career_phase_bridge as bridge
  from static.skill_semantics.test_tianxiang_mark_cooldown import FixedRolls
  original=bridge.resolved_hit
  for root,group,factor in((tx.BURST,12110301,3),(tx.MARK,12114101,1.3)):
   with self.subTest(root=root):
    f,e=self.ready((group,));f.r.rng=FixedRolls(0.);self.cast(f,e,root);raw=[];started=f.clock()
    first_stage=e.pending['plan']['stages'][0]
    # 芳华先发open；只在已授权首段default到期后注入Store失败。
    for _ in range(100):
     for packet in f.skills.poll_replies():
      phase=e.authorize(packet)
      if phase is not None and phase['root']==root and phase['kind']=='default':
       self.assertEqual(phase['ordinal'],1);self.assertEqual(phase['skill'],first_stage['skill']);raw.append(packet)
      else:f.r.accepted([packet])
     if raw:break
     f.clock.advance(.05)
    self.assertTrue(raw);quotes=[]
    if root==tx.BURST:
     self.assertEqual(first_stage['delay'],0);self.assertLess(f.clock()-started,1)
    def capture(phase,primary,**kw):
     if phase.controller is e and phase.issued['root']==root:quotes.append((phase.math.damage_factor,copy.deepcopy(primary)))
     return original(phase,primary,**kw)
    before=copy.deepcopy((f.store.state,e.state,e.serial,f.effect.powers,f.r.cooldowns,f.r.boss,f.r.rng.getstate()));disk=f.store.path.read_bytes()
    with patch.object(bridge,'resolved_hit',side_effect=capture),patch.object(f.store,'_commit',side_effect=OSError('七杀首段Store失败'))as save:f.r.accepted(raw)
    self.assertGreater(save.call_count,0);self.assertEqual(len(quotes),1);failed=quotes.pop()
    self.assertEqual((f.store.state,e.state,e.serial,f.effect.powers,f.r.cooldowns,f.r.boss,f.r.rng.getstate()),before)
    self.assertEqual(f.store.path.read_bytes(),disk);self.assertFalse(self.hit_events(f,root))
    f.clock.advance(.251);retry=f.skills.poll_replies();self.assertTrue(all(packet in retry for packet in raw))
    with patch.object(bridge,'resolved_hit',side_effect=capture),patch.object(f.store,'_commit',wraps=f.store._commit)as save:f.r.accepted(retry)
    self.assertEqual(save.call_count,1);self.assertEqual(quotes,[failed]);self.assertEqual(failed[0],factor)
    self.assertEqual(len(self.hit_events(f,root)),1)
    after=copy.deepcopy((f.store.state,e.state,e.serial,f.effect.powers,f.r.cooldowns,f.r.boss,f.r.rng.getstate()));disk=f.store.path.read_bytes()
    with patch.object(f.store,'_commit',side_effect=AssertionError('重放不得再次存档')):f.r.accepted(raw)
    self.assertEqual((f.store.state,e.state,e.serial,f.effect.powers,f.r.cooldowns,f.r.boss,f.r.rng.getstate()),after)
    self.assertEqual(f.store.path.read_bytes(),disk);self.doCleanups()
 def test_empowered_mark_qisha_keeps_nonplayer_bonus_with_single_target_double(self):
  import native_career_action_owner as action
  for group,factor in((None,2),(12114101,2.6)):
   with self.subTest(group=group):
    f,e=self.ready(()if group is None else(group,));self.cast(f,e,tx.MARK);self.pump(f,.1)
    quotes=[];original=action.quote_player
    def capture(*args,**kw):
     result=original(*args,**kw);quotes.append((kw['career_modifiers'].damage_factor,result));return result
    with patch.object(action,'quote_player',side_effect=capture):self.cast(f,e,tx.EMPOWER,2)
    self.assertTrue(quotes);self.assertAlmostEqual(quotes[-1][0],factor);self.assertGreater(quotes[-1][1]['damage'],0)
    self.doCleanups()
 def test_actual_qin_three_inputs_preserve_three_original_stages(self):
  f,e=self.ready()
  for n in range(3):self.cast(f,e,tx.QIN,n+1);self.pump(f,1.05)
  self.assertEqual([v['resolved']for v in self.hit_events(f,tx.QIN)],[12107101,12107201,12107301])
  self.assertEqual(e.state['status']['career_controls'][str(f.r.boss['actor'])]['control'],'suppress')
 def test_actual_wall_three_gust_inputs_consume_only_three(self):
  f,e=self.ready();self.cast(f,e,tx.WALL);self.pump(f,.6)
  for n in range(3):self.cast(f,e,tx.BASIC,n+2);self.pump(f,.65)
  self.assertNotIn('gust_uses',e.state['career_semantics']['7']['statuses']);self.assertEqual(len(self.hit_events(f,tx.BASIC)),3)
  self.assertEqual(e.state['status']['career_controls'][str(f.r.boss['actor'])]['control'],'blowaway')
  self.assertEqual([v['resolved']for v in self.hit_events(f,tx.BASIC)],[12112101]*3)
 def ground_pump(self,f,seconds):
  for _ in range(round(seconds/.05)):
   for q in f.f.terrain.calls:
    if q['id']not in f.f.terrain.results:f.f.terrain.results[q['id']]=dict(scene=q['scene'],points=[dict(**p,ok=True,physical_z=f.f.terrain.point[2],wire_z=f.f.terrain.wire_z)for p in q['points']])
   self.pump(f,.05)
 def test_actual_rush_ten_fifteen_meters_and_combat_second_press(self):
  for healing,distance in((False,1000),(True,1500)):
   with self.subTest(healing=healing):
    f,e=self.ready((12102101,)if not healing else())
    if healing:self.cast(f,e,tx.STANCE);self.pump(f,1)
    self.cast(f,e,tx.RUSH,2);self.pump(f,.05);call=f.f.terrain.calls[-1]
    self.assertEqual(call['points'][-1]['x']-call['points'][0]['x'],distance)
    self.ground_pump(f,.6);self.assertEqual(len(self.hit_events(f,tx.RUSH)),1)
    self.assertEqual(e.state['status']['career_controls'][str(f.r.boss['actor'])]['control'],'launch')
    if not healing:
     cd=copy.deepcopy(f.r.cooldowns);calls=len(f.f.terrain.calls);self.cast(f,e,tx.RUSH,3);self.ground_pump(f,.6)
     self.assertEqual(len(self.hit_events(f,tx.RUSH)),2);self.assertEqual(f.r.cooldowns,cd);self.assertEqual(len(f.f.terrain.calls),calls)
     self.assertEqual(e.state['status']['career_controls'][str(f.r.boss['actor'])]['control'],'suppress')
    self.doCleanups()
 def test_actual_rush_without_sushou_wuqu_is_rejected_before_payment(self):
  f,e=self.ready();hp=f.store.state.powers[0];xq=f.effect.powers[9];moves=len(f.f.terrain.calls)
  f.route(tx.RUSH,2)
  self.assertFalse(e.last_result['accepted'])
  self.assertEqual(f.store.state.powers[0],hp);self.assertEqual(f.effect.powers[9],xq)
  self.assertEqual(len(f.f.terrain.calls),moves)
 def test_wall_actual_incoming_block_four_seconds_and_expiry(self):
  f,e=self.ready();self.cast(f,e,tx.WALL);hp=f.store.state.powers[0]
  self.assertEqual(self.attack(f,e).damage_remaining,0);self.assertEqual(f.store.state.powers[0],hp)
  f.clock.advance(4.01);self.assertGreater(self.attack(f,e).damage_remaining,0)
 def test_wall_and_retreat_return_keep_the_later_expiry(self):
  for return_after in(2.,3.5):
   with self.subTest(return_after=return_after):
    f,e=self.ready();origin=f.f.terrain.point;start=f.clock();self.cast(f,e,tx.WALL);self.pump(f,.6)
    self.cast(f,e,tx.RETREAT,2);self.ground_pump(f,.55)
    self.assertTrue(e.state['status']['career_motion_receipts'])
    f.f.terrain.point=(origin[0]-300,*origin[1:]);f.clock.advance(start+return_after-f.clock())
    self.cast(f,e,tx.RETREAT,3);self.assertEqual([s['skill']for s in e.pending['plan']['stages']],[12111201])
    until=start+max(4.,return_after+1.5)
    f.clock.advance(until-f.clock()-.01);self.assertEqual(self.attack(f,e).damage_remaining,0)
    f.clock.advance(.02);self.assertGreater(self.attack(f,e).damage_remaining,0);self.doCleanups()
 def test_sushou_wuqu_actual_counter_blocks_and_damages_attacker(self):
  f,e=self.ready((12102101,));self.cast(f,e,tx.SUSHOU);hp=f.store.state.powers[0];boss=f.r.boss['hp'][0]
  self.assertEqual(self.attack(f,e).damage_remaining,0);self.assertEqual(f.store.state.powers[0],hp);self.assertLess(f.r.boss['hp'][0],boss)
 def test_sushou_wuqu_current_contract_no_cost_no_heal_original_visual_counter_armor_and_gcd(self):
  from native_career_motion_owner import _events
  f,e=self.ready((12102101,));mx=f.store.state.powers[0][1]
  self.powers(f,{0:(500,mx),9:(100,100)})
  out=self.cast(f,e,tx.SUSHOU);out+=f.skills.poll_replies()
  self.assertEqual(f.store.state.powers[0],(500,mx));self.assertEqual(f.effect.powers[9],(100,100))
  self.assertAlmostEqual(f.r.cooldowns[tx.SUSHOU]-f.clock(),15,places=3)
  stage=e.pending['plan']['stages'][0]
  self.assertEqual((stage['skill'],stage['override'],stage['strike_type']),(tx.SUSHOU,125160,0))
  self.assertTrue(any(59 in _cast_tags(p) and 125160 in _behavior59(p)for p in out
   if int.from_bytes(p[4:8],'big')==0x15f))
  boss=f.r.boss['hp'][0];hit=self.attack(f,e)
  self.assertEqual(hit.damage_remaining,0);self.assertEqual(f.store.state.powers[0],(500,mx));self.assertLess(f.r.boss['hp'][0],boss)
  statuses=e.state['career_semantics']['7']['statuses']
  self.assertNotIn('sushou_counter',statuses)
  self.assertEqual(statuses['sushou_counter_ready']['until'],100+10)
  self.assertEqual(statuses['sushou_counter_armor']['until'],100+1)
  armor=[v for v in e.state['status']['career_effect_leases'].values()
   if v.get('source')==tx.SUSHOU and v.get('kind')=='superarmor']
  self.assertEqual(len(armor),1);self.assertEqual(armor[0]['until'],101.)
  self.assertLessEqual(f.c.fashion_summons.cooldowns[(e.actor,0)],f.clock())
  self.cast(f,e,tx.RUSH,2)
 def test_xp_costs_five_hundred_once_and_runs_all_original_positive_stages(self):
  f,e=self.ready();self.powers(f,{4:(1000,1000)});self.cast(f,e,tx.XP)
  self.assertEqual(f.effect.powers[4],(500,1000))
  for _ in range(200):
   pending=e.pending;index=pending['index']if pending else 0
   distance=1400 if pending and index<len(pending['plan']['stages'])and pending['plan']['stages'][index]['skill']==12400701 else 100
   x,y,z,l=f.f.terrain.point;f.r.boss['physical']=(x+distance,y,z,l);f.r.boss['wire']=(x+distance,y,10,l)
   self.ground_pump(f,.05)
  self.assertEqual([v['resolved']for v in self.hit_events(f,tx.XP)],[12400101,12400201,12400301,12400401,12400501,12400601,12400701,12400801])
  self.assertEqual(f.effect.powers[4],(500,1000))
 def test_actual_cooldown_reductions_and_shun_twelve_second_end(self):
  from native_skill_cooldowns import binding
  for root,groups,seconds in((tx.BLOOD,(),6),(tx.BLOOD,(12104301,),6),(tx.WALL,(12109201,),42)):
   f,e=self.ready(groups);self.cast(f,e,root);self.assertEqual(f.r.cooldowns[binding(root)['cd_id']],f.clock()+seconds);self.doCleanups()
  f,e=self.ready((12110101,));self.cast(f,e,tx.BURST);self.pump(f,1.1);self.cast(f,e,tx.BURST,2);self.pump(f,3.3)
  self.assertEqual(len(self.hit_events(f,tx.BURST)),2);self.assertAlmostEqual(f.r.cooldowns[binding(tx.BURST)['cd_id']],116,places=2)
 def test_actual_burst_wuqu_no_artificial_windup_and_suppression(self):
  for group in(None,12110201):
   with self.subTest(group=group):
    f,e=self.ready(()if group is None else(group,));self.cast(f,e,tx.BURST)
    stage=e.pending['plan']['stages'][0];self.assertEqual(stage['delay'],0)
    self.assertNotIn('_current_tianxiang_burst_windup',stage['row'])
    self.pump(f,.8);self.assertTrue(self.hit_events(f,tx.BURST))
    if group:self.assertEqual(e.state['status']['career_controls'][str(f.r.boss['actor'])]['control'],'suppress')
    else:
     self.assertFalse(any(v.get('source')==tx.BURST and v.get('control')for v in e.state['status']['career_controls'].values()))
    self.doCleanups()
 def test_empower_client_ready_category17_buff_follows_real_channel_and_is_removed_on_empower(self):
  f,e=self.ready();actor=e.actor
  def rows():return(e.state or{}).get('buffs',{}).get(str(actor),{})
  self.assertNotIn('121061',rows())
  out=self.cast(f,e,tx.MARK)
  row=rows()['121061'];self.assertTrue(row.get('career_empower_ready'))
  self.assertIn(17,row['effective_categories']);self.assertTrue(row['definition_captured'])
  adds=_buff_adds(out,121061);self.assertEqual(len(adds),1)
  self.assertEqual((adds[0]['target'],adds[0]['source']),(actor,actor));self.assertGreaterEqual(adds[0]['milliseconds'],2900)
  self.pump(f,.1);self.assertIn('121061',rows())
  out=self.cast(f,e,tx.EMPOWER,2)
  self.assertNotIn('121061',rows());self.assertEqual(len(_buff_removes(out,121061)),1)
 def test_empower_client_ready_category17_buff_follows_real_spin_window(self):
  f,e=self.ready();actor=e.actor
  def rows():return(e.state or{}).get('buffs',{}).get(str(actor),{})
  self.cast(f,e,tx.SPIN);self.pump(f,.1)
  self.assertNotIn('121061',rows())
  for _ in range(30):
   self.ground_pump(f,.05)
   if '121061'in rows():break
  self.assertIn('121061',rows());row=rows()['121061'];self.assertIn(17,row['effective_categories'])
  self.assertIn('spin_blink',e.state['career_semantics']['7']['statuses'])
  out=self.cast(f,e,tx.EMPOWER,2)
  self.assertNotIn('121061',rows());self.assertEqual(len(_buff_removes(out,121061)),1)
 def test_longxin_teji_original_121401_visual_buff_requires_equipped_heart(self):
  cases=(((4,26201),tx.WALL,4000),((4,26201),tx.SPIN,3000),((6,26101),tx.WALL,None),(None,tx.WALL,None))
  for heart,root,expected in cases:
   with self.subTest(heart=heart,root=root):
    f,e=self.ready(heart=heart);out=self.cast(f,e,root)
    adds=_buff_adds(out,121401)
    if expected is None:self.assertEqual(adds,[])
    else:
     self.assertEqual(len(adds),1);self.assertEqual((adds[0]['target'],adds[0]['source']),(e.actor,e.actor))
     self.assertEqual(adds[0]['milliseconds'],expected)
     row=e.state['buffs'][str(e.actor)]['121401'];self.assertTrue(row.get('client_visual_only'))
     self.assertFalse(row['definition_captured'])
    self.doCleanups()
 def test_show_original_start_and_finish_toggle_store_failure_atomic(self):
  f,e=self.ready();self.cast(f,e,tx.SHOW);self.pump(f,.1)
  self.assertTrue(e.state['career_semantics']['7']['counters']['umbrella_walk']);self.pump(f,1)
  before=copy.deepcopy(e.state)
  with patch.object(f.store,'_commit',side_effect=OSError('show Store')):f.route(tx.SHOW,2)
  self.assertFalse(e.last_result['accepted']);self.assertEqual(e.state,before)
  self.cast(f,e,tx.SHOW,3);self.assertFalse(e.state['career_semantics']['7']['counters']['umbrella_walk'])
  out=f.r.accepted(f.skills.poll_replies());self.assertTrue(any(int.from_bytes(p[4:8],'big')==0x15f and int.from_bytes(p[35:37],'big')==0x400 for p in out))
  self.assertFalse([a for k,v in f.events for a in v.get('unexecuted',())if a.get('kind')=='presentation_stance'])
 def roles(self,f,e):
  from pathlib import Path
  from native_roles import Roles
  root=Path(__file__).resolve().parents[2];f.c.role=dict(actor_id=e.actor,career=7)
  f.c.roles=Roles(root/'player_speed_candidate.dat',Path(f.f.tmp.name)/'roles.json',f.emit,lambda *a:None,lambda *a:True,lambda *a:[])
 def test_actual_roles_speed_packets_burst_and_spring_qisha_restore_original_baseline(self):
  import native_career_speed_owner as speed
  for root,group,expected in((tx.BURST,None,750),(tx.SPRING,12102301,600)):
   f,e=self.ready(()if group is None else(group,));self.roles(f,e)
   if root==tx.SPRING:self.cast(f,e,tx.STANCE);self.pump(f,1)
   out=[];original=f.r.accepted
   def capture(packets):
    result=original(packets);out.extend(result);return result
   with patch.object(f.r,'accepted',side_effect=capture):
    self.cast(f,e,root,2);self.pump(f,4.5)
   values=[speed.decode(p)['walk']for p in out if len(p)==32 and int.from_bytes(p[4:8],'big')==0xda3 and p[22]==11]
   self.assertEqual(values,[expected,500]);self.doCleanups()
 def test_spring_wuqu_commits_superarmor_and_actual_roll_revokes_only_it(self):
  f,e=self.ready((12102201,),common=True);self.cast(f,e,tx.STANCE);self.pump(f,1)
  before=copy.deepcopy(e.state)
  with patch.object(f.store,'_commit',side_effect=OSError('spring Store')):f.route(tx.SPRING,2)
  self.assertFalse(e.last_result['accepted']);self.assertEqual(e.state,before)
  self.cast(f,e,tx.SPRING,3);leases=e.state['status']['career_effect_leases']
  self.assertEqual([(v['source'],v['kind'],v['modifiers'])for v in leases.values()if v['source']==tx.SPRING],[(tx.SPRING,'superarmor',{'immune_control':1})])
  self.pump(f,.1);self.cast(f,e,1107005,4);self.pump(f,.4)
  self.assertFalse([v for v in e.state['status']['career_effect_leases'].values()if v['source']==tx.SPRING])
 def test_real_healing_stance_restores_one_and_recovery_converts_ten_each_tick(self):
  f,e=self.ready(common=True);self.powers(f,{9:(0,100)});self.cast(f,e,tx.STANCE);self.pump(f,1.1)
  self.assertEqual(f.effect.powers[9],(1,100));mp=f.effect.powers[1][0]
  self.cast(f,e,tx.RECOVER,2)
  for _ in range(2):f.clock.advance(1.001);f.r.accepted(f.skills.poll_replies())
  self.assertEqual(f.effect.powers[1][0],mp-20);self.assertEqual(f.effect.powers[9][0],23)
  self.cast(f,e,1107005,3);after_roll=f.effect.powers[1][0];self.pump(f,1.1);self.assertEqual(f.effect.powers[1][0],after_roll)
 def test_solo_sushou_spring_hot_rain_restore_self_hp_with_client_sync(self):
  for root,seconds,self_target in((tx.SUSHOU,.3,False),(tx.SPRING,2.2,False),
    (tx.HOT,2.2,False),(tx.RAIN,2.2,True)):
   with self.subTest(root=root):
    f,e=self.ready();maximum=f.store.state.powers[0][1]
    self.cast(f,e,tx.STANCE);self.pump(f,1.05)
    self.powers(f,{0:(maximum//2,maximum)})
    if self_target:
     raw=fixture.fixture.request(root,2,e.actor);pre=f.r.preflight(0x172,raw)
     out=pre if pre is not None else f.r.accepted(f.skills.handle_request(0x172,raw) or [])
     self.assertTrue(e.last_result.get('accepted'),e.last_result)
    else:out=self.cast(f,e,root)
    packets=list(out)
    for _ in range(round(seconds/.05)):
     replies=f.skills.poll_replies();packets+=replies;f.r.accepted(replies);f.clock.advance(.05)
    self.assertGreater(f.store.state.powers[0][0],maximum//2,root)
    self.assertEqual(f.effect.powers[0],f.store.state.powers[0])
    self.assertTrue(any(s['actor']==e.actor and maximum//2<s['current']<=maximum and s['maximum']==maximum
     for s in _hp_syncs(packets)),(root,_hp_syncs(packets)[-5:]))
    if root==tx.HOT:self.assertIn('hot:'+str(e.actor),e.state['career_semantics']['7']['statuses'])
    self.doCleanups()
 def test_curtain_empower_wuqu_six_seconds_and_real_target_facing_ground_path(self):
  import math
  f,e=self.ready((12106301,));self.cast(f,e,tx.CURTAIN);self.pump(f,.1);self.cast(f,e,tx.EMPOWER,2)
  self.assertEqual(e.state['status']['career_controls'][str(f.r.boss['actor'])]['until'],f.clock()+6)
  self.pump(f,.05);call=f.f.terrain.calls[-1];target=f.r.boss['physical'];heading=f.r.boss['owned_facing_radians']
  self.assertEqual((call['points'][-1]['x'],call['points'][-1]['y']),(round(target[0]+150*math.cos(heading)),round(target[1]+150*math.sin(heading))))
  self.ground_pump(f,.5);self.assertTrue(e.state['status']['career_motion_receipts'])
  self.assertFalse([v for k,v in f.events if k=='career_description_phase_exception'])
 def test_public_empowered_mark_two_targets_never_get_single_npc_double(self):
  from static.skill_semantics.test_career_bound_selectors import BoundSelectorTests
  import native_career_action_owner as action
  fixture=BoundSelectorTests();self.addCleanup(fixture.doCleanups);fixture.setUpClass();f,w,e=fixture.public(7)
  origin=f.f.terrain.player_sample(w.scene,e.actor,w.map_id)['physical_position']
  for n,node in enumerate(w.state['mobs'].values()):node['physical']=(origin[0]+100,origin[1]+n*100,origin[2],0);node['wire']=(origin[0]+100,origin[1]+n*100,500,0)
  f.route(tx.MARK,88);self.assertTrue(e.last_result['accepted']);fixture.public_step(f,w,.1)
  seen=[];original=action.quote_player
  def capture(*args,**kw):
   result=original(*args,**kw);seen.append((kw['career_modifiers'].damage_factor,result['damage']));return result
  with patch.object(action,'quote_player',side_effect=capture):f.route(tx.EMPOWER,89)
  self.assertEqual((e.last_result['accepted'],e.last_result['flow']),(True,89));self.assertEqual(len(seen),4)
  self.assertTrue(all(factor==1 and damage>0 for factor,damage in seen));self.assertNotIn('tianxiang_team_auras',e.state['status'])
 def test_public_empowered_mark_uses_actual_hit_count_and_retries_store_once(self):
  from static.skill_semantics.test_career_bound_selectors import BoundSelectorTests
  import native_career_action_owner as action
  fixture=BoundSelectorTests();self.addCleanup(fixture.doCleanups);fixture.setUpClass();f,w,e=fixture.public(7)
  e.profile['fight'][37]=1000;origin=f.f.terrain.player_sample(w.scene,e.actor,w.map_id)['physical_position']
  for n,node in enumerate(w.state['mobs'].values()):
   node['physical']=(origin[0]+100,origin[1]+n*100,origin[2],0);node['wire']=(origin[0]+100,origin[1]+n*100,500,0)
   attrs=copy.deepcopy(node['original_definition']['attributes']);attrs['nLevel']=str(e.profile['level']+80)
   node['original_definition']=dict(node['original_definition'],attributes=attrs)
  f.route(tx.MARK,9481);self.assertTrue(e.last_result['accepted']);fixture.public_step(f,w,.1);w.rng.seed(3)
  before=copy.deepcopy((e.state,e.pending,f.effect.powers,w.state,w.rng.getstate(),w.cooldowns,e.serial,e.generation));disk=w.store.path.read_bytes()
  quotes=[];original=action.quote_player
  def capture(*args,**kwargs):
   q=original(*args,**kwargs);quotes.append((q['target'],kwargs['career_modifiers'].damage_factor,q['damage'],q['hits'][0]['hit'],q['hits'][0]['rolls']))
   return q
  with patch.object(action,'quote_player',side_effect=capture),patch.object(w.store,'_commit',side_effect=OSError('empowered Store failure')):f.route(tx.EMPOWER,9482)
  self.assertFalse(e.last_result['accepted']);self.assertFalse(w.casts[(tx.EMPOWER,9482)]['charged'])
  self.assertEqual((e.state,e.pending,f.effect.powers,w.state,w.rng.getstate(),w.cooldowns,e.serial,e.generation),before);self.assertEqual(w.store.path.read_bytes(),disk)
  failed=quotes[:];quotes.clear()
  with patch.object(action,'quote_player',side_effect=capture),patch.object(w.store,'_commit',wraps=w.store._commit)as save:f.route(tx.EMPOWER,9482)
  self.assertTrue(e.last_result['accepted'],e.last_result);self.assertEqual(save.call_count,1);self.assertEqual(quotes,failed)
  self.assertEqual([factor for _,factor,_,_,_ in quotes],[1,1,2,2]);self.assertEqual([hit for _,_,_,hit,_ in quotes],[True,False,True,False])
  self.assertEqual([rolls for _,_,_,_,rolls in quotes[:2]],[quotes[2][4],quotes[3][4]])
  for actor,_,damage,hit,_ in quotes[2:]:
   self.assertEqual(before[3]['mobs'][actor]['hp'][0]-w.state['mobs'][actor]['hp'][0],damage)
   if hit:self.assertGreater(damage,0)
   else:self.assertEqual(damage,0)
  missed=quotes[3][0];struck=quotes[2][0]
  self.assertNotIn(str(missed),e.state['status'].get('career_controls',{}));self.assertEqual(e.state['status']['career_controls'][str(struck)]['control'],'launch')
  self.assertEqual(len([v for k,v in f.events if k=='career_world_entry_cost_committed'and v['spell']==tx.EMPOWER]),1)
  expected=random.Random();expected.setstate(before[4])
  for _ in range(sum(len(q[4])for q in quotes[2:])):expected.random()
  self.assertEqual(w.rng.getstate(),expected.getstate())
  after=copy.deepcopy((e.state,e.pending,f.effect.powers,w.state,w.rng.getstate(),w.cooldowns,e.serial,e.generation));disk=w.store.path.read_bytes()
  with patch.object(action,'quote_player',side_effect=AssertionError('replay quoted again')),patch.object(w.store,'_commit',side_effect=AssertionError('replay saved again')):self.assertEqual(f.route(tx.EMPOWER,9482),[])
  self.assertEqual((e.state,e.pending,f.effect.powers,w.state,w.rng.getstate(),w.cooldowns,e.serial,e.generation),after);self.assertEqual(w.store.path.read_bytes(),disk)
 def test_actual_mark_wuqu_installs_current_target_qinggong_and_recovery_restrictions(self):
  from native_career_target_conditions import restrictions,npc_speed
  f,e=self.ready((12114301,));self.cast(f,e,tx.MARK);self.pump(f,.1)
  self.assertEqual(restrictions(e,f.r.boss['actor']),dict(deny_qinggong=True,deny_control_output=False,resource_recovery_multiplier=.5))
  self.assertEqual(npc_speed(f.r,e,f.r.boss['actor'],300),210)
  f.clock.advance(4.9);self.assertEqual(npc_speed(f.r,e,f.r.boss['actor'],300),300)
 def test_actual_wall_wuqu_five_layers_and_qisha_gust_double(self):
  import native_career_phase_bridge as phase
  for group in(12109001,12109101):
   f,e=self.ready((group,));self.cast(f,e,tx.WALL);self.pump(f,.6)
   if group==12109001:self.assertEqual(e.state['buffs'][str(e.actor)]['125105']['layers'],5)
   seen=[];original=phase.quote_player
   def capture(p,*args,**kw):seen.append(p.math.damage_factor);return original(p,*args,**kw)
   with patch.object(phase,'quote_player',side_effect=capture):self.cast(f,e,tx.BASIC,2);self.pump(f,.6)
   self.assertEqual(seen,[1.23 if group==12109001 else 2.])
   if group==12109001:self.assertEqual(e.state['buffs'][str(e.actor)]['125105']['layers'],4)
   self.doCleanups()

if __name__=='__main__':unittest.main()
