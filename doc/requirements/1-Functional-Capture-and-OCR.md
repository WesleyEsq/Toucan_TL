# Functional requirements: Capture and OCR

Status: active baseline. This document specifies screen and window capture, capture triggers, self-OCR prevention, frame filtering, and tiered OCR across Windows and Linux Wayland. Platform details live in [4-Client-and-Overlays.md](../4-Client-and-Overlays.md).

---

## 1. Screen and window capture (`CAP`)

- **CAP-1 (Platform-abstracted capture backends):** Screen and window capture must operate behind a `CaptureSource` protocol in `apps/engine/`:
  - On Windows 10/11: use `Windows.Graphics.Capture` (or compositor-safe capture) for monitors and application windows (including Borderless Fullscreen games and emulators) without injecting DLLs into target processes.
  - On Linux Wayland: use `xdg-desktop-portal` (`org.freedesktop.portal.ScreenCast`) over D-Bus and PipeWire streams.

- **CAP-2 (Permission denial and recovery):** If the user cancels or denies a capture permission dialog, or if a stream fails to initialize, the application must stay responsive, explain the state clearly, and allow retrying without restart.

- **CAP-3 (In-memory frame handling):** Captured frames and crops must remain in memory during normal operation and must never be written to disk unless the user explicitly enables a temporary diagnostic capture mode.

- **CAP-4 (Normalized crop regions and DPI scaling):** Users may capture a full monitor, a single window, or a rectangular crop region. All crop coordinates and OCR bounding boxes must be stored in normalized `[0.0, 1.0]` frame coordinates and map accurately across 100%, 125%, 150%, and 200% display scaling.

- **CAP-5 (Source resize and interruption handling):**
  - If the captured source resizes proportionally, normalized crop regions must remain aligned.
  - If the aspect ratio changes materially or the source window closes, monitor disconnects, or permission is revoked, the system must immediately cancel pending OCR/translation tasks, pause capture, and notify the user with a reconnect option.

- **CAP-6 (Two capture triggers):**
  - **Continuous Region Watch:** Samples the active region continuously, applying image-diff gating (`OCR-1`), text stability (`OCR-5`), and duplicate suppression (`OCR-6`).
  - **On-Demand Hotkey Snip / Full-Screen Capture:** Triggered by a global hotkey or UI button; captures one frame immediately, bypasses diff/stability/dedup gates, detects all text blocks in the target area, and displays results until dismissed or replaced.

- **CAP-7 (Self-OCR prevention):** The application must prevent OCR feedback loops from reading its own overlays:
  - On Windows: overlay windows must set `SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE)` so Windows Graphics Capture excludes ToucanTL overlays automatically, enabling safe In-Place Bounding-Box Overlays.
  - On Linux Wayland: On-Demand Hotkey Snip must hide ToucanTL overlays/selectors before snapping a frame; Continuous Watch prioritizes **Window Capture** (keeping the overlay outside the captured framebuffer completely), with second-monitor placement, overlap warnings, and translation-echo suppression as fallbacks for full-monitor capture.

---

## 2. Frame filtering and tiered OCR (`OCR`)

- **OCR-1 (Image-difference gate):** In Continuous Region Watch mode, each cropped frame must be compared against the previous processed frame so static scenes drop immediately before invoking OCR.

- **OCR-2 (Composable text detection and recognition):** Local OCR must separate box/bubble detection (`TextDetector`) and text recognition (`TextRecognizer`) behind a unified `OcrPipeline` accepting an in-memory cropped image and source language, returning ordered text blocks with text content, normalized bounding box `(x, y, w, h)`, orientation (horizontal/vertical), and confidence score where available.

- **OCR-3 (Tiered OCR engines):** The engine must support selecting from available OCR backends according to platform and capability:
  - **Cross-platform ONNX OCR (`onnxruntime` in Python):** Lightweight bundled **`PP-OCRv6` small** (~31 MB offline for Japanese, Chinese, and English) plus **`PP-OCRv5`** for Korean (with room for dedicated manga bubble detectors such as `comic-text-detector`) supporting horizontal and vertical text without bundling PyTorch or CUDA.
  - **Windows Native OCR (`Windows.Media.Ocr`):** Available automatically on Windows 10/11 with zero additional model download.
  - **Opt-In Vision-LLM Bypass:** When enabled by the user on a Vision-capable translation provider (cloud BYOK or local VLM via Ollama/LM Studio), skips local text recognition and sends cropped images directly for combined reading and translation.

- **OCR-4 (Empty and low-confidence filtering):** Frames yielding empty text or blocks below the configured confidence threshold must not trigger translation requests or erase the currently displayed subtitle unless the user clears the display.

- **OCR-5 (Text-stability window):** In Continuous Region Watch mode, non-empty OCR output must remain stable across a short configurable interval (settable to zero for instant-display games or static pages) before triggering translation so typewriter-animated dialogue does not fire partial requests.

- **OCR-6 (Duplicate and jitter suppression):** In Continuous Region Watch mode, repeated OCR results matching the last translated line (after normalizing minor whitespace and OCR punctuation jitter) must not fire duplicate translation requests while the same dialogue remains on screen.
