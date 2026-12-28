# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Wesley Esquivel

"""Offline unit tests for PPM P6 self-framing parser used by GStreamer PipeWire capture."""

from __future__ import annotations

import io
import unittest

from toucantl_engine.capture.wayland_portal import parse_portal_stream_target, read_ppm_frame
from toucantl_engine.core.errors import CaptureError
from toucantl_engine.core.types import PixelFormat


class _FakeVariant:
    def __init__(self, value: object) -> None:
        self.value = value


_FakeVariant.__name__ = "Variant"


class WaylandPortalPpmTest(unittest.TestCase):
    def test_read_ppm_frame_parses_rgb_stream_into_zero_copy_rgb_frame(self) -> None:
        raw = b"P6\n2 1\n255\n" + bytes([10, 20, 30, 200, 150, 100])
        frame = read_ppm_frame(io.BytesIO(raw))
        assert frame is not None
        self.assertEqual((frame.width, frame.height), (2, 1))
        self.assertEqual(frame.format, PixelFormat.RGB8)
        self.assertEqual(frame.data, bytes([10, 20, 30, 200, 150, 100]))

    def test_read_ppm_frame_handles_eof_and_rejects_bad_magic(self) -> None:
        self.assertIsNone(read_ppm_frame(io.BytesIO(b"")))
        with self.assertRaises(CaptureError) as ctx:
            read_ppm_frame(io.BytesIO(b"P3\n1 1\n255\n"))
        self.assertEqual(ctx.exception.code, "stream_format")

    def test_parse_portal_stream_target_extracts_monitor_geometry(self) -> None:
        props = {
            "source_type": _FakeVariant(1),
            "position": _FakeVariant((1920, 0)),
            "size": _FakeVariant([2560, 1440]),
            "mapping_id": _FakeVariant("DP-2"),
        }
        target = parse_portal_stream_target(props)
        self.assertEqual(target.source_type, "monitor")
        self.assertEqual((target.x, target.y), (1920, 0))
        self.assertEqual((target.width, target.height), (2560, 1440))
        self.assertEqual(target.mapping_id, "DP-2")

    def test_parse_portal_stream_target_handles_window_without_position(self) -> None:
        target = parse_portal_stream_target({"source_type": 2, "size": (1280, 720)})
        self.assertEqual(target.source_type, "window")
        self.assertIsNone(target.x)
        self.assertIsNone(target.y)
        self.assertEqual((target.width, target.height), (1280, 720))
        self.assertIsNone(target.mapping_id)

    def test_parse_portal_stream_target_ignores_invalid_values(self) -> None:
        target = parse_portal_stream_target(
            {"source_type": True, "position": (10,), "size": (0, -5), "mapping_id": ""}
        )
        self.assertEqual(target.source_type, "unknown")
        self.assertIsNone(target.x)
        self.assertIsNone(target.width)
        self.assertIsNone(target.mapping_id)


if __name__ == "__main__":
    unittest.main()
