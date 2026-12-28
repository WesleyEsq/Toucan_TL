# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Wesley Esquivel

"""Bounded in-memory LRU cache and jitter-tolerant text key normalization."""

from __future__ import annotations

import re
import unicodedata
from collections import OrderedDict

_WHITESPACE_RE = re.compile(r"\s+")
_WRAPPER_QUOTES = "「」『』"


def normalize_text_key(text: str) -> str:
    """Normalize minor whitespace, width, and wrapping-quote jitter for cache lookups."""
    normalized = unicodedata.normalize("NFKC", text).strip()
    normalized = normalized.strip(_WRAPPER_QUOTES)
    normalized = _WHITESPACE_RE.sub(" ", normalized)
    return normalized


class BoundedTextCache:
    """Fixed-capacity LRU cache avoiding redundant translation on revisited text blocks."""

    def __init__(self, max_entries: int = 256) -> None:
        if max_entries < 1:
            raise ValueError("max_entries must be >= 1")
        self._max_entries = max_entries
        self._items: OrderedDict[tuple[str, str], str] = OrderedDict()

    def __len__(self) -> int:
        return len(self._items)

    def get(self, source_text: str, *, scope: str = "default") -> str | None:
        key = (scope, normalize_text_key(source_text))
        if not key[1]:
            return None
        value = self._items.get(key)
        if value is None:
            return None
        self._items.move_to_end(key)
        return value

    def put(self, source_text: str, translated_text: str, *, scope: str = "default") -> None:
        key = (scope, normalize_text_key(source_text))
        if not key[1]:
            return
        if key in self._items:
            self._items.move_to_end(key)
        self._items[key] = translated_text
        while len(self._items) > self._max_entries:
            self._items.popitem(last=False)

    def clear(self) -> None:
        self._items.clear()
