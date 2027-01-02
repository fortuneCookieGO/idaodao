"""Replay native role flows against temporary stores, never the live save files."""
from pathlib import Path
from dataclasses import replace
import shutil,struct,sys,tempfile,unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import native_gameplay as gameplay
import career_session as career_session_module
from career_profiles import load_profiles
from career_session import create_career_handlers
from build_create_role_probe import Reader,cs,records_from_file
from build_scene_probe import decode_scene
from build_full_attr_cache_probe import read_scene_attributes,build_cache_sync
from native_role_protocol import decode_create_request,decode_login_response
from native_role_store import save_roles
from skill_protocol import decode_learn_all
from skillbar_protocol import decode_config_payload
from native_growth_profile import compose_profile
from types import SimpleNamespace
from native_items import NormalItem
import partner_protocol
import child_protocol

HERE=Path(__file__).resolve().parents[1]
CANDIDATE=HERE/'player_speed_candidate.dat'
RECORDS=records_from_file(CANDIDATE)
from native_items import EquipmentItem
PROFILES={c:compose_profile(p,SimpleNamespace(cultivation={},shenbing={'rows':{},'qls_enabled':0,'last_toggle':0},achievements={},equipped=[EquipmentItem(guid=100+j,**i) for j,i in enumerate(p['equipment'])])) for c,p in load_profiles().items()}
def captured(mid,d):return next(p for m,dr,p in RECORDS if m==mid and dr==d)
def request(mid,body):return struct.pack('>II',28+len(body),mid)+bytes(16)+struct.pack('>I',mid)+body
def op(p):return int.from_bytes(p[4:8],'big')
def puppet_packets(packets):return [p for p in packets if op(p)==0xda3 and p[22]==9]
def partner_record_projection(session,partner_id,progression):
    return dict(id=partner_id,level=progression['level'],exp=progression['exp'],
        meridian_level=progression['adv_level'],acupoint_idx=progression['adv_progress'],
        unlocked=1,attrib_updated=1,zhanli=4567,prime_attrs=[(0,28.,25.2)],
        second_attrs=[(17,125.5,110.25)],equip=[0,0,0,0],friendly=progression['friendly'],
        last_dispatch=progression['last_dispatch'],npc_rid=20211003,
        advanced=progression['advanced'],advanced_quality=0,expedition_zhanli=789)
def partner_request(mid,actor,body):
    return struct.pack('>IIQQI',28+len(body),mid,1,actor,mid)+body

class CareerSessionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        for filename in ('skills_candidate.187.bin','skills_bar_candidate.343.bin',
                         'static/feature_resources/runtime_20261029_103807/skills.json'):
            target=self.root/filename;target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(HERE/filename,target)
        self.patch=patch.object(gameplay,'HERE',self.root);self.patch.start()
        self.events=[];self.session=self.fresh()
        self.uid=decode_create_request(captured(0x2f8,1))['uid']
        self.login(self.session)
    def tearDown(self):self.patch.stop();self.tmp.cleanup()
    def fresh(self):
        return create_career_handlers(CANDIDATE,lambda *a,**kw:self.events.append((a,kw)),
            partner_record_projection=partner_record_projection)[0]
    def login(self,session):return decode_login_response(session.handle_request(0x2e4,captured(0x2e4,1))[0])
    def select(self,session,role):
        return session.handle_request(0x320,request(0x320,struct.pack('>IQ',self.uid,role['actor_id'])+cs(b'')+bytes(8)))
    def create(self,career):
        original=decode_create_request(captured(0x2f8,1))['model']
        # A second valid model with a zero-length optional sub-array.
        model=original[:136]+bytes(4)+original[-124:]
        body=struct.pack('>I',self.uid)+cs(('测试'+str(career)).encode())+model+struct.pack('>ii',0,career)+bytes(8)
        self.session.handle_request(0x2f8,request(0x2f8,body))
        return self.session.roles.roles[-1]
    def assert_packets(self,packets,role):
        profile=PROFILES[role['career']];rid=role['actor_id']
        for p in packets:self.assertEqual(int.from_bytes(p[:4],'big'),len(p))
        scene=next(p for p in packets if op(p)==0x3fd);decoded=decode_scene(scene)
        self.assertEqual((decoded['uid'],decoded['actor'],decoded['career'],decoded['name'],decoded['initial_name']),
                         (self.uid,rid,role['career'],role['name'],role['name']))
        r=Reader(scene);r.take(32);r.string();start=r.pos
        # Reader.model consumes the complete variable-length native model.
        r.model();end=r.pos
        self.assertEqual(scene[start:end],bytes.fromhex(role['model']))
        self.assertEqual(decoded['power_points'],profile['powers'])
        self.assertEqual(read_scene_attributes(scene),(profile['primary'],profile['fight']))
        self.assertEqual(next(p for p in packets if op(p)==0x515),build_cache_sync(profile['primary_cache'],profile['fight']))
        learned=next(p for p in packets if op(p)==0x187);actor,entries=decode_learn_all(learned)
        self.assertEqual(actor,rid);self.assertEqual([s.skill_id for s in entries],profile['skills'])
        rows={row['id']:row for row in profile['resources']['rows']}
        self.assertEqual([s.group_id for s in entries],[rows[s.skill_id]['group_at8'] for s in entries])
        bars=decode_config_payload(next(p for p in packets if op(p)==0x343)[12:])['bars']
        self.assertEqual(bars[0],(1,[(s,3) for s in profile['main_slots']]+[(0,0)]*(30-len(profile['main_slots']))))
        for sid in profile['main_slots']:self.assertIn(sid,{s.group_id for s in entries})
        power_packets=[p for p in packets if op(p)==0xda3]
        self.assertGreaterEqual(len(power_packets),3)
        for p in power_packets:self.assertEqual(int.from_bytes(p[12:20],'big'),rid)
        for p in power_packets:
            if p[22]!=26:continue
            mask,n=struct.unpack_from('>IB',p,23);indices=[i for i in range(15) if mask&(1<<i)]
            self.assertEqual(n,len(indices));self.assertEqual(len(p),28+8*n)
            powers={i:struct.unpack_from('>ii',p,28+8*j) for j,i in enumerate(indices)}
            expected={i:(v,v) for i,v in enumerate(profile['powers']) if i in (0,1) or v>0}
            # 3FD current4 remains0; the native absolute sync now carries its
            # separate original maximum without granting a login refill.
            expected[4]=(0,profile['fight'][64])
            self.assertEqual(powers,expected)
        equipment=[]
        for p in packets:
            if op(p)!=0x3e82:continue
            count=int.from_bytes(p[13:17],'big');offset=17
            for _ in range(count):
                position,container,kind=struct.unpack_from('>HBB',p,offset)
                tid=int.from_bytes(p[offset+5:offset+9],'big')
                if kind==1:equipment.append((tid,position,container))
                offset+={0:43,1:78,2:66}[kind]
            self.assertEqual(offset,len(p))
        self.assertEqual(equipment,[(e['template_id'],e['position'],1) for e in profile['equipment']])
    def test_rank_actor_detail_queries_return_local_names_levels_and_careers(self):
        from social_actor_protocol import QUERY_REQ, QUERY_RSP

        first = self.create(2)
        second = self.create(1)
        callback = struct.pack('<ii', 0x10, 0)
        body = (struct.pack('>iQQi', 2, first['actor_id'], second['actor_id'], len(callback))
                + callback)
        reply, = self.session.handle_request(
            QUERY_REQ, partner_request(QUERY_REQ, second['actor_id'], body))

        self.assertEqual(op(reply), QUERY_RSP)
        self.assertEqual(struct.unpack_from('>i', reply, 12)[0], 2)
        record_offset = 16
        for role in (first, second):
            name = role['name'].encode('utf-8')
            record_size = 297 + 2 * len(name)
            record = reply[record_offset:record_offset + record_size]
            self.assertEqual(struct.unpack_from('>Q', record, 4)[0], role['actor_id'])
            self.assertEqual(struct.unpack_from('>i', record, 17 + len(name))[0], role['career'])
            self.assertEqual(struct.unpack_from('>i', record, 25 + len(name))[0], role['level'])
            second_name = 60 + len(name)
            name_size = struct.unpack_from('>I', record, second_name)[0]
            self.assertEqual(record[second_name + 4:second_name + 3 + name_size], name)
            record_offset += record_size
        self.assertEqual(reply[record_offset:], struct.pack('>i', len(callback)) + callback)

    def test_rank_actor_detail_query_without_callback_returns_requested_role(self):
        from social_actor_protocol import QUERY_REQ, QUERY_RSP

        first = self.create(2)
        second = self.create(1)
        body = struct.pack('>iQi', 1, first['actor_id'], 0)
        reply, = self.session.handle_request(
            QUERY_REQ, partner_request(QUERY_REQ, second['actor_id'], body))

        self.assertEqual(op(reply), QUERY_RSP)
        self.assertEqual(struct.unpack_from('>i', reply, 12)[0], 1)
        self.assertEqual(struct.unpack_from('>Q', reply, 16 + 4)[0], first['actor_id'])
        record_size = 297 + 2 * len(first['name'].encode('utf-8'))
        self.assertEqual(reply[16 + record_size:], struct.pack('>i', 0))

    def test_new_role_seeds_gem_locks_without_touching_existing_saves(self):
        import copy
        from jingmai_catalog import initial_gem_unlocked_locks,gem_slot_locks
        from native_mall_catalog import MallCatalog
        from native_purchase_store import PurchaseStore,transaction_lock

        locks=list(initial_gem_unlocked_locks())
        self.assertEqual(locks,sorted(gem_slot_locks().values()))
        from native_longzhu import normalize as normalize_longzhu
        import native_langwen
        role=self.create(2)
        old_role=self.create(3)
        role_path=self.root/f'role_inventory_{role["actor_id"]}.mall.json'
        old_path=self.root/f'role_inventory_{old_role["actor_id"]}.mall.json'
        self.assertTrue(role_path.is_file() and old_path.is_file())

        # Simulate an existing save written before this change: no initial gem locks or Langwen sockets.
        old_store=PurchaseStore(old_path,old_role['actor_id'],MallCatalog().policies)
        old_longzhu=normalize_longzhu({},old_role['career'])
        with transaction_lock(old_store):
            draft=copy.deepcopy(old_store.state);draft.cultivation['jingmai']={}
            draft.cultivation['longzhu']=copy.deepcopy(old_longzhu)
            old_store._commit(draft)

        session=self.fresh();self.login(session);self.select(session,role)
        self.assertEqual(session.active[2].store.state.cultivation['jingmai'],
                         {'unlocked_locks':locks})
        self.assertEqual(session.active[2].store.state.cultivation['xinfa'],{})
        langwen=session.active[2].store.state.cultivation['longzhu']
        opened=[[[position,0]for position in range(5)]for _ in range(13)]
        self.assertEqual([row['langwen']for row in langwen['slots']],opened)
        self.assertEqual(sum(len(row['langwen'])for row in langwen['slots']),65)
        self.assertEqual(langwen['langwen']['schemes'],[dict(name='方案一',slots=opened)])
        self.assertEqual((langwen['langwen']['bag'],langwen['langwen']['selected']),([],0))
        native_langwen.state(langwen)
        body=struct.pack('>III',session.travel.location['map_id'],0,0)
        packets=session.handle_request(0xd47,partner_request(0xd47,role['actor_id'],body))
        mids=[op(p) for p in packets]
        self.assertIn(0x4589,mids);self.assertIn(0x1d79,mids)
        self.assertLess(mids.index(0x4589),mids.index(0x1d79))
        info=packets[mids.index(0x4589)]
        offset=12+5+2+4+len('经脉一'.encode())+1+4+16
        mask=info[offset:offset+160]
        for lock_id in locks:
            bit=lock_id-1
            self.assertTrue(mask[bit//8]&(1<<(bit%8)),lock_id)
        bit=200-1
        self.assertFalse(mask[bit//8]&(1<<(bit%8)))

        old_session=self.fresh();self.login(old_session);self.select(old_session,old_role)
        self.assertEqual(old_session.active[2].store.state.cultivation['jingmai'],{})
        old_state=old_session.active[2].store.state.cultivation['longzhu']
        self.assertEqual(old_state,old_longzhu)
        self.assertNotIn('langwen',old_state)
        import json
        saved=json.loads(old_path.read_bytes())['cultivation']
        self.assertEqual(saved['jingmai'],{})
        self.assertEqual(saved['longzhu'],old_longzhu)

    def test_bingdi_dual_idle_slots_require_learned_books_and_restore_after_login(self):
        import copy
        from fashion_dual_idle import SET, RESULT, SYNC
        from test_skill_books import use

        role=self.session.roles.roles[0]
        actor=role['actor_id']
        self.select(self.session,role)

        def ready(session):
            body=struct.pack('>III',session.travel.location['map_id'],0,0)
            return session.handle_request(0xd47,partner_request(0xd47,actor,body))

        def expected(slots):
            return struct.pack(f'>QI{len(slots)}I',actor,len(slots),*slots)

        def set_slots(session,slots,*,owner=actor):
            body=struct.pack(f'>{len(slots)+1}I',len(slots),*slots)
            return session.handle_request(SET,partner_request(SET,owner,body))

        def check(out,result,slots):
            self.assertEqual([op(p) for p in out],[RESULT,SYNC])
            self.assertEqual((out[0][12:],out[1][12:]),(struct.pack('>i',result),expected(slots)))

        initial=ready(self.session)
        self.assertEqual([p[12:] for p in initial if op(p)==SYNC],[expected(())])
        check(set_slots(self.session,(332000150,)),-1,())
        mall=self.session.active[2]
        for flow,book in enumerate((2470087,2470088,2470089),1):
            draft=copy.deepcopy(mall.store.state)
            draft.items=[NormalItem(book,88,1,0,flags=1)]
            mall.store._commit(draft);mall._restore()
            result=self.session.handle_request(0x3e80,use(actor=actor,flow=flow))
            self.assertIn(0x187,map(op,result))

        slots=(332000152,332000150,332000151)
        check(set_slots(self.session,slots),0,slots)
        saved=mall.store.path.read_bytes()
        self.assertEqual(set_slots(self.session,(),owner=actor+1),[])
        check(set_slots(self.session,(332000149,)),-1,slots)
        malformed=partner_request(SET,actor,struct.pack('>II',2,332000150))
        check(self.session.handle_request(SET,malformed),-1,slots)
        with patch.object(mall.store,'_commit',side_effect=OSError('unavailable')) as commit:
            check(set_slots(self.session,slots),0,slots)
            commit.assert_not_called()
            check(set_slots(self.session,(332000151,)),-1,slots)
            commit.assert_called_once()
        self.assertEqual(mall.store.path.read_bytes(),saved)
        self.session.close()

        resumed=self.fresh();self.addCleanup(resumed.close)
        self.login(resumed);self.select(resumed,role)
        self.assertEqual([p[12:] for p in ready(resumed) if op(p)==SYNC],[expected(slots)])
        check(set_slots(resumed,()),0,())

    def test_fashion_idle_slots_restore_saved_order_and_keep_dual_idle_separate(self):
        import copy
        import fashion_dual_idle as dual_idle
        import fashion_idle_slots as idle
        from emulate_empty_actor import CPU, OUTPUT, STREAM
        from test_skill_books import use

        role = self.session.roles.roles[0]
        actor = role['actor_id']
        self.select(self.session, role)

        def decode(packet):
            cpu = CPU(packet[12:])
            cpu.reg.update(rdx=op(packet), r8=STREAM)
            self.assertEqual(cpu.run(0x3bbb3c0), (0, len(packet) - 12))
            return cpu

        def ready(session):
            body = struct.pack('>III', session.travel.location['map_id'], 0, 0)
            packets = session.handle_request(0xd47, partner_request(0xd47, actor, body))
            return [packet for packet in packets if op(packet) == idle.SYNC]

        def query(session, opcode):
            request = partner_request(opcode, actor, bytes(4))
            reply, = session.handle_request(opcode, request)
            self.assertEqual(op(reply), opcode + 1)
            cpu = decode(reply)
            self.assertEqual(cpu.read(OUTPUT, 4), 0)
            count = cpu.read(OUTPUT + 4, 4)
            return [cpu.read(OUTPUT + 8 + 4 * i, 4) for i in range(count)]

        def change(session, opcode, slots, owner=actor):
            body = struct.pack(f'>{1 + len(slots)}I', len(slots), *slots)
            return session.handle_request(opcode, partner_request(opcode, owner, body))

        def check(packet, slots):
            cpu = decode(packet)
            self.assertEqual(cpu.read(OUTPUT, 8), actor)
            self.assertEqual(cpu.read(OUTPUT + 8, 4), len(slots))
            self.assertEqual([cpu.read(OUTPUT + 12 + 4 * i, 4) for i in range(len(slots))], slots)

        def result(packets, code, slots):
            self.assertEqual([op(packet) for packet in packets], [idle.RESULT, idle.SYNC])
            self.assertEqual(decode(packets[0]).read(OUTPUT, 4), code & 0xffffffff)
            check(packets[1], slots)

        self.assertEqual(ready(self.session), [])
        self.assertEqual(query(self.session, idle.QUERY), [])
        result(change(self.session, idle.SET, [20200774]), -1, [0])
        mall = self.session.active[2]
        for flow, tid in enumerate((2020010, 2020074, 2020022, 18069, 2470087), 1):
            draft = copy.deepcopy(mall.store.state)
            draft.items = [NormalItem(tid, 88, 1, 0, flags=1)]
            mall.store._commit(draft)
            mall._restore()
            self.assertIn(0x187, map(op, self.session.handle_request(0x3e80, use(actor=actor, flow=flow))))

        slots = [20201266, 0, 20200774]
        result(change(self.session, idle.SET, slots), 0, slots)
        result(change(self.session, idle.SET, [20200806]), -1, slots)
        result(change(self.session, idle.SET, [202114674]), -1, slots)
        result(change(self.session, idle.SET, [332000150]), -1, slots)
        result(change(self.session, idle.SET, [0] * 4), -1, slots)
        self.assertEqual(change(self.session, idle.SET, [], owner=actor + 1), [])
        malformed = partner_request(idle.SET, actor, struct.pack('>II', 2, 20200774))
        result(self.session.handle_request(idle.SET, malformed), -1, slots)
        change(self.session, dual_idle.SET, [332000150])
        disk = mall.store.path.read_bytes()
        with patch.object(mall.store, '_commit', side_effect=OSError('unavailable')) as write:
            result(change(self.session, idle.SET, slots), 0, slots)
            write.assert_not_called()
            result(change(self.session, idle.SET, []), -1, slots)
            write.assert_called_once()
        self.assertEqual(mall.store.path.read_bytes(), disk)
        self.session.close()

        resumed = self.fresh()
        self.addCleanup(resumed.close)
        self.login(resumed)
        self.select(resumed, role)
        restored, = ready(resumed)
        check(restored, slots)
        self.assertEqual(query(resumed, idle.QUERY), slots)
        self.assertEqual(query(resumed, dual_idle.QUERY), [332000150])

        result(change(resumed, idle.SET, []), 0, [0])
        self.assertEqual(query(resumed, idle.QUERY), [0])
        self.assertEqual(resumed.active[2].store.state.skill_books['dual_idle'], [332000150])

    def test_all_fourteen_profiles_have_consistent_native_packets(self):
        self.assertEqual(set(PROFILES),set(range(14)))
        baseline=dict(self.session.roles.roles[0])
        for career in PROFILES:
            with self.subTest(career=career):
                role=dict(baseline,career=career,actor_id=baseline['actor_id']+100+career,name='职业'+str(career))
                save_roles(self.root/'offline_roles.json',[role]);session=self.fresh();self.login(session)
                self.assert_packets(self.select(session,role),role)
    def test_mall_identity_reset_medicine_is_used_from_third_reset(self):
        from copy import deepcopy
        from identity_protocol import decode_snapshot
        from static.test_native_gifts import request as bag_use
        from static.test_native_mall import request as mall_order

        shutil.copyfile(HERE/'offline_identity_rules.json', self.root/'offline_identity_rules.json')
        role = dict(self.session.roles.roles[0], career=5, level=130)
        save_roles(self.root/'offline_roles.json', [role])
        actor = role['actor_id']

        def send(mid, sequence, body):
            packet = struct.pack('>IIQQI', 28 + len(body), mid, sequence, actor, mid) + body
            return session.handle_request(mid, packet)

        def enter():
            self.login(session)
            self.select(session, role)
            send(0xd47, 701, struct.pack('>III', session.travel.location['map_id'], 0, 0))
            self.assertIsNotNone(session.identity)
            return session.active[2].store

        def result(packets, mid):
            return struct.unpack_from('>i', next(packet for packet in packets if op(packet) == mid), 12)[0]

        def count():
            return sum(item.count for item in store.state.items if item.template_id == 9554010)

        def choose(sequence):
            self.assertEqual(result(send(0xc27, sequence, b'\x08\x01'), 0xc28), 0)

        def reset(sequence):
            return send(0xc29, sequence, b'\x08')

        session = self.fresh()
        store = enter()
        proposed = deepcopy(store.state)
        proposed.wallets['bound_silver'] = 600000
        proposed.identity['core']['talent_exp']['exp'] = 60000
        store._commit(proposed)
        session.active[2]._restore()
        balances = dict(store.state.wallets)
        for sequence, commodity, currency in ((702, 83, 0), (703, 131, 1)):
            order = mall_order([(commodity, 1, 8800, currency)], tick=sequence, actor=actor)
            self.assertEqual(result(session.handle_request(0x3a6b, order), 0x3a6c), 0)
        self.assertEqual(count(), 2)
        self.assertEqual(store.state.wallets['points'], balances['points']-8800)
        self.assertEqual(store.state.wallets['bound_points'], balances['bound_points']-8800)

        item = next(item for item in store.state.items if item.template_id == 9554010)
        before = store.path.read_bytes()
        session.handle_request(0x3e80, bag_use(704, item.position, actor))
        self.assertEqual(store.path.read_bytes(), before)
        for ordinal, silver in ((1, 500000), (2, 0)):
            choose(704 + ordinal*2)
            self.assertEqual(result(reset(705 + ordinal*2), 0xc2a), 0)
            self.assertEqual((store.state.identity['core']['reset_times'], count()), (ordinal, 2))
            self.assertEqual(store.state.wallets['bound_silver'], silver)

        choose(710)
        learned = next(packet for packet in send(0xc4f, 711, bytes((8, 16, 1))) if op(packet) == 0xc50)
        self.assertEqual(struct.unpack('>BBBi', learned[12:]), (8, 16, 1, 0))
        core = store.state.identity['core']
        self.assertEqual(core['identities'][0]['consume_exp'], 15200)
        self.assertEqual(core['talent_exp']['exp'], 44800)
        before = store.path.read_bytes()
        wallets = dict(store.state.wallets)
        with patch('native_inventory_store.atomic_replace', side_effect=OSError('isolated identity reset failure')):
            with self.assertRaisesRegex(OSError, 'isolated identity reset failure'):
                reset(712)
        self.assertEqual(store.path.read_bytes(), before)
        packets = reset(712)
        self.assertEqual(result(packets, 0xc2a), 0)
        third = decode_snapshot(next(packet for packet in packets if op(packet) == 0xc3c))
        self.assertEqual((third['reset_times'], third['identities'][0]['identity_id'], count()), (3, 0, 1))
        self.assertEqual((third['talent_exp']['exp'], third['talent_exp']['cost_exp']), (60000, 0))
        self.assertEqual(store.state.wallets, wallets)
        before = store.path.read_bytes()
        self.assertEqual(result(reset(712), 0xc2a), 0)
        self.assertEqual(store.path.read_bytes(), before)

        session = self.fresh()
        store = enter()
        self.assertEqual((store.state.identity['core']['reset_times'], count()), (3, 1))
        choose(713)
        self.assertEqual(result(reset(714), 0xc2a), 0)
        choose(715)
        before = store.path.read_bytes()
        self.assertLess(result(reset(716), 0xc2a), 0)
        self.assertEqual(store.path.read_bytes(), before)
        self.assertEqual((store.state.identity['core']['reset_times'], count()), (4, 0))
        self.assertEqual(store.state.wallets, wallets)

    def test_bound_lingshi_draw_then_equip_through_coordinator(self):
        from datetime import datetime
        from mall_period_policy import LOCAL_TIME
        from native_fitting_lottery import BOUND_LINGSHI_WEIGHTS
        role=dict(self.session.roles.roles[0],career=5,level=160)
        save_roles(self.root/'offline_roles.json',[role]);session=self.fresh();self.login(session)
        self.select(session,role)
        mall=session.active[2];store=mall.store
        now=datetime(2026,11,18,14,tzinfo=LOCAL_TIME).timestamp()
        store.wall_clock=lambda:now;session.fitting_lottery.clock=lambda:now
        actor=role['actor_id'];before=dict(store.state.wallets)
        buy=struct.pack('>BiiiiB',0,1,10660,1,1980,1)+bytes(5)+struct.pack('>ii',-1,0)
        packets=session.handle_request(0x3a6b,partner_request(0x3a6b,actor,buy))
        self.assertIn(0x3a6c,{op(p) for p in packets})
        self.assertEqual(store.state.wallets,dict(before,bound_points=before['bound_points']-1980))
        awards={item.template_id:item for item in store.state.items if item.template_id in (3333041,1000929)}
        self.assertEqual({tid:(item.count,item.flags) for tid,item in awards.items()},{3333041:(1,1),1000929:(1,1)})
        use=struct.pack('>BBHBIHHHi',3,2,awards[1000929].position,0,0,1,0,0,77)
        session.handle_request(0x3e80,partner_request(0x3e80,actor,use))
        self.assertEqual(store.state.wallets['bound_silver'],before.get('bound_silver',0)+1000000)
        self.assertTrue(all(i.template_id!=1000929 for i in store.state.items))
        session.fitting_lottery.randbelow=lambda n:sum(BOUND_LINGSHI_WEIGHTS[:3])
        packets=session.handle_request(0x68b2,partner_request(0x68b2,actor,struct.pack('>iii',7,13,0)))
        result=next(p for p in packets if op(p)==0x68b3)
        self.assertEqual(struct.unpack_from('>5i',result,12),(0,7,13,0,1))
        guid=struct.unpack_from('>Q',result,60)[0]
        item=next(i for i in store.state.items if i.guid==guid)
        self.assertEqual(item.template_id,4020507)
        self.assertTrue({0x3e82,0x68b1}<={op(p) for p in packets})
        body=struct.pack('>BBHBHHi',1,2,item.position,52,0,0,44)
        session.handle_request(0x3e80,partner_request(0x3e80,actor,body))
        moved=next(i for i in store.state.equipped if i.guid==guid)
        self.assertEqual((moved.container,moved.position,moved.lingshi),(52,0,item.lingshi))
        self.assertTrue(all(i.template_id!=3333041 for i in store.state.items))

    def test_mall_luck_coins_exchange_and_settle_high_grade_lingshi_mix_after_relogin(self):
        from copy import deepcopy
        import lingshi_protocol as wire
        from native_fitting_lottery import BOUND_LINGSHI_WEIGHTS
        from native_lingshi_catalog import tables, enum_quality
        from native_lingshi_mix import COIN, composition_weights
        from original_bag_layout import allocation_slots
        from static.mall.emulate_empty_actor import CPU
        from static.test_native_mall import request as checkout
        from static.test_native_market import error as market_error, group

        role = dict(self.session.roles.roles[0], career=5, level=160)
        actor = role['actor_id']
        save_roles(self.root/'offline_roles.json', [role])
        session = self.fresh()
        self.login(session)
        self.select(session, role)
        session.handle_request(0xd47,partner_request(0xd47,actor,
            struct.pack('>III',session.travel.location['map_id'],0,0)))
        mall = session.active[2]
        store = mall.store
        state = deepcopy(store.state)
        state.wallets.update(points=500000, bound_points=500000)
        store._commit(state)
        mall._restore()
        now = store.wall_clock()
        store.wall_clock = lambda: now
        tick = 100

        def raw(mid, body):
            nonlocal tick
            tick += 1
            return struct.pack('>IIQQI', 28+len(body), mid, tick, actor, mid)+body

        def send(mid, body):
            return session.handle_request(mid, raw(mid, body))

        def packet(packets, mid):
            return next(p for p in packets if op(p)==mid)

        def status(packets, mid, offset=12):
            return struct.unpack_from('>i',packet(packets,mid),offset)[0]

        def count(tid):
            return sum(i.count for i in store.state.items if i.template_id==tid)

        cart = [(10651,3,86400,0),(10902,3,86400,0),(10652,3,50400,0),(10660,2,3960,1)]
        self.assertEqual(status(session.handle_request(0x3a6b,checkout(cart,tick=1,actor=actor)),0x3a6c),0)
        session.gifts.clock = lambda: float(tick)
        for tid in (2491279,2491410,2491280):
            for _ in range(3):
                gift = next(i for i in store.state.items if i.template_id==tid)
                use = struct.pack('>BBHBIHHHi',3,2,gift.position,0,0,1,0,0,tick)
                self.assertEqual(status(send(0x3e80,use),0x3e81,13),0,self.events[-3:])
        self.assertEqual(count(1801578),210)

        session.fitting_lottery.clock = lambda: now
        session.handle_request(0x37de,group([4278],sequence=200,actor=actor))
        buy = raw(0x37de,struct.pack('>BQIiI',2,0,4278,24506,40))
        self.assertEqual(market_error(session.handle_request(0x37de,buy)),0,self.events[-3:])
        self.assertEqual((count(1801578),count(COIN)),(70,40))
        paid = store.path.read_bytes()
        self.assertEqual(market_error(session.handle_request(0x37de,buy)),0)
        self.assertEqual(store.path.read_bytes(),paid)

        session.fitting_lottery.randbelow = lambda n:sum(BOUND_LINGSHI_WEIGHTS[:3])
        parents = []
        for _ in range(2):
            reply = packet(send(0x68b2,struct.pack('>iii',7,13,0)),0x68b3)
            guid, = struct.unpack_from('>Q',reply,60)
            parents.append(next(i for i in store.state.items if i.guid==guid))
        self.assertTrue(all(i.template_id==4020507 and i.flags==1 for i in parents))
        qualities = {int(r['iEntryId']):enum_quality(r['eEntryQuality'],True) for r in tables()['LingshiEntryTable']}
        self.assertTrue(all(sum(qualities[e['id']]==4 for e in i.lingshi['entries'])==1 for i in parents))
        self.assertEqual(composition_weights((0,1),(0,1),0),(((0,1),8000),((0,2),2000)))
        self.assertEqual(composition_weights((0,1),(0,1),40),(((0,1),0),((0,2),10000)))

        left,right = (i.position for i in parents)
        saved = store.path.read_bytes()
        self.assertLess(status(send(wire.MIX_REQ,struct.pack('>IIi',left,right,41)),wire.MIX_NTF),0)
        self.assertEqual(store.path.read_bytes(),saved)
        begin = raw(wire.MIX_REQ,struct.pack('>IIi',left,right,40))
        with patch('native_inventory_store.atomic_replace',side_effect=OSError('isolated mix disk failure')):
            self.assertLess(status(session.handle_request(wire.MIX_REQ,begin),wire.MIX_NTF),0)
        self.assertEqual(store.path.read_bytes(),saved)
        self.assertNotIn('27305',store.state.achievements.get('counters',{}))
        replies = session.handle_request(wire.MIX_REQ,begin)
        offer = packet(replies,wire.MIX_NTF)
        self.assertEqual(struct.unpack_from('>ii',offer,12),(0,4020507))
        self.assertEqual(store.state.achievements['counters']['27305'],1)
        condition=next(p for p in session.achievements.sync(force=True)
                       if op(p)==0x1d6c and struct.unpack_from('>I',p,12)[0]==27305)
        self.assertEqual(struct.unpack_from('>I',condition,20)[0],1)
        self.assertEqual(CPU(offer[12:]).run(0x3b54c70),(0,len(offer)-12))
        pending = store.state.cultivation['lingshi']['pending_mix']
        for choice in pending['choices']:
            self.assertEqual((len(choice['entries']),sum(qualities[e['id']]==4 for e in choice['entries'])),(5,2))
            self.assertGreater(choice['lingli'],0)
        self.assertEqual(count(COIN),0)
        self.assertTrue(all(i.guid not in {p.guid for p in parents} for i in store.state.items))
        saved = store.path.read_bytes()
        replay = packet(session.handle_request(wire.MIX_REQ,begin),0x207f)
        self.assertEqual(replay,wire.data(store.state.cultivation['lingshi']))
        self.assertEqual(store.path.read_bytes(),saved)
        self.assertEqual(store.state.achievements['counters']['27305'],1)

        session = self.fresh()
        self.login(session)
        self.select(session,role)
        store = session.active[2].store
        restored = packet(send(0x207e,bytes(4)),0x207f)
        self.assertEqual(restored,replay)
        self.assertEqual(CPU(restored[12:]).run(0x3b55990),(0,len(restored)-12))
        self.assertEqual(store.state.cultivation['lingshi']['pending_mix'],pending)
        room = deepcopy(store.state)
        occupied = {item.position for item in room.items if item.container==2}
        filler = set()
        for position in allocation_slots(1801578,room.bag_slots):
            if position not in occupied:
                filler.add(room.next_guid)
                room.items.append(NormalItem(1801578,room.next_guid,1,position,flags=1))
                room.next_guid += 1
        store._commit(room)
        session.active[2]._restore()
        full = store.path.read_bytes()
        confirm = raw(wire.MIX_CFM,struct.pack('>i',1))
        self.assertLess(status(session.handle_request(wire.MIX_CFM,confirm),wire.MIX_RSP),0)
        self.assertEqual(store.path.read_bytes(),full)
        room = deepcopy(store.state)
        room.items = [item for item in room.items if item.guid not in filler]
        store._commit(room)
        session.active[2]._restore()
        saved = store.path.read_bytes()
        with patch('native_inventory_store.atomic_replace',side_effect=OSError('isolated mix confirmation disk failure')):
            self.assertLess(status(session.handle_request(wire.MIX_CFM,confirm),wire.MIX_RSP),0)
        self.assertEqual(store.path.read_bytes(),saved)
        replies = session.handle_request(wire.MIX_CFM,confirm)
        ack = packet(replies,wire.MIX_RSP)
        ret,guid = struct.unpack_from('>iQ',ack,12)
        self.assertEqual(ret,0)
        item = next(i for i in store.state.items if i.guid==guid)
        self.assertEqual((item.template_id,item.flags,item.lingshi),(4020507,1,pending['choices'][1]))
        self.assertNotIn('pending_mix',store.state.cultivation['lingshi'])
        self.assertEqual(store.state.achievements['counters']['27305'],1)
        saved = store.path.read_bytes()
        self.assertEqual(packet(session.handle_request(wire.MIX_CFM,confirm),wire.MIX_RSP),ack)
        self.assertEqual(store.path.read_bytes(),saved)
        coin_count = count(COIN)
        self.assertEqual(coin_count,0)
        session = self.fresh()
        self.login(session)
        self.select(session,role)
        store = session.active[2].store
        restored = [i for i in (*store.state.items,*store.state.equipped)
                    if type(i) is EquipmentItem and
                    (i.template_id,i.flags,i.lingshi)==(4020507,1,pending['choices'][1])]
        self.assertEqual(len(restored),1)
        self.assertEqual(restored[0].guid,guid)
        self.assertNotIn('pending_mix',store.state.cultivation['lingshi'])
        self.assertEqual(sum(i.count for i in store.state.items if i.template_id==COIN),coin_count)
        send(0x3e80,struct.pack('>BBHBHHi',1,2,item.position,52,0,0,44))
        worn = next(i for i in store.state.equipped if i.guid==guid)
        self.assertEqual((worn.container,worn.position,worn.lingshi),(52,0,pending['choices'][1]))

    def test_point_lingshi_checkout_draw_identify_refine_equip_through_coordinator(self):
        from datetime import datetime
        from mall_period_policy import LOCAL_TIME
        from native_fitting_lottery import POINT_LINGSHI_WEIGHTS
        from native_lingshi_catalog import tables, enum_quality

        role = dict(self.session.roles.roles[0], career=5, level=160)
        actor = role['actor_id']
        save_roles(self.root/'offline_roles.json', [role])
        session = self.fresh()
        self.login(session)
        self.select(session, role)
        session.handle_request(0xd47,partner_request(0xd47,actor,
            struct.pack('>III',session.travel.location['map_id'],0,0)))
        mall = session.active[2]
        store = mall.store
        now = datetime(2026, 11, 19, 14, tzinfo=LOCAL_TIME).timestamp()
        store.wall_clock = lambda: now
        session.fitting_lottery.clock = lambda: now
        before = dict(store.state.wallets)
        starting_fight = session.profile['fight']

        def send(mid, body):
            return session.handle_request(mid, partner_request(mid, actor, body))

        buy = struct.pack('>BiiiiB', 0, 1, 10661, 1, 1980, 0) + bytes(5) + struct.pack('>ii', -1, 0)
        self.assertIn(0x3a6c, {op(p) for p in send(0x3a6b, buy)})
        awards = {item.template_id: item for item in store.state.items if item.template_id in (3333042,1000929)}
        self.assertEqual({tid:(item.count,item.flags) for tid,item in awards.items()}, {3333042:(1,1),1000929:(1,1)})
        self.assertEqual(store.state.wallets, dict(before, points=before['points']-1980))
        use = struct.pack('>BBHBIHHHi', 3, 2, awards[1000929].position, 0, 0, 1, 0, 0, 77)
        send(0x3e80, use)
        self.assertEqual(store.state.wallets['bound_silver'], before.get('bound_silver',0)+1000000)

        session.fitting_lottery.randbelow = lambda n: sum(POINT_LINGSHI_WEIGHTS[:11])
        packets = send(0x68b2, struct.pack('>iii', 8, 15, 0))
        result = next(p for p in packets if op(p) == 0x68b3)
        self.assertEqual(struct.unpack_from('>5i', result, 12), (0, 8, 15, 0, 1))
        guid, = struct.unpack_from('>Q', result, 60)
        item = next(i for i in store.state.items if i.guid == guid)
        self.assertEqual((item.template_id, item.flags, item.lingshi['identified'], item.lingshi['entries']),
                         (4020509, 0, 0, []))
        self.assertTrue({0x3e82,0x68b1} <= {op(p) for p in packets})
        self.assertFalse(any(i.template_id == 3333042 for i in store.state.items))

        identify = struct.pack('>3i', item.position, 0, 1)
        ack = next(p for p in send(0x2070, identify) if op(p) == 0x2071)
        self.assertEqual(struct.unpack_from('>4i', ack, 12), (0, item.position, 0, 1))
        item = next(i for i in store.state.items if i.guid == guid)
        self.assertEqual((item.flags, item.lingshi['identified']), (1, 1))
        entry_quality = {int(r['iEntryId']): enum_quality(r['eEntryQuality'], True) for r in tables()['LingshiEntryTable']}
        qualities = [entry_quality[e['id']] for e in item.lingshi['entries']]
        self.assertEqual((len(qualities), qualities.count(4), qualities.count(5)), (5, 1, 1))
        self.assertGreater(item.lingshi['lingli'], 0)

        body = struct.pack('>BBHBHHi', 1, 2, item.position, 52, 0, 0, 44)
        send(0x3e80, body)
        worn = next(i for i in store.state.equipped if i.guid == guid)
        self.assertEqual((worn.container, worn.position, worn.lingshi), (52, 0, item.lingshi))
        self.assertGreater(session.profile['fight'], starting_fight)

        buy_five = struct.pack('>BiiiiB', 0, 1, 10661, 5, 9900, 0) + bytes(5) + struct.pack('>ii', -1, 0)
        self.assertIn(0x3a6c, {op(p) for p in send(0x3a6b, buy_five)})
        self.assertEqual(store.state.wallets['points'],before['points']-11880)
        session.fitting_lottery.randbelow = lambda n: 0
        result = next(p for p in send(0x68b2,struct.pack('>iii',8,16,0)) if op(p) == 0x68b3)
        self.assertEqual(struct.unpack_from('>5i',result,12),(0,8,16,0,5))
        material, = [i for i in store.state.items if i.template_id == 3333021]
        self.assertEqual((material.count,material.flags),(50,0))
        refine = struct.pack('>iiB',52,0,0)
        with patch.object(store,'_commit',side_effect=OSError('disk full')):
            ack = next(p for p in send(0x2076,refine) if op(p) == 0x2077)
        self.assertLess(struct.unpack_from('>i',ack,12)[0],0)
        self.assertNotIn('27306',store.state.achievements.get('counters',{}))
        self.assertEqual(next(i for i in store.state.items if i.template_id == 3333021).count,50)
        self.assertNotIn('pending_refine',store.state.cultivation['lingshi'])
        ack = next(p for p in send(0x2076,refine) if op(p) == 0x2077)
        self.assertEqual(struct.unpack_from('>i',ack,12),(0,))
        self.assertEqual(store.state.achievements['counters']['27306'],1)
        condition=next(p for p in session.achievements.sync(force=True)
                       if op(p)==0x1d6c and struct.unpack_from('>I',p,12)[0]==27306)
        self.assertEqual(struct.unpack_from('>I',condition,20)[0],1)
        self.assertEqual(next(i for i in store.state.items if i.template_id == 3333021).count,20)
        ack = next(p for p in send(0x2078,struct.pack('>iiB',52,0,1)) if op(p) == 0x2079)
        self.assertEqual(struct.unpack_from('>i',ack,12),(0,))
        self.assertEqual(store.state.achievements['counters']['27306'],1)
        self.assertNotIn(0x2077,{op(p) for p in send(0x2076,refine)})
        self.assertEqual(next(i for i in store.state.items if i.template_id == 3333021).count,20)

        buy_two = struct.pack('>BiiiiB', 0, 1, 10661, 2, 3960, 0) + bytes(5) + struct.pack('>ii', -1, 0)
        self.assertIn(0x3a6c, {op(p) for p in send(0x3a6b,buy_two)})
        gift, = [i for i in store.state.items if i.template_id == 1000929]
        self.assertEqual(gift.count,7)
        use = struct.pack('>BBHBIHHHi',3,2,gift.position,0,0,7,0,0,78)
        send(0x3e80,use)
        self.assertEqual(store.state.wallets['bound_silver'],before.get('bound_silver',0)+8_000_000)
        for activity, config, index, quality, target, material_id in (
                (13,25,1,2,4,3333005), (18,35,2,3,8,3333009)):
            session.fitting_lottery.randbelow = lambda n: sum(POINT_LINGSHI_WEIGHTS[:index])
            draw = next(p for p in send(0x68b2,struct.pack('>iii',activity,config,0)) if op(p) == 0x68b3)
            self.assertEqual(struct.unpack_from('>i',draw,12),(0,))
            material, = [i for i in store.state.items if i.template_id == material_id]
            self.assertEqual((material.count,material.flags),(3,0))
            reply = next(p for p in send(0x206c,struct.pack('>BBBi',1,quality,target,1)) if op(p) == 0x206d)
            self.assertEqual(struct.unpack_from('>ii',reply,12),(0,1),self.events[-4:])
            created_guid, = struct.unpack_from('>Q',reply,20)
            created = next(i for i in store.state.items if i.guid == created_guid)
            templates = {int(row['iItemId']): row for row in tables()['LingshiTable']}
            actual_quality = enum_quality(templates[created.template_id]['eQualityType'])
            self.assertIn(actual_quality,(2,3) if quality==2 else (3,))
            self.assertNotIn('27301',store.state.achievements.get('counters',{}))
            self.assertEqual((created.flags,created.lingshi['identified']),(1,int(actual_quality==2)))
            self.assertFalse(any(i.template_id == material_id for i in store.state.items))
        reloaded = self.fresh()
        self.login(reloaded)
        self.select(reloaded,role)
        worn = next(i for i in reloaded.active[2].store.state.equipped if i.guid == guid)
        self.assertGreater(worn.lingshi['refine'],0)
        self.assertEqual(worn.flags,1)

    def test_paid_lingshi_identify_uses_only_silver_and_is_idempotent(self):
        import copy
        from dataclasses import replace
        from datetime import datetime
        from mall_period_policy import LOCAL_TIME
        from native_fitting_lottery import POINT_LINGSHI_WEIGHTS

        role = dict(self.session.roles.roles[0],career=5,level=160)
        save_roles(self.root/'offline_roles.json',[role])
        session=self.fresh()
        self.login(session)
        self.select(session,role)
        mall=session.active[2]
        store=mall.store
        actor=role['actor_id']
        now=datetime(2026,11,19,14,tzinfo=LOCAL_TIME).timestamp()
        store.wall_clock=lambda:now
        session.fitting_lottery.clock=lambda:now
        def send(mid,body):
            return session.handle_request(mid,partner_request(mid,actor,body))
        def identify(raw):
            reply=next(p for p in session.handle_request(0x2070,raw) if op(p)==0x2071)
            return struct.unpack_from('>4i',reply,12)

        buy=struct.pack('>BiiiiB',0,1,10661,1,1980,0)+bytes(5)+struct.pack('>ii',-1,0)
        self.assertIn(0x3a6c,{op(p) for p in send(0x3a6b,buy)})
        session.fitting_lottery.randbelow=lambda n:sum(POINT_LINGSHI_WEIGHTS[:11])
        draw=next(p for p in send(0x68b2,struct.pack('>iii',8,15,0)) if op(p)==0x68b3)
        self.assertEqual(struct.unpack_from('>i',draw,12),(0,))
        guid,=struct.unpack_from('>Q',draw,60)
        raw_item=next(i for i in store.state.items if i.guid==guid)
        self.assertEqual((raw_item.template_id,raw_item.flags),(4020509,0))
        raw=partner_request(0x2070,actor,struct.pack('>iii',raw_item.position,1416,5))

        funded=copy.deepcopy(store.state)
        funded.wallets['silver']=99_999_999
        funded.wallets['bound_silver']=110_000_000
        store._commit(funded)
        original_bytes=store.path.read_bytes()
        self.assertLess(identify(raw)[0],0)
        self.assertEqual(store.path.read_bytes(),original_bytes)

        funded=copy.deepcopy(store.state)
        funded.wallets['silver']+=1
        store._commit(funded)
        original_bytes=store.path.read_bytes()
        with patch.object(store,'_commit',side_effect=OSError('disk full')):
            self.assertLess(identify(raw)[0],0)
        self.assertEqual(store.path.read_bytes(),original_bytes)
        self.assertEqual(identify(raw),(0,raw_item.position,1416,5))
        self.assertEqual(store.state.wallets['silver'],0)
        self.assertEqual(store.state.wallets['bound_silver'],110_000_000)
        found=next(i for i in store.state.items if i.guid==guid)
        self.assertEqual(found.flags,1)
        self.assertIn(1416,{part['id'] for part in found.lingshi['entries']})
        saved=store.path.read_bytes()
        self.assertEqual(identify(raw),(0,raw_item.position,1416,5))
        self.assertEqual(store.path.read_bytes(),saved)
        reloaded=self.fresh()
        self.login(reloaded)
        self.select(reloaded,role)
        self.assertEqual(next(i for i in reloaded.active[2].store.state.items if i.guid==guid),found)

        def reidentify(old_entry,new_entry):
            body=struct.pack('>Iii',raw_item.position,old_entry,new_entry)
            raw=partner_request(0x2080,actor,body)
            packet=next(p for p in session.handle_request(0x2080,raw) if op(p)==0x2081)
            return struct.unpack_from('>iI',packet,12)

        ext=copy.deepcopy(found.lingshi)
        ext['refine']=31
        next(part for part in ext['entries'] if part['id']==1416)['refine']=17
        funded=copy.deepcopy(store.state)
        index=next(i for i,item in enumerate(funded.items) if item.guid==guid)
        funded.items[index]=replace(found,lingshi=ext)
        funded.wallets['silver']=149_999_999
        funded.wallets['bound_silver']=160_000_000
        store._commit(funded)
        saved=store.path.read_bytes()
        self.assertLess(reidentify(1416,1436)[0],0)
        self.assertEqual(store.path.read_bytes(),saved)
        funded=copy.deepcopy(store.state)
        funded.wallets['silver']+=1
        store._commit(funded)
        saved=store.path.read_bytes()
        for old_entry,new_entry in ((1416,1416),(1416,1426),(1436,1416),(1416,1315)):
            self.assertLess(reidentify(old_entry,new_entry)[0],0)
            self.assertEqual(store.path.read_bytes(),saved)
        with patch.object(store,'_commit',side_effect=OSError('disk full')):
            self.assertLess(reidentify(1416,1436)[0],0)
        self.assertEqual(store.path.read_bytes(),saved)
        self.assertEqual(reidentify(1416,1436),(0,raw_item.position))
        changed=next(i for i in store.state.items if i.guid==guid)
        expected=copy.deepcopy(ext)
        next(part for part in expected['entries'] if part['id']==1416)['id']=1436
        expected['lingli']=changed.lingshi['lingli']
        self.assertEqual(changed,replace(found,lingshi=expected))
        self.assertEqual(store.state.wallets['silver'],0)
        self.assertEqual(store.state.wallets['bound_silver'],160_000_000)
        saved=store.path.read_bytes()
        self.assertEqual(reidentify(1416,1436),(0,raw_item.position))
        self.assertEqual(store.path.read_bytes(),saved)
        unchanged=self.fresh()
        self.login(unchanged)
        self.select(unchanged,role)
        self.assertEqual(next(i for i in unchanged.active[2].store.state.items if i.guid==guid),changed)

    def test_mall_jingwei_batch_import_through_role_coordinator(self):
        import copy
        from native_jingwei_catalog import tables

        role=dict(self.session.roles.roles[0],career=5,level=160)
        save_roles(self.root/'offline_roles.json',[role])
        session=self.fresh();self.login(session);self.select(session,role)
        mall=session.active[2];store=mall.store
        actor=role['actor_id']

        sequence=0

        def send(mid,body):
            nonlocal sequence
            sequence+=1
            raw=struct.pack('>IIQQI',28+len(body),mid,sequence,actor,mid)+body
            return session.handle_request(mid,raw)

        def item_request(item,count,callback):
            body=struct.pack('>BBHBIHHHi',3,2,item.position,0,0,count,0,0,callback)
            return partner_request(0x3e80,actor,body)

        def use_results(raw):
            packets=session.handle_request(0x3e80,raw)
            result=next(packet for packet in packets if op(packet)==0x3e81)
            return struct.unpack_from('>BiIi',result,12),packets

        before=store.state.wallets['points']
        body=struct.pack('>BiiiiB',0,1,10532,1,29800,0)+bytes(5)+struct.pack('>ii',-1,0)
        send(0x3a6b,body)
        self.assertEqual(store.state.wallets['points'],before-29800)
        gift=next(item for item in store.state.items if item.template_id==2491149)
        self.assertEqual(use_results(item_request(gift,1,10))[0],(3,0,2491149,10))
        star=next(item for item in store.state.items if item.template_id==45002801)
        self.assertEqual((star.count,star.flags),(5,1))

        before=store.path.read_bytes()
        self.assertLess(use_results(item_request(star,6,11))[0][1],0)
        self.assertEqual(store.path.read_bytes(),before)
        raw=item_request(star,5,12)
        with patch.object(store,'_commit',side_effect=OSError('disk full')):
            self.assertLess(use_results(raw)[0][1],0)
        self.assertEqual(store.path.read_bytes(),before)
        result,packets=use_results(raw)
        self.assertEqual(result,(3,0,45002801,12))
        used=next(packet for packet in packets if op(packet)==0x3e84)
        self.assertEqual(struct.unpack_from('>iiB',used,12),(45002801,5,1))
        self.assertIn(0x8a18,{op(packet) for packet in packets})
        self.assertEqual(store.state.cultivation['jingwei']['bag']['2801'],5)
        self.assertFalse(any(item.guid==star.guid for item in store.state.items))
        saved=store.path.read_bytes()
        self.assertEqual(use_results(raw)[0],result)
        self.assertEqual(store.path.read_bytes(),saved)

        funded=copy.deepcopy(store.state)
        free=(pos for pos in range(funded.bag_slots) if (2,pos) not in mall.items.bag.items)
        pieces=[]
        for piece in range(2001,2801,100):
            template=45000000+piece
            clicked=NormalItem(template,funded.next_guid,count=3,position=next(free),flags=1)
            other=NormalItem(template,funded.next_guid+1,count=2,position=next(free),flags=0)
            funded.items.extend((clicked,other))
            funded.next_guid+=2
            pieces.append((piece,clicked,other))
        store._commit(funded);mall._restore()
        for piece,clicked,other in pieces:
            self.assertEqual(use_results(item_request(clicked,2,piece))[0],(3,0,clicked.template_id,piece))
            self.assertEqual(store.state.cultivation['jingwei']['bag'][str(piece)],2)
            self.assertEqual(next(item for item in store.state.items if item.guid==clicked.guid).count,1)
            self.assertEqual(next(item for item in store.state.items if item.guid==other.guid),other)
            self.assertEqual(use_results(item_request(other,1,piece+1))[0],(3,0,other.template_id,piece+1))
            self.assertEqual(store.state.cultivation['jingwei']['bag'][str(piece)],3)

        current=store.state.cultivation['jingwei']
        types={'CHESS_TYPE_ATTACK':'CHESS_SLOT_TYPE_ATTACK','CHESS_TYPE_DEFEND':'CHESS_SLOT_TYPE_DEFEND',
               'CHESS_TYPE_XINGYUAN':'CHESS_SLOT_TYPE_CENTER'}
        resources=tables()
        board_ids={board['id'] for board in current['boards']}
        for piece in range(2001,2802,100):
            cfg=next(row for row in resources['ChessPieceCfgTable'] if int(row['iID'])==piece)
            slot=next(row for row in resources['ChessBoardSlotCfgTable']
                      if int(row['iBoardId']) in board_ids and row['eSlotType']==types[cfg['eChessType']]
                      and not int(row.get('iLocked',0)) and int(row['iOpenLv'])<=role['level'])
            board,col,rank=int(slot['iBoardId']),int(slot['iCol'])-1,int(slot['iRow'])-1
            bag=store.state.cultivation['jingwei']['bag']
            bag_index=sorted(map(int,bag)).index(piece)
            mounted=send(0x19ff,struct.pack('>8i',board,col,rank,bag_index,piece,0,0,0))
            self.assertIn(0x1a00,{op(packet) for packet in mounted})
            now=store.state.cultivation['jingwei']
            self.assertEqual(next(b for b in now['boards'] if b['id']==board)['slots'][rank*5+col],piece)
            unmounted=send(0x1a01,struct.pack('>3i',board,col,rank))
            self.assertIn(0x1a02,{op(packet) for packet in unmounted})
            now=store.state.cultivation['jingwei']
            self.assertEqual(next(b for b in now['boards'] if b['id']==board)['slots'][rank*5+col],0)
            self.assertEqual(now['bag'],bag)
        saved=store.state.cultivation['jingwei']
        reloaded=self.fresh();self.login(reloaded);self.select(reloaded,role)
        self.assertEqual(reloaded.active[2].store.state.cultivation['jingwei'],saved)

    def test_mall_bound_gems_and_stone_mothers_through_role_coordinator(self):
        import copy

        role=dict(self.session.roles.roles[0],career=5,level=160)
        save_roles(self.root/'offline_roles.json',[role])
        session=self.fresh();self.login(session);self.select(session,role)
        mall=session.active[2];store=mall.store
        actor=role['actor_id']
        from jingmai_catalog import initial_gem_unlocked_locks
        self.assertEqual(store.state.cultivation['jingmai'],
                         {'unlocked_locks':list(initial_gem_unlocked_locks())})
        sequence=0

        def request_packet(mid,body):
            nonlocal sequence
            sequence+=1
            return struct.pack('>IIQQI',28+len(body),mid,sequence,actor,mid)+body

        def send(mid,body):
            return session.handle_request(mid,request_packet(mid,body))

        def check(packets,mid,offset=12):
            reply=next(packet for packet in packets if op(packet)==mid)
            self.assertEqual(struct.unpack_from('>i',reply,offset),(0,))
            return reply

        def bag_item(tid):
            return next(item for item in store.state.items if item.template_id==tid and item.flags==1)

        def use(tid):
            item=bag_item(tid)
            body=struct.pack('>BBHBIHHHi',3,2,item.position,0,0,1,0,0,tid)
            return send(0x3e80,body)

        starting=store.state.wallets['bound_points']
        for cid,price,gift in ((421,12800,1400040),(541,25800,2490059)):
            buy=struct.pack('>BiiiiB',0,1,cid,1,price,1)+bytes(5)+struct.pack('>ii',-1,0)
            send(0x3a6b,buy)
            starting-=price
            self.assertEqual(store.state.wallets['bound_points'],starting)
            check(use(gift),0x3e81,13)
        self.assertEqual((bag_item(131203).count,bag_item(130903).count,bag_item(140102).count),(1,1,90))

        attack=(110603,110903,110101,110102,110103,110201,110202,110203)
        prime=(130903,131203,131303,130101,130102,130103,130201,130202)
        defend=(120603,120803,120903)
        funded=copy.deepcopy(store.state)
        funded.wallets['xiuwei']=1000000
        free=(pos for pos in range(funded.bag_slots) if (2,pos) not in mall.items.bag.items)
        for tid in (*attack,*prime,*defend,140103):
            if tid in (131203,130903):continue
            funded.items.append(NormalItem(tid,funded.next_guid,count=1,position=next(free),flags=1))
            funded.next_guid+=1
        store._commit(funded);mall._restore()

        groups={}
        for tid in (*attack,*prime,*defend,140102,140103):
            before={g['position'] for g in store.state.cultivation['jingmai'].get('gems',[])}
            check(use(tid),0x3e81,13)
            new,=(g for g in store.state.cultivation['jingmai']['gems'] if g['position'] not in before)
            self.assertTrue(new['bound'])
            groups[tid]=new['position']
            if tid!=140102:
                self.assertFalse(any(item.template_id==tid for item in store.state.items))
        self.assertEqual(bag_item(140102).count,89)

        check(send(0x458c,struct.pack('>BBBBH',0,3,0,0,0)),0x458d)

        def placed(tid,slot):
            result=send(0x458e,struct.pack('>BHBB',0,groups[tid],3,slot))
            check(result,0x458f)
            self.assertEqual(next(g for g in store.state.cultivation['jingmai']['gems']
                                  if g['position']==groups[tid])['attachments'][0],[3,slot])

        for i,tid in enumerate(attack,1):placed(tid,i)
        for i,tid in enumerate(prime):placed(tid,16-i)
        for tid in defend:
            placed(tid,17)
            check(send(0x4590,bytes([3,17])),0x4591)

        target=groups[131203]
        self.assertEqual(next(g for g in store.state.cultivation['jingmai']['gems']
                              if g['position']==target)['exp'],12000)
        mother=bag_item(140102)
        upgrade=struct.pack('>7H',target,2,groups[140102],groups[140103],1,mother.position,2)
        raw=request_packet(0x45a7,upgrade)
        saved=store.path.read_bytes()
        with patch.object(store,'_commit',side_effect=OSError('disk full')):
            failed=session.handle_request(0x45a7,raw)
            self.assertLess(struct.unpack_from('>i',next(p for p in failed if op(p)==0x45a8),12)[0],0)
        self.assertEqual(store.path.read_bytes(),saved)
        packets=session.handle_request(0x45a7,raw)
        check(packets,0x45a8)
        mids=[op(p) for p in packets]
        self.assertLess(mids.index(0x4598),mids.index(0x4589))
        current=store.state.cultivation['jingmai']
        self.assertFalse({groups[140102],groups[140103]}&{gem['position'] for gem in current['gems']})
        gem=next(g for g in current['gems'] if g['position']==target)
        self.assertEqual((gem['exp'],gem['level'],gem['attachments'][0],gem['bound']),(142000,3,[3,15],True))
        self.assertEqual(bag_item(140102).count,87)
        saved=store.path.read_bytes()
        check(session.handle_request(0x45a7,raw),0x45a8)
        self.assertEqual(store.path.read_bytes(),saved)

        reloaded=self.fresh();self.login(reloaded);self.select(reloaded,role)
        self.assertEqual(reloaded.active[2].store.state.cultivation['jingmai'],current)

    def test_paper_zoo_purchase_opens_remaining_books_and_learns_them(self):
        import copy
        from fashion_fold_cloud_resources import PROPS,RHINO

        role=dict(self.session.roles.roles[0],career=5,level=160)
        save_roles(self.root/'offline_roles.json',[role])
        session=self.fresh();self.login(session);self.select(session,role)
        mall=session.active[2];store=mall.store;actor=role['actor_id']

        def use(template,sequence):
            item=next(i for i in store.state.items if i.template_id==template)
            body=struct.pack('>BBHBIHHHi',3,2,item.position,0,0,1,0,0,sequence)
            raw=partner_request(0x3e80,actor,body)
            out=session.handle_request(0x3e80,raw)
            reply=next(p for p in out if op(p)==0x3e81)
            self.assertEqual(struct.unpack_from('>i',reply,13),(0,))

        old=copy.deepcopy(store.state)
        slot=next(s for s in range(old.bag_slots) if (2,s) not in mall.items.bag.items)
        old.items.append(NormalItem(2020052,old.next_guid,count=1,position=slot,flags=1))
        old.next_guid+=1
        store._commit(old);mall._restore()
        self.assertNotIn(RHINO,session.profile["skills"])
        use(2020052,10)
        self.assertIn(RHINO,session.profile["skills"])
        self.assertEqual(store.state.skill_books['literal']['items'],[2020052])
        self.assertIn(20201206,session.profile['_literal_book_skills'])
        amount=store.state.wallets['bound_points']
        buy=struct.pack('>BiiiiB',0,1,9669,3,8400,1)+bytes(5)+struct.pack('>ii',-1,0)
        session.handle_request(0x3a6b,partner_request(0x3a6b,actor,buy))
        self.assertEqual(store.state.wallets['bound_points'],amount-8400)
        with patch.object(session.gifts,'randbelow',return_value=0):
            for i in range(3):
                use(2491003,20+i)
                use(2020053+i,30+i)
        learned=store.state.skill_books['literal']['items']
        self.assertEqual(learned,list(range(2020052,2020056)))
        self.assertEqual(set(PROPS)&set(session.profile['_literal_book_skills']),set(PROPS))
        self.assertEqual({i.template_id for i in store.state.items if 182589<=i.template_id<=182592},
                         {182590,182591,182592})
        for index, blueprint in enumerate((182590,182591,182592),start=40):
            use(blueprint,index)
        self.assertEqual(store.state.furniture,{3022:0,3023:0,3024:0})
        reloaded=self.fresh();self.login(reloaded);self.select(reloaded,role)
        self.assertEqual(reloaded.active[2].store.state.skill_books['literal']['items'],learned)
        self.assertEqual(reloaded.active[2].store.state.furniture,{3022:0,3023:0,3024:0})
        self.assertEqual(set(PROPS)&set(reloaded.profile['_literal_book_skills']),set(PROPS))
        self.assertIn(RHINO,reloaded.profile['skills'])

    def test_summer_balloon_checkout_draw_and_learn_through_role_coordinator(self):
        from gift_nonrepeat_rules import SUMMER_BALLOONS

        role = dict(self.session.roles.roles[0], career=5, level=160)
        save_roles(self.root / 'offline_roles.json', [role])
        session = self.fresh()
        self.login(session)
        self.select(session, role)
        store = session.active[2].store
        actor = role['actor_id']
        now = store.mono_clock()
        store.mono_clock = session.gifts.clock = lambda: now
        before = dict(store.state.wallets)

        def result(replies, message, offset):
            reply = next(packet for packet in replies if op(packet) == message)
            return struct.unpack_from('>i', reply, offset)[0]

        def use(template, sequence):
            item = next(i for i in store.state.items if i.template_id == template)
            body = struct.pack('>BBHBIHHHi', 3, 2, item.position, 0, 0, 1, 0, 0, sequence)
            raw = partner_request(0x3e80, actor, body)
            self.assertEqual(result(session.handle_request(0x3e80, raw), 0x3e81, 13), 0)
            saved = store.path.read_bytes()
            self.assertEqual(result(session.handle_request(0x3e80, raw), 0x3e81, 13), 0)
            self.assertEqual(store.path.read_bytes(), saved, (template, sequence))

        body = bytes(1) + struct.pack('>i', 2)
        body += struct.pack('>iiiB', 9731, 4, 35200, 0)
        body += struct.pack('>iiiB', 9732, 1, 12800, 1)
        body += bytes(5) + struct.pack('>ii', -1, 0)
        buy = partner_request(0x3a6b, actor, body)
        self.assertEqual(result(session.handle_request(0x3a6b, buy), 0x3a6c, 12), 0)
        observed = dict(before, points=before['points'] - 35200, bound_points=before['bound_points'] - 12800)
        self.assertEqual(store.state.wallets, observed)
        bounds = []

        def draw(total):
            bounds.append(total)
            return 0

        books = (2020066, 2020065, 2020067, 2020068, 2020072)
        unique_skills = {20201248, 20201247, 20201249, 20201250, 20201255}
        with patch.object(session.gifts, 'randbelow', side_effect=draw):
            for index, book in enumerate(books):
                now += 1
                use(SUMMER_BALLOONS, 200 + index)
                held, = (i for i in store.state.items if i.template_id == book)
                self.assertEqual((held.count, held.flags), (1, 1))
                use(book, 210 + index)
        self.assertEqual(bounds, [100, 80, 60, 40, 20])
        self.assertFalse(any(i.template_id == SUMMER_BALLOONS for i in store.state.items))
        self.assertEqual(store.state.wallets, observed)
        self.assertTrue(unique_skills | {20201254} <= set(session.profile['_literal_book_skills']))
        resumed = self.fresh()
        self.login(resumed)
        self.select(resumed, role)
        self.assertEqual(resumed.active[2].store.state.skill_books['literal']['items'], sorted(books))
        self.assertTrue(unique_skills | {20201254} <= set(resumed.profile['_literal_book_skills']))

    def test_mall_seasonal_medal_cutoffs_protect_wallet_and_existing_items(self):
        import copy
        from datetime import datetime
        from medal_calendar import SEASON_ENDED,catalogue
        from native_purchase_store import Offer

        role=dict(self.session.roles.roles[0],career=5,level=200)
        save_roles(self.root/'offline_roles.json',[role])
        session=self.fresh()
        self.login(session)
        self.select(session,role)
        mall=session.active[2]
        store=mall.store
        actor=role['actor_id']
        now=datetime.fromisoformat('2026-11-19T08:40:00+08:00').timestamp()
        store.wall_clock=lambda:now
        windows,products=catalogue()
        entries=sorted(products.items())
        active={100012,100013,99949}
        self.assertEqual({p for p,tid in entries if windows[tid][0]<=now<windows[tid][1]},active)
        for start in range(0,len(entries),8):
            group=entries[start:start+8]
            state=copy.deepcopy(store.state)
            state.items=[i for i in state.items if i.template_id not in windows]
            for product,tid in group:
                store._deliver(state,Offer(f'medal.fixture.{product}',tid,1,'points',0,1),1)
            store._commit(state)
            mall._restore()
            saved=store.path.read_bytes()
            for product,tid in group:
                row=mall.catalog.products[product]
                body=struct.pack('>BiiiiB',0,1,product,1,row['effective_base_price'],row['currency_id'])
                body+=bytes(5)+struct.pack('>ii',-1,0)
                packets=session.handle_request(0x3a6b,partner_request(0x3a6b,actor,body))
                result=next(p for p in packets if op(p)==0x3a6c)
                self.assertEqual(struct.unpack_from('>i',result,12),(-68520,))
                notice='该战令需通过道聚城原购买入口，本次未扣款。' if product in active else '该商品售卖期已结束。'
                self.assertTrue(any(notice.encode() in p for p in packets),product)
                item=next(i for i in store.state.items if i.template_id==tid)
                self.assertEqual(item.expire_time,int(now)+604800)
                if product not in active:
                    use=struct.pack('>BBHBIHHHi',3,2,item.position,0,0,1,0,0,product)
                    packets=session.handle_request(0x3e80,partner_request(0x3e80,actor,use))
                    result=next(p for p in packets if op(p)==0x3e81)
                    self.assertEqual(struct.unpack_from('>i',result,13),(-120008,))
                    self.assertTrue(any(SEASON_ENDED.encode() in p for p in packets),tid)
                self.assertEqual(store.path.read_bytes(),saved)
                self.assertIn(item,store.state.items)

    def test_mall_existing_medal_unlocks_and_native_level_claims(self):
        import copy
        from datetime import datetime
        import medal_protocol as medal
        from medal_calendar import SEASON_ENDED
        from native_medals import seasons
        from native_purchase_store import Offer
        from static.mall.verify_medal_protocol_20261112 import decode,OUTPUT

        role=dict(self.session.roles.roles[0],career=5,level=200)
        save_roles(self.root/'offline_roles.json',[role])
        session=self.fresh()
        self.login(session)
        self.select(session,role)
        store=session.active[2].store
        actor=role['actor_id']
        now=datetime.fromisoformat('2026-11-19T08:40:00+08:00').timestamp()
        store.wall_clock=lambda:now
        proposed=copy.deepcopy(store.state)
        for tid,count in ((2460281,2),(2460282,2),(2460283,2)):
            store._deliver(proposed,Offer(f'fixture.medal.{tid}',tid,1,'points',0,1),count)
        store._commit(proposed)
        session.active[2]._restore()

        def use(tid,callback):
            item=next(i for i in store.state.items if i.template_id==tid)
            body=struct.pack('>BBHBIHHHi',3,2,item.position,0,0,1,0,0,callback)
            return partner_request(0x3e80,actor,body)

        def pack_request(mid,fields,fmt):
            return partner_request(mid,actor,struct.pack('>'+fmt,*fields))

        def query(session, sid,mid,*,xp,paid,elite,claims):
            reply,=session.handle_request(medal.QUERY_REQ,pack_request(medal.QUERY_REQ,(sid,mid),'ii'))
            cpu=decode(reply[12:],medal.QUERY_RSP)
            self.assertEqual([cpu.read(OUTPUT+4*i,4) for i in range(6)],[sid,mid,0,sid,mid,xp])
            self.assertEqual((cpu.read(OUTPUT+24,1),cpu.read(OUTPUT+12+0x58a,1)),(paid,elite))
            self.assertEqual(cpu.read(OUTPUT+26,4),claims)

        def claim_packet(sid,mid,level,flags):
            return pack_request(medal.REWARD_REQ,(sid,mid,level,*flags),'iiiBBB')

        def claim(sid,mid,level,flags,error=0,session=session):
            packets=session.handle_request(medal.REWARD_REQ,claim_packet(sid,mid,level,flags))
            reply=next(p for p in packets if op(p)==medal.REWARD_RSP)
            cpu=decode(reply[12:],medal.REWARD_RSP)
            self.assertEqual([cpu.read(OUTPUT+4*i,4) for i in range(4)],[sid,mid,error&0xffffffff,level])
            return packets

        query(session,37,0,xp=0,paid=0,elite=0,claims=0)
        first=use(2460281,91)
        saved=store.path.read_bytes()
        with patch('native_inventory_store.atomic_replace',side_effect=OSError('medal unlock save failed')):
            io_failed = session.handle_request(0x3e80,first)
            self.assertEqual([int.from_bytes(packet[4:8], 'big') for packet in io_failed], [0x3e81])
            self.assertEqual(int.from_bytes(io_failed[0][13:17], 'big', signed=True), -120008)
        self.assertEqual(store.path.read_bytes(),saved)
        self.assertEqual(store.state.medals,{})
        for callback,tid in enumerate((2460281,2460282,2460283),91):
            request=use(tid,callback)
            packets=session.handle_request(0x3e80,request)
            self.assertEqual(struct.unpack_from('>i',next(p for p in packets if op(p)==0x3e81),13),(0,))
            self.assertTrue(any(op(p)==medal.QUERY_RSP for p in packets))
            self.assertEqual(sum(i.count for i in store.state.items if i.template_id==tid),1)
            saved=store.path.read_bytes()
            session.handle_request(0x3e80,request)
            self.assertEqual(store.path.read_bytes(),saved)
            rejected=session.handle_request(0x3e80,use(tid,callback+100))
            self.assertEqual(struct.unpack_from('>i',next(p for p in rejected if op(p)==0x3e81),13),(-120008,))
            self.assertEqual(store.path.read_bytes(),saved)
            if tid==2460281:
                query(session,37,0,xp=0,paid=1,elite=0,claims=0)
                claim(37,0,1,(1,0,0),-120008)
        query(session,37,0,xp=1000,paid=1,elite=1,claims=0)
        query(session,1012,1001,xp=1000,paid=1,elite=0,claims=0)
        claim(37,0,11,(1,1,1),-120008)
        claim(1012,1001,1,(0,0,1),-120008)
        claim(1012,1001,6,(1,1,0),-120008)

        balances=dict(store.state.wallets)
        saved=store.path.read_bytes()
        with patch('native_inventory_store.atomic_replace',side_effect=OSError('medal reward save failed')):
            with self.assertRaisesRegex(OSError,'medal reward save failed'):
                claim(37,0,1,(1,1,1))
        self.assertEqual(store.path.read_bytes(),saved)
        claim(37,0,1,(1,1,1))
        self.assertEqual(store.state.wallets['bound_silver'],balances['bound_silver']+100000)
        self.assertEqual(store.state.wallets['bound_points'],balances['bound_points']+9800)
        saved=store.path.read_bytes()
        claim(37,0,1,(1,1,1))
        self.assertEqual(store.path.read_bytes(),saved)
        for level in range(2,11):
            claim(37,0,level,(1,1,1))
        for level in range(1,6):
            claim(1012,1001,level,(1,1,0))
        self.assertEqual(store.state.medals['37.0']['claimed'],{str(i):7 for i in range(1,11)})
        self.assertEqual(store.state.medals['1012.1001']['claimed'],{str(i):3 for i in range(1,6)})
        cold=self.fresh()
        self.login(cold)
        self.select(cold,role)
        cold_store=cold.active[2].store
        cold_store.wall_clock=lambda:now
        query(cold,37,0,xp=1000,paid=1,elite=1,claims=10)
        query(cold,1012,1001,xp=1000,paid=1,elite=0,claims=5)
        saved=cold_store.path.read_bytes()
        claim(37,0,1,(1,1,1),session=cold)
        self.assertEqual(cold_store.path.read_bytes(),saved)
        now=seasons()['37.0']['window'][1]
        claim(37,0,1,(1,0,0),session=cold)
        packets=cold.handle_request(0x3e80,use(2460282,200))
        self.assertTrue(any(SEASON_ENDED.encode() in p for p in packets))
        self.assertEqual(cold_store.path.read_bytes(),saved)

    def test_mall_rare_estate_furniture_debits_vitality_and_materials_atomically(self):
        from copy import deepcopy
        from housing_furniture import rare_recipes
        from static.mall.emulate_empty_actor import CPU, OUTPUT, STREAM
        from static.test_native_gifts import error as gift_error, request as use_request
        from static.test_native_mall import request as buy_request
        from vitality_protocol import SYNC, CHANGE, LACK_NOTICE, decode_sync, decode_change, decode_lack_notice
        from vitality_state import initialize

        role=dict(self.session.roles.roles[0],career=5,level=150)
        save_roles(self.root/'offline_roles.json',[role])
        actor=role['actor_id']
        now=1795053600

        def enter():
            current=self.fresh()
            self.login(current)
            self.select(current,role)
            store=current.active[2].store
            store.wall_clock=lambda:now
            return current,store

        def message(packets,mid):
            return next(p for p in packets if op(p)==mid)

        def created_result(packets,expected):
            self.assertEqual(struct.unpack_from('>i',message(packets,0x727a),12),(expected,))

        def material_amounts():
            return {i:sum(x.count for x in store.state.items if x.template_id==i) for i in (550003,550013)}

        session,store=enter()
        mono=store.mono_clock()
        store.mono_clock=lambda:mono
        session.gifts.clock=store.mono_clock
        cash=dict(store.state.wallets)
        purchase=buy_request([(9482,1,24800,1),(9446,30,14400,0),(9448,5,2400,1)],actor=actor)
        self.assertEqual(struct.unpack_from('>i',message(session.handle_request(0x3a6b,purchase),0x3a6c),12),(0,))
        self.assertEqual(store.state.wallets['points'],cash['points']-14400)
        self.assertEqual(store.state.wallets['bound_points'],cash['bound_points']-27200)

        for tick,tid in enumerate([182484,182477,*[2490922]*30,*[2490924]*5],110):
            mono+=0.1
            item=next(x for x in store.state.items if x.template_id==tid)
            replies=session.handle_request(0x3e80,use_request(tick=tick,slot=item.position,actor=actor))
            self.assertEqual(gift_error(replies),0,tid)
        expected_vitality=14*120
        self.assertEqual(material_amounts(),{550003:210,550013:210})
        ids=sorted(rare_recipes())
        self.assertEqual(len(ids),14)
        before={i:store.state.furniture[i] for i in ids}
        count=len(ids)
        request=partner_request(0x7279,actor,struct.pack(f'>I{count}I{count}IB',count,*ids,*[1]*count,0))

        def set_fixture_vitality(value):
            p=deepcopy(store.state)
            p.identity['vitality']=initialize(5,150,now,current=value,restore_sec=0,restore_count=0)
            store._commit(p)
            session.active[2]._restore()

        set_fixture_vitality(expected_vitality-1)
        saved=store.path.read_bytes()
        fail=session.handle_request(0x7279,request)
        created_result(fail,-1)
        self.assertEqual(decode_lack_notice(message(fail,LACK_NOTICE)),1)
        self.assertEqual(store.path.read_bytes(),saved)
        self.assertEqual(material_amounts(),{550003:210,550013:210})
        self.assertEqual({i:store.state.furniture[i] for i in ids},before)

        set_fixture_vitality(expected_vitality)
        saved=store.path.read_bytes()
        wallets=dict(store.state.wallets)
        with patch('native_inventory_store.atomic_replace',side_effect=OSError('rare furniture save failed')):
            failed=session.handle_request(0x7279,request)
            created_result(failed,-1)
        self.assertEqual(store.path.read_bytes(),saved)

        replies=session.handle_request(0x7279,request)
        created_result(replies,0)
        self.assertEqual(decode_sync(message(replies,SYNC))['current'],0)
        self.assertEqual(decode_change(message(replies,CHANGE)),-expected_vitality)
        self.assertEqual(store.state.wallets,wallets)
        self.assertEqual(material_amounts(),{550003:0,550013:0})
        self.assertEqual({i:store.state.furniture[i] for i in ids},{i:before[i]+1 for i in ids})
        warehouse=message(replies,0x72c1)[12:]
        native=CPU(warehouse)
        native.reg.update(rdx=0x72c1,r8=STREAM)
        self.assertEqual(native.run(0x3bac610),(0,len(warehouse)))
        self.assertEqual(native.read(OUTPUT+1,4),14)
        self.assertEqual({native.read(OUTPUT+5+i*11,2):native.read(OUTPUT+8+i*11,4) for i in range(14)},
                         {i:before[i]+1 for i in ids})
        saved=store.path.read_bytes()
        replay=session.handle_request(0x7279,request)
        created_result(replay,0)
        self.assertEqual(decode_sync(message(replay,SYNC))['current'],0)
        self.assertFalse(any(op(packet)==CHANGE for packet in replay))
        self.assertEqual(store.path.read_bytes(),saved)

        session,store=enter()
        self.assertEqual(store.state.identity['vitality']['current'],0)
        self.assertEqual({i:store.state.furniture[i] for i in ids},{i:before[i]+1 for i in ids})

    def test_mall_furniture_material_packs_create_original_book_recipes(self):
        from collections import Counter
        from copy import deepcopy
        from housing_furniture import BOOK_RECIPE_SOURCE, book_recipes
        from native_purchase_store import Offer
        from static.mall.emulate_empty_actor import CPU, OUTPUT, STREAM
        from static.test_native_gifts import error as gift_error, request as use_request
        from static.test_native_mall import request as buy_request

        role=dict(self.session.roles.roles[0],career=5,level=150)
        save_roles(self.root/'offline_roles.json',[role])
        actor=role['actor_id']
        def enter():
            session=self.fresh()
            self.login(session)
            self.select(session,role)
            return session,session.active[2].store

        def result(packets,mid,code=0):
            packet=next(p for p in packets if op(p)==mid)
            self.assertEqual(struct.unpack_from('>i',packet,12),(code,))
            return packet[12:]

        def open_item(tid,tick):
            nonlocal mono
            mono+=0.1
            item=next(i for i in store.state.items if i.template_id==tid)
            used=session.handle_request(0x3e80,use_request(tick=tick,slot=item.position,actor=actor))
            self.assertEqual(gift_error(used),0)

        def craft(lines,unbound=0):
            n=len(lines)
            body=struct.pack(f'>I{n}I{n}IB',n,*(tid for tid,_ in lines),*(qty for _,qty in lines),unbound)
            return partner_request(0x7279,actor,body)

        def native_rows(packets,mid):
            payload=next(p[12:] for p in packets if op(p)==mid)
            c=CPU(payload)
            c.reg.update(rdx=mid,r8=STREAM)
            self.assertEqual(c.run(0x3bac610),(0,len(payload)))
            if mid==0x727a:
                n=c.read(OUTPUT+4,4)
                return [(c.read(OUTPUT+8+4*i,4),c.read(OUTPUT+16008+4*i,4)) for i in range(n)]
            return {c.read(OUTPUT+5+i*11,2):c.read(OUTPUT+8+i*11,4)
                    for i in range(c.read(OUTPUT+1,4))}

        def material_counts():
            counts=Counter()
            for item in store.state.items:
                if 550001<=item.template_id<=550014:
                    counts[(item.template_id,item.flags&1)]+=item.count
            return counts

        session,store=enter()
        mono=store.mono_clock()
        store.mono_clock=lambda:mono
        session.gifts.clock=store.mono_clock
        store.wall_clock=lambda:1795053600
        proposed=deepcopy(store.state)
        store._deliver(proposed,Offer('furniture.fixture.existing_blueprint',182589,1,'points',0,1),1)
        proposed.wallets.update(bound_silver=100000,silver=100000)
        store._commit(proposed)
        session.active[2]._restore()
        cash=dict(store.state.wallets)
        buy=buy_request([(9479,1,32800,0),(9446,1,480,0),(9448,1,480,1),
                        (9447,2,1920,0),(9449,1,960,1)],actor=actor)
        result(session.handle_request(0x3a6b,buy),0x3a6c)
        self.assertEqual(store.state.wallets['points'],cash['points']-35200)
        self.assertEqual(store.state.wallets['bound_points'],cash['bound_points']-1440)
        open_item(182456,80)
        open_item(182464,81)
        open_item(182589,82)
        for tick,box in enumerate((2490922,2490924,2490923,2490923,2490925),90):
            open_item(box,tick)

        old_stock=dict(store.state.furniture)
        self.assertIn(506,old_stock)
        self.assertIn(816,old_stock)
        self.assertEqual(old_stock[3021],0)
        self.assertEqual(material_counts(),Counter({(550003,0):6,(550003,1):6,(550013,0):6,(550013,1):6,
                                                  (550004,0):12,(550004,1):6,(550014,0):12,(550014,1):6}))
        lines=[(506,1),(816,1),(3021,1)]
        saved=store.path.read_bytes()
        only_unbound=craft(lines,1)
        result(session.handle_request(0x7279,only_unbound),0x727a,-1)
        self.assertEqual(store.path.read_bytes(),saved)
        command=craft(lines)
        with patch('native_inventory_store.atomic_replace',side_effect=OSError('estate craft save failed')):
            result(session.handle_request(0x7279,command),0x727a,-1)
        self.assertEqual(store.path.read_bytes(),saved)

        replies=session.handle_request(0x7279,command)
        result(replies,0x727a)
        self.assertEqual(native_rows(replies,0x727a),lines)
        self.assertEqual(native_rows(replies,0x72c1),{tid:old_stock[tid]+qty for tid,qty in lines})
        self.assertEqual(store.state.wallets['bound_silver'],71800)
        self.assertEqual(store.state.wallets['silver'],100000)
        self.assertEqual(material_counts(),Counter({(550003,0):6,(550003,1):2,(550013,0):6,(550013,1):2,
                                                  (550004,0):3,(550014,0):3}))
        saved=store.path.read_bytes()
        result(session.handle_request(0x7279,command),0x727a)
        self.assertEqual(store.path.read_bytes(),saved)
        session,store=enter()
        self.assertEqual({tid:store.state.furniture[tid] for tid,_ in lines},
                         {tid:old_stock[tid]+qty for tid,qty in lines})

        # Execute every ordinary recipe through the normal transaction with an
        # already-unlocked warehouse and sufficient materials on the fixture.
        import json
        original=json.loads(BOOK_RECIPE_SOURCE.read_bytes())['recipes']
        self.assertEqual(len(book_recipes()),len(original))
        furniture=[(int(fid),row) for fid,row in original.items()]
        total=Counter()
        fee=0
        proposed=deepcopy(store.state)
        for fid,row in furniture:
            proposed.furniture.setdefault(fid,0)
            fee+=row['fee']
            total.update(dict(row['materials']))
        proposed.items=[item for item in proposed.items if not 550001<=item.template_id<=550014]
        for tid,qty in total.items():
            store._deliver(proposed,Offer(f'furniture.bulk.source.{tid}',tid,1,'points',0,0),qty)
        proposed.wallets.update(bound_silver=0,silver=fee)
        store._commit(proposed)
        session.active[2]._restore()
        starting_counts=dict(proposed.furniture)
        group=[(fid,1) for fid,_ in furniture]
        reply=session.handle_request(0x7279,craft(group,1))
        result(reply,0x727a)
        self.assertEqual(native_rows(reply,0x72c1),{fid:starting_counts[fid]+1 for fid,_ in group})
        self.assertEqual(store.state.wallets['silver'],0)
        self.assertEqual(material_counts(),Counter())
        self.assertEqual({fid:store.state.furniture[fid] for fid,_ in furniture},
                         {fid:starting_counts[fid]+1 for fid,_ in furniture})

    def test_mall_estate_template_books_and_furniture_route(self):
        from collections import Counter
        from copy import deepcopy
        import json
        import re
        from housing_furniture import SIM_NOTICE, SUMERU_ROOM_MAP
        from housing_template_books import ORIGINAL, PARENTS, QUERY, SYNC
        from static.mall.emulate_empty_actor import CPU, OUTPUT, STREAM
        from static.test_native_gifts import error as gift_error, request as use_request
        from static.test_native_mall import request as buy_request

        role=dict(self.session.roles.roles[0],career=5,level=150)
        other=dict(role,actor_id=role['actor_id']+1,name='别业验收乙')
        save_roles(self.root/'offline_roles.json',[role,other])
        actor=role['actor_id']
        original=json.loads(ORIGINAL.read_bytes())['items']
        child_ids=sorted({int(i) for tid in PARENTS for i in re.findall(r'AddGoods\((\d+),1\)',original[str(tid)]['other_effect'])})

        def enter(subject):
            current=self.fresh()
            self.login(current)
            self.select(current,subject)
            return current,current.active[2].store

        def use_packet(tid,tick):
            item=next(i for i in store.state.items if i.template_id==tid)
            return use_request(tick=tick,slot=item.position,actor=actor)

        def decoded(packets,mid):
            response=next(p for p in packets if op(p)==mid)
            payload=response[12:]
            native=CPU(payload)
            native.reg.update(rdx=mid,r8=STREAM)
            self.assertEqual(native.run(0x3bac610),(0,len(payload)))
            return native

        def unlocked(packets):
            native=decoded(packets,SYNC)
            self.assertEqual(native.read(OUTPUT,4),0)
            count=native.read(OUTPUT+84,4)
            result=[native.read(OUTPUT+88+8*i,8) for i in range(count)]
            self.assertEqual(native.read(OUTPUT+248,4),0)
            return result

        def warehouse(packets,mid):
            native=decoded(packets,mid)
            self.assertEqual(native.read(OUTPUT,1),0)
            return {native.read(OUTPUT+5+i*11,2):native.read(OUTPUT+8+i*11,4)
                    for i in range(native.read(OUTPUT+1,4))}

        session,store=enter(role)
        store.wall_clock=lambda:1795053600
        query=partner_request(QUERY,actor,bytes(4))
        request_cpu=CPU(query[28:])
        request_cpu.reg.update(rdx=QUERY,r8=STREAM)
        self.assertEqual(request_cpu.run(0x3bac610),(0,4))
        self.assertEqual(unlocked(session.handle_request(QUERY,query)),[])
        self.assertEqual(session.handle_request(QUERY,partner_request(QUERY,other['actor_id'],bytes(4))),[])

        proposed=deepcopy(store.state)
        proposed.wallets['score']=600000
        # A zero-quantity row is already unlocked, including for duplicate refunds.
        seed_source=original['182457']['other_effect']
        seed=set()
        for money in (1,21):
            fid=int(re.search(r'if LuaVWhIsUnlock\((\d+)\) then LuaAddActorMoney\('+str(money)+',',seed_source)[1])
            proposed.furniture[fid]=0
            seed.add(fid)
        store._commit(proposed)
        wallets=dict(store.state.wallets)
        buy=buy_request([(9674,1,300000,2),(9675,1,200000,2),
                         (9475,1,32800,0),(9476,1,24800,0),(9477,1,32800,1),(9478,1,24800,1),
                         (9479,1,32800,0),(9480,1,24800,0),(9481,1,32800,1),(9482,1,24800,1)],actor=actor)
        replies=session.handle_request(0x3a6b,buy)
        self.assertEqual(struct.unpack_from('>i',next(p for p in replies if op(p)==0x3a6c),12),(0,))
        self.assertEqual(store.state.wallets['points'],wallets['points']-115200)
        self.assertEqual(store.state.wallets['bound_points'],wallets['bound_points']-115200)
        self.assertEqual(store.state.wallets['score'],wallets['score']-500000)
        self.assertEqual(sum(i.count for i in store.state.items if i.template_id in PARENTS),10)

        saved=store.path.read_bytes()
        with patch('native_inventory_store.atomic_replace',side_effect=OSError('estate template save failed')):
            io_failed = session.handle_request(0x3e80,use_packet(PARENTS[0],70))
            self.assertEqual([int.from_bytes(packet[4:8], 'big') for packet in io_failed], [0x3e81])
            self.assertEqual(int.from_bytes(io_failed[0][13:17], 'big', signed=True), -120008)
        self.assertEqual(store.path.read_bytes(),saved)
        self.assertEqual(store.state.villa_templates,[])

        templates=set()
        for tick,tid in enumerate(PARENTS,71):
            command=use_packet(tid,tick)
            replies=session.handle_request(0x3e80,command)
            self.assertEqual(gift_error(replies),0)
            templates.add(int(re.search(r'LuaVillaUnlockTemplate\((\d+)\)',original[str(tid)]['other_effect'])[1]))
            self.assertEqual(unlocked(replies),sorted(templates))
            if tick==71:
                saved=store.path.read_bytes()
                replay=session.handle_request(0x3e80,command)
                self.assertEqual(gift_error(replay),0)
                self.assertEqual(unlocked(replay),sorted(templates))
                self.assertEqual(store.path.read_bytes(),saved)
        self.assertEqual(templates,{5,6,7})
        self.assertEqual({i.template_id:i.count for i in store.state.items if i.template_id in child_ids},dict.fromkeys(child_ids,1))

        saved=store.path.read_bytes()
        command=use_packet(child_ids[0],80)
        with patch.dict(session.travel.location,map_id=SUMERU_ROOM_MAP):
            denied=session.handle_request(0x3e80,command)
        self.assertNotEqual(gift_error(denied),0)
        self.assertTrue(any(SIM_NOTICE.encode() in p for p in denied))
        with patch('native_inventory_store.atomic_replace',side_effect=OSError('estate furniture save failed')):
            io_failed = session.handle_request(0x3e80,command)
            self.assertEqual([int.from_bytes(packet[4:8], 'big') for packet in io_failed], [0x3e81])
            self.assertEqual(int.from_bytes(io_failed[0][13:17], 'big', signed=True), -120008)
        self.assertEqual(store.path.read_bytes(),saved)

        inventory=Counter(dict.fromkeys(seed,0))
        money=dict(store.state.wallets)
        expected_refunds=Counter()
        for tick,tid in enumerate(child_ids,81):
            script=original[str(tid)]['other_effect']
            amounts=Counter()
            for identity,count in re.findall(r'LuaVWhIncItem\((\d+),(\d+)\)',script):
                amounts[int(identity)]+=int(count)
            for identity,currency,amount in re.findall(r'if LuaVWhIsUnlock\((\d+)\) then LuaAddActorMoney\((\d+),(\d+),false\) end',script):
                if int(identity) in inventory:
                    expected_refunds[{1:'bound_silver',21:'villa_shells'}[int(currency)]]+=int(amount)
            inventory.update(amounts)
            command=use_packet(tid,tick)
            replies=session.handle_request(0x3e80,command)
            self.assertEqual(gift_error(replies),0)
            self.assertEqual(warehouse(replies,0x72c1),{fid:inventory[fid] for fid in amounts})
            if tick==81:
                saved=store.path.read_bytes()
                replay=session.handle_request(0x3e80,command)
                self.assertEqual(gift_error(replay),0)
                self.assertEqual(warehouse(replay,0x72c0),dict(inventory))
                self.assertEqual(store.path.read_bytes(),saved)
        self.assertEqual(set(expected_refunds),{'bound_silver','villa_shells'})
        for currency,amount in expected_refunds.items():
            self.assertEqual(store.state.wallets[currency],money.get(currency,0)+amount)
        self.assertEqual(len(inventory),679)
        self.assertEqual(store.state.furniture,dict(inventory))
        self.assertFalse(any(i.template_id in child_ids for i in store.state.items))

        session,store=enter(role)
        self.assertEqual(unlocked(session.handle_request(QUERY,query)),[5,6,7])
        self.assertEqual(warehouse(session.handle_request(0x72bf,partner_request(0x72bf,actor,bytes(1))),0x72c0),dict(inventory))
        isolated,other_store=enter(other)
        self.assertEqual(unlocked(isolated.handle_request(QUERY,partner_request(QUERY,other['actor_id'],bytes(4)))),[])
        self.assertEqual(other_store.state.furniture,{})

    def test_mall_four_star_hair_palette_selection_redemption_and_reload(self):
        from copy import deepcopy
        from native_hair_palette import BOARD_COUNT, FIRST_BOARD, FIRST_ITEM, FULL, MAX_PALETTES, QUERY, SYNC, boards
        from native_purchase_store import Offer
        from static.mall.emulate_empty_actor import CPU, OUTPUT, STREAM
        from static.test_native_gifts import error as gift_error, request as use_request
        from static.test_native_mall import request as buy_request

        from static.test_native_select_gifts import request as select_request

        role = dict(self.session.roles.roles[0],career=5,level=150)
        other = dict(role,actor_id=role['actor_id']+1,name='绘板验收乙')
        save_roles(self.root/'offline_roles.json',[role,other])
        actor = role['actor_id']
        mono = 100

        def enter(subject):
            session = self.fresh()
            self.login(session)
            self.select(session,subject)
            store = session.active[2].store
            session.gifts.clock = lambda: mono
            return session, store

        def sync(packets, mode):
            rows = [p for p in packets if op(p)==SYNC]
            self.assertEqual(len(rows),1)
            body = rows[0][12:]
            native = CPU(body)
            native.reg.update(rdx=SYNC,r8=STREAM,r9=3)
            self.assertEqual(native.run(0x3c32070),(0,len(body)))
            self.assertEqual(native.read(OUTPUT,1),mode)
            count = native.read(OUTPUT+1,4) if mode==1 else 1
            offset = OUTPUT+(5 if mode==1 else 1)
            received = {}
            for i in range(count):
                at=offset+22*i
                rid=native.read(at,8)
                received[rid]=tuple(native.read(at+b,n) for b,n in ((8,4),(12,4),(16,1),(17,4),(21,1)))
            return received

        def use(id, tick, **kw):
            slot = next(i.position for i in store.state.items if i.template_id==id)
            command = use_request(tick=tick,slot=slot,actor=actor,**kw)
            return command,session.handle_request(0x3e80,command)

        session,store = enter(role)
        query = partner_request(QUERY,actor,bytes(1))
        native = CPU(query[28:])
        native.reg.update(rdx=QUERY,r8=STREAM,r9=3)
        self.assertEqual(native.run(0x3c32070),(0,1))
        self.assertEqual(sync(session.handle_request(QUERY,query),1),{})
        self.assertEqual(session.handle_request(QUERY,partner_request(QUERY,other['actor_id'],bytes(1))),[])

        # Exercise checkout within the original closed season on an isolated role.
        store.wall_clock = lambda: 1748214001
        sale = buy_request([(11456,1,5280,1)],actor=actor)
        wallet = store.state.wallets['bound_points']
        packets = session.handle_request(0x3a6b,sale)
        self.assertEqual(struct.unpack_from('>i',next(p for p in packets if op(p)==0x3a6c),12),(0,))
        self.assertEqual(store.state.wallets['bound_points'],wallet-5280)
        store.wall_clock = lambda: 1795053600
        seen=[]
        def original_ticket(total):
            seen.append(total)
            return 20
        session.gifts.randbelow=original_ticket
        _, opened=use(2491548,80)
        self.assertEqual(gift_error(opened),0)
        self.assertEqual(seen,[100])
        self.assertEqual(sum(i.count for i in store.state.items if i.template_id==2491552),1)

        # The parent awards the selector only once. Supply four additional held selectors
        # in the fixture to verify all five original choices through the same item route.
        held = deepcopy(store.state)
        store._deliver(held,Offer('palette.fixture',2491552,1,'points',0,1),4)
        store._commit(held)
        session.active[2]._restore()
        added = {}
        for i in range(5):
            mono+=1
            box=next(x for x in store.state.items if x.template_id==2491552)
            command=select_request(tick=90+i*2,slot=box.position,actor=actor,indices=(i,))
            selected=session.handle_request(0x3e80,command)
            self.assertEqual(gift_error(selected),0)
            item=FIRST_ITEM+i
            tid=FIRST_BOARD+i
            if i==0:
                slot=next(x.position for x in store.state.items if x.template_id==item)
                attempted=use_request(tick=85,slot=slot,actor=actor)
                saved=store.path.read_bytes()
                with patch('native_inventory_store.atomic_replace',side_effect=OSError('palette save failed')):
                    io_failed = session.handle_request(0x3e80,attempted)
                    self.assertEqual([int.from_bytes(packet[4:8], 'big') for packet in io_failed], [0x3e81])
                    self.assertEqual(int.from_bytes(io_failed[0][13:17], 'big', signed=True), -120008)
                self.assertEqual(store.path.read_bytes(),saved)
                self.assertEqual(store.state.fashion_palettes,{})
            redeem, replies=use(item,91+i*2)
            self.assertEqual(gift_error(replies),0)
            new=sync(replies,2)
            self.assertEqual(tuple(new.values()),((*boards()[tid],0,0),))
            self.assertFalse(any(x.template_id==item for x in store.state.items))
            self.assertFalse(set(new)&set(added))
            added.update(new)
            saved=store.path.read_bytes()
            replay=session.handle_request(0x3e80,redeem)
            self.assertEqual(gift_error(replay),0)
            self.assertEqual(sync(replay,1),added)
            self.assertEqual(store.path.read_bytes(),saved)

        session,store=enter(role)
        self.assertEqual(sync(session.handle_request(QUERY,query),1),added)
        self.assertEqual(set(store.state.fashion_palettes.values()),set(range(FIRST_BOARD,FIRST_BOARD+BOARD_COUNT)))
        isolated,_=enter(other)
        self.assertEqual(sync(isolated.handle_request(QUERY,partner_request(QUERY,other['actor_id'],bytes(1))),1),{})

        from fashion_protocol import build_set_wire, decode_set_wire
        from native_hair_palette import DECOMPOSE, DECOMPOSE_RESULT, UNMOUNT, UNMOUNT_RESULT, costs, dye_colors
        from role_fashion_projection import project_role_fashion

        fid=5150
        outfit=[0]*35
        outfit[17]=fid
        def send(mid,body):
            command=partner_request(mid,actor,body)
            return command,session.handle_request(mid,command)

        def result(packets,mid,error=0):
            packet=next(p for p in packets if op(p)==mid)
            self.assertEqual(struct.unpack_from('>i',packet,12),(error,))
            return packet[12:]

        result(send(0x48a,bytes((2,1))+build_set_wire(outfit)+struct.pack('>i',200))[1],0x48b)
        result(send(0x48a,bytes((3,1))+struct.pack('>i',201))[1],0x48b)
        by_board={board:rid for rid,board in store.state.fashion_palettes.items()}
        def hair_request(board,callback,*,hue_shift=0,swap=0):
            color_ids=boards()[board][:2]
            channels=[]
            for color in color_ids:
                hue,sat,lum=dye_colors()[color]
                channels.extend((hue,sat[0],lum[0]))
            channels[0]=(channels[0]+hue_shift)%256
            wire=bytes((4,))+struct.pack('>Q10B21sQi',by_board[board],swap,0,50,50,*channels,bytes(21),0,0)
            body=struct.pack('>BiiiBB',5,1,fid,0,0,1)+wire+struct.pack('>i',callback)
            cpu=CPU(body)
            cpu.reg.update(rdx=0x48a,r8=STREAM,r9=3)
            self.assertEqual(cpu.run(0x3c32070),(0,len(body)))
            return body,wire

        mount_item,mount_fee=costs()[4]['Mount']
        unmount_item,unmount_fee=costs()[4]['Unmount']
        reward_id,reward_amount=costs()[4]['Decompose']
        owned_count=lambda item:sum(i.count for i in store.state.items if i.template_id==item)
        first=min(by_board)
        saved=store.path.read_bytes()
        result(send(0x48a,hair_request(first,210)[0])[1],0x48b,-120008)
        self.assertEqual(store.path.read_bytes(),saved)
        store.wall_clock=lambda:1795053600
        cash=dict(store.state.wallets)
        buy=buy_request([(10509,30,45000,0),(10510,20,30000,1)],actor=actor,tick=200)
        result(session.handle_request(0x3a6b,buy),0x3a6c)
        self.assertEqual(store.state.wallets['points'],cash['points']-45000)
        self.assertEqual(store.state.wallets['bound_points'],cash['bound_points']-30000)
        self.assertEqual(owned_count(mount_item),5*mount_fee)

        saved=store.path.read_bytes()
        result(send(0x48a,hair_request(first,210,hue_shift=1)[0])[1],0x48b,-120008)
        self.assertEqual(store.path.read_bytes(),saved)
        pending=partner_request(0x48a,actor,hair_request(first,211)[0])
        with patch('native_inventory_store.atomic_replace',side_effect=OSError('hair mount save failed')):
            with self.assertRaisesRegex(OSError,'hair mount save failed'):
                session.handle_request(0x48a,pending)
        self.assertEqual(store.path.read_bytes(),saved)

        for i,(board,rid) in enumerate(sorted(by_board.items()),1):
            body,worn=hair_request(board,210+i,swap=i%2)
            request,replies=send(0x48a,body)
            result(replies,0x48b)
            self.assertEqual(owned_count(mount_item),(5-i)*mount_fee)
            self.assertEqual(sync(replies,1)[rid],(*boards()[board],fid,0))
            self.assertEqual(project_role_fashion(store.state)['equip_dyes'],[(33,1,worn)])
            self.assertEqual(store.state.fashion_dyes[fid]['saved'][i-1],worn.hex())
            if i==1:
                saved=store.path.read_bytes()
                result(session.handle_request(0x48a,request),0x48b)
                result(send(0x48a,hair_request(board,290)[0])[1],0x48b,-120008)
                self.assertEqual(store.path.read_bytes(),saved)

        session,store=enter(role)
        self.assertEqual(project_role_fashion(store.state)['equip_dyes'],[(33,1,worn)])
        self.assertEqual({rid:r[3] for rid,r in sync(session.handle_request(QUERY,query),1).items()},
                         dict.fromkeys(added,fid))
        result(send(0x48a,bytes((2,2))+build_set_wire()+struct.pack('>i',301))[1],0x48b)
        result(send(0x48a,bytes((3,2))+struct.pack('>i',302))[1],0x48b)
        self.assertFalse(project_role_fashion(store.state)['equip_dyes'])
        result(send(0x48a,bytes((3,1))+struct.pack('>i',303))[1],0x48b)
        self.assertEqual(project_role_fashion(store.state)['equip_dyes'],[(33,1,worn)])
        ids=tuple(by_board.values())
        decompose_body=struct.pack(f'>i{len(ids)}Q',len(ids),*ids)
        result(send(DECOMPOSE,decompose_body)[1],DECOMPOSE_RESULT,-120008)
        result(send(UNMOUNT,struct.pack('>Q',ids[0]))[1],UNMOUNT_RESULT,-120008)
        held=deepcopy(store.state)
        store._deliver(held,Offer('palette.unmount.fixture',unmount_item,1,'points',0,1),5)
        store._commit(held)
        session.active[2]._restore()

        saved=store.path.read_bytes()
        cmd=partner_request(UNMOUNT,actor,struct.pack('>Q',ids[0]))
        with patch('native_inventory_store.atomic_replace',side_effect=OSError('hair unmount save failed')):
            result(session.handle_request(UNMOUNT,cmd),UNMOUNT_RESULT,-120008)
        self.assertEqual(store.path.read_bytes(),saved)
        for i,rid in enumerate(ids,1):
            cmd,res=send(UNMOUNT,struct.pack('>Q',rid))
            body=result(res,UNMOUNT_RESULT)
            cpu=CPU(body)
            cpu.reg.update(rdx=UNMOUNT_RESULT,r8=STREAM,r9=3)
            self.assertEqual(cpu.run(0x3c32070),(0,12))
            self.assertEqual(cpu.read(OUTPUT+4,8),rid)
            self.assertEqual(owned_count(unmount_item),(5-i)*unmount_fee)
            self.assertEqual(sync(res,1)[rid][3],0)
            self.assertIsNone(store.state.fashion_dyes[fid]['saved'][i-1])
            if i==1:
                saved=store.path.read_bytes()
                result(session.handle_request(UNMOUNT,cmd),UNMOUNT_RESULT)
                self.assertEqual(store.path.read_bytes(),saved)
        self.assertFalse(project_role_fashion(store.state)['equip_dyes'])
        self.assertEqual(decode_set_wire(bytes.fromhex(store.state.fashion_sets[1]))['dye'][17],0)
        cmd,res=send(DECOMPOSE,decompose_body)
        body=result(res,DECOMPOSE_RESULT)
        cpu=CPU(body)
        cpu.reg.update(rdx=DECOMPOSE_RESULT,r8=STREAM,r9=3)
        self.assertEqual(cpu.run(0x3c32070),(0,len(body)))
        self.assertEqual(cpu.read(OUTPUT+4,4),5)
        self.assertEqual([cpu.read(OUTPUT+8+i*8,8) for i in range(5)],list(ids))
        self.assertEqual(owned_count(reward_id),5*reward_amount)
        self.assertEqual(sync(res,1),{})
        saved=store.path.read_bytes()
        result(session.handle_request(DECOMPOSE,cmd),DECOMPOSE_RESULT)
        self.assertEqual(store.path.read_bytes(),saved)
        session,store=enter(role)
        self.assertEqual(sync(session.handle_request(QUERY,query),1),{})
        self.assertEqual(owned_count(reward_id),5*reward_amount)

        full=deepcopy(store.state)
        while len(full.fashion_palettes)<MAX_PALETTES:
            rid=store.allocate_guid(full,full.fashion_palettes)
            full.fashion_palettes[rid]=FIRST_BOARD
        store._deliver(full,Offer('palette.full.fixture',FIRST_ITEM,1,'points',0,1),1)
        store._commit(full)
        session.active[2]._restore()
        saved=store.path.read_bytes()
        _, blocked=use(FIRST_ITEM,111)
        self.assertNotEqual(gift_error(blocked),0)
        self.assertTrue(any(FULL.encode() in p for p in blocked))
        self.assertEqual(store.path.read_bytes(),saved)

    def test_mall_bliss_flower_two_native_effects_and_independent_expiry(self):
        from native_bliss_flower import BLOCKED, ITEM, LINGERING, OPENING
        from native_footprints import BUFFS
        from static.mall.emulate_empty_actor import CPU, OUTPUT
        from static.protocol.buff_codec_oracle import removed_pairs
        from static.test_native_gifts import error as gift_error, request as use_request
        from static.test_native_mall import request as buy_request

        role = dict(self.session.roles.roles[0],career=5,level=150)
        save_roles(self.root/'offline_roles.json',[role])
        actor = role['actor_id']
        start = 1795053600
        now = start

        def enter():
            session = self.fresh()
            self.login(session)
            self.select(session,role)
            store = session.active[2].store
            store.wall_clock = lambda: now
            mono_origin = store.mono_clock() - (now-start)
            store.mono_clock = lambda: mono_origin+now-start
            session.gifts.clock = store.mono_clock
            body = struct.pack('>III',session.travel.location['map_id'],0,0)
            packets = session.handle_request(0xd47,partner_request(0xd47,actor,body))
            return session,store,packets

        def adds(packets):
            received = {}
            for packet in packets:
                if op(packet)!=0x161:continue
                body = packet[12:]
                decoder = CPU(body)
                self.assertEqual(decoder.run(0x3bf05b0),(0,len(body)))
                self.assertEqual(decoder.read(OUTPUT,8),actor)
                self.assertEqual(decoder.read(OUTPUT+4+8+4,8),actor)
                self.assertEqual(decoder.read(OUTPUT+28,1),0)
                received[decoder.read(OUTPUT+12,4)] = (decoder.read(OUTPUT+24,4),decoder.read(OUTPUT+29,4))
            return received

        def deltas(packets):
            return dict(pair for packet in packets if op(packet)==0x162 for pair in removed_pairs(packet))

        def use_item(item,tick):
            slot = next(i.position for i in store.state.items if i.template_id==item)
            return use_request(tick=tick,slot=slot,actor=actor)

        session,store,ready = enter()
        self.assertEqual(adds(ready),{})
        foot_item = 2490747
        foot = BUFFS[foot_item]
        wallet = store.state.wallets['bound_points']
        packets = session.handle_request(0x3a6b,buy_request(
            [(10107,1,5000,1),(10282,1,5000,1),(10108,1,10000,1)],actor=actor))
        self.assertEqual(struct.unpack_from('>i',next(p for p in packets if op(p)==0x3a6c),12),(0,))
        self.assertEqual(store.state.wallets['bound_points'],wallet-20000)
        self.assertEqual(sum(i.count for i in store.state.items if i.template_id==ITEM),2)
        replies = session.handle_request(0x3e80,use_item(foot_item,90))
        self.assertEqual(gift_error(replies),0)
        foot_serial,_ = adds(replies)[foot]
        use = use_item(ITEM,91)
        saved = store.path.read_bytes()
        with patch('native_inventory_store.atomic_replace',side_effect=OSError('bliss flower save failed')):
            io_failed = session.handle_request(0x3e80,use)
            self.assertEqual([int.from_bytes(packet[4:8], 'big') for packet in io_failed], [0x3e81])
            self.assertEqual(int.from_bytes(io_failed[0][13:17], 'big', signed=True), -120008)
        self.assertEqual(store.path.read_bytes(),saved)
        self.assertEqual(set(session.timed_appearance.published),{foot})

        replies = session.handle_request(0x3e80,use)
        self.assertEqual(gift_error(replies),0)
        active = adds(replies)
        self.assertEqual({k:remaining for k,(_,remaining) in active.items()},{OPENING:10000,LINGERING:86400000})
        self.assertEqual(store.state.bliss_flower_started_at,start)
        self.assertEqual(sum(i.count for i in store.state.items if i.template_id==ITEM),1)
        now = start + 1
        saved = store.path.read_bytes()
        replay = session.handle_request(0x3e80,use)
        self.assertEqual(gift_error(replay),0)
        self.assertEqual(adds(replay),{})
        blocked = session.handle_request(0x3e80,use_item(ITEM,92))
        self.assertNotEqual(gift_error(blocked),0)
        self.assertTrue(any(BLOCKED.encode() in packet for packet in blocked))
        self.assertEqual(store.path.read_bytes(),saved)

        now = start + 10
        self.assertEqual(deltas(session.poll_replies()),{OPENING:active[OPENING][0]})
        self.assertEqual(set(session.timed_appearance.published),{LINGERING,foot})
        self.assertEqual(session.timed_appearance.published[foot][1],foot_serial)

        now = start + 86399
        session,store,ready = enter()
        resumed = adds(ready)
        self.assertEqual({k:remaining for k,(_,remaining) in resumed.items()},{LINGERING:1000,foot:172801000})
        self.assertEqual(store.state.bliss_flower_started_at,start)
        now = start + 86400
        self.assertEqual(deltas(session.poll_replies()),{LINGERING:resumed[LINGERING][0]})
        self.assertEqual(set(session.timed_appearance.published),{foot})
        replies = session.handle_request(0x3e80,use_item(ITEM,93))
        self.assertEqual(gift_error(replies),0)
        self.assertEqual(set(adds(replies)),{OPENING,LINGERING})
        self.assertEqual(store.state.bliss_flower_started_at,now)
        self.assertFalse(any(i.template_id==ITEM for i in store.state.items))

    def test_mall_timed_footprints_buy_use_mutual_exclusion_and_expiry(self):
        from native_footprints import BLOCKED, BUFFS, DURATION
        from static.mall.emulate_empty_actor import CPU, OUTPUT
        from static.protocol.buff_codec_oracle import removed_pairs
        from static.test_native_gifts import error as gift_error, request as use_request
        from static.test_native_mall import request as buy_request

        role = dict(self.session.roles.roles[0], career=5, level=150)
        other = dict(role, actor_id=role['actor_id']+1, name='脚印验收乙')
        save_roles(self.root/'offline_roles.json', [role, other])
        actor = role['actor_id']
        seconds = 0
        origin = 1795053600

        def load(session, subject):
            map_id = session.travel.location['map_id']
            body = struct.pack('>III', map_id, 0, 0)
            response = session.handle_request(0xd47,partner_request(0xd47,subject['actor_id'],body))
            self.assertTrue(session.scene_ready)
            return response

        def enter(session, subject):
            self.login(session)
            self.select(session,subject)
            store = session.active[2].store
            store.wall_clock = lambda: origin+seconds
            mono_origin = store.mono_clock() - seconds
            store.mono_clock = lambda: mono_origin+seconds
            session.gifts.clock = store.mono_clock
            return store, load(session,subject)

        def active(packets, buff, remaining):
            adds = [p for p in packets if op(p) == 0x161]
            self.assertEqual(len(adds), 1)
            self.assertEqual(struct.unpack_from('>Qi',adds[0],12),(actor,1))
            record = struct.unpack_from('>IQIBIHBB',adds[0],24)
            self.assertEqual((record[:2],record[3:]),((buff,actor),(0,remaining*1000,1,0,0)))
            body = adds[0][12:]
            native = CPU(body)
            self.assertEqual(native.run(0x3bf05b0),(0,len(body)))
            self.assertEqual(native.read(OUTPUT,8),actor)
            self.assertEqual(native.read(OUTPUT+12,4),buff)
            self.assertEqual(native.read(OUTPUT+28,1),0)
            self.assertEqual(native.read(OUTPUT+29,4),remaining*1000)
            return record[2]

        def use(session, store, item, tick, *, batch=0):
            normal = next(i for i in store.state.items if i.template_id==item and i.container==2)
            return use_request(tick=tick,slot=normal.position,actor=actor,batch=batch)

        session = self.fresh()
        store, ready = enter(session, role)
        self.assertFalse(any(op(p)==0x161 for p in ready))
        products = (10108,10109,10110,10283,10284,10285)
        wallet = store.state.wallets['bound_points']
        bought = session.handle_request(0x3a6b,buy_request([(p,1,10000,1) for p in products],actor=actor))
        self.assertEqual(struct.unpack_from('>i',next(p for p in bought if op(p)==0x3a6c),12),(0,))
        self.assertEqual(store.state.wallets['bound_points'],wallet-60000)
        self.assertEqual({k:sum(i.count for i in store.state.items if i.template_id==k) for k in BUFFS},
                         dict.fromkeys(BUFFS,2))
        item, buff = next(iter(BUFFS.items()))
        cmd = use(session,store,item,81)
        saved = store.path.read_bytes()
        with patch('native_inventory_store.atomic_replace',side_effect=OSError('footprint save failed')):
            io_failed = session.handle_request(0x3e80,cmd)
            self.assertEqual([int.from_bytes(packet[4:8], 'big') for packet in io_failed], [0x3e81])
            self.assertEqual(int.from_bytes(io_failed[0][13:17], 'big', signed=True), -120008)
        self.assertEqual(store.path.read_bytes(),saved)
        self.assertEqual(store.state.footprints,{})
        self.assertFalse(session.timed_appearance.published)

        batch = use(session,store,item,80,batch=2)
        self.assertNotEqual(gift_error(session.handle_request(0x3e80,batch)),0)
        self.assertEqual(store.path.read_bytes(),saved)
        replies = session.handle_request(0x3e80,cmd)
        self.assertEqual(gift_error(replies),0)
        serial = active(replies,buff,DURATION)
        self.assertEqual(store.state.footprints,{buff:origin+DURATION})
        self.assertEqual(sum(i.count for i in store.state.items if i.template_id==item),1)
        saved = store.path.read_bytes()
        replay = session.handle_request(0x3e80,cmd)
        self.assertEqual(gift_error(replay),0)
        self.assertFalse(any(op(p)==0x161 for p in replay))
        for incompatible in list(BUFFS)[1:]:
            replies = session.handle_request(0x3e80,use(session,store,incompatible,82))
            self.assertNotEqual(gift_error(replies),0)
            self.assertTrue(any(BLOCKED.encode() in p for p in replies))
        self.assertEqual(store.path.read_bytes(), saved)

        seconds = 123
        target = dict(session.travel.current_location(),map_id=10005)
        if target['map_id']==session.travel.location['map_id']:
            target['map_id']=10001
        session.travel.story_transfer(199999,target)
        self.assertFalse(session.scene_ready)
        replies = load(session,role)
        self.assertEqual(session.travel.location['map_id'],target['map_id'])
        self.assertNotEqual(active(replies,buff,DURATION-seconds),serial)

        seconds = DURATION-1
        resumed = self.fresh()
        store, replies = enter(resumed, role)
        serial = active(replies,buff,1)
        self.assertEqual(store.state.footprints,{buff:origin+DURATION})
        other_store, isolated = enter(self.fresh(),other)
        self.assertEqual(other_store.state.footprints,{})
        self.assertFalse(any(op(p)==0x161 for p in isolated))

        seconds = DURATION
        expired = resumed.poll_replies()
        self.assertIn((buff,serial),[pair for p in expired if op(p)==0x162 for pair in removed_pairs(p)])
        self.assertFalse(any(op(p)==0x162 for p in resumed.poll_replies()))
        for tick, (item, buff) in enumerate(list(BUFFS.items())[1:],83):
            replies = resumed.handle_request(0x3e80,use(resumed,store,item,tick))
            self.assertEqual(gift_error(replies),0)
            active(replies,buff,DURATION)
            self.assertEqual(store.state.footprints,{buff:origin+seconds+DURATION})
            self.assertEqual(sum(i.count for i in store.state.items if i.template_id==item),1)
            seconds += DURATION

    def test_seven_day_footprints_from_exchange_each_expire_and_old_conditions_preserve_overlap(self):
        from copy import deepcopy
        import json
        from native_footprints import BLOCKED, WEEK_BUFFS, WEEK_DURATION
        from native_purchase_store import Offer
        from static.mall.emulate_empty_actor import CPU
        from static.protocol.buff_codec_oracle import removed_pairs
        from static.test_campaign_coin_exchange import request as market_request
        from static.test_native_gifts import error as gift_error, request as use_request
        from static.test_native_market import error as market_error
        from static.test_native_select_gifts import request as select_request

        role = dict(self.session.roles.roles[0], career=5, level=150)
        save_roles(self.root/'offline_roles.json', [role])
        actor = role['actor_id']
        now = 1795053600
        origin = now

        def enter():
            session = self.fresh()
            self.login(session)
            self.select(session, role)
            store = session.active[2].store
            store.wall_clock = lambda: now
            store.mono_clock = session.gifts.clock = lambda: 100 + now - origin
            body = struct.pack('>III', session.travel.location['map_id'], 0, 0)
            packets = session.handle_request(0xd47, partner_request(0xd47, actor, body))
            self.assertTrue(session.scene_ready)
            return session, store, packets

        def additions(packets):
            result = {}
            for packet in packets:
                if op(packet) != 0x161:
                    continue
                body = packet[12:]
                self.assertEqual(CPU(body).run(0x3bf05b0), (0, len(body)))
                self.assertEqual(struct.unpack_from('>Qi', body), (actor, 1))
                buff, _, serial, _, millis = struct.unpack_from('>IQIBI', body, 12)
                result[buff] = (serial, millis)
            return result

        def removed(packets):
            return {buff: serial for packet in packets if op(packet) == 0x162
                    for buff, serial in removed_pairs(packet)}

        def item_position(template):
            return next(i.position for i in store.state.items if i.template_id == template)

        def use(template, sequence):
            raw = use_request(sequence, item_position(template), actor)
            return raw, session.handle_request(0x3e80, raw)

        session, store, _ = enter()
        old = json.loads(store.path.read_bytes())
        old['version'] = 157
        old.pop('achievements',None)
        old['footprint'] = {'buff': 300024, 'deadline': now + 5}
        store.path.write_text(json.dumps(old), encoding='utf-8')
        session, store, packets = enter()
        legacy = additions(packets)
        self.assertEqual(store.state.footprints, {300024: now + 5})
        self.assertEqual(legacy[300024][1], 5000)
        now += 5
        self.assertEqual(removed(session.poll_replies()), {300024: legacy[300024][0]})

        state = deepcopy(store.state)
        store._deliver(state, Offer('fixture.footprint.coins', 1801596, 30, 'points', 0, 1), 1)
        store._commit(state)
        session.active[2]._restore()
        session.handle_request(0x37de, market_request(actor, 1, 4286))
        purchase = market_request(actor, 2, 4286, shelf=16331, count=2, sequence=16331)
        self.assertEqual(market_error(session.handle_request(0x37de, purchase)), 0)
        self.assertEqual(sum(i.count for i in store.state.items if i.template_id == 1801579), 2)
        state = deepcopy(store.state)
        store._deliver(state, Offer('fixture.footprint.choices', 1801579, 10, 'points', 0, 1), 1)
        store._commit(state)
        session.active[2]._restore()

        choices = session.gifts.catalog['items']['1801579']['choices']
        self.assertEqual({c['grants'][0]['template_id'] for c in choices}, set(WEEK_BUFFS))
        for choice in choices:
            index = choice['index']
            item = choice['grants'][0]['template_id']
            buff = WEEK_BUFFS[item]
            pick = select_request(200 + index, item_position(1801579), actor, indices=(index,))
            self.assertEqual(gift_error(session.handle_request(0x3e80, pick)), 0)
            raw, replies = use(item, 250 + index)
            self.assertEqual(gift_error(replies), 0)
            active = additions(replies)
            self.assertEqual({k:v[1] for k,v in active.items()}, {buff: WEEK_DURATION*1000})
            self.assertEqual(store.state.footprints, {buff: now + WEEK_DURATION})
            self.assertFalse(any(i.template_id == item for i in store.state.items))
            saved = store.path.read_bytes()
            self.assertEqual(gift_error(session.handle_request(0x3e80, raw)), 0)
            self.assertEqual(store.path.read_bytes(), saved)
            now += WEEK_DURATION
            self.assertEqual(removed(session.poll_replies()), {buff: active[buff][0]})

        state = deepcopy(store.state)
        for item in (20200896, 2490748, 2490662, 20200952):
            store._deliver(state, Offer('fixture.footprint.overlap', item, 1, 'points', 0, 1), 1)
        store._commit(state)
        session.active[2]._restore()
        _, first = use(20200896, 300)
        self.assertEqual(gift_error(first), 0)
        now += 10
        _, second = use(2490748, 301)
        self.assertEqual(gift_error(second), 0)
        self.assertEqual({k:v[1] for k,v in additions(second).items()}, {400496: WEEK_DURATION*1000})
        self.assertEqual(store.state.footprints, {400989: now + WEEK_DURATION - 10, 400496: now + WEEK_DURATION})
        saved = store.path.read_bytes()
        for item in (2490662, 20200952):
            _, denied = use(item, item)
            self.assertLess(gift_error(denied), 0)
            self.assertTrue(any(BLOCKED.encode() in p for p in denied))
            self.assertEqual(store.path.read_bytes(), saved)
        session, store, packets = enter()
        restarted = additions(packets)
        self.assertEqual({k:v[1] for k,v in restarted.items()},
                         {400989: (WEEK_DURATION - 10)*1000, 400496: WEEK_DURATION*1000})
        now += WEEK_DURATION - 10
        self.assertEqual(removed(session.poll_replies()), {400989: restarted[400989][0]})
        now += 10
        self.assertEqual(removed(session.poll_replies()), {400496: restarted[400496][0]})

    def test_mall_dunshi_weather_buy_unlock_and_isolated_role_sync(self):
        from native_photo_weather import ITEM, NOTICE, SYNC
        from static.mall.emulate_empty_actor import CPU, OUTPUT, STREAM
        from static.test_native_gifts import error as gift_error, request as use_request
        from static.test_native_mall import request as buy_request

        role = dict(self.session.roles.roles[0], career=5, level=150)
        other = dict(role, actor_id=role['actor_id']+1, name='天气验收乙')
        save_roles(self.root/'offline_roles.json', [role, other])
        actor = role['actor_id']

        def weather(packets, expected):
            packet = next(p for p in packets if op(p)==SYNC)
            body = packet[12:]
            cpu = CPU(body)
            cpu.reg.update(rdx=SYNC, r8=STREAM)
            self.assertEqual(cpu.run(0x390b3d0),(0,len(body)))
            self.assertEqual(cpu.read(OUTPUT,4),0)
            self.assertEqual(cpu.read(OUTPUT+0xcc,4),len(expected))
            self.assertEqual([cpu.read(OUTPUT+0xd0+4*i,4) for i in range(len(expected))],expected)

        def enter(session, subject, expected):
            self.select(session,subject)
            store = session.active[2].store
            store.wall_clock = lambda: 1795053600
            body = struct.pack('>III',session.travel.location['map_id'],0,0)
            ready = session.handle_request(0xd47,partner_request(0xd47,subject['actor_id'],body))
            self.assertTrue(session.scene_ready)
            weather(ready,expected)
            return store

        session = self.fresh()
        self.login(session)
        store = enter(session,role,[])
        wallet = dict(store.state.wallets)
        buy = buy_request([(20522,1,16800,0),(20523,1,20800,1)],actor=actor)
        bought = session.handle_request(0x3a6b,buy)
        self.assertEqual(struct.unpack_from('>i',next(p for p in bought if op(p)==0x3a6c),12),(0,))
        self.assertEqual(store.state.wallets['points'],wallet['points']-16800)
        self.assertEqual(store.state.wallets['bound_points'],wallet['bound_points']-20800)
        self.assertEqual(sum(i.count for i in store.state.items if i.template_id==ITEM),2)
        item = next(i for i in store.state.items if i.template_id==ITEM)
        use = use_request(tick=81,slot=item.position,actor=actor)
        saved = store.path.read_bytes()
        with patch('native_inventory_store.atomic_replace',side_effect=OSError('weather unlock failed')):
            io_failed = session.handle_request(0x3e80,use)
            self.assertEqual([int.from_bytes(packet[4:8], 'big') for packet in io_failed], [0x3e81])
            self.assertEqual(int.from_bytes(io_failed[0][13:17], 'big', signed=True), -120008)
        self.assertEqual(store.path.read_bytes(),saved)
        self.assertFalse(store.state.photo_weather)

        replies = session.handle_request(0x3e80,use)
        self.assertEqual(gift_error(replies),0)
        self.assertTrue(any(NOTICE.encode() in p for p in replies))
        weather(replies,[37])
        saved = store.path.read_bytes()
        replay = session.handle_request(0x3e80,use)
        self.assertEqual(gift_error(replay),0)
        weather(replay,[37])
        remaining = [i for i in store.state.items if i.template_id==ITEM]
        self.assertEqual(sum(i.count for i in remaining),1)
        repeated = use_request(tick=82,slot=remaining[0].position,actor=actor)
        self.assertEqual(gift_error(session.handle_request(0x3e80,repeated)),-120008)
        self.assertEqual(store.path.read_bytes(),saved)

        cold = self.fresh()
        self.login(cold)
        reload_store = enter(cold,role,[37])
        self.assertEqual(reload_store.state.photo_weather,[37])
        other_store = enter(cold,other,[])
        self.assertEqual(other_store.state.photo_weather,[])

    def test_mall_family_contribution_tokens_batch_credit_rollback_and_relogin(self):
        from copy import deepcopy
        import family_protocol
        from native_purchase_store import Offer
        from static.test_native_mall import request as buy_request

        role = dict(self.session.roles.roles[0], career=5, level=150)
        save_roles(self.root/'offline_roles.json', [role])
        session = self.fresh()
        self.login(session)
        self.select(session,role)
        actor = role['actor_id']
        mall = session.active[2]
        store = mall.store
        store.wall_clock = lambda: 1795053600
        now = store.mono_clock()
        store.mono_clock = lambda: now
        wallet = store.state.wallets['bound_points']
        order = buy_request([(10153,1,1200,1)], actor=actor)
        packets = session.handle_request(0x3a6b,order)
        self.assertEqual(struct.unpack_from('>i',next(p for p in packets if op(p)==0x3a6c),12),(0,))
        item = next(i for i in store.state.items if i.template_id==3000008)
        self.assertEqual((item.count,store.state.wallets['bound_points']), (6,wallet-1200))

        def token_request(batch, callback):
            body = struct.pack('>BBHBIHHHi',3,2,item.position,0,0,batch,0,0,callback)
            return partner_request(0x3e80,actor,body)

        def use(raw, code):
            replies = session.handle_request(0x3e80,raw)
            result = next(p for p in replies if op(p)==0x3e81)
            self.assertEqual(struct.unpack_from('>i',result,13),(code,))
            return replies

        def query(target, expected):
            packet, = target.handle_request(family_protocol.SELF_CONT_REQ,
                       partner_request(family_protocol.SELF_CONT_REQ,actor,bytes(1)))
            self.assertEqual(packet,family_protocol.build_self_contribution(expected))

        first = token_request(3,40)
        saved = store.path.read_bytes()
        self.assertTrue(any('加入帮派后'.encode() in p for p in use(first,-120008)))
        self.assertEqual(store.path.read_bytes(),saved)
        session.social.join_alliance(actor,5)
        draft = deepcopy(store.state)
        store._deliver(draft,Offer('fixture.guild',2002063,1,'points',0,1),1)
        draft.wallets['bound_silver'] = 150000
        store._commit(draft)
        family = session.social.create_family(actor,dict(name='群侠令验收',word='',logo=1,npc=0),
                                               request_key='a'*64)['family']
        mall._restore()
        key = f"{family['id']:016x}"
        query(session,0)
        saved = store.path.read_bytes()
        with patch('native_inventory_store.atomic_replace',side_effect=OSError('isolated contribution write failure')):
            with self.assertRaisesRegex(OSError,'isolated contribution write failure'):
                use(first,0)
        self.assertEqual(store.path.read_bytes(),saved)
        self.assertEqual(store.state.social['item_contributions'],{})
        self.assertIn(family_protocol.build_self_contribution(150,notify=True),use(first,0))
        query(session,150)
        self.assertEqual(next(i.count for i in store.state.items if i.template_id==3000008),3)
        self.assertEqual(store.state.social['item_contributions'],{key:150})
        saved = store.path.read_bytes()
        use(first,0)
        use(token_request(1,41),-120008)
        self.assertEqual(store.path.read_bytes(),saved)
        now += 1
        use(token_request(4,42),-120008)
        entry = session.active[0].entry_skills
        for buff in (30001,30002,3401):
            state = {'buffs': {str(actor): {str(buff): {'until':entry.clock()+10}}}}
            with patch.object(entry,'state',state):
                blocked = use(token_request(1,43),-120008)
                self.assertTrue(any('论剑'.encode() in p for p in blocked))
        self.assertEqual(store.path.read_bytes(),saved)
        self.assertIn(family_protocol.build_self_contribution(300,notify=True),use(token_request(3,44),0))
        self.assertFalse(any(i.template_id==3000008 for i in store.state.items))
        self.assertEqual(session.social.family_for(actor)['money'],family['money'])
        self.assertEqual(store.state.social['donation']['families'],{})
        self.assertEqual(store.state.social['salary_contributions'],{})

        cold = self.fresh()
        self.login(cold)
        self.select(cold,role)
        query(cold,300)
        self.assertEqual(cold.active[2].store.state.social['item_contributions'],{key:300})

    def test_mall_fitting_packs_buy_open_draw_both_s7_pools(self):
        from fitting_lottery_protocol import DRAW_REQ, DRAW_RSP, INFO_REQ, INFO_RSP
        from static.fitting_lottery.test_transactions import request as ssr_request
        from static.mall.emulate_empty_actor import CPU, OUTPUT
        from static.test_native_gifts import request as use_item
        from static.test_native_mall import request as buy_request

        role = dict(self.session.roles.roles[0], career=5, level=150)
        save_roles(self.root/'offline_roles.json',[role])
        session = self.fresh()
        self.login(session)
        self.select(session,role)
        actor = role['actor_id']
        store = session.active[2].store
        fitting = session.fitting_lottery
        store.wall_clock = fitting.clock = lambda: 1795053600
        now = store.mono_clock()
        store.mono_clock = session.gifts.clock = lambda: now
        fitting.randbelow = lambda _: 0

        def stock(tid):
            return sum(i.count for i in store.state.items if i.template_id==tid)

        def result(raw):
            packets = session.handle_request(DRAW_REQ,raw)
            packet = next(p for p in packets if op(p)==DRAW_RSP)
            if struct.unpack_from('>i',packet,12)==(0,):
                self.assertLess(next(i for i,p in enumerate(packets) if op(p)==0x3e82),packets.index(packet))
            return packet

        balance = dict(store.state.wallets)
        silver = balance.get('bound_silver',0)
        order = buy_request([(10973,11,10780,0),(11043,11,10780,1)],actor=actor)
        bought = session.handle_request(0x3a6b,order)
        self.assertEqual(struct.unpack_from('>i',next(p for p in bought if op(p)==0x3a6c),12),(0,))
        self.assertEqual(store.state.wallets['points'],balance['points']-10780)
        self.assertEqual(store.state.wallets['bound_points'],balance['bound_points']-10780)
        self.assertEqual([stock(tid) for tid in (3000728,3000774,1001913)],[11,11,22])
        self.assertTrue(all(i.flags&1 for i in store.state.items if i.template_id in (3000728,3000774,1001913)))
        silver_box = next(i for i in store.state.items if i.template_id==1001913)
        replies = session.handle_request(0x3e80,use_item(slot=silver_box.position,actor=actor,batch=22))
        self.assertEqual(struct.unpack_from('>i',next(p for p in replies if op(p)==0x3e81),13),(0,))
        self.assertEqual((stock(1001913),store.state.wallets['bound_silver']),(0,silver+2200000))
        after_purchase = dict(store.state.wallets)

        saved = store.path.read_bytes()
        wrong = ssr_request(DRAW_REQ,(37,71,0),sequence=40,actor=actor)
        self.assertEqual(struct.unpack_from('>i',result(wrong),12),(-120008,))
        self.assertEqual(store.path.read_bytes(),saved)
        for pool,one,ten,tid,other,first_reward,first_item,flags in (
                (36,71,72,3000728,3000774,1061,3000729,0),
                (37,73,74,3000774,3000728,1080,8110311,1)):
            other_stock = stock(other)
            raw = ssr_request(DRAW_REQ,(pool,one,0),sequence=one,actor=actor)
            saved = store.path.read_bytes()
            with patch('native_inventory_store.atomic_replace',side_effect=OSError('isolated fitting write failure')):
                self.assertEqual(struct.unpack_from('>i',result(raw),12),(-120008,))
            self.assertEqual(store.path.read_bytes(),saved)
            packet = result(raw)
            self.assertEqual(struct.unpack_from('>5i',packet,12),(0,pool,one,0,1))
            cpu = CPU(packet[12:])
            self.assertEqual(cpu.run(0x3cb9ab0),(0,len(packet)-12))
            self.assertEqual(cpu.read(OUTPUT+20,4),first_reward)
            guid = cpu.read(OUTPUT+48,8)
            loaded = next(i for i in store.state.items if i.guid==guid)
            self.assertEqual((loaded.template_id,loaded.flags&1),(first_item,flags))
            self.assertEqual((stock(tid),stock(other)),(10,other_stock))
            saved = store.path.read_bytes()
            self.assertEqual(result(raw),packet)
            self.assertEqual(store.path.read_bytes(),saved)

            packet = result(ssr_request(DRAW_REQ,(pool,ten,0),sequence=ten,actor=actor))
            self.assertEqual(struct.unpack_from('>5i',packet,12),(0,pool,ten,0,10))
            if pool==36:
                self.assertEqual(struct.unpack_from('>i',packet,32+8*36+12),(1050,))
            self.assertEqual((stock(tid),stock(other)),(0,other_stock))
            self.assertEqual(store.state.fitting_lottery['pools'][str(pool)]['count'],11)
            self.assertEqual(store.state.wallets,after_purchase)

        cold = self.fresh()
        self.login(cold)
        self.select(cold,role)
        replies = cold.handle_request(INFO_REQ,ssr_request(INFO_REQ,(0,),actor=actor))
        info = next(p for p in replies if op(p)==INFO_RSP)
        cpu = CPU(info[12:])
        self.assertEqual(cpu.run(0x3cb9e60),(0,len(info)-12))
        self.assertEqual(cpu.read(OUTPUT+4,4),2)
        for offset,pool in ((8,36),(8+0x830,37)):
            self.assertEqual([cpu.read(OUTPUT+offset+4*i,4) for i in range(2)],[pool,11])
        cold_state = cold.active[2].store.state
        self.assertEqual(cold_state.wallets,after_purchase)
        self.assertEqual(cold_state.fitting_lottery,store.state.fitting_lottery)
        self.assertEqual(sorted(cold_state.items,key=lambda i:i.position),
                         sorted(store.state.items,key=lambda i:i.position))

    def test_mall_encore_pack_keys_silver_draw_and_relogin(self):
        from fashion_encore_protocol import CLAIM_REQ, CLAIM_RSP, EXPLORE_REQ, EXPLORE_RSP, INFO_REQ, INFO_RSP
        from static.mall.emulate_empty_actor import CPU, OUTPUT
        from static.test_native_gifts import request as use_item
        from static.test_native_mall import request as buy_request

        role = dict(self.session.roles.roles[0], career=5, level=150)
        save_roles(self.root/'offline_roles.json', [role])
        current = self.fresh()
        self.login(current)
        self.select(current, role)
        actor = role['actor_id']
        store = current.active[2].store
        store.wall_clock = lambda: 1795053600
        now = store.mono_clock()
        store.mono_clock = current.gifts.clock = lambda: now
        current.fashion_encore.randbelow = lambda ceiling: 99 if ceiling==100 else 0

        def stock(state, tid):
            return sum(i.count for i in state.items if i.template_id==tid)

        def explore(target, count, sequence, expected):
            body = struct.pack('>iii', 11, 0, count)
            raw = bytearray(partner_request(EXPLORE_REQ,actor,body))
            struct.pack_into('>I',raw,12,sequence)
            packets = target.handle_request(EXPLORE_REQ, bytes(raw))
            result = next(p for p in packets if op(p)==EXPLORE_RSP)
            self.assertEqual(struct.unpack_from('>i',result,12),(expected,),self.events[-4:])
            return result

        wallet = store.state.wallets['points']
        silver = store.state.wallets.get('bound_silver',0)
        purchased = current.handle_request(0x3a6b,buy_request([(11482,11,5500,0)],actor=actor))
        self.assertEqual(struct.unpack_from('>i',next(p for p in purchased if op(p)==0x3a6c),12),(0,))
        self.assertEqual(store.state.wallets['points'],wallet-5500)
        self.assertEqual((stock(store.state,3000779),stock(store.state,1001913)),(11,11))
        self.assertTrue(all(i.flags&1 for i in store.state.items if i.template_id in (3000779,1001913)))

        silver_box = next(i for i in store.state.items if i.template_id==1001913)
        used = current.handle_request(0x3e80,use_item(slot=silver_box.position,actor=actor,batch=11))
        self.assertEqual(struct.unpack_from('>i',next(p for p in used if op(p)==0x3e81),13),(0,))
        self.assertEqual(stock(store.state,1001913),0)
        self.assertEqual(store.state.wallets['bound_silver'],silver+1100000)

        stale = current
        current = self.fresh()
        self.login(current)
        self.select(current,role)
        store = current.active[2].store
        store.wall_clock = stale.active[2].store.wall_clock
        current.fashion_encore.randbelow = stale.fashion_encore.randbelow
        first = explore(current,1,41,0)
        cpu = CPU(first[12:])
        self.assertEqual(cpu.run(0x3ae4f50),(0,len(first)-12))
        self.assertEqual([cpu.read(OUTPUT+4*i,4) for i in range(6)],[0,11,0,1,1,2])
        self.assertEqual([cpu.read(OUTPUT+24+4*i,4) for i in range(4)],[3000780,1,3000781,1])
        self.assertEqual((stock(store.state,3000779),stock(store.state,3000780)),(10,1))
        saved = store.path.read_bytes()
        self.assertEqual(explore(current,1,41,0),first)
        explore(stale,10,42,-120008)
        self.assertEqual(store.path.read_bytes(),saved)
        with patch('native_inventory_store.atomic_replace',side_effect=OSError('isolated encore write failure')):
            explore(current,10,43,-120008)
        self.assertEqual(store.path.read_bytes(),saved)

        ten = explore(current,10,43,0)
        self.assertEqual(struct.unpack_from('>4iIi',ten,12),(0,11,0,10,1,1))
        self.assertEqual((stock(store.state,3000779),stock(store.state,3000780)),(0,11))
        claim = partner_request(CLAIM_REQ,actor,struct.pack('>iiq',10,1,0))
        replies = current.handle_request(CLAIM_REQ,claim)
        self.assertEqual(struct.unpack_from('>iii',next(p for p in replies if op(p)==CLAIM_RSP),12),(0,10,1))
        reward = current.fashion_encore.rewards['rewards']['1908454']
        self.assertEqual(stock(store.state,3000780),11+dict(zip(reward['item_ids'],reward['counts'],strict=True))[3000780])
        saved = store.path.read_bytes()
        current.handle_request(CLAIM_REQ,claim)
        self.assertEqual(store.path.read_bytes(),saved)
        cold = self.fresh()
        self.login(cold)
        self.select(cold,role)
        replies = cold.handle_request(INFO_REQ,partner_request(INFO_REQ,actor,bytes(1)))
        self.assertEqual(struct.unpack_from('>3i',next(p for p in replies if op(p)==INFO_RSP),12),(0,33,11))
        cold_state = cold.active[2].store.state
        self.assertEqual(cold_state.wallets,store.state.wallets)
        self.assertEqual(cold_state.fashion_encore,store.state.fashion_encore)
        self.assertEqual(sorted(cold_state.items,key=lambda i:i.position),
                         sorted(store.state.items,key=lambda i:i.position))

    def test_mall_2841_gift_purchase_open_replay_and_cold_login(self):
        from static import test_native_gifts as gift_wire, test_native_mall as mall_wire

        role = dict(self.session.roles.roles[0], career=5, level=160)
        save_roles(self.root/'offline_roles.json', [role])
        session = self.fresh()
        self.login(session)
        self.select(session, role)
        mall = session.active[2]
        store = mall.store
        actor = role['actor_id']
        store.wall_clock = lambda: 1795053600
        points = store.state.wallets['points']

        purchase = mall_wire.request([(2841, 1, 12800, 0)], tick=710, actor=actor)
        bought = session.handle_request(0x3a6b, purchase)
        result = next(packet for packet in bought if op(packet) == 0x3a6c)
        self.assertEqual(struct.unpack_from('>i', result, 12), (0,))
        self.assertEqual(store.state.wallets['points'], points - 12800)
        box, = [item for item in store.state.items if item.template_id == 2490255]
        self.assertEqual((box.count, box.flags), (1, 0))
        self.assertFalse(any(item.template_id in (6000413, 6000419) for item in store.state.items))

        opening = gift_wire.request(tick=711, slot=box.position, actor=actor)
        self.assertEqual(gift_wire.error(session.handle_request(0x3e80, opening)), 0)

        def reward_state(current_store):
            return {tid: sorted(item.flags for item in current_store.state.items
                                if item.template_id == tid) for tid in (6000413, 6000419)}

        expected = {6000413: [0], 6000419: [0]}
        self.assertFalse(any(item.template_id == 2490255 for item in store.state.items))
        self.assertEqual(reward_state(store), expected)
        self.assertEqual(store.state.wallets['points'], points - 12800)

        saved = store.path.read_bytes()
        self.assertEqual(gift_wire.error(session.handle_request(0x3e80, opening)), 0)
        replayed_purchase = session.handle_request(0x3a6b, purchase)
        self.assertEqual(struct.unpack_from('>i', next(packet for packet in replayed_purchase
                         if op(packet) == 0x3a6c), 12), (0,))
        self.assertEqual(store.path.read_bytes(), saved)
        session.close()

        cold = self.fresh()
        self.login(cold)
        self.select(cold, role)
        reloaded = cold.active[2].store
        self.assertEqual(reloaded.state.wallets['points'], points - 12800)
        self.assertEqual(reloaded.state.receipts, store.state.receipts)
        self.assertEqual(reward_state(reloaded), expected)
        self.assertFalse(any(item.template_id == 2490255 for item in reloaded.state.items))
        cold.close()

    def test_rare_collection_theme_gifts_unlock_switch_and_reload(self):
        from copy import deepcopy

        from native_purchase_store import Offer, PurchaseError
        from static import test_native_gifts as gift_wire

        unlocks = ((18071, 2, '酒酽花浓'), (18072, 3, '阳和启蛰'))
        role = dict(self.session.roles.roles[0], career=5, level=160)
        actor = role['actor_id']
        save_roles(self.root/'offline_roles.json', [role])

        def enter():
            session = self.fresh()
            self.addCleanup(session.close)
            self.login(session)
            self.select(session, role)
            ready = struct.pack('>III', session.travel.location['map_id'], 0, 0)
            session.handle_request(0xd47, partner_request(0xd47, actor, ready))
            self.assertTrue(session.scene_ready)
            return session, session.active[2]

        def send(session, mid, tick, body=b'', owner=actor):
            packet = struct.pack('>IIQQI', 28+len(body), mid, tick, owner, mid)+body
            return session.handle_request(mid, packet)

        def body(packets, mid):
            packet, = [p for p in packets if op(p) == mid]
            return packet[12:]

        def assert_themes(packets, selected, *owned):
            payload = body(packets, 0x356d)
            self.assertEqual(payload, struct.pack('>11i', 0, 0, 2, 1, 2, 0, 0, 0, 0, selected, len(owned))
                             + b''.join(struct.pack('>i', theme) for theme in owned))

        session, mall = enter()
        store = mall.store
        proposed = deepcopy(store.state)
        for tid in (18071, 18072, 18073):
            store._deliver(proposed, Offer(f'test.theme.{tid}', tid, 2, 'points', 0, 1), 1)
        store._commit(proposed)
        mall._restore()
        slots = {item.template_id: item.position for item in store.state.items if item.template_id in (18071, 18072, 18073)}
        opened = {}

        def switch(session, theme, tick):
            return struct.unpack('>ii', body(send(session, 0x357c, tick, struct.pack('>i', theme)), 0x357d))

        def open_box(session, tid, tick, batch=1):
            return session.handle_request(0x3e80, gift_wire.request(tick, slots[tid], actor, batch=batch))

        original = store.path.read_bytes()
        assert_themes(send(session, 0x356c, 600), 0)
        self.assertEqual(switch(session, 2, 601), (-120008, 2))
        self.assertEqual(send(session, 0x357c, 602, struct.pack('>i', 2), actor+1), [])
        self.assertEqual(send(session, 0x357c, 603, b'\0'), [])
        self.assertEqual(gift_wire.error(open_box(session, 18071, 604, batch=2)), -120008)
        self.assertEqual(gift_wire.error(open_box(session, 18073, 605, batch=2)), -120008)
        self.assertEqual(store.path.read_bytes(), original)
        with patch('native_inventory_store.atomic_replace', side_effect=OSError('theme save failed')):
            self.assertEqual(gift_wire.error(open_box(session, 18071, 606)), -120008)
        self.assertEqual(store.path.read_bytes(), original)
        self.assertEqual(store.state.rare_collection_themes, {})

        for tid, theme, name in unlocks:
            tick = 604+theme
            packets = open_box(session, tid, tick)
            opened[tid] = tick
            self.assertEqual(gift_wire.error(packets), 0)
            self.assertEqual(body(packets, 0x357e), struct.pack('>i', theme))
            self.assertIn(f'已解锁琉璃宝盒界面主题【{name}】'.encode(), body(packets, 0x1343))
            self.assertEqual(next(item.count for item in store.state.items if item.template_id == tid), 1)
            saved = store.path.read_bytes()
            duplicate = open_box(session, tid, tick+20)
            self.assertEqual(gift_wire.error(duplicate), -120008)
            self.assertIn(f'已经解锁了琉璃宝盒界面主题【{name}】'.encode(), body(duplicate, 0x1343))
            self.assertEqual(store.path.read_bytes(), saved)
        assert_themes(send(session, 0x356c, 610), 0, 2, 3)
        duplicate = open_box(session,18073,629)
        self.assertEqual(gift_wire.error(duplicate),-120008)
        self.assertIn('均已解锁'.encode(),body(duplicate,0x1343))

        saved = store.path.read_bytes()
        with patch('native_inventory_store.atomic_replace', side_effect=OSError('theme switch failed')):
            self.assertEqual(switch(session, 2, 611), (-120008, 2))
        self.assertEqual(store.path.read_bytes(), saved)
        self.assertEqual(store.state.rare_collection_themes, dict(selected=0, from_gift=[2, 3]))
        self.assertEqual(switch(session, 2, 611), (0, 2))
        self.assertEqual(switch(session, 0, 612), (0, 0))
        self.assertEqual(switch(session, 3, 613), (0, 3))
        saved = store.path.read_bytes()
        self.assertEqual(switch(session, 2, 611), (0, 3))
        replay = open_box(session, 18071, opened[18071])
        self.assertEqual(gift_wire.error(replay), 0)
        assert_themes(replay, 3, 2, 3)
        invalid = deepcopy(store.state)
        invalid.rare_collection_themes['selected'] = 4
        with self.assertRaisesRegex(PurchaseError, '琉璃宝盒主题'):
            store._serialize(invalid)
        self.assertEqual(store.path.read_bytes(), saved)

        session.close()
        cold, reloaded_mall = enter()
        reloaded = reloaded_mall.store.path.read_bytes()
        assert_themes(send(cold, 0x356c, 620), 3, 2, 3)
        self.assertEqual(gift_wire.error(open_box(cold, 18071, 621)), -120008)
        self.assertEqual(reloaded_mall.store.path.read_bytes(), reloaded)
        self.assertEqual({item.template_id:item.count for item in reloaded_mall.store.state.items
                          if item.template_id in slots}, {18071:1, 18072:1, 18073:2})

    def test_mall_two_mount_box_families_buy_open_and_collect_all_four_results(self):
        from copy import deepcopy
        from fashion_protocol import UPGRADE, build_set_wire
        from native_career_speed_owner import decode as decode_speed
        from native_purchase_store import Offer, PurchaseStore
        from npc_terrain import TerrainBridge
        from role_fashion_projection import project_role_fashion
        from static.learning.test_fashion_spatial_cast import request as cast_request
        from static.test_campaign_coin_exchange import request as exchange_request
        from static.test_native_market import error as market_error
        from static.test_native_gifts import request as open_box, error as gift_error
        from static.test_native_mall import request as buy_request

        role = dict(self.session.roles.roles[0], career=5, level=150)
        save_roles(self.root/'offline_roles.json', [role])
        clock = 100.
        shutil.copyfile(HERE/'offline_world_mob_rules.json',self.root/'offline_world_mob_rules.json')
        terrain = TerrainBridge(clock=lambda:clock)
        terrain.bind(lambda _:None)
        session = create_career_handlers(CANDIDATE,lambda *a,**kw:self.events.append((a,kw)),terrain=terrain)[0]
        self.login(session)
        self.select(session, role)
        store = session.active[2].store
        actor = role['actor_id']
        store.wall_clock = lambda: 1795053600
        ready = struct.pack('>III',session.travel.location['map_id'],0,0)
        session.handle_request(0xd47,partner_request(0xd47,actor,ready))
        skills = session.active[0]
        skills.entry_skills.clock = lambda:clock
        session.world_mobs.clock = lambda:clock
        store.mono_clock = session.gifts.clock = lambda: clock
        wallet = store.state.wallets['points']
        bought = session.handle_request(0x3a6b, buy_request([(8230,2,1760,0),(8798,2,1760,0)], actor=actor))
        self.assertEqual(struct.unpack_from('>i', next(p for p in bought if op(p)==0x3a6c), 12), (0,))
        self.assertEqual(store.state.wallets['points'], wallet-3520)
        proposed = deepcopy(store.state)
        store._deliver(proposed,Offer('fixture.liuhong-upgrade-feathers',1801119,592,'points',0,1),1)
        store._commit(proposed)
        session.active[2]._restore()
        session.handle_request(0x37de,exchange_request(actor,1,4215))
        for shelf in (13108,13109):
            order = exchange_request(actor,2,4215,shelf=shelf,count=4,sequence=shelf)
            self.assertEqual(market_error(session.handle_request(0x37de,order)),0)
        self.assertFalse(any(i.template_id==1801119 for i in store.state.items))

        def bag_item(tid):
            item = next(i for i in store.state.items if i.template_id==tid)
            self.assertEqual(item.flags & 1, 1)
            return item

        def fashion_action(body):
            packets = session.handle_request(0x48a, partner_request(0x48a,actor,body))
            reply = next(p for p in packets if op(p)==0x48b)
            self.assertEqual(struct.unpack_from('>i',reply,12), (0,))
            return packets, reply

        sample = dict(kind='npc_player_sample',scene=session.npcs.scene,actor=str(actor),map_id=session.npcs.map_id,
                      position=[10000,20000,1500,0],physical_position=[10000,20000,3000],z_factor=2,
                      native_status=dict(water=dict(known=True,value=False,status_enum=24,reason='test',nodes=0,bytes=10),
                                         battle=dict(known=True,value=False,actor_state=0,reason='test',bytes=298)))

        def speed(packets):
            return [decode_speed(p)['walk'] for p in packets if len(p)==32 and op(p)==0xda3 and p[22]==11]

        base_speed, = speed(session.roles.scene_packets)

        def ride_check(flow, bonus):
            nonlocal clock
            self.assertTrue(terrain.receive(sample))
            toggle = cast_request(1108001,flow,actor=actor)
            session.handle_request(0x172,toggle)
            session.accepted_combat(skills.poll_replies())
            clock += 1.21
            self.assertTrue(terrain.receive(sample))
            ridden = session.accepted_combat(skills.poll_replies())
            self.assertEqual(speed(ridden),[base_speed+bonus],self.events[-10:])
            clock += 1.01
            self.assertTrue(terrain.receive(sample))
            session.handle_request(0x172,cast_request(1108001,flow+1,actor=actor))
            dismounted = session.accepted_combat(skills.poll_replies())
            self.assertEqual(speed(dismounted),[base_speed])
            pending = skills.entry_skills.pending
            clock = max(clock,pending['next_at']) + 0.01
            self.assertTrue(terrain.receive(sample))
            session.accepted_combat(skills.poll_replies())
            self.assertIsNone(skills.entry_skills.pending)

        draws = ((1001558,1001554,4017403,0),(1001558,1001555,4017406,1),
                 (2220165,2220166,4017424,0),(2220165,2220167,4017427,1))
        collected = set()
        for i,(box,reward,mount,outcome) in enumerate(draws):
            clock += 1
            session.gifts.randbelow = lambda total: outcome
            opened = open_box(tick=500+2*i, slot=bag_item(box).position, actor=actor)
            self.assertEqual(gift_error(session.handle_request(0x3e80,opened)),0)
            child = open_box(tick=501+2*i, slot=bag_item(reward).position, actor=actor)
            self.assertEqual(gift_error(session.handle_request(0x3e80,child)),0)
            item = bag_item(mount)
            fid, = session.fashion.catalog['by_item'][str(mount)]
            fashion_action(struct.pack('>BBHi',1,2,item.position,601+i))
            self.assertFalse(any(i.guid==item.guid for i in store.state.items))
            self.assertEqual(store.state.fashion_owned[fid],0)
            collected.add(fid)
            outfit = [0]*35
            outfit[13] = fid
            fashion_action(bytes((2,1))+build_set_wire(outfit)+struct.pack('>i',701+i))
            fashion_action(struct.pack('>BBi',3,1,801+i))
            self.assertEqual(project_role_fashion(store.state,now=store.wall_clock())['equipment'][29],mount)
            saved = store.path.read_bytes()
            session.gifts.randbelow = lambda total: self.fail('committed opening redrew reward')
            self.assertEqual(gift_error(session.handle_request(0x3e80,opened)),0)
            self.assertEqual(store.path.read_bytes(),saved)
            ride_check(900+6*i,860)
            for tier, bonus in ((0,860),(1,875)):
                with patch('native_fashion_upgrade.randbelow',return_value=0):
                    _, reply = fashion_action(struct.pack('>Bii',UPGRADE,fid+tier,1000+2*i+tier))
                self.assertEqual(struct.unpack_from('>i',reply,21)[0],fid+tier+1)
                self.assertEqual(project_role_fashion(store.state,now=store.wall_clock())['equipment'][29],mount+tier+1)
                ride_check(902+6*i+2*tier,bonus)
                collected.add(fid+tier+1)

        reloaded = PurchaseStore(store.path,actor,store.policies,wall_clock=store.wall_clock,mono_clock=store.mono_clock)
        self.assertEqual({fid:reloaded.state.fashion_owned[fid] for fid in collected},dict.fromkeys(collected,0))
        self.assertEqual(project_role_fashion(reloaded.state,now=store.wall_clock())['equipment'][29],4017429)
        self.assertEqual(reloaded.state.wallets['points'],wallet-3520)
        self.assertFalse(any(i.template_id in (1083952,1083953) for i in reloaded.state.items))

        session = create_career_handlers(CANDIDATE,lambda *a,**kw:self.events.append((a,kw)),terrain=terrain)[0]
        self.login(session)
        self.select(session,role)
        ready = struct.pack('>III',session.travel.location['map_id'],0,0)
        session.handle_request(0xd47,partner_request(0xd47,actor,ready))
        skills = session.active[0]
        skills.entry_skills.clock = session.world_mobs.clock = lambda:clock
        sample.update(scene=session.npcs.scene,map_id=session.npcs.map_id)
        ride_check(930,875)

    def test_mall_relief_orders_buy_use_and_preserve_newer_session_receipts(self):
        from copy import copy
        from static.test_native_mall import request as buy_request
        from native_purchase_store import PurchaseStore

        role = dict(self.session.roles.roles[0], career=5, level=150)
        save_roles(self.root/'offline_roles.json', [role])
        now = 1795053600
        actor = role['actor_id']

        session = self.fresh()
        self.login(session)
        self.select(session, role)
        mall = session.active[2]
        store = mall.store
        store.wall_clock = lambda: now
        for service in (session.calendar.daily, session.calendar.force, session.calendar.force_quick,
                        session.calendar.weekly, session.calendar.activity):
            service.clock = lambda: now
        body = struct.pack('>III', session.travel.location['map_id'], 0, 0)
        session.handle_request(0xd47, partner_request(0xd47, actor, body))
        self.assertTrue(session.scene_ready)
        wallet = store.state.wallets['bound_points']
        order = buy_request([(320, 2, 200, 1), (321, 2, 200, 1)], actor=actor)
        paid = session.handle_request(0x3a6b, order)
        self.assertEqual(struct.unpack_from('>i', next(p for p in paid if op(p) == 0x3a6c), 12), (0,))
        self.assertEqual(store.state.wallets['bound_points'], wallet-400)
        items = {i.template_id: i for i in store.state.items if i.template_id in (9554047, 9554049)}
        self.assertEqual({k: (v.count,v.flags) for k,v in items.items()}, {9554047: (2,0), 9554049: (2,0)})
        stale_mall = copy(mall)
        stale_mall.store = PurchaseStore(store.path, actor, store.policies, wall_clock=lambda: now)
        self.assertEqual(stale_mall.store.persisted_sha256, store.persisted_sha256)
        stale_daily, stale_force = copy(session.calendar.daily), copy(session.calendar.force_quick)
        for stale_handler in (stale_daily, stale_force):
            stale_handler.mall = stale_mall
            stale_handler.nonce = 'e'*32

        def use(target, template, sequence):
            body = struct.pack('>BBHBIHHHi', 3, 2, items[template].position, 0, 0, 1, 0, 0, sequence)
            packets = target.handle_request(0x3e80, partner_request(0x3e80, actor, body))
            result = next(p for p in packets if op(p) == 0x3e81)
            return struct.unpack_from('>i', result, 13)[0], packets

        for tid, number, stale_handler in ((9554047, 701, stale_daily), (9554049, 703, stale_force)):
            self.assertEqual(use(session, tid, number)[0], 0)
            saved = store.path.read_bytes()
            self.assertEqual(use(session, tid, number)[0], 0)
            self.assertEqual(store.path.read_bytes(), saved)
            code, packets = use(stale_handler, tid, number+1)
            self.assertEqual(code, -120008)
            self.assertTrue(any('角色存档已在其他会话更新'.encode() in p for p in packets))
            self.assertEqual(store.path.read_bytes(), saved)
            self.assertEqual(next(i.count for i in store.state.items if i.template_id == tid), 1)

        reloaded = PurchaseStore(store.path, actor, store.policies, wall_clock=lambda: now)
        self.assertEqual(reloaded.state.actor_experience['current'], 400000)
        self.assertEqual(reloaded.state.wallets['xiuwei'], 400000)
        self.assertEqual((reloaded.state.daily_calendar['exp_pool'][5], reloaded.state.daily_calendar['xiuwei_pool'][5]), (0,0))
        self.assertEqual(reloaded.state.wallets['bound_points'], wallet-400)
        self.assertEqual(len(reloaded.state.daily_calendar['history']), 1)
        receipt, = reloaded.state.force_completion['history'].values()
        self.assertEqual(len(receipt['tasks']), 2)
        self.assertEqual(reloaded.state.force_completion['rounds'], 1)

    def test_random_relief_box_delivers_three_usable_tokens_through_role_coordinator(self):
        from copy import deepcopy
        from gift_cached_random_rules import WELCOME_RELIEF_BOX
        from native_purchase_store import Offer
        from static import test_native_gifts as gift_wire

        role = dict(self.session.roles.roles[0], career=5, level=150)
        save_roles(self.root/'offline_roles.json', [role])
        actor = role['actor_id']
        wall = 1795053600
        mono = [100.]

        def enter():
            session = self.fresh()
            self.login(session)
            self.select(session, role)
            store = session.active[2].store
            store.wall_clock = lambda:wall
            session.gifts.clock = store.mono_clock = lambda:mono[0]
            for service in (session.calendar.daily, session.calendar.force, session.calendar.force_quick,
                            session.calendar.weekly, session.calendar.activity):
                service.clock = lambda:wall
            body = struct.pack('>III', session.travel.location['map_id'], 0, 0)
            session.handle_request(0xd47, partner_request(0xd47, actor, body))
            self.assertTrue(session.scene_ready)
            return session, store

        session, store = enter()
        draft = deepcopy(store.state)
        store._deliver(draft, Offer('test.relief.box', WELCOME_RELIEF_BOX, 3, 'points', 0, 1), 1)
        store._commit(draft)
        session.active[2]._restore()

        def request_for(template, tick):
            item = next(item for item in store.state.items if item.template_id==template)
            return gift_wire.request(tick, item.position, actor)

        def use_error(packet):
            replies = session.handle_request(0x3e80, packet)
            ack = next(reply for reply in replies if op(reply)==0x3e81)
            return struct.unpack_from('>i', ack, 13)[0]

        opened = []
        for i, token in enumerate((9554047,9554049,9554048)):
            def select_branch(stop):
                self.assertEqual(stop, 3)
                return i
            session.gifts.randbelow = select_branch
            mono[0] += 1
            packet = request_for(WELCOME_RELIEF_BOX, 740+i)
            self.assertEqual(use_error(packet), 0)
            drop = next(item for item in store.state.items if item.template_id==token)
            self.assertEqual((drop.flags, drop.count), (1, 1))
            self.assertEqual(use_error(request_for(token, 750+i)), 0)
            self.assertNotIn(token, {item.template_id for item in store.state.items})
            opened.append(packet)
        self.assertEqual(len(store.state.daily_calendar['history']), 2)
        self.assertEqual(len(store.state.force_completion['history']), 1)
        self.assertEqual(store.state.wallets['xiuwei'], 400000)
        self.assertNotIn(WELCOME_RELIEF_BOX, {item.template_id for item in store.state.items})
        expected = store.state
        session.gifts.randbelow = lambda _:self.fail('重送时不应重新抽取减负令')
        saved = store.path.read_bytes()
        for packet in opened:
            self.assertEqual(use_error(packet), 0)
        self.assertEqual(store.path.read_bytes(), saved)

        session, store = enter()
        self.assertEqual(store.state.daily_calendar, expected.daily_calendar)
        self.assertEqual(store.state.force_completion, expected.force_completion)
        self.assertEqual(store.state.wallets['xiuwei'], 400000)
        self.assertTrue({WELCOME_RELIEF_BOX, 9554047, 9554049, 9554048}.isdisjoint(
            item.template_id for item in store.state.items
        ))

    def test_mall_medal_tickets_purchase_quick_complete_experience_and_relogin(self):
        from datetime import datetime
        from static.mall.emulate_empty_actor import CPU, OUTPUT, STREAM
        import medal_protocol as medal
        import native_medal_challenges as challenge

        role = dict(self.session.roles.roles[0], career=5, level=160)
        save_roles(self.root/'offline_roles.json', [role])
        session = self.fresh()
        self.login(session)
        self.select(session, role)
        mall = session.active[2]
        store = mall.store
        actor = role['actor_id']
        now = datetime.fromisoformat('2026-11-19T08:40:00+08:00').timestamp()
        store.wall_clock = lambda: now

        def decode(mid, body):
            cpu = CPU(body)
            cpu.reg.update(rdx=mid, r8=STREAM)
            self.assertEqual(cpu.run(0x3cb6d00), (0, len(body)))
            return cpu

        def send(mid, challenge_id, *, error=0, state=None, target=session):
            body = struct.pack('>i', challenge_id)
            self.assertEqual(decode(mid, body).read(OUTPUT, 4), challenge_id)
            reply = mid + 1
            packets = target.handle_request(mid, partner_request(mid, actor, body))
            packet = next(p for p in packets if op(p) == reply)
            cpu = decode(reply, packet[12:])
            self.assertEqual((cpu.read(OUTPUT, 4), cpu.read(OUTPUT+4, 4)), (challenge_id, error & 0xffffffff))
            if state is not None:
                update = next(p for p in packets if op(p) == challenge.INFO_SYNC)
                cpu = decode(challenge.INFO_SYNC, update[12:])
                self.assertEqual((cpu.read(OUTPUT, 4), cpu.read(OUTPUT+4, 4)), (challenge_id, state))
            else:
                self.assertFalse(any(op(p) == challenge.INFO_SYNC for p in packets))
            return packets

        def tickets():
            return sum(i.count for i in store.state.items if i.template_id == challenge.TICKET)

        sale = struct.pack('>BiiiiB', 0, 1, 10645, 7, 3500, 1)+bytes(5)+struct.pack('>ii', -1, 0)
        wallet = store.state.wallets['bound_points']
        bought = session.handle_request(0x3a6b, partner_request(0x3a6b, actor, sale))
        self.assertEqual(struct.unpack_from('>i', next(p for p in bought if op(p) == 0x3a6c), 12), (0,))
        self.assertEqual((store.state.wallets['bound_points'], tickets()), (wallet-3500, 7))
        self.assertTrue(all(i.flags & 1 for i in store.state.items if i.template_id == challenge.TICKET))

        saved = store.path.read_bytes()
        now = datetime.fromisoformat('2026-11-15T23:59:59+08:00').timestamp()
        send(challenge.QUICK_REQ, 6051, error=-120008)
        now += 1
        premature = send(challenge.REWARD_REQ, 6051, error=-120008)
        self.assertFalse(any(op(p) == medal.EXP_SYNC for p in premature))
        wrong_actor = partner_request(challenge.QUICK_REQ, actor+1, struct.pack('>i', 6051))
        self.assertEqual(session.handle_request(challenge.QUICK_REQ, wrong_actor), [])
        truncated = partner_request(challenge.QUICK_REQ, actor, bytes(3))
        self.assertEqual(session.handle_request(challenge.QUICK_REQ, truncated), [])
        with patch('native_inventory_store.atomic_replace', side_effect=OSError('ticket write failed')):
            with self.assertRaisesRegex(OSError, 'ticket write failed'):
                send(challenge.QUICK_REQ, 6051, state=2)
        self.assertEqual(store.path.read_bytes(), saved)
        self.assertEqual((store.state.medals, store.state.medal_challenges, tickets()), ({}, {}, 7))

        for challenge_id, cost, season, track, gained in ((6051, 1, 37, 0, 50), (6054, 2, 37, 0, 100),
                                                         (6090, 1, 1012, 1001, 50), (6097, 3, 1012, 1001, 150)):
            key = f'{season}.{track}'
            previous = store.state.medals.get(key, {'experience': 0})['experience']
            count = tickets()
            completed = send(challenge.QUICK_REQ, challenge_id, state=2)
            self.assertFalse(any(op(p) == medal.EXP_SYNC for p in completed))
            self.assertEqual(tickets(), count-cost)
            self.assertEqual(store.state.medals.get(key, {'experience': 0})['experience'], previous)
            saved = store.path.read_bytes()
            send(challenge.QUICK_REQ, challenge_id, state=2)
            self.assertEqual(store.path.read_bytes(), saved)
            with patch('native_inventory_store.atomic_replace', side_effect=OSError('experience write failed')):
                with self.assertRaisesRegex(OSError, 'experience write failed'):
                    send(challenge.REWARD_REQ, challenge_id, state=3)
            self.assertEqual(store.path.read_bytes(), saved)
            self.assertEqual(store.state.medal_challenges[str(challenge_id)], 2)
            claimed = send(challenge.REWARD_REQ, challenge_id, state=3)
            experience = next(p for p in claimed if op(p) == medal.EXP_SYNC)
            self.assertEqual(struct.unpack('>iii', experience[12:]), (season, track, previous+gained))
            self.assertEqual(tickets(), count-cost)
            saved = store.path.read_bytes()
            send(challenge.REWARD_REQ, challenge_id, state=3)
            send(challenge.QUICK_REQ, challenge_id, state=3)
            self.assertEqual(store.path.read_bytes(), saved)

        send(challenge.QUICK_REQ, 6058, error=-120008)
        self.assertEqual(store.path.read_bytes(), saved)
        self.assertEqual(tickets(), 0)
        for season, track, experience in ((37, 0, 150), (1012, 1001, 200)):
            body = struct.pack('>ii', season, track)
            found, = session.handle_request(medal.QUERY_REQ, partner_request(medal.QUERY_REQ, actor, body))
            self.assertEqual(struct.unpack_from('>iiiiiiBB', found, 12), (season, track, 0, season, track, experience, 0, 0))
            before = store.state.wallets['bound_silver']
            body = struct.pack('>iiiBBB', season, track, 1, 1, 0, 0)
            rewards = session.handle_request(medal.REWARD_REQ, partner_request(medal.REWARD_REQ, actor, body))
            reply = next(p for p in rewards if op(p) == medal.REWARD_RSP)
            self.assertEqual(struct.unpack('>iiiiBBB', reply[12:]), (season, track, 0, 1, 1, 0, 0))
            if season == 37:
                self.assertEqual(store.state.wallets['bound_silver'], before+100000)

        now = datetime.fromisoformat('2026-11-19T08:40:00+08:00').timestamp()
        cold = self.fresh()
        self.login(cold)
        self.select(cold, role)
        cold_store = cold.active[2].store
        cold_store.wall_clock = lambda: now
        self.assertEqual(cold_store.state.medals, store.state.medals)
        self.assertEqual(cold_store.state.medal_challenges, {'6051': 3, '6054': 3, '6090': 3, '6097': 3})
        packet = challenge.initial(cold_store)
        cpu = decode(challenge.DATA_SYNC, packet[12:])
        self.assertEqual(cpu.read(OUTPUT, 4), 78)
        self.assertEqual(cpu.read(OUTPUT+14404, 4), 10)
        states = {cpu.read(OUTPUT+4+8*i, 4): cpu.read(OUTPUT+8+8*i, 4) for i in range(78)}
        self.assertEqual({key for key, value in states.items() if value == 3}, {6051, 6054, 6090, 6097})
        self.assertEqual(set(states.values()), {1, 3})
        saved = cold_store.path.read_bytes()
        send(challenge.REWARD_REQ, 6097, state=3, target=cold)
        now = datetime.fromisoformat('2026-11-23T00:00:00+08:00').timestamp()
        archived = challenge.initial(cold_store)
        self.assertEqual(struct.unpack_from('>i', archived, 12), (4,))
        self.assertEqual(dict(struct.iter_unpack('>ii', archived[16:48])),
                         {6051: 3, 6054: 3, 6090: 3, 6097: 3})
        send(challenge.QUICK_REQ, 6058, error=-120008, target=cold)
        send(challenge.REWARD_REQ, 6097, state=3, target=cold)
        self.assertEqual(cold_store.path.read_bytes(), saved)

    def test_medal_claims_recover_saved_signin_and_allow_expired_earned_rewards(self):
        import copy
        from datetime import datetime
        import medal_protocol as medal
        import native_medal_challenges as challenge
        import welfare_state
        from welfare_protocol import build_signin

        role = dict(self.session.roles.roles[0], career=5, level=160)
        save_roles(self.root/'offline_roles.json', [role])
        session = self.fresh()
        self.login(session)
        self.select(session, role)
        store = session.active[2].store
        actor = role['actor_id']
        now = datetime.fromisoformat('2026-11-23T12:00:00+08:00').timestamp()
        store.wall_clock = lambda: now
        proposed = copy.deepcopy(store.state)
        proposed.welfare = welfare_state.initial()
        welfare_state.register(proposed.welfare, datetime(2026, 11, 22).date())
        # 旧存档已有签到领奖，尚无战令完成记录。
        proposed.welfare['claimed_day'] = 20261122
        proposed.welfare['history']['calendar.signin.20261122'] = build_signin().hex()
        store._commit(proposed)
        before = copy.deepcopy(store.state)
        saved = store.path.read_bytes()

        def send_challenge(challenge_id, mid=challenge.REWARD_REQ, target=session, error=0):
            raw = partner_request(mid, actor, struct.pack('>i', challenge_id))
            packets = target.handle_request(mid, raw)
            reply = next(packet for packet in packets if op(packet) == mid+1)
            self.assertEqual(struct.unpack_from('>ii', reply, 12), (challenge_id, error))
            return packets

        with patch('native_inventory_store.atomic_replace', side_effect=OSError('signin recovery write failed')):
            with self.assertRaisesRegex(OSError, 'signin recovery write failed'):
                send_challenge(6059)
        self.assertEqual(store.state, before)
        self.assertEqual(store.path.read_bytes(), saved)
        # 与实际客户端同一领取消息，恢复与经验入账必须在同一事务内。
        send_challenge(6059)
        self.assertEqual(store.state.medal_challenges, {'6020': 2, '6059': 3})
        send_challenge(6020)
        self.assertEqual(store.state.medal_challenges, {'6020': 3, '6059': 3})
        _, challenges = challenge.catalogue()
        self.assertEqual(store.state.medals['37.0']['experience'], challenges[6020].experience)
        self.assertEqual(store.state.medals['1012.1001']['experience'], challenges[6059].experience)
        saved = store.path.read_bytes()
        send_challenge(6059)
        send_challenge(6020)
        send_challenge(6021, error=-120008)
        send_challenge(6021, challenge.QUICK_REQ, error=-120008)
        self.assertEqual(store.path.read_bytes(), saved)

        # 分别覆盖免费、珍藏和华裳档位，客户端均发送三个领取标记。
        proposed = copy.deepcopy(store.state)
        proposed.medals['37.0']['experience'] = 1000
        proposed.medals['1012.1001'].update(tier=2, experience=1000)
        store._commit(proposed)
        before = copy.deepcopy(store.state)
        saved = store.path.read_bytes()

        def claim(season, medal_id, flags=(1, 1, 1), target=session, error=0):
            body = struct.pack('>iiiBBB', season, medal_id, 1, *flags)
            packets = target.handle_request(medal.REWARD_REQ, partner_request(medal.REWARD_REQ, actor, body))
            reply = next(packet for packet in packets if op(packet) == medal.REWARD_RSP)
            fields = struct.unpack('>iiiiBBB', reply[12:])
            self.assertEqual(fields[:4], (season, medal_id, error, 1))
            return fields[4:]

        with patch('native_inventory_store.atomic_replace', side_effect=OSError('expired level reward write failed')):
            with self.assertRaisesRegex(OSError, 'expired level reward write failed'):
                claim(37, 0)
        self.assertEqual(store.state, before)
        self.assertEqual(store.path.read_bytes(), saved)
        self.assertEqual(claim(37, 0), (1, 0, 0))
        self.assertEqual(store.state.wallets['bound_silver'], before.wallets['bound_silver']+100000)
        self.assertEqual(store.state.wallets['bound_points'], before.wallets['bound_points'])
        self.assertEqual(claim(1012, 1001), (1, 1, 0))
        saved = store.path.read_bytes()
        claim(37, 0)
        claim(1012, 1001)
        claim(37, 0, (0, 1, 0), error=-120008)
        claim(1012, 1001, (0, 0, 1), error=-120008)
        self.assertEqual(store.path.read_bytes(), saved)
        proposed = copy.deepcopy(store.state)
        proposed.medals['37.0']['tier'] = 2
        store._commit(proposed)
        self.assertEqual(claim(37, 0), (1, 1, 0))
        self.assertEqual(store.state.wallets['bound_silver'], before.wallets['bound_silver']+100000)
        self.assertEqual(store.state.wallets['bound_points'], before.wallets['bound_points']+3000)

        from native_medals import claim_expired_rewards
        before = copy.deepcopy(store.state)
        saved = store.path.read_bytes()
        with patch('native_inventory_store.atomic_replace', side_effect=OSError('expired settlement write failed')):
            with self.assertRaisesRegex(OSError, 'expired settlement write failed'):
                claim_expired_rewards(session.active[2])
        self.assertEqual(store.state, before)
        self.assertEqual(store.path.read_bytes(), saved)
        cold = self.fresh()
        self.login(cold)
        packets = self.select(cold, role)
        cold_store = cold.active[2].store
        cold_store.wall_clock = lambda: now
        self.assertTrue(any('已补领到期战令'.encode() in packet for packet in packets))
        self.assertEqual(cold_store.state.medals['37.0'],
                         dict(tier=2, experience=1000, claimed={str(i): 3 for i in range(1, 12)}))
        self.assertEqual(cold_store.state.medals['1012.1001'],
                         dict(tier=2, experience=1000, claimed={str(i): 3 for i in range(1, 7)}))
        self.assertEqual(cold_store.state.medal_challenges, store.state.medal_challenges)
        saved = cold_store.path.read_bytes()
        self.assertEqual(claim_expired_rewards(cold.active[2]), [])
        claim(37, 0, target=cold)
        send_challenge(6059, target=cold)
        self.assertEqual(cold_store.path.read_bytes(), saved)
        packet, = cold.handle_request(medal.QUERY_REQ, partner_request(medal.QUERY_REQ, actor, struct.pack('>ii', 37, 0)))
        self.assertEqual(struct.unpack_from('>iii', packet, 12), (37, 0, 0))

    def test_medal_signin_recovery_uses_claim_dates_and_persists_on_entry(self):
        import copy
        from datetime import datetime
        import native_medal_challenges as challenge
        from native_purchase_store import PurchaseStore
        import welfare_state
        from welfare_protocol import build_signin

        now = datetime.fromisoformat('2026-11-23T12:00:00+08:00').timestamp()
        path = self.root/'medal-signin-history.mall.json'
        store = PurchaseStore(path, 123, {}, wall_clock=lambda: now)
        proposed = copy.deepcopy(store.state)
        welfare_state.register(proposed.welfare, datetime(2026, 11, 22).date())
        store._commit(proposed)
        challenge.initial(store)
        self.assertEqual(store.state.medal_challenges, {})
        proposed = copy.deepcopy(store.state)
        proposed.welfare['claimed_day'] = 20261123
        proposed.welfare['history']['calendar.signin.20261018'] = build_signin().hex()
        store._commit(proposed)
        challenge.initial(store)
        self.assertEqual(store.state.medal_challenges, {'6098': 2, '6249': 2})
        proposed = copy.deepcopy(store.state)
        proposed.welfare['history']['calendar.signin.20261019'] = build_signin().hex()
        store._commit(proposed)
        saved = path.read_bytes()
        with patch('native_inventory_store.atomic_replace', side_effect=OSError('entry recovery write failed')):
            with self.assertRaisesRegex(OSError, 'entry recovery write failed'):
                challenge.initial(store)
        self.assertEqual(path.read_bytes(), saved)
        self.assertEqual(store.state.medal_challenges, {'6098': 2, '6249': 2})
        packet = challenge.initial(store)
        self.assertEqual(dict(struct.iter_unpack('>ii', packet[16:32])), {6020: 2, 6059: 2})
        loaded = PurchaseStore(path, 123, {}, wall_clock=lambda: now)
        self.assertEqual(loaded.state.medal_challenges, {'6020': 2, '6059': 2, '6098': 2, '6249': 2})
        self.assertEqual(loaded.state.medals, {})
        saved = path.read_bytes()
        self.assertEqual(challenge.initial(loaded), packet)
        self.assertEqual(path.read_bytes(), saved)

    def test_medal_challenges_record_natural_progress_and_restore(self):
        import copy
        from datetime import datetime
        from types import SimpleNamespace
        import native_medal_challenges as challenge
        from native_purchase_store import ItemPolicy, PurchaseStore
        import weekly_calendar_events

        actor = 281475032260659
        now = datetime.fromisoformat('2026-11-19T08:40:00+08:00').timestamp()
        path = self.root/'medal_purchase_save.json'
        policies = {challenge.TICKET: ItemPolicy('normal', 100, allowed_flags=(0, 1))}
        store = PurchaseStore(path, actor, policies, wall_clock=lambda: now)
        store._commit(store.state)
        mall = SimpleNamespace(store=store, _restore=lambda: None,
                               snapshot_packets=lambda: [], money=lambda: b'')
        self.session.active = [None, None, mall]

        before = copy.deepcopy(store.state)
        proposed = copy.deepcopy(store.state)
        weekly_calendar_events.record_identity(proposed, before, 'arrest_finish', {}, 160, now)
        self.assertEqual(proposed.medal_challenges.get('6041'), challenge.COMPLETE)
        def commit_arrest(*_):
            store._commit(proposed)
            return []

        with patch.object(self.session, '_dispatch_observed_request', side_effect=commit_arrest):
            updates = self.session._dispatch_request(
                challenge.REWARD_REQ,
                partner_request(challenge.REWARD_REQ, actor, struct.pack('>i', 6041)),
            )
        self.assertEqual({struct.unpack('>ii', packet[12:]) for packet in updates},
                         {(6041, challenge.COMPLETE), (6080, challenge.COMPLETE)})
        mall._restore()

        def dispatch_challenge(mid, inner):
            return challenge.handle_request(mall, mid, inner)

        with patch.object(self.session, '_dispatch_observed_request', side_effect=dispatch_challenge):
            packets = self.session._dispatch_request(
                challenge.REWARD_REQ,
                partner_request(challenge.REWARD_REQ, actor, struct.pack('>i', 6041)),
            )
        reply = next(packet for packet in packets if op(packet) == challenge.REWARD_RSP)
        self.assertEqual(struct.unpack('>ii', reply[12:]), (6041, 0))
        statuses = [packet for packet in packets if op(packet) == challenge.INFO_SYNC]
        self.assertEqual(len(statuses), 1)
        status = statuses[0]
        self.assertEqual(struct.unpack('>ii', status[12:]), (6041, challenge.CLAIMED))

        for _ in range(4):
            proposed = copy.deepcopy(store.state)
            challenge.record_statistics(proposed, {8604: 1}, now)
            store._commit(proposed)
        self.assertEqual(store.state.medal_challenge_progress, {'6021': 4})

        resumed_store = PurchaseStore(path, actor, policies, wall_clock=lambda: now)
        self.assertEqual(resumed_store.state.medal_challenge_progress, {'6021': 4})
        proposed = copy.deepcopy(resumed_store.state)
        challenge.record_statistics(proposed, {8604: 1}, now)
        resumed_store._commit(proposed)
        self.assertEqual(resumed_store.state.medal_challenges['6021'], challenge.COMPLETE)
        self.assertEqual(resumed_store.state.medal_challenge_progress, {})
        sync = challenge.initial(resumed_store)
        self.assertEqual(op(sync), challenge.DATA_SYNC)
        body = sync[12:]
        count, = struct.unpack_from('>i', body)
        states = {struct.unpack_from('>ii', body, 4 + 8 * index)
                  for index in range(count)}
        self.assertIn((6021, challenge.COMPLETE), states)
        self.assertIn((6041, challenge.CLAIMED), states)
        self.assertIn((6080, challenge.COMPLETE), states)

    def test_mall_child_skill_books_draw_learning_and_relogin(self):
        import copy
        import child_state
        from child_skill_books import ALREADY_LEARNED,NEEDS_CHILD
        from native_purchase_store import Offer
        from static.companions.test_child_protocol import child,decode,OUTPUT

        role=dict(self.session.roles.roles[0],career=5,level=160)
        save_roles(self.root/'offline_roles.json',[role])
        session=self.fresh()
        self.login(session)
        self.select(session,role)
        mall=session.active[2]
        store=mall.store
        actor=role['actor_id']

        def use(tid,callback,batch=1):
            item=next(i for i in store.state.items if i.template_id==tid)
            body=struct.pack('>BBHBIHHHi',3,2,item.position,0,0,batch,0,0,callback)
            return partner_request(0x3e80,actor,body)

        def result(packets):
            return struct.unpack_from('>i',next(p for p in packets if op(p)==0x3e81),13)[0]

        blue=((1083201,20101),(1083202,20201),(1083203,20301),(1083204,20401),(1083205,20501))
        purple=((1083301,30101),(1083302,30201),(1083304,30401),(1083305,30501))
        proposed=copy.deepcopy(store.state)
        for tid,_ in blue:
            store._deliver(proposed,Offer(f'fixture.book.{tid}',tid,1,'points',0,0),2)
        store._commit(proposed)
        mall._restore()

        cart=struct.pack('>BiiiiB',0,1,8828,4,1400,1)+bytes(5)+struct.pack('>ii',-1,0)
        wallet=store.state.wallets['bound_points']
        paid=session.handle_request(0x3a6b,partner_request(0x3a6b,actor,cart))
        self.assertEqual(struct.unpack_from('>i',next(p for p in paid if op(p)==0x3a6c),12),(0,))
        self.assertEqual(store.state.wallets['bound_points'],wallet-1400)
        tickets=iter((58,68,78,88))
        session.gifts.randbelow=lambda total:next(tickets)
        self.assertEqual(result(session.handle_request(0x3e80,use(2220447,91,4))),0)
        self.assertEqual(store.state.wallets['qingmei_tokens'],240)
        self.assertEqual({i.template_id for i in store.state.items if i.template_id in dict(purple)},set(dict(purple)))
        self.assertTrue(all(i.flags&1 for i in store.state.items if i.template_id in dict(purple)))

        saved=store.path.read_bytes()
        rejection=session.handle_request(0x3e80,use(1083201,92))
        self.assertEqual(result(rejection),-120008)
        self.assertTrue(any(NEEDS_CHILD.encode() in p for p in rejection))
        self.assertEqual(store.path.read_bytes(),saved)
        proposed=copy.deepcopy(store.state)
        proposed.children=child_state.initial()
        proposed.children['children']=[child()]
        store._commit(proposed)
        mall._restore()

        first=use(1083201,100)
        primary_before=session.profile['primary'][:5]
        saved=store.path.read_bytes()
        with patch('native_inventory_store.atomic_replace',side_effect=OSError('skill book write failed')):
            io_failed = session.handle_request(0x3e80,first)
            self.assertEqual([int.from_bytes(packet[4:8], 'big') for packet in io_failed], [0x3e81])
            self.assertEqual(int.from_bytes(io_failed[0][13:17], 'big', signed=True), -120008)
        self.assertEqual(store.path.read_bytes(),saved)
        self.assertEqual(store.state.children['skills']['entries'],[])
        self.assertEqual(session.profile['primary'][:5],primary_before)
        entries=[]
        collect=0
        for callback,(tid,skill) in enumerate(blue+purple,100):
            request=use(tid,callback)
            packets=session.handle_request(0x3e80,request)
            self.assertEqual(result(packets),0)
            collect+=10 if skill<30000 else 19
            for mid,value in ((child_protocol.SKILL_LEARN_SYNC,skill),(child_protocol.SKILL_COLLECTION_SYNC,collect)):
                packet=next(p for p in packets if op(p)==mid)
                cpu,error,length=decode(mid,packet[12:])
                self.assertEqual((error,length,cpu.read(OUTPUT,4)),(0,4,value))
                self.assertNotEqual(decode(mid,packet[12:-1])[1],0)
            entries.append([skill,0,0])
            self.assertEqual(store.state.children['skills']['entries'],entries)
            self.assertEqual(store.state.children['skills']['collect_value'],collect)
            self.assertEqual(session.profile['primary'][:5],[x+collect//10 for x in primary_before])
            self.assertIn(build_cache_sync(session.profile['primary_cache'],session.profile['fight']),packets)
        self.assertEqual(collect,126)
        self.assertEqual(store.state.achievements['counters']['2711'],5)
        self.assertEqual(store.state.achievements['counters']['2712'],4)
        self.assertNotIn('2714',store.state.achievements['counters'])
        saved=store.path.read_bytes()
        self.assertEqual(result(session.handle_request(0x3e80,first)),0)
        self.assertEqual(store.path.read_bytes(),saved)
        duplicate=session.handle_request(0x3e80,use(1083201,115))
        self.assertEqual(result(duplicate),-120008)
        self.assertTrue(any(ALREADY_LEARNED.encode() in p for p in duplicate))
        self.assertEqual(store.path.read_bytes(),saved)

        cold=self.fresh()
        self.login(cold)
        self.select(cold,role)
        self.assertEqual(cold.profile['primary'][:5],[x+12 for x in primary_before])
        self.assertEqual(cold.active[2].store.state.achievements['counters']['2711'],5)
        self.assertEqual(cold.active[2].store.state.achievements['counters']['2712'],4)
        packet,=cold.handle_request(child_protocol.FULL_REQ,partner_request(child_protocol.FULL_REQ,actor,b'\0'))
        cpu,error,length=decode(child_protocol.FULL_SYNC,packet[12:])
        self.assertEqual((error,length),(0,len(packet)-12))
        self.assertEqual(cpu.read(OUTPUT+0x547d,4),126)
        self.assertEqual(cpu.read(OUTPUT+0x5481,4),9)
        self.assertEqual([cpu.read(OUTPUT+0x5485+9*i,4) for i in range(9)],[r[0] for r in entries])

    def test_child_mall_passives_apply_on_practice_and_follow_selected_page(self):
        import copy
        from static.companions.test_child_protocol import child,decode,OUTPUT

        role=dict(self.session.roles.roles[0],career=5,level=160)
        save_roles(self.root/'offline_roles.json',[role])
        session=self.fresh()
        self.login(session)
        self.select(session,role)
        mall=session.active[2]
        store=mall.store
        actor=role['actor_id']
        specs=((20101,{7:80,8:80}), (20201,{2:50,3:50}), (20301,{10:160}),
               (20401,{5:160}), (20501,{0:800}), (30101,{5:128,10:128,38:64}),
               (30201,{2:40,3:40,7:64,8:64,37:64}), (30401,{0:1120}),
               (30501,{2:40,3:40,7:64,8:64,39:32}))
        proposed=copy.deepcopy(store.state)
        first=child()
        first['passive_slots']=[1,1,1,0,0]
        third=copy.deepcopy(first)
        third['index']=3
        third['rid']+=1
        third['growth'][1]=3
        third['passive_slots']=[0]*5
        proposed.children['children']=[first,third]
        proposed.children['skills']['entries']=[[skill,0,0] for skill,_ in specs]
        store._commit(proposed)
        mall._restore()
        original=list(session.profile['fight'])
        original_renjin=session.profile['primary'][5]

        messages={
            child_protocol.SKILL_LOAD_REQ:(child_protocol.SKILL_LOAD_RSP,'4i'),
            child_protocol.SKILL_UNLOAD_REQ:(child_protocol.SKILL_UNLOAD_RSP,'3i'),
            child_protocol.SKILL_UNLOCK_REQ:(child_protocol.SKILL_UNLOCK_RSP,'3i'),
            child_protocol.SKILL_PAGE_SELECT_REQ:(child_protocol.SKILL_PAGE_SELECT_RSP,'B'),
            child_protocol.PRACTICE_REQ:(child_protocol.PRACTICE_RSP,'i'),
        }

        sequence=0
        def handle(mid,*args,status=0,session=session):
            nonlocal sequence
            sequence+=1
            reply,fmt=messages[mid]
            request_body=struct.pack('>'+fmt,*args)
            raw=partner_request(mid,actor,request_body)
            packets=session.handle_request(mid,raw[:8]+struct.pack('>Q',sequence)+raw[16:])
            packet=next(p for p in packets if op(p)==reply)
            cpu,error,length=decode(reply,packet[12:])
            self.assertEqual((error,length),(0,len(packet)-12))
            self.assertEqual(cpu.read(OUTPUT,4),status&0xffffffff)
            return packets

        load,unload=child_protocol.SKILL_LOAD_REQ,child_protocol.SKILL_UNLOAD_REQ
        unlock=child_protocol.SKILL_UNLOCK_REQ
        select,practice=child_protocol.SKILL_PAGE_SELECT_REQ,child_protocol.PRACTICE_REQ
        handle(load,2,1,0,20101)
        self.assertEqual(session.profile['fight'],original)
        handle(practice,2)
        handle(unload,2,1,0)
        first_practice=list(session.profile['fight'])
        handle(load,2,1,0,20101)
        saved=store.path.read_bytes()
        handle(load,2,1,1,20101,status=-120008)
        handle(load,2,1,3,20201,status=-120008)
        handle(unlock,2,1,3,status=-120008)
        handle(load,2,1,1,30301,status=-120008)
        handle(load,2,0,0,20101,status=-120008)
        handle(select,10,status=-120008)
        handle(practice,1,status=-120008)
        self.assertEqual(store.path.read_bytes(),saved)
        self.assertEqual(session.handle_request(load,partner_request(load,actor+1,struct.pack('>4i',2,1,0,20201))),[])
        with patch('native_inventory_store.atomic_replace',side_effect=OSError('passive save failed')):
            handle(load,2,1,0,20201,status=-120008)
        self.assertEqual(store.path.read_bytes(),saved)
        self.assertEqual(session.profile['fight'][7],first_practice[7]+80)

        for skill,deltas in specs:
            packets=handle(load,2,1,0,skill)
            if skill!=20101:
                self.assertIn(build_cache_sync(session.profile['primary_cache'],session.profile['fight']),packets)
            for index,delta in deltas.items():
                self.assertEqual(session.profile['fight'][index],first_practice[index]+delta,(skill,index))
            self.assertEqual(session.profile['primary'][5],original_renjin+(530 if skill==30401 else 0))
            self.assertEqual(store.state.powers[0][1],session.profile['fight'][0])

        handle(select,1)
        self.assertEqual(session.profile['fight'],original)
        handle(load,3,1,0,20501,status=-120008)
        for slot in range(5):
            handle(unlock,3,1,slot)
        self.assertEqual(store.state.children['children'][1]['passive_slots'],[1]*5)
        handle(practice,3)
        third_practice=list(session.profile['fight'])
        handle(practice,0)
        handle(load,3,1,0,20501)
        self.assertEqual(session.profile['fight'],original)
        handle(practice,3)
        self.assertEqual(session.profile['fight'][0],third_practice[0]+800)
        handle(select,0)
        self.assertEqual(session.profile['fight'][39],first_practice[39]+32)
        self.assertEqual(session.profile['fight'][0],first_practice[0])
        cold=self.fresh()
        self.login(cold)
        self.select(cold,role)
        self.assertEqual(cold.profile['fight'],session.profile['fight'])
        handle(unload,2,1,0,session=cold)
        self.assertEqual(cold.profile['fight'],first_practice)
        handle(select,1,session=cold)
        self.assertEqual(cold.profile['fight'][0],third_practice[0]+800)
        handle(practice,0,session=cold)
        self.assertEqual(cold.profile['fight'],original)

    def test_child_food_changes_practice_attributes_and_survives_relogin(self):
        import copy
        from child_adoption import new_child
        from native_purchase_store import Offer
        from static.companions.test_child_protocol import decode

        role=dict(self.session.roles.roles[0],career=5,level=160)
        save_roles(self.root/'offline_roles.json',[role])
        session=self.fresh()
        self.login(session)
        self.select(session,role)
        mall=session.active[2]
        store=mall.store
        actor=role['actor_id']
        proposed=copy.deepcopy(store.state)
        pupil=new_child(dict(name='喂食师妹',nickname='师兄',trend=1,powers=[6,8]),
                        slot=1,rid=0x100000020001,now=int(store.wall_clock()),career=5)
        pupil['prime'][:5]=[200]*5
        pupil['powers'][10][0]=99
        proposed.children['children']=[pupil]
        import child_care
        with patch('child_care.randbelow',return_value=0):
            child_care.settle(proposed.children,int(store.wall_clock()))
        store._deliver(proposed,Offer('fixture.child.food',2220001,2,'points',0,1),1)
        store._commit(proposed)
        mall._restore()
        session.handle_request(child_protocol.PRACTICE_REQ,
            partner_request(child_protocol.PRACTICE_REQ,actor,struct.pack('>i',1)))
        original=list(session.profile['primary'])
        source=next(item for item in store.state.items if item.template_id==2220001)
        mid=child_protocol.FEED_REQ
        raw=partner_request(mid,actor,struct.pack('>3i',1,2,source.position))
        packets=session.handle_request(mid,raw)
        reply=next(p for p in packets if op(p)==child_protocol.FEED_RSP)
        self.assertEqual(struct.unpack_from('>4iBBii',reply,12),(1,2,source.position,2220001,0,2,10,1))
        _,status,used=decode(child_protocol.FEED_RSP,reply[12:])
        self.assertEqual((status,used),(0,len(reply)-12))
        self.assertEqual(store.state.children['children'][0]['powers'][10][0],100)
        self.assertEqual(sum(item.count for item in store.state.items if item.template_id==2220001),1)
        self.assertEqual(session.profile['primary'][:5],[value+2 for value in original[:5]])
        self.assertIn(build_cache_sync(session.profile['primary_cache'],session.profile['fight']),packets)
        saved=store.path.read_bytes()
        session.handle_request(mid,raw)
        self.assertEqual(store.path.read_bytes(),saved)
        cold=self.fresh()
        self.login(cold)
        self.select(cold,role)
        self.assertEqual(cold.profile['primary'],session.profile['primary'])
        self.assertEqual(cold.active[2].store.state.children,store.state.children)

        cold_store=cold.active[2].store
        boundary=child_care.daily_boundary(int(cold_store.wall_clock()))+86400
        cold_store.wall_clock=lambda:boundary
        packets=cold.children.poll_care()
        self.assertEqual(cold_store.state.children['children'][0]['powers'][10][0],90)
        self.assertEqual(cold.profile['primary'][:5],original[:5])
        self.assertIn(build_cache_sync(cold.profile['primary_cache'],cold.profile['fight']),packets)
        saved=cold_store.path.read_bytes()
        self.assertEqual(cold.children.poll_care(),[])
        self.assertEqual(cold_store.path.read_bytes(),saved)
        reloaded=self.fresh()
        self.login(reloaded)
        self.select(reloaded,role)
        self.assertEqual(reloaded.profile['primary'],cold.profile['primary'])
        self.assertEqual(reloaded.active[2].store.state.children,cold_store.state.children)

    def test_mall_martial_token_cart_normal_use_and_relogin(self):
        role=dict(self.session.roles.roles[0],career=5,level=160)
        save_roles(self.root/'offline_roles.json',[role])
        session=self.fresh()
        self.login(session)
        self.select(session,role)
        store=session.active[2].store
        actor=role['actor_id']
        product_prices=((10237,800),(10238,1600),(10239,2400),
                        (10376,1000),(10377,2000),(10378,3000))
        price=sum(amount for _,amount in product_prices)
        cart=struct.pack('>Bi',0,len(product_prices))
        cart+=b''.join(struct.pack('>iiiB',product,1,amount,1) for product,amount in product_prices)
        cart+=bytes(5)+struct.pack('>ii',-1,0)
        before=store.state.wallets['bound_points']
        packets=session.handle_request(0x3a6b,partner_request(0x3a6b,actor,cart))
        self.assertEqual(struct.unpack_from('>i',next(p for p in packets if op(p)==0x3a6c),12),(0,))
        self.assertEqual(store.state.wallets['bound_points'],before-price)
        self.assertEqual(sum(i.count for i in store.state.items if i.template_id==1801040),12)
        now=session.gifts.clock()
        store.mono_clock=session.gifts.clock=lambda:now
        for count in range(1,13):
            now+=0.25
            item=next(i for i in store.state.items if i.template_id==1801040)
            use=struct.pack('>BBHBIHHHi',3,2,item.position,0,0,1,0,0,count)
            packets=session.handle_request(0x3e80,partner_request(0x3e80,actor,use))
            self.assertEqual(struct.unpack_from('>i',next(p for p in packets if op(p)==0x3e81),13),(0,),
                             (count,self.events[-3:]))
            money=next(p for p in packets if op(p)==0x6cd)
            self.assertEqual(struct.unpack_from('>Q',money,20+17*8),(100*count,))
        self.assertFalse(any(i.template_id==1801040 for i in store.state.items))
        cold=self.fresh()
        self.login(cold)
        self.select(cold,role)
        self.assertEqual(cold.active[2].store.state.wallets['martial_tokens'],1200)
        self.assertEqual(cold.active[2].store.state.wallets['bound_points'],before-price)

    def test_mall_wallpaper_purchase_unlock_native_collection_and_relogin(self):
        from copy import deepcopy
        from housing_construction import HOUSE_LIST_REPLY, HOUSE_SYNC
        from housing_deed_placement import MAP_LAND_REQ, MAP_LAND_RSP
        import housing_land_auction as auction
        import housing_land_directory as directory
        from housing_legacy_keeper import actor_id as keeper_actor_id
        from housing_legacy_protocol import HOUSE_LIST_REQ as HOUSE_LIST_QUERY
        from housing_legacy_protocol import HOUSE_PLACE_REQ, HOUSE_PLACE_RSP
        import housing_legacy_scene as scenery
        from housing_wallpaper import (
            CHANGE_REPLY, CHANGE_REQUEST, FURNITURE_SLOT_INVALID, HOUSE_NOT_SUPPORTED, NOT_COLLECTED,
            OWNED_LAND_QUERY, OWNED_LAND_REPLY, OWNED_NOTIFICATION, OWNED_REPLY, OWNED_REQUEST,
            STYLE_UNCHANGED, WALLPAPERS,
        )
        from native_purchase_store import Offer
        from static.mall.emulate_empty_actor import CPU, OUTPUT

        map_id = 10001
        role = dict(self.session.roles.roles[0], career=5, level=160, map_id=map_id, map_x=49720, map_y=179429)
        save_roles(self.root/'offline_roles.json', [role])
        session = self.fresh()
        self.login(session)
        self.select(session,role)
        store = session.active[2].store
        actor = role['actor_id']
        query = partner_request(OWNED_REQUEST,actor,bytes(4))
        empty,=session.handle_request(OWNED_REQUEST,query)
        self.assertEqual((op(empty),empty[12:]),(OWNED_REPLY,bytes(4)))
        self.assertEqual(session.handle_request(OWNED_REQUEST,partner_request(OWNED_REQUEST,actor+1,bytes(4))),[])
        with self.assertRaises(ValueError):
            session.handle_request(OWNED_REQUEST,partner_request(OWNED_REQUEST,actor,bytes(3)))

        rows=((3523,40000,2),(3524,20000,2),(3522,60000,2),
              (3518,7500,0),(3519,7500,1),(3516,5000,0),(3517,5000,1),(3520,10000,0),(3521,10000,1))
        cart=struct.pack('>Bi',0,len(rows))
        cart+=b''.join(struct.pack('>iiiB',product,1,price,currency)for product,price,currency in rows)
        cart+=bytes(5)+struct.pack('>ii',-1,0)
        before=dict(store.state.wallets)
        paid=session.handle_request(0x3a6b,partner_request(0x3a6b,actor,cart))
        self.assertEqual(struct.unpack_from('>i',next(p for p in paid if op(p)==0x3a6c),12),(0,))
        self.assertEqual(store.state.wallets, dict(before,points=before['points']-22500,
                                                  bound_points=before['bound_points']-22500,score=before['score']-120000))

        def item_request(tid, callback):
            item=next(i for i in store.state.items if i.template_id==tid)
            return partner_request(0x3e80,actor,struct.pack('>BBHBIHHHi',3,2,item.position,0,0,1,0,0,callback))

        def result(packets):
            return struct.unpack_from('>i',next(p for p in packets if op(p)==0x3e81),13)[0]

        def check_list(packet,expected):
            fields=(len(expected),*expected)
            self.assertEqual(struct.unpack(f'>{len(fields)}i',packet[12:]), fields)
            wire=struct.pack('>I',op(packet))+packet[12:]
            original=CPU(wire)
            self.assertEqual(original.run(0x3c8b390),(0,len(wire)))
            self.assertEqual(tuple(original.read(OUTPUT+4+4*i,4)for i in range(len(fields))), fields)

        opened=[]
        saved=store.path.read_bytes()
        raw=item_request(240001,90)
        with patch('native_inventory_store.atomic_replace',side_effect=OSError('isolated wallpaper store failure')):
            io_failed = session.handle_request(0x3e80,raw)
            self.assertEqual([int.from_bytes(packet[4:8], 'big') for packet in io_failed], [0x3e81])
            self.assertEqual(int.from_bytes(io_failed[0][13:17], 'big', signed=True), -120008)
        self.assertEqual(store.path.read_bytes(),saved)
        self.assertEqual(store.state.wallpapers,[])
        for i,wallpaper in enumerate(sorted(WALLPAPERS),90):
            raw=item_request(240000+wallpaper,i)
            reply=session.handle_request(0x3e80,raw)
            self.assertEqual(result(reply),0)
            opened.append(wallpaper)
            check_list(next(p for p in reply if op(p)==OWNED_NOTIFICATION),opened)
            saved=store.path.read_bytes()
            retry=session.handle_request(0x3e80,raw)
            self.assertEqual(result(retry),0)
            check_list(next(p for p in retry if op(p)==OWNED_NOTIFICATION),opened)
            self.assertEqual(store.path.read_bytes(),saved)

        for callback,wallpaper in enumerate((5,7,8),120):
            duplicate=session.handle_request(0x3e80,item_request(240000+wallpaper,callback))
            self.assertEqual(result(duplicate),-120008)
            self.assertEqual(store.path.read_bytes(),saved)
        self.assertEqual({i.template_id for i in store.state.items if i.template_id in {240000+w for w in WALLPAPERS}},
                         {240005,240007,240008})
        cold=self.fresh()
        self.login(cold)
        self.select(cold,role)
        restored,=cold.handle_request(OWNED_REQUEST,query)
        check_list(restored,opened)
        store = cold.active[2].store
        saved = store.path.read_bytes()
        location = cold.travel.location.copy()
        house = 0x1234000503e9
        for mid,body,reply_mid,expected in (
            (OWNED_LAND_QUERY, bytes(1), OWNED_LAND_REPLY, bytes(4)),
            (HOUSE_LIST_QUERY, struct.pack('>Qi',actor,0), HOUSE_LIST_REPLY, bytes(12)),
            *((CHANGE_REQUEST, struct.pack('>Qii',house,26,style), CHANGE_REPLY, struct.pack('>i',-190101))
              for style in opened),
        ):
            with self.subTest(mid=hex(mid),body=body.hex()):
                reply,=cold.handle_request(mid,partner_request(mid,actor,body))
                self.assertEqual((op(reply),reply[12:]), (reply_mid,expected))
                for opcode,payload in ((mid,body),(reply_mid,expected)):
                    wire=struct.pack('>I',opcode)+payload
                    self.assertEqual(CPU(wire).run(0x3c8b390),(0,len(wire)))
                    self.assertNotEqual(CPU(wire[:-1]).run(0x3c8b390)[0],0)
                if mid == HOUSE_LIST_QUERY:
                    self.assertEqual(cold.handle_request(mid,partner_request(mid,actor,body[:-1])),[])
                else:
                    with self.assertRaises(struct.error):
                        cold.handle_request(mid,partner_request(mid,actor,body[:-1]))
                self.assertEqual(cold.handle_request(mid,partner_request(mid,actor+1,body)),[])
        self.assertEqual(cold.handle_request(HOUSE_LIST_QUERY,partner_request(
            HOUSE_LIST_QUERY,actor,struct.pack('>Qi',actor+1,0))),[])
        self.assertEqual(store.path.read_bytes(),saved)
        self.assertEqual(store.state.wallpapers,opened)
        self.assertEqual(cold.travel.location,location)

        def call(mid, body):
            return cold.handle_request(mid, partner_request(mid, actor, body))

        def decode(mid, replies, wrapper=0x3C8B390):
            packet, = [packet for packet in replies if op(packet) == mid]
            data = struct.pack('>I', mid) + packet[12:]
            self.assertEqual(CPU(data).run(wrapper), (0, len(data)))
            return packet[12:]

        call(0xD47, struct.pack('>III', map_id, 0, 0))
        parcel, foreign = [pid for pid, fields in directory.parcels().items() if fields == (map_id, 0, 1)][:2]
        epoch = int(store.wall_clock()) - 800000
        lots = {}
        for land, owner in ((parcel, actor), (foreign, actor + 1)):
            minimum, _, duration = auction.terms()[0][land]
            lots[str(land)] = [owner, minimum, epoch, epoch + duration, True]
        estate = self.root / auction.WORLD_FILE
        estate.write_bytes(auction.encode_world(dict(epoch=epoch, lots=lots, refunds={},
            houses={str(foreign): [house, 1003, 6]})))
        draft = deepcopy(store.state)
        deed_id = 574303
        store._deliver(draft, Offer('fixture.wallpaper-deed', deed_id, 1, 'points', 0), 1)
        store._commit(draft)
        cold.active[2]._restore()
        deed, = [i for i in store.state.items if i.template_id == deed_id]
        placed = call(HOUSE_PLACE_REQ, struct.pack('>Qii', parcel, 2, deed.position))
        code, rid = struct.unpack_from('>iQ', decode(HOUSE_PLACE_RSP, placed))
        self.assertEqual(code, 0)
        keeper_rid = keeper_actor_id(map_id, parcel)
        self.assertEqual(struct.unpack_from('>Q', decode(scenery.BUILDING_ENTER, placed, 0x3C5EE50), 62),
                         (keeper_rid,))

        def talk_to_keeper():
            world = cold.npcs
            point = world.by_actor[keeper_rid]
            self.assertEqual((point['definition']['type'], point['template_id']), (10, 10104704))
            x, y, z = (point['position'][k] for k in ('x', 'y', 'z'))
            world.terrain = SimpleNamespace(request=lambda *_: None)
            world.position = (x, y, z, 0)
            key = str(point['instance_id'])
            world.heights[key] = z
            world.height_details[key] = dict(physical_z=z, z_factor=1)
            outgoing = world.poll_replies()
            if keeper_rid not in world.visible:
                self.fail('Placed housekeeper did not enter native NPC visibility')
            spawned, = [p for p in outgoing if op(p) == 0x58D]
            original = CPU(spawned[12:])
            self.assertEqual(original.run(0x3AEE950), (0, len(spawned)-12))
            self.assertEqual(original.read(OUTPUT+0x132, 8), keeper_rid)
            self.assertEqual(original.read(OUTPUT+0x15A, 4), 10104704)
            packets = call(0xCDC, struct.pack('>Q', keeper_rid))
            talk, = [p[12:] for p in packets if op(p) == 0xCE5]
            self.assertEqual(CPU(talk).run(0x3AF0C90), (0, len(talk)))
            self.assertEqual(struct.unpack('>QiB2i3B2Q', talk),
                             (keeper_rid, 0, 2, 1010470400, 1010470432, 0, 0, 10, parcel, rid))

        talk_to_keeper()
        request = struct.pack('>Qi', rid, 1)
        before = store.path.read_bytes()
        furniture_slot = 34

        def change(style, expected=0, *, slot=furniture_slot, house_rid=rid):
            replies = call(CHANGE_REQUEST, struct.pack('>Qii', house_rid, slot, style))
            self.assertEqual(decode(CHANGE_REPLY, replies), struct.pack('>i', expected))
            if expected:
                self.assertEqual(len(replies), 1)
            return replies

        unchanged = estate.read_bytes()
        change(1, -190101, house_rid=house)
        change(1, FURNITURE_SLOT_INVALID, slot=furniture_slot+1)
        change(4, NOT_COLLECTED)
        change(10, HOUSE_NOT_SUPPORTED)
        change(0, STYLE_UNCHANGED)
        with patch('native_inventory_store.atomic_replace', side_effect=OSError('isolated house write failure')):
            change(1, auction.SAVE_FAILED)
        self.assertEqual(estate.read_bytes(), unchanged)

        furniture_rid = (0x6D << 48) | (rid & ((1 << 48) - 1))
        slot = parcel >> 32
        detail_request = struct.pack('>Biii', 1, 0, 1, slot)
        for style in opened:
            with self.subTest(style=style):
                replies = change(style)
                fengshui = 40 if style <= 3 else 20
                record = struct.pack('>iiiQiiQi', 1, furniture_slot, 0, furniture_rid,
                                     style * 100 + 3, 0, 0, fengshui)
                synced = decode(HOUSE_SYNC, replies)
                self.assertEqual(struct.unpack_from('>i', synced, 44), (fengshui,))
                self.assertEqual(synced[60:100], record)
                entered = decode(scenery.BUILDING_ENTER, replies, 0x3C5EE50)
                self.assertEqual(entered[54:94], record)
                request_reply = decode(HOUSE_LIST_REPLY, call(HOUSE_LIST_QUERY, request))
                self.assertEqual(request_reply, bytes(4) + synced + struct.pack('>i', 1))
                persisted = estate.read_bytes()
                change(style, STYLE_UNCHANGED)
                self.assertEqual(estate.read_bytes(), persisted)
                self.assertEqual(store.path.read_bytes(), before)
        map_info = decode(MAP_LAND_RSP, call(MAP_LAND_REQ, struct.pack('>iQi', 1, parcel, map_id)))
        self.assertEqual(struct.unpack_from('>i', map_info, 32), (20,))
        cold.close()
        cold = self.fresh()
        self.login(cold)
        self.select(cold, role)
        call(0xD47, struct.pack('>III', map_id, 0, 0))
        self.assertIn(scenery.BUILDING_ENTER, [op(p) for p in call(scenery.LIST_REQ, b'\x01')])
        talk_to_keeper()
        detail = decode(scenery.INFO_RSP, call(scenery.INFO_REQ, detail_request), 0x3C5EE50)
        self.assertEqual(detail[60:100], record)
        reloaded = cold.active[2].store
        self.assertNotIn('1675', reloaded.state.achievements.get('counters', {}))
        foreign_detail_request = struct.pack('>Biii', 1, 0, 1, foreign >> 32)
        saved_before_visit = reloaded.path.read_bytes()
        with patch.object(reloaded, '_commit', side_effect=OSError('isolated house achievement save failure')):
            with self.assertRaisesRegex(OSError, 'isolated house achievement save failure'):
                call(scenery.INFO_REQ, foreign_detail_request)
        self.assertEqual(reloaded.path.read_bytes(), saved_before_visit)
        self.assertNotIn('1675', reloaded.state.achievements.get('counters', {}))
        foreign_detail = decode(scenery.INFO_RSP, call(scenery.INFO_REQ, foreign_detail_request), 0x3C5EE50)
        self.assertEqual(struct.unpack_from('>BiB', foreign_detail), (1, 0, 1))
        self.assertEqual(reloaded.state.achievements['counters']['1675'], 1)
        saved_after_visit = reloaded.path.read_bytes()
        self.assertEqual(decode(scenery.INFO_RSP, call(scenery.INFO_REQ, foreign_detail_request), 0x3C5EE50),
                         foreign_detail)
        self.assertEqual(reloaded.path.read_bytes(), saved_after_visit)
        from achievement_protocol import build_requirement_value
        client = SimpleNamespace(active=[None, None, cold.active[2]], scene_ready=True,
            cultivation=SimpleNamespace(_condition_state_sent=True), role=cold.role, profile=cold.profile,
            social=SimpleNamespace(family_for=lambda actor: None), fitting_lottery=cold.fitting_lottery)
        from native_achievements import Achievements
        self.assertIn(build_requirement_value(1675, 1),
                      Achievements(client, lambda *args, **kwargs: None).sync(force=True))
        cold.close()
        cold = self.fresh()
        self.login(cold)
        self.select(cold, role)
        call(0xD47, struct.pack('>III', map_id, 0, 0))
        reloaded = cold.active[2].store
        self.assertEqual(reloaded.state.achievements['counters']['1675'], 1)
        self.assertEqual(decode(HOUSE_LIST_REPLY, call(HOUSE_LIST_QUERY, request)),
                         request_reply)
        reloaded = cold.active[2].store
        self.assertEqual(reloaded.state.wallets, store.state.wallets)
        self.assertEqual(reloaded.state.wallpapers, opened)
        self.assertEqual(reloaded.state.achievements['counters']['1675'], 1)
        previous = reloaded.path.read_bytes()
        restored = change(0)
        self.assertEqual(decode(HOUSE_SYNC, restored)[60:64], bytes(4))
        self.assertEqual(len(auction.world_state(reloaded)['houses'][str(parcel)]), 3)
        self.assertEqual(reloaded.path.read_bytes(), previous)

    def test_legacy_auction_and_house_placement_reply_without_a_land_ledger(self):
        import copy
        from housing_deed_item import SUBTYPE
        import housing_land_directory as land_directory
        import housing_legacy_protocol as wire
        from native_purchase_store import Offer
        from native_world_npcs import npc_actor_id
        from static.mall.emulate_empty_actor import CPU, OUTPUT

        role = self.session.roles.roles[0]
        actor = role['actor_id']
        self.select(self.session, role)
        mall = self.session.active[2]
        store = mall.store
        draft = copy.deepcopy(store.state)
        guid = draft.next_guid
        store._deliver(draft, Offer('fixture.historical-deed', 574301, 1, 'points', 0, 0), 1)
        index, deed = next((i, row) for i, row in enumerate(draft.items) if row.guid == guid)
        draft.items[index] = replace(deed, subtype=SUBTYPE, house_deed={
            'house_tid': 1001, 'fs_level': 2, 'created_at': 1795120000, 'forbid_seconds': 259200})
        store._commit(draft)
        mall._restore()
        before = store.path.read_bytes()
        origin = self.session.travel.current_location()
        land = 0xe100000000000123
        flow = 9183726
        build = struct.pack('>iQBiii', 1001, land, 1, 575003, 2, 16)
        build += struct.pack('>18i', *range(1, 19))

        for mid, body, reply_mid, expected in (
            (wire.LAND_BROWSE_REQ, struct.pack('>iBiBiBBBBH', flow, 1, 10001, 0, 0, 1, 2, 1, 2, 7),
             wire.LAND_BROWSE_RSP, struct.pack('>iiH', flow, 0, 0)),
            (wire.LAND_BID_REQ, struct.pack('>Qq', land, 500_000),
             wire.LAND_BID_RSP, struct.pack('>Qi', land, -190020)),
            (wire.LAND_BID_QUERY_REQ, struct.pack('>Q', land),
             wire.LAND_BID_QUERY_RSP, struct.pack('>iQ', -190020, land) + bytes(25)),
            (wire.ACTOR_BID_QUERY_REQ, struct.pack('>i', flow),
             wire.ACTOR_BID_QUERY_RSP, bytes(4)),
            (wire.HOUSE_PLACE_REQ, struct.pack('>Qii', land, deed.container, deed.position),
             wire.HOUSE_PLACE_RSP, struct.pack('>i', -190006) + bytes(89)),
            (wire.HOUSE_BUILD_REQ, build, wire.HOUSE_BUILD_RSP, struct.pack('>i', -190006) + bytes(89)),
        ):
            with self.subTest(request=hex(mid)):
                result, = self.session.handle_request(mid, partner_request(mid, actor, body))
                self.assertEqual((op(result), result[12:]), (reply_mid, expected))
                for opcode, payload in ((mid, body), (reply_mid, expected)):
                    original = struct.pack('>I', opcode) + payload
                    self.assertEqual(CPU(original).run(0x3c8b390), (0, len(original)))
                    self.assertNotEqual(CPU(original[:-1]).run(0x3c8b390)[0], 0)
                for invalid in (body[:-1], body + bytes(1)):
                    self.assertEqual(self.session.handle_request(mid, partner_request(mid, actor, invalid)), [])
                self.assertEqual(self.session.handle_request(mid, partner_request(mid, actor + 1, body)), [])
        oversize = struct.pack('>iQBiii', 1001, land, 1, 575003, 2, 17) + bytes(19 * 4)
        self.assertEqual(self.session.handle_request(wire.HOUSE_BUILD_REQ,
                         partner_request(wire.HOUSE_BUILD_REQ, actor, oversize)), [])

        world = self.session.npcs
        for map_id, instance, x, y in ((10010, 14214, 165600, 66883), (10012, 4222, 250978, 88150)):
            world._select_resource(map_id)
            world.map_id, world.ready = map_id, True
            npc = npc_actor_id(map_id, instance)
            world.visible = {npc}
            world.position = (x, y, 300, 0)
            world.height_details = {str(instance): dict(physical_z=300, z_factor=1)}
            conversation = self.session.handle_request(0xcdc,
                           partner_request(0xcdc, actor, struct.pack('>Q', npc)))
            talk = next(packet for packet in conversation if op(packet) == 0xce5)
            self.assertEqual(struct.unpack_from('>QiB3i', talk, 12), (npc, 0, 3, 1010470202, 1010470201, 1010470208))

        def browse(page, *, world_map=None, plane=None, size=None, status=None):
            args = (flow, int(world_map is not None), world_map or 0, int(plane is not None), plane or 0,
                    int(size is not None), size or 0, int(status is not None), status or 0, page)
            body = struct.pack('>iBiBiBBBBH', *args)
            with patch.dict(self.session.active[2].role, level=60):
                reply, = self.session.handle_request(wire.LAND_BROWSE_REQ,
                         partner_request(wire.LAND_BROWSE_REQ, actor, body))
            self.assertEqual(op(reply), wire.LAND_BROWSE_RSP)
            result = struct.pack('>I', op(reply)) + reply[12:]
            decoder = CPU(result)
            self.assertEqual(decoder.run(0x3c8b390), (0, len(result)))
            got_flow, total, length = struct.unpack_from('>iiH', reply, 12)
            self.assertEqual(got_flow, flow)
            ids = [struct.unpack_from('>Q', reply, 22 + index*50)[0] for index in range(length)]
            if ids:
                self.assertEqual(decoder.read(OUTPUT + 14, 8), ids[0])
            return total, ids

        first_id = (298 << 32) | 1
        total, first = browse(1)
        self.assertEqual((total, len(first), first[0]), (11913, 10, first_id))
        self.assertEqual(browse(0), (total, first))
        second_total, second = browse(2)
        self.assertEqual((second_total, len(second)), (total, 10))
        self.assertFalse(set(first) & set(second))
        self.assertEqual(tuple(map(len, (browse(1192)[1], browse(1193)[1]))), (3, 0))
        self.assertEqual(browse(1, world_map=260007), (0, []))
        self.assertEqual(browse(1, status=1), (0, []))
        for world_map, plane, size, original_count in ((10001, 0, 1, 72), (10001, 410010, 2, 41), (10012, 0, 3, 18)):
            count, ids = browse(1, world_map=world_map, plane=plane, size=size, status=0)
            rows = [pid for pid, fields in land_directory.parcels().items() if fields == (world_map, plane, size)]
            self.assertEqual(count, original_count)
            self.assertEqual(ids, rows[:10])
        info, = self.session.handle_request(land_directory.LAND_INFO_REQ,
                partner_request(land_directory.LAND_INFO_REQ, actor, struct.pack('>Q', first_id)))
        self.assertEqual((op(info), info[12:]), (land_directory.LAND_INFO_RSP, struct.pack('>Q', first_id) + bytes(42)))
        native = struct.pack('>I', op(info)) + info[12:]
        self.assertEqual(CPU(native).run(0x3c8b390), (0, len(native)))
        self.assertEqual(self.session.handle_request(land_directory.LAND_INFO_REQ,
                         partner_request(land_directory.LAND_INFO_REQ, actor + 1, struct.pack('>Q', first_id))), [])
        denied, = self.session.handle_request(wire.LAND_BID_REQ,
                  partner_request(wire.LAND_BID_REQ, actor, struct.pack('>Qq', first_id, 500000)))
        self.assertEqual(struct.unpack('>Qi', denied[12:]), (first_id, wire.LAND_BID_UNAVAILABLE))
        self.assertEqual(store.path.read_bytes(), before)
        self.assertEqual(self.session.travel.current_location(), origin)

    def test_legacy_land_auction_two_roles_escrow_refund_and_ownership(self):
        from copy import deepcopy
        from functools import partial
        import json
        import family_drunk_mail_protocol as mail
        import housing_construction as construction
        import housing_deed_placement as place
        import housing_land_auction as auction
        import housing_land_directory as directory
        import housing_legacy_protocol as wire
        import native_purchase_store as saves
        from native_world_npcs import npc_actor_id
        from static.mall.emulate_empty_actor import CPU

        original_role = self.session.roles.roles[0]
        left = dict(original_role, level=100)
        right = dict(left, actor_id=left['actor_id']+95, name='临时竞拍乙')
        save_roles(self.root/'offline_roles.json', [left, right])
        now = [1795250000]
        epoch = now[0]

        def enter(role):
            with patch('native_mall.PurchaseStore', partial(saves.PurchaseStore, wall_clock=lambda: now[0])):
                s = self.fresh()
                self.login(s)
                self.select(s, role)
            return s

        def store(session):
            return session.active[2].store

        def native(mid, body):
            framed = struct.pack('>I', mid) + body
            self.assertEqual(CPU(framed).run(0x3c8b390), (0, len(framed)))

        def request(s, mid, body, expected):
            packets = s.handle_request(mid, partner_request(mid, store(s).actor, body))
            reply = next(p for p in packets if op(p) == expected)
            return reply[12:]

        def bid(s, land, amount, expected):
            body = struct.pack('>Qq', land, amount)
            reply = request(s, wire.LAND_BID_REQ, body, wire.LAND_BID_RSP)
            native(wire.LAND_BID_REQ, body)
            native(wire.LAND_BID_RSP, reply)
            self.assertEqual(struct.unpack('>Qi', reply), (land, expected))

        def query(s, land):
            reply = request(s, wire.LAND_BID_QUERY_REQ, struct.pack('>Q', land), wire.LAND_BID_QUERY_RSP)
            native(wire.LAND_BID_QUERY_RSP, reply)
            return struct.unpack('>iQBqQQ', reply)

        def owned(s):
            payload = request(s, 0x6c37, bytes(1), 0x6c38)
            native(0x6c38, payload)
            size, = struct.unpack_from('>i', payload)
            return [struct.unpack_from('>QQBQiiiQ', payload, 4+45*i) for i in range(size)]

        a, b = enter(left), enter(right)
        balance = 10_000_000
        for session in (a, b):
            draft = deepcopy(store(session).state)
            draft.wallets['silver'] = balance
            store(session)._commit(draft)

        world = a.npcs
        path = self.root / auction.WORLD_FILE
        lots = auction.terms()[0]
        hangzhou_by_size = {
            size: [pid for pid, fields in directory.parcels().items()
                   if fields == (10010, 0, size) and pid in lots]
            for size in (1, 2, 3)
        }
        first, second, fourth = hangzhou_by_size[1][:3]
        third = hangzhou_by_size[2][0]
        large = hangzhou_by_size[3][0]
        price, _, duration = lots[first]
        self.assertEqual((price, duration), (500_000, 172800))
        bid(a, first, price, auction.UNAVAILABLE)
        self.assertEqual(owned(a), [])
        self.assertFalse(path.exists())

        world._select_resource(10010)
        world.map_id, world.ready = 10010, True
        npc = npc_actor_id(10010, 14214)
        world.visible = {npc}
        world.position = (165600, 66883, 300, 0)
        world.height_details = {'14214': dict(physical_z=300, z_factor=1)}
        request(a, 0xcdc, struct.pack('>Q', npc), 0xce5)
        browse = struct.pack('>iBiBiBBBBH', 18, 1, 10010, 1, 0, 1, 1, 1, 1, 1)
        opened = request(a, wire.LAND_BROWSE_REQ, browse, wire.LAND_BROWSE_RSP)
        native(wire.LAND_BROWSE_RSP, opened)
        self.assertEqual(struct.unpack_from('>iiH', opened), (18, 18, 10))
        self.assertEqual(query(a, first), (0, first, auction.OPEN, 0, 0, epoch+duration))

        with patch.dict(a.active[2].role, level=60):
            bid(a, first, price, auction.LEVEL_LOW)
        bid(a, first, price-1, auction.BAD_PRICE)
        bid(a, first, balance+1, auction.BAD_WALLET)
        with patch.object(saves, '_replace_purchase_bytes', side_effect=OSError('fixture before journal')):
            bid(a, first, price, auction.SAVE_FAILED)
        self.assertEqual(store(a).state.wallets['silver'], balance)
        self.assertEqual(query(a, first)[3], 0)

        replace_file = saves._replace_purchase_bytes
        def fail_after_journal(dst, data):
            if dst == path:
                raise OSError('fixture after journal')
            return replace_file(dst, data)
        with patch.object(saves, '_replace_purchase_bytes', side_effect=fail_after_journal):
            bid(a, first, price, 0)
            self.assertTrue((self.root/saves._FAMILY_JOURNAL).is_file())
        self.assertEqual(query(b, first), (0, first, auction.OPEN, price, left['actor_id'], epoch+duration))
        self.assertFalse((self.root/saves._FAMILY_JOURNAL).exists())
        bid(a, first, price, 0)
        bid(a, first, 2*price, auction.ALREADY_LEADS)
        self.assertEqual(store(a).state.wallets['silver'], balance-price)
        personal = request(a, wire.ACTOR_BID_QUERY_REQ, bytes(4), wire.ACTOR_BID_QUERY_RSP)
        native(wire.ACTOR_BID_QUERY_RSP, personal)
        self.assertEqual(struct.unpack('>iQBqQQ', personal), (1, first, auction.OPEN, price, left['actor_id'], epoch+duration))

        now[0] = epoch + duration - 60
        bid(b, first, 2*price-1, auction.BAD_PRICE)
        bid(b, first, 2*price, 0)
        finish = epoch + duration + 300
        self.assertEqual(query(a, first), (0, first, auction.OPEN, 2*price, right['actor_id'], finish))
        self.assertEqual(store(b).state.wallets['silver'], balance-2*price)
        self.assertEqual(owned(b), [])
        for land in (second, third):
            bid(a, land, lots[land][0], 0)
        bid(b, large, lots[large][0], 0)
        bid(a, fourth, price, auction.BID_LIMIT)

        a = enter(left)
        refund_id = auction.MAIL_PREFIX + 1
        listed = request(a, mail.LIST_REQ, bytes(20), mail.LIST_RSP)
        self.assertIn(struct.pack('>Q', refund_id), listed)
        target = struct.pack('>iQQ', mail.MAIL_SOURCE, 0, refund_id)
        self.assertIn(struct.pack('>iQ', 0, price), request(a, mail.READ_REQ, target, mail.READ_RSP))
        take = target + struct.pack('>i', mail.CLAIM_MONEY)
        self.assertEqual(struct.unpack('>Qi', request(b, mail.CLAIM_REQ, take, mail.CLAIM_RSP)), (refund_id, -1))
        for _ in range(2):
            self.assertEqual(struct.unpack('>Qi', request(a, mail.CLAIM_REQ, take, mail.CLAIM_RSP)), (refund_id, 0))
            self.assertEqual(store(a).state.wallets['silver'], balance-lots[second][0]-lots[third][0])

        now[0] = finish-1
        self.assertEqual({row[0] for row in owned(a)}, {second, third})
        self.assertEqual({row[0] for row in owned(a)}, {second, third})
        self.assertEqual(store(a).state.achievements['counters']['6650'], 1)
        self.assertEqual(store(a).state.achievements['counters']['6651'], 1)
        self.assertEqual({row[0] for row in owned(b)}, {large})
        self.assertEqual(store(b).state.achievements['counters']['6652'], 1)
        now[0] = finish
        b = enter(right)
        self.assertEqual({row[0] for row in owned(b)}, {first, large})
        self.assertEqual(store(b).state.achievements['counters']['6650'], 1)
        self.assertEqual(store(b).state.achievements['counters']['6652'], 1)
        from native_achievements import Achievements
        from achievement_protocol import build_requirement_value
        for session, requirement_ids in ((a, (6650, 6651)), (b, (6650, 6652))):
            client = SimpleNamespace(active=[None,None,session.active[2]],scene_ready=True,
                cultivation=SimpleNamespace(_condition_state_sent=True),role=session.role,profile=session.profile,
                social=session.social,fitting_lottery=session.fitting_lottery)
            synced_packets = Achievements(client,lambda *a,**kw:None).sync(force=True)
            for requirement_id in requirement_ids:
                self.assertIn(build_requirement_value(requirement_id, 1), synced_packets)
            ready = next(packet for packet in synced_packets if op(packet) == 0x1d79)
            count, = struct.unpack_from('>i', ready, 12)
            self.assertTrue(set(requirement_ids).issubset(struct.unpack_from(f'>{count}I', ready, 16)))
        self.assertEqual({row[0] for row in owned(b)}, {first, large})
        self.assertEqual(store(b).state.achievements['counters']['6650'], 1)
        listing = request(a, directory.LAND_INFO_REQ, struct.pack('>Q', first), directory.LAND_INFO_RSP)
        native(directory.LAND_INFO_RSP, listing)
        self.assertEqual(struct.unpack('>QQiBQBQiQ', listing),
                         (first, 0, 0, 0, right['actor_id'], auction.OWNED, 2*price, finish, epoch))
        bid(a, first, 3*price, auction.NOT_OPEN)
        bid(b, first, 2*price, 0)
        self.assertEqual(store(b).state.wallets['silver'], balance-2*price-lots[large][0])
        self.assertEqual(auction.world_state(store(b))['epoch'], epoch)

        previous_layout = json.loads(path.read_bytes())
        del previous_layout['houses']
        path.write_text(json.dumps(previous_layout), encoding='utf-8')
        self.assertEqual({row[0] for row in owned(b)}, {first, large})
        draft = deepcopy(store(b).state)
        for deed in (574203, 574303):
            store(b)._deliver(draft, saves.Offer('fixture.legacy-deed', deed, 1, 'points', 0), 1)
        small = next(item for item in draft.items if item.template_id == 574303)
        wrong = next(item for item in draft.items if item.template_id == 574203)
        small_with_fs = replace(small, subtype=2, house_deed=dict(house_tid=1003, fs_level=3,
                                                                 created_at=finish, forbid_seconds=259200))
        draft.items[draft.items.index(small)] = small_with_fs
        store(b)._commit(draft)
        stale = enter(right)
        original_bag = list(store(b).state.items)

        def submit(s, parcel, slot, code, *, container=2):
            body = struct.pack('>Qii', parcel, container, slot)
            result = request(s, wire.HOUSE_PLACE_REQ, body, wire.HOUSE_PLACE_RSP)
            native(wire.HOUSE_PLACE_REQ, body)
            native(wire.HOUSE_PLACE_RSP, result)
            self.assertEqual(struct.unpack_from('>i', result)[0], code)
            return result[4:]

        submit(a, first, 0, place.LAND_NOT_OWNED)
        submit(b, first, -1, place.BAD_DEED)
        submit(b, first, small.position, place.BAD_DEED, container=8)
        submit(b, first, wrong.position, place.WRONG_SIZE)
        with patch.object(saves, '_replace_purchase_bytes', side_effect=OSError('fixture before placement journal')):
            submit(b, first, small.position, auction.SAVE_FAILED)
        self.assertEqual(store(b).state.items, original_bag)
        self.assertEqual(auction.world_state(store(b))['houses'], {})
        with patch.object(saves, '_replace_purchase_bytes', side_effect=fail_after_journal):
            placed = submit(b, first, small.position, 0)
            self.assertTrue((self.root/saves._FAMILY_JOURNAL).exists())
        self.assertEqual(len(store(b).state.items), len(original_bag)-1)
        self.assertNotIn(small_with_fs, store(b).state.items)
        house_id, house, land, owner, level, status, grade, *ticks = struct.unpack('>QiQQ7i33x', placed)
        self.assertEqual((house, land, owner, level, status, grade, ticks),
                         (1003, first, right['actor_id'], 5, construction.COMPLETE, 3, [0,0,0,0]))
        owned_b = owned(b)
        self.assertEqual({row[0] for row in owned_b}, {first, large})
        self.assertEqual(next(row for row in owned_b if row[0] == first),
                         (first, house_id, auction.OWNED, 2*price, finish, 0, 0, 0))
        self.assertFalse((self.root/saves._FAMILY_JOURNAL).exists())
        with self.assertRaises(saves.PurchaseError):
            stale.active[2].persist()
        b = enter(right)
        self.assertNotIn(small_with_fs, store(b).state.items)
        submit(b, first, wrong.position, place.LAND_HAS_HOUSE)
        payload = request(b, wire.HOUSE_LIST_REQ, struct.pack('>Qi', right['actor_id'], 0), construction.HOUSE_LIST_REPLY)
        native(construction.HOUSE_LIST_REPLY, payload)
        self.assertEqual(payload, struct.pack('>ii', 0, 1) + placed + bytes(4))
        self.assertEqual(listing := request(a, directory.LAND_INFO_REQ, struct.pack('>Q', first), directory.LAND_INFO_RSP),
                         struct.pack('>QQiBQBQiQ', first, house_id, 1003, 5, right['actor_id'],
                                     auction.OWNED, 2*price, finish, epoch))
        native(directory.LAND_INFO_RSP, listing)
        body = struct.pack('>iQQi', 2, first, second, 10010)
        mapped = request(a, place.MAP_LAND_REQ, body, place.MAP_LAND_RSP)
        native(place.MAP_LAND_RSP, mapped)
        self.assertEqual(struct.unpack_from('>iQQiiiiQQBB', mapped),
                         (2, first, house_id, 1003, 5, 3, 0, right['actor_id'], 2*price, auction.OWNED, 0))
        self.assertEqual(mapped[-4:], struct.pack('>i', 10010))
        self.assertEqual(request(a, place.MAP_LAND_REQ, struct.pack('>iQi', 1, first, 10012), place.MAP_LAND_RSP),
                         struct.pack('>ii', 0, 10012))
        for invalid in (body[:-1], body + bytes(1), struct.pack('>ii', 41, 10010)):
            self.assertEqual(a.handle_request(place.MAP_LAND_REQ,
                             partner_request(place.MAP_LAND_REQ, store(a).actor, invalid)), [])
        draft = deepcopy(store(a).state)
        store(a)._deliver(draft, saves.Offer('fixture.deed.from.old.save', 574302, 1, 'points', 0), 1)
        old_deed = next(item for item in draft.items if item.template_id == 574302)
        store(a)._commit(draft)
        old_house = submit(a, second, old_deed.position, 0)
        self.assertEqual(struct.unpack('>QiQQ7i33x', old_house)[1:7],
                         (1002, second, left['actor_id'], 5, construction.COMPLETE, 0))

    def test_legacy_house_construction_runs_all_five_phases_and_claims_the_original_deeds(self):
        from collections import Counter
        from copy import deepcopy
        from functools import partial
        import family_drunk_mail_protocol as mail
        import housing_construction as work
        import housing_legacy_protocol as wire
        import housing_legacy_scene as scenery
        from housing_deed_exchange import BUILD_FUNCTION, BUILD_HELP, FUNCTION, original
        from native_identity import Identity
        from native_items import item_wire
        from native_purchase_store import Offer, PurchaseStore
        from native_world_npcs import npc_actor_id
        from original_bag_layout import allocation_slots
        from static.mall.emulate_empty_actor import CPU, OUTPUT
        from static.test_native_gifts import request as use_request
        from static.test_native_mall import request as buy_request
        from vitality_state import advance

        shutil.copyfile(HERE/'offline_identity_rules.json', self.root/'offline_identity_rules.json')
        role = dict(self.session.roles.roles[0], career=5, level=160,
                    map_id=10010, map_x=126214, map_y=92477)
        save_roles(self.root/'offline_roles.json', [role])
        actor = role['actor_id']
        now = [1795250000]

        def enter():
            with patch('native_mall.PurchaseStore', partial(PurchaseStore, wall_clock=lambda: now[0])), \
                 patch('native_identity.Identity', partial(Identity, clock=lambda: now[0])):
                s = self.fresh()
                self.login(s)
                self.select(s, role)
                return s, s.active[2].store

        session, store = enter()
        import json
        previous = json.loads(store.path.read_bytes())
        self.assertNotIn('legacy_house', previous)
        previous['version'] = 234
        previous.pop('achievements',None)
        store.path.write_text(json.dumps(previous), encoding='utf-8')
        session, store = enter()
        self.assertEqual(store.state.legacy_house, work.initial())
        start = wire.HOUSE_BUILD_REQ
        no_fs = bytes(21)

        def native_decode(mid, data):
            packet = struct.pack('>I', mid) + data
            decoder = CPU(packet)
            self.assertEqual(decoder.run(0x3c8b390), (0, len(packet)))
            return decoder

        def request(mid, body, actor_id=actor):
            return session.handle_request(mid, partner_request(mid, actor_id, body))

        def perform(mid, body, result):
            before = store.path.read_bytes()
            packets = request(mid, body)
            reply = next(packet for packet in packets if op(packet) == mid + 1)
            self.assertEqual(struct.unpack_from('>i', reply, 12)[0], result)
            native_decode(mid, body)
            native_decode(mid + 1, reply[12:])
            if result:
                self.assertEqual(reply[16:], bytes(89))
                self.assertEqual(store.path.read_bytes(), before)
            return reply, packets

        def build(house, result, fs=no_fs):
            return perform(start, struct.pack('>iQ', house, 0) + fs, result)

        def query():
            packets = request(wire.HOUSE_LIST_REQ, struct.pack('>Qi', actor, 0))
            reply = next(packet for packet in packets if op(packet) == work.HOUSE_LIST_REPLY)
            native_decode(op(reply), reply[12:])
            return reply, packets

        def stocks():
            counts = Counter()
            for item in store.state.items:
                counts[item.template_id] += item.count
            return counts

        def move_to_clerk(map_id):
            world = session.npcs
            point = original()['points'][str(map_id)]['point']
            world._select_resource(map_id)
            world.map_id, world.ready = map_id, True
            npc = npc_actor_id(map_id, point['instance_id'])
            world.visible = {npc}
            world.position = (*point['position'].values(), 300, 0)
            world.height_details = {str(point['instance_id']): dict(physical_z=300, z_factor=1)}
            packets = request(0xcdc, struct.pack('>Q', npc))
            reply = next(packet for packet in packets if op(packet) == 0xce5)
            self.assertEqual(struct.unpack_from('>QiB3i', reply, 12),
                             (npc, 0, 3, BUILD_HELP, BUILD_FUNCTION, FUNCTION))

        self.assertIn('工部女史处建造'.encode(), build(1003, wire.HOUSE_ALLOC_FAILED)[1][-1])
        move_to_clerk(10010)
        build(0, wire.HOUSE_TYPE_NOT_FOUND)
        with patch.dict(session.identity.role, level=60):
            build(1003, wire.HOUSE_ACTOR_LEVEL_NOT_ENOUGH)

        homes = {1003: 574303, 1006: 574203, 1009: 574103, 1010: 574105, 1012: 574304, 1013: 574204}
        blueprint_orders = {
            1003: (451, 572003, 3000, 0), 1006: (429, 571003, 8000, 1),
            1009: (453, 570003, 40000, 0), 1010: (1359, 570005, 40000, 1),
            1012: (1390, 572004, 5000, 0), 1013: (1389, 571004, 12000, 1),
        }
        for i, (house, deed_tid) in enumerate(homes.items()):
            with self.subTest(house=house):
                move_to_clerk(10010 if i % 2 == 0 else 10012)
                build(house, wire.HOUSE_MATERIAL_NOT_ENOUGH)
                recipe = work.rows()[house]
                total_cost = Counter()
                for phase in recipe['phases']:
                    total_cost.update({int(tid): cost for tid, cost in phase['materials'].items()})
                product, blueprint, price, currency = blueprint_orders[house]
                self.assertEqual(total_cost.pop(blueprint), 1)
                packet = buy_request([(product, 1, price, currency)], tick=201 + i, actor=actor)
                before_purchase = dict(store.state.wallets)
                checkout, = [p for p in session.handle_request(0x3a6b, packet) if op(p) == 0x3a6c]
                self.assertEqual(struct.unpack_from('>i', checkout, 12), (0,))
                before_purchase[('points', 'bound_points')[currency]] -= price
                self.assertEqual(store.state.wallets, before_purchase)
                purchased, = [item for item in store.state.items if item.template_id == blueprint]
                self.assertEqual((purchased.count, purchased.flags), (1, currency))
                if i == 0:
                    order = buy_request([(4861, 3, 1440, 0), (4863, 3, 1440, 1)], tick=300, actor=actor)
                    checkout, = [p for p in session.handle_request(0x3a6b, order) if op(p) == 0x3a6c]
                    self.assertEqual(struct.unpack_from('>i', checkout, 12), (0,))
                    started_at = now[0]
                    store.mono_clock = session.gifts.clock = lambda: now[0] - started_at
                    session.gifts.randbelow = lambda total: total - 1
                    for tick, template in enumerate((2490610,) * 3 + (2490612,) * 3, 301):
                        box = next(item for item in store.state.items if item.template_id == template)
                        reply, = [p for p in session.handle_request(0x3e80, use_request(tick, box.position, actor))
                                  if op(p) == 0x3e81]
                        self.assertEqual(struct.unpack_from('>BiIi', reply, 12), (3, 0, template, 0),
                                         [(name, event.get('reason')) for name, event in self.events[-6:]])
                        now[0] += 1
                    self.assertEqual(stocks()[550001], 60)
                    self.assertEqual(stocks()[550011], 60)
                    self.assertEqual(total_cost, Counter({550001: 40, 550011: 60}))
                    total_cost.clear()
                proposed = deepcopy(store.state)
                for tid, quantity in total_cost.items():
                    store._deliver(proposed, Offer('fixture.original-material', tid, quantity, 'points', 0, 1), 1)
                proposed.identity['vitality'].update(current=0, last_update=now[0], next_restore=now[0] + 60)
                store._commit(proposed)
                build(house, wire.HOUSE_VITALITY_NOT_ENOUGH)
                proposed = deepcopy(store.state)
                proposed.identity['vitality']['current'] = proposed.identity['vitality']['maximum']
                store._commit(proposed)
                session.active[2]._restore()

                if i == 0:
                    fs = struct.pack('>Biii', 1, 575003, 1, 0) + bytes(8)
                    build(house, wire.HOUSE_STATUS_INCORRECT, fs)
                    with patch.object(store, '_commit', side_effect=OSError('fixture')):
                        build(house, wire.HOUSE_ALLOC_FAILED)

                for level, phase in enumerate(recipe['phases']):
                    before = stocks()
                    projected = advance(store.state.identity['vitality'], now[0], session.identity.schedule)
                    if level == 0:
                        reply, _ = build(house, 0)
                        self.assertNotIn(purchased, store.state.items)
                    else:
                        reply, _ = perform(wire.HOUSE_UPGRADE_REQ, struct.pack('>Q', rid) + no_fs, 0)
                    project = store.state.legacy_house['active']
                    rid = project['rid']
                    fields = struct.unpack_from('>QiQQ7i', reply, 16)
                    self.assertEqual(fields, (rid, house, 0, actor, level, 2, 0, 0, now[0], phase['seconds'], 0))
                    self.assertEqual(store.state.identity['vitality']['current'], projected['current'] - phase['vitality'])
                    self.assertEqual(before - stocks(), Counter({int(tid): cost for tid, cost in phase['materials'].items()}))
                    if i == level == 0:
                        build(house, wire.HOUSE_NUM_EXCEED_LIMIT)
                        perform(wire.HOUSE_UPGRADE_REQ, struct.pack('>Q', rid) + no_fs, wire.HOUSE_STATUS_INCORRECT)
                        points = store.state.wallets['bound_points']
                        speed, _ = perform(wire.HOUSE_SPEED_REQ, struct.pack('>Q', rid), 0)
                        self.assertEqual(struct.unpack_from('>i', speed, 16 + 52)[0], 21600)
                        self.assertEqual(store.state.wallets['bound_points'], points - 500)
                        perform(wire.HOUSE_SPEED_REQ, struct.pack('>Q', rid), wire.HOUSE_DUPLICATED_SPEED_UP)
                        saved = store.state.legacy_house['active']
                        session, store = enter()
                        self.assertEqual(store.state.legacy_house['active'], saved)
                        self.assertEqual(struct.unpack_from('>ii', query()[0], 12), (0, 1))
                        project = saved
                    end_at = work.due(project)
                    now[0] = end_at - 1
                    listed, outgoing = query()
                    self.assertEqual(struct.unpack_from('>ii', listed, 12), (0, 1))
                    self.assertFalse(any(op(p) in (work.HOUSE_SYNC, work.HOUSE_DONE) for p in outgoing))
                    now[0] = end_at
                    if i == 0 and level == 4:
                        with patch.object(store, '_commit', side_effect=OSError('fixture')):
                            self.assertEqual(struct.unpack_from('>ii', query()[0], 12), (0, 1))
                        self.assertFalse(store.state.legacy_house['mail'])
                    with patch('housing_construction.SystemRandom') as rng:
                        rng.return_value.randrange.return_value = 999
                        if i == 0 and level == 4:
                            session.scene_ready = True
                            outgoing = session.poll_replies()
                            session.scene_ready = False
                            listed, _ = query()
                        else:
                            listed, outgoing = query()
                    self.assertEqual(struct.unpack_from('>ii', listed, 12), (0, int(level != 4)))
                    changes = [p for p in outgoing if op(p) in (work.HOUSE_SYNC, work.HOUSE_DONE)]
                    self.assertEqual([op(p) for p in changes], [work.HOUSE_SYNC] + ([work.HOUSE_DONE] if level == 4 else []))
                    for pkt in changes:
                        native_decode(op(pkt), pkt[12:])
                    if level != 4:
                        self.assertEqual(store.state.legacy_house['active'],
                                         dict(rid=rid, house=house, level=level+1, started=0, speedup=0))

                key, record = next((k, v) for k, v in store.state.legacy_house['mail'].items() if v['house'] == house)
                mail_id = int(key, 16)
                self.assertEqual(record['sent'], end_at)
                listed, = [packet for packet in request(mail.LIST_REQ, bytes(20)) if op(packet) == mail.LIST_RSP]
                self.assertIn(struct.pack('>Q', mail_id), listed)
                target = struct.pack('>iQQ', mail.MAIL_SOURCE, 0, mail_id)
                view, = [packet for packet in request(mail.READ_REQ, target) if op(packet) == mail.READ_RSP]
                self.assertIn(item_wire(work.deed(record)), view)
                take = target + struct.pack('>i', mail.CLAIM_ITEMS)
                if i == 0:
                    draft = deepcopy(store.state)
                    baseline = list(draft.items)
                    occupied = {item.position for item in draft.items}
                    bag_positions = allocation_slots(work.deed(record), draft.bag_slots)
                    for pos in sorted(set(bag_positions) - occupied):
                        guid = store.allocate_guid(draft, store.inventory_guids(draft))
                        draft.items.append(NormalItem(2220250, guid, 1, pos))
                    store._commit(draft)
                    before = store.path.read_bytes()
                    denied = next(p for p in request(mail.CLAIM_REQ, take) if op(p) == mail.CLAIM_RSP)
                    self.assertEqual(struct.unpack_from('>Qi', denied, 12), (mail_id, -1))
                    self.assertEqual(store.path.read_bytes(), before)
                    draft = deepcopy(store.state)
                    draft.items = baseline
                    store._commit(draft)
                for _ in range(2):
                    claim, = [packet for packet in request(mail.CLAIM_REQ, take) if op(packet) == mail.CLAIM_RSP]
                    self.assertEqual(struct.unpack_from('>Qi', claim, 12), (mail_id, 0))
                item, = [item for item in store.state.items if item.template_id == deed_tid]
                grade = max(j for j, name in enumerate('sabcde', 1) if recipe['base_fs_per_thousand'][name])
                self.assertEqual(item.house_deed, dict(house_tid=house, fs_level=grade, created_at=end_at, forbid_seconds=0))
                decoder = CPU(item_wire(item))
                self.assertEqual(decoder.run(0x392b8e0), (0, 71))
                self.assertEqual(decoder.read(OUTPUT + 0x52, 4), house)
                self.assertEqual(decoder.read(OUTPUT + 0x56, 1), grade)
                self.assertTrue(store.state.legacy_house['mail'][key]['claimed'])
                self.assertIsNone(store.state.legacy_house['active'])

        move_to_clerk(10012)
        proposed = deepcopy(store.state)
        for tid, qty in work.rows()[1003]['phases'][0]['materials'].items():
            store._deliver(proposed, Offer('fixture.cancel-build', int(tid), qty, 'points', 0, 0), 1)
        store._commit(proposed)
        build(1003, 0)
        material_after_start = stocks()
        body = struct.pack('>Q', store.state.legacy_house['active']['rid'])
        perform(wire.HOUSE_CANCEL_REQ, body, 0)
        self.assertEqual(stocks(), material_after_start)
        self.assertEqual(len(store.state.legacy_house['mail']), len(homes))
        world = session.npcs
        world.position = (world.position[0] + 301, *world.position[1:])
        self.assertIn('工部女史处建造'.encode(), build(1013, wire.HOUSE_ALLOC_FAILED)[1][-1])
        for mid, suffix in ((wire.HOUSE_UPGRADE_REQ, no_fs), (wire.HOUSE_CANCEL_REQ, b''),
                            (wire.HOUSE_SPEED_REQ, b'')):
            body = struct.pack('>Q', 0xe100000000000123) + suffix
            perform(mid, body, wire.HOUSE_NOT_FOUND)
            for invalid in (body[:-1], body + bytes(1)):
                self.assertEqual(request(mid, invalid), [])
            self.assertEqual(request(mid, body, actor + 1), [])
        session, store = enter()
        self.assertEqual(len(store.state.legacy_house['mail']), len(homes))
        self.assertTrue(all(row['claimed'] for row in store.state.legacy_house['mail'].values()))
        self.assertEqual(set(homes.values()) & stocks().keys(), set(homes.values()))

        # Win the first lot through the auction. Reuse independent parcels for the other house sizes.
        from housing_deed_placement import HOUSE_SIZE
        import housing_land_auction as auction
        import housing_land_directory as directory
        epoch = now[0] - 180000
        estate_file = store.path.parent / auction.WORLD_FILE
        map_id = 10010
        self.assertEqual(request(scenery.LIST_REQ, b'\x01'), [])
        request(0xD47, struct.pack('>III', map_id, 0, 0))

        def scene_decode(mid, packet):
            self.assertEqual(op(packet), mid)
            encoded = struct.pack('>I', mid) + packet[12:]
            decoder = CPU(encoded)
            self.assertEqual(decoder.run(0x3C5EE50), (0, len(encoded)))
            return decoder

        empty, = request(scenery.LIST_REQ, b'\x01')
        scene_decode(scenery.LIST_SYNC, empty)
        self.assertEqual(struct.unpack_from('>BH', empty, 12), (1, 0))
        self.assertEqual(request(scenery.LIST_REQ, b'\x01\x01'), [])
        self.assertEqual(request(scenery.LIST_REQ, b'\x01', actor + 1), [])
        self.assertEqual(request(scenery.INFO_REQ, struct.pack('>Bii', 1, 0, 21)), [])

        appearances = {1003: 103, 1006: 203, 1009: 303, 1010: 305, 1012: 104, 1013: 204}
        for house, deed_tid in homes.items():
            deed, = [item for item in store.state.items if item.template_id == deed_tid]
            wanted_size = HOUSE_SIZE[work.rows()[house]['house_kind']]
            parcel = next(pid for pid, fields in directory.parcels().items() if fields == (map_id, 0, wanted_size))
            slot = parcel >> 32
            quote, _, duration = auction.terms()[0][parcel]
            if house == 1003:
                draft = deepcopy(store.state)
                draft.wallets['silver'] = quote
                store._commit(draft)
                world = session.npcs
                npc = npc_actor_id(map_id, 14214)
                world.visible.add(npc)
                world.position = (165600, 66883, 300, 0)
                world.height_details['14214'] = dict(physical_z=300, z_factor=1)
                self.assertTrue(any(op(p) == 0xce5 for p in request(0xcdc, struct.pack('>Q', npc))))
                browse = struct.pack('>iBiBiBBBBH', 18, 1, map_id, 1, 0, 1, 1, 1, 1, 1)
                self.assertTrue(any(op(p) == wire.LAND_BROWSE_RSP for p in request(wire.LAND_BROWSE_REQ, browse)))
                bid, = [p for p in request(wire.LAND_BID_REQ, struct.pack('>Qq', parcel, quote))
                        if op(p) == wire.LAND_BID_RSP]
                self.assertEqual(struct.unpack_from('>Qi', bid, 12), (parcel, 0))
                self.assertEqual(store.state.wallets['silver'], 0)
                now[0] += duration
                owned, = [p for p in request(0x6c37, bytes(1)) if op(p) == 0x6c38]
                self.assertEqual(struct.unpack_from('>iQ', owned, 12), (1, parcel))
            else:
                estate = dict(epoch=epoch, lots={str(parcel): [actor, quote, epoch, epoch+duration, True]},
                              refunds={}, houses={})
                estate_file.write_bytes(auction.encode_world(estate))
            payload = struct.pack('>Qii', parcel, deed.container, deed.position)
            reply, changes = perform(wire.HOUSE_PLACE_REQ, payload, 0)
            rid, tid, land, owner, level, status, grade, *_ = struct.unpack_from('>QiQQ7i', reply, 16)
            self.assertEqual((tid, land, owner, level, status, grade),
                             (house, parcel, actor, 5, work.COMPLETE, deed.house_deed['fs_level']))
            self.assertEqual(auction.world_state(store)['houses'], {str(parcel): [rid, house, grade]})
            self.assertNotIn(deed, store.state.items)

            broadcast, = [packet for packet in changes if op(packet) == scenery.BUILDING_ENTER]
            record = scene_decode(scenery.BUILDING_ENTER, broadcast)
            self.assertEqual(tuple(record.read(OUTPUT + offset, 4) for offset in (4, 8, 12)),
                             (slot, appearances[house], 0))
            self.assertEqual(tuple(record.read(OUTPUT + offset, 8) for offset in (18, 26, 35, 43, 51)),
                             (parcel, rid, parcel, rid, actor))
            listed, = [p for p in request(scenery.LIST_REQ, b'\x01') if op(p) == scenery.LIST_SYNC]
            scene_decode(scenery.LIST_SYNC, listed)
            live_rows = [row for row in struct.iter_unpack('>iiiBBQQ', listed[15:]) if row[-1]]
            self.assertEqual(live_rows, [(slot, appearances[house], 0, 1, 1, parcel, rid)])

            # Repeat from a new scene session using the same committed world save.
            session.close()
            session, store = enter()
            request(0xD47, struct.pack('>III', map_id, 0, 0))
            repeated, = [p for p in request(scenery.LIST_REQ, b'\x01') if op(p) == scenery.LIST_SYNC]
            self.assertEqual(repeated, listed)
            mode = 0 if house != 1013 else 2
            info_req = struct.pack('>Bii3i', 1, mode, 3, slot, slot, 999999)
            encoded = struct.pack('>I', scenery.INFO_REQ) + info_req
            self.assertEqual(CPU(encoded).run(0x3C5EE50), (0, len(encoded)))
            detail, = request(scenery.INFO_REQ, info_req)
            scene_decode(scenery.INFO_RSP, detail)
            self.assertEqual(struct.unpack_from('>BiB', detail, 12), (1, mode, 1))
            self.assertEqual(detail[18:], broadcast[12:])
            self.assertEqual(request(scenery.INFO_REQ, info_req[:-1]), [])

    def test_legacy_blueprint_builds_directly_on_owned_land_with_durable_completion(self):
        from collections import Counter
        from copy import deepcopy
        from functools import partial
        import json
        import housing_construction as construction
        import housing_land_auction as auction
        import housing_land_directory as directory
        import housing_legacy_protocol as wire
        import housing_legacy_scene as scenery
        import native_purchase_store as saves
        from housing_deed_placement import LAND_HAS_HOUSE, LAND_NOT_OWNED, WRONG_SIZE
        from native_identity import Identity
        from static.mall.emulate_empty_actor import CPU
        from static.test_native_mall import request as buy_request

        shutil.copyfile(HERE/'offline_identity_rules.json', self.root/'offline_identity_rules.json')
        role = dict(self.session.roles.roles[0], career=5, level=160,
                    map_id=10010, map_x=126214, map_y=92477)
        save_roles(self.root/'offline_roles.json', [role])
        actor, stamp = role['actor_id'], 1795250000
        now = [stamp]

        def enter():
            with patch('native_mall.PurchaseStore', partial(saves.PurchaseStore, wall_clock=lambda: now[0])), \
                 patch('native_identity.Identity', partial(Identity, clock=lambda: now[0])):
                s = self.fresh()
                self.login(s)
                self.select(s, role)
            s.handle_request(0xd47, partner_request(0xd47, actor, struct.pack('>III', 10010, 0, 0)))
            return s, s.active[2].store

        session, store = enter()

        def send(mid, body):
            return session.handle_request(mid, partner_request(mid, actor, body))

        def check(mid, body, code):
            packets = send(mid, body)
            reply, = [p for p in packets if op(p) == mid + 1]
            self.assertEqual(struct.unpack_from('>i', reply, 12), (code,))
            for data in (struct.pack('>I', mid) + body, reply[8:]):
                self.assertEqual(CPU(data).run(0x3c8b390), (0, len(data)))
            return reply

        quote = auction.terms()[0]
        plots = directory.parcels()
        parcel, foreign = [key for key, row in plots.items() if row == (10010, 0, 1)][:2]
        larger = next(key for key, row in plots.items() if row == (10010, 0, 2))
        estate_file = store.path.parent / auction.WORLD_FILE
        estate = dict(epoch=stamp - 180000, lots={}, refunds={}, houses={})
        for lot, owner in ((parcel, actor), (larger, actor), (foreign, actor + 1)):
            price, _, duration = quote[lot]
            begin = stamp - duration
            estate['lots'][str(lot)] = [owner, price, begin, stamp, True]
        estate_file.write_bytes(auction.encode_world(estate))
        auction.world_state(store)
        counters = store.state.achievements['counters']
        self.assertEqual((counters['6650'], counters['6651']), (1, 1))
        self.assertNotIn('6652', counters)
        saved = store.path.read_bytes()
        no_fs = bytes(21)
        start = struct.pack('>iQ', 1003, parcel) + no_fs
        check(wire.HOUSE_BUILD_REQ, struct.pack('>iQ', 1003, foreign) + no_fs, LAND_NOT_OWNED)
        check(wire.HOUSE_BUILD_REQ, struct.pack('>iQ', 1003, larger) + no_fs, WRONG_SIZE)
        check(wire.HOUSE_BUILD_REQ, start, wire.HOUSE_MATERIAL_NOT_ENOUGH)
        self.assertEqual(store.path.read_bytes(), saved)

        result, = [p for p in session.handle_request(0x3a6b, buy_request([(428, 1, 3000, 1)], actor=actor))
                   if op(p) == 0x3a6c]
        self.assertEqual(struct.unpack_from('>i', result, 12), (0,))
        purchased, = [i for i in store.state.items if i.template_id == 572003]
        draft = deepcopy(store.state)
        for tid, quantity in ((550001, 40), (550011, 60), (574303, 1)):
            store._deliver(draft, saves.Offer('fixture.land.build', tid, quantity, 'points', 0), 1)
        draft.identity['vitality']['current'] = draft.identity['vitality']['maximum']
        store._commit(draft)
        session.active[2]._restore()

        def stocks():
            return Counter({item.template_id: item.count for item in store.state.items})

        for level, phase in enumerate(construction.rows()[1003]['phases']):
            before = stocks()
            if level == 0:
                reply = check(wire.HOUSE_BUILD_REQ, start, 0)
            else:
                reply = check(wire.HOUSE_UPGRADE_REQ, struct.pack('>Q', rid) + no_fs, 0)
            rid, house, lot, owner, phase_index, status, _, _, started, seconds, _ = struct.unpack_from('>QiQQ7i', reply, 16)
            self.assertEqual((house, lot, owner, phase_index, status, started, seconds),
                             (1003, parcel, actor, level, construction.BUILDING, now[0],
                              86400 if level < 4 else 172800))
            self.assertEqual(before - stocks(), Counter({int(tid): count for tid, count in phase['materials'].items()}))
            project = store.state.legacy_house['active']
            if level == 0:
                self.assertNotIn(purchased, store.state.items)
                check(wire.HOUSE_BUILD_REQ, start, wire.HOUSE_NUM_EXCEED_LIMIT)
                deed, = [item for item in store.state.items if item.template_id == 574303]
                check(wire.HOUSE_PLACE_REQ, struct.pack('>Qii', parcel, deed.container, deed.position), LAND_HAS_HOUSE)
                session.close()
                session, store = enter()
                self.assertEqual(store.state.legacy_house['active'], project)
                delivered, = [p for p in send(wire.HOUSE_LIST_REQ, struct.pack('>Qi', rid, 1))
                              if op(p) == construction.HOUSE_LIST_REPLY]
                self.assertEqual(struct.unpack_from('>iiQiQ', delivered, 12), (0, 1, rid, 1003, parcel))
            end = construction.due(project)
            now[0] = end - 1
            self.assertFalse(any(op(p) in (construction.HOUSE_DONE, construction.HOUSE_SYNC) for p in session.poll_replies()))
            now[0] = end
            if level < 4:
                self.assertTrue(any(op(p) == construction.HOUSE_SYNC for p in session.poll_replies()))

        replace_bytes = saves._replace_purchase_bytes
        with patch.object(saves, '_replace_purchase_bytes', side_effect=OSError('fixture before journal')):
            self.assertFalse(any(op(p) == construction.HOUSE_DONE for p in session.poll_replies()))
        self.assertEqual(store.state.legacy_house['active'], project)
        self.assertEqual(auction.world_state(store)['houses'], {})

        def interrupt_estate(path, data):
            if path == estate_file:
                raise OSError('fixture after journal')
            return replace_bytes(path, data)

        with patch.object(saves, '_replace_purchase_bytes', side_effect=interrupt_estate), \
             patch('housing_construction.SystemRandom') as rng:
            rng.return_value.randrange.return_value = 999
            packets = session.poll_replies()
        self.assertIsNone(store.state.legacy_house['active'])
        self.assertEqual(store.state.legacy_house['mail'], {})
        self.assertEqual(stocks()[574303], 1)
        self.assertTrue((store.path.parent / saves._FAMILY_JOURNAL).exists())
        done, = [p for p in packets if op(p) == construction.HOUSE_DONE]
        self.assertEqual(struct.unpack_from('>QiQQiii', done, 12), (rid, 1003, parcel, actor, 5, construction.COMPLETE, 4))
        self.assertEqual(CPU(done[8:]).run(0x3c8b390), (0, len(done)-8))
        self.assertTrue(any(op(p) == scenery.BUILDING_ENTER for p in packets))
        session.close()
        session, store = enter()
        self.assertFalse((store.path.parent / saves._FAMILY_JOURNAL).exists())
        self.assertEqual(auction.world_state(store)['houses'], {str(parcel): [rid, 1003, 4]})
        from native_purchase_store import VERSION
        self.assertEqual(json.loads(store.path.read_bytes())['version'], VERSION)
        self.assertIsNone(store.state.legacy_house['active'])
        self.assertEqual(store.state.legacy_house['mail'], {})
        self.assertTrue(any(op(p) == scenery.LIST_SYNC for p in send(scenery.LIST_REQ, bytes([1]))))
        self.assertFalse(any(op(p) == construction.HOUSE_DONE for p in session.poll_replies()))
        check(wire.HOUSE_BUILD_REQ, start, LAND_HAS_HOUSE)
        session.close()

    def test_legacy_owned_lands_teleport_to_original_anchors_and_keep_cooldown(self):
        from copy import deepcopy
        from functools import partial
        import housing_land_auction as auction
        import housing_land_directory as directory
        import housing_land_teleport as wire
        import housing_legacy_scene as scenery
        import native_inventory_store
        from housing_deed_placement import MAP_LAND_REQ, MAP_LAND_RSP, HOUSE_PLACE_RSP
        from housing_legacy_protocol import HOUSE_PLACE_REQ
        from native_purchase_store import Offer, PurchaseStore
        from static.mall.emulate_empty_actor import CPU

        role = dict(self.session.roles.roles[0], map_id=10010, map_x=126214, map_y=92477, level=160)
        save_roles(self.root/'offline_roles.json', [role])
        actor = role['actor_id']
        now = [1795212345]

        def enter():
            current = self.fresh()
            self.login(current)
            with patch('native_mall.PurchaseStore', new=partial(PurchaseStore, wall_clock=lambda:now[0])):
                self.select(current, role)
            return current, current.active[2].store

        session, store = enter()
        zones = [(next(k for k,v in directory.parcels().items() if v==where), deed, house)
                 for where, deed, house in (((10001,0,1),574303,1003), ((10002,0,2),574203,1006))]
        epoch = now[0]-200000
        lots = {}
        draft = deepcopy(store.state)
        for parcel, deed, _ in zones:
            price, _, duration = auction.terms()[0][parcel]
            lots[str(parcel)] = [actor,price,epoch,epoch+duration,True]
            store._deliver(draft, Offer(f'teleport.fixture.{deed}',deed,1,'points',0),1)
        foreign = next(k for k,v in directory.parcels().items()
                       if v==(10001,0,2) and k not in (p for p,_,_ in zones))
        price, _, duration = auction.terms()[0][foreign]
        lots[str(foreign)] = [actor+1,price,epoch,epoch+duration,True]
        (self.root/auction.WORLD_FILE).write_bytes(auction.encode_world(
            dict(epoch=epoch,lots=lots,refunds={},houses={})))
        store._commit(draft)
        session.active[2]._restore()
        balances = store.state.wallets.copy()

        def call(mid, body, seq=1, owner=actor):
            raw = struct.pack('>IIIIQI',28+len(body),mid,0,seq,owner,mid)+body
            return session.handle_request(mid,raw)

        def ready(mid):
            return call(0xD47,struct.pack('>III',mid,0,0))

        def decoded(mid, packet):
            data=struct.pack('>I',mid)+packet[12:]
            self.assertEqual(CPU(data).run(0x3C8B390),(0,len(data)))
            return packet[12:]

        def cd():
            packet, = call(wire.CD_REQ,bytes(4))
            self.assertEqual(op(packet), wire.CD_RSP)
            data=decoded(wire.CD_RSP,packet)
            self.assertEqual(struct.unpack_from('>i',data), (2,))
            return {parcel:(last,next_at,recycle)
                    for parcel,last,next_at,recycle in struct.iter_unpack('>Qiii',data[4:])}

        def teleport(parcel, seq, error=0):
            packets=call(wire.TELEPORT_REQ,struct.pack('>Q',parcel),seq)
            packet=next(p for p in packets if op(p)==wire.TELEPORT_RSP)
            actual, key, last, next_at, _ = struct.unpack('>iQiii',decoded(wire.TELEPORT_RSP,packet))
            self.assertEqual((actual,key), (error,parcel))
            return packets, last, next_at

        def arrive(packets,parcel):
            position=wire.target(parcel)
            recorded=decode_scene(next(p for p in packets if op(p)==0x3FD))
            self.assertEqual((recorded['map_id'],recorded['x'],recorded['y'],recorded['z'],recorded['instance']),
                             (position['map_id'],position['x'],position['y'],position['z'],0))
            ready(position['map_id'])
            self.assertEqual(store.state.travel['location'],position)

        def listed_houses():
            listing, = [p for p in call(scenery.LIST_REQ, b'\x01') if op(p) == scenery.LIST_SYNC]
            self.assertEqual(op(listing), scenery.LIST_SYNC)
            data = struct.pack('>I', scenery.LIST_SYNC) + listing[12:]
            self.assertEqual(CPU(data).run(0x3C5EE50), (0, len(data)))
            return {land: (rid, appearance) for _, appearance, _, _, _, land, rid
                    in struct.iter_unpack('>iiiBBQQ', listing[15:]) if rid}

        ready(role['map_id'])
        placed={}
        for parcel, deed_tid, house in zones:
            deed = next(i for i in store.state.items if i.template_id==deed_tid)
            changes = call(HOUSE_PLACE_REQ, struct.pack('>Qii', parcel, 2, deed.position))
            self.assertFalse(any(op(p)==scenery.BUILDING_ENTER for p in changes))
            reply = next(p for p in changes if op(p)==HOUSE_PLACE_RSP)
            code, rid, tid=struct.unpack_from('>iQi',reply,12)
            self.assertEqual((code,tid),(0,house))
            placed[parcel]=rid,tid
        first, second=(p for p,_,_ in zones)
        self.assertEqual(listed_houses(), {})
        self.assertEqual(cd(),{first:(0,0,0),second:(0,0,0)})
        saved=store.path.read_bytes()
        teleport(foreign,2,wire.LAND_NOT_OWNED)
        self.assertEqual(call(wire.TELEPORT_REQ,struct.pack('>Q',first),3,owner=actor+1),[])
        self.assertEqual(store.path.read_bytes(),saved)
        with patch.object(native_inventory_store, 'atomic_replace', side_effect=OSError('land travel interrupted')):
            teleport(first,4,wire.TELEPORT_BUSY)
        self.assertEqual(store.path.read_bytes(),saved)

        origin=session.travel.current_location()
        teleport(first,5)
        self.assertNotIn('legacy_land_cd', store.state.travel)
        session.travel.deadline=session.travel.clock()-1
        list(session.poll_replies())
        self.assertEqual(session.travel.location,origin)
        ready(origin['map_id'])
        self.assertEqual(cd()[first],(0,0,0))
        packets,last,next_at=teleport(first,5)
        self.assertEqual((last,next_at),(now[0],now[0]+3600))
        self.assertNotIn('legacy_land_cd', store.state.travel)
        arrive(packets,first)
        self.assertEqual(listed_houses(), {first: (placed[first][0], 103)})
        replay,*_ = teleport(first,5)
        self.assertFalse(any(op(p)==0x3FD for p in replay))
        teleport(first,6,wire.TELEPORT_BUSY)
        arrive(teleport(second,7)[0],second)
        self.assertEqual(listed_houses(), {second: (placed[second][0], 203)})
        self.assertEqual(cd(),{first:(now[0],now[0]+3600,0),second:(now[0],now[0]+3600,0)})
        map_id=wire.target(second)['map_id']
        packet, = call(MAP_LAND_REQ,struct.pack('>iQi',1,second,map_id))
        row=decoded(MAP_LAND_RSP,packet)
        self.assertEqual(struct.unpack_from('>iQQi',row),(1,second,*placed[second]))
        session.close()

        session, store = enter()
        self.assertEqual(session.travel.location,wire.target(second))
        ready(map_id)
        self.assertEqual(listed_houses(), {second: (placed[second][0], 203)})
        self.assertEqual(cd()[second],(now[0],now[0]+3600,0))
        teleport(second,10,wire.TELEPORT_BUSY)
        now[0]+=3600
        arrive(teleport(first,11)[0],first)
        self.assertEqual(store.state.wallets,balances)
        session.close()

    def test_mall_master_lesson_posts_pay_for_courses_and_settle_on_original_timeline(self):
        from copy import deepcopy
        from functools import partial
        import child_protocol
        from native_purchase_store import PurchaseStore
        from static.companions.test_child_protocol import decode, full
        from static.test_native_mall import request as buy_request

        role = dict(self.session.roles.roles[0], career=5, level=160)
        save_roles(self.root/'offline_roles.json', [role])
        actor = role['actor_id']
        start = 1795130000
        now = [start]

        def enter():
            with patch('native_mall.PurchaseStore', new=partial(PurchaseStore, wall_clock=lambda: now[0])):
                current = self.fresh()
                self.login(current)
                self.select(current, role)
            return current, current.active[2].store

        session, store = enter()
        state = deepcopy(store.state)
        state.children = full()
        learn = state.children['children'][0]
        learn['growth'] = [1, 7, 2, 23]
        learn['lesson'] = dict(start=0, cy=[], wy=[], cy_master=28, wy_master=28)
        learn['powers'][9][0] = 79
        learn['tour'] = [0,0]
        child_rid = str(learn['rid'])
        prime_before = learn['prime'].copy()
        powers_before = [value for value, _ in learn['powers']]
        store._commit(state)
        session.active[2]._restore()
        selected = (12, 14, 22, 2, 4, 22)

        def packet(lessons, tick):
            body = struct.pack('>7i', 2, *lessons)
            body_packet = struct.pack('>IIIIQI', 28 + len(body), child_protocol.LESSON_REQ, 0, tick,
                                      actor, child_protocol.LESSON_REQ)
            return body_packet + body

        def book(lessons, tick, expected):
            request = packet(lessons, tick)
            _, status, consumed = decode(child_protocol.LESSON_REQ, request[28:])
            self.assertEqual((status, consumed), (0, 28))
            replies = session.handle_request(child_protocol.LESSON_REQ, request)
            result = next(p for p in replies if op(p) == child_protocol.LESSON_RSP)
            self.assertEqual(struct.unpack_from('>ii', result, 12), (expected, 2))
            _, status, consumed = decode(child_protocol.LESSON_RSP, result[12:])
            self.assertEqual((status, consumed), (0, len(result)-12))
            return replies

        def purchased(lines, tick):
            replies = session.handle_request(0x3a6b, buy_request(lines,tick=tick,actor=actor))
            reply = next(p for p in replies if op(p) == 0x3a6c)
            self.assertEqual(struct.unpack_from('>i', reply, 12)[0], 0)

        def ticket_counts():
            return {tid: sum(item.count for item in store.state.items if item.template_id == tid)
                    for tid in (1090135, 1090136)}

        def current():
            return store.state.children['children'][0]

        purchased([(5729,1,300,1),(5730,2,600,1)], 10)
        saved = store.path.read_bytes()
        book(selected, 11, -120008)
        self.assertTrue(any(event == ('child_lesson_rejected',) and '缺少名师帖' in values['reason']
                            for event, values in self.events))
        book((2,14,22,2,4,22), 12, -120008)
        self.assertEqual(store.path.read_bytes(), saved)
        self.assertEqual(ticket_counts(), {1090135:1,1090136:2})
        purchased([(5729,1,300,1)], 13)

        saved = store.path.read_bytes()
        with patch('native_inventory_store.atomic_replace', side_effect=OSError('lesson save failed')):
            book(selected, 14, -120008)
        self.assertEqual(store.path.read_bytes(), saved)
        self.assertEqual(ticket_counts(), {1090135:2,1090136:2})
        with patch('native_children.randbelow', return_value=0):
            book(selected, 14, 0)
        self.assertEqual(ticket_counts(), {1090135:0,1090136:0})
        self.assertEqual(store.state.children['lesson_progress'], {child_rid:0})
        self.assertEqual(current()['growth'], [1,7,1,22])
        self.assertEqual((current()['lesson']['cy_master'], current()['lesson']['wy_master']), (30,30))
        self.assertEqual([value for value, _ in current()['powers']], powers_before)
        self.assertEqual(current()['prime'], prime_before)
        saved = store.path.read_bytes()
        book(selected, 14, 0)
        book((11,13,22,1,3,22), 15, -120008)
        self.assertEqual(store.path.read_bytes(), saved)

        session.scene_ready = True
        now[0] = start + 150
        self.assertFalse(any(op(p) == child_protocol.SINGLE_SYNC for p in session.poll_replies()))
        self.assertEqual(store.state.children['lesson_progress'], {child_rid:0})
        self.assertEqual(current()['powers'][9][0], 79)
        saved = store.path.read_bytes()
        now[0] += 1
        with patch('native_inventory_store.atomic_replace', side_effect=OSError('lesson settlement failed')):
            self.assertFalse(any(op(p) == child_protocol.SINGLE_SYNC for p in session.poll_replies()))
        self.assertEqual(store.path.read_bytes(), saved)
        self.assertEqual(current()['powers'][9][0], 79)

        session, store = enter()
        self.assertEqual(store.state.children['lesson_progress'], {child_rid:1})
        self.assertEqual(current()['powers'][9][0], 82)
        self.assertEqual(current()['powers'][1][0], powers_before[1]+23)
        session.scene_ready = True
        now[0] = start + 331
        replies = session.poll_replies()
        result = next(p for p in replies if op(p) == child_protocol.SINGLE_SYNC)
        _, status, consumed = decode(child_protocol.SINGLE_SYNC, result[12:])
        self.assertEqual((status, consumed), (0, len(result) - 12))
        self.assertEqual(store.state.children['lesson_progress'], {child_rid:2})
        self.assertEqual(current()['powers'][2][0], powers_before[2]+18)
        self.assertEqual(current()['lesson']['cy'][1]['power_get'][2], 18)

        now[0] = start + 1050
        session.poll_replies()
        self.assertEqual(store.state.children['lesson_progress'], {child_rid:5})
        self.assertEqual(current()['prime'], [p+50 for p in prime_before[:4]] + prime_before[4:])
        self.assertEqual(current()['growth'], [1,7,1,22])
        now[0] += 1
        session.poll_replies()
        self.assertNotIn('lesson_progress', store.state.children)
        self.assertEqual(current()['growth'][2:], [1,22])
        self.assertEqual(current()['powers'][9][0], 41)
        self.assertEqual(current()['tour'], [3,0])
        settled = deepcopy(store.state.children)
        session, store = enter()
        self.assertEqual(store.state.children, settled)
        self.assertEqual(ticket_counts(), {1090135:0,1090136:0})
        saved = store.path.read_bytes()
        book((11,13,22,2,3,22), 16, -120008)
        book((12,13,22,1,3,22), 17, -120008)
        self.assertEqual(store.path.read_bytes(), saved)

    def test_recovery_medicine_purchase_restore_cooldown_and_relogin(self):
        from copy import deepcopy
        import native_inventory_store
        from cooldown_protocol import CooldownRow, decode_cooldown
        from native_buff_protocol import build_buff_add, build_buff_remove
        from native_item_effects import build_power_sync
        from native_purchase_store import PurchaseStore
        from static.test_native_gifts import request as use_request
        from static.test_native_mall import request as buy_request

        role = dict(self.session.roles.roles[0], career=5, level=160)
        save_roles(self.root/'offline_roles.json', [role])
        wall = [1795120000.0]
        mono = [30000.0]
        def open_store(*args, **kwargs):
            kwargs.update(wall_clock=lambda: wall[0], mono_clock=lambda: mono[0])
            return PurchaseStore(*args, **kwargs)

        session = self.fresh()
        self.login(session)
        with patch('native_mall.PurchaseStore', side_effect=open_store):
            self.select(session, role)
        mall = session.active[2]
        store = mall.store
        mall.items.bag.effect_handler.clock = store.mono_clock
        actor = role['actor_id']
        ready = partner_request(0xD47, actor, struct.pack('>III', role['map_id'], 0, 0))
        session.handle_request(0xD47, ready)

        def checkout(packet):
            replies = session.handle_request(0x3a6b, packet)
            result = next(p for p in replies if op(p) == 0x3a6c)
            self.assertEqual(struct.unpack_from('>i', result, 12)[0], 0)
            return replies

        lines = [
            (19,1,380,0), (121,1,400,1), (72,1,38,0), (120,1,40,1),
            (21,1,570,0), (123,1,600,1), (20,1,57,0), (122,1,60,1),
        ]
        purchased = buy_request(lines, tick=10, actor=actor)
        before_wallet = store.state.wallets.copy()
        checkout(purchased)
        self.assertEqual(store.state.wallets['points'], before_wallet['points']-1045)
        self.assertEqual(store.state.wallets['bound_points'], before_wallet['bound_points']-1100)
        saved = store.path.read_bytes()
        checkout(purchased)
        self.assertEqual(store.path.read_bytes(), saved)

        hp, mp = 9554005, 9554006
        uses = {}
        def counts():
            return tuple(sum(i.count for i in store.state.items if i.template_id==tid) for tid in (hp,mp))

        def use(tid, tick, error=0, *, batch=0):
            if (tid,tick) not in uses:
                item = next(i for i in store.state.items if i.template_id == tid)
                uses[tid,tick] = use_request(slot=item.position,tick=tick,actor=actor,batch=batch)
            replies = session.handle_request(0x3e80, uses[tid,tick])
            self.assertEqual(struct.unpack_from('>BiIi', replies[-1], 12), (3,error,tid,0))
            return replies

        draft = deepcopy(store.state)
        for index in (0,1):
            maximum = draft.powers[index][1]
            draft.powers[index] = (maximum//4,maximum)
        store._commit(draft)
        mall._restore()
        self.assertEqual(counts(), (22,22))
        saved = store.path.read_bytes()
        use(hp, 20, -120008, batch=2)
        entry = session.active[0].entry_skills
        restricted = entry.fresh_state(session.npcs.scene)
        restricted['buffs'][str(actor)] = {'30001':{'until':entry.clock()+60}}
        with patch.object(entry, 'state', restricted):
            use(hp, 21, -120008)
        with patch.object(native_inventory_store, 'atomic_replace', side_effect=OSError('medicine save interrupted')):
            use(mp, 22, -120008)
        self.assertEqual(store.path.read_bytes(), saved)
        self.assertEqual(counts(), (22,22))
        for index, tid, buff, group in ((0,hp,99005543,1983),(1,mp,99005544,1999)):
            current, maximum = store.state.powers[index]
            reply = use(tid, 23+index)
            updated = (current+maximum//2,maximum)
            self.assertEqual(store.state.powers[index], updated)
            self.assertIn(build_power_sync(actor,{index:updated}), reply)
            self.assertIn(build_buff_add(actor,buff,actor,buff,15000), reply)
            cooldown = next(p for p in reply if op(p) == 0x4269)
            self.assertEqual(decode_cooldown(cooldown)[1], [
                CooldownRow(2,tid,300000,300000), CooldownRow(0,group,300000,300000)])
        self.assertEqual(counts(), (21,21))
        saved = store.path.read_bytes()
        use(hp, 23)  # Exact successful use retry.
        use(hp, 25, -120008)
        self.assertEqual(store.path.read_bytes(), saved)

        # The second tick uses the current power and its own full half-maximum amount.
        draft = deepcopy(store.state)
        maximum = draft.powers[0][1]
        draft.powers[0] = (maximum//8,maximum)
        store._commit(draft)
        mall._restore()
        saved = store.path.read_bytes()
        wall[0] += 8
        mono[0] += 8
        list(session.poll_replies())
        self.assertEqual(store.path.read_bytes(), saved)
        session.close()
        session = self.fresh()
        self.login(session)
        with patch('native_mall.PurchaseStore', side_effect=open_store):
            self.select(session, role)
        mall = session.active[2]
        store = mall.store
        mall.items.bag.effect_handler.clock = store.mono_clock
        self.assertEqual(set(store.state.medicine_recoveries), {hp,mp})
        self.assertEqual(counts(), (21,21))
        loaded = session.handle_request(0xD47, ready)
        self.assertIn(build_buff_add(actor,99005543,actor,99005543,7000), loaded)
        wall[0] += 7
        mono[0] += 7
        with patch.object(native_inventory_store, 'atomic_replace', side_effect=OSError('tick save interrupted')):
            interrupted = list(session.poll_replies())
            self.assertNotIn(build_buff_remove(actor,99005543,99005543), interrupted)
        self.assertEqual(set(store.state.medicine_recoveries), {hp,mp})
        done = list(session.poll_replies())
        self.assertEqual(store.state.medicine_recoveries, {})
        self.assertIn(build_buff_remove(actor,99005543,99005543), done)
        self.assertIn(build_buff_remove(actor,99005544,99005544), done)
        settled = {0:(maximum//8+maximum//2,maximum), 1:(store.state.powers[1][1],)*2}
        self.assertIn(build_power_sync(actor,settled), done)
        self.assertEqual({index: store.state.powers[index] for index in (0,1)}, settled)
        saved = store.path.read_bytes()
        use(mp, 26, -120008)
        list(session.poll_replies())
        self.assertEqual(store.path.read_bytes(), saved)

        wall[0] += 285
        mono[0] += 285
        use(hp, 27)
        draft = deepcopy(store.state)
        draft.powers[0] = (0,draft.powers[0][1])
        store._commit(draft)
        mall._restore()
        canceled = list(session.poll_replies())
        self.assertIn(build_buff_remove(actor,99005543,99005543), canceled)
        self.assertEqual(store.state.powers[0][0], 0)
        self.assertEqual(store.state.medicine_recoveries, {})
        self.assertEqual(counts(), (20,21))
        session.close()

    def test_original_shipyards_enter_exit_and_return_to_shore_after_relogin(self):
        from native_family import FAMILY_VISITOR_BUFF
        from native_ship_refit import HAIHE_YARD_MENU, YARDS, YARD_EXIT_REQ, YARD_EXIT_RSP
        from native_world_npcs import npc_actor_id
        from npc_protocol import build_npc_function_response, build_npc_talk_response
        from skill_protocol import response

        original = self.session.roles.roles[0]
        landing = {500001: (168700,152900), 500002: (85400,173400), 500003: (303200,231800)}
        for index, (menu, (mid, instance, tid, x, y, dock)) in enumerate(YARDS.items()):
            with self.subTest(dock=dock):
                actor = original['actor_id'] + index
                role = dict(original, actor_id=actor, map_id=mid, map_x=x, map_y=y)
                save_roles(self.root / 'offline_roles.json', [role])
                session = self.fresh()
                self.login(session)
                self.select(session, role)
                world = session.npcs
                shore = session.travel.current_location()
                store = session.active[2].store
                balances = store.state.wallets.copy()
                npc = npc_actor_id(mid, instance)

                def ready(loaded_map):
                    return session.handle_request(0xD47, partner_request(
                        0xD47, actor, struct.pack('>III', loaded_map, 0, 0)))

                ready(mid)
                self.assertIn(npc, world.by_actor)
                self.assertEqual(world.by_actor[npc]['template_id'], tid)
                world.visible.add(npc)
                world.position = (x, y, 0, 0)
                world.height_details[str(instance)] = dict(physical_z=0, z_factor=2)
                enter = partner_request(0x151A, actor, struct.pack('>QiI', npc, menu, 0))
                saved = store.path.read_bytes()
                self.assertEqual(session.handle_request(0x151A, enter),
                                 [build_npc_function_response(npc, menu, error=-1)])
                self.assertEqual(store.path.read_bytes(), saved)
                talk = partner_request(0xCDC, actor, struct.pack('>Q', npc))
                if menu == HAIHE_YARD_MENU:
                    entry = session.active[0].entry_skills
                    state = entry.fresh_state(world.scene)
                    state['buffs'].setdefault(str(actor), {})[str(FAMILY_VISITOR_BUFF)] = {'until':entry.clock()+10}
                    with patch.object(entry, 'state', state):
                        self.assertIn(build_npc_talk_response(npc, [], npc_type=1),
                                      session.handle_request(0xCDC, talk))
                        self.assertEqual(session.handle_request(0x151A, enter),
                                         [build_npc_function_response(npc, menu, error=-1)])
                        self.assertEqual(store.path.read_bytes(), saved)
                self.assertIn(build_npc_talk_response(npc, [menu], npc_type=1), session.handle_request(0xCDC, talk))
                replies = session.handle_request(0x151A, enter)
                self.assertIn(build_npc_function_response(npc, menu, error=0), replies)
                scene = decode_scene(next(reply for reply in replies if op(reply) == 0x3FD))
                self.assertEqual((scene['map_id'], scene['x'], scene['y']), (dock, *landing[dock]))
                self.assertNotEqual(scene['instance'], 0)
                self.assertEqual(session.instances.context['id'], scene['instance'])
                self.assertEqual(session.instances.context['phase'], 'loading')
                ready(dock)
                self.assertEqual(session.instances.context['phase'], 'active')
                self.assertEqual(store.state.wallets, balances)

                if index == 0:
                    exit_request = partner_request(YARD_EXIT_REQ, actor, bytes(1))
                    self.assertEqual(session.handle_request(YARD_EXIT_REQ, partner_request(
                        YARD_EXIT_REQ, actor + 100, bytes(1))), [])
                    leaving = session.handle_request(YARD_EXIT_REQ, exit_request)
                    self.assertIn(response(YARD_EXIT_RSP, bytes(4)), leaving)
                    returned = decode_scene(next(reply for reply in leaving if op(reply) == 0x3FD))
                    self.assertEqual((returned['map_id'], returned['x'], returned['y'], returned['instance']), (mid, x, y, 0))
                    ready(mid)
                    self.assertEqual(session.travel.current_location(), shore)
                    self.assertIsNone(session.instances.context)
                    self.assertEqual(store.state.wallets, balances)
                session.close()
                reopened = self.fresh()
                self.login(reopened)
                self.select(reopened, role)
                self.assertEqual(reopened.travel.current_location(), shore)
                self.assertIsNone(reopened.instances.context)
                self.assertEqual(reopened.active[2].store.state.wallets, balances)
                reopened.close()

    def test_original_east_sea_port_transport_and_return(self):
        from native_family import FAMILY_VISITOR_BUFF
        from native_sailing_access import HAIHE_PORT_MENU, HARBOR_NPCS, OUTBOUND
        from native_ship_refit import YARDS
        from native_world_npcs import npc_actor_id
        from npc_protocol import build_npc_function_response, build_npc_talk_response

        original = self.session.roles.roles[0]
        arrivals = ((10064, 122921, 41103), (10056, 137841, 84254), (10057, 138038, 98930))
        for index, (menu, (yard, transfer, minimum)) in enumerate(OUTBOUND.items()):
            with self.subTest(menu=menu):
                mid, instance, _, x, y, _ = YARDS[yard]
                harbor, hx, hy = arrivals[index]
                actor = original['actor_id'] + index
                role = dict(original, actor_id=actor, map_id=mid, map_x=x, map_y=y, level=minimum)
                save_roles(self.root / 'offline_roles.json', [role])
                session = self.fresh()
                self.login(session)
                self.select(session, role)
                store = session.active[2].store
                balances = store.state.wallets.copy()

                def send(mid, body, *, owner=actor):
                    return session.handle_request(mid, partner_request(mid, owner, body))

                def ready(mid):
                    return send(0xD47, struct.pack('>III', mid, 0, 0))

                def at_npc(mid, instance, x, y):
                    world = session.npcs
                    npc = npc_actor_id(mid, instance)
                    self.assertIn(npc, world.by_actor)
                    world.visible.add(npc)
                    world.position = (x, y, 0, 0)
                    world.height_details[str(instance)] = dict(physical_z=0, z_factor=2)
                    return npc

                def talk(npc):
                    return send(0xCDC, struct.pack('>Q', npc))

                def choose(npc, menu, *, owner=actor):
                    return send(0x151A, struct.pack('>QiI', npc, menu, 0), owner=owner)

                def scene(replies, npc, menu, destination):
                    self.assertIn(build_npc_function_response(npc, menu, error=0), replies)
                    row = decode_scene(next(reply for reply in replies if op(reply) == 0x3FD))
                    self.assertEqual((row['map_id'], row['x'], row['y'], row['instance']), (*destination, 0))

                ready(mid)
                npc = at_npc(mid, instance, x, y)
                saved = store.path.read_bytes()
                failed = [build_npc_function_response(npc, menu, error=-1)]
                self.assertEqual(choose(npc, menu), failed)  # Requires an active discussion at the correct NPC.
                with patch.dict(session.npcs.role, level=minimum-1):
                    self.assertIn(build_npc_talk_response(npc, [yard], npc_type=1), talk(npc))
                    self.assertEqual(choose(npc, menu), failed)
                if menu == HAIHE_PORT_MENU:
                    entry = session.active[0].entry_skills
                    state = entry.fresh_state(session.npcs.scene)
                    state['buffs'].setdefault(str(actor), {})[str(FAMILY_VISITOR_BUFF)] = {'until':entry.clock()+10}
                    with patch.object(entry, 'state', state):
                        self.assertIn(build_npc_talk_response(npc, [], npc_type=1), talk(npc))
                        self.assertEqual(choose(npc, menu), failed)
                self.assertIn(build_npc_talk_response(npc, [yard, menu], npc_type=1), talk(npc))
                self.assertEqual(choose(npc, menu, owner=actor+30), [])
                self.assertEqual(store.path.read_bytes(), saved)
                scene(choose(npc, menu), npc, menu, (harbor, hx, hy))
                self.assertEqual(store.state.travel['pending']['teleport_id'], transfer)
                self.assertEqual(choose(npc, menu), failed)  # Repeated while awaiting map-load acknowledgement.
                ready(harbor)
                self.assertIsNone(store.state.travel['pending'])
                self.assertIsNone(session.instances.context)
                session.close()

                session = self.fresh()
                self.login(session)
                self.select(session, role)
                store = session.active[2].store
                self.assertEqual(session.travel.current_location()['map_id'], harbor)
                ready(harbor)
                instance, tid, x, y, *_ = HARBOR_NPCS[harbor]
                captain = at_npc(harbor, instance, x, y)
                self.assertIn(build_npc_talk_response(captain, [tid*100+3, tid*100+4], npc_type=1), talk(captain))
                leaf, destination = ((3, (10010, 126214, 92564)) if index != 2 else (4, (10002, 300300, 230000)))
                scene(choose(captain, tid*100+leaf), captain, tid*100+leaf, destination)
                ready(destination[0])
                self.assertEqual(store.state.wallets, balances)
                self.assertEqual(store.state.travel['location']['map_id'], destination[0])
                self.assertIsNone(store.state.travel['pending'])
                session.close()

    def test_east_sea_chart_reveals_three_ports_and_advances_the_quest_chain(self):
        from copy import deepcopy
        import json
        import entity_protocol as entity
        import native_inventory_store
        import native_sailing_atlas as atlas
        import native_sailing_investment as investment
        import native_sailing_quests as sailing
        import quest_protocol as quest
        from native_purchase_store import PurchaseStore
        from native_world_npcs import npc_actor_id
        from npc_protocol import build_npc_function_response, build_npc_talk_response
        from static.mall.emulate_empty_actor import CPU, OUTPUT, STREAM
        from static.test_native_gifts import request as use_item
        from story_opening import PAID, SCHOOL_PATHS

        role = dict(self.session.roles.roles[0], level=90, map_id=10010, map_x=126500, map_y=76566)
        actor = role['actor_id']
        save_roles(self.root/'offline_roles.json', [role])
        session = self.fresh()
        self.login(session)
        self.select(session, role)
        store = session.active[2].store
        now = int(store.wall_clock())
        session.calendar.force_quick.clock = lambda: now

        def send(mid, body, *, owner=actor):
            return session.handle_request(mid, partner_request(mid, owner, body))

        def ready(mid):
            return send(0xD47, struct.pack('>III', mid, 0, 0))

        def stop(x, y, layer=0):
            return send(0xC, struct.pack('>iiiB', x, y, 0, layer))

        def talk(mid, instance, x, y):
            npc = npc_actor_id(mid, instance)
            self.assertIn(npc, session.npcs.by_actor)
            stop(x, y)
            session.npcs.visible.add(npc)
            session.npcs.height_details[str(instance)] = dict(physical_z=0, z_factor=2)
            send(0xCDC, struct.pack('>Q', npc))
            self.assertEqual(session.npcs.talking, npc)
            return npc

        def observe_talk(qid, npc, index, *, owner=actor):
            return send(quest.NPC_TALK_REQ, struct.pack('>IQi', qid, npc, index), owner=owner)

        def commit(qid, error=0):
            raw = struct.pack('>IBI', qid, 0, 0)
            packets = send(quest.COMMIT_REQ, raw)
            reply, = [p for p in packets if op(p) == quest.COMMIT_RSP]
            self.assertEqual(struct.unpack_from('>Ii', reply, 12), (qid, error))
            return packets

        def accept(qid, error=0):
            packets = send(quest.ACCEPT_REQ, struct.pack('>IB', qid, 0))
            reply, = [p for p in packets if op(p) == quest.ACCEPT_RSP]
            self.assertEqual(struct.unpack_from('>Ii', reply, 12), (qid, error))
            return packets

        # Story completion comes from the existing authoritative journal.
        ready(10010)
        self.assertEqual(store.state.sailing_quests, {})
        story = SCHOOL_PATHS[role['career']]
        unlocked = story.index(10) + 1
        draft = deepcopy(store.state)
        draft.story_opening = dict(quest=story[unlocked], since=now, bits=0,
            receipt=[f'{q:032x}.{q:064x}' for q in story[:unlocked] if q in PAID])
        store._commit(draft)
        with patch.dict(session.role, level=89):
            stop(125271, 76566)
            self.assertEqual(store.state.sailing_quests, {})
        stop(126272, 76566)
        self.assertEqual(store.state.sailing_quests, dict(quest=sailing.INVITATION, since=now, bits=0))
        stop(125271, 76566, layer=1)
        self.assertEqual(store.state.sailing_quests['bits'], 0)
        commit(sailing.INVITATION, -1)
        event = quest.build_events([(1, (sailing.INVITATION, 0, 1, None))])
        self.assertIn(event, stop(126271, 76566))
        wallet = store.state.wallets.get('native_money_11', 0)
        renown = store.state.wallets.get('native_force_1', 0)
        guild = store.state.wallets.get('native_force_2', 0)
        commit(sailing.INVITATION)
        commit(sailing.INVITATION, -1)
        self.assertEqual(store.state.wallets['native_money_11'], wallet+1500)

        guide = talk(10010, 14327, 124792, 76584)
        self.assertEqual(observe_talk(sailing.DEPARTURE, guide, 0, owner=actor+1), [])
        wrong = observe_talk(sailing.DEPARTURE, guide, 1)
        self.assertFalse(any(op(p) == quest.EVENT_NOTIFY for p in wrong))
        self.assertIn(quest.build_events([(1, (sailing.DEPARTURE, 0, 1, None))]),
                      observe_talk(sailing.DEPARTURE, guide, 0))
        commit(sailing.DEPARTURE, -1)
        officer = talk(10010, 14329, 126214, 92477)
        transfer = send(0x151A, struct.pack('>QiI', officer, 6008101, 0))
        self.assertIn(build_npc_function_response(officer, 6008101, error=0), transfer)
        commit(sailing.DEPARTURE, -1)
        ready(10064)
        session.poll_replies()
        self.assertEqual(store.state.sailing_quests['bits'], 3)
        commit(sailing.DEPARTURE)
        for index, (instance, x, y) in enumerate(((1090519091,123015,65477), (1090519092,125004,52647),
                                                  (1090519096,122309,41182))):
            npc = talk(10064, instance, x, y)
            observe_talk(sailing.OFFICIALS, npc, index)
            self.assertEqual(store.state.sailing_quests['bits'], (1 << (index + 1)) - 1)
        commit(sailing.OFFICIALS)
        observe_talk(sailing.PREPARATION, npc, 0)
        commit(sailing.PREPARATION, -1)
        now += 1
        session.poll_replies()
        self.assertEqual(store.state.sailing_quests['bits'], 3)

        before = store.path.read_bytes()
        with patch.object(native_inventory_store, 'atomic_replace', side_effect=OSError('isolated sailing write')):
            commit(sailing.PREPARATION, -1)
        self.assertEqual(store.path.read_bytes(), before)
        replies = commit(sailing.PREPARATION)
        money, = [p for p in replies if op(p) == 0x6CD]
        self.assertEqual(struct.unpack_from('>Q', money, 20+11*8), (wallet+24500,))
        self.assertEqual(store.state.wallets['native_force_1'], renown+2500)
        chart, = [item for item in store.state.items if item.template_id == 40103183]
        self.assertEqual((chart.count, chart.flags), (1, 1))
        original_cells = {x + y*64 for x0, y0 in ((14,56), (6,52), (6,44))
                          for x in (x0, x0+1) for y in (y0, y0+1)}

        def fog(packets, opcode, shown):
            packet, = [p for p in packets if op(p) == opcode]
            body = packet[12:]
            decoder = CPU(body)
            self.assertEqual(decoder.run(0x3AB28A0), (0, len(body)))
            self.assertEqual(decoder.read(OUTPUT+4, 4), 10052)
            self.assertEqual({i for i, value in enumerate(body[8:4104]) if value}, shown)
            self.assertEqual(body[4104:], bytes(16))
            return body

        fog(replies, 0x7533, set())
        before = store.path.read_bytes()
        legacy = self.root/'sailing_store241.mall.json'
        old = json.loads(before)
        old['version'] = sailing.SAVE_VERSION
        old.pop('achievements',None)
        old.pop('sailing_achievements')
        legacy.write_text(json.dumps(old), encoding='utf-8')
        legacy_bytes = legacy.read_bytes()
        migrated = PurchaseStore(legacy, actor, store.policies)
        self.assertEqual(migrated.state.sailing_quests, store.state.sailing_quests)
        self.assertIn(chart, migrated.state.items)
        self.assertEqual(legacy.read_bytes(), legacy_bytes)
        commit(sailing.PREPARATION, -1)
        commit(sailing.CHART, -1)
        raw = use_item(784, chart.position, actor)

        def read_chart(request, result, template=sailing.PORT_CHART):
            replies = session.handle_request(0x3E80, request)
            reply, = [p for p in replies if op(p) == 0x3E81]
            self.assertEqual(struct.unpack_from('>BiIi', reply, 12), (3, result, template, 0))
            return replies

        read_chart(use_item(783, chart.position, actor, batch=2), -120008)
        with patch.object(native_inventory_store, 'atomic_replace', side_effect=OSError('isolated chart write')):
            read_chart(raw, -120008)
        self.assertIn(chart, store.state.items)
        self.assertEqual(store.path.read_bytes(), before)
        revealed = read_chart(raw, 0)
        original_grid = fog(revealed, 0x7533, original_cells)
        self.assertIn(quest.build_events([(1, (sailing.CHART, 0, 1, None))]), revealed)
        self.assertNotIn(chart, store.state.items)
        before = store.path.read_bytes()
        duplicate = read_chart(raw, 0)
        self.assertFalse(any(op(p) == 0x3E84 for p in duplicate))
        self.assertEqual(store.path.read_bytes(), before)
        session.close()

        session = self.fresh()
        self.login(session)
        self.select(session, role)
        store = session.active[2].store
        self.assertEqual(session.travel.current_location()['map_id'], 10064)
        self.assertEqual(store.state.wallets['native_money_11'], wallet+24500)
        self.assertNotIn(chart, store.state.items)
        active, finished = sailing.snapshot_rows(store.state.sailing_quests, role['level'])
        self.assertEqual((active[0].quest_id, active[0].counters[0], finished),
                         (sailing.CHART, 1, sailing.CHAIN[:4]))
        self.assertEqual(fog(ready(10064), 0x7532, original_cells), original_grid)
        commit(sailing.CHART)
        commit(sailing.VOYAGE, -1)

        def transport(mid, instance, x, y, menu, destination):
            npc = talk(mid, instance, x, y)
            outputs = send(0x151A, struct.pack('>QiI', npc, menu, 0))
            self.assertIn(build_npc_function_response(npc, menu, error=0), outputs)
            self.assertEqual(decode_scene(next(p for p in outputs if op(p) == 0x3FD))['map_id'], destination)
            self.assertEqual(fog(ready(destination), 0x7532, original_cells), original_grid)

        transport(10064, 1090519096, 122309, 41182, 6000403, 10010)
        outbound = send(0x4E25, struct.pack('>ii', 163, 0))
        self.assertEqual(decode_scene(next(p for p in outbound if op(p) == 0x3FD))['map_id'], 10021)
        ready(10021)
        transport(10021, 77, 61011, 163840, 6008201, 10056)
        session.poll_replies()
        self.assertEqual(store.state.sailing_quests['bits'], 1)
        commit(sailing.VOYAGE)
        captain = talk(10056, 1107296297, 138020, 85264)
        observe_talk(sailing.CAPTAIN, captain, 0)
        commit(sailing.CAPTAIN)
        for index, (ins, x, y) in enumerate(((1107296305,126838,79102), (1107296304,124419,83793))):
            observe_talk(sailing.REFERRAL, talk(10056, ins, x, y), index)
        commit(sailing.REFERRAL)
        observe_talk(sailing.MERCHANT, talk(10056,1107296302,131432,77317), 0)
        commit(sailing.MERCHANT)
        transport(10056, 1107296297, 138020, 85264, 6000904, 10002)
        transport(10002, 5719, 300500, 230050, 6008301, 10057)
        observe_talk(sailing.SCHOLAR, talk(10057,1124073504,105212,92714), 0)
        commit(sailing.SCHOLAR)
        self.assertEqual(store.state.sailing_quests['quest'], sailing.ATLAS)
        self.assertEqual(store.state.wallets['native_money_11'], wallet+40750)
        self.assertEqual(store.state.wallets['native_force_1'], renown+2900)
        self.assertEqual(store.state.wallets['native_force_2'], guild+250)
        regional = store.state.wallets.get('native_force_3', 0)
        session.calendar.force_quick.clock = lambda: now
        previous_path = self.root/'sailing_store242.mall.json'
        previous = json.loads(store.path.read_bytes())
        previous['version'] = sailing.CHART_SAVE_VERSION
        previous.pop('achievements',None)
        previous.pop('sailing_achievements')
        previous_bytes = json.dumps(previous).encode('utf8')
        previous_path.write_bytes(previous_bytes)
        self.assertEqual(PurchaseStore(previous_path, actor, store.policies).state.sailing_quests,
                         store.state.sailing_quests)
        self.assertEqual(previous_path.read_bytes(), previous_bytes)

        def original_decoder(packet):
            body = packet[12:]
            decoder = CPU(body)
            decoder.reg.update(rdx=op(packet), r8=STREAM)
            self.assertEqual(decoder.run(0x3CA55F0), (0, len(body)))
            return body

        def check_atlas(points, ids):
            packet, = send(atlas.QUERY, b'\x00')
            body = original_decoder(packet)
            self.assertEqual(struct.unpack_from('>ii', body), (points, 128))
            self.assertEqual(tuple(byte*8+bit for byte, mask in enumerate(body[8:])
                                   for bit in range(8) if mask & (1 << bit)), ids)
            from achievement_catalog import catalog
            from achievement_progress import Conditions
            conditions = Conditions(store.state,session.role)
            self.assertEqual([conditions.value(catalog()['requirements'][str(rid)])
                              for rid in (10095,10096,10097,10098,10099)],
                             [int(19 in ids),0,len({22,23} & set(ids)),len({20,21} & set(ids)),0])

        self.assertEqual(send(atlas.QUERY, b'\x00', owner=actor+1), [])
        self.assertEqual(send(atlas.QUERY, b'\x01'), [])
        check_atlas(0, ())

        def gather(qid, instance_id, event_qid, check_interrupt=False):
            nonlocal now
            side = qid in atlas.quanzhou()['quests']
            data = atlas.quanzhou() if side else atlas.source()
            spec = data['quests'][qid]['entity']
            _, x, y, z, _ = next(point for point in spec['points'] if point[0] == instance_id)
            stop(x, y)
            sample = dict(position=(x, y, z, 0), physical_position=(x, y, z))
            with patch.object(session.npcs, '_refresh_native_position', return_value=sample):
                spawned = session.poll_replies()
                collector = session.calendar.force_quick.sailing.collectors[qid]
                obj, = [obj for obj in collector.points.values() if obj.instance == instance_id]
                self.assertEqual(len(collector.points), len(spec['points']))
                self.assertEqual((obj.template, obj.x, obj.y, obj.z, obj.layer),
                                 (spec['template'], x, y, z, 0))
                self.assertIn(entity.build_enter(obj), spawned)
                raw = struct.pack('>iQQ', 1, obj.actor, actor)
                start = entity.build_collect_phase(spec['skill'], actor, obj.actor, 2, 3000)
                cancel = entity.build_collect_phase(spec['skill'], actor, obj.actor, 0x200)
                self.assertEqual(send(entity.ACTIVATE_REQ, raw), [start])
                now += 2
                event = quest.build_events([(1, (event_qid, 0, 1, None))])
                self.assertNotIn(event, session.poll_replies())
                if check_interrupt:
                    self.assertEqual(send(0x17C, b'\x00'), [cancel])
                    now += 1
                    self.assertNotIn(event, session.poll_replies())
                    self.assertEqual(store.state.sailing_quests['bits'], 0)
                    self.assertEqual(send(entity.ACTIVATE_REQ, raw), [start])
                    sample['physical_position'] = (x + spec['distance'] + 1, y, z)
                    self.assertIn(cancel, session.poll_replies())
                    self.assertEqual(send(entity.ACTIVATE_REQ, raw),
                                     [entity.build_activate_notify(obj.actor, actor, -1)])
                    sample['physical_position'] = (x, y, z)
                    self.assertEqual(send(entity.ACTIVATE_REQ, raw), [start])
                    now += 3
                    before = store.path.read_bytes()
                    with patch.object(native_inventory_store, 'atomic_replace',
                                      side_effect=OSError('isolated atlas collection write')):
                        self.assertIn(cancel, session.poll_replies())
                    self.assertEqual(store.path.read_bytes(), before)
                    self.assertEqual(store.state.sailing_quests['bits'], 0)
                    self.assertEqual(send(entity.ACTIVATE_REQ, raw), [start])
                now += 3
                finished = session.poll_replies()
                self.assertIn(event, finished)
                self.assertIn(entity.build_activate_notify(obj.actor, actor, 0), finished)
                self.assertIn(entity.build_leave(obj.actor), finished)
                progress = store.state.sailing_discoveries[str(qid)] if side else store.state.sailing_quests
                self.assertEqual(progress['bits'], 1)
                self.assertEqual(send(entity.ACTIVATE_REQ, raw),
                                 [entity.build_activate_notify(obj.actor, actor, -1)])

        def unlock(qid, points, collect_id, expected_money):
            before = store.path.read_bytes()
            with patch.object(native_inventory_store, 'atomic_replace',
                              side_effect=OSError('isolated atlas unlock write')):
                self.assertFalse(any(op(p) == atlas.UNLOCK for p in commit(qid, -1)))
            self.assertEqual(store.path.read_bytes(), before)
            packets = commit(qid)
            notice, = [p for p in packets if op(p) == atlas.UNLOCK]
            self.assertEqual(original_decoder(notice), struct.pack('>ii', points, collect_id))
            money, = [p for p in packets if op(p) == 0x6CD]
            self.assertEqual(struct.unpack_from('>Q', money, 20+11*8), (wallet+expected_money,))
            self.assertEqual(store.state.wallets['native_force_3'], regional + points//80*95)
            commit(qid, -1)

        commit(sailing.ATLAS, -1)
        gather(sailing.ATLAS, 1124113525, sailing.ATLAS, check_interrupt=True)
        check_atlas(0, ())
        unlock(sailing.ATLAS, 80, 23, 43500)
        check_atlas(80, (23,))

        for qid, child_ids, instance_id, npc_spot, collect_id, total in (
                (sailing.TEA, (30381, 30382), 1124113529, (1124073507, 118104, 84650), 24, 46250),
                (sailing.PORCELAIN, (30391, 30392), 1124113527, (1124073506, 129768, 91790), 25, 49625)):
            active, finished = sailing.snapshot_rows(store.state.sailing_quests, role['level'])
            self.assertEqual(tuple(row.quest_id for row in active), (qid, child_ids[0]))
            self.assertEqual(active[1].group_id, 901718)
            early = observe_talk(child_ids[1], talk(10057, *npc_spot), 1)
            self.assertFalse(any(op(p) == quest.EVENT_NOTIFY for p in early))
            commit(child_ids[0], -1)
            gather(qid, instance_id, child_ids[0])
            commit(qid, -1)
            self.assertIn(quest.build_result(quest.ACCEPT_RSP, child_ids[1], 0), commit(child_ids[0]))
            active, finished = sailing.snapshot_rows(store.state.sailing_quests, role['level'])
            self.assertEqual(tuple(row.quest_id for row in active), (qid, child_ids[1]))
            self.assertEqual(active[0].counters[:2], (1, 0))
            self.assertIn(child_ids[0], finished)
            npc = talk(10057, *npc_spot)
            self.assertIn(quest.build_events([(1, (child_ids[1], 0, 1, None))]),
                          observe_talk(child_ids[1], npc, 1))
            commit(qid, -1)
            commit(child_ids[1])
            unlock(qid, (collect_id-22)*80, collect_id, total)
        self.assertEqual(store.state.wallets['native_force_2'], guild+550)
        check_atlas(240, (23, 24, 25))
        self.assertEqual(atlas.rank(store.state.sailing_achievements), (2, 130))
        commit(sailing.RANK, -1)
        early, = send(0x1D6D, struct.pack('>I', 19101))
        self.assertLess(struct.unpack_from('>i', early, 16)[0], 0)
        legacy_data = json.loads(store.path.read_bytes())
        legacy_data['version'] = sailing.ATLAS_SAVE_VERSION
        legacy_data.pop('achievements',None)
        legacy_data.pop('sailing_achievements')
        legacy_path = store.path
        session.close()
        legacy_path.write_bytes(json.dumps(legacy_data).encode('utf-8'))

        session = self.fresh()
        self.login(session)
        self.select(session, role)
        ready(10057)
        store = session.active[2].store
        self.assertEqual(store.state.sailing_quests['quest'], sailing.RANK)
        self.assertEqual(store.state.wallets['native_money_11'], wallet+49625)
        self.assertEqual(atlas.rank(store.state.sailing_achievements), (2, 130))
        check_atlas(240, (23, 24, 25))
        accepted, finished = sailing.snapshot_rows(store.state.sailing_quests, role['level'])
        self.assertEqual([row.quest_id for row in accepted], [sailing.RANK])
        self.assertEqual(set(finished), set(sailing.CHAIN[:sailing.CHAIN.index(sailing.RANK)]) | {30381, 30382, 30391, 30392})
        session.calendar.force_quick.clock = lambda: now

        accept(43771, -1)
        accept(43772, -1)
        accept(43770)
        accept(43773)
        cancelled = send(quest.CANCEL_REQ, struct.pack('>I', 43773))
        self.assertIn(quest.build_result(quest.CANCEL_RSP, 43773, 0, journal=((30, (43773,)),)), cancelled)
        self.assertNotIn('43773', store.state.sailing_discoveries)
        accept(43773)
        self.assertEqual(store.state.sailing_discoveries['43773']['bits'], 0)
        commit(43773, -1)
        for qid, x, y, radius, points, ids in (
                (43770,137737,99140,2000,310,(19,23,24,25)),
                (43771,99390,85666,700,380,(19,20,23,24,25)),
                (43772,98551,100458,1000,450,(19,20,21,23,24,25))):
            if qid != 43770:
                accept(qid)
            journal, _ = sailing.discovery_rows(store.state.sailing_discoveries, role['level'])
            self.assertIn(qid, [row.quest_id for row in journal])
            stop(x+radius+1, y)
            self.assertEqual(store.state.sailing_discoveries[str(qid)]['bits'], 0)
            stop(x, y, layer=1)
            self.assertEqual(store.state.sailing_discoveries[str(qid)]['bits'], 0)
            self.assertIn(quest.build_events([(1,(qid,0,1,None))]), stop(x+radius, y))
            committed = commit(qid)
            notice, = [p for p in committed if op(p) == atlas.UNLOCK]
            self.assertEqual(original_decoder(notice), struct.pack('>ii', points, ids[qid-43770]))
            commit(qid, -1)
            check_atlas(points, ids)
            self.assertEqual(atlas.rank(store.state.sailing_achievements), (2, 130))

        orchid = atlas.quanzhou()['quests'][43773]['entity']
        _, x, y, z, _ = next(p for p in orchid['points'] if p[0] == 1124113474)
        stop(x,y)
        sample = dict(position=(x,y,z,0),physical_position=(x,y,z))
        with patch.object(session.npcs, '_refresh_native_position', return_value=sample):
            session.poll_replies()
            gatherer = session.calendar.force_quick.sailing.collectors[43773]
            target, = [o for o in gatherer.points.values() if o.instance == 1124113474]
            self.assertIn(entity.build_collect_phase(orchid['skill'],actor,target.actor,2,3000),
                          send(entity.ACTIVATE_REQ,struct.pack('>iQQ',1,target.actor,actor)))
            cancelled = send(quest.CANCEL_REQ, struct.pack('>I',43773))
            self.assertIn(entity.build_collect_phase(orchid['skill'],actor,target.actor,0x200), cancelled)
            accept(43773)
            now += 3
            session.poll_replies()
            self.assertEqual(store.state.sailing_discoveries['43773']['bits'],0)
            send(quest.CANCEL_REQ, struct.pack('>I',43773))
        accept(43773)
        gather(43773, 1124113474, 43773)
        before = store.path.read_bytes()
        with patch.object(native_inventory_store, 'atomic_replace', side_effect=OSError('isolated rank write')):
            failed = commit(43773, -1)
        self.assertFalse(any(op(p) in (atlas.UNLOCK, 0x1D6E) for p in failed))
        self.assertEqual(store.path.read_bytes(), before)
        commit(sailing.RANK, -1)
        outputs = commit(43773)
        reward, = [p for p in outputs if op(p) == 0x1D6E]
        body = reward[12:]
        decoder = CPU(body)
        self.assertEqual(decoder.run(0x3BF6170),(0,len(body)))
        self.assertEqual(struct.unpack_from('>Ii', body), (19101, 0))
        self.assertEqual(struct.unpack_from('>i', body,20), (4,))
        self.assertEqual(struct.unpack_from('>iii', body,len(body)-12), (3, 0, 220))
        self.assertIn(quest.build_events([(1,(sailing.RANK,0,1,None))]), outputs)
        self.assertEqual(atlas.rank(store.state.sailing_achievements), (3, 220))
        check_atlas(530, (19,20,21,22,23,24,25))
        self.assertEqual(store.state.wallets['native_money_11'], wallet+54125)
        self.assertEqual(store.state.wallets['native_force_3'], regional+635)
        before = store.path.read_bytes()
        commit(43773, -1)
        self.assertEqual([p for p in send(0x1D6D, struct.pack('>I',19101)) if op(p)==0x1D6E], [reward])
        batch, = [p for p in send(0x1D77,struct.pack('>iII',2,19101,14032)) if op(p)==0x1D78]
        decoder = CPU(batch[12:])
        self.assertEqual(decoder.run(0x3BF68B0),(0,len(batch)-12))
        self.assertEqual(struct.unpack_from('>ii', batch,12),(2,19101))
        self.assertEqual(struct.unpack_from('>iii', batch,len(batch)-12),(3,0,220))
        self.assertEqual(store.path.read_bytes(), before)
        session.close()

        session = self.fresh()
        self.login(session)
        self.select(session, role)
        store = session.active[2].store
        loaded = ready(10057)
        session.calendar.force_quick.clock = lambda: now
        packet, = [p for p in loaded if op(p) == 0x1D6B]
        decoder = CPU(packet[12:])
        self.assertEqual(decoder.run(0x3BF5B70),(0,len(packet)-12))
        self.assertEqual(decoder.read(OUTPUT+0xdacc,4),4)
        self.assertEqual(decoder.read(OUTPUT+0xdad0+3*12,4),3)
        self.assertEqual(decoder.read(OUTPUT+0xdad0+3*12+8,4),220)
        self.assertEqual(store.state.sailing_quests['bits'],1)
        check_atlas(530, (19,20,21,22,23,24,25))
        commit(sailing.RANK)
        before = store.path.read_bytes()
        rejected = send(investment.INVEST, struct.pack('>ii',2,3000))
        self.assertIn(investment.build_result(2,0,error=-120008), rejected)
        self.assertEqual(store.path.read_bytes(),before)
        transport(10057,1124073500,137772,99859,6001503,10010)
        self.assertEqual(store.state.sailing_quests['quest'], sailing.TRADE)
        cooldown = store.state.travel['map_teleport_cooldown']
        with patch.object(store, 'wall_clock', return_value=cooldown['until_ms']/1000+1):
            outbound = send(0x4E25, struct.pack('>ii', 163, 0))
            self.assertEqual(decode_scene(next(p for p in outbound if op(p) == 0x3FD))['map_id'], 10021)
            ready(10021)
        transport(10021,77,61011,163840,6008201,10056)
        for qid in (sailing.TRADE, sailing.TRADE_ROUTE, sailing.TRADE_PREPARATION):
            commit(qid, -1)
            merchant = talk(10056,1107296302,131432,77317)
            self.assertIn(quest.build_events([(1,(qid,0,1,None))]), observe_talk(qid,merchant,0))
            commit(qid)
        self.assertEqual(store.state.sailing_quests['quest'], sailing.INVESTMENT)
        commit(sailing.INVESTMENT, -1)
        self.assertEqual(atlas.rank(store.state.sailing_achievements), (3,260))
        self.assertTrue({14033,14034,14035,14036} <= store.state.sailing_achievements.keys())
        self.assertEqual(store.state.wallets['native_money_11'], wallet+61625)
        self.assertEqual(store.state.wallets['native_force_2'], guild+950)
        legacy = self.root/'sailing_store244.mall.json'
        old = json.loads(store.path.read_bytes())
        old['version'] = sailing.QUANZHOU_SAVE_VERSION
        old.pop('achievements',None)
        legacy.write_text(json.dumps(old),encoding='utf-8')
        self.assertEqual(PurchaseStore(legacy,actor,store.policies).state.sailing_investment,{})

        def original_investment_decoder(packet):
            native = CPU(packet[12:])
            native.reg.update(rdx=op(packet),r8=STREAM)
            self.assertEqual(native.run(0x3CA2EE0),(0,len(packet)-12))
            return native

        def check_port(amount):
            reply, = send(investment.INFO,struct.pack('>i',2))
            native = original_investment_decoder(reply)
            self.assertEqual([native.read(OUTPUT+i,n) for i,n in ((0,4),(4,4),(8,1),(13,8),(21,8))],
                             [0,2,1,amount,amount])

        def deposit(charge, amount, error=0):
            packets = send(investment.INVEST,struct.pack('>ii',2,charge))
            reply, = [p for p in packets if op(p)==investment.INVEST_REPLY]
            original_investment_decoder(reply)
            self.assertEqual(struct.unpack_from('>iiQQ',reply,12),(2,error,amount,amount))
            from achievement_catalog import catalog
            from achievement_progress import Conditions
            conditions = Conditions(store.state,role)
            self.assertEqual(conditions.value(catalog()['requirements']['10086']),amount)
            self.assertEqual(conditions.value(catalog()['requirements']['10087']),int(amount >= 5000))
            return packets

        check_port(0)
        board = talk(10056,1107296304,124419,83793)
        self.assertIn(build_npc_talk_response(board,(6000600,),npc_type=1),send(0xCDC,struct.pack('>Q',board)))
        before = store.path.read_bytes()
        self.assertEqual(send(investment.INVEST,struct.pack('>ii',2,3000),owner=actor+1),[])
        self.assertEqual(send(investment.INVEST,struct.pack('>i',2)),[])
        deposit(-10,0,-120008)
        deposit(2**31-1,0,-120008)
        self.assertEqual(store.path.read_bytes(),before)
        deposit(1200,1200)
        self.assertEqual(store.state.sailing_quests['bits'],0)
        commit(sailing.INVESTMENT,-1)
        check_port(1200)
        before = store.path.read_bytes()
        goal_packet = quest.build_events([(1,(sailing.INVESTMENT,0,1,None))])
        with patch.object(native_inventory_store,'atomic_replace',side_effect=OSError('isolated investment write')):
            self.assertNotIn(goal_packet,deposit(1800,1200,-120008))
        self.assertEqual(store.path.read_bytes(),before)
        outputs = deposit(1800,3000)
        self.assertIn(goal_packet,outputs)
        money, = [p for p in outputs if op(p)==0x6CD]
        self.assertEqual(struct.unpack_from('>Q',money,20+11*8),(wallet+58625,))
        before = store.path.read_bytes()
        self.assertNotIn(goal_packet,deposit(1800,3000))
        self.assertEqual(store.path.read_bytes(),before)
        commit(sailing.INVESTMENT,-1)
        session.close()

        session = self.fresh()
        self.login(session)
        self.select(session,role)
        store = session.active[2].store
        ready(10056)
        check_port(3000)
        self.assertEqual(store.state.sailing_quests['bits'],1)
        detail, = [p for p in send(0xBE6,struct.pack('>iiQi',3,1,actor,1)) if op(p)==0xBE7]
        original_detail = CPU(detail[12:])
        self.assertEqual(original_detail.run(0x3ACDEE0),(0,len(detail)-12))
        data_call, = [entry for entry in original_detail.calls if entry[1]=='0x3aa12f0']
        output = int(data_call[2],16)
        self.assertEqual([original_detail.read(output+i,n) for i,n in ((0,8),(16,4),(20,4),(24,8))],
                         [3000,1,2,3000])
        merchant = talk(10056,1107296302,131432,77317)
        observe_talk(sailing.INVESTMENT,merchant,1)
        commit(sailing.INVESTMENT)
        captain = talk(10056,1107296297,138020,85264)
        observe_talk(sailing.PROVISIONS,captain,0)
        self.assertIn(quest.build_result(quest.ACCEPT_RSP,30461,0),commit(sailing.PROVISIONS))
        self.assertEqual(atlas.rank(store.state.sailing_achievements),(3,280))
        self.assertEqual(store.state.wallets['native_money_11'],wallet+62375)
        second, = [i for i in store.state.items if i.template_id==sailing.SALT_CHART]
        self.assertEqual((second.count,second.flags),(1,1))
        chart_event = quest.build_events([(1,(30461,0,1,None))])
        raw = use_item(807,second.position,actor)
        read_chart(use_item(806,second.position,actor,batch=2),-120008,sailing.SALT_CHART)
        before = store.path.read_bytes()
        with patch.object(native_inventory_store,'atomic_replace',side_effect=OSError('isolated salt chart write')):
            self.assertNotIn(chart_event,read_chart(raw,-120008,sailing.SALT_CHART))
        self.assertEqual(store.path.read_bytes(),before)
        packets = read_chart(raw,0,sailing.SALT_CHART)
        self.assertIn(chart_event,packets)
        salt_cells = {12+38*64,13+38*64,12+39*64,13+39*64}
        fog(packets,0x7533,original_cells | salt_cells)
        self.assertNotIn(second,store.state.items)
        self.assertNotIn(chart_event,read_chart(raw,0,sailing.SALT_CHART))
        self.assertIn(quest.build_result(quest.ACCEPT_RSP,30462,0),commit(30461))
        commit(30462,-1)
        commit(sailing.SALT_VOYAGE,-1)
        session.close()

        session = self.fresh()
        self.login(session)
        self.select(session,role)
        store = session.active[2].store
        fog(ready(10056),0x7532,original_cells | salt_cells)
        check_port(3000)
        self.assertEqual(store.state.sailing_quests['bits'],5)
        self.assertEqual(store.state.wallets['native_money_11'],wallet+62375)
        session.close()

    def test_shipyard_registers_original_hulls_once_and_reloads_owned_records(self):
        from copy import deepcopy
        import native_inventory_store
        from native_purchase_store import Offer
        from native_ship_owner import QUERY, QUERY_RSP, REGISTER, REGISTER_RSP, SYNC
        from native_world_npcs import npc_actor_id
        from static.mall.emulate_empty_actor import CPU, OUTPUT

        actor_npc = npc_actor_id(10010, 14329)
        x, y = 126214, 92477
        role = dict(self.session.roles.roles[0], map_id=10010, map_x=x, map_y=y)
        actor = role['actor_id']
        save_roles(self.root / 'offline_roles.json', [role])
        session = self.fresh()
        self.login(session)
        self.select(session, role)
        mall = session.active[2]
        store = mall.store
        draft = deepcopy(store.state)
        for tid, count in ((9000107, 2), (9000110, 1), (9000101, 1)):
            store._deliver(draft, Offer(f'ship.fixture.{tid}', tid, count, 'points', 0), 1)
        store._commit(draft)
        mall._restore()

        def send(mid, body, *, owner=actor):
            return session.handle_request(mid, partner_request(mid, owner, body))

        def enter():
            send(0xD47, struct.pack('>III', 10010, 0, 0))
            world = session.npcs
            world.visible.add(actor_npc)
            world.position = (x, y, 0, 0)
            world.height_details['14329'] = dict(physical_z=0, z_factor=2)
            send(0xCDC, struct.pack('>Q', actor_npc))
            send(0x151A, struct.pack('>QiI', actor_npc, 6008100, 0))
            return send(0xD47, struct.pack('>III', 500001, 0, 0))

        def hull_request(tid, name):
            item = next(i for i in session.active[2].store.state.items if i.template_id == tid)
            name = name.encode('utf-8') + bytes(1)
            return struct.pack('>II', item.position, len(name)) + name

        def registration(wire):
            replies = send(REGISTER, wire)
            result = next(reply for reply in replies if op(reply) == REGISTER_RSP)
            self.assertEqual(CPU(result[12:]).run(0x39654F0), (0, 16))
            return struct.unpack_from('>iQI', result, 12)

        wire = hull_request(9000107, '远帆')
        self.assertEqual(CPU(wire).run(0x3C26440), (0, len(wire)))
        initially = store.path.read_bytes()
        self.assertEqual(registration(wire), (-1, 0, 0))
        self.assertEqual(store.path.read_bytes(), initially)
        empty_dock = next(reply for reply in enter() if op(reply) == SYNC)
        self.assertEqual(CPU(empty_dock[12:]).run(0x3C270C0), (0,len(empty_dock)-12))
        self.assertEqual(struct.unpack_from('>i', empty_dock, 12), (0,))
        self.assertEqual(send(REGISTER, wire, owner=actor+1), [])
        self.assertEqual(send(REGISTER, wire[:-1]), [])
        saved = store.path.read_bytes()
        real_replace = native_inventory_store.atomic_replace

        def cancel_ship(src, dst):
            if Path(dst) == store.path:
                raise OSError('ship registration write interrupted')
            return real_replace(src, dst)

        with patch.object(native_inventory_store, 'atomic_replace', side_effect=cancel_ship):
            self.assertEqual(registration(wire), (-1, 0, 0))
        self.assertEqual(store.path.read_bytes(), saved)
        self.assertEqual(store.state.ships, {})
        first = registration(wire)
        self.assertEqual((first[0], first[2]), (0, 6))
        self.assertNotEqual(first[1], 0)
        self.assertEqual(sum(item.count for item in store.state.items if item.template_id == 9000107), 1)
        saved = store.path.read_bytes()
        self.assertEqual(registration(wire), first)
        self.assertEqual(registration(hull_request(9000110, '远帆')), (-1, 0, 0))
        self.assertEqual(store.path.read_bytes(), saved)
        self.assertEqual(registration(hull_request(9000110, '疾浪'))[::2], (0, 11))
        self.assertEqual(registration(hull_request(9000107, '青槐'))[::2], (0, 6))
        self.assertEqual(registration(hull_request(9000101, '秋汐')), (-1, 0, 0))
        self.assertEqual(len(store.state.ships), 3)
        self.assertIn(9000101, {item.template_id for item in store.state.items})

        query = struct.pack('>Q', first[1])
        original = next(reply for reply in send(QUERY, query) if op(reply) == QUERY_RSP)
        cpu = CPU(original[12:])
        self.assertEqual(cpu.run(0x3C26EF0), (0, len(original)-12))
        self.assertEqual((cpu.read(OUTPUT+4,8), cpu.read(OUTPUT+12,4)), (first[1],6))
        self.assertEqual(cpu.read(OUTPUT+0x4C,4), 21)
        self.assertTrue(any(cpu.read(OUTPUT+0x50+21*i,4)==12 and cpu.read(OUTPUT+0x55+21*i,4)==4
                            for i in range(21)))
        foreign = send(QUERY, struct.pack('>Q', first[1]^1))[0]
        self.assertEqual(CPU(foreign[12:]).run(0x3C26EF0), (0,len(foreign)-12))
        self.assertEqual(struct.unpack_from('>i', foreign, 12), (-1,))
        session.close()

        session = self.fresh()
        self.login(session)
        self.select(session, role)
        self.assertEqual(send(QUERY, query), [original])
        dock = next(reply for reply in enter() if op(reply) == SYNC)
        self.assertEqual(CPU(dock[12:]).run(0x3C270C0), (0,len(dock)-12))
        self.assertEqual(struct.unpack_from('>i', dock, 12), (3,))
        self.assertEqual(len(session.active[2].store.state.ships), 3)
        session.close()

    def test_original_ship_parts_enter_warehouse_and_restore_on_relogin(self):
        from copy import deepcopy
        import native_inventory_store
        from native_items import build_update, item_wire
        from native_purchase_store import Offer, PurchaseError
        from native_ship_parts import CAPACITY, CONTAINER, EXTENSION, parts, REJECTED, ShipPartItem
        from static.mall.emulate_empty_actor import CPU, OUTPUT
        from static.test_native_gifts import request as use_request

        role = self.session.roles.roles[0]
        actor = role['actor_id']
        self.select(self.session, role)
        mall = self.session.active[2]
        store = mall.store
        draft = deepcopy(store.state)
        self.assertEqual(len(parts()), 28)
        self.assertNotIn(9100406, parts())  # Original item marked 未开放.
        parts_to_store = tuple(parts())
        for index, tid in enumerate(parts_to_store):
            store._deliver(draft, Offer(f'ship.part.fixture.{tid}', tid, 1, 'points', 0, index % 2), 1)
        store._commit(draft)
        mall._restore()
        sources = {i.template_id: i for i in store.state.items if i.template_id in parts_to_store}

        def use(wire):
            replies = self.session.handle_request(0x3E80, wire)
            return replies, struct.unpack_from('>BiIi', replies[-1], 12)

        first = sources[parts_to_store[0]]
        wire = use_request(slot=first.position, actor=actor)
        saved = store.path.read_bytes()
        self.assertEqual(use(use_request(slot=first.position, actor=actor, batch=2))[1],
                         (3, REJECTED, first.template_id, 0))
        self.assertEqual(store.path.read_bytes(), saved)
        original_replace = native_inventory_store.atomic_replace

        def fail_replace(src, dst):
            if Path(dst) == store.path:
                raise OSError('ship-part entry write interrupted')
            return original_replace(src, dst)

        with patch.object(native_inventory_store, 'atomic_replace', side_effect=fail_replace):
            self.assertEqual(use(wire)[1], (3, REJECTED, first.template_id, 0))
        self.assertEqual(store.path.read_bytes(), saved)
        self.assertEqual(store.state.ship_parts, [])

        for index, tid in enumerate(parts_to_store):
            source = sources[tid]
            with self.subTest(tid=tid):
                replies, result = use(use_request(tick=index+1, slot=source.position, actor=actor))
                self.assertEqual(result, (3, 0, tid, 0))
                stored = store.state.ship_parts[-1]
                self.assertEqual(stored, ShipPartItem(tid, source.guid, 1, index, CONTAINER,
                    source.flags, EXTENSION, ship_part={'ship': 0, 'dyes': []}))
                self.assertEqual(replies[0], build_update([stored], clear=[(2, source.position)]))
                self.assertEqual(CPU(replies[0][12:]).run(0x3B0C570), (0, len(replies[0])-12))
                cpu = CPU(item_wire(stored)[63:])
                self.assertEqual(cpu.run(0x3929D60), (0, 12))
                self.assertEqual((cpu.read(OUTPUT, 8), cpu.read(OUTPUT+8, 4)), (0, 0))
                self.assertNotIn(source, store.state.items)
                self.assertIn(source.guid, store.inventory_guids(store.state))

        # An exact request retry cannot move the newly delivered item in the old bag slot.
        draft = deepcopy(store.state)
        store._deliver(draft, Offer('ship.part.reused', first.template_id, 1, 'points', 0), 1)
        store._commit(draft)
        mall._restore()
        self.assertEqual(mall.items.bag.items[(2, first.position)].template_id, first.template_id)
        saved = store.path.read_bytes()
        self.assertEqual(use(wire)[1], (3, 0, first.template_id, 0))
        self.assertEqual(store.path.read_bytes(), saved)
        transfer = partner_request(0x3E80, actor, struct.pack('>BBHBHHi', 1, CONTAINER, 0, 2,
                                                               first.position, 1, 17))
        self.assertEqual(use(transfer)[1], (1, REJECTED, 0, 17))
        self.assertEqual(store.path.read_bytes(), saved)

        collision = deepcopy(store.state)
        collision.ship_parts.append(replace(collision.ship_parts[0], position=17))
        with self.assertRaisesRegex(PurchaseError, '编号重复'):
            store._commit(collision)

        before = list(store.state.ship_parts)
        self.session.close()
        self.session = self.fresh()
        self.login(self.session)
        self.select(self.session, role)
        store = self.session.active[2].store
        ready = partner_request(0xD47, actor, struct.pack('>III', role['map_id'], 0, 0))
        self.assertEqual(store.state.ship_parts, before)
        self.assertIn(build_update(before), self.session.handle_request(0xD47, ready))
        self.assertEqual(store.state.wallets, draft.wallets)

        full = deepcopy(store.state)
        full.ship_parts = [replace(before[0], position=i, guid=store.allocate_guid(full, set()))
                           for i in range(CAPACITY)]
        store._commit(full)
        saved = store.path.read_bytes()
        self.assertEqual(use(use_request(tick=100, slot=first.position, actor=actor))[1],
                         (3, REJECTED, first.template_id, 0))
        self.assertEqual(store.path.read_bytes(), saved)
        self.session.close()

    def test_original_ship_refit_charges_paint_once_and_restores_appearance(self):
        from copy import deepcopy
        import native_inventory_store
        from native_items import item_wire
        from native_mall_catalog import SHIP_SAIL_PAINT
        from native_purchase_store import Offer, PurchaseError
        from native_ship_owner import QUERY, QUERY_RSP, REGISTER, REGISTER_RSP, hull_items
        from native_ship_parts import CAPACITY, SAIL_SLOT
        from native_ship_refit import REFIT_REQ, REFIT_RSP
        from native_world_npcs import npc_actor_id
        from static.mall.emulate_empty_actor import CPU, OUTPUT
        from static.test_native_gifts import request as use_request
        from static.test_native_mall import request as buy_request

        x, y = 126214, 92477
        role = dict(self.session.roles.roles[0], level=160, map_id=10010, map_x=x, map_y=y)
        save_roles(self.root / 'offline_roles.json', [role])
        actor, harbor = role['actor_id'], npc_actor_id(10010, 14329)
        session = self.fresh()
        self.login(session)
        self.select(session, role)
        mall = session.active[2]
        store = mall.store
        store.wall_clock = lambda: 1795120000

        def send(mid, body):
            return session.handle_request(mid, partner_request(mid, actor, body))

        def enter():
            send(0xD47, struct.pack('>III', 10010, 0, 0))
            session.npcs.visible.add(harbor)
            session.npcs.position = (x, y, 0, 0)
            session.npcs.height_details['14329'] = dict(physical_z=0, z_factor=2)
            send(0xCDC, struct.pack('>Q', harbor))
            send(0x151A, struct.pack('>QiI', harbor, 6008100, 0))
            return send(0xD47, struct.pack('>III', 500001, 0, 0))

        def bag(tid):
            return next(item for item in store.state.items if item.template_id == tid)

        def register(tid, name):
            name = name.encode('utf8') + bytes(1)
            replies = send(REGISTER, struct.pack('>II', bag(tid).position, len(name)) + name)
            packet = next(p for p in replies if op(p) == REGISTER_RSP)
            result, rid, _ = struct.unpack_from('>iQI', packet, 12)
            self.assertEqual(result, 0)
            return rid

        def refit(ship, rows, tick, expected=0):
            body = struct.pack('>Qi', ship, len(rows)) + b''.join(struct.pack('>Iii', *row) for row in rows)
            self.assertEqual(CPU(body).run(0x3C26800), (0, len(body)))
            raw = bytearray(partner_request(REFIT_REQ, actor, body))
            struct.pack_into('>I', raw, 12, tick)
            replies = session.handle_request(REFIT_REQ, bytes(raw))
            packet = next(p for p in replies if op(p) == REFIT_RSP)
            self.assertEqual(CPU(packet[12:]).run(0x3C26AE0), (0, len(packet)-12))
            result, returned_ship, count = struct.unpack_from('>iQi', packet, 12)
            self.assertEqual((result, returned_ship), (expected, ship),
                             [p[36:].split(b'\0', 1)[0].decode('utf-8') for p in replies if op(p) == 0x1343])
            return tuple(struct.iter_unpack('>Iii', packet[28:])) if count else ()

        def paint_quantity():
            return tuple(sum(item.count for item in store.state.items
                             if item.template_id == SHIP_SAIL_PAINT and item.flags == flag) for flag in (0, 1))

        # The currently sold gift produces its original hull and Crimson Sail.
        bought = session.handle_request(0x3A6B, buy_request([(4219, 1, 800000, 2)], tick=331, actor=actor))
        result = next(p for p in bought if op(p) == 0x3A6C)
        self.assertEqual(struct.unpack_from('>i', result, 12), (0,))
        self.assertEqual(store.state.wallets['score'], 200000)
        opened = session.handle_request(0x3E80, use_request(332, bag(2490505).position, actor))
        self.assertEqual(struct.unpack_from('>BiIi', opened[-1], 12), (3, 0, 2490505, 0))
        self.assertEqual(bag(9100205).flags, 1)

        # Use the original open-slot hulls and previously owned material in an isolated save.
        draft = deepcopy(store.state)
        for tid in (9000101, 9000106, 9100201):
            store._deliver(draft, Offer(f'ship.refit.fixture.{tid}', tid, 1, 'points', 0), 1)
        for flag, qty in ((0, 50), (1, 49)):
            store._deliver(draft, Offer(f'ship.refit.paint.{flag}', SHIP_SAIL_PAINT, qty, 'points', 0, flag), 1)
        store._commit(draft)
        mall._restore()
        for tick, tid in enumerate((9100205, 9100201), 333):
            deposit = session.handle_request(0x3E80, use_request(tick, bag(tid).position, actor))
            self.assertEqual(struct.unpack_from('>BiIi', deposit[-1], 12), (3, 0, tid, 0))

        enter()
        locked_ship = register(9000108, '涅雅')
        ship = register(9000101, '霞帆')
        other = register(9000106, '远舟')
        sail, novice = store.state.ship_parts
        first = (sail.position, SAIL_SLOT, 20502)
        second = (sail.position, SAIL_SLOT, 20503)
        saved = store.path.read_bytes()
        refit(locked_ship, [first], 340, -1)
        refit(ship, [(sail.position, SAIL_SLOT, 20102)], 342, -1)
        refit(ship, [first, (sail.position, 11, 20503)], 343, -1)
        refit(ship, [first], 344, -1)  # 99/100 paint.
        self.assertEqual(store.path.read_bytes(), saved)

        draft = deepcopy(store.state)
        store._deliver(draft, Offer('ship.refit.paint.more', SHIP_SAIL_PAINT, 150, 'points', 0), 1)
        store._commit(draft)
        mall._restore()
        saved = store.path.read_bytes()
        with patch.object(native_inventory_store, 'atomic_replace', side_effect=OSError('interrupted refit')):
            refit(ship, [first], 345, -1)
        self.assertEqual(store.path.read_bytes(), saved)
        self.assertEqual(paint_quantity(), (200, 49))

        rows = [(CAPACITY, slot, dye) if slot != SAIL_SLOT else first
                for slot, _, _, dye in hull_items()[9000101]['equips']]
        self.assertEqual(refit(ship, rows, 345), (first,))
        self.assertEqual(paint_quantity(), (149, 0))
        refit(other, [first], 346, -1)
        self.assertEqual(refit(ship, [second], 347), (second,))
        self.assertEqual(paint_quantity(), (49, 0))
        saved = store.path.read_bytes()
        self.assertEqual(refit(ship, rows, 345), (second,))  # Earlier exact retry projects current color.
        self.assertEqual(store.path.read_bytes(), saved)
        self.assertEqual(refit(ship, [first], 348), (first,))
        default = CAPACITY, SAIL_SLOT, 4
        self.assertEqual(refit(ship, [default], 349), (default,))
        self.assertEqual(store.state.ship_parts[0].ship_part, {'ship': 0, 'dyes': [20502, 20503]})
        self.assertEqual(refit(other, [first], 350), (first,))
        self.assertEqual(paint_quantity(), (49, 0))

        def mounted():
            packet = next(p for p in send(QUERY, struct.pack('>Q', other)) if op(p) == QUERY_RSP)
            cpu = CPU(packet[12:])
            self.assertEqual(cpu.run(0x3C26EF0), (0, len(packet)-12))
            pos = next(OUTPUT+0x50+21*j for j in range(21) if cpu.read(OUTPUT+0x50+21*j, 4) == SAIL_SLOT)
            self.assertEqual((cpu.read(pos+5,4), cpu.read(pos+9,8), cpu.read(pos+17,4)),
                             (205, sail.guid, 20502))
            return packet

        previous = mounted()
        changed = store.state.ship_parts[0]
        cpu = CPU(item_wire(changed)[63:])
        self.assertEqual(cpu.run(0x3929D60), (0, 20))
        self.assertEqual((cpu.read(OUTPUT,8), cpu.read(OUTPUT+8,4), cpu.read(OUTPUT+12,4),
                          cpu.read(OUTPUT+16,4)), (other, 2, 20502, 20503))
        invalid = deepcopy(store.state)
        invalid.ships[f'{other:016x}']['sail']['dye'] = 20505
        with self.assertRaises(PurchaseError):
            store._commit(invalid)
        session.close()
        session = self.fresh()
        self.login(session)
        self.select(session, role)
        store = session.active[2].store
        self.assertEqual(mounted(), previous)
        self.assertEqual(store.state.ship_parts[0], changed)
        self.assertEqual(paint_quantity(), (49, 0))

        # The original level table starts at rank one even before the first achievement.
        from achievement_progress import levels
        self.assertEqual(store.state.sailing_achievements, {})
        self.assertEqual(levels(store.state)[3], (1, 0, 0))
        enter()
        self.assertTrue(session.scene_ready)
        novice_red = (novice.position, SAIL_SLOT, 20102)
        saved = store.path.read_bytes()
        with patch.object(native_inventory_store, 'atomic_replace', side_effect=OSError('interrupted novice refit')):
            refit(other, [novice_red], 351, -1)
        self.assertEqual(store.path.read_bytes(), saved)
        self.assertEqual(paint_quantity(), (49, 0))
        self.assertEqual(refit(other, [novice_red], 351), (novice_red,))
        self.assertEqual(paint_quantity(), (34, 0))
        self.assertEqual(refit(other, [novice_red], 351), (novice_red,))
        self.assertEqual(paint_quantity(), (34, 0))
        painted = store.state.ship_parts[1]
        self.assertEqual(painted.ship_part, {'ship': other, 'dyes': [20102]})
        session.close()

        session = self.fresh()
        self.login(session)
        self.select(session, role)
        store = session.active[2].store
        self.assertEqual(store.state.ship_parts[1], painted)
        self.assertEqual(store.state.sailing_achievements, {})
        self.assertEqual(levels(store.state)[3], (1, 0, 0))
        self.assertEqual(store.state.ships[f'{other:016x}']['sail'], {'guid': novice.guid, 'dye': 20102})
        self.assertEqual(paint_quantity(), (34, 0))
        session.close()

    def test_unusable_ship_sail_paint_rejects_both_currencies_and_preserves_paid_orders(self):
        from native_mall_catalog import SHIP_SAIL_PAINT, SHIP_SAIL_PAINT_PURCHASE_NOTICE
        from native_ship_refit import PAINT_USE_NOTICE, REFIT_NOTICE, REFIT_REQ, REFIT_RSP, REFIT_UNAVAILABLE
        from native_system_chat import build_system_chat
        from static.mall.emulate_empty_actor import CPU
        from static.test_native_gifts import request as use_request
        from static.test_native_mall import request as buy_request

        role = dict(self.session.roles.roles[0], level=160)
        save_roles(self.root/'offline_roles.json', [role])
        session = self.fresh()
        self.login(session)
        self.select(session, role)
        store = session.active[2].store
        now = 1795120000
        store.wall_clock = lambda: now
        actor = role['actor_id']
        paint = ((3500, 1, 500, 0), (3501, 1, 500, 1))
        history = buy_request(paint, tick=100, actor=actor)

        def checkout(raw, error):
            replies = session.handle_request(0x3a6b, raw)
            result = next(p for p in replies if op(p) == 0x3a6c)
            self.assertEqual(struct.unpack_from('>i', result, 12)[0], error)
            return replies

        with patch('native_mall_catalog.SHIP_SAIL_PAINT', 0):
            checkout(history, 0)
        self.assertEqual(sum(row.count for row in store.state.items if row.template_id == SHIP_SAIL_PAINT), 2)
        saved = store.path.read_bytes()
        checkout(history, 0)
        notice = build_system_chat(SHIP_SAIL_PAINT_PURCHASE_NOTICE, server_time=now)
        for tick, lines in enumerate(([paint[0]], [paint[1]], [(124, 1, 50, 1), paint[1]]), 101):
            result = checkout(buy_request(lines, tick=tick, actor=actor), -68520)
            self.assertIn(notice, result)
            self.assertEqual(store.path.read_bytes(), saved)

        item = next(row for row in store.state.items if row.template_id == SHIP_SAIL_PAINT)
        use = session.handle_request(0x3E80, use_request(105, item.position, actor))
        self.assertIn(build_system_chat(PAINT_USE_NOTICE, server_time=now), use)
        self.assertEqual(struct.unpack_from('>BiIi', use[-1], 12), (3, -120008, SHIP_SAIL_PAINT, 0))

        ship = 0x1000000081111
        row = struct.pack('>Iii', 19, 3, 20102)
        body = struct.pack('>Qi', ship, 1) + row
        self.assertEqual(CPU(body).run(0x3C26800), (0, len(body)))
        replies = session.handle_request(REFIT_REQ, partner_request(REFIT_REQ, actor, body))
        self.assertIn(build_system_chat(REFIT_NOTICE, server_time=now), replies)
        self.assertEqual(op(replies[-1]), REFIT_RSP)
        self.assertEqual(struct.unpack_from('>iQi', replies[-1], 12), (REFIT_UNAVAILABLE, ship, 0))
        self.assertEqual(CPU(replies[-1][12:]).run(0x3C26AE0), (0, 16))
        for owner, invalid in ((actor + 1, body), (actor, body[:-1]),
                               (actor, struct.pack('>Qi', ship, 31) + row * 31)):
            self.assertFalse(session.handle_request(REFIT_REQ, partner_request(REFIT_REQ, owner, invalid)))
        self.assertEqual(store.path.read_bytes(), saved)

    def test_gender_change_unavailable_preserves_the_role_and_paid_orders(self):
        from native_role_face import (
            CHANGE_GENDER, CHANGE_GENDER_RESULT,
        )
        from native_mall_catalog import GENDER_CHANGE_SESSION_UNAVAILABLE
        from native_system_chat import build_system_chat
        from static.test_native_mall import request as buy_request

        original = self.session.roles.roles[0]
        role = dict(original)
        role_path = self.root/'offline_roles.json'
        save_roles(role_path, [role])
        self.session = self.fresh()
        self.login(self.session)
        self.select(self.session, role)
        store = self.session.active[2].store
        actor = role['actor_id']
        stamp = 1795120000
        store.wall_clock = lambda: stamp
        gold = (2796, 1, 22800, 0)
        bound = (2797, 1, 22800, 1)
        historical = buy_request([gold, bound], tick=11, actor=actor)

        def checkout(packet, error):
            replies = self.session.handle_request(0x3a6b, packet)
            result = next(p for p in replies if op(p) == 0x3a6c)
            self.assertEqual(struct.unpack_from('>i', result, 12)[0], error)
            return replies

        with patch('native_mall_catalog.GENDER_CHANGE_PILLS', frozenset()):
            checkout(historical, 0)
        self.assertEqual(sum(i.count for i in store.state.items if i.template_id == 2490231), 2)
        saved = store.path.read_bytes()
        saved_role = role_path.read_bytes()
        balances = dict(store.state.wallets)
        checkout(historical, 0)
        issue = self.session.gender_change_issue()
        self.assertIsNotNone(issue)
        for tick, rows in enumerate(([gold], [bound], [(256, 1, 6800, 0), bound]), 12):
            replies = checkout(buy_request(rows, tick=tick, actor=actor), -68520)
            self.assertIn(build_system_chat(issue+'本次未扣款。', server_time=stamp), replies)
            self.assertEqual(self.events[-1][1]['reason'], GENDER_CHANGE_SESSION_UNAVAILABLE)

        model = bytes.fromhex(role['model'])
        old_gender, = struct.unpack_from('>i', model)
        new_model = struct.pack('>i', (old_gender + 1) % 3) + model[4:]
        for tid, unlocks in ((2490231, ()), (2490232, (27101,))):
            body = new_model + struct.pack('>ii', tid, len(unlocks))
            body += b''.join(struct.pack('>i', item) for item in unlocks)
            packet = partner_request(CHANGE_GENDER, actor, body)
            for _ in range(2):
                replies = self.session.handle_request(CHANGE_GENDER, packet)
                reply = next(p for p in replies if op(p) == CHANGE_GENDER_RESULT)
                self.assertEqual(op(reply), CHANGE_GENDER_RESULT)
                self.assertEqual(reply[12:], struct.pack('>Qii', actor, old_gender, -120008) + model)
                self.assertGreater(len(replies), 1)
            self.assertEqual(self.session.handle_request(
                CHANGE_GENDER, partner_request(CHANGE_GENDER, actor + 1, body)), [])
            self.assertEqual(self.session.handle_request(
                CHANGE_GENDER, partner_request(CHANGE_GENDER, actor, body[:-1])), [])
        self.assertEqual(store.state.wallets, balances)
        self.assertEqual(store.path.read_bytes(), saved)
        self.assertEqual(role_path.read_bytes(), saved_role)
        self.assertEqual(self.session.role['model'], model.hex())
        reconnected = self.fresh()
        self.login(reconnected)
        self.select(reconnected, role)
        restored = reconnected.active[2].store.state
        self.assertEqual(reconnected.role['model'], model.hex())
        self.assertEqual(restored.wallets, balances)
        self.assertEqual(sum(i.count for i in restored.items if i.template_id == 2490231), 2)

    def test_yanwu_checkout_and_panel_preserve_timed_pills_and_unopened_box(self):
        from career_transfer_protocol import DUAL_CAREER_REQUESTS
        from career_transfer_rules import YANWU_BOX
        from native_system_chat import build_system_chat
        from static.test_native_gifts import request as use_request
        from static.test_native_mall import request as buy_request

        role = dict(self.session.roles.roles[0], level=120)
        roles_path = self.root/'offline_roles.json'
        save_roles(roles_path, [role])
        self.session = self.fresh()
        self.login(self.session)
        self.select(self.session, role)
        actor = role['actor_id']
        store = self.session.active[2].store
        stamp = 1795120000
        opening_time = stamp + 37
        store.wall_clock = lambda: stamp
        order = [(9733, 2, 40000, 1)]
        old = buy_request(order, actor=actor, tick=101)

        def checkout(packet, error):
            replies = self.session.handle_request(0x3a6b, packet)
            result = next(p for p in replies if op(p) == 0x3a6c)
            self.assertEqual(struct.unpack_from('>i', result, 12)[0], error)
            return replies

        checkout(old, 0)
        box = next(item for item in store.state.items if item.template_id == YANWU_BOX)
        self.assertEqual((box.count, box.flags, box.expire_time), (2, 1, 0))
        store.wall_clock = lambda: opening_time
        historical_open = use_request(actor=actor, slot=box.position, tick=102)
        replies = self.session.handle_request(0x3e80, historical_open)
        result = next(p for p in replies if op(p) == 0x3e81)
        self.assertEqual(struct.unpack_from('>i', result, 13)[0], 0)
        pill = next(item for item in store.state.items if item.template_id == 150304)
        self.assertEqual((pill.count, pill.flags, pill.expire_time, pill.expire_duration),
                         (1, 1, opening_time + 30*86400, 0))
        self.assertEqual(sum(i.count for i in store.state.items if i.template_id == YANWU_BOX), 1)
        checked = store.path.read_bytes()
        role_bytes = roles_path.read_bytes()

        checkout(old, 0)
        reply = self.session.handle_request(0x3e80, historical_open)
        self.assertEqual(reply[-1], result)
        for tick, rows in ((103, [(9733,2,39999,1)]), (104, [(499, 1, 5800, 0), *order])):
            checkout(buy_request(rows, actor=actor, tick=tick), -68520)
        for mid, (fmt, reply_mid) in DUAL_CAREER_REQUESTS.items():
            field = () if mid == 0x78c1 else (6,)
            packet = partner_request(mid, actor, struct.pack(fmt, actor, *field))
            result, notice = self.session.handle_request(mid, packet)
            self.assertEqual((op(result), result[12:]), (reply_mid, struct.pack('>i', -120008)))
            self.assertEqual(notice, build_system_chat('请前往开封或杭州，在薛无泪身边办理衍武。', server_time=opening_time))
            self.assertEqual(self.session.handle_request(
                mid, partner_request(mid, actor, struct.pack(fmt, actor + 1, *field))), [])
            self.assertEqual(self.session.handle_request(mid, partner_request(mid, actor, packet[28:-1])), [])
        self.assertEqual(store.path.read_bytes(), checked)
        self.assertEqual(roles_path.read_bytes(), role_bytes)

        reconnected = self.fresh()
        self.login(reconnected)
        self.select(reconnected, role)
        restored = reconnected.active[2].store.state
        self.assertEqual(reconnected.role['career'], role['career'])
        self.assertIn(pill, restored.items)
        self.assertEqual(sum(i.count for i in restored.items if i.template_id == YANWU_BOX), 1)
        self.assertEqual(restored.wallets, store.state.wallets)

    def test_legacy_snow_furniture_checkout_placement_and_recovery(self):
        from copy import deepcopy
        import housing_land_auction as auction
        import housing_land_directory as directory
        import housing_legacy_furnishings as furnishings
        import housing_legacy_scene as scenery
        import native_inventory_store
        from housing_construction import HOUSE_LIST_REPLY, HOUSE_SYNC
        from housing_legacy_protocol import HOUSE_LIST_REQ, HOUSE_PLACE_REQ, HOUSE_PLACE_RSP
        from housing_placement_protocol import FURNITURE_RECORD, LEGACY_SET, LEGACY_REMOVE, legacy_edit_reply
        from housing_wallpaper import CHANGE_REQUEST, CHANGE_REPLY, house_styles
        from native_purchase_store import Offer, PurchaseStore, _FAMILY_JOURNAL
        from original_bag_layout import allocation_slots
        from static.mall.emulate_empty_actor import CPU
        from static.test_native_mall import request as buy_request

        map_id = 10001
        role = dict(self.session.roles.roles[0], map_id=map_id, map_x=49720, map_y=179429, level=160)
        save_roles(self.root/'offline_roles.json', [role])
        actor = role['actor_id']
        stamp = 1795120000

        def login():
            current = self.fresh()
            self.login(current)
            self.select(current, role)
            current.active[2].store.wall_clock = lambda: stamp
            current.handle_request(0xD47, partner_request(0xD47, actor, struct.pack('>III', map_id, 0, 0)))
            return current, current.active[2].store

        session, store = login()
        mall = session.active[2]
        lines = [
            (product, 1, 6000 if product in (2004, 2007, 2010, 2011, 2012, 2013) else 4000, 2)
            for product in range(2000,2016)
        ]
        start_score = store.state.wallets['score']

        def checkout(packet, expected):
            replies = session.handle_request(0x3a6b, packet)
            result = next(p for p in replies if op(p) == 0x3a6c)
            self.assertEqual(struct.unpack_from('>i', result, 12)[0], expected)
            return replies

        paid_requests=[]
        for tick,row in enumerate(lines,100):
            original=buy_request([row],actor=actor,tick=tick)
            checkout(original,0)
            paid_requests.append(original)
        self.assertEqual(store.state.wallets['score'],start_score-76000)
        saved=store.path.read_bytes()
        for packet in paid_requests:
            checkout(packet,0)
        self.assertEqual(store.path.read_bytes(),saved)

        def request(mid,body,owner=actor):
            return session.handle_request(mid,partner_request(mid,owner,body))

        def checked(mid,packets,wrapper=0x3C8B390):
            packet,=[p for p in packets if op(p)==mid]
            wire=struct.pack('>I',mid)+packet[12:]
            self.assertEqual(CPU(wire).run(wrapper),(0,len(wire)))
            return packet[12:]

        parcel,foreign=[pid for pid,fields in directory.parcels().items() if fields==(map_id,0,3)][:2]
        epoch=stamp-800000
        lots={}
        foreign_rid=0x6c000000101001
        for pid,owner in ((parcel,actor),(foreign,actor+1)):
            minimum,_,duration=auction.terms()[0][pid]
            lots[str(pid)]=[owner,minimum,epoch,epoch+duration,True]
        estate=self.root/auction.WORLD_FILE
        estate.write_bytes(auction.encode_world(dict(epoch=epoch,lots=lots,refunds={},houses={str(foreign):[foreign_rid,1009,3]})))

        draft=deepcopy(store.state)
        store._deliver(draft,Offer('fixture.legacy-furniture-deed',574103,1,'points',0),1)
        draft.wallpapers=[1,5]
        store._commit(draft)
        mall._restore()
        deed,=[item for item in store.state.items if item.template_id==574103]
        placed=request(HOUSE_PLACE_REQ,struct.pack('>Qii',parcel,2,deed.position))
        result,rid=struct.unpack_from('>iQ',checked(HOUSE_PLACE_RSP,placed))
        self.assertEqual(result,0)
        all_items={item.template_id:item for item in store.state.items if item.template_id in furnishings.catalog()}
        self.assertEqual(len(all_items),16)

        def wall(style):
            slot=house_styles()['1009']['slot']
            packets=request(CHANGE_REQUEST,struct.pack('>Qii',rid,slot,style))
            self.assertEqual(checked(CHANGE_REPLY,packets),bytes(4))
            return packets

        slots={}
        for tid,(_,allowed) in furnishings.catalog().items():
            slots[tid]=next(int(slot) for model,slot in allowed if model==303 and int(slot) not in slots.values())

        def edit(mid,slot,extra=b'',expected=0,*,target=rid):
            body=struct.pack('>Qi',target,slot)+extra
            packets=request(mid,body)
            self.assertEqual(checked(mid+1,packets),struct.pack('>i',expected))
            if expected:
                self.assertEqual(packets,[legacy_edit_reply(mid,expected)])
            return packets

        def records(body,offset):
            count,=struct.unpack_from('>i',body,offset)
            end=offset+4+count*FURNITURE_RECORD.size
            return list(FURNITURE_RECORD.iter_unpack(body[offset+4:end]))

        wall(1)
        first=all_items[220408]
        first_slot=slots[first.template_id]
        extra=struct.pack('>BH',2,first.position)
        before=(store.path.read_bytes(),estate.read_bytes())
        edit(LEGACY_SET,first_slot,extra,furnishings.NOT_OWNER,target=foreign_rid)
        edit(LEGACY_REMOVE,first_slot,expected=furnishings.SLOT_EMPTY)
        edit(LEGACY_SET,first_slot,struct.pack('>BH',3,first.position),furnishings.ITEM_INVALID)
        edit(LEGACY_SET,99999,extra,furnishings.SLOT_INVALID)
        invalid=struct.pack('>Qi',rid,first_slot)+extra
        self.assertEqual(request(LEGACY_SET,invalid[:-1]),[])
        self.assertEqual(request(LEGACY_SET,invalid,actor+1),[])
        with patch.object(native_inventory_store,'atomic_replace',side_effect=OSError('precommit write interrupted')):
            edit(LEGACY_SET,first_slot,extra,auction.SAVE_FAILED)
        self.assertEqual((store.path.read_bytes(),estate.read_bytes()),before)
        self.assertEqual(store.state.achievements.get('counters',{}).get('1644',0),0)
        self.assertEqual(store.state.achievements.get('counters',{}).get('1772',0),0)
        self.assertFalse(set(map(str,range(1676,1687))) & store.state.achievements.get('counters',{}).keys())

        replace_file=native_inventory_store.atomic_replace
        def interrupt_world(source,target):
            if target==estate:
                raise OSError('world file replacement interrupted after the journal commit')
            return replace_file(source,target)

        total=0
        expected_1644=expected_1772=0
        expected_types={220408:1678,220510:1681,220705:1679,220907:1677,221107:1685,
                        222007:1684,222208:1682,222407:1680,222605:1676}
        for tid,item in sorted(all_items.items(),key=lambda pair:pair[0]!=first.template_id):
            extra=struct.pack('>BH',2,item.position)
            if tid==first.template_id:
                with patch.object(native_inventory_store,'atomic_replace',side_effect=interrupt_world):
                    packets=edit(LEGACY_SET,slots[tid],extra)
                journal=self.root/_FAMILY_JOURNAL
                self.assertTrue(journal.is_file())
                self.assertIn(str(parcel),auction.world_state(store)['furnishings'])
                self.assertFalse(journal.exists())
            else:
                packets=edit(LEGACY_SET,slots[tid],extra)
            total+=1
            fengshui=furnishings.catalog()[tid][0]
            expected_1644+=fengshui>3
            expected_1772+=fengshui>5
            self.assertEqual(store.state.achievements['counters'].get('1644',0),expected_1644)
            self.assertEqual(store.state.achievements['counters'].get('1772',0),expected_1772)
            if tid in expected_types:
                self.assertEqual(store.state.achievements['counters'].get(str(expected_types[tid])),1)
            self.assertNotIn(item,store.state.items)
            model=checked(HOUSE_SYNC,packets)
            self.assertEqual(struct.unpack_from('>i',model,44),(40+total*5,))
            placed=records(model,60)
            self.assertEqual(len(placed),total+1)
            self.assertIn((tid,tid,item.guid,5),[record[3:] for record in placed])
            scene=checked(scenery.BUILDING_ENTER,packets,0x3C5EE50)
            self.assertEqual(records(scene,54),placed)
            saved_achievements=deepcopy(store.state.achievements)
            edit(LEGACY_SET,slots[tid],extra,furnishings.SLOT_BUSY)
            self.assertEqual(store.state.achievements,saved_achievements)

        import achievement_protocol as achievement_wire
        progress=session.achievements.sync(force=True)
        for requirement in expected_types.values():
            self.assertIn(achievement_wire.build_requirement_value(requirement,1),progress)
        self.assertNotIn('1683',store.state.achievements['counters'])
        self.assertNotIn('1686',store.state.achievements['counters'])
        response=next(p for p in request(achievement_wire.COMPLETE_REQ,struct.pack('>I',21201))
                      if op(p)==0x1d6e)
        self.assertNotEqual(struct.unpack_from('>i',response,16)[0],0)
        self.assertNotIn('21201',store.state.achievements['completed'])

        switched=checked(HOUSE_SYNC,wall(5))
        self.assertEqual(struct.unpack_from('>i',switched,44),(100,))
        placed=records(switched,60)
        session.close()
        session,store=login()
        mall=session.active[2]
        for requirement in expected_types.values():
            self.assertEqual(store.state.achievements['counters'][str(requirement)],1)
        saved_detail=checked(scenery.INFO_RSP,request(scenery.INFO_REQ,struct.pack('>Biii',1,0,1,parcel>>32)),0x3C5EE50)
        self.assertEqual(records(saved_detail,60),placed)
        listing=checked(HOUSE_LIST_REPLY,request(HOUSE_LIST_REQ,struct.pack('>Qi',rid,1)))
        self.assertEqual(records(listing,64),placed)
        self.assertEqual(listing,bytes(4)+switched+struct.pack('>i',1))

        # 旧存档的摆放记录可以恢复已用类别；背包和他人的房屋不作为证据。
        draft=deepcopy(store.state)
        for requirement in expected_types.values():
            draft.achievements['counters'].pop(str(requirement))
        store._commit(draft)
        saved=store.path.read_bytes()
        with patch.object(native_inventory_store,'atomic_replace',side_effect=OSError('furniture recovery save failed')):
            with self.assertRaisesRegex(OSError,'furniture recovery save failed'):
                auction.world_state(store)
        self.assertEqual(store.path.read_bytes(),saved)
        self.assertFalse(set(map(str,expected_types.values())) & store.state.achievements['counters'].keys())
        from role_appearance_store import store_path
        foreign_store=PurchaseStore(store_path(self.root,actor+1),actor+1,store.policies)
        foreign_store._commit(deepcopy(foreign_store.state))
        auction.world_state(foreign_store)
        self.assertFalse(set(map(str,expected_types.values())) & foreign_store.state.achievements['counters'].keys())
        session.close()
        session,store=login()
        mall=session.active[2]
        checked(HOUSE_LIST_REPLY,request(HOUSE_LIST_REQ,struct.pack('>Qi',rid,1)))
        for requirement in expected_types.values():
            self.assertEqual(store.state.achievements['counters'].get(str(requirement)),1)
        saved=store.path.read_bytes()
        auction.world_state(store)
        auction.world_state(store)
        self.assertEqual(store.path.read_bytes(),saved)

        restored=deepcopy(store.state)
        full=deepcopy(store.state)
        used=store.inventory_guids(full)
        occupied={item.position for item in full.items}
        for position in set(allocation_slots(first,full.bag_slots))-occupied:
            item=NormalItem(2220250,store.allocate_guid(full,used),1,position)
            full.items.append(item)
            used.add(item.guid)
        store._commit(full)
        before=(store.path.read_bytes(),estate.read_bytes())
        edit(LEGACY_REMOVE,first_slot,expected=furnishings.BAG_FULL)
        self.assertEqual((store.path.read_bytes(),estate.read_bytes()),before)
        restored.next_guid=full.next_guid
        store._commit(restored)
        mall._restore()
        for tid,item in all_items.items():
            packets=edit(LEGACY_REMOVE,slots[tid])
            new,=[i for i in store.state.items if i.template_id==tid]
            self.assertEqual(replace(new,position=item.position),item)
            total-=1
            model=checked(HOUSE_SYNC,packets)
            self.assertEqual(struct.unpack_from('>i',model,44),(20+total*5,))
            self.assertEqual(len(records(model,60)),total+1)
            edit(LEGACY_REMOVE,slots[tid],expected=furnishings.SLOT_EMPTY)
        self.assertFalse(auction.world_state(store)['furnishings'])
        self.assertEqual(store.state.wallets['score'],start_score-76000)
        for requirement in expected_types.values():
            self.assertEqual(store.state.achievements['counters'][str(requirement)],1)
        session.close()
        session,store=login()
        for requirement in expected_types.values():
            self.assertEqual(store.state.achievements['counters'][str(requirement)],1)
        self.assertNotIn('1683',store.state.achievements['counters'])
        self.assertNotIn('1686',store.state.achievements['counters'])

    def test_legacy_wood_basin_times_claims_and_preserves_weekly_count(self):
        from types import SimpleNamespace
        import housing_land_auction as auction
        import housing_land_directory as directory
        import housing_land_teleport as teleport
        import housing_legacy_bath as bath
        from housing_legacy_furnishings import FURNITURE_RECORD
        from housing_construction import HOUSE_SYNC
        from housing_placement_protocol import LEGACY_REMOVE, LEGACY_SET
        from static.mall.emulate_empty_actor import CPU
        from static.test_native_mall import request as buy_request
        from weekly_calendar_state import week_start

        map_id=10001
        parcel=next(pid for pid,row in directory.parcels().items() if row==(map_id,0,3))
        where=teleport.target(parcel)
        role=dict(self.session.roles.roles[0],level=160,map_id=map_id,map_x=where['x'],map_y=where['y'])
        save_roles(self.root/'offline_roles.json',[role])
        actor=role['actor_id']
        wall=[1795120000]
        mono=[10.]

        def enter_role():
            current=self.fresh()
            self.login(current)
            self.select(current,role)
            store=current.active[2].store
            store.wall_clock=lambda:wall[0]
            store.mono_clock=lambda:mono[0]
            current.handle_request(0xD47,partner_request(0xD47,actor,struct.pack('>III',map_id,0,0)))
            current.housing.bath.random=SimpleNamespace(randrange=lambda _: 10000-1)
            return current,store

        session,store=enter_role()
        house=0x6c000000000001
        epoch=wall[0]-800000
        minimum,_,duration=auction.terms()[0][parcel]
        world=dict(epoch=epoch,lots={str(parcel):[actor,minimum,epoch,epoch+duration,True]},
                   refunds={},houses={str(parcel):[house,1009,3]})
        (self.root/auction.WORLD_FILE).write_bytes(auction.encode_world(world))
        balance=store.state.wallets.copy()
        order=buy_request([(2009,1,4000,2)],actor=actor,tick=201)
        for _ in range(2):
            bought=session.handle_request(0x3a6b,order)
            self.assertEqual(struct.unpack_from('>i',next(p for p in bought if op(p)==0x3a6c),12),(0,))
        basin,=[item for item in store.state.items if item.template_id==bath.TEMPLATE]
        self.assertEqual(store.state.wallets['score'],balance['score']-4000)

        def call(mid,body,owner=actor):
            frame=struct.pack('>I',mid)+body
            self.assertEqual(CPU(frame).run(0x3C8B390),(0,len(frame)))
            return session.handle_request(mid,partner_request(mid,owner,body))

        def decoded(mid,packets):
            packet,=[p for p in packets if op(p)==mid]
            frame=struct.pack('>I',mid)+packet[12:]
            self.assertEqual(CPU(frame).run(0x3C8B390),(0,len(frame)))
            self.assertNotEqual(CPU(frame[:-1]).run(0x3C8B390)[0],0)
            return packet[12:]

        placed=call(LEGACY_SET,struct.pack('>QiBH',house,47,2,basin.position))
        self.assertEqual(decoded(LEGACY_SET+1,placed),bytes(4))
        _,_,rid,tid,item_tid,item_guid,_=FURNITURE_RECORD.unpack_from(decoded(HOUSE_SYNC,placed),64)
        self.assertEqual((tid,item_tid,item_guid),(bath.TEMPLATE,bath.TEMPLATE,basin.guid))
        self.assertNotIn(basin,store.state.items)

        def pose(dx=0,point=1):
            return struct.pack('>QQiiiiBf',house,rid,point,where['x']+dx,where['y'],where['z'],0,.5)

        def action(mid,expected=0,payload=None,notify=True):
            payload=pose() if payload is None else payload
            result=call(mid,payload)
            self.assertEqual(decoded(mid+1,result),struct.pack('>i',expected)+payload)
            if not expected and notify:
                self.assertEqual(decoded(mid+2,result),
                  struct.pack('>Q',actor)+(bytes(4) if mid!=bath.ENTER_START else b'')+payload)

        def query(start,count):
            data=decoded(bath.QUERY_REPLY,call(bath.QUERY,struct.pack('>Q',rid)))
            self.assertEqual(struct.unpack('>iQiiii9x',data),(0,rid,tid,3,start,count))

        take=struct.pack('>QiiiB',rid,tid,1,1,0)
        def claim(expected,award=None,count=None,multiple=1):
            before=store.state.wallets.get('xiuwei',0)
            packets=call(bath.EXEC,take)
            self.assertEqual(struct.unpack_from('>i',decoded(bath.EXEC_REPLY,packets)),(expected,))
            if expected:
                self.assertEqual(store.state.wallets.get('xiuwei',0),before)
                self.assertNotIn(bath.REWARD,[op(p) for p in packets])
                return
            info=decoded(bath.REWARD,packets)
            rows=list(struct.iter_unpack('>5i',info[4:]))
            self.assertEqual(rows,[(0,1,multiple,1,80000),(1,1,1,1,10000),(2,1,1,1,30000),(3,1,1,1,20000)])
            self.assertEqual(store.state.wallets['xiuwei'],before+award)
            self.assertEqual(store.state.legacy_house['bath_rewards'],dict(week=week_start(wall[0]),count=count))
            query(wall[0],count)

        def wait(seconds):
            wall[0]+=seconds
            mono[0]+=seconds

        action(bath.ENTER_END,bath.WRONG_PHASE)
        action(bath.ENTER_START)
        action(bath.ENTER_END,bath.DISTANCE,pose(dx=301))
        action(bath.ENTER_END)
        begin=wall[0]
        query(begin,0)
        self.assertEqual(call(bath.EXEC,take,actor+1),[])
        wait(599)
        action(bath.ENTER_END,notify=False)
        query(begin,0)
        claim(bath.NEED_SOAK)
        wait(1)
        before=store.path.read_bytes()
        with patch('native_inventory_store.atomic_replace',side_effect=OSError('isolated save failure')):
            claim(auction.SAVE_FAILED)
        with patch('family_salary_rewards.xiuwei_max',return_value=store.state.wallets.get('xiuwei',0)+139999):
            claim(bath.XIUWEI_FULL)
        self.assertEqual(store.path.read_bytes(),before)
        claim(0,140000,1)
        claim(bath.NEED_SOAK)
        wait(600)
        session.housing.bath.random=SimpleNamespace(randrange=lambda _: 0)
        claim(0,220000,2,multiple=2)
        action(bath.LEAVE_START)
        action(bath.LEAVE_END)
        query(0,2)
        wait(600)
        claim(bath.NEED_SOAK)
        action(bath.ENTER_START)
        action(bath.ENTER_END)
        wait(600)
        claim(0,220000,3,multiple=2)
        self.assertEqual(store.state.wallets['xiuwei'],balance.get('xiuwei',0)+580000)
        wait(600)
        claim(bath.LIMIT_REACHED)

        session.close()
        session,store=enter_role()
        query(0,3)
        claim(bath.LIMIT_REACHED)
        wait(week_start(wall[0])+7*86400-wall[0])
        query(0,0)
        action(bath.ENTER_START,payload=pose(point=2))
        action(bath.ENTER_END,payload=pose(point=2))
        wait(600)
        claim(0,140000,1)
        self.assertEqual(decoded(LEGACY_REMOVE+1,call(LEGACY_REMOVE,struct.pack('>Qi',house,47))),bytes(4))
        held,=[item for item in store.state.items if item.template_id==tid]
        self.assertEqual(held.guid,item_guid)
        replaced=call(LEGACY_SET,struct.pack('>QiBH',house,47,2,held.position))
        self.assertEqual(decoded(LEGACY_SET+1,replaced),bytes(4))
        query(0,1)
        wait(600)
        claim(bath.NEED_SOAK)

    def test_legacy_wood_basin_uses_the_host_furniture_share_and_guest_reward_count(self):
        from copy import deepcopy
        import housing_land_auction as auction
        import housing_land_directory as directory
        import housing_land_teleport as teleport
        import housing_legacy_bath as bath
        import housing_legacy_permissions as sharing
        import housing_legacy_scene as scene
        from housing_legacy_furnishings import furniture_rid
        from housing_legacy_keeper import actor_id as keeper_actor_id
        from static.mall.emulate_empty_actor import CPU
        from weekly_calendar_state import week_start

        map_id=10001
        parcel=next(pid for pid,fields in directory.parcels().items() if fields==(map_id,0,3))
        where=teleport.target(parcel)
        base=dict(self.session.roles.roles[0],level=160,map_id=map_id,map_x=where['x'],map_y=where['y'])
        host=base['actor_id']
        guest, peer, stranger = host+91, host+92, host+93
        visitor=dict(base,actor_id=guest,name='临时金兰访客')
        save_roles(self.root/'offline_roles.json',[base,visitor,
                    dict(base,actor_id=peer,name='临时金兰同伴'),dict(base,actor_id=stranger,name='临时无授权角色')])
        stamp=[1795120000]
        elapsed=[1000.]

        def enter_role(role):
            session=self.fresh()
            self.login(session)
            self.select(session,role)
            store=session.active[2].store
            store.wall_clock=lambda:stamp[0]
            store.mono_clock=lambda:elapsed[0]
            session.handle_request(0xD47,partner_request(0xD47,store.actor,struct.pack('>III',map_id,0,0)))
            session.housing.bath.random=SimpleNamespace(randrange=lambda _:9999)
            return session,store

        host_session,host_store=enter_role(base)
        guest_session,guest_store=enter_role(visitor)
        group=dict(name='临时金兰',icon=1,level=1,members=[host,guest,peer])
        for store in (host_store,guest_store):
            draft=deepcopy(store.state)
            draft.social['jinlan']['00000000000000ab']=group
            store._commit(draft)

        house=0x6c000000000381
        guid=1234567
        rid=furniture_rid(house,guid)
        epoch=stamp[0]-800000
        minimum,_,duration=auction.terms()[0][parcel]
        estate=self.root/auction.WORLD_FILE
        estate.write_bytes(auction.encode_world(dict(epoch=epoch,lots={str(parcel):[host,minimum,epoch,epoch+duration,True]},
            refunds={},houses={str(parcel):[house,1009,3]},furnishings={str(parcel):{'47':[bath.TEMPLATE,guid,1]}})))

        def call(session,mid,body):
            request=struct.pack('>I',mid)+body
            self.assertEqual(CPU(request).run(0x3C8B390),(0,len(request)))
            return session.handle_request(mid,partner_request(mid,session.active[2].actor,body))

        def decode(mid,packets):
            packet,=[p for p in packets if op(p)==mid]
            request=struct.pack('>I',mid)+packet[12:]
            self.assertEqual(CPU(request).run(0x3C8B390),(0,len(request)))
            return packet[12:]

        def grant(kind,actors,expected=0,session=host_session):
            request=struct.pack(f'>Qii{len(actors)}Q',house,kind,len(actors),*actors)
            outgoing=call(session,sharing.SET,request)
            self.assertEqual(decode(sharing.SET_REPLY,outgoing),struct.pack('>Qi',house,expected))
            return outgoing

        def permission_rows(session):
            packets=call(session,sharing.QUERY,struct.pack('>Q',house))
            return decode(sharing.QUERY_REPLY,packets)

        empty=struct.pack('>Qiiiii',house,2,0,0,1,0)
        self.assertEqual(permission_rows(host_session),empty)
        before=estate.read_bytes()
        grant(sharing.FURNITURE,(stranger,),sharing.NO_RELATION)
        grant(sharing.FURNITURE,(guest,guest),sharing.DUPLICATE_ACTOR)
        grant(2,(guest,),sharing.WRONG_TYPE)
        cap=sharing.capacity([house,1009,3])
        self.assertEqual(cap,12)
        grant(sharing.FURNITURE,tuple(range(1,cap+2)),sharing.SHARE_LIMIT)
        grant(sharing.FURNITURE,(host,),sharing.NO_PERMISSION,session=guest_session)
        self.assertEqual(estate.read_bytes(),before)

        pose=struct.pack('>QQiiiiBf',house,rid,1,where['x'],where['y'],where['z'],0,.5)
        take=struct.pack('>QiiiB',rid,bath.TEMPLATE,1,1,0)

        def guest_action(mid,expected=0):
            replies=call(guest_session,mid,pose)
            self.assertEqual(struct.unpack_from('>i',decode(mid+1,replies)),(expected,))

        def guest_claim(expected):
            replies=call(guest_session,bath.EXEC,take)
            self.assertEqual(struct.unpack_from('>i',decode(bath.EXEC_REPLY,replies)),(expected,))
            return replies

        grant(sharing.DOOR,(guest,))
        guest_action(bath.ENTER_START,sharing.NO_PERMISSION)
        guest_claim(sharing.NO_PERMISSION)
        before=estate.read_bytes()
        with patch('native_inventory_store.atomic_replace',side_effect=OSError('isolated permission write failure')):
            grant(sharing.FURNITURE,(guest,),auction.SAVE_FAILED)
        self.assertEqual(estate.read_bytes(),before)

        granted=grant(sharing.FURNITURE,(guest,))
        record=struct.pack('>QiiiQiiQ',house,2,0,1,guest,1,1,guest)
        self.assertEqual(decode(sharing.QUERY_REPLY,granted),record)
        self.assertEqual(permission_rows(guest_session),record)
        persisted=estate.read_bytes()
        grant(sharing.FURNITURE,(guest,))
        self.assertEqual(estate.read_bytes(),persisted)
        listing=guest_session.handle_request(scene.LIST_REQ,partner_request(scene.LIST_REQ,guest,b'\x01'))
        self.assertEqual(decode(sharing.QUERY_REPLY,listing),record)

        guest_action(bath.ENTER_START)
        guest_action(bath.ENTER_END)
        stamp[0]+=600
        elapsed[0]+=600
        grant(sharing.FURNITURE,())
        guest_claim(sharing.NO_PERMISSION)
        grant(sharing.FURNITURE,(guest,))
        guest_claim(bath.NEED_SOAK)
        guest_action(bath.LEAVE_START)
        guest_action(bath.LEAVE_END)
        guest_action(bath.ENTER_START)
        guest_action(bath.ENTER_END)
        stamp[0]+=600
        elapsed[0]+=600
        host_balance=host_store.state.wallets.get('xiuwei',0)
        guest_balance=guest_store.state.wallets.get('xiuwei',0)
        rewards=guest_claim(0)
        self.assertEqual(list(struct.iter_unpack('>5i',decode(bath.REWARD,rewards)[4:])),
                         [(0,1,1,1,80000),(2,1,1,1,30000),(3,1,1,1,20000)])
        exec_response=decode(bath.EXEC_REPLY,rewards)
        self.assertEqual(struct.unpack_from('>iBiB',exec_response,24),(3,0,3,1))
        self.assertEqual(guest_store.state.wallets['xiuwei'],guest_balance+130000)
        self.assertEqual(guest_store.state.legacy_house['bath_rewards'],dict(week=week_start(stamp[0]),count=1))
        self.assertEqual(host_store.state.wallets.get('xiuwei',0),host_balance)
        self.assertNotIn('bath_rewards',host_store.state.legacy_house)

        guest_session.close()
        guest_session,guest_store=enter_role(visitor)
        self.assertEqual(permission_rows(guest_session),record)
        state=decode(bath.QUERY_REPLY,call(guest_session,bath.QUERY,struct.pack('>Q',rid)))
        self.assertEqual(struct.unpack('>iQiiii9x',state),(0,rid,bath.TEMPLATE,3,0,1))
        self.assertEqual(guest_store.state.wallets['xiuwei'],guest_balance+130000)

        guest_session.handle_request(scene.LIST_REQ,partner_request(scene.LIST_REQ,guest,b'\x01'))
        world=guest_session.npcs
        keeper=keeper_actor_id(map_id,parcel)
        point=world.by_actor[keeper]
        x,y,z=(point['position'][k] for k in ('x','y','z'))
        world.terrain=SimpleNamespace(request=lambda *_:None)
        world.position=(x,y,z,0)
        key=str(point['instance_id'])
        world.heights[key]=z
        world.height_details[key]=dict(physical_z=z,z_factor=1)
        world.poll_replies()
        packets=guest_session.handle_request(0xCDC,partner_request(0xCDC,guest,struct.pack('>Q',keeper)))
        talk,=[p[12:] for p in packets if op(p)==0xCE5]
        self.assertEqual(CPU(talk).run(0x3AF0C90),(0,len(talk)))
        self.assertEqual(struct.unpack('>QiBi3B2Q',talk),
                         (keeper,0,1,point['template_id']*100+7,0,0,10,parcel,house))

    def test_legacy_bookshelf_persists_collection_reading_and_four_study_stages(self):
        from copy import deepcopy
        import housing_land_auction as auction
        from housing_land_directory import parcels
        from housing_land_teleport import target
        import housing_legacy_bookshelf as books
        import housing_legacy_permissions as sharing
        from housing_legacy_furnishings import catalog, furniture_rid
        from housing_placement_protocol import LEGACY_SET
        from housing_wallpaper import house_styles
        from static.mall.emulate_empty_actor import CPU
        from static.test_native_mall import request as buy_request
        from static.test_native_market import error as market_error, group as market_group
        from test_npc_shops import req as market_request

        ground = 10001
        parcel = next(pid for pid, row in parcels().items() if row == (ground, 0, 3))
        where = target(parcel)
        role = dict(self.session.roles.roles[0], level=160, map_id=ground, map_x=where['x'], map_y=where['y'])
        host = role['actor_id']
        guest = host+91
        peer = host+92
        visitor = dict(role, actor_id=guest, name='临时书柜访客')
        save_roles(self.root/'offline_roles.json', [role, visitor, dict(role, actor_id=peer, name='临时金兰同伴')])
        clock = [1795120000]

        def enter_role(selected):
            session = self.fresh()
            self.login(session)
            self.select(session, selected)
            store = session.active[2].store
            store.wall_clock = lambda: clock[0]
            session.handle_request(0xD47, partner_request(0xD47, store.actor, struct.pack('>III', ground, 0, 0)))
            return session, store

        homeowner, store = enter_role(role)
        visiting, guest_store = enter_role(visitor)
        house = 0x6c000000000381
        epoch = 1794320000
        minimum, _, duration = auction.terms()[0][parcel]
        template = 1009
        appearance = house_styles()[str(template)]['appearance_id']
        slot = next(s for a, s in catalog()[books.TEMPLATE][1] if a == appearance)
        key = str(parcel)
        (self.root/auction.WORLD_FILE).write_bytes(auction.encode_world(
            dict(epoch=epoch, lots={key:[host,minimum,epoch,epoch+duration,True]}, refunds={},
                 houses={key:[house,template,3]})))

        def call(session, mid, body, sequence=1):
            wire = struct.pack('>I', mid)+body
            self.assertEqual(CPU(wire).run(0x3C8B390), (0,len(wire)))
            actor = session.active[2].actor
            request = struct.pack('>IIQQI', 28+len(body), mid, sequence, actor, mid) + body
            return session.handle_request(mid, request)

        def decode(mid, packets):
            packet, = [p for p in packets if op(p) == mid]
            wire = struct.pack('>I', mid)+packet[12:]
            self.assertEqual(CPU(wire).run(0x3C8B390), (0,len(wire)))
            return packet[12:]

        def execute(session, body, code, sequence=1):
            packets = call(session, books.EXEC, body, sequence)
            self.assertEqual(struct.unpack_from('>i', decode(books.EXEC_REPLY, packets)), (code,))
            return packets

        before_score = store.state.wallets['score']
        checkout = buy_request([(2008,1,4000,2)], actor=host, tick=501)
        for _ in range(2):
            bought = homeowner.handle_request(0x3a6b, checkout)
            receipt, = [packet for packet in bought if op(packet) == 0x3a6c]
            self.assertEqual(struct.unpack_from('>i', receipt, 12), (0,))
        self.assertEqual(store.state.wallets['score'], before_score-4000)
        shelf, = [item for item in store.state.items if item.template_id == books.TEMPLATE]
        placed = call(homeowner, LEGACY_SET, struct.pack('>QiBH', house, int(slot), 2, shelf.position))
        self.assertEqual(decode(LEGACY_SET+1, placed), bytes(4))
        rid = furniture_rid(house, shelf.guid)
        self.assertNotIn(shelf, store.state.items)

        book = 231001
        draft = deepcopy(store.state)
        draft.social['jinlan']['00000000000000ab'] = dict(name='临时金兰', icon=1, level=1, members=[host,guest,peer])
        draft.wallets[books.SONG_WALLET] = 50000
        store._commit(draft)
        opened = homeowner.handle_request(0x37de, market_group([books.SONG_SHOP], actor=host))
        self.assertTrue(any(op(packet) == 0x37dd and packet[12] == 9 for packet in opened))
        exchange = market_request(2, 0, books.SONG_SHOP, 5400, 1, sequence=502)
        exchange = exchange[:16] + struct.pack('>Q', host) + exchange[24:]
        self.assertEqual(market_error(homeowner.handle_request(0x37de, exchange)), 0)
        self.assertEqual(store.state.wallets[books.SONG_WALLET], 0)
        item, = [entry for entry in store.state.items if entry.template_id == book]
        place = struct.pack('>QiiiBHi', rid, books.TEMPLATE, books.COLLECT, books.COLLECT, 2, item.position, book)
        read = struct.pack('>Qiiiii448x', rid, books.TEMPLATE, books.USE, books.USE, book, books.FIRST_READ)
        self.assertEqual(decode(books.BOOKS_REPLY, call(homeowner, books.BOOKS, bytes(1))),bytes(16))
        execute(visiting, place, books.GUEST_CANNOT_COLLECT)
        execute(homeowner, read, books.BOOK_NOT_FOUND)
        primary = homeowner.profile['primary'][:]
        saved = store.path.read_bytes()
        with patch('native_inventory_store.atomic_replace', side_effect=OSError('isolated failed collection')):
            execute(homeowner, place, auction.SAVE_FAILED)
        self.assertEqual(store.path.read_bytes(), saved)
        self.assertEqual(homeowner.profile['primary'], primary)
        collected = execute(homeowner, place, 0)
        self.assertNotIn(item, store.state.items)
        self.assertEqual(store.state.legacy_house['bookshelf'], {'collected':[book], 'first_read':[]})
        self.assertEqual(homeowner.profile['primary'], [primary[0]+1,*primary[1:]])
        self.assertEqual(struct.unpack_from('>6f', decode(books.ATTRIBUTES_REPLY,collected)), (1,0,0,0,0,0))
        execute(homeowner, place, books.ALREADY_COLLECTED)
        execute(visiting, read, sharing.NO_PERMISSION)
        grant = struct.pack('>QiiQ', house, sharing.FURNITURE, 1, guest)
        self.assertEqual(decode(sharing.SET_REPLY, call(homeowner, sharing.SET, grant)), struct.pack('>Qi',house,0))
        visible = decode(books.QUERY_REPLY, call(visiting,books.QUERY,struct.pack('>Q',rid)))
        self.assertEqual(struct.unpack_from('>iiiiQi', visible,40), (book,0,0,0,host,0))
        owner_before = store.path.read_bytes()
        guest_balance = guest_store.state.wallets.get('xiuwei',0)
        execute(visiting, read, 0)
        self.assertEqual(guest_store.state.wallets['xiuwei'],guest_balance+50000)
        self.assertEqual(store.path.read_bytes(),owner_before)
        execute(visiting, read, books.ALREADY_READ)
        execute(homeowner, read, 0)
        homeowner.close()
        homeowner, store = enter_role(role)
        self.assertEqual(homeowner.profile['primary'],[primary[0]+1,*primary[1:]])
        self.assertEqual(store.state.legacy_house['bookshelf'],{'collected':[book],'first_read':[book]})
        execute(homeowner,read,books.ALREADY_READ)

        def use(operation):
            return struct.pack('>Qiiiii448x', rid, books.TEMPLATE, books.USE, books.USE, book, operation)

        start = use(books.START_STUDY)
        speed = use(books.ACCELERATE)
        claim = use(books.CLAIM_STUDY)
        guest_primary = visiting.profile['primary'][:]
        execute(visiting, start, 0)
        execute(homeowner, start, books.BOOK_OCCUPIED)
        query = decode(books.QUERY_REPLY, call(homeowner, books.QUERY, struct.pack('>Q',rid)))
        self.assertEqual(struct.unpack_from('>iiQii', query, 28), (1,book,guest,clock[0],1))
        execute(visiting, start, books.ALREADY_STUDYING)
        execute(visiting, claim, books.NO_REWARD)

        basic_points = guest_store.state.wallets['bound_points']
        before = guest_store.path.read_bytes()
        with patch('native_inventory_store.atomic_replace', side_effect=OSError('isolated failed acceleration')):
            execute(visiting, speed, auction.SAVE_FAILED, sequence=11)
        self.assertEqual(guest_store.path.read_bytes(),before)
        execute(visiting, speed, 0, sequence=11)
        self.assertEqual(guest_store.state.wallets['bound_points'],basic_points-100)
        self.assertEqual(guest_store.state.legacy_house['bookshelf']['active_study']['ready'],clock[0]+7200)
        after = guest_store.path.read_bytes()
        execute(visiting, speed, 0, sequence=11)
        self.assertEqual(guest_store.path.read_bytes(),after)
        visiting.close()
        visiting, guest_store = enter_role(visitor)
        self.assertEqual(guest_store.state.wallets['bound_points'],basic_points-100)
        execute(visiting, claim, books.NO_REWARD)
        clock[0] += 7200
        execute(visiting, claim, 0)
        self.assertEqual(visiting.profile['primary'],[guest_primary[0]+1,*guest_primary[1:]])
        self.assertEqual(guest_store.state.legacy_house['bookshelf']['studied'],{str(book):1})
        execute(visiting, claim, books.NOT_STUDYING)

        before_xiuwei = store.state.wallets['xiuwei']
        for stage, span in enumerate((14400,28800,28800,43200),1):
            execute(homeowner, start, 0)
            self.assertEqual(store.state.legacy_house['bookshelf']['active_study']['ready'],clock[0]+span)
            clock[0] += span-1
            execute(homeowner, claim, books.NO_REWARD)
            clock[0] += 1
            execute(homeowner, claim, 0)
            self.assertEqual(store.state.legacy_house['bookshelf']['studied'],{str(book):stage})
        self.assertEqual(store.state.wallets['xiuwei'],before_xiuwei+100000)
        execute(homeowner, start, books.MAX_STUDY_STAGE)
        homeowner.close()
        homeowner, store = enter_role(role)
        self.assertEqual(homeowner.profile['primary'],[primary[0]+5,*primary[1:]])
        self.assertEqual(store.state.legacy_house['bookshelf']['studied'],{str(book):4})

    def test_legacy_dresser_seating_authorizes_and_persists_ink_unlocks(self):
        from copy import deepcopy
        import housing_land_auction as auction
        from housing_land_directory import parcels
        from housing_land_teleport import target
        import housing_legacy_bath as action
        import housing_legacy_dresser as dresser
        import housing_legacy_permissions as sharing
        from housing_legacy_furnishings import catalog, furniture_rid
        from housing_wallpaper import house_styles
        from native_role_store import load_roles
        from static.mall.emulate_empty_actor import CPU, OUTPUT
        from static.test_native_mall import request as buy_request

        ground = 10001
        parcel = next(pid for pid, row in parcels().items() if row == (ground, 0, 3))
        where = target(parcel)
        role = dict(self.session.roles.roles[0], level=160, map_id=ground, map_x=where['x'], map_y=where['y'])
        host = role['actor_id']
        guest, peer = host+91, host+92
        visitor = dict(role, actor_id=guest, name='临时妆台访客')
        save_roles(self.root/'offline_roles.json', [role, visitor, dict(role, actor_id=peer, name='临时金兰同伴')])

        def enter(selected):
            session = self.fresh()
            self.login(session)
            self.select(session, selected)
            store = session.active[2].store
            store.wall_clock = lambda: 1795120000
            session.handle_request(0xD47, partner_request(0xD47, store.actor, struct.pack('>III', ground, 0, 0)))
            return session, store

        home, store = enter(role)
        visiting, visitor_store = enter(visitor)
        house = 0x6c000000000313
        guid = 1234569
        rid = furniture_rid(house, guid)
        template = 1009
        appearance = house_styles()[str(template)]['appearance_id']
        slot = next(s for model, s in catalog()[dresser.TEMPLATE][1] if model == appearance)
        epoch = 1794320000
        minimum, _, duration = auction.terms()[0][parcel]
        key = str(parcel)
        (self.root/auction.WORLD_FILE).write_bytes(auction.encode_world(
            dict(epoch=epoch, lots={key:[host,minimum,epoch,epoch+duration,True]}, refunds={},
                 houses={key:[house,template,3]}, furnishings={key:{slot:[dresser.TEMPLATE,guid,1]}})))
        draft = deepcopy(store.state)
        draft.social['jinlan']['00000000000000ab'] = dict(name='临时金兰', icon=1, level=1, members=[host,guest,peer])
        store._commit(draft)

        def frames(session, mid, body):
            wire = struct.pack('>I', mid)+body
            self.assertEqual(CPU(wire).run(0x3C8B390), (0,len(wire)))
            actor = session.active[2].actor
            return session.handle_request(mid, partner_request(mid, actor, body))

        def out(mid, frames):
            packet, = [p for p in frames if op(p) == mid]
            wire = struct.pack('>I', mid)+packet[12:]
            self.assertEqual(CPU(wire).run(0x3C8B390), (0,len(wire)))
            return packet[12:]

        def pose(dx=0, point=1):
            return struct.pack('>QQiiiiBf', house, rid, point, where['x']+dx, where['y'], where['z'], 0, .5)

        def move(session, mid, code, body=None):
            body = pose() if body is None else body
            packets = frames(session, mid, body)
            self.assertEqual(out(mid+1, packets), struct.pack('>i', code)+body)

        def query(session, code):
            result = out(dresser.QUERY_REPLY, frames(session, action.QUERY, struct.pack('>Q', rid)))
            self.assertEqual(struct.unpack('>iQiiiiiiB', result),
                             (code, rid, dresser.TEMPLATE, 3 if not code else 0, 0, 0, 0, 2, 0))

        query(home, action.WRONG_PHASE)
        move(home, action.ENTER_END, action.WRONG_PHASE)
        self.assertEqual(frames(home, action.ENTER_START, pose(point=2)), [])
        move(home, action.ENTER_START, 0)
        move(home, action.ENTER_END, action.DISTANCE, pose(dx=201))
        move(home, action.ENTER_END, 0, pose(dx=200))
        query(home, 0)
        move(home, action.LEAVE_START, 0, pose(dx=200))
        move(home, action.LEAVE_END, 0, pose(dx=200))
        query(home, action.WRONG_PHASE)

        def grant(kind, actors):
            packed = struct.pack(f'>Qii{len(actors)}Q', house, kind, len(actors), *actors)
            self.assertEqual(out(sharing.SET_REPLY, frames(home, sharing.SET, packed)), struct.pack('>Qi', house, 0))

        grant(sharing.DOOR, (guest,))
        move(visiting, action.ENTER_START, sharing.NO_PERMISSION)
        grant(sharing.FURNITURE, (guest,))
        visitor_before = visitor_store.path.read_bytes()
        move(visiting, action.ENTER_START, 0)
        move(visiting, action.ENTER_END, 0)
        query(visiting, 0)
        grant(sharing.FURNITURE, ())
        query(visiting, sharing.NO_PERMISSION)
        move(visiting, action.LEAVE_START, 0)
        move(visiting, action.LEAVE_END, 0)
        self.assertIsNone(visiting.housing.bath.current)
        self.assertEqual(visitor_store.path.read_bytes(), visitor_before)

        body_type = int.from_bytes(bytes.fromhex(role['model'])[:4], 'big')
        accessory, (hair, _, category, cost) = next(
            (key, row) for key, row in dresser.unlock_rows().items() if row[1:3] == [body_type, 0])
        previous_model = bytes.fromhex(role['model'])
        makeover = bytearray(220)
        makeover[:4] = previous_model[:4]
        for source, size, dest in dresser._MAKEUP_TO_MODEL:
            makeover[source:source + size] = previous_model[dest:dest + size]
        suffix = 140 + 40 * struct.unpack_from('>i', previous_model, 136)[0]
        makeover[100:] = previous_model[suffix + 4:]
        struct.pack_into('>i', makeover, 4, hair)
        struct.pack_into('>3f', makeover, 60, .125, .25, .75)
        native_apply = struct.pack('>Q5iQ220s220s', rid, dresser.TEMPLATE, 5, 3, 99999, 5, rid, makeover, bytes(220))

        def apply(session, code, body=native_apply):
            replies = frames(session, action.EXEC, body)
            result = out(dresser.EXEC_REPLY, replies)
            self.assertEqual(struct.unpack_from('>iQiiiii', result), (code, rid, dresser.TEMPLATE, 5, 3, 99999, 5))
            return replies

        def unlock(session, code, category_id=category):
            request = struct.pack('>Q6i', rid, dresser.TEMPLATE, 4, 4, accessory, 1, category_id)
            replies = frames(session, action.EXEC, request)
            result = out(dresser.EXEC_REPLY, replies)
            self.assertEqual(struct.unpack_from('>iQiiii', result), (code, rid, dresser.TEMPLATE, 4, 4, accessory))
            return replies

        unlock(home, action.WRONG_PHASE)
        unlock(visiting, sharing.NO_PERMISSION)
        apply(home, action.WRONG_PHASE)
        apply(visiting, sharing.NO_PERMISSION)
        move(home, action.ENTER_START, 0)
        move(home, action.ENTER_END, 0)
        apply(home, dresser.INVALID_MODEL)
        unlock(home, dresser.INK_REQUIRED)
        points = store.state.wallets['bound_points']
        results = home.handle_request(0x3A6B, buy_request([(1362, cost+1, 100*(cost+1), 1)], actor=host))
        result, = [packet for packet in results if op(packet) == 0x3A6C]
        self.assertEqual(struct.unpack_from('>i', result, 12)[0], 0)
        self.assertEqual(store.state.wallets['bound_points'], points - 100*(cost+1))
        before = store.path.read_bytes()
        unlock(home, dresser.INVALID_MODEL, 1-category)
        with patch('native_inventory_store.atomic_replace', side_effect=OSError('isolated ink write failure')):
            unlock(home, auction.SAVE_FAILED)
        self.assertEqual(store.path.read_bytes(), before)
        unlocked = unlock(home, 0)
        self.assertEqual(store.state.legacy_house['dresser_unlocks'], [accessory])
        ink, = [item for item in store.state.items if item.template_id == dresser.INK]
        self.assertEqual(ink.count, 1)
        detail = out(dresser.QUERY_REPLY, unlocked)
        self.assertEqual(struct.unpack_from('>iiQiiiB', detail, 28), (1, accessory, host, 0, 0, 2, 0))
        before = store.path.read_bytes()
        unlock(home, dresser.ALREADY_UNLOCKED)
        self.assertEqual(store.path.read_bytes(), before)
        apply(home, dresser.POWDER_REQUIRED)
        vendor, shop, shelf = 0x2000000000123, 3023, 4085
        money = store.state.wallets['bound_silver']
        with patch.object(home.npcs, 'interaction_point', return_value={'template_id': 10108085}):
            opened = home.handle_request(0x37DE, partner_request(0x37DE, host, struct.pack('>BQI', 1, vendor, shop)))
            result, = [packet for packet in opened if op(packet) == 0x37DD]
            self.assertEqual(struct.unpack_from('>i', result, 25)[0], 0)
            bought = home.handle_request(0x37DE, partner_request(0x37DE, host,
                                                        struct.pack('>BQIiI', 2, vendor, shop, shelf, 2)))
            result, = [packet for packet in bought if op(packet) == 0x37DD]
            self.assertEqual(struct.unpack('>i', result[-4:])[0], 0)
        self.assertEqual(store.state.wallets['bound_silver'], money - 200000)
        powder, = [item for item in store.state.items if item.template_id == dresser.POWDER]
        self.assertEqual(powder.count, 2)
        role_before = (self.root/'offline_roles.json').read_bytes()
        inventory_before = store.path.read_bytes()
        invalid_makeover = bytearray(makeover)
        struct.pack_into('>3f', invalid_makeover, 60, float('nan'), .25, .75)
        apply(home, dresser.INVALID_MODEL, native_apply[:36] + invalid_makeover + bytes(220))
        with patch('native_inventory_store.atomic_replace', side_effect=OSError('isolated makeup write failure')):
            apply(home, auction.SAVE_FAILED)
        self.assertEqual((self.root/'offline_roles.json').read_bytes(), role_before)
        self.assertEqual(store.path.read_bytes(), inventory_before)
        from native_inventory_store import atomic_replace

        def interrupt_inventory_write(source, path):
            if Path(path) == store.path:
                raise OSError('isolated partial makeup write')
            return atomic_replace(source, path)

        with patch('native_inventory_store.atomic_replace', side_effect=interrupt_inventory_write):
            pending = frames(home, action.EXEC, native_apply)
            self.assertNotIn(dresser.EXEC_REPLY, [op(packet) for packet in pending])
            self.assertEqual(store.path.read_bytes(), inventory_before)
        replies = home.poll_replies()
        self.assertEqual(struct.unpack_from('>i', out(dresser.EXEC_REPLY, replies))[0], 0)
        sync, = [packet for packet in replies if op(packet) == 0xDA3]
        self.assertEqual(struct.unpack_from('>QBBB', sync, 12), (host, 1, 0, 38))
        model = bytearray(previous_model)
        struct.pack_into('>i', model, 8, hair)
        struct.pack_into('>3f', model, 112, .125, .25, .75)
        self.assertEqual(sync[23:], model)
        cpu = CPU(sync[12:])
        self.assertEqual(cpu.run(0x3ADE570), (0, len(sync)-12))
        self.assertEqual(cpu.read(OUTPUT + 11 + 8, 4), hair)
        self.assertEqual(cpu.read(OUTPUT + 11 + 112, 4), 0x3E000000)
        self.assertEqual(bytes.fromhex(load_roles(self.root/'offline_roles.json')[0]['model']), model)
        self.assertEqual(bytes.fromhex(home.role['model']), model)
        powder, = [item for item in store.state.items if item.template_id == dresser.POWDER]
        self.assertEqual(powder.count, 1)
        inventory_after = store.path.read_bytes()
        apply(home, 0)
        self.assertEqual(store.path.read_bytes(), inventory_after)
        home.close()
        home, store = enter(role)
        self.assertEqual(bytes.fromhex(home.role['model']), model)
        query(home, action.WRONG_PHASE)
        move(home, action.ENTER_START, 0)
        move(home, action.ENTER_END, 0)
        inventory_after = store.path.read_bytes()
        apply(home, dresser.NO_CHANGE)
        self.assertEqual(store.path.read_bytes(), inventory_after)
        detail = out(dresser.QUERY_REPLY, frames(home, action.QUERY, struct.pack('>Q', rid)))
        self.assertEqual(struct.unpack_from('>iiQiiiB', detail, 28), (1, accessory, host, 0, 0, 2, 0))
        self.assertEqual(visitor_store.path.read_bytes(), visitor_before)

    def test_villa_refund_mail_and_owned_land_survive_real_session_reload(self):
        from copy import deepcopy
        from functools import partial
        import family_drunk_mail_protocol as mail
        import housing_villa_auction as auction
        import housing_villa_catalog as catalog
        import housing_villa_protocol as wire
        import native_purchase_store as saves
        from static.mall.test_housing_villa_auction import native

        left = dict(self.session.roles.roles[0], level=100)
        right = dict(left, actor_id=left['actor_id']+96, name='临时别业乙')
        save_roles(self.root/'offline_roles.json', [left, right])
        now = [1795840000]

        def enter(role):
            with patch('native_mall.PurchaseStore', partial(saves.PurchaseStore, wall_clock=lambda: now[0])):
                session = self.fresh()
                self.login(session)
                self.select(session, role)
            return session

        def call(session, mid, body, expected):
            packets = session.handle_request(mid, partner_request(mid, session.role['actor_id'], body))
            return next(p[12:] for p in packets if op(p) == expected)

        a, b = enter(left), enter(right)
        for session in (a, b):
            store = session.active[2].store
            draft = deepcopy(store.state)
            draft.wallets['silver'] = 10_000_000
            store._commit(draft)
        land = next(iter(catalog.local_lands()))
        page = call(a, wire.BROWSE, bytes(30)+struct.pack('>BBi', 0, 0, 1), wire.BROWSE_REPLY)
        self.assertEqual(struct.unpack_from('>iii', page), (128, 1, 13))
        now[0] += 600
        for session, amount in ((a, 500_000), (b, 1_000_000)):
            result = call(session, wire.BID, struct.pack('>QQ', land, amount), wire.BID_REPLY)
            self.assertEqual(struct.unpack_from('>QiQ', result), (land, 0, session.role['actor_id']))
        a = enter(left)
        refund = auction.MAIL_PREFIX+1
        self.assertIn(struct.pack('>Q', refund), call(a, mail.LIST_REQ, bytes(20), mail.LIST_RSP))
        target = struct.pack('>iQQ', mail.MAIL_SOURCE, 0, refund)
        self.assertIn(struct.pack('>iQ', 0, 500_000), call(a, mail.READ_REQ, target, mail.READ_RSP))
        claim = target+struct.pack('>i', mail.CLAIM_MONEY)
        self.assertEqual(struct.unpack('>Qi', call(b, mail.CLAIM_REQ, claim, mail.CLAIM_RSP)), (refund, -1))
        for _ in range(2):
            self.assertEqual(struct.unpack('>Qi', call(a, mail.CLAIM_REQ, claim, mail.CLAIM_RSP)), (refund, 0))
            self.assertEqual(a.active[2].store.state.wallets['silver'], 10_000_000)
        now[0] = auction.world_state(b.active[2].store)['lots'][str(land)][3]
        a, b = enter(left), enter(right)
        for session, count in ((a, 0), (b, 1)):
            actor = session.role['actor_id']
            body = call(session, wire.OWNED_QUERY, struct.pack('>Q', actor), wire.OWNED_REPLY)
            self.assertEqual(native(wire.OWNED_REPLY, body), (0, len(body)))
            self.assertEqual(struct.unpack_from('>iQiii', body),
                             (0 if count else auction.NO_LAND, actor, 0, 0, count))
            if count:
                self.assertEqual(struct.unpack_from('>QQ', body, 24), (land, actor))
        self.assertEqual(b.active[2].store.state.wallets['silver'], 9_000_000)

    def test_owned_villa_enters_samples_surface_edits_and_returns_on_reconnect(self):
        from copy import deepcopy
        from functools import partial
        import housing_villa_auction as auction
        import housing_villa_catalog as catalog
        import housing_villa_protocol as wire
        import native_purchase_store as saves
        from housing_placement_protocol import VILLA_ENTER, VILLA_CREATE, VILLA_MOVE, VILLA_RECYCLE, EntityCreate
        from npc_terrain import TerrainBridge
        from static.mall.test_housing_placement_protocol import native_decode
        from static.mall.test_housing_villa_placement import VillaPlacementTests
        from static.mall.test_housing_villa_auction import native

        role = dict(self.session.roles.roles[0], level=100)
        save_roles(self.root/'offline_roles.json', [role])
        now = [1795840000]
        terrain = TerrainBridge()
        sent = []
        terrain.bind(sent.append)

        def enter():
            with patch('native_mall.PurchaseStore', partial(saves.PurchaseStore, wall_clock=lambda: now[0])):
                session = create_career_handlers(CANDIDATE, lambda *a, **kw: None, terrain=terrain,
                                                partner_record_projection=partner_record_projection)[0]
                self.login(session)
                self.select(session, role)
            return session

        session = enter()
        actor = role['actor_id']
        store = session.active[2].store
        draft = deepcopy(store.state)
        draft.wallets['silver'] = 10_000_000
        draft.furniture = {3021: 3}
        store._commit(draft)
        land = next(iter(catalog.local_lands()))
        auction.world_state(store, open_today=True)
        now[0] += 600
        self.assertEqual(auction.bid(session.active[2], land, 500_000, level=100), 0)
        now[0] = auction.world_state(store)['lots'][str(land)][3]
        origin = session.travel.current_location()
        frame = partner_request(VILLA_ENTER, actor, struct.pack('>QI', land, 123))
        packets = session.handle_request(VILLA_ENTER, frame)
        self.assertEqual(next(p[12:] for p in packets if op(p) == VILLA_ENTER+1), bytes(4))
        self.assertIn(0x3fd, [op(p) for p in packets])
        self.assertEqual(session.travel.location['map_id'], catalog.MAP)
        self.assertEqual(store.state.travel['instance']['phase'], 'loading')
        ack = partner_request(0xd47, actor, struct.pack('>III', catalog.MAP, 0, 0))
        session.handle_request(0xd47, ack)
        self.assertEqual(store.state.travel['instance']['phase'], 'active')
        self.assertEqual(session.housing.villa.poll(session.travel), [])
        sample = dict(kind='npc_player_sample', scene=session.npcs.scene, actor=str(actor), map_id=catalog.MAP,
                      position=[96900, 316944, 11500, 0], physical_position=[96900., 316944., 23000.], z_factor=2)
        self.assertTrue(terrain.receive(sample))
        self.assertEqual(session.housing.villa.poll(session.travel), [])
        query = next(message['payload'] for message in reversed(sent) if message['type'] == 'npc_height_query')
        rows = [dict(point, ok=True, wire_z=11500, physical_z=23000., z_factor=2) for point in query['points']]
        self.assertTrue(terrain.receive(dict(query, kind='npc_height_result', points=rows)))
        synced = session.housing.villa.poll(session.travel)
        self.assertEqual([op(p) for p in synced], [wire.SCENE, wire.BUILDING_SYNC, 0x7211, 0x72c0])
        for packet in synced[:3]:
            decoder = (native_decode if op(packet) in (wire.BUILDING_SYNC, 0x7211) else native)
            self.assertEqual(decoder(op(packet), packet[12:]), (0, len(packet)-12))
        self.assertEqual(struct.unpack_from('>f', synced[0], 48)[0], 23000.)
        self.assertEqual(session.housing.villa.poll(session.travel), [])
        self.assertEqual(session.handle_request(VILLA_ENTER, frame), [])
        item = EntityCreate(0x7500000000000001, 3021, land, (87000., 317000., 23000.),
                            (0., 0., 0., 1.), 0, 10, 0, 0, 0, bytes(4))
        builder = SimpleNamespace(item=item, land=land, actor=actor, assertEqual=self.assertEqual)
        create = VillaPlacementTests.frame(builder, VILLA_CREATE)
        packets = session.handle_request(VILLA_CREATE, create)
        reply = next(p for p in packets if op(p) == VILLA_CREATE+1)
        self.assertEqual(struct.unpack_from('>ii', reply, 12), (7, 0))
        _, rid = struct.unpack_from('>QQ', reply, 24)
        self.assertEqual(store.state.furniture[3021], 2)
        for packet in packets:
            if op(packet) == wire.VERSION_SYNC:
                self.assertEqual(native(op(packet), packet[12:]), (0, len(packet)-12))
        moved = replace(item, rid=rid, position=(88000., 318000., 23000.))
        move = VillaPlacementTests.frame(builder, VILLA_MOVE, rows=(moved,), version=1)
        self.assertEqual(struct.unpack_from('>ii', session.handle_request(VILLA_MOVE, move)[0], 12), (7, 0))
        fresh = enter()
        self.assertIsNone(fresh.active[2].store.state.travel['instance'])
        self.assertEqual(fresh.travel.location, origin)
        self.assertIn(land, auction.owned(fresh.active[2].store))
        import housing_villa_placement as placement
        saved = fresh.active[2].store.state
        self.assertEqual(placement.entities(saved.villa_furniture)[rid].position, moved.position)
        self.assertEqual(saved.furniture[3021], 2)

    def test_unowned_villa_returns_original_errors_without_changing_warehouse(self):
        from copy import deepcopy
        from housing_placement_protocol import (
            VILLA_ACTOR_LAND_QUERY, VILLA_CREATE, VILLA_ENTER, VILLA_MOVE, VILLA_RECYCLE,
            EntityCreate, pack_create_entity,
        )
        from static.mall.test_housing_placement_protocol import LAND, LOCAL, REAL, native_decode, request

        role = self.session.roles.roles[0]
        self.select(self.session, role)
        actor = role['actor_id']
        store = self.session.active[2].store
        proposed = deepcopy(store.state)
        proposed.furniture = {3021: 2}
        store._commit(proposed)
        previous = store.path.read_bytes()
        origin = self.session.travel.location.copy()
        position = (77000., 307400., 10000.)
        rotation = (0., 0., 0., 1.)
        item = EntityCreate(LOCAL, 3021, LAND, position, rotation, 0, 10, 0, 0, 0, bytes(4))
        source = struct.pack('>BHBH', 2, 3021, 0, 1)
        lands = struct.pack('>BQi', 1, LAND, 0)
        create = struct.pack('>2i', 7, 1) + pack_create_entity(item) + source + bytes(6) + lands
        move = struct.pack('>2iQ7fQBBHB4s', 8, 1, REAL, *position, *rotation, LAND, 0, 10, 0, 0, bytes(4))
        recycle = struct.pack('>2iQ', 9, 1, REAL)
        for mid, body, expected in (
            (VILLA_ACTOR_LAND_QUERY, struct.pack('>Q', actor), struct.pack('>iQiii', -7812506, actor, 0, 0, 0)),
            (VILLA_ENTER, struct.pack('>QI', LAND, 123), struct.pack('>i', -7812528)),
            (VILLA_CREATE, create, struct.pack('>iiiB', 7, -7812506, 0, 0)),
            (VILLA_MOVE, move + bytes(4) + lands, struct.pack('>iiB', 8, -7812506, 0)),
            (VILLA_RECYCLE, recycle + bytes(4) + lands, struct.pack('>iiB', 9, -7812506, 0)),
        ):
            with self.subTest(mid=mid):
                self.assertEqual(native_decode(mid, body), (0, len(body)))
                reply, = self.session.handle_request(mid, request(mid, body, actor=actor))
                self.assertEqual((op(reply), reply[12:]), (mid + 1, expected))
                self.assertEqual(native_decode(mid + 1, expected), (0, len(expected)))
                self.assertEqual(self.session.handle_request(mid, request(mid, body[:-1], actor=actor)), [])
                self.assertEqual(self.session.handle_request(mid, request(mid, body, actor=actor + 1)), [])
        self.assertEqual(self.session.travel.location, origin)
        self.assertIsNone(store.state.travel['instance'])
        self.assertEqual(store.state.furniture, {3021: 2})
        self.assertEqual(store.path.read_bytes(), previous)

    def test_sumeru_own_room_enters_exits_and_returns_to_original_position_on_reconnect(self):
        from housing_furniture import SUMERU_DIRECTION, SUMERU_PLANE, SUMERU_ROOM_MAP
        from housing_placement_protocol import (
            SUMERU_ENTER, SUMERU_EXIT, SUMERU_SCHEME_QUERY, enter_reply, exit_reply, owner_sync,
        )
        from static.mall.test_housing_placement_protocol import native_decode

        role = self.session.roles.roles[0]
        self.select(self.session, role)
        actor = role['actor_id']
        store = self.session.active[2].store
        origin = self.session.travel.location.copy()
        balances = store.state.wallets.copy()

        def owned(mid, body, tick):
            return struct.pack('>IIQQI',28+len(body),mid,tick,actor,mid) + body

        def loaded(map_id, tick):
            frame = owned(0xd47, struct.pack('>III',map_id,0,0), tick)
            return self.session.handle_request(0xd47, frame)

        def enter(owner, tick):
            return owned(SUMERU_ENTER, struct.pack('>Q',owner), tick)

        self.assertEqual(self.session.handle_request(SUMERU_ENTER,enter(actor+1,190)),
                         [enter_reply(actor+1,error=-1)])
        owner_query = owned(SUMERU_SCHEME_QUERY, struct.pack('>Q',actor),190)
        reply, = self.session.handle_request(SUMERU_SCHEME_QUERY, owner_query)
        self.assertEqual(op(reply), SUMERU_SCHEME_QUERY+1)
        self.assertEqual(native_decode(op(reply), reply[12:]),(0,len(reply)-12))
        reader = Reader(reply[12:])
        self.assertEqual((reader.number('i'),reader.number('Q'),reader.number('i')),(0,actor,0))
        self.assertEqual(reader.model()[0],bytes.fromhex(role['model']))
        self.assertEqual((reader.number('Q'),reader.number('i'),reader.number('i'),reader.string()),
                         (actor,role['level'],role['career'],role['name'].encode('utf-8')))
        reader.end()
        loaded(origin['map_id'], 191)
        frame = enter(actor,192)
        replies = self.session.handle_request(SUMERU_ENTER, frame)
        self.assertIn(enter_reply(actor), replies)
        self.assertIn(0x3fd, [op(p) for p in replies])
        self.assertEqual(self.session.travel.location['map_id'], SUMERU_ROOM_MAP)
        self.assertEqual(tuple(self.session.travel.location[k] for k in ('x','y','z')),(76586,88656,41857))
        self.assertEqual((self.session.instance_id, store.state.travel['instance']['plane_id']), (actor,SUMERU_PLANE))
        self.assertEqual(self.session.handle_request(SUMERU_ENTER,frame),[])
        self.assertEqual(loaded(origin['map_id'],193),[])
        self.assertEqual(store.state.travel['instance']['phase'],'loading')
        self.assertIn(owner_sync(actor,SUMERU_DIRECTION),loaded(SUMERU_ROOM_MAP,194))
        self.assertEqual(store.state.travel['instance']['phase'],'active')
        self.assertNotIn(owner_sync(actor,SUMERU_DIRECTION),loaded(SUMERU_ROOM_MAP,195))
        replies = self.session.handle_request(SUMERU_EXIT,owned(SUMERU_EXIT,bytes(1),196))
        self.assertIn(exit_reply(), replies)
        self.assertIn(0x3fd, [op(p) for p in replies])
        loaded(origin['map_id'], 197)
        self.assertEqual(self.session.travel.location,origin)
        self.assertIsNone(store.state.travel['instance'])

        self.session.handle_request(SUMERU_ENTER, enter(actor,198))
        loaded(SUMERU_ROOM_MAP,199)
        self.assertEqual(store.state.travel['instance']['phase'],'active')
        reconnect = self.fresh()
        self.login(reconnect)
        self.select(reconnect,role)
        self.assertEqual(reconnect.travel.location,origin)
        self.assertIsNone(reconnect.active[2].store.state.travel['instance'])
        self.assertEqual(reconnect.active[2].store.state.wallets,balances)

    def test_sumeru_placed_furniture_interactions_bind_original_actors_and_clear(self):
        from copy import deepcopy
        from fashion_multi_interact import CLOSE_SYNC, INFO_SYNC, QUERY, QUERY_REPLY
        from housing_placement_protocol import (
            CREATE_ROW, ENTITY_INTERACT, INTERACT_CREATE, SUMERU_CREATE, SUMERU_ENTER, SUMERU_EXIT,
            SUMERU_RECYCLE, furniture_interact_reply, furniture_interact_sync,
        )
        from housing_sumeru_placement import IN_INTERACTION, room_surface
        from static.mall.test_housing_placement_protocol import native_decode

        role = self.session.roles.roles[0]
        self.select(self.session,role)
        actor = role['actor_id']
        store = self.session.active[2].store
        clock = [1000.]
        wall = 1795120000
        store.mono_clock = lambda:clock[0]
        store.wall_clock = lambda:wall
        entries = (
            (3427,306,223726,202114659,202114660,202114661,310124,35),
            (3428,307,223727,202114663,202114664,202114665,310124,35),
            (3431,325,223752,202114686,202114687,202114688,310137,56),
            (3434,324,223751,202114689,202114690,202114691,310136,56),
        )
        stocked = deepcopy(store.state)
        for tid,*_ in entries:
            stocked.furniture[tid] = 1
        store._commit(stocked)

        def send(mid, body, *, owner=actor):
            return self.session.handle_request(mid,partner_request(mid,owner,body))

        def one(packets,mid):
            packet, = [p for p in packets if op(p)==mid]
            return packet

        def checked(packets,mid):
            packet = one(packets,mid)
            self.assertEqual(native_decode(mid,packet[12:]),(0,len(packet)-12))
            return packet

        def cast(spell,target,flow):
            return send(0x172,struct.pack('>IIHBQffQB',spell,spell,flow,1,target,0.,0.,target,0))

        def cleanup(packets,entity,host,buff,marker):
            self.assertIn(furniture_interact_sync(entity,0),packets)
            self.assertIn(struct.pack('>Q',host),[p[12:] for p in packets if op(p)==0x597])
            self.assertEqual(one(packets,CLOSE_SYNC)[16:24],struct.pack('>Q',host))
            self.assertIn((actor,1,marker,buff),
                          [struct.unpack('>QiII',p[12:]) for p in packets if op(p)==0x162])

        self.assertEqual(one(send(INTERACT_CREATE,struct.pack('>Q',123)), INTERACT_CREATE+1),
                         furniture_interact_reply(123,error=-7820516))
        self.assertIn(0x3554,[op(p) for p in send(SUMERU_ENTER,struct.pack('>Q',actor))])
        send(0xd47,struct.pack('>III',10071,0,0))
        floor = room_surface(actor).rid
        rows = [
            CREATE_ROW.pack(0x7200000000030000+i,tid,floor,67140.+100*i,100910.,42366.,
                            0.,0.,0.,1.,0,10,0,0,0,bytes(4))
            for i,(tid,*_) in enumerate(entries)
        ]
        create_body=struct.pack('>i',4)+b''.join(rows)+bytes(4)
        placed = send(SUMERU_CREATE,create_body)
        self.assertEqual(store.state.achievements['counters']['1644'],4)
        self.assertEqual(store.state.achievements['counters']['1772'],4)
        self.assertEqual(send(SUMERU_CREATE,create_body),[one(placed,SUMERU_CREATE+1)])
        self.assertEqual(store.state.achievements['counters']['1644'],4)
        self.assertEqual(store.state.achievements['counters']['1772'],4)
        placement_rids = [r for _,r in struct.iter_unpack('>QQ',one(placed,SUMERU_CREATE+1)[20:])]
        original = store.path.read_bytes()
        hosts = set()
        self.assertEqual(one(send(INTERACT_CREATE,struct.pack('>Q',placement_rids[0])),INTERACT_CREATE+1),
                         furniture_interact_reply(placement_rids[0],error=-120008))
        self.assertIn(0x17d,[op(p) for p in cast(entries[0][4],0,401)])

        for i, (entry, rid) in enumerate(zip(entries,placement_rids)):
            tid, kind, npc_tid, entry_skill, client_skill, server_skill, buff, seconds = entry
            send(0xc,struct.pack('>iiiB',67140+100*i,100910,42366,0))
            self.assertEqual(send(INTERACT_CREATE,struct.pack('>Q',rid),owner=actor+1),[])
            visual = one(cast(entry_skill,rid,410+i),0x15f)
            self.assertEqual(struct.unpack_from('>I',visual,12)[0],entry_skill)
            self.assertEqual(native_decode(INTERACT_CREATE,struct.pack('>Q',rid)),(0,8))
            opened = send(INTERACT_CREATE,struct.pack('>Q',rid))
            self.assertEqual(checked(opened,INTERACT_CREATE+1),furniture_interact_reply(rid))
            bind = checked(opened,ENTITY_INTERACT)
            count, entity, selector, host = struct.unpack('>iQiQ',bind[12:])
            self.assertEqual((count,entity,selector),(1,rid,1))
            self.assertNotIn(host,hosts)
            hosts.add(host)
            spawn = one(opened,0x58d)[12:]
            self.assertEqual(struct.unpack_from('>Q',spawn,0x2e)[0],host)
            name_length, = struct.unpack_from('>I',spawn,0x36)
            self.assertEqual(struct.unpack_from('>i',spawn,0x3a+name_length)[0],npc_tid)
            room = one(opened,INFO_SYNC)
            self.assertEqual(struct.unpack_from('>I4Q',room,12),(kind,host,actor,host,0))
            self.assertEqual(struct.unpack_from('>i',room,232)[0],wall+seconds)
            self.assertEqual(send(INTERACT_CREATE,struct.pack('>Q',rid)),[furniture_interact_reply(rid)])
            self.assertEqual(one(send(QUERY,struct.pack('>Q',host)),QUERY_REPLY)[16:],room[12:])
            denied = send(SUMERU_RECYCLE,struct.pack('>iQi',1,rid,0))
            self.assertEqual(struct.unpack_from('>i',one(denied,SUMERU_RECYCLE+1),12), (IN_INTERACTION,))
            self.assertIn(0x17d,[op(p) for p in cast(client_skill,host+1,421+i)])

            joined = cast(client_skill,host,430+i)
            cast_result = one(joined,0x15f)
            self.assertEqual(struct.unpack_from('>I',cast_result,12)[0],server_skill)
            self.assertEqual(struct.unpack_from('>Q',cast_result,33)[0],host)
            self.assertEqual(struct.unpack_from('>I4Q',one(joined,INFO_SYNC),12),(kind,host,actor,host,actor))
            _, _, value, _, marker = struct.unpack_from('>QiIQI',one(joined,0x161),12)
            self.assertEqual(value,buff)
            self.assertEqual([op(p) for p in cast(client_skill,host,444+i)],[INFO_SYNC])
            self.assertEqual(store.path.read_bytes(),original)
            if i == 0:
                clock[0] += seconds - .25
                self.assertNotIn(CLOSE_SYNC,[op(p) for p in self.session.poll_replies()])
                clock[0] += .25
                cleanup(self.session.poll_replies(),rid,host,buff,marker)
            elif i == 1:
                cleanup(send(0x1a4,struct.pack('>IIH',buff,marker,0)),rid,host,buff,marker)
            elif i == 2:
                send(0xc,struct.pack('>iiiB',69000,100910,42366,0))
                cleanup(self.session.poll_replies(),rid,host,buff,marker)
            else:
                packets = send(SUMERU_EXIT,bytes(1))
                self.assertIn(0x3583,[op(p) for p in packets])
                cleanup(packets,rid,host,buff,marker)
            self.assertIsNone(self.session.housing.interaction.entity)
        self.assertEqual(store.state.furniture,dict.fromkeys((r[0] for r in entries),0))
        self.assertEqual(len(store.state.sumeru_furniture['entities']),4)

    def test_retired_membership_vouchers_sell_for_original_bound_points(self):
        import copy
        from housing_deed_exchange import NPC, SHOP, original
        from money_protocol import BOUND_POINTS
        from native_items import item_wire
        from native_purchase_store import MAX_MONEY, Offer
        from native_world_npcs import npc_actor_id
        from static.mall.emulate_empty_actor import CPU
        from static.test_native_mall import request as buy_request

        role = self.session.roles.roles[0]
        actor = role['actor_id']
        self.select(self.session, role)
        mall = self.session.active[2]
        store = mall.store
        expected = {9554002: 1350, 9554003: 4050, 9554004: 16200}
        start_wallets = dict(store.state.wallets)
        spend = mall.consume()
        draft = copy.deepcopy(store.state)
        for template in expected:
            store._deliver(draft, Offer('fixture.retired-member', template, 1, 'points', 0, 0), 1)
        store._commit(draft)
        mall._restore()

        def send(tick, body):
            raw = struct.pack('>IIIIQI', 28 + len(body), 0x37de, 0, tick, actor, 0x37de) + body
            return self.session.handle_request(0x37de, raw)

        def sale_reply(packets, result):
            packet = next(p for p in packets if op(p) == 0x37dd and p[12] == 3)
            self.assertEqual(struct.unpack_from('>i', packet, 29)[0], result)
            return packet

        world = self.session.npcs
        map_id = 10010
        point = original()['points'][str(map_id)]['point']
        world._select_resource(map_id)
        world.map_id, world.ready = map_id, True
        npc = npc_actor_id(map_id, point['instance_id'])
        position = (*point['position'].values(), 300, 0)
        world.visible = {npc}
        world.position = position
        world.height_details = {str(point['instance_id']): dict(physical_z=300, z_factor=1)}
        self.assertEqual(world.interaction_point(npc)['template_id'], NPC)

        original_items = {item.template_id: item for item in store.state.items if item.template_id in expected}
        self.assertEqual(set(original_items), set(expected))
        saved = store.path.read_bytes()
        old_products = ((3, 980, 0), (116, 1280, 1), (115, 2800, 0), (119, 3500, 1), (118, 9980, 0))
        for product, price, currency in old_products:
            raw = buy_request([(product, 1, price, currency)], tick=product, actor=actor)
            packet = next(p for p in self.session.handle_request(0x3a6b, raw) if op(p) == 0x3a6c)
            self.assertLess(struct.unpack_from('>i', packet, 12)[0], 0)
            self.assertEqual(store.path.read_bytes(), saved)

        first = struct.pack('>BQIIB', 3, npc, 2, original_items[9554002].position, 0)
        sale_reply(send(599, first), -1)
        self.assertEqual(store.path.read_bytes(), saved)
        opened, = send(600, struct.pack('>BQI', 1, npc, SHOP))
        self.assertEqual(struct.unpack_from('>i', opened, 25)[0], 0)
        world.position = (position[0] + 301, *position[1:])
        sale_reply(send(601, first), -1)
        world.position = position
        with patch('native_inventory_store.atomic_replace', side_effect=OSError('fixture sale write failure')):
            with self.assertRaisesRegex(OSError, 'fixture sale write failure'):
                send(601, first)
        self.assertEqual(store.path.read_bytes(), saved)

        capped = copy.deepcopy(store.state)
        capped.wallets['bound_points'] = MAX_MONEY - 1349
        store._commit(capped)
        capped_save = store.path.read_bytes()
        sale_reply(send(601, first), -1)
        self.assertEqual(store.path.read_bytes(), capped_save)
        capped = copy.deepcopy(store.state)
        capped.wallets['bound_points'] = start_wallets['bound_points']
        store._commit(capped)

        balance = start_wallets['bound_points']
        for tick, (template, value) in enumerate(expected.items(), 601):
            item = original_items[template]
            request = struct.pack('>BQIIB', 3, npc, 2, item.position, 0)
            packets = send(tick, request)
            packet = sale_reply(packets, 0)
            self.assertEqual(packet[33:-2], item_wire(item))
            self.assertEqual(CPU(packet[13:]).run(0x3a64c10), (0, len(packet) - 13))
            balance += value
            money = next(p for p in packets if op(p) == 0x6cd)
            self.assertEqual(struct.unpack_from('>Q', money, 20 + 8 * BOUND_POINTS)[0], balance)
            self.assertNotIn(item, store.state.items)
            saved = store.path.read_bytes()
            sale_reply(send(tick, request), 0)
            self.assertEqual(store.path.read_bytes(), saved)

        cold = self.fresh()
        self.login(cold)
        self.select(cold, role)
        current = cold.active[2]
        self.assertEqual(current.store.state.wallets, dict(start_wallets, bound_points=balance))
        self.assertEqual(current.consume(), spend)
        self.assertFalse(any(item.template_id in expected for item in current.store.state.items))

    def test_house_deeds_exchange_for_original_bound_materials_at_both_city_npcs(self):
        from collections import Counter
        from copy import deepcopy
        from housing_deed_exchange import FUNCTION, NPC, SHOP, original
        from housing_deed_item import HOUSE_BY_DEED, SUBTYPE
        from native_items import item_wire
        from native_purchase_store import Offer
        from native_world_npcs import npc_actor_id
        from static import test_native_gifts as gift_wire
        from static.mall.emulate_empty_actor import CPU, OUTPUT

        role = dict(self.session.roles.roles[0], career=5, level=160)
        save_roles(self.root/'offline_roles.json', [role])
        session = self.fresh()
        self.login(session)
        self.select(session, role)
        actor = role['actor_id']
        mall = session.active[2]
        store = mall.store
        deeds = (574101, 574102, 574103, 574201, 574202, 574203, 574301, 574302, 574303)
        balances = dict(store.state.wallets)
        materials = ((48, 72), (90, 135), (180, 270), (18, 27), (27, 41),
                     (36, 54), (6, 9), (9, 14), (12, 18))
        draft = deepcopy(store.state)
        for index, deed in enumerate((*deeds, deeds[-1])):
            guid = draft.next_guid
            store._deliver(draft, Offer('fixture.historical-deed', deed, 1, 'points', 0, 0), 1)
            if index:
                slot, item = next((slot, item) for slot, item in enumerate(draft.items) if item.guid == guid)
                extension = dict(house_tid=HOUSE_BY_DEED[deed], fs_level=2, created_at=1795120000,
                                 forbid_seconds=86400 if index == len(deeds) else 0)
                draft.items[slot] = replace(item, subtype=SUBTYPE, house_deed=extension)
                native = CPU(item_wire(draft.items[slot]))
                self.assertEqual(native.run(0x392b8e0), (0, 71))
                self.assertEqual(native.read(OUTPUT+0x52,4), extension['house_tid'])
                self.assertEqual(native.read(OUTPUT+0x56,1), extension['fs_level'])
                self.assertEqual(native.read(OUTPUT+0x5f,4), extension['created_at'])
                self.assertEqual(native.read(OUTPUT+0x63,4), extension['forbid_seconds'])
        store._commit(draft)
        session = self.fresh()
        self.login(session)
        self.select(session, role)
        world = session.npcs
        mall = session.active[2]
        store = mall.store
        self.assertEqual(store.state.items, draft.items)
        sequence = 920

        def request(body):
            return session.handle_request(0x37de, partner_request(0x37de, actor, body))

        def trade_error(packets):
            result = next(p for p in packets if op(p) == 0x37dd and p[12] == 2)
            return int.from_bytes(result[-4:], 'big', signed=True)

        def stock():
            counts = Counter()
            for item in store.state.items:
                counts[item.template_id, item.flags] += item.count
            return counts

        def next_to_npc(map_id):
            source = original()['points'][str(map_id)]['point']
            world._select_resource(map_id)
            world.map_id, world.ready = map_id, True
            npc = npc_actor_id(map_id, source['instance_id'])
            world.visible = {npc}
            world.position = (*source['position'].values(), 300, 0)
            world.height_details = {str(source['instance_id']): dict(physical_z=300, z_factor=1)}
            self.assertEqual(world.interaction_point(npc)['template_id'], NPC)
            self.assertIn(FUNCTION, world.functions['npcs'][str(NPC)]['unconditional_roots'])
            return npc

        results = Counter()
        for index, (deed, (wood, stone)) in enumerate(zip(deeds, materials, strict=True)):
            if index in (0, 5):
                npc = next_to_npc(10010 if index == 0 else 10012)
                opened = request(struct.pack('>BQI', 1, npc, SHOP))
                self.assertEqual(int.from_bytes(opened[0][25:29], 'big', signed=True), 0)
                self.assertEqual([s.shelf_id for s in session.npc_shops._stocks(SHOP)], list(range(3971, 3980)))
            shelf, template = 3971+index, 2490023+index
            body = struct.pack('>BQIiI', 2, npc, SHOP, shelf, 1)
            buy = struct.pack('>IIQQI', 28+len(body), 0x37de, sequence, actor, 0x37de)+body
            sequence += 1
            bought = session.handle_request(0x37de, buy)
            self.assertEqual(trade_error(bought), 0)
            saved = store.path.read_bytes()
            repeats = session.handle_request(0x37de, buy)
            self.assertEqual(trade_error(repeats), 0)
            self.assertEqual(store.path.read_bytes(), saved)
            self.assertEqual(stock()[(deed, 0)], int(deed==deeds[-1]))
            box = next(i for i in store.state.items if i.template_id == template)
            self.assertEqual((box.count, box.flags), (1, 1))
            self.assertEqual(gift_wire.error(session.handle_request(0x3e80,
                             gift_wire.request(sequence, box.position, actor))), 0)
            sequence += 1
            results.update({(550001, 1): wood, (550011, 1): stone})
            self.assertEqual({k: stock()[k] for k in results}, results)
        self.assertEqual(store.state.wallets, balances)
        before = store.path.read_bytes()
        self.assertNotEqual(trade_error(request(struct.pack('>BQIiI', 2, npc, SHOP, 3979, 1))), 0)
        self.assertEqual(store.path.read_bytes(), before)
        world.position = (0, 0, 0, 0)
        self.assertNotEqual(int.from_bytes(request(struct.pack('>BQI', 1, npc, SHOP))[0][25:29],
                                           'big', signed=True), 0)
        self.assertEqual(store.path.read_bytes(), before)
        reopened = self.fresh()
        self.login(reopened)
        self.select(reopened, role)
        reloaded = reopened.active[2].store
        self.assertEqual({item.guid: item for item in reloaded.state.items},
                         {item.guid: item for item in store.state.items})
        self.assertEqual(reloaded.state.receipts, store.state.receipts)
        self.assertEqual(reloaded.state.wallets, store.state.wallets)

    def test_all_four_home_pack_materials_can_be_used_in_original_furniture_recipes(self):
        from copy import deepcopy
        from housing_furniture import warehouse_packet
        from static import test_native_gifts as gift_wire, test_native_mall as mall_wire

        role = dict(self.session.roles.roles[0], career=5, level=160)
        save_roles(self.root/'offline_roles.json', [role])
        session = self.fresh()
        self.login(session)
        self.select(session, role)
        mall = session.active[2]
        store = mall.store
        material_ids = (550001, 550002, 550011, 550012)
        recipes = (3619, 3707, 3601)
        points = store.state.wallets['points']
        order = mall_wire.request([(4861, 1, 480, 0), (4862, 1, 480, 0)], tick=600, actor=role['actor_id'])
        result = next(p for p in session.handle_request(0x3a6b, order) if op(p) == 0x3a6c)
        self.assertEqual(struct.unpack_from('>i', result, 12)[0], 0)
        self.assertEqual(store.state.wallets['points'], points-960)
        session.gifts.randbelow = lambda total: total-1
        for tick, tid in enumerate((2490610, 2490611), 601):
            box = next(i for i in store.state.items if i.template_id == tid)
            use = gift_wire.request(tick, box.position, role['actor_id'])
            self.assertEqual(gift_wire.error(session.handle_request(0x3e80, use)), 0)
        self.assertEqual({i.template_id:(i.count, i.flags) for i in store.state.items if i.template_id in material_ids},
                         dict.fromkeys(material_ids, (10, 0)))
        state = deepcopy(store.state)
        state.furniture.update(dict.fromkeys(recipes, 0))
        state.wallets.update(bound_silver=3800, silver=0)
        store._commit(state)
        mall._restore()

        body = struct.pack('>7IB', len(recipes), *recipes, 1, 1, 1, 0)
        packet = partner_request(0x7279, role['actor_id'], body)
        replies = session.handle_request(0x7279, packet)
        result = next(p for p in replies if op(p) == 0x727a)
        self.assertEqual(struct.unpack_from('>i', result, 12)[0], 0)
        self.assertIn(warehouse_packet(dict.fromkeys(recipes, 1), full=False), replies)
        self.assertEqual({item.template_id: item.count for item in store.state.items
                          if item.template_id in material_ids},
                         {550001: 6, 550002: 7, 550011: 6, 550012: 8})
        self.assertEqual(store.state.wallets['bound_silver'], 0)

        reopened = self.fresh()
        self.login(reopened)
        self.select(reopened, role)
        reloaded_store = reopened.active[2].store
        self.assertEqual({item.guid: item for item in reloaded_store.state.items},
                         {item.guid: item for item in store.state.items})
        self.assertEqual(reloaded_store.state.wallets, store.state.wallets)
        self.assertEqual(reloaded_store.state.furniture, store.state.furniture)

    def test_paid_estate_books_grant_placeable_dressers_that_survive_reload(self):
        from copy import deepcopy
        from fashion_multi_interact import CLOSE_SYNC, INFO_SYNC, QUERY, QUERY_REPLY
        from housing_furniture import warehouse_packet
        from housing_placement_protocol import (
            CREATE_ROW, MOVE_ROW, ENTITY_ADD, ENTITY_INTERACT, INTERACT_CREATE, SUMERU_CREATE,
            SUMERU_ENTER, SUMERU_MOVE, SUMERU_RECYCLE, furniture_interact_reply, furniture_interact_sync,
        )
        from housing_sumeru_placement import IN_INTERACTION, room_surface
        from native_buff_protocol import BUFF_REMOVE_REQUEST, build_buff_add, build_buff_remove
        from static import test_native_gifts as gift_wire, test_native_mall as mall_wire
        from static.mall.test_housing_placement_protocol import native_decode
        import achievement_protocol

        role = dict(self.session.roles.roles[0], career=5, level=160)
        role['model'] = '00000001' + role['model'][8:]
        save_roles(self.root/'offline_roles.json', [role])
        session = self.fresh()
        self.login(session)
        self.select(session, role)
        store = session.active[2].store
        actor = role['actor_id']
        floor = room_surface(actor)

        def send(mid, body):
            return session.handle_request(mid, partner_request(mid, actor, body))

        def one(packets, mid):
            reply, = [packet for packet in packets if op(packet) == mid]
            return reply

        def enter_room():
            entered = send(SUMERU_ENTER, struct.pack('>Q', actor))
            self.assertEqual(struct.unpack_from('>i', one(entered, SUMERU_ENTER+1), 12), (0,))
            return send(0xd47, struct.pack('>III', 10071, 0, 0))

        def cast(spell, target, flow):
            return send(0x172, struct.pack('>IIHBQffQB', spell, spell, flow, 1, target, 0., 0., target, 0))

        points, score = (store.state.wallets[key] for key in ('points', 'score'))
        order = mall_wire.request([(9476, 1, 24800, 0), (9675, 1, 200000, 2)], tick=901, actor=actor)
        purchased = session.handle_request(0x3a6b, order)
        self.assertEqual(struct.unpack_from('>i', one(purchased, 0x3a6c), 12), (0,))
        self.assertEqual(store.state.wallets['points'], points-24800)
        self.assertEqual(store.state.wallets['score'], score-200000)
        for tick, tid in enumerate((182483, 182460, 182485, 182469), 902):
            book = next(i for i in store.state.items if i.template_id == tid)
            used = session.handle_request(0x3e80, gift_wire.request(tick, book.position, actor))
            self.assertEqual(gift_wire.error(used), 0, tid)
            self.assertNotIn(tid, {i.template_id for i in store.state.items})
        dressers = (2214, 2218, 2219)
        self.assertEqual({tid: store.state.furniture[tid] for tid in dressers}, dict.fromkeys(dressers, 1))

        enter_room()
        rows = [
            CREATE_ROW.pack(0x7200000000030100+i, tid, floor.rid, 67140.+80*i, 100910., 42366.,
                            0., 0., 0., 1., 0, 10, 0, 0, 0, bytes(4))
            for i, tid in enumerate(dressers)
        ]
        create_body = struct.pack('>i', len(rows))+b''.join(rows)+bytes(4)
        before_placement = store.path.read_bytes()
        with patch.object(store, '_commit', side_effect=OSError('sumeru dresser write failed')):
            with self.assertRaisesRegex(OSError, 'sumeru dresser write failed'):
                send(SUMERU_CREATE, create_body)
        self.assertEqual(store.path.read_bytes(), before_placement)
        self.assertEqual({tid: store.state.furniture[tid] for tid in dressers}, dict.fromkeys(dressers, 1))
        self.assertFalse(store.state.sumeru_furniture.get('entities'))
        self.assertNotIn('1684', store.state.achievements.get('counters', {}))

        placed = send(SUMERU_CREATE, create_body)
        reply = one(placed, SUMERU_CREATE+1)
        self.assertEqual(native_decode(SUMERU_CREATE+1, reply[12:]), (0, len(reply)-12))
        self.assertEqual(struct.unpack_from('>ii', reply, 12), (0, len(rows)))
        saved_ids = [rid for _, rid in struct.iter_unpack('>QQ', reply[20:])]
        self.assertEqual({tid: store.state.furniture[tid] for tid in dressers}, dict.fromkeys(dressers, 0))
        self.assertEqual(store.state.achievements['counters']['1684'], len(dressers))
        progress = session.achievements.sync(force=True)
        self.assertIn(achievement_protocol.build_requirement_value(1684, len(dressers)), progress)
        self.assertEqual(send(SUMERU_CREATE, create_body), [reply])
        self.assertEqual(store.state.achievements['counters']['1684'], len(dressers))

        old_save = deepcopy(store.state)
        old_save.achievements['counters'].pop('1684')
        store._commit(old_save)

        session = self.fresh()
        self.login(session)
        self.select(session, role)
        reloaded = session.active[2].store
        self.assertEqual(reloaded.state.wallets, store.state.wallets)
        self.assertEqual(reloaded.state.sumeru_furniture, store.state.sumeru_furniture)
        packets = enter_room()
        scene = one(packets, ENTITY_ADD)
        self.assertEqual(native_decode(ENTITY_ADD, scene[12:]), (0, len(scene)-12))
        self.assertEqual(struct.unpack_from('>i', scene, 12), (1+len(rows),))
        scene_rows = [CREATE_ROW.unpack_from(scene, 16+i*CREATE_ROW.size) for i in range(1, 1+len(rows))]
        self.assertEqual({row[0]: row[1:3] for row in scene_rows},
                         {rid: (tid, floor.rid) for rid, tid in zip(saved_ids, dressers)})
        self.assertNotIn('1684', reloaded.state.achievements['counters'])
        move_row = MOVE_ROW.pack(saved_ids[0], 67140., 100910., 42366., 0., 0., 0., 1.,
                                 floor.rid, 0, 10, 0, 0, bytes(4))
        moved = send(SUMERU_MOVE, struct.pack('>i', 1)+move_row+bytes(4))
        self.assertEqual(struct.unpack_from('>i', one(moved, SUMERU_MOVE+1), 12), (0,))
        self.assertEqual(reloaded.state.achievements['counters']['1684'], len(dressers))
        self.assertIn(achievement_protocol.build_requirement_value(1684, len(dressers)),
                      session.achievements.sync(force=True))
        self.assertIn(warehouse_packet(reloaded.state.furniture, full=True,
                                      room_placements=dict.fromkeys(dressers, 1)), packets)
        self.assertEqual(one(send(INTERACT_CREATE, struct.pack('>Q', saved_ids[0])), INTERACT_CREATE+1),
                         furniture_interact_reply(saved_ids[0], error=-120008))
        for i, rid in enumerate(saved_ids):
            send(0xc, struct.pack('>iiiB', 67140+80*i, 100910, 42366, 0))
            saved_layout = reloaded.path.read_bytes()
            entry = one(cast(202117001, rid, 920+i*4), 0x15f)
            self.assertEqual(struct.unpack_from('>I', entry, 12), (202117001,))
            create = struct.pack('>Q', rid)
            active_model = session.travel.role['model']
            session.travel.role['model'] = '00000000'+active_model[8:]
            self.assertEqual(one(send(INTERACT_CREATE, create), INTERACT_CREATE+1),
                             furniture_interact_reply(rid, error=-120008))
            session.travel.role['model'] = active_model
            opened = send(INTERACT_CREATE, create)
            self.assertEqual(one(opened, INTERACT_CREATE+1), furniture_interact_reply(rid))
            bound = one(opened, ENTITY_INTERACT)
            count, entity, selector, host = struct.unpack('>iQiQ', bound[12:])
            self.assertEqual((count, entity, selector), (1, rid, 1))
            self.assertEqual(native_decode(ENTITY_INTERACT, bound[12:]), (0, len(bound)-12))
            self.assertEqual(send(INTERACT_CREATE, create), [furniture_interact_reply(rid)])
            self.assertIn(0x17d, [op(p) for p in cast(202117002, host+1, 921+i*4)])
            seated = cast(202117002, host, 922+i*4)
            self.assertEqual(struct.unpack_from('>I', one(seated, 0x15f), 12), (202117003,))
            current = one(seated, INFO_SYNC)
            self.assertEqual(struct.unpack_from('>I4Q', current, 12), (163, host, actor, host, actor))
            buff = one(seated, 0x161)
            instance, = struct.unpack_from('>I', buff, 36)
            self.assertEqual(buff, build_buff_add(actor, 310036, host, instance, 0,
                                                 statuses=((54,1),(12,1)), run_forever=True))
            self.assertEqual(one(send(QUERY, struct.pack('>Q', host)), QUERY_REPLY)[16:], current[12:])
            denied = send(SUMERU_RECYCLE, struct.pack('>iQi', 1, rid, 0))
            self.assertEqual(struct.unpack_from('>i', one(denied, SUMERU_RECYCLE+1), 12), (IN_INTERACTION,))
            if i==0:
                left = send(BUFF_REMOVE_REQUEST, struct.pack('>IIH', 310036, instance, 0))
            else:
                left = cast(202117004, actor, 923+i*4)
            self.assertEqual(struct.unpack_from('>I', one(left, 0x15f), 12), (202117004,))
            self.assertEqual(one(left, CLOSE_SYNC)[16:24], struct.pack('>Q', host))
            self.assertIn(furniture_interact_sync(rid, 0), left)
            self.assertIn(build_buff_remove(actor, 310036, instance), left)
            self.assertEqual(reloaded.path.read_bytes(), saved_layout)
        recycled = send(SUMERU_RECYCLE, struct.pack(f'>i{len(rows)}Qi', len(rows), *saved_ids, 0))
        self.assertEqual(struct.unpack_from('>i', one(recycled, SUMERU_RECYCLE+1), 12), (0,))
        self.assertEqual({tid: reloaded.state.furniture[tid] for tid in dressers}, dict.fromkeys(dressers, 1))

    def test_housing_blueprint_unlock_and_craft_through_role_coordinator(self):
        import copy
        import json
        from housing_furniture import BLUEPRINTS, RECIPES, warehouse_packet
        from housing_placement_protocol import (
            CREATE_ROW, MOVE_ROW, ENTITY_ADD, ENTITY_MOVE, ENTITY_REMOVE,
            SUMERU_CREATE, SUMERU_ENTER, SUMERU_MOVE, SUMERU_RECYCLE, SUMERU_WAREHOUSE,
        )
        from housing_sumeru_placement import (
            INVALID_PARENT, INVALID_POSITION, NOT_LOADED, ROOM_FULL, WAREHOUSE_SHORTAGE, room_surface,
        )
        from static.mall.test_housing_placement_protocol import native_decode

        role = dict(self.session.roles.roles[0], career=5, level=160)
        save_roles(self.root/'offline_roles.json', [role])
        session = self.fresh()
        self.login(session)
        self.select(session, role)
        store = session.active[2].store
        actor = role['actor_id']
        state = copy.deepcopy(store.state)
        free_slots = (p for p in range(state.bag_slots) if (2,p) not in session.active[2].items.bag.items)
        items = {**{tid: 2 if tid == 182589 else 1 for tid in BLUEPRINTS},
                 550003: 16, 550013: 72, 550002: 8}
        for tid, count in items.items():
            state.items.append(NormalItem(tid, state.next_guid, count=count,
                                          position=next(free_slots), flags=1))
            state.next_guid += 1
        state.wallets.update(bound_silver=13000, silver=4000)
        store._commit(state)
        legacy = json.loads(store.path.read_bytes())
        self.assertNotIn('furniture', legacy)
        legacy['version'] = 102
        legacy.pop('achievements',None)
        store.path.write_text(json.dumps(legacy, ensure_ascii=False), encoding='utf-8')
        session = self.fresh()
        self.login(session)
        entry = self.select(session, role)
        store = session.active[2].store
        self.assertIn(warehouse_packet({}, full=True), entry)

        def send(mid, body):
            return session.handle_request(mid, partner_request(mid, actor, body))

        def use(blueprint, callback):
            item = next(i for i in store.state.items if i.template_id == blueprint)
            return struct.pack('>BBHBIHHHi', 3, 2, item.position, 0, 0, 1, 0, 0, callback)

        def code(packets, mid):
            reply = next(p for p in packets if op(p) == mid)
            return struct.unpack_from('>i', reply, 13 if mid == 0x3e81 else 12)[0]

        create_one = struct.pack('>IIIB', 1, 3021, 1, 0)
        saved = store.path.read_bytes()
        self.assertEqual(code(send(0x7279, create_one), 0x727a), -1)
        request_body = use(182589, 1)
        here = session.travel.location
        session.travel.location = dict(here, map_id=10071)
        self.assertEqual(code(send(0x3e80, request_body), 0x3e81), -120008)
        session.travel.location = here
        with patch.object(store, '_commit', side_effect=OSError('test disk failure')):
            self.assertEqual(code(send(0x3e80, request_body), 0x3e81), -120008)
        self.assertEqual(store.path.read_bytes(), saved)
        self.assertEqual(store.state.furniture, {})

        session.travel.location = dict(here, map_id=10037)
        for index, (blueprint, tid) in enumerate(BLUEPRINTS.items(), start=1):
            packets = send(0x3e80, use(blueprint, index))
            self.assertEqual(code(packets, 0x3e81), 0)
            self.assertEqual(code(packets, 0x7278), 0)
            self.assertIn(warehouse_packet({tid: 0}, full=False), packets)
        session.travel.location = here
        self.assertEqual(store.state.furniture, dict.fromkeys(RECIPES, 0))
        self.assertEqual(next(i for i in store.state.items if i.template_id == 182589).count, 1)
        saved = store.path.read_bytes()
        self.assertEqual(code(send(0x3e80, request_body), 0x3e81), 0)
        self.assertEqual(code(send(0x3e80, use(182589, 123)), 0x3e81), -120008)
        self.assertEqual(store.path.read_bytes(), saved)
        self.assertEqual(send(0x72bf, bytes(11)), [warehouse_packet(store.state.furniture, full=True)])

        ids = tuple(RECIPES)
        craft = struct.pack(f'>{1+2*len(ids)}IB', len(ids), *ids, *([1]*len(ids)), 0)
        self.assertEqual(code(send(0x7279, create_one[:-1]+bytes([1])), 0x727a), -1)
        with patch.object(store, '_commit', side_effect=OSError('test disk failure')):
            self.assertEqual(code(send(0x7279, craft), 0x727a), -1)
        self.assertEqual(store.path.read_bytes(), saved)
        self.assertTrue(all(qty == 0 for qty in store.state.furniture.values()))

        packets = send(0x7279, craft)
        self.assertEqual(code(packets, 0x727a), 0)
        self.assertIn(warehouse_packet(dict.fromkeys(ids, 1), full=False), packets)
        self.assertEqual(store.state.furniture, dict.fromkeys(ids, 1))
        self.assertFalse(set(items).difference(BLUEPRINTS).intersection(i.template_id for i in store.state.items))
        self.assertEqual((store.state.wallets['bound_silver'], store.state.wallets['silver']), (0, 200))
        saved = store.path.read_bytes()
        self.assertEqual(code(send(0x7279, craft), 0x727a), 0)
        self.assertEqual(code(send(0x7279, create_one), 0x727a), -1)
        self.assertEqual(store.path.read_bytes(), saved)

        reloaded = self.fresh()
        self.login(reloaded)
        replies = self.select(reloaded, role)
        self.assertEqual(reloaded.active[2].store.state.furniture, dict.fromkeys(ids, 1))
        self.assertIn(warehouse_packet(dict.fromkeys(ids, 1), full=True), replies)

        session = reloaded
        store = session.active[2].store
        origin = session.travel.location.copy()
        floor = room_surface(actor)
        local_ids = [0x7200000000000100 + index for index in range(len(ids))]

        def wire(mid, body, tick):
            return struct.pack('>IIQQI',28+len(body),mid,tick,actor,mid) + body

        def response_of(packets, mid):
            reply = next(packet for packet in packets if op(packet) == mid)
            self.assertEqual(native_decode(mid, reply[12:]), (0,len(reply)-12))
            return reply

        def enter_room(tick):
            packets = session.handle_request(SUMERU_ENTER,wire(SUMERU_ENTER,struct.pack('>Q',actor),tick))
            self.assertEqual(code(packets,SUMERU_ENTER+1),0)
            pending = struct.pack('>III',10071,0,0)
            return session.handle_request(0xd47,wire(0xd47,pending,tick+1))

        def item_row(rid, tid, parent, x=67140.0, y=100910.0):
            return CREATE_ROW.pack(rid,tid,parent,x,y,42366.,0.,0.,0.,1.,0,10,0,0,0,bytes(4))

        def edit_create(rows, tick):
            body = struct.pack('>i',len(rows)) + b''.join(rows) + bytes(4)
            return wire(SUMERU_CREATE,body,tick)

        rows = [item_row(rid, tid, floor.rid, x=67140.+192*index)
                for index,(rid,tid) in enumerate(zip(local_ids,ids))]
        rows[0] = item_row(local_ids[0], ids[0], local_ids[1])
        place = edit_create(rows, 310)
        self.assertEqual(code(session.handle_request(SUMERU_CREATE,place),SUMERU_CREATE+1),NOT_LOADED)
        packets = enter_room(302)
        scene = response_of(packets,ENTITY_ADD)
        self.assertEqual(struct.unpack_from('>iQi',scene,12),(1,floor.rid,510))
        warehouse = wire(SUMERU_WAREHOUSE,bytes(1),312)
        self.assertEqual(session.handle_request(SUMERU_WAREHOUSE,warehouse),
                         [warehouse_packet(dict.fromkeys(ids,1), full=True, room_placements={})])
        before_edit = store.path.read_bytes()
        outside = edit_create([item_row(local_ids[0],ids[0],floor.rid,x=90000)],307)
        self.assertEqual(code(session.handle_request(SUMERU_CREATE,outside),SUMERU_CREATE+1),INVALID_POSITION)
        cycle = edit_create([item_row(local_ids[0],ids[0],local_ids[0])],308)
        self.assertEqual(code(session.handle_request(SUMERU_CREATE,cycle),SUMERU_CREATE+1),INVALID_PARENT)
        with patch.object(store,'_commit',side_effect=OSError('room save failed')):
            with self.assertRaisesRegex(OSError,'room save failed'):
                session.handle_request(SUMERU_CREATE,place)
        self.assertEqual(store.path.read_bytes(),before_edit)
        self.assertEqual(store.state.furniture,dict.fromkeys(ids,1))

        packets = session.handle_request(SUMERU_CREATE,place)
        reply = response_of(packets,SUMERU_CREATE+1)
        self.assertEqual(struct.unpack_from('>ii',reply,12),(0,len(ids)))
        mapping = dict(struct.iter_unpack('>QQ',reply[20:]))
        self.assertEqual(list(mapping),local_ids)
        self.assertEqual(len(set(mapping.values())),len(ids))
        scene = response_of(packets,ENTITY_ADD)
        self.assertEqual(struct.unpack_from('>iQi',scene,12),(len(ids),mapping[local_ids[1]],ids[1]))
        self.assertEqual(store.state.furniture,dict.fromkeys(ids,0))
        self.assertIn(warehouse_packet(dict.fromkeys(ids,0),full=False,
                                      room_placements=dict.fromkeys(ids,1)),packets)
        saved_layout = store.path.read_bytes()
        self.assertEqual(session.handle_request(SUMERU_CREATE,place),[reply])
        shortage = edit_create([item_row(0x7200000000000800,ids[0],floor.rid)],315)
        self.assertEqual(code(session.handle_request(SUMERU_CREATE,shortage),SUMERU_CREATE+1),WAREHOUSE_SHORTAGE)
        overflowing = [item_row(0x7200000000005000+index,ids[0],floor.rid) for index in range(100)]
        packets = session.handle_request(SUMERU_CREATE,edit_create(overflowing,316))
        self.assertEqual(code(packets,SUMERU_CREATE+1),ROOM_FULL)
        self.assertEqual(store.path.read_bytes(),saved_layout)

        child, parent = (mapping[rid] for rid in local_ids[:2])
        positions = {rid: (67400.+192*i,101200.,42366.) for i,rid in enumerate(mapping.values())}
        movements = b''.join(
            MOVE_ROW.pack(rid,*position,0.,0.,0.,1.,parent if rid == child else floor.rid,
                          0,15,0,0,bytes(4))
            for rid,position in positions.items()
        )
        move = wire(SUMERU_MOVE,struct.pack('>i',len(positions))+movements+bytes(4),317)
        packets = session.handle_request(SUMERU_MOVE,move)
        self.assertEqual(code(packets,SUMERU_MOVE+1),0)
        response_of(packets,ENTITY_MOVE)
        self.assertEqual(session.handle_request(SUMERU_MOVE,move),[response_of(packets,SUMERU_MOVE+1)])

        session = self.fresh()
        self.login(session)
        self.select(session,role)
        store = session.active[2].store
        self.assertEqual(session.travel.location,origin)
        packets = enter_room(319)
        self.assertIn(warehouse_packet(dict.fromkeys(ids,0),full=True,
                                      room_placements=dict.fromkeys(ids,1)),packets)
        scene = response_of(packets,ENTITY_ADD)
        self.assertEqual(struct.unpack_from('>i',scene,12)[0],1+len(ids))
        restored = [CREATE_ROW.unpack_from(scene,16+i*CREATE_ROW.size) for i in range(1+len(ids))]
        self.assertEqual({row[0]:row[3:6] for row in restored if row[0] != floor.rid},positions)
        restored_child = next(row for row in restored if row[0] == child)
        self.assertEqual(restored_child[:6],(child, ids[0],parent,67400.,101200.,42366.))
        self.assertEqual(store.state.furniture,dict.fromkeys(ids,0))
        blocked = wire(SUMERU_RECYCLE,struct.pack('>iQi',1,parent,0),322)
        self.assertEqual(code(session.handle_request(SUMERU_RECYCLE,blocked),SUMERU_RECYCLE+1),INVALID_PARENT)
        recycle_body = struct.pack(f'>i{len(ids)}Qi',len(ids),*mapping.values(),0)
        recycle = wire(SUMERU_RECYCLE,recycle_body,323)
        packets = session.handle_request(SUMERU_RECYCLE,recycle)
        reply = response_of(packets,SUMERU_RECYCLE+1)
        self.assertEqual(code(packets,SUMERU_RECYCLE+1),0)
        response_of(packets,ENTITY_REMOVE)
        self.assertIn(warehouse_packet(dict.fromkeys(ids,1),full=False,room_placements={}),packets)
        self.assertEqual(store.state.furniture,dict.fromkeys(ids,1))
        self.assertEqual(store.state.sumeru_furniture['entities'],[])
        self.assertEqual(session.handle_request(SUMERU_RECYCLE,recycle),[reply])

    def test_identified_wenxin_collection_through_role_coordinator(self):
        from fusion_protocol import decode_loadout,encode_loadout
        from native_fusion import options
        from native_items import build_update,item_wire
        from wenxin_item import COLLECTION_CONTAINER,COLLECTION_SLOTS
        role=dict(self.session.roles.roles[0],career=5,level=160)
        save_roles(self.root/'offline_roles.json',[role]);session=self.fresh();self.login(session)
        self.select(session,role)
        mall=session.active[2];store=mall.store
        actor=role['actor_id'];last=COLLECTION_SLOTS-1
        fusion=options(role['career'])[0]
        serial=fusion['serial']
        merge=partner_request(0x1b3b,actor,struct.pack('>ii',serial,0))
        replies=session.handle_request(0x1b3b,merge)
        self.assertEqual(struct.unpack_from('>iii',next(p for p in replies if op(p)==0x1b3c),12),(serial,0,0))
        primary=list(session.profile['primary']);fight=list(session.profile['fight'])
        base_rating=session.profile['_ratings']['gongli']
        tid=4080105
        slot=next(s for s in range(store.state.bag_slots) if (2,s) not in mall.items.bag.items)
        item=EquipmentItem(tid,store.state.next_guid,slot,0,flags=1,
                           wenxin=dict(xinjing_id=1,attr_ids=[403010002,403010002,403010010,403010010],
                                       teji_id=1002,attr_rate=48))
        proposed=store.inventory_proposal([*store.state.items,item],store.state.powers,store.state.ready_at)
        proposed.next_guid+=1
        store._commit(proposed)
        mall._restore()
        wallet=dict(store.state.wallets)
        into=partner_request(0x3e80,actor,struct.pack('>BBHBHHi',1,2,slot,COLLECTION_CONTAINER,last,0,71))
        replies=session.handle_request(0x3e80,into)
        self.assertEqual(struct.unpack_from('>BiIi',next(p for p in replies if op(p)==0x3e81),12),(1,0,tid,71))
        collected=replace(item,container=COLLECTION_CONTAINER,position=last)
        self.assertEqual(store.state.wenxin_collection,[collected])
        loadout=dict(active=0,pages=[dict(name='沉著武学',guids=[item.guid]),dict(name='空方案',guids=[0]),
                                     dict(name='备用',guids=[item.guid])])
        mount=partner_request(0x1b41,actor,encode_loadout(loadout))
        replies=session.handle_request(0x1b41,mount)
        self.assertEqual(struct.unpack_from('>i',next(p for p in replies if op(p)==0x1b42),12)[0],0)
        snapshot=next(p for p in replies if op(p)==0x1b32)
        self.assertEqual(struct.unpack_from('>5i',snapshot,41),(1,serial,2,*fusion['source_skills']))
        self.assertEqual(decode_loadout(snapshot[61:-12]),loadout)
        self.assertEqual(session.profile['primary'][0],primary[0]+438)
        self.assertEqual(session.profile['fight'][37],fight[37]+560)
        self.assertGreater(session.profile['_ratings']['gongli'],base_rating)
        sync_cache=build_cache_sync(session.profile['primary_cache'],session.profile['fight'])
        self.assertIn(sync_cache,replies)
        self.assertEqual(store.state.wenxin_collection,[collected])

        session=self.fresh();self.login(session);login=self.select(session,role)
        mall=session.active[2];store=mall.store
        self.assertEqual(store.state.wenxin_collection,[collected])
        sync=next(p for p in login if op(p)==0x6f5)
        self.assertEqual(struct.unpack_from('>i',sync,12+4*COLLECTION_CONTAINER)[0],COLLECTION_SLOTS)
        raw_collected=struct.pack('>HB',last,COLLECTION_CONTAINER)+item_wire(collected)
        self.assertLess(login.index(sync),next(i for i,p in enumerate(login) if op(p)==0x3e82 and raw_collected in p))
        self.assertEqual(session.profile['primary'][0],primary[0]+438)
        self.assertEqual(session.profile['fight'][37],fight[37]+560)
        off=dict(loadout,active=1)
        switch=partner_request(0x1b41,actor,encode_loadout(off))
        self.assertIn(0x1b42,{op(p) for p in session.handle_request(0x1b41,switch)})
        self.assertEqual(session.profile['primary'],primary)
        self.assertEqual(session.profile['fight'],fight)
        self.assertIn(0x1b42,{op(p) for p in session.handle_request(0x1b41,mount)})
        self.assertEqual(session.profile['primary'][0],primary[0]+438)

        extract=partner_request(0x3e80,actor,struct.pack('>BIBHBHHi',6,1,COLLECTION_CONTAINER,last,2,slot,0,72))
        replies=session.handle_request(0x3e80,extract)
        self.assertEqual(struct.unpack_from('>BiIi',next(p for p in replies if op(p)==0x3e81),12),(6,0,0,72))
        self.assertIn(build_update(clear=[(COLLECTION_CONTAINER,last)]),replies)
        self.assertIn(item,store.state.items)
        self.assertEqual(session.profile['primary'],primary)
        self.assertEqual(session.profile['fight'],fight)
        self.assertEqual([p['guids'] for p in store.state.cultivation['fusion']['loadout']['pages']],[[0],[0],[0]])
        saved=store.path.read_bytes()
        replay=session.handle_request(0x1b41,mount)
        self.assertIn(0x1b32,{op(p) for p in replay})
        self.assertEqual(store.path.read_bytes(),saved)
        self.assertEqual(session.profile['primary'],primary)
        replies=session.handle_request(0x3e80,into)
        self.assertEqual(struct.unpack_from('>i',next(p for p in replies if op(p)==0x3e81),13)[0],0)
        remount=struct.pack('>IIQQI',len(mount),0x1b41,2,actor,0x1b41)+mount[28:]
        self.assertIn(0x1b42,{op(p) for p in session.handle_request(0x1b41,remount)})
        self.assertEqual(session.profile['primary'][0],primary[0]+438)
        request=partner_request(0x1b3f,actor,struct.pack('>iii',COLLECTION_CONTAINER,1,last))
        replies=session.handle_request(0x1b3f,request)
        result=next(p for p in replies if op(p)==0x1b40)
        self.assertEqual(struct.unpack_from('>i',result,12)[0],0)
        self.assertLess(next(i for i,p in enumerate(replies) if op(p)==0x3e82),replies.index(result))
        self.assertFalse(any(i.guid==item.guid for i in store.state.items))
        self.assertFalse(store.state.wenxin_collection)
        self.assertIn(build_update(clear=[(COLLECTION_CONTAINER,last)]),replies)
        self.assertEqual(sum(i.count for i in store.state.items if i.template_id==33350032 and i.flags==1),20)
        self.assertEqual(store.state.wallets,wallet)
        self.assertEqual(store.state.cultivation['fusion']['selected_serial'],serial)
        self.assertEqual([p['guids'] for p in store.state.cultivation['fusion']['loadout']['pages']],[[0],[0],[0]])
        self.assertEqual(session.profile['primary'],primary)
        self.assertEqual(session.profile['fight'],fight)
        reloaded=self.fresh();self.login(reloaded);self.select(reloaded,role)
        self.assertEqual(reloaded.active[2].store.state.items,sorted(store.state.items,key=lambda i:i.position))

    def test_transfer_precheck_reports_unfinished_story_without_mutation(self):
        from career_transfer_protocol import CHECK_REQ,CHECK_RSP,INFO_QUERY,check_result,transfer_info
        from native_system_chat import build_system_chat
        from weekly_calendar_state import week_start

        role=dict(self.session.roles.roles[0],career=12,level=80)
        save_roles(self.root/'offline_roles.json',[role])
        session=self.fresh()
        self.login(session)
        self.select(session,role)
        actor=role['actor_id']
        store=session.active[2].store
        now=1795053600
        store.wall_clock=lambda:now
        before=store.path.read_bytes()
        roles=(self.root/'offline_roles.json').read_bytes()
        replies=session.handle_request(CHECK_REQ,partner_request(CHECK_REQ,actor,bytes(1)))
        self.assertEqual(next(p for p in replies if op(p)==CHECK_RSP),check_result(actor,-211506))
        self.assertIn(build_system_chat('转职前请先完成任务《拜会师兄》。',server_time=now),replies)
        self.assertEqual(session.handle_request(CHECK_REQ,partner_request(CHECK_REQ,actor+1,bytes(1))),[])
        info = partner_request(INFO_QUERY,actor,bytes(1))
        self.assertEqual(session.handle_request(INFO_QUERY,info),[transfer_info(-1,0,-1)])
        self.assertEqual(session.handle_request(INFO_QUERY,partner_request(INFO_QUERY,actor+1,bytes(1))),[])
        next_week = week_start(now) + 7 * 86400
        for now, expected in ((next_week-3,-211506),(next_week-2,-211525),(next_week-1,-211525),
                              (next_week,-211525),(next_week+10,-211525),(next_week+11,-211506)):
            replies = session.handle_request(CHECK_REQ,partner_request(CHECK_REQ,actor,bytes(1)))
            self.assertEqual(next(p for p in replies if op(p)==CHECK_RSP),check_result(actor,expected))
        with self.assertRaises(ValueError):
            session.handle_request(CHECK_REQ,partner_request(CHECK_REQ,actor,b''))
        self.assertEqual(store.path.read_bytes(),before)
        self.assertEqual((self.root/'offline_roles.json').read_bytes(),roles)

    def test_transfer_precheck_reads_saved_school_events_after_relogin(self):
        from career_transfer_protocol import CHECK_REQ, START_REQ, check_result, start_result
        from native_purchase_store import Offer
        from native_role_store import load_roles

        role = dict(self.session.roles.roles[0], career=10, level=80)
        role_path = self.root / 'offline_roles.json'
        save_roles(role_path, [role])
        session = self.fresh()
        self.login(session)
        self.select(session, role)
        actor = role['actor_id']
        now = 1795053600
        store = session.active[2].store
        store.wall_clock = lambda: now
        precheck = partner_request(CHECK_REQ, actor, bytes(1))
        self.assertEqual(session.handle_request(CHECK_REQ, precheck)[0], check_result(actor, -211507))

        proposed = store.inventory_proposal(store.state.items, store.state.powers, store.state.ready_at)
        proposed.quick_events = {'groups': {
            '1': dict(source=10517310, career=10, at=now, token='school-event-fixture', order=0),
        }}
        store._deliver(proposed, Offer('transfer.event.fixture', 180958, 1, 'points', 0, 1), 1)
        store._commit(proposed)
        self.assertEqual(session.handle_request(CHECK_REQ, precheck), [check_result(actor, 0)])

        resumed = self.fresh()
        self.login(resumed)
        self.select(resumed, role)
        resumed.active[2].store.wall_clock = lambda: now
        saved = store.path.read_bytes(), role_path.read_bytes()
        self.assertEqual(resumed.handle_request(CHECK_REQ, precheck), [check_result(actor, 0)])
        confirm = partner_request(START_REQ, actor, struct.pack('>IQB', self.uid, actor, 0) + bytes(268))
        self.assertEqual((store.path.read_bytes(), role_path.read_bytes()), saved)
        committed = resumed.active[2].store
        result, listing = resumed.handle_request(START_REQ, confirm)
        target, = load_roles(role_path)
        self.assertEqual(target['career'], 0)
        self.assertEqual(result, start_result(actor, 0, resumed.role_appearance(target), 0))
        self.assertEqual(decode_login_response(listing)['roles'][0]['career'], 0)
        self.assertIsNone(resumed.role)
        self.assertFalse(any(item.template_id == 180958 for item in committed.state.items))
        self.assertEqual(committed.state.quick_events['groups'], proposed.quick_events['groups'])

    def test_native_transfer_confirmation_checks_signed_in_owner_in_scene_and_lobby(self):
        from career_transfer_protocol import START_REQ, START_RSP, start_result
        from native_system_chat import build_system_chat
        from role_appearance_protocol import EMPTY_AVATAR
        from static.mall.emulate_empty_actor import CPU, OUTPUT

        role = dict(self.session.roles.roles[0], career=12, level=80)
        save_roles(self.root/'offline_roles.json',[role])
        session = self.fresh()
        actor = role['actor_id']
        now = 1795053600
        packet = partner_request(START_REQ, actor, struct.pack('>IQB', self.uid, actor, 0) + bytes(264) + bytes(4))
        self.assertEqual(session.handle_request(START_REQ, packet), [])
        self.login(session)
        self.select(session, role)
        store = session.active[2].store
        store.wall_clock = lambda: now
        saved = store.path.read_bytes(), (self.root/'offline_roles.json').read_bytes()
        expected = [start_result(actor, 0, EMPTY_AVATAR, -211506),
                    build_system_chat('转职前请先完成任务《拜会师兄》。', server_time=now)]
        self.assertEqual(session.handle_request(START_REQ, packet), expected)
        cpu = CPU(expected[0][8:])
        self.assertEqual(cpu.run(0x3cb09f0),(0,len(expected[0])-8))
        self.assertEqual(cpu.read(OUTPUT,4),START_RSP)
        self.assertEqual(cpu.read(OUTPUT+4,4),2**32-211506)
        self.assertEqual(cpu.read(OUTPUT+8,8),actor)

        lobby = self.fresh()
        self.login(lobby)
        with patch('career_session.time', return_value=now):
            self.assertEqual(lobby.handle_request(START_REQ, packet[:16]+bytes(8)+packet[24:]), expected)
            foreign_header = packet[:16]+struct.pack('>Q',actor+1)+packet[24:]
            foreign_uid = packet[:28]+struct.pack('>I',self.uid+1)+packet[32:]
            foreign_body = packet[:32]+struct.pack('>Q',actor+1)+packet[40:]
            for invalid in (foreign_header,foreign_uid,foreign_body,packet[:-1]):
                self.assertEqual(lobby.handle_request(START_REQ,invalid),[])
        self.assertEqual((store.path.read_bytes(),(self.root/'offline_roles.json').read_bytes()),saved)

    def test_transfer_role_list_recovers_interrupted_role_write_and_preserves_pill_count(self):
        from career_transfer_protocol import CHECK_REQ, INFO_QUERY, check_result, transfer_info
        from career_transfer_store import prepare_and_commit
        from native_purchase_store import Offer, PurchaseStore
        from native_role_store import load_roles

        source = dict(self.create(0), level=160)
        other = dict(self.session.roles.roles[0])
        role_path = self.root / 'offline_roles.json'
        save_roles(role_path, [other, source])
        session = self.fresh()
        self.login(session)
        self.select(session, source)
        store = session.active[2].store
        store.wall_clock = lambda: 1795053600
        proposed = store.inventory_proposal(store.state.items, store.state.powers, store.state.ready_at)
        for tid, count in ((180958, 2), (180956, 1)):
            store._deliver(proposed, Offer(f'transfer.fixture.{tid}', tid, 1, 'points', 0, 1), count)
        store._commit(proposed)
        guid = next(i.guid for i in store.state.items if i.template_id == 180958)
        target_model = other['model']
        with patch('career_transfer_store.save_roles', side_effect=OSError('isolated role-write failure')):
            with self.assertRaisesRegex(OSError, 'isolated role-write failure'):
                prepare_and_commit(store, source, 6, target_model, guid, {}, lambda state, role: None)
        self.assertEqual(load_roles(role_path), [other, source])
        pending = PurchaseStore(store.path, source['actor_id'], store.policies)
        self.assertTrue(pending.state.career_transfer['pending'])
        self.assertEqual(next(i.count for i in pending.state.items if i.guid == guid), 1)

        resumed = self.fresh()
        listing = self.login(resumed)
        transferred = dict(source, career=6, model=target_model)
        self.assertEqual(load_roles(role_path), [other, transferred])
        wire = next(row for row in listing['roles'] if row['actor_id'] == source['actor_id'])
        self.assertEqual((wire['career'], wire['model']), (6, bytes.fromhex(target_model)))
        entry = next(p for p in self.select(resumed, transferred) if op(p) == 0x3fd)
        self.assertEqual(decode_scene(entry)['career'], 6)
        final = PurchaseStore(store.path, source['actor_id'], store.policies)
        self.assertFalse(final.state.career_transfer['pending'])
        self.assertEqual(next(i.count for i in final.state.items if i.guid == guid), 1)
        resumed.active[2].store.wall_clock = lambda: 1795053601
        query = partner_request(INFO_QUERY,source['actor_id'],bytes(1))
        first_gender = int(source['model'][:8],16)
        self.assertEqual(resumed.handle_request(INFO_QUERY,query),[transfer_info(0,1795053600,first_gender)])
        precheck = partner_request(CHECK_REQ,source['actor_id'],bytes(1))
        replies = resumed.handle_request(CHECK_REQ,precheck)
        self.assertEqual(replies[0],check_result(source['actor_id'],-120008))
        self.assertTrue(any('仍在转职冷却内'.encode() in p for p in replies))
        saved = store.path.read_bytes()
        self.login(self.fresh())
        self.assertEqual(store.path.read_bytes(), saved)

    def buy_wenxin_creations(self,session,actor,product,currency,brush):
        store=session.active[2].store
        before=dict(store.state.wallets)
        body=struct.pack('>BiiiiB',0,1,product,5,4900,currency)+bytes(5)+struct.pack('>ii',-1,0)
        buy=partner_request(0x3a6b,actor,body)
        packets=session.handle_request(0x3a6b,buy)
        result=next(p for p in packets if op(p)==0x3a6c)
        self.assertEqual(struct.unpack_from('>i',result,12),(0,))
        points=('points','bound_points')[currency]
        self.assertEqual(store.state.wallets,dict(before,**{points:before[points]-4900}))
        self.assertTrue(any(i.template_id==brush and i.count==5 and i.flags==1 for i in store.state.items))
        bonus=next(i for i in store.state.items if i.template_id==1000929)
        self.assertEqual((bonus.count,bonus.flags),(5,1))
        saved=store.path.read_bytes()
        session.handle_request(0x3a6b,buy)
        self.assertEqual(store.path.read_bytes(),saved)
        body=struct.pack('>BBHBIHHHi',3,2,bonus.position,0,0,5,0,0,77)
        packets=session.handle_request(0x3e80,partner_request(0x3e80,actor,body))
        self.assertEqual(struct.unpack_from('>i',next(p for p in packets if op(p)==0x3e81),13),(0,))
        self.assertEqual(store.state.wallets['bound_silver'],before.get('bound_silver',0)+5000000)
        self.assertFalse(any(i.template_id==1000929 for i in store.state.items))

    def test_bound_wenxin_draw_and_weekly_claim_through_coordinator(self):
        from datetime import datetime
        from mall_period_policy import LOCAL_TIME
        from native_fitting_lottery import BOUND_WENXIN_WEIGHTS
        role=dict(self.session.roles.roles[0],career=5,level=161)
        save_roles(self.root/'offline_roles.json',[role])
        session=self.fresh();self.login(session);self.select(session,role)
        mall=session.active[2];store=mall.store;actor=role['actor_id']
        now=datetime(2026,11,18,14,tzinfo=LOCAL_TIME).timestamp()
        store.wall_clock=lambda:now;session.fitting_lottery.clock=lambda:now
        self.buy_wenxin_creations(session,actor,24002,1,33350022)
        wallet=dict(store.state.wallets)

        session.fitting_lottery.randbelow=lambda n:sum(BOUND_WENXIN_WEIGHTS[:11])
        raw=partner_request(0x68b2,actor,struct.pack('>iii',31,62,0))
        packets=session.handle_request(0x68b2,raw)
        result=next(p for p in packets if op(p)==0x68b3)
        self.assertEqual(struct.unpack_from('>5i',result,12),(0,31,62,0,5))
        self.assertEqual(len({struct.unpack_from('>Q',result,60+36*i)[0] for i in range(5)}),1)
        self.assertLess(next(i for i,p in enumerate(packets) if op(p)==0x3e82),packets.index(result))
        self.assertTrue(any(i.template_id==33350705 and i.count==5 and i.flags==1 for i in store.state.items))
        self.assertFalse(any(i.template_id==33350022 for i in store.state.items))
        self.assertIn(0x68b1,{op(p) for p in packets})
        raw=partner_request(0x3f9,actor,b'\0')
        score,=session.handle_request(0x3f9,raw)
        self.assertEqual(op(score),0x3fa)
        self.assertEqual(struct.unpack_from('>q',score,16+6*24),(5,))
        raw=partner_request(0x3fb,actor,struct.pack('>iiq',6,1,0))
        packets=session.handle_request(0x3fb,raw)
        self.assertEqual(struct.unpack_from('>iii',next(p for p in packets if op(p)==0x3fc),12),(0,6,1))
        self.assertTrue(any(i.template_id==33350022 and i.count==1 and i.flags==1 for i in store.state.items))
        self.assertEqual(store.state.wallets,wallet)
        reloaded=self.fresh();self.login(reloaded);self.select(reloaded,role)
        pool=reloaded.active[2].store.state.fitting_lottery['pools']['21']
        self.assertEqual(pool['weeks'],{'2026-11-16':{'62':5}})
        self.assertEqual(pool['week_rewards'],{'2026-11-16':{'stages':[1],'cycle':50}})

    def test_point_wenxin_draw_and_weekly_claim_through_coordinator(self):
        from datetime import datetime
        from mall_period_policy import LOCAL_TIME
        from native_fitting_lottery import POINT_WENXIN_WEIGHTS

        role = dict(self.session.roles.roles[0], career=5, level=161)
        save_roles(self.root/'offline_roles.json', [role])
        session = self.fresh()
        self.login(session)
        self.select(session, role)
        mall = session.active[2]
        store = mall.store
        actor = role['actor_id']
        now = datetime(2026, 11, 18, 14, tzinfo=LOCAL_TIME).timestamp()
        store.wall_clock = lambda: now
        session.fitting_lottery.clock = lambda: now
        self.buy_wenxin_creations(session,actor,24001,0,33350021)
        wallet = dict(store.state.wallets)

        session.fitting_lottery.randbelow = lambda n: sum(POINT_WENXIN_WEIGHTS[:13])
        raw = partner_request(0x68b2, actor, struct.pack('>iii', 30, 60, 0))
        packets = session.handle_request(0x68b2, raw)
        result = next(p for p in packets if op(p) == 0x68b3)
        self.assertEqual(struct.unpack_from('>5i', result, 12), (0, 30, 60, 0, 5))
        self.assertLess(next(i for i, p in enumerate(packets) if op(p) == 0x3e82), packets.index(result))
        self.assertIn(0x68b1, {op(p) for p in packets})
        self.assertTrue(any(i.template_id == 33350706 and i.count == 5 and i.flags == 0 for i in store.state.items))
        self.assertFalse(any(i.template_id == 33350021 for i in store.state.items))

        score, = session.handle_request(0x3f9, partner_request(0x3f9, actor, bytes(1)))
        self.assertEqual(op(score), 0x3fa)
        self.assertEqual(struct.unpack_from('>q', score, 16 + 5 * 24), (5,))
        raw = partner_request(0x3fb, actor, struct.pack('>iiq', 5, 1, 0))
        packets = session.handle_request(0x3fb, raw)
        ack = next(p for p in packets if op(p) == 0x3fc)
        self.assertEqual(struct.unpack_from('>iii', ack, 12), (0, 5, 1))
        self.assertTrue(any(i.template_id == 33350031 and i.count == 5 and i.flags == 0 for i in store.state.items))
        self.assertEqual(store.state.wallets, wallet)

        reloaded = self.fresh()
        self.login(reloaded)
        self.select(reloaded, role)
        pool = reloaded.active[2].store.state.fitting_lottery['pools']['20']
        self.assertEqual(pool['weeks'], {'2026-11-16': {'60': 5}})
        self.assertEqual(pool['week_rewards'], {'2026-11-16': {'stages': [1], 'cycle': 40}})

    def test_fixed_wenxin_identify_collect_mount_and_decompose(self):
        from fusion_protocol import encode_loadout
        from native_items import item_wire
        from wenxin_item import COLLECTION_CONTAINER
        role=dict(self.session.roles.roles[0],career=5,level=160)
        save_roles(self.root/'offline_roles.json',[role])
        session=self.fresh();self.login(session);self.select(session,role)
        mall=session.active[2];store=mall.store;actor=role['actor_id']
        slot=next(s for s in range(store.state.bag_slots) if (2,s) not in mall.items.bag.items)
        material=NormalItem(33350136,store.state.next_guid,1,slot,flags=1)
        proposed=store.inventory_proposal([*store.state.items,material],store.state.powers,store.state.ready_at)
        proposed.next_guid+=1
        proposed.wallets['silver']=3_000_000
        proposed.wallets['bound_silver']=9000
        store._commit(proposed);mall._restore()
        wallet=dict(store.state.wallets, silver=0)
        primary=list(session.profile['primary']);fight=list(session.profile['fight'])
        rating=session.profile['_ratings']['gongli']

        identify=partner_request(0x1b3d,actor,struct.pack('>4i',1,slot,1,1))
        replies=session.handle_request(0x1b3d,identify)
        packet=next(p for p in replies if op(p)==0x1b3e)
        error,count,guid=struct.unpack_from('>iiQ',packet,12)
        self.assertEqual((error,count),(0,1))
        self.assertNotIn(material,store.state.items)
        self.assertEqual(store.state.wallets,wallet)
        item=next(item for item in store.state.items if item.guid==guid)
        self.assertEqual((item.template_id,item.flags,item.wenxin['attr_rate']),(4080106,1,100))
        raw=struct.pack('>HB',item.position,2)+item_wire(item)
        self.assertLess(next(i for i,p in enumerate(replies) if op(p)==0x3e82 and raw in p),replies.index(packet))

        into=partner_request(0x3e80,actor,struct.pack('>BBHBHHi',1,2,item.position,COLLECTION_CONTAINER,0,0,71))
        replies=session.handle_request(0x3e80,into)
        self.assertEqual(struct.unpack_from('>BiIi',next(p for p in replies if op(p)==0x3e81),12),(1,0,4080106,71))
        loadout=dict(active=0,pages=[dict(name='固定功力',guids=[guid])])
        mount=partner_request(0x1b41,actor,encode_loadout(loadout))
        replies=session.handle_request(0x1b41,mount)
        self.assertEqual(struct.unpack_from('>i',next(p for p in replies if op(p)==0x1b42),12),(0,))
        self.assertGreater(session.profile['_ratings']['gongli'],rating)
        self.assertIn(build_cache_sync(session.profile['primary_cache'],session.profile['fight']),replies)
        equipped_attrs=(session.profile['primary'],session.profile['fight'])
        self.assertNotEqual(equipped_attrs,(primary,fight))

        reloaded=self.fresh();self.login(reloaded);self.select(reloaded,role)
        store=reloaded.active[2].store
        self.assertEqual((reloaded.profile['primary'],reloaded.profile['fight']),equipped_attrs)
        self.assertEqual(set(store.state.cultivation['fusion']['fixed_identify_seen']),{'33350136'})
        old_ink=sum(i.count for i in store.state.items if i.template_id==33350032 and i.flags==1)
        decompose=partner_request(0x1b3f,actor,struct.pack('>iii',COLLECTION_CONTAINER,1,0))
        replies=reloaded.handle_request(0x1b3f,decompose)
        self.assertEqual(struct.unpack_from('>i',next(p for p in replies if op(p)==0x1b40),12),(0,))
        self.assertEqual(sum(i.count for i in store.state.items if i.template_id==33350032 and i.flags==1),old_ink+100)
        self.assertEqual(store.state.wallets,wallet)
        self.assertEqual((reloaded.profile['primary'],reloaded.profile['fight']),(primary,fight))

    def test_partner_login_list_and_coordinator_requests_preserve_fragment_transaction(self):
        import copy
        role=self.session.roles.roles[0]
        selected=self.select(self.session,role)
        initial=next(packet for packet in selected if op(packet)==partner_protocol.LIST_RSP)
        self.assertEqual(struct.unpack_from('>i',initial,12)[0],0)
        owner=self.session.partners
        actor=role['actor_id']
        owner.role['level']=101
        saved=owner.mall.store.path.read_bytes()
        self.assertEqual(self.session.handle_request(partner_protocol.UNLOCK_REQ,
            partner_request(partner_protocol.UNLOCK_REQ,actor+1,struct.pack('>i',1))),[])
        self.assertEqual(owner.mall.store.path.read_bytes(),saved)
        self.assertEqual(self.session.handle_request(partner_protocol.UNLOCK_REQ,
            partner_request(partner_protocol.UNLOCK_REQ,actor,struct.pack('>ii',1,0))),[])
        self.assertEqual(owner.mall.store.path.read_bytes(),saved)
        failed=self.session.handle_request(partner_protocol.UNLOCK_REQ,
            partner_request(partner_protocol.UNLOCK_REQ,actor,struct.pack('>i',1)))
        self.assertEqual(op(failed[0]),partner_protocol.UNLOCK_RSP)
        self.assertEqual(struct.unpack_from('>i',failed[0],12)[0],-120008)
        self.assertEqual(owner.mall.store.path.read_bytes(),saved)
        self.assertEqual(owner.mall.store.state.partners['owned'],{})
        state=copy.deepcopy(owner.mall.store.state)
        fragment=3330221
        used_guids={item.guid for item in state.items}
        guid=max(used_guids,default=0)+1
        used_slots={(item.container,item.position)for item in state.items}
        position=next(slot for slot in range(32)if(2,slot)not in used_slots)
        state.items.append(NormalItem(fragment,guid,30,position))
        state.next_guid=max(state.next_guid,guid+1)
        owner.mall.store._commit(state)
        owner.mall._restore()
        unlocked=self.session.handle_request(partner_protocol.UNLOCK_REQ,
            partner_request(partner_protocol.UNLOCK_REQ,actor,struct.pack('>i',1)))
        unlock_reply=next(p for p in unlocked if op(p)==partner_protocol.UNLOCK_RSP)
        self.assertEqual(struct.unpack_from('>i',unlock_reply,12)[0],0)
        self.assertEqual(owner.mall.store.state.partners['owned']['1']['level'],1)
        self.assertFalse(any(item.template_id==fragment for item in owner.mall.store.state.items))
        listed=self.session.handle_request(partner_protocol.LIST_REQ,
            partner_request(partner_protocol.LIST_REQ,actor,b'\0'))
        self.assertEqual(struct.unpack_from('>i',listed[0],12)[0],1)
        self.assertEqual(struct.unpack_from('>i',listed[0],16)[0],1)
        formation=self.session.handle_request(partner_protocol.FORMATION_REQ,
            partner_request(partner_protocol.FORMATION_REQ,actor,struct.pack('>7i',1,0,0,0,0,0,0)))
        self.assertEqual(op(formation[0]),partner_protocol.FORMATION_RSP)
        self.assertEqual(struct.unpack_from('>i',formation[0],12)[0],0)
        infight=self.session.handle_request(partner_protocol.INFIGHT_REQ,
            partner_request(partner_protocol.INFIGHT_REQ,actor,struct.pack('>i',1)))
        self.assertEqual(op(infight[0]),partner_protocol.INFIGHT_RSP)
        self.assertEqual(struct.unpack_from('>ii',infight[0],12),(0,1))
        from native_purchase_store import Offer
        baseline = list(self.session.profile['fight'])
        state = copy.deepcopy(owner.mall.store.state)
        owner.mall.store._deliver(state, Offer('partner-equipment-integration', 3332005, 1, 'points', 0, 1), 1)
        owner.mall.store._commit(state)
        owner.mall._restore()
        item = next(item for item in state.items if item.template_id == 3332005)
        use = partner_request(0x3e80, actor, struct.pack('>BBHBIHHHi', 3, 2, item.position, 0, 0, 1, 0, 0, 55))
        imported = self.session.handle_request(0x3e80, use)
        self.assertTrue(any(op(packet) == partner_protocol.LIST_RSP for packet in imported))
        equipment, = owner.mall.store.state.partners['equipment']
        wear = partner_request(partner_protocol.WEAR_REQ, actor, struct.pack('>3i', 1, 0, equipment['id']))
        self.session.handle_request(partner_protocol.WEAR_REQ, wear)
        self.assertEqual(self.session.profile['fight'][7] - baseline[7], 12)
        self.session.handle_request(partner_protocol.WEAR_REQ,
            partner_request(partner_protocol.WEAR_REQ, actor, struct.pack('>3i', 1, 0, 0)))
        self.assertEqual(self.session.profile['fight'], baseline)
        saved = owner.mall.store.path.read_bytes()
        self.session.handle_request(0x3e80, use)
        self.assertEqual(owner.mall.store.path.read_bytes(), saved)
    def test_child_login_and_full_request_sync_persisted_state(self):
        role=self.session.roles.roles[0]
        selected=self.select(self.session,role)
        expected=child_protocol.build_full(self.session.active[2].store.state.children)
        self.assertIn(expected,selected)
        actor=role['actor_id']
        request=partner_request(child_protocol.FULL_REQ,actor,b'\0')
        self.assertEqual(self.session.handle_request(child_protocol.FULL_REQ,request),[expected])
        self.assertEqual(self.session.handle_request(child_protocol.FULL_REQ,
            partner_request(child_protocol.FULL_REQ,actor+1,b'\0')),[])
    def test_gameplay_factory_forwards_partner_record_projection(self):
        projection=object()
        with patch.object(career_session_module,'create_career_handlers',return_value=['sentinel']) as create:
            self.assertEqual(gameplay.create_handlers(CANDIDATE,lambda *a,**kw:None,
                partner_record_projection=projection),['sentinel'])
        self.assertIs(create.call_args.kwargs['partner_record_projection'],projection)
    def test_shenwei_final_dingli_pool_login_and_online_profile_change(self):
        import copy
        from native_shenwei_description_source import project_profile
        role=self.create(2);self.select(self.session,role)
        effect=self.session.active[1].bag.effect_handler
        full=copy.deepcopy(self.session.profile);maximum=full['powers'][3]
        base=full['_shenwei_tiexue_dingli']['before_fight']
        self.assertEqual(maximum,base*120//100)
        self.assertEqual(effect.powers[3],(maximum,maximum))
        removed=copy.deepcopy(full);removed['skills'].remove(15313001)
        removed=project_profile(removed)
        effect.powers[3]=(maximum-1,maximum)
        packets=self.session.sync_shenbing_profile(removed)
        self.assertEqual(effect.powers[3],(base,base))
        self.assertIn(effect.sync(),packets)
        self.session.sync_shenbing_profile(full)
        self.assertEqual(effect.powers[3],(base,maximum))
        effect.powers[3]=(0,maximum)
        self.session.sync_shenbing_profile(removed)
        self.session.sync_shenbing_profile(full)
        self.assertEqual(effect.powers[3],(0,maximum))
    def test_new_role_shengyuan_once_on_first_scene_and_cold_login(self):
        from achievement_catalog import SHENGYUAN_ID
        from native_system_chat import build_screen_notice,build_system_chats,build_system_chat
        role=self.create(3)
        key=str(SHENGYUAN_ID)
        self.assertNotIn(key,self.session.active[2].store.state.achievements.get('completed',{}))
        # 创角后尚未进场就退出，重新启动仍能首次获得。
        self.session.close()
        session=self.fresh();self.login(session);self.select(session,role)
        store=session.active[2].store
        stamp=int(store.wall_clock());start=store.mono_clock();elapsed=0
        store.wall_clock=lambda:stamp+elapsed
        store.mono_clock=lambda:start+elapsed
        short='游戏群t.me/tdjlq2 ,联系群主crazylock'
        notice='咸鱼都是倒卖，后续更新'+short
        screen='获得成就【生缘】'
        def loaded(actor):
            body=struct.pack('>III',session.travel.location['map_id'],0,0)
            return session.handle_request(0xd47,partner_request(0xd47,actor,body))
        def notifications(packets):
            return [p for p in packets if op(p)==0x1d6e or short.encode() in p or screen.encode() in p]
        self.assertEqual(loaded(role['actor_id']+1),[])
        self.assertNotIn(key,store.state.achievements.get('completed',{}))
        first=loaded(role['actor_id'])
        completion,=notifications(first)
        self.assertLess([op(p) for p in first].index(0x1d6b),first.index(completion))
        self.assertEqual(struct.unpack_from('>IiI',completion,12),(SHENGYUAN_ID,0,stamp))
        self.assertEqual(store.state.achievements['completed'][key],stamp)
        sync=partner_request(0x1d75,role['actor_id'],struct.pack('>i',0))
        self.assertTrue(any(op(p)==0x1d76 for p in session.handle_request(0x1d75,sync)))
        elapsed=2
        self.assertEqual(notifications(session.poll_replies()),[])
        elapsed=3
        self.assertEqual(notifications(session.poll_replies()),[
            build_screen_notice(screen,server_time=stamp+3),
            build_system_chats(['恭喜你达成了成就【生缘】！',notice],server_time=stamp+3)])
        self.assertTrue(store.state.achievements['shengyuan_notified'])
        elapsed=90
        self.assertEqual(notifications(loaded(role['actor_id'])),[])
        elapsed=300
        self.assertEqual(notifications(session.poll_replies()),[build_system_chat(short,server_time=stamp+300)])
        session.close()
        session=self.fresh();self.login(session);self.select(session,role)
        again=loaded(role['actor_id'])
        self.assertEqual(notifications(again),[])
        initial=next(p for p in again if op(p)==0x1d6b)
        count=struct.unpack_from('>I',initial,20)[0]
        self.assertIn((SHENGYUAN_ID,stamp),struct.iter_unpack('>II',initial[24:24+8*count]))
        self.assertEqual(session.active[2].store.state.achievements['completed'][key],stamp)
        self.assertTrue(session.active[2].store.state.achievements['shengyuan_notified'])
        session.close()

    def test_shengyuan_save_failure_preserves_eligibility(self):
        from achievement_catalog import SHENGYUAN_ID
        session=self.session;role=self.create(3);self.select(session,role)
        store=session.active[2].store
        stamp=int(store.wall_clock());start=store.mono_clock();elapsed=0
        store.wall_clock=lambda:stamp+elapsed
        store.mono_clock=lambda:start+elapsed
        key=str(SHENGYUAN_ID)
        body=struct.pack('>III',session.travel.location['map_id'],0,0)
        raw=partner_request(0xd47,role['actor_id'],body)
        commit=store._commit
        def fail_shengyuan(draft):
            if key in draft.achievements.get('completed',{}):
                raise OSError('test save failure')
            commit(draft)
        with patch.object(store,'_commit',side_effect=fail_shengyuan):
            failed=session.handle_request(0xd47,raw)
        self.assertTrue(any('成就【生缘】保存失败'.encode() in p for p in failed))
        self.assertFalse(any(op(p)==0x1d6e or '获得成就【生缘】'.encode() in p or b't.me/tdjlq2' in p for p in failed))
        self.assertNotIn(key,store.state.achievements.get('completed',{}))
        self.assertFalse(any(a[0]=='achievement_completed' and SHENGYUAN_ID in kw['achievements']
                             for a,kw in self.events))
        self.select(session,role)
        packets=session.handle_request(0xd47,raw)
        completion=next(p for p in packets if op(p)==0x1d6e)
        self.assertEqual(struct.unpack_from('>IiI',completion,12),(SHENGYUAN_ID,0,stamp))
        self.assertIn(key,session.active[2].store.state.achievements['completed'])
        request=partner_request(0x1d75,role['actor_id'],struct.pack('>i',0))
        session.handle_request(0x1d75,request)
        elapsed=3
        notices=session.poll_replies()
        self.assertEqual(sum('获得成就【生缘】'.encode() in p for p in notices),1)
        self.assertEqual(sum('咸鱼都是倒卖'.encode() in p for p in notices),1)
        self.assertTrue(session.active[2].store.state.achievements['shengyuan_notified'])

    def test_group_notice_every_five_minutes_from_first_scene(self):
        from native_system_chat import build_system_chat
        session=self.session
        role=session.roles.roles[0]
        self.select(session,role)
        store=session.active[2].store
        start=store.mono_clock()
        stamp=int(store.wall_clock())
        elapsed=0
        store.mono_clock=lambda:start+elapsed
        store.wall_clock=lambda:stamp+elapsed
        text='游戏群t.me/tdjlq2 ,联系群主crazylock'
        body=struct.pack('>III',session.travel.location['map_id'],0,0)
        loaded=partner_request(0xd47,role['actor_id'],body)
        for elapsed in (0,120):
            self.assertFalse(any(text.encode() in p for p in session.handle_request(0xd47,loaded)))
        claim=partner_request(0x1d6d,role['actor_id'],struct.pack('>I',273062))
        reply=session.handle_request(0x1d6d,claim)
        self.assertNotEqual(struct.unpack_from('>i',reply[0],16)[0],0)
        self.assertNotIn('273062',store.state.achievements['completed'])
        for elapsed,count in ((299,0),(300,1),(300,0),(599,0),(600,1),(1550,1),(1550,0)):
            with self.subTest(elapsed=elapsed,count=count):
                notices=[p for p in session.poll_replies() if text.encode() in p]
                self.assertEqual(notices,[build_system_chat(text,server_time=stamp+elapsed)]*count)
        self.login(session)
        elapsed=1850
        self.assertFalse(any(text.encode() in p for p in session.poll_replies()))
    def test_original_condition_init_once_per_character_entry_and_again_on_reselection(self):
        role=self.session.roles.roles[0]
        self.select(self.session,role)
        def loaded(flow):
            body=struct.pack('>III',self.session.travel.location['map_id'],0,0)
            raw=struct.pack('>IIQQI',40,0xd47,flow,role['actor_id'],0xd47)+body
            return [op(p) for p in self.session.handle_request(0xd47,raw)]
        first=loaded(101)
        self.assertLess(first.index(0x1d6b),first.index(0x4589))
        self.assertLess(first.index(0x4589),first.index(0x1d79))
        self.assertNotIn(0x1d6b,loaded(102))
        self.select(self.session,role)
        self.assertIn(0x1d6b,loaded(103))
    def test_zhenwu_cooperators_wait_for_owned_ground_sample_and_rebuild_on_reselection(self):
        role=self.create(0);self.select(self.session,role);shadow=self.session.shadow
        def owned(mid,body,flow):return struct.pack('>IIQQI',28+len(body),mid,flow,role['actor_id'],mid)+body
        def loaded(flow):
            return self.session.handle_request(0xd47,owned(0xd47,struct.pack('>III',self.session.travel.location['map_id'],0,0),flow))
        def stopped(point,flow):return self.session.handle_request(0xc,owned(0xc,struct.pack('>iiiB',*point),flow))
        point=(role['map_x'],role['map_y'],5640,0)
        self.assertEqual(puppet_packets(stopped((0,0,0,0),200)),[])
        self.assertTrue(self.session.movement.sampled);self.assertFalse(shadow.created)
        self.assertEqual(puppet_packets(loaded(201)),[])
        empty_move=struct.pack('>iIBfIiB',0,3,0,0.,0,0,0)
        self.assertEqual(puppet_packets(self.session.handle_request(0x4,owned(0x4,empty_move,201))),[])
        self.assertFalse(shadow.created)
        packets=puppet_packets(stopped(point,201));self.assertEqual(len(packets),1)
        count=packets[0][23];self.assertEqual(count,4)
        states=[struct.unpack_from('>QQIBBBiiiB',packets[0],24+36*i)for i in range(count)]
        self.assertEqual({s[5]for s in states},{0,1,3,4})
        self.assertTrue(all(s[1]==role['actor_id'] and s[6:]==point for s in states))
        scene=self.session.npcs.scene
        self.assertEqual(puppet_packets(loaded(202)),[])
        self.assertEqual(self.session.npcs.scene,scene)
        self.assertEqual(puppet_packets(stopped(point,203)),[])
        self.select(self.session,role)
        self.assertIs(self.session.shadow,shadow)
        self.assertFalse(shadow.created);self.assertFalse(self.session.movement.sampled)
        self.assertEqual(puppet_packets(loaded(204)),[])
        moved=(point[0]+25,point[1]+50,point[2],0)
        again=puppet_packets(stopped(moved,205));self.assertEqual(len(again),1)
        self.assertEqual(struct.unpack_from('>iiiB',again[0],47),moved)
        self.assertEqual(puppet_packets(stopped(moved,206)),[])
    def test_zhenwu_cooperators_reset_only_after_committed_transfer_and_accept_new_scene_sample(self):
        import copy
        from native_travel_catalog import route
        role=self.create(0);self.select(self.session,role);shadow=self.session.shadow
        def owned(mid,body,flow):return struct.pack('>IIQQI',28+len(body),mid,flow,role['actor_id'],mid)+body
        def loaded(map_id,flow):return self.session.handle_request(0xd47,owned(0xd47,struct.pack('>III',map_id,0,0),flow))
        def stopped(point,flow):return self.session.handle_request(0xc,owned(0xc,struct.pack('>iiiB',*point),flow))
        origin=self.session.travel.location['map_id'];loaded(origin,300)
        self.assertEqual(len(puppet_packets(stopped((role['map_x'],role['map_y'],5640,0),301))),1)
        old_scene=self.session.npcs.scene
        destination=route(39)['location']
        self.session.transfer_scene(destination,prepare=True)
        self.assertTrue(shadow.created);self.assertTrue(self.session.scene_ready)
        self.assertEqual(self.session.npcs.scene,old_scene)
        state=copy.deepcopy(self.session.active[2].store.state);state.wallets['bound_silver']=1000
        self.session.active[2].store._commit(state);self.session.active[2]._restore()
        replies=self.session.handle_request(0x4e25,owned(0x4e25,struct.pack('>ii',39,0),302))
        self.assertIn(0x3fd,[op(p)for p in replies])
        self.assertFalse(shadow.created);self.assertFalse(self.session.scene_ready)
        self.assertFalse(self.session.movement.sampled)
        self.assertEqual(loaded(origin,303),[])
        self.assertFalse(shadow.created);self.assertFalse(self.session.scene_ready)
        point=(destination['x']+12,destination['y']+24,destination['z']+36,destination['layer'])
        self.assertEqual(puppet_packets(stopped(point,304)),[])
        self.assertEqual(puppet_packets(loaded(destination['map_id'],305)),[])
        self.assertNotEqual(self.session.npcs.scene,old_scene)
        spawned=puppet_packets(stopped(point,305));self.assertEqual(len(spawned),1)
        self.assertEqual(struct.unpack_from('>iiiB',spawned[0],47),point)
        self.assertEqual(puppet_packets(loaded(destination['map_id'],306)),[])
        self.assertEqual(puppet_packets(stopped(point,307)),[])
    def test_zhenwu_initializes_from_native_pose_without_client_movement(self):
        role=self.create(0);sample={'position':(100,200,30,0)};calls=[]
        def read(scene,actor,map_id):
            calls.append((scene,actor,map_id));return sample
        session=create_career_handlers(CANDIDATE,lambda *a,**kw:None,
            terrain=SimpleNamespace(player_sample=read))[0]
        self.login(session);self.select(session,role)
        self.assertFalse(session.movement.sampled)
        session.scene_ready=True;session.npcs.map_id=10011
        for scene,position in (('a'*32,(100,200,30,0)),('b'*32,(500,600,70,0))):
            session.npcs.scene=scene;session.shadow.reset();sample['position']=position
            replies=session.iter_replies();packets=[next(replies)for _ in range(5)];replies.close()
            self.assertEqual(calls[-1],(scene,role['actor_id'],10011))
            self.assertEqual(struct.unpack_from('>iiiB',packets[0],47),position)
            self.assertEqual([op(p)for p in packets],[0xda3,0x161,0x161,0x161,0x161])
            self.assertTrue(session.shadow.created);self.assertFalse(session.movement.sampled)
    def test_added_career_cooperators_wait_for_post_load_sample_and_accept_zero_position(self):
        baseline=dict(self.session.roles.roles[0])
        for career,indices in((7,(0,2,3)),(8,(0,1)),(9,(1,)),(13,(0,))):
            with self.subTest(career=career):
                role=dict(baseline,career=career,actor_id=baseline['actor_id']+200+career,name='协作者'+str(career))
                save_roles(self.root/'offline_roles.json',[role]);session=self.fresh();self.login(session);self.select(session,role)
                def owned(mid,body):return struct.pack('>IIQQI',28+len(body),mid,500,role['actor_id'],mid)+body
                load=owned(0xd47,struct.pack('>III',session.travel.location['map_id'],0,0))
                self.assertEqual(puppet_packets(session.handle_request(0xd47,load)),[])
                point=(0,0,0,0)
                packets=puppet_packets(session.handle_request(0xc,owned(0xc,struct.pack('>iiiB',*point))))
                self.assertEqual(len(packets),1)
                states=[struct.unpack_from('>QQIBBBiiiB',packets[0],24+36*i)for i in range(packets[0][23])]
                self.assertEqual(tuple(row[5]for row in states),indices)
                self.assertTrue(all(row[1]==role['actor_id'] and row[6:]==point for row in states))
    def test_description_tangmen_keeps_runtime_ownership_at_scene_load_and_movement(self):
        role=self.create(4);self.select(self.session,role)
        self.session.profile['_description_semantics_enabled']=True
        calls=[]
        runtime=SimpleNamespace(scene_loaded=lambda mid:calls.append(('loaded',mid)),
                                on_ground_sample=lambda:calls.append(('sample',))or [])
        def owned(mid,body,flow):return struct.pack('>IIQQI',28+len(body),mid,flow,role['actor_id'],mid)+body
        point=(role['map_x'],role['map_y'],5640,0);map_id=self.session.travel.location['map_id']
        with patch.object(self.session,'puppet_runtime',runtime),patch.object(self.session.shadow,'on_ground_sample',side_effect=AssertionError('legacy puppet double owner')):
            self.session.handle_request(0xc,owned(0xc,struct.pack('>iiiB',*point),400))
            self.assertEqual(calls,[])
            packets=self.session.handle_request(0xd47,owned(0xd47,struct.pack('>III',map_id,0,0),401))
            self.assertEqual(puppet_packets(packets),[])
            self.assertEqual(calls,[('loaded',map_id)])
            packets=self.session.handle_request(0xc,owned(0xc,struct.pack('>iiiB',*point),402))
            self.assertEqual(puppet_packets(packets),[])
            self.assertEqual(calls,[('loaded',map_id),('sample',)])
        self.assertFalse(self.session.shadow.created)
    def test_power4_core_requires_fresh_scope_pauses_at_role_list_and_survives_restart(self):
        now=[0.];native=[False]
        terrain=SimpleNamespace(player_sample=lambda scene,actor,mid:({'fresh':True}if native[0]else None))
        session=create_career_handlers(CANDIDATE,lambda *a,**kw:None,terrain=terrain)[0]
        self.login(session);role=session.roles.roles[0];self.select(session,role)
        item=session.active[1];ticker=item.power4;ticker.clock=lambda:now[0]
        self.assertEqual(session.active[2].store.state.powers[4],(0,1000))
        session.npcs.scene='a'*32;session.npcs.map_id=10011
        session.scene_ready=True;session.power4_paused=False
        item.poll_replies();now[0]=1.;item.poll_replies()
        self.assertEqual(session.active[2].store.state.powers[4][0],0)
        native[0]=True;item.poll_replies();now[0]=2.;item.poll_replies()
        self.assertEqual(session.active[2].store.state.powers[4][0],1)
        session.npcs.scene='b'*32;now[0]=2.5;item.poll_replies()
        self.assertEqual(session.active[2].store.state.powers[4][0],1)
        now[0]=3.5;item.poll_replies()
        self.assertEqual(session.active[2].store.state.powers[4][0],2)
        self.login(session);now[0]=4.5;item.poll_replies()
        self.assertIsNone(session.power4_scope())
        self.assertEqual(session.active[2].store.state.powers[4][0],2)
        native[0]=False;restarted=self.fresh();self.login(restarted);self.select(restarted,role)
        self.assertEqual(restarted.active[2].store.state.powers[4],(2,1000))
        session.close();self.assertIsNone(ticker.last)
    def test_skill_tooltip_configuration_initializes_and_answers_owned_query(self):
        from native_skill_tooltip_config import build_empty_knack_info
        role=self.session.roles.roles[0]
        self.select(self.session,role)
        def query(actor,value=0):
            return struct.pack('>IIQQII',32,0x1965,1,actor,0x1965,value)
        self.assertEqual(self.session.handle_request(0x1965,query(role['actor_id'])),[build_empty_knack_info()])
        self.assertEqual(self.session.handle_request(0x1965,query(role['actor_id']+1)),[])
        self.assertEqual(self.session.handle_request(0x1965,query(role['actor_id'],1)),[])
        body=struct.pack('>III',self.session.travel.location['map_id'],0,0)
        raw=struct.pack('>IIQQI',40,0xd47,2,role['actor_id'],0xd47)+body
        packets=self.session.handle_request(0xd47,raw)
        self.assertEqual([p for p in packets if op(p)==0x1966],[build_empty_knack_info()])
    def test_login_create_select_god_taibai_zhenwu_wudu_and_inventory_isolation(self):
        baseline=dict(self.session.roles.roles[0]);self.assertEqual(baseline['career'],2)
        self.assert_packets(self.select(self.session,baseline),baseline)
        roles=[baseline]+[self.create(c) for c in (1,0,5)]
        expected_models=[bytes.fromhex(r['model']) for r in roles]
        fresh=self.fresh();login=self.login(fresh)
        self.assertEqual([r['career'] for r in login['roles']],[2,1,0,5])
        self.assertEqual([r['model'] for r in login['roles']],expected_models)
        for index,role in enumerate(roles):
            self.assert_packets(self.select(fresh,role),role)
            item_handler=fresh.active[1];first=item_handler.bag.items.pop((2,0))
            item_handler.bag.items[(2,index+4)]=replace(first,count=index+1,position=index+4)
            item_handler.persist()
        paths=[self.root/'offline_inventory.mall.json']+[self.root/f"role_inventory_{r['actor_id']}.mall.json" for r in roles[1:]]
        self.assertEqual(len(set(paths)),4);self.assertTrue(all(p.exists() for p in paths))
        restarted=self.fresh();self.login(restarted)
        for index,role in enumerate(roles):
            self.select(restarted,role);items=restarted.active[1].bag.items
            self.assertNotIn((2,0),items);self.assertEqual(items[(2,index+4)].count,index+1)
            self.assertEqual(restarted.active[1].save_path,paths[index])
    def test_private_city_loaded_generation_and_exit_replay_use_city_handler(self):
        import json
        self.root.joinpath('offline_identity_rules.json').write_text(json.dumps(dict(version=1,enabled=True,policy='offline-original-cost-identity-v1')))
        role=self.session.roles.roles[0];role['level']=130;self.select(self.session,role)
        def owned(mid,body,flow):return struct.pack('>IIQQI',28+len(body),mid,flow,role['actor_id'],mid)+body
        def loaded(mid,flow):return self.session.handle_request(0xd47,owned(0xd47,struct.pack('>III',mid,0,0),flow))
        origin=self.session.travel.location['map_id'];loaded(origin,900)
        self.session.handle_request(0x8af8,owned(0x8af8,struct.pack('>2i',260001,26000102),901))
        self.session.handle_request(0x8ad7,owned(0x8ad7,struct.pack('>6i',260001,26000102,3,6,2,4),902))
        self.session.handle_request(0x8ad9,owned(0x8ad9,bytes(4),903))
        self.assertTrue(self.session.identity.city_scene())
        loaded(202618,904);scene=self.session.npcs.scene
        self.assertFalse(self.session.npcs.ready)
        loaded(202618,905);self.assertEqual(self.session.npcs.scene,scene)
        raw=owned(0x4e2f,bytes(4),906)
        self.assertIn(0x4e30,[op(p)for p in self.session.handle_request(0x4e2f,raw)])
        loaded(origin,907)
        replay=self.session.handle_request(0x4e2f,raw)
        self.assertEqual([op(p)for p in replay],[0x4e30])
        self.assertEqual(replay[0][-4:],bytes(4))

    def test_enabled_identity_initialization_and_real_zero_fee_creation_learning(self):
        import json,copy
        from vitality_protocol import decode_sync
        self.root.joinpath('offline_identity_rules.json').write_text(json.dumps(dict(version=1,enabled=True,policy='offline-original-cost-identity-v1')))
        role=self.session.roles.roles[0];role['level']=130
        self.select(self.session,role)
        def owned(mid,body,flow):return struct.pack('>IIQQI',28+len(body),mid,flow,role['actor_id'],mid)+body
        packets=self.session.handle_request(0xd47,owned(0xd47,struct.pack('>III',self.session.travel.location['map_id'],0,0),600))
        self.assertEqual(decode_sync(next(p for p in packets if op(p)==0xe11))['maximum'],64000)
        self.assertIn(0x7a47,[op(p) for p in packets])
        self.session.handle_request(0xc27,owned(0xc27,b'\x02\x01',601))
        before=dict(self.session.active[2].store.state.wallets)
        replies=self.session.handle_request(0xc4f,owned(0xc4f,b'\x02\x46\x01',602))
        ack=next(p for p in replies if op(p)==0xc50)
        self.assertEqual(ack[-4:],bytes(4))
        self.assertEqual(self.session.active[2].store.state.wallets,before)
        self.assertTrue({910038,2128001,2128101,2128201}<=set(self.session.profile['skills']))
        self.assertEqual(self.session.identity.state['craft']['skills']['1']['level'],1)
        self.assertTrue({0x187,0x515,0x1b8}<={op(p) for p in replies})
        # Earned-currency fixture belongs only to this temporary test save.
        proposed=copy.deepcopy(self.session.active[2].store.state)
        proposed.identity['core']['talent_exp']['exp']=61850
        self.session.active[2].store._commit(proposed);self.session.active[2]._restore()
        for tid in (11,12,63,17):
            replies=self.session.handle_request(0xc4f,owned(0xc4f,bytes((2,tid,1)),610+tid))
            self.assertEqual(next(p for p in replies if op(p)==0xc50)[-4:],bytes(4),(tid,self.events[-1]))
        self.assertEqual(self.session.identity.state['core']['talent_exp']['exp'],0)
        tool=next(i for i in self.session.active[2].store.state.items if i.template_id==4024001)
        wear=struct.pack('>BBHBHHi',1,2,tool.position,7,3,0,44)
        self.session.handle_request(0x3e80,owned(0x3e80,wear,710))
        mode=self.session.handle_request(0x4fa7,owned(0x4fa7,b'\x02',711))
        self.assertEqual(next(p for p in mode if op(p)==0x4fa8)[12:],b'\0\0\0\0\x02')
        frame=struct.pack('>QBiiBB8Q',role['actor_id'],1,1,42,0,0,*([0]*8))
        echoed=self.session.handle_request(0x4fad,owned(0x4fad,frame,712))
        self.assertEqual([op(p) for p in echoed],[0x4fae])
        self.assertEqual(self.session.handle_request(0x4fad,owned(0x4fad,frame,712)),[])
        self.assertEqual({op(p) for p in self.session.identity.close()},{0x4fa8,0x4fae,0x4fb0})

if __name__=='__main__':unittest.main()
