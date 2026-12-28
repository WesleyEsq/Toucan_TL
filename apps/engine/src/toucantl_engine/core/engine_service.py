# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Wesley Esquivel

"""Engine application service owning warm OCR, provider lifecycle, and watch orchestration."""

from __future__ import annotations

import asyncio
import os
import sys
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from toucantl_engine import __version__
from toucantl_engine.core.devlog import dev_log
from toucantl_engine.core.errors import EngineError, ProviderError, StorageError
from toucantl_engine.core.frame_gate import FrameGate, FrameGateConfig
from toucantl_engine.core.translation_session import (
    TranslatedBatch,
    TranslationSession,
    TranslationSessionConfig,
)
from toucantl_engine.core.types import (
    CaptureFrame,
    CaptureTarget,
    ErrorState,
    IdleState,
    LanguageCode,
    NormalizedRect,
    OcrBlock,
    PausedState,
    SecretString,
    SeqId,
    SessionId,
    SessionState,
    TranslatingState,
    WaitingPermissionState,
    WatchingState,
    serialize_session_state,
)
from toucantl_engine.core.watch_loop import LatestFrameSlot, WatchCoordinator
from toucantl_engine.providers import TranslationProvider
from toucantl_engine.providers.llama_sidecar import LlamaServerConfig, LlamaServerSidecar
from toucantl_engine.providers.openai_compat import OpenAiCompatProvider, is_loopback_url
from toucantl_engine.storage import SecretStore
from toucantl_engine.storage.downloader import (
    HYMT3_FILENAME,
    default_hymt3_dir,
    default_llama_runtime_dir,
    download_hymt3_pack,
    find_llama_server_binary,
    is_local_hymt3_installed,
)
from toucantl_engine.storage.secrets import (
    API_KEY_ACCOUNT,
    DEFAULT_KEYRING_SERVICE,
    KeyringSecretStore,
)
from toucantl_engine.storage.settings import (
    DEFAULT_CLOUD_BASE_URL,
    DEFAULT_LOCAL_BASE_URL,
    TranslationSettings,
    load_translation_settings,
    save_translation_settings,
)

EventSink = Callable[[str, dict[str, Any]], None]


def _noop_emit(_event: str, _payload: dict[str, Any]) -> None:
    pass


@dataclass
class EngineStatus:
    """Runtime status snapshot reported to the Tauri shell."""

    version: str
    python_version: str
    session_id: SessionId
    session_state: SessionState
    ocr_backend: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "python_version": self.python_version,
            "session_id": int(self.session_id),
            "session_state": serialize_session_state(self.session_state),
            "ocr_backend": self.ocr_backend,
        }


class EngineService:
    """Coordinates warm OCR models, active TranslationProvider, settings, and live watch."""

    def __init__(
        self,
        *,
        emit_event: EventSink | None = None,
        secret_store: SecretStore | None = None,
        settings_path: Path | None = None,
        ocr_factory: Callable[[LanguageCode], Any] | None = None,
        stream_factory: Callable[[int], Any] | None = None,
    ) -> None:
        self._session_id: SessionId = SessionId(1)
        self._session_state: SessionState = IdleState()
        self._ocr_backend: str = "not_configured"
        self._emit_event: EventSink = emit_event if emit_event is not None else _noop_emit
        self._secret_store: SecretStore = (
            secret_store if secret_store is not None else KeyringSecretStore()
        )
        self._settings_path = settings_path
        self._ocr_factory = ocr_factory
        self._stream_factory = stream_factory
        self._settings: TranslationSettings = load_translation_settings(settings_path)
        self._provider: TranslationProvider | None = None
        self._llama_sidecar: LlamaServerSidecar | None = None
        self._llama_backend_running: str | None = None
        self._translation_session: TranslationSession | None = None
        self._download_cancel: asyncio.Event | None = None
        self._download_task: asyncio.Task[None] | None = None

        self._watch_stop: asyncio.Event | None = None
        self._watch_tasks: list[asyncio.Task[None]] = []
        self._active_stream: Any = None
        self._active_coordinator: WatchCoordinator | None = None
        self._crop_rect: NormalizedRect | None = None
        self._ocr_engine: Any = None
        self._ocr_lang: str | None = None
        self._last_ocr_size: list[int] = [0, 0]
        dev_log(
            "engine",
            f"startup pid={os.getpid()} version={__version__} mode={self._settings.mode} "
            f"src={self._settings.source_lang} dst={self._settings.target_lang} "
            f"stability_ms={self._settings.stability_ms} backend={self._settings.llama_backend}",
        )

    def status_snapshot(self) -> EngineStatus:
        py = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
        return EngineStatus(
            version=__version__,
            python_version=py,
            session_id=self._session_id,
            session_state=self._session_state,
            ocr_backend=self._ocr_backend,
        )

    def translation_config_payload(self) -> dict[str, Any]:
        payload = self._settings.to_dict()
        installed_backends = {
            "cpu": is_local_hymt3_installed("cpu"),
            "vulkan": is_local_hymt3_installed("vulkan"),
        }
        payload["has_api_key"] = self._has_api_key()
        payload["hymt3_installed"] = installed_backends[self._settings.llama_backend]
        payload["hymt3_installed_backends"] = installed_backends
        payload["downloading"] = self._download_task is not None and not self._download_task.done()
        return payload

    def _bump_session_id(self) -> SessionId:
        self._session_id = SessionId(int(self._session_id) + 1)
        return self._session_id

    def _create_ocr_engine(self, language: LanguageCode) -> Any:
        if self._ocr_factory is not None:
            return self._ocr_factory(language)
        from toucantl_engine.ocr.rapidocr_backend import RapidOcrEngine

        return RapidOcrEngine(language)

    def _create_capture_stream(self, fps: int) -> Any:
        if self._stream_factory is not None:
            return self._stream_factory(fps)
        from toucantl_engine.capture.wayland_portal import WaylandPortalStream

        return WaylandPortalStream(fps=fps)

    def _has_api_key(self) -> bool:
        try:
            secret = self._secret_store.get_secret(DEFAULT_KEYRING_SERVICE, API_KEY_ACCOUNT)
        except StorageError:
            return False
        return secret is not None

    def _set_state(self, state: SessionState) -> None:
        self._session_state = state
        self._emit_event(
            "session_updated",
            {
                "session_id": int(self._session_id),
                "session_state": serialize_session_state(state),
            },
        )

    def _session_config(
        self, settings: TranslationSettings, *, source_lang: LanguageCode | None = None
    ) -> TranslationSessionConfig:
        # Local loopback servers (including built-in llama-server) fail fast with 0 retries.
        is_local = settings.mode == "builtin_hymt3" or is_loopback_url(settings.base_url)
        model_label = "Hy-MT3-1.8B" if settings.mode == "builtin_hymt3" else settings.model
        return TranslationSessionConfig(
            provider_id=settings.mode,
            model=model_label,
            source_lang=(
                source_lang if source_lang is not None else LanguageCode(settings.source_lang)
            ),
            target_lang=LanguageCode(settings.target_lang),
            stability_ms=settings.stability_ms,
            max_retries=0 if is_local else 1,
        )

    async def _build_provider(
        self,
        settings: TranslationSettings,
        *,
        override_api_key: SecretString | None = None,
    ) -> TranslationProvider | None:
        if settings.mode == "ocr_only":
            return None

        if settings.mode == "builtin_hymt3":
            if not is_local_hymt3_installed(settings.llama_backend):
                # Allow saving mode selection before downloading; watch will prompt/error cleanly.
                return None
            if (
                self._llama_sidecar is None
                or not self._llama_sidecar.is_running
                or self._llama_backend_running != settings.llama_backend
            ):
                binary = find_llama_server_binary(default_llama_runtime_dir(settings.llama_backend))
                model_path = default_hymt3_dir() / HYMT3_FILENAME
                if binary is None or not model_path.is_file():
                    raise ProviderError(
                        "Built-in Hy-MT3-1.8B pack is not downloaded yet.",
                        code="model_missing",
                    )
                await self._stop_llama_sidecar()
                sidecar = LlamaServerSidecar(
                    LlamaServerConfig(
                        binary_path=binary,
                        model_path=model_path,
                        backend=settings.llama_backend,
                        parallel=2,
                    )
                )
                base_url, token = await sidecar.start()
                self._llama_sidecar = sidecar
                self._llama_backend_running = settings.llama_backend
            else:
                base_url = self._llama_sidecar.base_url
                token = self._llama_sidecar.api_key
            return OpenAiCompatProvider(
                provider_id="builtin_hymt3",
                base_url=base_url,
                model="Hy-MT3-1.8B",
                api_key=token,
                timeout_s=30.0,
                prompt_style="single_line",
                max_concurrency=2,
            )

        api_key: SecretString | None = None
        if settings.mode == "cloud_byok":
            api_key = (
                override_api_key
                if override_api_key is not None
                else self._secret_store.get_secret(DEFAULT_KEYRING_SERVICE, API_KEY_ACCOUNT)
            )
            if api_key is None:
                raise ProviderError(
                    "Cloud BYOK mode requires an API key saved in your OS keyring.",
                    code="missing_api_key",
                )
        return OpenAiCompatProvider(
            provider_id=settings.mode,
            base_url=settings.base_url,
            model=settings.model,
            api_key=api_key,
        )

    async def _stop_llama_sidecar(self) -> None:
        sidecar = self._llama_sidecar
        self._llama_sidecar = None
        self._llama_backend_running = None
        if sidecar is not None:
            await sidecar.stop()

    async def _close_provider(self) -> None:
        if isinstance(self._provider, OpenAiCompatProvider):
            await self._provider.aclose()
        self._provider = None

    def _emit_overlay_blocks(
        self,
        blocks: list[OcrBlock] | tuple[OcrBlock, ...],
        translated_texts: tuple[str, ...] | None = None,
        *,
        usage: dict[str, Any] | None = None,
    ) -> None:
        payload: dict[str, Any] = {
            "session_id": int(self._session_id),
            "data_boundary": self._settings.data_boundary,
            "blocks": [
                {
                    "id": f"b-{int(self._session_id)}-{idx}",
                    "text": translated_texts[idx] if translated_texts is not None else b.text,
                    "source_text": b.text,
                    "bbox": b.bbox.to_dict(),
                    "orientation": b.orientation.value,
                    "backdrop_hex": b.backdrop_hex or "#1c1d21",
                }
                for idx, b in enumerate(blocks)
            ],
        }
        if usage is not None:
            payload["usage"] = usage
        if self._last_ocr_size[0] > 0 and self._last_ocr_size[1] > 0:
            payload["frame_width"] = self._last_ocr_size[0]
            payload["frame_height"] = self._last_ocr_size[1]
        self._emit_event("overlay_blocks_ready", payload)

    def _emit_clear_overlay(self) -> None:
        self._emit_overlay_blocks([])

    def _ensure_translation_session(self) -> TranslationSession:
        if self._translation_session is None:

            def on_translated(batch: TranslatedBatch) -> None:
                self._emit_overlay_blocks(
                    batch.blocks,
                    batch.translated_texts,
                    usage={
                        "unit": batch.usage.unit.value,
                        "amount": batch.usage.amount,
                        "cache_hit": batch.usage.cache_hit,
                    },
                )
                if self._watch_stop is not None and not self._watch_stop.is_set():
                    self._set_state(WatchingState())

            def on_translating(_sid: SessionId, seq_id: SeqId) -> None:
                if self._watch_stop is not None and not self._watch_stop.is_set():
                    self._set_state(TranslatingState(seq_id=int(seq_id)))

            def on_error(_sid: SessionId, code: str, message: str) -> None:
                self._set_state(ErrorState(code=code, message=message))

            self._translation_session = TranslationSession(
                provider=self._provider,
                config=self._session_config(self._settings),
                on_translated=on_translated,
                on_translating=on_translating,
                on_error=on_error,
                on_clear=self._emit_clear_overlay,
                session_id=self._session_id,
            )
        return self._translation_session

    async def set_translation_config(self, params: dict[str, Any]) -> dict[str, Any]:
        raw_mode = str(params.get("mode", self._settings.mode))
        if raw_mode not in {"builtin_hymt3", "ocr_only", "local_openai", "cloud_byok"}:
            raise ProviderError(f"unsupported translation mode: {raw_mode}", code="invalid_mode")

        raw_backend = str(params.get("llama_backend", self._settings.llama_backend))
        if raw_backend not in {"cpu", "vulkan"}:
            raw_backend = "cpu"

        default_url = DEFAULT_CLOUD_BASE_URL if raw_mode == "cloud_byok" else DEFAULT_LOCAL_BASE_URL
        base_url = str(params.get("base_url", self._settings.base_url)).strip() or default_url
        model = str(params.get("model", self._settings.model)).strip()
        source_lang = str(params.get("source_lang", self._settings.source_lang)).strip() or "ja"
        target_lang = str(params.get("target_lang", self._settings.target_lang)).strip() or "en"
        raw_stability = params.get("stability_ms", self._settings.stability_ms)
        stability_ms = (
            max(0, min(2000, int(raw_stability)))
            if isinstance(raw_stability, (int, float)) and not isinstance(raw_stability, bool)
            else self._settings.stability_ms
        )

        # Validate language codes and candidate provider before mutating secrets or running sidecar.
        LanguageCode(source_lang)
        LanguageCode(target_lang)

        raw_key = params.get("api_key")
        submitted_key = (
            SecretString(raw_key.strip()) if isinstance(raw_key, str) and raw_key.strip() else None
        )

        next_settings = TranslationSettings(
            mode=raw_mode,  # type: ignore[arg-type]
            base_url=base_url,
            model=model or self._settings.model,
            source_lang=source_lang,
            target_lang=target_lang,
            stability_ms=stability_ms,
            llama_backend=raw_backend,  # type: ignore[arg-type]
        )
        next_provider = await self._build_provider(next_settings, override_api_key=submitted_key)

        if submitted_key is not None:
            self._secret_store.set_secret(
                DEFAULT_KEYRING_SERVICE,
                API_KEY_ACCOUNT,
                submitted_key,
            )

        if next_settings.mode != "builtin_hymt3":
            await self._stop_llama_sidecar()

        await self._close_provider()
        self._settings = next_settings
        self._provider = next_provider
        save_translation_settings(next_settings, self._settings_path)

        next_sid = self._bump_session_id()
        session = self._ensure_translation_session()
        await session.reconfigure(
            provider=next_provider,
            config=self._session_config(next_settings),
            session_id=next_sid,
        )

        payload = self.translation_config_payload()
        self._emit_event("translation_config_updated", payload)
        return payload

    async def download_hymt3(self, params: dict[str, Any]) -> dict[str, Any]:
        if self._download_task is not None and not self._download_task.done():
            return {"started": False, "already_running": True}

        raw_backend = str(params.get("llama_backend", self._settings.llama_backend))
        backend = "vulkan" if raw_backend == "vulkan" else "cpu"
        cancel = asyncio.Event()
        self._download_cancel = cancel
        last_emit = [0.0]

        def on_progress(stage: str, done: int, total: int) -> None:
            loop = asyncio.get_running_loop()
            now = loop.time()
            # Throttle IPC updates (~10/sec) while always emitting completion.
            if total and done < total and (now - last_emit[0]) < 0.1:
                return
            last_emit[0] = now
            self._emit_event(
                "hymt3_download_progress",
                {
                    "stage": stage,
                    "backend": backend,
                    "done_bytes": done,
                    "total_bytes": total,
                    "done": False,
                    "error": None,
                },
            )

        async def _runner() -> None:
            try:
                await download_hymt3_pack(
                    backend=backend,  # type: ignore[arg-type]
                    on_progress=on_progress,
                    cancel_event=cancel,
                )
                self._emit_event(
                    "hymt3_download_progress",
                    {
                        "stage": "complete",
                        "backend": backend,
                        "done_bytes": 0,
                        "total_bytes": 0,
                        "done": True,
                        "error": None,
                    },
                )
            except EngineError as exc:
                self._emit_event(
                    "hymt3_download_progress",
                    {
                        "stage": "error",
                        "backend": backend,
                        "done_bytes": 0,
                        "total_bytes": 0,
                        "done": True,
                        "error": str(exc),
                    },
                )
            finally:
                self._download_cancel = None
                self._emit_event("translation_config_updated", self.translation_config_payload())

        self._download_task = asyncio.create_task(_runner())
        self._emit_event("translation_config_updated", self.translation_config_payload())
        return {"started": True, "backend": backend}

    async def cancel_hymt3_download(self) -> dict[str, Any]:
        if self._download_cancel is not None:
            self._download_cancel.set()
            return {"cancelling": True}
        return {"cancelling": False}

    async def clear_translation_key(self) -> dict[str, Any]:
        self._secret_store.delete_secret(DEFAULT_KEYRING_SERVICE, API_KEY_ACCOUNT)
        if self._settings.mode == "cloud_byok":
            await self._close_provider()
            self._settings = replace(self._settings, mode="ocr_only")
            save_translation_settings(self._settings, self._settings_path)
            next_sid = self._bump_session_id()
            session = self._ensure_translation_session()
            await session.reconfigure(
                provider=None,
                config=self._session_config(self._settings),
                session_id=next_sid,
            )
        payload = self.translation_config_payload()
        self._emit_event("translation_config_updated", payload)
        return payload

    async def set_crop_region(self, params: dict[str, Any]) -> dict[str, Any]:
        """Update or clear the active normalized capture crop region `[0.0, 1.0]`."""
        raw_rect = params.get("rect")
        if raw_rect is None:
            self._crop_rect = None
        elif isinstance(raw_rect, dict):
            try:
                self._crop_rect = NormalizedRect(
                    x=float(raw_rect["x"]),
                    y=float(raw_rect["y"]),
                    width=float(raw_rect["width"]),
                    height=float(raw_rect["height"]),
                )
            except (KeyError, TypeError, ValueError) as exc:
                raise EngineError(f"invalid crop region: {exc}", code="invalid_crop_rect") from exc
        else:
            raise EngineError("crop region must be an object or null", code="invalid_crop_rect")

        # Immediately invalidate stale boxes and force the next frame to OCR the new region.
        if self._crop_rect is None:
            dev_log("engine", "crop cleared (full source)")
        else:
            r = self._crop_rect
            dev_log(
                "engine",
                f"crop set x={r.x:.3f} y={r.y:.3f} w={r.width:.3f} h={r.height:.3f}",
            )
        next_sid = self._bump_session_id()
        if self._active_coordinator is not None:
            self._active_coordinator.reset()
        if self._translation_session is not None:
            await self._translation_session.invalidate_session(next_sid)
        if self._watch_stop is not None and not self._watch_stop.is_set():
            self._emit_event(
                "overlay_blocks_ready",
                {
                    "session_id": int(self._session_id),
                    "data_boundary": self._settings.data_boundary,
                    "blocks": [],
                },
            )
        return {"crop_rect": self._crop_rect.to_dict() if self._crop_rect is not None else None}

    async def start_watch(self, params: dict[str, Any]) -> dict[str, Any]:
        await self.stop_watch(reason="restarting")

        lang_str = str(params.get("lang", self._settings.source_lang))
        fps = int(params.get("fps", 10))
        language = LanguageCode(lang_str)
        next_sid = self._bump_session_id()

        if self._settings.mode != "ocr_only" and self._provider is None:
            self._provider = await self._build_provider(self._settings)
        if self._settings.mode == "builtin_hymt3" and self._provider is None:
            raise ProviderError(
                "Built-in Hy-MT3-1.8B is not downloaded yet. Open Translate to download it.",
                code="model_missing",
            )

        session = self._ensure_translation_session()
        await session.reconfigure(
            provider=self._provider,
            config=self._session_config(self._settings, source_lang=language),
            session_id=next_sid,
        )

        target_lang_key = language.value.lower()
        if self._ocr_engine is None or self._ocr_lang != target_lang_key:
            # Release previous ONNX sessions before loading the new language model.
            self._ocr_engine = None
            self._ocr_lang = None
            self._ocr_engine = await asyncio.to_thread(self._create_ocr_engine, language)
            self._ocr_lang = target_lang_key
            self._ocr_backend = self._ocr_engine.capabilities.id

        engine = self._ocr_engine
        slot = LatestFrameSlot()
        stop_event = asyncio.Event()
        self._watch_stop = stop_event
        stream = self._create_capture_stream(fps)
        self._active_stream = stream
        self._last_ocr_size = [0, 0]

        self._set_state(WaitingPermissionState())
        loop = asyncio.get_running_loop()

        def run_ocr(frame: CaptureFrame) -> list[OcrBlock]:
            return engine.recognize_frame(frame)

        def emit_blocks(blocks: list[OcrBlock]) -> None:
            if stop_event.is_set():
                return
            if self._settings.mode == "ocr_only" or self._provider is None:
                self._emit_overlay_blocks(blocks)
                return
            loop.create_task(session.submit_blocks(blocks))

        def emit_clear() -> None:
            session.reset_tracking()
            loop.create_task(session.cancel_all())
            self._emit_clear_overlay()

        coordinator = WatchCoordinator(
            gate=FrameGate(FrameGateConfig()),
            run_ocr=run_ocr,
            on_blocks=emit_blocks,
            on_clear=emit_clear,
            get_crop=lambda: self._crop_rect,
        )
        self._active_coordinator = coordinator

        saw_first_frame = False

        def on_frame(frame: CaptureFrame) -> None:
            nonlocal saw_first_frame
            if stop_event.is_set():
                return
            self._last_ocr_size[0] = frame.width
            self._last_ocr_size[1] = frame.height
            if not saw_first_frame:
                saw_first_frame = True
                self._set_state(WatchingState())
            slot.put(frame)

        def on_target(target: CaptureTarget) -> None:
            self._emit_event(
                "capture_source_ready",
                {"session_id": int(self._session_id), "target": target.to_dict()},
            )

        async def run_stream() -> None:
            try:
                await stream.open_and_stream(
                    on_frame=on_frame,
                    stop_event=stop_event,
                    on_target=on_target,
                )
                if not stop_event.is_set():
                    self._set_state(PausedState(reason="stream_closed"))
            except EngineError as exc:
                self._set_state(ErrorState(code=exc.code, message=str(exc)))
            except Exception as exc:
                self._set_state(ErrorState(code="stream_error", message=str(exc)))
            finally:
                stop_event.set()
                session.reset_tracking()
                await session.cancel_all()
                self._emit_clear_overlay()

        async def run_worker() -> None:
            await coordinator.run_forever(slot, stop_event)

        self._watch_tasks = [
            asyncio.create_task(run_stream()),
            asyncio.create_task(run_worker()),
        ]
        dev_log(
            "engine",
            f"watch started session={int(self._session_id)} lang={language.value} "
            f"fps={fps} mode={self._settings.mode}",
        )
        return {"started": True, "session_id": int(self._session_id), "fps": fps}

    async def stop_watch(self, *, reason: str) -> dict[str, Any]:
        was_active = bool(self._watch_tasks) or self._active_stream is not None
        if self._watch_stop is not None:
            self._watch_stop.set()
        if self._translation_session is not None:
            await self._translation_session.cancel_all()
        if self._active_stream is not None:
            await self._active_stream.close()
            self._active_stream = None
        for task in self._watch_tasks:
            task.cancel()
        if self._watch_tasks:
            await asyncio.gather(*self._watch_tasks, return_exceptions=True)
            self._watch_tasks = []
        self._watch_stop = None
        self._active_coordinator = None
        if was_active:
            dev_log("engine", f"watch stopped session={int(self._session_id)} reason={reason}")
            self._emit_event(
                "overlay_blocks_ready",
                {
                    "session_id": int(self._session_id),
                    "data_boundary": self._settings.data_boundary,
                    "blocks": [],
                },
            )
            if reason not in {"restarting", "shutdown"}:
                self._set_state(PausedState(reason=reason))
        return {"stopped": True, "reason": reason}

    async def shutdown(self) -> dict[str, Any]:
        if self._download_cancel is not None:
            self._download_cancel.set()
        if self._download_task is not None and not self._download_task.done():
            await asyncio.gather(self._download_task, return_exceptions=True)
        await self.stop_watch(reason="shutdown")
        await self._close_provider()
        await self._stop_llama_sidecar()
        return {"shutting_down": True}
