# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Wesley Esquivel

"""Offline contract tests for OpenAiCompatProvider and atomic settings persistence."""

from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from toucantl_engine.core.errors import ProviderError
from toucantl_engine.core.types import (
    LanguageCode,
    NormalizedRect,
    OcrBlock,
    SecretString,
    SeqId,
    SessionId,
    TextOrientation,
)
from toucantl_engine.providers import TranslationRequest, UsageUnit
from toucantl_engine.providers.openai_compat import (
    OpenAiCompatProvider,
    is_loopback_url,
    normalize_chat_endpoint,
)
from toucantl_engine.storage.settings import (
    TranslationSettings,
    load_translation_settings,
    save_translation_settings,
)


def _request(*texts: str) -> TranslationRequest:
    return TranslationRequest(
        session_id=SessionId(1),
        seq_id=SeqId(3),
        source_lang=LanguageCode("ja"),
        target_lang=LanguageCode("en"),
        blocks=tuple(
            OcrBlock(
                text=t,
                bbox=NormalizedRect(0.1, 0.1, 0.5, 0.2),
                orientation=TextOrientation.HORIZONTAL,
            )
            for t in texts
        ),
    )


class OpenAiCompatProviderTest(unittest.IsolatedAsyncioTestCase):
    def test_endpoint_normalization_and_loopback_check(self) -> None:
        self.assertEqual(
            normalize_chat_endpoint("http://127.0.0.1:11434/v1/"),
            "http://127.0.0.1:11434/v1/chat/completions",
        )
        self.assertTrue(is_loopback_url("http://localhost:1234/v1"))
        self.assertFalse(is_loopback_url("https://api.openai.com/v1"))
        with self.assertRaises(ProviderError):
            normalize_chat_endpoint("ftp://example.com/v1")

    async def test_translate_parses_blocks_tokens_and_sends_bearer_key(self) -> None:
        captured: dict[str, Any] = {}

        async def fake_post(
            url: str, headers: dict[str, str], body: dict[str, Any], _timeout: float
        ) -> tuple[int, str]:
            captured["url"] = url
            captured["headers"] = headers
            captured["body"] = body
            return (
                200,
                json.dumps(
                    {
                        "choices": [{"message": {"content": '["Hello", "Yes"]'}}],
                        "usage": {"total_tokens": 42},
                    }
                ),
            )

        provider = OpenAiCompatProvider(
            provider_id="cloud_byok",
            base_url="https://api.openai.com/v1",
            model="gpt-4o-mini",
            api_key=SecretString("sk-test-123"),
            post_json=fake_post,
        )
        result = await provider.translate(_request("こんにちは", "はい"))

        self.assertEqual(captured["url"], "https://api.openai.com/v1/chat/completions")
        self.assertEqual(captured["headers"]["Authorization"], "Bearer sk-test-123")
        self.assertEqual(captured["body"]["model"], "gpt-4o-mini")
        self.assertEqual(result.translated_blocks, ("Hello", "Yes"))
        self.assertEqual(result.usage.unit, UsageUnit.TOKENS)
        self.assertEqual(result.usage.amount, 42)

    async def test_single_line_mode_preserves_order_and_sums_tokens(self) -> None:
        seen_messages: list[list[dict[str, str]]] = []

        async def fake_post(
            _url: str, headers: dict[str, str], body: dict[str, Any], _timeout: float
        ) -> tuple[int, str]:
            self.assertEqual(headers["Authorization"], "Bearer local-secret")
            self.assertEqual(body["temperature"], 0.0)
            seen_messages.append(body["messages"])
            prompt = body["messages"][0]["content"]
            reply = "Canteen" if prompt.endswith("食堂") else "Level: 1"
            return (
                200,
                json.dumps(
                    {
                        "choices": [{"message": {"content": f"  {reply}  "}}],
                        "usage": {"total_tokens": 12},
                    }
                ),
            )

        provider = OpenAiCompatProvider(
            provider_id="builtin_hymt3",
            base_url="http://127.0.0.1:18089/v1",
            model="Hy-MT3-1.8B",
            api_key=SecretString("local-secret"),
            prompt_style="single_line",
            max_concurrency=2,
            post_json=fake_post,
        )
        result = await provider.translate(_request("食堂", "レベル：1"))

        self.assertEqual(len(seen_messages), 2)
        self.assertEqual(seen_messages[0][0]["role"], "user")
        self.assertEqual(result.translated_blocks, ("Canteen", "Level: 1"))
        self.assertEqual(result.usage.unit, UsageUnit.TOKENS)
        self.assertEqual(result.usage.amount, 24)

    async def test_single_line_mode_cancels_sibling_tasks_on_failure(self) -> None:
        sibling_cancelled = False
        sibling_started = asyncio.Event()

        async def fake_post(
            _url: str, _headers: dict[str, str], body: dict[str, Any], _timeout: float
        ) -> tuple[int, str]:
            nonlocal sibling_cancelled
            prompt = body["messages"][0]["content"]
            if prompt.endswith("slow"):
                sibling_started.set()
                try:
                    await asyncio.sleep(5.0)
                except asyncio.CancelledError:
                    sibling_cancelled = True
                    raise
                return 200, '{"choices":[{"message":{"content":"ok"}}]}'
            await sibling_started.wait()
            return 503, "{}"

        provider = OpenAiCompatProvider(
            provider_id="builtin_hymt3",
            base_url="http://127.0.0.1:18089/v1",
            model="Hy-MT3-1.8B",
            prompt_style="single_line",
            max_concurrency=2,
            post_json=fake_post,
        )
        with self.assertRaises(ProviderError) as ctx:
            await provider.translate(_request("slow", "fail"))
        self.assertEqual(ctx.exception.code, "upstream_error")
        self.assertTrue(sibling_cancelled)

    async def test_translate_maps_http_errors_to_typed_codes(self) -> None:
        cases = [
            (401, "auth_failed"),
            (404, "model_not_found"),
            (429, "rate_limited"),
            (503, "upstream_error"),
        ]
        for status, expected_code in cases:

            async def fake_post(
                _url: str,
                _headers: dict[str, str],
                _body: dict[str, Any],
                _timeout: float,
                code: int = status,
            ) -> tuple[int, str]:
                return code, "{}"

            provider = OpenAiCompatProvider(
                provider_id="local_openai",
                base_url="http://127.0.0.1:11434/v1",
                model="qwen2.5:7b",
                post_json=fake_post,
            )
            with self.assertRaises(ProviderError) as ctx:
                await provider.translate(_request("テスト"))
            self.assertEqual(ctx.exception.code, expected_code)

    def test_settings_round_trip_never_writes_secrets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.json"
            settings = TranslationSettings(
                mode="cloud_byok",
                base_url="https://api.deepseek.com/v1",
                model="deepseek-chat",
                source_lang="ja",
                target_lang="en",
                stability_ms=300,
            )
            save_translation_settings(settings, path=path)
            loaded = load_translation_settings(path=path)
            self.assertEqual(loaded, settings)
            raw = path.read_text(encoding="utf-8")
            self.assertNotIn("api_key", raw)


if __name__ == "__main__":
    unittest.main()
