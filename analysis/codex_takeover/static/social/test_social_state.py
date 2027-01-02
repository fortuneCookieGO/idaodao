"""统一成员存档迁移、冷读和事务失败；不接触真实角色。"""
import copy
import json
from pathlib import Path
import struct
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from native_items import NormalItem
from native_purchase_store import ItemPolicy, PurchaseStore, PurchaseError
from native_role_store import save_roles
from native_social import NativeSocial, SocialError, role_fields
import native_social
import family_dkp as dkp
import family_protocol as wire
from native_family import FamilyService
from role_appearance_store import store_path
import social_state


class SocialStateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.roles = [dict(actor_id=281475032260657 + i, name='角色' + str(i), model=bytes(264).hex(),
                           career=5, level=150, map_id=10001, map_x=0, map_y=0, create_time=1)
                      for i in range(2)]
        save_roles(self.root / 'offline_roles.json', self.roles)
        self.policies = {2002063: ItemPolicy('normal', 99, allowed_flags=(0, 1))}
        self.stores = [PurchaseStore(store_path(self.root, role['actor_id']), role['actor_id'], self.policies,
                                    initial_items=[NormalItem(2002063, 1000 + i, 2, 0, flags=1)],
                                    initial_wallets={'bound_silver': 100000, 'silver': 200000, 'points': 25},
                                    wall_clock=lambda: 1800000000)
                       for i, role in enumerate(self.roles)]
        self.services = [NativeSocial(SimpleNamespace(store=store, actor=role['actor_id'], nonce='social-test'), role,
                                      lambda *a, **kw: None) for role, store in zip(self.roles, self.stores)]
        self.actor = self.roles[0]['actor_id']
        self.service = self.services[0]
        self.store = self.stores[0]
        self.request = dict(name='本地帮派', word='缘', logo=1, npc=0)

    def test_jinlan_records_roundtrip_and_native_sync_lists_exact_members(self):
        from native_jinlan_protocol import DATA_SYNC, data_sync
        from static.mall.emulate_empty_actor import CPU, OUTPUT, STREAM

        number = 0x3010000000001234
        gid = f'{number:016x}'
        actors = [self.actor + index for index in range(3)]
        group = dict(name='金兰同行', icon=2, level=1, members=actors)
        draft = copy.deepcopy(self.store.state)
        self.assertEqual(draft.social['jinlan'], {})
        draft.social['jinlan'][gid] = dict(group, members=[actors[0], actors[0], actors[1]])
        with self.assertRaisesRegex(ValueError, '无效金兰成员记录'):
            social_state.validate(draft.social, actor=self.actor)
        draft.social['jinlan'][gid] = group
        self.store._commit(draft)
        cold = PurchaseStore(self.store.path, self.actor, self.policies)
        self.assertEqual(cold.state.social['jinlan'], {gid: group})
        for groups in ({}, cold.state.social['jinlan']):
            payload = data_sync(groups)[12:]
            cpu = CPU(payload)
            cpu.reg.update(rdx=DATA_SYNC, r8=STREAM, r9=1)
            self.assertEqual(cpu.run(0x3C6EC10), (0, len(payload)))
            self.assertEqual(cpu.read(OUTPUT, 4), len(groups))
            if groups:
                self.assertEqual(cpu.read(OUTPUT + 4, 8), number)
                self.assertEqual(cpu.read(OUTPUT + 12, 4), 2)
                rows = [int(call[2], 16) for call in cpu.calls if call[1] == '0x39b5960']
                self.assertEqual([cpu.read(row, 8) for row in rows], actors)

    def test_tongxin_snapshot_reads_persisted_relationship_and_migrates_older_save(self):
        from native_tongxin_protocol import QUERY, SNAPSHOT, handle_query, relationship_snapshot

        self.store._commit(copy.deepcopy(self.store.state))
        doc = json.loads(self.store.path.read_text(encoding='utf-8'))
        doc['version'] = social_state.TONGXIN_SAVE_VERSION - 1
        self.assertNotIn('tongxin', doc['social'])
        self.store.path.write_text(json.dumps(doc), encoding='utf-8')
        original = self.store.path.read_bytes()
        store = PurchaseStore(self.store.path, self.actor, self.policies)
        packet = struct.pack('>IIIIQIBi', 33, QUERY, 0, 123, self.actor, QUERY, 1, 0)
        self.assertEqual(handle_query(store, packet), [relationship_snapshot(None)])
        self.assertEqual(self.store.path.read_bytes(), original)

        proposed = copy.deepcopy(store.state)
        proposed.social['tongxin'] = dict(partner=self.actor, id=123, created_at=1800000000)
        with self.assertRaisesRegex(ValueError, '双方须为不同角色'):
            social_state.validate(proposed.social, actor=self.actor)
        proposed.social['tongxin']['partner'] = self.roles[1]['actor_id']
        store._commit(proposed)
        cold = PurchaseStore(store.path, store.actor, self.policies)
        self.assertEqual(cold.state.social['tongxin'], proposed.social['tongxin'])
        received, = handle_query(cold, packet)
        self.assertEqual(int.from_bytes(received[4:8], 'big'), SNAPSHOT)
        self.assertEqual(struct.unpack_from('>QQI', received, 20), (self.roles[1]['actor_id'], 123, 1800000000))
        forged = bytearray(packet)
        struct.pack_into('>Q', forged, 16, self.roles[1]['actor_id'])
        self.assertEqual(handle_query(cold, forged), [])
        self.assertEqual(handle_query(cold, packet[:-1]), [])
        self.assertEqual(handle_query(cold, packet[:-5] + struct.pack('>Bi', 2, 0)), [])

    def test_read_only_schema49_migration_and_role_projection(self):
        self.store._commit(copy.deepcopy(self.store.state))
        doc = json.loads(self.store.path.read_text(encoding='utf-8'))
        doc['version'] = 49
        doc.pop('story_opening');doc.pop('children')
        doc.pop('partners')
        del doc['social']
        self.store.path.write_text(json.dumps(doc), encoding='utf-8')
        original = self.store.path.read_bytes()
        cold = PurchaseStore(self.store.path, self.actor, self.policies)
        self.assertEqual(cold.state.social, social_state.initial())
        self.assertEqual(role_fields(self.root, self.roles[0])['alliance_id'], 0)
        self.assertEqual(self.store.path.read_bytes(), original)
        self.assertFalse(self.stores[1].path.exists())
        self.assertEqual(role_fields(self.root, self.roles[1])['family_id'], 0)
        self.assertFalse(self.stores[1].path.exists())

    def test_manor_first_distribution_persists_camp_owners_and_rejects_failed_save(self):
        from concurrent.futures import ThreadPoolExecutor
        import family_manor as manor
        from static.mall.emulate_empty_actor import CPU, OUTPUT

        now = [manor.FIRST_DISTRIBUTION-1]
        guilds = []
        for index, (service, store) in enumerate(zip(self.services, self.stores, strict=True)):
            store.wall_clock = lambda: now[0]
            service.join_alliance(service.actor, index+5)
            guilds.append(service.create_family(service.actor, dict(self.request, name=f'地盘帮{index}', word='天地'[index]),
                                                request_key='a'*64)['family']['id'])

        path = self.root / manor.DISTRIBUTION_FILE
        self.assertEqual(self.service.family_manor_info(manor.INFO_REQ, site=10),
                         manor.reply(manor.INFO_REQ, site=10))
        self.assertFalse(path.exists())
        now[0] += 1
        with patch('native_purchase_store._replace_purchase_bytes', side_effect=OSError('test disk unavailable')):
            with self.assertRaisesRegex(OSError, 'test disk unavailable'):
                self.service.family_manor_info(manor.LIST_REQ)
        self.assertFalse(path.exists())
        with ThreadPoolExecutor(max_workers=2) as pool:
            left, right = pool.map(lambda service: service.family_manor_info(manor.LIST_REQ), self.services)
        self.assertEqual(left, right)
        persisted = path.read_bytes()
        self.assertEqual(json.loads(persisted)['owners'], {'10': guilds[0], '15': guilds[1]})
        cold = PurchaseStore(self.store.path, self.actor, self.policies, wall_clock=lambda: now[0])
        cold_view = NativeSocial(SimpleNamespace(store=cold), self.roles[0], self.service.emit)
        now[0] += 86400
        self.assertEqual(cold_view.family_manor_info(manor.LIST_REQ), left)
        previous = manor.decode_world(persisted)
        persisted = path.read_bytes()
        current = manor.decode_world(persisted)
        previous_treasure, current_treasure = previous.pop('treasure'), current.pop('treasure')
        self.assertEqual(current, previous)
        self.assertEqual(current_treasure['checked'], previous_treasure['checked'] + 86400)
        self.assertEqual(current_treasure['sites'], {key: [kind, life-1]
                         for key, (kind, life) in previous_treasure['sites'].items()})

        self.services[1].leave_family(self.services[1].actor, request_key='e'*64)
        packet = cold_view.family_manor_info(manor.INFO_REQ, site=15)
        decoded = CPU(packet[8:])
        self.assertEqual(decoded.run(0x3a598b0), (0, len(packet)-8))
        self.assertEqual((decoded.read(OUTPUT+8+0x5a1, 8), decoded.read(OUTPUT+8+0x1b41, 1)), (0, 1))
        self.assertEqual(path.read_bytes(), persisted)

    def test_manor_challenge_dkp_commits_once_with_both_sides_and_final_result(self):
        from concurrent.futures import ThreadPoolExecutor
        from actor_activity_state import DAY, day_start
        import family_manor as manor
        import family_manor_battle as battle
        import family_manor_bids as bids

        day = day_start(1800000000)
        start = day + DAY + bids.FIGHT_START
        end = start + 600
        now = [day - DAY]
        guilds = []
        for i, (service, store) in enumerate(zip(self.services, self.stores, strict=True)):
            store.wall_clock = lambda: now[0]
            service.join_alliance(service.actor, 5)
            family = service.create_family(service.actor, dict(self.request, name=f'挑战帮{i}', word='东西'[i]),
                                           request_key='a'*64)['family']
            guilds.append(family['id'])
        extra = dict(self.roles[0], actor_id=self.actor+2, name='未参战帮众')
        save_roles(self.root/'offline_roles.json', [*self.roles, extra])
        idle = PurchaseStore(store_path(self.root, extra['actor_id']), extra['actor_id'], self.policies)
        idle_draft = copy.deepcopy(idle.state)
        idle_draft.social.update(alliance_id=5, alliance_joined_at=now[0], family_id=guilds[1], joined_at=now[0])
        idle._commit(idle_draft)
        world_path = self.root / manor.DISTRIBUTION_FILE
        world_path.write_bytes(manor.encode_world(manor.blank_world(now[0], {1:guilds[0], 10:guilds[1]})))
        bid_start, bid_end = bids.window(day, 2)
        for i, store in enumerate(self.stores):
            staged = copy.deepcopy(store.state)
            battle.record_entry(staged.social, battle.CombatSide(day, 10, tuple(guilds), i+1))
            if i == 0:
                staged.social['owned_family']['manor_bids'] = {str(day): dict(
                    site=10, source=1, kind=2, target=guilds[1], price=bids.minimum(2, 0), at=bid_start,
                    end=bid_end, name='挑战帮1', status='winner')}
            else:
                staged.social['owned_family'][dkp.RULE_LOG] = [[start-1, store.actor, '守方积分', [[7, 20, 35]]]]
            store._commit(staged)

        now[0] = end-1
        self.service.family_manor_info(manor.LIST_REQ)
        self.assertEqual(manor.decode_world(world_path.read_bytes())['results'], {})
        paths = [world_path, *(store.path for store in self.stores), idle.path]
        before = [path.read_bytes() for path in paths]
        now[0] = end+1
        with patch('native_purchase_store._replace_purchase_bytes', side_effect=OSError('DKP journal unavailable')):
            with self.assertRaisesRegex(OSError, 'DKP journal unavailable'):
                self.service.family_manor_info(manor.LIST_REQ)
        self.assertEqual([path.read_bytes() for path in paths], before)
        with ThreadPoolExecutor(max_workers=2) as pool:
            second = pool.submit(self.services[1].family_manor_info, manor.LIST_REQ)
            first = pool.submit(self.service.family_manor_info, manor.LIST_REQ)
            self.assertEqual(first.result(), second.result())
        result, = manor.decode_world(world_path.read_bytes())['results'].values()
        self.assertEqual((result['ended'], result['winner']), (end, 2))
        for guild, store, points in zip(guilds, self.stores, (20, 35), strict=True):
            expected = [(end, dkp.ACTIVITY, points, dkp.MANOR_CHALLENGE)]
            self.assertEqual(dkp.pvp_records(store.state.social, guild, now[0]), expected)
            cold = PurchaseStore(store.path, store.actor, self.policies)
            self.assertEqual(dkp.pvp_records(cold.state.social, guild, now[0]), expected)
        self.assertEqual(idle.path.read_bytes(), before[-1])
        after = [path.read_bytes() for path in paths]
        self.service.family_manor_info(manor.LIST_REQ)
        self.assertEqual([path.read_bytes() for path in paths], after)

    def test_commission_dkp_keeps_guild_remainder_across_save_and_week(self):
        from weekly_calendar_state import week_start

        self.store._commit(copy.deepcopy(self.store.state))
        doc = json.loads(self.store.path.read_text(encoding='utf-8'))
        doc['version'] = 131
        self.assertNotIn('family_dkp', doc['social'])
        self.store.path.write_text(json.dumps(doc), encoding='utf-8')
        before = self.store.path.read_bytes()
        cold = PurchaseStore(self.store.path, self.actor, self.policies)
        self.assertEqual(cold.state.social['family_dkp'], {})
        self.assertEqual(self.store.path.read_bytes(), before)

        week = week_start(1800000000)
        proposed = copy.deepcopy(cold.state)
        dkp.record(proposed.social, 10, dkp.COMMISSION, 9, week - 1)
        dkp.record(proposed.social, 11, dkp.COMMISSION, 1, week)
        self.assertEqual(dkp.pve_records(proposed.social, 10, week), [])
        self.assertEqual(dkp.pve_records(proposed.social, 11, week), [])
        cold._commit(proposed)
        reopened = PurchaseStore(self.store.path, self.actor, self.policies)
        proposed = copy.deepcopy(reopened.state)
        dkp.record(proposed.social, 10, dkp.COMMISSION, 1, week)
        reopened._commit(proposed)
        self.assertEqual(dkp.pve_records(reopened.state.social, 10, week), [(week, dkp.COMMISSION, 1, 10)])
        self.assertEqual(dkp.pve_records(reopened.state.social, 11, week), [])

    def test_feitian_weekly_rank_open_close_and_member_updates(self):
        from static.mall.emulate_empty_actor import CPU, OUTPUT
        from weekly_calendar_state import week_start

        week = week_start(1800000000)
        clock = [week - 86400]
        for index, (store, service) in enumerate(zip(self.stores, self.services, strict=True)):
            store.wall_clock = lambda: clock[0]
            service.join_alliance(service.actor, 5)
            service.create_family(service.actor, dict(self.request, name=f'非天帮派{index}', word=chr(0x4e00+index)),
                                  request_key='a' * 64)
            proposal = copy.deepcopy(store.state)
            proposal.social['owned_family'].update(exp=4000 + index, money=10_000_000)
            store._commit(proposal)
        guild = self.service.family_for(self.actor)['id']
        member_role = dict(self.roles[0], actor_id=self.actor + 5, name='非天帮众')
        save_roles(self.root / 'offline_roles.json', [*self.roles, member_role])
        member_actor = member_role['actor_id']
        member_store = PurchaseStore(store_path(self.root, member_actor), member_actor, self.policies,
                                     wall_clock=lambda: clock[0])
        member = NativeSocial(SimpleNamespace(store=member_store, actor=member_actor, nonce='feitian-peer'),
                              member_role, lambda *args, **kwargs: None)
        member.join_alliance(member_actor, 5)
        member.join_family(member_actor, guild, '测试')
        self.service.join_list(self.actor, applicant_ids=[member_actor], agree=True, request_key='b' * 64)
        member.receive_reviews()
        pages = [FamilyService(service.actor, service.emit, service, clock=lambda: clock[0])
                 for service in (self.service, member)]

        def invoke(index, mid, value, seq=1):
            service = pages[index]
            body = bytes((value,))
            req = struct.pack('>IIIIQI', 29, mid, 0, seq, service.actor, mid) + body
            self.assertEqual(CPU(body).run(0x39d1400), (0, 1))
            return {struct.unpack_from('>I', packet, 4)[0]: packet[12:]
                    for packet in service.handle_request(mid, req)}

        def check(mid, body, opened, error=0):
            result = CPU(body[mid])
            self.assertEqual(result.run(0x393b490), (0, 5))
            self.assertEqual(result.read(OUTPUT, 1), opened)
            self.assertEqual(result.read(OUTPUT + 1, 4), error & 0xffffffff)

        set_req, set_rsp = wire.XIULUOCHENG_SET_REQ, wire.XIULUOCHENG_SET_RSP
        check(set_rsp, invoke(0, set_req, 1, seq=2), 1, wire.LOCAL_REJECT)
        clock[0] = week
        self.service.maintain_family()
        self.assertEqual(self.store.state.social['feitian']['last_prosperity'], [week, 4000])
        family = self.service.family_for(self.actor)
        self.assertGreater(family['exp'], self.stores[1].state.social['owned_family']['exp'])
        self.assertEqual(family['last_week_rank'], 2)
        for packet, offset, decoder in ((wire.build_family_info(family), 0x55, 0x39ca6a0),
                                        (wire.build_family_simple(family), 0x34, 0x39ce880)):
            body = packet[12 if decoder == 0x39ca6a0 else 20:]
            decoded = CPU(body)
            self.assertEqual(decoded.run(decoder), (0, len(body)))
            self.assertEqual(decoded.read(OUTPUT + offset, 4), 2)
        check(set_rsp, invoke(1, set_req, 1), 1, wire.LOCAL_REJECT)
        previous = self.store.path.read_bytes()
        with patch('native_inventory_store.atomic_replace', side_effect=OSError('disk full')):
            check(set_rsp, invoke(0, set_req, 1), 1, wire.LOCAL_REJECT)
        self.assertEqual(self.store.path.read_bytes(), previous)
        opened = invoke(0, set_req, 1)
        check(set_rsp, opened, 1)
        check(wire.XIULUOCHENG_STATE, opened, 1)
        self.assertEqual(PurchaseStore(self.store.path, self.actor, self.policies).state.social['feitian']['open_week'], week)
        legacy = json.loads(self.store.path.read_bytes())
        legacy['version'] = 98
        legacy.pop('achievements', None)
        del legacy['social']['feitian']['opened_at']
        old_path = self.root / 'before-feitian-entry.mall.json'
        old_path.write_text(json.dumps(legacy), encoding='utf-8')
        old_bytes = old_path.read_bytes()
        cold = PurchaseStore(old_path, self.actor, self.policies)
        self.assertEqual(cold.state.social['feitian']['opened_at'], week)
        self.assertEqual(old_path.read_bytes(), old_bytes)
        notify = {struct.unpack_from('>I', packet, 4)[0]: packet[12:] for packet in pages[1].poll_replies()}
        check(wire.XIULUOCHENG_STATE, notify, 1)
        check(wire.XIULUOCHENG_RSP, invoke(1, wire.XIULUOCHENG_REQ, 0), 1)
        check(set_rsp, invoke(0, set_req, 0), 0)
        saved = self.store.path.read_bytes()
        check(set_rsp, invoke(0, set_req, 1), 0)
        self.assertEqual(self.store.path.read_bytes(), saved)
        check(set_rsp, invoke(0, set_req, 1, seq=3), 1)
        clock[0] = week + 7 * 86400
        check(wire.XIULUOCHENG_RSP, invoke(1, wire.XIULUOCHENG_REQ, 0), 0)
        self.assertEqual(invoke(0, set_req, 2), {})

    def test_family_elite_roster_native_messages_and_membership_term(self):
        from static.mall.emulate_empty_actor import CPU, OUTPUT, STREAM

        clock = [1800000000]
        for store, service in zip(self.stores, self.services, strict=True):
            store.wall_clock = lambda: clock[0]
            service.join_alliance(service.actor, 5)
        leader, member = self.services
        guild = leader.create_family(self.actor, self.request, request_key='a' * 64)['family']['id']
        member.join_family(member.actor, guild, '精英测试')
        leader.join_list(self.actor, applicant_ids=[member.actor], agree=True, request_key='b' * 64)
        member.receive_reviews()
        pages = [FamilyService(service.actor, service.emit, service, clock=lambda: clock[0]) for service in self.services]

        def payloads(packets):
            return {struct.unpack_from('>I', packet, 4)[0]: packet[12:] for packet in packets}

        def invoke(page, mid, body, seq=1):
            raw = struct.pack('>IIIIQI', 28 + len(body), mid, 0, seq, page.actor, mid) + body
            return payloads(page.handle_request(mid, raw))

        def decode(payload, address, *, reversed_args=False):
            cpu = CPU(payload)
            if reversed_args:
                cpu.reg.update(rcx=STREAM, rdx=OUTPUT)
            self.assertEqual(cpu.run(address), (0, len(payload)))
            return cpu

        def check_list(payload, members, error=0):
            cpu = decode(payload, 0x39d8820)
            self.assertEqual(cpu.read(OUTPUT, 4), error & 0xffffffff)
            self.assertEqual(cpu.read(OUTPUT + 4, 4), len(members))
            self.assertEqual(tuple(cpu.read(OUTPUT + 8 + i * 8, 8) for i in range(len(members))), members)

        def check_notice(payload, granted):
            cpu = decode(payload, 0x39c2650)
            name = self.roles[0]['name'].encode('utf-8') + b'\0'
            self.assertEqual(cpu.read(OUTPUT, 8), guild)
            self.assertEqual(cpu.bytes(OUTPUT + 8, len(name)), name)
            self.assertEqual(cpu.read(OUTPUT + 0x28, 1), granted)

        guild_wire, member_wire = struct.pack('>Q', guild), struct.pack('>Q', member.actor)
        check_list(invoke(pages[1], wire.ELITES_REQ, guild_wire)[wire.ELITES_RSP], ())
        check_list(invoke(pages[1], wire.ELITES_REQ, struct.pack('>Q', guild + 1))[wire.ELITES_RSP], (), wire.LOCAL_REJECT)
        clock[0] += 7 * 86400 - 1
        denied = invoke(pages[0], wire.SET_ONE_ELITE_REQ, member_wire)[wire.SET_ONE_ELITE_RSP]
        self.assertEqual(decode(denied, 0x38e83d0, reversed_args=True).read(OUTPUT, 4), wire.LOCAL_REJECT & 0xffffffff)
        self.assertEqual(invoke(pages[1], wire.SET_ONE_ELITE_REQ, member_wire)[wire.SET_ONE_ELITE_RSP], denied)
        clock[0] += 1
        outsider = member.actor + 1
        batch = struct.pack('>iQQ', 2, member.actor, outsider)
        self.assertEqual(decode(batch, 0x39d8ad0).read(OUTPUT + 4, 8), member.actor)
        before = self.store.path.read_bytes()
        with patch('native_inventory_store.atomic_replace', side_effect=OSError('disk full')):
            failed = invoke(pages[0], wire.SET_ELITES_REQ, batch)[wire.SET_ELITES_RSP]
        self.assertEqual(decode(failed, 0x39d8e20).read(OUTPUT, 4), wire.LOCAL_REJECT & 0xffffffff)
        self.assertEqual(self.store.path.read_bytes(), before)
        granted = invoke(pages[0], wire.SET_ELITES_REQ, batch)
        reply = decode(granted[wire.SET_ELITES_RSP], 0x39d8e20)
        self.assertEqual((reply.read(OUTPUT, 4), reply.read(OUTPUT + 4, 4)), (0, 2))
        self.assertEqual((reply.read(OUTPUT + 8, 8), reply.read(OUTPUT + 16, 4)), (member.actor, 0))
        self.assertEqual((reply.read(OUTPUT + 20, 8), reply.read(OUTPUT + 28, 4)), (outsider, wire.LOCAL_REJECT & 0xffffffff))
        check_list(granted[wire.ELITES_RSP], (member.actor,))
        self.assertTrue(PurchaseStore(self.store.path, self.actor, self.policies).state.social['family_elites'])
        notify = payloads(pages[1].poll_replies())
        check_notice(notify[wire.ELITE_NFY], 1)
        check_list(notify[wire.ELITES_RSP], (member.actor,))
        self.assertNotIn(wire.ELITE_NFY, payloads(pages[1].poll_replies()))

        removed = invoke(pages[0], wire.DEL_ELITES_REQ, struct.pack('>iQ', 1, member.actor))
        self.assertEqual(decode(removed[wire.DEL_ELITES_RSP], 0x38f24d0).read(OUTPUT, 4), 0)
        clock[0] += 1
        check_notice(payloads(pages[1].poll_replies())[wire.ELITE_NFY], 0)
        before = self.store.path.read_bytes()
        replayed = invoke(pages[0], wire.SET_ELITES_REQ, batch)
        self.assertEqual(replayed[wire.SET_ELITES_RSP], granted[wire.SET_ELITES_RSP])
        check_list(replayed[wire.ELITES_RSP], ())
        self.assertEqual(self.store.path.read_bytes(), before)

        granted_again = invoke(pages[0], wire.SET_ONE_ELITE_REQ, member_wire, seq=2)
        self.assertEqual(decode(granted_again[wire.SET_ONE_ELITE_RSP], 0x38e83d0, reversed_args=True).read(OUTPUT, 4), 0)
        check_list(granted_again[wire.ELITES_RSP], (member.actor,))
        member.leave_family(member.actor, request_key='c' * 64)
        check_list(invoke(pages[0], wire.ELITES_REQ, guild_wire)[wire.ELITES_RSP], ())
        member.join_family(member.actor, guild, '重新加入')
        leader.join_list(self.actor, applicant_ids=[member.actor], agree=True, request_key='d' * 64)
        member.receive_reviews()
        check_list(invoke(pages[1], wire.ELITES_REQ, guild_wire)[wire.ELITES_RSP], ())
        self.assertEqual(invoke(pages[0], wire.SET_ONE_ELITE_REQ, member_wire, seq=3)[wire.SET_ONE_ELITE_RSP], denied)

    def test_divination_and_alliance_survive_reload_without_duplicate_writes(self):
        from achievement_catalog import catalog
        from achievement_progress import Conditions
        def joined(state):
            return [Conditions(state,self.roles[0]).value(catalog()['requirements'][str(rid)])
                    for rid in (717,791,792)]
        self.assertEqual(joined(self.store.state),[0,0,0])
        self.assertEqual(self.service.set_divination(self.actor, 5), 5)
        first = self.store.path.read_bytes()
        self.assertEqual(self.service.set_divination(self.actor, 6), 5)
        self.assertEqual(self.store.path.read_bytes(), first)
        with patch('native_inventory_store.atomic_replace', side_effect=OSError('alliance save failed')):
            with self.assertRaises(OSError):
                self.service.join_alliance(self.actor, 5)
        self.assertEqual(joined(self.store.state),[0,0,0])
        self.assertEqual(self.store.path.read_bytes(),first)
        self.assertEqual(self.service.join_alliance(self.actor, 5)['alliance_id'], 5)
        self.assertEqual(joined(self.store.state),[1,1,0])
        second = self.store.path.read_bytes()
        self.service.join_alliance(self.actor, 5)
        self.assertEqual(self.store.path.read_bytes(), second)
        cold = PurchaseStore(self.store.path, self.actor, self.policies)
        self.assertEqual((cold.state.social['alliance_id'], cold.state.social['divination']), (5, 5))
        self.assertEqual(joined(cold.state),[1,1,0])
        self.assertEqual(role_fields(self.root, self.roles[0])['alliance_duty'], 4)
        self.assertEqual(role_fields(self.root, self.roles[1])['alliance_id'], 0)
        with self.assertRaises(SocialError):
            self.service.join_alliance(self.actor, 6)

    def test_create_deducts_resources_once_and_projects_real_leader(self):
        self.service.join_alliance(self.actor, 5)
        family = self.service.create_family(self.actor, self.request, request_key='a'*64)['family']
        self.assertEqual((family['member_max'], len(family['members'])), (150, 1))
        self.assertEqual(family['members'][0]['duty'], 1)
        self.assertEqual(self.store.state.wallets, {'bound_silver': 0, 'silver': 150000, 'points': 25})
        self.assertEqual(self.store.state.items[0].count, 1)
        saved = self.store.path.read_bytes()
        self.assertEqual(self.service.create_family(self.actor, self.request, request_key='a'*64)['family']['id'], family['id'])
        self.assertEqual(self.store.path.read_bytes(), saved)
        fields = role_fields(self.root, self.roles[0])
        self.assertEqual((fields['family_id'], fields['family_name'], fields['family_leader_name']),
                         (family['id'], '本地帮派'.encode(), '角色0'.encode()))
        self.assertEqual(fields['family_word'], '缘'.encode())
        cold = PurchaseStore(self.store.path, self.actor, self.policies)
        self.assertEqual(cold.state.social['owned_family']['id'], family['id'])
        self.assertNotIn('members', cold.state.social['owned_family'])

    def test_save_failure_never_loses_fee_material_or_creates_family(self):
        self.service.join_alliance(self.actor, 5)
        saved, state = self.store.path.read_bytes(), copy.deepcopy(self.store.state)
        with patch('native_inventory_store.atomic_replace', side_effect=OSError('disk full')):
            with self.assertRaises(OSError):
                self.service.create_family(self.actor, self.request, request_key='a'*64)['family']
        self.assertEqual(self.store.path.read_bytes(), saved)
        self.assertEqual(self.store.state, state)
        self.assertEqual(self.service.families(), [])

    def test_committed_create_does_not_read_directory_again_before_success(self):
        self.service.join_alliance(self.actor, 5)
        committed = False
        original_commit, original_world = self.store._commit, native_social._world
        def commit(proposed):
            nonlocal committed
            original_commit(proposed)
            committed = True
        def world(*args, **kwargs):
            if committed:
                raise OSError('directory became unavailable after commit')
            return original_world(*args, **kwargs)
        with patch.object(self.store, '_commit', commit), patch('native_social._world', world):
            result = self.service.create_family(self.actor, self.request, request_key='a'*64)
        self.assertFalse(result['duplicate'])
        self.assertEqual(result['family']['id'], self.store.state.social['family_id'])
        self.assertEqual(self.store.state.items[0].count, 1)

    def test_stale_actor_store_cannot_overwrite_membership_or_wallet_updates(self):
        self.store._commit(copy.deepcopy(self.store.state))
        stale = PurchaseStore(self.store.path, self.actor, self.policies)
        service = NativeSocial(SimpleNamespace(store=stale, actor=self.actor), self.roles[0], lambda *a, **kw: None)
        self.service.join_alliance(self.actor, 5)
        saved = self.store.path.read_bytes()
        with self.assertRaisesRegex(SocialError, '其他会话'):
            service.set_divination(self.actor, 6)
        self.assertEqual(self.store.path.read_bytes(), saved)
        stale = PurchaseStore(self.store.path, self.actor, self.policies)
        service = NativeSocial(SimpleNamespace(store=stale, actor=self.actor), self.roles[0], lambda *a, **kw: None)
        proposed = copy.deepcopy(self.store.state)
        proposed.wallets['silver'] += 9
        self.store._commit(proposed)
        saved = self.store.path.read_bytes()
        with self.assertRaisesRegex(SocialError, '其他会话'):
            service.set_divination(self.actor, 6)
        self.assertEqual(self.store.path.read_bytes(), saved)

    def test_failed_eligibility_never_consumes_and_application_is_not_membership(self):
        with self.assertRaises(SocialError):
            self.service.create_family(self.actor, self.request, request_key='a'*64)['family']
        self.service.join_alliance(self.actor, 5)
        family = self.service.create_family(self.actor, self.request, request_key='a'*64)['family']
        second = self.roles[1]['actor_id']
        self.services[1].join_alliance(second, 6)
        with self.assertRaises(SocialError):
            self.services[1].join_family(second, family['id'], '申请')
        proposal = copy.deepcopy(self.stores[1].state)
        proposal.social['alliance_id'] = 5
        self.stores[1]._commit(proposal)
        result = self.services[1].join_family(second, family['id'], '申请')
        self.assertTrue(result['pending'])
        self.assertIsNone(self.services[1].family_for(second))
        self.assertEqual(len(self.service.family_for(self.actor)['members']), 1)
        saved = self.stores[1].path.read_bytes()
        self.services[1].join_family(second, family['id'], '申请')
        self.assertEqual(self.stores[1].path.read_bytes(), saved)

    def test_last_member_exit_clears_family_and_preserves_alliance(self):
        self.service.join_alliance(self.actor, 5)
        family = self.service.create_family(self.actor, self.request, request_key='a'*64)['family']
        self.assertEqual(self.service.leave_family(self.actor, request_key='b'*64)['family']['id'], family['id'])
        self.assertEqual(self.service.families(), [])
        self.assertEqual(self.service.membership(self.actor)['alliance_id'], 5)
        self.assertEqual(role_fields(self.root, self.roles[0])['family_id'], 0)

    def test_old_create_and_leave_requests_cannot_act_on_later_membership(self):
        self.service.join_alliance(self.actor, 5)
        first = self.service.create_family(self.actor, self.request, request_key='a'*64)['family']
        self.service.leave_family(self.actor, request_key='b'*64)
        saved = self.store.path.read_bytes()
        duplicate = self.service.create_family(self.actor, self.request, request_key='a'*64)
        self.assertEqual(duplicate, dict(duplicate=True, family=None))
        self.assertEqual(self.store.path.read_bytes(), saved)
        second_request = dict(self.request, name='重建帮派')
        second = self.service.create_family(self.actor, second_request, request_key='c'*64)['family']
        self.assertNotEqual(first['id'], second['id'])
        saved = self.store.path.read_bytes()
        duplicate = self.service.leave_family(self.actor, request_key='b'*64)
        self.assertTrue(duplicate['duplicate'])
        self.assertEqual(duplicate['family']['id'], second['id'])
        self.assertEqual(self.store.path.read_bytes(), saved)
        cold = PurchaseStore(self.store.path, self.actor, self.policies)
        service = NativeSocial(SimpleNamespace(store=cold, actor=self.actor), self.roles[0], lambda *a, **kw: None)
        self.assertTrue(service.leave_family(self.actor, request_key='b'*64)['duplicate'])
        self.assertEqual(cold.state.social['family_id'], second['id'])

    def test_review_request_reject_resubmit_approve_and_sync(self):
        second = self.roles[1]['actor_id']
        for service in self.services:
            service.join_alliance(service.actor, 5)
        family = self.service.create_family(self.actor, self.request, request_key='a' * 64)['family']
        applicant = self.services[1]
        applicant.join_family(second, family['id'], '想加入')
        leaders = FamilyService(self.actor, lambda *a, **k: None, self.service)
        applicant_session = FamilyService(second, lambda *a, **k: None, applicant)

        def query(mid, body, sequence=1):
            inner = struct.pack('>IIIIQI', 28 + len(body), mid, 0, sequence, self.actor, mid) + body
            return leaders.handle_request(mid, inner)[0]

        listing = query(wire.JOIN_LIST_REQ, bytes(4))
        self.assertEqual(struct.unpack_from('>iiQ', listing, 12), (0, 1, second))
        self.assertIn('想加入'.encode(), listing)
        self.assertEqual(struct.unpack_from('>i', query(wire.REVIEW_REQ, struct.pack('>BiQ', 0, 1, second)), 12)[0], 0)
        self.assertEqual(struct.unpack_from('>ii', query(wire.JOIN_LIST_REQ, bytes(4)), 12), (0, 0))
        self.assertIsNone(applicant.family_for(second))
        self.assertEqual(len(applicant_session.poll_replies()), 1)
        self.assertEqual(applicant.mall.store.state.social['applications'], [])

        applicant.join_family(second, family['id'], '再申请')
        query(wire.REVIEW_REQ, struct.pack('>BiQ', 0, 1, second))
        self.assertEqual(struct.unpack_from('>ii', query(wire.JOIN_LIST_REQ, bytes(4)), 12), (0, 1))
        approve = struct.pack('>BiQ', 1, 1, second)
        saved = self.store.path.read_bytes()
        with patch('native_inventory_store.atomic_replace', side_effect=OSError('disk full')):
            rejected = query(wire.REVIEW_REQ, approve, sequence=2)
        self.assertEqual(struct.unpack_from('>i', rejected, 12)[0], wire.LOCAL_REJECT)
        self.assertEqual(self.store.path.read_bytes(), saved)
        self.assertEqual(struct.unpack_from('>i', query(wire.REVIEW_REQ, approve, sequence=2), 12)[0], 0)
        self.assertEqual(role_fields(self.root, self.roles[1])['family_id'], family['id'])
        self.assertEqual(len(self.service.family_for(self.actor)['members']), 2)
        cold = PurchaseStore(self.stores[1].path, second, self.policies)
        self.assertEqual(cold.state.social['family_id'], 0)
        applicant_session.next_review_poll = 0
        synced = applicant_session.poll_replies()
        self.assertEqual([int.from_bytes(p[4:8], 'big') for p in synced[:2]], [wire.INFO_NFY, 0xda3])
        cold = PurchaseStore(cold.path, second, self.policies)
        self.assertEqual(cold.state.social['family_id'], family['id'])

        proposed = copy.deepcopy(applicant.mall.store.state)
        self.assertEqual(native_social.credit_family_funds(self.root, self.roles[1], proposed.social, 150000,
                                                           now=applicant.mall.store.wall_clock()), 0)
        applicant.mall.store._commit(proposed)
        self.assertEqual(applicant.donate(10_000, 'd' * 64), (10_000, 4, 10_000, 4))
        self.assertEqual(applicant.mall.store.state.wallets['silver'], 190_000)
        after = self.service.family_for(self.actor)
        member = next(row for row in after['members'] if row['id'] == second)
        self.assertEqual((member['donation'], member['contribution']), (10_000, 4))
        self.assertEqual((after['money'], after['treasury']), (165_000, 5_000))
        applicant.leave_family(second, request_key='b' * 64)
        self.assertEqual(role_fields(self.root, self.roles[1])['family_id'], 0)
        remaining = self.service.family_for(self.actor)
        self.assertEqual((remaining['money'], remaining['treasury']), (165_000, 5_000))
        self.assertEqual([row['id'] for row in remaining['members']], [self.actor])

    def test_chancellor_roster_transaction_and_membership_generation(self):
        member = self.services[1]
        for service in self.services:
            service.join_alliance(service.actor, 5)
        guild = self.service.create_family(self.actor, self.request, request_key='a'*64)['family']['id']
        leader_session = FamilyService(self.actor, lambda *a, **k: None, self.service)
        member_session = FamilyService(member.actor, lambda *a, **k: None, member)

        def join(approval):
            member.join_family(member.actor, guild, '')
            self.service.join_list(self.actor, applicant_ids=[member.actor], agree=True, request_key=approval*64)
            member.receive_reviews()

        def message(session, mid, body, sequence=1):
            raw = struct.pack('>IIIIQI', 28 + len(body), mid, 0, sequence, session.actor, mid) + body
            return session.handle_request(mid, raw)

        join('b')
        membership_time = member.mall.store.state.social['joined_at']
        body = struct.pack('>iQ', 1, member.actor)
        empty = wire.build_chancellors(())
        rejection = wire.build_set_chancellors_result(wire.LOCAL_REJECT)
        self.assertIn(empty, message(member_session, wire.CHANCELLOR_REQ, struct.pack('>Q', guild)))
        self.assertIn(rejection, message(member_session, wire.SET_CHANCELLORS_REQ, body))
        self.assertIn(rejection, message(leader_session, wire.SET_CHANCELLORS_REQ, struct.pack('>iQ', 1, member.actor+1)))
        before = self.store.path.read_bytes()
        with patch('native_inventory_store.atomic_replace', side_effect=OSError('disk full')):
            self.assertIn(rejection, message(leader_session, wire.SET_CHANCELLORS_REQ, body))
        self.assertEqual(self.store.path.read_bytes(), before)
        expected = wire.build_chancellors((member.actor,))
        self.assertEqual(message(leader_session, wire.SET_CHANCELLORS_REQ, body), [wire.build_set_chancellors_result(), expected])
        self.assertEqual(message(member_session, wire.CHANCELLOR_REQ, struct.pack('>Q', guild)),
                         [expected, wire.build_chancellor_notice(guild, self.roles[0]['name'], True)])
        self.assertEqual(message(member_session, wire.CHANCELLOR_REQ, struct.pack('>Q', guild+1)),
                         [wire.build_chancellors((), error=wire.LOCAL_REJECT)])
        cold = PurchaseStore(self.store.path, self.actor, self.policies)
        self.assertEqual(cold.state.social['family_commanders'], {f'{member.actor:016x}': [membership_time, 0]})
        member.leave_family(member.actor, request_key='c'*64)
        join('d')
        self.assertEqual(member.mall.store.state.social['joined_at'], membership_time)
        self.assertEqual(member.family_for(member.actor)['commanders'], ())
        roster_request = struct.pack('>Q', guild)
        self.assertEqual(message(member_session, wire.CHANCELLOR_REQ, roster_request),
                         [empty, wire.build_chancellor_notice(guild, self.roles[0]['name'], False)])
        self.assertEqual(message(member_session, wire.CHANCELLOR_REQ, roster_request), [empty])
        self.assertEqual(message(leader_session, wire.SET_CHANCELLORS_REQ, body), [wire.build_set_chancellors_result(), empty])
        self.assertIn(expected, message(leader_session, wire.SET_CHANCELLORS_REQ, body, sequence=2))
        self.assertEqual(message(leader_session, wire.SET_CHANCELLORS_REQ, bytes(4), sequence=3),
                         [wire.build_set_chancellors_result(), empty])
        saved = self.store.path.read_bytes()
        self.assertEqual(message(leader_session, wire.SET_CHANCELLORS_REQ, body, sequence=2),
                         [wire.build_set_chancellors_result(), empty])
        self.assertEqual(self.store.path.read_bytes(), saved)

    def test_native_member_duty_batch_permissions_and_cold_projection(self):
        member = self.services[1]
        for service in self.services:
            service.join_alliance(service.actor, 5)
        guild = self.service.create_family(self.actor, self.request, request_key='a'*64)['family']['id']

        def join(approval):
            member.join_family(member.actor, guild, '')
            self.service.join_list(self.actor, applicant_ids=[member.actor], agree=True, request_key=approval*64)
            member.receive_reviews()

        join('b')
        joined_at = member.mall.store.state.social['joined_at']
        extra = [dict(self.roles[1], actor_id=member.actor+i, name=f'任免成员{i}') for i in range(1, 4)]
        save_roles(self.root/'offline_roles.json', [*self.roles, *extra])
        for role in extra:
            store = PurchaseStore(store_path(self.root, role['actor_id']), role['actor_id'], self.policies,
                                  wall_clock=self.store.wall_clock)
            draft = copy.deepcopy(store.state)
            draft.social.update(alliance_id=5, family_id=guild, joined_at=joined_at)
            store._commit(draft)
        actors = (member.actor, *(role['actor_id'] for role in extra))
        leader_session = FamilyService(self.actor, lambda *a, **k: None, self.service)
        member_session = FamilyService(member.actor, lambda *a, **k: None, member)
        for session in (leader_session, member_session):
            session.initial()

        def set_duty(session, duty, members, seq):
            mid = wire.SET_DUTY_REQ
            body = struct.pack(f'>Bi{len(members)}Q', duty, len(members), *members)
            raw = struct.pack('>IIIIQI', 28+len(body), mid, 0, seq, session.actor, mid) + body
            return session.handle_request(mid, raw)

        ok = wire.build_set_duty_result()
        denied = wire.build_set_duty_result(wire.LOCAL_REJECT)
        self.assertEqual(role_fields(self.root, self.roles[1])['family_duty'], wire.DUTY_MEMBER)
        self.assertEqual(set_duty(member_session, 2, (member.actor,), 1)[0], denied)
        self.assertEqual(set_duty(leader_session, 2, (self.actor,), 2)[0], denied)
        self.assertEqual(set_duty(leader_session, 2, (actors[0], actors[-1]+1), 3)[0], denied)
        before = self.store.path.read_bytes()
        with patch('native_inventory_store.atomic_replace', side_effect=OSError('disk full')):
            self.assertEqual(set_duty(leader_session, 2, actors[:3], 4)[0], denied)
        self.assertEqual(self.store.path.read_bytes(), before)
        promotion = wire.build_duty_change(member.actor, self.roles[0]['name'], wire.DUTY_MEMBER, 2)
        awarded = set_duty(leader_session, 2, actors[:3], 4)
        self.assertEqual(awarded[0], ok)
        self.assertIn(promotion, awarded)
        notices = member_session.poll_replies()
        self.assertIn(promotion, notices)
        from actor_detail_protocol import build_social_state

        fields = role_fields(self.root, self.roles[1], now=self.store.wall_clock())
        self.assertEqual(fields['family_duty'], 2)
        self.assertIn(build_social_state(member.actor, fields), notices)
        member_session.next_review_poll = 0
        self.assertNotIn(promotion, member_session.poll_replies())
        cold = PurchaseStore(self.store.path, self.actor, self.policies)
        self.assertEqual(cold.state.social['family_duties'], {f'{rid:016x}': [2, joined_at, 0] for rid in actors[:3]})
        before = self.store.path.read_bytes()
        self.assertEqual(set_duty(leader_session, 2, actors[-1:], 5)[0], denied)
        self.assertEqual(set_duty(leader_session, 12, actors[:2], 6)[0], denied)
        self.assertEqual(self.store.path.read_bytes(), before)
        self.assertEqual(set_duty(leader_session, 12, actors[:1], 7)[0], ok)
        saved = self.store.path.read_bytes()
        self.assertEqual(set_duty(leader_session, 2, actors[:3], 4)[0], ok)
        self.assertEqual(self.store.path.read_bytes(), saved)
        self.assertEqual(role_fields(self.root, self.roles[1])['family_duty'], 12)
        member.leave_family(member.actor, request_key='c'*64)
        join('d')
        self.assertEqual(member.mall.store.state.social['joined_at'], joined_at)
        self.assertEqual(role_fields(self.root, self.roles[1])['family_duty'], wire.DUTY_MEMBER)
        self.assertEqual(set_duty(leader_session, 13, actors[-1:], 8)[0], ok)
        self.assertEqual(set_duty(leader_session, 13, actors[:1], 9)[0], denied)
        self.assertEqual(set_duty(leader_session, 3, actors[:1], 10)[0], ok)
        self.assertEqual(set_duty(leader_session, wire.DUTY_MEMBER, actors[:1], 11)[0], ok)

    def test_leadership_transfer_keeps_guild_assets_and_refreshes_both_online_roles(self):
        from actor_detail_protocol import build_social_state
        import family_haihe
        import family_warehouse
        from weekly_calendar_state import week_start

        source, successor = self.services
        for service in self.services:
            service.join_alliance(service.actor, 5)
        guild = source.create_family(self.actor, self.request, request_key='a'*64)['family']['id']
        successor.join_family(successor.actor, guild, '')
        source.join_list(self.actor, applicant_ids=[successor.actor], agree=True, request_key='b'*64)
        successor.receive_reviews()
        source.set_family_duty((successor.actor,), 2, 'c'*64)
        source.set_family_commanders((self.actor, successor.actor), 'd'*64)
        source.edit_family_elites((successor.actor,), grant=True, request_key='e'*64)
        successor.donate(10_000, 'f'*64)

        clock = week_start(self.store.wall_clock()) + 6*86400 + 13*3600
        for store in self.stores:
            store.wall_clock = lambda: clock
        self.assertTrue(family_haihe.scheduled(clock))
        draft = copy.deepcopy(self.store.state)
        draft.social['owned_family'].update(level=2, created_at=clock-60, exp=30, money=80000, jade=30)
        draft.social['haihe'] = dict(opened=clock, level=150, request='0'*64)
        draft.social['feitian'].update(open_week=week_start(clock), opened_at=clock)
        draft.social['warehouse'].update(auth={'1': [2, 20]}, reward_rates={min(family_warehouse.ACTIVITY_KEYS): 1})
        draft.social['commission']['projects'] = {'1': [0, 0, 0]}
        draft.social['drunk_challenge']['summon'] = dict(family=guild, started=clock, tier=1, level=150, request='1'*64)
        self.store._commit(draft)
        previous = source.family_for(self.actor)
        leader_session, member_session = (FamilyService(service.actor, lambda *a, **k: None, service, clock=lambda: clock)
                                          for service in self.services)
        for session in (leader_session, member_session):
            session.initial()
        issued = copy.deepcopy(self.stores[1].state)
        mid = wire.TRANSFER_LEADER_REQ

        def transfer(session, target):
            raw = struct.pack('>IIIIQIQ', 36, mid, 0, 17, session.actor, mid, target)
            return session.handle_request(mid, raw)

        denied = wire.build_transfer_leader_result(wire.LOCAL_REJECT)
        self.assertEqual(transfer(member_session, self.actor)[0], denied)
        self.assertEqual(transfer(leader_session, self.actor)[0], denied)
        self.assertEqual(transfer(leader_session, successor.actor+15)[0], denied)
        success = transfer(leader_session, successor.actor)
        self.assertEqual(success[0], wire.build_transfer_leader_result())
        for index, packets in enumerate((success, member_session.poll_replies())):
            mids = [int.from_bytes(packet[4:8], 'big') for packet in packets]
            self.assertIn(wire.INFO_NFY, mids)
            self.assertEqual(mids.count(wire.DUTY_CHANGED), 2)
            fields = role_fields(self.root, self.roles[index], now=clock)
            self.assertEqual(fields['family_duty'], (10, 1)[index])
            self.assertEqual(fields['family_leader_name'], self.roles[1]['name'].encode())
            self.assertIn(build_social_state(self.roles[index]['actor_id'], fields), packets)
        current = successor.family_for(successor.actor)
        self.assertEqual(current['leader'], successor.actor)
        for key in ('id', 'name', 'level', 'money', 'jade', 'treasury', 'elites', 'commanders', 'warehouse_auth'):
            self.assertEqual(current[key], previous[key], key)
        for key in ('haihe', 'feitian', 'warehouse', 'commission', 'drunk_challenge'):
            self.assertEqual(self.stores[1].state.social[key], draft.social[key], key)
        self.assertEqual(self.stores[1].state.wallets, issued.wallets)
        self.assertEqual(self.stores[1].state.social['donation'], issued.social['donation'])
        self.assertEqual(self.stores[1].state.social['family_duties'], {})
        self.assertIsNone(self.store.state.social['owned_family'])
        with self.assertRaisesRegex(PurchaseError, '重新发起'):
            self.stores[1]._commit(issued)
        saved = [store.path.read_bytes() for store in self.stores]
        self.assertEqual(transfer(leader_session, successor.actor)[0], success[0])
        self.assertEqual([store.path.read_bytes() for store in self.stores], saved)
        with self.assertRaisesRegex(SocialError, '只有帮主'):
            source.set_family_duty((successor.actor,), 2, '2'*64)
        successor.set_family_duty((self.actor,), 3, '3'*64)
        self.assertEqual(role_fields(self.root, self.roles[0])['family_duty'], 3)
        source.leave_family(self.actor, request_key='4'*64)
        self.assertEqual(successor.family_for(successor.actor)['leader'], successor.actor)

    def test_leadership_transfer_replays_interrupted_save_and_hydrates_approved_applicant(self):
        from actor_detail_protocol import build_social_state
        import native_inventory_store
        from native_purchase_store import FamilySavePending

        source, successor = self.services
        for service in self.services:
            service.join_alliance(service.actor, 5)
        guild = source.create_family(self.actor, self.request, request_key='a'*64)['family']['id']
        peer = FamilyService(successor.actor, lambda *a, **kw: None, successor)
        self.assertNotIn(wire.INFO_NFY, [int.from_bytes(p[4:8], 'big') for p in peer.initial()])
        successor.join_family(successor.actor, guild, '')
        source.join_list(self.actor, applicant_ids=[successor.actor], agree=True, request_key='b'*64)
        self.assertEqual(successor.mall.store.state.social['family_id'], 0)
        saved = [store.path.read_bytes() for store in self.stores]
        journal = self.root / 'offline_family_leadership.pending.json'
        with patch('native_inventory_store.atomic_replace', side_effect=OSError('disk full')):
            with self.assertRaisesRegex(OSError, 'disk full'):
                source.transfer_family_leadership(successor.actor, 'c'*64)
        self.assertEqual([store.path.read_bytes() for store in self.stores], saved)
        self.assertFalse(journal.exists())

        replace = native_inventory_store.atomic_replace

        def fail_second(source_path, target_path):
            if target_path == self.stores[1].path:
                raise OSError('target save unavailable')
            replace(source_path, target_path)

        with patch('native_inventory_store.atomic_replace', side_effect=fail_second):
            with self.assertRaises(FamilySavePending):
                source.transfer_family_leadership(successor.actor, 'c'*64)
        self.assertTrue(journal.exists())
        self.assertNotEqual(self.store.path.read_bytes(), saved[0])
        self.assertEqual(self.stores[1].path.read_bytes(), saved[1])
        cold = PurchaseStore(self.stores[1].path, successor.actor, self.policies)
        self.assertFalse(journal.exists())
        self.assertEqual(cold.state.social['family_id'], guild)
        self.assertEqual(cold.state.social['owned_family']['leader'], successor.actor)
        self.assertEqual(cold.state.social['applications'], [])
        self.assertEqual(successor.mall.store.state.social, cold.state.social)
        self.assertEqual(successor.receive_reviews(), (None, 0))
        self.assertEqual(source.transfer_family_leadership(successor.actor, 'c'*64)['leader'], successor.actor)
        packets = peer.poll_replies()
        self.assertIn(wire.INFO_NFY, [int.from_bytes(p[4:8], 'big') for p in packets])
        self.assertIn(build_social_state(successor.actor, role_fields(self.root, self.roles[1])), packets)

    def test_deputy_expel_batch_updates_online_rosters_and_replays_interrupted_save(self):
        from actor_detail_protocol import build_social_state
        import native_inventory_store

        leader, deputy = self.services
        for service in self.services:
            service.join_alliance(service.actor, 5)
        guild = leader.create_family(self.actor, self.request, request_key='a'*64)['family']['id']
        profiles = [dict(self.roles[1], actor_id=deputy.actor+i, name=f'帮众{i}') for i in (1, 2)]
        save_roles(self.root/'offline_roles.json', [*self.roles, *profiles])
        victim_stores = [PurchaseStore(store_path(self.root, role['actor_id']), role['actor_id'], self.policies,
                                       initial_wallets={'silver': 200000}, wall_clock=self.store.wall_clock)
                         for role in profiles]
        victims = [NativeSocial(SimpleNamespace(store=store, actor=role['actor_id'], nonce=f'expel-test-{i}'),
                                role, leader.emit) for i, (store, role) in enumerate(zip(victim_stores, profiles))]
        for victim in victims:
            victim.join_alliance(victim.actor, 5)
        targets = tuple(victim.actor for victim in victims)
        members = (deputy, *victims)
        stages = [FamilyService(service.actor, service.emit, service) for service in (leader, *members)]
        stages[-1].initial()
        for member in members:
            member.join_family(member.actor, guild, '')
        leader.join_list(self.actor, applicant_ids=[member.actor for member in members], agree=True, request_key='b'*64)
        for member in members[:2]:
            member.receive_reviews()
        leader.set_family_duty((deputy.actor,), 2, 'c'*64)
        leader.set_family_duty(targets[:1], 3, 'd'*64)
        leader.set_family_commanders(targets, 'e'*64)
        leader.edit_family_elites(targets, grant=True, request_key='f'*64)
        victims[0].donate(10_000, '0'*64)
        previous = leader.family_for(self.actor)
        for service in stages[:-1]:
            service.initial()
        self.assertEqual(victim_stores[1].state.social['family_id'], 0)

        def send(session, mid, actors):
            body = struct.pack(f'>{len(actors)}Q', *actors)
            if mid == wire.KICK_LIST_REQ:
                body = struct.pack('>i', len(actors)) + body
            raw = struct.pack('>IIIIQI', 28+len(body), mid, 0, 43, session.actor, mid) + body
            return session.handle_request(mid, raw)

        self.assertEqual(send(stages[3], wire.KICK_REQ, (deputy.actor,))[0],
                         wire.build_kick_result(wire.KICK_REQ, wire.LOCAL_REJECT))
        mid = wire.KICK_LIST_REQ
        denied = wire.build_kick_result(mid, wire.LOCAL_REJECT)
        for invalid in ((self.actor, targets[0]), (deputy.actor, targets[0]), (targets[0], targets[1]+10)):
            self.assertEqual(send(stages[1], mid, invalid)[0], denied)
        stores = [*self.stores, *victim_stores]
        saved = [store.path.read_bytes() for store in stores]
        with patch('native_inventory_store.atomic_replace', side_effect=OSError('disk full')):
            self.assertEqual(send(stages[1], mid, targets)[0], denied)
        self.assertEqual([store.path.read_bytes() for store in stores], saved)

        journal = self.root/'offline_family_leadership.pending.json'
        replace = native_inventory_store.atomic_replace

        def interrupt_last_serialized_save(source, destination):
            if destination == victim_stores[1].path:
                raise OSError('target save unavailable')
            replace(source, destination)

        personal = copy.deepcopy(victim_stores[0].state)
        with patch('native_inventory_store.atomic_replace', side_effect=interrupt_last_serialized_save):
            self.assertEqual(send(stages[1], mid, targets)[0], denied)
            self.assertTrue(journal.exists())
            self.assertEqual(victim_stores[1].path.read_bytes(), saved[-1])
        self.assertEqual(role_fields(self.root, profiles[1])['family_id'], 0)
        self.assertFalse(journal.exists())
        current = leader.family_for(self.actor)
        self.assertCountEqual([member['id'] for member in current['members']], [self.actor, deputy.actor])
        for key in ('money', 'treasury', 'jade'):
            self.assertEqual(current[key], previous[key])
        self.assertEqual(current['elites'], ())
        self.assertEqual(current['commanders'], ())
        self.assertEqual(victim_stores[0].state.wallets, personal.wallets)
        self.assertEqual(victim_stores[0].state.social['donation'], personal.social['donation'])
        with self.assertRaisesRegex(PurchaseError, '重新发起'):
            victim_stores[0]._commit(personal)

        notices = [wire.build_kick_notice(guild, self.request['name'], deputy.actor, self.roles[1]['name'], actor)
                   for actor in targets]
        persisted = [store.path.read_bytes() for store in stores]
        retried = send(stages[1], mid, targets)
        self.assertEqual(retried[0], wire.build_kick_result(mid))
        self.assertTrue(all(notice in retried for notice in notices))
        self.assertEqual(send(stages[1], mid, targets), [wire.build_kick_result(mid)])
        for index, stage in enumerate(stages):
            packets = stage.poll_replies()
            for t, notice in enumerate(notices):
                self.assertEqual(notice in packets, index == 0 or index == t+2)
            if index >= 2:
                fields = role_fields(self.root, profiles[index-2])
                self.assertEqual(fields['family_id'], 0)
                self.assertIn(build_social_state(stage.actor, fields), packets)
                stage.next_review_poll = 0
                self.assertNotIn(notices[index-2], stage.poll_replies())
        self.assertEqual([store.path.read_bytes() for store in stores], persisted)

        returning = victims[0]
        returning.join_family(returning.actor, guild, '')
        leader.join_list(self.actor, applicant_ids=[returning.actor], agree=True, request_key='1'*64)
        returning.receive_reviews()
        self.assertEqual(returning.mall.store.state.social['joined_at'], personal.social['joined_at'])
        self.assertEqual(role_fields(self.root, profiles[0])['family_duty'], wire.DUTY_MEMBER)
        family = returning.family_for(returning.actor)
        self.assertEqual((family['commanders'], family['elites']), ((), ()))
        leader.set_family_duty((deputy.actor,), 12, '2'*64)
        self.assertEqual(send(stages[1], wire.KICK_REQ, (returning.actor,))[0], wire.build_kick_result(wire.KICK_REQ))
        self.assertEqual(returning.membership(returning.actor)['family_id'], 0)

    def test_family_union_creation_finishes_once_after_three_leaders_confirm(self):
        import family_union as union
        import native_inventory_store
        from native_purchase_store import FamilySavePending

        now = [1800000000]
        extra = dict(self.roles[0], actor_id=self.actor+2, name='创盟角色')
        self.roles.append(extra)
        save_roles(self.root/'offline_roles.json', self.roles)
        extra_store = PurchaseStore(store_path(self.root, extra['actor_id']), extra['actor_id'], self.policies,
                                    initial_items=[NormalItem(2002063, 1102, 1, 0, flags=1)],
                                    initial_wallets={'bound_silver': 150000})
        self.stores.append(extra_store)
        self.services.append(NativeSocial(SimpleNamespace(store=extra_store), extra, self.service.emit))
        guilds = []
        for index, (service, store) in enumerate(zip(self.services, self.stores, strict=True)):
            store.wall_clock = lambda: now[0]
            service.join_alliance(service.actor, 5)
            guilds.append(service.create_family(service.actor, dict(self.request, name=f'创盟帮派{index}', word=chr(0x4e00+index)),
                                                request_key='a'*64)['family']['id'])
            staged = copy.deepcopy(store.state)
            staged.social['owned_family'].update(level=2, money=2_500_000)
            staged.wallets.update(bound_silver=1_100_000, silver=210_000)
            store._commit(staged)
        initiator, partner, last = self.services
        actors = [p.actor for p in self.services]
        party = dict(team_id=123, leader=actors[0], members=actors, member_readiness=dict.fromkeys(actors, True),
                     scopes=[(actor, union.CITY, f'role-scene-{i}', 0) for i, actor in enumerate(actors)])
        name = dict(name='群英聚义', word='义')
        with self.assertRaisesRegex(ValueError, '队长'):
            partner.manage_family_union_creation(union.CREATE_REQ, name, '1'*64, party)
        with self.assertRaisesRegex(ValueError, '杭州'):
            initiator.manage_family_union_creation(union.CREATE_REQ, name, '1'*64,
                                                   dict(party, scopes=[(actors[0], 10012, 'other map', 0)]))
        initiator.manage_family_union_creation(union.CREATE_REQ, name, '1'*64, party)
        pending, = partner.family_union_view(notifications=True)[2]
        self.assertEqual([row['id'] for row in pending[1]['members']], guilds)
        session = pending[0]
        partner.manage_family_union_creation(union.CREATE_ANSWER, dict(session=session, agree=False), '2'*64, party)
        self.assertEqual(initiator.family_union_view(notifications=True)[3], [session, False])
        self.assertIsNone(initiator.family_union_view()[1])
        self.assertEqual([store.state.wallets['bound_silver'] for store in self.stores], [1_100_000]*3)

        initiator.manage_family_union_creation(union.CREATE_REQ, name, '3'*64, party)
        expired = last.family_union_view(notifications=True)[2][0][0]
        now[0] += union.CREATION_SECONDS
        with self.assertRaisesRegex(SocialError, '失效'):
            last.manage_family_union_creation(union.CREATE_ANSWER, dict(session=expired, agree=True), '4'*64, party)
        self.assertEqual(initiator.family_union_view(notifications=True)[3], [expired, False])

        initiator.manage_family_union_creation(union.CREATE_REQ, name, '5'*64, party)
        session = partner.family_union_view(notifications=True)[2][0][0]
        confirm = dict(session=session, agree=True)
        partner.manage_family_union_creation(union.CREATE_ANSWER, confirm, '6'*64, party)
        self.assertFalse(partner.family_union_view(notifications=True)[2])
        self.assertFalse(last.family_union_view()[0])
        self.assertEqual([store.state.wallets['bound_silver'] for store in self.stores], [1_100_000]*3)
        with self.assertRaisesRegex(SocialError, '变化'):
            last.manage_family_union_creation(union.CREATE_ANSWER, confirm, '7'*64, dict(party, team_id=125))
        draft = copy.deepcopy(extra_store.state)
        draft.wallets['bound_silver'] = 400_000
        extra_store._commit(draft)
        with self.assertRaisesRegex(SocialError, '500000碎银'):
            last.manage_family_union_creation(union.CREATE_ANSWER, confirm, '7'*64, party)
        draft = copy.deepcopy(extra_store.state)
        draft.wallets['bound_silver'] = 1_100_000
        extra_store._commit(draft)
        before = [store.path.read_bytes() for store in self.stores]
        with patch('native_inventory_store.atomic_replace', side_effect=OSError('union journal unavailable')):
            with self.assertRaisesRegex(OSError, 'union journal unavailable'):
                last.manage_family_union_creation(union.CREATE_ANSWER, confirm, '7'*64, party)
        self.assertEqual([store.path.read_bytes() for store in self.stores], before)
        replace = native_inventory_store.atomic_replace
        journal = self.root/'offline_family_leadership.pending.json'

        def interrupt(source, destination):
            if destination == extra_store.path:
                raise OSError('one founder save unavailable')
            replace(source, destination)

        with patch('native_inventory_store.atomic_replace', side_effect=interrupt):
            with self.assertRaises(FamilySavePending):
                last.manage_family_union_creation(union.CREATE_ANSWER, confirm, '7'*64, party)
            self.assertTrue(journal.exists())
        self.assertEqual(initiator.family_union_view(notifications=True)[3], [session, True])
        self.assertIsNone(initiator.family_union_view(notifications=True)[3])
        self.assertFalse(journal.exists())
        last.manage_family_union_creation(union.CREATE_ANSWER, confirm, '7'*64, party)
        for index, (service, store) in enumerate(zip(self.services, self.stores, strict=True)):
            current = service.family_for(service.actor)
            self.assertEqual((current['union_id'], current['union_count'], current['money']), (session, 3, 1_500_000))
            self.assertEqual((store.state.wallets['bound_silver'], store.state.wallets['silver']), (600_000, 210_000))
            cold = PurchaseStore(store.path, actors[index], self.policies, wall_clock=store.wall_clock)
            cold_session = NativeSocial(SimpleNamespace(store=cold), self.roles[index], self.service.emit)
            self.assertEqual(cold_session.family_union_view()[1]['id'], session)
        with self.assertRaisesRegex(SocialError, '无权'):
            partner.set_dkp_rules(guilds[1], '联盟规则', {0: 2}, 'a1'*32)
        initiator.set_dkp_rules(guilds[1], '联盟规则', {0: 2}, 'a2'*32)
        self.assertEqual(partner.family_for(partner.actor)['money'], 1_000_000)
        self.assertEqual(initiator.family_for(initiator.actor)['money'], 1_500_000)
        initiator.adjust_dkp(1, 3, '团队补记', tuple(actors[:2]), 'a3'*32, by_team=True)
        _, dkp_guild, members = initiator.dkp(actor=partner.actor)
        self.assertEqual((dkp_guild, members[partner.actor][1][-1][2]), (guilds[1], 3))
        self.assertEqual(initiator.dkp(actor=initiator.actor)[2][initiator.actor][1], [])
        initiator.leave_family(initiator.actor, request_key='8'*64)
        own = partner.family_union_view()[1]
        self.assertEqual((own['id'], own['leader'], [f['id'] for f in own['members']]), (session, partner.actor, guilds[1:]))
        partner.leave_family(partner.actor, request_key='9'*64)
        self.assertIsNone(last.family_union_view()[1])

    def test_family_union_membership_checks_rights_expiry_capacity_and_cooldown(self):
        from actor_activity_state import DAY
        import family_union as union

        now = [1800000000]
        for i in range(2, 6):
            role = dict(self.roles[0], actor_id=self.actor+i, name=f'成员角色{i}')
            self.roles.append(role)
            store = PurchaseStore(store_path(self.root, role['actor_id']), role['actor_id'], self.policies,
                                  initial_items=[NormalItem(2002063, 1100+i, 1, 0, flags=1)],
                                  initial_wallets={'bound_silver': 150000})
            self.stores.append(store)
            self.services.append(NativeSocial(SimpleNamespace(store=store), role, self.service.emit))
        save_roles(self.root/'offline_roles.json', self.roles)
        guilds, names = [], []
        for i, (service, store) in enumerate(zip(self.services, self.stores, strict=True)):
            store.wall_clock = lambda: now[0]
            service.join_alliance(service.actor, 6 if i == 5 else 5)
            name = f'联盟成员帮{i}'
            names.append(name)
            guilds.append(service.create_family(service.actor, dict(self.request, name=name, word=chr(0x4e00+len(guilds))),
                                                request_key='a'*64)['family']['id'])
            draft = copy.deepcopy(store.state)
            draft.social['owned_family'].update(level=2 if i == 2 else 3, money=2_000_000)
            draft.wallets['bound_silver'] = 600_000
            store._commit(draft)
        a, b, c, d, e, rival = self.services
        party = dict(team_id=123, leader=a.actor, members=(a.actor, b.actor),
                     member_readiness={a.actor: True, b.actor: True},
                     scopes=[(actor, union.CITY, str(actor), 0) for actor in (a.actor, b.actor)])
        a.manage_family_union_creation(union.CREATE_REQ, dict(name='群侠同心', word='同'), '1'*64, party)
        union_id = b.family_union_view(notifications=True)[2][0][0]
        b.manage_family_union_creation(union.CREATE_ANSWER, dict(session=union_id, agree=True), '2'*64, party)
        previous = json.loads(self.stores[0].path.read_bytes())['social']
        with self.assertRaisesRegex(ValueError, '联盟事件要求角色存档版本179'):
            social_state.load(previous, version=178)
        previous['family_union']['owned'][f'{union_id:016x}'].pop('events')
        self.assertEqual(social_state.load(previous, version=170)['family_union'], previous['family_union'])

        seq = iter(range(0x20, 0xf0))

        def perform(service, mid, **fields):
            service.manage_family_union_membership(mid, fields, f'{next(seq):064x}')

        with self.assertRaisesRegex(SocialError, '权限'):
            perform(b, union.KICK_REQ, name=names[0], target=0)
        with self.assertRaisesRegex(SocialError, '3级'):
            perform(c, union.APPLY_REQ, target=union_id)
        with self.assertRaisesRegex(SocialError, '同盟会'):
            perform(rival, union.APPLY_REQ, target=union_id)
        perform(a, union.INVITE_REQ, name=names[2], target=0)
        self.assertEqual(c.family_union_view(notifications=True)[4][0][1],
                         union.build_join_invite(a.family_union_view()[1]))
        now[0] += union.INQUIRY_SECONDS
        with self.assertRaisesRegex(SocialError, '失效'):
            perform(c, union.INVITE_ANSWER, target=union_id, agree=True)
        perform(a, union.INVITE_REQ, name=names[2], target=0)
        perform(c, union.INVITE_ANSWER, target=union_id, agree=False)
        self.assertEqual(a.family_union_view(notifications=True)[5], ([union.INVITATION, False, names[2]],))
        self.assertEqual(a.family_union_view(notifications=True)[5], ())
        self.assertIsNone(c.family_union_view()[1])

        perform(d, union.APPLY_REQ, target=union_id)
        self.assertEqual(a.family_union_view(notifications=True)[4][0][1], union.build_application(guilds[3], names[3]))
        self.assertFalse(b.family_union_view(notifications=True)[4])
        paths = [self.stores[i].path for i in (0, 3)]
        saved = [path.read_bytes() for path in paths]
        answer = dict(target=guilds[3], agree=True)
        with patch('native_inventory_store.atomic_replace', side_effect=OSError('membership journal unavailable')):
            with self.assertRaisesRegex(OSError, 'membership journal unavailable'):
                a.manage_family_union_membership(union.APPLY_ANSWER, answer, 'b'*64)
        self.assertEqual([path.read_bytes() for path in paths], saved)
        a.manage_family_union_membership(union.APPLY_ANSWER, answer, 'b'*64)
        a.manage_family_union_membership(union.APPLY_ANSWER, answer, 'b'*64)
        self.assertEqual(d.family_union_view(notifications=True)[5], ([union.APPLICATION, True, names[3]],))
        self.assertEqual(d.family_for(d.actor)['money'], 2_000_000)
        self.assertEqual(d.mall.store.state.wallets['bound_silver'], 600_000)
        perform(a, union.INVITE_REQ, name=names[2], target=0)
        perform(c, union.INVITE_ANSWER, target=union_id, agree=True)
        self.assertEqual([f['id'] for f in c.family_union_view()[1]['members']], [*guilds[:2], guilds[3], guilds[2]])
        with self.assertRaisesRegex(SocialError, '名额'):
            perform(e, union.APPLY_REQ, target=union_id)
        with self.assertRaisesRegex(SocialError, '找不到'):
            perform(a, union.KICK_REQ, name=names[2], target=guilds[3])
        with self.assertRaisesRegex(SocialError, '其他帮派'):
            perform(a, union.KICK_REQ, name=names[0], target=0)
        perform(a, union.KICK_REQ, name=names[2], target=0)
        perform(b, union.EXIT_REQ)
        self.assertIsNone(c.family_union_view()[1])
        self.assertIsNone(b.family_union_view()[1])
        self.assertEqual([f['id'] for f in a.family_union_view()[1]['members']], [guilds[0], guilds[3]])
        now[0] += 3*DAY-1
        with self.assertRaisesRegex(SocialError, '3天'):
            perform(a, union.INVITE_REQ, name=names[2], target=0)
        with self.assertRaisesRegex(SocialError, '3天'):
            perform(b, union.APPLY_REQ, target=union_id)
        now[0] += 1
        perform(a, union.INVITE_REQ, name=names[2], target=0)
        perform(c, union.INVITE_ANSWER, target=union_id, agree=True)
        perform(a, union.EXIT_REQ)
        cold_store = PurchaseStore(self.stores[3].path, d.actor, self.policies, wall_clock=lambda: now[0])
        cold = NativeSocial(SimpleNamespace(store=cold_store), self.roles[3], self.service.emit)
        self.assertEqual(cold.family_union_view()[1]['leader'], d.actor)
        d.leave_family(d.actor, request_key='c'*64)
        self.assertFalse(c.family_union_view()[0])
        current = json.loads(self.stores[0].path.read_bytes())['social']
        events = current['family_union']['owned'][f'{union_id:016x}'].pop('events')['rows']
        self.assertEqual(events[-1], ['leave', now[0], names[3]])
        with self.assertRaisesRegex(ValueError, '版本171'):
            social_state.load(current, version=170)
        replacement = dict(party, leader=c.actor, members=(c.actor, e.actor), member_readiness={c.actor: True, e.actor: True},
                           scopes=[(actor, union.CITY, str(actor), 0) for actor in (c.actor, e.actor)])
        with self.assertRaisesRegex(ValueError, '3天'):
            c.manage_family_union_creation(union.CREATE_REQ, dict(name='诸君同道', word='道'), 'd'*64, replacement)

    def test_badge_display_save_failure_replay_and_old_schema(self):
        from native_purchase_store import VERSION

        leader, outsider = self.services
        leader.join_alliance(leader.actor, 5)
        leader.create_family(leader.actor, self.request, request_key='a'*64)
        before = self.store.path.read_bytes()
        self.assertNotIn('badge_display', json.loads(before)['social'])
        self.assertEqual(social_state.load(json.loads(before)['social'], version=176)['badge_display'], 0)
        self.assertEqual(leader.badge_profile()['badge_display'], wire.DISPLAY_FAMILY)
        with self.assertRaisesRegex(SocialError, '没有可展示'):
            leader.set_badge_display(wire.DISPLAY_UNION)
        with self.assertRaisesRegex(SocialError, '加入帮派'):
            outsider.set_badge_display(wire.DISPLAY_FAMILY)
        with patch('native_inventory_store.atomic_replace', side_effect=OSError('badge preference write failed')):
            with self.assertRaisesRegex(OSError, 'badge preference write failed'):
                leader.set_badge_display(wire.DISPLAY_FAMILY)
        self.assertEqual(self.store.path.read_bytes(), before)
        self.assertEqual(self.store.state.social['badge_display'], 0)
        self.assertEqual(leader.set_badge_display(wire.DISPLAY_FAMILY)['badge_display'], wire.DISPLAY_FAMILY)
        saved = self.store.path.read_bytes()
        leader.set_badge_display(wire.DISPLAY_FAMILY)
        self.assertEqual(self.store.path.read_bytes(), saved)
        document = json.loads(saved)
        self.assertEqual(document['version'], VERSION)
        self.assertEqual(document['social']['badge_display'], 1)
        with self.assertRaisesRegex(ValueError, '177'):
            social_state.load(document['social'], version=176)
        cold = PurchaseStore(self.store.path, leader.actor, self.policies, wall_clock=self.store.wall_clock)
        self.assertEqual(cold.state.social['badge_display'], 1)

    def test_badges_validate_availability_and_commit_guild_or_union_funds(self):
        import family_union as union

        now = 1800000000
        for i in (2, 3, 4):
            role = dict(self.roles[0], actor_id=self.actor+i, name=f'徽字角色{i}')
            store = PurchaseStore(store_path(self.root, role['actor_id']), role['actor_id'], self.policies,
                                  initial_items=[NormalItem(2002063, 1100+i, 1, 0, flags=1)],
                                  initial_wallets={'bound_silver': 150000}, wall_clock=lambda: now)
            self.roles.append(role)
            self.stores.append(store)
            self.services.append(NativeSocial(SimpleNamespace(store=store), role, self.service.emit))
        save_roles(self.root/'offline_roles.json', self.roles)
        a, b, c, d, deputy = self.services
        guilds = []
        for i, service in enumerate(self.services):
            store = service.mall.store
            store.wall_clock = lambda: now
            service.join_alliance(service.actor, 5)
            if service is deputy:
                break
            guilds.append(service.create_family(service.actor, dict(self.request, name=f'徽字甲{i}', word='甲乙丙丁'[i]),
                                                request_key='a'*64)['family']['id'])
            draft = copy.deepcopy(store.state)
            draft.social['owned_family'].update(level=3, money=45_000_000)
            draft.wallets['bound_silver'] = 600_000
            store._commit(draft)
        with self.assertRaisesRegex(SocialError, '徽字已被'):
            deputy.create_family(deputy.actor, dict(self.request, name='重用徽字', word='甲'), request_key='a'*64)

        def party(principal, partner):
            actors = [principal.actor, partner.actor]
            return dict(team_id=principal.actor, leader=principal.actor, members=actors,
                        member_readiness=dict.fromkeys(actors, True),
                        scopes=[(actor, union.CITY, str(actor), 0) for actor in actors])

        first, second = party(a, b), party(c, d)
        a.manage_family_union_creation(union.CREATE_REQ, dict(name='东海盟约', word='东'), '1'*64, first)
        with self.assertRaisesRegex(SocialError, '徽字已被'):
            c.manage_family_union_creation(union.CREATE_REQ, dict(name='北岳盟约', word='东'), '1'*64, second)
        c.manage_family_union_creation(union.CREATE_REQ, dict(name='北岳盟约', word='北'), '1'*64, second)
        for partner, room in ((b, first), (d, second)):
            battle_id = partner.family_union_view(notifications=True)[2][0][0]
            partner.manage_family_union_creation(union.CREATE_ANSWER, dict(session=battle_id, agree=True), '2'*64, room)

        change = dict(word='东海')
        self.assertTrue(a.family_union_view()[1]['badge'])
        c.manage_family_union_economy(union.CHECK_BADGE_REQ, change, '')
        with self.assertRaisesRegex(SocialError, '权限'):
            b.manage_family_union_economy(union.CHECK_BADGE_REQ, change, '')
        with self.assertRaisesRegex(SocialError, '资金不足'):
            a.manage_family_union_economy(union.SET_BADGE_REQ, change, '3'*64)
        with self.assertRaisesRegex(SocialError, '已使用'):
            a.manage_family_union_economy(union.CHECK_BADGE_REQ, dict(word='东'), '')
        with self.assertRaisesRegex(SocialError, '汉字'):
            a.manage_family_union_economy(union.CHECK_BADGE_REQ, dict(word='a'), '')
        a.manage_family_union_economy(union.PAYUP_REQ, dict(amount=20_000_000), '4'*64)
        mask = union.duty_rules()[union.VICE][1] | (1 << union.AUTH_BITS['bBadge'])
        a.manage_family_union_governance(union.AUTH_REQ, dict(duty=union.VICE, mask=mask), '5'*64)
        before = [store.path.read_bytes() for store in self.stores]
        b.manage_family_union_economy(union.CHECK_BADGE_REQ, change, '')
        self.assertEqual([store.path.read_bytes() for store in self.stores], before)
        with patch('native_inventory_store.atomic_replace', side_effect=OSError('badge commit failed')):
            with self.assertRaisesRegex(OSError, 'badge commit failed'):
                b.manage_family_union_economy(union.SET_BADGE_REQ, change, '6'*64)
        self.assertEqual([store.path.read_bytes() for store in self.stores], before)
        b.manage_family_union_economy(union.SET_BADGE_REQ, change, '6'*64)
        b.manage_family_union_economy(union.SET_BADGE_REQ, change, '6'*64)
        view = a.family_union_view()[1]
        self.assertEqual((view['word'], view['badge'], view['money']), ('东海', True, 10_000_000))
        with self.assertRaisesRegex(SocialError, '徽字已被'):
            c.manage_family_union_economy(union.CHECK_BADGE_REQ, change, '')
        with self.assertRaisesRegex(SocialError, '徽字已被'):
            c.manage_family_union_economy(union.SET_BADGE_REQ, change, '7'*64)

        b.invite_to_family(deputy.actor, 'd'*64)
        deputy.answer_family_invitation(b.actor, guilds[1], True, 'e'*64)
        with self.assertRaisesRegex(SocialError, '权限'):
            deputy.change_family_badge(1, '星辰', '7'*64)
        b.set_family_duty([deputy.actor], 2, 'f'*64)
        with self.assertRaisesRegex(SocialError, '徽标'):
            deputy.change_family_badge(9, '星辰', '7'*64)
        with self.assertRaisesRegex(SocialError, '徽字已被'):
            deputy.change_family_badge(1, '甲', '7'*64)
        before = [store.path.read_bytes() for store in self.stores]
        with patch('native_inventory_store.atomic_replace', side_effect=OSError('guild badge commit failed')):
            with self.assertRaisesRegex(OSError, 'guild badge commit failed'):
                deputy.change_family_badge(1, '星辰', '7'*64)
        self.assertEqual([store.path.read_bytes() for store in self.stores], before)
        self.assertEqual(deputy.change_family_badge(1, '星辰', '7'*64)['word'], '星辰')
        self.assertEqual(deputy.change_family_badge(1, '星辰', '7'*64)['money'], 34_000_000)
        self.assertEqual(role_fields(self.root, a.role)['family_word'], '甲'.encode())
        self.assertEqual(role_fields(self.root, deputy.role)['family_word'], '星辰'.encode())
        self.assertEqual(b.family_union_view()[1]['word'], '东海')
        old = a.mall.store
        a.mall.store = PurchaseStore(old.path, a.actor, self.policies, wall_clock=old.wall_clock)
        self.assertEqual(a.family_union_view()[1]['word'], '东海')
        with self.assertRaisesRegex(ValueError, '175'):
            social_state.load(json.loads(deputy.mall.store.path.read_bytes())['social'], version=174)

    def test_family_union_payup_rename_and_power_share_one_persistent_ledger(self):
        from actor_activity_state import DAY
        import family_union as union
        from social_state import load

        now = [1800000000]
        guilds = []
        for index, (service, store) in enumerate(zip(self.services, self.stores, strict=True)):
            store.wall_clock = lambda: now[0]
            service.join_alliance(service.actor, 5)
            guild = service.create_family(service.actor, dict(self.request, name=f'联盟账目{index}', word=chr(0x4e00+index)),
                                          request_key='a'*64)['family']['id']
            guilds.append(guild)
            draft = copy.deepcopy(store.state)
            draft.social['owned_family'].update(level=3, money=45_000_000)
            draft.wallets['bound_silver'] = 600_000
            store._commit(draft)
        leader, vice = self.services
        participants = (leader.actor, vice.actor)
        party = dict(team_id=123, leader=leader.actor, members=participants,
                     member_readiness=dict.fromkeys(participants, True),
                     scopes=[(actor, union.CITY, str(actor), 0) for actor in participants])
        leader.manage_family_union_creation(union.CREATE_REQ, dict(name='账目初名', word='盟'), '1'*64, party)
        union_id = vice.family_union_view(notifications=True)[2][0][0]
        vice.manage_family_union_creation(union.CREATE_ANSWER, dict(session=union_id, agree=True), '2'*64, party)
        saved_before_pay = self.stores[0].path.read_bytes()
        legacy = json.loads(saved_before_pay)
        legacy['social']['family_union']['owned'][f'{union_id:016x}'].pop('events')
        self.assertEqual(load(legacy['social'], version=173)['family_union'], legacy['social']['family_union'])

        role = dict(self.roles[0], actor_id=self.actor+2, name='经办军师')
        self.roles.append(role)
        save_roles(self.root/'offline_roles.json', self.roles)
        steward_store = PurchaseStore(store_path(self.root, role['actor_id']), role['actor_id'], self.policies,
                                      wall_clock=lambda: now[0])
        steward = NativeSocial(SimpleNamespace(store=steward_store), role, self.service.emit)
        self.stores.append(steward_store)
        steward.join_alliance(steward.actor, 5)
        vice.invite_to_family(steward.actor, 'd'*64)
        steward.answer_family_invitation(vice.actor, guilds[1], True, 'e'*64)
        with self.assertRaisesRegex(SocialError, '军师'):
            steward.manage_family_union_economy(union.PAYUP_REQ, dict(amount=40_000_000), '3'*64)
        vice.set_family_duty([steward.actor], 12, 'f'*64)

        def view(service=leader):
            row = service.family_union_view()[1]
            return row['name'], row['money'], row['power'], row['power_bought']

        self.assertEqual(view(), ('账目初名', 0, 600, 0))
        with self.assertRaisesRegex(SocialError, '资金不足'):
            leader.manage_family_union_economy(union.BUY_POWER_REQ, {}, '3'*64)
        with self.assertRaisesRegex(SocialError, '只有龙首'):
            vice.manage_family_union_economy(union.RENAME_REQ, dict(name='越权改名'), '3'*64)
        with self.assertRaisesRegex(SocialError, '资金不足'):
            vice.manage_family_union_economy(union.PAYUP_REQ, dict(amount=45_000_000), '3'*64)
        before = [store.path.read_bytes() for store in self.stores]
        with patch('native_inventory_store.atomic_replace', side_effect=OSError('payup journal failed')):
            with self.assertRaisesRegex(OSError, 'payup journal failed'):
                steward.manage_family_union_economy(union.PAYUP_REQ, dict(amount=40_000_000), '3'*64)
        self.assertEqual([store.path.read_bytes() for store in self.stores], before)
        steward.manage_family_union_economy(union.PAYUP_REQ, dict(amount=40_000_000), '3'*64)
        paid_files = [store.path.read_bytes() for store in self.stores]
        steward.manage_family_union_economy(union.PAYUP_REQ, dict(amount=40_000_000), '3'*64)
        self.assertEqual([store.path.read_bytes() for store in self.stores], paid_files)
        self.assertEqual(view(vice), ('账目初名', 40_000_000, 600, 0))
        self.assertEqual(vice.family_for(vice.actor)['money'], 4_000_000)
        leader.manage_family_union_economy(union.CHECK_NAME_REQ, dict(name='账目新名'), '')
        self.assertEqual([store.path.read_bytes() for store in self.stores], paid_files)
        with self.assertRaisesRegex(SocialError, '被使用'):
            leader.manage_family_union_economy(union.CHECK_NAME_REQ, dict(name='账目初名'), '')
        leader.manage_family_union_economy(union.RENAME_REQ, dict(name='账目新名'), '4'*64)
        vice.manage_family_union_economy(union.BUY_POWER_REQ, {}, '5'*64)
        vice.manage_family_union_economy(union.BUY_POWER_REQ, {}, '5'*64)
        self.assertEqual(view(vice), ('账目新名', 20_000_000, 700, 1))
        self.assertEqual(vice.family_for(vice.actor)['union_name'], '账目新名')
        leader.manage_family_union_economy(union.BUY_POWER_REQ, {}, '6'*64)
        self.assertEqual(view(), ('账目新名', 0, 800, 2))

        old = self.stores[0]
        old_social = json.loads(old.path.read_bytes())['social']
        old_social['family_union']['owned'][f'{union_id:016x}'].pop('events')
        with self.assertRaisesRegex(ValueError, '174'):
            load(old_social, version=173)
        leader.mall.store = self.stores[0] = PurchaseStore(old.path, leader.actor, self.policies,
                                                         wall_clock=old.wall_clock)
        now[0] += DAY
        self.assertEqual(view(), ('账目新名', 0, 1000, 0))
        leader.manage_family_union_economy(union.PAYUP_REQ, dict(amount=10_000_000), '7'*64)
        vice.manage_family_union_economy(union.BUY_POWER_REQ, {}, '8'*64)
        self.assertEqual(view(), ('账目新名', 0, 1100, 1))
        now[0] += 10*DAY
        self.assertEqual(view(), ('账目新名', 0, 2400, 0))
        with self.assertRaisesRegex(SocialError, '行动力上限'):
            leader.manage_family_union_economy(union.BUY_POWER_REQ, {}, '9'*64)
        self.assertEqual(guilds, [row['id'] for row in leader.family_union_view()[1]['members']])

    def test_union_dkp_rates_use_event_time_and_union_funds(self):
        from actor_activity_state import DAY
        from build_create_role_probe import cs
        import family_resource_donation as resources
        import family_union as union
        import family_xiaoye as xiaoye
        from static.mall.emulate_empty_actor import CPU, OUTPUT
        from weekly_calendar_state import week_start

        week = week_start(1800000000)
        now = [week + 2*DAY + xiaoye.WINDOWS[xiaoye.PRIOR][1] - 2]
        extra = dict(self.roles[0], actor_id=self.actor+2, name='外帮角色')
        self.roles.append(extra)
        save_roles(self.root/'offline_roles.json', self.roles)
        third = PurchaseStore(store_path(self.root, extra['actor_id']), extra['actor_id'], self.policies,
                              initial_items=[NormalItem(2002063, 1002, 2, 0, flags=1)],
                              initial_wallets={'bound_silver': 100000, 'silver': 200000})
        self.stores.append(third)
        self.services.append(NativeSocial(SimpleNamespace(store=third, nonce='union-rates'), extra, self.service.emit))
        self.policies[2002054] = ItemPolicy('normal', 99, allowed_flags=(0, 1))
        guilds = []
        for i, (service, store) in enumerate(zip(self.services, self.stores, strict=True)):
            store.policies[2002054] = self.policies[2002054]
            store.wall_clock = lambda: now[0]
            service.mall.snapshot_packets = lambda proposed=None: []
            service.mall._restore = lambda: None
            service.join_alliance(service.actor, 5)
            guilds.append(service.create_family(service.actor, dict(self.request, name=f'计分帮派{i}', word='甲乙丙'[i]),
                                                request_key='a'*64)['family']['id'])
            draft = copy.deepcopy(store.state)
            draft.social['owned_family'].update(level=3, money=5_000_000)
            draft.wallets['bound_silver'] = 600_000
            store._commit(draft)
            service.set_dkp_rules(guilds[-1], '本帮默认', {8: i+2}, 'b'*64)
        a, b, c = self.services
        party = dict(team_id=123, leader=a.actor, members=(a.actor, b.actor),
                     member_readiness={a.actor: True, b.actor: True},
                     scopes=[(rid, union.CITY, str(rid), 0) for rid in (a.actor, b.actor)])
        a.manage_family_union_creation(union.CREATE_REQ, dict(name='统一计分', word='分'), 'c'*64, party)
        union_id = b.family_union_view(notifications=True)[2][0][0]
        b.manage_family_union_creation(union.CREATE_ANSWER, dict(session=union_id, agree=True), 'd'*64, party)
        a.manage_family_union_economy(union.PAYUP_REQ, dict(amount=2*dkp.RULE_COST), 'e'*64)
        a.manage_family_union_governance(union.SET_DKP_ADMINS_REQ, dict(actors=[b.actor]), 'f'*64)
        handlers = [FamilyService(service.actor, service.emit, service) for service in self.services]

        def packet(index, mid, data, flow=1):
            page = handlers[index]
            raw = struct.pack('>IIIIQI', 28+len(data), mid, 0, flow, page.actor, mid) + data
            return page.handle_request(mid, raw)[0]

        def change(index, score, flow, *, target=union_id, mid=wire.UNION_DKP_RULE_SET_REQ, prior_score=None):
            actor = handlers[index].actor
            data = struct.pack('>QQ', actor, target) + cs('统一标准'.encode())
            data += struct.pack('>iiqq', 1 if prior_score is None else 2, dkp.MONEY, score, 100_000)
            if prior_score is not None:
                data += struct.pack('>iq', 10, prior_score)
            decoded = CPU(data)
            self.assertEqual(decoded.run(0x39E74D0), (0, len(data)))
            result = packet(index, mid, data, flow)
            self.assertEqual(result[4:8], struct.pack('>I', wire.UNION_DKP_RULE_SET_RSP if mid == wire.UNION_DKP_RULE_SET_REQ
                                                   else wire.DKP_RULE_SET_RSP))
            decoded = CPU(result[12:])
            self.assertEqual(decoded.run(0x38F6BB0), (0, len(result)-12))
            self.assertEqual(decoded.read(OUTPUT, 8), actor)
            return struct.unpack_from('>i', result, 20)[0]

        def rule_packet(index, mid, decoder, count, *, visible=True):
            raw = packet(index, mid, struct.pack('>Q', union_id))
            native = CPU(raw[12:])
            self.assertEqual(native.run(decoder), (0, len(raw)-12))
            self.assertEqual((native.read(OUTPUT, 8), native.read(OUTPUT+8, 4)), (union_id if visible else 0, count))
            return native

        def submit(index, guid):
            store = self.stores[index]
            draft = copy.deepcopy(store.state)
            draft.items.append(NormalItem(2002054, 2000+guid, 10, 1))
            store._commit(draft)
            self.services[index].submit_resources(resources.BAG, 1, f'{guid:064x}')
            return dkp.pve_records(store.state.social, guilds[index], now[0])[-1][2]

        now[0] += 2
        self.assertLess(change(2, 7, 1), 0)
        self.assertLess(change(1, 7, 1, target=guilds[0]), 0)
        rule_packet(2, wire.UNION_DKP_RULES_REQ, 0x39E5110, 0, visible=False)
        rule_packet(1, wire.UNION_DKP_RULES_REQ, 0x39E5110, 10)
        before = tuple(store.path.read_bytes() for store in self.stores)
        with patch('native_purchase_store._replace_purchase_bytes', side_effect=OSError('union DKP journal unavailable')):
            self.assertLess(change(1, 7, 2), 0)
        self.assertEqual(tuple(store.path.read_bytes() for store in self.stores), before)
        self.assertEqual(change(1, 7, 2), 0)
        self.assertEqual(change(1, 7, 2), 0)
        self.assertEqual(a.family_union_view()[1]['money'], dkp.RULE_COST)
        self.assertEqual(struct.unpack('>i', packet(1, wire.DKP_RULE_COUNT_REQ, b'\0')[12:])[0], 2)
        a.set_dkp_rules(guilds[0], '本帮默认', {8: 2}, 'b'*64)
        self.assertLess(change(0, 9, 6, target=guilds[0], mid=wire.DKP_RULE_SET_REQ), 0)
        active = now[0]
        self.assertEqual((submit(0, 21), submit(1, 22)), (2, 3))
        now[0] += 1
        self.assertEqual((submit(0, 23), submit(1, 24), submit(2, 25)), (7, 7, 4))
        history = rule_packet(0, wire.UNION_DKP_RULE_LOG_REQ, 0x39E5910, 1)
        self.assertEqual((history.read(OUTPUT+12, 4), history.read(OUTPUT+16, 8),
                          history.read(OUTPUT+44, 8), history.read(OUTPUT+52, 8)), (active, b.actor, 1, 7))

        a.manage_family_union_membership(union.INVITE_REQ, dict(target=guilds[2], name='计分帮派2'), '1'*64)
        c.manage_family_union_membership(union.INVITE_ANSWER, dict(target=union_id, agree=True), '2'*64)
        self.assertEqual(submit(2, 26), 4)
        now[0] += 1
        joined = now[0]
        self.assertEqual(submit(2, 27), 7)
        self.assertEqual(change(1, 8, 3, prior_score=9), 0)
        self.assertEqual(a.family_union_view()[1]['money'], 0)
        self.assertLess(change(1, 9, 4), 0)
        now[0] += 1
        self.assertEqual(submit(2, 28), 8)
        departed = now[0]
        prior_area = str(xiaoye.routes()[0][402001]['areas'][0])
        guild_key = f'{guilds[2]:016x}'
        draft = copy.deepcopy(third.state)
        draft.social['xiaoye_damage'][str(week)] = {guild_key: {prior_area: [1, 0]}}
        draft.social['xiaoye_dkp'][str(week)] = {prior_area: [departed, {guild_key: [c.actor]}]}
        third._commit(draft)
        self.assertEqual(c.dkp(actor=c.actor)[2][c.actor][1], [(departed, 10, 9)])
        c.manage_family_union_membership(union.EXIT_REQ, {}, '3'*64)
        b.manage_family_union_membership(union.EXIT_REQ, {}, '4'*64)
        now[0] += 1
        self.assertEqual((submit(0, 29), submit(1, 30), submit(2, 31)), (2, 3, 4))
        self.assertEqual(dkp.rule_score(c.family_for(c.actor), 8, at=joined), 7)
        self.assertEqual(dkp.rule_score(c.family_for(c.actor), 8, at=departed), 8)
        self.assertEqual(c.dkp(actor=c.actor)[2][c.actor][1], [(departed, 10, 9)])
        rule_packet(0, wire.UNION_DKP_RULES_REQ, 0x39E5110, 0, visible=False)
        cold = PurchaseStore(self.store.path, self.actor, self.policies)
        record = cold.state.social['family_union']['owned'][f'{union_id:016x}']
        self.assertEqual(record[dkp.UNION_RULE_PERIODS][f'{guilds[2]:016x}'], [[joined-1, departed]])

    def test_union_dkp_admin_grants_are_atomic_and_bound_to_membership(self):
        import family_union as union

        for i in range(2, 9):
            role = dict(self.roles[0], actor_id=self.actor+i, name=f'积分角色{i}')
            store = PurchaseStore(store_path(self.root, role['actor_id']), role['actor_id'], self.policies,
                                  wall_clock=self.store.wall_clock)
            self.roles.append(role)
            self.stores.append(store)
            self.services.append(NativeSocial(SimpleNamespace(store=store, nonce='social-test'), role, self.service.emit))
        save_roles(self.root/'offline_roles.json', self.roles)
        for service in self.services:
            service.mall.money = lambda: bytes(8)
            service.join_alliance(service.actor, 5)
        a, b, admin, *others, outsider = self.services
        guilds = []
        for i, owner in enumerate((a, b)):
            store = owner.mall.store
            guild = owner.create_family(owner.actor, dict(self.request, name=f'积分帮派{i}', word='甲乙'[i]),
                                        request_key='a'*64)['family']['id']
            guilds.append(guild)
            draft = copy.deepcopy(store.state)
            draft.social['owned_family'].update(level=3, money=2_000_000)
            draft.wallets['bound_silver'] = 600_000
            store._commit(draft)

        def enroll(owner, member, guild, token):
            owner.invite_to_family(member.actor, token)
            member.answer_family_invitation(owner.actor, guild, True, token)

        for i, member in enumerate((admin, *others), 20):
            enroll(b, member, guilds[1], f'{i:064x}')
        party = dict(team_id=123, leader=a.actor, members=(a.actor, b.actor),
                     member_readiness={a.actor: True, b.actor: True},
                     scopes=[(actor, union.CITY, str(actor), 0) for actor in (a.actor, b.actor)])
        a.manage_family_union_creation(union.CREATE_REQ, dict(name='积分联盟', word='分'), '3'*64, party)
        union_id = b.family_union_view(notifications=True)[2][0][0]
        b.manage_family_union_creation(union.CREATE_ANSWER, dict(session=union_id, agree=True), '4'*64, party)
        pages = {service.actor: FamilyService(service.actor, service.emit, service) for service in self.services}

        def send(service, mid, body, seq=1):
            inner = struct.pack('>IIIIQI', 28+len(body), mid, 0, seq, service.actor, mid)+body
            return pages[service.actor].handle_request(mid, inner)

        def edit(service, mid, *targets, seq=1):
            return send(service, mid, struct.pack(f'>i{len(targets)}Q', len(targets), *targets), seq)[0]

        def roster(service, expected, *, error=0):
            packet, = send(service, union.DKP_ADMINS_REQ, struct.pack('>Q', union_id))
            self.assertEqual(packet, union.build_dkp_admins(expected, error))

        edit_req, revoke_req = union.SET_DKP_ADMINS_REQ, union.DEL_DKP_ADMINS_REQ
        roster(outsider, (), error=wire.LOCAL_REJECT)
        roster(a, ())
        self.assertEqual(edit(b, edit_req, admin.actor), union.build_result(edit_req, wire.LOCAL_REJECT))
        self.assertEqual(edit(a, edit_req, admin.actor, outsider.actor), union.build_result(edit_req, wire.LOCAL_REJECT))
        with self.assertRaisesRegex(SocialError, '权限'):
            admin.adjust_dkp(0, 5, '跨帮活动', (a.actor,), '5'*64)
        appointed = tuple(member.actor for member in (admin, *others[:4]))
        paths = [store.path for store in self.stores]
        before = [path.read_bytes() for path in paths]
        with patch('native_purchase_store._replace_purchase_bytes', side_effect=OSError('admin journal unavailable')):
            self.assertEqual(edit(a, edit_req, *appointed), union.build_result(edit_req, wire.LOCAL_REJECT))
        self.assertEqual([path.read_bytes() for path in paths], before)
        self.assertEqual(edit(a, edit_req, *appointed), union.build_result(edit_req))
        roster(b, appointed)
        same = [path.read_bytes() for path in paths]
        self.assertEqual(edit(a, edit_req, *appointed), union.build_result(edit_req))
        self.assertEqual([path.read_bytes() for path in paths], same)
        self.assertEqual(edit(a, edit_req, others[-1].actor), union.build_result(edit_req, wire.LOCAL_REJECT))
        self.assertEqual(edit(admin, revoke_req, others[0].actor), union.build_result(revoke_req, wire.LOCAL_REJECT))
        self.assertIn(union.build_member_role_notice(union.DKP_ADMIN_NFY, admin.actor, self.roles[0]['name'], True),
                      pages[admin.actor]._union_sync())
        reply = send(admin, wire.DKP_ADJUST_REQ, struct.pack('>BqI', 0, 5, 4)+b'tag\0'+struct.pack('>iQ', 1, a.actor))[0]
        self.assertEqual(reply, wire.build_dkp_adjust_result(wire.DKP_ADJUST_REQ, admin.actor))
        self.assertEqual(a.dkp(actor=a.actor)[2][a.actor][0][-1][2:], (5, admin.actor, 'tag'))
        cold = PurchaseStore(self.store.path, a.actor, self.policies)
        self.assertEqual(cold.state.social['family_union']['owned'][f'{union_id:016x}']['governance']['dkp_admins'].keys(),
                         {f'{actor:016x}' for actor in appointed})
        self.assertEqual(edit(a, revoke_req, admin.actor), union.build_result(revoke_req))
        self.assertIn(union.build_member_role_notice(union.DKP_ADMIN_NFY, admin.actor, self.roles[0]['name'], False),
                      pages[admin.actor]._union_sync())
        with self.assertRaisesRegex(SocialError, '权限'):
            admin.adjust_dkp(0, 5, '撤销后', (a.actor,), '6'*64)

        self.assertEqual(edit(a, edit_req, admin.actor), union.build_result(edit_req))
        admin.leave_family(admin.actor, request_key='7'*64)
        roster(b, appointed[1:])
        enroll(b, admin, guilds[1], '8'*64)
        roster(admin, appointed[1:])
        with self.assertRaisesRegex(SocialError, '权限'):
            admin.adjust_dkp(0, 5, '重新加入后', (a.actor,), '9'*64)
        self.assertEqual(edit(a, edit_req, others[-1].actor), union.build_result(edit_req))
        roster(a, (*appointed[1:], others[-1].actor))

    def test_family_union_governance_follows_current_guild_and_elite_memberships(self):
        from actor_activity_state import DAY
        import family_union as union

        now = [1800000000]
        for i in (2, 3):
            role = dict(self.roles[0], actor_id=self.actor+i, name=f'任命角色{i}')
            self.roles.append(role)
            store = PurchaseStore(store_path(self.root, role['actor_id']), role['actor_id'], self.policies)
            self.stores.append(store)
            self.services.append(NativeSocial(SimpleNamespace(store=store), role, self.service.emit))
        save_roles(self.root/'offline_roles.json', self.roles)
        for service in self.services:
            service.mall.store.wall_clock = lambda: now[0]
            service.join_alliance(service.actor, 5)
        a, b, c, d = self.services
        guilds = []
        for i, owner in enumerate((a, b)):
            store = owner.mall.store
            guilds.append(owner.create_family(owner.actor, dict(self.request, name=f'职务帮派{i}', word=chr(0x4e00+i)),
                                               request_key='a'*64)['family']['id'])
            draft = copy.deepcopy(store.state)
            draft.social['owned_family'].update(level=3, money=2_000_000)
            draft.wallets['bound_silver'] = 600_000
            store._commit(draft)
        for head, member, guild in ((b, c, guilds[1]), (a, d, guilds[0])):
            head.invite_to_family(member.actor, '1'*64)
            member.answer_family_invitation(head.actor, guild, True, '2'*64)
        party = dict(team_id=123, leader=a.actor, members=(a.actor, b.actor),
                     member_readiness={a.actor: True, b.actor: True},
                     scopes=[(actor, union.CITY, str(actor), 0) for actor in (a.actor, b.actor)])
        a.manage_family_union_creation(union.CREATE_REQ, dict(name='江湖任贤', word='贤'), '3'*64, party)
        union_id = b.family_union_view(notifications=True)[2][0][0]
        b.manage_family_union_creation(union.CREATE_ANSWER, dict(session=union_id, agree=True), '4'*64, party)
        self.assertEqual(b.family_union_view()[1]['duties'], {a.actor: union.LEADER, b.actor: union.VICE})
        now[0] += 7*DAY
        b.edit_family_elites([c.actor], grant=True, request_key='5'*64)
        seq = iter(range(0x20, 0xf0))

        def perform(service, mid, *, online=(), **fields):
            service.manage_family_union_governance(mid, fields, f'{next(seq):064x}', online=online)

        with self.assertRaisesRegex(SocialError, '低的'):
            perform(a, union.DUTY_REQ, duty=union.SPECIAL, actors=[b.actor])
        with self.assertRaisesRegex(SocialError, '现任帮派精英'):
            perform(b, union.DUTY_REQ, duty=union.ELDER, actors=[d.actor])
        perform(b, union.DUTY_REQ, duty=union.ELDER, actors=[c.actor])
        perform(b, union.DUTY_REQ, duty=union.SPECIAL, actors=[d.actor])
        with self.assertRaisesRegex(SocialError, '现任帮派精英'):
            perform(c, union.GRANT_ELITES_REQ, actors=[d.actor])
        perform(b, union.GRANT_ELITES_REQ, actors=[c.actor])
        self.assertEqual(c.family_union_view(notifications=True)[5],
                         ([union.ELITE_NFY, True, self.roles[1]['name']],))
        view = c.family_union_view()[1]
        self.assertEqual(view['duties'], {a.actor: union.LEADER, b.actor: union.VICE,
                                           c.actor: union.ELDER, d.actor: union.SPECIAL})
        self.assertEqual(view['elites'], (c.actor,))
        response = a.family_union_roster(union.ELITE_CANDIDATES_REQ, {'target': union_id})
        self.assertEqual(response, union.build_roster(union.ELITE_CANDIDATES_REQ, union_id,
                                                      [(c.actor, self.roles[2]['name'], guilds[1], True)]))
        changed_mask = union.duty_rules()[union.VICE][1] & ~((1 << union.AUTH_BITS['bInvite']) |
                                                            (1 << union.AUTH_BITS['bDuty']))
        perform(a, union.AUTH_REQ, duty=union.VICE, mask=changed_mask)
        self.assertEqual(b.family_union_view()[1]['authorities'][union.VICE], changed_mask)
        with self.assertRaisesRegex(SocialError, '权限'):
            b.manage_family_union_membership(union.INVITE_REQ, dict(target=0, name='其他帮派'), '6'*64)
        with self.assertRaisesRegex(SocialError, '权限'):
            perform(b, union.DUTY_REQ, duty=union.NO_DUTY, actors=[d.actor])

        with self.assertRaisesRegex(SocialError, '副龙首'):
            perform(a, union.TRANSFER_REQ, target=c.actor, online={c.actor})
        with self.assertRaisesRegex(SocialError, '不在线'):
            perform(a, union.TRANSFER_REQ, target=b.actor)
        a.manage_family_union_governance(union.TRANSFER_REQ, dict(target=b.actor), '7'*64, online={b.actor})
        a.manage_family_union_governance(union.TRANSFER_REQ, dict(target=b.actor), '7'*64, online={b.actor})
        self.assertEqual(a.family_union_view()[1]['duties'][a.actor], union.VICE)
        self.assertEqual(b.family_union_view()[1]['leader'], b.actor)
        self.assertEqual(b.family_union_view()[1]['id'], union_id)
        b.edit_family_elites([c.actor], grant=False, request_key='8'*64)
        self.assertFalse(c.family_union_view()[1]['elites'])
        self.assertNotIn(c.actor, c.family_union_view()[1]['duties'])
        b.edit_family_elites([c.actor], grant=True, request_key='9'*64)
        self.assertNotIn(c.actor, c.family_union_view()[1]['duties'])
        self.assertFalse(c.family_union_view()[1]['elites'])
        perform(b, union.DUTY_REQ, duty=union.ELDER, actors=[c.actor])
        b.transfer_family_leadership(c.actor, 'c'*64)
        current = c.family_union_view()[1]
        self.assertEqual(current['leader'], c.actor)
        self.assertEqual(current['duties'][c.actor], union.LEADER)
        self.assertNotIn(b.actor, current['duties'])
        self.assertEqual(current['members'][0]['id'], guilds[1])
        cold = PurchaseStore(self.stores[2].path, c.actor, self.policies, wall_clock=lambda: now[0])
        restored = NativeSocial(SimpleNamespace(store=cold), self.roles[2], self.service.emit).family_union_view()[1]
        self.assertEqual((restored['id'], restored['leader'], restored['authorities']),
                         (current['id'], c.actor, current['authorities']))

    def test_free_war_debit_bilateral_now_finish_and_cold_expiry(self):
        import family_free_war as war
        from actor_activity_state import DAY
        from weekly_calendar_state import week_start

        now = [1800000000]
        guilds = []
        for i, (service, store) in enumerate(zip(self.services, self.stores)):
            store.wall_clock = lambda: now[0]
            service.join_alliance(service.actor, 5+i)
            guild = service.create_family(service.actor, dict(name=f'演武帮派{i}', word='', logo=1, npc=0),
                                          request_key='a'*64)['family']['id']
            guilds.append(guild)
            draft = copy.deepcopy(store.state)
            draft.social['owned_family'].update(level=5, money=10_000_000)
            store._commit(draft)

        sessions = [FamilyService(service.actor, service.emit, service, clock=lambda: now[0])
                    for service in self.services]
        for session in sessions:
            session.initial()

        def send(index, mid, body, seq=1):
            session = sessions[index]
            request = struct.pack('>IIIIQI', 28+len(body), mid, 0, seq, session.actor, mid)+body
            return session.handle_request(mid, request)

        declare = struct.pack('>QB3i', guilds[1], 1, 10011, 0, 0)
        denied = war.build_result(war.DECLARE_REQ, wire.LOCAL_REJECT)
        self.assertEqual(send(0, war.DECLARE_REQ, declare)[0], denied)
        now[0] += DAY
        for service in self.services:
            self.assertEqual(service.maintain_family()['power'], 200)
        money = [service.family_for(service.actor)['money'] for service in self.services]
        invalid = struct.pack('>QB3i', guilds[1], 1, 240170, 0, 0)
        self.assertEqual(send(0, war.DECLARE_REQ, invalid)[0], denied)
        saved = [store.path.read_bytes() for store in self.stores]
        with patch('native_inventory_store.atomic_replace', side_effect=OSError('declaration save blocked')):
            self.assertEqual(send(0, war.DECLARE_REQ, declare)[0], denied)
        self.assertEqual([store.path.read_bytes() for store in self.stores], saved)
        result = send(0, war.DECLARE_REQ, declare)
        self.assertEqual(result[0], war.build_result(war.DECLARE_REQ))
        self.assertTrue(any(int.from_bytes(packet[4:8], 'big') == war.INFO_NFY for packet in result))
        saved = [store.path.read_bytes() for store in self.stores]
        self.assertEqual(send(0, war.DECLARE_REQ, declare)[0], result[0])
        self.assertEqual([store.path.read_bytes() for store in self.stores], saved)
        self.assertEqual(send(1, war.DECLARE_REQ, struct.pack('>QB3i', guilds[0], 0, 0, 0, 0))[0], denied)

        attacker, defender = self.services
        outbound, incoming, _, count = attacker.family_free_war_view()
        self.assertEqual((len(outbound), len(incoming), count), (1, 0, 1))
        self.assertEqual(outbound[0][2]['maps'], [10011])
        self.assertEqual(outbound[0][2]['ends'], now[0]+war.DURATION)
        self.assertEqual(defender.family_free_war_view()[1][0][0], outbound[0][0])
        updated = sessions[1].poll_replies()
        self.assertTrue(any(int.from_bytes(packet[4:8], 'big') == war.INFO_NFY for packet in updated))
        self.assertEqual(attacker.family_for(attacker.actor)['money'], money[0]-2_000_000)
        self.assertEqual(attacker.family_for(attacker.actor)['power'], 150)
        self.assertEqual(defender.family_for(defender.actor)['money'], money[1])
        self.assertEqual(defender.family_for(defender.actor)['power'], 200)

        end = struct.pack('>Q', guilds[0])
        now[0] += 1799
        self.assertEqual(send(1, war.FINISH_REQ, end)[0], war.build_result(war.FINISH_REQ, wire.LOCAL_REJECT))
        now[0] += 1
        self.assertEqual(send(0, war.FINISH_REQ, struct.pack('>Q', guilds[1]))[0],
                         war.build_result(war.FINISH_REQ, wire.LOCAL_REJECT))
        saved = [store.path.read_bytes() for store in self.stores]
        with patch('native_inventory_store.atomic_replace', side_effect=OSError('stop journal unavailable')):
            self.assertEqual(send(1, war.FINISH_REQ, end)[0], war.build_result(war.FINISH_REQ, wire.LOCAL_REJECT))
        self.assertEqual([store.path.read_bytes() for store in self.stores], saved)
        self.assertEqual(send(1, war.FINISH_REQ, end)[0], war.build_result(war.FINISH_REQ))
        self.assertEqual(defender.family_for(defender.actor)['money'], money[1]-750_000)
        self.assertEqual(defender.family_for(defender.actor)['power'], 100)
        self.assertEqual(attacker.family_for(attacker.actor)['money'], money[0]-2_000_000)
        self.assertEqual(attacker.family_free_war_view()[0][0][2]['ends'], now[0]+300)
        cold = PurchaseStore(self.store.path, self.actor, self.policies, wall_clock=self.store.wall_clock)
        cold_social = NativeSocial(SimpleNamespace(store=cold), self.roles[0], self.service.emit)
        self.assertEqual(cold_social.family_free_war_view(), attacker.family_free_war_view())
        now[0] += 300
        self.assertEqual(cold_social.family_free_war_view()[:2], ([], []))
        self.assertEqual(defender.family_free_war_view()[:2], ([], []))
        now[0] += DAY
        self.assertEqual(cold_social.family_free_war_view()[2:], (week_start(now[0]), 1))
        self.assertEqual(cold_social.family_for(self.actor)['power'], 350)
        now[0] = week_start(now[0]) + 7*DAY
        self.assertEqual(cold_social.family_free_war_view()[2:], (0, 0))
        self.assertEqual(cold_social.family_for(self.actor)['power'], 550)

    def test_alliance_war_fees_frozen_sides_and_atomic_paid_answer(self):
        from actor_activity_state import DAY
        import family_free_war as war
        import family_free_war_report as report
        import family_union as union
        import family_union_war as union_war

        now = [1800000000]
        for index in range(2, 6):
            role = dict(self.roles[0], actor_id=self.actor+index, name=f'协战角色{index}')
            self.roles.append(role)
            store = PurchaseStore(store_path(self.root, role['actor_id']), role['actor_id'], self.policies,
                                  initial_items=[NormalItem(2002063, 1100+index, 1, 0, flags=1)],
                                  initial_wallets={'bound_silver': 150000})
            self.stores.append(store)
            self.services.append(NativeSocial(SimpleNamespace(store=store), role, self.service.emit))
        save_roles(self.root/'offline_roles.json', self.roles)
        guilds = []
        for index, (service, store) in enumerate(zip(self.services, self.stores, strict=True)):
            store.wall_clock = lambda: now[0]
            service.join_alliance(service.actor, 5+index%2)
            guild = service.create_family(service.actor, dict(self.request, name=f'联盟协战{index}', word=chr(0x4e00+index)),
                                          request_key='a'*64)['family']
            guilds.append(guild['id'])
            draft = copy.deepcopy(store.state)
            draft.social['owned_family'].update(level=5, money=15_000_000)
            draft.wallets['bound_silver'] = 600_000
            store._commit(draft)
        attacker, defender, attacking_ally, defending_ally, paid, abstaining = self.services

        for principal, auto_ally, optional, name in ((attacker, attacking_ally, paid, '发起联盟'),
                                                      (defender, defending_ally, abstaining, '防守联盟')):
            roster = [principal.actor, auto_ally.actor, optional.actor]
            room = dict(team_id=principal.actor, leader=principal.actor, members=roster,
                        member_readiness=dict.fromkeys(roster, True),
                        scopes=[(actor, union.CITY, f'city-{actor}', 0) for actor in roster])
            principal.manage_family_union_creation(union.CREATE_REQ, dict(name=name, word=name[0]), '1'*64, room)
            session = auto_ally.family_union_view(notifications=True)[2][0][0]
            for service in (auto_ally, optional):
                service.manage_family_union_creation(union.CREATE_ANSWER, dict(session=session, agree=True), '2'*64, room)
            optional.manage_family_union_war(union_war.AUTO_REQ, dict(enabled=False), '3'*64)

        old = self.stores[4]
        saved = json.loads(old.path.read_bytes())
        self.assertGreaterEqual(saved['version'], 173)
        self.assertFalse(saved['social']['family_free_war']['auto'])
        from social_state import load
        with self.assertRaisesRegex(ValueError, '173'):
            load(saved['social'], version=172)
        paid.mall.store = self.stores[4] = PurchaseStore(old.path, paid.actor, self.policies, wall_clock=old.wall_clock)
        self.assertFalse(paid.family_for(paid.actor)['auto_war'])
        now[0] += DAY
        with self.assertRaisesRegex(ValueError, '本帮派联盟'):
            attacker.manage_family_free_war(guilds[2], [10011], '4'*64, finish=False)
        attack_start = attacker.family_for(attacker.actor)['money']
        paid_start = paid.family_for(paid.actor)['money']
        attacker.manage_family_free_war(guilds[1], [10011], '4'*64, finish=False)
        active, _, _, count = attacker.family_free_war_view()
        battle, _, row = active[0]
        power, money = war.declaration_cost(5, 0, (10011,), False)
        self.assertEqual(attacker.family_for(attacker.actor)['money'], attack_start-3*money)
        self.assertEqual(attacker.family_for(attacker.actor)['power'], 200-3*power)
        self.assertEqual(count, 1)
        self.assertEqual(war.camps(guilds[0], row), ({guilds[0], guilds[2]}, {guilds[1], guilds[3]}))
        self.assertFalse(abstaining.family_free_war_view(include_union=True)[2])
        self.assertFalse(attacking_ally.friendship_view(include_aid=True)[3])
        self.assertEqual(attacking_ally.family_free_war_view()[3], 0)
        self.assertEqual(defending_ally.family_free_war_view()[3], 0)
        self.assertEqual([offer[0] for offer in paid.family_free_war_view(include_union=True)[2]], [battle])
        self.assertIsNone(union_war.active_offer(row, paid.family_for(paid.actor), now[0]+union_war.INQUIRY_SECONDS))

        def combat(source, target, map_id=10011):
            return native_social.free_war_combat_sides(self.root, source.actor, target.actor, map_id, lambda: now[0])

        self.assertEqual([side.war for side in combat(attacking_ally, defending_ally)], [battle, battle])
        self.assertIsNone(combat(attacking_ally, attacker))
        self.assertIsNone(combat(attacker, abstaining))
        self.assertIsNone(combat(paid, defending_ally))
        abstaining.manage_family_union_war(union_war.AUTO_REQ, dict(enabled=True), '5'*64)
        self.assertIsNone(combat(attacker, abstaining))
        answer = dict(war_id=battle, target=guilds[1], enter=True)
        with self.assertRaisesRegex(ValueError, '失效'):
            paid.manage_family_union_war(union_war.ANSWER_REQ, dict(answer, target=guilds[3]), '6'*64)
        before = [store.path.read_bytes() for store in self.stores]
        with patch('native_inventory_store.atomic_replace', side_effect=OSError('union battle journal unavailable')):
            with self.assertRaisesRegex(OSError, 'union battle journal unavailable'):
                paid.manage_family_union_war(union_war.ANSWER_REQ, answer, '6'*64)
        self.assertEqual([store.path.read_bytes() for store in self.stores], before)
        paid.manage_family_union_war(union_war.ANSWER_REQ, answer, '6'*64)
        committed = [store.path.read_bytes() for store in self.stores]
        paid.manage_family_union_war(union_war.ANSWER_REQ, answer, '6'*64)
        self.assertEqual([store.path.read_bytes() for store in self.stores], committed)
        power, money = war.paid_aid_cost(5, 0)
        self.assertEqual(paid.family_for(paid.actor)['money'], paid_start-money)
        self.assertEqual(paid.family_for(paid.actor)['power'], 200-power)
        self.assertEqual(paid.family_free_war_view()[3], 1)
        self.assertEqual([side.guild for side in combat(paid, defending_ally)], [guilds[4], guilds[3]])
        self.assertIsNone(combat(paid, defender, 10013))
        self.assertFalse(paid.family_free_war_view(include_union=True)[2])

        saved = native_social._read(self.root, attacker.actor)['free_war_reports'][f'{battle:016x}']
        self.assertEqual(report.participants(saved), set(guilds[:5]))
        now[0] += war.DURATION
        self.assertIsNone(combat(paid, defending_ally))
        later = paid.family_free_war_report(report.HISTORY_DETAIL_REQ, dict(war=battle))
        self.assertEqual(later[12:16], bytes(4))
        now[0] += DAY
        attacker.manage_family_free_war(guilds[1], [10011], '7'*64, finish=False)
        (next_battle, _, _, _), = paid.family_free_war_view(include_union=True)[2]
        funds = paid.family_for(paid.actor)['money']
        decline = dict(war_id=next_battle, target=guilds[1], enter=False)
        paid.manage_family_union_war(union_war.ANSWER_REQ, decline, '8'*64)
        self.assertFalse(paid.family_free_war_view(include_union=True)[2])
        with self.assertRaisesRegex(ValueError, '失效'):
            paid.manage_family_union_war(union_war.ANSWER_REQ, dict(decline, enter=True), '9'*64)
        self.assertIsNone(combat(paid, defender))
        self.assertEqual(paid.family_for(paid.actor)['money'], funds)
        self.assertIsNotNone(combat(attacker, abstaining))

    def test_free_war_aid_quotes_and_commits_exact_camps_and_weekly_cost(self):
        from actor_activity_state import DAY
        import family_free_war as war
        import family_free_war_aid as aid
        import family_friendship as friendship
        from weekly_calendar_state import week_start

        now = [week_start(1800000000)]
        for index in (2, 3):
            role = dict(self.roles[0], actor_id=self.actor+index, name=f'援军角色{index}')
            self.roles.append(role)
            store = PurchaseStore(store_path(self.root, role['actor_id']), role['actor_id'], self.policies,
                                  initial_items=[NormalItem(2002063, 1100+index, 1, 0, flags=1)],
                                  initial_wallets={'bound_silver': 150000})
            self.stores.append(store)
            self.services.append(NativeSocial(SimpleNamespace(store=store), role, self.service.emit))
        save_roles(self.root/'offline_roles.json', self.roles)
        guilds = []
        for index, (service, store) in enumerate(zip(self.services, self.stores, strict=True)):
            store.wall_clock = lambda: now[0]
            service.join_alliance(service.actor, 5+index%2)
            guild = service.create_family(service.actor, dict(self.request, name=f'援助演武{index}', word=chr(0x4e00+index)),
                                          request_key='a'*64)['family']
            guilds.append(guild['id'])
            draft = copy.deepcopy(store.state)
            draft.social['owned_family'].update(level=5, money=10_000_000)
            store._commit(draft)
        attacker, defender, paid, free = self.services
        for requester, helper, principal, index in ((attacker, paid, 0, 2), (defender, free, 1, 3)):
            requester.manage_friendship(friendship.ADD_REQ, dict(name=f'援助演武{index}'), '1'*64)
            helper.manage_friendship(friendship.ANSWER_REQ, dict(target=guilds[principal], agree=True), '2'*64)

        old_store = self.stores[2]
        version_166 = json.loads(old_store.path.read_bytes())
        self.assertNotIn('free_war_aid', version_166['social'])
        version_166['version'] = 166
        old_store.path.write_text(json.dumps(version_166), encoding='utf-8')
        legacy_bytes = old_store.path.read_bytes()
        cold = PurchaseStore(old_store.path, paid.actor, self.policies, wall_clock=old_store.wall_clock)
        self.assertEqual(cold.state.social['free_war_aid'], aid.initial())
        self.assertEqual(old_store.path.read_bytes(), legacy_bytes)
        old_store = self.stores[2] = paid.mall.store = cold

        with self.assertRaisesRegex(ValueError, '当前没有'):
            attacker.manage_free_war_aid(aid.REQUEST, dict(target=guilds[2]), '3'*64)
        now[0] += DAY
        attacker.manage_family_free_war(guilds[1], [10011], '4'*64, finish=False)
        war_id = attacker.family_free_war_view()[0][0][0]
        request_paid, request_free = dict(target=guilds[2]), dict(target=guilds[3])
        accept_paid, accept_free = dict(target=guilds[0], agree=True), dict(target=guilds[1], agree=True)
        attacker.manage_free_war_aid(aid.REQUEST, request_paid, '5'*64)
        defender.manage_free_war_aid(aid.REQUEST, request_free, '5'*64)
        self.assertEqual(paid.friendship_view(notifications=True, include_aid=True)[-1],
                         [('5'*64, guilds[0], '援助演武0', True)])
        self.assertEqual(free.friendship_view(notifications=True, include_aid=True)[-1],
                         [('5'*64, guilds[1], '援助演武1', False)])

        def combat(source, target, map_id=10011):
            return native_social.free_war_combat_sides(self.root, source.actor, target.actor, map_id, lambda: now[0])

        self.assertIsNone(combat(paid, defender))
        paid.manage_free_war_aid(aid.ANSWER, dict(accept_paid, agree=False), '6'*64)
        free.manage_free_war_aid(aid.ANSWER, accept_free, '6'*64)
        self.assertEqual(free.family_free_war_view()[3], 0)
        self.assertEqual(free.family_for(free.actor)['power'], 200)
        self.assertEqual(free.family_for(free.actor)['money'], 10_000_000)
        self.assertEqual([side.war for side in combat(free, attacker)], [war_id, war_id])
        self.assertIsNone(combat(free, defender))
        attacker.manage_free_war_aid(aid.REQUEST, request_paid, '7'*64)
        now[0] += friendship.INQUIRY_SECONDS
        with self.assertRaisesRegex(SocialError, '失效'):
            paid.manage_free_war_aid(aid.ANSWER, accept_paid, '8'*64)
        attacker.manage_free_war_aid(aid.REQUEST, request_paid, 'b'*64)
        draft = copy.deepcopy(old_store.state)
        draft.social['owned_family']['money'] = 0
        old_store._commit(draft)
        with self.assertRaisesRegex(SocialError, '2000000'):
            paid.manage_free_war_aid(aid.ANSWER, accept_paid, '8'*64)
        self.assertIsNone(combat(paid, defender))
        draft = copy.deepcopy(old_store.state)
        draft.social['owned_family']['money'] = 10_000_000
        old_store._commit(draft)
        before = [store.path.read_bytes() for store in self.stores]
        with patch('native_inventory_store.atomic_replace', side_effect=OSError('aid journal unavailable')):
            with self.assertRaisesRegex(OSError, 'aid journal unavailable'):
                paid.manage_free_war_aid(aid.ANSWER, accept_paid, '8'*64)
        self.assertEqual([store.path.read_bytes() for store in self.stores], before)
        paid.manage_free_war_aid(aid.ANSWER, accept_paid, '8'*64)
        committed = [store.path.read_bytes() for store in self.stores]
        paid.manage_free_war_aid(aid.ANSWER, accept_paid, '8'*64)
        self.assertEqual([store.path.read_bytes() for store in self.stores], committed)
        self.assertEqual(paid.family_for(paid.actor)['money'], 8_000_000)
        self.assertEqual(paid.family_for(paid.actor)['power'], 150)
        self.assertEqual(paid.family_free_war_view()[3], 1)
        self.assertEqual(tuple(side.guild for side in combat(paid, free)), (guilds[2], guilds[3]))
        self.assertIsNone(combat(paid, attacker))
        self.assertIsNone(combat(paid, defender, 10013))

        active = paid.family_free_war_view(include_aiding=True)[4]
        self.assertEqual([(key, family['id'], row['being_aided']) for key, family, row in active],
                         [(war_id, guilds[1], (guilds[3],))])
        self.assertEqual(paid.friendship_view(include_aid=True)[3][0][0]['id'], guilds[0])
        self.assertEqual(defender.friendship_view(include_aid=True)[4][0]['id'], guilds[3])
        cold = PurchaseStore(old_store.path, paid.actor, self.policies, wall_clock=old_store.wall_clock)
        self.assertEqual(cold.state.social['free_war_aid']['paid'], {'b'*64: now[0]})

        now[0] += war.DURATION
        self.assertIsNone(combat(free, attacker))
        self.assertFalse(paid.family_free_war_view(include_aiding=True)[4])
        self.assertFalse(defender.friendship_view(include_aid=True)[4])
        now[0] = week_start(now[0]) + 7*DAY
        self.assertEqual(paid.family_free_war_view()[3], 0)

    def test_friendship_follows_guild_leadership_and_recovers_an_interrupted_acceptance(self):
        import family_friendship as friends
        import native_inventory_store

        leader, other = self.services
        now = [1800000000]
        names = ['发起友帮', '接收友帮']
        guilds = []
        for index, (service, store) in enumerate(zip(self.services, self.stores, strict=True)):
            store.wall_clock = lambda: now[0]
            service.join_alliance(service.actor, 5+index)
            guild = service.create_family(service.actor, dict(self.request, name=names[index], word=chr(0x4e00+index)),
                                          request_key='a'*64)['family']
            guilds.append(guild['id'])
            draft = copy.deepcopy(store.state)
            draft.social['owned_family'].update(level=5, money=10_000_000)
            store._commit(draft)
        successor_role = dict(self.roles[0], actor_id=self.actor+2, name='接任友帮')
        save_roles(self.root/'offline_roles.json', [*self.roles, successor_role])
        successor_actor = successor_role['actor_id']
        successor_store = PurchaseStore(store_path(self.root, successor_actor), successor_actor, self.policies,
                                        wall_clock=lambda: now[0])
        successor = NativeSocial(SimpleNamespace(store=successor_store, nonce='friend-successor'), successor_role, leader.emit)
        successor.join_alliance(successor_actor, 5)
        successor.join_family(successor_actor, guilds[0], '')
        leader.join_list(self.actor, applicant_ids=[successor_actor], agree=True, request_key='b'*64)
        successor.receive_reviews()
        leader.set_family_duty((successor_actor,), 2, 'c'*64)
        request = dict(name=names[1])
        with self.assertRaisesRegex(SocialError, '权限'):
            successor.manage_friendship(friends.ADD_REQ, request, '1'*64)
        leader.set_family_duty((successor_actor,), 12, 'd'*64)
        successor.manage_friendship(friends.ADD_REQ, request, '1'*64)
        self.assertEqual(other.friendship_view(notifications=True)[1], [('1'*64, guilds[0], names[0])])
        other.manage_friendship(friends.ANSWER_REQ, dict(target=guilds[0], agree=False), '2'*64)
        self.assertEqual(successor.friendship_view(notifications=True)[2], (False,))
        self.assertFalse(successor.friendship_view(notifications=True)[2])
        self.assertFalse(other.friendship_view()[0])
        successor.manage_friendship(friends.ADD_REQ, request, '1'*64)
        self.assertFalse(other.friendship_view(notifications=True)[1])

        leader.manage_friendship(friends.ADD_REQ, request, '3'*64)
        now[0] += friends.INQUIRY_SECONDS
        with self.assertRaisesRegex(SocialError, '失效'):
            other.manage_friendship(friends.ANSWER_REQ, dict(target=guilds[0], agree=True), '4'*64)
        leader.manage_friendship(friends.ADD_REQ, request, '5'*64)
        leader.transfer_family_leadership(successor_actor, '6'*64)
        self.assertEqual(other.friendship_view(notifications=True)[1], [('5'*64, guilds[0], names[0])])
        with self.assertRaisesRegex(SocialError, '待答'):
            other.manage_friendship(friends.ADD_REQ, dict(name=names[0]), '7'*64)
        accept = dict(target=guilds[0], agree=True)
        paths = [self.store.path, self.stores[1].path, successor_store.path]
        before = [path.read_bytes() for path in paths]
        with patch('native_inventory_store.atomic_replace', side_effect=OSError('journal unavailable')):
            with self.assertRaises(OSError):
                other.manage_friendship(friends.ANSWER_REQ, accept, '8'*64)
        self.assertEqual([path.read_bytes() for path in paths], before)
        self.assertFalse(other.friendship_view()[0])

        replace = native_inventory_store.atomic_replace
        journal = self.root/'offline_family_leadership.pending.json'
        def interrupt(source, destination):
            if destination == successor_store.path:
                raise OSError('friendship owner unavailable')
            replace(source, destination)
        with patch('native_inventory_store.atomic_replace', side_effect=interrupt):
            with self.assertRaises(OSError):
                other.manage_friendship(friends.ANSWER_REQ, accept, '8'*64)
            self.assertTrue(journal.exists())
        self.assertEqual([row['id'] for row in other.friendship_view()[0]], [guilds[0]])
        self.assertFalse(journal.exists())
        other.manage_friendship(friends.ANSWER_REQ, accept, '8'*64)
        cold_store = PurchaseStore(successor_store.path, successor_actor, self.policies, wall_clock=lambda: now[0])
        cold = NativeSocial(SimpleNamespace(store=cold_store, nonce='friend-cold'), successor_role, leader.emit)
        self.assertEqual([row['id'] for row in cold.friendship_view()[0]], [guilds[1]])
        self.assertEqual(leader.friendship_view(notifications=True)[2], (True,))
        now[0] += 86400
        with self.assertRaisesRegex(SocialError, '友好帮派'):
            other.manage_family_free_war(guilds[0], [], '9'*64, finish=False)
        other.manage_friendship(friends.REMOVE_REQ, dict(target=guilds[0]), 'e'*64)
        self.assertFalse(cold.friendship_view()[0])
        self.assertFalse(other.friendship_view()[0])
        other.manage_friendship(friends.REMOVE_REQ, dict(target=guilds[0]), 'e'*64)
        other.manage_family_free_war(guilds[0], [10001], 'f'*64, finish=False)
        with self.assertRaisesRegex(SocialError, '正在自由宣战'):
            cold.manage_friendship(friends.ADD_REQ, request, '0'*64)

    def test_friendship_counts_incoming_and_outgoing_links_and_frees_a_disbanded_slot(self):
        import family_friendship as friends

        for index in range(2, 5):
            role = dict(self.roles[0], actor_id=self.actor+index, name=f'建帮角色{index}')
            self.roles.append(role)
            store = PurchaseStore(store_path(self.root, role['actor_id']), role['actor_id'], self.policies,
                                  initial_items=[NormalItem(2002063, 1100+index, 1, 0, flags=1)],
                                  initial_wallets={'bound_silver': 150000}, wall_clock=self.store.wall_clock)
            self.services.append(NativeSocial(SimpleNamespace(store=store), role, self.service.emit))
        save_roles(self.root/'offline_roles.json', self.roles)
        guilds = []
        names = [f'友好名额{i}' for i in range(5)]
        for index, service in enumerate(self.services):
            service.join_alliance(service.actor, 5)
            guild = service.create_family(service.actor, dict(self.request, name=names[index], word=chr(0x4e00+index)),
                                          request_key='a'*64)['family']
            guilds.append(guild['id'])
        a, b, c, d, e = self.services
        for index, requester, responder in ((1, b, a), (2, a, c), (3, d, a)):
            target = self.services.index(responder)
            requester.manage_friendship(friends.ADD_REQ, dict(name=names[target]), f'{index:064x}')
            responder.manage_friendship(friends.ANSWER_REQ, dict(target=guilds[self.services.index(requester)], agree=True),
                                        f'{index+10:064x}')
        self.assertCountEqual([row['id'] for row in a.friendship_view()[0]], guilds[1:4])
        with self.assertRaisesRegex(SocialError, '名额'):
            e.manage_friendship(friends.ADD_REQ, dict(name=names[0]), 'c'*64)
        with self.assertRaisesRegex(SocialError, '名额'):
            a.manage_friendship(friends.ADD_REQ, dict(name=names[4]), 'c'*64)
        c.leave_family(c.actor, request_key='d'*64)
        self.assertCountEqual([row['id'] for row in a.friendship_view()[0]], (guilds[1], guilds[3]))
        a.manage_friendship(friends.ADD_REQ, dict(name=names[4]), 'c'*64)
        e.manage_friendship(friends.ANSWER_REQ, dict(target=guilds[0], agree=True), 'e'*64)
        self.assertCountEqual([row['id'] for row in a.friendship_view()[0]], (guilds[1], guilds[3], guilds[4]))
        self.assertEqual(a.mall.store.state.social['family_friendship']['links'], [guilds[4]])

    def test_family_invitation_rejection_expiry_and_atomic_acceptance(self):
        from actor_detail_protocol import build_social_state
        import native_inventory_store

        leader, candidate = self.services
        now = [1800000000]
        for store in self.stores:
            store.wall_clock = lambda: now[0]
        leader.join_alliance(self.actor, 5)
        guild = leader.create_family(self.actor, self.request, request_key='a'*64)['family']['id']
        sender, recipient = [FamilyService(service.actor, service.emit, service) for service in self.services]
        sender.initial()

        def message(session, mid, body, sequence):
            raw = struct.pack('>IIIIQI', 28+len(body), mid, 0, sequence, session.actor, mid)+body
            return session.handle_request(mid, raw)

        def invite_by_id(sequence):
            return message(sender, wire.INVITE_REQ, struct.pack('>iQ', 1, candidate.actor), sequence)

        def answer(agree, sequence, *, inviter=self.actor, family=guild):
            return message(recipient, wire.ANSWER_INVITE_REQ, struct.pack('>BQQ', agree, inviter, family), sequence)

        def tick(session):
            session.next_review_poll = 0
            return session.poll_replies()

        send_ok = wire.build_invite_reply(wire.INVITE_REQ)
        send_denied = wire.build_invite_reply(wire.INVITE_REQ, wire.LOCAL_REJECT)
        answer_ok = wire.build_invite_reply(wire.ANSWER_INVITE_REQ)
        answer_denied = wire.build_invite_reply(wire.ANSWER_INVITE_REQ, wire.LOCAL_REJECT)
        self.assertEqual(invite_by_id(1)[0], send_denied)
        candidate.join_alliance(candidate.actor, 5)
        self.assertEqual(message(sender, wire.INVITE_REQ, struct.pack('>iQ', 1, self.actor), 1)[0], send_denied)
        self.assertEqual(message(sender, wire.INVITE_REQ, struct.pack('>i', 2)+wire.cs(b'missing'), 1)[0], send_denied)
        target = self.roles[1]['name']
        body = struct.pack('>i', 2)+wire.cs(target.encode())
        before_send = self.store.path.read_bytes()
        with patch('native_inventory_store.atomic_replace', side_effect=OSError('sender disk unavailable')):
            self.assertEqual(message(sender, wire.INVITE_REQ, body, 1)[0], send_denied)
        self.assertEqual(self.store.path.read_bytes(), before_send)
        self.assertEqual(message(sender, wire.INVITE_REQ, body, 1), [send_ok])

        popup = wire.build_invite_notice(self.actor, self.roles[0]['name'], guild, self.request['name'])
        self.assertIn(popup, recipient.initial())
        self.assertNotIn(popup, tick(recipient))
        candidate.join_family(candidate.actor, guild, '原申请')
        self.assertEqual(answer(False, 100), [answer_ok])
        self.assertEqual(candidate.membership(candidate.actor)['family_id'], 0)
        self.assertEqual(len(candidate.mall.store.state.social['applications']), 1)
        refused = wire.build_invite_result(candidate.actor, target, False)
        self.assertIn(refused, tick(sender))
        self.assertEqual(answer(False, 100), [answer_ok])
        self.assertNotIn(refused, tick(sender))
        self.assertEqual(message(sender, wire.INVITE_REQ, body, 1), [send_ok])
        self.assertNotIn(popup, tick(recipient))

        self.assertEqual(invite_by_id(2), [send_ok])
        self.assertIn(popup, tick(recipient))
        now[0] += wire.INVITE_SECONDS
        self.assertEqual(answer(True, 101)[0], answer_denied)
        self.assertEqual(invite_by_id(2), [send_ok])
        self.assertNotIn(popup, tick(recipient))

        self.assertEqual(invite_by_id(3), [send_ok])
        self.assertIn(popup, tick(recipient))
        self.assertEqual(answer(True, 102, inviter=self.actor+5)[0], answer_denied)
        self.assertEqual(answer(True, 102, family=guild+1)[0], answer_denied)
        saved = [store.path.read_bytes() for store in self.stores]
        with patch('native_inventory_store.atomic_replace', side_effect=OSError('journal not saved')):
            self.assertEqual(answer(True, 102)[0], answer_denied)
        self.assertEqual([store.path.read_bytes() for store in self.stores], saved)

        replace = native_inventory_store.atomic_replace

        def interrupt_save(source, destination):
            if destination == self.stores[1].path:
                raise OSError('recipient save unavailable')
            replace(source, destination)

        with patch('native_inventory_store.atomic_replace', side_effect=interrupt_save):
            self.assertEqual(answer(True, 102)[0], answer_denied)
            self.assertEqual(self.stores[1].path.read_bytes(), saved[1])
        fields = role_fields(self.root, self.roles[1], now=now[0])
        self.assertEqual((fields['family_id'], fields['family_duty']), (guild, 10))
        self.assertEqual(candidate.mall.store.state.social['applications'], [])
        self.assertIn(build_social_state(candidate.actor, fields), tick(recipient))
        replay = answer(True, 102)
        self.assertEqual(replay[0], answer_ok)
        self.assertIn(build_social_state(candidate.actor, fields), replay)
        accepted = wire.build_invite_result(candidate.actor, target, True)
        out = tick(sender)
        self.assertIn(accepted, out)
        self.assertTrue(any(int.from_bytes(packet[4:8], 'big') == wire.MEMBER_JOIN_NFY for packet in out))
        self.assertNotIn(accepted, tick(sender))
        candidate.leave_family(candidate.actor, request_key='b'*64)
        self.assertEqual(answer(True, 102), [answer_ok])
        self.assertEqual(candidate.membership(candidate.actor)['family_id'], 0)

    def test_family_invitation_requires_current_inviting_duty(self):
        leader, officer = self.services
        for service in self.services:
            service.join_alliance(service.actor, 5)
        guild = leader.create_family(self.actor, self.request, request_key='a'*64)['family']['id']
        officer.join_family(officer.actor, guild, '')
        leader.join_list(self.actor, applicant_ids=[officer.actor], agree=True, request_key='b'*64)
        officer.receive_reviews()
        role = dict(self.roles[1], actor_id=officer.actor+1, name='受邀人')
        save_roles(self.root/'offline_roles.json', [*self.roles, role])
        target_store = PurchaseStore(store_path(self.root, role['actor_id']), role['actor_id'], self.policies,
                                     wall_clock=self.store.wall_clock)
        target = NativeSocial(SimpleNamespace(store=target_store), role, leader.emit)
        target.join_alliance(target.actor, 5)
        with self.assertRaisesRegex(SocialError, '没有邀请权限'):
            officer.invite_to_family(target.actor, 'c'*64)
        leader.set_family_duty((officer.actor,), 12, 'd'*64)
        officer.invite_to_family(target.actor, 'e'*64)
        self.assertEqual(len(target.invitation_updates()[0]), 1)
        leader.set_family_duty((officer.actor,), 10, 'f'*64)
        self.assertEqual(target.invitation_updates()[0], [])
        with self.assertRaisesRegex(SocialError, '已失效'):
            target.answer_family_invitation(officer.actor, guild, True, '0'*64)
        self.assertEqual(target.membership(target.actor)['family_id'], 0)

    def test_pending_schema54_application_migrates_and_can_be_approved(self):
        second = self.roles[1]['actor_id']
        self.service.join_alliance(self.actor, 5)
        self.services[1].join_alliance(second, 5)
        family = self.service.create_family(self.actor, self.request, request_key='a' * 64)['family']
        applicant_store = self.stores[1]
        self.services[1].join_family(second, family['id'], '旧档申请')
        doc = json.loads(applicant_store.path.read_bytes())
        doc['version'] = 54
        doc['social'].pop('reviews')
        doc['social'].pop('family_funds')
        doc['social'].pop('brewing')
        doc['social'].pop('wine_scores')
        doc['social']['applications'][0].pop('token')
        applicant_store.path.write_text(json.dumps(doc), encoding='utf-8')
        original = applicant_store.path.read_bytes()
        cold = PurchaseStore(applicant_store.path, second, self.policies)
        self.assertEqual(applicant_store.path.read_bytes(), original)
        self.assertEqual(self.service.join_list(self.actor)[0]['reason'], '旧档申请')
        self.service.join_list(self.actor, applicant_ids=[second], agree=True, request_key='c' * 64)
        applicant = NativeSocial(SimpleNamespace(store=cold), self.roles[1], lambda *a, **k: None)
        session = FamilyService(second, lambda *a, **k: None, applicant)
        self.assertEqual(int.from_bytes(session.initial()[0][4:8], 'big'), wire.INFO_NFY)
        self.assertEqual(cold.state.social['family_id'], family['id'])
        self.assertEqual(cold.state.social['applications'], [])
        self.assertEqual(session.poll_replies(), [])

    def test_corrupt_membership_and_wrong_owner_are_rejected(self):
        proposed = copy.deepcopy(self.store.state)
        proposed.social['family_id'] = 123
        with self.assertRaises(PurchaseError):
            self.store._commit(proposed)
        with self.assertRaises(SocialError):
            self.service.join_alliance(self.actor + 1, 5)
        with self.assertRaises(SocialError):
            self.service.set_divination(self.actor, 3)
        self.store._commit(copy.deepcopy(self.store.state))
        doc = json.loads(self.store.path.read_text(encoding='utf-8'))
        doc['version'] = 49
        doc.pop('story_opening');doc.pop('children')
        doc.pop('partners')
        self.store.path.write_text(json.dumps(doc), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, '旧版'):
            role_fields(self.root, self.roles[0])

    def test_personal_mail_list_read_flag_tracks_unread_then_read_state(self):
        import family_drunk_mail_protocol as wire
        from native_family_drunk_mail import FamilyDrunkMail
        import personal_mail

        recipient = self.stores[1]
        actor = self.roles[1]['actor_id']
        first, second = (personal_mail.MAIL_PREFIX | 1, personal_mail.MAIL_PREFIX | 2)
        draft = copy.deepcopy(recipient.state)
        for index, mail_id in enumerate((first, second)):
            draft.social['personal_mail']['inbox'][f'{mail_id:016x}'] = dict(
                sender_id=self.actor, sender=self.roles[0]['name'], title=f'邮件{index + 1}', text='正文',
                sent=1799999900 + index, read_at=0, kind=1, attachments=[], charge=0)
        recipient._commit(draft)
        mall = self.services[1].mall
        mall._restore = lambda: None
        mall.snapshot_packets = lambda state=None: []
        mall.money = lambda: b''
        mailbox = FamilyDrunkMail(SimpleNamespace(social=self.services[1]), mall, self.roles[1],
                                  lambda *a, **kw: None)

        def request(mid, body):
            packet = struct.pack('>IIQQI', 28 + len(body), mid, 3, actor, mid) + body
            packets = mailbox.handle_request(mid, packet)
            reply = wire.LIST_RSP if mid == wire.LIST_REQ else wire.READ_RSP
            return next(p for p in packets if struct.unpack_from('>I', p, 4)[0] == reply)

        def list_flags(packet):
            body = packet[12:]
            error, count = struct.unpack_from('>Qi', body, 0)
            self.assertEqual((error, count), (0, 2))
            offset, flags = 12, {}
            for _ in range(count):
                mail_id, _, _, _, unread, _, _ = struct.unpack_from('>QiBiiiQ', body, offset)
                offset += struct.calcsize('>QiBiiiQ')
                for _ in range(2):
                    length, = struct.unpack_from('>I', body, offset)
                    offset += 4 + length
                offset += 8
                flags[mail_id] = unread
            self.assertEqual(offset + 4, len(body))
            return flags

        self.assertEqual(list_flags(request(wire.LIST_REQ, bytes(20))), {first: 1, second: 1})
        read = request(wire.READ_REQ, struct.pack('>iQQ', 2, 0, first))[12:]
        error, mail_id, _, _, _, _, unread, _, _, read_at, _, _ = struct.unpack_from('>iQiB7iQ', read)
        self.assertEqual((error, mail_id, unread), (0, first, 0))
        self.assertEqual(read_at, recipient.state.social['personal_mail']['inbox'][f'{first:016x}']['read_at'])
        self.assertGreater(read_at, 0)
        self.assertEqual(list_flags(request(wire.LIST_REQ, bytes(20))), {first: 0, second: 1})


if __name__ == '__main__':
    unittest.main()
