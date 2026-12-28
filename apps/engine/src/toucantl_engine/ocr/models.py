# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Wesley Esquivel

"""Local OCR model directory resolution and SHA-256 integrity checks."""

from __future__ import annotations

import hashlib
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from toucantl_engine.core.errors import OcrError


@dataclass(frozen=True, slots=True)
class ModelAsset:
    """Pinned model artifact descriptor verified before loading."""

    id: str
    filename: str
    url: str
    sha256: str


def default_models_dir(
    env: Mapping[str, str] | None = None,
    os_name: str | None = None,
) -> Path:
    """Return the standard OS app-data directory for downloaded ONNX OCR models."""
    environ = os.environ if env is None else env
    platform_name = os.name if os_name is None else os_name

    if platform_name == "nt":
        local_app_data = environ.get("LOCALAPPDATA") or environ.get("APPDATA")
        if local_app_data:
            return Path(local_app_data) / "ToucanTL" / "models"
        return Path.home() / "AppData" / "Local" / "ToucanTL" / "models"

    xdg_data_home = environ.get("XDG_DATA_HOME")
    if xdg_data_home:
        return Path(xdg_data_home) / "toucantl" / "models"
    return Path.home() / ".local" / "share" / "toucantl" / "models"


def sha256_file(path: Path) -> str:
    """Compute the lowercase hex SHA-256 digest of a file using bounded chunks."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(65536):
            digest.update(chunk)
    return digest.hexdigest()


def verify_model_asset(asset: ModelAsset, models_dir: Path) -> Path:
    """Verify a pinned model file exists and matches its expected SHA-256 checksum."""
    path = models_dir / asset.filename
    if not path.is_file():
        raise OcrError(
            f"OCR model '{asset.id}' is not installed at {path}",
            code="model_missing",
        )
    actual = sha256_file(path)
    if actual != asset.sha256.lower():
        raise OcrError(
            f"checksum mismatch for OCR model '{asset.id}' "
            f"(expected {asset.sha256[:12]}..., got {actual[:12]}...)",
            code="model_checksum_mismatch",
        )
    return path
