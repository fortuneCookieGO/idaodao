"""每周目标的角色独立进度；由背包事务统一提交。"""
from datetime import datetime, timedelta, timezone
import re
import struct

LOCAL_TIME = timezone(timedelta(hours=8))
MAX_COUNTER = 2**31 - 1


def initial():
    return dict(week=0, level_min=0, level_max=0, statistics={}, claimed=[],
                rewards=[], experience=0, last_experience=0, history={})


def week_start(now):
    stamp = datetime.fromtimestamp(now, LOCAL_TIME)
    monday = (stamp - timedelta(days=stamp.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    return int(monday.timestamp())


def validate(progress):
    if type(progress) is not dict or set(progress) != set(initial()):
        raise ValueError('每周目标存档字段错误')
    if type(progress['week']) is not int or not -2**31 <= progress['week'] <= MAX_COUNTER:
        raise ValueError('每周目标周期错误')
    for name in ('level_min', 'level_max', 'experience', 'last_experience'):
        value = progress[name]
        if type(value) is not int or not 0 <= value <= MAX_COUNTER:
            raise ValueError('每周目标计数或周期错误')
    if progress['week']:
        if week_start(progress['week']) != progress['week']:
            raise ValueError('每周目标周期必须为北京时间周一零点')
        if not 1 <= progress['level_min'] <= progress['level_max'] <= 200:
            raise ValueError('每周目标等级档错误')
    elif progress != initial():
        raise ValueError('每周目标未初始化时不能携带进度')
    statistics = progress['statistics']
    if type(statistics) is not dict or len(statistics) > 1800:
        raise ValueError('每周目标统计容量或格式错误')
    for key, value in statistics.items():
        if (type(key) is not str or re.fullmatch(r'[1-9][0-9]{0,9}', key) is None
                or int(key) > MAX_COUNTER or type(value) is not int or not 0 <= value <= MAX_COUNTER):
            raise ValueError('每周目标统计编号或计数错误')
    for name, maximum in (('claimed', 500), ('rewards', 200)):
        values = progress[name]
        if (type(values) is not list or len(values) > maximum
                or any(type(value) is not int or not 1 <= value <= MAX_COUNTER for value in values)
                or len(set(values)) != len(values)):
            raise ValueError('每周目标领取记录错误')
    history = progress['history']
    if type(history) is not dict or len(history) > 4096:
        raise ValueError('每周目标事务记录容量或格式错误')
    for key, packet in history.items():
        if type(key) is not str or re.fullmatch(r'[a-f0-9]{32}\.[a-f0-9]{64}', key) is None:
            raise ValueError('每周目标事务编号错误')
        if type(packet) is not str or re.fullmatch(r'(?:[a-f0-9]{2}){12,8000}', packet) is None:
            raise ValueError('每周目标事务响应错误')
        raw = bytes.fromhex(packet)
        size, mid, selector = struct.unpack_from('>III', raw)
        if size != len(raw) or mid != selector:
            raise ValueError('每周目标事务响应头错误')


def prepare(state, role_level, now, catalog):
    progress = state.weekly_calendar
    current_week = week_start(now)
    if type(role_level) is not int or not 1 <= role_level <= 200:
        raise ValueError('每周目标角色等级错误')
    if current_week == progress['week']:
        if not progress['level_min'] <= role_level <= progress['level_max']:
            brackets = {(int(row['levelmin']), int(row['levelmax']))
                        for row in catalog['weekly_level_rewards']
                        if int(row['levelmin']) <= role_level <= int(row['levelmax'])}
            if len(brackets) > 1:
                raise ValueError('原始每周奖励目录未唯一覆盖角色等级')
            if brackets:
                progress['level_min'], progress['level_max'] = brackets.pop()
        return progress
    if progress['week'] and current_week < progress['week']:
        raise ValueError('当前时间早于已保存的每周目标周期')
    brackets = {(int(row['levelmin']), int(row['levelmax']))
                for row in catalog['weekly_level_rewards']
                if int(row['levelmin']) <= role_level <= int(row['levelmax'])}
    if len(brackets) != 1:
        raise ValueError('原始每周奖励目录未唯一覆盖角色等级')
    minimum, maximum = brackets.pop()
    fresh = initial()
    fresh.update(week=current_week, level_min=minimum, level_max=maximum,
                 last_experience=progress['experience'] if current_week - progress['week'] == 7 * 86400 else 0,
                 history=dict(progress['history']))
    state.weekly_calendar = fresh
    return fresh


def record_stat(state, stat, amount, role_level, now, catalog):
    if type(stat) not in (str, int) or re.fullmatch(r'[1-9][0-9]{0,9}', str(stat)) is None:
        raise ValueError('每周目标统计编号错误')
    key = str(stat)
    known = {value for row in catalog['weekly_goals'] for value in str(row['iRelatedStt']).split(';')}
    if key not in known:
        raise ValueError('统计编号不在原始每周目标目录中')
    if type(amount) is not int or not 0 <= amount <= MAX_COUNTER:
        raise ValueError('每周目标统计增量错误')
    progress = prepare(state, role_level, now, catalog)
    value = progress['statistics'].get(key, 0) + amount
    if value > MAX_COUNTER:
        raise ValueError('每周目标统计溢出')
    progress['statistics'][key] = value
    return value
