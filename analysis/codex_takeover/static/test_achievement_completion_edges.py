"""成就初始化、进度同步与奖励确认边界。"""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import struct
import unittest
from unittest.mock import patch

import achievement_protocol as wire
from native_achievements import Achievements, initial_packets
from native_cultivation import Cultivation
from native_purchase_store import PurchaseStore

# Actor id observed in the client's 0x1420/0x14e8 packets (大宋邮差).
MAILBOX_ACTOR = 0x000294D968DD2A62


class AchievementCompletionEdgesTests(unittest.TestCase):
    def test_achievement_mail_confirms_the_saved_attachment_after_inventory_restore_fails(self):
        import achievement_mail
        import family_drunk_mail_protocol as mail_wire
        from achievement_state import ensure
        from native_achievements import handle_completion
        from native_family_drunk_mail import FamilyDrunkMail
        from native_items import build_update, response
        from native_mall_catalog import MallCatalog

        actor = 0x1000000001123
        stamp = 1700000000
        role = dict(career=0, level=150, name='临时角色', model='00000000')

        def request(mid, body):
            return struct.pack('>IIIIQI', 28 + len(body), mid, 0, 1, actor, mid) + body

        with TemporaryDirectory() as root:
            path = Path(root) / 'role.json'
            policies = MallCatalog().policies
            store = PurchaseStore(path, actor, policies, wall_clock=lambda: stamp)
            mall = SimpleNamespace(
                actor=actor, store=store, _restore=lambda: None,
                snapshot_packets=lambda draft=None: [build_update((draft or store.state).items)],
                money=lambda: response(99, bytes(4)),
            )
            context = SimpleNamespace(social=SimpleNamespace(gift_inbox=lambda now: []))
            box = FamilyDrunkMail(context, mall, role, lambda *args, **kwargs: None)
            draft = deepcopy(store.state)
            ensure(draft)['counters']['1759'] = 1
            store._commit(draft)
            claimed = handle_completion(mall, role, box.emit, wire.COMPLETE_REQ,
                                        request(wire.COMPLETE_REQ, struct.pack('>I', 1060)))
            self.assertEqual(struct.unpack_from('>IiI', claimed[0], 12), (1060, 0, stamp))
            row, = achievement_mail.rows(store)
            raw = request(mail_wire.CLAIM_REQ,
                          struct.pack('>iQQi', mail_wire.MAIL_SOURCE, MAILBOX_ACTOR, row['id'], mail_wire.CLAIM_ITEMS))
            before = path.read_bytes()
            with patch('native_purchase_store._replace_purchase_bytes',
                       side_effect=OSError('mail commit failed')):
                packets = box.handle_request(mail_wire.CLAIM_REQ, raw)
            self.assertIn(mail_wire.claim_result(row['id'], -1), packets)
            self.assertEqual(path.read_bytes(), before)

            with patch.object(mall, '_restore', side_effect=OSError('mail inventory refresh failed')):
                packets = box.handle_request(mail_wire.CLAIM_REQ, raw)
            self.assertIn(mail_wire.claim_result(row['id']), packets)
            cold = PurchaseStore(path, actor, policies).state
            self.assertTrue(cold.achievements['mail']['1060']['claimed'])
            (template_id, amount), = row['attachments']
            self.assertEqual(sum(item.template_id == template_id for item in cold.items), amount)
            saved = path.read_bytes()
            with patch.object(mall, '_restore', wraps=mall._restore) as restored:
                replay = box.handle_request(mail_wire.CLAIM_REQ, raw)
            restored.assert_called_once_with()
            self.assertIn(mail_wire.claim_result(row['id']), replay)
            self.assertEqual(path.read_bytes(), saved)

    def test_mail_claim_decoders_accept_the_client_mailbox_actor(self):
        import family_drunk_mail_protocol as mail_wire

        actor = 0x1000000001123
        mail_id = 0x007D0000000001

        def request(mid, body):
            return struct.pack('>IIQQI', 28 + len(body), mid, 1, actor, mid) + body

        body = struct.pack('>iQQi', mail_wire.MAIL_SOURCE, MAILBOX_ACTOR, mail_id, mail_wire.CLAIM_ITEMS)
        claim = request(mail_wire.CLAIM_REQ, body)
        self.assertEqual(mail_wire.decode_request(mail_wire.CLAIM_REQ, claim, actor),
                         (mail_id, mail_wire.CLAIM_ITEMS, None))
        batch = request(mail_wire.BATCH_CLAIM_REQ, struct.pack('>I', 1) + body)
        self.assertEqual(mail_wire.decode_batch_claim_request(batch, actor),
                         [(mail_id, mail_wire.CLAIM_ITEMS)])

    def test_initial_packet_builds_commit_condition_cache_only_after_success(self):
        values = {rid: rid for rid in range(5702, 0, -1)}
        values.update({5701: 2**32 + 7, 5702: 2**64 - 1})
        ready = list(range(wire.MAX_REFRESH + 1, 0, -1))
        with TemporaryDirectory() as root:
            store = PurchaseStore(Path(root) / 'role.json', 73, {})
            for failure in ('build_initial', 'build_requirement_value', 'build_requirement_refresh', None):
                with self.subTest(failure=failure), \
                        patch('native_achievements.Conditions') as conditions, \
                        patch('native_achievements.build_initial', wraps=wire.build_initial) as initial, \
                        patch('native_achievements.build_requirement_value', wraps=wire.build_requirement_value) as tail, \
                        patch('native_achievements.build_requirement_refresh', wraps=wire.build_requirement_refresh) as refresh:
                    conditions.return_value.completed = {}
                    conditions.return_value.values.return_value = values.copy()
                    conditions.return_value.ready.return_value = ready
                    cache = {2: 0, 5701: 3, 9000: 11}
                    previous = cache.copy()
                    if failure is not None:
                        builders = dict(build_initial=initial, build_requirement_value=tail,
                                        build_requirement_refresh=refresh)
                        builders[failure].side_effect = ValueError('isolated packet build failure')
                        with self.assertRaisesRegex(ValueError, 'isolated packet build failure'):
                            initial_packets(store.state, {}, condition_values=cache)
                        self.assertEqual(cache, previous)
                        self.assertEqual(list(cache.items()), list(previous.items()))
                        builders[failure].assert_called_once()
                    else:
                        packets = initial_packets(store.state, {}, condition_values=cache)
                        initial.assert_called_once()
                        built_values = initial.call_args.kwargs['requirements'] + [
                            call.args for call in tail.call_args_list]
                        self.assertEqual(built_values, sorted(values.items()))
                        self.assertEqual(cache, dict(built_values))
                        self.assertEqual(packets[2:4], [wire.build_requirement_value(rid, values[rid])
                                                      for rid in (5701, 5702)])
                        chunks = [sorted(ready)[:wire.MAX_REFRESH], sorted(ready)[wire.MAX_REFRESH:]]
                        self.assertEqual([call.args[0] for call in refresh.call_args_list], chunks)
                        self.assertEqual(packets[4:], [wire.build_requirement_refresh(chunk) for chunk in chunks])
                    conditions.return_value.values.assert_called_once_with()

    def test_initial_values_cleared_before_first_poll_are_synchronized(self):
        with TemporaryDirectory() as root:
            store = PurchaseStore(Path(root) / 'role.json', 73, {}, wall_clock=lambda: 1800000000)
            draft = deepcopy(store.state)
            draft.wallets['silver'] = 300
            store._commit(draft)
            role = dict(actor_id=73, career=5, level=150)
            mall = SimpleNamespace(store=store, actor=73)
            cultivation = Cultivation(mall, role, 'initial-condition-test', lambda *args, **kwargs: None)
            context = SimpleNamespace(
                active=[None, None, mall], role=role, scene_ready=True,
                cultivation=cultivation,
                travel=SimpleNamespace(location={'map_id': 10011}),
                npcs=SimpleNamespace(scene='jiangnan'),
                profile={'_ratings': {'gongli': 2000, 'zhanli': 2000}, 'fight': [0] * 169},
                social=SimpleNamespace(achievement_family_context=lambda: (0, (False, False))),
                fitting_lottery=SimpleNamespace(shop=SimpleNamespace(completed_achievements=lambda: {})),
            )
            achievements = Achievements(context, lambda *args, **kwargs: None)
            initial = cultivation.initial(gongli=2000, zhanli=2000, family_level=0,
                                          family_union_status=(False, False),
                                          condition_values=achievements.values)
            initial = next(packet for packet in initial if int.from_bytes(packet[4:8], 'big') == 0x1D6B)
            for rid, value in ((2, 300), (1470, 1), (1505, 1)):
                self.assertIn(wire.build_requirement_value(rid, value)[12:], initial)
            draft = deepcopy(store.state)
            draft.wallets['silver'] = 0
            store._commit(draft)
            context.profile = {'_ratings': {'gongli': 0, 'zhanli': 0}, 'fight': [0] * 169}
            packets = achievements.sync(force=True)
            for rid in (2, 1470, 1505):
                self.assertIn(wire.build_requirement_value(rid, 0), packets)
            repeated = achievements.sync(force=True)
            for rid in (2, 1470, 1505):
                self.assertNotIn(wire.build_requirement_value(rid, 0), repeated)

    def test_first_sync_after_initial_family_context_emits_family_level_clear(self):
        with TemporaryDirectory() as root:
            store = PurchaseStore(Path(root) / 'role.json', 73, {})
            family_level = [2]
            context = SimpleNamespace(
                active=[None, None, SimpleNamespace(store=store)],
                scene_ready=True,
                travel=SimpleNamespace(location={'map_id': 10011}),
                npcs=SimpleNamespace(scene='jiangnan'),
                role={'career': 5, 'level': 150},
                profile={'_ratings': {'gongli': 0, 'zhanli': 0}, 'fight': [0] * 169},
                social=SimpleNamespace(achievement_family_context=lambda: (family_level[0], (False, False))),
                fitting_lottery=SimpleNamespace(shop=SimpleNamespace(completed_achievements=lambda: {})),
                cultivation=SimpleNamespace(_condition_state_sent=True),
            )
            achievements = Achievements(context, lambda *args, **kwargs: None)

            level, status = achievements.initial_family_context()
            self.assertEqual((level, status), (2, (False, False)))
            initial = initial_packets(store.state, context.role, family_level=level,
                                      family_union_status=status)[0]
            for rid in (252, 365):
                self.assertIn(wire.build_requirement_value(rid, 2)[12:], initial)
            family_level[0] = 0

            packets = achievements.sync(force=True)

            for rid in (252, 365):
                self.assertIn(wire.build_requirement_value(rid, 0), packets)
                self.assertEqual(achievements.values.get(rid, 0), 0)
            repeated = achievements.sync(force=True)
            for rid in (252, 365):
                self.assertNotIn(wire.build_requirement_value(rid, 0), repeated)


class AchievementInitialSessionTests(unittest.TestCase):
    def test_session_initial_packet_seeds_values_before_first_poll(self):
        from test_mall_wardrobe_achievements import WardrobeAchievementTests

        fixture = WardrobeAchievementTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        store = fixture.store
        draft = deepcopy(store.state)
        draft.wallets['silver'] = 300
        store._commit(draft)
        fixture.loaded(fixture.session)
        achievements = fixture.session.achievements
        self.assertEqual(achievements.values[2], 300)
        self.assertNotIn(wire.build_requirement_value(2, 300), achievements.sync(force=True))
        draft = deepcopy(store.state)
        draft.wallets['silver'] = 0
        store._commit(draft)
        self.assertIn(wire.build_requirement_value(2, 0), achievements.sync(force=True))


if __name__ == '__main__':
    unittest.main()
