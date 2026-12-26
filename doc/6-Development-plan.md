# Development plan

Status: planning. ToucanTL is built in sequential phases so each milestone produces a usable, tested system rather than disconnected parts. The desktop application is completed and validated with users first; the managed Cloud API Gateway follows in Phase 4 once real client usage justifies cloud infrastructure.

---

## Phase 0: Tauri v2 scaffold and cross-platform CI

- Remove the legacy Python MVC stub layout and initialize the Tauri v2 workspace under `apps/desktop/` (Rust backend + strict TypeScript frontend).
- Define core Rust platform traits (`CaptureBackend`, `OverlayController`, `HotkeyManager`, `NativeOcrBackend`, `SecretStore`) with Linux and Windows module stubs.
- Set up CI workflows running `cargo test`, frontend type-check/tests, linting, and a Windows compilation check (`cargo check --target x86_64-pc-windows-msvc` or native Windows runner) on every push so Linux-only development never silently breaks Windows builds.

---

## Phase 1: Prove the riskiest technical assumptions

Because active development runs on Linux Wayland while Windows is the primary user platform, prove the core pipeline bottlenecks before building polish:

- Implement the Linux Wayland capture backend (`xdg-desktop-portal` ScreenCast + PipeWire via `ashpd`) returning in-memory frames.
- Integrate cross-platform ONNX OCR (`ort` with RapidOCR/PaddleOCR-ONNX models for Japanese, Korean, and Chinese) and benchmark latency, RAM usage, bounding-box accuracy, reading order, and horizontal/vertical text support (required for the primary In-Place Overlay).
- Verify Tauri v2 transparent overlay windows, In-Place Bounding-Box rendering first (noting Wayland On-Demand Snip vs. Continuous Watch constraints), and DPI scaling behavior on the reference Linux desktop, following [9-UI-Design-Direction.md](9-UI-Design-Direction.md).
- Record baseline hardware benchmarks (CPU, GPU, RAM, capture-to-OCR latency, OCR-to-translation latency) to set concrete release budgets.

---

## Phase 2: Complete v1 desktop translation loop

Deliver a working end-to-end desktop translator on Linux with clean Windows abstractions ready underneath:

- Build the event-driven Rust core pipeline: image-diff gating, OCR block extraction, text-stability debouncing, deduplication, and `TranslationSession` (monotonic sequence IDs, bounded newest-line queue, cancellation, stale-response rejection).
- Implement both capture workflows:
  - Continuous Region Watch + Floating Subtitle Lens.
  - On-Demand Hotkey Snip / Full-Screen Capture + In-Place Bounding-Box Overlay.
  - Docked / Side Panel baseline showing source OCR text, translation, and recent lines.
- Implement core `TranslationProvider` adapters:
  - BYOK Cloud LLMs (OpenAI-compatible, Gemini, DeepSeek) with persistent HTTP connection reuse.
  - Local OpenAI-compatible LLM server connector (Ollama, LM Studio, `llama-server`).
  - Opt-in Cloud Vision-LLM adapter for hard stylized/manga text.
  - Traditional MT adapter (BYOK Cloud MT and/or lightweight local MT).
- Wire OS keyring storage (`SecretStore`) and explicit cloud/vision privacy disclosures.

---

## Phase 3: Context, UX polish, and Windows product release

Turn the working core into an everyday-user Windows-first release:

- Add optional, session-scoped rolling context and user-confirmed durable glossary/character profiles (inspectable, editable, clearable).
- Build the terminal-free first-run setup wizard, quick configuration panel, plain high-contrast themes, keyboard navigation, and 200% UI zoom reflow.
- Implement and verify the native Windows platform backends on Windows 10/11 (VM or dedicated Windows machine):
  - `Windows.Graphics.Capture` for monitors and borderless games.
  - Win32 click-through topmost overlays and `WDA_EXCLUDEFROMCAPTURE` self-OCR exclusion.
  - `Windows.Media.Ocr` native OCR engine and Windows Credential Manager keyring.
  - Windows installer packaging (NSIS/MSI), clean uninstall, and multi-DPI testing (100%–200%).
- Run an initial user beta with BYOK and local endpoints to validate accuracy, latency, and overlay feel.

---

## Phase 4: Managed Cloud API Gateway (Phase 2 of product vision)

Build and deploy the cloud backend specified in [5-Cloud-Gateway.md](5-Cloud-Gateway.md):

- Implement `services/gateway/` (auth, rate limiting, Redis translation cache, PostgreSQL credit ledger, upstream provider proxy, optional lightweight MT container, global spend circuit breaker).
- Write cloud-agnostic Docker Compose configs and Terraform modules (`infra/oci/` targeting Oracle Always Free ARM A1.Flex with automated off-VM DB backups).
- Integrate Merchant-of-Record webhooks (Paddle or Lemon Squeezy) for prepaid credit packs.
- Enable the `ToucanGatewayProvider` adapter and account login / credit balance UI inside the Tauri desktop client.

---

## Phase 5+: Documents and ecosystem expansion

After the screen translator and gateway are stable in production:

- Add a native Document / Manga / PDF reader mode inside ToucanTL reusing the bounding-box OCR, in-place overlay, and glossary system.
- Evaluate specialized Japanese vertical OCR upgrades (e.g., `manga-ocr` ONNX) and UI localization (Spanish, French, Japanese, Mandarin Chinese).
- Explore a companion browser extension and localization-assistant workflows backed by the same gateway and glossary APIs.
