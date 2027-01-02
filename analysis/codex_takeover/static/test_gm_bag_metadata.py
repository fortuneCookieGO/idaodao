"""Read-only snapshot fields for actual ordinary/special/installed containers."""
from pathlib import Path
from types import SimpleNamespace
import copy,sys,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from gm_core import snapshot
from native_bag_expansion import INSTALLED_SLOTS
from native_items import NormalItem
from native_purchase_store import State

class BagMetadataTests(unittest.TestCase):
    def test_snapshot_preserves_explicit_capacity_and_container_identity(self):
        for slots,number,template in ((32,0,9554009),(50,1,9554009),(352,8,9554077),(432,10,9554077)):
            with self.subTest(slots=slots):
                ordinary=NormalItem(2002018,10,2,slots-1);special=NormalItem(2220250,11,4,slots)
                installed=[NormalItem(template,20+i,1,i,container=3,flags=1) for i in range(number)]
                state=State([ordinary,special],{},{},{},{},installed_bags=installed,bag_slots=slots)
                catalog=SimpleNamespace(items={str(tid):{'name':str(tid)} for tid in (2002018,2220250,template)},policies={tid:SimpleNamespace(kind='normal') for tid in (2002018,2220250,template)})
                mall=SimpleNamespace(catalog=catalog,store=SimpleNamespace(state=state,mono_clock=lambda:100.),items=SimpleNamespace(bag=SimpleNamespace(effect_handler=SimpleNamespace(powers={}))))
                before=copy.deepcopy(state)
                result=snapshot(mall,dict(actor_id=1,name='test',level=130,career=5),dict(name='五毒',skills=[],primary=[0]*6,fight=[0]*169))
                self.assertEqual((result['bag_slots'],result['special_bag_slots'],result['installed_bag_slots']),(slots,300,INSTALLED_SLOTS))
                self.assertEqual([r['container'] for r in result['items']],[2,2])
                self.assertEqual([r['position'] for r in result['items']],[slots-1,slots])
                self.assertEqual(len(result['installed_bags']),number)
                self.assertTrue(all(r['container']==3 and type(r['guid'])is str for r in result['installed_bags']))
                self.assertEqual(state,before)

if __name__=='__main__':unittest.main()
