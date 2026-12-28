# Capture and overlays

This document describes how ToucanTL captures screen content, renders overlays, and isolates OS-specific behavior between Linux (Wayland) and Windows.

## Platform layout

OS-specific code is isolated behind small interfaces:

- **Rust shell (`apps/desktop/src-tauri/src/platform/`):** `OverlayController` and `HotkeyManager` traits, implemented in `linux.rs`, stubbed in `windows.rs`.
- **Python engine (`apps/engine/src/toucantl_engine/capture/`):** Capture adapters producing in-memory `RGB8` frames. Currently implements Linux Wayland via `wayland_portal.py`.

## Display modes

- **In-place overlay:** Transparent, frameless window that draws translated text boxes directly over detected source coordinates `(x, y, w, h)` using sampled background colors for legible flat fills. Defaults to click-through so input passes to the underlying window.
- **Control panel:** Compact tabbed window (`Live`, `Translate`, `Overlay`) for selecting sources, choosing a translation provider, toggling overlay visibility, and inspecting state.

## Linux (Wayland) — current implementation

### Capture

- Uses `xdg-desktop-portal` (`org.freedesktop.portal.ScreenCast`) over D-Bus via `dbus-fast`.
- Reads stream metadata (`source_type`, logical `position`, `size`, `mapping_id`) from the portal response.
- Spawns `gst-launch-1.0` with `pipewiresrc` outputting throttled, self-framed binary PPM (`P6`, `RGB8`) frames so dynamic window resizes are handled cleanly.
- Cancelling, denying, or losing a portal stream pauses the session cleanly without crashing the app.

### Overlay placement

Standard Wayland clients cannot freely position windows across monitors or query other windows' geometry. On KDE Plasma 6 Wayland, `platform/linux.rs` uses short-lived KWin scripts via `gdbus` when available:

- **Monitor shares:** Moves the overlay window to the target output's logical `(x, y, width, height)` with `keepAbove` enabled.
- **Window shares:** Auto-snaps to the captured window's `clientGeometry` when a single normal window matches the captured dimensions. A manual **Snap** action uses `org.kde.KWin.queryWindowInfo` for ambiguous or moved windows.
- **Other compositors:** Gracefully skip KWin placement and fall back to manual positioning.

Click-through input passthrough is re-applied after showing, moving, or resizing the overlay so GTK/Wayland does not reset the input region.

### Self-OCR avoidance on Linux

Wayland does not provide an equivalent to Windows' `WDA_EXCLUDEFROMCAPTURE`. Selecting **Window Capture** (rather than an entire monitor) in the portal dialog keeps ToucanTL's own overlay out of the captured stream.

## Windows 10/11 — planned design (currently stubs)

Native Windows implementations are not written yet; `src-tauri/src/platform/windows.rs` currently returns `NotImplemented` errors. Planned components:

- **Capture:** `Windows.Graphics.Capture` for monitors and Windowed/Borderless Fullscreen windows.
- **Overlays:** Standard Win32 extended styles (`WS_EX_TOPMOST | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE`). ToucanTL does not inject DLLs or hook game processes.
- **Self-OCR exclusion:** `SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE)` so overlays are excluded from captured frames automatically.
- **Placement:** Native rect lookup via `GetWindowRect` and `EnumDisplayMonitors`.
- **Native OCR option:** `Windows.Media.Ocr` alongside the cross-platform ONNX backend.

## Coordinates and resize handling

Crop regions and OCR bounding boxes are stored in normalized `[0.0, 1.0]` coordinates relative to the captured frame and mapped to logical/physical pixels only at render time. Stream interruptions cancel pending translation tasks, clear the overlay, and stop further OCR processing.
