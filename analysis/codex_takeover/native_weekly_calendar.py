"""原生周目标的查询、真实进度和原子领取。"""
import copy
from datetime import datetime
import hashlib
import json
from pathlib import Path
import time

import calendar_protocol as wire
from native_purchase_store import Offer, PurchaseError, MAX_MONEY
import weekly_calendar_state as state
from actor_experience_rewards import commit_reward, ExperienceDeliveryError

CATALOG = Path(__file__).resolve().parent / 'static/calendar/resources_weekly_catalog.json'
ERROR = -120008
MONEY = {1: 'bound_silver', 2: 'bound_points', 6: 'native_money_6', 9: 'tiankui', 11: 'native_money_11'}


class WeeklyCalendar:
    def __init__(self, mall, role, nonce, emit, *, catalog=None, clock=time.time, experience=None):
        self.mall = mall
        self.role = role
        self.nonce = nonce
        self.emit = emit
        self.clock = clock
        self.experience = experience
        self.catalog = json.loads(CATALOG.read_text(encoding='utf8')) if catalog is None else catalog

    def prepare(self, proposed):
        from weekly_calendar_events import record_signin
        now = self.clock()
        progress = state.prepare(proposed, self.role['level'], now, self.catalog)
        record_signin(proposed, self.role['level'], now)
        return progress

    def available(self):
        saved = self.mall.store.state.weekly_calendar
        return (saved['week'] == state.week_start(self.clock()) or
                any(row['levelmin'] <= self.role['level'] <= row['levelmax']
                    for row in self.catalog['levels'].values()))

    def initial(self):
        store = self.mall.store
        from actor_experience_state import packet
        if not self.available():
            return [packet(store.state, self.role)]
        proposed = copy.deepcopy(store.state)
        progress = self.prepare(proposed)
        if progress != store.state.weekly_calendar:
            store._commit(proposed)
        return [packet(store.state, self.role), *self.packets(progress)]

    def poll_replies(self):
        if self.mall.store.state.weekly_calendar['week'] == state.week_start(self.clock()) or not self.available():
            return []
        return self.initial()

    def goals(self, progress):
        now = datetime.fromtimestamp(int(self.clock()), state.LOCAL_TIME).replace(tzinfo=None)
        return [row for row in self.catalog['goals'].values()
                if row['iWeekly_level_min'] <= progress['level_min']
                and row['iWeekly_level_max'] >= progress['level_max']
                # 离线按原配置授予四个默认项；非默认孤鸿任务仍须实际分配，不能全量放开。
                and (not row['iSGuhong'] or row['IsWeeklyDefault'])
                and (not row['szBeginTime'] or datetime.strptime(row['szBeginTime'], '%Y-%m-%d %H:%M:%S') <= now)
                and (not row['szEndTime'] or now <= datetime.strptime(row['szEndTime'], '%Y-%m-%d %H:%M:%S'))]

    def levels(self, progress):
        return [row for row in self.catalog['levels'].values()
                if row['levelmin'] == progress['level_min'] and row['levelmax'] == progress['level_max']]

    def active_limit(self, progress):
        # 本地上限取当前原生等级档的末档分数，覆盖1500分奖励；不套旧默认1000截断。
        return max(row['to'] for row in self.levels(progress))

    def goal_progress(self, row, progress):
        values = [progress['statistics'].get(str(stat), 0) for stat in row['iRelatedSttArray']]
        if row['IsUseMaxTarget'] or row['iSttRelation'] not in (0, 1) or not values:
            raise PurchaseError('周目标统计关系尚未恢复')
        return sum(values) if row['iSttRelation'] == 1 else values[0]

    def goal_status(self, row, progress):
        if row['iId'] in progress['claimed']:
            return 2
        try:
            done = self.goal_progress(row, progress) >= row['iSttReqValue']
        except PurchaseError:
            done = False
        return 1 if done else 0

    def level_status(self, row, progress):
        # 客户端只按该字节是否非0判断档位已发放（无档位领取按钮），由服务端达标自动发奖并置1。
        return 1 if row['iId'] in progress['rewards'] else 0

    def packets(self, progress, request_time=0):
        from calendar_statistic_protocol import weekly_statistic_packets
        goals = self.goals(progress)
        levels = self.levels(progress)
        return [*weekly_statistic_packets(progress['statistics']),
                wire.build_weekly([(row['iId'], self.goal_status(row, progress)) for row in goals],
                                  [(row['iId'], self.level_status(row, progress)) for row in levels],
                                  level_min=progress['level_min'], level_max=progress['level_max'],
                                  through_time=0, active_limit=self.active_limit(progress),
                                  updated=progress['week'], experience=progress['experience'],
                                  last_experience=progress['last_experience'], request_time=request_time,
                                  quests=[(row['iId'], row['iCommonReward']) for row in goals if row['IsWeeklyDefault']])]

    def grant(self, proposed, reward_id):
        reward = self.catalog['rewards'][str(reward_id)]
        if reward['other_effects']:
            raise PurchaseError('周奖励含尚未恢复的额外奖励类型')
        for row in reward['grants']:
            offer = Offer('calendar.reward.' + str(reward_id), row['template_id'], row['count'], 'points', 0, row['flags'])
            self.mall.store._offer(offer)
            self.mall.store._deliver(proposed, offer, 1)
        credits = {}
        if reward['effects']['xiuwei']:
            credits['xiuwei'] = reward['effects']['xiuwei']
        for row in reward['effects']['money']:
            if row['type'] not in MONEY:
                raise PurchaseError('周奖励原生货币类型尚未恢复')
            key = MONEY[row['type']]
            credits[key] = credits.get(key, 0) + row['amount']
        for key, amount in credits.items():
            balance = proposed.wallets.get(key, 0) + amount
            if not 0 <= balance <= MAX_MONEY:
                raise PurchaseError('周奖励货币余额溢出')
            proposed.wallets[key] = balance
            if key == 'bound_silver' and amount:
                from weekly_calendar_events import record
                record(proposed, 4294, amount, self.role['level'], self.clock())

    def deliver_level_reward(self, proposed, progress, row):
        if row['bOtherRewardOpen'] and row['iBeginTime'] <= self.clock() <= row['iEndTime']:
            raise PurchaseError('当前额外周活跃奖励尚未恢复')
        if row['ExpReward']:
            from actor_experience_state import credit
            try:
                credit(proposed, self.role, row['ExpReward'])
            except ValueError as error:
                raise PurchaseError(str(error)) from error
        self.grant(proposed, row['CommonRewardid'])
        progress['rewards'].append(row['iId'])

    def grant_reached(self, proposed, progress):
        granted = []
        rows = sorted(self.levels(progress), key=lambda row: (row['from'], row['iId']))
        for row in rows:
            if row['iId'] in progress['rewards'] or progress['experience'] < row['from']:
                continue
            self.deliver_level_reward(proposed, progress, row)
            granted.append(row['iId'])
        return granted

    def complete(self, proposed, identity):
        progress = self.prepare(proposed)
        available = {row['iId']: row for row in self.goals(progress)}
        if identity not in available or identity in progress['claimed']:
            raise PurchaseError('周目标不存在或已经领取')
        row = available[identity]
        if self.goal_progress(row, progress) < row['iSttReqValue']:
            raise PurchaseError('周目标进度不足')
        if row['iRewardReqLevel'] or row['iRewardReqChallenge']:
            raise PurchaseError('周目标额外领取条件尚未恢复')
        earlier = [item['iId'] for item in available.values()
                   if item['iGroupId'] == row['iGroupId'] and item['iLevel'] < row['iLevel']]
        if any(value not in progress['claimed'] for value in earlier):
            raise PurchaseError('须先领取同组前一阶段周目标')
        if row['isCommonReward']:
            self.grant(proposed, row['iCommonReward'])
        if row['isRewardNewPlayerJifen'] or row['isRewardActivityJifen']:
            raise PurchaseError('周目标附加积分类型尚未恢复')
        if row['isRewardActive']:
            progress['experience'] = min(self.active_limit(progress),
                                         progress['experience'] + row['iRewardActive'])
        progress['claimed'].append(identity)
        self.grant_reached(proposed, progress)
        return wire.build_weekly_result(wire.WEEKLY_COMPLETE_RSP, identity)

    def reward(self, proposed, identity):
        progress = self.prepare(proposed)
        available = {row['iId']: row for row in self.levels(progress)}
        if identity not in available or identity in progress['rewards']:
            raise PurchaseError('周活跃奖励不存在或已经领取')
        row = available[identity]
        if progress['experience'] < row['from']:
            raise PurchaseError('周活跃度不足')
        reward_id = row['CommonRewardid']
        if row['bOtherRewardOpen'] and row['iBeginTime'] <= self.clock() <= row['iEndTime']:
            raise PurchaseError('当前额外周活跃奖励尚未恢复')
        self.grant(proposed, reward_id)
        if row['ExpReward']:
            from actor_experience_state import credit
            try:
                credit(proposed, self.role, row['ExpReward'])
            except ValueError as error:
                raise PurchaseError(str(error)) from error
        progress['rewards'].append(identity)
        return wire.build_weekly_result(wire.WEEKLY_REWARD_RSP, identity)

    def sync_packets(self, progress):
        from jingmai_protocol import build_xiuwei_sync
        from actor_experience_state import packet as experience_packet
        store = self.mall.store
        return [*self.mall.snapshot_packets(), self.mall.money(),
                build_xiuwei_sync(store.state.wallets.get('xiuwei', 0)), experience_packet(store.state, self.role)]

    def responses(self, packet, progress):
        return [*self.sync_packets(progress), packet, *self.packets(progress)]

    def handle_request(self, mid, inner):
        if mid not in (wire.WEEKLY_REQ, wire.WEEKLY_COMPLETE_REQ, wire.WEEKLY_REWARD_REQ):
            return None
        try:
            _, identity = wire.decode_weekly_request(inner, self.mall.actor)
        except ValueError as error:
            self.emit('weekly_calendar_request_rejected', actor=self.mall.actor, reason=str(error))
            return []
        store = self.mall.store
        if not self.available():
            if mid != wire.WEEKLY_REQ:
                reply_id = wire.WEEKLY_COMPLETE_RSP if mid == wire.WEEKLY_COMPLETE_REQ else wire.WEEKLY_REWARD_RSP
                return [wire.build_weekly_result(reply_id, identity, ERROR)]
            from native_system_chat import build_system_chat
            return [build_system_chat('当前原始周目标奖励资源仅覆盖1—170级。', server_time=int(self.clock()))]
        reply_id = wire.WEEKLY_COMPLETE_RSP if mid == wire.WEEKLY_COMPLETE_REQ else wire.WEEKLY_REWARD_RSP
        proposed = copy.deepcopy(store.state)
        try:
            progress = self.prepare(proposed)
            if mid == wire.WEEKLY_REQ:
                granted = self.grant_reached(proposed, progress)
                if granted:
                    token = self.nonce + '.' + hashlib.sha256(inner).hexdigest()
                    if proposed.actor_experience['level'] != self.role['level']:
                        if len(progress['history']) >= 4096:
                            raise PurchaseError('周目标事务记录已满')
                        progress['history'][token] = self.packets(progress, identity)[-1].hex()
                    updates = commit_reward(self.mall, self.role, proposed, 'weekly', token, self.experience)
                    if not updates:
                        self.mall._restore()
                    self.emit('weekly_calendar_committed', actor=self.mall.actor,
                              opcode=mid, identity=identity, auto_granted=granted)
                    return [*updates, *self.sync_packets(progress), *self.packets(progress, identity)]
                if progress != store.state.weekly_calendar:
                    store._commit(proposed)
                return self.packets(progress, identity)
            token = self.nonce + '.' + hashlib.sha256(inner).hexdigest()
            previous = progress['history'].get(token)
            if previous is not None:
                if progress != store.state.weekly_calendar:
                    store._commit(proposed)
                return self.responses(bytes.fromhex(previous), progress)
            if len(progress['history']) >= 4096:
                raise PurchaseError('周目标事务记录已满')
            packet = self.complete(proposed, identity) if mid == wire.WEEKLY_COMPLETE_REQ else self.reward(proposed, identity)
            progress['history'][token] = packet.hex()
            updates = commit_reward(self.mall, self.role, proposed, 'weekly', token, self.experience)
        except ExperienceDeliveryError as error:
            from native_system_chat import build_system_chat
            return [build_system_chat(str(error), server_time=int(self.clock()))]
        except (ValueError, OSError) as error:
            self.emit('weekly_calendar_rejected', actor=self.mall.actor, opcode=mid, identity=identity, reason=str(error))
            if mid == wire.WEEKLY_REQ:
                from native_system_chat import build_system_chat
                return [build_system_chat('周目标读取或保存失败：' + str(error), server_time=int(self.clock()))]
            return [wire.build_weekly_result(reply_id, identity, ERROR)]
        if not updates:
            self.mall._restore()
        self.emit('weekly_calendar_committed', actor=self.mall.actor, opcode=mid, identity=identity)
        return [*updates, *self.responses(packet, progress)]
