"""Command-line entrypoint for `toucantl-engine`."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from typing import TextIO

from toucantl_engine import __version__
from toucantl_engine.cli.protocol import StdioDispatcher


def run_stdio_loop(stdin: TextIO, stdout: TextIO, stderr: TextIO) -> int:
    """Run the persistent NDJSON server loop until `shutdown` or stdin EOF."""
    dispatcher = StdioDispatcher()
    # Emit a single ready event on stdout so the Tauri supervisor knows the pipe is live.
    ready_event = {
        "event": "engine_ready",
        "payload": dispatcher.status_snapshot().to_dict(),
    }
    stdout.write(json.dumps(ready_event, separators=(",", ":")) + "\n")
    stdout.flush()

    for raw_line in stdin:
        line = raw_line.strip()
        if not line:
            continue
        response = dispatcher.handle_line(line)
        stdout.write(json.dumps(response, separators=(",", ":")) + "\n")
        stdout.flush()
        if dispatcher.should_exit:
            break

    stderr.write("toucantl-engine: exiting cleanly\n")
    stderr.flush()
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="toucantl-engine",
        description="ToucanTL local-first OCR, detection, and translation engine CLI.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("serve", help="Run persistent NDJSON stdio loop for the Tauri desktop shell.")
    sub.add_parser("status", help="Print engine status JSON and exit.")

    ocr_cmd = sub.add_parser("ocr", help="Run local OCR on a single image file (Phase 1 Spike 1).")
    ocr_cmd.add_argument("image", help="Path to an image file to inspect.")
    ocr_cmd.add_argument("--lang", default="ja", help="Source language code (default: ja).")

    bench_cmd = sub.add_parser(
        "bench", help="Benchmark local OCR latency and memory on sample images (Phase 1 Spike 1)."
    )
    bench_cmd.add_argument("target", help="Image file or directory of test fixtures.")
    bench_cmd.add_argument("--lang", default="ja", help="Source language code (default: ja).")
    bench_cmd.add_argument("--runs", type=int, default=5, help="Warm benchmark iterations.")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.command == "serve":
        return run_stdio_loop(sys.stdin, sys.stdout, sys.stderr)

    if args.command == "status":
        dispatcher = StdioDispatcher()
        print(json.dumps(dispatcher.status_snapshot().to_dict(), indent=2))
        return 0

    if args.command in ("ocr", "bench"):
        print(
            json.dumps(
                {
                    "ok": False,
                    "error": {
                        "code": "not_implemented",
                        "message": f"'{args.command}' lands in Phase 1 Spike 1 (ONNX OCR).",
                    },
                }
            ),
            file=sys.stderr,
        )
        return 2

    return 1
