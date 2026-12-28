# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Wesley Esquivel

"""Offline tests for EngineService orchestration, OCR language switching, and config safety."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path
from typing import Any

from toucantl_engine.core.engine_service import EngineService
from toucantl_engine.core.errors import ProviderError
from toucantl_engine.core.types import (
    CaptureFrame,
    CaptureTarget,
    LanguageCode,
    OcrBlock,
    SecretString,
)
from toucantl_engine.ocr import OcrCapabilities
from toucantl_engine.storage.secrets import InMemorySecretStore


class _FakeOcrEngine:
    def __init__(self, language: LanguageCode) -> None:
        self.language = language
        self.capabilities = OcrCapabilities(
            id=f"fake_ocr:{language.value}",
            supported_languages=(language,),
            supports_vertical_text=True,
            returns_bounding_boxes=True,
        )

    def recognize_frame(self, _frame: CaptureFrame) -> list[OcrBlock]:
        return []


class _FakeStream:
    def __init__(self, _fps: int) -> None:
        self.closed = False

    async def open_and_stream(
        self,
        *,
        on_frame: Callable[[CaptureFrame], None],
        stop_event: asyncio.Event,
        on_target: Callable[[CaptureTarget], None] | None = None,
    ) -> None:
        del on_frame, on_target
        await stop_event.wait()

    async def close(self) -> None:
        self.closed = True


class _FakeLlamaSidecar:
    def __init__(self) -> None:
        self.stopped = False
        self._running = True

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def base_url(self) -> str:
        return "http://127.0.0.1:41234/v1"

    @property
    def api_key(self) -> SecretString:
        return SecretString("local-tok")

    async def stop(self) -> None:
        self.stopped = True
        self._running = False


class EngineServiceTest(unittest.IsolatedAsyncioTestCase):
    async def test_start_watch_rebuilds_ocr_engine_when_language_changes(self) -> None:
        created_langs: list[str] = []

        def ocr_factory(lang: LanguageCode) -> _FakeOcrEngine:
            created_langs.append(lang.value)
            return _FakeOcrEngine(lang)

        with tempfile.TemporaryDirectory() as tmp:
            service = EngineService(
                secret_store=InMemorySecretStore(),
                settings_path=Path(tmp) / "settings.json",
                ocr_factory=ocr_factory,
                stream_factory=_FakeStream,
            )
            await service.set_translation_config({"mode": "ocr_only"})

            await service.start_watch({"lang": "ja", "fps": 10})
            self.assertEqual(service.status_snapshot().ocr_backend, "fake_ocr:ja")
            await service.stop_watch(reason="user_stopped")

            # Same language reuses the warm OCR engine.
            await service.start_watch({"lang": "ja", "fps": 10})
            self.assertEqual(created_langs, ["ja"])
            await service.stop_watch(reason="user_stopped")

            # Switching language drops and rebuilds OCR for the new script.
            await service.start_watch({"lang": "ko", "fps": 10})
            self.assertEqual(created_langs, ["ja", "ko"])
            self.assertEqual(service.status_snapshot().ocr_backend, "fake_ocr:ko")
            await service.shutdown()

    async def test_clear_translation_key_preserves_llama_backend(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            secrets = InMemorySecretStore()
            service = EngineService(
                secret_store=secrets,
                settings_path=Path(tmp) / "settings.json",
            )
            await service.set_translation_config(
                {
                    "mode": "cloud_byok",
                    "llama_backend": "vulkan",
                    "base_url": "https://api.openai.com/v1",
                    "model": "gpt-4o-mini",
                    "api_key": "sk-keep-backend",
                }
            )
            cleared = await service.clear_translation_key()
            self.assertEqual(cleared["mode"], "ocr_only")
            self.assertEqual(cleared["llama_backend"], "vulkan")
            self.assertFalse(cleared["has_api_key"])
            await service.shutdown()

    async def test_failed_config_validation_leaves_sidecar_and_settings_intact(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            secrets = InMemorySecretStore()
            settings_path = Path(tmp) / "settings.json"
            service = EngineService(
                secret_store=secrets,
                settings_path=settings_path,
            )
            await service.set_translation_config({"mode": "ocr_only", "llama_backend": "vulkan"})

            fake_sidecar = _FakeLlamaSidecar()
            service._llama_sidecar = fake_sidecar  # type: ignore[assignment]
            service._llama_backend_running = "vulkan"

            # Switching to cloud_byok with no API key must fail without stopping llama_sidecar.
            with self.assertRaises(ProviderError) as ctx:
                await service.set_translation_config(
                    {
                        "mode": "cloud_byok",
                        "base_url": "https://api.openai.com/v1",
                        "model": "gpt-4o-mini",
                    }
                )
            self.assertEqual(ctx.exception.code, "missing_api_key")
            self.assertFalse(fake_sidecar.stopped)
            self.assertEqual(service.translation_config_payload()["mode"], "ocr_only")

            # Invalid base_url with a submitted api_key must NOT store the key or stop sidecar.
            with self.assertRaises(ProviderError) as ctx2:
                await service.set_translation_config(
                    {
                        "mode": "cloud_byok",
                        "base_url": "ftp://not-http.invalid",
                        "model": "gpt-4o-mini",
                        "api_key": "sk-should-not-persist",
                    }
                )
            self.assertEqual(ctx2.exception.code, "invalid_base_url")
            self.assertFalse(fake_sidecar.stopped)
            self.assertFalse(service.translation_config_payload()["has_api_key"])

            service._llama_sidecar = None
            await service.shutdown()

    async def test_session_id_is_unified_and_bumps_on_config_and_crop(self) -> None:
        events: list[tuple[str, dict[str, Any]]] = []
        with tempfile.TemporaryDirectory() as tmp:
            service = EngineService(
                emit_event=lambda name, payload: events.append((name, payload)),
                secret_store=InMemorySecretStore(),
                settings_path=Path(tmp) / "settings.json",
                ocr_factory=_FakeOcrEngine,
                stream_factory=_FakeStream,
            )
            s0 = int(service.status_snapshot().session_id)
            await service.set_translation_config({"mode": "ocr_only"})
            s1 = int(service.status_snapshot().session_id)
            self.assertGreater(s1, s0)
            assert service._translation_session is not None
            self.assertEqual(int(service._translation_session.session_id), s1)

            await service.set_crop_region(
                {"rect": {"x": 0.1, "y": 0.2, "width": 0.5, "height": 0.5}}
            )
            s2 = int(service.status_snapshot().session_id)
            self.assertGreater(s2, s1)
            self.assertEqual(int(service._translation_session.session_id), s2)

            await service.start_watch({"lang": "ja", "fps": 10})
            s3 = int(service.status_snapshot().session_id)
            self.assertGreater(s3, s2)
            self.assertEqual(int(service._translation_session.session_id), s3)
            await service.shutdown()

    def test_translation_config_payload_reports_per_backend_install_flags(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            service = EngineService(
                secret_store=InMemorySecretStore(),
                settings_path=Path(tmp) / "settings.json",
            )
            payload = service.translation_config_payload()
            backends = payload["hymt3_installed_backends"]
            self.assertIsInstance(backends["cpu"], bool)
            self.assertIsInstance(backends["vulkan"], bool)
            self.assertEqual(payload["hymt3_installed"], backends[payload["llama_backend"]])


if __name__ == "__main__":
    unittest.main()
