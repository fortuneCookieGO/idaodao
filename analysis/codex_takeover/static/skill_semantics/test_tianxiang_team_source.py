"""两个真实socketpair连接；每位队员只写自己的临时Store。"""
import copy,math,unittest
from unittest.mock import patch
from static.skill_semantics import test_career_team_effects as team_fixture
from static.combat import audit_normal_skill_routes as fixture
from native_raid_team import Registry
import native_career_tick_owner as ticks
import native_tianxiang_mechanics as tx

class TianxiangTeamTests(unittest.TestCase):
 peer=team_fixture.TeamEffectTests.peer
 advance=team_fixture.TeamEffectTests.advance
 @classmethod
 def setUpClass(cls):
  fixture.fixture.RuntimeTests.setUpClass();cls.profiles=fixture.load_profiles(130)
 def ready(self,group=None):
  self.now=100.;self.registry=Registry(clock=lambda:self.now)
  self.source=self.peer(fixture.ACTOR,career=7,group=group);self.target=self.peer(fixture.ACTOR+1,career=1)
  _,source,_=self.source;_,target,_=self.target
  self.registry.create(source.c.team.lease);invite=source.c.team.invite(self.target[2].actor);target.c.team.answer(invite,True)
  for f,w,e in(self.source,self.target):w.c.team.poll_replies();ticks.bind(w,e)
  return self.source,self.target
 def powers(self,peer,changes):
  f,w,e=peer;draft=copy.deepcopy(w.store.state);draft.powers.update({i:v for i,v in changes.items()if i in(0,1,4)});w.store._commit(draft);f.effect.powers.update(changes);w.c.team.refresh_effects()
 def cast(self,root,flow=1,target=None):
  f,w,e=self.source
  raw=fixture.fixture.request(root,flow,w.boss['actor']if target is None else target)
  pre=w.preflight(0x172,raw);result=pre if pre is not None else w.accepted(f.skills.handle_request(0x172,raw)or[])
  self.assertTrue(e.last_result['accepted'],e.last_result);self.assertEqual((e.last_result['spell'],e.last_result['flow']),(root,flow));w.c.team.refresh_effects();return result
 def poll(self,peer):
  f,w,e=peer;out=ticks.poll(e);w.c.team.refresh_effects();return out
 def advance_peers(self,peers,seconds):
  self.now+=seconds
  for f,w,e in peers:f.clock.advance(seconds)
  for f,w,e in peers:w.c.team.refresh_effects()
 def join_extra(self,actor):
  extra=self.peer(actor,career=1);ticks.bind(extra[1],extra[2])
  invite=self.source[1].c.team.invite(extra[2].actor);extra[1].c.team.answer(invite,True)
  for peer in(self.source,self.target,extra):peer[1].c.team.poll_replies()
  return extra
 def mark_team_setup(self,peers):
  f,w,e=self.source;x,y,z,l=f.f.terrain.point
  w.boss['physical']=(x+100,y,z,l);w.boss['wire']=(x+100,y,10,l)
  for offset,peer in peers:
   peer[0].f.terrain.point=(x+offset,y,z,l)
  for peer in(self.source,self.target)+tuple(p for _,p in peers):peer[1].c.team.refresh_effects()
  for _,peer in peers:
   hp=peer[1].store.state.powers[0];self.powers(peer,{0:(hp[1]//10,hp[1])})
 def test_real_sushou_lowest_peer_heals_only_on_recipient_store_once(self):
  source,target=self.ready();hp=target[1].store.state.powers[0];self.powers(target,{0:(hp[1]//10,hp[1])})
  self.cast(tx.SUSHOU);self.assertEqual(target[1].store.state.powers[0][0],hp[1]//10)
  out=self.poll(target);self.assertTrue(out);self.assertEqual(target[1].store.state.powers[0][0],hp[1]//10+hp[1]//10)
  self.advance(1);self.poll(target);self.assertEqual(target[1].store.state.powers[0][0],hp[1]//10+hp[1]//10)
 def test_real_hot_ten_ticks_costs_five_once_and_stops(self):
  source,target=self.ready();hp=target[1].store.state.powers[0];self.powers(target,{0:(hp[1]//10,hp[1])})
  self.cast(tx.STANCE);self.advance(1);before=source[0].effect.powers[9][0]
  self.cast(tx.HOT,2,target[2].actor);self.assertEqual(source[0].effect.powers[9][0],before-5)
  for _ in range(10):self.advance(1);self.poll(source);self.poll(target)
  self.assertEqual(target[1].store.state.powers[0][0],hp[1]//10+10*(hp[1]//100))
  self.advance(1);self.poll(source);self.poll(target);self.assertEqual(target[1].store.state.powers[0][0],hp[1]//10+10*(hp[1]//100))
 def test_real_hot_group_heals_self_and_teammate_each_tick(self):
  source,target=self.ready()
  source_hp=source[1].store.state.powers[0];target_hp=target[1].store.state.powers[0]
  self.powers(source,{0:(source_hp[1]//10,source_hp[1])});self.powers(target,{0:(target_hp[1]//10,target_hp[1])})
  self.cast(tx.STANCE);self.advance(1);self.cast(tx.HOT,2,target[2].actor)
  statuses=source[2].state['career_semantics']['7']['statuses']
  self.assertIn('hot:'+str(source[2].actor),statuses);self.assertIn('hot:'+str(target[2].actor),statuses)
  for _ in range(10):self.advance(1);self.poll(source);self.poll(target)
  self.assertEqual(source[1].store.state.powers[0][0],source_hp[1]//10+10*(source_hp[1]//100))
  self.assertEqual(target[1].store.state.powers[0][0],target_hp[1]//10+10*(target_hp[1]//100))
 def test_real_revive_requires_raid_and_restores_original_alive_packet(self):
  source,target=self.ready();self.registry.change_type(source[1].c.team.lease,2)
  hp=target[1].store.state.powers[0];self.powers(target,{0:(0,hp[1])});self.cast(tx.STANCE)
  self.advance(1);self.cast(tx.REVIVE,2,target[2].actor);self.assertEqual(target[1].store.state.powers[0][0],0)
  out=self.poll(target);self.assertEqual(target[1].store.state.powers[0][0],hp[1]*30//100)
  self.assertIn(0x53d,[int.from_bytes(p[4:8],'big')for p in out]);self.assertIsNone(target[1].dead_at)
 def test_recipient_store_failure_does_not_consume_healing(self):
  source,target=self.ready();hp=target[1].store.state.powers[0];self.powers(target,{0:(hp[1]//10,hp[1])});self.cast(tx.SUSHOU)
  f,w,e=target;before=copy.deepcopy((w.store.state,e.state,f.effect.powers));disk=w.store.path.read_bytes()
  with patch.object(w.store,'_commit',side_effect=OSError('recipient Store')):self.assertEqual(self.poll(target),[])
  self.assertEqual((w.store.state,e.state,f.effect.powers),before);self.assertEqual(w.store.path.read_bytes(),disk)
  self.poll(target);self.assertEqual(w.store.state.powers[0][0],hp[1]//5)
 def test_remote_sushou_actual_positive_ack_grants_two_layers_once(self):
  source,target=self.ready();hp=target[1].store.state.powers[0];self.powers(target,{0:(hp[1]//10,hp[1])});self.cast(tx.SUSHOU)
  e=source[2]
  def layers():return e.state.get('buffs',{}).get(str(e.actor),{}).get('125105')
  self.assertIsNone(layers());self.poll(source);self.assertIsNone(layers())
  with patch.object(target[1].store,'_commit',side_effect=OSError('target failure')):self.poll(target)
  self.poll(source);self.assertIsNone(layers())
  self.poll(target);self.advance(1);self.poll(source)
  self.assertEqual(layers()['layers'],2);serial=e.serial;before=copy.deepcopy(layers())
  self.advance(.3);self.poll(source);self.assertEqual(layers(),before);self.assertEqual(e.serial,serial)
 def test_source_store_failure_never_publishes_healing(self):
  source,target=self.ready();hp=target[1].store.state.powers[0];self.powers(target,{0:(hp[1]//10,hp[1])})
  f,w,e=source
  with patch.object(w.store,'_commit',side_effect=OSError('source failure')):f.route(tx.SUSHOU,1)
  self.assertFalse(e.last_result['accepted']);w.c.team.refresh_effects();self.poll(target)
  self.assertEqual(target[1].store.state.powers[0][0],hp[1]//10)
 def test_real_delivery_rejects_leave_disconnect_scene_layer_instance_and_stale(self):
  for mode in('leave','disconnect','scene','layer','instance','stale','expired'):
   with self.subTest(mode=mode):
    source,target=self.ready();hp=target[1].store.state.powers[0];self.powers(target,{0:(hp[1]//10,hp[1])});self.cast(tx.SUSHOU)
    f,w,e=target
    if mode=='leave':self.registry.leave(w.c.team.lease)
    elif mode=='disconnect':source[1].c.team.detach()
    elif mode=='scene':w.c.npcs.scene='c'*32
    elif mode=='layer':x,y,z,l=f.f.terrain.point;f.f.terrain.point=(x,y,z,l+1)
    elif mode=='instance':source[1].c.instances.context=dict(source[1].c.instances.context,id=999);source[1].c.team.refresh_effects()
    elif mode=='stale':self.advance(1.01,publish=False)
    else:self.advance(5.01)
    self.poll(target);self.assertEqual(w.store.state.powers[0][0],hp[1]//10);self.doCleanups()
 def test_real_rain_six_costs_and_three_spring_stacks(self):
  source,target=self.ready();hp=target[1].store.state.powers[0];self.powers(target,{0:(1,hp[1])});self.cast(tx.STANCE)
  self.advance(1);self.poll(source);before=source[0].effect.powers[9][0];self.cast(tx.RAIN,2,target[2].actor)
  for _ in range(6):self.advance(.5);self.poll(source);self.poll(target)
  self.assertEqual(source[0].effect.powers[9][0],before-12+3)
  self.assertEqual(source[2].state['career_semantics']['7']['statuses']['spring_layers']['layers'],3)
  self.assertGreater(target[1].store.state.powers[0][0],hp[1]//2)
 def test_real_rain_motion_stops_costs_and_heal(self):
  source,target=self.ready();hp=target[1].store.state.powers[0];self.powers(target,{0:(1,hp[1])});self.cast(tx.STANCE)
  self.advance(1);self.cast(tx.RAIN,2,target[2].actor);self.advance(.5);self.poll(source);self.poll(target)
  old=target[1].store.state.powers[0][0];f,w,e=source;x,y,z,l=f.f.terrain.point;f.f.terrain.point=(x+1,y,z,l)
  self.advance(.5);self.poll(source);self.poll(target)
  self.assertNotIn('channel',e.state['career_semantics']['7']['statuses']);self.assertEqual(target[1].store.state.powers[0][0],old)
  self.assertTrue(e.state['status']['tianxiang_interrupted_channels'])
 def test_real_spring_empower_qisha_adds_fourteen_hundred_and_stops_channel(self):
  for group in(None,12106101):
   with self.subTest(group=group):
    source,target=self.ready(group);hp=target[1].store.state.powers[0];self.powers(target,{0:(1,hp[1])});self.cast(tx.STANCE)
    self.advance(1);self.cast(tx.SPRING,2);self.advance(.1);self.cast(tx.EMPOWER,3);self.poll(target)
    self.assertEqual(target[1].store.state.powers[0][0],min(hp[1],1+hp[1]*30//100+(1400 if group else 0)))
    self.assertNotIn('channel',source[2].state['career_semantics']['7']['statuses']);self.doCleanups()
 def test_real_empowered_mark_pojun_single_ally_uses_local_fifty_percent_bonus(self):
  source,target=self.ready(12106201);self.mark_team_setup(((300,target),))
  self.cast(tx.MARK);self.advance(.1);self.cast(tx.EMPOWER,2)
  before=target[1].store.state.powers[0];self.poll(target);after=target[1].store.state.powers[0]
  percent=tx.POLICY_VALUES['empower_pojun_heal_max_hp_percent']
  multiplier=tx.POLICY_VALUES['empower_pojun_single_ally_multiplier']
  self.assertEqual(after[0]-before[0],math.floor(before[1]*percent/100*multiplier))
  self.assertGreater(after[0]-before[0],before[1]*percent//100)
 def test_real_empowered_mark_pojun_outside_teammate_does_not_receive_or_remove_bonus(self):
  source,target=self.ready(12106201);extra=self.join_extra(fixture.ACTOR+2)
  self.mark_team_setup(((300,target),(550,extra)))
  self.cast(tx.MARK);self.advance_peers((source,target,extra),.1);self.cast(tx.EMPOWER,2)
  before=target[1].store.state.powers[0];extra_before=extra[1].store.state.powers[0]
  self.poll(target);self.poll(extra)
  after=target[1].store.state.powers[0];extra_after=extra[1].store.state.powers[0]
  self.assertEqual(after[0]-before[0],before[1]*15//100)
  self.assertEqual(extra_after,extra_before)
 def test_real_empowered_mark_pojun_two_in_range_teammates_each_receive_base_heal(self):
  source,target=self.ready(12106201);extra=self.join_extra(fixture.ACTOR+2)
  self.mark_team_setup(((300,target),(350,extra)))
  self.cast(tx.MARK);self.advance_peers((source,target,extra),.1);self.cast(tx.EMPOWER,2)
  for peer in(target,extra):
   before=peer[1].store.state.powers[0];self.poll(peer);after=peer[1].store.state.powers[0]
   self.assertEqual(after[0]-before[0],before[1]//10)
 def test_real_empowered_mark_pojun_receiver_store_failure_retries_once(self):
  source,target=self.ready(12106201);self.mark_team_setup(((300,target),))
  self.cast(tx.MARK);self.advance(.1);self.cast(tx.EMPOWER,2)
  f,w,e=target;before=copy.deepcopy((w.store.state,e.state,f.effect.powers));disk=w.store.path.read_bytes()
  hp=w.store.state.powers[0]
  with patch.object(w.store,'_commit',side_effect=OSError('意决破军队友治疗接收Store')):
   self.assertEqual(self.poll(target),[])
  self.assertEqual((w.store.state,e.state,f.effect.powers),before);self.assertEqual(w.store.path.read_bytes(),disk)
  self.poll(target)
  self.assertEqual(w.store.state.powers[0],(hp[0]+hp[1]*15//100,hp[1]))
 def test_real_rain_empower_costs_thirty_and_heals_original_target(self):
  source,target=self.ready();hp=target[1].store.state.powers[0];self.powers(target,{0:(1,hp[1])});self.cast(tx.STANCE)
  self.advance(1);self.cast(tx.RAIN,2,target[2].actor);self.advance(.1);before=source[0].effect.powers[9][0]
  self.cast(tx.EMPOWER,3,target[2].actor);self.poll(target)
  self.assertEqual(source[0].effect.powers[9][0],before-30);self.assertEqual(target[1].store.state.powers[0][0],1+hp[1]*30//100)
 def test_real_revive_failed_recipient_store_retries_once(self):
  source,target=self.ready();self.registry.change_type(source[1].c.team.lease,2);hp=target[1].store.state.powers[0]
  self.powers(target,{0:(0,hp[1])});self.cast(tx.STANCE);self.advance(1);self.cast(tx.REVIVE,2,target[2].actor)
  f,w,e=target;before=copy.deepcopy((w.store.state,e.state,f.effect.powers));disk=w.store.path.read_bytes()
  with patch.object(w.store,'_commit',side_effect=OSError('revive Store')):self.assertEqual(self.poll(target),[])
  self.assertEqual((w.store.state,e.state,f.effect.powers),before);self.assertEqual(w.store.path.read_bytes(),disk)
  self.poll(target);self.assertEqual(w.store.state.powers[0][0],hp[1]*30//100)
  self.assertNotIn(0x53d,[int.from_bytes(p[4:8],'big')for p in self.poll(target)])
 def test_real_song_applies_peer_attack_defense_and_persists_after_received_and_leave(self):
  import native_tianxiang_team_source as team
  import native_career_incoming as incoming
  source,target=self.ready();self.cast(tx.SONG);f,w,e=target;c=ticks._snapshot(w,e);c['now']=e.clock()
  self.assertEqual(team.damage_values(w,e,c,{},e.fresh_state(c['scope']))['external_attack_multiplier'],1.01)
  captured=[];original=incoming.Controller.pre_quote_stats
  def capture(controller,combatant):
   result=original(controller,combatant);captured.append((combatant,result));return result
  with patch.object(incoming.Controller,'pre_quote_stats',capture):team_fixture.TeamEffectTests.attack(self)
  self.assertEqual(captured[0][1].stats.external_defense,captured[0][0].stats.external_defense*1.01)
  expected_defense=captured[0][1].stats.external_defense
  self.poll(target);self.registry.leave(source[1].c.team.lease)
  self.assertTrue(team._has_aura(e.state,e,c,tx.SONG));self.assertEqual(team.damage_values(w,e,c,{},e.state),{})
  captured.clear();self.advance(3)
  with patch.object(incoming.Controller,'pre_quote_stats',capture):team_fixture.TeamEffectTests.attack(self)
  self.assertEqual(captured[0][1].stats.external_defense,expected_defense)
 def test_missing_periodic_receiver_never_collects_backlog(self):
  source,target=self.ready();hp=target[1].store.state.powers[0];self.powers(target,{0:(1,hp[1])});self.cast(tx.STANCE);self.advance(1);self.cast(tx.HOT,2,target[2].actor)
  for _ in range(4):self.advance(1);self.poll(source)
  self.poll(target);self.assertEqual(target[1].store.state.powers[0][0],1+hp[1]//100)
 def test_song_survives_bounded_cast_history_until_real_expiry(self):
  import native_tianxiang_team_source as team
  source,target=self.ready();self.cast(tx.SONG);self.poll(target);source[1].casts.clear();source[2]._career_action_installed.clear()
  self.advance(1200);f,w,e=target;c=ticks._snapshot(w,e);c['now']=e.clock()
  self.assertTrue(team._has_aura(e.state,e,c,tx.SONG))
  self.advance(600);c['now']=e.clock();self.assertFalse(team._has_aura(e.state,e,c,tx.SONG))
 def test_song_does_not_grant_to_peer_that_was_outside_at_cast_or_receive_old_after_five_seconds(self):
  import native_tianxiang_team_source as team
  for late in(False,True):
   source,target=self.ready();f,w,e=target;origin=f.f.terrain.point
   if not late:f.f.terrain.point=(origin[0]+4000,*origin[1:]);w.c.team.refresh_effects()
   self.cast(tx.SONG);f.f.terrain.point=origin;w.c.team.refresh_effects()
   if late:self.advance(5.01)
   self.poll(target);c=ticks._snapshot(w,e);c['now']=e.clock();self.assertFalse(team._has_aura(e.state,e,c,tx.SONG));self.doCleanups()
 def test_empowered_mark_superarmor_grants_real_party_five_percent(self):
  import native_tianxiang_team_source as team
  source,target=self.ready();f,w,e=source;x,y,z,l=f.f.terrain.point;w.boss['physical']=(x+100,y,z,l);w.boss['wire']=(x+100,y,10,l);w.boss['super_armor']=True
  self.cast(tx.MARK);self.advance(.1);self.cast(tx.EMPOWER,2)
  c=ticks._snapshot(target[1],target[2]);c['now']=target[2].clock()
  self.assertEqual(team.damage_values(target[1],target[2],c,{},target[2].fresh_state(c['scope']))['external_attack_multiplier'],1.05)
  self.assertNotIn(str(w.boss['actor']),e.state['status']['career_controls'])
  self.advance(40);c['now']=target[2].clock();self.assertEqual(team.damage_values(target[1],target[2],c,{},target[2].fresh_state(c['scope'])),{})

if __name__=='__main__':unittest.main()
