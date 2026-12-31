"""End-to-end binary-wire & state tests for 万金倍返(聚宝盆) and 游侠寻珍(珍品洛阳铲)."""
import os
import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import career_session
import identity_treasure
import native_head_print
import native_jingui
import native_jubaopen
from native_items import NormalItem
from native_mall_catalog import MallCatalog
from native_purchase_store import Offer, PurchaseStore
from gift_catalog import load_catalog


def _req(mid: int, actor: int, body: bytes, seq: int = 0) -> bytes:
    """Build a C->S request frame matching career_session/skill_protocol.request_body."""
    hdr = struct.pack('>IIQQI', 28 + len(body), mid, seq, actor, mid)
    return hdr + body


def _read_tdr_str(buf: bytes, pos: int, max_len: int = 32) -> tuple[str, int]:
    ln, = struct.unpack_from('>I', buf, pos)
    pos += 4
    assert 1 <= ln <= max_len, f'bad tdr str len {ln}'
    raw = buf[pos:pos + ln]
    assert raw[-1] == 0 and b'\x00' not in raw[:-1], f'bad tdr str nul {raw!r}'
    return raw[:-1].decode('utf-8'), pos + ln


def _unpack_jubaopen_info(buf: bytes, pos: int) -> tuple[dict, int]:
    cfg_id, prog, exp, ret_pts, a0, a1, a2, a3, pot_lv, opened, wish_id, free_wish, wish_ret, wish_num = struct.unpack_from(
        '>iQQQ4IiBiiii', buf, pos
    )
    pos += struct.calcsize('>iQQQ4IiBiiii')
    assert 0 <= wish_num <= 3
    wish_counts = list(struct.unpack_from(f'>{wish_num}I', buf, pos))
    pos += 4 * wish_num
    wheel_cnt, = struct.unpack_from('>i', buf, pos)
    pos += 4
    assert 0 <= wheel_cnt <= 15
    wheel_slots = list(struct.unpack_from(f'>{wheel_cnt}i', buf, pos))
    pos += 4 * wheel_cnt
    assert len(set(wheel_slots)) == len(wheel_slots)
    wheel_avail, inv_claimed, lucky, wheel_pool, sp_ret, sp_prog, sp_num = struct.unpack_from('>iBiiiqi', buf, pos)
    pos += struct.calcsize('>iBiiiqi')
    assert 0 <= sp_num <= 6
    sp_nodes = []
    for _ in range(sp_num):
        idx, need, bound, claimed = struct.unpack_from('>iqIB', buf, pos)
        pos += struct.calcsize('>iqIB')
        assert 0 <= idx <= 5
        sp_nodes.append((idx, need, bound, claimed))
    pot_num, = struct.unpack_from('>i', buf, pos)
    pos += 4
    assert 0 <= pot_num <= 5
    for _ in range(pot_num):
        pos += struct.calcsize('>iIIiiiB')
    return {
        'cfg_id': cfg_id, 'progress': prog, 'expected': exp, 'return_points': ret_pts,
        'invest_amounts': [a0, a1, a2, a3], 'pot_level': pot_lv, 'opened': opened,
        'wish_id': wish_id, 'free_wish': free_wish, 'wish_counts': wish_counts,
        'wheel_slots': wheel_slots, 'wheel_avail': wheel_avail,
        'investor_claimed': inv_claimed, 'lucky': lucky, 'wheel_pool': wheel_pool,
        'server_progress': sp_prog, 'sp_nodes': sp_nodes, 'pot_num': pot_num,
    }, pos


def _unpack_jingui_list_item(buf: bytes, pos: int) -> tuple[dict, int]:
    gid, draw_cnt, total, wnum = struct.unpack_from('>iiii', buf, pos)
    pos += 16
    assert 0 <= wnum <= 100
    winners = []
    for _ in range(wnum):
        rid, dtime, iid = struct.unpack_from('>Qii', buf, pos)
        pos += 16
        name, pos = _read_tdr_str(buf, pos, 32)
        winners.append({'actor_rid': rid, 'draw_time': dtime, 'item_id': iid, 'name': name})
    return {'group_id': gid, 'draw_cnt': draw_cnt, 'total': total, 'winners': winners}, pos


def _unpack_jingui_data(buf: bytes, pos: int) -> tuple[dict, int]:
    cfg_id, start_t, end_t, pool_total, pool_draw, super_num = struct.unpack_from('>iiiiii', buf, pos)
    pos += 24
    assert 0 <= super_num <= 2
    supers = []
    for _ in range(super_num):
        item, pos = _unpack_jingui_list_item(buf, pos)
        supers.append(item)
    top_num, = struct.unpack_from('>i', buf, pos)
    pos += 4
    assert 0 <= top_num <= 5
    tops = []
    for _ in range(top_num):
        iid, cnt = struct.unpack_from('>ii', buf, pos)
        pos += 8
        tops.append((iid, cnt))
    ticket_cnt, = struct.unpack_from('>i', buf, pos)
    pos += 4
    return {
        'cfg_id': cfg_id, 'start_time': start_t, 'end_time': end_t,
        'pool_total': pool_total, 'pool_draw': pool_draw,
        'supers': supers, 'tops': tops, 'ticket_cnt': ticket_cnt,
    }, pos


class _FakeMall:
    def __init__(self, store, catalog):
        self.store = store
        self.catalog = catalog
        self.actor = store.actor
        self.events = []
    def emit(self, ev, **kw):
        self.events.append((ev, kw))
    def _restore(self):
        pass
    def snapshot_packets(self):
        return [b'BAG_SYNC']
    def account(self):
        return b'ACC_SYNC'
    def money(self):
        return b'MON_SYNC'


class _FakeCoord:
    def __init__(self, role, mall, role_store_path):
        self.role = role
        self.active = [None, None, mall]
        class _Face:
            path = role_store_path
        class _Roles:
            face = _Face()
        self.roles = _Roles()


class TestJubaopenAndJingui(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.catalog = MallCatalog()
        self.actor = 281475032260999
        self.role = {'actor_id': self.actor, 'name': '测试少侠', 'career': 1, 'level': 140}
        self.store = PurchaseStore(
            self.root / f'role_inventory_{self.actor}.mall.json',
            self.actor,
            self.catalog.policies,
            initial_wallets={'points': 2_000_000, 'bound_points': 100_000, 'score': 0},
            wall_clock=lambda: 1798440000.0,
        )
        self.mall = _FakeMall(self.store, self.catalog)
        self.coord = _FakeCoord(self.role, self.mall, self.root / 'roles.json')

    def tearDown(self):
        self.tmp.cleanup()

    def _find_pkt(self, packets, mid):
        for p in packets:
            if len(p) >= 12 and struct.unpack_from('>I', p, 4)[0] == mid:
                ln, m, sel = struct.unpack_from('>III', p, 0)
                self.assertEqual(ln, len(p))
                self.assertEqual(m, mid)
                self.assertEqual(sel, mid)
                return p[12:]
        self.fail(f'Packet 0x{mid:04x} not found in {len(packets)} packets')

    def test_jubaopen_full_flow_and_wire_codec(self):
        # 1. Query initial state
        pkts = native_jubaopen.handle(native_jubaopen.QUERY_REQ, _req(0x8db9, self.actor, struct.pack('>i', 1)), self.coord)
        body = self._find_pkt(pkts, 0x8dba)
        ret, = struct.unpack_from('>i', body, 0)
        self.assertEqual(ret, 0)
        info, pos = _unpack_jubaopen_info(body, 4)
        self.assertEqual(pos, len(body))
        self.assertEqual(info['progress'], 0)
        self.assertEqual(info['pot_level'], 1)
        self.assertEqual(info['wheel_pool'], 2)
        self.assertEqual(len(info['sp_nodes']), 5)

        # 2. Invest 1,000,000 points -> pot_level 3, 9 wheel spins, investor unlocked!
        pkts = native_jubaopen.handle(
            native_jubaopen.INVEST_REQ,
            _req(0x8dbd, self.actor, struct.pack('>iiQIi', 1, 0, 0, 1_000_000, 0)),
            self.coord,
        )
        body = self._find_pkt(pkts, 0x8dbe)
        ret, = struct.unpack_from('>i', body, 0)
        self.assertEqual(ret, 0)
        info, pos = _unpack_jubaopen_info(body, 4)
        is_inv, = struct.unpack_from('>B', body, pos)
        self.assertEqual(pos + 1, len(body))
        self.assertEqual(is_inv, 1)
        self.assertEqual(info['progress'], 1_000_000)
        self.assertEqual(info['pot_level'], 3)
        self.assertEqual(info['wheel_avail'], 9)
        self.assertEqual(info['expected'], 1_000_000 + 20000 + 10000 + 10000 + 40000 + 40000 + 130000 + 250000 + 250000 + 250000)
        self.assertEqual(self.store.state.wallets['points'], 1_000_000)

        # 3. Insufficient points returns exact client error -68529
        pkts = native_jubaopen.handle(
            native_jubaopen.INVEST_REQ,
            _req(0x8dbd, self.actor, struct.pack('>iiQIi', 1, 0, 1_000_000, 5_000_000, 0)),
            self.coord,
        )
        body = self._find_pkt(pkts, 0x8dbe)
        self.assertEqual(struct.unpack_from('>i', body, 0)[0], native_jubaopen.ERR_SHORT_DIANQUAN)

        # 4. Set wish
        pkts = native_jubaopen.handle(
            native_jubaopen.SET_WISH_REQ,
            _req(0x8dbf, self.actor, struct.pack('>ii', 1, 2)),
            self.coord,
        )
        body = self._find_pkt(pkts, 0x8dc0)
        info, pos = _unpack_jubaopen_info(body, 4)
        self.assertEqual(pos, len(body))
        self.assertEqual(info['wish_id'], 2)
        self.assertEqual(info['free_wish'], 0)
        self.assertEqual(info['wish_counts'], [0, 1, 0])

        # 5. Wheel spin -> slot appended to wheel_slots, item delivered to bag!
        pkts = native_jubaopen.handle(
            native_jubaopen.WHEEL_REQ,
            _req(0x8dc9, self.actor, struct.pack('>ii', 1, 0)),
            self.coord,
            randbelow=lambda n: 0,  # slot 0 = 180932 陨焰之石!
        )
        body = self._find_pkt(pkts, 0x8dca)
        ret, slot = struct.unpack_from('>ii', body, 0)
        self.assertEqual((ret, slot), (0, 0))
        info, pos = _unpack_jubaopen_info(body, 8)
        self.assertEqual(pos, len(body))
        self.assertEqual(info['wheel_slots'], [0])
        self.assertEqual(info['wheel_avail'], 8)
        self.assertTrue(any(it.template_id == 180932 for it in self.store.state.items))

        # 6. Claim investor title item (18050445 天刀投资人)
        pkts = native_jubaopen.handle(
            native_jubaopen.CLAIM_INVESTOR_REQ,
            _req(0x8dcb, self.actor, struct.pack('>i', 1)),
            self.coord,
        )
        body = self._find_pkt(pkts, 0x8dcc)
        ret, = struct.unpack_from('>i', body, 0)
        self.assertEqual(ret, 0)
        info, pos = _unpack_jubaopen_info(body, 4)
        self.assertEqual(pos, len(body))
        self.assertEqual(info['investor_claimed'], 1)
        self.assertTrue(any(it.template_id == 18050445 for it in self.store.state.items))

        # 7. Claim server progress tier 0 (500,000 -> 1118 bound points)
        pkts = native_jubaopen.handle(
            native_jubaopen.CLAIM_SERVER_PROGRESS_REQ,
            _req(0x8dcd, self.actor, struct.pack('>ii', 1, 0)),
            self.coord,
        )
        body = self._find_pkt(pkts, 0x8dce)
        ret, node_idx = struct.unpack_from('>ii', body, 0)
        self.assertEqual((ret, node_idx), (0, 0))
        info, pos = _unpack_jubaopen_info(body, 8)
        self.assertEqual(pos, len(body))
        self.assertEqual(info['sp_nodes'][0][3], 1)
        self.assertEqual(self.store.state.wallets['bound_points'], 100_000 + 1118)

        # 8. Investors & All Investors wire decode (TDR NUL strings!)
        pkts = native_jubaopen.handle(native_jubaopen.INVESTORS_REQ, _req(0x8dc1, self.actor, struct.pack('>i', 1)), self.coord)
        body = self._find_pkt(pkts, 0x8dc2)
        info, pos = _unpack_jubaopen_info(body, 4)
        ev_num, = struct.unpack_from('>i', body, pos)
        pos += 4
        self.assertGreaterEqual(ev_num, 1)
        for _ in range(ev_num):
            _, _ = struct.unpack_from('>iQ', body, pos); pos += 12
            name, pos = _read_tdr_str(body, pos, 32)
            self.assertEqual(name, '测试少侠')
            _, _ = struct.unpack_from('>BI', body, pos); pos += 5
        self.assertEqual(pos, len(body))

        pkts = native_jubaopen.handle(native_jubaopen.ALL_INVESTORS_REQ, _req(0x8dc5, self.actor, struct.pack('>iI', 1, 1)), self.coord)
        body = self._find_pkt(pkts, 0x8dc6)
        ret, cid, total, has_more, cnt = struct.unpack_from('>iiIBi', body, 0)
        pos = struct.calcsize('>iiIBi')
        self.assertEqual((ret, cid, total, has_more, cnt), (0, 1, 1, 0, 1))
        rid, = struct.unpack_from('>Q', body, pos); pos += 8
        name, pos = _read_tdr_str(body, pos, 32)
        self.assertEqual((rid, name), (self.actor, '测试少侠'))
        pos += 16
        fam, pos = _read_tdr_str(body, pos, 32)
        self.assertEqual(fam, '')
        pos += 8
        page, tpages = struct.unpack_from('>II', body, pos); pos += 8
        self.assertEqual((page, tpages, pos), (1, 1, len(body)))

        # 9. Open pot (0x8dc3 -> 0x8dc4)
        pts_before = self.store.state.wallets['points']
        pkts = native_jubaopen.handle(
            native_jubaopen.OPEN_REQ,
            _req(0x8dc3, self.actor, struct.pack('>i', 1)),
            self.coord,
            randbelow=lambda n: 0,  # lucky 2x!
        )
        body = self._find_pkt(pkts, 0x8dc4)
        ret, = struct.unpack_from('>i', body, 0)
        self.assertEqual(ret, 0)
        info, pos = _unpack_jubaopen_info(body, 4)
        won, rew_id, ret_pts = struct.unpack_from('>BiQ', body, pos)
        self.assertEqual(pos + 13, len(body))
        self.assertEqual(won, 1)
        self.assertEqual(ret_pts, 4_000_000)
        self.assertEqual(info['opened'], 1)
        self.assertEqual(self.store.state.wallets['points'], pts_before + 4_000_000)

    def test_jingui_full_flow_and_wire_codec(self):
        # 1. Sync / Query data
        sync_pkt = native_jingui.sync_packet(self.coord.roles.face.path, 1798440000)
        body = self._find_pkt([sync_pkt], 0x8d06)
        self.assertEqual(struct.unpack_from('>i', body, 0)[0], 0)
        data, pos = _unpack_jingui_data(body, 4)
        self.assertEqual(pos, len(body))
        self.assertEqual(data['cfg_id'], 1)
        self.assertEqual(len(data['supers']), 2)
        self.assertEqual([s['group_id'] for s in data['supers']], [101, 103])
        self.assertEqual(len(data['tops']), 5)

        # 2. Draw 10 times in 秦川 (1000) with deterministic randbelow=0 -> hits top rewards!
        pts_before = self.store.state.wallets['points']
        pkts = native_jingui.handle(
            native_jingui.DRAW_REQ,
            _req(0x8d07, self.actor, struct.pack('>ii', 10, 1000)),
            self.coord,
            randbelow=lambda n: 0,
        )
        body = self._find_pkt(pkts, 0x8d08)
        ret, rnum = struct.unpack_from('>ii', body, 0)
        self.assertEqual((ret, rnum), (0, 10))
        rids = list(struct.unpack_from(f'>{rnum}i', body, 8))
        data, pos = _unpack_jingui_data(body, 8 + 4 * rnum)
        self.assertEqual(pos, len(body))
        self.assertEqual(data['pool_draw'], 10)
        self.assertEqual(self.store.state.wallets['points'], pts_before - 5000)
        # First 3 pulls exhaust group 101 (大悲赋典注×15 -> 18050207), next pulls hit group 102 (大悲赋典注×5)
        self.assertTrue(all(r in native_jingui.config()['by_id'] for r in rids))
        self.assertTrue(any(it.template_id == 18050207 for it in self.store.state.items))

        # 3. Record query (0x8d0b -> 0x8d0c)
        pkts = native_jingui.handle(native_jingui.RECORD_REQ, _req(0x8d0b, self.actor, struct.pack('>i', 0)), self.coord)
        body = self._find_pkt(pkts, 0x8d0c)
        ret, sidx, total, lnum = struct.unpack_from('>iiii', body, 0)
        self.assertEqual((ret, sidx, total, lnum), (0, 0, 10, 10))
        self.assertEqual(len(body), 16 + 10 * 12)

        # 4. List query (0x8d0d -> 0x8d0e)
        pkts = native_jingui.handle(native_jingui.LIST_REQ, _req(0x8d0d, self.actor, struct.pack('>ii', 1, 0)), self.coord)
        body = self._find_pkt(pkts, 0x8d0e)
        ret, svr, sidx, total, lnum = struct.unpack_from('>iiiii', body, 0)
        self.assertEqual((ret, svr, sidx, total, lnum), (0, 1, 0, 20, 20))
        pos = 20
        for _ in range(lnum):
            _, pos = _unpack_jingui_list_item(body, pos)
        self.assertEqual(pos, len(body))

        # 5. Broadcast query (0x8d0f -> 0x8d10)
        pkts = native_jingui.handle(native_jingui.BROADCAST_REQ, _req(0x8d0f, self.actor, struct.pack('>i', 0)), self.coord)
        body = self._find_pkt(pkts, 0x8d10)
        ret, min_seq, max_seq, lnum = struct.unpack_from('>iiii', body, 0)
        self.assertEqual(ret, 0)
        self.assertEqual(lnum, 10)
        pos = 16
        for _ in range(lnum):
            seq, svr = struct.unpack_from('>ii', body, pos); pos += 8
            name, pos = _read_tdr_str(body, pos, 32)
            rew_id, iid = struct.unpack_from('>ii', body, pos); pos += 8
            self.assertEqual((svr, name, iid), (1, '测试少侠', 1000))
        self.assertEqual(pos, len(body))

    def test_1228_items_gifts_headprint_and_shovel(self):
        # All 13 new items in MallCatalog policies
        for tid in (2100125, 151401, 18050206, 18050207, 18050422, 18050423, 18050424,
                    18050425, 18050426, 18050427, 18050428, 18050442, 18050445):
            self.assertIn(tid, self.catalog.policies)
        # Gift catalog includes all 10 openable boxes + 18050445 head print
        gcat = load_catalog()
        for tid in ('18050206', '18050207', '18050422', '18050428', '18050442'):
            self.assertIn(tid, gcat['items'])
            self.assertTrue(gcat['items'][tid]['grants'])
        hp_row = gcat['items']['18050445']
        self.assertEqual(hp_row['mode'], 'native_head_print')
        self.assertEqual(hp_row['head_print'], 9381)
        self.assertIn(9381, native_head_print.PERMANENT_STYLES)
        self.assertEqual(native_head_print.STYLE_SLOTS[9381], 1)

        # 珍品洛阳铲 (2100125) allowed in live mode only
        inv = [{'container': 2, 'slot': 0, 'uid': 1001, 'template_id': 2100125, 'count': 3}]
        with mock.patch.dict(os.environ, {'TD_FAST_MOVEMENT': '1'}):
            q = identity_treasure.quote_cost({'bag_slot': 0, 'count': 1}, inv, vitality_current=5000)
            self.assertEqual(q['consumes'][0]['template_id'], 2100125)
        with mock.patch.dict(os.environ, {'TD_FAST_MOVEMENT': '0'}):
            with self.assertRaises(identity_treasure.TreasureRuleError):
                identity_treasure.quote_cost({'bag_slot': 0, 'count': 1}, inv, vitality_current=5000)

    def test_kunlun_jade_and_tianshui_butterfly_live_scan(self):
        import native_treasure_scan
        native_treasure_scan._ACTIVE_TARGETS.clear()
        # Deliver 天水蝶 (2100001) slot 0 and 昆仑玉 (2100002) slot 1
        proposed = self.store.state
        from copy import deepcopy
        proposed = deepcopy(self.store.state)
        for tid in (2100001, 2100002):
            off = Offer(f'test.{tid}', tid, 5, 'bound_points', 0, 1)
            self.store._offer(off)
            self.store._deliver(proposed, off, 1)
        self.store._commit(proposed)

        class _Bag:
            def __init__(self, items):
                self.items = {(i.container, i.position): i for i in items}
        class _Items:
            def __init__(self, store):
                self._store = store
            @property
            def bag(self):
                return _Bag(self._store.state.items)
        self.mall.items = _Items(self.store)
        class _Travel:
            location = {'map_id': 10010, 'x': 120000, 'y': 80000, 'z': 5000}
        class _Move:
            position = (120000, 80000, 5000, 0)
        self.coord.travel = _Travel()
        self.coord.movement = _Move()
        self.coord.instance_id = 0

        def _use_pkt(pos):
            body = struct.pack('>BBHBIHHHi', 3, 2, pos, 0, 0, 1, 0, 0, 1)
            return struct.pack('>IIQQI', 28 + len(body), 0x3e80, 0, self.actor, 0x3e80) + body

        with mock.patch.dict(os.environ, {'TD_FAST_MOVEMENT': '1'}):
            native_treasure_scan._ACTIVE_BUFFS.clear()
            # 天水蝶 -> 0x47E2 (no bogus 0x15F or Kunlun Buff 3125)
            pkts = native_treasure_scan.handle_use_request(self.coord, 0x3e80, _use_pkt(0))
            mids = [struct.unpack_from('>I', p, 4)[0] for p in pkts if len(p) >= 12]
            self.assertIn(0x47e2, mids)
            self.assertNotIn(0x15f, mids)
            self.assertNotIn(0x161, mids)
            # 昆仑玉 1st scan -> 0x15F Skill 2501000 + behavior 10601004 (XunBaoActStart_Attack + body_024_a, bDestroyOnEnd=1)
            #                   + 0x161 Buff 3125 (PC/ACT/kunlunyu audio, 1500ms) + 0x47E3 (circle)
            pkts1 = native_treasure_scan.handle_use_request(self.coord, 0x3e80, _use_pkt(1), randbelow=lambda n: 0)
            mids1 = [struct.unpack_from('>I', p, 4)[0] for p in pkts1 if len(p) >= 12]
            self.assertIn(0x47e3, mids1)
            self.assertNotIn(0x47e7, mids1)
            self.assertIn(0x15f, mids1)
            self.assertIn(0x161, mids1)
            s15f_1 = self._find_pkt(pkts1, 0x15f)
            sid1, aid1, _, _, flow1, rt1, ev_cnt1 = struct.unpack_from('>IQQBHHB', s15f_1, 0)
            self.assertEqual((sid1, aid1, rt1, ev_cnt1), (2501000, self.actor, 0x0101, 2))
            # event 59 = behavior 10601004, event 58 = strike 0
            self.assertEqual(s15f_1[26:33], b'\x3b' + struct.pack('>i', 10601004) + b'\x3a\x00')
            b161 = self._find_pkt(pkts1, 0x161)
            # 0x161: target(Q), count(i), buff(I), source(Q), instance(I), run_forever(B), lifetime_ms(I)
            tgt, cnt, buff_id, src_id, inst1, rf, life_ms = struct.unpack_from('>QiIQIBI', b161, 0)
            self.assertEqual((tgt, cnt, buff_id, src_id, rf, life_ms), (self.actor, 1, 3125, self.actor, 0, 1500))
            # 昆仑玉 2nd scan -> removes prior 3125 (0x162) + re-emits 2501000 (10601004) & 3125 + 0x47E3 + 0x47E7
            pkts2 = native_treasure_scan.handle_use_request(self.coord, 0x3e80, _use_pkt(1), randbelow=lambda n: 0)
            mids2 = [struct.unpack_from('>I', p, 4)[0] for p in pkts2 if len(p) >= 12]
            self.assertIn(0x162, mids2)
            self.assertIn(0x161, mids2)
            self.assertIn(0x47e3, mids2)
            self.assertIn(0x47e7, mids2)
            s15f_list = [p[12:] for p in pkts2 if len(p) >= 12 and struct.unpack_from('>I', p, 4)[0] == 0x15f]
            self.assertEqual(len(s15f_list), 1)
            sid2, _, _, _, flow2, rt2, ev_cnt2 = struct.unpack_from('>IQQBHHB', s15f_list[0], 0)
            self.assertEqual((sid2, rt2, ev_cnt2), (2501000, 0x0101, 2))
            self.assertNotEqual(flow2, flow1)
            self.assertEqual(s15f_list[0][26:33], b'\x3b' + struct.pack('>i', 10601004) + b'\x3a\x00')
            b162 = self._find_pkt(pkts2, 0x162)
            self.assertEqual(struct.unpack_from('>QiII', b162, 0), (self.actor, 1, inst1, 3125))
            # Cleanup after expiry emits paired XunBaoActFinish_Attack (10601006, routine=0x0101) + 0x162 once
            exp_t = native_treasure_scan._ACTIVE_BUFFS[self.actor][0]
            self.assertEqual(native_treasure_scan.poll_buffs(self.actor, now_mono=exp_t - 0.1), [])
            rem = native_treasure_scan.poll_buffs(self.actor, now_mono=exp_t + 0.1)
            self.assertEqual([struct.unpack_from('>I', p, 4)[0] for p in rem], [0x15f, 0x162])
            fin_sid, fin_aid, _, _, fin_flow, fin_rt, fin_ev = struct.unpack_from('>IQQBHHB', rem[0][12:], 0)
            self.assertEqual((fin_sid, fin_aid, fin_rt, fin_ev), (2501000, self.actor, 0x0101, 2))
            self.assertNotEqual(fin_flow, flow2)
            self.assertEqual(rem[0][12:][26:33], b'\x3b' + struct.pack('>i', 10601006) + b'\x3a\x00')
            self.assertEqual(native_treasure_scan.poll_buffs(self.actor, now_mono=exp_t + 1.0), [])
            # Dig committed -> 0x47E6 vanish + 0x47E5 dig_result
            clear_pkts = native_treasure_scan.on_dig_committed(self.actor, 10010, 0)
            self.assertEqual([struct.unpack_from('>I', p, 4)[0] for p in clear_pkts], [0x47e6, 0x47e5])
        with mock.patch.dict(os.environ, {'TD_FAST_MOVEMENT': '0'}):
            self.assertIsNone(native_treasure_scan.handle_use_request(self.coord, 0x3e80, _use_pkt(1)))

    def test_test_idc_info_hud_gate_and_shovel_dig_animation(self):
        import native_identity_treasure
        # 1. 0x5238 -> 0x5239 unlocks [ChampionshipNet+0x320]=1 so 聚宝盆/双旦下篇 HUD icon renders
        req_idc = _req(0x5238, self.actor, struct.pack('>i', 0))
        with mock.patch.dict(os.environ, {'TD_FAST_MOVEMENT': '1'}):
            pkts = native_jubaopen.handle(native_jubaopen.TEST_IDC_INFO_REQ, req_idc, self.coord)
        body = self._find_pkt(pkts, 0x5239)
        self.assertEqual(len(body), 32)
        self.assertEqual(struct.unpack('>8i', body), (0, 0, 0, 0, 0, 0, 0, 0))
        with mock.patch.dict(os.environ, {'TD_FAST_MOVEMENT': '0'}):
            self.assertEqual(native_jubaopen.handle(native_jubaopen.TEST_IDC_INFO_REQ, req_idc, self.coord), [])

        # 2. Luoyang shovel (2100123->900403) & Zhenpin shovel (2100125->900410):
        #    emit CHANT 0x0003 + event2 now, and spawn chest ONLY after dig bar finishes (0x0400 FINISH)!
        now_box = [100.0]
        spawned_calls = []
        class _FakeChests:
            def spawn(self, scene, map_id, layer, pos, *, loot_rows):
                spawned_calls.append((scene, map_id, layer, pos, loot_rows))
                return [b'CHEST_SPAWN']
        t = object.__new__(native_identity_treasure.Treasure)
        t.mono = lambda: now_box[0]
        t._dig_visual = None
        t._dig_flow = 0
        t.chests = _FakeChests()

        open_normal = t._start_dig_visual(2100123, self.actor)
        b_norm = self._find_pkt(open_normal, 0x15f)
        self.assertEqual(struct.unpack_from('>IQ', b_norm, 0), (900403, self.actor))
        flow1, routine1, ev_cnt1 = struct.unpack_from('>HHB', b_norm, 21)
        self.assertEqual((flow1, routine1, ev_cnt1), (1, 0x0003, 1))
        self.assertEqual(struct.unpack_from('>Bi', b_norm, 26), (2, native_identity_treasure._DIG_ANIM_MS))

        # Starting a new zhenpin dig closes previous flow1 (0x0400) and opens 900410 flow2; chest NOT spawned yet!
        pending = ('scene-hz', 10010, 0, [1000, 2000, 300], [{'slots': []}])
        open_zp = t._start_dig_visual(2100125, self.actor, pending_chest=pending)
        self.assertEqual(len(open_zp), 2)
        self.assertEqual(struct.unpack_from('>I', open_zp[0], 12)[0], 900403)
        self.assertEqual(struct.unpack_from('>HH', open_zp[0], 33), (1, 0x0400))
        self.assertEqual(struct.unpack_from('>I', open_zp[1], 12)[0], 900410)
        self.assertEqual(struct.unpack_from('>HH', open_zp[1], 33), (2, 0x0003))
        self.assertEqual(spawned_calls, [])

        # Before deadline -> no close, no chest; at deadline -> emits 0x0400 FINISH + chest spawn!
        self.assertEqual(t._finish_dig_visual(), [])
        self.assertEqual(spawned_calls, [])
        now_box[0] += 3.0
        fin = t._finish_dig_visual()
        self.assertEqual(len(fin), 2)
        self.assertEqual(struct.unpack_from('>I', fin[0], 12)[0], 900410)
        self.assertEqual(struct.unpack_from('>HH', fin[0], 33), (2, 0x0400))
        self.assertEqual(fin[1], b'CHEST_SPAWN')
        self.assertEqual(len(spawned_calls), 1)
        self.assertEqual(t._finish_dig_visual(), [])

    def test_zhenpin_shovel_direct_chest_rewards_no_npc(self):
        import entity_protocol
        import native_identity_treasure
        import native_zhenpin_chests
        from identity_treasure_catalog import catalog
        bonus_tids = {180932, 581001, 180909, 180908, 151103, 151303, 151302, 151301}
        t = object.__new__(native_identity_treasure.Treasure)
        row = catalog().reward(10010, 140, 1, team_count=1)
        ctx = {'actor': self.actor, 'row': row}
        seen_bonus_tids = set()
        sample_loot = None
        with mock.patch.dict(os.environ, {'TD_FAST_MOVEMENT': '1'}):
            for i in range(60):
                state = {
                    'cursor': i,
                    'tickets': {str(i): {'main_ticket': (i * 19793 + 17) % 100_000_000, 'material_ticket': i % 3}},
                }
                cmd = {'bag_slot': 0, 'count': 1}
                out1 = t._outcomes(state, cmd, ctx, shovel_tid=2100125)
                out2 = t._outcomes(state, cmd, ctx, shovel_tid=2100125)
                self.assertEqual(out1, out2)
                self.assertEqual(out1['encounters'], [])
                self.assertEqual(out1['grants'], [])
                self.assertEqual(len(out1['chest_loot']), 1)
                slots = out1['chest_loot'][0]['slots']
                # 7 silver slots of 500 gold (5_000_000) + 15 stacks of 10x 151203 + 1..3 random bonus slots
                silver_slots = [s for s in slots if s['item_type'] == 3]
                zhenpai_slots = [s for s in slots if s['item_type'] == 1 and s['template_id'] == 151203]
                bonus_slots = [s for s in slots if s['item_type'] == 1 and s['template_id'] != 151203]
                self.assertEqual(len(silver_slots), 7)
                self.assertTrue(all(s['template_id'] == 0 and s['amount'] == 5_000_000 and s['flags'] == 0 for s in silver_slots))
                self.assertEqual(len(zhenpai_slots), 15)
                self.assertTrue(all(s['amount'] == 10 and s['flags'] == 1 for s in zhenpai_slots))
                self.assertTrue(1 <= len(bonus_slots) <= 3)
                for g in bonus_slots:
                    self.assertIn(g['template_id'], bonus_tids)
                    self.assertEqual(g['flags'], 1)
                    self.assertGreaterEqual(g['amount'], 1)
                    seen_bonus_tids.add(g['template_id'])
                if len(bonus_slots) >= 2 and sample_loot is None:
                    sample_loot = out1['chest_loot'][0]
        self.assertGreaterEqual(len(seen_bonus_tids), 5)
        self.assertIsNotNone(sample_loot)

        # End-to-end 3D ground chest lifecycle: spawn (0x821) -> F activate (0xbce -> 0xbd7 + 0x3b61)
        # -> pick single silver slot 0 (0x3b63 -> 0x3b64, +500金) -> pick single item slot 7 (+10x 151203)
        # -> pick all remaining (0x3b81 -> 0x3b82 + 0x3b65 + 0x82b, total +3500金 and 150x 151203 + bonus)
        class _Host:
            mall = self.mall
            clock = staticmethod(lambda: 1798440000.0)
            emit = staticmethod(lambda *a, **k: None)
        class _Npcs:
            scene = 'scene-hz'
        class _Travel:
            location = {'map_id': 10010}
        class _C:
            npcs = _Npcs()
            travel = _Travel()
        t.h = _Host()
        t.c = _C()
        t.terrain = None
        chests = native_zhenpin_chests.ZhenpinGroundChests(t)
        spawn_pkts = chests.spawn('scene-hz', 10010, 0, [229900, 209400, 5100], loot_rows=[sample_loot])
        spawn_mids = [struct.unpack_from('>I', p, 4)[0] for p in spawn_pkts if len(p) >= 12]
        self.assertIn(entity_protocol.ENTER, spawn_mids)
        find_id, entry = next(iter(chests.chests.items()))
        chest_rid = entry['chest'].actor
        silver_before = self.store.state.wallets.get('silver', 0)

        # Activate chest with F key (0xbce)
        act_body = struct.pack('>iQQ', 1, chest_rid, self.actor)
        open_pkts = chests.handle(entity_protocol.ACTIVATE_REQ, _req(entity_protocol.ACTIVATE_REQ, self.actor, act_body))
        open_mids = [struct.unpack_from('>I', p, 4)[0] for p in open_pkts if len(p) >= 12]
        self.assertEqual(open_mids, [entity_protocol.ACTIVATE_NOTIFY, native_zhenpin_chests.OPEN])
        open_body = self._find_pkt(open_pkts, native_zhenpin_chests.OPEN)
        _, _, _, row_cnt = struct.unpack_from('>iiQi', open_body, 0)
        self.assertEqual(row_cnt, len(sample_loot['slots']))
        # Verify exact union stride: stMoney_drop (type=3) is 16 bytes (no bBound), stItem_drop (type=1) is 17 bytes
        pos = 20
        for idx, expected_row in enumerate(sample_loot['slots']):
            slot_i, itype = struct.unpack_from('>ii', open_body, pos)
            pos += 8
            self.assertEqual((slot_i, itype), (idx, expected_row['item_type']))
            if itype == 3:
                mtype, amt = struct.unpack_from('>ii', open_body, pos)
                pos += 8
                self.assertEqual((mtype, amt), (0, 5_000_000))
            else:
                tid, amt, bnd = struct.unpack_from('>iiB', open_body, pos)
                pos += 9
                self.assertEqual((tid, amt, bnd), (expected_row['template_id'], expected_row['amount'], expected_row['flags']))
        self.assertEqual(pos, len(open_body))

        # Pick slot 0 (500 gold silver row, item_type=3 -> stMoney_drop 17 bytes body)
        pick0_pkts = chests.handle(native_zhenpin_chests.PICK_REQ, _req(native_zhenpin_chests.PICK_REQ, self.actor, struct.pack('>ii', find_id, 0)))
        pick0_body = self._find_pkt(pick0_pkts, native_zhenpin_chests.PICK_RSP)
        self.assertEqual(len(pick0_body), 17)
        pick0_mids = [struct.unpack_from('>I', p, 4)[0] for p in pick0_pkts if len(p) >= 12]
        self.assertIn(native_zhenpin_chests.PICK_RSP, pick0_mids)
        self.assertNotIn(entity_protocol.LEAVE, pick0_mids)
        self.assertEqual(self.store.state.wallets['silver'], silver_before + 5_000_000)

        # Pick slot 7 (10x 镇派·衍心卷残页, item_type=1 -> stItem_drop 18 bytes body)
        pick7_pkts = chests.handle(native_zhenpin_chests.PICK_REQ, _req(native_zhenpin_chests.PICK_REQ, self.actor, struct.pack('>ii', find_id, 7)))
        pick7_body = self._find_pkt(pick7_pkts, native_zhenpin_chests.PICK_RSP)
        self.assertEqual(len(pick7_body), 18)
        self.assertEqual(sum(it.count for it in self.store.state.items if it.template_id == 151203), 10)

        # Pick all remaining via 0x3b83 (DROP_MSGID_REQ_PICK_BATCH_REQ, the actual button in DX12 client!)
        remaining_slots = sorted(chests.chests[find_id]['slots'].keys())
        batch_body = struct.pack('>i', len(remaining_slots)) + b''.join(
            struct.pack('>ii', find_id, sl) for sl in remaining_slots
        ) + b'\x00\x00'
        pick_batch_pkts = chests.handle(
            native_zhenpin_chests.PICK_BATCH_REQ,
            _req(native_zhenpin_chests.PICK_BATCH_REQ, self.actor, batch_body),
        )
        pick_batch_mids = [struct.unpack_from('>I', p, 4)[0] for p in pick_batch_pkts if len(p) >= 12]
        self.assertEqual(pick_batch_mids.count(native_zhenpin_chests.PICK_RSP), len(remaining_slots))
        self.assertIn(native_zhenpin_chests.CLOSE_RSP, pick_batch_mids)
        self.assertIn(entity_protocol.LEAVE, pick_batch_mids)
        self.assertEqual(chests.chests, {})
        self.assertEqual(self.store.state.wallets['silver'], silver_before + 35_000_000)
        self.assertEqual(sum(it.count for it in self.store.state.items if it.template_id == 151203), 150)
        for g in sample_loot['slots']:
            if g['item_type'] == 1:
                self.assertTrue(any(it.template_id == g['template_id'] for it in self.store.state.items))

    def test_motion_bridge_owner_switch_in_live_mode(self):
        import native_career_motion_bridge as bridge
        import native_career_motion_owner as motion
        shared_c = object()
        class _Owner:
            def __init__(self, c):
                self.c = c
        class _E:
            pass
        e = _E()
        o1 = _Owner(shared_c)
        o2 = _Owner(shared_c)
        with mock.patch.dict(os.environ, {'TD_FAST_MOVEMENT': '1'}):
            b1 = bridge._get(o1, e)
            self.assertIs(b1.owner, o1)
            b2 = bridge._get(o2, e)
            self.assertIs(b2.owner, o2)
        with mock.patch.dict(os.environ, {'TD_FAST_MOVEMENT': '0'}):
            with self.assertRaises(motion.MotionRejected):
                bridge._get(o1, e)

    def test_ranking_head_prints_and_overhead_da3_sync(self):
        import native_ranking_effigy
        # 0x38b6 rank info packet for boards 63/158/159 unlocks all 5 ranking head prints (3001..3005)
        info_pkt = native_ranking_effigy.build_info_response([(b, 1) for b in native_head_print.RANK_BOARDS])
        self.assertEqual(struct.unpack_from('>I', info_pkt, 4)[0], 0x38b6)
        ret, cnt = struct.unpack_from('>ii', info_pkt, 12)
        self.assertEqual((ret, cnt), (0, 3))

        # Equipping 3001 (馥郁·无双, slot 2) in live mode succeeds, persists, and emits 0xDA3 selector 50
        req_pkt = _req(0x7081, self.actor, struct.pack('>ii', 2, 3001))
        with mock.patch.dict(os.environ, {'TD_FAST_MOVEMENT': '1'}):
            pkts = native_head_print.set_display(self.store, req_pkt)
        mids = [struct.unpack_from('>I', p, 4)[0] for p in pkts]
        self.assertEqual(mids, [0x7082, 0xda3])
        self.assertEqual(struct.unpack_from('>iiiii', pkts[0], 12), (0, 3, 0, 0, 3001))
        # 0xDA3: actor(8) + count(1) + hi(0) + selector(50) + stHead_print_show_info(>iiii)
        self.assertEqual(struct.unpack_from('>QBBBiiii', pkts[1], 12), (self.actor, 1, 0, 50, 3, 0, 0, 3001))
        self.assertEqual(self.store.state.head_print['shown'], [0, 0, 3001])
        self.assertIn(3001, self.store.state.head_print['owned'])

        # Non-live mode keeps strict original behavior (only 0x7082, no extra 0xDA3)
        req_clear = _req(0x7081, self.actor, struct.pack('>ii', 2, 0))
        with mock.patch.dict(os.environ, {'TD_FAST_MOVEMENT': '0'}):
            pkts_off = native_head_print.set_display(self.store, req_clear)
        self.assertEqual([struct.unpack_from('>I', p, 4)[0] for p in pkts_off], [0x7082])

    def test_xinfa2_slot_comprehension_0x4580_0x4583(self):
        from copy import deepcopy
        import cultivation_adapters
        import xinfa_attributes
        import xinfa_slot_growth
        from native_cultivation import Cultivation

        # Deliver 500x 151401 (衍心注解) to bag
        proposed = deepcopy(self.store.state)
        off = Offer('test.151401', 151401, 500, 'bound_points', 0, 1)
        self.store._offer(off)
        self.store._deliver(proposed, off, 1)
        self.store._commit(proposed)

        cult = Cultivation(
            self.mall,
            self.role,
            'test-nonce-slot',
            lambda *a, **k: None,
            adapters=cultivation_adapters.adapters(self.role),
            clock=lambda: 1798508700.0,
        )

        # 1. 0x4582 INFO_REQ -> 0x4583 INFO_RSP (exact 64-byte payload: 5x >iIi + >i)
        pkts_info = cult.handle_request(0x4582, _req(0x4582, self.actor, struct.pack('>i', 0)))
        b_info = self._find_pkt(pkts_info, 0x4583)
        self.assertEqual(len(b_info), 64)
        slots = [struct.unpack_from('>iIi', b_info, i * 12) for i in range(5)]
        page_id, = struct.unpack_from('>i', b_info, 60)
        self.assertEqual(page_id, 0)
        # Slot 1 (二号心法位, 70%): growth=0, prob=500 (5.0%)
        self.assertEqual(slots[1][:2], (0, 500))
        # Slot 4 (五号心法位, 10%): growth=0, prob=2500 (25.0%)
        self.assertEqual(slots[4][:2], (0, 2500))

        # 2. 0x4580 UPGRADE_REQ mode=1 (直接参悟) on slot 1 (二号心法位): consumes 225x 151401, growth 0->1
        pkts_up = cult.handle_request(0x4580, _req(0x4580, self.actor, struct.pack('>iii', 1, 1, 0)))
        b_up = self._find_pkt(pkts_up, 0x4581)
        self.assertEqual(len(b_up), 81)
        ret, sl, mode, ok = struct.unpack_from('>iiiB', b_up, 0)
        crit, = struct.unpack_from('>i', b_up, 77)
        self.assertEqual((ret, sl, mode, ok, crit), (0, 1, 1, 1, 1))
        up_slots = [struct.unpack_from('>iIi', b_up, 13 + i * 12) for i in range(5)]
        self.assertEqual(up_slots[1][:2], (1, 500))
        self.assertEqual(sum(it.count for it in self.store.state.items if it.template_id == 151401), 275)
        self.assertEqual(self.store.state.cultivation['xinfa']['slot_growth'], [0, 1, 0, 0, 0])

        # Verify slot_weights reflects the +1% efficiency boost (0.7 -> 0.71)
        weights = xinfa_attributes.slot_weights(
            self.store.state.cultivation['jingmai'],
            self.store.state.cultivation['xinfa'],
        )
        self.assertEqual(weights[1], '0.71')

        # 3. Progressive mode=0 failure increases pity probability (500 -> 1000) and consumes 18x 151401
        with mock.patch.object(xinfa_slot_growth.secrets, 'randbelow', return_value=9999):
            pkts_fail = cult.handle_request(0x4580, _req(0x4580, self.actor, struct.pack('>iii', 1, 0, 1), seq=101))
        b_fail = self._find_pkt(pkts_fail, 0x4581)
        ret, sl, mode, ok = struct.unpack_from('>iiiB', b_fail, 0)
        self.assertEqual((ret, sl, mode, ok), (0, 1, 0, 0))
        fail_slots = [struct.unpack_from('>iIi', b_fail, 13 + i * 12) for i in range(5)]
        self.assertEqual(fail_slots[1][:2], (1, 1000))
        self.assertEqual(sum(it.count for it in self.store.state.items if it.template_id == 151401), 257)

        # 4. Progressive mode=0 success advances growth 1->2, resets pity to 500, consumes 18x 151401
        with mock.patch.object(xinfa_slot_growth.secrets, 'randbelow', return_value=0):
            pkts_ok = cult.handle_request(0x4580, _req(0x4580, self.actor, struct.pack('>iii', 1, 0, 1), seq=102))
        b_ok = self._find_pkt(pkts_ok, 0x4581)
        self.assertEqual(struct.unpack_from('>iiiB', b_ok, 0), (0, 1, 0, 1))
        ok_slots = [struct.unpack_from('>iIi', b_ok, 13 + i * 12) for i in range(5)]
        self.assertEqual(ok_slots[1][:2], (2, 500))
        self.assertEqual(sum(it.count for it in self.store.state.items if it.template_id == 151401), 239)

        # 5. Rapid click sending stale expected_growth=1 while server is already at growth=2 succeeds smoothly (2->3)
        pkts_rapid = cult.handle_request(0x4580, _req(0x4580, self.actor, struct.pack('>iii', 1, 1, 1), seq=103))
        b_rapid = self._find_pkt(pkts_rapid, 0x4581)
        self.assertEqual(struct.unpack_from('>iiiB', b_rapid, 0), (0, 1, 1, 1))
        rapid_slots = [struct.unpack_from('>iIi', b_rapid, 13 + i * 12) for i in range(5)]
        self.assertEqual(rapid_slots[1][:2], (3, 500))
        self.assertEqual(sum(it.count for it in self.store.state.items if it.template_id == 151401), 14)

        # 6. Genuine failure (insufficient 151401: 14 < 225) returns error=-120008 WITH real growth=3 (never wiped to 0)
        pkts_nomat = cult.handle_request(0x4580, _req(0x4580, self.actor, struct.pack('>iii', 1, 1, 3), seq=104))
        b_nomat = self._find_pkt(pkts_nomat, 0x4581)
        self.assertEqual(struct.unpack_from('>iiiB', b_nomat, 0), (-120008, 1, 1, 0))
        nomat_slots = [struct.unpack_from('>iIi', b_nomat, 13 + i * 12) for i in range(5)]
        self.assertEqual(nomat_slots[1][:2], (3, 500))

        # 7. Out-of-range future expected_growth=99 rejects AND still preserves real growth=3 in 0x4581
        pkts_bad = cult.handle_request(0x4580, _req(0x4580, self.actor, struct.pack('>iii', 1, 1, 99), seq=105))
        b_bad = self._find_pkt(pkts_bad, 0x4581)
        self.assertEqual(struct.unpack_from('>iiiB', b_bad, 0), (-120008, 1, 1, 0))
        bad_slots = [struct.unpack_from('>iIi', b_bad, 13 + i * 12) for i in range(5)]
        self.assertEqual(bad_slots[1][:2], (3, 500))

    def test_10_lingshi_continue_refine_while_pending(self):
        import copy
        import native_lingshi_gold as lg
        from native_lingshi_catalog import enum_quality, tables

        gold_t = next(t for t in tables()['LingshiTable'] if enum_quality(t['eQualityType']) == 4)
        tid = int(gold_t['iItemId'])
        ext0 = lg._ext(tid)
        role_base = {
            'actor_id': self.actor, 'level': 130, 'bag_slots': 60, 'lingshi_seed': b'lingshi-cont-1',
            'lingshi_power_for_item': lambda t, e: 2800 + e['refine'],
            'equipped': [],
            'inventory': [
                {'guid': 10, 'template_id': tid, 'container': 2, 'position': 0, 'flags': 1, 'lingshi': copy.deepcopy(ext0)},
                {'guid': 11, 'template_id': tid, 'container': 2, 'position': 1, 'flags': 1, 'lingshi': copy.deepcopy(ext0)},
            ],
        }
        prog = {}
        q_id1 = lg.quote(role_base, prog, {'action': 'identify', 'guid': 10}, 1)
        role_base['inventory'][0]['lingshi'] = q_id1['equipment_updates'][0]['lingshi']
        prog = q_id1['progress']
        q_id2 = lg.quote(role_base, prog, {'action': 'identify', 'guid': 11}, 2)
        role_base['inventory'][1]['lingshi'] = q_id2['equipment_updates'][0]['lingshi']
        prog = q_id2['progress']

        item10 = role_base['inventory'].pop(0)
        item10['container'] = 52
        item10['position'] = 5
        role_base['equipped'].append(item10)

        # First 5x refine_start enters pending_refine
        q1 = lg.quote(role_base, prog, {'action': 'refine_start', 'container': 52, 'slot': 5, 'multi': True}, 3)
        role1 = copy.deepcopy(role_base)
        role1['equipped'][0]['lingshi'] = q1['equipment_updates'][0]['lingshi']
        prog1 = q1['progress']
        self.assertEqual(role1['equipped'][0]['lingshi']['refining'], 1)
        self.assertEqual(prog1['pending_refine']['guid'], 10)

        # Clicking 继续淬灵 on the SAME pending item overwrites preview cleanly
        q2 = lg.quote(role1, prog1, {'action': 'refine_start', 'container': 52, 'slot': 5, 'multi': True}, 4)
        prog2 = q2['progress']
        self.assertEqual(prog2['pending_refine']['guid'], 10)
        self.assertEqual(prog2['gold_serial'], prog1['gold_serial'] + 1)
        self.assertEqual(q2['materials'], q1['materials'])
        second_refine = prog2['pending_refine']['new']['refine']

        # Refining a DIFFERENT item while guid=10 is pending is still blocked
        with self.assertRaises(ValueError):
            lg.quote(role1, prog2, {'action': 'refine_start', 'container': 2, 'slot': 1, 'multi': False}, 5)

        # Confirming keeps the second preview and clears refining=0
        q3 = lg.quote(role1, prog2, {'action': 'refine_confirm', 'container': 52, 'slot': 5, 'use_new': True}, 6)
        self.assertNotIn('pending_refine', q3['progress'])
        self.assertEqual(q3['equipment_updates'][0]['lingshi']['refining'], 0)
        self.assertEqual(q3['equipment_updates'][0]['lingshi']['refine'], second_refine)


if __name__ == '__main__':
    unittest.main()
