"""真实沐雨含光 Entry 刷新队友清心悬玉续期。"""
import copy
import unittest
from unittest.mock import patch

from static.skill_semantics import test_tianxiang_team_source as team_tests
import native_tianxiang_mechanics as tx


class RainRefreshEntryTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):team_tests.TianxiangTeamTests.setUpClass()
 def live_hot_rain(self):
  team=team_tests.TianxiangTeamTests();source,target=team.ready();self.addCleanup(team.doCleanups)
  hp=target[1].store.state.powers[0];team.powers(target,{0:(hp[1]//10,hp[1])})
  team.cast(tx.STANCE);team.advance(1);team.cast(tx.HOT,2,target[2].actor)
  key='hot:'+str(target[2].actor);hot=source[2].state['career_semantics']['7']['statuses'][key]
  original_receipt=hot['receipt'];original_tick=hot['next_tick'];original_end=hot['end_at']
  team.advance(1);team.poll(source);team.poll(target)
  team.advance(3);team.poll(source);team.poll(target)
  team.advance(.1);team.cast(tx.RAIN,3,target[2].actor)
  return team,source,target,key,original_receipt,original_tick,original_end,hp
 def test_actual_rain_tick_refreshes_only_the_current_hot_target_ten_seconds(self):
  team,source,target,key,receipt,_,old_end,_=self.live_hot_rain()
  self.assertEqual(source[2].state['career_semantics']['7']['statuses'][key]['end_at'],old_end)
  team.advance(.9);team.poll(source)
  hot=source[2].state['career_semantics']['7']['statuses'][key]
  self.assertEqual(hot['receipt'],receipt);self.assertEqual(hot['source'],tx.HOT)
  self.assertEqual(hot['end_at'],source[2].clock()+10)
  self.assertGreater(hot['end_at'],old_end)
  before=target[1].store.state.powers[0]
  team.poll(target)
  self.assertGreater(target[1].store.state.powers[0][0],before[0])
  self.assertEqual(target[1].store.state.powers[0][1],before[1])
 def test_recipient_store_failure_retries_rain_delivery_once_after_refresh(self):
  team,source,target,key,receipt,_,old_end,_=self.live_hot_rain()
  team.advance(.9);team.poll(source)
  hot=source[2].state['career_semantics']['7']['statuses'][key]
  self.assertEqual((hot['receipt'],hot['source']),(receipt,tx.HOT))
  self.assertEqual(hot['end_at'],source[2].clock()+10);self.assertGreater(hot['end_at'],old_end)
  before=copy.deepcopy((target[1].store.state,target[2].state,target[0].effect.powers));disk=target[1].store.path.read_bytes()
  with patch.object(target[1].store,'_commit',side_effect=OSError('沐雨真实接收方治疗Store')):
   self.assertEqual(team.poll(target),[])
  self.assertEqual((target[1].store.state,target[2].state,target[0].effect.powers),before)
  self.assertEqual(target[1].store.path.read_bytes(),disk)
  team.advance(.26);team.poll(target)
  healed=target[1].store.state.powers[0]
  self.assertGreater(healed[0],before[0].powers[0][0])
  self.assertEqual(healed[1],before[0].powers[0][1])
  committed=copy.deepcopy((target[1].store.state,target[2].state,target[0].effect.powers))
  team.poll(target);self.assertEqual((target[1].store.state,target[2].state,target[0].effect.powers),committed)


if __name__=='__main__':unittest.main(verbosity=2)
