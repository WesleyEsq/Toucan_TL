# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Wesley Esquivel

"""Offline unit tests for core domain types and session state serialization."""

from __future__ import annotations

import math
import unittest

from toucantl_engine.core.errors import CoreError
from toucantl_engine.core.types import (
    ErrorState,
    IdleState,
    LanguageCode,
    NormalizedRect,
    PausedState,
    SecretString,
    TranslatingState,
    serialize_session_state,
)


class CoreTypesTest(unittest.TestCase):
    def test_normalized_rect_accepts_valid_bounds(self) -> None:
        rect = NormalizedRect(0.1, 0.2, 0.5, 0.3)
        self.assertAlmostEqual(rect.x, 0.1)
        self.assertEqual(NormalizedRect.full_frame(), NormalizedRect(0.0, 0.0, 1.0, 1.0))

    def test_normalized_rect_rejects_invalid_bounds(self) -> None:
        invalid_cases = [
            (-0.1, 0.0, 0.5, 0.5),
            (0.8, 0.0, 0.5, 0.5),
            (0.0, 0.0, 0.0, 0.5),
            (math.nan, 0.0, 0.5, 0.5),
            (0.0, math.inf, 0.5, 0.5),
        ]
        for coords in invalid_cases:
            with self.assertRaises(CoreError) as ctx:
                NormalizedRect(*coords)
            self.assertEqual(ctx.exception.code, "invalid_normalized_rect")

    def test_language_code_trims_and_rejects_blank(self) -> None:
        self.assertEqual(LanguageCode(" ja ").value, "ja")
        with self.assertRaises(CoreError) as ctx:
            LanguageCode("   ")
        self.assertEqual(ctx.exception.code, "empty_language_code")

    def test_secret_string_redacts_repr_and_str(self) -> None:
        secret = SecretString("sk-top-secret")
        self.assertEqual(repr(secret), "SecretString([REDACTED])")
        self.assertEqual(str(secret), "[REDACTED]")
        self.assertEqual(secret.expose_secret(), "sk-top-secret")

    def test_session_state_serialization_matches_ui_contract(self) -> None:
        self.assertEqual(serialize_session_state(IdleState()), {"kind": "idle"})
        self.assertEqual(
            serialize_session_state(TranslatingState(seq_id=7)),
            {"kind": "translating", "seq_id": 7},
        )
        self.assertEqual(
            serialize_session_state(PausedState(reason="user")),
            {"kind": "paused", "reason": "user"},
        )
        self.assertEqual(
            serialize_session_state(ErrorState(code="rate_limited", message="HTTP 429")),
            {"kind": "error", "code": "rate_limited", "message": "HTTP 429"},
        )


if __name__ == "__main__":
    unittest.main()
