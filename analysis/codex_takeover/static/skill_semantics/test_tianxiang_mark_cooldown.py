"""真实 Entry 验证香意痕与绝命伞各自描述的冷却效果。"""
import copy,random,unittest
from unittest.mock import patch
from static.combat import audit_normal_skill_routes as fixture
from native_knack_effects import expand_groups
from native_skill_cooldowns import binding
import native_career_phase_bridge as phase_bridge
import native_tianxiang_mechanics as tx

class FixedRolls(random.Random):
 def __init__(self,value):super().__init__(0);self.value=value
 def random(self):return self.value
 def __reduce__(self):return type(self),(self.value,)

class MarkCooldownTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  fixture.fixture.RuntimeTests.setUpClass();cls.profiles=fixture.load_profiles(130)
 def ready(self,count,group=None):
  p=dict(copy.deepcopy(self.profiles[7]),_description_semantics_enabled=True)
  if group:p.update(_knack_deco_groups=[group],deco_ids=expand_groups([group]))
  f=fixture.RouteCase(p);self.addCleanup(f.close);e=f.skills.entry_skills
  x,y,z,layer=f.f.terrain.point;nodes=[f.r.boss]
  for index in range(1,count):
   node=copy.deepcopy(f.r.boss);node['actor']+=index
   f.r.dungeon_units[node['actor']]=node;nodes.append(node)
  draft=copy.deepcopy(f.store.state)
  for index,node in enumerate(nodes):
   node.update(physical=(x+500,y+index*5,z,layer),wire=(x+500,y+index*5,10,layer),hp=(10000000,10000000))
   draft.travel['instance']['hp'][str(node['actor'])]=list(node['hp'])
  f.store._commit(draft);key=binding(tx.SPIN)['cd_id'];until=f.clock()+30;f.r.cooldowns[key]=until
  return f,e,key,until,nodes
 def cast(self,f,e):
  f.route(tx.MARK,1430);self.assertTrue(e.last_result['accepted'],e.last_result)
 def pump(self,f,seconds=3.5):
  for _ in range(round(seconds/.05)):
   f.r.accepted(f.skills.poll_replies());f.clock.advance(.05)
 def ready_blood(self,miss=False,group=None):
  p=copy.deepcopy(self.profiles[7]);p['_description_semantics_enabled']=True
  if group:p.update(_knack_deco_groups=[group],deco_ids=expand_groups([group]))
  if miss:p['fight'][37]=0;p['level']=1
  f=fixture.RouteCase(p);self.addCleanup(f.close);e=f.skills.entry_skills
  x,y,z,layer=f.f.terrain.point
  f.r.boss.update(physical=(x+100,y,z,layer),wire=(x+100,y,10,layer))
  key=binding(tx.MARK)['cd_id'];until=f.clock()+30;f.r.cooldowns[key]=until
  f.r.rng=FixedRolls(.999999 if miss else 0.)
  return f,e,key,until
 def cast_blood(self,f):
  f.route(tx.BLOOD,1431);self.assertTrue(f.skills.entry_skills.last_result['accepted'])
 def blood_phase(self,f):
  self.cast_blood(f)
  for _ in range(100):
   packets=f.skills.poll_replies()
   if packets:return packets
   f.clock.advance(.05)
  self.fail('绝命伞未发出可提交的实际Entry伤害阶段')
 def accepted_blood(self,f,packets):
  quotes=[];original=phase_bridge.resolved_hit
  def capture(phase,primary,**kw):
   if phase.controller is f.skills.entry_skills and phase.issued['root']==tx.BLOOD:
    quotes.append(dict(primary=copy.deepcopy(primary),factor=phase.math.damage_factor))
   return original(phase,primary,**kw)
  with patch.object(phase_bridge,'resolved_hit',side_effect=capture):f.r.accepted(packets)
  return quotes
 def test_qisha_actual_npc_damage_increases_fifty_percent_without_shorter_cooldown(self):
  samples=[]
  for group,factor in((None,1),(12104301,1.5)):
   with self.subTest(group=group):
    f,e,key,until=self.ready_blood(group=group);start=f.clock();hp=f.r.boss['hp'];raw=self.blood_phase(f)
    self.assertEqual(f.r.cooldowns[binding(tx.BLOOD)['cd_id']],start+6)
    self.assertEqual(f.r.cooldowns[key],until)
    quotes=self.accepted_blood(f,raw);self.assertEqual(len(quotes),1)
    self.assertEqual(quotes[0]['factor'],factor);samples.append(quotes[0]['primary'])
    self.assertGreater(samples[-1]['damage'],0);self.assertEqual(f.r.cooldowns[key],until-1)
    self.assertEqual(samples[-1]['expected_hp'],hp)
    self.assertEqual(f.r.boss['hp'],tuple(samples[-1]['new_hp']))
    self.assertEqual(hp[0]-f.r.boss['hp'][0],samples[-1]['damage'])
    self.assertEqual(f.store.state.travel['instance']['hp'][str(f.r.boss['actor'])],list(f.r.boss['hp']))
    self.doCleanups()
  plain,qisha=samples
  self.assertEqual(qisha['expected_hp'],plain['expected_hp'])
  self.assertEqual(qisha['expected_dingli'],plain['expected_dingli'])
  self.assertEqual(len(plain['hits']),1);self.assertEqual(len(qisha['hits']),1)
  self.assertEqual(qisha['hits'][0]['raw_damage'],plain['hits'][0]['raw_damage'])
  self.assertGreater(qisha['damage'],plain['damage'])
  # 职业倍率作用于后续amount；单击在定力吸收前后截断，倍率比较最多相差2点。
  self.assertAlmostEqual(qisha['damage'],plain['damage']*1.5,delta=2)
 def test_actual_blood_hit_reduces_mark_cooldown_and_miss_does_not(self):
  for group in(None,12104301):
   for miss in(False,True):
    with self.subTest(group=group,miss=miss):
     f,e,key,until=self.ready_blood(miss,group);hp=copy.deepcopy(f.r.boss['hp'])
     self.cast_blood(f);self.assertEqual(f.r.cooldowns[key],until);powers=copy.deepcopy(f.effect.powers);self.pump(f)
     events=[v for k,v in f.events if k=='dungeon_player_hit'and v['spell']==tx.BLOOD]
     self.assertEqual(len(events),1,events)
     self.assertEqual(events[0]['damage']>0,not miss)
     self.assertEqual(f.r.cooldowns[key],until-(0 if miss else 1))
     if miss:self.assertEqual(f.r.boss['hp'],hp);self.assertEqual(f.effect.powers,powers)
     self.doCleanups()
 def test_blood_cooldown_failed_store_retries_then_replay_stays_once(self):
  for group,elite in((None,False),(12104301,False),(12104301,True)):
   with self.subTest(group=group,elite=elite):
    f,e,key,until=self.ready_blood(group=group)
    if elite:
     f.r.boss['hp']=(1,1000000)
     f.r.boss['row']['original_definition']['attributes']['enumNpcType']='ET_ELITE'
     draft=copy.deepcopy(f.store.state);draft.travel['instance']['hp'][str(f.r.boss['actor'])]=list(f.r.boss['hp'])
     maximum=draft.powers[0][1];draft.powers[0]=(maximum//4,maximum)
     f.store._commit(draft);f.effect.powers.update(draft.powers);f.effect.powers[9]=(10,100)
    raw=self.blood_phase(f)
    before=copy.deepcopy((f.store.state,e.state,e.serial,f.effect.powers,f.r.cooldowns,f.r.boss,f.r.rng.getstate()));disk=f.store.path.read_bytes()
    with patch.object(f.store,'_commit',side_effect=OSError('绝命伞七杀伤害及根奖励同批Store'))as save:
     failed=self.accepted_blood(f,raw);self.assertGreater(save.call_count,0)
    self.assertEqual((f.store.state,e.state,e.serial,f.effect.powers,f.r.cooldowns,f.r.boss,f.r.rng.getstate()),before)
    self.assertEqual(f.store.path.read_bytes(),disk);self.assertEqual(f.r.cooldowns[key],until)
    f.clock.advance(.251);retry=f.skills.poll_replies();self.assertTrue(all(packet in retry for packet in raw))
    with patch.object(f.store,'_commit',wraps=f.store._commit)as save:quotes=self.accepted_blood(f,retry)
    self.assertEqual(save.call_count,1);self.assertEqual(len(quotes),1);self.assertEqual(len(failed),1)
    self.assertEqual(quotes[0]['factor'],1.5 if group else 1)
    for field in('expected_hp','new_hp','damage','killed','hits','career_drinking'):
     self.assertEqual(quotes[0]['primary'][field],failed[0]['primary'][field])
    self.assertEqual(f.r.cooldowns[key],until-1)
    if elite:
     self.assertTrue(quotes[0]['primary']['killed'])
     self.assertTrue(quotes[0]['primary']['career_drinking']['base_threshold_selected'])
     self.assertTrue(all(hit['critical']for hit in quotes[0]['primary']['hits']))
     self.assertEqual(f.effect.powers[0],(maximum//4+maximum*30//100,maximum))
     self.assertEqual(f.effect.powers[9],(40,100))
     self.assertLessEqual(f.r.cooldowns.get(binding(tx.BLOOD)['cd_id'],0),f.clock())
    after=copy.deepcopy((f.store.state,e.state,e.serial,f.effect.powers,f.r.cooldowns,f.r.boss,f.r.rng.getstate()));disk=f.store.path.read_bytes()
    with patch.object(f.store,'_commit',side_effect=AssertionError('重放不得再次存档')):
     self.assertEqual(self.accepted_blood(f,raw),[])
    self.assertEqual((f.store.state,e.state,e.serial,f.effect.powers,f.r.cooldowns,f.r.boss,f.r.rng.getstate()),after)
    self.assertEqual(f.store.path.read_bytes(),disk)
    events=[v for k,v in f.events if k=='dungeon_player_hit'and v['spell']==tx.BLOOD]
    self.assertEqual(len(events),1,events);self.doCleanups()
 def test_actual_mark_extra_target_cooldown_is_once_per_cast_with_six_second_cap(self):
  for count,group in((1,None),(2,None),(8,None),(8,12114201)):
   with self.subTest(count=count,group=group):
    f,e,key,until,nodes=self.ready(count,group);self.cast(f,e);self.pump(f)
    self.assertEqual(f.r.cooldowns[key],until-min(6,count-1))
    self.assertTrue(all(node['hp'][0]<node['hp'][1]for node in nodes))
    hits=[v for k,v in f.events if k=='dungeon_player_hit'and v['spell']==tx.MARK]
    self.assertEqual([v['resolved']for v in hits],[12114101,12114201,12114301])
    self.doCleanups()
 def test_actual_blood_area_and_pojun_damage_follow_real_target_count(self):
  for group,count,expected in((None,2,1.0),(12104301,2,1.5),(12104101,1,1.0),
      (12104101,2,1.1),(12104101,6,1.5),(12104101,8,1.5)):
   with self.subTest(group=group,count=count):
    f,e,key,until,nodes=self.ready(count,group);f.route(tx.BLOOD,1431)
    self.assertTrue(e.last_result['accepted'],e.last_result)
    packets=None
    for _ in range(100):
     packets=f.skills.poll_replies()
     if packets:break
     f.clock.advance(.05)
    self.assertTrue(packets)
    quotes=self.accepted_blood(f,packets)
    self.assertEqual(len(quotes),count)
    self.assertTrue(all(abs(q['factor']-expected)<1e-9 for q in quotes),[q['factor']for q in quotes])
    self.assertTrue(all(node['hp'][0]<node['hp'][1]for node in nodes))
    self.doCleanups()
 def test_actual_mark_pojun_all_original_phases_use_real_target_count_and_keep_cd(self):
  for count,expected in((1,1.0),(2,1.1),(6,1.5),(8,1.5)):
   with self.subTest(count=count):
    f,e,key,until,nodes=self.ready(count,12114201);f.route(tx.MARK,1430)
    self.assertTrue(e.last_result['accepted'],e.last_result)
    factors=[];original=phase_bridge.resolved_hit
    def capture(phase,primary,**kw):
     if phase.controller is e and phase.issued['root']==tx.MARK:
      factors.append((phase.issued['skill'],phase.math.damage_factor))
     return original(phase,primary,**kw)
    with patch.object(phase_bridge,'resolved_hit',side_effect=capture):self.pump(f)
    self.assertEqual(sorted(set(skill for skill,_ in factors)),[12114101,12114201,12114301])
    self.assertTrue(all(abs(factor-expected)<1e-9 for _,factor in factors),factors)
    self.assertEqual(f.r.cooldowns[key],until-min(6,count-1))
    self.assertTrue(all(node['hp'][0]<node['hp'][1]for node in nodes))
    self.doCleanups()
 def test_failed_phase_store_keeps_cooldown_and_retry_or_replay_reduces_only_once(self):
  f,e,key,until,nodes=self.ready(2,12114201);self.cast(f,e);raw=f.skills.poll_replies()
  before=copy.deepcopy((e.state,e.serial,f.r.cooldowns,f.r.boss,f.r.dungeon_units,f.r.rng.getstate()));disk=f.store.path.read_bytes()
  with patch.object(f.store,'_commit',side_effect=OSError('香意痕减调息同批 Store')):f.r.accepted(raw)
  self.assertEqual((e.state,e.serial,f.r.cooldowns,f.r.boss,f.r.dungeon_units,f.r.rng.getstate()),before)
  self.assertEqual(f.store.path.read_bytes(),disk)
  f.clock.advance(.251);retry=f.skills.poll_replies();self.assertTrue(all(packet in retry for packet in raw))
  f.r.accepted(retry);self.assertEqual(f.r.cooldowns[key],until-1)
  after=copy.deepcopy((e.state,f.r.cooldowns,[node['hp']for node in nodes],f.r.rng.getstate()))
  f.r.accepted(raw)
  self.assertEqual((e.state,f.r.cooldowns,[node['hp']for node in nodes],f.r.rng.getstate()),after)
  self.pump(f);self.assertEqual(f.r.cooldowns[key],until-1)

if __name__=='__main__':unittest.main()
