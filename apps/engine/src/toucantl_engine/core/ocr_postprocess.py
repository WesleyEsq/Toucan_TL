"""Pure OCR post-processing: noise filtering, furigana suppression, and block merging."""

from __future__ import annotations

import re
from collections.abc import Sequence

from toucantl_engine.core.geometry import sample_border_hex, sort_blocks_reading_order
from toucantl_engine.core.types import (
    CaptureFrame,
    NormalizedRect,
    OcrBlock,
    TextOrientation,
)

_REPEATED_METER_RE = re.compile(r"^[0O〇○□■\-_=|.・]{3,}$")
_CLOSING_QUOTE_CHARS = ("」", "』", "）", ")")
_OPENING_QUOTE_CHARS = ("「", "『", "（", "(")


def _has_cjk_or_kana(text: str) -> bool:
    for ch in text:
        code = ord(ch)
        if 0x3040 <= code <= 0x30FF or 0x4E00 <= code <= 0x9FFF:
            return True
    return False


def _has_kanji(text: str) -> bool:
    return any(0x4E00 <= ord(ch) <= 0x9FFF for ch in text)


def _is_pure_hiragana(text: str) -> bool:
    saw_hira = False
    for ch in text:
        code = ord(ch)
        if 0x3040 <= code <= 0x309F or ch == "ー":
            saw_hira = True
        elif ch.isspace() or ch in "…・.,!?:;()（）":
            continue
        else:
            return False
    return saw_hira


def _has_meaningful_char(text: str) -> bool:
    return any(
        ch.isalnum() or 0x3040 <= ord(ch) <= 0x30FF or 0x4E00 <= ord(ch) <= 0x9FFF for ch in text
    )


def _overlap_1d(a0: float, a1: float, b0: float, b1: float) -> float:
    return max(0.0, min(a1, b1) - max(a0, b0))


def _union_rect(rects: Sequence[NormalizedRect]) -> NormalizedRect:
    x0 = min(r.x for r in rects)
    y0 = min(r.y for r in rects)
    x1 = max(r.x + r.width for r in rects)
    y1 = max(r.y + r.height for r in rects)
    return NormalizedRect(x=x0, y=y0, width=x1 - x0, height=y1 - y0)


def filter_noise_blocks(
    blocks: Sequence[OcrBlock],
    *,
    min_confidence: float = 0.60,
) -> list[OcrBlock]:
    """Drop low-confidence reads, punctuation-only fragments, and UI slider artifacts."""
    kept: list[OcrBlock] = []
    for block in blocks:
        text = block.text.strip()
        if not text:
            continue
        if block.confidence is not None and block.confidence < min_confidence:
            continue
        if not _has_meaningful_char(text):
            continue
        if _REPEATED_METER_RE.match(text):
            continue
        kept.append(block)
    return kept


def suppress_furigana(
    blocks: Sequence[OcrBlock],
    *,
    min_host_confidence: float = 0.60,
) -> list[OcrBlock]:
    """Remove smaller pure-hiragana ruby annotations and absorb their bbox into the kanji host.

    Absorbing the ruby rectangle ensures the In-Place overlay covers leftover furigana pixels
    above/beside the kanji instead of leaving floating Japanese above the English translation.
    Only high-confidence kanji blocks (`>= min_host_confidence`) can act as hosts so low-confidence
    SFX noise never swallows a real dialogue line.
    """
    drop_indices: set[int] = set()
    host_extra_rects: dict[int, list[NormalizedRect]] = {}

    for i, cand in enumerate(blocks):
        if not _is_pure_hiragana(cand.text):
            continue
        host_idx = _find_furigana_host(i, cand, blocks, min_host_confidence)
        if host_idx is not None:
            drop_indices.add(i)
            host_extra_rects.setdefault(host_idx, []).append(cand.bbox)

    kept: list[OcrBlock] = []
    for idx, block in enumerate(blocks):
        if idx in drop_indices:
            continue
        extras = host_extra_rects.get(idx)
        if extras:
            expanded = _union_rect([block.bbox, *extras])
            kept.append(
                OcrBlock(
                    text=block.text,
                    bbox=expanded,
                    orientation=block.orientation,
                    confidence=block.confidence,
                    backdrop_hex=block.backdrop_hex,
                )
            )
        else:
            kept.append(block)
    return kept


def _find_furigana_host(
    idx: int,
    cand: OcrBlock,
    blocks: Sequence[OcrBlock],
    min_host_confidence: float,
) -> int | None:
    cb = cand.bbox
    for j, host in enumerate(blocks):
        if idx == j or not _has_kanji(host.text):
            continue
        if host.confidence is not None and host.confidence < min_host_confidence:
            continue
        # Quoted dialogue choices/lines are never ruby hosts for a separate line above them.
        if host.text.startswith(_OPENING_QUOTE_CHARS):
            continue
        hb = host.bbox
        if (
            cand.orientation == TextOrientation.HORIZONTAL
            and host.orientation == TextOrientation.HORIZONTAL
        ):
            h_overlap = _overlap_1d(cb.x, cb.x + cb.width, hb.x, hb.x + hb.width)
            if h_overlap < 0.4 * cb.width:
                continue
            gap_y = hb.y - (cb.y + cb.height)
            # Confirm the ruby sits tightly above the host, not below or on a separate row.
            if (
                cb.height <= hb.height * 0.78
                and -0.4 * hb.height <= gap_y <= 0.25 * hb.height
                and (cb.y + cb.height / 2.0) < (hb.y + hb.height / 2.0)
            ):
                return j
        elif (
            cand.orientation == TextOrientation.VERTICAL
            and host.orientation == TextOrientation.VERTICAL
        ):
            v_overlap = _overlap_1d(cb.y, cb.y + cb.height, hb.y, hb.y + hb.height)
            if v_overlap < 0.4 * cb.height:
                continue
            gap_x = cb.x - (hb.x + hb.width)
            if cb.width <= hb.width * 0.72 and -0.35 * hb.width <= gap_x <= 0.9 * hb.width:
                return j
    return None


def _merge_block_group(group: Sequence[OcrBlock], separator: str = "") -> OcrBlock:
    bbox = _union_rect([b.bbox for b in group])
    confs = [b.confidence for b in group if b.confidence is not None]
    avg_conf = round(sum(confs) / len(confs), 4) if confs else None
    text = separator.join(b.text for b in group)
    return OcrBlock(
        text=text,
        bbox=bbox,
        orientation=group[0].orientation,
        confidence=avg_conf,
        backdrop_hex=group[0].backdrop_hex,
    )


def _merge_horizontal_same_row(blocks: Sequence[OcrBlock]) -> list[OcrBlock]:
    if len(blocks) <= 1:
        return list(blocks)

    # Group into visual rows first so slight y-jitter never reverses L->R fragment order.
    by_y = sorted(blocks, key=lambda b: (b.bbox.y + b.bbox.height / 2.0, b.bbox.x))
    rows: list[list[OcrBlock]] = []
    for block in by_y:
        cy = block.bbox.y + block.bbox.height / 2.0
        placed = False
        for row in rows:
            ref = row[0].bbox
            ref_cy = ref.y + ref.height / 2.0
            if abs(cy - ref_cy) <= max(ref.height, block.bbox.height) * 0.45:
                row.append(block)
                placed = True
                break
        if not placed:
            rows.append([block])

    result: list[OcrBlock] = []
    for row in rows:
        row_ltr = sorted(row, key=lambda b: b.bbox.x)
        merged_row: list[OcrBlock] = [row_ltr[0]]
        for block in row_ltr[1:]:
            prev = merged_row[-1]
            pb, bb = prev.bbox, block.bbox
            ref_h = max(pb.height, bb.height)
            gap_x = bb.x - (pb.x + pb.width)
            is_cjk_pair = _has_cjk_or_kana(prev.text) or _has_cjk_or_kana(block.text)
            max_gap = ref_h * (0.9 if is_cjk_pair else 0.25)
            if -ref_h * 0.2 <= gap_x <= max_gap:
                merged_row[-1] = _merge_block_group((prev, block), separator="")
            else:
                merged_row.append(block)
        result.extend(merged_row)
    return result


def _merge_horizontal_wrapped_lines(blocks: Sequence[OcrBlock]) -> list[OcrBlock]:
    if len(blocks) <= 1:
        return list(blocks)

    ordered = sorted(blocks, key=lambda b: (b.bbox.y, b.bbox.x))
    merged: list[OcrBlock] = []
    for block in ordered:
        if not merged or block.orientation != TextOrientation.HORIZONTAL:
            merged.append(block)
            continue
        prev = merged[-1]
        if prev.orientation != TextOrientation.HORIZONTAL:
            merged.append(block)
            continue
        if not (_has_cjk_or_kana(prev.text) and _has_cjk_or_kana(block.text)):
            merged.append(block)
            continue
        if prev.text.endswith(_CLOSING_QUOTE_CHARS) or block.text.startswith(_OPENING_QUOTE_CHARS):
            merged.append(block)
            continue
        pb, bb = prev.bbox, block.bbox
        # Only wrap wide dialogue-like lines so short stacked menu labels stay separate.
        if min(pb.width, bb.width) < 0.25:
            merged.append(block)
            continue
        ref_h = max(pb.height, bb.height)
        min_h = min(pb.height, bb.height)
        gap_y = bb.y - (pb.y + pb.height)
        h_overlap = _overlap_1d(pb.x, pb.x + pb.width, bb.x, bb.x + bb.width)
        same_size = ref_h / max(min_h, 1e-6) <= 1.45
        if (
            same_size
            and -0.45 * ref_h <= gap_y <= 0.25 * ref_h
            and h_overlap >= 0.5 * min(pb.width, bb.width)
        ):
            merged[-1] = _merge_block_group((prev, block), separator="")
        else:
            merged.append(block)
    return merged


def _should_merge_vertical_pair(a: OcrBlock, b: OcrBlock) -> bool:
    ab, bb = a.bbox, b.bbox
    v_overlap = _overlap_1d(ab.y, ab.y + ab.height, bb.y, bb.y + bb.height)
    min_h = min(ab.height, bb.height)
    max_h = max(ab.height, bb.height)
    if min_h <= 0.0 or v_overlap < 0.35 * min_h:
        return False
    if max_h / min_h > 2.4:
        return False
    gap_x = max(ab.x - (bb.x + bb.width), bb.x - (ab.x + ab.width))
    max_w = max(ab.width, bb.width)
    return gap_x <= max_w * 0.95


def _merge_vertical_bubbles(blocks: Sequence[OcrBlock]) -> list[OcrBlock]:
    n = len(blocks)
    if n <= 1:
        return list(blocks)

    parent = list(range(n))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(x: int, y: int) -> None:
        rx, ry = find(x), find(y)
        if rx != ry:
            parent[ry] = rx

    for i in range(n):
        for j in range(i + 1, n):
            if _should_merge_vertical_pair(blocks[i], blocks[j]):
                union(i, j)

    groups: dict[int, list[OcrBlock]] = {}
    for idx, block in enumerate(blocks):
        groups.setdefault(find(idx), []).append(block)

    merged: list[OcrBlock] = []
    for group in groups.values():
        group_sorted = sorted(group, key=lambda b: (-(b.bbox.x + b.bbox.width / 2.0), b.bbox.y))
        merged.append(_merge_block_group(group_sorted, separator=""))
    return merged


def merge_nearby_blocks(blocks: Sequence[OcrBlock]) -> list[OcrBlock]:
    """Merge split same-row fragments, wrapped dialogue lines, and vertical speech-bubble strips."""
    horizontal = [b for b in blocks if b.orientation == TextOrientation.HORIZONTAL]
    vertical = [b for b in blocks if b.orientation == TextOrientation.VERTICAL]

    merged_h = _merge_horizontal_wrapped_lines(_merge_horizontal_same_row(horizontal))
    merged_v = _merge_vertical_bubbles(vertical)
    return sort_blocks_reading_order(merged_h + merged_v)


def postprocess_ocr_blocks(
    blocks: Sequence[OcrBlock],
    *,
    min_confidence: float = 0.60,
    frame: CaptureFrame | None = None,
) -> list[OcrBlock]:
    """Run furigana cover-up masking, noise filtering, block merging, and backdrop re-sampling."""
    # Absorb low-confidence ruby (e.g., tiny 0.45-0.59 hiragana) into kanji host bboxes first.
    pre_ruby = suppress_furigana(
        filter_noise_blocks(blocks, min_confidence=min(min_confidence, 0.40)),
        min_host_confidence=min_confidence,
    )
    cleaned = filter_noise_blocks(pre_ruby, min_confidence=min_confidence)
    merged = merge_nearby_blocks(cleaned)
    if frame is None:
        return merged

    return [
        OcrBlock(
            text=b.text,
            bbox=b.bbox,
            orientation=b.orientation,
            confidence=b.confidence,
            backdrop_hex=sample_border_hex(frame, b.bbox),
        )
        for b in merged
    ]
