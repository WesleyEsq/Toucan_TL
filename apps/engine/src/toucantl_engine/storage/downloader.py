# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Wesley Esquivel

"""SHA-256 verified streaming downloader and `llama-server` asset resolution."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import os
import re
import shutil
import sys
import tarfile
import tempfile
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from toucantl_engine.core.errors import StorageError
from toucantl_engine.ocr.models import default_models_dir, sha256_file

LlamaBackend = Literal["cpu", "vulkan"]
ProgressCallback = Callable[[int, int], None]

HYMT3_PACK_ID = "hymt3-1.8b-q4_k_m"
HYMT3_FILENAME = "Hy-MT3-1.8B-Q4_K_M.gguf"
HYMT3_REVISION = "02969629feae5b30a9c084179517a5de188f8862"
HYMT3_URL = (
    f"https://huggingface.co/tencent/Hy-MT3-1.8B-GGUF/resolve/{HYMT3_REVISION}/{HYMT3_FILENAME}"
)
HYMT3_EXPECTED_SHA256 = "bae6e591103654ff43ef0de7d1492f6e6df1f955505f6bb2cc52e86fc399a942"

LLAMA_RELEASE_TAG = "b13762"
_LLAMA_RELEASE_BASE = f"https://github.com/ggml-org/llama.cpp/releases/download/{LLAMA_RELEASE_TAG}"


@dataclass(frozen=True, slots=True)
class DownloadAsset:
    """Remote artifact descriptor for verified streaming download."""

    id: str
    filename: str
    url: str
    sha256: str | None = None


_PINNED_LLAMA_ASSETS: dict[tuple[str, LlamaBackend], DownloadAsset] = {
    ("linux", "cpu"): DownloadAsset(
        id="llama-server-cpu",
        filename=f"llama-{LLAMA_RELEASE_TAG}-bin-ubuntu-x64.tar.gz",
        url=f"{_LLAMA_RELEASE_BASE}/llama-{LLAMA_RELEASE_TAG}-bin-ubuntu-x64.tar.gz",
        sha256="f310e79f14c011ff1bbecd1bd9699abb58dc99fd5f2e0e5db6980ee5896d4701",
    ),
    ("linux", "vulkan"): DownloadAsset(
        id="llama-server-vulkan",
        filename=f"llama-{LLAMA_RELEASE_TAG}-bin-ubuntu-vulkan-x64.tar.gz",
        url=f"{_LLAMA_RELEASE_BASE}/llama-{LLAMA_RELEASE_TAG}-bin-ubuntu-vulkan-x64.tar.gz",
        sha256="0819d672a38dfb910f92ae3350a096e895e116fcd0c23645d235c15cbb59cb99",
    ),
    ("win32", "cpu"): DownloadAsset(
        id="llama-server-cpu",
        filename=f"llama-{LLAMA_RELEASE_TAG}-bin-win-cpu-x64.zip",
        url=f"{_LLAMA_RELEASE_BASE}/llama-{LLAMA_RELEASE_TAG}-bin-win-cpu-x64.zip",
        sha256="cfce628e9e7cd1b917cbfe371a20664ae53ac45dda018f9acca37d7a74f00dfe",
    ),
    ("win32", "vulkan"): DownloadAsset(
        id="llama-server-vulkan",
        filename=f"llama-{LLAMA_RELEASE_TAG}-bin-win-vulkan-x64.zip",
        url=f"{_LLAMA_RELEASE_BASE}/llama-{LLAMA_RELEASE_TAG}-bin-win-vulkan-x64.zip",
        sha256="c2c15296dce33e3a2b84450fa0435e5531a989bd639734a44f28508d10dbdb56",
    ),
}


def default_hymt3_dir() -> Path:
    """Return the OS app-data directory holding the offline `Hy-MT3-1.8B` pack."""
    return default_models_dir() / "hymt3"


def default_llama_runtime_dir(backend: LlamaBackend = "cpu") -> Path:
    """Return the OS app-data directory holding the standalone `llama-server` binary."""
    return default_models_dir() / "llama_server" / backend


def find_llama_server_binary(root: Path) -> Path | None:
    """Locate the `llama-server` executable inside an extracted runtime directory."""
    if not root.is_dir():
        return None
    exe_name = "llama-server.exe" if sys.platform == "win32" else "llama-server"
    for candidate in root.rglob(exe_name):
        if candidate.is_file() and (sys.platform == "win32" or os.access(candidate, os.X_OK)):
            return candidate
    return None


def llama_release_asset_pattern(platform: str, backend: LlamaBackend) -> re.Pattern[str]:
    """Return the filename regex for official `ggml-org/llama.cpp` prebuilt binaries."""
    if platform == "win32":
        if backend == "vulkan":
            return re.compile(r"^llama-.+-bin-win-vulkan-x64\.zip$")
        return re.compile(r"^llama-.+-bin-win-cpu-x64\.zip$")
    if backend == "vulkan":
        return re.compile(r"^llama-.+-bin-ubuntu-vulkan-x64\.(tar\.gz|zip)$")
    return re.compile(r"^llama-.+-bin-ubuntu-x64\.(tar\.gz|zip)$")


def is_local_hymt3_installed(backend: LlamaBackend = "cpu") -> bool:
    """Return True when both `llama-server` for `backend` and `Hy-MT3-1.8B` GGUF exist."""
    model_path = default_hymt3_dir() / HYMT3_FILENAME
    binary = find_llama_server_binary(default_llama_runtime_dir(backend))
    return model_path.is_file() and model_path.stat().st_size > 0 and binary is not None


def _import_httpx() -> Any:
    try:
        import httpx  # type: ignore[import-not-found]
    except ImportError as exc:
        raise StorageError(
            "Model downloads require `httpx`. Install with `pip install -e '.[translate]'`.",
            code="downloader_dependency_missing",
        ) from exc
    return httpx


async def download_file_verified(
    asset: DownloadAsset,
    dest_dir: Path,
    *,
    on_progress: ProgressCallback | None = None,
    cancel_event: asyncio.Event | None = None,
    client: Any = None,
) -> Path:
    """Stream `asset` into a `.part` file, verify optional SHA-256, and move atomically."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / asset.filename

    if dest.is_file() and dest.stat().st_size > 0:
        if asset.sha256 is None:
            return dest
        actual = await asyncio.to_thread(sha256_file, dest)
        if actual == asset.sha256.lower():
            return dest

    owns_client = client is None
    if owns_client:
        httpx_mod = _import_httpx()
        client = httpx_mod.AsyncClient(follow_redirects=True, timeout=300.0)

    tmp = dest_dir / f".{asset.filename}.part"
    digest = hashlib.sha256()
    written = 0

    try:
        async with client.stream("GET", asset.url, follow_redirects=True) as resp:
            if resp.status_code >= 400:
                raise StorageError(
                    f"download failed for '{asset.id}' (HTTP {resp.status_code})",
                    code="download_http_error",
                )
            total = int(resp.headers.get("content-length") or 0)
            with tmp.open("wb") as handle:
                async for chunk in resp.aiter_bytes(chunk_size=1024 * 256):
                    if cancel_event is not None and cancel_event.is_set():
                        raise StorageError(
                            f"download cancelled for '{asset.id}'",
                            code="download_cancelled",
                        )
                    if not chunk:
                        continue
                    handle.write(chunk)
                    digest.update(chunk)
                    written += len(chunk)
                    if on_progress is not None:
                        on_progress(written, total)

        if asset.sha256 is not None:
            actual = digest.hexdigest()
            if actual != asset.sha256.lower():
                raise StorageError(
                    f"checksum mismatch for '{asset.id}' "
                    f"(expected {asset.sha256[:12]}..., got {actual[:12]}...)",
                    code="model_checksum_mismatch",
                )

        os.replace(tmp, dest)
        return dest
    except StorageError:
        _cleanup_part(tmp)
        raise
    except Exception as exc:
        _cleanup_part(tmp)
        raise StorageError(
            f"download error for '{asset.id}': {exc}",
            code="download_error",
        ) from exc
    finally:
        if owns_client:
            await client.aclose()


def _cleanup_part(path: Path) -> None:
    if path.exists():
        with contextlib.suppress(OSError):
            path.unlink()


def extract_llama_archive(archive_path: Path, dest_dir: Path) -> Path:
    """Safely extract a `llama.cpp` zip or tar.gz archive into a clean directory."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    archive_resolved = archive_path.resolve()

    staging = Path(tempfile.mkdtemp(prefix=".extract-", dir=dest_dir.parent))
    staging_resolved = staging.resolve()
    try:
        if archive_path.name.endswith(".zip"):
            with zipfile.ZipFile(archive_path, "r") as zf:
                for member in zf.infolist():
                    target = (staging / member.filename).resolve()
                    if (
                        not str(target).startswith(str(staging_resolved) + os.sep)
                        and target != staging_resolved
                    ):
                        raise StorageError(
                            f"unsafe archive entry rejected: {member.filename}",
                            code="archive_unsafe_path",
                        )
                zf.extractall(staging)
        else:
            with tarfile.open(archive_path, "r:gz") as tf:
                for member in tf.getmembers():
                    target = (staging / member.name).resolve()
                    if (
                        not str(target).startswith(str(staging_resolved) + os.sep)
                        and target != staging_resolved
                    ):
                        raise StorageError(
                            f"unsafe archive entry rejected: {member.name}",
                            code="archive_unsafe_path",
                        )
                tf.extractall(staging, filter="data")

        if sys.platform != "win32":
            for candidate in staging.rglob("llama-server"):
                if candidate.is_file():
                    candidate.chmod(candidate.stat().st_mode | 0o111)

        if find_llama_server_binary(staging) is None:
            raise StorageError(
                f"extracted archive missing llama-server executable: {archive_path.name}",
                code="archive_missing_binary",
            )

        # Clear stale extracted files/libraries from prior versions before moving new files in.
        for existing in list(dest_dir.iterdir()):
            if existing.resolve() == archive_resolved:
                continue
            if existing.is_dir():
                shutil.rmtree(existing)
            else:
                existing.unlink()

        for entry in list(staging.iterdir()):
            shutil.move(str(entry), str(dest_dir / entry.name))
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)

    binary = find_llama_server_binary(dest_dir)
    if binary is None:
        raise StorageError(
            f"extracted archive missing llama-server executable: {archive_path.name}",
            code="archive_missing_binary",
        )
    return binary


async def resolve_llama_release_asset(
    backend: LlamaBackend,
    *,
    platform: str | None = None,
    client: Any = None,
) -> DownloadAsset:
    """Return the pinned, SHA-256 verified `ggml-org/llama.cpp` archive for OS and backend."""
    del client  # Retained for call-site compatibility; assets are statically pinned.
    raw_platform = platform if platform is not None else sys.platform
    target_platform = "win32" if raw_platform == "win32" else "linux"
    asset = _PINNED_LLAMA_ASSETS.get((target_platform, backend))
    if asset is None:
        raise StorageError(
            f"no pinned llama.cpp archive found for {target_platform}/{backend}",
            code="release_asset_not_found",
        )
    return asset


async def download_hymt3_pack(
    *,
    backend: LlamaBackend = "cpu",
    on_progress: Callable[[str, int, int], None] | None = None,
    cancel_event: asyncio.Event | None = None,
) -> tuple[Path, Path]:
    """Ensure both `llama-server` (`backend`) and `Hy-MT3-1.8B-Q4_K_M.gguf` are installed."""
    if cancel_event is not None and cancel_event.is_set():
        raise StorageError("download cancelled", code="download_cancelled")

    runtime_dir = default_llama_runtime_dir(backend)
    binary = find_llama_server_binary(runtime_dir)
    if binary is None:
        asset = await resolve_llama_release_asset(backend)
        archive = await download_file_verified(
            asset,
            runtime_dir,
            on_progress=(
                (lambda done, total: on_progress("runtime", done, total))
                if on_progress is not None
                else None
            ),
            cancel_event=cancel_event,
        )
        if cancel_event is not None and cancel_event.is_set():
            _cleanup_part(archive)
            raise StorageError("download cancelled", code="download_cancelled")
        binary = await asyncio.to_thread(extract_llama_archive, archive, runtime_dir)
        _cleanup_part(archive)

    if cancel_event is not None and cancel_event.is_set():
        raise StorageError("download cancelled", code="download_cancelled")

    model_asset = DownloadAsset(
        id=HYMT3_PACK_ID,
        filename=HYMT3_FILENAME,
        url=HYMT3_URL,
        sha256=HYMT3_EXPECTED_SHA256,
    )
    model_path = await download_file_verified(
        model_asset,
        default_hymt3_dir(),
        on_progress=(
            (lambda done, total: on_progress("model", done, total))
            if on_progress is not None
            else None
        ),
        cancel_event=cancel_event,
    )
    return binary, model_path
