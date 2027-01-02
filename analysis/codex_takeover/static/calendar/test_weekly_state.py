"""每周等级档、北京时间重置和真实统计的定向验证。"""
import copy
from datetime import datetime, timezone, timedelta
import json
from pathlib import Path
import struct
import sys
from types import SimpleNamespace
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
import weekly_calendar_state as w

CATALOG = json.loads((HERE / 'resources_catalog.json').read_text(encoding='utf8'))
ZONE = timezone(timedelta(hours=8))


def stamp(text):
    return datetime.fromisoformat(text).replace(tzinfo=ZONE).timestamp()


class WeeklyStateTests(unittest.TestCase):
    def setUp(self):
        self.state = SimpleNamespace(weekly_calendar=w.initial())
        self.now = stamp('2026-11-11T20:30:00')

    def test_first_open_uses_current_level_bracket_and_tracks_level_change(self):
        result = w.prepare(self.state, 150, self.now, CATALOG)
        self.assertEqual((result['level_min'], result['level_max']), (146, 150))
        self.assertEqual(result['week'], stamp('2026-11-09T00:00:00'))
        self.assertEqual((result['experience'], result['statistics'], result['claimed'], result['rewards']), (0, {}, [], []))
        result.update(statistics={'7105': 4}, claimed=[20021], rewards=[2110], experience=85)
        self.assertIs(w.prepare(self.state, 151, self.now + 3600, CATALOG), result)
        self.assertEqual((result['level_min'], result['level_max']), (151, 155))
        self.assertEqual((result['experience'], result['statistics'], result['claimed'], result['rewards']),
                         (85, {'7105': 4}, [20021], [2110]))
        w.validate(json.loads(json.dumps(result)))

    def test_monday_midnight_rolls_once_and_retains_retransmission_receipts(self):
        sunday = stamp('2026-11-08T23:59:59')
        old = w.prepare(self.state, 150, sunday, CATALOG)
        old.update(statistics={'7105': 4}, claimed=[20021], rewards=[2110], experience=85)
        key = 'a' * 32 + '.' + 'b' * 64
        old['history'][key] = struct.pack('>IIIII', 20, 0x2013, 0x2013, 20021, 0).hex()
        w.validate(old)
        self.assertIs(w.prepare(self.state, 150, sunday + .5, CATALOG), old)
        new = w.prepare(self.state, 151, sunday + 1, CATALOG)
        self.assertEqual((new['level_min'], new['level_max']), (151, 155))
        self.assertEqual(new['last_experience'], 85)
        self.assertEqual(new['statistics'], {})
        self.assertEqual(new['history'], old['history'])
        for name in ('claimed', 'rewards'):
            self.assertEqual(new[name], [])
        self.assertEqual(new['experience'], 0)
        self.assertIs(w.prepare(self.state, 151, sunday + 2, CATALOG), new)
        self.assertEqual(new['last_experience'], 85)

    def test_real_stats_are_increments_and_do_not_auto_claim(self):
        self.assertEqual(w.record_stat(self.state, 7105, 1, 150, self.now, CATALOG), 1)
        self.assertEqual(w.record_stat(self.state, '7105', 2, 151, self.now, CATALOG), 3)
        self.assertEqual(w.record_stat(self.state, 4257, 1, 150, self.now, CATALOG), 1)
        result = self.state.weekly_calendar
        self.assertEqual(result['statistics'], {'7105': 3, '4257': 1})
        self.assertEqual((result['experience'], result['claimed'], result['rewards']), (0, [], []))
        w.validate(result)

    def test_invalid_events_and_overflow_leave_progress_unchanged(self):
        w.prepare(self.state, 150, self.now, CATALOG)
        self.state.weekly_calendar['statistics']['7105'] = w.MAX_COUNTER
        before = copy.deepcopy(self.state.weekly_calendar)
        for stat, amount in ((7105, 1), (7105, -1), (7105, True), ('07105', 1), (999999999, 1), (True, 1)):
            with self.subTest(stat=stat, amount=amount), self.assertRaises(ValueError):
                w.record_stat(self.state, stat, amount, 150, self.now, CATALOG)
            self.assertEqual(self.state.weekly_calendar, before)

    def test_backward_clock_and_unknown_bracket_do_not_reset_progress(self):
        w.prepare(self.state, 150, self.now, CATALOG)
        self.state.weekly_calendar['claimed'] = [20021]
        before = copy.deepcopy(self.state.weekly_calendar)
        with self.assertRaises(ValueError):
            w.prepare(self.state, 150, self.now - 7 * 86400, CATALOG)
        with self.assertRaises(ValueError):
            w.prepare(self.state, 150, self.now + 7 * 86400, {'weekly_level_rewards': []})
        self.assertEqual(self.state.weekly_calendar, before)

    def test_validate_rejects_corruption(self):
        valid = w.prepare(self.state, 150, self.now, CATALOG)
        cases = [dict(experience=True), dict(week=valid['week'] + 1), dict(level_max=145),
                 dict(statistics={'07105': 1}), dict(statistics={'7105': -1}),
                 dict(claimed=[20021, 20021]), dict(rewards=[True]), dict(extra=0),
                 dict(history={'bad': '00' * 20}),
                 dict(history={'a' * 32 + '.' + 'b' * 64: '00' * 20})]
        for changes in cases:
            broken = copy.deepcopy(valid)
            broken.update(changes)
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                w.validate(broken)
        empty = w.initial()
        empty['experience'] = 1
        with self.assertRaises(ValueError):
            w.validate(empty)


if __name__ == '__main__':
    unittest.main()
