# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Wesley Esquivel

"""Offline tests for opt-in development logging (`TOUCANTL_DEV_LOG`)."""

from __future__ import annotations

import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from toucantl_engine.core.devlog import (
    DEV_LOG_ENV,
    DEV_LOG_FILE_ENV,
    dev_log,
    is_dev_log_enabled,
)
from toucantl_engine.core.frame_gate import FrameGate, FrameGateConfig, GateAction
from toucantl_engine.core.types import CaptureFrame, PixelFormat


class DevLogTest(unittest.TestCase):
    def test_disabled_by_default_emits_nothing(self) -> None:
        buf = io.StringIO()
        with (
            mock.patch.dict(os.environ, {}, clear=True),
            mock.patch("sys.stderr", buf),
        ):
            self.assertFalse(is_dev_log_enabled())
            dev_log("ocr", "should not appear")
        self.assertEqual(buf.getvalue(), "")

    def test_enabled_writes_to_stderr_and_mirrors_to_file(self) -> None:
        buf = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp:
            log_path = Path(tmp) / "dev.log"
            env = {DEV_LOG_ENV: "1", DEV_LOG_FILE_ENV: str(log_path)}
            with (
                mock.patch.dict(os.environ, env, clear=True),
                mock.patch("sys.stderr", buf),
            ):
                self.assertTrue(is_dev_log_enabled())
                dev_log("gate", "process_ocr reason=settled")
            stderr_text = buf.getvalue()
            file_text = log_path.read_text(encoding="utf-8")

        self.assertIn("[dev][gate] process_ocr reason=settled", stderr_text)
        self.assertEqual(stderr_text, file_text)

    def test_frame_gate_records_last_metrics_without_io(self) -> None:
        gate = FrameGate(FrameGateConfig(settle_frames=2))
        px = bytes((100, 100, 100)) * (64 * 32)
        frame = CaptureFrame(width=64, height=32, format=PixelFormat.RGB8, timestamp_ms=0, data=px)

        self.assertEqual(gate.evaluate(frame), GateAction.PROCESS_OCR)
        assert gate.last_metrics is not None
        self.assertEqual(gate.last_metrics.reason, "first_frame")

        self.assertEqual(gate.evaluate(frame), GateAction.SKIP)
        self.assertEqual(gate.last_metrics.reason, "static")
        self.assertAlmostEqual(gate.last_metrics.global_diff, 0.0, places=5)
        self.assertAlmostEqual(gate.last_metrics.peak_tile, 0.0, places=5)


if __name__ == "__main__":
    unittest.main()
