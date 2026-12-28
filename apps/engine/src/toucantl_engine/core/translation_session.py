# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Wesley Esquivel

"""Bounded async translation session with partial caching and newest-line priority."""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from toucantl_engine.core.devlog import dev_log
from toucantl_engine.core.errors import ProviderError
from toucantl_engine.core.prompt import PROMPT_VERSION
from toucantl_engine.core.text_cache import BoundedTextCache, normalize_text_key
from toucantl_engine.core.types import (
    LanguageCode,
    OcrBlock,
    SeqId,
    SessionId,
)
from toucantl_engine.providers import (
    TranslationProvider,
    TranslationRequest,
    TranslationResult,
    UsageReport,
    UsageUnit,
)

_RETRYABLE_CODES = frozenset({"timeout", "rate_limited", "network_error"})


@dataclass(frozen=True, slots=True)
class TranslationSessionConfig:
    """Active translation parameters; changing these invalidates in-flight work."""

    provider_id: str
    model: str
    source_lang: LanguageCode
    target_lang: LanguageCode
    stability_ms: int = 200
    max_retries: int = 1
    prompt_version: str = PROMPT_VERSION

    @property
    def cache_scope(self) -> str:
        return (
            f"{self.provider_id}|{self.model}|"
            f"{self.source_lang.value}->{self.target_lang.value}|{self.prompt_version}"
        )


@dataclass(frozen=True, slots=True)
class TranslatedBatch:
    """Aligned source OCR blocks and translated strings emitted to the overlay/UI."""

    session_id: SessionId
    seq_id: SeqId
    blocks: tuple[OcrBlock, ...]
    translated_texts: tuple[str, ...]
    usage: UsageReport


@dataclass(frozen=True, slots=True)
class _PendingWork:
    session_id: SessionId
    seq_id: SeqId
    fingerprint: str
    all_blocks: tuple[OcrBlock, ...]
    cached_hits: tuple[str | None, ...]
    miss_indices: tuple[int, ...]
    miss_blocks: tuple[OcrBlock, ...]


def blocks_fingerprint(blocks: Sequence[OcrBlock]) -> str:
    """Normalized structural key used for stability checks and duplicate suppression."""
    return "\x1f".join(normalize_text_key(b.text) for b in blocks)


def _texts_significantly_differ(old_fp: str, new_fp: str) -> bool:
    """Return True when `new_fp` is genuinely new text rather than minor 1-char OCR jitter."""
    a = old_fp.replace("\x1f", "")
    b = new_fp.replace("\x1f", "")
    if not a or not b:
        return True
    if a == b:
        return False

    shorter, longer = (a, b) if len(a) <= len(b) else (b, a)
    if longer.startswith(shorter) and len(shorter) / len(longer) >= 0.75:
        return False

    if len(shorter) < 2:
        return True

    grams_a = {a[i : i + 2] for i in range(len(a) - 1)}
    grams_b = {b[i : i + 2] for i in range(len(b) - 1)}
    union = len(grams_a | grams_b)
    if union == 0:
        return True
    return (len(grams_a & grams_b) / union) < 0.5


class TranslationSession:
    """Coordinates OCR blocks -> async debounce -> partial LRU cache -> TranslationProvider."""

    def __init__(
        self,
        *,
        provider: TranslationProvider | None,
        config: TranslationSessionConfig,
        on_translated: Callable[[TranslatedBatch], None],
        on_translating: Callable[[SessionId, SeqId], None] | None = None,
        on_error: Callable[[SessionId, str, str], None] | None = None,
        on_clear: Callable[[], None] | None = None,
        cache: BoundedTextCache | None = None,
        session_id: SessionId | None = None,
    ) -> None:
        self._provider = provider
        self._config = config
        self._on_translated = on_translated
        self._on_translating = on_translating
        self._on_error = on_error
        self._on_clear = on_clear
        self._cache = cache if cache is not None else BoundedTextCache(max_entries=256)

        self._session_id: SessionId = session_id if session_id is not None else SessionId(1)
        self._next_seq_id: int = 0
        self._last_displayed_seq_id: int = 0
        self._last_displayed_fp: str | None = None
        self._in_flight_fp: str | None = None

        self._candidate_fp: str | None = None
        self._debounce_task: asyncio.Task[None] | None = None

        self._pending: _PendingWork | None = None
        self._in_flight_task: asyncio.Task[TranslationResult] | None = None
        self._worker_task: asyncio.Task[None] | None = None

    @property
    def session_id(self) -> SessionId:
        return self._session_id

    @property
    def config(self) -> TranslationSessionConfig:
        return self._config

    @property
    def has_provider(self) -> bool:
        return self._provider is not None

    async def reconfigure(
        self,
        *,
        provider: TranslationProvider | None,
        config: TranslationSessionConfig,
        clear_cache: bool = False,
        session_id: SessionId | None = None,
    ) -> SessionId:
        """Swap provider/config, bump session generation, and cancel obsolete work."""
        self._provider = provider
        self._config = config
        self._session_id = (
            session_id if session_id is not None else SessionId(int(self._session_id) + 1)
        )
        self._last_displayed_seq_id = 0
        self._last_displayed_fp = None
        self._in_flight_fp = None
        self._candidate_fp = None
        self._pending = None
        if clear_cache:
            self._cache.clear()
        await self._cancel_active()
        return self._session_id

    async def invalidate_session(self, session_id: SessionId | None = None) -> SessionId:
        """Bump session generation and cancel obsolete work while preserving the LRU cache."""
        self._session_id = (
            session_id if session_id is not None else SessionId(int(self._session_id) + 1)
        )
        self._last_displayed_seq_id = 0
        self._last_displayed_fp = None
        self._in_flight_fp = None
        self._candidate_fp = None
        self._pending = None
        await self._cancel_active()
        return self._session_id

    async def cancel_all(self) -> None:
        """Cancel in-flight and queued translations without changing provider config."""
        self._pending = None
        self._in_flight_fp = None
        self._candidate_fp = None
        await self._cancel_active()

    def reset_tracking(self) -> None:
        """Clear duplicate/stability state (e.g., after a scene clear)."""
        self._cancel_debounce()
        self._candidate_fp = None
        self._last_displayed_fp = None

    async def submit_blocks(
        self,
        blocks: Sequence[OcrBlock],
        *,
        bypass_gates: bool = False,
    ) -> bool:
        """Submit OCR blocks for translation; returns True if dispatched immediately or cached."""
        block_tuple = tuple(blocks)
        fp = blocks_fingerprint(block_tuple) if block_tuple else ""
        if not block_tuple or not fp.replace("\x1f", ""):
            had_overlay = self._last_displayed_fp is not None
            await self.cancel_all()
            self._last_displayed_fp = None
            if had_overlay and self._on_clear is not None:
                dev_log("tl", "clear reason=empty_ocr")
                self._on_clear()
            return False

        if not bypass_gates:
            if fp == self._last_displayed_fp:
                # Transient OCR flicker snapped back to the displayed text — cancel debounce.
                if self._debounce_task is not None and not self._debounce_task.done():
                    dev_log("tl", "debounce_cancel reason=flicker_cancelled")
                self._cancel_debounce()
                self._candidate_fp = fp
                return False
            if fp == self._in_flight_fp:
                self._cancel_debounce()
                self._candidate_fp = fp
                return False

            if self._last_displayed_fp is not None and _texts_significantly_differ(
                self._last_displayed_fp, fp
            ):
                dev_log("tl", f"clear reason=new_dialogue blocks={len(block_tuple)}")
                self._last_displayed_fp = None
                if self._on_clear is not None:
                    self._on_clear()

            if self._config.stability_ms > 0:
                if (
                    fp == self._candidate_fp
                    and self._debounce_task is not None
                    and not self._debounce_task.done()
                ):
                    return False
                dev_log(
                    "tl",
                    f"debounce_start ms={self._config.stability_ms} blocks={len(block_tuple)}",
                )
                self._schedule_debounce(block_tuple, fp, self._config.stability_ms)
                return False

        self._cancel_debounce()
        self._candidate_fp = fp
        return self._dispatch_blocks(block_tuple, fp)

    def _schedule_debounce(
        self,
        block_tuple: tuple[OcrBlock, ...],
        fp: str,
        delay_ms: int,
    ) -> None:
        self._cancel_debounce()
        self._candidate_fp = fp
        session_id = self._session_id

        async def _fire() -> None:
            try:
                await asyncio.sleep(delay_ms / 1000.0)
            except asyncio.CancelledError:
                return
            if session_id != self._session_id or self._candidate_fp != fp:
                return
            self._debounce_task = None
            self._dispatch_blocks(block_tuple, fp)

        self._debounce_task = asyncio.create_task(_fire())

    def _cancel_debounce(self) -> None:
        if self._debounce_task is not None and not self._debounce_task.done():
            self._debounce_task.cancel()
        self._debounce_task = None

    def _dispatch_blocks(self, block_tuple: tuple[OcrBlock, ...], fp: str) -> bool:
        if self._provider is None:
            return False

        # Partial per-block cache lookup: resolve cached hits immediately and only send misses.
        scope = self._config.cache_scope
        cached_hits = tuple(self._cache.get(b.text, scope=scope) for b in block_tuple)
        miss_indices = tuple(idx for idx, hit in enumerate(cached_hits) if hit is None)

        if not miss_indices:
            seq_id = self._allocate_seq_id()
            resolved = tuple(hit for hit in cached_hits if hit is not None)
            self._pending = None
            if (
                self._in_flight_task is not None
                and not self._in_flight_task.done()
                and self._provider.capabilities.supports_cancellation
            ):
                self._in_flight_task.cancel()
            self._last_displayed_seq_id = int(seq_id)
            self._last_displayed_fp = fp
            dev_log("tl", f"cache_hit seq={int(seq_id)} hits={len(block_tuple)} misses=0")
            with contextlib.suppress(Exception):
                self._on_translated(
                    TranslatedBatch(
                        session_id=self._session_id,
                        seq_id=seq_id,
                        blocks=block_tuple,
                        translated_texts=resolved,
                        usage=UsageReport(unit=UsageUnit.UNAVAILABLE, amount=0, cache_hit=True),
                    )
                )
            return True

        seq_id = self._allocate_seq_id()
        miss_blocks = tuple(block_tuple[idx] for idx in miss_indices)
        hits_count = len(block_tuple) - len(miss_blocks)
        dev_log(
            "tl",
            f"dispatch seq={int(seq_id)} provider={self._config.provider_id} "
            f"hits={hits_count} misses={len(miss_blocks)}",
        )
        self._pending = _PendingWork(
            session_id=self._session_id,
            seq_id=seq_id,
            fingerprint=fp,
            all_blocks=block_tuple,
            cached_hits=cached_hits,
            miss_indices=miss_indices,
            miss_blocks=miss_blocks,
        )

        # Newest-line priority: cancel obsolete in-flight task when provider supports it.
        if (
            self._in_flight_task is not None
            and not self._in_flight_task.done()
            and self._provider.capabilities.supports_cancellation
        ):
            self._in_flight_task.cancel()

        self._ensure_worker()
        return True

    async def wait_idle(self) -> None:
        """Await any pending debounce timer and active translation work."""
        while True:
            debounce = self._debounce_task
            if debounce is not None and not debounce.done():
                with contextlib.suppress(asyncio.CancelledError):
                    await debounce
                continue
            worker = self._worker_task
            if worker is not None and not worker.done():
                await worker
                continue
            break

    def _allocate_seq_id(self) -> SeqId:
        self._next_seq_id += 1
        return SeqId(self._next_seq_id)

    def _ensure_worker(self) -> None:
        if self._worker_task is None or self._worker_task.done():
            self._worker_task = asyncio.create_task(self._drain_loop())

    async def _cancel_active(self) -> None:
        tasks: list[asyncio.Task[object]] = []
        if self._debounce_task is not None and not self._debounce_task.done():
            self._debounce_task.cancel()
            tasks.append(self._debounce_task)
        if self._in_flight_task is not None and not self._in_flight_task.done():
            self._in_flight_task.cancel()
            tasks.append(self._in_flight_task)
        if self._worker_task is not None and not self._worker_task.done():
            self._worker_task.cancel()
            tasks.append(self._worker_task)
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._debounce_task = None
        self._in_flight_task = None
        self._worker_task = None

    async def _drain_loop(self) -> None:
        while self._pending is not None:
            work = self._pending
            self._pending = None
            provider = self._provider
            config = self._config
            if provider is None or work.session_id != self._session_id:
                continue

            self._in_flight_fp = work.fingerprint
            if self._on_translating is not None:
                self._on_translating(work.session_id, work.seq_id)

            t0 = time.perf_counter()
            task = asyncio.create_task(
                self._translate_with_retry(
                    provider, config, work.session_id, work.seq_id, work.miss_blocks
                )
            )
            self._in_flight_task = task
            try:
                result = await task
            except asyncio.CancelledError:
                dev_log("tl", f"cancelled seq={int(work.seq_id)}")
                continue
            except ProviderError as exc:
                dev_log("tl", f"error seq={int(work.seq_id)} code={exc.code}")
                if (
                    work.session_id == self._session_id
                    and int(work.seq_id) > self._last_displayed_seq_id
                    and self._on_error is not None
                ):
                    self._on_error(work.session_id, exc.code, str(exc))
                continue
            except Exception as exc:
                dev_log("tl", f"error seq={int(work.seq_id)} code=provider_error")
                if (
                    work.session_id == self._session_id
                    and int(work.seq_id) > self._last_displayed_seq_id
                    and self._on_error is not None
                ):
                    self._on_error(work.session_id, "provider_error", str(exc))
                continue
            finally:
                if self._in_flight_task is task:
                    self._in_flight_task = None
                if self._in_flight_fp == work.fingerprint:
                    self._in_flight_fp = None

            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            dev_log(
                "tl",
                f"done seq={int(work.seq_id)} ms={elapsed_ms:.1f} "
                f"blocks={len(result.translated_blocks)}",
            )
            self._accept_result(result, config, work)

    async def _translate_with_retry(
        self,
        provider: TranslationProvider,
        config: TranslationSessionConfig,
        session_id: SessionId,
        seq_id: SeqId,
        blocks: tuple[OcrBlock, ...],
    ) -> TranslationResult:
        request = TranslationRequest(
            session_id=session_id,
            seq_id=seq_id,
            source_lang=config.source_lang,
            target_lang=config.target_lang,
            blocks=blocks,
        )
        attempts = max(1, config.max_retries + 1)
        last_error: ProviderError | None = None
        for attempt in range(attempts):
            try:
                return await provider.translate(request)
            except ProviderError as exc:
                last_error = exc
                if exc.code not in _RETRYABLE_CODES or attempt == attempts - 1:
                    raise
        assert last_error is not None
        raise last_error

    def _accept_result(
        self,
        result: TranslationResult,
        config: TranslationSessionConfig,
        work: _PendingWork,
    ) -> None:
        # Stale-response rejection: drop anything from an old session or older seq_id.
        if result.session_id != self._session_id:
            dev_log("tl", f"drop_stale seq={int(result.seq_id)} reason=old_session")
            return
        if int(result.seq_id) <= self._last_displayed_seq_id:
            dev_log("tl", f"drop_stale seq={int(result.seq_id)} reason=old_seq")
            return
        if len(result.translated_blocks) != len(work.miss_blocks):
            if self._on_error is not None:
                self._on_error(
                    self._session_id,
                    "malformed_response",
                    "translation output length did not match OCR blocks",
                )
            return

        scope = config.cache_scope
        merged = list(work.cached_hits)
        for miss_idx, block, translated in zip(
            work.miss_indices, work.miss_blocks, result.translated_blocks, strict=True
        ):
            self._cache.put(block.text, translated, scope=scope)
            merged[miss_idx] = translated

        resolved = tuple(t if t is not None else "" for t in merged)
        self._last_displayed_seq_id = int(result.seq_id)
        self._last_displayed_fp = work.fingerprint
        with contextlib.suppress(Exception):
            self._on_translated(
                TranslatedBatch(
                    session_id=result.session_id,
                    seq_id=result.seq_id,
                    blocks=work.all_blocks,
                    translated_texts=resolved,
                    usage=result.usage,
                )
            )
