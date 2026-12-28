# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Wesley Esquivel

"""Offline unit tests for loopback `llama-server` command builder and port allocation."""

from __future__ import annotations

import unittest
from pathlib import Path

from toucantl_engine.core.types import SecretString
from toucantl_engine.providers.llama_sidecar import (
    LlamaServerConfig,
    allocate_free_loopback_port,
    build_llama_server_command,
    build_llama_server_env,
)


class LlamaSidecarTest(unittest.TestCase):
    def test_allocate_free_loopback_port_returns_valid_ephemeral_port(self) -> None:
        port = allocate_free_loopback_port()
        self.assertGreater(port, 0)
        self.assertLessEqual(port, 65535)

    def test_build_command_binds_loopback_and_keeps_api_key_out_of_argv(self) -> None:
        cpu_cfg = LlamaServerConfig(
            binary_path=Path("/opt/llama-server"),
            model_path=Path("/models/Hy-MT3-1.8B-Q4_K_M.gguf"),
            backend="cpu",
            threads=4,
            parallel=2,
        )
        cpu_cmd = build_llama_server_command(cpu_cfg, port=41234)
        self.assertIn("127.0.0.1", cpu_cmd)
        self.assertIn("41234", cpu_cmd)
        self.assertNotIn("--api-key", cpu_cmd)
        self.assertEqual(cpu_cmd[cpu_cmd.index("-ngl") + 1], "0")

        env = build_llama_server_env(
            cpu_cfg,
            api_key=SecretString("tok-abc"),
            base_env={"LD_LIBRARY_PATH": "/usr/lib"},
            platform="linux",
        )
        self.assertEqual(env["LLAMA_API_KEY"], "tok-abc")
        self.assertEqual(env["LD_LIBRARY_PATH"], "/opt:/usr/lib")

        vk_cfg = LlamaServerConfig(
            binary_path=Path("/opt/llama-server"),
            model_path=Path("/models/Hy-MT3-1.8B-Q4_K_M.gguf"),
            backend="vulkan",
            threads=4,
            parallel=2,
        )
        vk_cmd = build_llama_server_command(vk_cfg, port=41235)
        self.assertEqual(vk_cmd[vk_cmd.index("-ngl") + 1], "99")


if __name__ == "__main__":
    unittest.main()
