# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Wesley Esquivel

"""Supervised loopback `llama-server` sidecar hosting `Hy-MT3-1.8B-Q4_K_M.gguf`."""

from __future__ import annotations

import asyncio
import os
import secrets
import socket
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from toucantl_engine.core.errors import ProviderError
from toucantl_engine.core.types import SecretString
from toucantl_engine.storage.downloader import LlamaBackend


def default_llama_threads() -> int:
    """Cap CPU threads to half of logical cores (max 4) to avoid starving games."""
    cores = os.cpu_count() or 2
    return min(4, max(1, cores // 2))


def allocate_free_loopback_port() -> int:
    """Reserve and release an OS-assigned ephemeral port on `127.0.0.1`."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@dataclass(frozen=True, slots=True)
class LlamaServerConfig:
    """Launch parameters for one loopback `llama-server` instance."""

    binary_path: Path
    model_path: Path
    backend: LlamaBackend = "cpu"
    threads: int | None = None
    context_size: int = 2048
    parallel: int = 2
    startup_timeout_s: float = 45.0


def build_llama_server_command(
    config: LlamaServerConfig,
    *,
    port: int,
) -> list[str]:
    """Build argv for a locked-down loopback-only `llama-server` process.

    The per-session API key is passed via `LLAMA_API_KEY` in the subprocess environment
    (see `build_llama_server_env`) rather than on `argv` so it stays out of process listings.
    """
    threads = config.threads if config.threads is not None else default_llama_threads()
    gpu_layers = "99" if config.backend == "vulkan" else "0"
    return [
        str(config.binary_path),
        "-m",
        str(config.model_path),
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "-c",
        str(max(512, config.context_size)),
        "-np",
        str(max(1, config.parallel)),
        "-t",
        str(max(1, threads)),
        "-ngl",
        gpu_layers,
        "--log-disable",
    ]


def build_llama_server_env(
    config: LlamaServerConfig,
    *,
    api_key: SecretString,
    base_env: dict[str, str] | None = None,
    platform: str | None = None,
) -> dict[str, str]:
    """Build subprocess environment with `LLAMA_API_KEY` and shared library paths."""
    env = dict(base_env) if base_env is not None else os.environ.copy()
    env["LLAMA_API_KEY"] = api_key.expose_secret()
    target_platform = platform if platform is not None else sys.platform
    if target_platform != "win32":
        lib_dir = str(config.binary_path.parent)
        prev = env.get("LD_LIBRARY_PATH", "")
        env["LD_LIBRARY_PATH"] = f"{lib_dir}:{prev}" if prev else lib_dir
    return env


class LlamaServerSidecar:
    """Owns one ephemeral loopback `llama-server` child process with clean shutdown."""

    def __init__(self, config: LlamaServerConfig) -> None:
        self._config = config
        self._proc: subprocess.Popen[bytes] | None = None
        self._port: int | None = None
        self._api_key: SecretString | None = None

    @property
    def is_running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    @property
    def base_url(self) -> str:
        if self._port is None:
            raise ProviderError("llama-server is not started", code="sidecar_not_running")
        return f"http://127.0.0.1:{self._port}/v1"

    @property
    def api_key(self) -> SecretString:
        if self._api_key is None:
            raise ProviderError("llama-server is not started", code="sidecar_not_running")
        return self._api_key

    async def start(self, *, health_client: Any = None) -> tuple[str, SecretString]:
        """Spawn `llama-server`, wait for `/health`, and return `(base_url, api_key)`."""
        if self.is_running and self._port is not None and self._api_key is not None:
            return self.base_url, self._api_key

        if not self._config.binary_path.is_file():
            raise ProviderError(
                f"llama-server executable not found at {self._config.binary_path}",
                code="llama_binary_missing",
            )
        if not self._config.model_path.is_file():
            raise ProviderError(
                f"Hy-MT3 model file not found at {self._config.model_path}",
                code="model_missing",
            )

        port = allocate_free_loopback_port()
        token = SecretString(secrets.token_urlsafe(32))
        cmd = build_llama_server_command(self._config, port=port)
        env = build_llama_server_env(self._config, api_key=token)

        creationflags = 0
        if sys.platform == "win32":
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)

        try:
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=env,
                creationflags=creationflags,
            )
        except OSError as exc:
            raise ProviderError(
                f"failed to launch llama-server: {exc}",
                code="llama_launch_failed",
            ) from exc

        self._proc = proc
        self._port = port
        self._api_key = token

        try:
            await self._wait_healthy(port, health_client=health_client)
        except Exception:
            await self.stop()
            raise

        return self.base_url, token

    async def _wait_healthy(self, port: int, *, health_client: Any = None) -> None:
        url = f"http://127.0.0.1:{port}/health"
        owns_client = health_client is None
        if owns_client:
            import httpx  # type: ignore[import-not-found]

            health_client = httpx.AsyncClient(timeout=2.0)

        deadline = time.monotonic() + self._config.startup_timeout_s
        try:
            while time.monotonic() < deadline:
                if self._proc is not None and self._proc.poll() is not None:
                    raise ProviderError(
                        f"llama-server exited early with code {self._proc.returncode}",
                        code="llama_exited_early",
                    )
                try:
                    resp = await health_client.get(url)
                    if resp.status_code == 200:
                        return
                except Exception:
                    pass
                await asyncio.sleep(0.15)
            raise ProviderError(
                "llama-server did not become ready before timeout",
                code="llama_startup_timeout",
            )
        finally:
            if owns_client:
                await health_client.aclose()

    async def stop(self) -> None:
        """Terminate `llama-server` cleanly so no orphan process holds memory/VRAM."""
        proc = self._proc
        self._proc = None
        self._port = None
        self._api_key = None
        if proc is None or proc.poll() is not None:
            return
        try:
            proc.terminate()
            await asyncio.to_thread(proc.wait, 3.0)
        except Exception:
            try:
                proc.kill()
                await asyncio.to_thread(proc.wait, 1.5)
            except Exception:
                pass
