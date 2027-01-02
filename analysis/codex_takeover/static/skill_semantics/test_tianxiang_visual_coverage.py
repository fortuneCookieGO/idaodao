"""天香全部主动根技能的 0x15f 阶段特效覆盖；仅校验服务端包与原行为。"""
import copy
import unittest

from static.combat import audit_normal_skill_routes as fixture
from native_career_enhancements import enhance_profile
from native_knack_effects import expand_groups
from native_dungeon_packets import _cast_layout
from native_career_motion_owner import _events
import native_tianxiang_mechanics as tx
from static.skill_semantics import test_tianxiang_team_source as team_tests


def behavior59(packet):
 return [int.from_bytes(value[1:5], 'big') for value in _events(packet) if value[0] == 59]


def routine(packet):
 return int.from_bytes(packet[35:37], 'big')


def assert_visual(case, entry, plan, root, stages, *, overrides=None, strike=0):
 overrides = {} if overrides is None else overrides
 case.assertIsNotNone(plan.get('ack'))
 case.assertEqual(int.from_bytes(plan['ack'][4:8], 'big'), 0x15f)
 case.assertEqual(int.from_bytes(plan['ack'][12:16], 'big'), root)
 case.assertEqual(routine(plan['ack']), 1)
 case.assertIn(36, _cast_layout(plan['ack'])[3])
 case.assertEqual([stage['skill'] for stage in plan['stages']], list(stages))
 for stage in plan['stages']:
  open_routine = stage.get('open_routine', 0x21 if stage.get('delay') else 0x101)
  default_routine = stage.get('default_routine', 0x101)
  case.assertEqual((routine(stage['open']), routine(stage['default'])),
                   (open_routine, default_routine))
  wire = stage.get('wire_skill', stage['skill'])
  for packet in (stage['open'], stage['default']):
   case.assertEqual(int.from_bytes(packet[4:8], 'big'), 0x15f)
   case.assertEqual(int.from_bytes(packet[12:16], 'big'), wire)
   case.assertIn(36, _cast_layout(packet)[3])
  case.assertEqual(stage.get('behavior'), entry.row(stage['skill'])['behaviorID'])
  expected_override = overrides.get(stage['skill'])
  actual_override = stage.get('override')
  case.assertEqual(actual_override, expected_override)
  if expected_override is not None:
   case.assertEqual(stage.get('strike_type'), strike)
   for packet in (stage['open'], stage['default']):
    case.assertEqual(behavior59(packet), [expected_override])
    case.assertIn(58, _cast_layout(packet)[3])
  else:
   for packet in (stage['open'], stage['default']):
    case.assertEqual(behavior59(packet), [])


def assert_emitted_ack_and_first_stage(case, frames, plan):
 case.assertIn(plan['ack'], frames)
 expected = {stage['open'] for stage in plan['stages']} | {stage['default'] for stage in plan['stages']}
 actual = [packet for packet in frames if len(packet) >= 16 and int.from_bytes(packet[4:8], 'big') == 0x15f]
 case.assertTrue(any(packet in expected for packet in actual))


class TianxiangVisualCoverageTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  fixture.fixture.RuntimeTests.setUpClass()
  cls.profiles = fixture.load_profiles(130)

 def ready(self, groups=()):
  profile = dict(copy.deepcopy(self.profiles[7]), _description_semantics_enabled=True)
  if groups:
   profile.update(_knack_deco_groups=list(groups), deco_ids=expand_groups(groups))
  profile = enhance_profile(profile)
  f = fixture.RouteCase(profile)
  self.addCleanup(f.close)
  e = f.skills.entry_skills
  body = f.f.terrain.point
  f.r.boss['physical'] = (body[0] + 100, *body[1:])
  f.r.boss['wire'] = (body[0] + 100, body[1], 10, body[3])
  return f, e

 def powers(self, f, changes):
  draft = copy.deepcopy(f.store.state)
  draft.powers.update({index: value for index, value in changes.items() if index in (0, 1, 4)})
  f.store._commit(draft)
  f.effect.powers.update(changes)

 def cast(self, f, e, root, flow=1):
  out = f.route(root, flow)
  self.assertTrue(e.last_result.get('accepted'), e.last_result)
  self.assertIsNotNone(e.pending, (root, flow, e.last_result))
  return out, e.pending['plan']

 def pump(self, f, seconds=.1):
  for _ in range(round(seconds / .05)):
   f.r.accepted(f.skills.poll_replies())
   f.clock.advance(.05)

 def test_visual_single_connection_active_roots_have_ack_and_original_stage_0x15f(self):
  cases = (
   ('sushou', tx.SUSHOU, (), None, (12101001,)),
   ('spring', tx.SPRING, (), 'heal', (12102101, 12102201)),
   ('blood', tx.BLOOD, (), None, (12104101,)),
   ('curtain', tx.CURTAIN, (), None, (12105101,)),
   ('empower_mark', tx.EMPOWER, (), 'mark', (12106001,)),
   ('spin', tx.SPIN, (), None, (12108101, 12108201, 12108301, 12108401, 12108501, 12108601, 12108701)),
   ('wall', tx.WALL, (), None, (12109001,)),
   ('burst', tx.BURST, (), None, (12110001,)),
   ('retreat', tx.RETREAT, (), None, (12111101,)),
   ('basic', tx.BASIC, (), None, (12112101,)),
   ('mark', tx.MARK, (), None, (12114101, 12114201, 12114301)),
   ('stance', tx.STANCE, (), None, (12118001,)),
   ('recover', tx.RECOVER, (), 'heal', (12119101, 12119201)),
   ('song', tx.SONG, (), None, (12120001,)),
   ('rush', tx.RUSH, (12102101,), None, (12121001,)),
   ('xp', tx.XP, (), 'xp', (12400101, 12400201, 12400301, 12400401, 12400501, 12400601, 12400701, 12400801)),
  )
  for label, root, groups, prepare, stages in cases:
   with self.subTest(root=root, label=label):
    f, e = self.ready(groups)
    if prepare == 'heal':
     self.cast(f, e, tx.STANCE, 90)
     self.pump(f, 1.0)
    elif prepare == 'mark':
     self.cast(f, e, tx.MARK, 91)
     self.pump(f, .1)
    elif prepare == 'xp':
     self.powers(f, {4: (1000, 1000)})
    out, plan = self.cast(f, e, root, 1)
    assert_visual(self, e, plan, root, stages)
    polled = f.skills.poll_replies()
    assert_emitted_ack_and_first_stage(self, [*out, *polled], plan)
    f.r.accepted(polled)
    self.doCleanups()

 def test_visual_qin_three_inputs_keep_three_original_phase_packets(self):
  f, e = self.ready()
  for index, skill in enumerate((12107101, 12107201, 12107301), 1):
   out, plan = self.cast(f, e, tx.QIN, index)
   assert_visual(self, e, plan, tx.QIN, (skill,))
   polled = f.skills.poll_replies()
   assert_emitted_ack_and_first_stage(self, [*out, *polled], plan)
   f.r.accepted(polled)
   self.pump(f, 1.05)
  self.doCleanups()

 def test_visual_show_on_and_finish_packets_use_original_routines(self):
  f, e = self.ready()
  out, plan = self.cast(f, e, tx.SHOW, 1)
  assert_visual(self, e, plan, tx.SHOW, (12115001,))
  polled = f.skills.poll_replies()
  assert_emitted_ack_and_first_stage(self, [*out, *polled], plan)
  f.r.accepted(polled)
  self.pump(f, .1)
  self.pump(f, 1.0)
  out, plan = self.cast(f, e, tx.SHOW, 2)
  assert_visual(self, e, plan, tx.SHOW, (12115001,))
  stage = plan['stages'][0]
  self.assertEqual((stage.get('open_routine'), stage.get('default_routine')), (0x400, 0x400))
  self.assertEqual((routine(stage['open']), routine(stage['default'])), (0x400, 0x400))
  polled = f.skills.poll_replies()
  assert_emitted_ack_and_first_stage(self, [*out, *polled], plan)
  f.r.accepted(polled)
  self.doCleanups()

 def test_visual_wuqu_overrides_are_embedded_as_original_event59_and_strike58(self):
  f, e = self.ready((12102101,))
  out, plan = self.cast(f, e, tx.SUSHOU, 1)
  assert_visual(self, e, plan, tx.SUSHOU, (tx.SUSHOU,), overrides={tx.SUSHOU: 125160})
  polled = f.skills.poll_replies()
  packets = [*out, *polled]
  assert_emitted_ack_and_first_stage(self, packets, plan)
  f.r.accepted(polled)
  self.assertTrue(any(59 in _cast_layout(packet)[3] and 125160 in behavior59(packet)
                      for packet in packets if int.from_bytes(packet[4:8], 'big') == 0x15f))
  self.doCleanups()
  f, e = self.ready((12106301,))
  self.cast(f, e, tx.CURTAIN, 1)
  self.pump(f, .1)
  out, plan = self.cast(f, e, tx.EMPOWER, 2)
  assert_visual(self, e, plan, tx.EMPOWER, (tx.EMPOWER,), overrides={tx.EMPOWER: 121112})
  polled = f.skills.poll_replies()
  packets = [*out, *polled]
  assert_emitted_ack_and_first_stage(self, packets, plan)
  f.r.accepted(polled)
  self.assertTrue(any(59 in _cast_layout(packet)[3] and 121112 in behavior59(packet)
                      for packet in packets if int.from_bytes(packet[4:8], 'big') == 0x15f))
  self.doCleanups()


class TianxiangTeamVisualTests(unittest.TestCase):
 peer = team_tests.TianxiangTeamTests.peer
 advance = team_tests.TianxiangTeamTests.advance
 powers = team_tests.TianxiangTeamTests.powers
 cast = team_tests.TianxiangTeamTests.cast
 poll = team_tests.TianxiangTeamTests.poll

 @classmethod
 def setUpClass(cls):
  fixture.fixture.RuntimeTests.setUpClass()
  cls.profiles = fixture.load_profiles(130)

 def ready(self, group=None):
  return team_tests.TianxiangTeamTests.ready(self, group)

 def test_visual_team_hot_rain_revive_keep_original_stage_packets(self):
  cases = (
   (tx.HOT, (12116001,)),
   (tx.RAIN, (12117101, 12117201)),
   (tx.REVIVE, (12113001,)),
  )
  for root, expected in cases:
   with self.subTest(root=root):
    source, target = self.ready()
    if root == tx.REVIVE:
     self.registry.change_type(source[1].c.team.lease, 2)
     hp = target[1].store.state.powers[0]
     self.powers(target, {0: (0, hp[1])})
    self.cast(tx.STANCE)
    self.advance(1)
    out = self.cast(root, 2, target[2].actor)
    plan = source[2].pending['plan']
    assert_visual(self, source[2], plan, root, expected)
    self.assertTrue(any(plan['ack'] == packet for packet in out
                        if len(packet) >= 16 and int.from_bytes(packet[4:8], 'big') == 0x15f))
    packets = source[0].skills.poll_replies()
    expected_packets = {stage['open'] for stage in plan['stages']} | {stage['default'] for stage in plan['stages']}
    self.assertTrue(any(packet in expected_packets for packet in packets
                        if len(packet) >= 16 and int.from_bytes(packet[4:8], 'big') == 0x15f))
    self.doCleanups()


if __name__ == '__main__':
 unittest.main()
