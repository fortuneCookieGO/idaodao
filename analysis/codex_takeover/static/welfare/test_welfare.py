"""真实临时角色存档验证签到、跨月、重送、满包及保存失败。"""
from pathlib import Path
from datetime import datetime,timedelta,timezone
import copy,json,struct,sys,tempfile,unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from native_welfare import Welfare
from native_purchase_store import PurchaseStore
from native_mall_catalog import MallCatalog
from native_items import NormalItem
import welfare_protocol as wire
import welfare_state as state

ACTOR=0x10000034fa033
def request(mid,seq=1,actor=ACTOR,arg=0):return struct.pack('>IIIIQIi',32,mid,0,seq,actor,mid,arg)
class Mall:
    def __init__(self,store):self.store=store;self.actor=store.actor
    def snapshot_packets(self):return []
    def money(self):return b'money'
    def _restore(self):pass

class WelfareTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.policies=MallCatalog().policies
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.path=Path(self.tmp.name)/'role.json'
        self.store=PurchaseStore(self.path,ACTOR,self.policies,initial_wallets={'points':100,'bound_points':0})
        self.now=datetime(2026,11,11,12,tzinfo=timezone(timedelta(hours=8)))
        self.role=dict(level=150,career=5)
        self.service=Welfare(Mall(self.store),self.role,'a'*32,lambda *a,**k:None,clock=lambda:self.now.timestamp())
    def tearDown(self):self.tmp.cleanup()
    def claim(self,seq):return self.service.handle_request(wire.SIGNIN,request(wire.SIGNIN,seq))
    def test_login_claim_retry_reload_and_isolation(self):
        self.service.initial();self.assertEqual(self.store.state.welfare['total'],1)
        self.service.initial();self.assertEqual(self.store.state.welfare['total'],1)
        self.claim(1);self.assertEqual(self.store.state.wallets['bound_points'],60)
        self.assertEqual(sum(i.count for i in self.store.state.items if i.template_id==1002392),1)
        self.assertTrue(all(i.flags==1 for i in self.store.state.items))
        before=self.path.read_bytes();self.claim(1);self.claim(2);self.assertEqual(before,self.path.read_bytes())
        loaded=PurchaseStore(self.path,ACTOR,self.policies)
        self.assertEqual(loaded.state.welfare,self.store.state.welfare)
        other=PurchaseStore(self.path.with_name('other.json'),ACTOR+1,self.policies)
        self.assertEqual(other.state.welfare,state.initial())
    def test_cycle_and_lifetime_limit_across_months(self):
        self.now=datetime(2026,12,15,12,tzinfo=state.ZONE)
        for i in range(61):
            self.service.initial();self.claim(i+1);self.now+=timedelta(days=1)
        p=self.store.state.welfare
        self.assertEqual((p['total'],p['cycle'],p['series']),(61,1,61))
        self.assertEqual(p['reward_counts']['75'],1)
        self.assertEqual(p['reward_counts']['76'],1)
        self.assertEqual(p['reward_counts']['77'],1)
        self.assertEqual(p['reward_counts']['64'],1)
        self.assertEqual(self.store.state.wallets['bound_points'],3*60+2*350)
        self.assertEqual(len(p['months']),3)
    def test_full_bag_and_failed_save_do_not_claim(self):
        self.service.initial()
        policy=self.policies[1002392]
        self.store.state.items=[NormalItem(1002392,100+i,policy.stack_limit,i,flags=1)for i in range(32)]
        before=copy.deepcopy(self.store.state);self.claim(1)
        self.assertEqual(before,self.store.state)
        self.store.state.items=[];before=copy.deepcopy(self.store.state)
        with patch.object(self.store,'_commit',side_effect=OSError('disk full')):self.claim(2)
        self.assertEqual(before,self.store.state)
        self.claim(3);self.assertEqual(self.store.state.wallets['bound_points'],60)
    def test_nonconsecutive_days_and_year_boundary_bitmap(self):
        self.now=datetime(2026,12,31,23,59,tzinfo=state.ZONE);self.service.initial()
        self.assertEqual(state.bitmaps(self.store.state.welfare,self.now.date())[0],1<<31)
        self.now+=timedelta(minutes=2);self.service.initial()
        self.assertEqual(state.bitmaps(self.store.state.welfare,self.now.date())[:2],[2,1<<31])
        self.now+=timedelta(days=2);self.service.initial()
        self.assertEqual(self.store.state.welfare['series'],1)
    def test_level_and_date_filters_and_disabled_resign(self):
        for level in(1,30,31,40,60,80,81,109,110,150,200):
            self.role['level']=level
            for weekday in range(1,8):
                group=self.service.catalog['groups'][str(weekday)]
                active=[i for i in group['iRewardItemIdArray']if self.service.eligible(self.service.catalog['rewards'][str(i)],self.now.date(),state.initial())]
                self.assertEqual(len(active),1,(level,weekday,active))
        self.service.initial();before=self.path.read_bytes()
        self.service.handle_request(wire.RESIGN_REQ,request(wire.RESIGN_REQ,arg=1))
        self.assertEqual(before,self.path.read_bytes())
        self.assertEqual(self.service.handle_request(wire.SIGNIN,request(wire.SIGNIN,actor=ACTOR+1)),[])
    def test_older_save_migrates_without_changing_other_features(self):
        self.service.initial();doc=json.loads(self.path.read_bytes());doc['version']=30; del doc['social'];del doc['welfare'];del doc['fashion_dyes'];del doc['membership'];del doc['monthly_welfare'];del doc['gift_cooldowns'];del doc['welfare_gifts']
        for key in ('partners','children','story_opening'):del doc[key]
        del doc['world_experience']
        for key in ('force_calendar','actor_activity','force_completion','renown','force_ordinary'):del doc[key]
        del doc['cultivation']['affix']
        self.path.write_text(json.dumps(doc),encoding='utf8');loaded=PurchaseStore(self.path,ACTOR,self.policies)
        self.assertEqual(loaded.state.welfare,state.initial())
        self.assertEqual(loaded.state.daily_calendar,self.store.state.daily_calendar)
        self.assertEqual(loaded.state.weekly_calendar,self.store.state.weekly_calendar)
    def test_native_state_wire_shape(self):
        p=wire.build_data([0x80000000,2,0],7,3,0,[(75,1)],9)
        self.assertEqual(struct.unpack_from('>3I4i',p,12),(0x80000000,2,0,7,3,0,1))
        self.assertEqual(struct.unpack_from('>3i',p,40),(75,1,9))
if __name__=='__main__':unittest.main()
