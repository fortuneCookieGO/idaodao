"""真实两连接队伍、正式融合与各自临时Store的流风逐雨。"""
import copy,unittest
from unittest.mock import patch
from career_profiles import load_profiles
from native_career_description_gate import project
from native_fusion import quote
from static.skill_semantics import test_tianxiang_team_source as teams
from static.skill_semantics import test_career_team_effects as party
from native_raid_team import Registry
from static.combat import audit_normal_skill_routes as fixture
import native_career_tick_owner as tick

QISHA=12121201;POJUN=12121204


class TianxiangFusionTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):teams.TianxiangTeamTests.setUpClass();cls.profiles=load_profiles(200)
 peer=party.TeamEffectTests.peer
 advance=party.TeamEffectTests.advance
 powers=teams.TianxiangTeamTests.powers
 poll=teams.TianxiangTeamTests.poll
 cast=teams.TianxiangTeamTests.cast
 def ready(self,serial=8,healing=True):
  self.now=100.;self.registry=Registry(clock=lambda:self.now)
  self.source=self.peer(fixture.ACTOR,career=7);self.target=self.peer(fixture.ACTOR+1,career=1)
  f,w,e=self.source
  p=quote(dict(actor_id=e.actor,career=7,level=200),project(self.profiles[7]),{},dict(action='merge',serial=serial,op=0))['prepared_profile']
  f.skills.update_profile(p);f.c.profile=e.profile
  self.registry.create(w.c.team.lease);invite=w.c.team.invite(self.target[2].actor);self.target[1].c.team.answer(invite,True)
  for f,w,e in(self.source,self.target):w.c.team.poll_replies();tick.bind(w,e)
  if healing:self.cast(12118001,800);self.advance(.1)
  return self.source,self.target
 def test_real_qisha_once_per_second_cost_and_recipient_store_healing(self):
  source,target=self.ready();hp=target[0].effect.powers[0];self.powers(target,{0:(hp[1]//2,hp[1])})
  before=source[0].effect.powers[9][0];self.cast(QISHA,900,target[2].actor)
  self.advance(.5);self.poll(source);self.poll(target)
  self.assertEqual(source[0].effect.powers[9][0],before);self.assertEqual(target[0].effect.powers[0][0],hp[1]//2)
  self.advance(.5);self.poll(source);self.poll(target)
  self.assertEqual(source[0].effect.powers[9][0],before-2+1)
  self.assertEqual(target[0].effect.powers[0][0],hp[1]//2+hp[1]*2//100)
 def test_real_pojun_heals_source_and_target_and_second_cast_stops(self):
  source,target=self.ready(21)
  for peer in(source,target):hp=peer[0].effect.powers[0];self.powers(peer,{0:(hp[1]//2,hp[1])})
  before=[peer[0].effect.powers[0]for peer in(source,target)]
  self.cast(POJUN,900,target[2].actor);self.advance(1);self.poll(source);self.poll(target)
  for peer,hp in zip((source,target),before):self.assertEqual(peer[0].effect.powers[0][0],hp[0]+hp[1]*5//100)
  self.cast(POJUN,901,target[2].actor);self.assertNotIn('liufeng_follow',source[2].state['career_semantics']['7']['counters'])
 def test_moving_peer_waits_ground_before_fee_heal_and_issues_only_verified_path(self):
  source,target=self.ready();hp=target[0].effect.powers[0];self.powers(target,{0:(hp[1]//2,hp[1])})
  self.cast(QISHA,900,target[2].actor);self.advance(1)
  f,w,e=source;x,y,z,l=target[0].f.terrain.point;target[0].f.terrain.point=(x+500,y,z,l);target[1].c.team.refresh_effects()
  before=copy.deepcopy((e.state,w.store.state,f.effect.powers,target[1].store.state));self.assertEqual(self.poll(source),[])
  self.assertEqual((e.state,w.store.state,f.effect.powers,target[1].store.state),before)
  s=e._tianxiang_follow_motion;job=s.job;self.assertIsNotNone(job)
  self.assertEqual(job.points[-1]['x'],x+350)
  w.terrain.results[job.ticket]=dict(scene=e.scope[2],points=[dict(**q,ok=True,physical_z=z,wire_z=10)for q in job.points])
  out=self.poll(source);self.assertTrue(out);self.poll(target)
  self.assertTrue([v for k,v in f.events if k=='liufeng_follow_motion_committed'])
  self.assertEqual(f.f.terrain.point,(x,y,z,l))
  self.assertEqual(f.effect.powers[9][0],before[2][9][0]-1)
  self.assertGreater(target[0].effect.powers[0][0],hp[1]//2)
 def test_no_healing_stance_or_enemy_or_outside_original18m_rejected_without_payment(self):
  for mode in('stance','enemy','outside','dead','leave'):
   source,target=self.ready(healing=mode!='stance');f,w,e=source;actor=target[2].actor
   if mode=='enemy':actor=w.boss['actor']
   elif mode=='outside':
    x,y,z,l=target[0].f.terrain.point;target[0].f.terrain.point=(x+1801,y,z,l);target[1].c.team.refresh_effects()
   elif mode=='dead':hp=target[0].effect.powers[0];self.powers(target,{0:(0,hp[1])})
   elif mode=='leave':self.registry.leave(target[1].c.team.lease)
   before=copy.deepcopy((e.state,w.store.state,f.effect.powers))
   raw=fixture.fixture.request(QISHA,900,actor);w.preflight(0x172,raw);w.accepted(f.skills.handle_request(0x172,raw)or[])
   self.assertFalse(e.last_result['accepted']);self.assertEqual((e.state,w.store.state,f.effect.powers),before);self.doCleanups()
 def test_source_and_recipient_store_failure_keep_cost_heals_and_retry_once(self):
  source,target=self.ready();hp=target[0].effect.powers[0];self.powers(target,{0:(hp[1]//2,hp[1])})
  self.cast(QISHA,900,target[2].actor);self.advance(1);f,w,e=source
  before=copy.deepcopy((e.state,w.store.state,f.effect.powers,target[1].store.state));disk=w.store.path.read_bytes()
  with patch.object(w.store,'_commit',side_effect=OSError('Liufeng source tick')):self.assertEqual(self.poll(source),[])
  self.assertEqual((e.state,w.store.state,f.effect.powers,target[1].store.state),before);self.assertEqual(w.store.path.read_bytes(),disk)
  self.poll(source);before_hp=target[0].effect.powers[0]
  with patch.object(target[1].store,'_commit',side_effect=OSError('Liufeng recipient tick')):self.assertEqual(self.poll(target),[])
  self.assertEqual(target[0].effect.powers[0],before_hp);self.poll(target);after_hp=target[0].effect.powers[0]
  self.assertEqual(after_hp[0],hp[1]//2+hp[1]*2//100);self.poll(target);self.assertEqual(target[0].effect.powers[0],after_hp)
 def test_other_cast_low_incense_and_missing_peer_stop_follow(self):
  for mode in('cast','insufficient','leave','dead','layer','stale'):
   source,target=self.ready();self.cast(QISHA,900,target[2].actor);f,w,e=source
   if mode=='cast':self.advance(1);self.cast(12116001,901,target[2].actor)
   elif mode=='insufficient':f.effect.powers[9]=(1,f.effect.powers[9][1])
   elif mode=='leave':self.registry.leave(target[1].c.team.lease)
   elif mode=='dead':hp=target[0].effect.powers[0];self.powers(target,{0:(0,hp[1])})
   elif mode=='layer':x,y,z,l=target[0].f.terrain.point;target[0].f.terrain.point=(x,y,z,l+1)
   self.advance(1.01,publish=mode!='stale');self.poll(source)
   self.assertNotIn('liufeng_follow',e.state['career_semantics']['7']['counters'],mode);self.doCleanups()
 def test_existing_hot_refresh_only_on_described_targets(self):
  for serial,root in((8,QISHA),(21,POJUN)):
   for own in(False,True):
    source,target=self.ready(serial);actor=source[2].actor if own else target[2].actor
    self.advance(1);self.cast(12116001,801,actor);self.advance(.1)
    before=source[2].state['career_semantics']['7']['statuses']['hot:'+str(actor)]['end_at']
    self.cast(root,900,target[2].actor);self.advance(1);self.poll(source)
    statuses=source[2].state['career_semantics']['7']['statuses'];now=source[0].clock()
    self.assertAlmostEqual(statuses['hot:'+str(actor)]['end_at'],before if own and serial==8 else now+10)
    self.doCleanups()
 def test_still_receives_native_stance_restore_but_late_poll_pays_only_one_tick(self):
  source,target=self.ready();self.cast(QISHA,900,target[2].actor);before=source[0].effect.powers[9][0]
  self.advance(5);self.poll(source);self.assertEqual(source[0].effect.powers[9][0],before-1)
  self.assertEqual(source[2].state['career_semantics']['7']['counters']['liufeng_follow']['number'],1)
 def test_follow_ground_store_failure_keeps_path_budget_and_can_retry(self):
  source,target=self.ready(21);self.cast(POJUN,900,target[2].actor);self.advance(1)
  f,w,e=source;x,y,z,l=target[0].f.terrain.point;target[0].f.terrain.point=(x+500,y,z,l);target[1].c.team.refresh_effects()
  self.poll(source);s=e._tianxiang_follow_motion;job=s.job
  w.terrain.results[job.ticket]=dict(scene=e.scope[2],points=[dict(**q,ok=True,physical_z=z,wire_z=10)for q in job.points])
  before=copy.deepcopy((e.state,w.store.state,f.effect.powers));disk=w.store.path.read_bytes()
  with patch.object(w.store,'_commit',side_effect=OSError('Liufeng movement Store')):self.assertEqual(self.poll(source),[])
  self.assertEqual((e.state,w.store.state,f.effect.powers),before);self.assertEqual(w.store.path.read_bytes(),disk)
  self.assertFalse([v for k,v in f.events if k=='liufeng_follow_motion_committed'])
  self.poll(source);self.assertEqual(len([v for k,v in f.events if k=='liufeng_follow_motion_committed']),1)
 def test_actual_peer_effect_publication_contract_ends_on_stop(self):
  import native_tianxiang_fusion as fusion
  for serial,root,factor in((8,QISHA,0),(21,POJUN,1.05)):
   source,target=self.ready(serial);self.cast(root,900,target[2].actor)
   f,w,e=target;context=tick._snapshot(w,e);context.update(now=e.clock(),target_is_player=True)
   # 真实已付跟随来源；公式消费者边界检查，当前无敌对玩家HP生产路径。
   self.assertEqual(fusion.damage_values(w,e,context,dict(damage_multiplier=1))['damage_multiplier'],factor)
   self.cast(root,901,target[2].actor)
   self.assertEqual(fusion.damage_values(w,e,context,dict(damage_multiplier=1))['damage_multiplier'],1)
   self.doCleanups()
 def test_actual_coordinator_move_input_is_blocked_but_stop_sample_remains_valid(self):
  import struct
  from career_session import create_career_handlers
  source,target=self.ready();self.cast(QISHA,900,target[2].actor);f,w,e=source
  cls=type(create_career_handlers(fixture.CORE/'player_speed_candidate.dat',lambda *a,**kw:None)[0])
  c=cls();c.active=w.c.active;c.dungeon=None;c.movement=f.skills.movement;c.role=dict(actor_id=e.actor,career=7);c.scene_ready=True
  position=tuple(c.movement.position);points=[position,(position[0]+300,*position[1:])]
  body=struct.pack('>i',2)+b''.join(struct.pack('>iiiB',*p)for p in points)+struct.pack('>IBfIiB',1,1,0,500,0,0)
  raw=struct.pack('>IIQQI',28+len(body),4,0,e.actor,4)+body
  self.assertEqual(cls._handle_request(c,4,raw),[]);self.assertEqual(c.movement.position,position)
  self.assertFalse(c.movement.moving)
  from native_tianxiang_follow_motion import movement_request
  self.assertIsNone(movement_request(c,12,b''))
  bad=bytearray(raw);bad[16:24]=(e.actor+1).to_bytes(8,'big')
  with self.assertRaises(ValueError):cls._handle_request(c,4,bytes(bad))
  self.cast(QISHA,901,target[2].actor);self.assertIsNone(movement_request(c,4,raw))
 def test_peer_changes_pending_path_requeries_and_source_stops_without_cross_target_heal(self):
  source,target=self.ready();self.cast(QISHA,900,target[2].actor);self.advance(1);f,w,e=source
  x,y,z,l=target[0].f.terrain.point;target[0].f.terrain.point=(x+500,y,z,l);target[1].c.team.refresh_effects();self.poll(source)
  old=e._tianxiang_follow_motion.job;target[0].f.terrain.point=(x+600,y,z,l);target[1].c.team.refresh_effects();self.poll(source)
  new=e._tianxiang_follow_motion.job;self.assertNotEqual(old.ticket,new.ticket);self.assertEqual(new.points[-1]['x'],x+450)
  self.registry.leave(target[1].c.team.lease);before=f.effect.powers[9];self.poll(source)
  self.assertNotIn('liufeng_follow',e.state['career_semantics']['7']['counters'])
  self.assertEqual(f.effect.powers[9][0],min(before[1],before[0]+1))
 def test_real_follow_same_target_multiple_ticks_and_observed_arrival_prevent_duplicate_path(self):
  source,target=self.ready();self.cast(QISHA,900,target[2].actor);self.advance(1);f,w,e=source
  x,y,z,l=f.f.terrain.point;target[0].f.terrain.point=(x+500,y,z,l);target[1].c.team.refresh_effects();self.poll(source)
  job=e._tianxiang_follow_motion.job;w.terrain.results[job.ticket]=dict(scene=e.scope[2],points=[dict(**q,ok=True,physical_z=z,wire_z=10)for q in job.points])
  out=self.poll(source);before=f.effect.powers[9];self.assertEqual(len([v for k,v in f.events if k=='liufeng_follow_motion_committed']),1)
  self.assertCountEqual(f.r.accepted(out),out)
  f.f.terrain.point=(x+350,y,z,l);self.advance(1);self.poll(source)
  self.assertEqual(len([v for k,v in f.events if k=='liufeng_follow_motion_committed']),1)
  self.assertEqual(f.effect.powers[9][0],before[0]-1)
 def test_controlled_follow_stops_and_removes_pojun_armor_consumer_boundary(self):
  for serial,root in((8,QISHA),(21,POJUN)):
   source,target=self.ready(serial);self.cast(root,900,target[2].actor);f,w,e=source
   if root==POJUN:self.assertIn('liufeng:armor',e.state['status']['career_effect_leases'])
   # 当前敌方NPC缺真实控制副作用，此处只验既有控制账本消费者。
   e.state['status']['career_controls'][str(e.actor)]=dict(control='suppression',until=f.clock()+2,scope=e.scope,source=123)
   self.advance(.3);self.poll(source)
   self.assertNotIn('liufeng_follow',e.state['career_semantics']['7']['counters'])
   self.assertNotIn('liufeng:armor',e.state['status']['career_effect_leases']);self.doCleanups()
 def test_second_cast_stops_after_target_left_even_with_old_selected_rid(self):
  source,target=self.ready();self.cast(QISHA,900,target[2].actor);self.registry.leave(target[1].c.team.lease)
  self.cast(QISHA,901,target[2].actor)
  self.assertNotIn('liufeng_follow',source[2].state['career_semantics']['7']['counters'])
 def test_two_phase_stop_failure_preserves_follow_and_common_roll_success_clears(self):
  from native_offline_learning import decorate_profile
  source,target=self.ready(21,healing=False);f,w,e=source;f.skills.update_profile(decorate_profile(e.profile));f.c.profile=e.profile
  self.cast(12118001,801);self.cast(POJUN,900,target[2].actor)
  before=copy.deepcopy((e.state,w.store.state,f.effect.powers))
  raw=fixture.fixture.request(POJUN,901,target[2].actor);w.preflight(0x172,raw)
  with patch.object(w.store,'_commit',side_effect=OSError('Liufeng stop Store')):w.accepted(f.skills.handle_request(0x172,raw)or[])
  self.assertFalse(e.last_result['accepted']);self.assertEqual((e.state,w.store.state,f.effect.powers),before)
  self.cast(1107001,902,w.boss['actor'])
  self.assertNotIn('liufeng_follow',e.state['career_semantics']['7']['counters'])
  self.assertNotIn('liufeng:armor',e.state['status']['career_effect_leases'])


 def test_group_heal_radius_and_pojun_only_selected_pair(self):
  for serial,root,offset,healed in((8,QISHA,600,True),(8,QISHA,601,False),(21,POJUN,100,False)):
   source,target=self.ready(serial);third=self.peer(fixture.ACTOR+2,career=5)
   invite=source[1].c.team.invite(third[2].actor);third[1].c.team.answer(invite,True);third[1].c.team.poll_replies();tick.bind(third[1],third[2])
   x,y,z,l=source[0].f.terrain.point;third[0].f.terrain.point=(x+offset,y,z,l)
   hp=third[0].effect.powers[0];self.powers(third,{0:(hp[1]//2,hp[1])})
   self.cast(root,900,target[2].actor);self.advance(1);third[0].clock.now=source[0].clock();third[1].c.team.refresh_effects()
   self.poll(source);self.poll(third)
   self.assertEqual(third[0].effect.powers[0][0],hp[1]//2+(hp[1]*2//100 if healed else 0))
   self.doCleanups()
 def test_self_selected_pojun_heals_only_once(self):
  source,target=self.ready(21);hp=source[0].effect.powers[0];self.powers(source,{0:(hp[1]//2,hp[1])})
  self.cast(POJUN,900,source[2].actor);self.advance(1);self.poll(source)
  self.assertEqual(source[0].effect.powers[0][0],hp[1]//2+hp[1]*5//100)
 def test_immediate_peer_loss_after_prepared_tick_rejects_fee_and_movement(self):
  source,target=self.ready();self.cast(QISHA,900,target[2].actor);self.advance(1);f,w,e=source;p=tick.prepare(e)
  before=copy.deepcopy((e.state,w.store.state,f.effect.powers));self.registry.leave(target[1].c.team.lease)
  with self.assertRaises(ValueError):tick.commit(p)
  self.assertEqual((e.state,w.store.state,f.effect.powers),before)
 def test_separation_removes_follow_and_armor_and_restores_only_original_skills(self):
  source,target=self.ready(21);self.cast(POJUN,900,target[2].actor);f,w,e=source
  p=quote(dict(actor_id=e.actor,career=7,level=200),e.profile,
   dict(version=1,selected_serial=21,backup=[]),dict(action='separate',serial=21,op=1))['prepared_profile']
  f.skills.update_profile(p);f.c.profile=e.profile
  self.assertNotIn('liufeng_follow',e.state['career_semantics']['7']['counters'])
  self.assertNotIn('liufeng:armor',e.state['status']['career_effect_leases'])
  self.assertFalse({QISHA,POJUN}&set(e.data['entries']));self.assertTrue({12117001,12102001}<=set(e.profile['skills']))


 def test_missing_or_changed_payment_source_cannot_continue_self_heal_or_cost(self):
  for mode in('missing','uncharged','scope'):
   source,target=self.ready(21);f,w,e=source;hp=f.effect.powers[0];self.powers(source,{0:(hp[1]//2,hp[1])})
   self.cast(POJUN,900,target[2].actor)
   if mode=='missing':w.casts.pop((POJUN,900))
   elif mode=='uncharged':w.casts[(POJUN,900)]['charged']=False
   else:w.casts[(POJUN,900)]['entry_scope']['scene']='f'*32
   self.advance(1);before=f.effect.powers[0];incense=f.effect.powers[9];self.poll(source)
   self.assertEqual(f.effect.powers[0],before);self.assertEqual(f.effect.powers[9][0],min(incense[1],incense[0]+1))
   self.assertNotIn('liufeng_follow',e.state['career_semantics']['7']['counters']);self.doCleanups()


class TianxiangFusionPublicTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  from static.combat.test_entry_world import WorldEntryTests
  WorldEntryTests.setUpClass();cls.profiles=load_profiles(200)
 def peer(self,actor,career):
  import socket
  from types import SimpleNamespace as NS
  from static.combat import test_entry_world as public
  from native_raid_team import RaidTeam
  from native_career_team_effects import snapshot
  f=public.WorldEntryTests()
  with patch.object(public.fixture,'ACTOR',actor):f.setUp()
  self.addCleanup(f.doCleanups);w=f.w;e=f.skills.entry_skills
  p=project(self.profiles[career])
  if career==7:p=quote(dict(actor_id=actor,career=7,level=200),p,{},dict(action='merge',serial=8,op=0))['prepared_profile']
  f.skills.update_profile(p);f.c.profile=e.profile;c=w.c
  f.effect.powers.update({i:(v,v)for i,v in enumerate(e.profile['powers'])if i in(0,1)or v>0})
  state=copy.deepcopy(w.store.state);state.powers.update({i:f.effect.powers[i]for i in(0,1,4)});w.store._commit(state)
  c.npcs.scene=('a'if career==7 else'b')*32;w.scene=c.npcs.scene;w.state['scene']=w.scene
  for node in w.state['mobs'].values():node['scene']=w.scene
  c.role=dict(actor_id=actor,career=career);c.instances=NS(context=None);c.session_nonce=str(actor);c.shadow=None
  def member():
   hp,mx=w.store.state.powers[0];mp,mm=w.store.state.powers[1];dp,dm=f.effect.powers[3];x,y,z,l=f.f.terrain.pos
   return dict(actor=actor,name=str(actor),map_id=w.map_id,instance=0,x=x,y=y,hp=hp,max_hp=mx,mp=mp,max_mp=mm,
    dingli=dp,max_dingli=dm,career=career,level=200,gender=0,gongli=1,zhanli=1)
  c.team_member=member;server,client=socket.socketpair();self.addCleanup(server.close);self.addCleanup(client.close);c.connection=server
  c.team=RaidTeam(self.registry,c,lambda *a,**kw:None,effects=lambda:snapshot(c,f.f.terrain));self.addCleanup(c.team.detach)
  tick.bind(w,e);return f,w,e
 def ready(self):
  self.now=100.;self.registry=Registry(clock=lambda:self.now)
  source=self.peer(fixture.ACTOR,7);target=self.peer(fixture.ACTOR+1,1);self.source=source;self.target=target
  self.registry.create(source[1].c.team.lease);invite=source[1].c.team.invite(target[2].actor);target[1].c.team.answer(invite,True)
  for _,w,_ in(source,target):w.c.team.poll_replies()
  self.cast(source,12118001,800);self.advance(.1);return source,target
 def cast(self,peer,root,flow,target=0):
  from static.world_mobs.test_world_mob_runtime import request
  f,w,e=peer;raw=request(root,flow,target,actor=e.actor);pre=w.preflight(0x172,raw)
  w.accepted(f.skills.handle_request(0x172,raw)or[])if pre is None else pre
  self.assertTrue(e.last_result['accepted'],e.last_result);self.assertEqual(e.last_result['flow'],flow);w.c.team.refresh_effects()
 def advance(self,seconds):
  self.now+=seconds
  for f,w,e in(self.source,self.target):f.f.clock.now+=seconds;w.c.team.refresh_effects()
 def test_public_selected_real_peer_is_never_registered_as_npc_and_tick_heals(self):
  source,target=self.ready();f,w,e=target;mx=w.store.state.powers[0][1]
  d=copy.deepcopy(w.store.state);d.powers[0]=(mx//2,mx);w.store._commit(d);f.effect.powers[0]=(mx//2,mx);w.c.team.refresh_effects()
  self.cast(source,QISHA,900,e.actor);self.advance(1)
  tick.poll(source[2]);source[1].c.team.refresh_effects();tick.poll(e)
  self.assertEqual(w.store.state.powers[0][0],mx//2+mx*2//100)
  self.assertNotIn(e.actor,source[1].state['mobs'])
  source[1].accepted(source[0].skills.poll_replies());self.assertFalse([v for k,v in source[0].events if k=='career_description_phase_exception'])
 def test_public_follow_ground_wait_and_native_path_on_actual_source_store(self):
  source,target=self.ready();self.cast(source,QISHA,900,target[2].actor);target[0].f.terrain.pos=(1500,1000,1000,0)
  self.advance(1);before=source[0].effect.powers[9];self.assertEqual(tick.poll(source[2]),[])
  job=source[2]._tianxiang_follow_motion.job
  source[1].terrain.results[job.ticket]=dict(scene=source[2].scope[2],points=[dict(**q,ok=True,physical_z=1000,wire_z=500)for q in job.points])
  packets=tick.poll(source[2]);out=source[1].accepted(packets)
  self.assertTrue([p for p in out if int.from_bytes(p[4:8],'big')==0x15f])
  self.assertEqual(source[0].effect.powers[9][0],before[0]-1)
  self.assertEqual(source[0].f.terrain.pos,(1000,1000,1000,0))


if __name__=='__main__':unittest.main()
