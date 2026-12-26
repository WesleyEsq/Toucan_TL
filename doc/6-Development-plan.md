# Development plan

Status: Phase 0 complete (migrated to Tauri v2 shell + persistent Python stdio CLI); preparing Phase 1. ToucanTL is built in sequential phases so each milestone produces a usable, tested system rather than disconnected parts. The desktop application is completed and validated with users first; the managed Cloud API Gateway follows in Phase 4 once real client usage justifies cloud infrastructure.

---

## Phase 0: Tauri v2 shell + Python engine scaffold and CI

- Initialize the Tauri v2 desktop shell under `apps/desktop/` (React + TypeScript frontend with locked flat Amber tokens, plus focused Rust host for overlay window controls, global hotkeys, and sidecar lifecycle).
- Initialize the Python 3.12+ engine CLI under `apps/engine/` (`toucantl-engine`) with pure core types/state machine, protocol definitions (`CaptureSource`, `TextDetector`, `TextRecognizer`, `TranslationProvider`, `GlossaryRepository`, `SecretStore`), and the persistent NDJSON `serve` loop over `stdin`/`stdout`.
- Wire CI workflows running Python lint/tests, Rust `cargo fmt`/`clippy`/`test`, frontend typecheck/build, and a Windows CI build check on every push so Linux-only development never silently breaks Windows targets.

---

## Phase 1: Prove the riskiest technical assumptions (3 spikes)

Because active development runs on Linux Wayland while Windows is the primary user platform, prove the three core visual-pipeline bottlenecks one spike at a time before building polish:

1. **Spike 1 — Local Python ONNX OCR & box detection:** Implement pure geometry/sorting/border-color sampling helpers plus `TextDetector` + `TextRecognizer` using PaddleOCR/RapidOCR ONNX models (`onnxruntime`), and benchmark latency, RAM usage, bounding-box accuracy, reading order, and horizontal/vertical CJK support via `toucantl-engine ocr` / `bench`. Also evaluate where local OCR is enough vs. where opt-in Vision LLMs are needed for stylized manga.
2. **Spike 2 — In-Place Bounding-Box Overlay on KDE Wayland:** Verify Tauri v2 transparent overlay windows, In-Place Bounding-Box rendering first (noting Wayland On-Demand Snip vs. Continuous Watch constraints), and DPI scaling behavior on the reference Linux desktop following [9-UI-Design-Direction.md](9-UI-Design-Direction.md).
3. **Spike 3 — Linux Wayland Screen Capture:** Implement `xdg-desktop-portal` ScreenCast + PipeWire capture returning in-memory frames and connect Capture → OCR Boxes → In-Place Overlay end to end on Linux.

Record baseline hardware benchmarks (CPU, RAM, capture-to-OCR latency) to set concrete release budgets.

---

## Phase 2: Complete v1 desktop translation loop

Deliver a working end-to-end desktop translator on Linux with clean Windows abstractions ready underneath:

- Build the async Python core pipeline: image-diff gating, split text/bubble detection and recognition, text-stability debouncing, deduplication, and `TranslationSession` (monotonic sequence IDs, bounded newest-line slot, cancellation, stale-response rejection).
- Wire both capture workflows over the Tauri ↔ Python stdio bridge:
  - On-Demand Hotkey Snip / Full-Screen Capture + In-Place Bounding-Box Overlay (primary).
  - Continuous Region Watch + In-Place or optional Floating Subtitle Lens.
  - Docked / Side Panel utility showing source OCR text, translation, and recent lines.
- Implement core `TranslationProvider` adapters in Python (`httpx.AsyncClient` with connection pooling):
  - BYOK Cloud LLMs (OpenAI-compatible, Gemini, DeepSeek).
  - Local OpenAI-compatible LLM/VLM server connector (Ollama, LM Studio, `llama-server`).
  - Opt-in Cloud Vision-LLM adapter for hard stylized/manga text.
  - Traditional MT adapter (BYOK Cloud MT and/or lightweight local MT).
- Wire OS keyring storage (`keyring` via `SecretStore`) and explicit cloud/vision privacy disclosures.

---

## Phase 3: Context, UX polish, and Windows product release

Turn the working core into an everyday-user Windows-first release:

- Add optional, session-scoped rolling context and user-confirmed durable glossary/character profiles in SQLite (inspectable, editable, clearable).
- Build the terminal-free first-run setup wizard, quick configuration views, flat Dark/Light/High-Contrast Amber themes, keyboard navigation, and 200% UI zoom reflow.
- Implement and verify the native Windows backends on Windows 10/11 (VM or dedicated Windows machine):
  - `Windows.Graphics.Capture` for monitors and borderless games.
  - Win32 click-through topmost overlays and `WDA_EXCLUDEFROMCAPTURE` self-OCR exclusion in Tauri Rust.
  - `Windows.Media.Ocr` native OCR adapter and Windows Credential Manager keyring.
  - Single Windows installer packaging (NSIS/MSI bundling the lean onedir Python sidecar without PyTorch), clean uninstall, and multi-DPI testing (100%–200%).
- Run an initial user beta with BYOK and local endpoints to validate accuracy, latency, and In-Place overlay feel.

---

## Phase 4: Managed Cloud API Gateway (Phase 2 of product vision)

Build and deploy the cloud backend specified in [5-Cloud-Gateway.md](5-Cloud-Gateway.md):

- Implement `services/gateway/` (auth, rate limiting, Redis translation cache, PostgreSQL credit ledger, upstream provider proxy, optional lightweight MT container, global spend circuit breaker).
- Write cloud-agnostic Docker Compose configs and Terraform modules (`infra/oci/` targeting Oracle Always Free ARM A1.Flex with automated off-VM DB backups).
- Integrate Merchant-of-Record webhooks (Paddle or Lemon Squeezy) for prepaid credit packs.
- Enable the `ToucanGatewayProvider` adapter and account login / credit balance UI inside the desktop client.

---

## Phase 5+: Documents and ecosystem expansion

After the screen translator and gateway are stable in production:

- Add a native Document / Manga / PDF / CBZ reader mode inside ToucanTL reusing the bounding-box detection, OCR, In-Place overlay, and glossary pipeline.
- Evaluate specialized manga bubble detectors (such as `comic-text-detector`) and UI localization (Spanish, French, Japanese, Mandarin Chinese).
- Explore a companion browser extension and localization-assistant workflows backed by the same gateway and glossary APIs.
