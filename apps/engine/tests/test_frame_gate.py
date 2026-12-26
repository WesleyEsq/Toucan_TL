"""Offline unit tests for thumbnail diffing and universal frame settle gating."""

from __future__ import annotations

import unittest

from toucantl_engine.core.frame_gate import (
    FrameGate,
    FrameGateConfig,
    GateAction,
    compute_thumbnail,
    thumbnail_diff,
)
from toucantl_engine.core.types import CaptureFrame, PixelFormat


def _solid_frame(
    r: int,
    g: int,
    b: int,
    *,
    width: int = 32,
    height: int = 18,
    fmt: PixelFormat = PixelFormat.RGBA8,
    timestamp_ms: int = 0,
) -> CaptureFrame:
    if fmt == PixelFormat.RGB8:
        px = bytes((r, g, b))
    elif fmt == PixelFormat.RGBA8:
        px = bytes((r, g, b, 255))
    else:
        px = bytes((b, g, r, 255))
    return CaptureFrame(
        width=width,
        height=height,
        format=fmt,
        timestamp_ms=timestamp_ms,
        data=px * (width * height),
    )


class FrameGateTest(unittest.TestCase):
    def test_thumbnail_diff_is_zero_for_identical_frames_and_matches_rgb_rgba_bgra(self) -> None:
        a = compute_thumbnail(_solid_frame(120, 80, 40, fmt=PixelFormat.RGBA8))
        b = compute_thumbnail(_solid_frame(120, 80, 40, fmt=PixelFormat.BGRA8))
        rgb = compute_thumbnail(_solid_frame(120, 80, 40, fmt=PixelFormat.RGB8))
        c = compute_thumbnail(_solid_frame(200, 200, 200, fmt=PixelFormat.RGBA8))

        self.assertAlmostEqual(thumbnail_diff(a, b), 0.0, places=4)
        self.assertAlmostEqual(thumbnail_diff(a, rgb), 0.0, places=4)
        self.assertGreater(thumbnail_diff(a, c), 0.25)
        self.assertEqual(FrameGateConfig().settle_frames, 3)

    def test_first_frame_processes_then_static_frames_skip(self) -> None:
        gate = FrameGate(
            FrameGateConfig(change_threshold=0.02, scene_clear_threshold=0.18, settle_frames=2)
        )
        frame = _solid_frame(30, 30, 30)

        self.assertEqual(gate.evaluate(frame), GateAction.PROCESS_OCR)
        self.assertEqual(gate.evaluate(frame), GateAction.SKIP)
        self.assertEqual(gate.evaluate(frame), GateAction.SKIP)

    def test_scrolling_waits_and_large_scene_change_clears_stale_boxes(self) -> None:
        gate = FrameGate(
            FrameGateConfig(change_threshold=0.02, scene_clear_threshold=0.18, settle_frames=2)
        )
        self.assertEqual(gate.evaluate(_solid_frame(20, 20, 20)), GateAction.PROCESS_OCR)

        # Big jump (e.g., flipping a manga page) clears stale overlay immediately.
        page_b = _solid_frame(220, 220, 220)
        self.assertEqual(gate.evaluate(page_b), GateAction.CLEAR_AND_WAIT)

        # Continuous small changes keep waiting without triggering OCR.
        self.assertEqual(gate.evaluate(_solid_frame(200, 200, 200)), GateAction.WAIT_SETTLING)
        self.assertEqual(gate.evaluate(_solid_frame(180, 180, 180)), GateAction.WAIT_SETTLING)

        # Once the new scene holds still for `settle_frames` ticks, trigger OCR once.
        still = _solid_frame(180, 180, 180)
        self.assertEqual(gate.evaluate(still), GateAction.PROCESS_OCR)
        self.assertEqual(gate.evaluate(still), GateAction.SKIP)

    def test_small_change_waits_then_settles_without_false_clearing(self) -> None:
        gate = FrameGate(
            FrameGateConfig(change_threshold=0.02, scene_clear_threshold=0.25, settle_frames=2)
        )
        self.assertEqual(gate.evaluate(_solid_frame(100, 100, 100)), GateAction.PROCESS_OCR)

        # Subtle change (e.g., typewriter dialogue or small popup) waits instead of flashing clear.
        updated = _solid_frame(120, 120, 120)
        self.assertEqual(gate.evaluate(updated), GateAction.WAIT_SETTLING)
        self.assertEqual(gate.evaluate(updated), GateAction.PROCESS_OCR)
        self.assertEqual(gate.evaluate(updated), GateAction.SKIP)

    def test_reset_forces_next_frame_to_process(self) -> None:
        gate = FrameGate()
        frame = _solid_frame(40, 40, 40)
        self.assertEqual(gate.evaluate(frame), GateAction.PROCESS_OCR)
        self.assertEqual(gate.evaluate(frame), GateAction.SKIP)

        gate.reset()
        self.assertEqual(gate.evaluate(frame), GateAction.PROCESS_OCR)


if __name__ == "__main__":
    unittest.main()
