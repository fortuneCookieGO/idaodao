from pathlib import Path
import copy,sys,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from jingmai_catalog import quote,initial

class GateTests(unittest.TestCase):
 def test_runtime_loaded_editor_deleted_topology_is_live(self):
  from jingmai_catalog import node_tables,attributes
  levels,topology=node_tables()
  self.assertEqual(len(topology),146)
  self.assertEqual(topology[1,0]['m_bDeleted'],'true')
  def command(pos):return dict(action='upgrade',type=0,channel=1,position=pos,cost_bag=0,cost_position=0)
  root=quote(dict(level=110),{},command(0),0)
  child=quote(dict(level=110),root['progress'],command(5),0)
  self.assertEqual(child['costs'],{'xiuwei':5000})
  self.assertEqual(attributes(child['progress']),{'m_nShenfa':'6'})
 def test_page_actions_preserve_independent_gem_pages(self):
  before=dict(pages=['甲','乙'],page=0,selections=[[],[]])
  out=quote(dict(level=110),before,dict(action='page_switch',type=0,page=1),0)
  self.assertEqual(out['progress']['page'],1);self.assertEqual(before['page'],0)
  named=quote(dict(level=110),out['progress'],dict(action='page_name',type=0,page=1,name='丙'),0)
  self.assertEqual(named['progress']['pages'],['甲','丙'])
  with self.assertRaises(ValueError):quote(dict(level=110),before,dict(action='page_switch',type=1,page=0),0)
  with self.assertRaises(ValueError):quote(dict(level=110),before,dict(action='page_switch',type=0,page=2),0)
 def test_real_captured_first_node_cost_and_limit(self):
  from jingmai_protocol import decode_request
  from jingmai_catalog import attributes
  raw=bytes.fromhex('000000220000458c0000000000026e7600010000034fa0330000458c000300000000')
  command=decode_request(0x458c,raw,int.from_bytes(raw[16:24],'big'))
  before={};result=quote({'level':110},before,command,0)
  self.assertEqual(result['costs'],{'xiuwei':1});self.assertEqual(result['source']['node_id'],4441182)
  self.assertEqual(result['progress']['nodes'],[dict(channel=3,position=0,level=1)])
  self.assertEqual(attributes(result['progress']),{});self.assertEqual(before,{})
  with self.assertRaises(ValueError):quote({'level':110},result['progress'],command,0)
 def test_original_level_gates_and_no_implicit_unlock(self):
  state={};before=copy.deepcopy(state)
  with self.assertRaises(ValueError):quote({'level':72},state,{'action':'unlock','value':200},0)
  result=quote({'level':73},state,{'action':'unlock','value':200},0)
  self.assertEqual(result['progress'],{'unlocked_locks':[200],'unlocked_slots':[1]})
  self.assertEqual(state,before);self.assertEqual(result['costs'],{})
  with self.assertRaises(ValueError):quote({'level':80},state,{'action':'unlock','value':203},0)
  self.assertEqual(quote({'level':81},state,{'action':'unlock','value':203},0)['progress']['unlocked_slots'],[4])
 def test_unknown_quest_gates_and_repeat_refused(self):
  with self.assertRaises(ValueError):quote({'level':110},{},{'action':'unlock','value':1},0)
  state={'unlocked_locks':[200],'unlocked_slots':[1]}
  with self.assertRaises(ValueError):quote({'level':110},state,{'action':'unlock','value':200},0)
 def test_all_original_level_gated_gem_locks_unlock_without_changing_heart_slots(self):
  from jingmai_catalog import gem_slot_locks,lock_rows
  self.assertEqual(len(gem_slot_locks()),36)
  state={'unlocked_locks':[200],'unlocked_slots':[1]}
  for lock_id in sorted(gem_slot_locks().values()):
   result=quote({'level':130},state,{'action':'unlock','value':lock_id},0)
   self.assertEqual(result['costs'],{})
   self.assertEqual(result['progress']['unlocked_slots'],[1])
   self.assertNotIn(lock_id,state['unlocked_locks'])
   state=result['progress']
  self.assertEqual(state['unlocked_locks'],[200,*range(245,281)])
  self.assertEqual({lock_rows()[i]['m_nCondParam1'] for i in range(269,281)},{'120'})
 def test_each_gem_lock_obeys_its_original_level_boundary(self):
  from jingmai_catalog import gem_slot_locks,lock_rows
  for lock_id in gem_slot_locks().values():
   gate=int(lock_rows()[lock_id]['m_nCondParam1'])
   with self.subTest(lock_id=lock_id):
    before={}
    with self.assertRaises(ValueError):quote({'level':gate-1},before,{'action':'unlock','value':lock_id},0)
    self.assertEqual(before,{})
    out=quote({'level':gate},before,{'action':'unlock','value':lock_id},0)
    self.assertEqual(out['progress'],{'unlocked_locks':[lock_id]})
 def test_initial_has_native_positive_unlock_bits(self):
  before={'unlocked_locks':[200]}
  packets=initial(17,before);p=packets[0]
  self.assertEqual([int.from_bytes(r[4:8],'big') for r in packets],[0x4589,0x1d79])
  self.assertEqual(packets[1][12:],bytes.fromhex('0000000100000001'))
  self.assertEqual(before,{'unlocked_locks':[200]})
  # Header12,error4,dual1,cur1,num1,name4+UTF8(9)+NUL1,recycle4,mist16.
  offset=12+5+2+4+len('经脉一'.encode())+1+4+16
  self.assertEqual(p[offset+24],128)
 def test_new_character_gem_locks_are_derived_but_use_keeps_level_gate(self):
  from jingmai_catalog import gem_slot_locks,initial_gem_unlocked_locks,require_gem_slot_unlocked
  locks=initial_gem_unlocked_locks()
  self.assertEqual(locks,tuple(sorted(gem_slot_locks().values())))
  self.assertEqual(len(locks),36)
  self.assertTrue(all(lock_id not in (200,201,202,203) for lock_id in locks))
  progress={'unlocked_locks':list(locks)}
  with self.assertRaisesRegex(ValueError,'角色等级须达到70级'):
   require_gem_slot_unlocked({'level':1},progress,3,1)
  require_gem_slot_unlocked({'level':70},progress,3,1)
  packets=initial(17,progress);p=packets[0]
  self.assertEqual([int.from_bytes(r[4:8],'big') for r in packets],[0x4589,0x1d79])
  offset=12+5+2+4+len('经脉一'.encode())+1+4+16
  mask=p[offset:offset+160]
  for lock_id in locks:
   bit=lock_id-1
   self.assertTrue(mask[bit//8]&(1<<(bit%8)),lock_id)
  bit=200-1
  self.assertFalse(mask[bit//8]&(1<<(bit%8)))
if __name__=='__main__':unittest.main()
