"""Contract tests for the persistent NDJSON stdio engine loop."""

from __future__ import annotations

import io
import json
import unittest

from toucantl_engine.cli.main import run_stdio_loop
from toucantl_engine.cli.protocol import StdioDispatcher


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


if __name__ == "__main__":
    unittest.main()
