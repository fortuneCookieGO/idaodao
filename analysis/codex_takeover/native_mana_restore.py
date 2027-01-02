"""Explicit online literal MP restoration; no offline credit or login grant.

Original fight83 is MP_RESTORE and fight87 MP_RESTORE_INTERVAL(ms). The
offline rule applies that integer literal per interval. Only the sole socket
owner commits, preserving all other Store resources and receipts.
"""
import copy,math,os
from native_power4 import _scope

POLICY='offline-original-mp-literal-per-interval-v1'
BAQI_POLICY='offline-shenwei-baqi-literal-per-second-v1'
DAO_YI_POLICY='offline-shendao-daoyi-out-of-combat-restore-v1'
CUSTOM_RESOURCE_POLICY='offline-all-career-custom0-restore-v1'

# Auto-recovering careers for custom0 (power index 9):
#   0 真武(阴): fight[75]=10/s in/out of combat
#   2 神威(霸气): fight[75] (~246..286/s) in/out of combat, paused during 背水一击
#   4 唐门(机巧): fight[75]=25/s in/out of combat (native_career_tick_owner delegates to existing in live mode)
#   5 五毒(蜃气): ~5%/s in combat, ~10%/s out of combat (原蜃楼随时间回复蜃气，fight[75]表值为0)
#   7 天香(香意): fight[75]=2/s in combat, 10/s out of combat
#   8 神刀(刀意): 0 in combat (native_shendao_mechanics handles +3/+6/s), 10/s out of combat
#   9 移花(玉灵): 3/s in combat, 10/s out of combat
#  10 从龙(龙芒): 0 in combat (native_conglong_mechanics handles +1/+10/s), 10/s out of combat
#  13 万象(文墨): fight[75]=2/s in combat, 10/s out of combat
# Excluded intentionally: 1 太白(剑意), 3 丐帮(力/技), 6 少林(禅意脱战衰减), 11 雪衣(光/影), 12 长生(凤仪脱战衰减).
AUTO_CUSTOM0_CAREERS=frozenset((0,2,4,5,7,8,9,10,13))


class CustomResourceRestore:
    """Unified live-mode custom0 (power index 9) restoration across all 14 careers."""
    def __init__(self,store,effect,profile,active,entry_skills,in_combat,emit,*,clock):
        self.store=store;self.effect=effect;self.profile=profile;self.active=active
        self.entry_skills=entry_skills;self.in_combat=in_combat;self.emit=emit;self.clock=clock;self.reset()
    def reset(self):self.last=None;self.key=None;self.credit=0.;self.spec=None
    def _shenwei_backwater_locked(self,now):
        e=self.entry_skills()
        if e is None:return False
        back=(e.state or{}).get('career_semantics',{}).get('2',{}).get('statuses',{}).get('backwater')
        return bool(back and now<back.get('until',0))
    def _rate(self,cid,prof,maximum,combat,now):
        fight=prof.get('fight') or ()
        f75=fight[75] if len(fight)>75 and type(fight[75])is int and fight[75]>0 else 0
        if cid==0:return f75 or 10
        if cid==2:return 0 if self._shenwei_backwater_locked(now) else f75
        if cid==4:return f75 or 25
        if cid==5:return max(1,maximum//20) if combat else max(1,maximum//10)
        if cid==7:return (f75 or 2) if combat else max(f75,10)
        if cid==8:return 0 if combat else 10
        if cid==9:return 3 if combat else 10
        if cid==10:return 0 if combat else 10
        if cid==13:return (f75 or 2) if combat else max(f75,10)
        return 0
    def poll(self,*,now=None):
        if os.environ.get('TD_FAST_MOVEMENT')!='1':return[]
        if now is None:now=self.clock()
        if not isinstance(now,(int,float))or not math.isfinite(now):self.reset();return[]
        prof=self.profile()
        if not prof or prof.get('id') not in AUTO_CUSTOM0_CAREERS:self.reset();return[]
        cid=prof['id']
        try:scope=_scope(self.active(),self.store.actor)
        except (ValueError,OSError):scope=None
        if scope is None or self.store.state.powers[0][0]<=0:self.reset();return[]
        maximum=prof.get('powers',[0]*10)[9] if len(prof.get('powers',()))>9 else 0
        if type(maximum)is not int or maximum<=0:self.reset();return[]
        old=self.effect.powers.get(9)
        from native_item_effects import build_power_sync
        combat=bool(self.in_combat())
        amount=self._rate(cid,prof,maximum,combat,now)
        spec=(cid,amount,maximum)
        if old is None or old[1]!=maximum:
            cur=maximum if old is None else min(maximum,max(0,old[0]))
            new=(cur,maximum);self.effect.powers[9]=new
            self.last=now;self.key=scope;self.spec=spec;self.credit=0.
            return[build_power_sync(self.store.actor,{9:new})]
        if amount<=0:
            self.last=now;self.key=scope;self.spec=spec;self.credit=0.
            return[]
        if self.last is None or scope!=self.key or spec!=self.spec or not 0<=now-self.last<=2:
            self.credit=0.
        else:
            self.credit+=now-self.last
        self.last=now;self.key=scope;self.spec=spec
        count=int(self.credit+1e-9)
        if count<=0:return[]
        self.credit=max(0.,self.credit-count)
        cur,mx=old
        if cur>=mx:return[]
        new=(min(mx,cur+amount*count),mx)
        if new==old:return[]
        self.effect.powers[9]=new
        return[build_power_sync(self.store.actor,{9:new})]


class DaoyiRestore:
    """Shendao out-of-combat custom0 (刀意, power index 9, max 100) restoration.

    In combat, native_shendao_mechanics._tick restores 3/s (6/s in Canghai).
    Out of combat (脱战状态), restores +10 DaoYi per second up to 100 in live mode
    so the player is not stuck at depleted DaoYi between fights.
    """
    def __init__(self,store,effect,profile,active,entry_skills,in_combat,emit,*,clock):
        self.store=store;self.effect=effect;self.profile=profile;self.active=active
        self.entry_skills=entry_skills;self.in_combat=in_combat;self.emit=emit;self.clock=clock;self.reset()
    def reset(self):self.last=None;self.key=None;self.credit=0.;self.spec=None
    def poll(self,*,now=None):
        if os.environ.get('TD_FAST_MOVEMENT')!='1':return[]
        if now is None:now=self.clock()
        if not isinstance(now,(int,float))or not math.isfinite(now):self.reset();return[]
        prof=self.profile()
        if not prof or prof.get('id')!=8:self.reset();return[]
        try:scope=_scope(self.active(),self.store.actor)
        except (ValueError,OSError):scope=None
        if scope is None or self.store.state.powers[0][0]<=0:self.reset();return[]
        maximum=prof.get('powers',[0]*10)[9] if len(prof.get('powers',()))>9 else 100
        if type(maximum)is not int or maximum<=0:maximum=100
        old=self.effect.powers.get(9)
        from native_item_effects import build_power_sync
        if old is None or old[1]!=maximum:
            cur=maximum if old is None else min(maximum,max(0,old[0]))
            new=(cur,maximum);self.effect.powers[9]=new
            self.last=now;self.key=scope;self.spec=(10,maximum);self.credit=0.
            return[build_power_sync(self.store.actor,{9:new})]
        if self.in_combat():
            self.last=now;self.key=scope;self.spec=(10,maximum);self.credit=0.
            return[]
        amount=10;spec=(amount,maximum)
        if self.last is None or scope!=self.key or spec!=self.spec or not 0<=now-self.last<=2:
            self.credit=0.
        else:
            self.credit+=now-self.last
        self.last=now;self.key=scope;self.spec=spec
        count=int(self.credit+1e-9)
        if count<=0:return[]
        self.credit=max(0.,self.credit-count)
        cur,mx=old
        if cur>=mx:return[]
        new=(min(mx,cur+amount*count),mx)
        if new==old:return[]
        self.effect.powers[9]=new
        return[build_power_sync(self.store.actor,{9:new})]


class BaqiRestore:
    """Shenwei passive custom0 (霸气, power index 9) restoration.

    Uses original fight[75] (E_RES_ATTR_CUSTOM_0_RESTORE, e.g. 286/s at lv170)
    per 1000ms while alive and scene-ready, paused whenever 背水一击 (backwater)
    is active (matching native buff 151110 BaqiRestore*-1).
    """
    def __init__(self,store,effect,profile,active,entry_skills,emit,*,clock):
        self.store=store;self.effect=effect;self.profile=profile;self.active=active
        self.entry_skills=entry_skills;self.emit=emit;self.clock=clock;self.reset()
    def reset(self):self.last=None;self.key=None;self.credit=0.;self.spec=None
    def _locked(self,now):
        e=self.entry_skills()
        if e is None:return False
        back=(e.state or{}).get('career_semantics',{}).get('2',{}).get('statuses',{}).get('backwater')
        return bool(back and now<back.get('until',0))
    def poll(self,*,now=None):
        if os.environ.get('TD_FAST_MOVEMENT')!='1':return[]
        if now is None:now=self.clock()
        if not isinstance(now,(int,float))or not math.isfinite(now):self.reset();return[]
        prof=self.profile()
        if not prof or prof.get('id')!=2:self.reset();return[]
        try:scope=_scope(self.active(),self.store.actor)
        except (ValueError,OSError):scope=None
        if scope is None or self.store.state.powers[0][0]<=0:self.reset();return[]
        fight=prof.get('fight') or ()
        maximum=prof.get('powers',[0]*10)[9] if len(prof.get('powers',()))>9 else 0
        amount=fight[75] if len(fight)>75 else 0
        if type(maximum)is not int or maximum<=0 or type(amount)is not int or amount<=0:
            self.reset();return[]
        old=self.effect.powers.get(9)
        from native_item_effects import build_power_sync
        if old is None or old[1]!=maximum:
            cur=maximum if old is None else min(maximum,max(0,old[0]))
            new=(cur,maximum);self.effect.powers[9]=new
            self.last=now;self.key=scope;self.spec=(amount,maximum);self.credit=0.
            return[build_power_sync(self.store.actor,{9:new})]
        if self._locked(now):
            self.last=now;self.key=scope;self.spec=(amount,maximum);self.credit=0.
            return[]
        spec=(amount,maximum)
        if self.last is None or scope!=self.key or spec!=self.spec or not 0<=now-self.last<=2:
            self.credit=0.
        else:
            self.credit+=now-self.last
        self.last=now;self.key=scope;self.spec=spec
        count=int(self.credit+1e-9)
        if count<=0:return[]
        self.credit=max(0.,self.credit-count)
        cur,mx=old
        if cur>=mx:return[]
        new=(min(mx,cur+amount*count),mx)
        if new==old:return[]
        self.effect.powers[9]=new
        return[build_power_sync(self.store.actor,{9:new})]

class ManaRestore:
    def __init__(self,store,effect,profile,active,blocked,emit,*,clock):
        self.store=store;self.effect=effect;self.profile=profile;self.active=active
        self.blocked=blocked;self.emit=emit;self.clock=clock;self.retry=0.;self.log_at=0.;self.reset()
    def reset(self):self.last=None;self.key=None;self.credit=0.;self.spec=None
    def poll(self,*,action=None):
        if action is None:now=self.clock()
        else:
            from native_career_action_read import ActionRead
            if type(action)is not ActionRead or action.owner.c.mana_restore is not self:
                raise ValueError('MP restoration requires its original action owner')
            action.validate();now=action.at
        if not isinstance(now,(int,float))or not math.isfinite(now):self.reset();return[]
        retry_now=self.clock()if action is not None else now
        if retry_now<self.retry:self.reset();return[]
        try:scope=_scope(self.active(),self.store.actor)
        except (ValueError,OSError):scope=None
        if scope is None or self.store.state.powers[0][0]<=0 or self.blocked(scope,now):self.reset();return[]
        fight=self.profile()['fight'];amount,interval=fight[83],fight[87]
        if type(amount)is not int or amount<0 or type(interval)is not int or not 1000<=interval<=20000:
            self.reset();return[]
        before=(self.last,self.key,self.credit,self.spec)
        spec=(amount,interval);seconds=interval/1000
        if self.last is None or scope!=self.key or spec!=self.spec or not 0<=now-self.last<=2:
            self.credit=0.
        else:self.credit+=now-self.last
        self.last=now;self.key=scope;self.spec=spec
        count=int((self.credit+1e-9)/seconds);self.credit=max(0,self.credit-count*seconds)
        old=self.store.state.powers[1];cur,maximum=old;new=(min(maximum,cur+amount*count),maximum)
        if new==old:return[]
        from native_item_effects import build_power_sync
        packet=build_power_sync(self.store.actor,{1:new})
        from native_purchase_store import resource_power_draft
        proposed=resource_power_draft(self.store,1,new)
        from native_resource_tick_receipt import commit as commit_tick
        try:commit_tick(self,proposed)
        except OSError as error:
            if action is not None:
                self.last,self.key,self.credit,self.spec=before
                raise
            self.reset();self.retry=now+2
            if now>=self.log_at:
                self.log_at=now+30
                try:self.emit('offline_mana_restore_io_failure',error=str(error)[:256])
                except OSError:pass
            return[]
        self.effect.powers[1]=new
        if action is not None:action.record_resource(self,self.store._resource_tick_receipts[-1])
        try:self.emit('offline_mana_restored',actor=self.store.actor,before=old,after=new,
                      amount_literal=amount,interval_ms=interval,policy=POLICY,original_server_tick_proven=False)
        except OSError:pass
        return[packet]
