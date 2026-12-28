# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Wesley Esquivel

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
class GateMetrics:
    """Lightweight diagnostic snapshot from the most recent `FrameGate.evaluate` call."""

    action: GateAction
    reason: str
    global_diff: float
    peak_tile: float
    still_ticks: int
    motion_ticks: int
    thumb_w: int
    thumb_h: int


@dataclass(frozen=True, slots=True)
class FrameGateConfig:
    """Universal gating thresholds tuned for a 10 FPS capture stream.

    Uses a 128x72 grayscale grid divided into 16x9 local tiles so even short
    thin-stroke dialogue lines on full 1080p frames reliably wake OCR up,
    while static frames stay at 0% OCR CPU and animated backgrounds cannot starve OCR.
    """

    thumb_width: int = 128
    thumb_height: int = 72
    tile_cols: int = 16
    tile_rows: int = 9
    pixel_delta_threshold: int = 18
    tile_change_fraction: float = 0.06
    change_threshold: float = 0.015
    scene_clear_threshold: float = 0.18
    settle_frames: int = 2
    max_motion_wait_frames: int = 5


def compute_thumbnail(
    frame: CaptureFrame,
    *,
    grid_w: int = 128,
    grid_h: int = 72,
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
    tile_cols: int = 16,
    tile_rows: int = 9,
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
        self.last_metrics: GateMetrics | None = None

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
        self.last_metrics = None

    def _measure(self, a: bytes, b: bytes, tw: int, th: int) -> tuple[bool, float, float]:
        global_diff = thumbnail_diff(a, b)
        peak_tile = tiled_change_fraction(
            a,
            b,
            tw,
            th,
            tile_cols=self._config.tile_cols,
            tile_rows=self._config.tile_rows,
            pixel_delta=self._config.pixel_delta_threshold,
        )
        changed = (
            global_diff >= self._config.change_threshold
            or peak_tile >= self._config.tile_change_fraction
        )
        return changed, global_diff, peak_tile

    def evaluate(self, frame: CaptureFrame) -> GateAction:
        """Classify an incoming frame without blocking or running OCR."""
        tw = max(1, min(self._config.thumb_width, frame.width)) if frame.width > 0 else 0
        th = max(1, min(self._config.thumb_height, frame.height)) if frame.height > 0 else 0
        thumb = compute_thumbnail(
            frame,
            grid_w=self._config.thumb_width,
            grid_h=self._config.thumb_height,
        )
        if not thumb:
            self.last_metrics = GateMetrics(
                action=GateAction.SKIP,
                reason="invalid_frame",
                global_diff=0.0,
                peak_tile=0.0,
                still_ticks=self._still_ticks,
                motion_ticks=self._motion_ticks,
                thumb_w=0,
                thumb_h=0,
            )
            return GateAction.SKIP

        if self._last_processed is None or self._prev_seen is None or self._last_dims != (tw, th):
            reason = "first_frame" if self._last_processed is None else "dims_changed"
            self._last_processed = thumb
            self._prev_seen = thumb
            self._last_dims = (tw, th)
            self._still_ticks = 0
            self._motion_ticks = 0
            self._cleared_for_motion = False
            self.last_metrics = GateMetrics(
                action=GateAction.PROCESS_OCR,
                reason=reason,
                global_diff=1.0,
                peak_tile=1.0,
                still_ticks=0,
                motion_ticks=0,
                thumb_w=tw,
                thumb_h=th,
            )
            return GateAction.PROCESS_OCR

        changed_processed, global_diff, peak_tile = self._measure(
            thumb, self._last_processed, tw, th
        )
        changed_prev, _, _ = self._measure(thumb, self._prev_seen, tw, th)
        self._prev_seen = thumb

        if not changed_processed:
            self._still_ticks = 0
            self._motion_ticks = 0
            self._cleared_for_motion = False
            self.last_metrics = GateMetrics(
                action=GateAction.SKIP,
                reason="static",
                global_diff=global_diff,
                peak_tile=peak_tile,
                still_ticks=0,
                motion_ticks=0,
                thumb_w=tw,
                thumb_h=th,
            )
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
            still_snap = self._still_ticks
            motion_snap = self._motion_ticks
            self._last_processed = thumb
            self._still_ticks = 0
            self._motion_ticks = 0
            self._cleared_for_motion = False
            self.last_metrics = GateMetrics(
                action=GateAction.PROCESS_OCR,
                reason="settled" if settled else "wait_capped",
                global_diff=global_diff,
                peak_tile=peak_tile,
                still_ticks=still_snap,
                motion_ticks=motion_snap,
                thumb_w=tw,
                thumb_h=th,
            )
            return GateAction.PROCESS_OCR

        if not self._cleared_for_motion and global_diff >= self._config.scene_clear_threshold:
            self._cleared_for_motion = True
            self.last_metrics = GateMetrics(
                action=GateAction.CLEAR_AND_WAIT,
                reason="scene_clear",
                global_diff=global_diff,
                peak_tile=peak_tile,
                still_ticks=self._still_ticks,
                motion_ticks=self._motion_ticks,
                thumb_w=tw,
                thumb_h=th,
            )
            return GateAction.CLEAR_AND_WAIT

        self.last_metrics = GateMetrics(
            action=GateAction.WAIT_SETTLING,
            reason="settling",
            global_diff=global_diff,
            peak_tile=peak_tile,
            still_ticks=self._still_ticks,
            motion_ticks=self._motion_ticks,
            thumb_w=tw,
            thumb_h=th,
        )
        return GateAction.WAIT_SETTLING
