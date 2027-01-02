"""Original Wenxin 1B35 insight extraction and its 1B36 result.

Layout evidence (saved DX12 image):
- 1B35 stWuxing_extract_req: one reserved byte; the original 長按 button at
  35F900E always sends 0 (39F74B0 names b_reserve, 3CBD4EF reads one byte).
- 1B36 stWuxing_extract_rsp: iRet, llWuxing_val(gained), llCur_wuxing_val,
  iLast_refresh_time; 39724C0 decodes 4+8+8+4 and 3CBC520 names the fields.
- 3621B50 resolves the client's own extractable insight from the 1B32 prefix
  llWuxing_cap_val/iWuxing_cap_update_time with WenxinCommTable
  wuxing_inc_val/wuxing_inc_time/wuxing_acc_max_val.
"""
import copy
from pathlib import Path
import struct
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import fusion_protocol as wire
from native_cultivation import Cultivation
from native_fusion import adapter as fusion_adapter
from native_item_effects import ItemEffects
from native_items import Inventory
from native_mall import Mall
from native_mall_catalog import MallCatalog
from static.mall.emulate_empty_actor import CPU,OUTPUT

ACTOR=0x10000034fa034
NOW=1797693332


def frame(mid,body,sequence=1,actor=ACTOR):
    return struct.pack('>IIQQI',28+len(body),mid,sequence,actor,mid)+body


def op(packet):
    return int.from_bytes(packet[4:8],'big')


def response(packets,mid):
    return next(packet for packet in packets if op(packet)==mid)


class WenxinExtractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog=MallCatalog()

    def fixture(self,level=165):
        folder=tempfile.TemporaryDirectory();self.addCleanup(folder.cleanup)
        path=Path(folder.name)/'local.json'
        self.now=NOW
        role=dict(actor_id=ACTOR,career=5,level=level)
        effect=ItemEffects(ACTOR,powers={0:(100,280),1:(100,500)},clock=lambda:0)
        item_server=SimpleNamespace(actor=ACTOR,save_path=path,bag=Inventory((),(),effect),
                                    transfers=SimpleNamespace(stack_limits={}))
        emit=lambda *a,**k:None
        mall=Mall(item_server,'wenxin-extract',emit,catalog=self.catalog)
        adapter=fusion_adapter(role,profile_provider=lambda:dict(id=5,level=level),clock=lambda:self.now)
        return mall,Cultivation(mall,role,'wenxin-extract',emit,adapters={'fusion':adapter},
                                clock=lambda:self.now)

    def extract(self,system,sequence,reserve=0):
        return system.handle_request(0x1b35,frame(0x1b35,bytes([reserve]),sequence))

    def seed(self,mall,xiuwei,training):
        draft=copy.deepcopy(mall.store.state)
        draft.wallets['xiuwei']=xiuwei
        draft.cultivation['fusion']=dict(version=1,selected_serial=0,backup=[],training=training)
        mall.store._commit(draft);mall._restore()

    def test_original_extract_request_and_result_layout(self):
        raw=frame(0x1b35,b'\x00')
        self.assertEqual((len(raw),op(raw)),(29,0x1b35))
        self.assertIn(0x1b35,wire.REQUESTS)
        self.assertEqual(wire.decode_request(0x1b35,raw,ACTOR),dict(action='extract',reserve=0))
        for body in (b'',b'\x00\x00'):
            with self.assertRaises(ValueError):
                wire.decode_request(0x1b35,frame(0x1b35,body),ACTOR)
        with self.assertRaises(ValueError):
            wire.decode_request(0x1b35,frame(0x1b35,b'\x00',actor=ACTOR+1),ACTOR)
        packet=wire.extract_result(0,2000,7000,NOW)
        self.assertEqual((op(packet),len(packet)),(0x1b36,12+24))
        cpu=CPU(packet[8:]);cpu.reg['r8']=3
        self.assertEqual(cpu.run(0x3cbddd0),(0,len(packet)-8))
        self.assertEqual(tuple(cpu.read(OUTPUT+offset,size) for offset,size in ((4,4),(8,8),(0x10,8),(0x18,4))),
                         (0,2000,7000,NOW))
        for bad in (dict(error=2**31),dict(gained=-1),dict(balance=2**63),dict(refresh_time=2**31)):
            with self.assertRaises(ValueError):
                wire.extract_result(**bad)

    def test_snapshot_prefix_carries_extract_refresh_time(self):
        packet=wire.snapshot(0,wuxing=500,extract_refresh=NOW)
        self.assertEqual(op(packet),0x1b32)
        cpu=CPU(packet[8:]);cpu.reg['r8']=3
        self.assertEqual(cpu.run(0x3cbddd0),(0,len(packet)-8))
        self.assertEqual(tuple(cpu.read(OUTPUT+offset,size) for offset,size in ((4,8),(0xc,8),(0x14,4),(0x18,1))),
                         (500,0,NOW,0))

    def test_extract_moves_accrued_insight_and_charges_xiuwei(self):
        mall,system=self.fixture()
        store=mall.store
        self.seed(mall,3_000_000,dict(wuxing=500,nodes={}))
        before=store.state.wallets['xiuwei']
        packets=self.extract(system,1)
        result=response(packets,0x1b36)
        self.assertEqual(struct.unpack_from('>iqqi',result,12),(0,2000,2500,NOW))
        self.assertEqual(store.state.wallets['xiuwei'],before-2000*1000)
        self.assertEqual(store.state.cultivation['fusion']['training'],
                         dict(wuxing=2500,nodes={},pool_at=NOW,extracted=True))
        snapshot=response(packets,0x1b32)
        self.assertLess(packets.index(snapshot),packets.index(result))
        cpu=CPU(snapshot[8:]);cpu.reg['r8']=3
        self.assertEqual(cpu.run(0x3cbddd0),(0,len(snapshot)-8))
        self.assertEqual(tuple(cpu.read(OUTPUT+offset,size) for offset,size in ((4,8),(0xc,8),(0x14,4),(0x18,1))),
                         (2500,0,NOW,1))
        self.assertIn(struct.pack('>IIIQ',20,0xd39,0xd39,before-2_000_000),packets)
        # A second long press with an empty pool must keep the client's current
        # balance and refresh time instead of clearing them to zero.
        refused=response(self.extract(system,2),0x1b36)
        self.assertEqual(struct.unpack_from('>iqqi',refused,12),(-7822719,0,2500,NOW))

    def test_extracted_pool_must_reaccrue_and_needs_xiuwei(self):
        mall,system=self.fixture()
        store=mall.store
        self.seed(mall,10_000,dict(wuxing=0,nodes={},pool_at=NOW))
        empty=response(self.extract(system,1),0x1b36)
        self.assertEqual(struct.unpack_from('>iqqi',empty,12),(-7822719,0,0,NOW))
        self.assertEqual(store.state.cultivation['fusion']['training'],
                         dict(wuxing=0,nodes={},pool_at=NOW))
        stored=store.path.read_bytes()
        self.seed(mall,1_000,dict(wuxing=0,nodes={},pool_at=NOW-900))
        short=response(self.extract(system,2),0x1b36)
        self.assertEqual(struct.unpack_from('>iqqi',short,12),(-7822723,0,0,NOW))
        self.assertEqual(store.state.wallets['xiuwei'],1_000)
        self.assertEqual(store.state.cultivation['fusion']['training'],dict(wuxing=0,nodes={},pool_at=NOW-900))
        self.seed(mall,30_000,dict(wuxing=0,nodes={},pool_at=NOW-900))
        full=response(self.extract(system,3),0x1b36)
        self.assertEqual(struct.unpack_from('>iqqi',full,12),(0,3,3,NOW))
        self.assertEqual(store.state.wallets['xiuwei'],27_000)
        again=response(self.extract(system,4),0x1b36)
        self.assertEqual(struct.unpack_from('>iqqi',again,12),(-7822719,0,3,NOW))
        self.assertNotEqual(store.path.read_bytes(),stored)

    def test_accrual_caps_at_original_table_limit(self):
        mall,system=self.fixture()
        store=mall.store
        self.seed(mall,90_000_000,dict(wuxing=0,nodes={},pool_at=NOW-300*9999))
        packets=self.extract(system,1)
        self.assertEqual(struct.unpack_from('>iqqi',response(packets,0x1b36),12),(0,2000,2000,NOW))
        self.assertEqual(store.state.wallets['xiuwei'],90_000_000-2_000_000)

    def test_retry_replays_result_and_disk_failure_keeps_wallet(self):
        mall,system=self.fixture()
        store=mall.store
        self.seed(mall,5_000_000,dict(wuxing=0,nodes={},pool_at=NOW-300))
        first=self.extract(system,1)
        self.assertEqual(struct.unpack_from('>iqqi',response(first,0x1b36),12),(0,1,1,NOW))
        saved=store.path.read_bytes();wallet=store.state.wallets['xiuwei']
        retry=self.extract(system,1)
        self.assertEqual(struct.unpack_from('>iqqi',response(retry,0x1b36),12),(0,1,1,NOW))
        self.assertEqual((store.path.read_bytes(),store.state.wallets['xiuwei']),(saved,wallet))
        self.now+=300
        with patch.object(store,'_commit',side_effect=OSError('disk')):
            failed=self.extract(system,2)
        self.assertEqual(struct.unpack_from('>iqqi',response(failed,0x1b36),12),
                         (-7822708,0,1,NOW+300))
        self.assertEqual((store.path.read_bytes(),store.state.wallets['xiuwei']),(saved,wallet))
        repaired=response(self.extract(system,2),0x1b36)
        self.assertEqual(struct.unpack_from('>iqqi',repaired,12),(0,1,2,NOW+300))
        self.assertEqual(store.state.wallets['xiuwei'],wallet-1000)

    def test_query_reports_settled_pool_and_refresh_anchor(self):
        mall,system=self.fixture()
        self.seed(mall,0,dict(wuxing=500,nodes={},pool_at=NOW-899))
        query=system.handle_request(0x1b31,frame(0x1b31,b'\0'))
        snapshot=response(query,0x1b32)
        cpu=CPU(snapshot[8:]);cpu.reg['r8']=3
        self.assertEqual(cpu.run(0x3cbddd0),(0,len(snapshot)-8))
        self.assertEqual(tuple(cpu.read(OUTPUT+offset,size) for offset,size in ((4,8),(0xc,8),(0x14,4),(0x18,1))),
                         (500,2,NOW-299,1))

    def test_untracked_pool_starts_at_zero_then_accrues(self):
        mall,system=self.fixture()
        self.seed(mall,3_000_000,dict(wuxing=0,nodes={},pool_at=NOW))
        snapshot=response(system.handle_request(0x1b31,frame(0x1b31,b'\0')),0x1b32)
        cpu=CPU(snapshot[8:]);cpu.reg['r8']=3
        self.assertEqual(cpu.run(0x3cbddd0),(0,len(snapshot)-8))
        self.assertEqual(tuple(cpu.read(OUTPUT+offset,size) for offset,size in ((0xc,8),(0x14,4),(0x18,1))),(0,NOW,1))
        self.now+=300
        packets=self.extract(system,1)
        self.assertEqual(struct.unpack_from('>iqqi',response(packets,0x1b36),12),(0,1,1,self.now))

    def test_fresh_role_legacy_pool_is_capped_and_initializes_state(self):
        mall,system=self.fixture()
        self.seed(mall,2_000_000,dict(wuxing=0,nodes={}))
        packets=self.extract(system,1)
        self.assertEqual(struct.unpack_from('>iqqi',response(packets,0x1b36),12),(0,2000,2000,NOW))
        self.assertEqual(mall.store.state.cultivation['fusion']['training'],
                         dict(wuxing=2000,nodes={},pool_at=NOW,extracted=True))
        self.assertEqual(mall.store.state.wallets['xiuwei'],0)

    def test_new_training_clears_first_time_panel_only_after_extract(self):
        from wenxin_training import empty,has_extracted
        fresh=empty(NOW)
        self.assertEqual(fresh,dict(wuxing=0,nodes={},pool_at=NOW,extracted=False))
        self.assertFalse(has_extracted(fresh))
        mall,system=self.fixture()
        self.seed(mall,5_000_000,empty(NOW-300))
        packets=self.extract(system,1)
        self.assertTrue(mall.store.state.cultivation['fusion']['training']['extracted'])
        snapshot=response(packets,0x1b32)
        cpu=CPU(snapshot[8:]);cpu.reg['r8']=3
        self.assertEqual(cpu.run(0x3cbddd0),(0,len(snapshot)-8))
        self.assertEqual(tuple(cpu.read(OUTPUT+offset,size) for offset,size in ((4,8),(0xc,8),(0x14,4),(0x18,1))),
                         (1,0,NOW,1))

    def test_level_limit_and_cold_reload_keep_original_gate(self):
        mall,system=self.fixture(level=92)
        self.seed(mall,5_000_000,dict(wuxing=0,nodes={},pool_at=NOW-300))
        self.assertEqual(struct.unpack_from('>i',response(self.extract(system,1),0x1b36),12),(-7822701,))
        self.assertEqual(mall.store.state.wallets['xiuwei'],5_000_000)
        mall2,system2=self.fixture()
        self.seed(mall2,5_000_000,dict(wuxing=0,nodes={},pool_at=NOW-300))
        self.extract(system2,1)
        from native_purchase_store import PurchaseStore
        reloaded=PurchaseStore(mall2.store.path,ACTOR,self.catalog.policies)
        self.assertEqual(reloaded.state.cultivation['fusion']['training'],
                         dict(wuxing=1,nodes={},pool_at=NOW,extracted=True))


if __name__=='__main__':
    unittest.main()
