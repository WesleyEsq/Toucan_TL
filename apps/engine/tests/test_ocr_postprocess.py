# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Wesley Esquivel

"""Offline unit tests for OCR confidence filtering, furigana suppression, and block merging."""

from __future__ import annotations

import unittest

from toucantl_engine.core.ocr_postprocess import (
    filter_by_source_script,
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

    def test_same_row_merge_never_glues_giant_logo_to_distant_small_button(self) -> None:
        blocks = [
            _block("その花ひちにくちづけを", 0.01, 0.67, 0.75, 0.27, confidence=0.83),
            _block("lood", 0.85, 0.66, 0.10, 0.06, confidence=0.88),
        ]
        merged = merge_nearby_blocks(blocks)
        self.assertEqual([b.text for b in merged], ["その花ひちにくちづけを", "lood"])

    def test_filter_by_source_script_drops_english_ui_urls_numbers_and_single_icons(self) -> None:
        blocks = [
            _block("佳織", 0.06, 0.63, 0.08, 0.06),
            _block("レベル：1", 0.62, 0.25, 0.20, 0.06),
            _block("stort", 0.85, 0.58, 0.10, 0.06),
            _block("Save", 0.32, 0.95, 0.06, 0.04),
            _block("94", 0.88, 0.19, 0.05, 0.08),
            _block("https://sociabuzz.co/yumemangaid", 0.05, 0.95, 0.35, 0.02),
            _block("f", 0.01, 0.97, 0.03, 0.03),
        ]
        ja_kept = filter_by_source_script(blocks, source_lang="ja")
        self.assertEqual([b.text for b in ja_kept], ["佳織", "レベル：1"])

        latin_kept = filter_by_source_script(blocks, source_lang="en")
        self.assertEqual([b.text for b in latin_kept], ["佳織", "レベル：1", "stort", "Save"])

    def test_2d_horizontal_clustering_merges_comic_bubbles_and_repairs_hyphens(self) -> None:
        blocks = [
            # Two side-by-side bubbles interleaved by y-coordinate.
            _block("JANGAN", 0.471, 0.104, 0.105, 0.021),
            _block("OH,", 0.119, 0.121, 0.053, 0.025),
            _block("TIDUR", 0.480, 0.129, 0.087, 0.021),
            _block("BERHE-", 0.095, 0.141, 0.101, 0.021),
            _block("LARUT", 0.481, 0.153, 0.085, 0.021),
            _block("NTILAH.", 0.096, 0.161, 0.097, 0.021),
            _block("MALAM!", 0.480, 0.179, 0.097, 0.019),
            # Reduplication hyphen must stay intact.
            _block("APA-", 0.117, 0.460, 0.068, 0.022),
            _block("APA!", 0.117, 0.476, 0.066, 0.024),
        ]
        merged = merge_nearby_blocks(blocks)
        self.assertEqual(
            [b.text for b in merged],
            [
                "OH, BERHENTILAH.",
                "JANGAN TIDUR LARUT MALAM!",
                "APA-APA!",
            ],
        )

    def test_aspect_ratio_bridges_ellipsis_equally_on_16_9_and_wide_crop(self) -> None:
        # 40px-tall text on 1920x1080 (h=0.037) with a 90px ellipsis gap (gap_x=0.047).
        full_screen_blocks = [
            _block("「まったく", 0.055, 0.800, 0.159, 0.055),
            _block("知性溢れるとか、", 0.259, 0.801, 0.265, 0.055),
            _block("当に自信家よね、美夜は」", 0.040, 0.860, 0.385, 0.055),
        ]
        merged = merge_nearby_blocks(full_screen_blocks, aspect_ratio=1920 / 1080)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0].text, "「まったく知性溢れるとか、当に自信家よね、美夜は」")

    def test_same_row_merge_handles_overlapping_rapidocr_punctuation_polygons(self) -> None:
        # Exact logged coordinates from a cropped VN session (aspect=5.20).
        case_a = [
            _block("「ええっ？", 0.103, 0.385, 0.134, 0.234),
            _block("私、", 0.258, 0.391, 0.069, 0.217),
            _block("今笑っていた？」", 0.304, 0.385, 0.241, 0.227),
        ]
        merged_a = merge_nearby_blocks(case_a, aspect_ratio=1580 / 304)
        self.assertEqual([b.text for b in merged_a], ["「ええっ？私、今笑っていた？」"])

        case_b = [
            _block("美夜", 0.131, 0.194, 0.081, 0.214),
            _block("「ええ、笑っていたわ。とても可愛いけど", 0.103, 0.388, 0.544, 0.220),
            _block("ど……なんかちょっ", 0.628, 0.391, 0.247, 0.220),
            _block("と、引くわね」", 0.091, 0.586, 0.193, 0.214),
        ]
        merged_b = merge_nearby_blocks(case_b, aspect_ratio=1580 / 304)
        self.assertEqual(
            [b.text for b in merged_b],
            ["美夜", "「ええ、笑っていたわ。とても可愛いけどど……なんかちょっと、引くわね」"],
        )

        # Duplicate detections overlapping >50% of the shorter box must stay separate.
        dup = [
            _block("あいう", 0.10, 0.40, 0.20, 0.10),
            _block("あいう", 0.12, 0.40, 0.20, 0.10),
        ]
        merged_dup = merge_nearby_blocks(dup, aspect_ratio=4.0)
        self.assertEqual(len(merged_dup), 2)


if __name__ == "__main__":
    unittest.main()
