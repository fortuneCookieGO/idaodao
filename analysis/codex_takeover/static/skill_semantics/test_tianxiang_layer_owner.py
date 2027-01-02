"""Actual Entry rows and isolated temporary Store; no client or true save."""
from pathlib import Path
import copy,sys,unittest
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from static.combat import audit_normal_skill_routes as audit
from native_entry_runtime import _snapshot
import native_tianxiang_layer_owner as owner
import native_skill_buff_layers as layers

class TianxiangLayerOwnerTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):audit.fixture.RuntimeTests.setUpClass();cls.profile=audit.load_profiles(130)[7]
 def setUp(self):
  self.f=audit.RouteCase(self.profile);self.addCleanup(self.f.close);self.e=self.f.skills.entry_skills
  self.c=_snapshot(self.f.r,dict(spell=12101001,observe_only=True));self.c.update(root=12101001,flow=7,generation=1,phase=12101001,now=self.f.clock(),accepted=True,native_healing_stance=False)
  self.state=self.e.fresh_state(self.c['scope'])
 def ctx(self,root,serial,flow=7,skill=None,**kw):return dict(self.c,root=root,generation=serial,flow=flow,phase=skill or root,**kw)
 def action(self,op='tianxiang_heal_success',root=12101001,**kw):return dict(kind='delegate',owner='native_skill_buff_layers',operation=op,buff=125105,source_root=root,healing_stance=False,quoted_healed_amount=100,**kw)
 def grant(self,serial=1):
  self.e.generation=serial-1;c=self.ctx(12101001,serial);p=owner.prepare_grants(self.e,[self.action()],self.state,c,self.e.serial+3);owner.validate(p,self.e,self.state,c)
  self.state=owner.materialize(self.state,p);self.e.generation=serial;self.e.serial=p.after_serial;return p
 def callback(self,root=12107001,skill=None):
  row=self.e.rows[skill or root]
  op=next(o for f in row['functions']['CostExtraFunc']['frames']for o in f['operations']if o['operation_name']=='DelBuffLayer'and any(a['value']=='125105'for a in o['arguments']))
  return row,op
 def consume(self,serial,root=12107001,skill=None,flow=7):
  self.e.generation=serial;row,op=self.callback(root,skill);c=self.ctx(root,serial,flow,skill);before=copy.deepcopy(self.e.state)
  self.assertTrue(owner.consume_original_callback(self.e,row,op,self.state,c));self.assertEqual(self.e.state,before);return c
 def test_grant_detached_set2_twelve_seconds_serial_continuation_no_wire(self):
  before=copy.deepcopy((self.e.state,self.e.serial,self.state));c=self.ctx(12101001,1);p=owner.prepare_grants(self.e,[dict(kind='unused'),self.action()],self.state,c,self.e.serial+4)
  self.assertEqual((self.e.state,self.e.serial,self.state),before);self.assertEqual(p.handled_indices,(1,));self.assertEqual(p.after_serial,self.e.serial+5);self.assertEqual(p.packets,())
  r=p.state['buffs'][str(self.e.actor)]['125105'];self.assertEqual(r['layers'],2);self.assertEqual(r['until'],self.f.clock()+12);self.assertFalse(r['native']);self.assertFalse(r['definition_captured'])
 def test_two_attacks_consume_two_to_one_to_zero_and_third_no_bonus(self):
  self.grant();c=self.consume(2);self.assertEqual(self.state['buffs'][str(self.e.actor)]['125105']['layers'],1);self.assertEqual(owner.damage_factor(self.e,self.state,c),1.23)
  c=self.consume(3);self.assertNotIn('125105',self.state['buffs'][str(self.e.actor)]);self.assertEqual(owner.damage_factor(self.e,self.state,c),1.23)
  c=self.consume(4);self.assertEqual(owner.damage_factor(self.e,self.state,c),1.)
 def test_actual_three_callback_stages_same_cast_consume_once_all_damage_bonus(self):
  self.grant();self.e.generation=2
  for skill in(12112101,12112201,12112301):
   c=self.consume(2,12112001,skill);self.assertEqual(self.state['buffs'][str(self.e.actor)]['125105']['layers'],1);self.assertEqual(owner.damage_factor(self.e,self.state,c),1.23)
 def test_all_eight_real_callback_pairs_and_flags(self):
  for root,skill in sorted(layers.ATTACK_PAIRS):
   state=copy.deepcopy(self.state);self.e.generation=1;row,op=self.callback(root,skill);c=self.ctx(root,1,skill=skill)
   self.assertTrue(owner.consume_original_callback(self.e,row,op,state,c));self.assertEqual(owner.damage_factor(self.e,state,c),1.)
 def test_no_stack_cast_receipt_never_consumes_later_grant(self):
  old=self.consume(1);self.assertEqual(owner.damage_factor(self.e,self.state,old),1.)
  self.grant(2);before=copy.deepcopy(self.state);row,op=self.callback();self.assertTrue(owner.consume_original_callback(self.e,row,op,self.state,old));self.assertEqual(self.state,before);self.assertEqual(self.state['buffs'][str(self.e.actor)]['125105']['layers'],2)
 def test_later_grant_not_consumed_by_duplicate_old_cast_with_old_flow(self):
  self.grant();old=self.consume(2);self.grant(3);before=copy.deepcopy(self.state);row,op=self.callback();owner.consume_original_callback(self.e,row,op,self.state,old);self.assertEqual(self.state,before)
  self.e.generation=4;self.assertEqual(owner.damage_factor(self.e,self.state,old),1.)
 def test_grant_same_cast_repeat_no_new_serial_no_stacking(self):
  p=self.grant();c=self.ctx(12101001,1);again=owner.prepare_grants(self.e,[self.action(),self.action()],self.state,c,self.e.serial)
  self.assertEqual(again.after_serial,self.e.serial);self.assertEqual(again.state,self.state);self.assertEqual(again.handled_indices,(0,1))
 def test_umbrella_selected_wuqu_set5_local5sec_and_requires_real_group_selection(self):
  c=self.ctx(12109001,1);a=self.action('tianxiang_umbrella_wuqu',12109001)
  with self.assertRaises(ValueError):owner.prepare_grants(self.e,[a],self.state,c,self.e.serial)
  self.e.profile=copy.deepcopy(self.e.profile);self.e.profile['_knack_deco_groups']=[12109001];self.e.profile['deco_ids']=[*self.e.profile.get('deco_ids',()),12109001]
  p=owner.prepare_grants(self.e,[a],self.state,c,self.e.serial);r=p.state['buffs'][str(self.e.actor)]['125105'];self.assertEqual(r['layers'],5);self.assertEqual(r['until'],self.f.clock()+5);self.assertIn('not-in-original-description',r['lifetime_policy'])
 def test_no_heal_no_stance_no_accepted_and_wrong_source_grants_reject(self):
  for change in(dict(quoted_healed_amount=0),dict(quoted_healed_amount=-1),dict(quoted_healed_amount=True),dict(healing_stance=True),dict(source_root=12109001)):
   a=self.action();a.update(change)
   with self.assertRaises(ValueError):owner.prepare_grants(self.e,[a],self.state,self.c,self.e.serial)
  with self.assertRaises(ValueError):owner.prepare_grants(self.e,[self.action()],self.state,dict(self.c,accepted=False),self.e.serial)
  state=copy.deepcopy(self.state);state['buffs'][str(self.e.actor)]={'121180':dict(until=self.f.clock()+10)}
  with self.assertRaises(ValueError):owner.prepare_grants(self.e,[self.action()],state,self.c,self.e.serial)
 def test_forged_op_flags_actual_skill_and_wholebuff_delete_never_accepted(self):
  self.grant();row,op=self.callback();c=self.ctx(12107001,2);self.e.generation=2
  bad=copy.deepcopy(op);bad['arguments'][1]['value']='2'
  with self.assertRaises(ValueError):owner.consume_original_callback(self.e,row,bad,self.state,c)
  bad=copy.deepcopy(op);bad['arguments'][1]['flag']=1
  with self.assertRaises(ValueError):owner.consume_original_callback(self.e,row,bad,self.state,c)
  with self.assertRaises(ValueError):owner.consume_original_callback(self.e,row,op,self.state,dict(c,phase=12108001))
  other=copy.deepcopy(op);other['operation_name']='ClearBuff';before=copy.deepcopy(self.state);self.assertFalse(owner.consume_original_callback(self.e,row,other,self.state,c));self.assertEqual(self.state,before)
 def test_new_role_scene_reset_expired_buff_and_bonus_do_not_leak(self):
  self.grant();c=self.consume(2);foreign=dict(c,scope=(self.e.actor,self.c['scope'][1],'b'*32,self.c['scope'][3]));self.assertEqual(owner.damage_factor(self.e,self.state,foreign),1.)
  self.f.clock.advance(30);self.assertEqual(owner.damage_factor(self.e,self.state,dict(c,now=self.f.clock())),1.)
  fresh=self.e.fresh_state((self.e.actor,999,'new',0));self.assertEqual(owner.damage_factor(self.e,fresh,c),1.)
  self.e.actor+=1
  with self.assertRaises(ValueError):owner.damage_factor(self.e,self.state,c)
 def test_expired_stack_not_consumed_no_bonus(self):
  self.grant();self.f.clock.advance(12.01);self.c['now']=self.f.clock();c=self.consume(2);self.assertEqual(owner.damage_factor(self.e,self.state,c),1.)
 def test_allocator_and_global_entry_generation_not_client_flow(self):
  for value in(-1,self.e.serial-1,self.e.serial+8192,self.e.serial+8193,True):
   with self.assertRaises(ValueError):owner.prepare_grants(self.e,[self.action()],self.state,self.c,value)
  with self.assertRaises(ValueError):owner.prepare_grants(self.e,[self.action()],self.state,dict(self.c,generation=None),self.e.serial)
  with self.assertRaises(ValueError):owner.prepare_grants(self.e,[self.action()],self.state,dict(self.c,cast_serial=7),self.e.serial)
  c=dict(self.c,flow=65000);p=owner.prepare_grants(self.e,[self.action()],self.state,c,self.e.serial);self.assertEqual(p.state['_skill_buff_layers']['high_water'],1)
 def test_native_or_unknown_existing_instance_not_overwritten_as_local(self):
  self.grant();self.state['buffs'][str(self.e.actor)]['125105']['native']=True
  with self.assertRaises(ValueError):self.consume(2)
 def test_validate_rejects_actual_allocator_profile_state_or_proposal_mutation(self):
  for mode in('serial','profile','state','proposal'):
   c=self.ctx(12101001,1);p=owner.prepare_grants(self.e,[self.action()],self.state,c,self.e.serial)
   if mode=='serial':self.e.serial+=1
   elif mode=='profile':self.e.profile=copy.deepcopy(self.e.profile);self.e.profile['level']+=1
   elif mode=='state':self.e.state={'changed':True}
   else:p.state['bad']=True
   with self.assertRaises(ValueError):owner.validate(p,self.e,self.state,c)
   # Restore each source for the next independently prepared case.
   self.e=self.f.skills.entry_skills;self.e.serial=p.before_serial;self.e.profile=copy.deepcopy(self.profile);self.e.state=copy.deepcopy(p.controller_before)
 def test_consumption_rejects_actual_controller_state_instead_of_draft(self):
  self.grant();self.e.state=self.state;row,op=self.callback()
  with self.assertRaises(ValueError):owner.consume_original_callback(self.e,row,op,self.state,self.ctx(12107001,2))

 def route_real_sushou(self,*,fail=False,full=False):
  e=self.e;f=self.f;e.profile['_description_semantics_enabled']=True;e._refresh_resources()
  state=copy.deepcopy(f.store.state);maximum=state.powers[0][1];state.powers[0]=(maximum if full else maximum//2,maximum);f.store._commit(state);f.effect.powers.update(state.powers)
  original=owner.prepare_grants;captured=[]
  def capture(*args,**kw):
   q=original(*args,**kw);captured.append(q);return q
  before=copy.deepcopy((e.state,e.serial,e.generation,f.store.state,f.effect.powers));disk=f.store.path.read_bytes()
  with patch.object(owner,'prepare_grants',side_effect=capture):
   if fail:
    with patch.object(f.store,'_commit',side_effect=OSError('isolated save failure')):f.route(12101001,991)
   else:f.route(12101001,991)
  return before,disk,captured
 def test_actual_entry_sushou_charges20_once_heals_grants_and_repeat_flow_does_not_charge(self):
  before,disk,quotes=self.route_real_sushou();e=self.e;f=self.f
  self.assertTrue(e.last_result['accepted'],e.last_result);self.assertEqual(f.effect.powers[9][0],before[4][9][0]-20);self.assertGreater(f.store.state.powers[0][0],before[3].powers[0][0])
  self.assertEqual(e.state['buffs'][str(e.actor)]['125105']['layers'],2);self.assertEqual(len(quotes),1)
  saved=copy.deepcopy((f.store.state,e.state,e.serial,f.effect.powers));f.route(12101001,991);self.assertEqual((f.store.state,e.state,e.serial,f.effect.powers),saved)
 def test_actual_entry_grant_io_failure_installs_neither_stack_resource_cost_nor_serial(self):
  before,disk,quotes=self.route_real_sushou(fail=True);self.assertFalse(self.e.last_result['accepted']);self.assertTrue(quotes)
  self.assertEqual((self.e.state,self.e.serial,self.e.generation,self.f.store.state,self.f.effect.powers),before);self.assertEqual(self.f.store.path.read_bytes(),disk)
 def test_actual_entry_full_hp_has_no_positive_heal_and_no_free_layer_grant(self):
  before,disk,quotes=self.route_real_sushou(full=True);self.assertTrue(self.e.last_result['accepted']);self.assertEqual(self.f.effect.powers[9][0],before[4][9][0]-20)
  self.assertFalse(self.e.state['buffs'].get(str(self.e.actor),{}).get('125105'));self.assertEqual(quotes[-1].handled_indices,())
 def test_actual_entry_original_attack_cost_hook_consumes_one_not_wholebuff(self):
  self.route_real_sushou();e=self.e;f=self.f
  f.clock.advance(1);self.c['now']=f.clock()
  f.route(12107001,992)
  self.assertTrue(e.last_result['accepted'],e.last_result);self.assertEqual(e.state['buffs'][str(e.actor)]['125105']['layers'],1)
  ctx=dict(self.c,root=12107001,flow=992,generation=e.generation,phase=12107101)
  self.assertEqual(owner.damage_factor(e,e.state,ctx),1.23)
 def test_materialize_preserves_disjoint_other_owner_and_rejects_conflicting_layers(self):
  p=owner.prepare_grants(self.e,[self.action()],self.state,self.c,self.e.serial);current=copy.deepcopy(self.state);current['another_ns']={'hit':3}
  self.assertEqual(owner.materialize(current,p)['another_ns'],{'hit':3})
  current['buffs'][str(self.e.actor)]={'125105':dict(layers=4)}
  with self.assertRaises(ValueError):owner.materialize(current,p)

if __name__=='__main__':unittest.main()
