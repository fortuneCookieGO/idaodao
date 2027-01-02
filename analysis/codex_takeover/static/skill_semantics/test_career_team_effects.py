"""真实socketpair队伍、临时Store、真实施法/受击/tick；非客户端多人验收。"""
from pathlib import Path
from types import SimpleNamespace as NS
import copy,random,socket,struct,sys,threading,unittest
from unittest.mock import patch
CORE=Path(__file__).resolve().parents[2];sys.path.insert(0,str(CORE))
from static.combat import audit_normal_skill_routes as fixture
from native_career_enhancements import enhance_profile
from native_knack_effects import expand_groups
from native_raid_team import Registry,RaidTeam,TeamRejected
from native_career_team_effects import snapshot,incoming
import native_career_tick_owner as ticks
import native_career_incoming as incoming_owner


class TeamEffectTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  fixture.fixture.RuntimeTests.setUpClass();cls.profiles=fixture.load_profiles(130)
 def peer(self,actor,career=0,group=None):
  p=copy.deepcopy(self.profiles[career]);p['_description_semantics_enabled']=True
  if group:p.update(_knack_deco_groups=[group],deco_ids=expand_groups([group]))
  p=enhance_profile(p)
  with patch.object(fixture,'ACTOR',actor),patch.object(fixture.fixture,'ACTOR',actor):f=fixture.RouteCase(p)
  self.addCleanup(f.close);w=f.r;e=f.skills.entry_skills;c=w.c
  c.shadow=None
  if career==0:
   from native_zhenwu_shadow import CareerPuppet
   c.shadow=CareerPuppet(dict(actor_id=actor,career=0,model='00000000'),lambda *a,**kw:None)
   c.shadow.on_ground_sample(f.movement)
  c.role=dict(actor_id=actor);c.session_nonce=str(actor)
  c.travel=NS(location=dict(map_id=w.context['map_id']));c.instances=NS(context=w.context)
  c.npcs.scene=('a'if actor==fixture.ACTOR else'b')*32
  w.scene=c.npcs.scene
  def member():
   hp,maximum=w.store.state.powers[0];mp,maxmp=w.store.state.powers[1];dp,maxdp=f.effect.powers[3]
   x,y,_,_=f.f.terrain.point
   return dict(actor=actor,name=str(actor&0xffff),map_id=c.travel.location['map_id'],instance=c.instances.context['id'],
    x=x,y=y,hp=hp,max_hp=maximum,mp=mp,max_mp=maxmp,dingli=dp,max_dingli=maxdp,
    career=career,level=130,gender=0,gongli=1,zhanli=1)
  c.team_member=member
  server,client=socket.socketpair();self.addCleanup(client.close);self.addCleanup(server.close);c.connection=server
  c.team=RaidTeam(self.registry,c,lambda *a,**kw:None,effects=lambda:snapshot(c,f.f.terrain))
  self.addCleanup(c.team.detach)
  return f,w,e
 def ready(self,group=None,career=5,source_career=0):
  self.now=100.;self.registry=Registry(clock=lambda:self.now)
  source=self.peer(fixture.ACTOR,career=source_career,group=group);target=self.peer(fixture.ACTOR+1,career=career)
  source[1].c.team.registry.create(source[1].c.team.lease)
  invitation=source[1].c.team.invite(target[2].actor);target[1].c.team.answer(invitation,True)
  for f,w,e in(source,target):w.c.team.poll_replies()
  self.source=source;self.target=target
  return source,target
 def two_subteams(self,group=None):
  self.ready(group);leader=self.source[1].c.team;self.registry.change_type(leader.lease,2)
  others=[]
  for offset in range(2,6):
   peer=self.peer(fixture.ACTOR+offset,career=5);team=peer[1].c.team
   team.answer(leader.invite(peer[2].actor),True);team.poll_replies();others.append(peer)
  leader.poll_replies()
  return others[0],others[-2],others[-1]
 def advance(self,seconds,publish=True):
  self.now+=seconds
  for f,w,e in(self.source,self.target):f.clock.advance(seconds)
  if publish:
   for f,w,e in(self.source,self.target):w.c.team.refresh_effects()
 def cast(self,root=18106001):
  f,w,e=self.source;f.route(root,1);self.assertTrue(e.last_result['accepted'],e.last_result)
  w.c.team.refresh_effects()
 def facts(self):
  f,w,e=self.target;ctx=ticks._snapshot(w,e);ctx['now']=e.clock();return incoming(w,e,ctx)
 def attack(self):
  f,w,e=self.target;origin=tuple(f.f.terrain.point)
  w.boss['physical']=(origin[0]+500,*origin[1:]);w.boss['wire']=(origin[0]+500,origin[1],10,origin[3])
  w.boss['attack_is_ranged']=True;w.rng=random.Random(1)
  seen=[];original=incoming_owner.Controller.quote_damage
  def capture(controller,*args,**kw):
   value=original(controller,*args,**kw);seen.append(value);return value
  with patch.object(incoming_owner.Controller,'quote_damage',capture):w._attack(origin)
  self.assertEqual(len(seen),1);self.assertGreater(seen[0].original_damage,0)
  return seen[0]
 def tick(self):
  f,w,e=self.target;ticks.bind(w,e);return ticks.poll(e)
 def test_actual_other_career_incoming_is_protected_and_source_state_is_untouched(self):
  self.ready();self.cast();f,w,e=self.source;before=copy.deepcopy(e.state)
  receiver=self.target[0].effect;receiver.powers[3]=(20,receiver.powers[3][1]);dingli=receiver.powers[3]
  hp=self.target[1].store.state.powers[0];self.assertTrue(self.facts()['team_liyuan_ward_active'])
  result=self.attack();self.assertEqual(result.damage_remaining,0);self.assertEqual(self.target[1].store.state.powers[0],hp)
  self.assertGreater(result.controller.attack_quote['dingli_damage'],0)
  self.assertEqual(receiver.powers[3],dingli)
  self.assertEqual(e.state,before)
 def test_liyuan_protects_raid_slot_four_and_excludes_slot_five_until_reassigned(self):
  leaves,last_in_squad,other_squad=self.two_subteams();self.cast()
  self.target=last_in_squad;self.assertTrue(self.facts()['team_liyuan_ward_active'])
  self.assertEqual(self.attack().damage_remaining,0)
  self.target=other_squad;self.assertFalse(self.facts()['team_liyuan_ward_active'])
  hp=other_squad[1].store.state.powers[0][0]
  self.assertGreater(self.attack().damage_remaining,0)
  self.assertLess(other_squad[1].store.state.powers[0][0],hp)
  self.registry.leave(leaves[1].c.team.lease)
  self.assertTrue(self.facts()['team_liyuan_ward_active'])
 def test_shouzhong_pojun_restores_dingli_across_raid_subteams(self):
  _,_,self.target=self.two_subteams(18109701);self.cast(18109501)
  f=self.target[0];x,y,z,layer=self.source[0].f.terrain.point
  f.f.terrain.point=(x+800,y,z-300,layer);f.effect.powers[3]=(20,100)
  self.advance(1);self.tick();self.assertEqual(f.effect.powers[3],(30,100))
 def test_shouzhong_pojun_uses_original_geometry_with_caster_outside(self):
  for distance,height,layer,expected in ((800,300,0,30),(801,300,0,20),(800,-300,0,30),(800,301,0,20),(100,0,1,20)):
   with self.subTest(distance=distance,height=height,layer=layer):
    self.ready(18109701);self.cast(18109501)
    source,_,_=self.source;target,_,_=self.target
    x,y,z,origin_layer=source.f.terrain.point
    source.f.terrain.point=(x-1200,y,z,origin_layer)
    target.f.terrain.point=(x+distance,y,z+height,origin_layer+layer)
    target.effect.powers[3]=(20,100)
    self.advance(1);self.tick()
    self.assertEqual(target.effect.powers[3],(expected,100))
    self.doCleanups()
 def test_liyuan_immediately_follows_original_raid_arrangement_request(self):
  _,inside,outside=self.two_subteams();self.cast()
  self.target=inside;self.assertTrue(self.facts()['team_liyuan_ward_active'])
  self.target=outside;self.assertFalse(self.facts()['team_liyuan_ward_active'])
  leader=self.source[1].c.team;actors=leader.member_actor_ids
  body=struct.pack('>i6Q6i',6,*actors,0,1,2,3,5,4)
  request=struct.pack('>IIIIQI',28+len(body),0x236b,0,123,leader.actor,0x236b)+body
  replies=leader.handle_request(0x236b,request)
  self.assertIsNotNone(replies)
  self.assertEqual([int.from_bytes(packet[4:8],'big')for packet in replies],[0x236c,0x236d])
  self.assertTrue(self.facts()['team_liyuan_ward_active'])
  self.assertEqual(self.attack().damage_remaining,0)
  self.target=inside;self.assertFalse(self.facts()['team_liyuan_ward_active'])
  self.assertGreater(self.attack().damage_remaining,0)
 def test_ward_rejects_outside_layer_map_instance_expiry_stale_and_not_ready(self):
  for mode in('outside','layer','map','instance','expiry','stale','not_ready'):
   with self.subTest(mode=mode):
    self.ready();self.cast();f,w,e=self.target;x,y,z,layer=f.f.terrain.point
    if mode=='outside':f.f.terrain.point=(x+401,y,z,layer)
    elif mode=='layer':f.f.terrain.point=(x,y,z,layer+1)
    elif mode=='map':self.source[1].c.travel.location['map_id']+=1;self.source[1].c.team.refresh_effects()
    elif mode=='instance':self.source[1].c.instances.context=dict(self.source[1].c.instances.context,id=999);self.source[1].c.team.refresh_effects()
    elif mode=='expiry':self.advance(4)
    elif mode=='stale':self.advance(1.01,publish=False)
    else:self.source[1].c.scene_ready=False;self.source[1].c.team.refresh_effects()
    self.assertFalse(self.facts()['team_liyuan_ward_active']);self.doCleanups()
 def test_cleared_source_leave_and_disconnect_revoke_ward_immediately(self):
  for mode in('clear','leave','disconnect'):
   with self.subTest(mode=mode):
    self.ready();self.cast();f,w,e=self.source
    if mode=='clear':e.state['career_semantics']['0']['statuses'].pop('liyuan_area');w.c.team.refresh_effects()
    elif mode=='leave':self.registry.leave(w.c.team.lease)
    else:w.c.team.detach()
    self.assertFalse(self.facts()['team_liyuan_ward_active']);self.doCleanups()
 def test_failed_source_store_never_publishes_ward(self):
  self.ready();f,w,e=self.source
  with patch.object(w.store,'_commit',side_effect=OSError('source Store failed')):f.route(18106001,1)
  self.assertFalse(e.last_result['accepted']);w.c.team.refresh_effects();self.assertFalse(self.facts()['team_liyuan_ward_active'])
 def test_failed_incoming_store_leaves_both_sides_unchanged(self):
  self.ready();self.cast();f,w,e=self.target;before=copy.deepcopy((w.store.state,e.state,f.effect.powers));disk=w.store.path.read_bytes()
  with patch.object(w.store,'_commit',side_effect=OSError('receiver Store failed')):
   with self.assertRaises(OSError):self.attack()
  self.assertEqual((w.store.state,e.state,f.effect.powers),before);self.assertEqual(w.store.path.read_bytes(),disk)
 def test_pojun_tick_uses_actual_recipient_pool_once_and_no_reentry_double(self):
  self.ready(18109701);self.cast(18109501);f,w,e=self.target;f.effect.powers[3]=(20,100)
  self.advance(1);self.tick();self.assertEqual(f.effect.powers[3],(30,100))
  before=copy.deepcopy(self.source[2].state);self.advance(.3);self.tick();self.assertEqual(f.effect.powers[3],(30,100))
  origin=f.f.terrain.point;f.f.terrain.point=(origin[0]+801,*origin[1:]);self.advance(.3);self.tick()
  f.f.terrain.point=origin;self.advance(.3);self.tick();self.assertEqual(f.effect.powers[3],(30,100))
  self.assertEqual(self.source[2].state,before)
  self.advance(.2);self.tick();self.assertEqual(f.effect.powers[3],(40,100))
 def test_pojun_only_charging_no_missed_tick_replay_and_no_unselected_grant(self):
  for group in(None,18109701):
   with self.subTest(group=group):
    self.ready(group);self.cast(18109501);f,w,e=self.target;f.effect.powers[3]=(0,100)
    self.advance(5);self.tick();self.assertEqual(f.effect.powers[3],(10 if group else 0,100))
    self.advance(5);self.tick();self.assertEqual(f.effect.powers[3],(10 if group else 0,100));self.doCleanups()
 def test_failed_tick_store_keeps_dingli_and_receipt_then_retry_once(self):
  self.ready(18109701);self.cast(18109501);f,w,e=self.target;f.effect.powers[3]=(20,100);self.advance(1)
  before=copy.deepcopy(e.state);disk=w.store.path.read_bytes()
  with patch.object(w.store,'_commit',side_effect=OSError('team tick Store failed')):self.tick()
  self.assertEqual(e.state,before);self.assertEqual(f.effect.powers[3],(20,100));self.assertEqual(w.store.path.read_bytes(),disk)
  self.tick();self.assertEqual(f.effect.powers[3],(30,100))
 def test_prepared_tick_rejects_source_cancelled_before_receiver_commit(self):
  self.ready(18109701);self.cast(18109501);f,w,e=self.target;f.effect.powers[3]=(20,100);self.advance(1)
  ticks.bind(w,e);proposal=ticks.prepare(e);self.assertEqual(proposal.changes[3],(30,100))
  self.source[2].state['career_semantics']['0']['statuses'].pop('shouzhong_array');self.source[1].c.team.refresh_effects()
  with self.assertRaisesRegex(ValueError,'阵源'):ticks.commit(proposal)
  self.assertEqual(f.effect.powers[3],(20,100))
 def test_early_ready_retires_teammate_restore_without_waiting_twenty_seconds(self):
  self.ready(18109701);self.cast(18109501);f,w,e=self.target;f.effect.powers[3]=(20,100)
  self.advance(1);self.tick();self.assertEqual(f.effect.powers[3],(30,100))
  self.advance(2);sf,sw,se=self.source;sf.route(18109501,2);self.assertTrue(se.last_result['accepted'],se.last_result);sw.c.team.refresh_effects()
  self.advance(1);self.tick();self.assertEqual(f.effect.powers[3],(30,100))
 def test_registry_prevents_other_thread_publishing_source(self):
  self.ready();team=self.source[1].c.team;errors=[]
  def foreign():
   try:team.refresh_effects()
   except TeamRejected as exc:errors.append(str(exc))
  worker=threading.Thread(target=foreign);worker.start();worker.join()
  self.assertEqual(len(errors),1);self.assertIn('socket线程',errors[0])
 def test_real_party_facts_project_only_current_self_and_check_connection_nonce(self):
  from native_entry_runtime import _snapshot
  from native_career_mechanic_facts import augment
  self.ready();f,w,e=self.source;team=w.c.team
  def view():
   c=_snapshot(w,dict(spell=18106001,flow=0,target=0,observe_only=True))
   return augment(w,e,c,root=18106001,flow=1,generation=e.generation+1,row=e.row(18106001))
  out=view();self.assertTrue(out['party_authorized']);self.assertTrue(out['team_roster_verified'])
  self.assertEqual(out['party_id'],team.team_id)
  for name in('team','party_members','trusted_party'):self.assertEqual([m['actor']for m in out[name]],[e.actor])
  self.registry.change_type(team.lease,2);self.assertEqual([m['actor']for m in view()['trusted_team']],[e.actor])
  nonce=w.c.session_nonce;w.c.session_nonce='foreign'
  with self.assertRaises(TeamRejected):view()
  w.c.session_nonce=nonce;self.registry.leave(team.lease);out=view()
  self.assertTrue(out['team_roster_verified']);self.assertFalse(out['party_authorized']);self.assertEqual(out['trusted_party'],[])
 def test_tianxiang_actual_spring_party_tick_heals_self_with_or_without_membership(self):
  for joined in(True,False):
   with self.subTest(joined=joined):
    self.ready(source_career=7);f,w,e=self.source
    if not joined:self.registry.leave(w.c.team.lease)
    draft=copy.deepcopy(w.store.state);maximum=draft.powers[0][1];draft.powers[0]=(maximum//2,maximum)
    w.store._commit(draft);f.effect.powers[0]=draft.powers[0]
    other_before=copy.deepcopy((self.target[1].store.state,self.target[2].state,self.target[0].effect.powers))
    self.cast(12118001);self.advance(1);w.accepted(f.skills.poll_replies())
    self.cast(12102001);before=w.store.state.powers[0][0]
    self.advance(1);ticks.bind(w,e)
    with patch.object(w.store,'_commit',wraps=w.store._commit)as writes:ticks.poll(e)
    self.assertEqual(writes.call_count,1)
    self.assertEqual(w.store.state.powers[0][0]-before,maximum*2//100)
    self.assertEqual((self.target[1].store.state,self.target[2].state,self.target[0].effect.powers),other_before)
    self.doCleanups()
 def test_shendao_actual_zhuo_qisha_keeps_base_self_crit_in_real_party(self):
  self.ready(group=19112200,source_career=8);f,w,e=self.source
  other_before=copy.deepcopy((self.target[1].store.state,self.target[2].state,self.target[0].effect.powers))
  self.cast(19290001)
  leases=[v for k,v in e.state['status'].get('career_effect_leases',{}).items()if k.endswith(':zhuo_qisha_team_crit')]
  self.assertEqual(leases,[])
  self.assertEqual((self.target[1].store.state,self.target[2].state,self.target[0].effect.powers),other_before)
 def test_real_party_heal_action_keeps_one_self_store_and_defers_other_peer(self):
  from native_entry_runtime import _snapshot
  from native_career_target_registry import bind
  import native_career_action_owner as actions
  self.ready();f,w,e=self.source
  draft=copy.deepcopy(w.store.state);hp=draft.powers[0];draft.powers[0]=(hp[1]-100,hp[1]);w.store._commit(draft);f.effect.powers[0]=draft.powers[0]
  other_before=copy.deepcopy((self.target[1].store.state,self.target[2].state))
  for index,target in enumerate(('party','team')):
   c=_snapshot(w,dict(spell=18106001,flow=0,target=0,observe_only=True));c.update(root=18106001,now=e.clock(),flow=index+1,generation=e.generation,ordinal=1,event_id='real-party-heal:'+target)
   rows=[dict(kind='heal_target',source_root=18106001,target=target,amount=10),dict(kind='heal_target',source_root=18106001,target=self.target[2].actor,amount=10)]
   p=actions.prepare_actions(w,e,rows,e.fresh_state(c['scope']),c,registry=bind(w,e,c),cooldowns=w.cooldowns)
   self.assertEqual([a['target']for a in p.applied],[e.actor]);self.assertEqual(len(p.unexecuted_deferred),1)
   actions.validate(p,cooldowns=w.cooldowns);actions.validate_store_draft(p,p.after_store_state)
   with patch.object(w.store,'_commit',wraps=w.store._commit)as writes:
    w.store._commit(copy.deepcopy(p.after_store_state));result=actions.install_after_store(p,cooldowns=w.cooldowns)
   self.assertEqual(writes.call_count,1)
   e.scope=c['scope'];f.effect.powers[0]=w.store.state.powers[0]
  self.assertEqual(w.store.state.powers[0],(hp[1]-80,hp[1]))
  self.assertEqual((self.target[1].store.state,self.target[2].state),other_before)


class TeamCoordinatorTests(unittest.TestCase):
 def test_real_coordinator_factory_polls_registered_peers_and_disconnects(self):
  from static import test_career_session_integration as session_fixture
  import native_gameplay
  fixture_case=session_fixture.CareerSessionTests();registry=Registry()
  def fresh():
   c=native_gameplay.create_handlers(session_fixture.CANDIDATE,lambda *a,**kw:None,team_registry=registry)[0]
   server,client=socket.socketpair();self.addCleanup(client.close);self.addCleanup(server.close);self.addCleanup(c.close)
   c.bind_connection(server);return c
  fixture_case.fresh=fresh;fixture_case.setUp();self.addCleanup(fixture_case.tearDown)
  first=fixture_case.session;role=first.roles.roles[0];other=fixture_case.create(2)
  fixture_case.select(first,role);second=fresh();fixture_case.login(second);fixture_case.select(second,other)
  self.assertIs(type(first.team),RaidTeam);self.assertIs(type(second.team),RaidTeam)
  tid=registry.create(first.team.lease);token=first.team.invite(second.team.actor);second.team.answer(token,True)
  packets=list(first.iter_replies());self.assertTrue(any(int.from_bytes(p[4:8],'big')==0x233b for p in packets))
  second.close();self.assertEqual(registry.room_snapshot(tid)['members'],(first.team.actor,))
  first.close();self.assertEqual(registry.online(),());self.assertIsNone(registry.room_snapshot(tid))


if __name__=='__main__':unittest.main()
