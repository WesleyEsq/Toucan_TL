# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Wesley Esquivel

"""Thin newline-delimited JSON (NDJSON) stdio request/response router."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from toucantl_engine import __version__
from toucantl_engine.core.engine_service import EngineService, EngineStatus, EventSink
from toucantl_engine.core.errors import EngineError
from toucantl_engine.storage import SecretStore

__all__ = ["EngineStatus", "EventSink", "StdioDispatcher"]


class StdioDispatcher:
    """Parses NDJSON requests on stdin and delegates all execution to `EngineService`."""

    def __init__(
        self,
        *,
        emit_event: EventSink | None = None,
        secret_store: SecretStore | None = None,
        settings_path: Path | None = None,
        service: EngineService | None = None,
    ) -> None:
        self._service = (
            service
            if service is not None
            else EngineService(
                emit_event=emit_event,
                secret_store=secret_store,
                settings_path=settings_path,
            )
        )
        self._should_exit: bool = False

    @property
    def should_exit(self) -> bool:
        return self._should_exit

    def status_snapshot(self) -> EngineStatus:
        return self._service.status_snapshot()

    def handle_line(self, raw_line: str) -> dict[str, Any]:
        """Parse one NDJSON request line synchronously (for ping/status/shutdown & tests)."""
        parsed = _parse_envelope(raw_line)
        if isinstance(parsed, dict):
            return parsed
        req_id, method, params = parsed

        try:
            result = self._dispatch_sync(method, params)
        except EngineError as exc:
            return _error_response(req_id, exc.code, str(exc))

        return {"id": req_id, "ok": True, "result": result}

    async def handle_line_async(self, raw_line: str) -> dict[str, Any]:
        """Parse and dispatch one NDJSON line across sync and async EngineService methods."""
        parsed = _parse_envelope(raw_line)
        if isinstance(parsed, dict):
            return parsed
        req_id, method, params = parsed

        try:
            if method == "start_watch":
                result = await self._service.start_watch(params if isinstance(params, dict) else {})
            elif method == "stop_watch":
                result = await self._service.stop_watch(reason="user_stopped")
            elif method == "set_translation_config":
                result = await self._service.set_translation_config(
                    params if isinstance(params, dict) else {}
                )
            elif method == "clear_translation_key":
                result = await self._service.clear_translation_key()
            elif method == "download_hymt3":
                result = await self._service.download_hymt3(
                    params if isinstance(params, dict) else {}
                )
            elif method == "cancel_hymt3_download":
                result = await self._service.cancel_hymt3_download()
            elif method == "set_crop_region":
                result = await self._service.set_crop_region(
                    params if isinstance(params, dict) else {}
                )
            elif method == "shutdown":
                result = await self._service.shutdown()
                self._should_exit = True
            else:
                result = self._dispatch_sync(method, params)
        except EngineError as exc:
            return _error_response(req_id, exc.code, str(exc))

        return {"id": req_id, "ok": True, "result": result}

    def _dispatch_sync(self, method: str, _params: Any) -> dict[str, Any]:
        if method == "ping":
            return {"pong": True, "version": __version__}
        if method == "get_status":
            return self._service.status_snapshot().to_dict()
        if method == "get_translation_config":
            return self._service.translation_config_payload()
        if method == "shutdown":
            self._should_exit = True
            return {"shutting_down": True}
        raise EngineError(f"unknown engine method: {method}", code="unknown_method")


def _parse_envelope(raw_line: str) -> tuple[Any, str, Any] | dict[str, Any]:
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

    return req_id, method, payload.get("params")


def _error_response(req_id: Any, code: str, message: str) -> dict[str, Any]:
    return {
        "id": req_id,
        "ok": False,
        "error": {"code": code, "message": message},
    }
