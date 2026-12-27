"""Pure tiled thumbnail diffing and bounded settle gating for streaming capture."""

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
    """Universal gating thresholds tuned for a 10 FPS capture stream.

    Uses a 64x32 grayscale grid divided into 8x4 local tiles so thin text strokes
    (even 2-3 new characters inside a static dialogue box) reliably wake OCR up,
    while static frames stay at 0% OCR CPU and animated backgrounds cannot starve OCR.
    """

    thumb_width: int = 64
    thumb_height: int = 32
    tile_cols: int = 8
    tile_rows: int = 4
    pixel_delta_threshold: int = 18
    tile_change_fraction: float = 0.06
    change_threshold: float = 0.015
    scene_clear_threshold: float = 0.18
    settle_frames: int = 2
    max_motion_wait_frames: int = 5


def compute_thumbnail(
    frame: CaptureFrame,
    *,
    grid_w: int = 64,
    grid_h: int = 32,
) -> bytes:
    """Sample a grayscale luma grid directly from raw RGB8/RGBA8/BGRA8 bytes."""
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


def tiled_change_fraction(
    a: bytes,
    b: bytes,
    width: int,
    height: int,
    *,
    tile_cols: int = 8,
    tile_rows: int = 4,
    pixel_delta: int = 18,
) -> float:
    """Return the peak fraction of changed pixels across a tiled grid in [0.0, 1.0].

    Localized text updates (like a few characters appearing in a VN dialogue box)
    dilute to <0.01 in a global average, but spike cleanly inside their local tile.
    """
    expected = width * height
    if not a or not b or len(a) != expected or len(b) != expected or expected <= 0:
        return 1.0

    cols = max(1, min(tile_cols, width))
    rows = max(1, min(tile_rows, height))
    max_frac = 0.0

    for tr in range(rows):
        y0 = (tr * height) // rows
        y1 = ((tr + 1) * height) // rows
        for tc in range(cols):
            x0 = (tc * width) // cols
            x1 = ((tc + 1) * width) // cols
            changed = 0
            total = 0
            for y in range(y0, y1):
                row_off = y * width
                for x in range(x0, x1):
                    idx = row_off + x
                    if abs(a[idx] - b[idx]) >= pixel_delta:
                        changed += 1
                    total += 1
            if total > 0:
                frac = changed / total
                if frac > max_frac:
                    max_frac = frac
    return max_frac


class FrameGate:
    """Tiled pixel-change gate: skip static, clear big jumps, wait briefly for settle."""

    def __init__(self, config: FrameGateConfig | None = None) -> None:
        self._config = config if config is not None else FrameGateConfig()
        self._last_processed: bytes | None = None
        self._prev_seen: bytes | None = None
        self._last_dims: tuple[int, int] = (0, 0)
        self._still_ticks: int = 0
        self._motion_ticks: int = 0
        self._cleared_for_motion: bool = False

    @property
    def config(self) -> FrameGateConfig:
        return self._config

    def reset(self) -> None:
        """Forget prior frame history so the next frame always triggers OCR."""
        self._last_processed = None
        self._prev_seen = None
        self._last_dims = (0, 0)
        self._still_ticks = 0
        self._motion_ticks = 0
        self._cleared_for_motion = False

    def _has_changed(self, a: bytes, b: bytes, tw: int, th: int) -> tuple[bool, float]:
        global_diff = thumbnail_diff(a, b)
        if global_diff >= self._config.change_threshold:
            return True, global_diff
        peak_tile = tiled_change_fraction(
            a,
            b,
            tw,
            th,
            tile_cols=self._config.tile_cols,
            tile_rows=self._config.tile_rows,
            pixel_delta=self._config.pixel_delta_threshold,
        )
        return peak_tile >= self._config.tile_change_fraction, global_diff

    def evaluate(self, frame: CaptureFrame) -> GateAction:
        """Classify an incoming frame without blocking or running OCR."""
        tw = max(1, min(self._config.thumb_width, frame.width)) if frame.width > 0 else 0
        th = max(1, min(self._config.thumb_height, frame.height)) if frame.height > 0 else 0
        thumb = compute_thumbnail(
            frame,
            grid_w=self._config.thumb_width,
            grid_h=self._config.thumb_height,
        )

        if self._last_processed is None or self._prev_seen is None or self._last_dims != (tw, th):
            self._last_processed = thumb
            self._prev_seen = thumb
            self._last_dims = (tw, th)
            self._still_ticks = 0
            self._motion_ticks = 0
            self._cleared_for_motion = False
            return GateAction.PROCESS_OCR

        changed_processed, global_diff = self._has_changed(thumb, self._last_processed, tw, th)
        changed_prev, _ = self._has_changed(thumb, self._prev_seen, tw, th)
        self._prev_seen = thumb

        if not changed_processed:
            self._still_ticks = 0
            self._motion_ticks = 0
            self._cleared_for_motion = False
            return GateAction.SKIP

        self._motion_ticks += 1
        if not changed_prev:
            self._still_ticks += 1
        else:
            self._still_ticks = 1

        max_wait = self._config.max_motion_wait_frames
        settled = self._still_ticks >= self._config.settle_frames
        wait_capped = max_wait > 0 and self._motion_ticks >= max_wait

        if settled or wait_capped:
            self._last_processed = thumb
            self._still_ticks = 0
            self._motion_ticks = 0
            self._cleared_for_motion = False
            return GateAction.PROCESS_OCR

        if not self._cleared_for_motion and global_diff >= self._config.scene_clear_threshold:
            self._cleared_for_motion = True
            return GateAction.CLEAR_AND_WAIT

        return GateAction.WAIT_SETTLING
