"""Periodic XP4/MP commits must not revalidate an unchanged multi-MB store."""
import copy,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch
import sys
HERE=Path(__file__).resolve().parent;CORE=HERE.parents[2]
sys.path[:0]=[str(CORE),str(CORE/'static'),str(CORE/'static/mall')]
from native_purchase_store import PurchaseStore,resource_power_draft
from native_power4 import Power4Ticker
from native_item_effects import ItemEffects
import native_resource_tick_receipt as resource_receipts
from native_resource_tick_receipt import matches

ACTOR=281475032260659
class Clock:
    def __init__(self):self.now=100.
    def __call__(self):return self.now
    def add(self,n):self.now+=n

class ResourcePowerDraftTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/'role.mall.json';self.clock=Clock()
        self.profile={'id':5,'powers':[123,17,0,100,0,0,0,0,0,13],'fight':[0]*64+[1000,1]}
        self.store=PurchaseStore(self.path,ACTOR,{},initial_powers={0:(123,1000),1:(17,100)},
                                 mono_clock=self.clock,wall_clock=lambda:10000.)
        self.effect=ItemEffects(ACTOR,{0:(123,1000),1:(17,100),3:(100,100),9:(13,200)},clock=self.clock)
        self.active=dict(actor=ACTOR,map_id=10011,scene='a'*32,instance=0)
    def ticker(self):
        return Power4Ticker(self.store,self.effect,lambda:self.profile,lambda:self.active)

    def test_deferred_draft_only_detaches_powers(self):
        state=self.store.state;before=dict(state.powers)
        draft=resource_power_draft(NS(state=state,_deferred_writeback_interval=2.0),4,(777,1000))
        self.assertIsNot(draft,state);self.assertIsNot(draft.powers,state.powers)
        self.assertEqual(draft.powers[4],(777,1000));self.assertEqual(state.powers,before)
        for key,value in state.__dict__.items():
            if key!='powers':self.assertIs(getattr(draft,key),value,key)

    def test_synchronous_mode_keeps_deepcopy_fallback(self):
        state=self.store.state
        draft=resource_power_draft(NS(state=state,_deferred_writeback_interval=0.0),4,(777,1000))
        self.assertIsNot(draft,state);self.assertIsNot(draft.items,state.items);self.assertIsNot(draft.travel,state.travel)
        self.assertEqual(draft.powers[4],(777,1000))

    def test_ticker_tick_skips_full_validation_and_preserves_snapshot_fields(self):
        ticker=self.ticker();ticker.poll()
        with patch.object(self.store,'_deferred_writeback_interval',2.0):
            with patch.object(self.store,'_validate',wraps=self.store._validate)as validate:
                with patch.object(resource_receipts.copy,'deepcopy',
                                  side_effect=AssertionError('resource tick deep copied state'))as deep:
                    self.clock.add(1);packets=ticker.poll()
            self.assertEqual(len(packets),1);validate.assert_not_called();deep.assert_not_called()
            receipt=self.store._resource_tick_receipts[-1]
            self.assertIsNot(receipt.after.powers,receipt.before.powers)
            for key,value in receipt.before.__dict__.items():
                if key!='powers':self.assertIs(getattr(receipt.after,key),value,key)
            self.assertTrue(matches(self.store,receipt.before,receipt.after,
                                    receipt.before.powers,receipt.after.powers))
            self.store.flush()

    def test_receipt_signature_still_binds_non_power_field_references(self):
        ticker=self.ticker();ticker.poll();before=copy.deepcopy(self.store.state);powers=dict(self.effect.powers)
        self.clock.add(1);ticker.poll();receipt=self.store._resource_tick_receipts[-1]
        receipt.after.travel=copy.deepcopy(receipt.after.travel)
        with self.assertRaisesRegex(ValueError,'凭据已改变'):
            matches(self.store,before,self.store.state,powers,self.effect.powers)

    def test_background_flush_reuses_commit_validation_and_writes_same_bytes(self):
        store=self.store
        self.addCleanup(store.flush)
        # Establish the persisted baseline so the following tick uses deferred
        # writeback instead of the first-save synchronous path.
        store._commit(copy.deepcopy(store.state))
        ticker=self.ticker();ticker.poll()
        with patch.object(store,'_deferred_writeback_interval',2.0):
            self.clock.add(1);self.assertEqual(len(ticker.poll()),1)
            with patch.object(store,'_validate',
                              side_effect=AssertionError('background flush revalidated whole store')) as validate:
                self.assertTrue(store.flush(_background=True))
            validate.assert_not_called()
        background=store.path.read_bytes()
        with patch.object(store,'_validate',wraps=store._validate) as validate:
            checked=store._serialize(store.state,prev=store.state)
        validate.assert_called_once()
        self.assertEqual(background,checked)
        self.assertFalse(store._dirty)

if __name__=='__main__':unittest.main()
