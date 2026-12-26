"""Newline-delimited JSON (NDJSON) stdio request/response dispatcher."""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from typing import Any

from toucantl_engine import __version__
from toucantl_engine.core.errors import EngineError
from toucantl_engine.core.types import (
    IdleState,
    SessionId,
    SessionState,
    serialize_session_state,
)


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

    def __init__(self) -> None:
        self._session_id: SessionId = SessionId(1)
        self._session_state: SessionState = IdleState()
        self._should_exit: bool = False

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
            ocr_backend="not_configured",
        )

    def handle_line(self, raw_line: str) -> dict[str, Any]:
        """Parse one NDJSON request line and return a serializable response envelope."""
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
            result = self._dispatch(method, payload.get("params"))
        except EngineError as exc:
            return _error_response(req_id, exc.code, str(exc))

        return {"id": req_id, "ok": True, "result": result}

    def _dispatch(self, method: str, _params: Any) -> dict[str, Any]:
        if method == "ping":
            return {"pong": True, "version": __version__}
        if method == "get_status":
            return self.status_snapshot().to_dict()
        if method == "shutdown":
            self._should_exit = True
            return {"shutting_down": True}
        raise EngineError(f"unknown engine method: {method}", code="unknown_method")


def _error_response(req_id: Any, code: str, message: str) -> dict[str, Any]:
    return {
        "id": req_id,
        "ok": False,
        "error": {"code": code, "message": message},
    }
