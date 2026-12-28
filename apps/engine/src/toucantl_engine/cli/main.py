# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Wesley Esquivel

"""Command-line entrypoint for `toucantl-engine`."""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import threading
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any, TextIO

from toucantl_engine import __version__
from toucantl_engine.cli.protocol import StdioDispatcher
from toucantl_engine.core.errors import EngineError, OcrError
from toucantl_engine.core.types import CaptureFrame, LanguageCode, PixelFormat

_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}


def run_stdio_loop(stdin: TextIO, stdout: TextIO, stderr: TextIO) -> int:
    """Run the persistent async NDJSON server loop until `shutdown` or stdin EOF."""
    return asyncio.run(_run_stdio_loop_async(stdin, stdout, stderr))


async def _run_stdio_loop_async(stdin: TextIO, stdout: TextIO, stderr: TextIO) -> int:
    write_lock = threading.Lock()

    def write_json(obj: dict[str, Any]) -> None:
        encoded = json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n"
        with write_lock:
            stdout.write(encoded)
            stdout.flush()

    def emit_event(event: str, payload: dict[str, Any]) -> None:
        write_json({"event": event, "payload": payload})

    dispatcher = StdioDispatcher(emit_event=emit_event)
    # Emit a single ready event on stdout so the Tauri supervisor knows the pipe is live.
    emit_event("engine_ready", dispatcher.status_snapshot().to_dict())

    loop = asyncio.get_running_loop()
    while True:
        raw_line = await loop.run_in_executor(None, stdin.readline)
        if not raw_line:
            await dispatcher.handle_line_async(json.dumps({"id": None, "method": "shutdown"}))
            break
        line = raw_line.strip()
        if not line:
            continue
        response = await dispatcher.handle_line_async(line)
        write_json(response)
        if dispatcher.should_exit:
            break

    stderr.write("toucantl-engine: exiting cleanly\n")
    stderr.flush()
    return 0


def _load_image_frame(path: Path) -> CaptureFrame:
    if not path.is_file():
        raise OcrError(f"image file not found: {path}", code="image_not_found")
    try:
        from PIL import Image  # type: ignore[import-not-found]
    except ImportError as exc:
        raise OcrError(
            "Pillow is required to load images. Install with `pip install -e '.[ocr]'`.",
            code="ocr_dependency_missing",
        ) from exc

    with Image.open(path) as img:
        rgba = img.convert("RGBA")
        return CaptureFrame(
            width=rgba.width,
            height=rgba.height,
            format=PixelFormat.RGBA8,
            timestamp_ms=time.monotonic_ns() // 1_000_000,
            data=rgba.tobytes(),
        )


def _peak_rss_mb() -> float | None:
    try:
        import resource

        usage = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        # Linux reports kilobytes; macOS reports bytes.
        if sys.platform == "darwin":
            return round(usage / (1024 * 1024), 1)
        return round(usage / 1024, 1)
    except Exception:
        return None


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((pct / 100.0) * (len(ordered) - 1)))))
    return round(ordered[idx], 1)


def _collect_images(target: Path) -> list[Path]:
    if target.is_file():
        return [target]
    if target.is_dir():
        return sorted(
            p for p in target.iterdir() if p.is_file() and p.suffix.lower() in _IMAGE_EXTENSIONS
        )
    raise OcrError(f"benchmark target not found: {target}", code="image_not_found")


def _run_ocr_command(image_path: Path, lang: str) -> dict[str, Any]:
    from toucantl_engine.ocr.rapidocr_backend import RapidOcrEngine

    language = LanguageCode(lang)
    frame = _load_image_frame(image_path)

    t0 = time.perf_counter()
    engine = RapidOcrEngine(language)
    load_ms = round((time.perf_counter() - t0) * 1000.0, 1)

    t1 = time.perf_counter()
    blocks = engine.recognize_frame(frame)
    infer_ms = round((time.perf_counter() - t1) * 1000.0, 1)

    return {
        "image": str(image_path),
        "dimensions": [frame.width, frame.height],
        "engine": engine.capabilities.id,
        "load_ms": load_ms,
        "infer_ms": infer_ms,
        "peak_rss_mb": _peak_rss_mb(),
        "block_count": len(blocks),
        "blocks": [b.to_dict() for b in blocks],
    }


def _run_bench_command(target: Path, lang: str, runs: int) -> dict[str, Any]:
    from toucantl_engine.ocr.rapidocr_backend import RapidOcrEngine

    images = _collect_images(target)
    if not images:
        raise OcrError(f"no supported images found in {target}", code="no_images_found")
    if runs < 1:
        raise OcrError("--runs must be >= 1", code="invalid_runs")

    language = LanguageCode(lang)
    t0 = time.perf_counter()
    engine = RapidOcrEngine(language)
    load_ms = round((time.perf_counter() - t0) * 1000.0, 1)

    results: list[dict[str, Any]] = []
    for image_path in images:
        frame = _load_image_frame(image_path)
        # Single warmup run before timed iterations.
        blocks = engine.recognize_frame(frame)
        timings_ms: list[float] = []
        for _ in range(runs):
            start = time.perf_counter()
            blocks = engine.recognize_frame(frame)
            timings_ms.append((time.perf_counter() - start) * 1000.0)
        results.append(
            {
                "image": image_path.name,
                "dimensions": [frame.width, frame.height],
                "p50_ms": round(statistics.median(timings_ms), 1),
                "p95_ms": _percentile(timings_ms, 95.0),
                "block_count": len(blocks),
                "blocks": [b.to_dict() for b in blocks],
            }
        )

    return {
        "engine": engine.capabilities.id,
        "cold_load_ms": load_ms,
        "peak_rss_mb": _peak_rss_mb(),
        "runs_per_image": runs,
        "results": results,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="toucantl-engine",
        description="ToucanTL local-first OCR, detection, and translation engine CLI.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("serve", help="Run persistent NDJSON stdio loop for the Tauri desktop shell.")
    sub.add_parser("status", help="Print engine status JSON and exit.")

    ocr_cmd = sub.add_parser("ocr", help="Run local OCR on a single image file.")
    ocr_cmd.add_argument("image", help="Path to an image file to inspect.")
    ocr_cmd.add_argument("--lang", default="ja", help="Source language code (default: ja).")

    bench_cmd = sub.add_parser(
        "bench", help="Benchmark local OCR latency and memory on sample images."
    )
    bench_cmd.add_argument("target", help="Image file or directory of test fixtures.")
    bench_cmd.add_argument("--lang", default="ja", help="Source language code (default: ja).")
    bench_cmd.add_argument("--runs", type=int, default=3, help="Warm benchmark iterations.")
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

    try:
        if args.command == "ocr":
            payload = _run_ocr_command(Path(args.image), args.lang)
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            return 0
        if args.command == "bench":
            payload = _run_bench_command(Path(args.target), args.lang, args.runs)
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            return 0
    except EngineError as exc:
        print(
            json.dumps({"ok": False, "error": {"code": exc.code, "message": str(exc)}}),
            file=sys.stderr,
        )
        return 2

    return 1
