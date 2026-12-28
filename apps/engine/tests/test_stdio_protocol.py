# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Wesley Esquivel

"""Contract tests for the persistent NDJSON stdio engine loop."""

from __future__ import annotations

import asyncio
import io
import json
import tempfile
import unittest
from pathlib import Path

from toucantl_engine.cli.main import run_stdio_loop
from toucantl_engine.cli.protocol import StdioDispatcher
from toucantl_engine.storage.secrets import InMemorySecretStore


class StdioProtocolTest(unittest.TestCase):
    def test_ping_and_status_succeed(self) -> None:
        dispatcher = StdioDispatcher()

        ping = dispatcher.handle_line(json.dumps({"id": 1, "method": "ping"}))
        self.assertTrue(ping["ok"])
        self.assertEqual(ping["id"], 1)
        self.assertTrue(ping["result"]["pong"])

        status = dispatcher.handle_line(json.dumps({"id": 2, "method": "get_status"}))
        self.assertTrue(status["ok"])
        self.assertEqual(status["result"]["session_id"], 1)
        self.assertEqual(status["result"]["session_state"], {"kind": "idle"})

    def test_malformed_json_and_unknown_method_return_structured_errors(self) -> None:
        dispatcher = StdioDispatcher()

        bad_json = dispatcher.handle_line("{not valid json")
        self.assertFalse(bad_json["ok"])
        self.assertEqual(bad_json["error"]["code"], "invalid_json")

        unknown = dispatcher.handle_line(json.dumps({"id": 9, "method": "does_not_exist"}))
        self.assertFalse(unknown["ok"])
        self.assertEqual(unknown["id"], 9)
        self.assertEqual(unknown["error"]["code"], "unknown_method")

    def test_stdio_loop_emits_ready_and_exits_on_shutdown(self) -> None:
        stdin = io.StringIO(
            json.dumps({"id": "a", "method": "ping"})
            + "\n"
            + json.dumps({"id": "b", "method": "shutdown"})
            + "\n"
            + json.dumps({"id": "c", "method": "ping"})
            + "\n"
        )
        stdout = io.StringIO()
        stderr = io.StringIO()

        exit_code = run_stdio_loop(stdin, stdout, stderr)
        self.assertEqual(exit_code, 0)

        lines = [json.loads(line) for line in stdout.getvalue().splitlines() if line.strip()]
        self.assertEqual(len(lines), 3)
        self.assertEqual(lines[0]["event"], "engine_ready")
        self.assertEqual(lines[1]["id"], "a")
        self.assertTrue(lines[1]["result"]["pong"])
        self.assertEqual(lines[2]["id"], "b")
        self.assertTrue(lines[2]["result"]["shutting_down"])
        self.assertIn("exiting cleanly", stderr.getvalue())

    def test_translation_config_stores_key_in_secret_store_not_settings(self) -> None:
        async def _run() -> None:
            with tempfile.TemporaryDirectory() as tmp:
                settings_path = Path(tmp) / "settings.json"
                secrets = InMemorySecretStore()
                events: list[tuple[str, dict[str, object]]] = []
                dispatcher = StdioDispatcher(
                    emit_event=lambda name, payload: events.append((name, payload)),
                    secret_store=secrets,
                    settings_path=settings_path,
                )

                saved = await dispatcher.handle_line_async(
                    json.dumps(
                        {
                            "id": 10,
                            "method": "set_translation_config",
                            "params": {
                                "mode": "cloud_byok",
                                "base_url": "https://api.openai.com/v1",
                                "model": "gpt-4o-mini",
                                "source_lang": "ja",
                                "target_lang": "en",
                                "api_key": "sk-secret-test",
                            },
                        }
                    )
                )
                self.assertTrue(saved["ok"])
                self.assertTrue(saved["result"]["has_api_key"])
                self.assertEqual(saved["result"]["data_boundary"], "cloud_text")
                self.assertNotIn("sk-secret-test", settings_path.read_text(encoding="utf-8"))

                cleared = await dispatcher.handle_line_async(
                    json.dumps({"id": 11, "method": "clear_translation_key"})
                )
                self.assertTrue(cleared["ok"])
                self.assertFalse(cleared["result"]["has_api_key"])
                self.assertEqual(cleared["result"]["mode"], "ocr_only")
                self.assertEqual(cleared["result"]["data_boundary"], "ocr_only")
                self.assertEqual(events[0][0], "translation_config_updated")

        asyncio.run(_run())

    def test_set_crop_region_validates_sets_and_clears(self) -> None:
        async def _run() -> None:
            dispatcher = StdioDispatcher()

            updated = await dispatcher.handle_line_async(
                json.dumps(
                    {
                        "id": 20,
                        "method": "set_crop_region",
                        "params": {"rect": {"x": 0.1, "y": 0.6, "width": 0.8, "height": 0.3}},
                    }
                )
            )
            self.assertTrue(updated["ok"])
            self.assertEqual(
                updated["result"]["crop_rect"],
                {"x": 0.1, "y": 0.6, "width": 0.8, "height": 0.3},
            )

            invalid = await dispatcher.handle_line_async(
                json.dumps(
                    {
                        "id": 21,
                        "method": "set_crop_region",
                        "params": {"rect": {"x": 0.8, "y": 0.8, "width": 0.5, "height": 0.5}},
                    }
                )
            )
            self.assertFalse(invalid["ok"])
            self.assertEqual(invalid["error"]["code"], "invalid_normalized_rect")

            cleared = await dispatcher.handle_line_async(
                json.dumps({"id": 22, "method": "set_crop_region", "params": {"rect": None}})
            )
            self.assertTrue(cleared["ok"])
            self.assertIsNone(cleared["result"]["crop_rect"])

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()
