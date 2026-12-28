# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Wesley Esquivel

"""RapidOCR (`rapidocr` + `onnxruntime`) adapter for local CJK text detection and recognition."""

from __future__ import annotations

import logging
import sys
import time
from collections.abc import Sequence
from typing import Any

from toucantl_engine.core.devlog import dev_log, is_dev_log_enabled
from toucantl_engine.core.errors import OcrError
from toucantl_engine.core.geometry import (
    infer_orientation,
    normalize_polygon,
    sample_border_hex,
)
from toucantl_engine.core.ocr_postprocess import postprocess_ocr_blocks
from toucantl_engine.core.types import (
    CaptureFrame,
    LanguageCode,
    OcrBlock,
    PixelFormat,
)
from toucantl_engine.ocr import OcrCapabilities

_SUPPORTED_LANGUAGES = (
    LanguageCode("ja"),
    LanguageCode("ko"),
    LanguageCode("zh"),
    LanguageCode("zh-Hans"),
    LanguageCode("zh-Hant"),
    LanguageCode("en"),
)


def _import_ocr_deps() -> tuple[Any, Any, Any]:
    try:
        import numpy as np  # type: ignore[import-not-found]
        from rapidocr import LangRec, OCRVersion, RapidOCR  # type: ignore[import-not-found]
    except ImportError as exc:
        raise OcrError(
            "RapidOCR dependencies are not installed. Install with `pip install -e '.[ocr]'`.",
            code="ocr_dependency_missing",
        ) from exc
    return np, RapidOCR, (LangRec, OCRVersion)


def _frame_to_bgr_array(np: Any, frame: CaptureFrame) -> Any:
    bpp = frame.format.bytes_per_pixel
    arr = np.frombuffer(frame.data, dtype=np.uint8).reshape((frame.height, frame.width, bpp))
    if frame.format == PixelFormat.BGRA8:
        return arr[:, :, :3].copy()
    # Convert RGB/RGBA -> BGR for OpenCV/RapidOCR conventions.
    return arr[:, :, [2, 1, 0]].copy()


def _resolve_rec_params(lang_code: str, enums: tuple[Any, Any]) -> dict[str, Any]:
    lang_rec, ocr_version = enums
    normalized = lang_code.lower()
    # rapidocr 3.10+ bundles PP-OCRv6 small (multilingual: JA/ZH/EN) offline in the wheel.
    if normalized.startswith("ko") and hasattr(lang_rec, "KOREAN"):
        return {
            "Rec.lang_type": lang_rec.KOREAN,
            "Rec.ocr_version": ocr_version.PPOCRV5,
        }
    if normalized.startswith("ja") and hasattr(ocr_version, "PPOCRV6"):
        return {
            "Det.ocr_version": ocr_version.PPOCRV6,
            "Rec.ocr_version": ocr_version.PPOCRV6,
        }
    if normalized.startswith("en") and hasattr(ocr_version, "PPOCRV6"):
        return {
            "Det.ocr_version": ocr_version.PPOCRV6,
            "Rec.ocr_version": ocr_version.PPOCRV6,
        }
    return {}


def _configure_rapidocr_logging() -> None:
    """Route RapidOCR logs strictly to stderr at ERROR+ so empty frames don't spam logs."""
    logger = logging.getLogger("RapidOCR")
    logger.setLevel(logging.ERROR)
    logger.propagate = False
    for handler in logger.handlers:
        if isinstance(handler, logging.StreamHandler):
            handler.setStream(sys.stderr)
            handler.setLevel(logging.ERROR)


class RapidOcrEngine:
    """Local ONNX OCR backend powered by the unified `rapidocr` + `onnxruntime` package."""

    def __init__(
        self,
        language: LanguageCode,
        *,
        use_cls: bool = False,
        min_confidence: float = 0.60,
    ) -> None:
        _configure_rapidocr_logging()
        np, rapid_ocr_cls, enums = _import_ocr_deps()
        _configure_rapidocr_logging()
        self._np = np
        self._language = language
        self._min_confidence = min_confidence
        params: dict[str, Any] = {
            "Global.use_cls": use_cls,
            "Global.text_score": 0.3,
        }
        params.update(_resolve_rec_params(language.value, enums))
        try:
            self._engine = rapid_ocr_cls(params=params)
        except Exception as exc:
            raise OcrError(
                f"failed to initialize RapidOCR for language '{language.value}': {exc}",
                code="ocr_init_failed",
            ) from exc

        self._capabilities = OcrCapabilities(
            id=f"rapidocr:{language.value}",
            supported_languages=_SUPPORTED_LANGUAGES,
            supports_vertical_text=True,
            returns_bounding_boxes=True,
        )

    @property
    def capabilities(self) -> OcrCapabilities:
        return self._capabilities

    def recognize_frame(self, frame: CaptureFrame) -> list[OcrBlock]:
        """Run detection + recognition on an in-memory frame and return sorted OcrBlocks."""
        t0 = time.perf_counter()
        bgr = _frame_to_bgr_array(self._np, frame)
        try:
            output = self._engine(bgr)
        except Exception as exc:
            raise OcrError(
                f"RapidOCR inference failed: {exc}", code="ocr_inference_failed"
            ) from exc

        raw_blocks = _extract_blocks(output, frame)
        merged = postprocess_ocr_blocks(
            raw_blocks,
            min_confidence=self._min_confidence,
            frame=frame,
            source_lang=self._language.value,
        )
        if is_dev_log_enabled():
            ocr_ms = (time.perf_counter() - t0) * 1000.0
            aspect = frame.width / frame.height if frame.height > 0 else 0.0
            dev_log(
                "ocr",
                f"lang={self._language.value} size={frame.width}x{frame.height} "
                f"aspect={aspect:.2f} ocr_ms={ocr_ms:.1f} raw={len(raw_blocks)} -> "
                f"merged={len(merged)}",
            )
            for idx, b in enumerate(raw_blocks):
                conf = f"{b.confidence:.2f}" if b.confidence is not None else "?"
                dev_log(
                    "ocr",
                    f"  raw[{idx}] conf={conf} "
                    f"box=({b.bbox.x:.3f},{b.bbox.y:.3f},{b.bbox.width:.3f},{b.bbox.height:.3f}) "
                    f"text={b.text!r}",
                )
            for idx, b in enumerate(merged):
                conf = f"{b.confidence:.2f}" if b.confidence is not None else "?"
                dev_log(
                    "ocr",
                    f"  out[{idx}] conf={conf} "
                    f"box=({b.bbox.x:.3f},{b.bbox.y:.3f},{b.bbox.width:.3f},{b.bbox.height:.3f}) "
                    f"text={b.text!r}",
                )
        return merged


def _extract_blocks(output: Any, frame: CaptureFrame) -> list[OcrBlock]:
    if output is None:
        return []

    raw_boxes = getattr(output, "boxes", None)
    raw_txts = getattr(output, "txts", None)
    raw_scores = getattr(output, "scores", None)

    # `boxes` is a numpy array in rapidocr 3.x, so avoid truthiness checks (`or ()`).
    if raw_boxes is None and isinstance(output, tuple) and output and isinstance(output[0], list):
        legacy_items = output[0]
        boxes: Sequence[Any] = [item[0] for item in legacy_items]
        txts: Sequence[str] = [item[1] for item in legacy_items]
        scores: Sequence[float] = [float(item[2]) for item in legacy_items]
    else:
        boxes = raw_boxes if raw_boxes is not None else ()
        txts = raw_txts if raw_txts is not None else ()
        scores = raw_scores if raw_scores is not None else ()

    blocks: list[OcrBlock] = []
    for idx, text in enumerate(txts):
        clean_text = str(text).strip()
        if not clean_text or idx >= len(boxes):
            continue
        raw_box = boxes[idx]
        points = [(float(p[0]), float(p[1])) for p in raw_box]
        bbox = normalize_polygon(points, frame.width, frame.height)
        if bbox is None:
            continue
        px_w = bbox.width * frame.width
        px_h = bbox.height * frame.height
        orientation = infer_orientation(px_w, px_h)
        confidence = float(scores[idx]) if idx < len(scores) else None
        backdrop_hex = sample_border_hex(frame, bbox)
        blocks.append(
            OcrBlock(
                text=clean_text,
                bbox=bbox,
                orientation=orientation,
                confidence=round(confidence, 4) if confidence is not None else None,
                backdrop_hex=backdrop_hex,
            )
        )
    return blocks
