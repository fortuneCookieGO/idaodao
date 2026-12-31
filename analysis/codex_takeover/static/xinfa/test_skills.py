import copy,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from xinfa_items import quote_learn_item
from xinfa_skills import quote,cost_rows,metadata
from xinfa_catalog import rows

class SkillTests(unittest.TestCase):
 def test_all_original_skill_costs_and_identity_present(self):
  ids={int(r['m_nSkillID']) for r in rows('XinFaSkillTable')}
  self.assertEqual(len(ids),348)
  self.assertFalse(ids-set(cost_rows()));self.assertFalse(ids-set(metadata()))
 def test_exact_paid_first_rank_and_original_reset_credit(self):
  p=quote_learn_item({'level':130},{},6304)['progress'];old=copy.deepcopy(p)
  q=quote({'level':130},p,{'position':0,'skill_id':19000031},0)
  self.assertEqual(q['costs'],{'xiuwei':30000})
  self.assertEqual(q['skills'],[19000031]);self.assertEqual(p,old)
  p['reset_xiuwei']=10000
  q=quote({'level':130},p,{'position':0,'skill_id':19000031},0)
  self.assertEqual(q['costs'],{'xiuwei':20000})
  self.assertEqual(q['progress']['reset_xiuwei'],0)
  self.assertEqual(p['reset_xiuwei'],10000)
  with self.assertRaises(ValueError):quote({'level':130},q['progress'],{'position':0,'skill_id':19000031},0)
  with self.assertRaises(ValueError):quote({'level':130},q['progress'],{'position':0,'skill_id':19000032},0)
  q['progress']['bag']['0']['cycle']=1
  r=quote({'level':130},q['progress'],{'position':0,'skill_id':19000032},0)
  self.assertEqual(r['costs'],{'xiuwei':90000})
  self.assertEqual(r['progress']['bag']['0']['skills'],[19000032])
 def test_unknown_wrong_book_level_and_rank_rejected(self):
  p=quote_learn_item({'level':130},{},6304)['progress'];old=copy.deepcopy(p)
  for level,sid in [(30,19000031),(130,19000011),(130,19000033),(130,1)]:
   with self.assertRaises(ValueError):quote({'level':level},p,{'position':0,'skill_id':sid},0)
  self.assertEqual(p,old)
 def test_v2_equipped_exposes_both_source_and_chengwu_skills(self):
  from xinfa_skills import equipped_skills
  prog={
   'page':0,'pages':{'0':{}},
   'pages_new':{'0':{'1':47,'2':81,'3':15,'4':22}},
   'bag':{
    '37':{'id':525,'skills':[19002510]},
    '36':{'id':526,'skills':[19002710]},
    '38':{'id':523,'skills':[19002310]},
    '41':{'id':519,'skills':[19000410]},
   },
   'new_bag':{
    '47':{'id':2009,'source_id':525,'source_position':37,'cw_ids':[517],'cw_efficiency':[4]},
    '81':{'id':2010,'source_id':526,'source_position':36,'cw_ids':[520],'cw_efficiency':[4]},
    '15':{'id':2007,'source_id':523,'source_position':38,'cw_ids':[516],'cw_efficiency':[4]},
    '22':{'id':2004,'source_id':519,'source_position':41,'cw_ids':[518],'cw_efficiency':[4]},
   },
  }
  sks=equipped_skills(prog)
  for expected in (19002510,19002710,19002310,19000410,190004404,190004204,190004304,190004504):
   self.assertIn(expected,sks)
if __name__=='__main__':unittest.main()
