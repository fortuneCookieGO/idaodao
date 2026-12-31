"""Versioned, opt-in OFFLINE combat reconstruction; never official arithmetic.

Pure quotes only: no MP/CD deductions, packets, persistence or live mutations.
Caller owns accepted-cast checks, map/instance identity, flow deduplication,
resource preflight/commit, atomic HP/dingli compare-and-set and native feedback.
All coordinates are physical XYZ in ONE unit system (wire player Z is already
converted by caller). All rate inputs are fractions, crit damage a multiplier.
The original 37..44 cache uses .001 fractions; XML .0001 is NOT used here.
"""
from dataclasses import dataclass,field,replace
from collections import OrderedDict
from collections.abc import Mapping
import copy,math,os,pickle,random,struct
from static.combat.damage_plans import catalog as original_catalog

POLICY='offline-dungeon-combat-v1'
INT32_MAX=2**31-1
# 离线递减收益参数，领先240点时获得160%至200%区间的一半提升。
TOWN_CRIT_HALF_GAIN_POINTS=240.
BASIC_NPC_SKILLS={10105649:62105,10105653:61001,10105666:66601}
TYPE_WIRES={1:(17,18),2:(19,20),3:(21,22),4:(23,24),5:(25,26),6:(27,28),
            7:(29,30),8:(31,32),9:(33,34),10:(35,36),11:(129,130),12:(150,151),
            13:(154,155),14:(157,158),15:(165,166)}
TYPE_NPC_NAMES={1:'KNIFE',2:'ROD',3:'SWORD',4:'FIST',5:'HIDWEAPON',6:'POISON',
                7:'MELODY',8:'VIRTAL',11:'MAGIC',12:'BEADS',13:'DUAL_BLADE',14:'WHIP'}
DIFFERENCES=(
    'Offline arithmetic and probabilities; official battle calculator not recovered.',
    'Boss attacks keep authored hit rate without an additional lower-level accuracy penalty.',
    'LifeDamageParam preserved as evidence but not assigned an invented attack coefficient.',
    'One offline hit per resolved leaf; original animation frames/hit timing not reproduced.',
    'Selected hostile target and original scalar reach; cones, area fanout and LOS not reconstructed.',
    'Conditional/unknown Logic effects, buffs and movement stay upstream; only exact unconditional CastSkill edges are followed.',
    'Original declared small combos may aggregate once; accepted resolved_spell/branch takes precedence over variants.',
    'DamageBalanceTable is not applied; its original scene applicability remains unknown.',
)

class DamageRejected(ValueError):
    def __init__(self,code):self.code=code;super().__init__(code)

def _num(v,name,maximum=1e15):
    if type(v) not in (int,float) or not math.isfinite(v) or not 0<=v<=maximum:raise DamageRejected('invalid_'+name)
    return float(v)
def _integer(v,name,lo=0,hi=INT32_MAX):
    if type(v) is not int or not lo<=v<=hi:raise DamageRejected('invalid_'+name)
    return v
def _clip(lo,hi,x):return max(lo,min(hi,x))
def _position(p):
    if isinstance(p,Mapping):p=tuple(p.get(k) for k in ('x','y','z','layer'))
    if not isinstance(p,(tuple,list)) or len(p)!=4:raise DamageRejected('unresolved_position')
    for v in p[:3]:
        if type(v) not in (int,float) or not math.isfinite(v) or abs(v)>INT32_MAX:raise DamageRejected('invalid_position')
    _integer(p[3],'layer',0,255)
    return tuple(p)

@dataclass(frozen=True)
class CombatStats:
    external_attack:tuple=(0,0)
    internal_attack:tuple=(0,0)
    typed_attack:Mapping=field(default_factory=dict)
    external_defense:float=0
    internal_defense:float=0
    typed_defense:Mapping=field(default_factory=dict)
    hit_rate:float=1
    block_rate:float=0
    evasion_rate:float=0
    crit_rate:float=0
    tenacity:float=0
    crit_damage:float=1.5
    crit_resist:float=0
    block_absorb:float=.5
    dingli_absorb:float=0
    fengmang_attack:float=0
    fengmang_defense:float=0
    gongli:float=0
    extra_attack:tuple=(0,0)
    damage_enhance_level:float=0
    external_avoid_level:float=0
    internal_avoid_level:float=0
    extra_defense:float=0
    extra_level:float=0
    town_crit_points:float=0
    weather_attack_bonus:float=0
    def __post_init__(self):
        for name in ('external_attack','internal_attack','extra_attack'):
            pair=getattr(self,name)
            if not isinstance(pair,(tuple,list)) or len(pair)!=2:raise DamageRejected('invalid_'+name)
            for v in pair:_num(v,name,INT32_MAX)
            if pair[0]>pair[1]:raise DamageRejected('invalid_'+name)
        for name in ('typed_attack','typed_defense'):
            rows=getattr(self,name)
            if not isinstance(rows,Mapping):raise DamageRejected('invalid_'+name)
            for k,v in rows.items():_integer(k,'damage_type',1,15);_num(v,name,INT32_MAX)
        for name in ('external_defense','internal_defense','weather_attack_bonus','hit_rate','block_rate','evasion_rate','crit_rate','tenacity','crit_damage','crit_resist','fengmang_attack','fengmang_defense','gongli'):_num(getattr(self,name),name,INT32_MAX)
        for name in ('block_absorb','dingli_absorb'):_num(getattr(self,name),name,1)
        for name in ('damage_enhance_level','external_avoid_level','internal_avoid_level','extra_defense','extra_level','town_crit_points'):_num(getattr(self,name),name)

@dataclass(frozen=True)
class Combatant:
    actor_id:int
    kind:str
    hp:int
    max_hp:int
    dingli:int=0
    max_dingli:int=0
    level:int=1
    position:tuple=(0,0,0,0)
    stats:CombatStats=field(default_factory=CombatStats)
    enemy:bool=True
    visible:bool=True
    alive:bool=True
    learned_skills:tuple=()
    branches:Mapping=field(default_factory=dict,repr=False,compare=False)
    skill_catalog:Mapping|None=field(default=None,repr=False,compare=False)
    adapter_notes:tuple=()
    hp_damage_multiplier:float=1.
    hp_floor:int=0
    damage_bonus_from_actor:tuple=()
    rear_dingli_facing:float|None=None
    broken_dingli_multiplier:float=1.25
    attack_source_actor:int|None=None
    dingli_locked:bool=False
    cannot_block_until:float=0.
    outgoing_hp_multiplier:float=1.
    fybattle_outgoing_npc_multiplier:float=1.
    fybattle_outgoing_player_multiplier:float=1.
    fybattle_incoming_npc_multiplier:float=1.
    fybattle_incoming_player_multiplier:float=1.
    fybattle_damage_proc:bool=False
    xinfa_combat_mods:Mapping|None=field(default=None,repr=False,compare=False)
    def __post_init__(self):
        if self.kind not in ('player','npc','puppet'):raise DamageRejected('invalid_kind')
        _integer(self.actor_id,'actor_id',1,2**64-1)
        if(self.kind=='puppet'and self.actor_id>>48!=0x1f)or(self.kind!='puppet'and((self.actor_id>>48)&15)!=(1 if self.kind=='player'else 2)):raise DamageRejected('actor_kind_mismatch')
        _integer(self.max_hp,'maximum_hp',1);_integer(self.hp,'hp',0,self.max_hp)
        _integer(self.max_dingli,'maximum_dingli');_integer(self.dingli,'dingli',0,self.max_dingli)
        _integer(self.level,'level',1,1000);_position(self.position)
        if not isinstance(self.stats,CombatStats):raise DamageRejected('invalid_stats')
        _num(self.hp_damage_multiplier,'hp_damage_multiplier',1000)
        _num(self.outgoing_hp_multiplier,'outgoing_hp_multiplier',1000)
        for name in ('fybattle_outgoing_npc_multiplier','fybattle_outgoing_player_multiplier',
                     'fybattle_incoming_npc_multiplier','fybattle_incoming_player_multiplier'):
            _num(getattr(self,name),name,10)
        if type(self.fybattle_damage_proc)is not bool:raise DamageRejected('invalid_fybattle_damage_proc')
        _integer(self.hp_floor,'hp_floor',0,self.max_hp)
        if type(self.dingli_locked)is not bool:raise DamageRejected('invalid_dingli_locked')
        _num(self.cannot_block_until,'cannot_block_until')
        _num(self.broken_dingli_multiplier,'broken_dingli_multiplier',1000)
        if self.attack_source_actor is not None:_integer(self.attack_source_actor,'attack_source_actor',0,2**64-1)
        if self.rear_dingli_facing is not None:
            if self.kind!='npc' or type(self.rear_dingli_facing)not in(int,float)or not math.isfinite(self.rear_dingli_facing):raise DamageRejected('invalid_rear_dingli_facing')
        if self.damage_bonus_from_actor:
            if type(self.damage_bonus_from_actor)is not tuple or len(self.damage_bonus_from_actor)!=2 or self.kind!='npc':raise DamageRejected('invalid_damage_bonus_target')
            actor,factor=self.damage_bonus_from_actor
            _integer(actor,'damage_bonus_actor',1,2**64-1)
            if((actor>>48)&15)!=1:raise DamageRejected('invalid_damage_bonus_actor')
            _num(factor,'damage_bonus_factor',1000)
        for v in (self.enemy,self.visible,self.alive):
            if type(v) is not bool:raise DamageRejected('invalid_visibility_or_life_flag')

def _pool(value,default_max,name):
    if value is None:return default_max,default_max
    if isinstance(value,(tuple,list)) and len(value)==2:
        cur,maximum=value
    else:cur,maximum=value,default_max
    _integer(maximum,'maximum_'+name,0 if name=='dingli' else 1);_integer(cur,name,0,maximum)
    return cur,maximum

def _raw_node(row):
    w=row.get('words',[])
    if len(w)<29:return None
    f32=lambda i:struct.unpack('<f',struct.pack('<I',int(w[i])&0xffffffff))[0]
    signed=lambda i:struct.unpack('<i',struct.pack('<I',int(w[i])&0xffffffff))[0]
    return {'id':row['id'],'fields':dict(m_eLifeDamageType=signed(24),m_nLifeDamageValue=signed(25),m_fLifeDamageFactor=f32(26),m_fLifeDamageParam=f32(27),m_fGongLiDamageFactor=f32(28)),
            'selection':copy.deepcopy(row.get('selection')),'declared_subskills':list(row.get('subSkills',{}).get('values',[])),
            'cooldown':{'length_ms':row.get('cdLength')},'cost_mp':row.get('costMP'),
            'behavior_id':row.get('behaviorID',0),'has_logic':str(row.get('logicFunction','0x0'))!='0x0',
            'functions':{},'fixed_categories':list(w[11:15]),
            'original_skill_word4':w[1],'source':'profile.resources original captured row'}

def _install_profile_node(nodes,profile,row):
    from native_shenbing_entry import damage_row_overlay
    node=_raw_node(damage_row_overlay(profile,row))
    if node is None:return
    key=str(row['id'])
    if node['has_logic']:
        node['functions']=copy.deepcopy(nodes.get(key,{}).get('functions',{}))
    nodes[key]=node


def node_from_profile(profile,skill):
    key=str(skill)
    originals=original_catalog()['nodes']
    nodes={key:copy.deepcopy(originals[key])} if key in originals else {}
    for row in profile.get('resources',{}).get('rows',[]):
        if row.get('id') in (skill,key):
            _install_profile_node(nodes,profile,row)
    return nodes[key]


try:
    from td_native_rs import clone_plain as _rs_clone_plain, hash_py_graph as _rs_hash_py_graph
except ImportError:
    _rs_clone_plain = None
    _rs_hash_py_graph = None

def _build_catalog(profile):
    data=_rs_clone_plain(original_catalog()) if _rs_clone_plain is not None else copy.deepcopy(original_catalog())
    if profile:
        for row in profile.get('resources',{}).get('rows',[]):
            _install_profile_node(data['nodes'],profile,row)
    return data

def _catalog_bytes(profile):
    # Cache only bytes constructed here from the captured plain-data catalog.
    # Unpickling them detaches every mutable node without repeatedly walking
    # the full catalog in Python for each target and phase.
    return pickle.dumps(_build_catalog(profile),protocol=5)

_CATALOG_CACHE=OrderedDict()
_CATALOG_OBJ_CACHE=OrderedDict()

def _cached_catalog(profile_data,profile=None):
    cached=_CATALOG_CACHE.get(profile_data)
    if cached is None:
        # 调用方已持有当前 profile 对象时不必再反序列化整份资料。
        cached=_catalog_bytes(pickle.loads(profile_data)if profile is None else profile)
        _CATALOG_CACHE[profile_data]=cached
        while len(_CATALOG_CACHE)>8:_CATALOG_CACHE.popitem(last=False)
    else:_CATALOG_CACHE.move_to_end(profile_data)
    return cached

def _profile_catalog(profile_data):
    """profile 序列化字节 → catalog 字节；完整 profile 内容仍是缓存键。"""
    return _cached_catalog(profile_data)

def _catalog_profile_key(profile):
    if profile is None:
        return None
    if type(profile) is not dict:
        return _rs_hash_py_graph(profile) if _rs_hash_py_graph is not None else pickle.dumps(profile, protocol=5)
    rows = profile.get('resources', {}).get('rows') if isinstance(profile.get('resources'), dict) else None
    shenbing = profile.get('_shenbing_entry')
    decos = profile.get('deco_ids')
    if _rs_hash_py_graph is not None:
        return _rs_hash_py_graph((rows, shenbing, decos))
    return pickle.dumps((rows, shenbing, decos), protocol=5)

_CATALOG_ID_CACHE = OrderedDict()


def _cached_catalog_obj(profile=None):
    if profile is not None and os.environ.get('TD_DEFERRED_SAVE') == '1':
        pid = id(profile)
        hit = _CATALOG_ID_CACHE.get(pid)
        if hit is not None and hit[0] is profile:
            _CATALOG_ID_CACHE.move_to_end(pid)
            return hit[1]
        key = _catalog_profile_key(profile)
        cached = _CATALOG_OBJ_CACHE.get(key)
        if cached is None:
            cached = _build_catalog(profile)
            _CATALOG_OBJ_CACHE[key] = cached
            while len(_CATALOG_OBJ_CACHE) > 8:
                _CATALOG_OBJ_CACHE.popitem(last=False)
        else:
            _CATALOG_OBJ_CACHE.move_to_end(key)
        _CATALOG_ID_CACHE[pid] = (profile, cached)
        while len(_CATALOG_ID_CACHE) > 8:
            _CATALOG_ID_CACHE.popitem(last=False)
        return cached
    key = _catalog_profile_key(profile)
    cached = _CATALOG_OBJ_CACHE.get(key)
    if cached is None:
        cached = _build_catalog(profile)
        _CATALOG_OBJ_CACHE[key] = cached
        while len(_CATALOG_OBJ_CACHE) > 8:
            _CATALOG_OBJ_CACHE.popitem(last=False)
    else:
        _CATALOG_OBJ_CACHE.move_to_end(key)
    return cached

def _shallow_catalog_from_profile(profile=None):
    # Top-level 'nodes' dict is detached so callers can override individual
    # skill nodes (e.g. data['nodes'][sid] = new_node) without deep-cloning
    # all 639 immutable base nodes on every combat quote.
    cached = _cached_catalog_obj(profile)
    out = dict(cached)
    out['nodes'] = dict(cached['nodes'])
    return out

def catalog_from_profile(profile=None):
    # The complete input is the cache key, including mutable original rows
    # and owned Shenbing overlays. Callers still receive detached catalogs.
    if _rs_hash_py_graph is not None and _rs_clone_plain is not None:
        cached = _cached_catalog_obj(profile)
        return _rs_clone_plain(cached)
    return pickle.loads(_cached_catalog(pickle.dumps(profile,protocol=5),profile))

def player_from_profile(profile,actor,hp=None,dingli=None,position=(0,0,0,0)):
    f=profile.get('fight')
    if not isinstance(f,(list,tuple)) or len(f)!=169 or any(type(v) is not int or not -2**31<=v<2**31 for v in f):raise DamageRejected('invalid_fight169')
    val=lambda i:max(0,f[i]);rate=lambda i:val(i)/1000.0
    stats=CombatStats(external_attack=(val(7),val(8)),internal_attack=(val(2),val(3)),
      typed_attack={t:val(a) for t,(a,d) in TYPE_WIRES.items()},typed_defense={t:val(d) for t,(a,d) in TYPE_WIRES.items()},
      external_defense=val(10),internal_defense=val(5),hit_rate=rate(37),block_rate=rate(38),crit_rate=rate(39),tenacity=rate(40),crit_damage=rate(41),crit_resist=rate(42),
      fengmang_attack=val(49),fengmang_defense=val(50),gongli=val(91),extra_attack=(val(103),val(104)),
      damage_enhance_level=val(101),external_avoid_level=val(96),internal_avoid_level=val(97),
      extra_defense=val(159),extra_level=val(164),town_crit_points=val(168))
    cur,maximum=_pool(hp,val(0),'hp');dc,dm=_pool(dingli,val(62),'dingli')
    if maximum!=val(0):raise DamageRejected('stale_player_maximum_hp')
    local=profile.get('_fybattle_local')
    modifiers=(local['damage_modifiers'] if local is not None else
        dict(outgoing_npc=1.,outgoing_player=1.,incoming_npc=1.,incoming_player=1.))
    resonance=local.get('resonance_effects',{}) if local is not None else {}
    if set(modifiers)!= {'outgoing_npc','outgoing_player','incoming_npc','incoming_player'}:
        raise DamageRejected('invalid_fybattle_damage_modifiers')
    return Combatant(actor,'player',cur,maximum,dc,dm,profile.get('level',1),_position(position),stats,
        learned_skills=tuple(profile.get('skills',())),branches={int(k):v for k,v in profile.get('branches',{}).items()},skill_catalog=_shallow_catalog_from_profile(profile),
        adapter_notes=('native fight37..44 fraction=.001','fight38 maps to block; not an independently invented dodge value','84/85 counteract cache units unproved: player defaults dingli_absorb0/block_absorb.5 are offline policy','merged min/max/defenses used once; ADDIT not added a second time'),
        fybattle_outgoing_npc_multiplier=modifiers['outgoing_npc'],
        fybattle_outgoing_player_multiplier=modifiers['outgoing_player'],
        fybattle_incoming_npc_multiplier=modifiers['incoming_npc'],
        fybattle_incoming_player_multiplier=modifiers['incoming_player'],
        fybattle_damage_proc=resonance.get('double_fivefold',False))

def npc_from_content(row,actor,hp=None,dingli=None,position=None,*,cannot_block_until=0.):
    attrs=row.get('original_definition',{}).get('attributes',row.get('attributes',row))
    notes=('original NPC attack/defense/rate literals; probability formulas offline','position is caller-resolved physical XYZ')
    if 'combat_attribute_overrides'in row:
        overrides=row['combat_attribute_overrides']
        if(row.get('template_id')not in(20188770,20188771,20188772,20188773,20188774,20188775)
           or overrides!={'nDUAL_BLADE_DEF':0}or attrs.get('nDUAL_BLADE_DEF')!='. ___________'):
            raise DamageRejected('unproved_npc_combat_attribute_override')
        attrs=dict(attrs,**overrides)
        notes+=('LOCAL Conglongyu six blade nDUAL_BLADE_DEF separator text replaced with 0; original literal retained',)
    # 铁偶招魂是剧场靶子，原内外攻上限为空和零。只在伤害适配时禁用这两个通道。
    if row.get('template_id') == 20116904:
        attrs = dict(attrs, nWAIGONG_ATK_MIN=0, nNEIGONG_ATK_MIN=0)
    # 幽夜城两种傀儡的念珠防御被原表写入紧邻的分隔列。
    if row.get('template_id') in (20240078,20240079) and attrs.get('nBEADS_DEF') == '.\r\n___________':
        attrs = dict(attrs,nBEADS_DEF=attrs['NewLine4'])
    # 这些主线原模板把同一对外功攻击上下限填反了。
    if (row.get('template_id') in (20130289,20130290,20130291,20130292,20130293,20130294,
                                   20130308,20130309,20130311,20130313,20130314,20130419,20130425,20130426,20130427,20130453,20130460,20220004,20220023,20220041,20220044,20220045)
            and (attrs.get('nWAIGONG_ATK_MIN'),attrs.get('nWAIGONG_ATK_MAX')) == ('1800','1500')):
        attrs = dict(attrs,nWAIGONG_ATK_MIN='1500',nWAIGONG_ATK_MAX='1800')
        notes += ('主线原外功区间端点经适配排序，原表不变',)
    # 九华及少林开场怪的原表内外防为 -300。本地按零防计算。
    if row.get('template_id') in (20101001, 20101002, 20101003, 20101004, 20101005,
                                  20101006, 20101007, 20101012, 20101016, 20101022, 20101023, 20101024,
                                  20101008, 20101009, 20101010, 20101011, 20101013, 20101028, 20101029, 20101030,
                                  20130018, 20130019, 20130068, 20130260):
        attrs = dict(attrs)
        for defense in ('nWAIGONG_DEF', 'nNEIGONG_DEF'):
            if attrs.get(defense) == '-300':
                attrs[defense] = 0
    def value(name,default=0):
        try:v=float(attrs.get(name,default))
        except (ValueError,TypeError):raise DamageRejected('invalid_npc_'+name) from None
        return _num(v,'npc_'+name)
    stats=CombatStats(external_attack=(value('nWAIGONG_ATK_MIN'),value('nWAIGONG_ATK_MAX')),internal_attack=(value('nNEIGONG_ATK_MIN'),value('nNEIGONG_ATK_MAX')),
      typed_attack={t:value('n'+name+'_ATK') for t,name in TYPE_NPC_NAMES.items()},typed_defense={t:value('n'+name+'_DEF') for t,name in TYPE_NPC_NAMES.items()},external_defense=value('nWAIGONG_DEF'),internal_defense=value('nNEIGONG_DEF'),
      hit_rate=value('fHitRate',1),block_rate=value('fDodgeRate'),crit_rate=value('fCriticalHitRate'),tenacity=value('fAntiCriticalHitRate'),crit_damage=value('fCriticalHitTimes',1.5),crit_resist=value('fAntiCriticalHitTimes'),block_absorb=_clip(0,1,value('fBLOCK_COUNTERACT_RATIO',.5)),dingli_absorb=_clip(0,1,value('fDINGLI_COUNTERACT_RATIO')),
      fengmang_attack=value('nFENGMANG_ATK'),fengmang_defense=value('nFENGMANG_DEF'),gongli=value('nGongLi'),
      extra_attack=(value('nExtraAtkMin'),value('nExtraAtkMax')),extra_defense=value('nExtraDef'),
      extra_level=value('nExtraLevel'),town_crit_points=value('nTotalCritMultipleLowLimit'))
    cur,maximum=_pool(hp,int(value('nMAX_HP')),'hp');dc,dm=_pool(dingli,int(value('nMAX_DINGLI')),'dingli')
    if position is None:position=row.get('physical_position',row.get('position'))
    return Combatant(actor,'npc',cur,maximum,dc,dm,int(value('nLevel',1)),_position(position),stats,enemy=row.get('enemy',True),visible=row.get('visible',True),alive=row.get('alive',cur>0),hp_floor=row.get('hp_floor',0),adapter_notes=notes,cannot_block_until=cannot_block_until)

def npc_from_node(node,*,position=None,now=None):
    npc=npc_from_content(node['row'],node['actor'],hp=node['hp'],dingli=node['dingli'],
        position=node['physical'] if position is None else position,
        cannot_block_until=node.get('cannot_block_until',0.))
    if now is not None and now<node.get('career_longzhu_until',0):
        npc=replace(npc,stats=replace(npc.stats,external_defense=npc.stats.external_defense*.91))
    if now is not None and now<node.get('taibai_yuluo_until',0):
        npc=replace(npc,stats=replace(npc.stats,hit_rate=max(0,npc.stats.hit_rate-.15)))
    return npc

def skill_metadata(skill_id,profile=None):
    _integer(skill_id,'skill_id',1)
    node=original_catalog()['nodes'].get(str(skill_id))
    if node is None and skill_id in (341009,341015,341017,341019):
        from yulingong_catalog import resources as yulingong_resources
        row=yulingong_resources()['wood_skills'][str(skill_id)]
        node={'cost_mp':row['cost_mp'],'cooldown':{'length_ms':row['cooldown_ms']}}
    if profile:
        from native_shenbing_entry import damage_row_overlay
        for row in reversed(profile.get('resources',{}).get('rows',[])):
            if row['id']==skill_id and (override:=_raw_node(damage_row_overlay(profile,row))) is not None:
                node=override
                break
    if node is None:return {'skill_id':skill_id,'available':False,'mp_cost':0,'mp_cost_known':False,'cooldown_ms':0,'cooldown_known':False,'career_power_costs':{},'career_power_cost_known':False}
    mp=node.get('cost_mp');cd=node.get('cooldown',{}).get('length_ms')
    if skill_id==17104001 and profile:
        from native_wudu_description_source import feique_pojun
        if feique_pojun(profile):cd=30000
    return {'skill_id':skill_id,'available':True,'mp_cost':mp if type(mp) is int and mp>=0 else 0,'mp_cost_known':type(mp) is int and mp>=0,
            'cooldown_ms':cd if type(cd) is int and cd>=0 else 0,'cooldown_known':type(cd) is int and cd>=0,
            'career_power_costs':{},'career_power_cost_known':False,'career_power_cost_note':'unrecovered CostExtra expression; zero means unknown, not original free cast',
            'selection':copy.deepcopy(node.get('selection')),'original_skill_word4':node.get('original_skill_word4')}

def npc_basic_skill(row):
    explicit=row.get('basic_attack_skill')
    if type(explicit) is int and explicit>0:return explicit
    return BASIC_NPC_SKILLS.get(row.get('template_id'))

def _cast_children(node):
    result=[];logic=node.get('functions',{}).get('LogicFunc') or {}
    for frame in logic.get('frames',[]):
        if frame.get('conditions'):continue
        for op in frame.get('operations',[]):
            args={x['offset']:x.get('value') for x in op.get('operands',[])};child=args.get(40)
            if op.get('function')=='CastSkill' and args.get(8)=='EventSource' and args.get(24)=='EventTarget' and isinstance(child,str) and child.isdecimal():result.append(int(child))
    return result

def _resolve(spell,data,resolved,aggregate,accepted_branch=False):
    nodes=data.get('nodes',{});notes=[]
    def node(sid):
        row=nodes.get(str(sid))
        if row is None:raise DamageRejected('skill_resource_unavailable_'+str(sid))
        return row
    if resolved is not None and resolved!=spell and accepted_branch:
        _integer(resolved,'resolved_spell',1);node(resolved)
        notes.append('existing_native_accepted_profile_branch:'+str(spell)+'->'+str(resolved))
    elif resolved is not None and resolved!=spell:
        _integer(resolved,'resolved_spell',1);todo=[(spell,())];reachable=False;seen=set()
        while todo:
            sid,path=todo.pop()
            if sid in path:continue
            if len(path)>=8 or len(seen)>256:raise DamageRejected('skill_dependency_limit')
            if sid==resolved:reachable=True;break
            if sid in seen:continue
            seen.add(sid);r=nodes.get(str(sid))
            if r is None:continue
            children=[*r.get('declared_subskills',[]),*_cast_children(r)]
            if resolved in children:reachable=True;break
            todo.extend((x,path+(sid,)) for x in children)
        if not reachable:raise DamageRejected('resolved_skill_not_descendant')
    leaves=[]
    def walk(sid,path):
        if sid in path:raise DamageRejected('cyclic_skill_dependency')
        if len(path)>=8 or len(leaves)>=32:raise DamageRejected('skill_dependency_limit')
        r=node(sid);path=path+[sid];f=r['fields'];children=_cast_children(r)
        # Declared reconstruction: executable CastSkill delegation takes
        # precedence over parent's default fields, avoiding known double count.
        if children:
            if len(children)>8:raise DamageRejected('too_many_cast_children')
            if any(f.get(k,0) for k in ('m_nLifeDamageValue','m_fLifeDamageFactor','m_fGongLiDamageFactor')):notes.append('parent_damage_deferred_to_unconditional_CastSkill_children:'+str(sid))
            for child in children:walk(child,path)
            return
        direct=f.get('m_eLifeDamageType',0)>0 and any(f.get(k,0)>0 for k in ('m_nLifeDamageValue','m_fLifeDamageFactor','m_fGongLiDamageFactor'))
        if direct:
            if r.get('has_logic'):notes.append('other_Logic_effects_not_simulated:'+str(sid))
            leaves.append({'skill_id':sid,'path':path,'node':r});return
        children=r.get('declared_subskills',[])
        if children and aggregate:
            if len(children)>8:raise DamageRejected('variant_children_require_resolved_spell')
            notes.append('offline_single_aggregate_declared_combo:'+str(sid))
            for child in children:walk(child,path)
        else:notes.append('no_resolved_damage_coefficients:'+str(sid))
    walk(resolved if resolved is not None else spell,[spell] if resolved is not None and resolved!=spell else [])
    return leaves,notes

def _reach(entrance,leaves):
    rows=[entrance.get('selection')]+[r['node'].get('selection') for r in leaves]
    for r in rows:
        if not isinstance(r,Mapping):continue
        minimum=_num(r.get('distanceMin',0),'minimum_range');distance=_num(r.get('distanceMax',0),'maximum_range');radius=_num(r.get('range',0),'selection_range')
        maximum=distance if distance>0 else radius
        if maximum>0:
            if minimum>maximum:raise DamageRejected('invalid_original_range')
            return minimum,maximum
    raise DamageRejected('attack_range_unavailable')

def _roll(rng):
    value=(rng.random() if hasattr(rng,'random') else rng())
    if type(value) not in (float,int) or not math.isfinite(value) or not 0<=value<1:raise DamageRejected('invalid_rng')
    return float(value)

def dingli_guard(caster_position,target):
    if target.rear_dingli_facing is None:return None
    facing=target.rear_dingli_facing;position=_position(caster_position)
    offset=(position[0]-target.position[0],position[1]-target.position[1])
    return dict(caster_position=position,target_position=tuple(target.position),facing=facing,
        blocked=offset[0]*math.cos(facing)+offset[1]*math.sin(facing)>=0,stopped_dingli=0)


def damage_parts(hits, *, applied=None):
    # 单击的最终反馈可能已扣除护盾。多段按各段实际扣血分别取整。
    extra=weather=0
    for hit in hits:
        soul=hit.get('extra_attack_damage',0)
        climate=hit.get('weather_attack_damage',0)
        amount=applied if applied is not None and len(hits)==1 else hit['damage']
        if not amount or not (soul or climate):continue
        # 机制附加的固定气血损失只计入主数字。
        if 'direct_damage' in hit:amount=min(amount,hit['direct_damage'])
        base=hit['raw_damage']*hit['mitigation']+soul
        soul_part=round(amount*soul/base)
        extra+=soul_part
        weather+=round(amount*(soul+climate*hit['mitigation'])/base)-soul_part
    return (extra,weather) if extra or weather else ()


def damage_events(target,hits):
    return [(target,h['damage'],h['new_hp'],int(h['critical']),*damage_parts((h,))) for h in hits]


def damage_row(target,plan):
    hits=plan['hits']
    return (target,plan['damage'],plan['new_hp'][0],int(any(h['critical'] for h in hits)),
            *damage_parts(hits,applied=plan['damage']))


def quote_attack(skill_id,caster,target,*,policy,rng=None,catalog_data=None,resolved_spell=None,aggregate_combo=True,now=None,incoming=False,event_modifiers=None,career_modifiers=None,incoming_modifiers=None,friendly_actor=None,player_combat=None):
    """Quote an already accepted cast; caller commits expected pools once.

    Positive damage only, selected hostile player<->NPC. Unsupported/buff-only
    originals return a zero-hit plan without inventing a damage source. Cyclic
    and oversized variant graphs reject. MP/CD handling stays with caller.
    """
    if policy!=POLICY:raise DamageRejected('unsupported_policy')
    if type(incoming)is not bool:raise DamageRejected('invalid_incoming_quote_mode')
    _integer(skill_id,'skill_id',1)
    if not isinstance(caster,Combatant) or not isinstance(target,Combatant):raise DamageRejected('invalid_combatant')
    friendly=None
    if friendly_actor is not None:
        from native_career_friendly_damage import validate_quote as validate_friendly
        try:friendly=validate_friendly(friendly_actor,skill_id,caster,target,incoming=incoming)
        except ValueError as error:raise DamageRejected('invalid_friendly_actor:'+str(error))from error
    player_bound=False
    if player_combat is not None:
        from native_player_combat_damage import validate_quote as validate_player
        try:player_bound=validate_player(player_combat,skill_id,caster,target,incoming=incoming,
            event_modifiers=event_modifiers,career_modifiers=career_modifiers,incoming_modifiers=incoming_modifiers,
            catalog_data=catalog_data,resolved_spell=resolved_spell,aggregate_combo=aggregate_combo,friendly_actor=friendly_actor)
        except ValueError as error:raise DamageRejected('invalid_player_combat:'+str(error))from error
    if caster.actor_id==target.actor_id or(caster.kind==target.kind and friendly is None and not player_bound):raise DamageRejected('invalid_target_kind')
    if target.kind=='puppet'or caster.kind=='puppet'and friendly!='outgoing':raise DamageRejected('puppet_requires_bound_outgoing_source')
    if incoming and not player_bound and(caster.kind!='npc'or(target.kind!='player'and friendly!='incoming')):raise DamageRejected('incoming_mode_requires_npc_to_player')
    if incoming_modifiers is not None:
        if not incoming:raise DamageRejected('incoming_modifiers_require_complete_npc_quote')
        from native_career_damage_modifiers import validate_incoming_quote
        try:validate_incoming_quote(incoming_modifiers,skill_id,caster,target)
        except ValueError as error:raise DamageRejected('invalid_incoming_modifiers:'+str(error))from error
    if caster.kind=='npc' and not caster.enemy and friendly!='outgoing':raise DamageRejected('caster_not_hostile')
    if not caster.visible or not target.visible or(not target.enemy and friendly!='incoming'):raise DamageRejected('target_not_visible_or_hostile')
    if not caster.alive or caster.hp==0:raise DamageRejected('caster_dead')
    if not target.alive or target.hp==0:raise DamageRejected('target_dead')
    if caster.learned_skills and skill_id not in caster.learned_skills:raise DamageRejected('skill_not_learned')
    if now is not None:_num(now,'clock')
    if target.cannot_block_until and now is None:raise DamageRejected('missing_target_block_clock')
    cannot_block=bool(target.cannot_block_until and now<target.cannot_block_until)
    data=catalog_data if catalog_data is not None else caster.skill_catalog if caster.skill_catalog is not None else original_catalog()
    entrance=data.get('nodes',{}).get(str(skill_id))
    if entrance is None:raise DamageRejected('skill_resource_unavailable_'+str(skill_id))
    if resolved_spell is None:resolved_spell=caster.branches.get(skill_id)
    leaves,notes=_resolve(skill_id,data,resolved_spell,aggregate_combo,accepted_branch=resolved_spell is not None and caster.branches.get(skill_id)==resolved_spell)
    if event_modifiers is not None:
        from native_skill_event_modifiers import validate_quote,critical_chance,damage_amount
        try:validate_quote(event_modifiers,skill_id,caster,target,leaf_ids=[leaf['skill_id']for leaf in leaves])
        except ValueError as error:raise DamageRejected('invalid_event_modifiers:'+str(error))from error
    if career_modifiers is not None:
        import native_career_damage_modifiers as career_math
        try:career_math.validate_quote(career_modifiers,skill_id,caster,target,[leaf['skill_id']for leaf in leaves])
        except ValueError as error:raise DamageRejected('invalid_career_modifiers:'+str(error))from error
    a,b=caster.stats,target.stats;hp,dp=target.hp,target.dingli;hits=[]
    xm=caster.xinfa_combat_mods
    xm_tianwei_shayi=bool(xm and xm.get('tianwei_shayi_mul')) and ((skill_id//10000)%10==4 or skill_id in (xm.get('shayi_skill_ids') or ()))
    if a.town_crit_points or b.town_crit_points:
        notes.append(f'镇派会伤采用离线公式：最低倍率=1.6+0.4*d/(d+{TOWN_CRIT_HALF_GAIN_POINTS:g})，d=max(0,攻击方f168-受击方f168)')
    rear_guard=dingli_guard(caster.position,target)
    if rear_guard is not None:rear_guard['source_actor']=caster.actor_id if caster.attack_source_actor is None else caster.attack_source_actor
    if career_modifiers is not None:a=career_math.caster_stats(a,career_modifiers)
    town_crit_delta=max(0,a.town_crit_points-b.town_crit_points)
    crit_floor=1.6+.4*town_crit_delta/(town_crit_delta+TOWN_CRIT_HALF_GAIN_POINTS)
    if leaves:
        minimum,maximum=_reach(entrance,leaves);cp,tp=_position(caster.position),_position(target.position)
        distance=math.dist(cp[:3],tp[:3])
        eff_max=maximum+(120 if maximum>=400 else 45) if (maximum>0 and __import__('os').environ.get('TD_FAST_MOVEMENT')=='1') else maximum
    if cp[3]!=tp[3] or not minimum<=distance<=eff_max:raise DamageRejected('target_out_of_range')
    else:minimum=maximum=distance=0
    rng=random if rng is None else rng
    outer=sum(a.external_attack)/2;inner=sum(a.internal_attack)/2
    level_delta=caster.level-target.level
    if caster.kind=='npc':
        level_delta=max(0,level_delta)
    for leaf in leaves:
        if hp==0 and not incoming:notes.append('later_combo_hits_skipped_after_death');break
        f=leaf['node']['fields'];dtype=_integer(f.get('m_eLifeDamageType'),'damage_type',1,15)
        flat=float(f.get('m_nLifeDamageValue',0));factor=float(f.get('m_fLifeDamageFactor',0));gf=float(f.get('m_fGongLiDamageFactor',0))
        if any(not math.isfinite(x) for x in (flat,factor,gf)):raise DamageRejected('invalid_damage_coefficients')
        typed=float(a.typed_attack.get(dtype,0));attack=outer+inner+typed+a.weather_attack_bonus
        raw=_clip(0,INT32_MAX,flat+factor*attack+gf*a.gongli)
        soul_attack=sum(a.extra_attack)/2
        soul_absorb=min(soul_attack/2,b.extra_defense)
        # 原属性提示明确：灼魂防御最多减半；等级每领先1点增伤0.1%，最多10%。
        extra_raw=max(0,factor*(soul_attack-soul_absorb))*(1+min(100,max(0,a.extra_level-b.extra_level))*.001)
        if career_modifiers is not None:raw=_clip(0,INT32_MAX,raw+career_modifiers.raw_add)
        hit_chance=_clip(.05,1,.90+.10*(a.hit_rate-1)-.10*b.evasion_rate+.005*level_delta)
        block_chance=_clip(0,.75,b.block_rate-.5*max(0,a.hit_rate-1))
        if incoming_modifiers is not None and incoming_modifiers.block_chance_override is not None:
            block_chance=incoming_modifiers.block_chance_override
        if career_modifiers is not None:
            hit_chance=_clip(0,1,hit_chance+career_modifiers.hit_add)
            if career_modifiers.unblockable:block_chance=0
        if incoming_modifiers is not None and incoming_modifiers.hit_chance_override is not None:
            hit_chance=incoming_modifiers.hit_chance_override
        if cannot_block:block_chance=0
        crit_chance=_clip(0,.8,a.crit_rate-b.tenacity)
        if event_modifiers is not None:crit_chance=critical_chance(crit_chance,event_modifiers)
        if career_modifiers is not None:crit_chance=career_math.critical_chance(crit_chance,career_modifiers)
        r_hit=_roll(rng);blocked=critical=False;rolls=[r_hit];hit=r_hit<hit_chance
        if hit:
            rb=_roll(rng);rolls.append(rb);blocked=rb<block_chance
            if not blocked:
                rc=_roll(rng);rolls.append(rc);critical=rc<crit_chance
        ow=(outer+typed/2)/attack if attack>0 else .5
        defense=b.external_defense*ow+b.internal_defense*(1-ow)+float(b.typed_defense.get(dtype,0))
        mitigation=_clip(.05,1,1/(1+defense/(200+40*caster.level)))
        # 等级属性沿用本离线计算器已有的等级分母；不声称是官方服务器公式。
        avoid=b.external_avoid_level*ow+b.internal_avoid_level*(1-ow)
        mitigation/=1+avoid/(200+40*caster.level)
        # 当前镇派原文明确灼魂攻击无视防御，不能放入普通攻击再一起减伤。
        amount=raw*mitigation+extra_raw
        if caster.kind=='player' and target.kind=='npc':
            amount*=1+a.damage_enhance_level/(200+40*target.level)
        if blocked:amount*=1-_clip(0,.95,b.block_absorb)
        if critical:
            crit_multiplier=a.crit_damage-b.crit_resist+(career_modifiers.crit_damage_add if career_modifiers is not None else 0)
            if xm and xm.get('chengruo_crit_add') and target.max_hp>0 and target.hp*10<target.max_hp:
                crit_multiplier+=xm['chengruo_crit_add']
            amount*=_clip(1,5,max(crit_floor,crit_multiplier))
        if target.max_dingli>0 and dp==0:amount*=target.broken_dingli_multiplier
        if xm and xm.get('sunxin_dmg_mul') and target.max_dingli>0 and dp==0:amount*=1+xm['sunxin_dmg_mul']
        if xm_tianwei_shayi:amount*=1+xm['tianwei_shayi_mul']
        if event_modifiers is not None:amount=damage_amount(amount,event_modifiers)
        if career_modifiers is not None:amount=career_math.damage_amount(amount,career_modifiers)
        if target.damage_bonus_from_actor and caster.actor_id==target.damage_bonus_from_actor[0]:amount*=target.damage_bonus_from_actor[1]
        if target.kind=='npc':amount*=caster.fybattle_outgoing_npc_multiplier
        elif target.kind=='player':amount*=caster.fybattle_outgoing_player_multiplier
        if caster.kind=='npc':amount*=target.fybattle_incoming_npc_multiplier
        elif caster.kind=='player':amount*=target.fybattle_incoming_player_multiplier
        resonance_multiplier=1.
        if hit and raw+extra_raw>0 and caster.kind=='player' and caster.fybattle_damage_proc:
            proc_roll=_roll(rng)
            rolls.append(proc_roll)
            if proc_roll<.01:resonance_multiplier=5.
            elif proc_roll<.11:resonance_multiplier=2.
            amount*=resonance_multiplier
        if hit and (raw>0 or extra_raw>0) and amount>0:
            before_dingli=max(1,min(INT32_MAX,int(amount)))
            dingli_loss=min(dp,max(1,int(math.ceil(before_dingli*.5+max(0,a.fengmang_attack-b.fengmang_defense)*.25)))) if dp>0 else 0
            if career_modifiers is not None:dingli_loss=min(dp,max(0,int(math.ceil(dingli_loss*career_modifiers.dingli_factor))))
            if target.dingli_locked:dingli_loss=0
            if dingli_loss>0 and xm and xm.get('qiangpo_dingli_mul'):
                dingli_loss=min(dp,max(1,int(math.ceil(dingli_loss*(1+xm['qiangpo_dingli_mul'])))))
            if rear_guard is not None and rear_guard['blocked']:
                rear_guard['stopped_dingli']+=dingli_loss;dingli_loss=0
            absorb=_clip(0,.75,b.dingli_absorb) if dp>0 else 0
            incoming_hit=max(1,int(before_dingli*(1-absorb)))
            if career_modifiers is not None:incoming_hit*=career_modifiers.hp_damage_factor
            incoming_hit=min(INT32_MAX,int(incoming_hit*caster.outgoing_hp_multiplier*target.hp_damage_multiplier))
            damage=min(max(0,hp-target.hp_floor),incoming_hit)
        else:damage=dingli_loss=incoming_hit=0
        hp-=damage;dp-=dingli_loss
        hits.append({'skill_id':leaf['skill_id'],'source_path':leaf['path'],'life_damage_type':dtype,'original_fields':copy.deepcopy(f),'original_skill_word4':leaf['node'].get('original_skill_word4'),
          'raw_damage':raw,'extra_attack_damage':extra_raw,'effective_defense':defense,'mitigation':mitigation,'hit_chance':hit_chance,'block_chance':block_chance,'crit_chance':crit_chance,
          'rolls':rolls,'hit':hit,'blocked':blocked,'critical':critical,'resonance_multiplier':resonance_multiplier,
          'damage':damage,'incoming_damage':incoming_hit,'dingli_damage':dingli_loss,'new_hp':hp,'new_dingli':dp,
          'ignored_LifeDamageParam':f.get('m_fLifeDamageParam',0)})
        if a.weather_attack_bonus and factor>0:
            hits[-1]['weather_attack_damage']=min(raw,factor*a.weather_attack_bonus)
    damage=target.hp-hp;dloss=target.dingli-dp
    powers={0:(hp,target.max_hp)}
    if target.max_dingli>0:powers[3]=(dp,target.max_dingli)
    result={'policy':POLICY,'original_server_formula':False,'caster':caster.actor_id,'target':target.actor_id,'skill_id':skill_id,'resolved_spell':resolved_spell,
      'expected_hp':(target.hp,target.max_hp),'new_hp':(hp,target.max_hp),'expected_dingli':(target.dingli,target.max_dingli),'new_dingli':(dp,target.max_dingli),
      'damage':damage,'incoming_damage':min(INT32_MAX,sum(h['incoming_damage']for h in hits)),
      'incoming_complete':incoming or 'later_combo_hits_skipped_after_death'not in notes,
      'incoming_quote_mode':incoming,'dingli_damage':dloss,'killed':hp==0,'dingli_broken':target.dingli>0 and dp==0,'hits':hits,'non_damaging':not leaves,
      'minimum_reach':minimum,'maximum_reach':maximum,'distance':distance,'quoted_at':now,
      'cooldown_ms':entrance.get('cooldown',{}).get('length_ms') or 0,'mp_cost':entrance.get('cost_mp') or 0,'resources_consumed':False,
      'feedback':{'event37':damage_events(target.actor_id,hits), 'power_sync':{'actor':target.actor_id,'powers':powers},'unit_dead_actor':target.actor_id if hp==0 else None},
      'source_sha256':data.get('source',{}).get('sha256'),'notes':notes,'differences':list(DIFFERENCES),'adapter_notes':list(caster.adapter_notes)+list(target.adapter_notes)}
    if rear_guard is not None:result['rear_dingli_guard']=rear_guard
    return result

def quote_player_attack(skill_id,caster,target,**kwargs):
    if caster.kind!='player' or target.kind!='npc':raise DamageRejected('invalid_player_attack_roles')
    return quote_attack(skill_id,caster,target,**kwargs)

def quote_npc_attack(skill_id,caster,target,**kwargs):
    if caster.kind!='npc' or(target.kind!='player'and kwargs.get('friendly_actor')is None):raise DamageRejected('invalid_npc_attack_roles')
    return quote_attack(skill_id,caster,target,**kwargs)
