# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Wesley Esquivel

"""Drop-never-queue frame slot and single-worker async watch coordinator."""

from __future__ import annotations

import asyncio
from collections.abc import Callable

from toucantl_engine.core.devlog import dev_log, is_dev_log_enabled
from toucantl_engine.core.frame_gate import FrameGate, GateAction
from toucantl_engine.core.geometry import crop_frame, remap_cropped_rect
from toucantl_engine.core.types import CaptureFrame, NormalizedRect, OcrBlock


class LatestFrameSlot:
    """Single-slot mailbox: newer frames overwrite unread ones so queues never grow."""

    def __init__(self) -> None:
        self._frame: CaptureFrame | None = None
        self._event = asyncio.Event()
        self._dropped_count: int = 0

    @property
    def dropped_count(self) -> int:
        return self._dropped_count

    def put(self, frame: CaptureFrame) -> None:
        if self._frame is not None:
            self._dropped_count += 1
        self._frame = frame
        self._event.set()

    async def get(self) -> CaptureFrame:
        while self._frame is None:
            self._event.clear()
            await self._event.wait()
        frame = self._frame
        self._frame = None
        self._event.clear()
        return frame


class WatchCoordinator:
    """Drives one frame through optional crop -> FrameGate -> off-loop OCR -> overlay callbacks."""

    def __init__(
        self,
        *,
        gate: FrameGate,
        run_ocr: Callable[[CaptureFrame], list[OcrBlock]],
        on_blocks: Callable[[list[OcrBlock]], None],
        on_clear: Callable[[], None],
        get_crop: Callable[[], NormalizedRect | None] | None = None,
    ) -> None:
        self._gate = gate
        self._run_ocr = run_ocr
        self._on_blocks = on_blocks
        self._on_clear = on_clear
        self._get_crop = get_crop

    def reset(self) -> None:
        self._gate.reset()

    async def process_frame(
        self,
        frame: CaptureFrame,
        *,
        stop_event: asyncio.Event | None = None,
    ) -> GateAction:
        crop = self._get_crop() if self._get_crop is not None else None
        working = crop_frame(frame, crop) if crop is not None else frame

        action = self._gate.evaluate(working)
        if action == GateAction.SKIP or action == GateAction.WAIT_SETTLING:
            return action
        if is_dev_log_enabled() and self._gate.last_metrics is not None:
            m = self._gate.last_metrics
            crop_note = f" (full={frame.width}x{frame.height})" if crop is not None else ""
            dev_log(
                "gate",
                f"{action.value} reason={m.reason} "
                f"size={working.width}x{working.height}{crop_note} "
                f"global={m.global_diff:.4f} tile={m.peak_tile:.3f} "
                f"still={m.still_ticks} motion={m.motion_ticks}",
            )
        if action == GateAction.CLEAR_AND_WAIT:
            if stop_event is None or not stop_event.is_set():
                self._on_clear()
            return action

        # Run CPU-bound OCR outside the event loop so cancellation/stdio remain responsive.
        blocks = await asyncio.to_thread(self._run_ocr, working)
        if stop_event is not None and stop_event.is_set():
            return action
        if crop is not None and blocks:
            blocks = [
                OcrBlock(
                    text=b.text,
                    bbox=remap_cropped_rect(b.bbox, crop),
                    orientation=b.orientation,
                    confidence=b.confidence,
                    backdrop_hex=b.backdrop_hex,
                )
                for b in blocks
            ]
        self._on_blocks(blocks)
        return action

    async def run_forever(self, slot: LatestFrameSlot, stop_event: asyncio.Event) -> None:
        """Consume latest frames continuously until `stop_event` is set."""
        while not stop_event.is_set():
            get_task = asyncio.create_task(slot.get())
            stop_task = asyncio.create_task(stop_event.wait())
            done, pending = await asyncio.wait(
                {get_task, stop_task},
                return_when=asyncio.FIRST_COMPLETED,
            )
            for task in pending:
                task.cancel()
            if stop_task in done:
                return
            frame = get_task.result()
            await self.process_frame(frame, stop_event=stop_event)
