"""原剧情树和出师后任务，使用持久化节点防止分支奖励重领。"""
import ast
import json
import operator
import re
from functools import cache
from secrets import randbelow

import child_protocol as protocol
import native_child_catalog as catalog
from child_care import week as care_week
from child_state import postcard_count
from achievement_events import record
from companion_rewards import deliver
from native_purchase_store import PurchaseError


@cache
def trees():
    return json.loads((catalog.RESOURCE_DIR / 'action_trees.json').read_text(encoding='utf-8'))['trees']


@cache
def groups():
    return [r for r in json.loads((catalog.RESOURCE_DIR / 'ActionTreeGroupTable_0_rows.json').read_text(encoding='utf-8'))
            if 'm_iGroupId' in r]


def progress(children, child):
    return children.setdefault('tour_progress', {}).setdefault(str(child['rid']),
        dict(group=0, tree=0, node=0, active=0, completed=[], records=[]))


def condition(text, child, journey):
    if not text:
        return True
    match = re.fullmatch(r'if\s*(.*?)\s*then\s+return true\s+else\s+return false\s+end', text.strip())
    if match is None:
        raise PurchaseError('游历条件未识别：' + text)
    expression = match[1]
    functions = {
        'GetChildAttr': lambda slot: child['prime'][slot],
        'GetChildPower': lambda slot: child['powers'][slot][0],
        'ChildGetGrouthDay': lambda: child['growth'][1],
        'ChildCheckChangeFashion': lambda: bool(child['fashion']['changed']),
        'ChildCheckCompleteTree': lambda tid: tid in journey['completed'],
        'ChildCheckCompleteNode': lambda tid, nid: [tid, nid] in journey['records'],
    }
    def evaluate(node):
        if isinstance(node, ast.Constant) and type(node.value) in (int, bool):
            return node.value
        if isinstance(node, ast.Name) and node.id in ('true', 'false'):
            return node.id == 'true'
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in functions and not node.keywords:
            return functions[node.func.id](*(evaluate(a) for a in node.args))
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            return evaluate(node.left) + evaluate(node.right)
        if isinstance(node, ast.BoolOp) and isinstance(node.op, (ast.And, ast.Or)):
            return (all if isinstance(node.op, ast.And) else any)(evaluate(value) for value in node.values)
        if isinstance(node, ast.Compare):
            operations = {ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt,
                          ast.LtE: operator.le, ast.Gt: operator.gt, ast.GtE: operator.ge}
            left = evaluate(node.left)
            for op, right in zip(node.ops, node.comparators):
                right = evaluate(right)
                if type(op) not in operations or not operations[type(op)](left, right):
                    return False
                left = right
            return True
        raise PurchaseError('游历条件表达式未识别。')
    return bool(evaluate(ast.parse(expression, mode='eval').body))


def _draw(rows, key):
    weights = [max(0, int(row[key])) for row in rows]
    # 原树8007的两个随机候选都为0；离线按等权处理这个明确的资源缺口。
    if not any(weights):
        weights = [1] * len(rows)
    total = sum(weights)
    choice = randbelow(total)
    for row, weight in zip(rows, weights):
        choice -= weight
        if choice < 0:
            return row
    raise PurchaseError('游历没有可选剧情。')


def _reward_node(store, proposed, child, journey, node, career):
    for reward in node['rewards']:
        kind = reward['m_eRewardType']
        first, amount = int(reward['m_iPram1']), int(reward['m_iPram2'])
        if kind == 'E_ATNR_ATTR':
            cap = catalog.training_cap(career, child, 1, first) if first < 5 else 2**31 - 1
            before = child['prime'][first]
            child['prime'][first] = max(0, before + min(amount, max(0, cap - before)))
        elif kind == 'E_ATNR_POWER':
            rule = catalog.index('powers')[first + 1]
            child['powers'][first][0] = min(int(rule['iUpperBound']), max(int(rule['iLowerBound']), child['powers'][first][0] + amount))
        elif kind == 'E_ATNR_COMMON':
            deliver(store, proposed, first)
        elif kind == 'E_ATNR_RECORD_NODE':
            entry = [journey['tree'], first]
            if entry not in journey['records']:
                journey['records'].append(entry)
        elif kind == 'E_ATNR_CARD':
            cards = proposed.children['cards']
            card = next((r for r in cards['entries'] if r['id'] == first), None)
            if card is None:
                card = dict(id=first, sources=[])
                cards['entries'].append(card)
                deliver(store, proposed, int(catalog.index('postcards')[first]['m_iRewardId']))
                record(proposed, 273)
            if not any(source[0] == child['index'] for source in card['sources']):
                card['sources'].append([child['index'], int(store.wall_clock())])
        elif kind == 'E_ATNR_DIALOG':
            proposed.children.setdefault('pending_chats', {})[str(child['rid'])] = first
        elif kind != 'E_ATNR_NONE':
            raise PurchaseError('游历奖励类型未识别：' + kind)


def _enter(store, proposed, child, journey, node_id, career):
    tree = trees()[str(journey['tree'])]
    nodes = {int(n['m_iID']): n for n in tree['nodes']}
    visited = set()
    while True:
        if node_id in visited:
            raise PurchaseError('游历剧情存在循环。')
        visited.add(node_id)
        node = nodes[node_id]
        journey['node'] = node_id
        journey.setdefault('route', []).append(node_id)
        if len(journey['route']) > 50:
            raise PurchaseError('游历路线超过原生容量。')
        _reward_node(store, proposed, child, journey, node, career)
        options = [nodes[int(r['v'])] for r in node['children'] if 'v' in r
                   and condition(nodes[int(r['v'])]['m_sCondition'], child, journey)]
        if not options:
            journey['active'] = child['tour'][1] = 0
            if journey['group'] in map(int, catalog.common()['iTourActionTreeGroupId'].split(';')):
                record(proposed, 267)
            record(proposed, 282, (journey['tree'],))
            if journey['tree'] not in journey['completed']:
                journey['completed'].append(journey['tree'])
            return
        if node['m_eNodeType'] != 'E_ATN_RANDOM':
            return
        node_id = int(_draw(options, 'm_iNodeWeight')['m_iID'])


def start(store, proposed, child, group, career):
    journey = progress(proposed.children, child)
    if journey['active']:
        raise PurchaseError('请先完成当前游历剧情。')
    graduation = group == 6 and child['growth'][0] == 2 and 6004 not in journey['completed']
    if not graduation and group not in map(int, catalog.common()['iTourActionTreeGroupId'].split(';')):
        raise PurchaseError('游历地点无效。')
    if not graduation and child['tour'][0] <= 0:
        raise PurchaseError('师妹游历次数不足。')
    candidates = [r for r in groups() if int(r['m_iGroupId']) == group and r['m_iTreeId'] in trees()
                  and (r['m_iNotRepeat'] != '1' or int(r['m_iTreeId']) not in journey['completed'])
                  and condition(r.get('m_sCondition', ''), child, journey)]
    if not candidates:
        raise PurchaseError('此处暂无满足条件的新剧情。')
    certain = [r for r in candidates if r['m_isCertainly'] == '1']
    rule = min(certain, key=lambda r: int(r['m_iCertainPrior'])) if certain else _draw(candidates, 'm_iWeight')
    tree_id = int(rule['m_iTreeId'])
    if not graduation:
        child['tour'][0] -= 1
    child['tour'][1] = 1
    journey.update(group=group, tree=tree_id, active=1, route=[])
    _enter(store, proposed, child, journey, int(trees()[str(tree_id)]['m_iRootId']), career)
    return journey


def select(store, proposed, child, command, career):
    journey = progress(proposed.children, child)
    if not journey['active'] or (command['tree'], command['node']) != (journey['tree'], journey['node']):
        raise PurchaseError('游历节点已改变，请重新打开当前剧情。')
    nodes = {int(n['m_iID']): n for n in trees()[str(journey['tree'])]['nodes']}
    current = nodes[journey['node']]
    options = [int(r['v']) for r in current['children'] if 'v' in r]
    selected = command['choice']
    if selected not in options or not condition(nodes[selected]['m_sCondition'], child, journey):
        raise PurchaseError('该剧情选项不可用。')
    _enter(store, proposed, child, journey, selected, career)
    return journey


def auto_select(store, proposed, child, career):
    journey = progress(proposed.children, child)
    if not journey['active']:
        available = sorted({int(r['m_iGroupId']) for r in groups()
                            if 1 <= int(r['m_iGroupId']) <= 5 and r['m_iTreeId'] in trees()
                            and (r['m_iNotRepeat'] != '1' or int(r['m_iTreeId']) not in journey['completed'])
                            and condition(r.get('m_sCondition', ''), child, journey)})
        if not available:
            raise PurchaseError('暂无满足条件的新游历。')
        start(store, proposed, child, available[randbelow(len(available))], career)
    while journey['active']:
        nodes = {int(n['m_iID']): n for n in trees()[str(journey['tree'])]['nodes']}
        options = [int(r['v']) for r in nodes[journey['node']]['children'] if 'v' in r
                   and condition(nodes[int(r['v'])]['m_sCondition'], child, journey)]
        if not options:
            raise PurchaseError('当前游历没有满足条件的选项。')
        # 离线自动游历在选择节点走原资源顺序中的首个可用选项；随机节点仍按原权重。
        select(store, proposed, child, dict(tree=journey['tree'], node=journey['node'], choice=options[0]), career)
    return journey


def answer_chat(proposed, child, chat_id, option_id):
    pending = proposed.children.get('pending_chats', {})
    if pending.get(str(child['rid'])) != chat_id:
        raise PurchaseError('这段对话已经结束，请重新与师妹交谈。')
    chat = catalog.index('chats')[chat_id]
    option = catalog.index('chat_options').get(option_id)
    if option is None or option['m_iChatOptionIdName'] not in chat['m_Option'].split(';'):
        raise PurchaseError('该对话选项不可用。')
    if option['m_RewardType'] == 'E_CCORT_QINGMI':
        cap = int(catalog.index('powers')[11]['iUpperBound'])
        child['powers'][10][0] = min(cap, max(0, child['powers'][10][0] + int(option['m_RewardValue'])))
    elif option['m_RewardType'] != 'E_CCORT_QUERY_POWER':
        raise PurchaseError('师妹对话奖励类型未识别。')
    del pending[str(child['rid'])]
    if not pending:
        proposed.children.pop('pending_chats')


def collect_cards(store, proposed, count):
    cards = proposed.children['cards']
    stages = sorted(catalog.rows('postcard_collections'), key=lambda r: int(r['m_iCardCount']))
    next_stage = next((r for r in stages if int(r['m_iCardCount']) > cards['collect_value']), None)
    if next_stage is None or count != int(next_stage['m_iCardCount']) or postcard_count(cards) < count:
        raise PurchaseError('请按顺序领取已达成的明信片收集奖励。')
    deliver(store, proposed, int(next_stage['m_iRewardId']))
    cards['collect_value'] = count


def accept_quests(child, quest_ids, now, children):
    if child['growth'][0] != 2:
        raise PurchaseError('师妹出师后可安排任务。')
    # 真实客户端会把当前选中的那一个任务 ID 填进 3 个槽位（例如 8,8,8），
    # 这并不表示要同时派三份相同任务；按顺序去重后开始实际选中的任务。
    ids = list(dict.fromkeys(qid for qid in quest_ids if qid))
    if not ids:
        raise PurchaseError('请选择不同的师妹任务。')
    if any(not entry[3] for entry in child['quest']['entries']):
        raise PurchaseError('师妹还有未完成的任务。')
    entries = []
    for qid in ids:
        rule = catalog.index('quests').get(qid)
        if rule is None or child['level'] < int(rule['nChildLevelRequired']):
            raise PurchaseError('师妹等级不足以接受该任务。')
        if rule['eExclusiveType'] != 'E_CQET_NONE':
            last = next((r for r in children['exclusive_quests'] if r[0] == qid), None)
            if last and care_week(last[1]) >= care_week(now):
                raise PurchaseError('该远行游历本周已安排。')
            if last:
                last[1] = now
            else:
                children['exclusive_quests'].append([qid, now])
        entries.append([qid, int(rule['nPiLaoAdd']), int(rule['nExpAdd']), 0])
    child['quest'].update(updated=now, entries=entries, exclusive_count=child['quest']['exclusive_count'] + 1)


def settle_quests(store, proposed, child, now):
    quest = child['quest']
    changed = False
    deadline = quest['updated']
    for entry in quest['entries']:
        rule = catalog.index('quests')[entry[0]]
        deadline += int(rule['nQuestTime'])
        if entry[3] or now < deadline:
            continue
        deliver(store, proposed, int(rule['nCommonRewardID']))
        child['exp'] += entry[2]
        levels = catalog.index('levels')
        while child['level'] < max(levels) and child['exp'] >= int(levels[child['level']]['Experience']):
            child['exp'] -= int(levels[child['level']]['Experience'])
            child['level'] += 1
        entry[3] = 1
        changed = True
    return changed
