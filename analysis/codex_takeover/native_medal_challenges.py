"""Quick completion and experience claims for the installed ordinary medal seasons."""

from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime
from functools import cache
import json
import struct
from xml.etree import ElementTree

import medal_protocol
import native_medals
from native_items import NormalItem, response
from skill_protocol import request_body
from weekly_calendar_state import LOCAL_TIME


DATA_SYNC, INFO_SYNC = 0x2009, 0x200a
REWARD_REQ, REWARD_RSP = 0x200c, 0x200d
QUICK_REQ, QUICK_RSP = 0x2010, 0x2011
AVAILABLE, COMPLETE, CLAIMED = 1, 2, 3
TICKET = native_medals.CHALLENGE_TICKET


@dataclass(frozen=True)
class Challenge:
    medal: str
    group: int
    statistic: int
    target: int
    tickets: int
    experience: int


@cache
def catalogue():
    resource = native_medals.RESOURCE
    seasons = native_medals.seasons()
    groups = {}
    for file, medal, suffix in ((1163998154, '37.0', 'S37'), (90134452, '1012.1001', 'F12'),
                                (757459124, native_medals.YUNHAI_SEASON, 'S12'),
                                (43316613, '38.0', 'S38'), (22669641, '1013.1001', 'F13'),
                                (180497385, '39.0', 'S39'), (253836598, '1014.1001', 'F14')):
        source = resource / f'MedalChallengeGroupTable_{file}.xml'
        root = ElementTree.fromstring(source.read_text('utf-8-sig').replace('[XlsProp]', 'XlsProp'))
        if root.get('ObjName') != f'Data.Table.Medal.MedalChallengeGroupTable_{suffix}':
            raise ValueError('Unexpected medal challenge group table')
        start_season, end_season = seasons[medal]['window']
        for row in root.findall('.//m_Items[@iID]'):
            group = int(row.attrib['iID'])
            start, end = (datetime.fromisoformat(row.attrib[field]).replace(tzinfo=LOCAL_TIME).timestamp()
                          for field in ('szStartTime', 'szEndTime'))
            if (group in groups or f"{row.attrib['iSeasonId']}.{row.attrib['iMedalId'] or '0'}" != medal
                    or not start_season <= start < end <= end_season):
                raise ValueError('Invalid medal challenge group')
            groups[group] = medal, start, end

    rows = json.loads((resource / 'MedalChallengeTable_180454217.xml.rows.json').read_bytes())['rows']
    challenges = {}
    for entry in rows:
        row = entry['attributes']
        medal = f"{row.get('iSeasonId')}.{row.get('iMedalId') or '0'}"
        if medal not in seasons:
            continue
        group = int(row['iGroupID'])
        if group not in groups or groups[group][0] != medal:
            raise ValueError('Invalid medal challenge group reference')
        challenge = int(row['iID'])
        statistic, target = int(row['iRelatedStt']), int(row['iSttReqValue'])
        tickets, experience = int(row['iQuickCompleteItemNum']), int(row['iRewardMedalExp'])
        if (challenge in challenges or statistic <= 0 or target <= 0
                or int(row['iQuickCompleteItemId']) != TICKET or tickets <= 0 or experience <= 0):
            raise ValueError('Invalid original medal challenge')
        challenges[challenge] = Challenge(medal, group, statistic, target, tickets, experience)
    if len(groups) != 42 or len(challenges) != 318:
        raise ValueError('Incomplete ordinary medal challenge catalogue')
    return groups, challenges


def validate(progress):
    if type(progress) is not dict:
        raise ValueError('Invalid medal challenge progress')
    _, challenges = catalogue()
    valid_ids = {str(challenge) for challenge in challenges}
    if any(key not in valid_ids or type(state) is not int or state not in (COMPLETE, CLAIMED)
           for key, state in progress.items()):
        raise ValueError('Invalid persisted medal challenge')


def validate_progress(progress, states):
    if type(progress) is not dict:
        raise ValueError('Invalid medal challenge statistic progress')
    _, challenges = catalogue()
    targets = {str(challenge): row.target for challenge, row in challenges.items()}
    if any(key not in targets or type(value) is not int or not 0 < value < targets[key]
           or states.get(key, AVAILABLE) != AVAILABLE for key, value in progress.items()):
        raise ValueError('Invalid medal challenge statistic progress')


def record_statistics(state, statistics, now):
    groups, challenges = catalogue()
    active = {group for group, (_, start, end) in groups.items() if start <= now < end}
    for challenge, row in challenges.items():
        if row.group not in active or row.statistic not in statistics:
            continue
        key = str(challenge)
        if state.medal_challenges.get(key, AVAILABLE) != AVAILABLE:
            continue
        progress = state.medal_challenge_progress.get(key, 0) + statistics[row.statistic]
        if progress >= row.target:
            state.medal_challenge_progress.pop(key, None)
            state.medal_challenges[key] = COMPLETE
        else:
            state.medal_challenge_progress[key] = progress


def recover_signins(state, now):
    # months 记录登录日期，history 才是已提交的签到领奖事实。
    dates = {key.removeprefix('calendar.signin.') for key in state.welfare['history']
             if key.startswith('calendar.signin.')}
    if state.welfare['claimed_day']:
        dates.add(str(state.welfare['claimed_day']))
    previous = dict(state.medal_challenges)
    for stamp in sorted(dates):
        signed_at = datetime.strptime(stamp, '%Y%m%d').replace(tzinfo=LOCAL_TIME).timestamp()
        if signed_at <= now:
            record_statistics(state, {8603: 1, 20374: 1, 20413: 1, 20452: 1}, signed_at)
    return previous != state.medal_challenges


def status_updates(previous, current, packets):
    sent = {int.from_bytes(packet[12:16], 'big') for packet in packets
            if type(packet) is bytes and len(packet) >= 20
            and int.from_bytes(packet[4:8], 'big') == INFO_SYNC}
    return [response(INFO_SYNC, struct.pack('>ii', int(key), state))
            for key, state in sorted(current.items(), key=lambda item: int(item[0]))
            if previous.get(key, AVAILABLE) != state and int(key) not in sent]


def initial(store):
    from native_purchase_store import transaction_lock

    groups, challenges = catalogue()
    now = store.wall_clock()
    with transaction_lock(store):
        proposed = deepcopy(store.state)
        if recover_signins(proposed, now):
            store.assert_current_save()
            store._commit(proposed)
        progress = dict(store.state.medal_challenges)
    active = {group for group, (_, start, end) in groups.items() if start <= now < end}
    records = [(challenge, progress.get(str(challenge), AVAILABLE))
               for challenge, row in sorted(challenges.items())
               if row.group in active or (str(challenge) in progress and groups[row.group][1] <= now)]
    active.update(challenges[challenge].group for challenge, _ in records)
    body = struct.pack('>i', len(records)) + b''.join(struct.pack('>ii', *record) for record in records)
    body += struct.pack('>i', len(active)) + b''.join(struct.pack('>ii', group, 0) for group in sorted(active))
    return response(DATA_SYNC, body)


def handle_request(mall, message, inner):
    from native_purchase_store import PurchaseError, transaction_lock
    from native_system_chat import build_system_chat

    store = mall.store
    try:
        body = request_body(message, inner)
    except ValueError:
        return []
    if len(body) != 4 or int.from_bytes(inner[16:24], 'big') != store.actor:
        return []
    challenge, = struct.unpack('>i', body)
    key = str(challenge)
    quick = message == QUICK_REQ
    reply = QUICK_RSP if quick else REWARD_RSP
    groups, challenges = catalogue()

    with transaction_lock(store):
        now = store.wall_clock()
        try:
            store.assert_current_save()
            row = challenges.get(challenge)
            if row is None:
                raise PurchaseError('该战令挑战不存在。')
            _, start, end = groups[row.group]
            if now < start or (quick and now >= end):
                raise PurchaseError('该战令挑战当前不可操作。')
            proposed = deepcopy(store.state)
            recover_signins(proposed, now)
            state = proposed.medal_challenges.get(key, AVAILABLE)
            consume_tickets = quick and state == AVAILABLE
            if consume_tickets:
                available = sum(item.count for item in store.state.items
                                if type(item) is NormalItem and item.template_id == TICKET and item.subtype == 0)
                if available < row.tickets:
                    raise PurchaseError(f'完成该挑战需要 {row.tickets} 张天涯畅行券。')
                store._consume_exchange_items(proposed, TICKET, row.tickets)
                state = COMPLETE
                proposed.medal_challenges[key] = state
                proposed.medal_challenge_progress.pop(key, None)
                sync = []
            elif quick:
                sync = []
            else:
                if state == AVAILABLE:
                    raise PurchaseError('请先完成该战令挑战，再领取经验。')
                current = store.state.medals.get(row.medal, native_medals.EMPTY)
                experience = current['experience']
                if state == COMPLETE:
                    experience += row.experience
                    proposed.medals[row.medal] = dict(deepcopy(current), experience=experience)
                    state = CLAIMED
                    proposed.medal_challenges[key] = state
                season, medal = map(int, row.medal.split('.'))
                sync = [medal_protocol.build_experience(season, medal, experience)]
            if proposed != store.state:
                store._commit(proposed)
            if consume_tickets:
                mall._restore()
                sync = mall.snapshot_packets()
        except PurchaseError as error:
            return [response(reply, struct.pack('>ii', challenge, -120008)),
                    build_system_chat(str(error), server_time=int(now))]
        return [*sync, response(INFO_SYNC, struct.pack('>ii', challenge, state)),
                response(reply, struct.pack('>ii', challenge, 0))]
