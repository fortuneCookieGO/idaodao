"""Verify first-purchase vouchers and the original one-time waist gift guarantee."""
from collections import Counter
from copy import deepcopy
from datetime import datetime
import json
from pathlib import Path
import struct
import unittest
from unittest.mock import patch

from fashion_protocol import build_set_wire
from gem_fragment_exchange import FRAGMENT, SHOP as GEM_SHOP, TICKET, original as gem_exchange
from gift_pity_rules import NIUYIN_BOX, QUERY, draw
from gift_weighted_rules import QIZHEN_BAG, SISI_BAG, draw_weighted
from mall_period_policy import LOCAL_TIME
from native_items import NormalItem, item_wire
from native_market import QIZHEN_EXCHANGE_SHOPS, QIZHEN_EXCHANGE_CATALOG
from native_purchase_store import Offer
from native_role_store import save_roles
from niuyin_exchange import COIN, SHOP, market_rows
from original_bag_layout import allocation_slots
from role_fashion_projection import project_role_fashion
from static import test_career_session_integration as roles
from static import test_huanyi_pity_gift as pity_wire
from static import test_native_fashion_advance as fashion_wire
from static import test_native_gifts as gifts
from static import test_native_mall as mall
from static import test_native_market as market
from static import test_native_select_gifts as select_wire
from static import test_campaign_coin_exchange as exchange
from static.mall.emulate_empty_actor import CPU, OUTPUT, STREAM

WAIST = {8102638:4301,8102640:4302,8102642:4303,8102644:4304,8102646:4305,8102726:4347,8102728:4348}
VOUCHERS = dict(zip(range(2491204,2491209),(888,1888,2888,5888,8888),strict=True))


class SisiNiuyinTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        gifts.GiftTests.setUpClass()
        cls.rules = gifts.GiftTests.gifts['items']

    def setUp(self):
        self.case = roles.CareerSessionTests()
        self.case.setUp()
        self.addCleanup(self.case.tearDown)
        self.role = dict(self.case.session.roles.roles[0],career=5,level=150)
        self.actor = self.role['actor_id']
        save_roles(self.case.root/'offline_roles.json',[self.role])
        self.now = 0.
        self.enter()

    def enter(self):
        self.session = self.case.fresh()
        self.case.login(self.session)
        self.case.select(self.session,self.role)
        self.store = self.session.active[2].store
        self.now = max(self.now,self.store.mono_clock())+1
        self.session.gifts.clock = self.store.mono_clock = lambda:self.now

    def buy(self,seq,lines):
        packets = self.session.handle_request(0x3a6b,mall.request(lines,tick=seq,actor=self.actor))
        return struct.unpack_from('>i',next(p for p in packets if roles.op(p)==0x3a6c),12)[0]

    def open(self,seq,tid,batch=1):
        self.now += 1
        item = next(i for i in self.store.state.items if i.template_id==tid)
        request = gifts.request(seq,item.position,self.actor,batch=batch)
        packets = self.session.handle_request(0x3e80,request)
        self.assertEqual(gifts.error(packets),0)
        return request,packets

    def test_historical_qizhen_bundle_bonuses_open_and_preserve_the_sale_window(self):
        stock = lambda tid: pity_wire.stock(self.store.state)[tid]
        windows = json.loads((Path(__file__).resolve().parents[1]/
                              'static/mall/sale_windows_20261112.json').read_bytes())['windows']
        products = (10932,10933,10934)
        start = windows['10932']['opens_at']
        finish = windows['10932']['closes_at']
        self.assertTrue(all((windows[str(pid)]['opens_at'],windows[str(pid)]['closes_at'])==(start,finish)
                            for pid in products))
        lines = list(zip(products,(1,1,1),(11800,22500,32800),(0,0,0),strict=True))
        opening_points = self.store.state.wallets['points']
        self.store.wall_clock = lambda:start-1
        saved = self.store.path.read_bytes()
        self.assertLess(self.buy(610,lines),0)
        self.assertEqual(self.store.path.read_bytes(),saved)
        self.store.wall_clock = lambda:start
        self.assertEqual(self.buy(611,lines),0)
        self.assertEqual(self.store.state.wallets['points'],opening_points-67100)
        self.assertEqual(stock(QIZHEN_BAG),6)
        self.store.wall_clock = lambda:finish
        saved = self.store.path.read_bytes()
        self.assertLess(self.buy(612,lines),0)
        self.assertEqual(self.store.path.read_bytes(),saved)

        for seq,(pack,amount) in enumerate(((2491269,25),(2491270,50),(2491271,75)),613):
            before = stock(3000392)
            self.open(seq,pack)
            self.assertEqual((stock(pack),stock(3000392)-before),(0,amount))
        ticket = next(i for i in self.store.state.items if i.template_id==QIZHEN_BAG)
        self.assertEqual(ticket.flags,1)
        saved = self.store.path.read_bytes()
        rejected = gifts.request(620,ticket.position,self.actor,batch=2)
        self.assertLess(gifts.error(self.session.handle_request(0x3e80,rejected)),0)
        self.assertEqual(self.store.path.read_bytes(),saved)
        failed = gifts.request(621,ticket.position,self.actor,batch=1)
        self.session.gifts.randbelow = lambda n:0
        with patch('native_inventory_store.atomic_replace',side_effect=OSError('isolated Qizhen gift failure')):
            io_failed = self.session.handle_request(0x3e80,failed)
            self.assertEqual([int.from_bytes(packet[4:8], 'big') for packet in io_failed], [0x3e81])
            self.assertEqual(int.from_bytes(io_failed[0][13:17], 'big', signed=True), -120008)
        self.assertEqual(self.store.path.read_bytes(),saved)

        for seq,(draw,amount) in enumerate(zip((0,1,33,69,95,99),(2,4,6,8,10,10),strict=True),621):
            before = stock(3000392)
            self.session.gifts.randbelow = lambda n:draw
            request,_ = self.open(seq,QIZHEN_BAG)
            self.assertEqual(stock(3000392)-before,amount)
            saved = self.store.path.read_bytes()
            self.assertEqual(gifts.error(self.session.handle_request(0x3e80,request)),0)
            self.assertEqual(self.store.path.read_bytes(),saved)
        self.assertEqual((stock(QIZHEN_BAG),stock(3000392)),(0,190))
        self.assertTrue(all(i.flags==1 for i in self.store.state.items if i.template_id==3000392))
        self.enter()
        self.assertEqual((stock(QIZHEN_BAG),stock(3000392)),(0,190))

    def test_qizhen_shop_bundle_and_lottery_wallet_vouchers(self):
        from fitting_lottery_protocol import DRAW_REQ, DRAW_RSP

        initial = dict(self.store.state.wallets)
        stock = lambda tid: pity_wire.stock(self.store.state)[tid]
        paid = mall.request([(9807,1,600,0)],tick=640,actor=self.actor)
        bound = mall.request([(9804,10,6000,1)],tick=639,actor=self.actor)
        for bill in (paid,bound):
            replies = self.session.handle_request(0x3a6b,bill)
            self.assertEqual(next(p[12:16] for p in replies if roles.op(p)==0x3a6c),bytes(4))
        self.assertEqual(self.store.state.wallets['points'],initial['points']-600)
        self.assertEqual(self.store.state.wallets['bound_points'],initial['bound_points']-6000)
        self.assertEqual((stock(3000392),stock(1001913)),(11,1))

        now = int(self.store.wall_clock())
        self.store.wall_clock = self.session.fitting_lottery.clock = lambda:now
        saved = self.store.path.read_bytes()
        before = deepcopy(self.store.state)
        for bill in (paid,bound):
            replies = self.session.handle_request(0x3a6b,bill)
            self.assertEqual(next(p[12:16] for p in replies if roles.op(p)==0x3a6c),bytes(4))
            self.assertEqual(self.store.state,before)
            self.assertEqual(self.store.path.read_bytes(),saved)
        self.session.fitting_lottery.randbelow = lambda n:n-1
        for config in (29,30):
            packet = struct.pack('>IIQQIiii',40,DRAW_REQ,config,self.actor,DRAW_REQ,15,config,0)
            draw = self.session.handle_request(DRAW_REQ,packet)
            result = next(p for p in draw if roles.op(p)==DRAW_RSP)
            self.assertEqual(struct.unpack_from('>5i',result,12),
                             (0,15,config,0,1 if config==29 else 11))
            self.assertEqual(stock(3000392),11 if config==29 else 1)
            pool = self.store.state.fitting_lottery['pools']['15']
            self.assertEqual((pool['count'],pool['daily'],pool['free']),
                             (1 if config==29 else 11,1 if config==29 else 11,1))
            saved = self.store.path.read_bytes()
            before = deepcopy(self.store.state)
            with patch.object(self.session.fitting_lottery,'randbelow',
                              side_effect=AssertionError('奇珍重放不得重新抽取')):
                replay = self.session.handle_request(DRAW_REQ,packet)
            self.assertEqual(next(p for p in replay if roles.op(p)==DRAW_RSP),result)
            self.assertEqual(self.store.state,before)
            self.assertEqual(self.store.path.read_bytes(),saved)
        self.assertEqual(stock(2491456),1)

        self.open(641,1001913)
        self.assertEqual(self.store.state.wallets['bound_silver'],initial['bound_silver']+100000)

        original = json.loads((Path(__file__).resolve().parent/
                               'mall/qizhen_token_original_draw_20261119.json').read_bytes())
        proposed = deepcopy(self.store.state)
        rewards = ((519,1001888,8,'bound_points',800),(527,1001888,5,'bound_points',500),
                   (522,1001889,5,'bound_silver',5000000),(531,1001889,2,'bound_silver',2000000))
        actual_guids = []
        for group,tid,count,_,_ in rewards:
            reward_id = original['groups'][str(group)]['nRewardId']
            before = sum(item.count for item in proposed.items if item.template_id==tid)
            guid = self.session.fitting_lottery.grant(proposed,reward_id,catalog=original)
            self.assertTrue(any(item.guid==guid and item.template_id==tid for item in proposed.items))
            self.assertEqual(sum(item.count for item in proposed.items if item.template_id==tid),before+count)
            actual_guids.append(guid)
        self.store._commit(proposed)
        self.session.active[2]._restore()
        self.assertTrue(all(any(item.guid==guid for item in self.store.state.items) for guid in actual_guids))
        for seq,(_,tid,count,wallet,delta) in enumerate(rewards,642):
            previous = self.store.state.wallets[wallet]
            item_count = stock(tid)
            request,_ = self.open(seq,tid,count)
            self.assertEqual((stock(tid),self.store.state.wallets[wallet]),(item_count-count,previous+delta))
            saved = self.store.path.read_bytes()
            self.assertEqual(gifts.error(self.session.handle_request(0x3e80,request)),0)
            self.assertEqual(self.store.path.read_bytes(),saved)
        self.enter()
        self.assertEqual(stock(3000392),1)
        self.assertEqual(self.store.state.wallets['bound_points'],initial['bound_points']-4700)
        self.assertEqual(self.store.state.wallets['bound_silver'],initial['bound_silver']+7100000)

    def test_fuling_crystals_buy_six_shelves_and_equip_all_five_fashion_items(self):
        from native_market import FULING_EXCHANGE_CATALOG, FULING_FASHIONS, FULING_OWNED_NOTICE
        from native_system_chat import build_system_chat

        shop, coin = 4297, 180935
        tested_at = int(self.store.wall_clock())
        self.store.wall_clock = lambda: tested_at
        catalog = json.loads(FULING_EXCHANGE_CATALOG.read_bytes())
        original = catalog['evidence']['original_shelves']
        self.assertEqual([row['dwID'] for row in original], list(range(16774, 16780)))
        wallets = self.store.state.wallets.copy()
        self.assertEqual(self.buy(42970, [(9876, 8, 158400, 0), (9877, 2, 57600, 1)]), 0)
        for currency, amount in (('points', 158400), ('bound_points', 57600)):
            self.assertEqual(self.store.state.wallets[currency], wallets[currency] - amount)

        def stock(tid):
            return pity_wire.stock(self.store.state).get(tid, 0)

        self.assertEqual(stock(coin), 10)
        unopened = exchange.request(self.actor, 2, shop, shelf=16774, sequence=42971)
        saved = self.store.path.read_bytes()
        self.assertLess(market.error(self.session.handle_request(0x37de, unopened)), 0)
        self.assertEqual(self.store.path.read_bytes(), saved)
        opened = self.session.handle_request(0x37de, exchange.request(self.actor, 1, shop))
        self.assertEqual(struct.unpack_from('>BQIi', opened[0], 12), (1, 0, shop, 0))
        self.assertEqual(CPU(opened[0][13:]).run(0x3a64010), (0, len(opened[0])-13))
        for row in original[:-1]:
            shelf, tid = row['dwID'], row['dwItemID']
            alternate, original_fashion = FULING_FASHIONS[shelf]
            order = exchange.request(self.actor, 2, shop, shelf=shelf, sequence=shelf)
            before_coins = stock(coin)
            for owned in (alternate, original_fashion):
                state = deepcopy(self.store.state)
                state.fashion_owned[owned] = 0
                self.store._commit(state)
                saved = self.store.path.read_bytes()
                denied = self.session.handle_request(0x37de, order)
                self.assertLess(market.error(denied), 0)
                self.assertIn(build_system_chat(FULING_OWNED_NOTICE, server_time=int(self.store.wall_clock())), denied)
                self.assertEqual(self.store.path.read_bytes(), saved)
                state = deepcopy(self.store.state)
                del state.fashion_owned[owned]
                self.store._commit(state)
            if shelf == 16774:
                state = deepcopy(self.store.state)
                state.fashion_owned[alternate] = int(self.store.wall_clock()) + 1200
                self.store._commit(state)
            replies = self.session.handle_request(0x37de, order)
            self.assertEqual(market.error(replies), 0)
            self.assertEqual(exchange.personal_limits(replies)[shelf], (1, 0, 0, 0))
            item, = [item for item in self.store.state.items if item.template_id == tid]
            self.assertEqual(item.flags, 1)
            self.assertEqual(stock(coin), before_coins-2)
            collect = fashion_wire.wardrobe_request(self.actor, 1, struct.pack('>BHi', 2, item.position, tid), tid)
            ack = next(p for p in self.session.handle_request(0x48a, collect) if roles.op(p) == 0x48b)
            self.assertEqual(struct.unpack_from('>iBi', ack, 12), (0, 1, original_fashion))
            self.assertEqual(self.store.state.fashion_owned[original_fashion], 0)
            self.assertEqual(stock(tid), 0)
            saved = self.store.path.read_bytes()
            self.assertEqual(market.error(self.session.handle_request(0x37de, order)), 0)
            self.assertEqual(self.store.path.read_bytes(), saved)
            slots = [0]*35
            slot = self.session.fashion.definitions[original_fashion]['allowed_set_slots'][0]
            slots[slot] = original_fashion
            configure = fashion_wire.wardrobe_request(self.actor, 2, b'\x01'+build_set_wire(slots)+bytes(4), tid+100)
            equip = fashion_wire.wardrobe_request(self.actor, 3, b'\x01'+bytes(4), tid+200)
            for action, raw in ((2, configure), (3, equip)):
                ack = next(p for p in self.session.handle_request(0x48a, raw) if roles.op(p) == 0x48b)
                self.assertEqual(struct.unpack_from('>iBB', ack, 12), (0, action, 1))
            self.assertEqual(project_role_fashion(self.store.state)['equipment'][16+slot], tid)

        self.assertEqual(stock(coin), 0)
        # These may be crystals already in an old bag, outside the two listings' purchase caps.
        state = deepcopy(self.store.state)
        self.store._deliver(state, Offer('fixture.fuling-existing-crystals', coin, 6, 'points', 0, 1), 1)
        self.store._commit(state)
        self.session.active[2]._restore()
        order = exchange.request(self.actor, 2, shop, shelf=16779, count=5, sequence=42972)
        saved = self.store.path.read_bytes()
        with patch.object(self.store, '_commit', side_effect=OSError('isolated Fuling write failure')):
            with self.assertRaisesRegex(OSError, 'isolated Fuling write failure'):
                self.session.handle_request(0x37de, order)
        self.assertEqual(self.store.path.read_bytes(), saved)
        replies = self.session.handle_request(0x37de, order)
        self.assertEqual(market.error(replies), 0)
        self.assertEqual(exchange.personal_limits(replies)[16779], (5, 0, 0, 0))
        self.assertEqual((stock(coin), stock(180934)), (1, 15))
        self.enter()
        self.session.handle_request(0x37de, exchange.request(self.actor, 1, shop))
        self.assertTrue(all(self.store.state.fashion_owned[fid] == 0 for _, fid in FULING_FASHIONS.values()))
        self.assertEqual(project_role_fashion(self.store.state)['equipment'][16+slot], tid)
        self.assertEqual((stock(coin), stock(180934)), (1, 15))
        saved = self.store.path.read_bytes()
        more = exchange.request(self.actor, 2, shop, shelf=16779, sequence=42973)
        self.assertLess(market.error(self.session.handle_request(0x37de, more)), 0)
        self.assertEqual(self.store.path.read_bytes(), saved)

    def test_legacy_qizhen_all_ordinary_shelves_and_vehicle_skill_book(self):
        from native_market import LEGACY_QIZHEN_EXCHANGE_CATALOG
        from literal_skill_books import unlocked

        catalog = json.loads(LEGACY_QIZHEN_EXCHANGE_CATALOG.read_bytes())
        original = {row['dwID']: row for row in catalog['evidence']['original_shelves']}
        self.assertEqual(len(original), 26)
        self.store.wall_clock = lambda: datetime(2026, 11, 29, 0, 30, tzinfo=LOCAL_TIME).timestamp()
        state = deepcopy(self.store.state)
        for tid in (3000393, 3000394):
            self.store._deliver(state, Offer('fixture.legacy.qizhen', tid, 1000, 'points', 0, 1), 1)
        self.store._commit(state)
        self.session.active[2]._restore()

        def stock(tid):
            return pity_wire.stock(self.store.state)[tid]

        def order(shelf, tick, count=1):
            packet = exchange.request(self.actor, 2, 5015, shelf=shelf, count=count, sequence=tick)
            return self.session.handle_request(0x37de, packet)

        opened = self.session.handle_request(0x37de, exchange.request(self.actor, 1, 5015))
        response = next(p for p in opened if roles.op(p) == 0x37dd and p[12] == 1)
        self.assertEqual(CPU(response[13:]).run(0x3a64010), (0, len(response)-13))
        self.assertEqual(len(self.session.market.stocks(5015)), 26)
        accepted = 0
        wallets = dict(self.store.state.wallets)
        for shelf, row in original.items():
            before = self.store.path.read_bytes()
            coin, = row['nCost1Param2Array']
            tid = row['dwItemID']
            balance, quantity = stock(coin), stock(tid)
            replies = order(shelf, shelf)
            if row['buyCondition']:
                self.assertLess(market.error(replies), 0)
                self.assertEqual(self.store.path.read_bytes(), before)
                continue
            accepted += 1
            self.assertEqual(market.error(replies), 0, shelf)
            self.assertEqual((stock(coin), stock(tid)),
                             (balance-row['nCost1Param1'], quantity+row['nPackNum']))
            self.assertTrue(all(i.flags & 1 for i in self.store.state.items if i.template_id == tid))
            if row['nPersonalLimit']:
                mode = row['nRefreshMode']
                refresh = ({0: 0, 3: int(datetime(2026, 11, 30, 0, 1, tzinfo=LOCAL_TIME).timestamp()),
                            4: int(datetime(2026, 12, 1, 0, 1, tzinfo=LOCAL_TIME).timestamp())})[mode]
                self.assertEqual(exchange.personal_limits(replies)[shelf], (1, refresh, 0, 0))
        self.assertEqual(accepted, 18)
        self.assertEqual(self.store.state.wallets, wallets)
        saved = self.store.path.read_bytes()
        self.assertEqual(market.error(order(16829, 16829)), 0)
        self.assertLess(market.error(order(16829, 16830)), 0)
        self.assertEqual(self.store.path.read_bytes(), saved)

        self.open(669, 1001974)
        self.assertEqual((stock(1001974), stock(8112059), stock(20170000)), (0, 1, 1))
        self.open(670, 20170000)
        self.assertEqual(stock(20170000), 0)
        self.assertIn(20170000, unlocked(self.store.state.skill_books))

        vouchers = stock(180934)
        self.open(671, 1001915)
        self.assertEqual((stock(1001915), stock(180934)), (0, vouchers+10))
        self.open(672, 1001907)
        self.open(673, 1001973)
        self.open(674, 2020089)
        self.assertIn(20201310, unlocked(self.store.state.skill_books))
        rewards = {8104043: 1066, 8104044: 1067, 8104025: 1049, 8104026: 1050,
                   8104027: 1051, 8104029: 1052, 8105303: 2289, 8105304: 2295,
                   8105305: 2296, 8105306: 2297, 8105736: 2541}
        for tid, fid in rewards.items():
            item = next(i for i in self.store.state.items if i.template_id == tid)
            result = fashion_wire.collect(self.session.handle_request, self.actor, item, tid)
            self.assertEqual(result[:3], (0, 1, fid))
            self.assertEqual(stock(tid), 0)
        self.assertEqual(market.error(order(16208, 675, count=3)), 0)
        for index, (tid, count) in enumerate(((2491043, 1), (2491044, 1), (2491045, 2), (2491046, 2))):
            self.now += 1
            item = next(i for i in self.store.state.items if i.template_id == 2491041)
            packet = select_wire.request(tick=676+index, slot=item.position, actor=self.actor, indices=(index,))
            before = stock(tid)
            self.assertEqual(gifts.error(self.session.handle_request(0x3e80, packet)), 0)
            self.assertEqual(stock(tid), before+count)
        self.assertEqual(stock(2491041), 0)
        wall_clock = self.store.wall_clock
        self.enter()
        self.store.wall_clock = wall_clock
        self.assertIn(20170000, unlocked(self.store.state.skill_books))
        self.assertIn(20201310, unlocked(self.store.state.skill_books))
        self.assertTrue(set(rewards.values()) <= self.store.state.fashion_owned.keys())
        self.assertEqual(stock(8112059), 1)
        self.assertEqual(exchange.personal_limits(self.session.handle_request(0x37de,
                         exchange.request(self.actor, 1, 5015)))[16829], (1, 0, 0, 0))

    def test_qizhen_exchange_with_existing_materials_and_original_limits(self):
        def stamp(month,day,minute):
            return datetime(2026,month,day,0,minute,tzinfo=LOCAL_TIME).timestamp()

        def order(shop,shelf,seq,count=1):
            request = exchange.request(self.actor,2,shop,shelf=shelf,count=count,sequence=seq)
            return self.session.handle_request(0x37de,request)

        def stock(template):
            return pity_wire.stock(self.store.state)[template]

        self.store.wall_clock = lambda:stamp(11,29,30)
        catalog = json.loads(QIZHEN_EXCHANGE_CATALOG.read_bytes())
        before = self.store.path.read_bytes()
        self.assertLess(market.error(order(4398,42056,660)),0)
        self.assertEqual(self.store.path.read_bytes(),before)
        opened = self.session.handle_request(0x37de,market.group(QIZHEN_EXCHANGE_SHOPS,sequence=661,actor=self.actor))
        packet = next(p for p in opened if roles.op(p)==0x37dd and p[12]==9)
        self.assertEqual(struct.unpack_from('>Bii',packet,12),(9,0,3))
        offset = 21
        for shop,count in zip(QIZHEN_EXCHANGE_SHOPS,(65,16,20),strict=True):
            npc,sid,err,_,_,_,_,_,size = struct.unpack_from('>QIiBIBiiI',packet,offset)
            self.assertEqual((npc,sid,err,size),(0,shop,0,count))
            offset += 34 + size*42
        self.assertEqual(offset,len(packet))
        limits = exchange.personal_limits(opened)
        self.assertEqual(limits[42056],(0,int(stamp(11,30,1)),0,0))
        self.assertEqual(limits[42092],(0,int(stamp(12,1,1)),0,0))
        self.assertLess(market.error(order(4398,42056,662)),0)
        self.assertEqual(self.store.path.read_bytes(),before)

        staged = deepcopy(self.store.state)
        for token in range(2491456,2491460):
            self.store._deliver(staged,Offer(f'fixture.qizhen.{token}',token,1000,'points',0,1),1)
        self.store._commit(staged)
        self.session.active[2]._restore()
        before = self.store.path.read_bytes()
        self.assertLess(market.error(order(4398,42062,663)),0)
        self.assertLess(market.error(order(4399,42056,664)),0)
        self.assertEqual(self.store.path.read_bytes(),before)
        with patch('native_inventory_store.atomic_replace',side_effect=OSError('isolated Qizhen exchange save failure')):
            with self.assertRaisesRegex(OSError,'isolated Qizhen exchange save failure'):
                order(4398,42056,665)
        self.assertEqual(self.store.path.read_bytes(),before)
        rows = [r for r in catalog['shelves'].values() if not r['condition_blockers']]
        self.assertEqual(len(rows),15)
        wallets = dict(self.store.state.wallets)
        for seq,row in enumerate(rows,665):
            shelf,tid = row['shelf_id'],row['item_id']
            cost = row['costs'][0]
            coin, = cost['cost_param2']
            balances = stock(coin),stock(tid)
            replies = order(row['shop_ids'][0],shelf,seq)
            self.assertEqual(market.error(replies),0,shelf)
            self.assertEqual((stock(coin),stock(tid)),(balances[0]-cost['cost_param1'],balances[1]+row['quantity_per_unit']))
            self.assertTrue(all(i.flags==1 for i in self.store.state.items if i.template_id==tid))
            result = next(p for p in replies if roles.op(p)==0x37dd and p[12]==2)
            self.assertEqual(CPU(result[13:]).run(0x3a64820),(0,len(result)-13))
        self.assertEqual(self.store.state.wallets,wallets)
        before = self.store.path.read_bytes()
        self.assertEqual(market.error(order(4398,42056,665)),0)
        self.assertEqual(self.store.path.read_bytes(),before)
        self.assertEqual(market.error(order(4398,42056,690,count=49)),0)
        self.store.wall_clock = lambda:stamp(11,30,0)
        self.assertLess(market.error(order(4398,42056,691)),0)
        self.store.wall_clock = lambda:stamp(11,30,1)
        self.assertEqual(exchange.personal_limits(order(4398,42056,692))[42056][0],1)
        self.store.wall_clock = lambda:stamp(12,1,0)
        self.assertLess(market.error(order(4398,42092,693)),0)
        self.store.wall_clock = lambda:stamp(12,1,1)
        self.assertEqual(exchange.personal_limits(order(4398,42092,694))[42092][0],1)
        stocks = pity_wire.stock(self.store.state)
        self.enter()
        self.assertEqual(pity_wire.stock(self.store.state),stocks)

    def test_original_purchase_bonus_five_vouchers_balance_replay_and_spend(self):
        original = dict(self.store.state.wallets)
        self.assertEqual(self.buy(100,[(11403,1,22800,0)]),0)
        self.assertEqual(pity_wire.stock(self.store.state)[SISI_BAG],2)
        self.assertEqual(self.buy(101,[(11403,1,22800,0)]),0)
        self.assertEqual(pity_wire.stock(self.store.state)[SISI_BAG],2)
        self.assertEqual(self.store.state.wallets['points'],original['points']-45600)
        first = iter((0,545))
        self.session.gifts.randbelow = lambda n:next(first)
        request,_ = self.open(102,SISI_BAG,2)
        self.assertEqual(pity_wire.stock(self.store.state)[SISI_BAG],0)
        self.assertEqual(self.store.state.wallets['bound_points'],original['bound_points'])
        saved = self.store.path.read_bytes()
        self.assertEqual(gifts.error(self.session.handle_request(0x3e80,request)),0)
        self.assertEqual(self.store.path.read_bytes(),saved)
        # Exercise all five payout branches on the same role. Only the first two
        # source bags are awarded by checkout; the remaining three are fixtures.
        store = self.store
        state = deepcopy(store.state)
        store._deliver(state,Offer('fixture.sisi',SISI_BAG,1,'points',0,1),3)
        store._commit(state)
        self.session.active[2]._restore()
        rest = iter((905,985,995))
        self.session.gifts.randbelow = lambda n:next(rest)
        self.open(103,SISI_BAG,3)
        self.assertEqual({i.template_id:i.count for i in store.state.items if i.template_id in VOUCHERS},
                         dict.fromkeys(VOUCHERS,1))
        self.assertTrue(all(i.flags & 1 for i in store.state.items if i.template_id in VOUCHERS))
        self.enter()
        total = original['bound_points']
        for seq,(tid,amount) in enumerate(VOUCHERS.items(),110):
            self.assertEqual(pity_wire.stock(self.store.state)[tid],1)
            request,packets = self.open(seq,tid)
            total += amount
            self.assertEqual(self.store.state.wallets['bound_points'],total)
            sync = next(p for p in packets if roles.op(p)==0x6cd)
            self.assertEqual(struct.unpack_from('>Q',sync,36)[0],total)
            saved = self.store.path.read_bytes()
            self.assertEqual(gifts.error(self.session.handle_request(0x3e80,request)),0)
            self.assertEqual(self.store.path.read_bytes(),saved)
            self.assertEqual(pity_wire.stock(self.store.state)[tid],0)
        self.enter()
        self.assertEqual(self.store.state.wallets['bound_points'],total)
        self.assertEqual(self.buy(120,[(6662,1,2870,1)]),0)
        self.assertEqual(self.store.state.wallets['bound_points'],total-2870)

    def test_waist_both_checkout_tenders_relogin_before_guarantee_and_wear_all_seven(self):
        wallets = dict(self.store.state.wallets)
        self.assertEqual(self.buy(200,[(8845,12,69600,0),(8846,14,81200,1)]),0)
        self.assertEqual(pity_wire.stock(self.store.state)[NIUYIN_BOX],26)
        self.assertEqual(self.store.state.wallets,wallets | {
            'points':wallets['points']-69600, 'bound_points':wallets['bound_points']-81200,
        })
        ordinary = (5,27,49,85,124,164)
        for opening in range(24):
            ticket = ordinary[opening%len(ordinary)]
            self.session.gifts.randbelow = lambda n:ticket
            self.open(210+opening,NIUYIN_BOX)
        self.assertEqual(self.store.state.gift_pity['10139'],[24,0])
        self.assertEqual(pity_wire.stock(self.store.state)[8102642],0)
        self.enter()
        wire = pity_wire.progress(self.session.handle_request(QUERY,pity_wire.query(self.actor,1)))
        cpu = CPU(wire)
        self.assertEqual(cpu.run(0x3c579d0),(0,14))
        self.assertEqual(tuple(cpu.read(OUTPUT+x,2) for x in (8,10,12)),(10139,24,0))
        self.session.gifts.randbelow = lambda n:self.fail('first guaranteed gift drew randomly')
        request,_ = self.open(250,NIUYIN_BOX)
        self.assertEqual(pity_wire.stock(self.store.state)[8102642],1)
        saved = self.store.path.read_bytes()
        self.assertEqual(gifts.error(self.session.handle_request(0x3e80,request)),0)
        self.assertEqual(self.store.path.read_bytes(),saved)
        self.session.gifts.randbelow = lambda n:5
        self.open(251,NIUYIN_BOX)
        self.assertEqual(self.store.state.gift_pity['10139'],[0,1])
        for index,(tid,fid) in enumerate(WAIST.items()):
            owned = next(i for i in self.store.state.items if i.template_id==tid)
            self.assertEqual(owned.flags & 1,1)
            tick = 270+index*3
            collect = fashion_wire.wardrobe_request(self.actor,1,struct.pack('>BHi',2,owned.position,9),tick)
            result = self.session.handle_request(0x48a,collect)
            ack = next(p for p in result if roles.op(p)==0x48b)
            self.assertEqual(struct.unpack_from('>iBi',ack,12),(0,1,fid))
            ids = [0]*35
            ids[4] = fid
            wire = build_set_wire(ids)
            for action,body in ((2,b'\x01'+wire+bytes(4)),(3,b'\x01'+bytes(4))):
                raw = fashion_wire.wardrobe_request(self.actor,action,body,tick+action-1)
                result = self.session.handle_request(0x48a,raw)
                ack = next(p for p in result if roles.op(p)==0x48b)
                self.assertEqual(struct.unpack_from('>iB',ack,12),(0,action))
            self.assertEqual(project_role_fashion(self.store.state)['equipment'][20],tid)
        self.enter()
        self.assertEqual(self.store.state.fashion_owned,dict.fromkeys(WAIST.values(),0))
        self.assertEqual(project_role_fashion(self.store.state)['equipment'][20],8102728)

    def test_waist_sale_to_original_merchant_and_all_twenty_coin_shelves(self):
        self.assertEqual(self.buy(310,[(8845,8,46400,0)]),0)
        for seq,ticket in enumerate((0,5,5,27,49,85,124,164),320):
            self.session.gifts.randbelow = lambda n:ticket
            self.open(seq,NIUYIN_BOX)
        red = next(i for i in self.store.state.items if i.template_id==8102638)
        collect = fashion_wire.wardrobe_request(self.actor,1,struct.pack('>BHi',2,red.position,9),330)
        reply = next(p for p in self.session.handle_request(0x48a,collect) if roles.op(p)==0x48b)
        self.assertEqual(struct.unpack_from('>iBi',reply,12),(0,1,4301))
        vendor = self.session.npc_shops
        npc = 0x2000000000123
        point = {'template_id':10108085}

        def npc_request(seq, body):
            return struct.pack('>IIIIQI',28+len(body),0x37de,0,seq,self.actor,0x37de)+body

        def sold(seq, item, *, sold_type=0):
            return npc_request(seq,struct.pack('>BQIIB',3,npc,2,item.position,sold_type))

        def sale_result(packets):
            ack = next(p for p in packets if roles.op(p)==0x37dd and p[12]==3)
            return ack,struct.unpack_from('>i',ack,29)[0]

        items = [i for i in self.store.state.items if i.template_id in WAIST]
        self.assertEqual({i.template_id for i in items},WAIST.keys())
        stock = pity_wire.stock
        initial_wallets = dict(self.store.state.wallets)
        saved = self.store.path.read_bytes()
        request = sold(331,items[0])
        self.assertLess(sale_result(self.session.handle_request(0x37de,request))[1],0)
        self.assertEqual(self.store.path.read_bytes(),saved)
        # Use the captured merchant template-to-shop binding and a local in-range fixture.
        with patch.object(vendor.world,'interaction_point',side_effect=lambda actor:point if actor==npc else None):
            opened = vendor.handle_request(0x37de,npc_request(332,struct.pack('>BQI',1,npc,3023)))
            self.assertEqual(struct.unpack_from('>i',opened[0],25)[0],0)
            self.assertLess(sale_result(self.session.handle_request(0x37de,sold(333,items[0],sold_type=2)))[1],0)
            self.assertEqual(self.store.path.read_bytes(),saved)
            before_failure = deepcopy(self.store.state)
            before_failure_bag = deepcopy(self.session.active[2].items.bag.items)
            with patch('native_inventory_store.atomic_replace',side_effect=OSError('isolated sale write failure')) as write:
                self.assertEqual(sale_result(self.session.handle_request(0x37de,request))[1],-1)
            write.assert_called_once()
            self.assertIn((('npc_shop_sale_rejected',),dict(npc=npc,position=items[0].position,
                reason='isolated sale write failure')),self.case.events)
            self.assertEqual(self.store.state,before_failure)
            self.assertEqual(self.session.active[2].items.bag.items,before_failure_bag)
            self.assertEqual(self.store.path.read_bytes(),saved)
            cpu=CPU(request[29:]);cpu.reg.update(rdx=3,r8=STREAM)
            self.assertEqual(cpu.run(0x3a62f10),(0,17))
            for index,item in enumerate(items):
                request = sold(331 if index==0 else 340+index,item)
                ack,result = sale_result(self.session.handle_request(0x37de,request))
                self.assertEqual(result,0)
                self.assertEqual(stock(self.store.state)[COIN],5*(index+1))
                self.assertEqual(stock(self.store.state)[item.template_id],0)
                cpu = CPU(ack[13:])
                self.assertEqual(cpu.run(0x3a64c10),(0,len(ack)-13))
                self.assertEqual(cpu.read(OUTPUT+0x16,4),item.template_id)
                saved = self.store.path.read_bytes()
                self.assertEqual(sale_result(self.session.handle_request(0x37de,request)),(ack,0))
                self.assertEqual(self.store.path.read_bytes(),saved)
        self.assertEqual(self.store.state.wallets,initial_wallets)
        self.assertEqual(self.store.state.fashion_owned,{4301:0})
        self.enter()
        self.assertEqual(stock(self.store.state)[COIN],35)
        self.assertEqual(self.store.state.fashion_owned,{4301:0})
        shop,shelves=market_rows()
        opened=self.session.handle_request(0x37de,exchange.request(self.actor,1,SHOP))
        panel=opened[0]
        self.assertEqual(struct.unpack_from('>BQIi',panel,12),(1,0,SHOP,0))
        self.assertEqual(struct.unpack_from('>I',panel,43)[0],20)
        self.assertEqual(CPU(panel[13:]).run(0x3a64010),(0,len(panel)-13))
        self.assertTrue(all(exchange.personal_limits(opened)[sid]==(0,0,0,0) for sid in shop['shelf_ids']))

        # Spend only earned coins for the first exchange; add isolated stock to exercise the other prices.
        sample=exchange.request(self.actor,2,SHOP,shelf=14180,sequence=401)
        self.assertEqual(market.error(self.session.handle_request(0x37de,sample)),0)
        self.assertEqual(stock(self.store.state)[COIN],31)
        self.assertEqual(stock(self.store.state)[1801191],1)
        needed=sum(shelf['costs'][0]['cost_param1'] for shelf in shelves.values())-4
        state=deepcopy(self.store.state)
        self.store._deliver(state,Offer('fixture.niuyin.coins',COIN,needed,'points',0,1),1)
        self.store._commit(state)
        self.session.active[2]._restore()
        for seq,(key,shelf) in enumerate(shelves.items(),410):
            if key=='14180':
                continue
            before=stock(self.store.state)
            order=exchange.request(self.actor,2,SHOP,shelf=int(key),sequence=seq)
            replies=self.session.handle_request(0x37de,order)
            self.assertEqual(market.error(replies),0,key)
            after=stock(self.store.state)
            self.assertEqual(before[COIN]-after[COIN],shelf['costs'][0]['cost_param1'])
            self.assertEqual(after[shelf['item_id']]-before[shelf['item_id']],1)
            self.assertEqual(exchange.personal_limits(replies)[int(key)],(1,0,0,0))
        self.assertEqual(stock(self.store.state)[COIN],31)
        self.enter()
        self.session.handle_request(0x37de,exchange.request(self.actor,1,SHOP))
        state=deepcopy(self.store.state)
        self.store._deliver(state,Offer('fixture.niuyin.limit',COIN,160,'points',0,1),1)
        self.store._commit(state)
        self.session.active[2]._restore()
        saved=self.store.path.read_bytes()
        self.assertLess(market.error(self.session.handle_request(0x37de,
            exchange.request(self.actor,2,SHOP,shelf=14176,sequence=440))),0)
        self.assertEqual(self.store.path.read_bytes(),saved)
        for seq,(tid,rewards) in enumerate({
            1001530:{1081401:1,1081402:1,1081403:1},1001543:{1081501:1,1081502:1,1081503:1},
            1001544:{1081601:1,1081602:1,1081603:1},1801049:{3000008:6},1801055:{1083911:10},
        }.items(),450):
            before=stock(self.store.state)
            self.open(seq,tid)
            after=stock(self.store.state)
            self.assertEqual(after-before,rewards)
            self.assertEqual(after[tid],before[tid]-1)
        order=exchange.request(self.actor,2,SHOP,shelf=14182,count=3,sequence=459)
        self.assertEqual(market.error(self.session.handle_request(0x37de,order)),0)
        for index,tid in enumerate(range(1084401,1084405)):
            self.now+=1
            choice=next(i for i in self.store.state.items if i.template_id==1801392)
            request=select_wire.request(tick=460+index,slot=choice.position,actor=self.actor,indices=(index,))
            self.assertEqual(gifts.error(self.session.handle_request(0x3e80,request)),0)
            self.assertEqual(stock(self.store.state)[tid],1)

    def test_gold_gem_vouchers_sell_as_stack_and_fund_all_original_gem_shelves(self):
        self.assertEqual(self.buy(500,[(8845,1,5800,0)]),0)
        self.session.gifts.randbelow = lambda n:0
        self.open(501,NIUYIN_BOX)
        waist = next(i for i in self.store.state.items if i.template_id in WAIST)
        vendor = self.session.npc_shops
        npc = 0x2000000000123
        stock = lambda tid: pity_wire.stock(self.store.state)[tid]

        def send(mid, seq, body):
            raw = struct.pack('>IIQQI',28+len(body),mid,seq,self.actor,mid)+body
            return self.session.handle_request(mid,raw)

        def sale(seq, item, error=0):
            packets = send(0x37de,seq,struct.pack('>BQIIB',3,npc,2,item.position,0))
            ack = next(p for p in packets if roles.op(p)==0x37dd and p[12]==3)
            self.assertEqual(struct.unpack_from('>i',ack,29)[0],error)
            return ack

        def open_merchant(seq):
            packet, = send(0x37de,seq,struct.pack('>BQI',1,npc,3023))
            self.assertEqual(struct.unpack_from('>i',packet,25)[0],0)

        def market_command(action, seq, shop, **fields):
            raw = exchange.request(self.actor,action,shop,sequence=seq,**fields)
            return self.session.handle_request(0x37de,raw)

        with patch.object(vendor.world,'interaction_point',side_effect=lambda actor:dict(template_id=10108085) if actor==npc else None):
            open_merchant(502)
            sale(503,waist)
            self.assertEqual(stock(COIN),5)
            market_command(1,504,SHOP)
            bought = market_command(2,505,SHOP,shelf=14189,count=5)
            self.assertEqual(market.error(bought),0)
            self.assertEqual(exchange.personal_limits(bought)[14189],(5,0,0,0))
            self.assertEqual(stock(COIN),0)
            ticket = next(i for i in self.store.state.items if i.template_id==TICKET)
            self.assertEqual((ticket.count,ticket.flags),(5,1))
            open_merchant(506)
            saved = self.store.path.read_bytes()
            before_failure = deepcopy(self.store.state)
            before_failure_bag = deepcopy(self.session.active[2].items.bag.items)
            with patch('native_inventory_store.atomic_replace',side_effect=OSError('isolated voucher sale failure')) as write:
                sale(507,ticket,error=-1)
            write.assert_called_once()
            self.assertIn((('npc_shop_sale_rejected',),dict(npc=npc,position=ticket.position,
                reason='isolated voucher sale failure')),self.case.events)
            self.assertEqual(self.store.state,before_failure)
            self.assertEqual(self.session.active[2].items.bag.items,before_failure_bag)
            self.assertEqual(self.store.path.read_bytes(),saved)
            wallets = dict(self.store.state.wallets)
            ack = sale(507,ticket)
            self.assertEqual(ack[33:-2],item_wire(ticket))
            self.assertEqual(CPU(ack[13:]).run(0x3a64c10),(0,len(ack)-13))
            self.assertEqual((stock(TICKET),stock(FRAGMENT)),(0,10))
            self.assertEqual(self.store.state.wallets,wallets)
            saved = self.store.path.read_bytes()
            self.assertEqual(sale(507,ticket),ack)
            self.assertEqual(self.store.path.read_bytes(),saved)

        # The archived room merchant has a shelf, but its four rewards are
        # missing from the installed collection cards and stages.
        room_panel, = market_command(1, 490, 4385)
        self.assertEqual(struct.unpack_from('>BQIi', room_panel, 12), (1, 0, 4385, -1))
        self.assertLess(market.error(market_command(2, 491, 4385, shelf=31021)), 0)
        self.assertEqual(self.store.path.read_bytes(), saved)
        self.assertEqual((stock(FRAGMENT), stock(18211), stock(18184)), (10, 0, 0))

        shelves = gem_exchange()['shelves']
        panel, = market_command(1,508,GEM_SHOP)
        self.assertEqual(struct.unpack_from('>BQIi',panel,12),(1,0,GEM_SHOP,0))
        self.assertEqual(struct.unpack_from('>I',panel,43)[0],35)
        self.assertEqual(CPU(panel[13:]).run(0x3a64010),(0,len(panel)-13))
        saved = self.store.path.read_bytes()
        self.assertLess(market.error(market_command(2,509,GEM_SHOP,shelf=5463)),0)
        self.assertEqual(self.store.path.read_bytes(),saved)
        self.assertEqual(market.error(market_command(2,510,GEM_SHOP,shelf=15764)),0)
        self.assertEqual(stock(FRAGMENT),0)
        self.assertEqual(stock(111403),1)

        def import_gem(tid, seq):
            item = next(i for i in self.store.state.items if i.template_id==tid)
            self.assertEqual(item.flags,1)
            body = struct.pack('>BBHBIHHHi',3,2,item.position,0,0,1,0,0,tid)
            reply = next(p for p in send(0x3e80,seq,body) if roles.op(p)==0x3e81)
            self.assertEqual(struct.unpack_from('>i',reply,13)[0],0)
            self.assertEqual(stock(tid),0)
            return self.store.state.cultivation['jingmai']['gems'][-1]

        sample = import_gem(111403,511)
        self.assertEqual((sample['group'],sample['level'],sample['exp'],sample['bound']),(34001,1,12000,True))
        remaining = [row for row in shelves.values() if row['shelf_id']!=15764]
        proposed = deepcopy(self.store.state)
        proposed.wallets['xiuwei']=1_000_000
        total = sum(row['costs'][0]['cost_param1'] for row in remaining)
        self.store._deliver(proposed,Offer('fixture.gem.fragments',FRAGMENT,total,'points',0,1),1)
        self.store._commit(proposed)
        self.session.active[2]._restore()
        gems = {111403:sample['position']}
        for seq,row in enumerate(remaining,520):
            shelf,tid = row['shelf_id'],row['item_id']
            before = stock(FRAGMENT)
            self.assertEqual(market.error(market_command(2,seq,GEM_SHOP,shelf=shelf)),0,shelf)
            self.assertEqual(before-stock(FRAGMENT),row['costs'][0]['cost_param1'])
            installed = import_gem(tid,seq+100)
            self.assertEqual((installed['group'],installed['bound']),(row['original_gem_group'],True))
            gems[tid] = installed['position']
        self.assertEqual(stock(FRAGMENT),0)

        def successful(mid,seq,body):
            reply = next(p for p in send(mid,seq,body) if roles.op(p)==mid+1)
            self.assertEqual(struct.unpack_from('>i',reply,12)[0],0,self.case.events[-3:])

        from jingmai_catalog import initial_gem_unlocked_locks
        self.assertEqual(self.store.state.cultivation['jingmai']['unlocked_locks'],
                         list(initial_gem_unlocked_locks()))
        successful(0x458c,691,struct.pack('>BBBBH',0,3,0,0,0))
        mounted = set()
        seq = 1000

        def attach(tid,slot):
            nonlocal seq
            seq += 1
            successful(0x458e,seq,struct.pack('>BHBB',0,gems[tid],3,slot))
            actual = next(g for g in self.store.state.cultivation['jingmai']['gems'] if g['position']==gems[tid])
            self.assertEqual(actual['attachments'][0],[3,slot])
            mounted.add(tid)

        before = self.session.profile['fight']
        attach(111403,1)
        self.assertEqual([self.session.profile['fight'][i]-before[i] for i in (41,101)],[15,3])
        for slot,tid in enumerate((111103,111003,110603,110803,110903,110703),2):
            attach(tid,slot)
        for tid,index in ((121601,144),(121501,138),(121401,132)):
            before_element = self.session.profile['fight'][index]
            attach(tid,8)
            self.assertEqual(self.session.profile['fight'][index]-before_element,30)
        for tid in (111503,111603):
            attach(tid,8)
        for slot,tid in zip(range(16,8,-1),(131203,130803,131303,131003,130703,130603,130903,131103),strict=True):
            attach(tid,slot)
        for tid in (121103,120803,120603,121203,121003,120903,120703):
            attach(tid,17)
        successful(0x4590,1100,bytes([3,8]))
        for tid in (131903,131803,131703,131603,131503,131403):
            attach(tid,16)
        successful(0x4590,1101,bytes([3,16]))
        for tid in (121303,121403):
            attach(tid,17)
        self.assertEqual(mounted,gems.keys())
        saved_gems = deepcopy(self.store.state.cultivation['jingmai'])
        self.enter()
        self.assertEqual(self.store.state.cultivation['jingmai'],saved_gems)

        proposed = deepcopy(self.store.state)
        self.store._deliver(proposed,Offer('fixture.full.stack',TICKET,9999,'points',0,1),1)
        ticket = next(i for i in proposed.items if i.template_id==TICKET)
        used = {i.position for i in proposed.items}
        for free in allocation_slots(ticket,proposed.bag_slots):
            if free not in used:
                proposed.items.append(NormalItem(1083002,proposed.next_guid,1,free,flags=1))
                proposed.next_guid+=1
        self.store._commit(proposed)
        self.session.active[2]._restore()
        vendor = self.session.npc_shops
        with patch.object(vendor.world,'interaction_point',side_effect=lambda actor:dict(template_id=10108085) if actor==npc else None):
            open_merchant(1110)
            saved = self.store.path.read_bytes()
            sale(1111,ticket,error=-1)
            self.assertEqual(self.store.path.read_bytes(),saved)
            self.assertEqual((stock(TICKET),stock(FRAGMENT)),(9999,0))
            proposed = deepcopy(self.store.state)
            filler = next(i for i in proposed.items if i.template_id==1083002)
            proposed.items.remove(filler)
            self.store._commit(proposed)
            self.session.active[2]._restore()
            sale(1111,ticket)
            self.assertEqual(stock(TICKET),0)
            self.assertEqual([i.count for i in self.store.state.items if i.template_id==FRAGMENT],[9999,9999])


class SisiNiuyinPoolTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        gifts.GiftTests.setUpClass()
        cls.rules = gifts.GiftTests.gifts['items']
        cls.original = json.loads((Path(__file__).resolve().parents[1]/
                                   'static/mall/original_resource_audit_20261111.json').read_bytes())

    def test_original_weight_boundaries_batch_and_one_time_natural_hit(self):
        controls = {c['id']:c for c in self.original['controls']}
        drops = {d['id']:d for d in self.original['drops']}
        for tid,ctrl,total in ((SISI_BAG,1147,1000),(QIZHEN_BAG,1128,100),(NIUYIN_BOX,1008,200)):
            start = 0
            rule = self.rules[str(tid)]
            for drop_id in controls[ctrl]['drop_ids']:
                drop = drops[drop_id]
                reward = self.original['rewards'][str(drop['reward_id'])]
                expected = list(zip(reward['item_ids'],map(bool,reward['item_bind']),reward['item_counts'],strict=True))
                for ticket in (start,start+drop['prob']-1):
                    if tid==NIUYIN_BOX:
                        items,events,_ = draw(rule,1,{},lambda n:ticket)
                    else:
                        items,events = draw_weighted(rule,1,{},lambda n:ticket)
                    self.assertEqual([(g['template_id'],g['bound'],g['count']*count) for g,count in items],expected)
                    self.assertEqual(events[0]['drop_id'],drop_id)
                start += drop['prob']
            self.assertEqual(start,total)
        bags,events = draw_weighted(self.rules[str(SISI_BAG)],99,{},lambda size:999)
        self.assertEqual(Counter(g['template_id'] for g,count in bags),{2491208:99})
        self.assertEqual(len(events),99)
        progress = {'10139':[23,0]}
        rule = self.rules[str(NIUYIN_BOX)]
        _,hit,_ = draw(rule,1,progress,lambda size:0)
        self.assertFalse(hit[0]['guaranteed'])
        self.assertEqual(progress,{'10139':[0,1]})
        for _ in range(50):
            _,events,_ = draw(rule,1,progress,lambda size:5)
            self.assertEqual(events[0]['drop_id'],10140)
            self.assertFalse(events[0]['guaranteed'])
        self.assertEqual(progress,{'10139':[0,1]})
