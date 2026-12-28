# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Wesley Esquivel

"""Composable OCR pipeline: separate text/bubble detection and recognition ports."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from toucantl_engine.core.types import (
    CaptureFrame,
    LanguageCode,
    NormalizedRect,
    OcrBlock,
    TextOrientation,
)


@dataclass(frozen=True, slots=True)
class DetectedRegion:
    """Normalized text or speech-bubble region produced by a TextDetector."""

    bbox: NormalizedRect
    orientation: TextOrientation
    score: float | None = None


@dataclass(frozen=True, slots=True)
class OcrCapabilities:
    """Declarative capabilities advertised by an OCR pipeline or recognizer."""

    id: str
    supported_languages: tuple[LanguageCode, ...]
    supports_vertical_text: bool
    returns_bounding_boxes: bool


class TextDetector(Protocol):
    """Finds normalized text or speech-bubble bounding boxes in a frame."""

    def detect(self, frame: CaptureFrame) -> list[DetectedRegion]: ...


class TextRecognizer(Protocol):
    """Recognizes text inside detected regions (or whole frame)."""

    def recognize(
        self,
        frame: CaptureFrame,
        regions: list[DetectedRegion],
        language: LanguageCode,
    ) -> list[OcrBlock]: ...


class OcrPipeline:
    """Composes an interchangeable TextDetector and TextRecognizer."""

    def __init__(
        self,
        *,
        capabilities: OcrCapabilities,
        detector: TextDetector,
        recognizer: TextRecognizer,
    ) -> None:
        self._capabilities = capabilities
        self._detector = detector
        self._recognizer = recognizer

    @property
    def capabilities(self) -> OcrCapabilities:
        return self._capabilities

    def run(self, frame: CaptureFrame, language: LanguageCode) -> list[OcrBlock]:
        regions = self._detector.detect(frame)
        if not regions:
            return []
        return self._recognizer.recognize(frame, regions, language)
