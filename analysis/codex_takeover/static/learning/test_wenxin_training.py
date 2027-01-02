"""Replay original Wenxin pills, progress packets and actual cultivation."""
import copy
from datetime import datetime
from pathlib import Path
import struct
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from native_cultivation import Cultivation
from native_fusion import adapter as fusion_adapter
from native_item_effects import ItemEffects
from native_items import Inventory,NormalItem
from native_mall import Mall
from native_mall_catalog import MallCatalog
from native_purchase_store import PurchaseStore
from static.mall.emulate_empty_actor import CPU,OUTPUT
from test_career_session_integration import CareerSessionTests as SessionFixture
from test_native_select_gifts import request as use_request
from wenxin_training import nodes,potion_rules,realm_records,resonance,sources


ACTOR=0x10000034fa033
NOW=1797693332


def frame(mid,body,sequence=1,actor=ACTOR):
    return struct.pack('>IIQQI',28+len(body),mid,sequence,actor,mid)+body


def op(packet):
    return int.from_bytes(packet[4:8],'big')


def response(packets,mid):
    return next(packet for packet in packets if op(packet)==mid)


class WenxinTrainingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog=MallCatalog()

    def fixture(self,items,level=165):
        folder=tempfile.TemporaryDirectory();self.addCleanup(folder.cleanup)
        path=Path(folder.name)/'local.json'
        role=dict(actor_id=ACTOR,career=5,level=level)
        self.mono=100
        effect=ItemEffects(ACTOR,powers={0:(100,280),1:(100,500)},clock=lambda:self.mono)
        item_server=SimpleNamespace(actor=ACTOR,save_path=path,bag=Inventory(items,(),effect),
                                    transfers=SimpleNamespace(stack_limits={}))
        emit=lambda *a,**k:None
        mall=Mall(item_server,'wuxing-test',emit,catalog=self.catalog)
        adapter=fusion_adapter(role,profile_provider=lambda:dict(id=5,level=level),clock=lambda:NOW)
        return mall,Cultivation(mall,role,'wuxing-test',emit,adapters={'fusion':adapter},clock=lambda:NOW)

    def use(self,system,slot,seq,batch=1):
        raw=use_request(tick=seq,slot=slot,actor=ACTOR,batch=batch,indices=(),amounts=())
        return system.handle_request(0x3e80,raw)

    def train(self,system,realm,node,count,seq=1):
        raw=frame(0x1b33,struct.pack('>iii',realm,node,count),seq)
        return system.handle_request(0x1b33,raw)

    def breakthrough(self,system,realm,node,stable,seq=1):
        raw=frame(0x1b37,struct.pack('>iiB',realm,node,stable),seq)
        return system.handle_request(0x1b37,raw)

    def test_all_eleven_pill_rules_and_native_balance_sync(self):
        rules=potion_rules()
        self.assertEqual(len(rules),11)
        self.assertEqual(sorted(r['amount'] for r in rules.values()),[5,10,15,20,25,50,100,1000,3000,5000,10000])
        pills=[NormalItem(tid,300+slot,3,slot,flags=slot%2) for slot,tid in enumerate(rules)]
        mall,system=self.fixture(pills);store=mall.store
        expected=0
        for slot,(tid,rule) in enumerate(rules.items()):
            replies=self.use(system,slot,slot+1,batch=2)
            amount=rule['amount']*2;expected+=amount
            packet=response(replies,0x1b43)
            self.assertEqual(struct.unpack_from('>iqii',packet,12),(amount,expected,0,0))
            cpu=CPU(packet[8:]);cpu.reg['r8']=3;self.assertEqual(cpu.run(0x3cbddd0),(0,len(packet)-8))
            self.assertEqual(cpu.read(OUTPUT+8,8),expected)
            self.assertEqual(struct.unpack_from('>iiB',response(replies,0x3e84),12),(tid,2,slot%2))
            self.assertEqual(next(i.count for i in store.state.items if i.template_id==tid),1)
            self.assertEqual(struct.unpack_from('>q',response(replies,0x1b32),12),(expected,))
            saved=store.path.read_bytes()
            failure=self.use(system,slot,slot+40)
            self.assertLess(struct.unpack_from('>i',response(failure,0x3e81),13)[0],0)
            retry=self.use(system,slot,slot+1,batch=2)
            self.assertFalse(any(op(p)==0x1b43 for p in retry))
            self.assertEqual(struct.unpack_from('>i',response(retry,0x3e81),13),(0,))
            self.assertEqual(store.path.read_bytes(),saved)
        self.assertEqual(PurchaseStore(store.path,ACTOR,self.catalog.policies).state.cultivation,
                         store.state.cultivation)

    def test_every_original_node_can_train_to_100_and_consumes_405000(self):
        mall,system=self.fixture([NormalItem(33361100,100,40,0,flags=1),NormalItem(33361050,101,1,1,flags=1)])
        store=mall.store
        self.use(system,0,1,batch=40);self.use(system,1,2)
        start=store.state.cultivation['fusion']['training']['wuxing']
        self.assertEqual(start,405000)
        for node,rule in nodes().items():
            replies=self.train(system,rule['realm'],node,25)
            self.assertEqual(struct.unpack_from('>iii',response(replies,0x1b34),12),(0,100,node))
        progress=store.state.cultivation['fusion']['training']
        self.assertEqual(progress,dict(wuxing=0,nodes={str(tid):100 for tid in nodes()},pool_at=NOW,extracted=False))
        self.assertEqual(len(sources(progress,165)),108)
        self.assertEqual([len(rows) for rows,spent in realm_records(progress,165).values()],[12]*9)
        self.assertEqual([len(sources(progress,level)) for level in (91,92,135,161)],[0,36,72,108])
        query=system.handle_request(0x1b31,frame(0x1b31,b'\0'))
        snapshot=response(query,0x1b32)
        cpu=CPU(snapshot[8:]);cpu.reg['r8']=3;self.assertEqual(cpu.run(0x3cbddd0),(0,len(snapshot)-8))
        self.assertEqual(cpu.read(OUTPUT+4+0x19,4),9)
        self.assertEqual(tuple(cpu.read(OUTPUT+offset,size) for offset,size in ((33,4),(37,4),(41,4),(45,4),(49,1),(50,4),(54,4))),
                         (1,12,10101,100,0,500,0))
        stored=store.path.read_bytes()
        replay=self.train(system,3,10301,25)
        self.assertEqual(struct.unpack_from('>iii',response(replay,0x1b34),12),(0,0,10301))
        self.assertEqual(store.path.read_bytes(),stored)

    def test_level_validation_and_failed_operations_do_not_consume(self):
        mall,system=self.fixture([NormalItem(33361030,100,1,0,flags=1),NormalItem(33361001,101,2,1)],level=92)
        store=mall.store
        before=copy.deepcopy(store.state)
        self.assertLess(struct.unpack_from('>i',response(self.use(system,0,1),0x3e81),13)[0],0)
        self.assertEqual(store.state,before)
        with patch.object(store,'_commit',side_effect=OSError('full disk')):
            self.assertLess(struct.unpack_from('>i',response(self.use(system,1,2),0x3e81),13)[0],0)
        self.assertEqual(store.state,before)
        self.assertFalse(store.path.exists())
        self.use(system,1,2)
        persisted=store.path.read_bytes()
        for realm,node,count in ((1,10101,2),(2,10101,1),(1,10101,26),(1,321,1),(4,10401,1)):
            data=response(self.train(system,realm,node,count),0x1b34)
            self.assertLess(struct.unpack_from('>i',data,12)[0],0)
            self.assertEqual(store.path.read_bytes(),persisted)
        with patch.object(store,'_commit',side_effect=OSError('full disk')):
            with self.assertRaises(OSError):self.train(system,1,10101,1,3)
        self.assertEqual(store.path.read_bytes(),persisted)
        data=response(self.train(system,1,10101,1,3),0x1b34)
        self.assertEqual(struct.unpack_from('>iii',data,12),(0,4,10101))

    def test_original_shop_pill_and_role_growth_survive_cold_login(self):
        from build_full_attr_cache_probe import build_cache_sync
        from mall_period_policy import LOCAL_TIME
        from native_role_store import save_roles
        import test_native_market as market
        case=SessionFixture();case.setUp();self.addCleanup(case.tearDown)
        role=dict(case.session.roles.roles[0],career=5,level=165)
        save_roles(case.root/'offline_roles.json',[role])
        session=case.fresh();case.login(session);case.select(session,role)
        actor=role['actor_id'];mall=session.active[2];store=mall.store
        store.wall_clock=lambda:datetime(2026,11,19,14,tzinfo=LOCAL_TIME).timestamp()
        draft=copy.deepcopy(store.state)
        slot=next(s for s in range(draft.bag_slots) if (2,s) not in mall.items.bag.items)
        draft.items.append(NormalItem(33350031,draft.next_guid,400,slot))
        draft.next_guid+=1;store._commit(draft);mall._restore()
        wallet=dict(store.state.wallets);before=list(session.profile['primary']);power=session.profile['_ratings']['gongli']
        session.handle_request(0x37de,market.group([4411],actor=actor))
        buy=frame(0x37de,struct.pack('>BQIiI',2,0,4411,201135,1),actor=actor)
        self.assertEqual(market.error(session.handle_request(0x37de,buy)),0)
        pill=next(i for i in store.state.items if i.template_id==33361030)
        self.assertEqual((pill.count,pill.flags),(1,1))
        use=use_request(tick=100,actor=actor,slot=pill.position,batch=1,indices=(),amounts=())
        packets=session.handle_request(0x3e80,use)
        self.assertEqual(struct.unpack_from('>iqii',response(packets,0x1b43),12),(3000,3000,0,0))
        self.assertFalse(any(i.template_id==33361030 for i in store.state.items))
        self.assertEqual(next(i.count for i in store.state.items if i.template_id==33350031),100)
        train=frame(0x1b33,struct.pack('>iii',1,10101,25),actor=actor)
        packets=session.handle_request(0x1b33,train)
        self.assertEqual(struct.unpack_from('>iii',response(packets,0x1b34),12),(0,100,10101))
        q=response(packets,0x1b32)
        self.assertEqual(struct.unpack_from('>q',q,12),(500,))
        self.assertLess(packets.index(q),packets.index(response(packets,0x1b34)))
        primary=list(session.profile['primary'])
        self.assertEqual(primary,[v+(94 if i in (3,4) else 0) for i,v in enumerate(before)])
        self.assertGreater(session.profile['_ratings']['gongli'],power)
        self.assertIn(build_cache_sync(session.profile['primary_cache'],session.profile['fight']),packets)
        self.assertEqual(store.state.wallets,wallet)
        cold=case.fresh();case.login(cold);case.select(cold,role)
        self.assertEqual(cold.profile['primary'],primary)
        store=cold.active[2].store
        training=store.state.cultivation['fusion']['training']
        self.assertEqual((training['wuxing'],training['nodes'],set(training)),(500,{'10101':100},{'wuxing','nodes','pool_at','extracted'}))
        self.assertIs(type(training['pool_at']),int)
        reset=frame(0x1b39,struct.pack('>i',1),actor=actor)
        initial=store.path.read_bytes()
        packets=cold.handle_request(0x1b39,reset)
        self.assertLess(struct.unpack_from('>i',response(packets,0x1b3a),12)[0],0)
        self.assertEqual(store.path.read_bytes(),initial)
        cold.handle_request(0x37de,market.group([4411],actor=actor))
        buy=frame(0x37de,struct.pack('>BQIiI',2,0,4411,201107,1),sequence=2,actor=actor)
        self.assertEqual(market.error(cold.handle_request(0x37de,buy)),0)
        self.assertTrue(any(i.template_id==33350012 and i.count==1 and i.flags==1 for i in store.state.items))
        packets=cold.handle_request(0x1b39,reset)
        result=response(packets,0x1b3a)
        self.assertEqual(struct.unpack_from('>i',result,12),(0,))
        cpu=CPU(result[8:]);cpu.reg['r8']=3;self.assertEqual(cpu.run(0x3cbddd0),(0,len(result)-8))
        training=store.state.cultivation['fusion']['training']
        self.assertEqual((training['wuxing'],training['nodes'],set(training)),(3000,{}, {'wuxing','nodes','pool_at','extracted'}))
        self.assertEqual(cold.profile['primary'],before)
        self.assertEqual(cold.profile['_ratings']['gongli'],power)
        self.assertFalse(any(i.template_id in (33350012,33350031) for i in store.state.items))
        saved=store.path.read_bytes()
        self.assertIn(result,cold.handle_request(0x1b39,reset))
        self.assertEqual(store.path.read_bytes(),saved)

    def test_reset_affects_only_selected_realm_and_rejects_empty_target(self):
        mall,system=self.fixture([NormalItem(33361030,100,1,0,flags=1),NormalItem(33350012,101,2,1,flags=1)])
        self.use(system,0,1)
        self.train(system,1,10101,5)
        self.train(system,4,10401,4)
        store=mall.store
        self.assertEqual(store.state.cultivation['fusion']['training'],dict(wuxing=1900,nodes={'10101':20,'10401':16},pool_at=NOW,extracted=False))
        raw=frame(0x1b39,struct.pack('>i',4))
        packets=system.handle_request(0x1b39,raw)
        self.assertEqual(struct.unpack_from('>i',response(packets,0x1b3a),12),(0,))
        self.assertEqual(store.state.cultivation['fusion']['training'],dict(wuxing=2500,nodes={'10101':20},pool_at=NOW,extracted=False))
        self.assertEqual(next(i.count for i in store.state.items if i.template_id==33350012),1)
        saved=store.path.read_bytes()
        packets=system.handle_request(0x1b39,frame(0x1b39,struct.pack('>i',4),2))
        self.assertLess(struct.unpack_from('>i',response(packets,0x1b3a),12)[0],0)
        self.assertEqual(store.path.read_bytes(),saved)

    def test_breakthrough_rates_mode_lock_and_binding_preserving_reset(self):
        mall,system=self.fixture([NormalItem(33361100,100,1,0,flags=1),NormalItem(33350011,101,3,1,flags=1),
                                 NormalItem(33350011,102,7,2),NormalItem(33350012,103,2,3,flags=1)])
        store=mall.store
        self.use(system,0,1)
        for realm,node in ((1,10101),(4,10401)):
            self.train(system,realm,node,25)

        def result(realm,node,stable,seq):
            reply=response(self.breakthrough(system,realm,node,stable,seq),0x1b38)
            return struct.unpack_from('>iBi',reply,12)

        with patch('wenxin_training.randbelow',side_effect=[500,699]) as roll:
            self.assertEqual(result(1,10101,0,1),(0,0,10101))
            current=store.state.cultivation['fusion']['training']
            self.assertEqual(realm_records(current,165)[1][0][0],(10101,100,False,700,1))
            before=store.path.read_bytes()
            self.assertLess(result(1,10101,1,2)[0],0)
            self.assertEqual(store.path.read_bytes(),before)
            self.assertEqual(result(1,10101,0,3),(0,1,10101))
            self.assertEqual(roll.call_count,2)
            self.assertEqual(result(4,10401,1,4),(0,1,10401))
            self.assertEqual(roll.call_count,2)
        self.assertEqual(sum(i.count for i in store.state.items if i.template_id==33350011),0)
        training=store.state.cultivation['fusion']['training']
        self.assertEqual(training['breakthroughs'],{
            '10101':dict(success=True,stable=False,spent=[0,2]),
            '10401':dict(success=True,stable=True,spent=[7,1])})
        self.assertEqual(realm_records(training,165)[4][0][0],(10401,100,True,500,8))
        self.assertEqual(realm_records(training,165)[4][1],3750)
        saved=store.path.read_bytes()
        self.assertLess(result(1,10101,0,2)[0],0)
        self.assertEqual(result(1,10101,0,1),(0,1,10101))
        self.assertEqual(store.path.read_bytes(),saved)
        for realm in (4,1):
            reset=frame(0x1b39,struct.pack('>i',realm),realm)
            packets=system.handle_request(0x1b39,reset)
            self.assertEqual(struct.unpack_from('>i',response(packets,0x1b3a),12),(0,))
            amounts={i.flags:i.count for i in store.state.items if i.template_id==33350011}
            if realm==4:
                self.assertEqual(amounts,{0:7,1:1})
                self.assertIn('10101',store.state.cultivation['fusion']['training']['breakthroughs'])
            else:self.assertEqual(amounts,{0:7,1:3})
        self.assertEqual(store.state.cultivation['fusion']['training'],dict(wuxing=10000,nodes={},pool_at=NOW,extracted=False))
        self.assertLess(result(4,10401,1,4)[0],0)

    def test_breakthrough_rejection_and_disk_failure_keep_materials(self):
        mall,system=self.fixture([NormalItem(33361030,100,1,0),NormalItem(33350011,101,7,1,flags=1)])
        self.use(system,0,1)
        store=mall.store
        before=store.path.read_bytes()
        self.assertLess(struct.unpack_from('>i',response(self.breakthrough(system,1,10101,0),0x1b38),12)[0],0)
        self.assertEqual(store.path.read_bytes(),before)
        self.train(system,1,10101,25)
        before=store.path.read_bytes()
        self.assertLess(struct.unpack_from('>i',response(self.breakthrough(system,1,10101,1),0x1b38),12)[0],0)
        self.assertEqual(store.path.read_bytes(),before)
        with patch('wenxin_training.randbelow',return_value=0),patch.object(store,'_commit',side_effect=OSError('disk')):
            with self.assertRaises(OSError):self.breakthrough(system,1,10101,0)
        self.assertEqual(store.path.read_bytes(),before)
        with patch('wenxin_training.randbelow',return_value=0):
            self.assertEqual(struct.unpack_from('>iBi',response(self.breakthrough(system,1,10101,0),0x1b38),12),(0,1,10101))
        self.assertEqual(next(i.count for i in store.state.items if i.template_id==33350011),6)

    def test_reset_with_two_refund_stacks_and_only_one_free_slot_is_atomic(self):
        mall,system=self.fixture([NormalItem(33361030,100,1,0),NormalItem(33350011,101,2,1,flags=1),
                                 NormalItem(33350011,102,6,2),NormalItem(33350012,103,1,3,flags=1)])
        self.use(system,0,1)
        self.train(system,1,10101,25)
        self.breakthrough(system,1,10101,1)
        store=mall.store
        proposed=copy.deepcopy(store.state)
        for slot in range(proposed.bag_slots):
            if slot==3:continue
            proposed.items.append(NormalItem(33350032,proposed.next_guid,1,slot,flags=1))
            proposed.next_guid+=1
        store._commit(proposed);mall._restore()
        saved=store.path.read_bytes()
        raw=frame(0x1b39,struct.pack('>i',1))
        packets=system.handle_request(0x1b39,raw)
        self.assertLess(struct.unpack_from('>i',response(packets,0x1b3a),12)[0],0)
        self.assertEqual(store.path.read_bytes(),saved)
        proposed=copy.deepcopy(store.state)
        proposed.items=[i for i in proposed.items if i.position!=0]
        store._commit(proposed);mall._restore()
        packets=system.handle_request(0x1b39,raw)
        self.assertEqual(struct.unpack_from('>i',response(packets,0x1b3a),12),(0,))
        self.assertEqual({i.flags:i.count for i in store.state.items if i.template_id==33350011},{0:6,1:2})

    def test_all_108_direct_breakthroughs_apply_37_resonances_and_nine_realm_bonuses(self):
        mall,system=self.fixture([NormalItem(33350011,100,864,0,flags=1)])
        store=mall.store
        proposed=copy.deepcopy(store.state)
        proposed.cultivation['fusion']=dict(version=1,selected_serial=0,backup=[],
            training=dict(wuxing=0,nodes={str(tid):100 for tid in nodes()}))
        store._commit(proposed);mall._restore()
        for tid,rule in nodes().items():
            reply=response(self.breakthrough(system,rule['realm'],tid,1),0x1b38)
            self.assertEqual(struct.unpack_from('>iBi',reply,12),(0,1,tid))
        training=store.state.cultivation['fusion']['training']
        self.assertEqual(len(training['breakthroughs']),108)
        self.assertEqual([row for row in store.state.items if row.template_id==33350011],[])
        rows=sources(training,165)
        self.assertEqual(len(resonance()),37)
        self.assertEqual(len(rows),108+108+37)
        def source(tid):
            return next(row for row in rows if row['row_id']==tid)
        self.assertEqual(source(401010001)['primary'][3:5],[102,102])
        self.assertEqual(source(401010101)['fight'][37],135)
        self.assertEqual(source(402010001)['fight'][37],96)
        stats=realm_records(training,165)
        self.assertEqual([spent for _,spent in stats.values()],[30000]*3+[45000]*3+[60000]*3)
        query=response(system.handle_request(0x1b31,frame(0x1b31,b'\0')),0x1b32)
        cpu=CPU(query[8:]);cpu.reg['r8']=3;self.assertEqual(cpu.run(0x3cbddd0),(0,len(query)-8))
        self.assertEqual(cpu.read(OUTPUT+49,1),1)
        self.assertEqual(cpu.read(OUTPUT+54,4),8)
        self.assertEqual(cpu.read(OUTPUT+4+0x1d+0x10f,8),30000)
        self.assertEqual(PurchaseStore(store.path,ACTOR,self.catalog.policies).state.cultivation,store.state.cultivation)

    def test_original_shop_breakthrough_resonance_and_relogin(self):
        from build_full_attr_cache_probe import build_cache_sync
        from native_role_store import save_roles
        import test_native_market as market
        case=SessionFixture();case.setUp();self.addCleanup(case.tearDown)
        role=dict(case.session.roles.roles[0],career=5,level=165)
        save_roles(case.root/'offline_roles.json',[role])
        session=case.fresh();case.login(session);case.select(session,role)
        actor=role['actor_id'];mall=session.active[2];store=mall.store
        proposed=copy.deepcopy(store.state)
        free=[s for s in range(proposed.bag_slots) if (2,s) not in mall.items.bag.items]
        proposed.items.extend([NormalItem(33350031,proposed.next_guid,480,free[0]),
                               NormalItem(33361050,proposed.next_guid+1,1,free[1],flags=1)])
        proposed.next_guid+=2
        store._commit(proposed);mall._restore()
        wallet=dict(store.state.wallets)
        session.handle_request(0x37de,market.group([4411],actor=actor))
        buy=frame(0x37de,struct.pack('>BQIiI',2,0,4411,201104,16),actor=actor)
        self.assertEqual(market.error(session.handle_request(0x37de,buy)),0)
        self.assertEqual(next(i.count for i in store.state.items if i.template_id==33350011 and i.flags==1),16)
        raw=use_request(tick=100,actor=actor,slot=free[1],batch=1,indices=(),amounts=())
        session.handle_request(0x3e80,raw)
        for node in (10101,10102):
            raw=frame(0x1b33,struct.pack('>iii',1,node,25),actor=actor)
            self.assertEqual(struct.unpack_from('>iii',response(session.handle_request(0x1b33,raw),0x1b34),12),(0,100,node))
        fight=list(session.profile['fight'])
        first=frame(0x1b37,struct.pack('>iiB',1,10101,1),actor=actor)
        replies=session.handle_request(0x1b37,first)
        self.assertEqual(struct.unpack_from('>iBi',response(replies,0x1b38),12),(0,1,10101))
        self.assertEqual(session.profile['fight'][37],fight[37]+124)
        self.assertEqual(session.profile['fight'][39],fight[39])
        second=frame(0x1b37,struct.pack('>iiB',1,10102,1),actor=actor)
        replies=session.handle_request(0x1b37,second)
        result=response(replies,0x1b38)
        self.assertEqual(struct.unpack_from('>iBi',result,12),(0,1,10102))
        cpu=CPU(result[8:]);cpu.reg['r8']=3;self.assertEqual(cpu.run(0x3cbddd0),(0,len(result)-8))
        self.assertEqual(session.profile['fight'][37],fight[37]+220)
        self.assertEqual(session.profile['fight'][39],fight[39]+72)
        self.assertIn(build_cache_sync(session.profile['primary_cache'],session.profile['fight']),replies)
        self.assertFalse(any(i.template_id in (33350031,33350011) for i in store.state.items))
        self.assertEqual(store.state.wallets,wallet)
        cold=case.fresh();case.login(cold);case.select(cold,role)
        self.assertEqual(cold.profile['fight'],session.profile['fight'])
