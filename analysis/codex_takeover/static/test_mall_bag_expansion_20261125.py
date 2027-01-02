"""十八格包真实商城购买、安装、绑定、重传和重登；仅使用系统临时存档。"""
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import struct
import sys
import tempfile
import unittest

CORE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(CORE), str(CORE / 'static')]

from items.test_bag_expansion import ACTOR, BAG, FOOD, NORMAL, transfer, use
from test_native_mall import request as buy_request
from native_bag_expansion import BagExpansion, bag_row
from native_inventory_transfer import BagTransfers
from native_items import Inventory, NormalItem
from native_mall import Mall
from native_mall_catalog import MallCatalog


class MallBagExpansionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = MallCatalog()

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='mall-bag-20261125-')
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.events = []

    def attach(self, nonce='bag-a', items=()):
        effect = SimpleNamespace(powers={0: (280, 280), 1: (500, 500)},
                                 ready_at={}, clock=lambda: 100.)
        bag = Inventory(items, effect_handler=effect)
        owner = SimpleNamespace(actor=ACTOR, bag=bag, save_path=self.folder / 'role.json',
                                equipment=(), transfers=BagTransfers(
                                    bag, bag_slots=32, stack_limits={}, zero_means_all=True))
        emit = lambda event, **fields: self.events.append((event, fields))
        role = {'level': 130}
        mall = Mall(owner, nonce, emit, catalog=self.catalog, role=role,
                    wallets={'points': 100000, 'bound_points': 100000, 'score': 0})
        mall.store.wall_clock = lambda: 1795120000.
        return mall, BagExpansion(mall, role, nonce, emit)

    def purchase(self, mall, sku=80, count=1, tick=19):
        product = self.catalog.products[sku]
        packet = buy_request([(sku, count, product['effective_base_price'] * count,
                               product['currency_id'])], tick=tick)
        replies = mall.handle_request(0x3a6b, packet)
        result = next(p for p in replies if int.from_bytes(p[4:8], 'big') == 0x3a6c)
        self.assertEqual(struct.unpack_from('>i', result, 12)[0], 0)
        return packet

    def action(self, handler, packet, error=0):
        replies = handler.handle_request(0x3e80, packet)
        self.assertIsNotNone(replies)
        result = next(p for p in replies if int.from_bytes(p[4:8], 'big') == 0x3e81)
        self.assertEqual(struct.unpack_from('>BiIi', result, 12),
                         (packet[28], error, BAG, 77))
        return replies

    def test_points_purchase_right_click_binds_and_relogin_retains_original_guid(self):
        self.assertEqual((bag_row(BAG)['capacity'], bag_row(BAG)['binding']), (18, 1))
        mall, handler = self.attach(items=[NormalItem(FOOD, 7, 3, 32)])
        order = self.purchase(mall)
        source = next(i for i in mall.store.state.items if i.template_id == BAG)
        self.assertEqual((source.flags, source.count), (0, 1))
        self.assertEqual(mall.store.state.wallets['points'], 95200)
        packets = self.action(handler, use(2, source.position))
        self.assertEqual(mall.store.state.bag_slots, 50)
        self.assertEqual(mall.store.state.installed_bags,
                         [NormalItem(BAG, source.guid, 1, 0, container=3, flags=1)])
        self.assertEqual(next(i.position for i in mall.store.state.items if i.guid == 7), 50)
        self.assertEqual(struct.unpack_from('>ii', packets[0], 20), (350, 10))
        self.assertEqual(mall.items.transfers.bag_slots, 50)
        before = deepcopy(mall.store.state)
        saved = mall.store.path.read_bytes()
        # 原购买请求重传不能重新发货到已空出的原背包格。
        mall.handle_request(0x3a6b, order)
        self.assertEqual(mall.store.state, before)
        self.assertEqual(mall.store.path.read_bytes(), saved)
        reloaded, _ = self.attach(nonce='bag-b')
        self.assertEqual(reloaded.store.state, before)
        self.assertEqual(reloaded.store.path.read_bytes(), saved)
        self.assertEqual(reloaded.items.transfers.bag_slots, 50)

    def test_bound_purchase_remains_bound_after_remove_and_reinstall(self):
        mall, handler = self.attach()
        self.purchase(mall, sku=128)
        source = next(i for i in mall.store.state.items if i.template_id == BAG)
        self.assertEqual(source.flags, 1)
        self.assertEqual(mall.store.state.wallets['bound_points'], 95200)
        self.assertEqual(mall.store.state.wallets['points'], 100000)
        self.action(handler, use(2, source.position))
        remove = use(3, 0, sequence=2)
        self.action(handler, remove)
        self.assertEqual(mall.store.state.bag_slots, 32)
        self.assertEqual(mall.store.state.installed_bags, [])
        returned = next(i for i in mall.store.state.items if i.guid == source.guid)
        self.assertEqual((returned.flags, returned.count, returned.container), (1, 1, 2))
        before = deepcopy(mall.store.state)
        saved = mall.store.path.read_bytes()
        self.action(handler, remove)
        self.assertEqual(mall.store.state, before)
        self.assertEqual(mall.store.path.read_bytes(), saved)
        reloaded, new_handler = self.attach(nonce='bag-b')
        self.action(new_handler, use(2, returned.position, sequence=3))
        self.assertEqual(reloaded.store.state.bag_slots, 50)
        self.assertEqual(reloaded.store.state.installed_bags[0].guid, source.guid)
        self.assertEqual(reloaded.store.state.installed_bags[0].flags, 1)

    def test_repeated_purchase_and_use_install_distinct_bags_once(self):
        mall, handler = self.attach()
        self.purchase(mall, count=2)
        first, second = sorted(mall.store.state.items, key=lambda i: i.position)
        install = use(2, first.position)
        self.action(handler, install)
        self.assertEqual(mall.store.state.bag_slots, 50)
        self.purchase(mall, sku=128, tick=20)
        third = next(i for i in mall.store.state.items if i.position == first.position)
        self.assertNotEqual(third.guid, first.guid)
        before = deepcopy(mall.store.state)
        saved = mall.store.path.read_bytes()
        self.action(handler, install)
        self.assertEqual(mall.store.state, before)
        self.assertEqual(mall.store.path.read_bytes(), saved)
        self.action(handler, use(2, second.position, sequence=2))
        self.assertEqual(mall.store.state.bag_slots, 68)
        # 相同会话的已完成请求从重载后的持久化历史中恢复。
        reloaded, same_handler = self.attach()
        saved = reloaded.store.path.read_bytes()
        self.action(same_handler, install)
        self.assertEqual(reloaded.store.path.read_bytes(), saved)
        reloaded, new_handler = self.attach(nonce='bag-b')
        self.action(new_handler, use(2, third.position, sequence=3))
        self.assertEqual(reloaded.store.state.bag_slots, 86)
        self.assertCountEqual([i.guid for i in reloaded.store.state.installed_bags],
                              [first.guid, second.guid, third.guid])
        self.assertEqual(reloaded.store.state.items, [])
        self.assertEqual(reloaded.store.state.wallets['points'], 90400)
        self.assertEqual(reloaded.store.state.wallets['bound_points'], 95200)

    def test_drag_install_replace_remove_retains_both_bags_and_binding(self):
        mall, handler = self.attach(items=[NormalItem(FOOD, 7, 3, 32)])
        self.purchase(mall, count=2)
        first, second = sorted((i for i in mall.store.state.items if i.template_id == BAG),
                               key=lambda i: i.position)
        self.action(handler, transfer((2, first.position), (3, 4)))
        self.assertEqual((mall.store.state.bag_slots, mall.store.state.installed_bags[0].position),
                         (50, 4))
        self.action(handler, transfer((2, second.position), (3, 4), sequence=2))
        self.assertEqual(mall.store.state.bag_slots, 50)
        self.assertEqual(mall.store.state.installed_bags[0].guid, second.guid)
        returned = next(i for i in mall.store.state.items if i.guid == first.guid)
        self.assertEqual((returned.position, returned.flags), (second.position, 1))
        self.action(handler, transfer((3, 4), (2, 4), sequence=3))
        self.assertEqual(mall.store.state.bag_slots, 32)
        self.assertEqual(next(i.position for i in mall.store.state.items if i.guid == 7), 32)
        self.assertCountEqual([(i.guid, i.flags) for i in mall.store.state.items if i.template_id == BAG],
                              [(first.guid, 1), (second.guid, 1)])
        reloaded, _ = self.attach(nonce='bag-b')
        self.assertEqual(reloaded.store.state, replace(mall.store.state,
                         items=sorted(mall.store.state.items, key=lambda i: i.position)))

    def test_expanded_ordinary_cell_is_usable_and_survives_relogin(self):
        mall, handler = self.attach(items=[NormalItem(NORMAL, 7, 1, 31),
                                          NormalItem(FOOD, 8, 3, 32)])
        self.purchase(mall)
        source = next(i for i in mall.store.state.items if i.template_id == BAG)
        self.action(handler, use(2, source.position))
        result = mall.items.transfers.handle_request(0x3e80, transfer((2, 31), (2, 49), 2))
        self.assertEqual(struct.unpack_from('>i', result[-1], 13)[0], 0)
        mall.persist()
        reloaded, new_handler = self.attach(nonce='bag-b')
        self.assertEqual({i.guid: i.position for i in reloaded.store.state.items}, {7: 49, 8: 50})
        self.action(new_handler, use(3, 0, sequence=3))
        self.assertEqual(reloaded.store.state.bag_slots, 32)
        normal = next(i for i in reloaded.store.state.items if i.guid == 7)
        self.assertLess(normal.position, 32)
        self.assertEqual(next(i.position for i in reloaded.store.state.items if i.guid == 8), 32)
        again, _ = self.attach(nonce='bag-c')
        self.assertEqual(again.store.state, replace(reloaded.store.state,
                         items=sorted(reloaded.store.state.items, key=lambda i: i.position)))

    def test_eleventh_bag_returns_explicit_error_without_consumption_or_capacity_change(self):
        mall, handler = self.attach()
        self.purchase(mall, count=11)
        sources = sorted(mall.store.state.items, key=lambda i: i.position)
        for sequence, source in enumerate(sources[:10], 1):
            self.action(handler, use(2, source.position, sequence))
            self.assertEqual(mall.store.state.bag_slots, 32 + 18 * sequence)
        before = deepcopy(mall.store.state)
        saved = mall.store.path.read_bytes()
        eleventh = use(2, sources[10].position, sequence=11)
        self.action(handler, eleventh, error=-120008)
        self.assertEqual(mall.store.state, before)
        self.assertEqual(mall.store.path.read_bytes(), saved)
        self.assertEqual(len(mall.store.state.bag_expansion_history), 10)
        self.assertEqual(mall.store.state.items, [sources[10]])
        self.action(handler, use(2, sources[0].position))
        self.assertEqual(mall.store.path.read_bytes(), saved)
        reloaded, new_handler = self.attach(nonce='bag-b')
        self.action(new_handler, eleventh, error=-120008)
        self.assertEqual(reloaded.store.state, before)
        self.assertEqual(reloaded.store.path.read_bytes(), saved)
        self.assertIn('10个扩展背包槽已满', self.events[-1][1]['reason'])

    def test_invalid_batch_and_partial_transfer_keep_paid_bag_and_save(self):
        mall, handler = self.attach()
        self.purchase(mall)
        source = mall.store.state.items[0]
        before = deepcopy(mall.store.state)
        saved = mall.store.path.read_bytes()
        for packet in (use(2, source.position, batch=2),
                       transfer((2, source.position), (3, 0), sequence=2, count=2)):
            with self.subTest(action=packet[28]):
                self.action(handler, packet, error=-120008)
                self.assertEqual(mall.store.state, before)
                self.assertEqual(mall.store.path.read_bytes(), saved)
        self.action(handler, use(2, source.position, sequence=3, batch=0))
        self.assertEqual(mall.store.state.bag_slots, 50)


if __name__ == '__main__':
    unittest.main()
