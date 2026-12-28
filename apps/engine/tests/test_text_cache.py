# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Wesley Esquivel

"""Offline unit tests for bounded LRU translation cache and jitter-tolerant text keys."""

from __future__ import annotations

import unittest

from toucantl_engine.core.text_cache import BoundedTextCache, normalize_text_key


class TextCacheTest(unittest.TestCase):
    def test_normalize_text_key_collapses_whitespace_and_minor_punctuation_jitter(self) -> None:
        self.assertEqual(normalize_text_key("  マルス   "), normalize_text_key("マルス"))
        self.assertEqual(normalize_text_key("「こんにちは。」"), normalize_text_key("こんにちは。"))
        self.assertEqual(normalize_text_key("レベル：1"), normalize_text_key("レベル:1"))

    def test_lru_cache_evicts_least_recently_used_entry(self) -> None:
        cache = BoundedTextCache(max_entries=2)
        cache.put("a", "alpha")
        cache.put("b", "beta")
        # Touch `a` so `b` becomes least recently used.
        self.assertEqual(cache.get("a"), "alpha")
        cache.put("c", "gamma")

        self.assertIsNone(cache.get("b"))
        self.assertEqual(cache.get("a"), "alpha")
        self.assertEqual(cache.get("c"), "gamma")
        self.assertEqual(len(cache), 2)

    def test_cache_clear_and_namespace_isolation(self) -> None:
        cache = BoundedTextCache(max_entries=4)
        cache.put("マルス", "Marth", scope="ja->en:local")
        cache.put("マルス", "Marth (GPT)", scope="ja->en:cloud")

        self.assertEqual(cache.get("マルス", scope="ja->en:local"), "Marth")
        self.assertEqual(cache.get("マルス", scope="ja->en:cloud"), "Marth (GPT)")

        cache.clear()
        self.assertEqual(len(cache), 0)
        self.assertIsNone(cache.get("マルス", scope="ja->en:local"))


if __name__ == "__main__":
    unittest.main()
