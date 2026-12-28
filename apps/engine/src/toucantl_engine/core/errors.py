# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Wesley Esquivel

"""Typed domain exceptions mapped to structured error codes at the CLI boundary."""

from __future__ import annotations


class EngineError(Exception):
    """Base error carrying a stable machine-readable error code."""

    code: str = "engine_error"

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        if code is not None:
            self.code = code


class CoreError(EngineError):
    """Errors from domain validation or pipeline state transitions."""

    code = "core_error"


class CaptureError(EngineError):
    """Errors produced by OS screen or window capture adapters."""

    code = "capture_error"


class OcrError(EngineError):
    """Errors produced by text detection or recognition stages."""

    code = "ocr_error"


class ProviderError(EngineError):
    """Errors produced by translation provider adapters."""

    code = "provider_error"


class StorageError(EngineError):
    """Errors produced by local SQLite or OS keyring storage."""

    code = "storage_error"
