"""Pure coordinate normalization, reading-order sorting, and backdrop color sampling."""

from __future__ import annotations

import statistics
from collections import Counter
from collections.abc import Sequence

from toucantl_engine.core.types import (
    CaptureFrame,
    NormalizedRect,
    OcrBlock,
    PixelFormat,
    TextOrientation,
)


def normalize_pixel_box(
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    frame_width: int,
    frame_height: int,
) -> NormalizedRect | None:
    """Clamp pixel box [x0, y0, x1, y1] to frame bounds and convert to [0.0, 1.0]."""
    if frame_width <= 0 or frame_height <= 0:
        return None
    left = max(0.0, min(float(frame_width), min(x0, x1)))
    right = max(0.0, min(float(frame_width), max(x0, x1)))
    top = max(0.0, min(float(frame_height), min(y0, y1)))
    bottom = max(0.0, min(float(frame_height), max(y0, y1)))
    if right <= left or bottom <= top:
        return None
    return NormalizedRect(
        x=left / frame_width,
        y=top / frame_height,
        width=(right - left) / frame_width,
        height=(bottom - top) / frame_height,
    )


def normalize_polygon(
    points: Sequence[tuple[float, float]],
    frame_width: int,
    frame_height: int,
) -> NormalizedRect | None:
    """Convert a 4-point (or N-point) OCR polygon into its normalized bounding rectangle."""
    if not points:
        return None
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return normalize_pixel_box(min(xs), min(ys), max(xs), max(ys), frame_width, frame_height)


def infer_orientation(box_width_px: float, box_height_px: float) -> TextOrientation:
    """Classify a text block as vertical when height strongly exceeds width."""
    if box_height_px > box_width_px * 1.35:
        return TextOrientation.VERTICAL
    return TextOrientation.HORIZONTAL


def sort_blocks_reading_order(blocks: Sequence[OcrBlock]) -> list[OcrBlock]:
    """Order detected blocks for menus/dialogue (L->R rows) or vertical manga (R->L columns)."""
    if len(blocks) <= 1:
        return list(blocks)

    vertical_count = sum(1 for b in blocks if b.orientation == TextOrientation.VERTICAL)
    if vertical_count > len(blocks) / 2:
        return _sort_vertical_rtl(blocks)
    return _sort_horizontal_ltr(blocks)


def _sort_horizontal_ltr(blocks: Sequence[OcrBlock]) -> list[OcrBlock]:
    by_y = sorted(blocks, key=lambda b: (b.bbox.y, b.bbox.x))
    rows: list[list[OcrBlock]] = []
    for block in by_y:
        center_y = block.bbox.y + block.bbox.height / 2.0
        placed = False
        for row in rows:
            ref = row[0].bbox
            ref_center_y = ref.y + ref.height / 2.0
            tolerance = max(ref.height, block.bbox.height) * 0.6
            if abs(center_y - ref_center_y) <= tolerance:
                row.append(block)
                placed = True
                break
        if not placed:
            rows.append([block])
    ordered: list[OcrBlock] = []
    for row in rows:
        ordered.extend(sorted(row, key=lambda b: b.bbox.x))
    return ordered


def _sort_vertical_rtl(blocks: Sequence[OcrBlock]) -> list[OcrBlock]:
    by_x_desc = sorted(blocks, key=lambda b: (-(b.bbox.x + b.bbox.width / 2.0), b.bbox.y))
    columns: list[list[OcrBlock]] = []
    for block in by_x_desc:
        center_x = block.bbox.x + block.bbox.width / 2.0
        placed = False
        for col in columns:
            ref = col[0].bbox
            ref_center_x = ref.x + ref.width / 2.0
            tolerance = max(ref.width, block.bbox.width) * 0.65
            if abs(center_x - ref_center_x) <= tolerance:
                col.append(block)
                placed = True
                break
        if not placed:
            columns.append([block])
    ordered: list[OcrBlock] = []
    for col in columns:
        ordered.extend(sorted(col, key=lambda b: b.bbox.y))
    return ordered


def sample_border_hex(frame: CaptureFrame, bbox: NormalizedRect, pad_px: int = 2) -> str:
    """Estimate flat backdrop RGB via quantized interior mode (resisting text strokes & borders).

    Text strokes cover ~15-25% of a detected box while the true background covers ~75-85%.
    Sampling a uniform grid across the interior + slight pad and taking the median of the
    dominant quantized color bucket avoids dark speech-bubble outlines and wooden frames.
    """
    w, h = frame.width, frame.height
    bpp = frame.format.bytes_per_pixel
    expected = w * h * bpp
    if w <= 0 or h <= 0 or len(frame.data) < expected:
        return "#1c1d21"

    x0 = max(0, int(bbox.x * w) - pad_px)
    y0 = max(0, int(bbox.y * h) - pad_px)
    x1 = min(w - 1, int((bbox.x + bbox.width) * w) + pad_px)
    y1 = min(h - 1, int((bbox.y + bbox.height) * h) + pad_px)

    stride_x = max(1, (x1 - x0) // 14)
    stride_y = max(1, (y1 - y0) // 14)

    buckets: Counter[tuple[int, int, int]] = Counter()
    bucket_pixels: dict[tuple[int, int, int], list[tuple[int, int, int]]] = {}
    is_bgra = frame.format == PixelFormat.BGRA8
    data = frame.data

    for py in range(y0, y1 + 1, stride_y):
        row_off = py * w
        for px in range(x0, x1 + 1, stride_x):
            idx = (row_off + px) * bpp
            if is_bgra:
                b, g, r = data[idx], data[idx + 1], data[idx + 2]
            else:
                r, g, b = data[idx], data[idx + 1], data[idx + 2]
            key = (r >> 4, g >> 4, b >> 4)
            buckets[key] += 1
            bucket_pixels.setdefault(key, []).append((r, g, b))

    if not buckets:
        return "#1c1d21"
    dominant_key, _ = buckets.most_common(1)[0]
    winning = bucket_pixels[dominant_key]
    r_med = int(statistics.median(p[0] for p in winning))
    g_med = int(statistics.median(p[1] for p in winning))
    b_med = int(statistics.median(p[2] for p in winning))
    return f"#{r_med:02x}{g_med:02x}{b_med:02x}"
