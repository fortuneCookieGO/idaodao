"""历史2→3误入普通转移的完整会话回归；全部存档使用系统临时目录。"""
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
import json
import struct
import sys
import unittest
from unittest.mock import patch

CORE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(CORE), str(CORE / 'static')]

import test_career_session_integration as career_fixture
from test_native_mall import request as buy_request
from native_items import item_wire

BAG = 9554009
HISTORICAL_DRAG = bytes.fromhex(
    '0000002900003e80000000000002e41700010000034fa03300003e80'
    '01020000030000000000000000')
RECORDED_EVENTS = {
    'local_role_created', 'local_role_selected', 'mall_purchase',
    'bag_expansion_initialized', 'bag_expansion_committed',
    'bag_expansion_rejected', 'inventory_request',
}


class MallBagSessionRoutingTests(unittest.TestCase):
    # 只借用fixture方法；不继承、导出或收集原大类的测试。
    setUp = career_fixture.CareerSessionTests.setUp
    tearDown = career_fixture.CareerSessionTests.tearDown
    fresh = career_fixture.CareerSessionTests.fresh
    login = career_fixture.CareerSessionTests.login
    select = career_fixture.CareerSessionTests.select
    create = career_fixture.CareerSessionTests.create

    def record(self, stage, mid, packets, start):
        events = [dict(event=args[0], **fields)
                  for args, fields in self.events[start:]
                  if args[0] in RECORDED_EVENTS]
        self.trace.append(dict(stage=stage, request_mid=hex(mid),
                               response_mids=[hex(career_fixture.op(p)) for p in packets],
                               events=events))
        return events

    def send(self, stage, raw):
        mid = int.from_bytes(raw[4:8], 'big')
        start = len(self.events)
        packets = self.session.handle_request(mid, raw)
        self.assertIsNotNone(packets)
        for packet in packets:
            self.assertEqual(int.from_bytes(packet[:4], 'big'), len(packet))
        self.record(stage, mid, packets, start)
        return packets

    def owned(self, mid, body, sequence):
        return struct.pack('>IIQQI', 28 + len(body), mid, sequence,
                           self.role['actor_id'], mid) + body

    def check_bag_reply(self, packets, source, action, callback=0):
        mids = [career_fixture.op(p) for p in packets]
        result, = (p for p in packets if career_fixture.op(p) == 0x3e81)
        self.assertEqual(struct.unpack_from('>BiIi', result, 12),
                         (action, 0, BAG, callback))
        capacity, = (p for p in packets if career_fixture.op(p) == 0x6f5)
        self.assertEqual(struct.unpack_from('>ii', capacity, 20), (350, 10))
        self.assertLess(mids.index(0x6f5), mids.index(0x3e82))
        self.assertLess(mids.index(0x3e82), mids.index(0x3e81))
        self.check_installed_wire(packets, source)

    def check_installed_wire(self, packets, source):
        installed = replace(source, container=3, position=0, flags=1)
        record = struct.pack('>HB', 0, 3) + item_wire(installed)
        self.assertEqual(sum(p[17:].count(record) for p in packets
                             if career_fixture.op(p) == 0x3e82), 1)

    def route_bag(self, stage, raw, source, action):
        handler = self.session.bag_expansion
        transfers = self.session.active[1].transfers
        # 两处只作wraps监测，实际结果完全由完整会话及真实处理器产生。
        with patch.object(handler, 'handle_request', wraps=handler.handle_request) as expansion, \
             patch.object(transfers, 'handle_request', wraps=transfers.handle_request) as ordinary:
            packets = self.send(stage, raw)
            expansion.assert_called_once_with(0x3e80, raw)
            ordinary.assert_not_called()
            self.trace[-1]['route'] = dict(expansion_calls=expansion.call_count,
                                           ordinary_transfer_calls=ordinary.call_count)
        self.check_bag_reply(packets, source, action)
        self.assertFalse(any(event['event'] in ('inventory_request', 'bag_expansion_rejected')
                             for event in self.trace[-1]['events']))
        return packets

    def checkout_install_replay_relogin(self, *, right_click=False):
        self.trace = []
        start = len(self.events)
        self.role = self.create(1)
        self.assertTrue(any(args[0] == 'local_role_created' and
                            fields['actor'] == self.role['actor_id']
                            for args, fields in self.events[start:]))
        self.trace.append(dict(stage='create_role', request_mid='0x2f8',
                               actor=self.role['actor_id']))
        start = len(self.events)
        selected = self.select(self.session, self.role)
        self.record('select_role', 0x320, selected, start)
        mall = self.session.active[2]
        store = mall.store
        self.assertEqual(store.path.parent, self.root)
        self.assertEqual((store.state.bag_slots, store.state.installed_bags), (32, []))

        # 保留初始物品，使用完整会话腾出历史请求的普通槽0。
        starter = mall.items.bag.items[(2, 0)]
        free = next(slot for slot in reversed(range(32))
                    if (2, slot) not in mall.items.bag.items)
        moved = self.send('free_slot_zero', self.owned(0x3e80,
            struct.pack('>BBHBHHi', 1, 2, 0, 2, free, 0, 91), 0x2e415))
        response, = (p for p in moved if career_fixture.op(p) == 0x3e81)
        self.assertEqual(struct.unpack_from('>BiIi', response, 12),
                         (1, 0, starter.template_id, 91))
        ordinary_event, = (e for e in self.trace[-1]['events'] if e['event'] == 'inventory_request')
        self.assertTrue(ordinary_event['handled'])
        self.assertTrue(ordinary_event['effect']['accepted'])

        wallets = dict(store.state.wallets)
        product = mall.catalog.products[128]
        self.assertEqual((product['effective_base_price'], product['currency_id']), (4800, 1))
        order = buy_request([(128, 1, 4800, 1)], tick=0x2e416, actor=self.role['actor_id'])
        bought = self.send('buy_sku_128', order)
        response, = (p for p in bought if career_fixture.op(p) == 0x3a6c)
        self.assertEqual(struct.unpack_from('>i', response, 12), (0,))
        purchase, = (e for e in self.trace[-1]['events'] if e['event'] == 'mall_purchase')
        self.assertEqual((purchase['error'], purchase['new_commit']), (0, True))
        source, = (i for i in store.state.items if i.template_id == BAG)
        self.assertEqual((source.position, source.container, source.count, source.flags), (0, 2, 1, 1))
        expected_wallets = dict(wallets, bound_points=wallets['bound_points'] - 4800)
        self.assertEqual(store.state.wallets, expected_wallets)

        if right_click:
            raw = self.owned(0x3e80, struct.pack('>BBHBIHHHi', 3, 2, 0, 0, 0, 1, 0, 0, 0),
                             0x2e417)
            action = 3
        else:
            # 原日志778cdc6b…:1381；仅替换临时角色RID，其他字节保持原样。
            raw = HISTORICAL_DRAG[:16] + struct.pack('>Q', self.role['actor_id']) + HISTORICAL_DRAG[24:]
            self.assertEqual(raw[24:], bytes.fromhex('00003e8001020000030000000000000000'))
            action = 1
        self.route_bag('install', raw, source, action)
        committed, = (e for e in self.trace[-1]['events'] if e['event'] == 'bag_expansion_committed')
        self.assertEqual((committed['actor'], committed['action'], committed['template_id'],
                          committed['guid'], committed['before'], committed['after']),
                         (self.role['actor_id'], action, BAG, str(source.guid), 32, 50))
        self.assertEqual(store.state.installed_bags, [replace(source, container=3, position=0, flags=1)])
        self.assertFalse(any(i.guid == source.guid for i in store.state.items))
        self.assertEqual((store.state.bag_slots, mall.items.bag_slots, mall.items.transfers.bag_slots),
                         (50, 50, 50))
        self.assertEqual(store.state.wallets, expected_wallets)
        self.assertEqual(len(store.state.bag_expansion_history), 1)

        before = deepcopy(store.state)
        saved = store.path.read_bytes()
        self.route_bag('repeat_install', raw, source, action)
        self.assertEqual(store.state, before)
        self.assertEqual(store.path.read_bytes(), saved)
        self.assertFalse(any(e['event'] == 'bag_expansion_committed' for e in self.trace[-1]['events']))
        repeated_buy = self.send('repeat_purchase', order)
        response, = (p for p in repeated_buy if career_fixture.op(p) == 0x3a6c)
        self.assertEqual(struct.unpack_from('>i', response, 12), (0,))
        purchase, = (e for e in self.trace[-1]['events'] if e['event'] == 'mall_purchase')
        self.assertEqual((purchase['error'], purchase['new_commit']), (0, False))
        self.assertEqual(store.state, before)
        self.assertEqual(store.path.read_bytes(), saved)

        reloaded = self.fresh()
        self.assertIsNot(reloaded, self.session)
        self.assertNotEqual(reloaded.session_nonce, self.session.session_nonce)
        login = self.login(reloaded)
        self.assertIn(self.role['actor_id'], [role['actor_id'] for role in login['roles']])
        start = len(self.events)
        packets = self.select(reloaded, self.role)
        self.record('relogin_select', 0x320, packets, start)
        restored = reloaded.active[2].store
        self.assertEqual(restored.path, store.path)
        self.assertEqual(restored.state.bag_slots, 50)
        self.assertEqual(restored.state.installed_bags, before.installed_bags)
        self.assertCountEqual(restored.state.items, before.items)
        self.assertEqual(restored.state.wallets, expected_wallets)
        self.assertEqual(restored.state.receipts, before.receipts)
        self.assertEqual(restored.state.bag_expansion_history, before.bag_expansion_history)
        self.assertEqual(reloaded.active[1].transfers.bag_slots, 50)
        capacities = [struct.unpack_from('>ii', p, 20) for p in packets if career_fixture.op(p) == 0x6f5]
        self.assertTrue(capacities)
        self.assertEqual(set(capacities), {(350, 10)})
        self.check_installed_wire(packets, source)
        print(json.dumps(dict(scenario='right_click' if right_click else 'historical_drag_2_to_3',
                              trace=self.trace), ensure_ascii=False))

    def test_historical_drag_routes_to_expansion_before_ordinary_transfer(self):
        self.checkout_install_replay_relogin()

    def test_right_click_install_routes_to_expansion_and_survives_relogin(self):
        self.checkout_install_replay_relogin(right_click=True)


if __name__ == '__main__':
    unittest.main()
