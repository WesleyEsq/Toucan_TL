"""Drop-never-queue frame slot and single-worker async watch coordinator."""

from __future__ import annotations

import asyncio
from collections.abc import Callable

from toucantl_engine.core.frame_gate import FrameGate, GateAction
from toucantl_engine.core.types import CaptureFrame, OcrBlock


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
    """Drives one frame through FrameGate -> off-loop OCR -> overlay callbacks."""

    def __init__(
        self,
        *,
        gate: FrameGate,
        run_ocr: Callable[[CaptureFrame], list[OcrBlock]],
        on_blocks: Callable[[list[OcrBlock]], None],
        on_clear: Callable[[], None],
    ) -> None:
        self._gate = gate
        self._run_ocr = run_ocr
        self._on_blocks = on_blocks
        self._on_clear = on_clear

    def reset(self) -> None:
        self._gate.reset()

    async def process_frame(self, frame: CaptureFrame) -> GateAction:
        action = self._gate.evaluate(frame)
        if action == GateAction.SKIP or action == GateAction.WAIT_SETTLING:
            return action
        if action == GateAction.CLEAR_AND_WAIT:
            self._on_clear()
            return action

        # Run CPU-bound OCR outside the event loop so cancellation/stdio remain responsive.
        blocks = await asyncio.to_thread(self._run_ocr, frame)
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
            await self.process_frame(frame)
