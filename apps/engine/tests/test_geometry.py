# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Wesley Esquivel

"""Offline unit tests for pure geometry, reading-order, and border-color sampling helpers."""

from __future__ import annotations

import unittest

from toucantl_engine.core.geometry import (
    crop_frame,
    infer_orientation,
    normalize_pixel_box,
    normalize_polygon,
    remap_cropped_rect,
    sample_border_hex,
    sort_blocks_reading_order,
)
from toucantl_engine.core.types import (
    CaptureFrame,
    NormalizedRect,
    OcrBlock,
    PixelFormat,
    TextOrientation,
)


def _solid_frame(
    width: int,
    height: int,
    rgba: tuple[int, int, int, int],
    fmt: PixelFormat = PixelFormat.RGBA8,
) -> CaptureFrame:
    r, g, b, a = rgba
    if fmt == PixelFormat.RGB8:
        pixel = bytes((r, g, b))
    elif fmt == PixelFormat.RGBA8:
        pixel = bytes((r, g, b, a))
    else:
        pixel = bytes((b, g, r, a))
    return CaptureFrame(
        width=width, height=height, format=fmt, timestamp_ms=0, data=pixel * (width * height)
    )


class GeometryTest(unittest.TestCase):
    def test_normalize_pixel_box_clamps_and_converts(self) -> None:
        rect = normalize_pixel_box(-10.0, 50.0, 210.0, 150.0, frame_width=200, frame_height=200)
        self.assertEqual(rect, NormalizedRect(0.0, 0.25, 1.0, 0.5))

    def test_normalize_pixel_box_rejects_degenerate_inputs(self) -> None:
        self.assertIsNone(normalize_pixel_box(10.0, 10.0, 10.0, 50.0, 100, 100))
        self.assertIsNone(normalize_pixel_box(120.0, 10.0, 140.0, 50.0, 100, 100))
        self.assertIsNone(normalize_pixel_box(0.0, 0.0, 10.0, 10.0, 0, 100))

    def test_normalize_polygon_uses_axis_aligned_envelope(self) -> None:
        poly = [(20.0, 40.0), (120.0, 30.0), (118.0, 80.0), (18.0, 82.0)]
        rect = normalize_polygon(poly, frame_width=200, frame_height=100)
        assert rect is not None
        self.assertAlmostEqual(rect.x, 0.09, places=4)
        self.assertAlmostEqual(rect.y, 0.30, places=4)
        self.assertAlmostEqual(rect.width, 0.51, places=4)
        self.assertAlmostEqual(rect.height, 0.52, places=4)

    def test_infer_orientation_distinguishes_horizontal_and_vertical(self) -> None:
        self.assertEqual(infer_orientation(300.0, 40.0), TextOrientation.HORIZONTAL)
        self.assertEqual(infer_orientation(36.0, 180.0), TextOrientation.VERTICAL)
        self.assertEqual(infer_orientation(40.0, 40.0), TextOrientation.HORIZONTAL)

    def test_sort_blocks_horizontal_reads_top_to_bottom_then_left_to_right(self) -> None:
        blocks = [
            OcrBlock(
                "bottom-right", NormalizedRect(0.6, 0.7, 0.2, 0.1), TextOrientation.HORIZONTAL
            ),
            OcrBlock("top-right", NormalizedRect(0.5, 0.1, 0.2, 0.1), TextOrientation.HORIZONTAL),
            OcrBlock("top-left", NormalizedRect(0.1, 0.11, 0.2, 0.1), TextOrientation.HORIZONTAL),
            OcrBlock(
                "bottom-left", NormalizedRect(0.1, 0.71, 0.2, 0.1), TextOrientation.HORIZONTAL
            ),
        ]
        ordered = sort_blocks_reading_order(blocks)
        self.assertEqual(
            [b.text for b in ordered],
            ["top-left", "top-right", "bottom-left", "bottom-right"],
        )

    def test_sort_blocks_vertical_reads_right_to_left_columns(self) -> None:
        blocks = [
            OcrBlock("left-col", NormalizedRect(0.1, 0.2, 0.08, 0.4), TextOrientation.VERTICAL),
            OcrBlock(
                "right-col-bottom", NormalizedRect(0.8, 0.55, 0.08, 0.3), TextOrientation.VERTICAL
            ),
            OcrBlock(
                "right-col-top", NormalizedRect(0.81, 0.1, 0.08, 0.3), TextOrientation.VERTICAL
            ),
            OcrBlock("mid-col", NormalizedRect(0.45, 0.15, 0.08, 0.4), TextOrientation.VERTICAL),
        ]
        ordered = sort_blocks_reading_order(blocks)
        self.assertEqual(
            [b.text for b in ordered],
            ["right-col-top", "right-col-bottom", "mid-col", "left-col"],
        )

    def test_sample_border_hex_reads_background_around_box_for_rgb_rgba_and_bgra(self) -> None:
        rgba_frame = _solid_frame(40, 40, (240, 244, 248, 255), PixelFormat.RGBA8)
        rect = NormalizedRect(0.25, 0.25, 0.5, 0.5)
        self.assertEqual(sample_border_hex(rgba_frame, rect), "#f0f4f8")

        rgb_frame = _solid_frame(40, 40, (240, 244, 248, 255), PixelFormat.RGB8)
        self.assertEqual(sample_border_hex(rgb_frame, rect), "#f0f4f8")

        bgra_frame = _solid_frame(40, 40, (28, 34, 48, 255), PixelFormat.BGRA8)
        self.assertEqual(sample_border_hex(bgra_frame, rect), "#1c2230")

    def test_sample_border_hex_uses_interior_mode_ignoring_dark_outer_border(self) -> None:
        # Dark outer frame with bright white speech bubble interior + sparse black text dots.
        w, h = 40, 40
        buf = bytearray([20, 20, 20, 255] * (w * h))
        for py in range(10, 30):
            for px in range(10, 30):
                idx = (py * w + px) * 4
                is_ink = (px % 5 == 0) and (py % 5 == 0)
                val = 10 if is_ink else 252
                buf[idx : idx + 4] = bytes((val, val, val, 255))
        frame = CaptureFrame(w, h, PixelFormat.RGBA8, 0, bytes(buf))
        rect = NormalizedRect(0.25, 0.25, 0.5, 0.5)
        self.assertEqual(sample_border_hex(frame, rect), "#fcfcfc")

    def test_crop_frame_slices_rgb_and_rgba_accurately(self) -> None:
        # 4x4 RGB8 image where bottom-right 2x2 quadrant is bright green and rest is black.
        w, h = 4, 4
        buf = bytearray(w * h * 3)
        for py in range(2, 4):
            for px in range(2, 4):
                idx = (py * w + px) * 3
                buf[idx : idx + 3] = bytes((10, 220, 30))
        frame = CaptureFrame(w, h, PixelFormat.RGB8, 123, bytes(buf))

        cropped = crop_frame(frame, NormalizedRect(0.5, 0.5, 0.5, 0.5))
        self.assertEqual((cropped.width, cropped.height), (2, 2))
        self.assertEqual(cropped.format, PixelFormat.RGB8)
        self.assertEqual(cropped.data, bytes((10, 220, 30)) * 4)

    def test_remap_cropped_rect_maps_local_box_into_full_frame_space(self) -> None:
        crop = NormalizedRect(0.2, 0.5, 0.6, 0.4)
        local = NormalizedRect(0.5, 0.25, 0.5, 0.5)
        remapped = remap_cropped_rect(local, crop)
        self.assertAlmostEqual(remapped.x, 0.5, places=5)
        self.assertAlmostEqual(remapped.y, 0.6, places=5)
        self.assertAlmostEqual(remapped.width, 0.3, places=5)
        self.assertAlmostEqual(remapped.height, 0.2, places=5)


if __name__ == "__main__":
    unittest.main()
