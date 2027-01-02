"""通过真实 Coordinator 路由原生天波府按钮，仅使用临时角色存档。"""
import copy,math,socket,struct,sys,unittest
from pathlib import Path
from unittest.mock import patch

CORE=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(CORE),str(CORE/'static')]
import test_all_dungeon_session_integration as fixture
from build_scene_probe import decode_scene
from native_tianbofu import battle_rows
from tianbofu_dungeon import LEAVE,STOP
from static.dungeons.test_dungeon_runtime import request as cast_request

class TianbofuSessionTests(unittest.TestCase):
    def setUp(self):
        self.base=fixture.AllDungeonSessionIntegrationTests()
        self.base.setUp();self.addCleanup(self.base.doCleanups)
        self.c=self.base.c

    def shensi_challenge(self, level):
        mid = 0x1a99
        return self.c.handle_request(mid, self.base.req(mid, struct.pack('>iiB', level, -1, 0)))

    def test_original_query_start_map_load_spawn_and_leave_both_modes(self):
        c=self.c
        origin=copy.deepcopy(c.travel.location)
        self.base.loaded(origin['map_id'])
        out=c.handle_request(0x7fe5,self.base.req(0x7fe5,struct.pack('>i',0)))
        self.assertEqual([fixture.f.op(p)for p in out],[0x7fe6])
        for mode,plane,map_id,tid in((0,750000,750000,2600001),(1,754001,754000,2680001)):
            with self.subTest(mode=mode):
                raw=self.base.req(0x7fe9,struct.pack('>iQii',0,0,1,mode))
                out=c.handle_request(0x7fe9,raw)
                self.assertEqual(fixture.f.op(out[0]),0x7fea)
                self.assertEqual(struct.unpack_from('>i',out[0],12)[0],0)
                scene=decode_scene(next(p for p in out if fixture.f.op(p)==0x3fd))
                self.assertEqual(scene['map_id'],map_id)
                self.assertEqual(c.instances.context['plane_id'],plane)
                loaded=self.base.loaded(map_id)
                self.assertTrue(c.dungeon.active());self.assertEqual(c.dungeon.rows,battle_rows(c.instances.context))
                self.assertIn(0x138b,[fixture.f.op(p)for p in loaded])
                p=c.dungeon.rows[0]['position'];self.base.sample(p['x']+100,p['y'],map_id)
                c.dungeon.poll_replies();spawned=c.dungeon.poll_replies()
                self.assertIsNotNone(c.dungeon.boss)
                self.assertEqual(c.dungeon.boss['row']['template_id'],tid)
                self.assertEqual(sum(fixture.f.op(p)==0x58d for p in spawned),(12,1)[mode])
                self.assertEqual(len(c.dungeon.dungeon_units),(12,1)[mode])
                challenge=copy.deepcopy(c.instances.context['location'])
                leave=self.base.req(0x7fec,struct.pack('>i',0))
                out=c.handle_request(0x7fec,leave)
                cues=[struct.unpack_from('>3i',p,12)[2]for p in out if fixture.f.op(p)==0x138d]
                self.assertTrue(set(LEAVE[mode])<=set(cues))
                self.assertFalse(set(STOP[mode])&set(cues))
                scene=decode_scene(next(p for p in out if fixture.f.op(p)==0x3fd))
                self.assertEqual((scene['map_id'],scene['instance']),(10010,0))
                self.assertEqual((scene['x'],scene['y'],scene['z'],scene['layer']),
                                 (challenge['x'],challenge['y'],challenge['z'],challenge['layer']))
                self.base.loaded(10010)
                self.assertIsNone(c.instances.context);self.assertIsNone(c.dungeon.boss)
                self.assertEqual(c.travel.location,dict(challenge,map_id=10010))

    def test_liyuan_and_wudu_cast_phases_after_timeout_then_return(self):
        (self.base.f.root/'offline_world_mob_rules.json').write_text((CORE/'offline_world_mob_rules.json').read_text('utf8'),encoding='utf8')
        for career,spell in((0,18101001),(5,17100001)):
            with self.subTest(career=career):
                c=self.c;role=dict(self.base.role,career=career)
                c.activate(role,self.base.f.uid)
                origin=copy.deepcopy(c.travel.location)
                self.base.loaded(origin['map_id'])
                clock=[100.];entry=c.active[0].entry_skills
                entry.clock=c.dungeon.clock=lambda:clock[0]
                def cast(flow,where=None):
                    where=origin if where is None else where
                    self.base.sample(where['x'],where['y'],where['map_id'])
                    out=c.handle_request(0x172,cast_request(spell,flow,actor=role['actor_id']))
                    self.assertTrue(entry.last_result['accepted'],entry.last_result)
                    self.assertIsNotNone(entry.pending)
                    clock[0]=entry.pending['next_at']+.01
                    self.base.sample(where['x'],where['y'],where['map_id'])
                    out+=c.accepted_combat(c.active[0].poll_replies())
                    self.assertTrue(any(fixture.f.op(p)==0x15f for p in out))
                    return entry.scope
                old_scope=cast(11)
                c.handle_request(0x7fe9,self.base.req(0x7fe9,struct.pack('>iQii',0,0,1,0)))
                self.base.loaded(750000)
                p=c.dungeon.rows[0]['position'];self.base.sample(p['x'],p['y'],750000)
                c.dungeon.poll_replies();c.dungeon.poll_replies()
                clock[0]=c.dungeon.reference_run_started+61.01;c.dungeon.poll_replies()
                self.assertEqual(c.dungeon.context['phase'],'complete')
                c.handle_request(0x7fec,self.base.req(0x7fec,struct.pack('>i',0)))
                landing=copy.deepcopy(c.travel.location)
                self.base.loaded(10010)
                self.assertIsNone(entry.pending);self.assertFalse(c.dungeon.casts)
                new_scope=cast(12,landing)
                self.assertNotEqual(old_scope,new_scope)
                self.assertEqual(new_scope[1],10010);self.assertEqual(new_scope[3],0)

    def test_real_basic_attack_hits_multiple_simultaneous_targets(self):
        c=self.c;clock=[100.];entry=c.active[0].entry_skills
        entry.clock=c.dungeon.clock=lambda:clock[0]
        self.base.loaded(c.travel.location['map_id'])
        c.handle_request(0x7fe9,self.base.req(0x7fe9,struct.pack('>iQii',0,0,1,0)))
        self.base.loaded(750000);self.base.sample(240500,106888,750000)
        c.dungeon.poll_replies();c.dungeon.poll_replies()
        nodes=list(c.dungeon.dungeon_units.values());before={n['actor']:n['hp'][0]for n in nodes}
        c.handle_request(0x172,cast_request(17100001,21,nodes[0]['actor'],actor=c.role['actor_id']))
        self.assertTrue(entry.last_result['accepted'],entry.last_result)
        clock[0]=entry.pending['next_at']+.01;self.base.sample(240500,106888,750000)
        packets=c.accepted_combat(c.active[0].poll_replies())
        self.assertTrue(any(fixture.f.op(p)==0x15f for p in packets))
        damaged=[n['actor']for n in nodes if n['hp'][0]<before[n['actor']]]
        self.assertGreaterEqual(len(damaged),2)

    def test_shensi_enter_level_uses_season_two_level_one_and_native_leave(self):
        c=self.c;origin=copy.deepcopy(c.travel.location)
        self.base.loaded(origin['map_id'])
        actor=c.role['actor_id']
        before=copy.deepcopy(c.active[2].store.state.travel)
        for mid,body in ((0x1a91,bytes.fromhex('068cac40')),
                         (0x1a9f,struct.pack('>iQiQi',2,actor,1,actor,2))):
            packets=c.handle_request(mid,self.base.req(mid,body)) or []
            self.assertNotIn(0x3fd,[fixture.f.op(packet) for packet in packets])
        self.assertEqual(c.active[2].store.state.travel,before)
        self.assertIsNone(c.instances.context)
        packets=self.shensi_challenge(2)
        self.assertEqual(fixture.f.op(packets[0]),0x1a9a)
        self.assertEqual(struct.unpack_from('>i',packets[0],12)[0],-1)
        self.assertIsNone(c.instances.context)
        packets=self.shensi_challenge(1)
        self.assertEqual(fixture.f.op(packets[0]),0x1a9a)
        self.assertEqual(struct.unpack_from('>i',packets[0],12)[0],0,self.base.events[-3:])
        scene=decode_scene(next(p for p in packets if fixture.f.op(p)==0x3fd))
        self.assertEqual(scene['map_id'],761000)
        self.assertEqual(c.instances.context['plane_id'],761000)
        self.assertEqual(c.instances.context['shensi'],dict(season=2,level=1,script_id=17610))
        self.assertAlmostEqual(c.instances.context['location']['direction'],math.pi)
        self.assertNotIn('tianbofu_expedition',c.instances.context)
        self.base.loaded(761000)
        self.assertEqual(c.instances.context['phase'],'active')
        self.assertTrue(c.dungeon.active())
        self.assertEqual(len(c.dungeon.rows),30)
        self.assertEqual((c.dungeon.rows[0]['template_id'],c.dungeon.rows[0]['position']['x'],
                          c.dungeon.rows[0]['position']['y']),(26900101,202619,139196))
        self.base.sample(c.dungeon.rows[0]['position']['x'],c.dungeon.rows[0]['position']['y'],761000)
        c.dungeon.poll_replies()
        spawned=c.dungeon.poll_replies()
        self.assertEqual(len(c.dungeon.dungeon_units),30)
        self.assertEqual(sum(fixture.f.op(packet)==0x58d for packet in spawned),30)
        from gm_online_level import xp_thresholds
        store=c.active[2].store
        original_level=c.role['level']
        proposed=copy.deepcopy(store.state)
        proposed.actor_experience=dict(level=original_level,
            current=max(0,xp_thresholds()[(c.role['career'],original_level)]-1000),extra=0,extra_ratio=0)
        store._commit(proposed)
        proposed=copy.deepcopy(store.state)
        import random
        from native_dungeon_units import prepare_death
        for node in c.dungeon.dungeon_units.values():
            prepare_death(c.dungeon,proposed,node,random.Random(0))
        rewards=c.dungeon._commit(proposed)
        self.assertIn(0xD35,[fixture.f.op(packet)for packet in rewards])
        self.assertIn(0x6CD,[fixture.f.op(packet)for packet in rewards])
        pending=c.active[2].store.state.travel['dungeons']['pending']
        self.assertEqual(len(pending),1)
        self.assertEqual(next(iter(pending.values()))['items'],
                         [dict(template=3341003,count=1,bound=True)])
        c.dungeon._reward_poll()
        self.assertTrue(any(item.template_id==3341003 for item in c.active[2].store.state.items))
        self.assertFalse(c.active[2].store.state.travel['dungeons']['pending'])
        self.assertEqual(c.active[2].store.state.travel['shensi_progress'],dict(season=2,cleared=1,experience_history={}))
        self.assertEqual(c.role['level'],original_level)
        self.assertEqual(store.state.actor_experience['level'],c.role['level'])
        self.assertEqual(store.state.actor_experience['current'],xp_thresholds()[(c.role['career'],original_level)]-1)
        self.assertEqual(store.state.travel['shensi_progress']['experience_history'],{})
        reopened=type(store)(store.path,store.actor,store.policies)
        self.assertEqual(reopened.state.travel['shensi_progress'],store.state.travel['shensi_progress'])
        self.assertEqual(reopened.state.actor_experience,store.state.actor_experience)
        self.assertEqual(c.instances.context['phase'],'complete')
        self.assertEqual(store.state.wallets['expedition_money'],407)
        self.assertEqual(struct.unpack_from('>Q',c.active[2].money(),20+34*8)[0],407)
        current=copy.deepcopy(c.instances.context)
        affix=c.handle_request(0x1aa2,self.base.req(0x1aa2,struct.pack('>i',1))) or []
        self.assertNotIn(0x3fd,[fixture.f.op(packet)for packet in affix])
        self.assertEqual(c.instances.context,current)
        packets=c.handle_request(0x1aa7,self.base.req(0x1aa7,b'\0'))
        self.assertIn(0x1aa8,[fixture.f.op(packet)for packet in packets])
        scene=decode_scene(next(p for p in packets if fixture.f.op(p)==0x3fd))
        self.assertEqual((scene['map_id'],scene['instance']),(origin['map_id'],0))
        self.base.loaded(origin['map_id'])
        self.assertIsNone(c.instances.context)
        self.assertEqual(c.travel.location,origin)
        packets=self.shensi_challenge(2)
        self.assertEqual(fixture.f.op(packets[0]),0x1a9a)
        self.assertEqual(struct.unpack_from('>i',packets[0],12)[0],0)
        self.assertEqual(c.instances.context['shensi']['level'],2)

    def test_shensi_basic_attack_uses_authored_think_interval_and_skill_cooldown(self):
        c=self.c;origin=c.travel.location;self.base.loaded(origin['map_id'])
        self.shensi_challenge(1);self.base.loaded(761000)
        runtime=c.dungeon;row=runtime.rows[0];node=runtime._npc_data()['nodes']['62105']
        attacker=dict(row=row,next_attack=0,skill_ready={},skill_index=0)
        runtime._finish_direct_boss_attack(attacker,100,0,None,node,0,1)
        self.assertAlmostEqual(attacker['next_attack'],101.5)
        self.assertAlmostEqual(attacker['skill_ready'][62105],101.5)

    def test_shensi_pending_client_input_yields_one_due_npc_attack(self):
        from native_local_server import FrameReader, wire

        c=self.c;base=self.base
        c.activate(dict(base.role,career=0),base.f.uid)
        base.loaded(c.travel.location['map_id'])
        actor=c.role['actor_id']
        self.shensi_challenge(1)
        base.loaded(761000)
        runtime=c.dungeon;entry=c.active[0].entry_skills;clock=[100.]
        runtime.clock=entry.clock=base.terrain.clock=lambda:clock[0]
        pos=runtime.rows[0]['position'];x,y=pos['x'],pos['y']
        base.sample(x,y,761000)
        runtime.poll_replies();runtime.poll_replies()
        npc=runtime.boss
        for key in ('physical','wire'):
            npc[key]=(x+250,y,*npc[key][2:])
        npc['step']=None
        clock[0]=npc['next_attack']+.01
        base.sample(x,y,761000)
        due_at=npc['next_attack'];hp=runtime.store.state.powers[0]
        cursor=list(runtime.dungeon_units).index(npc['actor'])
        runtime.tianbofu_ai_cursor=cursor
        request=cast_request(18108001,41,npc['actor'],actor=actor)
        client,server=socket.socketpair()
        self.addCleanup(setattr,c,'connection',None)
        with client,server:
            server.settimeout(1)
            c.connection=server
            client.sendall(wire(request))
            runtime.poll_replies()
            self.assertEqual(npc['next_attack'],due_at)
            self.assertEqual(runtime.store.state.powers[0],hp)
            self.assertEqual(runtime.tianbofu_ai_cursor,cursor)
            runtime.poll_replies()
            self.assertGreater(npc['next_attack'],clock[0])
            self.assertLess(runtime.store.state.powers[0][0],hp[0])
            [queued]=FrameReader().feed(server.recv(65536))
            self.assertEqual(queued,request)
            c.handle_request(0x172,queued)
            self.assertTrue(entry.last_result['accepted'],entry.last_result)
            self.assertIsNotNone(entry.pending)
            due_at=npc['next_attack']
            clock[0]=max(entry.pending['next_at']+.001,due_at)
            base.sample(x,y,761000)
            runtime.tianbofu_ai_cursor=cursor
            hp=runtime.store.state.powers[0]
            runtime.poll_replies()
            self.assertEqual(npc['next_attack'],due_at)
            self.assertEqual(runtime.store.state.powers[0],hp)
            self.assertEqual(runtime.tianbofu_ai_cursor,cursor)
            runtime.rng.seed(31)
            attacks=runtime.poll_replies()
            self.assertGreater(npc['next_attack'],clock[0])
            self.assertIn(0x15f,[fixture.f.op(packet) for packet in attacks])

    def test_shensi_due_skill_damage_is_delivered_before_achievement_sync(self):
        from static.combat.test_basic_attack_real_routes import positive_feedback

        c = self.c
        c.activate(dict(self.base.role, career=0), self.base.f.uid)
        self.base.loaded(c.travel.location['map_id'])
        self.shensi_challenge(1)
        self.base.loaded(761000)
        runtime = c.dungeon
        skills = c.active[0]
        entry = skills.entry_skills
        clock = [runtime.clock()]
        runtime.clock = skills.clock = entry.clock = self.base.terrain.clock = lambda: clock[0]
        position = runtime.rows[0]['position']
        x, y = position['x'], position['y']
        self.base.sample(x, y, 761000)
        runtime.poll_replies()
        runtime.poll_replies()
        c.shadow.initialize(runtime._sample()[1])
        target = next(iter(runtime.dungeon_units.values()))
        before = target['hp'][0]
        c.handle_request(0x172, cast_request(18101001, 53, target['actor'], actor=c.role['actor_id']))
        self.assertTrue(entry.last_result['accepted'], entry.last_result)
        clock[0] = entry.pending['next_at'] + .01
        self.base.sample(x, y, 761000)

        with patch.object(c.achievements, 'sync', wraps=c.achievements.sync) as sync:
            replies = c.iter_replies()
            for packet in replies:
                if fixture.f.op(packet) != 0x15f or int.from_bytes(packet[12:16], 'big') != 18101101:
                    continue
                hits = {hit['actor']: hit for _, hit in positive_feedback([packet])}
                if target['actor'] in hits:
                    break
            else:
                self.fail('道法天地应在本轮送出实际伤害')
            sync.assert_not_called()
            self.assertEqual(hits[target['actor']]['amount'], before - target['hp'][0])
            self.assertEqual(hits[target['actor']]['hp'], target['hp'][0])
            list(replies)
            sync.assert_called_once_with()

    def test_shensi_npc_death_revives_at_checkpoint_after_five_seconds(self):
        c = self.c
        self.base.loaded(c.travel.location['map_id'])
        actor = c.role['actor_id']
        self.shensi_challenge(1)
        runtime = c.dungeon
        clock = [runtime.clock()]
        runtime.clock = c.active[0].entry_skills.clock = self.base.terrain.clock = lambda: clock[0]
        self.base.loaded(761000)
        x, y = runtime.context['location']['x'], runtime.context['location']['y']
        self.base.sample(x, y, 761000)
        runtime.poll_replies()
        runtime.poll_replies()
        defeated, attacker = list(runtime.dungeon_units.values())[:2]
        store = runtime.store
        draft = copy.deepcopy(store.state)
        context = draft.travel['instance']
        context['dead'].append(defeated['actor'])
        context['hp'][str(defeated['actor'])][0] = 0
        defeated['hp'] = (0, defeated['hp'][1])
        context['hp'][str(attacker['actor'])][0] -= 1
        attacker['hp'] = tuple(context['hp'][str(attacker['actor'])])
        draft.powers[0] = (1, draft.powers[0][1])
        draft.powers[1] = (0, draft.powers[1][1])
        runtime._commit(draft)
        for node in runtime.dungeon_units.values():
            node['next_attack'] = math.inf
        attacker['next_attack'] = 0
        ax, ay = attacker['physical'][:2]
        self.base.sample(ax + 100, ay, 761000)
        runtime.rng.seed(31)

        packets = c.poll_replies()
        self.assertIn(0x533, [fixture.f.op(packet) for packet in packets])
        self.assertEqual(store.state.powers[0][0], 0)
        self.assertEqual(runtime.dead_at, clock[0] + 5)
        clock[0] += 4.99
        self.assertNotIn(0x53d, [fixture.f.op(packet) for packet in c.poll_replies()])
        self.assertEqual(store.state.powers[0][0], 0)

        c.movement.sampled = True
        clock[0] += .02
        packets = c.poll_replies()
        ops = [fixture.f.op(packet) for packet in packets]
        self.assertEqual(ops.count(0x53d), 1, ops)
        self.assertNotIn(0x58d, ops)
        offset = ops.index(0x53d)
        self.assertEqual(ops[offset - 1], 0xda3)
        hp, mp = (store.state.powers[index][1] for index in (0, 1))
        self.assertEqual(struct.unpack_from('>Q5iB', packets[offset], 12),
                         (actor, hp, mp, x, y, 1000, 0))
        self.assertEqual((store.state.powers[0], store.state.powers[1]), ((hp, hp), (mp, mp)))
        self.assertEqual(runtime.context, context)
        self.assertEqual(attacker['hp'], tuple(context['hp'][str(attacker['actor'])]))
        self.assertIsNone(runtime.dead_at)
        self.assertFalse(c.movement.sampled)
        self.assertNotIn(0x53d, [fixture.f.op(packet) for packet in c.poll_replies()])
        self.base.sample(ax + 100, ay, 761000)
        c.handle_request(0x172, cast_request(17100001, 31, attacker['actor'], actor=actor))
        self.assertTrue(c.active[0].entry_skills.last_result['accepted'])

    def test_shensi_disconnect_while_dead_returns_to_origin_with_full_powers(self):
        from native_dungeon_portal import Portal

        c = self.c
        origin = copy.deepcopy(c.travel.location)
        self.base.loaded(origin['map_id'])
        self.shensi_challenge(1)
        self.base.loaded(761000)
        store = c.dungeon.store
        draft = copy.deepcopy(store.state)
        for index in (0, 1):
            draft.powers[index] = (0, draft.powers[index][1])
        store._commit(draft)
        c.close()

        with patch('native_dungeon_portal.Portal', side_effect=lambda *a, **kw: Portal(*a, **kw, start_http=False)):
            resumed = self.base.f.fresh()
            self.addCleanup(resumed.close)
            self.base.f.login(resumed)
            packets = self.base.f.select(resumed, self.base.role)
        scene = decode_scene(next(packet for packet in packets if fixture.f.op(packet) == 0x3fd))
        self.assertEqual((scene['map_id'], scene['instance']), (origin['map_id'], 0))
        restored = resumed.dungeon.store.state
        self.assertIsNone(restored.travel['instance'])
        self.assertEqual(restored.travel['location'], origin)
        for index in (0, 1):
            self.assertEqual(restored.powers[index], (draft.powers[index][1],) * 2)
            self.assertEqual(resumed.dungeon.effect.powers[index], restored.powers[index])

    def test_shensi_first_clear_delivers_original_reward_once(self):
        from types import SimpleNamespace
        from native_dungeon_runtime import actor_id
        from native_shensi import battle_rows,prepare_victory
        from shensi_state import initial
        import random
        c=self.c;store=c.active[2].store
        level=battle_rows(2,3)
        instance=778899
        context=dict(id=instance,map_id=761000,dead=[actor_id(instance,row['boss_id']) for row in level],
                     phase='active',shensi=dict(season=2,level=3,script_id=17610))
        proposed=copy.deepcopy(store.state)
        proposed.travel['instance']=context
        proposed.travel['shensi_progress']=dict(initial(),cleared=2)
        runtime=SimpleNamespace(rows=level,store=store,c=c)
        prepare_victory(runtime,proposed,random.Random(0))
        from native_shensi import level_row
        repeat_money=int(level_row(2,3)['nRewardMoneyNum'])
        self.assertEqual(proposed.wallets['expedition_money'],repeat_money+7445)
        self.assertEqual(proposed.actor_experience,
                         dict(level=c.role['level'],current=2000,extra=0,extra_ratio=0))
        pending=proposed.travel['dungeons']['pending']
        self.assertEqual(len(pending),1)
        self.assertEqual(next(iter(pending.values()))['items'],[dict(template=3332169,count=10,bound=True)])

        replay=copy.deepcopy(store.state);context=copy.deepcopy(context);context['id']=instance+1;context['phase']='active'
        context['dead']=[actor_id(context['id'],row['boss_id']) for row in level]
        replay.travel['instance']=context
        replay.travel['shensi_progress']=dict(initial(),cleared=3)
        prepare_victory(runtime,replay,random.Random(0))
        self.assertNotIn('dungeons',replay.travel)
        self.assertEqual(replay.wallets['expedition_money'],repeat_money)
        self.assertEqual(replay.actor_experience['current'],2000)

        level_one=battle_rows(2,1);replay_id=instance+2
        replay_context=dict(id=replay_id,map_id=761000,
            dead=[actor_id(replay_id,row['boss_id'])for row in level_one],phase='active',
            shensi=dict(season=2,level=1,script_id=17610))
        repeated=copy.deepcopy(store.state)
        repeated.travel['instance']=replay_context
        repeated.travel['shensi_progress']=dict(initial(),cleared=1)
        runtime.rows=level_one
        prepare_victory(runtime,repeated,random.Random(0))
        repeated_items=next(iter(repeated.travel['dungeons']['pending'].values()))['items']
        self.assertEqual(repeated_items,[dict(template=3341003,count=1,bound=True)])

    def test_zhenwu_guixuan_keeps_all_twelve_targets_and_each_original_phase_once(self):
        from static.combat.test_basic_attack_real_routes import decode_visual
        c=self.c;c.activate(dict(self.base.role,career=0),self.base.f.uid)
        clock=[100.];entry=c.active[0].entry_skills
        entry.clock=c.dungeon.clock=lambda:clock[0]
        self.base.terrain.clock=lambda:clock[0]
        self.base.loaded(c.travel.location['map_id'])
        c.handle_request(0x7fe9,self.base.req(0x7fe9,struct.pack('>iQii',0,0,1,0)))
        self.base.loaded(750000);self.base.sample(240500,106888,750000)
        c.dungeon.poll_replies();c.dungeon.poll_replies()
        c.shadow.initialize([240500,106888,500,0])
        nodes=list(c.dungeon.dungeon_units.values());self.assertEqual(len(nodes),12)
        for node in nodes:
            node.update(physical=(240600,106888,1000,0),wire=(240600,106888,500,0),step=None)
        original_hp={n['actor']:n['hp'][0]for n in nodes};profile=copy.deepcopy(c.profile)
        c.handle_request(0x172,cast_request(18112101,25,nodes[0]['actor'],actor=c.role['actor_id']))
        self.assertTrue(entry.last_result['accepted'],entry.last_result)
        damaging_phases=0
        for _ in range(10):
            if entry.pending is None:break
            clock[0]=entry.pending['next_at']+.01;self.base.sample(240500,106888,750000)
            before={n['actor']:n['hp'][0]for n in nodes}
            offset=len(self.base.messages)
            due=c.active[0].poll_replies();packets=c.accepted_combat(due)
            after={n['actor']:n['hp'][0]for n in nodes}
            changed={a:before[a]-hp for a,hp in after.items()if hp<before[a]}
            if changed:
                damaging_phases+=1
                self.assertEqual(len(changed),12)
                [numbers]=[m['payload']for m in self.base.messages[offset:]if m['type']=='npc_damage_numbers']
                self.assertEqual({int(h['target']):h['amount']for h in numbers['hits']},changed)
                [visual]=[decode_visual(p)for p in packets if fixture.f.op(p)==0x15f
                          and int.from_bytes(p[12:16],'big')==18112201]
                self.assertEqual(numbers.get('when_native_record_missing',False),damaging_phases==1)
                self.assertEqual(visual['routine'],0x101 if damaging_phases==1 else 0)
                self.assertEqual(len(visual['hits']),12 if damaging_phases==1 else 0)
                hp_sync={int.from_bytes(p[12:20],'big'):int.from_bytes(p[28:32],'big')for p in packets
                         if fixture.f.op(p)==0xda3 and p[22]==26 and int.from_bytes(p[23:27],'big')&1}
                self.assertEqual({a:hp_sync[a]for a in after},after)
            offset=len(self.base.messages)
            c.accepted_combat(due)
            self.assertEqual({n['actor']:n['hp'][0]for n in nodes},after)
            self.assertFalse([m for m in self.base.messages[offset:]if m['type']=='npc_damage_numbers'])
        self.assertIsNone(entry.pending)
        self.assertEqual(damaging_phases,4)
        self.assertTrue(all(n['hp'][0]<original_hp[n['actor']]for n in nodes))
        self.assertTrue(all(n['visible']for n in nodes));self.assertEqual(c.profile,profile)

    def _qisha_guixuan_scene(self):
        from native_knack_effects import expand_groups
        from native_career_enhancements import enhance_profile
        from native_shenbing_entry import profile_decorators
        c=self.c;c.activate(dict(self.base.role,career=0),self.base.f.uid)
        profile=copy.deepcopy(c.profile)
        profile.pop('_shenbing_entry',None)
        profile.update(_knack_deco_groups=[18112200],deco_ids=expand_groups([18112200]))
        c.sync_shenbing_profile(enhance_profile(profile_decorators(profile,c.active[2].store.state.shenbing)))
        clock=[100.];entry=c.active[0].entry_skills
        entry.clock=c.dungeon.clock=lambda:clock[0]
        self.base.terrain.clock=lambda:clock[0]
        self.base.loaded(c.travel.location['map_id'])
        c.handle_request(0x7fe9,self.base.req(0x7fe9,struct.pack('>iQii',0,0,1,0)))
        self.base.loaded(750000);self.base.sample(240500,106888,750000)
        c.dungeon.poll_replies();c.dungeon.poll_replies()
        c.shadow.initialize([240500,106888,500,0])
        nodes=list(c.dungeon.dungeon_units.values());self.assertEqual(len(nodes),12)
        for node in nodes:node.update(physical=(240600,106888,1000,0),wire=(240600,106888,500,0),step=None)
        return c,entry,clock,nodes

    def test_qisha_twelve_targets_share_one_area_and_settle_once(self):
        from native_career_image_damage import quote_player
        import native_career_area_owner as area
        c,entry,clock,nodes=self._qisha_guixuan_scene()
        before=[n['hp'][0]for n in nodes]
        c.handle_request(0x172,cast_request(18112101,26,nodes[0]['actor'],actor=c.role['actor_id']))
        ground_during_quote=[]
        def quote_with_ground_check(*args,**kwargs):
            if args[2]==18112201:
                ground_during_quote.append(sum(message['type']=='npc_height_query' and bool(message['payload'].get('gather_group'))
                                               for message in self.base.messages))
            return quote_player(*args,**kwargs)
        with (patch.object(area,'select_targets',wraps=area.select_targets)as selects,
              patch('native_career_image_damage.quote_player',side_effect=quote_with_ground_check)):
            for _ in range(4):
                clock[0]=entry.pending['next_at']+.01;self.base.sample(240500,106888,750000)
                due=c.active[0].poll_replies();c.accepted_combat(due)
                if any(n['hp'][0]<hp for n,hp in zip(nodes,before)):break
            self.assertLess(selects.call_count,12)
        self.assertTrue(all(n['hp'][0]<hp for n,hp in zip(nodes,before)))
        events=[kw for args,kw in self.base.events if args[0]=='career_target_motion_committed']
        self.assertEqual(len(events),1);self.assertFalse(events[0]['cancelled'],events)
        self.assertEqual(len(events[0]['handled']),12)
        ground=[message['payload'] for message in self.base.messages if message['type']=='npc_height_query'
                and message['payload'].get('gather_group')]
        self.assertEqual(len(ground),12)
        self.assertEqual(ground_during_quote[0],12)
        self.assertEqual(len({job['gather_group'] for job in ground}),1)
        self.assertEqual(len({(job['points'][-1]['x'],job['points'][-1]['y'],job['seed_z']) for job in ground}),1)
        saved=copy.deepcopy((entry.state,c.dungeon.store.state,[n['hp']for n in nodes],c.dungeon.rng.getstate()))
        c.accepted_combat(due)
        self.assertEqual((entry.state,c.dungeon.store.state,[n['hp']for n in nodes],c.dungeon.rng.getstate()),saved)

        # 第二段剑墙向前移动，给它放入一组仍在命中范围内的小怪。
        for node in nodes:node.update(physical=(241100,106888,1000,0),wire=(241100,106888,500,0),step=None)
        with patch('native_career_image_damage.quote_player',side_effect=quote_with_ground_check):
            clock[0]=entry.pending['next_at']+.01;self.base.sample(240500,106888,750000)
            c.accepted_combat(c.active[0].poll_replies())
        self.assertEqual(ground_during_quote[-1],24)
        self.assertTrue(all(n['hp'][0]<hp[0]for n,hp in zip(nodes,saved[2])))
        groups={m['payload']['gather_group'] for m in self.base.messages
                if m['type']=='npc_height_query' and m['payload'].get('gather_group')}
        self.assertEqual(len(groups),2)

    def _qisha_delayed_ground(self,outcome):
        from native_career_target_motion_bridge import ATTR
        from native_purchase_store import copy_store_draft
        c,entry,clock,nodes=self._qisha_guixuan_scene()
        owner=c.dungeon;terrain=self.base.terrain;queries={};send=terrain.sender
        target=nodes[-1];actor=target['actor'];full_hp=target['hp']

        def set_hp(hp):
            draft=copy_store_draft(owner.store.state)
            target['hp']=hp;draft.travel['instance']['hp'][str(actor)]=list(hp)
            owner._commit(draft)

        def defer(message):
            if message['type']=='npc_height_query' and message['payload'].get('gather_group'):
                q=message['payload'];queries[q['request_id']]=q
            else:send(message)

        def answer(ticket):
            q=queries[ticket]
            return terrain.receive(dict(q,kind='npc_height_result',
                points=[dict(point,ok=True,wire_z=500,physical_z=1000,z_factor=2) for point in q['points']]))

        def move_target():
            for key in ('physical','wire'):
                x,y,z,layer=target[key];target[key]=(x+20,y,z,layer)

        terrain.bind(defer)
        self.base.sample(240500,106888,750000)
        if outcome in ('killed','healed'):set_hp((1,full_hp[1]))
        c.handle_request(0x172,cast_request(18112101,27,nodes[0]['actor'],actor=c.role['actor_id']))
        self.assertTrue(entry.last_result['accepted'],entry.last_result)
        for _ in range(5):
            clock[0]=entry.pending['next_at']+.01;self.base.sample(240500,106888,750000)
            c.accepted_combat(c.active[0].poll_replies())
            bridge=getattr(entry,ATTR,{}).get(id(owner))
            if bridge is not None and bridge.rows:break
        else:self.fail('归玄没有进入聚怪等待')
        pending,=(row['pending'] for row in bridge.rows.values())
        delayed,=(req.ticket for req in pending.job.requests if req.target.actor==actor)
        self.assertEqual(len(queries),12)
        for ticket in set(queries)-{delayed}:self.assertTrue(answer(ticket))
        if outcome=='healed':set_hp(full_hp)
        if outcome=='movement_while_waiting':move_target()
        if outcome=='movement_after_reply':self.assertTrue(answer(delayed))
        before={n['actor']:n['hp'][0]for n in nodes}
        clock[0]+=.25;self.base.sample(240500,106888,750000)
        due=c.active[0].poll_replies()
        if outcome=='movement_after_reply':move_target()
        out=c.accepted_combat(due)
        if outcome=='timeout':
            self.assertEqual(out,[])
            clock[0]=pending.job.deadline+.005;self.base.sample(240500,106888,750000)
            due=c.active[0].poll_replies();out=c.accepted_combat(due)
        elif outcome=='healed':
            self.assertTrue(due);self.assertEqual(out,[]);self.assertTrue(answer(delayed))
            clock[0]+=.1;self.base.sample(240500,106888,750000)
            due=c.active[0].poll_replies();out=c.accepted_combat(due)
        after={n['actor']:n['hp'][0]for n in nodes}
        self.assertTrue(all(after[a]<hp for a,hp in before.items()))
        movers={int.from_bytes(packet[12:20],'big')for packet in out if fixture.f.op(packet)==7 and packet[30]==4}
        self.assertEqual(movers,set(before) if outcome=='healed' else set(before)-{actor})
        [numbers]=[m['payload']for m in self.base.messages if m['type']=='npc_damage_numbers']
        self.assertEqual({int(h['target']):h['amount']for h in numbers['hits']},
            {a:hp-after[a]for a,hp in before.items()})
        if outcome in ('movement_while_waiting','movement_after_reply'):
            [committed]=[kw for args,kw in self.base.events if args[0]=='career_target_motion_committed']
            self.assertEqual(committed['skipped'],[dict(actor=actor,reason='target_moved_since_ground_query')])
        self.assertFalse(answer(delayed));self.assertEqual(c.accepted_combat(due),[])

    def test_qisha_killed_target_does_not_hold_other_ground_paths(self):
        self._qisha_delayed_ground('killed')

    def test_qisha_one_ground_timeout_preserves_other_paths(self):
        self._qisha_delayed_ground('timeout')

    def test_qisha_requote_waits_again_if_target_survives(self):
        self._qisha_delayed_ground('healed')

    def test_qisha_target_moves_while_waiting_without_cancelling_other_paths(self):
        self._qisha_delayed_ground('movement_while_waiting')

    def test_qisha_target_moves_after_ground_response_without_cancelling_other_paths(self):
        self._qisha_delayed_ground('movement_after_reply')

    def test_dead_exit_recovers_before_return_and_can_cast(self):
        (self.base.f.root/'offline_world_mob_rules.json').write_text((CORE/'offline_world_mob_rules.json').read_text('utf8'),encoding='utf8')
        c=self.c;c.activate(dict(self.base.role,actor_id=self.base.role['actor_id']+100),self.base.f.uid)
        self.base.role=c.role
        clock=[100.]
        c.active[0].entry_skills.clock=c.dungeon.clock=self.base.terrain.clock=lambda:clock[0]
        origin=copy.deepcopy(c.travel.location);self.base.loaded(origin['map_id'])
        c.handle_request(0x7fe9,self.base.req(0x7fe9,struct.pack('>iQii',0,0,1,0)))
        self.base.loaded(750000);self.base.sample(240500,106888,750000)
        c.dungeon.poll_replies();c.dungeon.poll_replies()
        store=c.active[2].store;proposed=copy.deepcopy(store.state)
        proposed.powers[0]=(0,proposed.powers[0][1]);store._commit(proposed)
        c.dungeon.poll_replies()
        out=c.handle_request(0x7fec,self.base.req(0x7fec,struct.pack('>i',0)))
        self.assertIn(0x53d,[fixture.f.op(p)for p in out])
        self.assertNotIn(0x58d,[fixture.f.op(p)for p in out])
        self.assertEqual(store.state.powers[0][0],store.state.powers[0][1])
        landing=copy.deepcopy(c.travel.location)
        self.assertEqual(landing['map_id'],10010)
        self.base.loaded(10010);self.base.sample(landing['x'],landing['y'],10010)
        c.handle_request(0x172,cast_request(17100001,31,actor=c.role['actor_id']))
        self.assertTrue(c.active[0].entry_skills.last_result['accepted'],c.active[0].entry_skills.last_result)

if __name__=='__main__':unittest.main()
