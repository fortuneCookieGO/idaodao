"""天波府面板、独立入场协议及逐层领奖。"""
import copy,hashlib,json,math,time
from functools import cache
from pathlib import Path

from native_purchase_store import Offer,PurchaseError
from native_system_chat import build_system_chat
from tianbofu_state import ensure,progress
import tianbofu_protocol as wire

MAPS=frozenset((750000,754000,758000,756000))
NAMES=('精英层','将领层')

@cache
def resources():return json.loads((Path(__file__).parent/'static/tianbofu/runtime.json').read_text('utf8'))

@cache
def routes():
    return {int(r['nPlaneID']):(mode,n)for mode,rows in enumerate(resources()['levels'])for n,r in enumerate(rows,1)}

def encounter(context):
    if context and 'tianbofu_expedition' in context:
        round_no=context['tianbofu_expedition']
        level=resources()['expedition_levels'][round_no-1]
        mode=int(level.get('bIsBossLevel','FALSE')=='TRUE')
        map_id=int(level['nPlaneID'])//1000*1000
        if context['plane_id']!=int(level['nPlaneID'])or context['map_id']!=map_id:
            raise ValueError('天波府远征位面与地图不符')
        return mode,round_no
    if context and context['map_id']in MAPS:
        mode,round_no=routes()[context['plane_id']]
        if context['map_id']!=(750000,754000)[mode]:raise ValueError('天波府位面与地图不符')
        return mode,round_no
    return None

def battle_rows(context):
    mode,round_no=encounter(context);data=resources();rows=[]
    for point in data['placements'][mode]:
        template=(2600000 if point['NPCID']=='2600001'else 2640000 if point['NPCID']=='2640001'else 2680000)+round_no
        definition=data['definitions'][str(template)];attrs=definition['attributes']
        rows.append(dict(boss_id=int(point['InstanceID']),template_id=template,name=attrs['szName'],level=int(attrs['nLevel']),
            max_hp=int(attrs['nMAX_HP']),position=dict(x=int(point['PosX']),y=int(point['PosY']),layer=0),
            skills=definition['skills'],original_definition=definition,
            # 沿用离线话本的谢晋普攻替代策略；原天波府 AI 技能仍保留在 skills。
            basic_attack_skill=62105))
    return rows

def prepare_victory(runtime,proposed):
    ctx=proposed.travel['instance']
    if len(ctx['dead'])!=len(runtime.rows):return
    mode,round_no=encounter(ctx)
    if runtime.clock()-runtime.reference_run_started>=(61,181)[mode]or proposed.powers[0][0]<=0:
        from native_dungeon_damage import DamageRejected
        raise DamageRejected('tianbofu_challenge_ended')
    ctx['phase']='complete'
    if 'tianbofu_expedition' in ctx:return
    row=ensure(proposed.travel)['modes'][mode]
    if round_no>row['cleared']:
        # 跳级通关时，本关及之前所有关卡一并视为已通关；只推进最高进度，不自动领取奖励。
        row['cleared']=round_no;row['cleared_at']=int(runtime.store.wall_clock())
    seconds=max(1,math.ceil(runtime.clock()-runtime.reference_run_started))
    if not row['best_time']or seconds<row['best_time']:
        row['best_time']=seconds;row['best_round']=round_no
    from achievement_events import record
    record(proposed,153,(round_no,))

def accessible_rounds(progress_data,zhanli,level):
    """客户端面板锁层上限 iMax_round：进度可打与战力/等级达标取并集后的最高层。"""
    result=[]
    for index,row in enumerate(progress_data['modes']):
        rows=resources()['levels'][index]if index<2 else []
        top=min(row['cleared']+1,len(rows))
        for round_no,item in enumerate(rows,1):
            if int(item['nZhanli'])<=zhanli and int(item['nOpenLevelMin'])<=level:
                top=max(top,round_no)
        result.append(top)
    return result

class Tianbofu:
    def __init__(self,coordinator,emit,*,wall_clock=time.time):
        self.c=coordinator;self.emit=emit;self.wall_clock=wall_clock

    @property
    def store(self):return self.c.active[2].store

    def snapshot(self):
        state=progress(self.store.state.travel)
        caps=accessible_rounds(state,self.c.profile['_ratings']['zhanli'],self.c.role['level'])
        return wire.query(state,caps)

    def _enter(self,req,inner):
        c=self.c;mode,round_no=req['mode'],req['round']
        if mode not in(0,1):raise ValueError('当前离线天波府支持精英层、将领层')
        if not 1<=round_no<=len(resources()['levels'][mode]):raise ValueError('天波府层数不存在')
        if req['assist']or req['helper']:raise ValueError('请取消助战后开始单人挑战')
        if not c.dungeon:raise ValueError('天波府战斗未启用')
        state=self.store.state
        if not c.scene_ready or state.travel['pending']:raise ValueError('请等待地图加载完成')
        old=state.travel.get('instance')
        if old and(encounter(old)is None or old['phase']!='complete'):raise ValueError('请先退出当前位面或完成挑战')
        level=resources()['levels'][mode][round_no-1]
        if c.role['level']<int(level['nOpenLevelMin']):raise ValueError('本层需要等级'+level['nOpenLevelMin'])
        if state.powers[0][0]<=0:raise ValueError('重伤时不能开始天波府挑战')
        if (round_no>progress(state.travel)['modes'][mode]['cleared']+1
                and self.c.profile['_ratings']['zhanli']<int(level['nZhanli'])):
            raise ValueError('请先通过上一层或达到本层战力要求')
        target=dict(map_id=(750000,754000)[mode],x=238594,y=106153,z=0,layer=0,direction=0.)
        token=hashlib.sha256(c.session_nonce.encode()+inner).hexdigest()
        iid=int.from_bytes(hashlib.sha256(b'local-tianbofu'+token.encode()).digest()[:8],'big')or 1
        context=dict(id=iid,plane_id=int(level['nPlaneID']),map_id=target['map_id'],
            origin=copy.deepcopy(old['origin'])if old else c.travel.current_location(),location=target,
            created=int(self.wall_clock()),phase='loading',session=c.session_nonce,hp={},dead=[],casts=[])
        packets=c.travel.change_instance(target,context,token,[wire.result(0x7fea)],replace_instance=old is not None)
        self.emit('tianbofu_entered',actor=c.role['actor_id'],mode=mode,round=round_no,instance=iid,map_id=target['map_id'])
        return packets

    def _claim(self,req):
        mode,round_no=req['mode'],req['round']
        if mode not in(0,1):raise ValueError('天波府奖励模式错误')
        row=progress(self.store.state.travel)['modes'][mode]
        if round_no<0:raise ValueError('请先通过本层')
        batch=round_no==0 or round_no>row['cleared']
        if batch:
            if row['cleared']<1:raise ValueError('请先通过本层')
            # 一键领取：客户端传层号 0（或超出进度的层号）时领取本模式全部未领层。
            floors=[n for n in range(1,row['cleared']+1)if n not in row['claimed']]
            if not floors:return [wire.claimed(mode,round_no)]
        else:
            if round_no in row['claimed']:return [wire.claimed(mode,round_no)]
            floors=[round_no]
        proposed=copy.deepcopy(self.store.state)
        claimed=ensure(proposed.travel)['modes'][mode]['claimed']
        for floor in floors:
            level=resources()['levels'][mode][floor-1];reward=resources()['rewards'][level['nRewardID']]
            for index,item in enumerate(reward['items']):
                offer=Offer(f'tianbofu.{mode}.{floor}.{index}',item['template'],item['count'],'points',0,int(item['bound']))
                self.store._offer(offer);self.store._deliver(proposed,offer,1)
            proposed.wallets['bound_silver']+=reward['bound_silver']
            claimed.append(floor)
        claimed.sort()
        self.store._commit(proposed)
        mall=self.c.active[2];mall._restore()
        for floor in floors:
            self.emit('tianbofu_reward_claimed',actor=self.c.role['actor_id'],mode=mode,round=floor)
        return [wire.claimed(mode,round_no,floors),self.snapshot(),*mall.snapshot_packets(),mall.money()]

    def handle_request(self,mid,inner):
        if mid not in wire.REQUESTS:return None
        req=wire.decode(inner,mid,self.c.role['actor_id'])
        if mid==wire.QUERY:return [self.snapshot()]
        if mid==wire.ASSISTANTS:return [wire.assistants(req)]
        if mid==wire.ENTER and self.c.instances._seen(inner):return []
        if mid==wire.LEAVE and self.c.instances._seen(inner,exiting=True):return []
        try:
            if mid==wire.ENTER:return self._enter(req,inner)
            if mid==wire.LEAVE:
                if encounter(self.store.state.travel.get('instance'))is None:raise ValueError('当前不在天波府')
                return self.c.instances._leave(inner,[wire.result(0x7fed)])
            if mid==wire.ASSIST_FLAG:
                if req not in(0,1):raise ValueError('天波府助战标记错误')
                proposed=copy.deepcopy(self.store.state);ensure(proposed.travel)['assist_flag']=req
                self.store._commit(proposed)
                return [wire.result(0x7fef),self.snapshot()]
            return self._claim(req)
        except (ValueError,PurchaseError)as error:
            self.emit('tianbofu_action_rejected',mid=mid,error=str(error))
            reply=wire.claimed(req['mode'],req['round'],code=-1)if mid==wire.CLAIM else wire.result(mid+1,-1)
            return [reply,build_system_chat(str(error),server_time=int(self.wall_clock()))]
