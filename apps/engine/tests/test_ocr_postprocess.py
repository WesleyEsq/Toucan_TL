"""Offline unit tests for OCR confidence filtering, furigana suppression, and block merging."""

from __future__ import annotations

import unittest

from toucantl_engine.core.ocr_postprocess import (
    filter_noise_blocks,
    merge_nearby_blocks,
    postprocess_ocr_blocks,
    suppress_furigana,
)
from toucantl_engine.core.types import NormalizedRect, OcrBlock, TextOrientation


def _block(
    text: str,
    x: float,
    y: float,
    w: float,
    h: float,
    orientation: TextOrientation = TextOrientation.HORIZONTAL,
    confidence: float | None = 0.95,
    backdrop_hex: str | None = "#fefefe",
) -> OcrBlock:
    return OcrBlock(
        text=text,
        bbox=NormalizedRect(x, y, w, h),
        orientation=orientation,
        confidence=confidence,
        backdrop_hex=backdrop_hex,
    )


class OcrPostprocessTest(unittest.TestCase):
    def test_filter_noise_blocks_drops_low_confidence_punctuation_and_slider_zeros(self) -> None:
        blocks = [
            _block("マルス", 0.6, 0.1, 0.1, 0.05, confidence=0.95),
            _block('"', 0.66, 0.97, 0.02, 0.02, confidence=0.53),
            _block("...", 0.2, 0.2, 0.05, 0.03, confidence=0.92),
            _block("000000", 0.42, 0.07, 0.30, 0.08, confidence=0.80),
            _block("Eile", 0.53, 0.71, 0.07, 0.17, confidence=0.31),
            _block("HP:18/18", 0.6, 0.3, 0.2, 0.05, confidence=0.99),
            _block("94", 0.88, 0.18, 0.05, 0.08, confidence=0.99),
        ]
        kept = filter_noise_blocks(blocks, min_confidence=0.60)
        self.assertEqual([b.text for b in kept], ["マルス", "HP:18/18", "94"])

    def test_suppress_furigana_removes_small_kana_above_horizontal_kanji(self) -> None:
        blocks = [
            _block("しんちょう", 0.125, 0.575, 0.134, 0.045, confidence=0.99),
            _block("慎重", 0.150, 0.604, 0.088, 0.067, confidence=0.98),
            # Normal dialogue lines of equal height must stay untouched.
            _block("あまね、待って", 0.10, 0.10, 0.30, 0.06, confidence=0.99),
            _block("旧塔の鍵だよ", 0.10, 0.16, 0.28, 0.06, confidence=0.99),
        ]
        kept = suppress_furigana(blocks)
        self.assertEqual([b.text for b in kept], ["慎重", "あまね、待って", "旧塔の鍵だよ"])
        # Host bbox should expand upward to cover the suppressed furigana pixels.
        self.assertAlmostEqual(kept[0].bbox.y, 0.575, places=3)
        self.assertAlmostEqual(kept[0].bbox.x, 0.125, places=3)

    def test_suppress_furigana_keeps_katakana_speaker_and_choice_lines(self) -> None:
        blocks = [
            _block("ココア", 0.118, 0.747, 0.097, 0.049),
            _block("「ところで…お金がないから、おごってよ」", 0.082, 0.832, 0.456, 0.059),
            _block("でも", 0.205, 0.770, 0.094, 0.054),
            _block("「全然。捕まるほうが悪いんだよ。」", 0.176, 0.828, 0.670, 0.067),
            # Actual 3DS hiragana ruby hugging 个性的.
            _block("こせいてき", 0.109, 0.742, 0.134, 0.050),
            _block("個性的", 0.113, 0.775, 0.128, 0.067),
        ]
        kept = suppress_furigana(blocks)
        self.assertEqual(
            [b.text for b in kept],
            [
                "ココア",
                "「ところで…お金がないから、おごってよ」",
                "でも",
                "「全然。捕まるほうが悪いんだよ。」",
                "個性的",
            ],
        )

    def test_suppress_furigana_removes_narrow_kana_beside_vertical_kanji(self) -> None:
        blocks = [
            _block(
                "おれ",
                0.242,
                0.10,
                0.015,
                0.08,
                orientation=TextOrientation.VERTICAL,
            ),
            _block(
                "俺の悪霊が",
                0.205,
                0.08,
                0.036,
                0.22,
                orientation=TextOrientation.VERTICAL,
            ),
        ]
        kept = suppress_furigana(blocks)
        self.assertEqual([b.text for b in kept], ["俺の悪霊が"])

    def test_merge_horizontal_same_row_and_wrapped_dialogue_but_keep_choices_split(self) -> None:
        # Same-row split fragment (PC-98 zoo) + wrapped dialogue (PC-98 dining) + distinct choices.
        blocks = [
            _block("「動物は自然の中が一番だね。」", 0.20, 0.695, 0.56, 0.07),
            _block("「でも", 0.20, 0.768, 0.09, 0.055),
            _block("動物園がないとなぁ。」", 0.32, 0.762, 0.42, 0.07),
            _block("「全然。捕まるほうが悪いんだよ。」", 0.18, 0.828, 0.67, 0.067),
        ]
        merged = merge_nearby_blocks(blocks)
        self.assertEqual(
            [b.text for b in merged],
            [
                "「動物は自然の中が一番だね。」",
                "「でも動物園がないとなぁ。」",
                "「全然。捕まるほうが悪いんだよ。」",
            ],
        )

        wrapped = [
            _block(
                "僕は自分の食器をカウンターへと運んだ。そこにはすで", 0.195, 0.616, 0.632, 0.055
            ),
            _block("に結構な量の食器が山のように積まれている。", 0.174, 0.661, 0.513, 0.048),
        ]
        merged_wrapped = merge_nearby_blocks(wrapped)
        self.assertEqual(len(merged_wrapped), 1)
        self.assertEqual(
            merged_wrapped[0].text,
            "僕は自分の食器をカウンターへと運んだ。そこにはすでに結構な量の食器が山のように積まれている。",
        )

    def test_merge_vertical_manga_bubble_strips_right_to_left(self) -> None:
        blocks = [
            _block("てめーら", 0.174, 0.018, 0.027, 0.115, TextOrientation.VERTICAL, 0.99),
            _block("見えな", 0.153, 0.019, 0.027, 0.090, TextOrientation.VERTICAL, 0.99),
            _block("かったのか！", 0.129, 0.019, 0.036, 0.158, TextOrientation.VERTICAL, 0.99),
            # Separate bubble far to the right.
            _block("ああああー", 0.403, 0.154, 0.027, 0.135, TextOrientation.VERTICAL, 0.98),
        ]
        merged = merge_nearby_blocks(blocks)
        self.assertEqual(len(merged), 2)
        self.assertEqual(merged[0].text, "ああああー")
        self.assertEqual(merged[1].text, "てめーら見えなかったのか！")
        self.assertAlmostEqual(merged[1].bbox.x, 0.129, places=3)
        self.assertAlmostEqual(merged[1].bbox.width, 0.072, places=3)

    def test_postprocess_pipeline_combines_all_stages(self) -> None:
        blocks = [
            _block("しんちょう", 0.125, 0.575, 0.134, 0.045, confidence=0.99),
            _block("慎重", 0.150, 0.604, 0.088, 0.067, confidence=0.98),
            _block("0000", 0.48, 0.24, 0.22, 0.07, confidence=0.81),
            # Low-confidence vertical kanji noise must NOT swallow a real hiragana bubble beside it.
            _block("力场", 0.0, 0.43, 0.039, 0.10, TextOrientation.VERTICAL, confidence=0.47),
            _block("どうだ", 0.06, 0.437, 0.024, 0.072, TextOrientation.VERTICAL, confidence=0.96),
        ]
        result = postprocess_ocr_blocks(blocks, min_confidence=0.60)
        self.assertEqual([b.text for b in result], ["どうだ", "慎重"])


if __name__ == "__main__":
    unittest.main()
