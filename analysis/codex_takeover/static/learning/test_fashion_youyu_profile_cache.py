"""有鱼 profile 序列化缓存的回归测试；不依赖客户端解码器或 pefile。"""
from decimal import Decimal
import os
from pathlib import Path
import pickle
import sys
import unittest
from unittest.mock import patch

CORE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(CORE))

import fashion_youyu_effects as effects


class ProfileHashCacheTests(unittest.TestCase):
    def setUp(self):
        effects._PROFILE_PACK_CACHE.clear()

    def test_deferred_profile_cache_reuses_the_same_profile_object(self):
        profile = {'id': 7, 'skills': [1, 2, 3], 'rating': Decimal('1.25')}
        expected = effects._profile_hash(profile)
        effects._PROFILE_PACK_CACHE.clear()
        with patch.dict(os.environ, {'TD_DEFERRED_SAVE': '1'}):
            with patch.object(effects.pickle, 'dumps', wraps=pickle.dumps) as dumps:
                first = effects._profile_hash_cached(profile)
                second = effects._profile_hash_cached(profile)
        self.assertEqual(first, second)
        self.assertEqual(first, expected)
        self.assertEqual(dumps.call_count, 1)

    def test_replaced_profile_object_is_not_served_from_the_old_cache(self):
        first_profile = {'id': 7, 'rating': 1}
        second_profile = {'id': 7, 'rating': 2}
        with patch.dict(os.environ, {'TD_DEFERRED_SAVE': '1'}):
            first = effects._profile_hash_cached(first_profile)
            second = effects._profile_hash_cached(second_profile)
        self.assertNotEqual(first, second)
        self.assertEqual(second, effects._profile_hash(second_profile))

    def test_mutable_state_hash_keeps_its_uncached_semantics(self):
        state = {'buffs': {}}
        with patch.dict(os.environ, {'TD_DEFERRED_SAVE': '1'}):
            before = effects._profile_hash(state)
            state['buffs']['1'] = {'id': 1}
            after = effects._profile_hash(state)
        self.assertNotEqual(before, after)

    def test_non_deferred_profile_hash_does_not_use_the_cache(self):
        profile = {'id': 7}
        with patch.dict(os.environ, {'TD_DEFERRED_SAVE': '0'}):
            with patch.object(effects.pickle, 'dumps', wraps=pickle.dumps) as dumps:
                first = effects._profile_hash_cached(profile)
                second = effects._profile_hash_cached(profile)
        self.assertEqual(first, second)
        self.assertEqual(dumps.call_count, 2)


if __name__ == '__main__':
    unittest.main()
