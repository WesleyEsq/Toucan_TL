# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Wesley Esquivel

"""Core domain types, tagged session state records, and clock protocol."""

from __future__ import annotations

import math
import time
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Literal, NewType, Protocol

from toucantl_engine.core.errors import CoreError

SessionId = NewType("SessionId", int)
SeqId = NewType("SeqId", int)


@dataclass(frozen=True, slots=True)
class LanguageCode:
    """Validated BCP-47-like language identifier (e.g., 'ja', 'ko', 'zh-Hans', 'en')."""

    value: str

    def __post_init__(self) -> None:
        trimmed = self.value.strip()
        if not trimmed:
            raise CoreError("language code cannot be empty", code="empty_language_code")
        object.__setattr__(self, "value", trimmed)


class SecretString:
    """Credential wrapper that redacts raw secrets from repr/str and debug logs."""

    __slots__ = ("_value",)

    def __init__(self, value: str) -> None:
        self._value = value

    def expose_secret(self) -> str:
        """Expose the raw secret strictly at the boundary that sends or stores it."""
        return self._value

    def __repr__(self) -> str:
        return "SecretString([REDACTED])"

    def __str__(self) -> str:
        return "[REDACTED]"


@dataclass(frozen=True, slots=True)
class NormalizedRect:
    """Rectangle in normalized [0.0, 1.0] coordinates relative to a frame."""

    x: float
    y: float
    width: float
    height: float

    def __post_init__(self) -> None:
        values = (self.x, self.y, self.width, self.height)
        all_finite = all(math.isfinite(v) for v in values)
        eps = 1e-6
        in_bounds = (
            self.x >= 0.0
            and self.y >= 0.0
            and self.width > 0.0
            and self.height > 0.0
            and self.x + self.width <= 1.0 + eps
            and self.y + self.height <= 1.0 + eps
        )
        if not all_finite or not in_bounds:
            raise CoreError(
                "normalized rectangle coordinates must be finite and within [0.0, 1.0]",
                code="invalid_normalized_rect",
            )

    @classmethod
    def full_frame(cls) -> NormalizedRect:
        return cls(0.0, 0.0, 1.0, 1.0)

    def to_dict(self) -> dict[str, float]:
        return {
            "x": self.x,
            "y": self.y,
            "width": self.width,
            "height": self.height,
        }


class PixelFormat(StrEnum):
    BGRA8 = "bgra8"
    RGBA8 = "rgba8"
    RGB8 = "rgb8"

    @property
    def bytes_per_pixel(self) -> int:
        return 3 if self == PixelFormat.RGB8 else 4


@dataclass(frozen=True, slots=True)
class CaptureFrame:
    """In-memory captured frame paired with dimensions and monotonic timestamp."""

    width: int
    height: int
    format: PixelFormat
    timestamp_ms: int
    data: bytes


CaptureSourceType = Literal["monitor", "window", "virtual", "unknown"]


@dataclass(frozen=True, slots=True)
class CaptureTarget:
    """Logical geometry metadata reported by the OS capture picker for overlay placement."""

    source_type: CaptureSourceType = "unknown"
    x: int | None = None
    y: int | None = None
    width: int | None = None
    height: int | None = None
    mapping_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_type": self.source_type,
            "x": self.x,
            "y": self.y,
            "width": self.width,
            "height": self.height,
            "mapping_id": self.mapping_id,
        }


class TextOrientation(StrEnum):
    HORIZONTAL = "horizontal"
    VERTICAL = "vertical"


@dataclass(frozen=True, slots=True)
class OcrBlock:
    """Single recognized text region returned by the OCR pipeline."""

    text: str
    bbox: NormalizedRect
    orientation: TextOrientation
    confidence: float | None = None
    backdrop_hex: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "bbox": self.bbox.to_dict(),
            "orientation": self.orientation.value,
            "confidence": self.confidence,
            "backdrop_hex": self.backdrop_hex,
        }


@dataclass(frozen=True, slots=True)
class IdleState:
    kind: Literal["idle"] = "idle"


@dataclass(frozen=True, slots=True)
class WaitingPermissionState:
    kind: Literal["waiting_permission"] = "waiting_permission"


@dataclass(frozen=True, slots=True)
class WatchingState:
    kind: Literal["watching"] = "watching"


@dataclass(frozen=True, slots=True)
class SnippingState:
    kind: Literal["snipping"] = "snipping"


@dataclass(frozen=True, slots=True)
class TranslatingState:
    seq_id: int
    kind: Literal["translating"] = "translating"


@dataclass(frozen=True, slots=True)
class PausedState:
    reason: str
    kind: Literal["paused"] = "paused"


@dataclass(frozen=True, slots=True)
class ErrorState:
    code: str
    message: str
    kind: Literal["error"] = "error"


SessionState = (
    IdleState
    | WaitingPermissionState
    | WatchingState
    | SnippingState
    | TranslatingState
    | PausedState
    | ErrorState
)


def serialize_session_state(state: SessionState) -> dict[str, Any]:
    """Serialize a tagged session state to the JSON shape expected by the Web UI."""
    match state:
        case IdleState():
            return {"kind": "idle"}
        case WaitingPermissionState():
            return {"kind": "waiting_permission"}
        case WatchingState():
            return {"kind": "watching"}
        case SnippingState():
            return {"kind": "snipping"}
        case TranslatingState(seq_id=seq_id):
            return {"kind": "translating", "seq_id": seq_id}
        case PausedState(reason=reason):
            return {"kind": "paused", "reason": reason}
        case ErrorState(code=code, message=message):
            return {"kind": "error", "code": code, "message": message}


class Clock(Protocol):
    """Monotonic clock protocol for deterministic debounce and retry tests."""

    def now_ms(self) -> int: ...


class SystemClock:
    """Production clock backed by monotonic system time."""

    def now_ms(self) -> int:
        return time.monotonic_ns() // 1_000_000
