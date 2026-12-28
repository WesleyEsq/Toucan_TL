# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Wesley Esquivel

"""Offline unit tests for streaming SHA-256 downloader and safe archive extraction."""

from __future__ import annotations

import asyncio
import hashlib
import tempfile
import unittest
import zipfile
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from toucantl_engine.core.errors import StorageError
from toucantl_engine.storage.downloader import (
    HYMT3_EXPECTED_SHA256,
    LLAMA_RELEASE_TAG,
    DownloadAsset,
    download_file_verified,
    download_hymt3_pack,
    extract_llama_archive,
    llama_release_asset_pattern,
    resolve_llama_release_asset,
)


class _FakeStreamResponse:
    def __init__(self, status_code: int, chunks: list[bytes]) -> None:
        self.status_code = status_code
        total = sum(len(c) for c in chunks)
        self.headers = {"content-length": str(total)}
        self._chunks = chunks

    async def __aenter__(self) -> _FakeStreamResponse:
        return self

    async def __aexit__(self, *_args: Any) -> None:
        return None

    async def aiter_bytes(self, chunk_size: int = 1024) -> AsyncIterator[bytes]:
        for chunk in self._chunks:
            yield chunk


class _FakeAsyncClient:
    def __init__(self, response: _FakeStreamResponse) -> None:
        self._response = response

    def stream(self, _method: str, _url: str, follow_redirects: bool = True) -> _FakeStreamResponse:
        return self._response


class DownloaderTest(unittest.IsolatedAsyncioTestCase):
    async def test_download_verifies_sha256_and_reports_progress(self) -> None:
        data = b"hello toucantl model bytes"
        expected_sha = hashlib.sha256(data).hexdigest()
        progress: list[tuple[int, int]] = []
        asset = DownloadAsset(
            id="sample",
            filename="sample.gguf",
            url="https://example.invalid/sample.gguf",
            sha256=expected_sha,
        )

        with tempfile.TemporaryDirectory() as tmp:
            dest_dir = Path(tmp)
            client = _FakeAsyncClient(_FakeStreamResponse(200, [data[:10], data[10:]]))
            path = await download_file_verified(
                asset,
                dest_dir,
                on_progress=lambda done, total: progress.append((done, total)),
                client=client,
            )
            self.assertEqual(path.read_bytes(), data)
            self.assertEqual(progress[-1], (len(data), len(data)))
            self.assertFalse((dest_dir / ".sample.gguf.part").exists())

    async def test_checksum_mismatch_deletes_part_file_and_raises(self) -> None:
        asset = DownloadAsset(
            id="bad",
            filename="bad.gguf",
            url="https://example.invalid/bad.gguf",
            sha256="0" * 64,
        )
        with tempfile.TemporaryDirectory() as tmp:
            dest_dir = Path(tmp)
            client = _FakeAsyncClient(_FakeStreamResponse(200, [b"corrupted"]))
            with self.assertRaises(StorageError) as ctx:
                await download_file_verified(asset, dest_dir, client=client)
            self.assertEqual(ctx.exception.code, "model_checksum_mismatch")
            self.assertFalse((dest_dir / "bad.gguf").exists())
            self.assertFalse((dest_dir / ".bad.gguf.part").exists())

    async def test_cancel_cleans_up_part_file(self) -> None:
        cancel = asyncio.Event()
        cancel.set()
        asset = DownloadAsset(
            id="cancel",
            filename="cancel.gguf",
            url="https://example.invalid/cancel.gguf",
        )
        with tempfile.TemporaryDirectory() as tmp:
            dest_dir = Path(tmp)
            client = _FakeAsyncClient(_FakeStreamResponse(200, [b"chunk"]))
            with self.assertRaises(StorageError) as ctx:
                await download_file_verified(asset, dest_dir, cancel_event=cancel, client=client)
            self.assertEqual(ctx.exception.code, "download_cancelled")
            self.assertFalse((dest_dir / ".cancel.gguf.part").exists())

    def test_extract_rejects_path_traversal_entries(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            archive = tmp_path / "evil.zip"
            with zipfile.ZipFile(archive, "w") as zf:
                zf.writestr("../escape.txt", "nope")
            with self.assertRaises(StorageError) as ctx:
                extract_llama_archive(archive, tmp_path / "out")
            self.assertEqual(ctx.exception.code, "archive_unsafe_path")

    def test_release_asset_patterns_match_windows_and_linux(self) -> None:
        self.assertTrue(
            llama_release_asset_pattern("linux", "cpu").match("llama-b1234-bin-ubuntu-x64.tar.gz")
        )
        self.assertTrue(
            llama_release_asset_pattern("linux", "vulkan").match(
                "llama-b1234-bin-ubuntu-vulkan-x64.tar.gz"
            )
        )
        self.assertTrue(
            llama_release_asset_pattern("win32", "cpu").match("llama-b1234-bin-win-cpu-x64.zip")
        )
        self.assertTrue(
            llama_release_asset_pattern("win32", "vulkan").match(
                "llama-b1234-bin-win-vulkan-x64.zip"
            )
        )

    async def test_pinned_release_assets_have_sha256_digests_and_match_tag(self) -> None:
        self.assertEqual(len(HYMT3_EXPECTED_SHA256), 64)
        for platform_name in ("linux", "win32"):
            for backend in ("cpu", "vulkan"):
                asset = await resolve_llama_release_asset(
                    backend,  # type: ignore[arg-type]
                    platform=platform_name,
                )
                self.assertIn(LLAMA_RELEASE_TAG, asset.filename)
                self.assertIn(LLAMA_RELEASE_TAG, asset.url)
                self.assertIsNotNone(asset.sha256)
                assert asset.sha256 is not None
                self.assertEqual(len(asset.sha256), 64)

    async def test_download_hymt3_pack_respects_pre_set_cancel_event(self) -> None:
        cancel = asyncio.Event()
        cancel.set()
        with self.assertRaises(StorageError) as ctx:
            await download_hymt3_pack(backend="cpu", cancel_event=cancel)
        self.assertEqual(ctx.exception.code, "download_cancelled")


if __name__ == "__main__":
    unittest.main()
