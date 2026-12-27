# Development plan

Status: Milestone 1 complete (OCR, In-Place Overlay, and Wayland streaming capture proven end to end); ready for Milestone 2 (translation providers and session ordering).

Numbering convention: **Product Phases** match [1-About.md](1-About.md) (**Phase 1** = Desktop Client, **Phase 2** = Managed Cloud API Gateway, **Phase 3** = Documents & Ecosystem). The sequential delivery steps below use **Milestones (M0–M5)** so "Phase 2" always refers strictly to the Cloud Gateway.

---

## Milestone 0 (Phase 1): Tauri v2 shell + Python engine scaffold and CI

- Initialize the Tauri v2 desktop shell under `apps/desktop/` (React + TypeScript frontend with locked flat Amber tokens, plus focused Rust host for overlay window controls, global hotkeys, and sidecar lifecycle).
- Initialize the Python 3.12+ engine CLI under `apps/engine/` (`toucantl-engine`) with pure core types/state machine, protocol definitions (`CaptureSource`, `TextDetector`, `TextRecognizer`, `TranslationProvider`, `GlossaryRepository`, `SecretStore`), and the persistent NDJSON `serve` loop over `stdin`/`stdout`.
- Wire CI workflows running Python lint/tests, Rust `cargo fmt`/`clippy`/`test`, frontend typecheck/build, and a Windows CI build check on every push so Linux-only development never silently breaks Windows targets.

---

## Milestone 1 (Phase 1): Prove the riskiest technical assumptions (complete)

Because active development runs on Linux Wayland while Windows is the primary user platform, all three core visual-pipeline bottlenecks were prototyped and verified on KDE Plasma Wayland before building polish:

1. **Spike 1 — Local Python ONNX OCR & box detection (done):** Implemented pure geometry, reading-order sorting, interior-mode color sampling, confidence/noise filtering, furigana cover-up masking, and line/bubble merging behind `rapidocr` + `onnxruntime` (`PP-OCRv6_det_small` + `PP-OCRv6_rec_small`, 31 MB bundled offline, zero PyTorch). Benchmarked across 8 real screenshots (VNs, PC-98, NES pixel RPG, 3DS sliders, B&W and color manga spreads).
2. **Spike 2 — In-Place Bounding-Box Overlay on KDE Wayland (done):** Confirmed true transparent Tauri v2 overlay windows on KWin Wayland, validated all 8 screenshots visually with real composited PNGs, added collision-clamped horizontal reflow, 100% solid flat fills, chrome-free click-through lock, always-on-top, source-size auto-fit, and **Fill Monitor**.
3. **Spike 3 — Linux Wayland Screen Capture & Sidecar Bridge (done):** Wired `xdg-desktop-portal` ScreenCast (`dbus-fast`) + GStreamer `pipewiresrc` (3 FPS, self-framed PPM `P6`) → drop-never-queue `FrameGate` → persistent async NDJSON `toucantl-engine serve` supervised by Tauri Rust. Verified findings are logged in [4-Client-and-Overlays.md](4-Client-and-Overlays.md).

### Recorded Milestone 1 baseline (CPU only, Linux dev host)

- **Bundled model footprint:** ~31 MB (`PP-OCRv6_det_small.onnx` 9.5 MB + `PP-OCRv6_rec_small.onnx` 21 MB).
- **Cold load:** ~610–745 ms.
- **Peak RSS memory:** ~225–328 MB (Python + ONNX Runtime + OpenCV headless).
- **Warm OCR latency (p50):** 129 ms (`retro_rpg_menu`) to 367 ms (`manga_spread`).
- **Capture gating:** 3 FPS stream with `32×18` thumbnail diff (`0.02` change, `0.18` scene-clear, `2` settle frames, 256-entry LRU text cache).

---

## Milestone 2 (Phase 1): Complete v1 desktop translation loop

Deliver a fast, low-latency end-to-end desktop translator on Linux with clean Windows abstractions ready underneath, built in small, empirically verified steps:

- **Low-latency capture path:** Move streaming capture from 3 FPS to **10 FPS** with zero-copy `RGB8` `P6` frames and `settle_frames = 3` (~200 ms settle wait instead of ~670 ms), keeping static-screen diffing under 0.2 ms.
- **Clean engine orchestration & partial caching:** Split `cli/protocol.py` into a thin NDJSON router plus `core/engine_service.py`. Upgrade `TranslationSession` to partial per-block caching (resolving cached blocks immediately and sending only uncached misses downstream), alongside monotonic `(session_id, seq_id)` ordering, bounded newest-line priority (1 in-flight + 1 waiting), cancellation, and stale-response rejection.
- **One unified Phase 1 translation protocol (`OpenAiCompatProvider`):**
  - **Built-in Offline (`Hy-MT3-1.8B-Q4_K_M`, Apache 2.0):** Selected after empirical benchmarking across the 8 `local_samples/` fixtures (`OPUS-MT` 70 ms/157 MB and `FuguMT` 44 ms/134 MB were too weak on slang and names; `M2M100-418M` hit repetition loops; `MADLAD-400-3B` took 3.1 GB RAM / ~1.8 s CPU; `Hy-MT3-1.8B` dramatically outperformed all of them at ~1.9 GB RAM / 315 ms/block CPU, and ~1.5 GB RAM / 72–139 ms/block warmed on Vulkan). Delivered via an optional 1-click SHA-256 verified download of standalone `llama-server` + GGUF (CPU default or Vulkan GPU toggle), keeping the base installer lean.
  - **Persistent HTTP/2 LLM (`OpenAiCompatProvider`):** Single `httpx.AsyncClient(http2=True)` adapter (no fallback HTTP stack) covering built-in `Hy-MT3-1.8B` (1:1 single-line prompt mode), BYOK cloud LLMs, and external local servers (Ollama, LM Studio, `llama-server`) using simple whole-frame responses.
  - Add opt-in Vision-LLM and native Gemini adapters later on the same `TranslationProvider` protocol once the core loop is rock-solid.
- **Capture triggers, display surfaces, and security:**
  - Wire OS keyring storage (`keyring` via `SecretStore`), atomic `settings.json`, and explicit data-boundary disclosures (`OCR Only`, `Local Only`, `Cloud Text`, `Cloud Vision`).
  - Complete the compact panel controls, click-through-by-default In-Place Overlay, On-Demand Hotkey Snip / Full-Screen Capture, and Docked / Side Panel transcript view.

---

## Milestone 3 (Phase 1): Context, UX polish, and Windows product release

Turn the working core into an everyday-user Windows-first release:

- Add optional, session-scoped rolling context and user-confirmed durable glossary/character profiles in `toucantl.db` (SQLite WAL mode, inspectable, editable, clearable).
- Build the terminal-free first-run setup wizard, quick configuration views, flat Dark/Light/High-Contrast Amber themes, multi-monitor awareness, tray/auto-minimize watching mode, keyboard navigation, and 200% UI zoom reflow.
- Implement and verify the native Windows backends on Windows 10/11 (VM or dedicated Windows machine):
  - `Windows.Graphics.Capture` for monitors and borderless games.
  - Win32 click-through topmost overlays, exact window rect snapping (`GetWindowRect` / `EnumDisplayMonitors`), and `WDA_EXCLUDEFROMCAPTURE` self-OCR exclusion in Tauri Rust.
  - `Windows.Media.Ocr` native OCR adapter and Windows Credential Manager keyring.
  - Single Windows installer packaging (NSIS/MSI bundling the lean onedir Python sidecar without PyTorch), clean uninstall, and multi-DPI testing (100%–200%).
- Run an initial user beta with BYOK and local endpoints to validate accuracy, latency, and In-Place overlay feel.

---

## Milestone 4 (Phase 2): Managed Cloud API Gateway

Build and deploy the cloud backend specified in [5-Cloud-Gateway.md](5-Cloud-Gateway.md):

- Implement `services/gateway/` (auth, rate limiting, Redis translation cache, PostgreSQL credit ledger, upstream provider proxy, optional lightweight MT container, global spend circuit breaker).
- Write cloud-agnostic Docker Compose configs and Terraform modules (`infra/oci/` targeting Oracle Always Free ARM A1.Flex with automated off-VM DB backups).
- Integrate Merchant-of-Record webhooks (Paddle or Lemon Squeezy) for prepaid credit packs.
- Enable the `ToucanGatewayProvider` adapter and account login / credit balance UI inside the desktop client.

---

## Milestone 5+ (Phase 3): Documents and ecosystem expansion

After the screen translator and gateway are stable in production:

- Add a native Document / Manga / PDF / CBZ reader mode inside ToucanTL reusing the bounding-box detection, OCR, In-Place overlay, and glossary pipeline.
- Evaluate specialized manga bubble detectors (such as `comic-text-detector`) and UI localization (Spanish, French, Japanese, Mandarin Chinese).
- Explore a companion browser extension and localization-assistant workflows backed by the same gateway and glossary APIs.
