"""Pure thumbnail diffing and universal settle gating for streaming capture."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from toucantl_engine.core.types import CaptureFrame, PixelFormat


class GateAction(StrEnum):
    """Decision returned by `FrameGate.evaluate` for each incoming frame."""

    SKIP = "skip"
    WAIT_SETTLING = "wait_settling"
    CLEAR_AND_WAIT = "clear_and_wait"
    PROCESS_OCR = "process_ocr"


@dataclass(frozen=True, slots=True)
class FrameGateConfig:
    """Universal gating thresholds tuned for a 10 FPS capture stream (~200 ms settle)."""

    thumb_width: int = 32
    thumb_height: int = 18
    change_threshold: float = 0.02
    scene_clear_threshold: float = 0.18
    settle_frames: int = 3


def compute_thumbnail(
    frame: CaptureFrame,
    *,
    grid_w: int = 32,
    grid_h: int = 18,
) -> bytes:
    """Sample a tiny grayscale thumbnail directly from raw RGB8/RGBA8/BGRA8 bytes."""
    w, h = frame.width, frame.height
    bpp = frame.format.bytes_per_pixel
    if w <= 0 or h <= 0 or len(frame.data) < w * h * bpp:
        return b""

    tw = max(1, min(grid_w, w))
    th = max(1, min(grid_h, h))
    is_bgra = frame.format == PixelFormat.BGRA8
    data = frame.data
    out = bytearray(tw * th)

    pos = 0
    for ty in range(th):
        sy = (ty * h) // th
        row_off = sy * w
        for tx in range(tw):
            sx = (tx * w) // tw
            idx = (row_off + sx) * bpp
            if is_bgra:
                b, g, r = data[idx], data[idx + 1], data[idx + 2]
            else:
                r, g, b = data[idx], data[idx + 1], data[idx + 2]
            # Fast integer luma approximation (Rec.601 weights).
            out[pos] = (r * 77 + g * 150 + b * 29) >> 8
            pos += 1

    return bytes(out)


def thumbnail_diff(a: bytes, b: bytes) -> float:
    """Return normalized mean absolute difference in [0.0, 1.0] between two thumbnails."""
    if not a or not b or len(a) != len(b):
        return 1.0
    total = sum(abs(x - y) for x, y in zip(a, b, strict=True))
    return total / (len(a) * 255.0)


class FrameGate:
    """Universal cheap-to-expensive gate: skip static, clear big jumps, wait for settle."""

    def __init__(self, config: FrameGateConfig | None = None) -> None:
        self._config = config if config is not None else FrameGateConfig()
        self._last_processed: bytes | None = None
        self._prev_seen: bytes | None = None
        self._still_ticks: int = 0
        self._cleared_for_motion: bool = False

    @property
    def config(self) -> FrameGateConfig:
        return self._config

    def reset(self) -> None:
        """Forget prior frame history so the next frame always triggers OCR."""
        self._last_processed = None
        self._prev_seen = None
        self._still_ticks = 0
        self._cleared_for_motion = False

    def evaluate(self, frame: CaptureFrame) -> GateAction:
        """Classify an incoming frame without blocking or running OCR."""
        thumb = compute_thumbnail(
            frame,
            grid_w=self._config.thumb_width,
            grid_h=self._config.thumb_height,
        )

        if self._last_processed is None or self._prev_seen is None:
            self._last_processed = thumb
            self._prev_seen = thumb
            self._still_ticks = 0
            self._cleared_for_motion = False
            return GateAction.PROCESS_OCR

        diff_processed = thumbnail_diff(thumb, self._last_processed)
        diff_prev = thumbnail_diff(thumb, self._prev_seen)
        self._prev_seen = thumb

        if diff_processed < self._config.change_threshold:
            self._still_ticks = 0
            self._cleared_for_motion = False
            return GateAction.SKIP

        if diff_prev < self._config.change_threshold:
            self._still_ticks += 1
        else:
            self._still_ticks = 1

        if self._still_ticks >= self._config.settle_frames:
            self._last_processed = thumb
            self._still_ticks = 0
            self._cleared_for_motion = False
            return GateAction.PROCESS_OCR

        if not self._cleared_for_motion and diff_processed >= self._config.scene_clear_threshold:
            self._cleared_for_motion = True
            return GateAction.CLEAR_AND_WAIT

        return GateAction.WAIT_SETTLING
