# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Wesley Esquivel

"""Atomic non-secret preferences storage (`settings.json`)."""

from __future__ import annotations

import json
import os
import sys
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal

from toucantl_engine.core.errors import StorageError

TranslationMode = Literal["builtin_hymt3", "ocr_only", "local_openai", "cloud_byok"]
DataBoundary = Literal["ocr_only", "local_only", "cloud_text"]
LlamaBackend = Literal["cpu", "vulkan"]

DEFAULT_LOCAL_BASE_URL = "http://127.0.0.1:11434/v1"
DEFAULT_CLOUD_BASE_URL = "https://api.openai.com/v1"
DEFAULT_LOCAL_MODEL = "qwen2.5:7b"
DEFAULT_CLOUD_MODEL = "gpt-4o-mini"


@dataclass(frozen=True, slots=True)
class TranslationSettings:
    """Non-secret translation configuration stored in `settings.json`."""

    mode: TranslationMode = "builtin_hymt3"
    base_url: str = DEFAULT_LOCAL_BASE_URL
    model: str = DEFAULT_LOCAL_MODEL
    source_lang: str = "ja"
    target_lang: str = "en"
    stability_ms: int = 200
    llama_backend: LlamaBackend = "cpu"

    @property
    def data_boundary(self) -> DataBoundary:
        if self.mode == "ocr_only":
            return "ocr_only"
        if self.mode in {"builtin_hymt3", "local_openai"}:
            return "local_only"
        return "cloud_text"

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["data_boundary"] = self.data_boundary
        return payload


def default_config_dir() -> Path:
    """Resolve the OS-standard config directory for ToucanTL."""
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA")
        if appdata:
            return Path(appdata) / "ToucanTL"
        return Path.home() / "AppData" / "Roaming" / "ToucanTL"
    xdg = os.environ.get("XDG_CONFIG_HOME")
    if xdg:
        return Path(xdg) / "toucantl"
    return Path.home() / ".config" / "toucantl"


def default_settings_path() -> Path:
    return default_config_dir() / "settings.json"


def load_translation_settings(path: Path | None = None) -> TranslationSettings:
    """Load `TranslationSettings` from disk, returning safe defaults when missing/corrupt."""
    target = path if path is not None else default_settings_path()
    if not target.is_file():
        return TranslationSettings()
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return TranslationSettings()
    if not isinstance(raw, dict):
        return TranslationSettings()

    mode = raw.get("mode", "builtin_hymt3")
    if mode not in {"builtin_hymt3", "ocr_only", "local_openai", "cloud_byok"}:
        mode = "builtin_hymt3"

    llama_backend = raw.get("llama_backend", "cpu")
    if llama_backend not in {"cpu", "vulkan"}:
        llama_backend = "cpu"

    stability = raw.get("stability_ms", 200)
    if not isinstance(stability, int) or isinstance(stability, bool):
        stability = 200
    stability = max(0, min(2000, stability))

    base_url = str(raw.get("base_url", DEFAULT_LOCAL_BASE_URL)).strip() or DEFAULT_LOCAL_BASE_URL
    model = str(raw.get("model", DEFAULT_LOCAL_MODEL)).strip() or DEFAULT_LOCAL_MODEL
    source_lang = str(raw.get("source_lang", "ja")).strip() or "ja"
    target_lang = str(raw.get("target_lang", "en")).strip() or "en"

    return TranslationSettings(
        mode=mode,
        base_url=base_url,
        model=model,
        source_lang=source_lang,
        target_lang=target_lang,
        stability_ms=stability,
        llama_backend=llama_backend,
    )


def save_translation_settings(settings: TranslationSettings, path: Path | None = None) -> None:
    """Persist non-secret `TranslationSettings` atomically using temp file + `os.replace()`."""
    target = path if path is not None else default_settings_path()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(settings.to_dict(), ensure_ascii=False, indent=2) + "\n"
        fd, tmp_name = tempfile.mkstemp(prefix=".settings-", suffix=".tmp", dir=target.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_name, target)
        except Exception:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
            raise
    except OSError as exc:
        raise StorageError(
            f"failed to save settings.json: {exc}", code="settings_write_error"
        ) from exc
