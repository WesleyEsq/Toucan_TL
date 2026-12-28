# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Wesley Esquivel

"""Deterministic offline tests for TranslationSession ordering, stability, and caching."""

from __future__ import annotations

import asyncio
import unittest

from toucantl_engine.core.errors import ProviderError
from toucantl_engine.core.translation_session import (
    TranslatedBatch,
    TranslationSession,
    TranslationSessionConfig,
)
from toucantl_engine.core.types import (
    LanguageCode,
    NormalizedRect,
    OcrBlock,
    SeqId,
    SessionId,
    TextOrientation,
)
from toucantl_engine.providers import (
    ProviderCapabilities,
    TranslationRequest,
    TranslationResult,
    UsageReport,
    UsageUnit,
)


def _block(text: str) -> OcrBlock:
    return OcrBlock(
        text=text,
        bbox=NormalizedRect(0.1, 0.1, 0.5, 0.2),
        orientation=TextOrientation.HORIZONTAL,
    )


def _config(*, stability_ms: int = 0, max_retries: int = 1) -> TranslationSessionConfig:
    return TranslationSessionConfig(
        provider_id="fake",
        model="fake-1",
        source_lang=LanguageCode("ja"),
        target_lang=LanguageCode("en"),
        stability_ms=stability_ms,
        max_retries=max_retries,
    )


class _FakeProvider:
    def __init__(
        self,
        *,
        supports_cancellation: bool = True,
        gate: asyncio.Event | None = None,
        started: asyncio.Event | None = None,
        fail_times: int = 0,
        fail_code: str = "timeout",
        override_seq_id: int | None = None,
    ) -> None:
        self.capabilities = ProviderCapabilities(
            id="fake",
            supports_context=False,
            supports_vision=False,
            supports_streaming=False,
            supports_cancellation=supports_cancellation,
            usage_unit=UsageUnit.TOKENS,
        )
        self.calls: list[TranslationRequest] = []
        self.cancelled: list[int] = []
        self._gate = gate
        self._started = started
        self._fail_times = fail_times
        self._fail_code = fail_code
        self._override_seq_id = override_seq_id

    async def translate(self, request: TranslationRequest) -> TranslationResult:
        self.calls.append(request)
        if self._started is not None:
            self._started.set()
        if self._fail_times > 0:
            self._fail_times -= 1
            raise ProviderError("transient failure", code=self._fail_code)
        if self._gate is not None:
            try:
                await self._gate.wait()
            except asyncio.CancelledError:
                self.cancelled.append(int(request.seq_id))
                raise
        seq_id = (
            SeqId(self._override_seq_id) if self._override_seq_id is not None else request.seq_id
        )
        return TranslationResult(
            session_id=request.session_id,
            seq_id=seq_id,
            translated_blocks=tuple(f"EN:{b.text}" for b in request.blocks),
            usage=UsageReport(unit=UsageUnit.TOKENS, amount=10),
        )


class TranslationSessionTest(unittest.IsolatedAsyncioTestCase):
    async def test_async_debounce_fires_after_typewriter_stops_without_extra_frames(self) -> None:
        provider = _FakeProvider()
        outputs: list[TranslatedBatch] = []
        session = TranslationSession(
            provider=provider,
            config=_config(stability_ms=40),
            on_translated=outputs.append,
        )

        # Simulate VN typewriter streaming text; timer resets on each partial update.
        self.assertFalse(await session.submit_blocks([_block("こ")]))
        await asyncio.sleep(0.015)
        self.assertFalse(await session.submit_blocks([_block("こん")]))
        await asyncio.sleep(0.015)
        self.assertFalse(await session.submit_blocks([_block("こんにちは")]))

        # No further frames arrive (FrameGate skips static frames); debounce still fires once.
        await session.wait_idle()

        self.assertEqual(len(provider.calls), 1)
        self.assertEqual(len(outputs), 1)
        self.assertEqual(outputs[0].translated_texts, ("EN:こんにちは",))

        # Exact duplicate (ignoring quote/whitespace noise) is suppressed.
        self.assertFalse(await session.submit_blocks([_block("「こんにちは」")]))
        await session.wait_idle()
        self.assertEqual(len(provider.calls), 1)

    async def test_empty_blocks_cancels_debounce_and_clears_overlay(self) -> None:
        provider = _FakeProvider()
        outputs: list[TranslatedBatch] = []
        clears = 0

        def on_clear() -> None:
            nonlocal clears
            clears += 1

        session = TranslationSession(
            provider=provider,
            config=_config(stability_ms=40),
            on_translated=outputs.append,
            on_clear=on_clear,
        )

        await session.submit_blocks([_block("「えっ…どういうこと？」")])
        await session.wait_idle()
        self.assertEqual(len(outputs), 1)
        self.assertEqual(clears, 0)

        # Dialogue box closes -> empty OCR cancels work and clears overlay immediately.
        await session.submit_blocks([])
        await session.wait_idle()
        self.assertEqual(clears, 1)

    async def test_new_dialogue_clears_stale_overlay_while_minor_flicker_does_not(self) -> None:
        provider = _FakeProvider()
        outputs: list[TranslatedBatch] = []
        clears = 0

        def on_clear() -> None:
            nonlocal clears
            clears += 1

        session = TranslationSession(
            provider=provider,
            config=_config(stability_ms=50),
            on_translated=outputs.append,
            on_clear=on_clear,
        )

        await session.submit_blocks([_block("うううっ……だって、しょうがないじゃない")])
        await session.wait_idle()
        self.assertEqual(len(outputs), 1)
        self.assertEqual(clears, 0)

        # Transient 1-char OCR flicker followed by snapping back must NOT clear or re-translate.
        await session.submit_blocks([_block("うううっ……だって、しょうがないじゃない！")])
        await asyncio.sleep(0.01)
        await session.submit_blocks([_block("うううっ……だって、しょうがないじゃない")])
        await session.wait_idle()
        self.assertEqual(clears, 0)
        self.assertEqual(len(provider.calls), 1)

        # Genuinely different dialogue clears stale overlay immediately before translating.
        await session.submit_blocks([_block("立つ場所で手を繋いだら真っ赤になっていたはずだもの")])
        self.assertEqual(clears, 1)
        await session.wait_idle()
        self.assertEqual(len(outputs), 2)
        self.assertEqual(
            outputs[1].translated_texts,
            ("EN:立つ場所で手を繋いだら真っ赤になっていたはずだもの",),
        )

    async def test_newest_line_priority_cancels_obsolete_and_drops_middle(self) -> None:
        gate = asyncio.Event()
        started = asyncio.Event()
        provider = _FakeProvider(supports_cancellation=True, gate=gate, started=started)
        outputs: list[TranslatedBatch] = []
        session = TranslationSession(
            provider=provider,
            config=_config(),
            on_translated=outputs.append,
        )

        await session.submit_blocks([_block("line1")])
        await started.wait()
        await session.submit_blocks([_block("line2")])
        await session.submit_blocks([_block("line3")])
        gate.set()
        await session.wait_idle()

        self.assertEqual(provider.cancelled, [1])
        self.assertEqual([b.text for b in provider.calls[-1].blocks], ["line3"])
        self.assertEqual(len(outputs), 1)
        self.assertEqual(outputs[0].translated_texts, ("EN:line3",))

    async def test_reconfigure_bumps_session_and_rejects_old_responses(self) -> None:
        gate = asyncio.Event()
        old_provider = _FakeProvider(gate=gate)
        new_provider = _FakeProvider()
        outputs: list[TranslatedBatch] = []
        session = TranslationSession(
            provider=old_provider,
            config=_config(),
            on_translated=outputs.append,
        )

        first_session = session.session_id
        await session.submit_blocks([_block("old")])
        await asyncio.sleep(0)

        next_session = await session.reconfigure(provider=new_provider, config=_config())
        self.assertGreater(int(next_session), int(first_session))
        gate.set()

        await session.submit_blocks([_block("new")])
        await session.wait_idle()

        self.assertEqual(len(outputs), 1)
        self.assertEqual(outputs[0].session_id, SessionId(int(next_session)))
        self.assertEqual(outputs[0].translated_texts, ("EN:new",))

    async def test_cache_serves_revisited_blocks_without_calling_provider(self) -> None:
        provider = _FakeProvider()
        outputs: list[TranslatedBatch] = []
        session = TranslationSession(
            provider=provider,
            config=_config(),
            on_translated=outputs.append,
        )

        await session.submit_blocks([_block("こんにちは")])
        await session.wait_idle()
        await session.submit_blocks([_block("さようなら")])
        await session.wait_idle()
        await session.submit_blocks([_block("こんにちは")])

        self.assertEqual(len(provider.calls), 2)
        self.assertEqual(len(outputs), 3)
        self.assertTrue(outputs[2].usage.cache_hit)

    async def test_partial_cache_hit_sends_only_uncached_blocks_and_preserves_order(self) -> None:
        provider = _FakeProvider()
        outputs: list[TranslatedBatch] = []
        session = TranslationSession(
            provider=provider,
            config=_config(),
            on_translated=outputs.append,
        )

        # First screen caches menu items A and B.
        await session.submit_blocks([_block("アイテム"), _block("装備")])
        await session.wait_idle()

        # Second screen keeps A and B but inserts a new description C in the middle.
        await session.submit_blocks([_block("アイテム"), _block("回復薬"), _block("装備")])
        await session.wait_idle()

        self.assertEqual(len(provider.calls), 2)
        self.assertEqual([b.text for b in provider.calls[1].blocks], ["回復薬"])
        self.assertEqual(
            outputs[1].translated_texts,
            ("EN:アイテム", "EN:回復薬", "EN:装備"),
        )

    async def test_bounded_retry_recovers_from_transient_timeout(self) -> None:
        provider = _FakeProvider(fail_times=1, fail_code="timeout")
        outputs: list[TranslatedBatch] = []
        errors: list[tuple[str, str]] = []
        session = TranslationSession(
            provider=provider,
            config=_config(max_retries=1),
            on_translated=outputs.append,
            on_error=lambda _sid, code, msg: errors.append((code, msg)),
        )

        await session.submit_blocks([_block("おはよう")])
        await session.wait_idle()

        self.assertEqual(len(provider.calls), 2)
        self.assertEqual(errors, [])
        self.assertEqual(outputs[0].translated_texts, ("EN:おはよう",))

    async def test_non_retryable_error_stops_and_reports_once(self) -> None:
        provider = _FakeProvider(fail_times=3, fail_code="auth_failed")
        errors: list[tuple[str, str]] = []
        session = TranslationSession(
            provider=provider,
            config=_config(max_retries=2),
            on_translated=lambda _b: None,
            on_error=lambda _sid, code, msg: errors.append((code, msg)),
        )

        await session.submit_blocks([_block("テスト")])
        await session.wait_idle()

        self.assertEqual(len(provider.calls), 1)
        self.assertEqual(errors[0][0], "auth_failed")

    async def test_stale_seq_id_response_is_rejected(self) -> None:
        provider = _FakeProvider(override_seq_id=1)
        outputs: list[TranslatedBatch] = []
        session = TranslationSession(
            provider=provider,
            config=_config(),
            on_translated=outputs.append,
        )

        await session.submit_blocks([_block("first")])
        await session.wait_idle()
        await session.submit_blocks([_block("second")])
        await session.wait_idle()

        # Second response carried stale seq_id=1 and must be ignored.
        self.assertEqual(len(outputs), 1)
        self.assertEqual(outputs[0].translated_texts, ("EN:first",))

    async def test_full_cache_hit_cancels_obsolete_in_flight_request(self) -> None:
        gate = asyncio.Event()
        started = asyncio.Event()
        provider = _FakeProvider(supports_cancellation=True, gate=gate, started=started)
        outputs: list[TranslatedBatch] = []
        session = TranslationSession(
            provider=provider,
            config=_config(),
            on_translated=outputs.append,
        )

        # Populate cache for "cached".
        gate.set()
        await session.submit_blocks([_block("cached")])
        await session.wait_idle()
        self.assertEqual(len(outputs), 1)

        # Start slow in-flight translation for "slow".
        gate.clear()
        started.clear()
        await session.submit_blocks([_block("slow")])
        await started.wait()

        # Revert to "cached": must display immediately AND cancel "slow".
        await session.submit_blocks([_block("cached")])
        gate.set()
        await session.wait_idle()

        self.assertEqual(provider.cancelled, [2])
        self.assertEqual(len(outputs), 2)
        self.assertEqual(outputs[-1].translated_texts, ("EN:cached",))

    async def test_superseded_in_flight_error_is_suppressed_after_newer_cache_hit(self) -> None:
        gate = asyncio.Event()
        started = asyncio.Event()

        class _NonCancelErrorProvider(_FakeProvider):
            async def translate(self, request: TranslationRequest) -> TranslationResult:
                self.calls.append(request)
                if self._started is not None:
                    self._started.set()
                if request.blocks[0].text == "slow_fail":
                    await gate.wait()
                    raise ProviderError("late failure", code="timeout")
                return TranslationResult(
                    session_id=request.session_id,
                    seq_id=request.seq_id,
                    translated_blocks=tuple(f"EN:{b.text}" for b in request.blocks),
                    usage=UsageReport(unit=UsageUnit.TOKENS, amount=5),
                )

        provider = _NonCancelErrorProvider(supports_cancellation=False, started=started)
        outputs: list[TranslatedBatch] = []
        errors: list[tuple[str, str]] = []
        session = TranslationSession(
            provider=provider,
            config=_config(max_retries=0),
            on_translated=outputs.append,
            on_error=lambda _sid, code, msg: errors.append((code, msg)),
        )

        await session.submit_blocks([_block("cached")])
        await session.wait_idle()

        started.clear()
        await session.submit_blocks([_block("slow_fail")])
        await started.wait()

        # Cache hit displays seq_id=3 while seq_id=2 is still running.
        await session.submit_blocks([_block("cached")])
        gate.set()
        await session.wait_idle()

        self.assertEqual(errors, [])
        self.assertEqual(outputs[-1].translated_texts, ("EN:cached",))


if __name__ == "__main__":
    unittest.main()
