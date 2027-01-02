"""Temporary-store installed bags, dynamic partitions and atomic failures."""
from collections import Counter
from dataclasses import asdict,replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import copy,json,struct,sys,tempfile,unittest

CORE=Path(__file__).resolve().parents[2];sys.path.insert(0,str(CORE))
import native_bag_expansion as expansion
from native_bag_expansion import BagExpansion,BagError,capacity_packet,reflow
from native_items import NormalItem,EquipmentItem,Inventory
from native_inventory_transfer import BagTransfers
from native_mall import Mall
from native_purchase_store import PurchaseStore,PurchaseError,ItemPolicy,Offer,VERSION
from native_bag_sort import quote as sort_quote
from gm_core import sorted_bag
from original_bag_layout import valid_item_position,total_slots

ACTOR=281475032260659;BAG=9554009;LARGE=9554077;FOOD=2220250;NORMAL=2002018

def use(container,position,sequence=1,**fields):
    body=b'\x03'+struct.pack('>BHB',container,position,fields.get('target_type',0))+bytes(4)
    body+=struct.pack('>HHHi',fields.get('batch',1),fields.get('reward',0),0,77)
    return struct.pack('>IIQQI',28+len(body),0x3e80,sequence,ACTOR,0x3e80)+body

def transfer(src,dst,sequence=1,count=0):
    body=struct.pack('>BBHBHHi',1,*src,*dst,count,77)
    return struct.pack('>IIQQI',28+len(body),0x3e80,sequence,ACTOR,0x3e80)+body

def totals(state):
    return Counter((type(i).__name__,i.template_id,i.guid,getattr(i,'count',1),getattr(i,'durability',0))
        for i in [*state.items,*state.installed_bags,*state.equipped])

class ExpansionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.folder=Path(self.tmp.name);self.events=[]
        # Only the slot policy is synthesized here. Original catalog is tested
        # independently below; no live inventory or acquisition is modified.
        rows={str(tid):dict(id=tid,capacity=cap,binding=1,min_level=1,max_level=0,supported=True)
              for tid,cap in ((BAG,18),(LARGE,40))}
        rows['9554026']=dict(id=9554026,capacity=12,supported=False,reason='原始30天时效未恢复')
        self.rows=rows;self.patch=patch.object(expansion,'catalog',return_value=rows)
        self.patch.start();self.addCleanup(self.patch.stop)
        self.policies={BAG:ItemPolicy('normal',1,allowed_flags=(0,1)),LARGE:ItemPolicy('normal',1,allowed_flags=(0,1)),
            9554026:ItemPolicy('normal',1,allowed_flags=(0,1)),FOOD:ItemPolicy('normal',9999,allowed_flags=(0,1)),
            NORMAL:ItemPolicy('normal',9999,allowed_flags=(0,1)),100:ItemPolicy('normal',1),200:ItemPolicy('equipment',1,1000)}

    def mall(self,items=()):
        effect=SimpleNamespace(powers={0:(280,280),1:(500,500)},ready_at={},clock=lambda:100.)
        bag=Inventory(items,effect_handler=effect)
        owner=SimpleNamespace(actor=ACTOR,bag=bag,save_path=self.folder/'role.json',equipment=(),
            transfers=BagTransfers(bag,bag_slots=32,stack_limits={FOOD:9999,NORMAL:9999},zero_means_all=True))
        mall=Mall(owner,'a'*32,lambda *a,**k:self.events.append((a,k)),
                  catalog=SimpleNamespace(policies=self.policies,products={}),wallets={'points':100,'bound_points':100,'score':100})
        return mall,BagExpansion(mall,{'level':130},'a'*32,lambda *a,**k:self.events.append((a,k)))

    def install(self,mall,handler,position=0,sequence=1):
        result=handler.handle_request(0x3e80,use(2,position,sequence))
        self.assertEqual(int.from_bytes(result[-1][13:17],'big',signed=True),0)
        return result

    def test_original_bag_object_is_installed_bound_and_special_area_shifts(self):
        mall,h=self.mall([NormalItem(BAG,11,1,0),NormalItem(NORMAL,12,2,31),NormalItem(FOOD,13,3,32),NormalItem(FOOD,14,4,331)])
        before=totals(mall.store.state);packets=self.install(mall,h)
        self.assertEqual(mall.store.state.bag_slots,50)
        self.assertEqual(mall.store.state.installed_bags,[NormalItem(BAG,11,1,0,container=3,flags=1)])
        self.assertEqual({i.guid:i.position for i in mall.store.state.items},{12:31,13:50,14:349})
        self.assertEqual(totals(mall.store.state),before)
        self.assertEqual(mall.items.transfers.bag_slots,50)
        self.assertEqual(int.from_bytes(packets[0][20:24],'big'),350)

    def test_restart_preserves_installed_guid_capacity_positions_and_history(self):
        mall,h=self.mall([NormalItem(BAG,11,1,0),NormalItem(FOOD,12,3,32)])
        self.install(mall,h);saved=mall.store.path.read_bytes();before=copy.deepcopy(mall.store.state)
        loaded,_=self.mall([])
        self.assertEqual(loaded.store.state,before);self.assertEqual(loaded.store.path.read_bytes(),saved)
        self.assertEqual(len(loaded.store.state.bag_expansion_history),1)

    def test_exact_retry_does_not_install_a_different_item_now_at_old_source(self):
        mall,h=self.mall([NormalItem(BAG,11,1,0),NormalItem(BAG,12,1,1)])
        self.install(mall,h)
        mall.store.purchase(Offer('later',100,1,'points',1),1,'later');mall._restore()
        saved=mall.store.path.read_bytes();before=copy.deepcopy(mall.store.state)
        packets=h.handle_request(0x3e80,use(2,0,1))
        self.assertEqual(int.from_bytes(packets[-1][13:17],'big',signed=True),0)
        self.assertEqual(mall.store.state,before);self.assertEqual(mall.store.path.read_bytes(),saved)
        self.install(mall,h,1,sequence=2)
        self.assertEqual(mall.store.state.bag_slots,68)

    def test_explicit_replace_preserves_old_bag_and_reflows_overflow_without_special_leak(self):
        mall,h=self.mall([NormalItem(LARGE,11,1,0),NormalItem(BAG,12,1,1),NormalItem(FOOD,13,3,32)])
        self.install(mall,h)
        proposed=copy.deepcopy(mall.store.state)
        proposed.items.append(NormalItem(100,14,1,70));mall.store._commit(proposed);mall._restore()
        before=totals(mall.store.state)
        result=h.handle_request(0x3e80,transfer((2,1),(3,0),2))
        self.assertEqual(int.from_bytes(result[-1][13:17],'big',signed=True),0)
        self.assertEqual(mall.store.state.bag_slots,50)
        self.assertEqual(mall.store.state.installed_bags[0].guid,12)
        self.assertEqual({i.guid:i.position for i in mall.store.state.items},{11:1,14:0,13:50})
        self.assertEqual(totals(mall.store.state),before)

    def test_remove_preserves_bag_and_shifts_special_back(self):
        mall,h=self.mall([NormalItem(BAG,11,1,0),NormalItem(FOOD,12,3,32)])
        self.install(mall,h);before=totals(mall.store.state)
        result=h.handle_request(0x3e80,transfer((3,0),(2,4),2))
        self.assertEqual(int.from_bytes(result[-1][13:17],'big',signed=True),0)
        self.assertEqual(mall.store.state.bag_slots,32);self.assertEqual(mall.store.state.installed_bags,[])
        self.assertEqual({i.guid:i.position for i in mall.store.state.items},{11:4,12:32})
        self.assertEqual(next(i for i in mall.store.state.items if i.guid==11).flags,1)
        self.assertEqual(totals(mall.store.state),before)

    def test_shrink_capacity_failure_keeps_disk_live_state_and_history_unchanged(self):
        mall,h=self.mall([NormalItem(BAG,11,1,0)])
        self.install(mall,h)
        proposed=copy.deepcopy(mall.store.state)
        proposed.items=[NormalItem(100,1000+i,1,i) for i in range(32)]
        mall.store._commit(proposed);mall._restore();before=copy.deepcopy(mall.store.state);saved=mall.store.path.read_bytes()
        result=h.handle_request(0x3e80,transfer((3,0),(2,40),2))
        self.assertNotEqual(int.from_bytes(result[-1][13:17],'big',signed=True),0)
        self.assertEqual(mall.store.state,before);self.assertEqual(mall.store.path.read_bytes(),saved)

    def test_full_installed_slots_never_silently_replace_or_consume(self):
        mall,h=self.mall([NormalItem(BAG,11,1,0)])
        proposed=copy.deepcopy(mall.store.state)
        proposed.installed_bags=[NormalItem(LARGE,1000+i,1,i,container=3,flags=1) for i in range(10)]
        proposed.bag_slots=432;mall.store._commit(proposed);mall._restore()
        before=copy.deepcopy(mall.store.state);saved=mall.store.path.read_bytes()
        result=h.handle_request(0x3e80,use(2,0))
        self.assertNotEqual(int.from_bytes(result[-1][13:17],'big',signed=True),0)
        self.assertEqual(mall.store.state,before);self.assertEqual(mall.store.path.read_bytes(),saved)
        self.assertIn('10个扩展背包槽已满',self.events[-1][1]['reason'])

    def test_explicit_installed_slot_swap_and_same_slot_are_safe(self):
        mall,h=self.mall([NormalItem(BAG,11,1,0),NormalItem(LARGE,12,1,1)])
        self.install(mall,h);self.install(mall,h,1,2)
        result=h.handle_request(0x3e80,transfer((3,0),(3,1),3))
        self.assertEqual(int.from_bytes(result[-1][13:17],'big',signed=True),0)
        self.assertEqual({i.guid:i.position for i in mall.store.state.installed_bags},{11:1,12:0})
        before=totals(mall.store.state)
        h.handle_request(0x3e80,transfer((3,1),(3,1),4))
        self.assertEqual(totals(mall.store.state),before);self.assertEqual(mall.store.state.bag_slots,90)

    def test_unknown_temporary_batch_and_ineligible_use_do_not_consume(self):
        for tid,kwargs,level in [(9554026,{},130),(BAG,{'batch':2},130),(BAG,{'reward':1},130),(BAG,{},0)]:
            with self.subTest(tid=tid,kwargs=kwargs):
                # Distinct folders prevent a fixture from loading another case.
                old_folder=self.folder;self.folder=self.folder/str(len(self.events));self.folder.mkdir()
                mall,h=self.mall([NormalItem(tid,11,1,0)]);h.role['level']=level
                before=copy.deepcopy(mall.store.state)
                result=h.handle_request(0x3e80,use(2,0,**kwargs))
                self.assertNotEqual(int.from_bytes(result[-1][13:17],'big',signed=True),0)
                self.assertEqual(mall.store.state,before);self.assertFalse(mall.store.path.exists())
                self.folder=old_folder

    def test_write_failure_has_no_memory_change_success_or_lost_source(self):
        mall,h=self.mall([NormalItem(BAG,11,1,0)]);mall.store._commit(mall.store.state)
        before=copy.deepcopy(mall.store.state);live=copy.deepcopy(mall.items.bag.items);saved=mall.store.path.read_bytes()
        with patch('native_purchase_store.os.replace',side_effect=OSError('disk blocked')):
            result=h.handle_request(0x3e80,use(2,0))
            self.assertEqual(len(result),1)
            self.assertEqual(struct.unpack_from('>BiIi',result[0],12),(3,-120008,BAG,77))
        self.assertEqual(mall.store.state,before);self.assertEqual(mall.items.bag.items,live)
        self.assertEqual(mall.store.path.read_bytes(),saved)
        self.assertEqual(list(self.folder.glob('*.tmp')),[])

    def test_packet_construction_failure_precedes_commit(self):
        mall,h=self.mall([NormalItem(BAG,11,1,0)]);before=copy.deepcopy(mall.store.state)
        with patch.object(mall,'snapshot_packets',side_effect=ValueError('codec failure')):
            with self.assertRaises(ValueError):h.handle_request(0x3e80,use(2,0))
        self.assertEqual(mall.store.state,before);self.assertFalse(mall.store.path.exists())

    def test_dynamic_purchase_reward_and_guid_allocator_include_installed_bags(self):
        mall,h=self.mall([NormalItem(BAG,0x7000000000100000,1,0)])
        self.install(mall,h)
        proposed=copy.deepcopy(mall.store.state)
        proposed.items=[NormalItem(100,1000+i,1,i) for i in range(49)]
        mall.store._commit(proposed);mall._restore()
        mall.store.purchase(Offer('last',200,1,'points',1),1,'last')
        item=next(i for i in mall.store.state.items if type(i) is EquipmentItem)
        self.assertEqual(item.position,49);self.assertNotEqual(item.guid,0x7000000000100000)
        proposed=copy.deepcopy(mall.store.state)
        mall.store._deliver(proposed,Offer('reward',FOOD,1,'points',0),1)
        self.assertEqual(next(i.position for i in proposed.items if i.template_id==FOOD),50)
        before=copy.deepcopy(mall.store.state)
        with self.assertRaises(PurchaseError):mall.store.purchase(Offer('full',200,1,'points',1),1,'full')
        self.assertEqual(mall.store.state,before)

    def test_dynamic_transfer_sort_and_gm_all_respect_partitions(self):
        mall,h=self.mall([NormalItem(BAG,11,1,0),NormalItem(NORMAL,12,2,1),NormalItem(FOOD,13,3,32)])
        self.install(mall,h)
        handler=mall.items.transfers
        handler.handle_request(0x3e80,transfer((2,1),(2,49),2))
        self.assertTrue(handler.last_result['accepted'])
        handler.handle_request(0x3e80,transfer((2,50),(2,349),3))
        self.assertTrue(handler.last_result['accepted'])
        before=copy.deepcopy(mall.items.bag.items)
        handler.handle_request(0x3e80,transfer((2,49),(2,50),4))
        self.assertFalse(handler.last_result['accepted']);self.assertEqual(mall.items.bag.items,before)
        role=dict(bag_slots=50,inventory=[asdict(i) for i in before.values()],stack_limits={FOOD:9999,NORMAL:9999})
        plan=sort_quote(role,{},dict(action=5,container=2,merges=[],swaps=[dict(source_slot=349,destination_slot=50)],callback=0),0)
        self.assertEqual(next(i.position for i in plan['bag_replacement'] if i.template_id==FOOD),50)
        compact=sorted_bag(before.values(),self.policies,50)
        self.assertEqual({i.template_id:i.position for i in compact},{NORMAL:0,FOOD:50})

    def test_max_capacity_full732_inventory_sync_uses_two_bounded_updates(self):
        mall,h=self.mall()
        proposed=copy.deepcopy(mall.store.state)
        proposed.installed_bags=[NormalItem(LARGE,10000+i,1,i,container=3,flags=1) for i in range(10)]
        proposed.bag_slots=432
        proposed.items=[NormalItem(100,1000+i,1,i) for i in range(432)]
        proposed.items.extend(NormalItem(FOOD,2000+i,9999,432+i) for i in range(300))
        mall.store._commit(proposed);mall._restore()
        packets=mall.snapshot_packets()
        self.assertEqual([int.from_bytes(p[4:8],'big') for p in packets],[0x6f5,0x3e82,0x3e82])
        self.assertEqual([int.from_bytes(p[13:17],'big') for p in packets[1:]],[600,142])
        self.assertEqual(struct.unpack_from('>i',packets[0],20)[0],732)
        self.assertEqual(struct.unpack_from('>i',packets[0],24)[0],10)
        sys.path.insert(0,str(CORE/'static/mall'))
        from emulate_empty_actor import CPU,OUTPUT
        for packet,count in zip(packets[1:],(600,142)):
            cpu=CPU(packet[12:]);self.assertEqual(cpu.run(0x3b0c570),(0,len(packet)-12))
            self.assertEqual(cpu.read(OUTPUT+1,4),count)
        self.assertEqual(len(self.mall()[0].store.state.items),732)

    def test_ninth_and_tenth_installed_slots_install_capacity_and_6f5(self):
        mall,h=self.mall([NormalItem(LARGE,11,1,0),NormalItem(LARGE,12,1,1)])
        proposed=copy.deepcopy(mall.store.state)
        proposed.installed_bags=[NormalItem(LARGE,1000+i,1,i,container=3,flags=1) for i in range(8)]
        proposed.bag_slots=352
        mall.store._commit(proposed);mall._restore()
        first=h.handle_request(0x3e80,transfer((2,0),(3,8),1))
        self.assertEqual(int.from_bytes(first[-1][13:17],'big',signed=True),0)
        self.assertEqual(mall.store.state.bag_slots,392)
        self.assertEqual({i.position for i in mall.store.state.installed_bags},set(range(9)))
        second=h.handle_request(0x3e80,transfer((2,1),(3,9),2))
        self.assertEqual(int.from_bytes(second[-1][13:17],'big',signed=True),0)
        self.assertEqual(mall.store.state.bag_slots,432)
        self.assertEqual({i.position for i in mall.store.state.installed_bags},set(range(10)))
        self.assertEqual(int.from_bytes(second[0][4:8],'big'),0x6f5)
        self.assertEqual(struct.unpack_from('>ii',second[0],20),(732,10))
        self.assertEqual(struct.unpack_from('>ii',second[0],240),(732,10))
        loaded,_=self.mall([])
        self.assertEqual(loaded.store.state.bag_slots,432)
        self.assertEqual({i.position for i in loaded.store.state.installed_bags},set(range(10)))

    def test_real_version16_migrates_without_rewrite_and_cannot_smuggle_new_capacity(self):
        mall,h=self.mall([NormalItem(BAG,11,1,0)]);mall.store._commit(mall.store.state)
        doc=json.loads(mall.store.path.read_text());doc['version']=16
        doc.pop('installed_bags');doc.pop('bag_expansion_history')
        for key in ('skill_books','shenbing_runtime','xinfa_fragments','fitting_lottery','fashion_encore',
                    'weekly_calendar','actor_experience','daily_calendar','welfare','fashion_dyes',
                    'membership','monthly_welfare','gift_cooldowns','world_experience','force_calendar',
                    'actor_activity','force_completion','renown','force_ordinary','social','partners','children',
                    'story_opening'):doc.pop(key)
        doc['cultivation'].pop('fusion')  # Not part of the original VERSION16 schema.
        doc['cultivation'].pop('zhenpai')
        doc['cultivation'].pop('affix')
        mall.store.path.write_text(json.dumps(doc));saved=mall.store.path.read_bytes()
        loaded,h2=self.mall()
        self.assertEqual(loaded.store.state.bag_slots,32);self.assertEqual(loaded.store.path.read_bytes(),saved)
        self.install(loaded,h2)
        self.assertEqual(json.loads(loaded.store.path.read_text())['version'],VERSION)
        doc=json.loads(loaded.store.path.read_text());doc['bag_slots']=51
        loaded.store.path.write_text(json.dumps(doc));saved=loaded.store.path.read_bytes()
        with self.assertRaises(PurchaseError):self.mall()
        self.assertEqual(loaded.store.path.read_bytes(),saved)

    def test_reflow_strictly_rejects_invalid_source_and_never_moves_ordinary_to_special(self):
        with self.assertRaises(BagError):reflow([NormalItem(NORMAL,11,1,32)],32,50)
        result=reflow([NormalItem(FOOD,11,1,50),NormalItem(NORMAL,12,1,49)],50,32)
        self.assertEqual({i.guid:i.position for i in result},{11:32,12:0})
        with self.assertRaises(BagError):reflow([NormalItem(NORMAL,11,1,49),NormalItem(NORMAL,12,1,49)],50,32)

if __name__=='__main__':unittest.main()
