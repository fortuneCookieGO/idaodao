"""Real Peiyang cost table and fixed original per-rank attributes."""
import copy,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import native_xinfa
import xinfa_catalog as c
import xinfa_protocol as p
from additional_attributes import normalize_qianxiu
from xinfa_potential import (common_attributes,primary_attributes,primary_per_rank,
                             quote_reset,total_standard_potential)

class PotentialTests(unittest.TestCase):
    def state(self):
        return {'bag':{'2':{'id':501,'level':10,'exp':0,'cycle':0,'peiyang_value':100,
                           'primary':[9999]*8}},'pages':{'0':{'0':2}}}
    def test_original_fixed_primary_and_two_rank_costs(self):
        state=self.state();before=copy.deepcopy(state);role={'level':130}
        self.assertEqual(primary_per_rank(state['bag']['2']),[3,2,3,3,6,0,0,0])
        plan=native_xinfa.quote(role,state,{'mid':0x45a5,'position':2,'attribute':0},0)
        row=plan['progress']['bag']['2'];self.assertEqual(state,before)
        self.assertEqual(row['peiyang_value'],80)
        self.assertEqual(primary_attributes(row),[3,0,0,0,0,0,0,0])
        plan2=native_xinfa.quote(role,plan['progress'],{'mid':0x45a5,'position':2,'attribute':0},0)
        self.assertEqual(plan2['progress']['bag']['2']['peiyang_value'],20)
        self.assertEqual(c.effect_ids(plan2['progress'])['primary_by_slot']['0'],[6,0,0,0,0,0,0,0])
        with self.assertRaises(ValueError):native_xinfa.quote(role,plan2['progress'],{'mid':0x45a5,'position':2,'attribute':0},0)
        self.assertEqual(plan2['progress']['bag']['2']['peiyang_value'],20)
    def test_caps_new_groups_and_unknown_reject(self):
        for changes,axis in [({'primary_levels':[10,0,0,0,0,0,0,0]},0),
                             ({'primary_exp':[1,0,0,0,0,0,0,0]},0),
                             ({'id':599},0),({'awake_level':1},0),({},7)]:
            state=self.state();state['bag']['2'].update(changes);before=copy.deepcopy(state)
            with self.assertRaises(ValueError):native_xinfa.quote({'level':130},state,{'mid':0x45a5,'position':2,'attribute':axis},0)
            self.assertEqual(state,before)

class GroupedPotentialTests(unittest.TestCase):
    """522/523/525/526: XinFaAwakePeiyangNewTable five multi-attribute groups."""
    def state(self,**changes):
        row={'id':522,'level':0,'exp':0,'cycle':0,'awake_level':0,'is_awake':0,'peiyang_value':5000,
             'primary':[0]*8,'primary_levels':[0]*8,'primary_exp':[0]*8}
        row.update(changes)
        return {'bag':{'0':row},'pages':{'0':{'0':0}}}
    def quote(self,state,axis):
        return native_xinfa.quote({'level':130},state,{'mid':0x45a5,'position':0,'attribute':axis},0)
    def test_group_cost_rank_attributes_and_wire_positions(self):
        state=self.state();before=copy.deepcopy(state)
        self.assertEqual(c.potential_limits(522,0),[15]*5)
        self.assertEqual([c.potential_rank_exp(0,level) for level in (1,2,3)],[40,120,200])
        with self.assertRaises(ValueError):primary_per_rank(state['bag']['0'])
        plan=self.quote(state,0);row=plan['progress']['bag']['0']
        self.assertEqual(state,before)
        self.assertEqual((row['primary_levels'],row['peiyang_value']),([1,0,0,0,0,0,0,0],4960))
        self.assertEqual(primary_attributes(row),[0]*8)
        self.assertEqual(common_attributes(row),[('ESU_QXT_ATTR_WAIGONG_ATK_MAX',12.0),
            ('ESU_QXT_ATTR_WAIGONG_ATK_MIN',12.0),('ESU_QXT_ATTR_WAIGONG_DEF',10.0)])
        plan2=self.quote(plan['progress'],3);row2=plan2['progress']['bag']['0']
        self.assertEqual((row2['primary_levels'],row2['peiyang_value']),([1,0,0,1,0,0,0,0],4920))
        self.assertEqual(primary_attributes(row2),[0,0,0,0,0,90.0,0,0])
        # old_row mirrors the five saved ranks onto astAttr_pos[iPos,iLevel,iExp].
        self.assertEqual(c.potential_positions(row2),[{'position':axis,'level':level,'exp':0}
            for axis,level in enumerate([1,0,0,1,0])])
        self.assertEqual(len(p.old_row(row2)),122+12*5)
        self.assertEqual(c.potential_positions(dict(id=501)),[])
    def test_group_caps_partial_exp_and_rejections(self):
        for changes,axis in [({'primary_levels':[15,0,0,0,0,0,0,0]},0),
                             ({'primary_exp':[1,0,0,0,0,0,0,0]},0),
                             ({'primary_levels':[0,0,0,0,0,1,0,0]},0),
                             ({'primary_exp':[0,0,0,0,0,1,0,0]},0),
                             ({'peiyang_value':39},0),
                             ({'id':599},0),({'id':522,'awake_level':2},0)]:
            state=self.state();state['bag']['0'].update(changes);before=copy.deepcopy(state)
            with self.assertRaises(ValueError):self.quote(state,axis)
            self.assertEqual(state,before)
        row=dict(id=522,cycle=0,primary_levels=[1,0,2,0,0,0,0,0],primary_exp=[0]*8,peiyang_value=100)
        self.assertEqual(total_standard_potential(row),40+40+120+100)
        with self.assertRaises(ValueError):quote_reset({'bag_slots':68},{'bag':{'0':row}},{'position':0})
    def test_group_attributes_aggregate_into_fight_values(self):
        state=self.state(primary_levels=[1,0,1,1,0,0,0,0])
        row=state['bag']['0']
        effects=c.effect_ids(state)
        self.assertEqual(effects['primary_by_slot']['0'],[0,0,0,0,0,90.0,0,0])
        self.assertEqual([name for name,_ in effects['common_by_slot']['0']],
            ['ESU_QXT_ATTR_CRIT_RATE','ESU_QXT_ATTR_EVADE_RATE','ESU_QXT_ATTR_HIT_RATE',
             'ESU_QXT_ATTR_WAIGONG_ATK_MAX','ESU_QXT_ATTR_WAIGONG_ATK_MIN','ESU_QXT_ATTR_WAIGONG_DEF'])
        common=common_attributes(row)
        # 37/38/39 are the verified 0.001 rate cache fields;截断后 0.018->18、0.009->9.
        fight={index:value for index,value in enumerate(normalize_qianxiu(common,scale=1)['fight']) if value}
        self.assertEqual(fight,{7:12,8:12,10:10,37:18,38:18,39:9})
        self.assertEqual({i:v for i,v in enumerate(normalize_qianxiu(common,scale='0.7')['fight']) if v},
                         {7:8,8:8,10:7,37:12,38:12,39:6})
        from xinfa_attributes import attributes, sources
        self.assertEqual([source['source'] for source in sources(state,{})['sources']],
                         ['collection','cultivated_primary','cultivated_common'])
        self.assertEqual(attributes(state,{})['primary'],['0','0','0','0','0','90','0','0'])
        self.assertEqual(c.effect_ids(dict(state,bag={'0':dict(row,id=501,cycle=0,primary_levels=[1]+[0]*7)}))
                         ['common_by_slot'],{'0':[]})

    def test_v2_equipped_inherits_source_book_potential_attributes(self):
        from xinfa_attributes import attributes, sources
        row = {'id': 522, 'level': 0, 'exp': 0, 'cycle': 9, 'awake_level': 1, 'is_awake': 0,
               'peiyang_value': 5000, 'primary': [0]*8, 'primary_levels': [15, 15, 15, 15, 15, 0, 0, 0], 'primary_exp': [0]*8}
        v2_state = {
            'page': 0,
            'pages': {'0': {}},
            'pages_new': {'0': {'0': 5}},
            'bag': {'0': row},
            'new_bag': {'5': {'id': 2006, 'source_id': 522, 'source_position': 0, 'cycle': 0, 'bitmap': [], 'cw_ids': [], 'cw_efficiency': [], 'nx_attrs': [], 'nx_qualities': []}},
        }
        srcs = sources(v2_state, {})['sources']
        kinds = [s['source'] for s in srcs]
        self.assertIn('cultivated_primary', kinds)
        self.assertIn('cultivated_common', kinds)
        cp = next(s for s in srcs if s['source'] == 'cultivated_primary')
        self.assertEqual(cp['primary'][5], 1350.0)
        self.assertEqual(c.effect_ids(v2_state)['primary_by_slot']['0'][5], 1350.0)
        # Verify real Gongli & fight attributes increase when potential increases
        from native_growth_profile import cultivation_sources
        v2_zero = copy.deepcopy(v2_state)
        v2_zero['bag']['0']['primary_levels'] = [0]*8
        s_zero = cultivation_sources({'xinfa': v2_zero, 'jingmai': {}, 'jingwei': {}, 'longzhu': {}}, [], (), career=1)
        s_max = cultivation_sources({'xinfa': v2_state, 'jingmai': {}, 'jingwei': {}, 'longzhu': {}}, [], (), career=1)
        renjin_delta = sum(r['primary'][5] for r in s_max) - sum(r['primary'][5] for r in s_zero)
        waigong_delta = sum(r['fight'][7] for r in s_max) - sum(r['fight'][7] for r in s_zero)
        self.assertEqual(renjin_delta, 1350)
        self.assertEqual(waigong_delta, 390)

if __name__=='__main__':unittest.main()
