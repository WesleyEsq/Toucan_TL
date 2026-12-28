# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Wesley Esquivel

"""Offline async tests for LatestFrameSlot and non-overloading single-worker watch loop."""

from __future__ import annotations

import asyncio
import threading
import unittest

from toucantl_engine.core.frame_gate import FrameGate, FrameGateConfig
from toucantl_engine.core.types import (
    CaptureFrame,
    NormalizedRect,
    OcrBlock,
    PixelFormat,
    TextOrientation,
)
from toucantl_engine.core.watch_loop import LatestFrameSlot, WatchCoordinator


def _frame(shade: int, ts: int) -> CaptureFrame:
    px = bytes((shade, shade, shade, 255))
    return CaptureFrame(
        width=16, height=16, format=PixelFormat.RGBA8, timestamp_ms=ts, data=px * 256
    )


class WatchLoopTest(unittest.IsolatedAsyncioTestCase):
    async def test_latest_frame_slot_overwrites_instead_of_queuing(self) -> None:
        slot = LatestFrameSlot()
        slot.put(_frame(10, 1))
        slot.put(_frame(20, 2))
        slot.put(_frame(30, 3))

        self.assertEqual(slot.dropped_count, 2)
        latest = await slot.get()
        self.assertEqual(latest.timestamp_ms, 3)

    async def test_watch_coordinator_runs_single_ocr_and_emits_clear_then_blocks(self) -> None:
        processed_timestamps: list[int] = []
        cleared_count = 0
        blocks_emitted: list[list[OcrBlock]] = []

        def fake_ocr(frame: CaptureFrame) -> list[OcrBlock]:
            processed_timestamps.append(frame.timestamp_ms)
            return [
                OcrBlock(
                    text=f"ts:{frame.timestamp_ms}",
                    bbox=NormalizedRect(0.1, 0.1, 0.3, 0.1),
                    orientation=TextOrientation.HORIZONTAL,
                    confidence=0.95,
                    backdrop_hex="#000000",
                )
            ]

        gate = FrameGate(
            FrameGateConfig(change_threshold=0.02, scene_clear_threshold=0.18, settle_frames=2)
        )
        coord = WatchCoordinator(
            gate=gate,
            run_ocr=fake_ocr,
            on_blocks=lambda blocks: blocks_emitted.append(blocks),
            on_clear=lambda: _inc(),
        )

        def _inc() -> None:
            nonlocal cleared_count
            cleared_count += 1

        # First frame processes immediately.
        await coord.process_frame(_frame(20, 1))
        # Static frame skips completely.
        await coord.process_frame(_frame(20, 2))
        # Big scene flip clears stale overlay immediately and waits to settle.
        await coord.process_frame(_frame(220, 3))
        await coord.process_frame(_frame(220, 4))

        self.assertEqual(processed_timestamps, [1, 4])
        self.assertEqual(cleared_count, 1)
        self.assertEqual(len(blocks_emitted), 2)
        self.assertEqual(blocks_emitted[1][0].text, "ts:4")

    async def test_watch_worker_drops_intermediate_frames_while_ocr_is_busy(self) -> None:
        entered = asyncio.Event()
        release = threading.Event()
        seen_ts: list[int] = []

        def slow_ocr(frame: CaptureFrame) -> list[OcrBlock]:
            seen_ts.append(frame.timestamp_ms)
            # Only block on the first frame to simulate slow OCR work.
            if frame.timestamp_ms == 1:
                release.wait(timeout=2.0)
            return []

        gate = FrameGate(
            FrameGateConfig(change_threshold=0.02, scene_clear_threshold=0.99, settle_frames=1)
        )
        coord = WatchCoordinator(
            gate=gate,
            run_ocr=slow_ocr,
            on_blocks=lambda _: None,
            on_clear=lambda: None,
        )

        slot = LatestFrameSlot()

        async def consume_once_then_stop() -> None:
            frame = await slot.get()
            entered.set()
            await coord.process_frame(frame)
            frame2 = await slot.get()
            await coord.process_frame(frame2)

        task = asyncio.create_task(consume_once_then_stop())
        slot.put(_frame(10, 1))
        await entered.wait()
        await asyncio.sleep(0.01)

        # While OCR runs on frame 1, frames 2, 3, and 4 arrive; only frame 4 must survive.
        slot.put(_frame(80, 2))
        slot.put(_frame(140, 3))
        slot.put(_frame(200, 4))
        release.set()
        await asyncio.wait_for(task, timeout=2.0)

        self.assertEqual(seen_ts, [1, 4])
        self.assertEqual(slot.dropped_count, 2)

    async def test_watch_coordinator_crops_before_ocr_and_remaps_bboxes(self) -> None:
        seen_sizes: list[tuple[int, int]] = []
        blocks_emitted: list[list[OcrBlock]] = []

        def fake_ocr(frame: CaptureFrame) -> list[OcrBlock]:
            seen_sizes.append((frame.width, frame.height))
            return [
                OcrBlock(
                    text="cropped",
                    bbox=NormalizedRect(0.25, 0.5, 0.5, 0.25),
                    orientation=TextOrientation.HORIZONTAL,
                    confidence=0.95,
                    backdrop_hex="#111111",
                )
            ]

        crop = NormalizedRect(0.25, 0.5, 0.5, 0.5)
        gate = FrameGate(
            FrameGateConfig(change_threshold=0.02, scene_clear_threshold=0.99, settle_frames=1)
        )
        coord = WatchCoordinator(
            gate=gate,
            run_ocr=fake_ocr,
            on_blocks=lambda blocks: blocks_emitted.append(blocks),
            on_clear=lambda: None,
            get_crop=lambda: crop,
        )

        # 16x16 full frame cropped to (0.25, 0.5, 0.5, 0.5) -> 8x8 frame.
        await coord.process_frame(_frame(120, 1))

        self.assertEqual(seen_sizes, [(8, 8)])
        self.assertEqual(len(blocks_emitted), 1)
        remapped = blocks_emitted[0][0].bbox
        self.assertAlmostEqual(remapped.x, 0.375)
        self.assertAlmostEqual(remapped.y, 0.75)
        self.assertAlmostEqual(remapped.width, 0.25)
        self.assertAlmostEqual(remapped.height, 0.125)

    async def test_late_ocr_result_after_stop_event_is_dropped(self) -> None:
        entered = threading.Event()
        release = threading.Event()
        emitted: list[list[OcrBlock]] = []

        def slow_ocr(_frame: CaptureFrame) -> list[OcrBlock]:
            entered.set()
            release.wait(timeout=2.0)
            return [
                OcrBlock(
                    text="stale",
                    bbox=NormalizedRect(0.1, 0.1, 0.2, 0.1),
                    orientation=TextOrientation.HORIZONTAL,
                    confidence=0.95,
                    backdrop_hex="#000000",
                )
            ]

        coord = WatchCoordinator(
            gate=FrameGate(FrameGateConfig(settle_frames=1)),
            run_ocr=slow_ocr,
            on_blocks=emitted.append,
            on_clear=lambda: None,
        )
        stop_event = asyncio.Event()
        task = asyncio.create_task(coord.process_frame(_frame(50, 1), stop_event=stop_event))
        await asyncio.to_thread(entered.wait, 2.0)

        stop_event.set()
        release.set()
        await asyncio.wait_for(task, timeout=2.0)

        self.assertEqual(emitted, [])


if __name__ == "__main__":
    unittest.main()
