"""原生请求、真实切图事务、战斗与临时存档回归。"""
import copy,json,random,struct,sys,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch

CORE=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(CORE),str(CORE/'static')]
from native_instances import Instances
from native_travel import Travel
from native_tianbofu import Tianbofu,resources,battle_rows
from native_purchase_store import PurchaseStore,ItemPolicy,MAX_MONEY,VERSION as STORE_VERSION
from native_items import NormalItem
from tianbofu_dungeon import TianbofuDungeon,EVENTS,START,WIN,STOP
from tianbofu_state import ensure,progress,validate
from test_native_shenbing import TestMall,ACTOR,ROLE,POLICIES
from static.dungeons import test_dungeon_runtime as fixture
from skill_protocol import build_cast_visual_probe
import tianbofu_protocol as wire

ORIGIN=dict(map_id=10012,x=294306,y=170479,z=123,layer=0,direction=.25)
HANGZHOU_CHALLENGE=dict(map_id=10010,x=238594,y=106153,z=0,layer=0,direction=0.)

def request(mid,body,tick=1,actor=ACTOR):
    return struct.pack('>IIIIQI',28+len(body),mid,0,tick,actor,mid)+body

def opcode(packet):return int.from_bytes(packet[4:8],'big')

class EntryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'role.json';self.events=[];self.calls=[];self.now=100.
        policies=dict(POLICIES)
        for tid in(1000928,150021,150263):policies[tid]=ItemPolicy('normal',9999,allowed_flags=(0,1))
        self.mall=TestMall(self.path,policies=policies)
        self.role=dict(ROLE,level=130)
        self.c=NS(role=self.role,active=(None,None,self.mall),session_nonce='tower-entry',scene_ready=True,dungeon=True,
            npcs=NS(scene=1,map_id=10012),team=None,profile=dict(_ratings=dict(gongli=0,zhanli=0)))
        def begin(loc,*,prepare,instance_id=0):
            self.calls.append((copy.deepcopy(loc),prepare,instance_id))
            if not prepare:self.c.scene_ready=False
            return [b'scene']if prepare else []
        emit=lambda event,**kw:self.events.append((event,kw))
        self.c.travel=Travel(self.mall,self.role,self.c.session_nonce,emit,begin,ORIGIN,clock=lambda:self.now)
        self.c.instances=Instances(self.mall,self.role,self.c.travel,self.c.npcs,self.c.session_nonce,emit)
        self.t=Tianbofu(self.c,emit,wall_clock=lambda:1000.)

    def enter(self,mode=0,round_no=1,tick=1,**kw):
        return self.t.handle_request(wire.ENTER,request(wire.ENTER,struct.pack('>iQii',0,0,round_no,mode),tick,**kw))

    def load(self,map_id):
        self.assertTrue(self.c.travel.loaded(map_id,2));self.c.scene_ready=True;self.c.npcs.map_id=map_id

    def test_native_twenty_byte_request_enters_both_modes(self):
        for mode,plane,map_id in((0,750000,750000),(1,754001,754000)):
            with self.subTest(mode=mode):
                if mode:self.setUp()
                packets=self.enter(mode)
                self.assertEqual((opcode(packets[0]),struct.unpack_from('>i',packets[0],12)[0]),(0x7fea,0))
                ctx=self.mall.store.state.travel['instance']
                self.assertEqual((ctx['plane_id'],ctx['map_id'],ctx['phase']),(plane,map_id,'loading'))
                self.assertEqual(ctx['origin'],ORIGIN);self.assertEqual(packets[-1],b'scene')
                self.assertFalse(self.c.travel.loaded(10012,2))
                self.load(map_id);self.assertEqual(self.c.instances.context['phase'],'active')

    def test_repeat_click_does_not_create_second_transition(self):
        self.enter();saved=self.path.read_bytes();self.assertEqual(self.enter(),[])
        self.load(750000);saved=self.path.read_bytes();self.assertEqual(self.enter(),[])
        self.assertEqual(saved,self.path.read_bytes());self.assertEqual(len(self.calls),2)

    def test_invalid_actor_size_level_and_skipped_floor_do_not_mutate(self):
        with self.assertRaises(ValueError):self.enter(actor=ACTOR+1)
        good=request(wire.ENTER,struct.pack('>iQii',0,0,1,0))
        with self.assertRaises(ValueError):self.t.handle_request(wire.ENTER,good+b'\0')
        before=copy.deepcopy(self.mall.store.state)
        self.assertEqual(struct.unpack_from('>i',self.enter(round_no=2)[0],12)[0],-1)
        self.role['level']=71
        self.assertEqual(struct.unpack_from('>i',self.enter(tick=2)[0],12)[0],-1)
        self.assertEqual(self.mall.store.state,before)

    def test_admission_accepts_progress_or_zhanli_threshold(self):
        level=resources()['levels'][0][4]
        # 进度可打：已通过第4层即可进入第5层，无需战力达标。
        proposed=copy.deepcopy(self.mall.store.state)
        ensure(proposed.travel)['modes'][0].update(cleared=4,cleared_at=1000,best_time=10,best_round=4)
        self.mall.store._commit(proposed)
        self.assertEqual(self.enter(round_no=5)[0][12:],struct.pack('>i',0))
        self.assertEqual(self.c.instances.context['plane_id'],int(level['nPlaneID']))
        # 战力达标：未通过前置层也可直接进入对应关卡。
        self.setUp()
        self.c.profile['_ratings']['zhanli']=int(level['nZhanli'])
        self.assertEqual(self.enter(round_no=5)[0][12:],struct.pack('>i',0))
        self.assertEqual(self.c.instances.context['plane_id'],int(level['nPlaneID']))
        # 两者都不满足才拒绝，且不改动存档。
        self.setUp()
        self.c.profile['_ratings']['zhanli']=int(level['nZhanli'])-1
        before=copy.deepcopy(self.mall.store.state)
        self.assertEqual(struct.unpack_from('>i',self.enter(round_no=5)[0],12)[0],-1)
        self.assertEqual(self.mall.store.state,before)

    def test_jump_clear_backfills_earlier_floors_claimable_without_granting(self):
        from types import SimpleNamespace
        from native_dungeon_runtime import actor_id
        from native_tianbofu import prepare_victory
        level=resources()['levels'][0][4]
        self.c.profile['_ratings']['zhanli']=int(level['nZhanli'])
        self.assertEqual(self.enter(round_no=5)[0][12:],struct.pack('>i',0))
        self.load(750000)
        proposed=copy.deepcopy(self.mall.store.state)
        proposed.travel['instance']['dead']=[actor_id(self.c.instances.context['id'],1)]
        runtime=SimpleNamespace(rows=[dict(boss_id=1)],store=self.mall.store,
                                clock=lambda:1010.,reference_run_started=1000.)
        prepare_victory(runtime,proposed)
        row=ensure(proposed.travel)['modes'][0]
        self.assertEqual((row['cleared'],row['cleared_at'],row['best_time'],row['best_round'],row['claimed']),
                         (5,1000,10,5,[]))
        validate(proposed.travel['tianbofu'])
        snapshot=copy.deepcopy(row)
        prepare_victory(runtime,proposed)
        self.assertEqual(ensure(proposed.travel)['modes'][0],snapshot)
        # 重打已通关的低层不会回退最高进度。
        ctx=proposed.travel['instance'];ctx['phase']='active';ctx['plane_id']=750001
        prepare_victory(runtime,proposed)
        self.assertEqual(ensure(proposed.travel)['modes'][0]['cleared'],5)
        self.mall.store._commit(proposed)
        query=self.t.snapshot()
        self.assertEqual(struct.unpack_from('>11i',query,40),(6,1000,6,10,5,1,1,1,1,1,0))
        def totals():
            result={}
            for item in self.mall.store.state.items:
                result[item.template_id]=result.get(item.template_id,0)+item.count
            return result
        before_counts=totals()
        for floor in range(1,5):
            out=self.t.handle_request(wire.CLAIM,request(wire.CLAIM,struct.pack('>ii',0,floor)))
            self.assertEqual(struct.unpack_from('>5i',out[0],12),(0,0,floor,1,floor))
        after_counts=totals()
        for tid,count in ((1000928,6),(150021,6),(150263,5)):
            self.assertEqual(after_counts.get(tid,0)-before_counts.get(tid,0),count*4)
        self.assertEqual(progress(self.mall.store.state.travel)['modes'][0]['claimed'],[1,2,3,4])

    def test_loading_or_death_blocks_admission(self):
        before=copy.deepcopy(self.mall.store.state)
        self.c.scene_ready=False
        self.assertEqual(struct.unpack_from('>i',self.enter()[0],12)[0],-1)
        self.c.scene_ready=True
        proposed=copy.deepcopy(before);proposed.powers[0]=(0,proposed.powers[0][1]);self.mall.store._commit(proposed)
        self.assertEqual(struct.unpack_from('>i',self.enter()[0],12)[0],-1)
        self.assertIsNone(self.c.instances.context)

    def test_cancel_loading_rolls_back_then_new_request_can_enter(self):
        self.enter();self.c.travel.cancel_pending();self.c.scene_ready=True
        self.assertIsNone(self.c.instances.context);self.assertEqual(self.c.travel.location,ORIGIN)
        self.assertEqual(struct.unpack_from('>i',self.enter(tick=2)[0],12)[0],0)

    def test_native_leave_returns_to_hangzhou_challenge_point_and_is_idempotent(self):
        self.enter();self.load(750000)
        raw=request(wire.LEAVE,struct.pack('>i',0),tick=2)
        packets=self.t.handle_request(wire.LEAVE,raw)
        self.assertEqual(opcode(packets[0]),0x7fed)
        self.assertEqual(self.c.travel.location,HANGZHOU_CHALLENGE)
        self.assertEqual(self.calls[-2][0],HANGZHOU_CHALLENGE)
        self.assertEqual(self.calls[-1][0],HANGZHOU_CHALLENGE)
        self.assertEqual(self.t.handle_request(wire.LEAVE,raw),[])
        self.load(10010);self.assertIsNone(self.c.instances.context)

    def test_next_floor_retains_public_origin_and_failed_load_restores_last_floor(self):
        self.enter();self.load(750000)
        proposed=copy.deepcopy(self.mall.store.state);proposed.travel['instance']['phase']='complete'
        ensure(proposed.travel)['modes'][0].update(cleared=1,cleared_at=1000,best_time=10,best_round=1)
        self.mall.store._commit(proposed);previous=copy.deepcopy(self.c.instances.context)
        self.assertEqual(struct.unpack_from('>i',self.enter(round_no=2,tick=2)[0],12)[0],0)
        self.assertEqual(self.c.instances.context['plane_id'],750001)
        self.assertEqual(self.c.instances.context['origin'],ORIGIN)
        self.c.travel.cancel_pending();self.c.scene_ready=True
        self.assertEqual(self.c.instances.context,previous)
        self.assertEqual(self.enter(round_no=2,tick=3)[0][12:],struct.pack('>i',0))
        self.load(750000)
        self.t.handle_request(wire.LEAVE,request(wire.LEAVE,struct.pack('>i',0),tick=4))
        self.load(10010);self.assertEqual(self.c.travel.location,HANGZHOU_CHALLENGE)

    def test_generic_instance_entry_cannot_skip_tower_admission(self):
        before=copy.deepcopy(self.mall.store.state)
        with self.assertRaisesRegex(ValueError,'天波府面板'):
            self.c.instances._enter(750499,b'unvalidated',[])
        self.assertEqual(self.mall.store.state,before)

    def test_version_249_save_loads_and_upgrades_on_first_tower_write(self):
        self.mall.store._commit(copy.deepcopy(self.mall.store.state))
        saved=json.loads(self.path.read_text('utf8'));saved['version']=249
        self.path.write_text(json.dumps(saved),encoding='utf8')
        self.mall.store=PurchaseStore(self.path,ACTOR,self.mall.store.policies,wall_clock=lambda:1000.)
        self.assertEqual(progress(self.mall.store.state.travel)['modes'][0]['cleared'],0)
        self.enter()
        self.assertEqual(json.loads(self.path.read_text('utf8'))['version'],STORE_VERSION)

    def test_query_has_three_native_info_rows_without_mutation(self):
        before=copy.deepcopy(self.mall.store.state)
        packet=self.t.handle_request(wire.QUERY,request(wire.QUERY,struct.pack('>i',0)))[0]
        self.assertEqual(opcode(packet),0x7fe6)
        self.assertEqual(struct.unpack_from('>17i',packet,40),(*((1,0,1,0,0,0)*2),0,0,0,0,0))
        self.assertEqual(self.mall.store.state,before)

    def test_native_query_uses_next_floor_and_zero_for_claimed_reward(self):
        row=ensure(self.mall.store.state.travel)['modes'][0]
        row.update(cleared=2,cleared_at=1000,best_time=10,best_round=1,claimed=[1])
        packet=self.t.snapshot()
        self.assertEqual(struct.unpack_from('>8i',packet,40),(3,1000,3,10,1,0,1,0))

    def test_query_marks_zhanli_qualified_floors_selectable(self):
        row=ensure(self.mall.store.state.travel)['modes'][0]
        row.update(cleared=1,cleared_at=1000,best_time=10,best_round=1)
        self.c.profile['_ratings']['zhanli']=int(resources()['levels'][0][4]['nZhanli'])
        packet=self.t.snapshot()
        # iCur_round 仍按进度为 cleared+1，reward_status 长度仍等于 iCur_round；
        # iMax_round 提升到战力/等级达标的最高层，客户端面板据此把该层以内标为可选。
        self.assertEqual(struct.unpack_from('>7i',packet,40),(2,1000,5,10,1,1,0))
        offset=40+7*4
        self.assertEqual(struct.unpack_from('>6i',packet,offset),(1,0,1,0,0,0))
        # 战力低于下一层门槛时上限仍按进度。
        self.c.profile['_ratings']['zhanli']=int(resources()['levels'][0][1]['nZhanli'])-1
        packet=self.t.snapshot()
        self.assertEqual(struct.unpack_from('>5i',packet,40),(2,1000,2,10,1))

    def test_reward_claim_survives_restart_and_never_duplicates(self):
        proposed=copy.deepcopy(self.mall.store.state)
        ensure(proposed.travel)['modes'][0].update(cleared=1,cleared_at=1000,best_time=10,best_round=1)
        self.mall.store._commit(proposed)
        raw=request(wire.CLAIM,struct.pack('>ii',0,1))
        out=self.t.handle_request(wire.CLAIM,raw)
        self.assertEqual(struct.unpack_from('>5i',out[0],12),(0,0,1,1,1))
        expected={1000928:6,150021:6,150263:5}
        self.assertEqual({i.template_id:i.count for i in self.mall.store.state.items},expected)
        saved=self.path.read_bytes();self.t.handle_request(wire.CLAIM,raw)
        self.assertEqual(self.path.read_bytes(),saved)
        reopened=PurchaseStore(self.path,ACTOR,self.mall.store.policies)
        self.assertEqual(progress(reopened.state.travel)['modes'][0]['claimed'],[1])
        self.assertEqual(json.loads(saved)['version'],STORE_VERSION)

    def test_one_click_claim_claims_all_unclaimed_floors_and_is_idempotent(self):
        proposed=copy.deepcopy(self.mall.store.state)
        ensure(proposed.travel)['modes'][0].update(cleared=5,cleared_at=1000,best_time=10,best_round=5,claimed=[2])
        self.mall.store._commit(proposed)
        out=self.t.handle_request(wire.CLAIM,request(wire.CLAIM,struct.pack('>ii',0,0)))
        self.assertEqual(struct.unpack_from('>8i',out[0],12),(0,0,0,4,1,3,4,5))
        self.assertEqual(progress(self.mall.store.state.travel)['modes'][0]['claimed'],[1,2,3,4,5])
        totals={}
        for item in self.mall.store.state.items:
            totals[item.template_id]=totals.get(item.template_id,0)+item.count
        for tid,count in ((1000928,6),(150021,6),(150263,5)):
            self.assertEqual(totals.get(tid,0),count*4)
        snapshot=self.t.snapshot()
        self.assertEqual(struct.unpack_from('>11i',snapshot,40),(6,1000,6,10,5,0,0,0,0,0,0))
        saved=self.path.read_bytes()
        again=self.t.handle_request(wire.CLAIM,request(wire.CLAIM,struct.pack('>ii',0,0),tick=2))
        self.assertEqual(struct.unpack_from('>4i',again[0],12),(0,0,0,0))
        self.assertEqual(self.path.read_bytes(),saved)
        # 传超出进度的层号时同样按一键领取处理；已领完仍幂等。
        higher=self.t.handle_request(wire.CLAIM,request(wire.CLAIM,struct.pack('>ii',0,6),tick=3))
        self.assertEqual(struct.unpack_from('>4i',higher[0],12),(0,0,6,0))
        self.assertEqual(self.path.read_bytes(),saved)

    def test_claim_before_clear_and_disk_failure_leave_rewards_unclaimed(self):
        raw=request(wire.CLAIM,struct.pack('>ii',0,1))
        self.assertEqual(struct.unpack_from('>i',self.t.handle_request(wire.CLAIM,raw)[0],12)[0],-1)
        proposed=copy.deepcopy(self.mall.store.state)
        ensure(proposed.travel)['modes'][0].update(cleared=1,cleared_at=1000,best_time=10,best_round=1)
        self.mall.store._commit(proposed);before=copy.deepcopy(self.mall.store.state)
        with patch.object(self.mall.store,'_commit',side_effect=OSError('disk failure')):
            with self.assertRaises(OSError):self.t.handle_request(wire.CLAIM,raw)
        self.assertEqual(self.mall.store.state,before)

    def test_full_bag_and_currency_limit_do_not_consume_reward(self):
        proposed=copy.deepcopy(self.mall.store.state)
        ensure(proposed.travel)['modes'][0].update(cleared=1,cleared_at=1000,best_time=10,best_round=1)
        proposed.items=[NormalItem(100,1000+i,9999,i)for i in range(32)]
        self.mall.store._commit(proposed);before=copy.deepcopy(self.mall.store.state)
        out=self.t.handle_request(wire.CLAIM,request(wire.CLAIM,struct.pack('>ii',0,1)))
        self.assertEqual(struct.unpack_from('>i',out[0],12)[0],-1)
        self.assertEqual(self.mall.store.state,before)
        n=next(n for n,level in enumerate(resources()['levels'][0],1)if resources()['rewards'][level['nRewardID']]['bound_silver'])
        level=resources()['levels'][0][n-1]
        for item in resources()['rewards'][level['nRewardID']]['items']:
            self.mall.store.policies[item['template']]=ItemPolicy('normal',9999,allowed_flags=(0,1))
        proposed=copy.deepcopy(before);proposed.items=[];proposed.wallets['bound_silver']=MAX_MONEY
        ensure(proposed.travel)['modes'][0]['cleared']=n
        self.mall.store._commit(proposed);before=copy.deepcopy(self.mall.store.state)
        out=self.t.handle_request(wire.CLAIM,request(wire.CLAIM,struct.pack('>ii',0,n)))
        self.assertEqual(struct.unpack_from('>i',out[0],12)[0],-1)
        self.assertEqual(self.mall.store.state,before)

class BattleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):fixture.RuntimeTests.setUpClass()

    def setUp(self):
        self.f=fixture.RuntimeTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.c=self.f.c;self.store=self.f.store;self.clock=self.f.clock;self.terrain=self.f.terrain
        self.c.role=dict(actor_id=fixture.ACTOR,career=5,level=130)
        self.c.profile=dict(getattr(self.c,'profile',None) or {})
        self.c.profile.setdefault('_ratings',dict(gongli=0,zhanli=0))
        self.c.npcs.by_actor={};self.c.npcs.map_id=750000
        self.c.tianbofu=Tianbofu(self.c,lambda *a,**k:None)
        self.rt=TianbofuDungeon(self.c,self.terrain,lambda *a,**k:None,clock=self.clock,rng=random.Random(0))
        self.c.dungeon=self.rt

    def start(self,mode=0,round_no=1):
        map_id=(750000,754000)[mode];plane=int(resources()['levels'][mode][round_no-1]['nPlaneID'])
        loc=dict(map_id=map_id,x=238594,y=106153,z=10,layer=0,direction=0.)
        state=copy.deepcopy(self.store.state)
        if round_no>1:
            ensure(state.travel)['modes'][mode].update(cleared=round_no-1,cleared_at=1000,best_time=10,best_round=round_no-1)
        state.travel['instance'].update(map_id=map_id,plane_id=plane,location=loc,hp={},dead=[],casts=[])
        self.store._commit(state);self.c.npcs.map_id=map_id
        self.c.travel=NS(location=loc);self.terrain.point=(238594,106153,1000,0)
        return self.rt.scene_loaded(map_id)

    def spawn(self):
        self.rt.poll_replies()
        call=self.terrain.calls[-1]
        self.terrain.results[call['id']]=dict(scene=call['scene'],points=[dict(p,ok=True,wire_z=10,physical_z=1000)for p in call['points']])
        return self.rt.poll_replies()

    def kill(self,flow,boss=None):
        boss=self.rt.boss if boss is None else boss;state=copy.deepcopy(self.store.state)
        self.terrain.point=(boss['physical'][0]+100,*boss['physical'][1:])
        state.travel['instance']['hp'][str(boss['actor'])]=[1,boss['hp'][1]]
        self.store._commit(state);boss['hp']=(1,boss['hp'][1])
        self.rt.cooldowns.clear()
        raw=fixture.request(17106001,flow,boss['actor'])
        self.assertIsNone(self.rt.preflight(0x172,raw))
        self.rt.accepted([build_cast_visual_probe(17106001,fixture.ACTOR,flow,routine=0x101)])
        self.assertEqual(boss['hp'][0],0)

    def test_original_content_first_and_last_floor_and_callback_ids(self):
        for mode,levels in enumerate(resources()['levels']):
            for n in(1,len(levels)):
                rows=battle_rows(dict(map_id=(750000,754000)[mode],plane_id=int(levels[n-1]['nPlaneID'])))
                self.assertEqual(len(rows),(12,1)[mode])
                self.assertTrue(all(r['max_hp']>0 for r in rows))
        for mode,name in enumerate(('Common_57658002.lua','Common_40092362.lua')):
            lua=(CORE/'static/dungeons/event_chain/common_logic'/name).read_text('utf8')
            for cue in(*START[mode],*WIN[mode],*STOP[mode]):self.assertIn(f'[{cue}]',lua)

    def test_normal_twelve_enemies_complete_once_with_no_dungeon_loot(self):
        packets=self.start();self.assertIn(0x138b,list(map(opcode,packets)))
        spawned=self.spawn();self.assertEqual(self.rt.boss['hp'],(114100,114100))
        self.assertEqual(sum(opcode(p)==0x58d for p in spawned),12)
        self.assertEqual(len(self.rt.dungeon_units),12)
        nodes=list(self.rt.dungeon_units.values())
        for i,node in enumerate(nodes):
            self.kill(i+1,node)
            if i<11:self.assertEqual(self.rt.context['phase'],'active')
        self.assertEqual(self.rt.context['phase'],'complete')
        row=progress(self.store.state.travel)['modes'][0]
        self.assertEqual(row['cleared'],1);self.assertEqual(row['claimed'],[])
        self.assertNotIn('1654',self.store.state.achievements.get('counters',{}))
        packets=self.rt.poll_replies();finished=next(p for p in packets if opcode(p)==0x7feb)
        self.assertEqual(len(finished),12+512*4);self.assertEqual(struct.unpack_from('>2i',finished,12),(1,2))
        self.assertEqual(self.rt.poll_replies(),[])
        self.assertNotIn('750000',self.store.state.travel['dungeons']['records'])
        self.assertEqual(self.store.state.items,[])

    def test_primary_dies_without_hiding_or_respawning_other_enemies(self):
        self.start();self.spawn();nodes=list(self.rt.dungeon_units.values());self.kill(1,nodes[0])
        self.assertIs(self.rt.boss,nodes[1])
        self.clock.advance(4);packets=self.rt.poll_replies()
        self.assertFalse(any(opcode(p)==0x58d for p in packets))
        self.assertEqual(len(self.rt.dungeon_units),12)
        self.assertTrue(all(n['visible']for n in nodes[1:]))
        self.assertEqual(self.rt.scene_loaded(750000),[])
        self.kill(2,nodes[-1]);self.assertEqual(len(self.rt.context['dead']),2)

    def test_idle_wave_keeps_all_living_enemies_visible(self):
        self.start();self.spawn();nodes=list(self.rt.dungeon_units.values())
        for _ in range(10):
            self.clock.advance(1);packets=self.rt.poll_replies()
            self.assertFalse(any(opcode(p)==0x597 for p in packets))
            self.assertTrue(all(n['visible']and n['hp'][0]>0 for n in nodes))
        self.assertEqual(self.rt.context['dead'],[])

    def test_dead_enemies_keep_three_seconds_for_death_animation_independently(self):
        self.start();self.spawn();nodes=list(self.rt.dungeon_units.values())
        self.kill(1,nodes[0]);packets=self.rt.poll_replies()
        self.assertFalse(any(opcode(p)==0x597 for p in packets))
        self.assertTrue(nodes[0]['visible'])
        self.clock.advance(1);self.kill(2,nodes[1]);self.rt.poll_replies()
        self.clock.advance(2.01);packets=self.rt.poll_replies()
        removed=[int.from_bytes(p[12:20],'big')for p in packets if opcode(p)==0x597]
        self.assertEqual(removed,[nodes[0]['actor']]);self.assertTrue(nodes[1]['visible'])
        self.clock.advance(1);packets=self.rt.poll_replies()
        removed=[int.from_bytes(p[12:20],'big')for p in packets if opcode(p)==0x597]
        self.assertEqual(removed,[nodes[1]['actor']])
        self.assertTrue(all(n['visible']and n['hp'][0]>0 for n in nodes[2:]))
        self.assertFalse(any(opcode(p)==0x597 for p in self.rt.poll_replies()))

    def test_completed_wave_still_retires_corpses_once_after_animation(self):
        self.start();self.spawn();nodes=list(self.rt.dungeon_units.values())
        for i,node in enumerate(nodes):self.kill(i+1,node)
        packets=self.rt.poll_replies();self.assertEqual(self.rt.context['phase'],'complete')
        self.assertTrue(any(opcode(p)==0x7feb for p in packets))
        self.assertFalse(any(opcode(p)==0x597 for p in packets))
        self.clock.advance(3.01);packets=self.rt.poll_replies()
        removed={int.from_bytes(p[12:20],'big')for p in packets if opcode(p)==0x597}
        self.assertEqual(removed,{n['actor']for n in nodes})
        self.assertFalse(any(n['visible']for n in nodes))
        self.assertEqual(self.rt.poll_replies(),[])

    def test_several_enemies_attack_at_same_battle_time_across_bounded_polls(self):
        self.start();self.spawn();self.clock.advance(2)
        a,b=list(self.rt.dungeon_units.values())[:2]
        self.terrain.point=tuple((x+y)/2 for x,y in zip(a['physical'][:3],b['physical'][:3]))+(0,)
        before=self.store.state.powers[0][0]
        packets=[]
        for _ in self.rt.dungeon_units:packets.extend(self.rt.poll_replies())
        attackers={int.from_bytes(p[16:24],'big')for p in packets if opcode(p)==0x15f}
        self.assertGreater(len(attackers),1)
        self.assertLess(self.store.state.powers[0][0],before)

    def test_slow_ai_yields_after_transaction_and_resumes_each_enemy_fairly(self):
        self.start();self.spawn();self.clock.advance(2)
        nodes=list(self.rt.dungeon_units.values());at=[0.];attacked=[]
        for node in nodes:
            node.update(physical=self.terrain.point,wire=(238594,106153,10,0),aggro=True,step=None)
        def attack(player):
            attacked.append(self.rt.boss['actor']);at[0]+=.03
            return [build_cast_visual_probe(61001,self.rt.boss['actor'],1,routine=0x101)]
        with patch('tianbofu_dungeon.perf_counter',side_effect=lambda:at[0]),patch.object(self.rt,'_attack',side_effect=attack):
            for index,node in enumerate(nodes):
                before=self.rt.boss
                self.rt.poll_replies()
                self.assertEqual(attacked,[n['actor']for n in nodes[:index+1]])
                self.assertIs(self.rt.boss,before)
            self.rt.poll_replies()
        self.assertEqual(attacked,[n['actor']for n in nodes]+[nodes[0]['actor']])
        self.assertTrue(all(n['visible']for n in nodes))

    def test_elite_fight_uses_original_boss_and_persists_progress_with_kill(self):
        self.start(1);self.spawn()
        self.assertEqual((self.rt.boss['row']['template_id'],self.rt.boss['hp']),(2680001,(767400,767400)))
        self.kill(1)
        loaded=PurchaseStore(self.f.path,fixture.ACTOR,self.f.policies)
        self.assertEqual(progress(loaded.state.travel)['modes'][1]['cleared'],1)
        self.assertEqual(loaded.state.travel['instance']['phase'],'complete')
        self.assertNotIn('1654',loaded.state.achievements.get('counters',{}))

    def test_round_ten_completion_records_only_its_tower_requirement(self):
        self.start(0,10);self.spawn()
        for i,node in enumerate(list(self.rt.dungeon_units.values())):self.kill(i+1,node)
        loaded=PurchaseStore(self.f.path,fixture.ACTOR,self.f.policies)
        self.assertEqual(progress(loaded.state.travel)['modes'][0]['cleared'],10)
        self.assertEqual(loaded.state.achievements['counters']['1654'],1)

    def test_timeout_and_player_death_fail_without_unlocking_or_auto_retry(self):
        self.start(0,10);self.clock.advance(61)
        packets=self.rt.poll_replies()
        self.assertEqual(self.rt.context['phase'],'complete')
        self.assertEqual(progress(self.store.state.travel)['modes'][0]['cleared'],9)
        self.assertNotIn('1654',self.store.state.achievements.get('counters',{}))
        self.assertEqual(struct.unpack_from('>i',next(p for p in packets if opcode(p)==0x7feb),12)[0],0)
        self.start(1);state=copy.deepcopy(self.store.state);state.powers[0]=(0,state.powers[0][1]);self.store._commit(state)
        self.rt.poll_replies();self.clock.advance(6);self.rt.poll_replies()
        self.assertEqual(self.store.state.powers[0][0],0)
        self.assertEqual(progress(self.store.state.travel)['modes'][1]['cleared'],0)

    def test_store_failure_keeps_live_progress_and_final_hp_uncommitted(self):
        self.start(1);self.spawn();boss=self.rt.boss
        self.terrain.point=(boss['physical'][0]+100,*boss['physical'][1:])
        proposed=copy.deepcopy(self.store.state);proposed.travel['instance']['hp'][str(boss['actor'])]=[1,boss['hp'][1]]
        self.store._commit(proposed);boss['hp']=(1,boss['hp'][1]);before=copy.deepcopy(self.store.state)
        raw=fixture.request(17106001,1,boss['actor']);self.assertIsNone(self.rt.preflight(0x172,raw))
        with patch.object(self.store,'_commit',side_effect=OSError('disk failure')):
            with self.assertRaises(OSError):self.rt.accepted([build_cast_visual_probe(17106001,fixture.ACTOR,1,routine=0x101)])
        self.assertEqual(self.store.state,before)
        self.assertEqual(boss['hp'][0],1)

    def test_tower_npc_basic_attack_damages_player(self):
        self.start(1);self.spawn();boss=self.rt.boss
        self.terrain.point=(boss['physical'][0]+100,*boss['physical'][1:])
        before=self.store.state.powers[0][0]
        for _ in range(8):
            boss['next_attack']=0;packets=self.rt._attack(self.terrain.point)
            if self.store.state.powers[0][0]<before:break
            self.clock.advance(3)
        self.assertLess(self.store.state.powers[0][0],before)
        self.assertIn(0x15f,list(map(opcode,packets)))

    def test_cast_started_before_timeout_cannot_clear_after_deadline(self):
        self.start(1);self.spawn();boss=self.rt.boss
        self.terrain.point=(boss['physical'][0]+100,*boss['physical'][1:])
        proposed=copy.deepcopy(self.store.state);proposed.travel['instance']['hp'][str(boss['actor'])]=[1,boss['hp'][1]]
        self.store._commit(proposed);boss['hp']=(1,boss['hp'][1])
        raw=fixture.request(17106001,1,boss['actor']);self.assertIsNone(self.rt.preflight(0x172,raw))
        self.clock.advance(181)
        out=self.rt.accepted([build_cast_visual_probe(17106001,fixture.ACTOR,1,routine=0x101)])
        self.assertEqual(struct.unpack_from('>i',next(p for p in out if opcode(p)==0x7feb),12)[0],0)
        self.assertEqual(progress(self.store.state.travel)['modes'][1]['cleared'],0)
        self.assertEqual(self.store.state.travel['instance']['dead'],[])

if __name__=='__main__':unittest.main()
