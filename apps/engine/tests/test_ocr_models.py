# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Wesley Esquivel

"""Offline unit tests for OCR model manifest resolution and SHA-256 verification."""

from __future__ import annotations

import hashlib
import tempfile
import unittest
from pathlib import Path

from toucantl_engine.core.errors import OcrError
from toucantl_engine.ocr.models import (
    ModelAsset,
    default_models_dir,
    sha256_file,
    verify_model_asset,
)


class OcrModelsTest(unittest.TestCase):
    def test_default_models_dir_respects_xdg_override(self) -> None:
        path = default_models_dir(env={"XDG_DATA_HOME": "/tmp/custom-xdg"}, os_name="posix")
        self.assertEqual(path, Path("/tmp/custom-xdg/toucantl/models"))

    def test_verify_model_asset_missing_raises_ocr_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            asset = ModelAsset(
                id="test-det",
                filename="det.onnx",
                url="https://example.com/det.onnx",
                sha256="0" * 64,
            )
            with self.assertRaises(OcrError) as ctx:
                verify_model_asset(asset, Path(tmp))
            self.assertEqual(ctx.exception.code, "model_missing")

    def test_verify_model_asset_validates_and_rejects_bad_checksum(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "rec.onnx"
            content = b"onnx-test-payload"
            target.write_bytes(content)
            expected = hashlib.sha256(content).hexdigest()

            valid_asset = ModelAsset(
                id="test-rec",
                filename="rec.onnx",
                url="https://example.com/rec.onnx",
                sha256=expected,
            )
            self.assertEqual(sha256_file(target), expected)
            self.assertEqual(verify_model_asset(valid_asset, Path(tmp)), target)

            bad_asset = ModelAsset(
                id="test-rec",
                filename="rec.onnx",
                url="https://example.com/rec.onnx",
                sha256="f" * 64,
            )
            with self.assertRaises(OcrError) as ctx:
                verify_model_asset(bad_asset, Path(tmp))
            self.assertEqual(ctx.exception.code, "model_checksum_mismatch")


if __name__ == "__main__":
    unittest.main()
