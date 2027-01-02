"""Live-mode coverage for original standard basic-attack ground paths.

Values are per-event float32 accumulations of the original
SkillBehavior*.bin attacker usage=1 (DEFAULT) or usage=2 (CHANT)
m_vecMoveBehaviorSet groups. They are added only to the live tables so
offline-mode tests keep their previous no-motion behavior.
"""
from pathlib import Path
import copy,math,os,sys,unittest
from types import SimpleNamespace as NS
from unittest.mock import patch
ROOT=Path(__file__).resolve().parent
sys.path[:0]=[str(ROOT),str(ROOT/'static/mall')]
from native_basic_attack_motion import prepare,accept_open
from native_dungeon_packets import _cast_layout
from native_movement_state import MovementState
from skill_protocol import build_cast_visual_probe

ACTOR=281475032260659
DEFAULT_CASES=(
    ((7,12112001,12112101),162.31500244140625),
    ((7,12112001,12112201),242.0019989013672),
    ((8,19107001,19107101),50.019378662109375),
    ((9,20005001,20005101),273.0281982421875),
    ((9,20005001,20005201),70.77404022216797),
    ((10,11115001,11115101),151.52960205078125),
    ((11,11141018,11141019),132.80984497070312),
    ((11,11141018,11141020),47.52750778198242),
    ((11,11141018,11141021),80.04175567626953),
    ((12,11150001,11150002),88.21759033203125),
    ((12,11150001,11150003),120.78997039794922),
    ((13,11160001,11160002),270.0364990234375),
    ((13,11160001,11160003),268.69140625),
)
CHANT_CASES=(
    ((8,19107001,19107301),50.285194396972656),
    ((9,20005001,20005301),44.42181396484375),
    ((10,11115001,11115201),16.068016052246094),
    ((10,11115001,11115301),262.52947998046875),
    ((12,11150001,11150004),164.58995056152344),
    ((13,11160001,11160004),280.9333190917969),
)

class LiveBasicAttackMotionCoverageTests(unittest.TestCase):
    def fixture(self,career,root,skill,kind,routine):
        scope=(ACTOR,10001,'a'*32,0)
        native=dict(position=[10000,20000,500,0],physical_position=[10000.,20000.,1000.])
        phase=dict(root=root,skill=skill,kind=kind,flow=11,generation=7,ordinal=1,valid=True)
        packet=build_cast_visual_probe(skill,ACTOR,11,routine=routine,caster_direction=math.pi)
        entry=NS(actor=ACTOR,generation=7,scope=scope,handles=lambda sid:sid==root,
                 authorize=lambda raw:phase if raw==packet else None)
        movement=MovementState(ACTOR,(10000,20000,500,0));movement.sampled=True
        host=NS(c=NS(profile={'id':career},active=[NS(entry_skills=entry)],scene_ready=True,
                     npcs=NS(scene=scope[2]),movement=movement),
               mall=NS(actor=ACTOR),store=NS(state=NS(powers={0:(10,10)},
                     travel={'pending':None,'instance':None})),
               casts={(root,11):{'request':{'caster_direction':math.pi}}},
               terrain=NS(player_sample=lambda *args:native))
        return host,packet,phase,dict(scope=scope,position=(10000.,20000.,1000.,0))
    def assert_path(self,job,distance):
        self.assertEqual(job['distance'],distance)
        self.assertEqual(job['end'],(round(10000-distance),20000,500,0))
        _,_,_,tags=_cast_layout(job['packet']);self.assertIn(31,tags);self.assertNotIn(37,tags)
    def test_default_phases_append_exact_native_path(self):
        for key,distance in DEFAULT_CASES:
            with self.subTest(key=key),patch.dict(os.environ,{'TD_FAST_MOVEMENT':'1'}):
                h,p,phase,c=self.fixture(*key,'default',0x101);before=copy.deepcopy(h.store.state)
                job=prepare(h,p,phase,c);self.assertIsNotNone(job)
                self.assert_path(job,distance)
                self.assertEqual(h.store.state.powers,before.powers)
                self.assertEqual(h.store.state.travel,before.travel)
    def test_chant_phases_append_exact_native_path(self):
        for key,distance in CHANT_CASES:
            with self.subTest(key=key),patch.dict(os.environ,{'TD_FAST_MOVEMENT':'1'}):
                h,p,phase,c=self.fixture(*key,'open',0x21);before=copy.deepcopy(h.store.state)
                job=prepare(h,p,phase,c);self.assertIsNotNone(job)
                self.assert_path(job,distance)
                self.assertEqual(h.store.state.powers,before.powers)
                self.assertEqual(h.store.state.travel,before.travel)
    def test_chant_open_accepts_once_with_path(self):
        for key,distance in CHANT_CASES:
            with self.subTest(key=key),patch.dict(os.environ,{'TD_FAST_MOVEMENT':'1'}):
                h,p,phase,c=self.fixture(*key,'open',0x21)
                out=accept_open(h,p,phase,c);self.assertEqual(len(out),1)
                _,_,_,tags=_cast_layout(out[0]);self.assertIn(31,tags)
                self.assertEqual(accept_open(h,p,phase,c),[])
    def test_live_only_entries_do_not_force_offline_motion(self):
        for key,distance in DEFAULT_CASES:
            with self.subTest(key=key),patch.dict(os.environ,{'TD_FAST_MOVEMENT':'0'}):
                h,p,phase,c=self.fixture(*key,'default',0x101)
                self.assertIsNone(prepare(h,p,phase,c))
        for key,distance in CHANT_CASES:
            with self.subTest(key=key),patch.dict(os.environ,{'TD_FAST_MOVEMENT':'0'}):
                h,p,phase,c=self.fixture(*key,'open',0x21)
                self.assertIsNone(prepare(h,p,phase,c))

if __name__=='__main__':unittest.main()
