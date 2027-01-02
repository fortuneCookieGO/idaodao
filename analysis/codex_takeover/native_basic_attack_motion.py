"""Keep exact source-audited basic ground paths on their owned child phases.

Caller must already own the EntrySkills phase and its transaction.
Preparation is pure with respect to game/store/movement state. Call committed
only after successful phase settlement; it changes a scene-local prediction,
never a persisted spawn or a claim of actual native arrival. Taibai/Shaolin
third stages are CT_POSTPONE300/500ms: their caster movement belongs to
alternate CHANT, not DEFAULT. No stage inherits another stage's distance.
"""
import math,os
from skill_movement_protocol import MovePoint,with_move_path

POLICY='offline-source-bound-basic-child-native-signed-path-v3'
KNOWN={
    (5,17100001,17100101):82.81644439697266,
    (0,18101001,18101101):232.10400390625,
    (1,16105001,16105101):87.13580322265625,
    (0,18101001,18101301):250.85098266601562,
    (0,18101001,18101401):200.53799438476562,
    (1,16105001,16105201):148.593994140625,
    (5,17100001,17100201):46.09464645385742,
    (5,17100001,17100301):99.48413848876953,
    (3,13118001,13118101):88.40769958496094,
    (3,13118001,13118201):68.50679779052734,
    (3,13118001,13118301):130.114013671875,
    (6,11001001,11001101):80.00003051757812,
    (6,11001001,11001201):38.09822082519531,
}
CHANT_KNOWN={(1,16105001,16105301):142.4197998046875,
             (6,11001001,11001301):102.90518188476562}
# 实时模式补充原表 type3 stMoveBehavior 单组净位移（各门派 SkillBehavior*.bin 原 float32 ADDSS 累加值），
# 避免缺失 event31 时客户端跳过正向位移而仅执行负向校正/回退（神刀普攻/杀意、神威伏龙枪/烈风枪/狂龙震/杀意等）。
SHENDAO_LIVE_KNOWN={
    (8,19140001,19140002):134.2865447998047,
    (8,19140001,19140003):447.8893127441406,
    (8,19140001,19140004):984.16650390625,
    (8,19101001,19101101):165.65200805664062,
    (8,19101001,19101301):-110.39161682128906,
    (8,19101001,19101401):433.5560302734375,
    (8,19107001,19107201):210.0230712890625,
    (8,19170201,19170201):139.4969940185547,
}
LIVE_KNOWN={
    **SHENDAO_LIVE_KNOWN,
    # 神威 SkillBehaviorBD.bin 原 float32 ADDSS 累加值（伏龙枪1/2、烈风枪、狂龙震、杀意一段）
    (2,15306001,15306101):116.81800079345703,
    (2,15306001,15306201):130.0308074951172,
    (2,15314001,15314001):117.72563934326172,
    (2,15309001,15309001):151.96319580078125,
    (2,15400001,15400501):379.05487060546875,
    # 移花 / 长生 / 万象普攻单组 stMoveBehavior（SkillBehaviorYH/CS/WX.bin 原 float32 ADDSS）
    (9,20001001,20001301):42.98640441894531,
    (9,20001001,20001401):-126.50508117675781,
    (9,20001001,20001501):26.159099578857422,
    (12,11150101,11150102):95.68409729003906,
    (12,11150101,11150103):101.966064453125,
    (12,11150101,11150104):311.7836608886719,
    (12,11150101,11150105):697.3926391601562,
    (12,11150101,11150106):107.4692153930664,
    (13,11160101,11160101):-247.63385009765625,
    # 太白雨落云飞一段（SkillBehaviorHS.bin BEH 161131 usage=1 DEFAULT 原 float32 ADDSS 累加值）
    (1,16113001,16113101):224.08558654785156,
    # 太白杀意·剑履山河（SkillBehaviorHS.bin BEH 164003/164004/164013 usage=1 DEFAULT 原 float32 ADDSS 累加值）
    (1,16400000,16400003):248.98399353027344,
    (1,16400000,16400004):95.64958953857422,
    (1,16400000,16400013):466.4800109863281,
    # 2027-01-02：原表 usage=1 attacker 单组 m_vecMoveBehaviorSet 逐事件 float32 累加值，
    # 补齐标准普攻首/二式（天香/神刀/移花/从龙/雪衣/长生/万象）。
    (7,12112001,12112101):162.31500244140625,
    (7,12112001,12112201):242.0019989013672,
    (8,19107001,19107101):50.019378662109375,
    (9,20005001,20005101):273.0281982421875,
    (9,20005001,20005201):70.77404022216797,
    (10,11115001,11115101):151.52960205078125,
    (11,11141018,11141019):132.80984497070312,
    (11,11141018,11141020):47.52750778198242,
    (11,11141018,11141021):80.04175567626953,
    (12,11150001,11150002):88.21759033203125,
    (12,11150001,11150003):120.78997039794922,
    (13,11160001,11160002):270.0364990234375,
    (13,11160001,11160003):268.69140625,
}
# 实时模式补充原表 usage=2 (CHANT open, rt=0x21) 单组前向位移，避免缺 event31 导致人物异常后退：
# - 太白雨落云飞二段 BEH 161132: m_vecMoveBehaviorSet 原 float32 ADDSS 累加值 95.64959716796875
# - 神威伏龙+断龙 BEH 153045 (override=153045, bytes 3b 00 02 55 d5): stCurveBehavior(length=150.0, height=130.0)
LIVE_CHANT_KNOWN={
    (1,16113001,16113201):95.64959716796875,
    # 2027-01-02：原表 usage=2 (CHANT open) attacker 单组前向位移。
    (8,19107001,19107301):50.285194396972656,
    (9,20005001,20005301):44.42181396484375,
    (10,11115001,11115201):16.068016052246094,
    (10,11115001,11115301):262.52947998046875,
    (12,11150001,11150004):164.58995056152344,
    (13,11160001,11160004):280.9333190917969,
}
_SHENWEI_FULONG_DRAGON_OVERRIDE=b'\x3b\x00\x02\x55\xd5'


def live_chant_distance(key,packet):
    if os.environ.get('TD_FAST_MOVEMENT')!='1':
        return None
    if key in LIVE_CHANT_KNOWN:
        return LIVE_CHANT_KNOWN[key]
    if key==(2,15303001,15303101) and isinstance(packet,(bytes,bytearray)) and _SHENWEI_FULONG_DRAGON_OVERRIDE in packet:
        return 150.0
    return None

def prepare(host,packet,phase,context):
    """Attach event31 before target/damage to the exact owned native phase."""
    profile=host.c.profile;key=(profile['id'],phase.get('root'),phase.get('skill'))
    kind=phase.get('kind');known=KNOWN if kind=='default'else CHANT_KNOWN if kind=='open'else {}
    live_extra=False;live_dist=None
    if key not in known:
        if kind=='default' and os.environ.get('TD_FAST_MOVEMENT')=='1' and key in LIVE_KNOWN:
            live_extra=True;live_dist=LIVE_KNOWN[key]
        elif kind=='open':
            live_dist=live_chant_distance(key,packet)
            if live_dist is not None:live_extra=True
            else:return None
        else:
            return None
    from native_knack_effects import base_motion_overridden
    if base_motion_overridden(profile,phase['root']):return None
    e=getattr(host.c.active[0],'entry_skills',None)
    if(e is None or e.actor!=host.mall.actor or e.scope!=context['scope']or
       phase.get('valid')is not True or phase.get('generation')!=e.generation or not e.handles(phase['root'])or
       e.authorize(packet)is not phase):raise ValueError('Unowned basic motion phase')
    source=phase.get('career_sequence')
    if key[:2]==(5,17100001) and source is not None:
        stage=source.sequence.plan['stages'][source.ordinal-1]
        if stage.get('wire_skill')==17109010 and stage['row'].get('_wudu_pojun_shadow')==17109010:
            return None  # 影刺·破军采用独立动作，普通三段的位移仅属于各自原招。
    scope=context['scope']
    cast=host.casts.get((phase['root'],phase['flow']))
    if not cast:raise ValueError('Basic motion cast missing')
    direction=cast['request'].get('caster_direction')
    if type(direction)not in(int,float)or not math.isfinite(direction):raise ValueError('Finite original basic direction required')
    routine=int.from_bytes(packet[35:37],'big')
    if live_extra:
        expected_routines=(0x21,) if kind=='open' else (0x100,0x101)
        if (int.from_bytes(packet[12:16],'big')!=phase['skill']or
            int.from_bytes(packet[16:24],'big')!=host.mall.actor or
            routine not in expected_routines):
            return None
    elif (int.from_bytes(packet[12:16],'big')!=phase['skill']or
        int.from_bytes(packet[16:24],'big')!=host.mall.actor or
        routine!=(0x101 if kind=='default'else 0x21)):
        raise ValueError('Actual basic child native phase required')
    from native_entry_motion import sample
    if live_extra:
        try:native=sample(host,scope,allow_retained=True)
        except ValueError:return None
    else:
        native=sample(host,scope)
        if math.dist(native['physical_position'],context['position'][:3])>40:raise ValueError('Basic motion source drifted')
    point=native['position']
    if len(point)!=4 or any(type(v)is not int for v in point):raise ValueError('Native wire position required')
    x,y,z,layer=point;distance=live_dist if live_extra else known[key]
    nx=round(x+math.cos(direction)*distance);ny=round(y+math.sin(direction)*distance)
    if live_extra and (not 0<=nx<(1<<24) or not 0<=ny<(1<<24)):return None
    end=MovePoint(nx,ny,z,layer)
    start=MovePoint(x,y,z,layer)
    if live_extra:
        from common_motion_protocol import append_events
        from skill_movement_protocol import build_move_event
        try:result=append_events(packet,[build_move_event([start,end],direction)])
        except ValueError:return None
    else:
        result=with_move_path(packet,[start,end],direction)
    movement=getattr(host.c,'movement',None)
    return dict(packet=result,policy=POLICY,root=phase['root'],skill=phase['skill'],flow=phase['flow'],kind=kind,
        scope=scope,phase=phase,controller=e,generation=phase['generation'],distance=distance,
        start=(x,y,z,layer),end=(end.x,end.y,end.z,end.layer),movement=movement,
        previous_prediction=getattr(movement,'position',None),arrival_verified=False)

def committed(host,job):
    """Optional post-transaction prediction update, never a Store/native write."""
    if job is None:return False
    e=getattr(host.c.active[0],'entry_skills',None);phase=job['phase']
    movement=getattr(host.c,'movement',None)
    if(e is not job['controller']or e.generation!=job['generation']or e.scope!=job['scope']or
       phase.get('valid')is not True or phase.get('done')is not True or movement is None or
       movement is not job['movement']or getattr(movement,'actor',None)!=host.mall.actor or
       getattr(movement,'position',None)!=job['previous_prediction']):return False
    movement.position=job['end']
    return True

def accept_open(host,packet,phase,context):
    """Exact source-audited CHANT presentation; no HP/cost/Store operation.

    Shared accept calls this only after its existing cast/snapshot ownership
    checks. DEFAULT remains a separate phase after its original cast delay.
    """
    key=(host.c.profile['id'],phase.get('root'),phase.get('skill'))
    if phase.get('kind')!='open'or (key not in CHANT_KNOWN and live_chant_distance(key,packet) is None):return None
    e=getattr(host.c.active[0],'entry_skills',None)
    if(e is None or e.authorize(packet)is not phase or e.scope!=context['scope']or
       phase.get('valid')is not True or phase.get('generation')!=e.generation):
        raise ValueError('Unowned basic CHANT motion phase')
    if phase.get('done'):return []
    job=prepare(host,packet,phase,context)
    if job is None:return None
    phase['done']=True
    committed(host,job)
    return [job['packet']]
