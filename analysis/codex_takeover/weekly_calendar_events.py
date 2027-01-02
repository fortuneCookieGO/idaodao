"""将真实玩法、签到和购买结果纳入同一原子事务的每周统计。"""
from functools import lru_cache
import json
from pathlib import Path
from native_items import NormalItem
from weekly_calendar_state import record_stat, week_start, prepare as prepare_state


@lru_cache(maxsize=1)
def catalog():
    return json.loads((Path(__file__).resolve().parent / 'static/calendar/resources_weekly_catalog.json').read_text(encoding='utf8'))


@lru_cache(maxsize=1)
def fish_templates():
    from identity_fishing_catalog import Catalog
    return {fish_id: int(row['nItemId']) for fish_id, row in Catalog().rows('Data.Table.Fish.FishTable', 'nFishId').items()}


@lru_cache(maxsize=1)
def escort_statistics():
    rows = json.loads((Path(__file__).resolve().parent / 'static/calendar/resources_escort_default_mapping.json').read_text(encoding='utf8'))['safe_routes']
    return {row['key']: tuple(row['confirmed_statistics']) for row in rows}


def prepare(proposed, level, now):
    if (proposed.weekly_calendar['week'] != week_start(now)
            and not any(int(row['levelmin']) <= level <= int(row['levelmax'])
                        for row in catalog()['weekly_level_rewards'])):
        return False
    prepare_state(proposed, level, now, catalog())
    return True


def record(proposed, stat, amount, level, now):
    if not prepare(proposed, level, now):
        return False
    record_stat(proposed, stat, amount, level, now, catalog())
    return True


def record_signin(proposed, level, now):
    from welfare_state import today
    from welfare_protocol import build_signin
    stamp = today(now).strftime('%Y%m%d')
    progress = proposed.welfare
    key = 'calendar.signin.' + stamp
    if progress['claimed_day'] != int(stamp) or key in progress['history']:
        return
    if len(progress['history']) >= 4096:
        raise ValueError('签到事务记录已满')
    if record(proposed, 7105, 1, level, now):
        progress['history'][key] = build_signin().hex()
    from native_medal_challenges import record_statistics
    record_statistics(proposed, {8603: 1, 20374: 1, 20413: 1, 20452: 1}, now)


def record_identity(proposed, before, operation, command, level, now):
    changes = {}
    medal_statistics = {}
    fixed = {'cook': 4281, 'arrest_finish': 4282, 'assassination_success': 7093, 'pet_shop_purchase': 7094}
    if operation in fixed:
        changes[fixed[operation]] = 1
    if operation == 'arrest_finish':
        medal_statistics.update({8649: 1, 20395: 1, 20434: 1, 20473: 1})
    elif operation == 'treasure_single':
        changes[4278] = command['count']
        medal_statistics.update({8622: command['count'], 20394: command['count'],
                                 20433: command['count'], 20472: command['count']})
    elif operation == 'escort_finish':
        old_contracts = before.identity['activities'].get('contracts')
        contracts = proposed.identity['activities'].get('contracts')
        if old_contracts and contracts:
            old_escort, escort = old_contracts['escort'], contracts['escort']
            active = old_escort['active']
            if (active and active['id'] == command['id'] and not escort['active']
                    and active['id'] not in old_escort['completed'] and active['id'] in escort['completed']):
                medal_statistics.update({8683: 1, 20408: 1, 20447: 1, 20486: 1})
                statistics = escort_statistics().get(active['route_key'])
                if statistics is not None:
                    # 原SAFE表达式相同、哈希独立；只记这次完成，不回填旧4276累计。
                    for stat in statistics:
                        changes[stat] = 1
    fishing = proposed.identity['activities'].get('fishing')
    old_fishing = before.identity['activities'].get('fishing')
    if fishing and old_fishing:
        delta = fishing['completed'] - old_fishing['completed']
        session = fishing['session']
        if delta > 0 and session['phase'] == 'completed':
            template = fish_templates()[session['caught_fish_id']]
            weight = session['caught_weight']
            old_amount = sum(item.count for item in before.items if type(item) is NormalItem and item.template_id == template and item.fish_weight == weight)
            new_amount = sum(item.count for item in proposed.items if type(item) is NormalItem and item.template_id == template and item.fish_weight == weight)
            if new_amount - old_amount >= delta:
                changes[7500] = delta
                medal_statistics.update({8808: delta, 20393: delta, 20432: delta, 20471: delta})
    if medal_statistics:
        from native_medal_challenges import record_statistics
        record_statistics(proposed, medal_statistics, now)
    for stat, amount in changes.items():
        if not record(proposed, stat, amount, level, now):
            return {}
    return changes
