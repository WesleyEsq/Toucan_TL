"""Newline-delimited JSON (NDJSON) stdio request/response dispatcher."""

from __future__ import annotations

import asyncio
import json
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from toucantl_engine import __version__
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
from toucantl_engine.providers.openai_compat import OpenAiCompatProvider
from toucantl_engine.storage import SecretStore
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


class StdioDispatcher:
    """Handles newline-delimited JSON commands for `toucantl-engine serve`."""

    def __init__(
        self,
        *,
        emit_event: EventSink | None = None,
        secret_store: SecretStore | None = None,
        settings_path: Path | None = None,
    ) -> None:
        self._session_id: SessionId = SessionId(1)
        self._session_state: SessionState = IdleState()
        self._should_exit: bool = False
        self._ocr_backend: str = "not_configured"
        self._emit_event: EventSink = emit_event if emit_event is not None else _noop_emit
        self._secret_store: SecretStore = (
            secret_store if secret_store is not None else KeyringSecretStore()
        )
        self._settings_path = settings_path
        self._settings: TranslationSettings = load_translation_settings(settings_path)
        self._provider: TranslationProvider | None = None
        self._translation_session: TranslationSession | None = None

        self._watch_stop: asyncio.Event | None = None
        self._watch_tasks: list[asyncio.Task[None]] = []
        self._active_stream: Any = None
        self._ocr_engine: Any = None
        self._last_ocr_size: list[int] = [0, 0]

    @property
    def should_exit(self) -> bool:
        return self._should_exit

    def status_snapshot(self) -> EngineStatus:
        py = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
        return EngineStatus(
            version=__version__,
            python_version=py,
            session_id=self._session_id,
            session_state=self._session_state,
            ocr_backend=self._ocr_backend,
        )

    def _has_api_key(self) -> bool:
        try:
            secret = self._secret_store.get_secret(DEFAULT_KEYRING_SERVICE, API_KEY_ACCOUNT)
        except StorageError:
            return False
        return secret is not None

    def translation_config_payload(self) -> dict[str, Any]:
        payload = self._settings.to_dict()
        payload["has_api_key"] = self._has_api_key()
        return payload

    def _set_state(self, state: SessionState) -> None:
        self._session_state = state
        self._emit_event(
            "session_updated",
            {
                "session_id": int(self._session_id),
                "session_state": serialize_session_state(state),
            },
        )

    def _build_provider(self, settings: TranslationSettings) -> TranslationProvider | None:
        if settings.mode == "ocr_only":
            return None
        api_key: SecretString | None = None
        if settings.mode == "cloud_byok":
            api_key = self._secret_store.get_secret(DEFAULT_KEYRING_SERVICE, API_KEY_ACCOUNT)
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

    def _ensure_translation_session(self) -> TranslationSession:
        if self._translation_session is None:
            cfg = TranslationSessionConfig(
                provider_id=self._settings.mode,
                model=self._settings.model,
                source_lang=LanguageCode(self._settings.source_lang),
                target_lang=LanguageCode(self._settings.target_lang),
                stability_ms=self._settings.stability_ms,
            )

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
                config=cfg,
                on_translated=on_translated,
                on_translating=on_translating,
                on_error=on_error,
            )
        return self._translation_session

    def handle_line(self, raw_line: str) -> dict[str, Any]:
        """Parse one NDJSON request line synchronously (for ping/status/shutdown & tests)."""
        try:
            payload = json.loads(raw_line)
        except json.JSONDecodeError as exc:
            return _error_response(None, "invalid_json", f"malformed JSON request: {exc.msg}")

        if not isinstance(payload, dict):
            return _error_response(None, "invalid_request", "request must be a JSON object")

        req_id = payload.get("id")
        method = payload.get("method")
        if not isinstance(method, str) or not method:
            return _error_response(req_id, "invalid_request", "missing string field 'method'")

        try:
            result = self._dispatch_sync(method, payload.get("params"))
        except EngineError as exc:
            return _error_response(req_id, exc.code, str(exc))

        return {"id": req_id, "ok": True, "result": result}

    async def handle_line_async(self, raw_line: str) -> dict[str, Any]:
        """Parse and dispatch one NDJSON line, supporting async watch and provider commands."""
        try:
            payload = json.loads(raw_line)
        except json.JSONDecodeError as exc:
            return _error_response(None, "invalid_json", f"malformed JSON request: {exc.msg}")

        if not isinstance(payload, dict):
            return _error_response(None, "invalid_request", "request must be a JSON object")

        req_id = payload.get("id")
        method = payload.get("method")
        params = payload.get("params")
        if not isinstance(method, str) or not method:
            return _error_response(req_id, "invalid_request", "missing string field 'method'")

        try:
            if method == "start_watch":
                result = await self._start_watch(params if isinstance(params, dict) else {})
            elif method == "stop_watch":
                result = await self._stop_watch(reason="user_stopped")
            elif method == "set_translation_config":
                result = await self._set_translation_config(
                    params if isinstance(params, dict) else {}
                )
            elif method == "clear_translation_key":
                result = await self._clear_translation_key()
            elif method == "shutdown":
                await self._stop_watch(reason="shutdown")
                await self._close_provider()
                self._should_exit = True
                result = {"shutting_down": True}
            else:
                result = self._dispatch_sync(method, params)
        except EngineError as exc:
            return _error_response(req_id, exc.code, str(exc))

        return {"id": req_id, "ok": True, "result": result}

    def _dispatch_sync(self, method: str, _params: Any) -> dict[str, Any]:
        if method == "ping":
            return {"pong": True, "version": __version__}
        if method == "get_status":
            return self.status_snapshot().to_dict()
        if method == "get_translation_config":
            return self.translation_config_payload()
        if method == "shutdown":
            self._should_exit = True
            return {"shutting_down": True}
        raise EngineError(f"unknown engine method: {method}", code="unknown_method")

    async def _close_provider(self) -> None:
        if isinstance(self._provider, OpenAiCompatProvider):
            await self._provider.aclose()
        self._provider = None

    async def _set_translation_config(self, params: dict[str, Any]) -> dict[str, Any]:
        raw_mode = str(params.get("mode", self._settings.mode))
        if raw_mode not in {"ocr_only", "local_openai", "cloud_byok"}:
            raise ProviderError(f"unsupported translation mode: {raw_mode}", code="invalid_mode")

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

        # Store API key in OS keyring only when explicitly supplied.
        raw_key = params.get("api_key")
        if isinstance(raw_key, str) and raw_key.strip():
            self._secret_store.set_secret(
                DEFAULT_KEYRING_SERVICE,
                API_KEY_ACCOUNT,
                SecretString(raw_key.strip()),
            )

        next_settings = TranslationSettings(
            mode=raw_mode,  # type: ignore[arg-type]
            base_url=base_url,
            model=model or self._settings.model,
            source_lang=source_lang,
            target_lang=target_lang,
            stability_ms=stability_ms,
        )
        next_provider = self._build_provider(next_settings)
        await self._close_provider()
        self._settings = next_settings
        self._provider = next_provider
        save_translation_settings(next_settings, self._settings_path)

        session = self._ensure_translation_session()
        await session.reconfigure(
            provider=next_provider,
            config=TranslationSessionConfig(
                provider_id=next_settings.mode,
                model=next_settings.model,
                source_lang=LanguageCode(next_settings.source_lang),
                target_lang=LanguageCode(next_settings.target_lang),
                stability_ms=next_settings.stability_ms,
            ),
        )

        payload = self.translation_config_payload()
        self._emit_event("translation_config_updated", payload)
        return payload

    async def _clear_translation_key(self) -> dict[str, Any]:
        self._secret_store.delete_secret(DEFAULT_KEYRING_SERVICE, API_KEY_ACCOUNT)
        if self._settings.mode == "cloud_byok":
            await self._close_provider()
            self._settings = TranslationSettings(
                mode="ocr_only",
                base_url=self._settings.base_url,
                model=self._settings.model,
                source_lang=self._settings.source_lang,
                target_lang=self._settings.target_lang,
                stability_ms=self._settings.stability_ms,
            )
            save_translation_settings(self._settings, self._settings_path)
            session = self._ensure_translation_session()
            await session.reconfigure(
                provider=None,
                config=TranslationSessionConfig(
                    provider_id=self._settings.mode,
                    model=self._settings.model,
                    source_lang=LanguageCode(self._settings.source_lang),
                    target_lang=LanguageCode(self._settings.target_lang),
                    stability_ms=self._settings.stability_ms,
                ),
            )
        payload = self.translation_config_payload()
        self._emit_event("translation_config_updated", payload)
        return payload

    async def _start_watch(self, params: dict[str, Any]) -> dict[str, Any]:
        await self._stop_watch(reason="restarting")

        lang_str = str(params.get("lang", self._settings.source_lang))
        fps = int(params.get("fps", 3))
        language = LanguageCode(lang_str)
        self._session_id = SessionId(int(self._session_id) + 1)

        # Lazily construct the configured provider when starting watch.
        if self._settings.mode != "ocr_only" and self._provider is None:
            self._provider = self._build_provider(self._settings)

        session = self._ensure_translation_session()
        await session.reconfigure(
            provider=self._provider,
            config=TranslationSessionConfig(
                provider_id=self._settings.mode,
                model=self._settings.model,
                source_lang=language,
                target_lang=LanguageCode(self._settings.target_lang),
                stability_ms=self._settings.stability_ms,
            ),
        )

        from toucantl_engine.capture.wayland_portal import WaylandPortalStream
        from toucantl_engine.ocr.rapidocr_backend import RapidOcrEngine

        if self._ocr_engine is None:
            self._ocr_engine = await asyncio.to_thread(RapidOcrEngine, language)
            self._ocr_backend = self._ocr_engine.capabilities.id

        engine = self._ocr_engine
        slot = LatestFrameSlot()
        stop_event = asyncio.Event()
        self._watch_stop = stop_event
        stream = WaylandPortalStream(fps=fps)
        self._active_stream = stream
        self._last_ocr_size = [0, 0]

        self._set_state(WaitingPermissionState())
        loop = asyncio.get_running_loop()

        def run_ocr_with_size(frame: CaptureFrame) -> list[OcrBlock]:
            self._last_ocr_size[0] = frame.width
            self._last_ocr_size[1] = frame.height
            return engine.recognize_frame(frame)

        def emit_blocks(blocks: list[OcrBlock]) -> None:
            if self._settings.mode == "ocr_only" or self._provider is None:
                self._emit_overlay_blocks(blocks)
                return
            # FrameGate already waited for settle frames; dispatch immediately.
            loop.create_task(session.submit_blocks(blocks, bypass_gates=True))

        def emit_clear() -> None:
            session.reset_tracking()
            self._emit_event(
                "overlay_blocks_ready",
                {
                    "session_id": int(self._session_id),
                    "data_boundary": self._settings.data_boundary,
                    "blocks": [],
                },
            )

        coordinator = WatchCoordinator(
            gate=FrameGate(FrameGateConfig()),
            run_ocr=run_ocr_with_size,
            on_blocks=emit_blocks,
            on_clear=emit_clear,
        )

        saw_first_frame = False

        def on_frame(frame: CaptureFrame) -> None:
            nonlocal saw_first_frame
            if not saw_first_frame:
                saw_first_frame = True
                self._set_state(WatchingState())
            slot.put(frame)

        def on_target(target: CaptureTarget) -> None:
            self._emit_event(
                "capture_source_ready",
                {
                    "session_id": int(self._session_id),
                    "target": target.to_dict(),
                },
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
                await session.cancel_all()
                emit_clear()

        async def run_worker() -> None:
            await coordinator.run_forever(slot, stop_event)

        self._watch_tasks = [
            asyncio.create_task(run_stream()),
            asyncio.create_task(run_worker()),
        ]
        return {"started": True, "session_id": int(self._session_id), "fps": fps}

    async def _stop_watch(self, *, reason: str) -> dict[str, Any]:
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
        if was_active:
            self._emit_event(
                "overlay_blocks_ready",
                {
                    "session_id": int(self._session_id),
                    "data_boundary": self._settings.data_boundary,
                    "blocks": [],
                },
            )
            if reason != "restarting" and reason != "shutdown":
                self._set_state(PausedState(reason=reason))
        return {"stopped": True, "reason": reason}


def _noop_emit(_event: str, _payload: dict[str, Any]) -> None:
    pass


def _error_response(req_id: Any, code: str, message: str) -> dict[str, Any]:
    return {
        "id": req_id,
        "ok": False,
        "error": {"code": code, "message": message},
    }
