"""Offline unit tests for PPM P6 self-framing parser used by GStreamer PipeWire capture."""

from __future__ import annotations

import io
import unittest

from toucantl_engine.capture.wayland_portal import read_ppm_frame
from toucantl_engine.core.errors import CaptureError
from toucantl_engine.core.types import PixelFormat


class WaylandPortalPpmTest(unittest.TestCase):
    def test_read_ppm_frame_parses_rgb_stream_into_rgba_frame(self) -> None:
        raw = b"P6\n2 1\n255\n" + bytes([10, 20, 30, 200, 150, 100])
        frame = read_ppm_frame(io.BytesIO(raw))
        assert frame is not None
        self.assertEqual((frame.width, frame.height), (2, 1))
        self.assertEqual(frame.format, PixelFormat.RGBA8)
        self.assertEqual(frame.data, bytes([10, 20, 30, 255, 200, 150, 100, 255]))

    def test_read_ppm_frame_handles_eof_and_rejects_bad_magic(self) -> None:
        self.assertIsNone(read_ppm_frame(io.BytesIO(b"")))
        with self.assertRaises(CaptureError) as ctx:
            read_ppm_frame(io.BytesIO(b"P3\n1 1\n255\n"))
        self.assertEqual(ctx.exception.code, "stream_format")


if __name__ == "__main__":
    unittest.main()
