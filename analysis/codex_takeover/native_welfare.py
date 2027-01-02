"""福利每日签到原生界面、按原表发奖及角色存档。"""
import copy,hashlib,json,time
from pathlib import Path
import welfare_protocol as wire
import welfare_state as state
from native_purchase_store import Offer,PurchaseError,MAX_MONEY,purchase_save_guard,transaction_lock
from native_system_chat import build_system_chat
from actor_experience_rewards import commit_reward,ExperienceDeliveryError

CATALOG=Path(__file__).resolve().parent/'static/welfare/catalog.json'
GIFTS_CATALOG=Path(__file__).resolve().parent/'static/welfare/gifts_catalog.json'
ERROR=-120008

class Welfare:
    def __init__(self,mall,role,nonce,emit,*,catalog=None,gifts_catalog=None,clock=time.time,experience=None):
        self.mall,self.role,self.nonce,self.emit=mall,role,nonce,emit
        self.clock=clock;self.catalog=json.loads(CATALOG.read_bytes())if catalog is None else catalog
        self.gifts_catalog=json.loads(GIFTS_CATALOG.read_bytes())if gifts_catalog is None else gifts_catalog
        self.experience=experience

    def prepare(self,proposed,now=None):
        state.register(proposed.welfare,state.today(self.clock() if now is None else now))
        return proposed.welfare

    def account_gifts(self,gift,now):
        stamp=int(now)
        if gift['session']!=self.nonce:
            gift['session']=self.nonce;gift['online_at']=stamp;return
        elapsed=stamp-gift['online_at']
        if elapsed<0:gift['online_at']=stamp
        elif elapsed:
            gift['online']=min(2**31-1,gift['online']+elapsed);gift['online_at']=stamp

    def initial(self):
        from housing_villa_auction import world_state
        from housing_villa_progression import unlock_owned
        store=self.mall.store
        with transaction_lock(store),purchase_save_guard:
            store.assert_current_save()
            now=self.clock();proposed=copy.deepcopy(store.state);progress=self.prepare(proposed,now)
            self.account_gifts(proposed.welfare_gifts,now)
            unlock_owned(store,proposed,world_state(store))
            if progress!=store.state.welfare or proposed.furniture!=store.state.furniture or proposed.welfare_gifts!=store.state.welfare_gifts:store._commit(proposed)
            return [*self.packets(progress),self.gift_sync_packet(proposed,now)]

    def packets(self,progress):
        day=state.today(self.clock());claimed=int(progress['claimed_day']==int(day.strftime('%Y%m%d')))
        counts=sorted((int(k),v)for k,v in progress['reward_counts'].items())
        return [wire.build_data(state.bitmaps(progress,day),progress['cycle'],progress['series'],claimed,counts,progress['total']),wire.build_is(claimed)]

    def eligible(self,row,day,progress):
        date=int(day.strftime('%Y%m%d'))
        return (row['iMinLevel']<=self.role['level']<=row['iMaxLevel']
                and (not row['iStartDate']or row['iStartDate']<=date<=row['iEndDate'])
                and (not row['iRewardCount']or progress['reward_counts'].get(str(row['iID']),0)<row['iRewardCount']))

    def grant(self,proposed,row):
        if row['iIdentityExp']or row['iActivityId']:raise PurchaseError('该签到奖励的身份经验或活动条件尚未恢复')
        for tid,count in zip(row['iItemIdArray'],row['iItemNumArray']):
            offer=Offer('welfare.reward.'+str(row['iID']),tid,count,'points',0,int(row['bBound']))
            self.mall.store._offer(offer);self.mall.store._deliver(proposed,offer,1)
        for source,key in (('iMoneyType1','silver'),('iMoneyType2','bound_silver'),('iDianquan','bound_points'),('iXiuwei','xiuwei')):
            balance=proposed.wallets.get(key,0)+row[source]
            if not 0<=balance<=MAX_MONEY:raise PurchaseError('签到奖励余额超出上限')
            if row[source]:proposed.wallets[key]=balance
        if row['iMoneyType2']:
            from weekly_calendar_events import record
            record(proposed,4294,row['iMoneyType2'],self.role['level'],self.clock())
        if row['iExp']:
            import actor_experience_state
            actor_experience_state.credit(proposed,self.role,row['iExp'])
        if row['iActivePoint']:raise PurchaseError('该签到奖励的活跃度产出尚未恢复')
        counts=proposed.welfare['reward_counts'];key=str(row['iID']);counts[key]=counts.get(key,0)+1

    def claim(self,proposed,now=None):
        now=self.clock() if now is None else now
        day=state.today(now);progress=proposed.welfare;stamp=int(day.strftime('%Y%m%d'))
        if progress['claimed_day']==stamp:raise PurchaseError('今日签到奖励已经领取')
        rewards=[]
        groups=self.catalog['groups'];rows=self.catalog['rewards']
        for group in groups.values():
            if group['eRewardType']==0:
                if group['iWeekDayNum']!=day.isoweekday():continue
                candidates=[rows[str(i)]for i in group['iRewardItemIdArray']if self.eligible(rows[str(i)],day,progress)]
            elif group['eRewardType']==1:
                if progress['cycle']<group['iAccuSigninCount']or group['iID']in progress['cycle_rewards']:continue
                candidates=[rows[str(i)]for i in group['iRewardItemIdArray']if self.eligible(rows[str(i)],day,progress)]
                candidates=candidates[:1]
                progress['cycle_rewards'].append(group['iID']);progress['cycle_rewards'].sort()
            else:continue
            if not candidates:raise PurchaseError('当前等级或日期没有对应的原签到奖励')
            for row in candidates:self.grant(proposed,row);rewards.append(row['iID'])
        progress['claimed_day']=stamp
        from weekly_calendar_events import record_signin
        record_signin(proposed,self.role['level'],now)
        return wire.build_signin(rewards)

    def gift_sync_packet(self,state,now):
        gift=state.welfare_gifts;online=gift['online']
        if gift['session']==self.nonce:online=min(2**31-1,online+max(0,int(now)-gift['online_at']))
        login_days=int((state.achievements or {}).get('login_days',0))
        return wire.build_gift_state(gift['claimed'],online,login_days,now)

    def gift_row(self,gift_id):
        row=self.gifts_catalog['gifts'].get(str(gift_id))
        if row is None:raise PurchaseError('未识别的天涯有礼礼包')
        if (not row['available'] or row['take']!='GTT_TAKE_ONCE' or row['reward_type']!='GRT_ITEM'
                or len(row['items'])!=len(row['counts']) or not row['items']):
            raise PurchaseError('该天涯有礼礼包当前不可领取')
        return row

    def gift_eligible(self,row,gift,proposed):
        if row['condition']=='GCT_ONLINE_TIME':
            return gift['online']>=row['param1']
        if row['condition']=='GCT_SEVEN_LOGIN':
            days=(proposed.achievements or {}).get('login_days',0)
            return 1<=row['param1']<=days
        if row['condition']=='GCT_LEVEL_RANGE':
            return row['param1']<=self.role['level']<=row['param2']
        return False

    def grant_gift(self,proposed,row,gift_id):
        flags=1 if row['bind'] else 0
        for tid,count in zip(row['items'],row['counts']):
            offer=Offer('welfare.gift.'+str(gift_id),tid,count,'points',0,flags)
            self.mall.store._offer(offer);self.mall.store._deliver(proposed,offer,1)
        claimed=proposed.welfare_gifts['claimed'];claimed.append(gift_id);claimed.sort()
        return wire.build_gift_result(gift_id)

    def responses(self,packet,progress):
        from jingmai_protocol import build_xiuwei_sync
        from housing_villa_progression import packets as villa_packets
        return [*self.mall.snapshot_packets(),self.mall.money(),build_xiuwei_sync(self.mall.store.state.wallets.get('xiuwei',0)),packet,*self.packets(progress),*villa_packets(self.mall.store)]

    def handle_request(self,mid,inner):
        if mid==wire.PANEL_OPEN:
            if not wire.is_newbie_panel(inner,self.mall.actor):return None
            with transaction_lock(self.mall.store),purchase_save_guard:
                return [self.gift_sync_packet(self.mall.store.state,self.clock())]
        if mid not in wire.REQUESTS:return None
        with transaction_lock(self.mall.store),purchase_save_guard:
            return self._handle_request(mid,inner)

    def _handle_request(self,mid,inner):
        try:_,argument=wire.decode_request(inner,self.mall.actor)
        except ValueError as error:
            self.emit('welfare_request_rejected',actor=self.mall.actor,reason=str(error));return []
        if mid in(wire.RESIGN_INFO_REQ,wire.RESIGN_REQ):
            notice=build_system_chat('本地补签暂未开放；每日签到和奖励可正常使用。',server_time=int(self.clock()))
            return [wire.build_resign_info(),notice]if mid==wire.RESIGN_INFO_REQ else[wire.build_resign(ERROR),notice]
        store=self.mall.store
        try:
            store.assert_current_save()
            proposed=copy.deepcopy(store.state)
            now=self.clock()
            progress=self.prepare(proposed,now);gift=proposed.welfare_gifts
            self.account_gifts(gift,now)
            if mid in(wire.DATA_REQ,wire.IS_REQ):
                if progress!=store.state.welfare or gift!=store.state.welfare_gifts:store._commit(proposed)
                return self.packets(progress)
            if mid==wire.GIFT_CLAIM:
                key=self.nonce+'.'+hashlib.sha256(inner).hexdigest()
                previous=progress['history'].get(key)
                if previous is not None:return [*self.responses(bytes.fromhex(previous),progress),self.gift_sync_packet(proposed,now)]
                row=self.gift_row(argument)
                if argument in gift['claimed']:raise PurchaseError('该天涯有礼礼包已经领取')
                if not self.gift_eligible(row,gift,proposed):raise PurchaseError('尚未满足该天涯有礼礼包的领取条件')
                if len(progress['history'])>=4094:raise PurchaseError('福利事务记录已满')
                packet=self.grant_gift(proposed,row,argument);progress['history'][key]=packet.hex()
                updates=commit_reward(self.mall,self.role,proposed,'welfare',key,self.experience)
                if not updates:self.mall._restore()
                self.emit('welfare_gift_committed',actor=self.mall.actor,gift=argument,rewards=packet.hex())
                return [*updates,*self.responses(packet,progress),self.gift_sync_packet(proposed,now)]
            if argument!=0:raise PurchaseError('签到保留字段不符')
            stamp=int(state.today(now).strftime('%Y%m%d'))
            key=self.nonce+'.'+hashlib.sha256(str(stamp).encode()+inner).hexdigest()
            previous=progress['history'].get(key)
            if previous is not None:return self.responses(bytes.fromhex(previous),progress)
            # 原客户端每次登录会再次自动发送SIGNIN；已领取日期重放当日原始回执，不再发奖。
            if progress['claimed_day']==stamp:
                receipt=progress['history'].get('welfare.signin.'+str(stamp))
                return self.responses(bytes.fromhex(receipt)if receipt is not None else wire.build_signin(),progress)
            if len(progress['history'])>=4094:raise PurchaseError('签到事务记录已满')
            packet=self.claim(proposed,now);progress['history'][key]=packet.hex()
            progress['history']['welfare.signin.'+str(stamp)]=packet.hex()
            from housing_villa_auction import world_state
            from housing_villa_progression import signin
            villa=signin(store,proposed,world_state(store))
            updates=commit_reward(self.mall,self.role,proposed,'welfare',key,self.experience,villa_state=villa)
        except ExperienceDeliveryError as error:
            return [build_system_chat(str(error),server_time=int(self.clock()))]
        except (ValueError,OSError)as error:
            self.emit('welfare_gift_rejected' if mid==wire.GIFT_CLAIM else 'welfare_claim_rejected',actor=self.mall.actor,reason=str(error))
            failed=wire.build_gift_result(argument,ERROR) if mid==wire.GIFT_CLAIM else wire.build_signin(error=ERROR)
            packets=[failed,build_system_chat(str(error),server_time=int(self.clock())),*self.packets(store.state.welfare)]
            if mid==wire.GIFT_CLAIM:packets.append(self.gift_sync_packet(store.state,self.clock()))
            return packets
        if not updates:self.mall._restore()
        self.emit('welfare_claim_committed',actor=self.mall.actor,rewards=packet.hex())
        return [*updates,*self.responses(packet,progress)]
