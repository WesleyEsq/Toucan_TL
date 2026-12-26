# Desktop client, screen capture, and overlays

This document defines how the Tauri v2 desktop client handles screen capture, overlays, hotkeys, and cross-platform behavior across Windows (primary user target) and Linux Wayland (current development environment).

---

## 1. Platform strategy: Windows-first, Linux-dev

The majority of end users run Windows 10/11, while active development takes place on Linux (Wayland) without a dual-boot setup. To keep both environments first-class without blocking progress:

- OS-dependent shell controls live behind Rust traits in `apps/desktop/src-tauri/src/platform/`:
  - `OverlayController` (click-through, topmost, `WDA_EXCLUDEFROMCAPTURE` on Windows)
  - `HotkeyManager`
- OS-dependent capture, native OCR, and keyring adapters live behind Python protocols in `apps/engine/` (`CaptureSource`, optional `WindowsNativeOcr`, and `SecretStore` via `keyring`). If a platform capture path (such as Wayland PipeWire) proves cleaner through a tiny native helper, `CaptureSource` can receive frames from it without changing downstream stages.
- Linux implementations allow full daily development, pipeline testing, OCR benchmarking, and UI iteration on Wayland.
- Windows implementations are maintained behind `#[cfg(target_os = "windows")]` (shell) and OS-checked Python adapters (engine), continuously verified via GitHub Actions Windows CI before interactive testing on a Windows VM or hardware.

---

## 2. Two capture trigger workflows

Real games and manga do not behave like a single static dialogue box. ToucanTL supports two complementary capture triggers that share the same OCR and translation pipeline:

1. **Continuous Region Watch (Auto mode):**
   - User selects a persistent region (for example, a game dialogue box or subtitle bar) and starts watching.
   - The pipeline polls or consumes frames from the capture stream, drops unchanged frames via image-diff gating, runs OCR on changes, waits for text stability (to skip partially typed dialogue), and updates the overlay automatically.

2. **On-Demand Hotkey Snip / Full-Screen Translate (Manual mode):**
   - User presses a global hotkey (e.g., `Alt+T` for instant full-screen/window scan, or `Alt+Shift+T` to drag a quick box).
   - Captures a single frame immediately, bypasses image-diff and stability gates, detects all text blocks in the target area, and displays translations until dismissed (`Escape`) or updated.
   - Ideal for RPG menus, skill trees, inventory screens, manga pages, and scanned documents where continuous polling would flicker or waste quota.

---

## 3. Three overlay and display modes

The frontend manages dedicated Tauri windows so each display mode fits its use case cleanly:

1. **Floating Subtitle Lens:**
   - Minimal, frameless, translucent, resizable window displaying the latest translated dialogue (with optional source text toggle).
   - Supports **locked click-through mode** so mouse clicks pass directly to the underlying game, plus an unlock hotkey and control-window toggle so the lens can never become trapped or unreachable.

2. **In-Place Bounding-Box Overlay:**
   - Uses OCR block coordinates `(x, y, w, h)` to render translated text boxes directly over the original Japanese, Korean, or Chinese text on screen.
   - Samples border/background luminance or color around each detected box to draw a legible flat backdrop, scaling font size to fit the region cleanly.
   - Primary mode for manga speech bubbles, RPG menus, and multi-block screens.

3. **Docked / Second-Monitor Side Panel (Universal Baseline):**
   - Standard focusable desktop window showing source OCR text, translated output, recent session history, and quick glossary/context actions.
   - Always works on every OS and compositor, serves multi-monitor and streaming setups, and provides full keyboard and screen-reader accessibility.

---

## 4. Windows capture and overlay design (primary target)

### Screen and window capture

- Uses **Windows Graphics Capture (`Windows.Graphics.Capture`)** or equivalent compositor-safe capture (`windows-capture` / `dxcam`) from the Python capture adapter.
- Captures monitors or specific application windows directly from the GPU compositor at low CPU overhead, including hardware-accelerated borderless games and emulators.
- Frame cropping happens in memory using normalized frame coordinates so DPI scaling (100%, 125%, 150%, 200%) and window resizing stay aligned.

### Overlays and anti-cheat safety

- Transparent, topmost, click-through overlays use standard Win32 extended window styles: `WS_EX_TOPMOST | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE`.
- **No DLL injection:** ToucanTL never hooks or injects into DirectX/Vulkan/OpenGL game processes. That avoids anti-cheat bans and game crashes.
- **Fullscreen policy:** Overlays render reliably over **Windowed** and **Borderless Fullscreen** games (standard across modern engines, indie games, and emulators). Legacy Exclusive Fullscreen games cannot display desktop overlays without injection; the UI clearly advises switching those games to Borderless Windowed or using a second monitor.

### Self-OCR prevention on Windows

- Overlay windows call `SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE)`.
- Windows Graphics Capture automatically excludes ToucanTL's own overlay surfaces from captured frames. This eliminates OCR feedback loops even when the In-Place Bounding-Box Overlay sits directly on top of the original text.

---

## 5. Linux Wayland capture and overlay design (dev & Linux target)

Wayland enforces strict window isolation: clients cannot read other windows' pixels directly or arbitrarily position global always-on-top surfaces across all compositors.

### Capture on Wayland

- Uses `xdg-desktop-portal` (`org.freedesktop.portal.ScreenCast`) over D-Bus via pure-Python `dbus-fast`, extracting stream metadata (`source_type`, logical `position`, `size`, `mapping_id`) from the `Start` response and passing the PipeWire FD to `gst-launch-1.0 pipewiresrc ! videorate (10 FPS) ! pnmenc` for zero-copy lossless binary `P6` (`RGB8`) frames across dynamic window resizes.
- Monitor capture is the baseline everywhere; single-window capture and portal session restore tokens are used wherever the active compositor supports them.
- Cancelling, denying, or losing a portal stream cleanly pauses the session and lets the user reconnect without restarting.

### Overlays and fallbacks on Wayland

- **Baseline everywhere:** The Docked / Second-Monitor Side Panel works on GNOME, KDE Plasma, and wlroots compositors without special privileges.
- **Overlay support by compositor:** Translucent frameless windows and click-through input passthrough are enabled where supported by the desktop environment (such as KDE Plasma or wlroots-based layer-shell setups). Where global positioning or always-on-top overlays are blocked by the compositor (such as standard GNOME Wayland), ToucanTL falls back cleanly to the normal window and explains the limitation.
- **Global hotkeys on Wayland:** Uses `xdg-desktop-portal` GlobalShortcuts where available, with an in-app manual trigger and optional compositor-configured shortcut fallback.

### Self-OCR prevention on Linux

Because Wayland does not offer an equivalent to `WDA_EXCLUDEFROMCAPTURE`:

- For on-demand Hotkey Snip, ToucanTL hides its own overlay/selector briefly before snapping the frame, then renders results.
- For continuous capture, selecting **Window Capture** (not Entire Screen) in the `xdg-desktop-portal` dialog keeps ToucanTL's overlay outside the captured framebuffer completely. Full-monitor capture on Wayland still requires second-monitor placement, non-overlapping crop warnings, or translation-echo suppression.

### Verified KDE Plasma Wayland findings (Phase 1)

Live testing and iteration on KDE Plasma 6 Wayland (with `dbus-fast` + GStreamer `pipewiresrc`) established the baseline behavior and placement strategy:

- **Works cleanly:** True window transparency, single portal permission prompt per session, dynamic self-framed PPM `P6` stream reading across resizes, click-through-by-default overlays (re-applied after `show()` and move/resize so GTK/Wayland never resets input regions), and clean subprocess exit on `stdin` EOF.
- **Compositor-assisted placement on KDE Plasma 6:** Standard Wayland clients cannot call `set_position` across monitors, so `platform/linux.rs` uses short-lived KWin scripts over D-Bus (`gdbus`) when running on KDE Wayland:
  - **Monitor shares:** Uses the portal's logical `(x, y, width, height)` to move `"ToucanTL Overlay"` directly onto the target output with `keepAbove` enabled.
  - **Window shares:** Auto-snaps onto the captured window's `clientGeometry` when a single open normal window matches the captured dimensions; provides a one-click **Snap** action (`org.kde.KWin.queryWindowInfo` crosshair picker) for ambiguous sizes or repositioned windows.
  - **Non-KDE compositors:** Gracefully skip KWin placement and fall back to manual alignment or the Side Panel. Windows (Milestone 3) resolves placement natively via `GetWindowRect` and `EnumDisplayMonitors`.
- **Compact control panel:** The main control window uses a small tabbed panel (`Live` / `Translate` / `Overlay`) with minimal actions so it stays unobtrusive on a side screen or minimizes cleanly once watching.

---

## 6. DPI scaling, resize, and stream recovery

- All crop regions and OCR bounding boxes are stored in **normalized coordinates `[0.0, 1.0]`** relative to the captured frame dimensions, mapped to physical/logical monitor pixels only at render time.
- If a captured window resizes while keeping its aspect ratio, normalized crops stay aligned; if the aspect ratio changes drastically or the source closes, continuous watch pauses safely and prompts the user to re-select or reconnect.
- Any stream interruption immediately cancels in-flight OCR and translation tasks so background resources and API quotas stop immediately.
