import copy,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from xinfa_exchange import quote

class ExchangeTests(unittest.TestCase):
 def test_original_book_cost_uses_selected_guid(self):
  progress={'bag':{'0':{'id':501,'level':0,'exp':0,'cycle':0}}}
  role={'level':130,'inventory':[{'template_id':6304,'guid':77,'position':3,'container':2,'count':2,'subtype':0,'flags':1}]}
  req={'position':0,'item_id':6304,'items':[{'position':3,'count':2}],'sheet_id':0,'sheets':[],'materials':[]}
  old=copy.deepcopy(progress);q=quote(role,progress,req,0)
  self.assertEqual(q['progress']['bag']['0']['peiyang_value'],200)
  self.assertEqual(q['consumes'],[{'guid':77,'count':2}])
  self.assertEqual(q['materials'],[]);self.assertEqual(progress,old)
  for change in ({'items':[{'position':3,'count':3}]},{'item_id':6333},{'sheet_id':150261},{'items':[{'position':3,'count':1},{'position':3,'count':1}]}):
   with self.assertRaises(ValueError):quote(role,progress,dict(req,**change),0)
  self.assertEqual(progress,old)

 def test_canye_sheet_combined_and_material_exchange(self):
  progress={'bag':{'0':{'id':522,'level':0,'exp':0,'cycle':9,'awake_level':1,'peiyang_value':5000}}}
  role={'level':130,'inventory':[
   {'template_id':16339,'guid':101,'position':18,'container':2,'count':5,'subtype':0,'flags':1},
   {'template_id':6339,'guid':102,'position':19,'container':2,'count':1,'subtype':0,'flags':1},
  ]}
  # 仅使用残页 (sheet_id + sheets) 潜修兑换：每张《裂宇流星》残页 +50 潜修值
  q1=quote(role,progress,{'mid':0x459f,'position':0,'item_id':0,'items':[],'sheet_id':16339,'sheets':[{'position':18,'count':3}],'materials':[]},0)
  self.assertEqual(q1['progress']['bag']['0']['peiyang_value'],5150)
  self.assertEqual(q1['consumes'],[{'guid':101,'count':3}])
  # 整本 + 残页同包提交
  q2=quote(role,progress,{'mid':0x459f,'position':0,'item_id':6339,'items':[{'position':19,'count':1}],'sheet_id':16339,'sheets':[{'position':18,'count':2}],'materials':[]},0)
  self.assertEqual(q2['progress']['bag']['0']['peiyang_value'],10100)
  self.assertEqual(q2['consumes'],[{'guid':102,'count':1},{'guid':101,'count':2}])
  # 辅助材料 (materials) 兑换通用潜修材料 150245 (+10)
  p501={'bag':{'0':{'id':501,'level':0,'exp':0,'cycle':0,'peiyang_value':0}}}
  r501={'level':130,'inventory':[{'template_id':150245,'guid':201,'position':5,'container':2,'count':4,'subtype':0,'flags':1}]}
  q3=quote(r501,p501,{'mid':0x459f,'position':0,'item_id':0,'items':[],'sheet_id':0,'sheets':[],'materials':[{'position':5,'count':4}]},0)
  self.assertEqual(q3['progress']['bag']['0']['peiyang_value'],40)
  # ONLY_BEFORE 书/残页在突破前允许、突破后拒绝
  p401={'bag':{'0':{'id':401,'level':0,'exp':0,'cycle':0,'awake_level':0,'peiyang_value':0}}}
  r401={'level':130,'inventory':[{'template_id':6301,'guid':301,'position':2,'container':2,'count':1,'subtype':0,'flags':1}]}
  q4=quote(r401,p401,{'mid':0x459f,'position':0,'item_id':6301,'items':[{'position':2,'count':1}],'sheet_id':0,'sheets':[],'materials':[]},0)
  self.assertEqual(q4['progress']['bag']['0']['peiyang_value'],20)
  p401_aw={'bag':{'0':{'id':401,'level':0,'exp':0,'cycle':9,'awake_level':1,'peiyang_value':0}}}
  with self.assertRaises(ValueError):
   quote(r401,p401_aw,{'mid':0x459f,'position':0,'item_id':6301,'items':[{'position':2,'count':1}],'sheet_id':0,'sheets':[],'materials':[]},0)
if __name__=='__main__':unittest.main()
