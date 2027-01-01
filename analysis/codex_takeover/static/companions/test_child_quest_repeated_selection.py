"""真实客户端重复提交同一任务 ID 时的游历任务回归测试。"""
from pathlib import Path
import sys
import unittest

CORE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(CORE))

from child_adventures import accept_quests
from native_purchase_store import PurchaseError


def child(level=1):
    return {
        'growth': [2, 0, 0, 0],
        'level': level,
        'quest': {'updated': 0, 'entries': [], 'exclusive_count': 0},
    }


class RepeatedQuestSelectionTests(unittest.TestCase):
    def test_repeated_single_selection_starts_the_quest_once(self):
        pupil = child()
        children = {'exclusive_quests': []}
        now = 1798850000
        accept_quests(pupil, [8, 8, 8], now, children)
        self.assertEqual(pupil['quest']['updated'], now)
        self.assertEqual(pupil['quest']['entries'], [[8, 0, 400, 0]])
        self.assertEqual(children['exclusive_quests'], [[8, now]])

    def test_distinct_selections_are_still_preserved_in_order(self):
        pupil = child(level=30)
        children = {'exclusive_quests': []}
        accept_quests(pupil, [1, 2, 3], 1798850000, children)
        self.assertEqual([entry[0] for entry in pupil['quest']['entries']], [1, 2, 3])
        self.assertEqual([entry[2] for entry in pupil['quest']['entries']], [200, 200, 200])
        self.assertEqual(children['exclusive_quests'], [])

    def test_empty_selection_is_still_rejected(self):
        pupil = child()
        with self.assertRaises(PurchaseError):
            accept_quests(pupil, [0, 0, 0], 1798850000, {'exclusive_quests': []})


if __name__ == '__main__':
    unittest.main()
