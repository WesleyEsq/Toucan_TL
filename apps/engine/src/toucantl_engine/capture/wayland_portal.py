# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Wesley Esquivel

"""Linux Wayland ScreenCast capture via `xdg-desktop-portal` + GStreamer `pipewiresrc`."""

from __future__ import annotations

import asyncio
import contextlib
import os
import shutil
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Callable
from typing import Any

from toucantl_engine.core.devlog import dev_log, is_dev_log_enabled
from toucantl_engine.core.errors import CaptureError
from toucantl_engine.core.types import CaptureFrame, CaptureSourceType, CaptureTarget, PixelFormat

_PORTAL_BUS = "org.freedesktop.portal.Desktop"
_PORTAL_PATH = "/org/freedesktop/portal/desktop"
_SCREENCAST_IFACE = "org.freedesktop.portal.ScreenCast"
_REQUEST_IFACE = "org.freedesktop.portal.Request"
_SESSION_IFACE = "org.freedesktop.portal.Session"

_SOURCE_TYPE_MAP: dict[int, CaptureSourceType] = {
    1: "monitor",
    2: "window",
    4: "virtual",
}


def _unwrap_variant(value: Any) -> Any:
    """Unwrap nested `dbus_fast.Variant` values when present without importing dbus_fast."""
    while hasattr(value, "value") and type(value).__name__ == "Variant":
        value = value.value
    return value


def _parse_int_pair(raw: Any) -> tuple[int, int] | None:
    unwrapped = _unwrap_variant(raw)
    if isinstance(unwrapped, (tuple, list)) and len(unwrapped) == 2:
        try:
            return int(unwrapped[0]), int(unwrapped[1])
        except (TypeError, ValueError):
            return None
    return None


def parse_portal_stream_target(props: dict[str, Any] | None) -> CaptureTarget:
    """Extract logical screen/window placement metadata from a ScreenCast stream dict."""
    if not isinstance(props, dict):
        return CaptureTarget()

    raw_type = _unwrap_variant(props.get("source_type"))
    source_type: CaptureSourceType = "unknown"
    if isinstance(raw_type, int) and not isinstance(raw_type, bool):
        source_type = _SOURCE_TYPE_MAP.get(raw_type, "unknown")

    position = _parse_int_pair(props.get("position"))
    size = _parse_int_pair(props.get("size"))

    x: int | None = position[0] if position is not None else None
    y: int | None = position[1] if position is not None else None

    width: int | None = None
    height: int | None = None
    if size is not None and size[0] > 0 and size[1] > 0:
        width, height = size

    raw_mapping = _unwrap_variant(props.get("mapping_id"))
    mapping_id = str(raw_mapping) if isinstance(raw_mapping, str) and raw_mapping else None

    return CaptureTarget(
        source_type=source_type,
        x=x,
        y=y,
        width=width,
        height=height,
        mapping_id=mapping_id,
    )


def read_ppm_frame(stream: Any) -> CaptureFrame | None:
    """Read one binary PPM (`P6`) frame directly into a zero-copy `RGB8` `CaptureFrame`.

    Returns `None` cleanly on EOF. Raises `CaptureError` on malformed headers.
    """
    magic = stream.readline()
    if not magic:
        return None
    if magic.strip() != b"P6":
        raise CaptureError(f"unexpected GStreamer frame header: {magic!r}", code="stream_format")

    tokens: list[bytes] = []
    while len(tokens) < 3:
        line = stream.readline()
        if not line:
            return None
        stripped = line.strip()
        if not stripped or stripped.startswith(b"#"):
            continue
        tokens.extend(stripped.split())

    try:
        width = int(tokens[0])
        height = int(tokens[1])
        maxval = int(tokens[2])
    except ValueError as exc:
        raise CaptureError("invalid PPM dimension header", code="stream_format") from exc

    if width <= 0 or height <= 0 or maxval != 255:
        raise CaptureError(
            f"unsupported PPM format: {width}x{height} maxval={maxval}",
            code="stream_format",
        )

    expected_rgb = width * height * 3
    rgb = _read_exact(stream, expected_rgb)
    if len(rgb) < expected_rgb:
        return None

    return CaptureFrame(
        width=width,
        height=height,
        format=PixelFormat.RGB8,
        timestamp_ms=time.monotonic_ns() // 1_000_000,
        data=rgb,
    )


def _read_exact(stream: Any, size: int) -> bytes:
    chunks: list[bytes] = []
    remaining = size
    while remaining > 0:
        chunk = stream.read(remaining)
        if not chunk:
            break
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def _import_dbus() -> tuple[Any, Any, Any, Any]:
    try:
        from dbus_fast import Message, MessageType, Variant  # type: ignore[import-not-found]
        from dbus_fast.aio import MessageBus  # type: ignore[import-not-found]
    except ImportError as exc:
        raise CaptureError(
            "Wayland portal dependencies missing. Install with `pip install -e '.[wayland]'`.",
            code="capture_dependency_missing",
        ) from exc
    return MessageBus, Message, MessageType, Variant


class WaylandPortalStream:
    """Owns one `xdg-desktop-portal` ScreenCast session + throttled GStreamer PipeWire reader."""

    def __init__(self, *, fps: int = 10) -> None:
        self._fps = max(1, min(15, fps))
        self._bus: Any = None
        self._session_path: str | None = None
        self._gst_proc: Any = None
        self._stop_requested = False

    async def open_and_stream(
        self,
        *,
        on_frame: Callable[[CaptureFrame], None],
        stop_event: asyncio.Event,
        on_target: Callable[[CaptureTarget], None] | None = None,
    ) -> None:
        """Prompt once for ScreenCast permission, then push throttled RGBA frames until stopped."""
        if shutil.which("gst-launch-1.0") is None:
            raise CaptureError(
                "gst-launch-1.0 is required for PipeWire capture.",
                code="gstreamer_missing",
            )

        node_id, pw_fd, target = await self._negotiate_portal_stream()
        if on_target is not None:
            on_target(target)
        try:
            await self._consume_gstreamer(node_id, pw_fd, on_frame, stop_event)
        finally:
            await self.close()

    async def close(self) -> None:
        """Terminate GStreamer and close the portal D-Bus session cleanly."""
        self._stop_requested = True
        if self._gst_proc is not None:
            try:
                if self._gst_proc.poll() is None:
                    self._gst_proc.terminate()
                    try:
                        await asyncio.to_thread(self._gst_proc.wait, 1.5)
                    except Exception:
                        self._gst_proc.kill()
            finally:
                self._gst_proc = None

        if self._bus is not None and self._session_path is not None:
            try:
                _, message_cls, _, _ = _import_dbus()
                msg = message_cls(
                    destination=_PORTAL_BUS,
                    path=self._session_path,
                    interface=_SESSION_IFACE,
                    member="Close",
                )
                await self._bus.call(msg)
            except Exception:
                pass
            self._session_path = None

        if self._bus is not None:
            with contextlib.suppress(Exception):
                self._bus.disconnect()
            self._bus = None

    async def _negotiate_portal_stream(self) -> tuple[int, int, CaptureTarget]:
        message_bus_cls, message_cls, message_type_cls, variant_cls = _import_dbus()
        bus = await message_bus_cls(negotiate_unix_fd=True).connect()
        self._bus = bus

        sender = bus.unique_name.lstrip(":").replace(".", "_")

        async def call_request(member: str, signature: str, body: list[Any]) -> dict[str, Any]:
            handle_token = f"toucantl_{uuid.uuid4().hex[:12]}"
            req_path = f"/org/freedesktop/portal/desktop/request/{sender}/{handle_token}"
            opts = body[-1]
            opts["handle_token"] = variant_cls("s", handle_token)

            loop = asyncio.get_running_loop()
            fut: asyncio.Future[tuple[int, dict[str, Any]]] = loop.create_future()

            def _handler(msg: Any) -> bool:
                if (
                    msg.message_type == message_type_cls.SIGNAL
                    and msg.path == req_path
                    and msg.interface == _REQUEST_IFACE
                    and msg.member == "Response"
                    and not fut.done()
                ):
                    code = int(msg.body[0])
                    results = {k: v.value for k, v in msg.body[1].items()}
                    fut.set_result((code, results))
                return False

            bus.add_message_handler(_handler)
            try:
                reply = await bus.call(
                    message_cls(
                        destination=_PORTAL_BUS,
                        path=_PORTAL_PATH,
                        interface=_SCREENCAST_IFACE,
                        member=member,
                        signature=signature,
                        body=body,
                    )
                )
                if reply.message_type == message_type_cls.ERROR:
                    raise CaptureError(
                        f"portal {member} failed: {reply.body}",
                        code="portal_error",
                    )
                code, results = await asyncio.wait_for(fut, timeout=120.0)
                if code != 0:
                    raise CaptureError(
                        "screen capture permission cancelled or denied",
                        code="permission_denied",
                    )
                return results
            except TimeoutError as exc:
                raise CaptureError(
                    "screen capture dialog timed out", code="portal_timeout"
                ) from exc
            finally:
                bus.remove_message_handler(_handler)

        # Step 1: CreateSession
        session_token = f"toucantl_s_{uuid.uuid4().hex[:12]}"
        created = await call_request(
            "CreateSession",
            "a{sv}",
            [{"session_handle_token": variant_cls("s", session_token)}],
        )
        session_path = str(created.get("session_handle", ""))
        if not session_path:
            raise CaptureError("portal returned empty session handle", code="portal_error")
        self._session_path = session_path

        # Step 2: SelectSources (allow Window or Monitor; hide cursor for cleaner OCR)
        await call_request(
            "SelectSources",
            "oa{sv}",
            [
                session_path,
                {
                    "types": variant_cls("u", 3),
                    "multiple": variant_cls("b", False),
                    "cursor_mode": variant_cls("u", 1),
                },
            ],
        )

        # Step 3: Start (opens KDE picker dialog)
        started = await call_request("Start", "osa{sv}", [session_path, "", {}])
        streams = started.get("streams") or []
        if not streams:
            raise CaptureError("no PipeWire stream returned by portal", code="portal_no_stream")
        stream_entry = streams[0]
        node_id = int(stream_entry[0])
        raw_props = stream_entry[1] if len(stream_entry) > 1 else {}
        target = parse_portal_stream_target(raw_props)
        # Log structural keys only (no window titles or frame data).
        prop_keys = sorted(str(k) for k in raw_props) if isinstance(raw_props, dict) else []
        sys.stderr.write(
            "portal stream metadata: "
            f"keys={prop_keys} type={target.source_type} "
            f"pos=({target.x},{target.y}) size=({target.width},{target.height})\n"
        )
        sys.stderr.flush()

        # Step 4: OpenPipeWireRemote -> Unix FD
        fd_reply = await bus.call(
            message_cls(
                destination=_PORTAL_BUS,
                path=_PORTAL_PATH,
                interface=_SCREENCAST_IFACE,
                member="OpenPipeWireRemote",
                signature="oa{sv}",
                body=[session_path, {}],
            )
        )
        if fd_reply.message_type == message_type_cls.ERROR or not fd_reply.unix_fds:
            raise CaptureError(
                f"OpenPipeWireRemote failed: {fd_reply.body}",
                code="portal_error",
            )
        return node_id, int(fd_reply.unix_fds[0]), target

    async def _consume_gstreamer(
        self,
        node_id: int,
        pw_fd: int,
        on_frame: Callable[[CaptureFrame], None],
        stop_event: asyncio.Event,
    ) -> None:
        cmd = [
            "gst-launch-1.0",
            "-q",
            "pipewiresrc",
            f"fd={pw_fd}",
            f"path={node_id}",
            "do-timestamp=true",
            "!",
            "videorate",
            "drop-only=true",
            "!",
            f"video/x-raw,framerate={self._fps}/1",
            "!",
            "videoconvert",
            "!",
            "video/x-raw,format=RGB",
            "!",
            "pnmenc",
            "!",
            "fdsink",
            "fd=1",
        ]
        log_stderr = is_dev_log_enabled()
        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE if log_stderr else subprocess.DEVNULL,
                pass_fds=(pw_fd,),
            )
        finally:
            with contextlib.suppress(OSError):
                os.close(pw_fd)

        self._gst_proc = proc
        if log_stderr and proc.stderr is not None:
            err_pipe = proc.stderr

            def _drain_stderr() -> None:
                try:
                    for raw_line in err_pipe:
                        text = raw_line.decode("utf-8", errors="replace").strip()
                        if text:
                            dev_log("gst", text)
                except OSError:
                    pass

            threading.Thread(target=_drain_stderr, name="gst-stderr-drain", daemon=True).start()

        stdout = proc.stdout
        if stdout is None:
            raise CaptureError("failed to open GStreamer stdout pipe", code="gstreamer_failed")

        loop = asyncio.get_running_loop()

        def _reader_thread() -> None:
            while not self._stop_requested and not stop_event.is_set():
                frame = read_ppm_frame(stdout)
                if frame is None:
                    break
                loop.call_soon_threadsafe(on_frame, frame)

        reader_task = asyncio.create_task(asyncio.to_thread(_reader_thread))
        stop_task = asyncio.create_task(stop_event.wait())
        try:
            done, pending = await asyncio.wait(
                {reader_task, stop_task},
                return_when=asyncio.FIRST_COMPLETED,
            )
            for task in pending:
                task.cancel()
            if reader_task in done:
                reader_task.result()
        finally:
            await self.close()
