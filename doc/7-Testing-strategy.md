# Testing strategy

Status: active baseline (Milestone 1 verified; Milestone 2+ planned). This document defines how the ToucanTL desktop client and future Cloud API Gateway are verified so regressions are caught early without slowing down iteration.

---

## 1. Development testing workflow (Hybrid TDD)

Testing is embedded into day-to-day development using a three-track Hybrid TDD workflow rather than applying rigid test-first rules to OS windowing or CSS pixels:

1. **Strict TDD (Red → Green → Refactor) for `apps/engine/core/` and Gateway business logic:** Write failing unit tests first for frame diffing, coordinate normalization, reading-order sorting, interior-mode color sampling, furigana cover-up masking, bubble merging, text-stability debouncing, sequence/stale rejection, context deduplication, prompt framing, and Phase 2 credit ledger atomicity. Because `core/` has zero OS or network I/O, the offline test suite completes in under a second.
2. **Contract tests alongside every Adapter:** Whenever adding a translation provider (`OpenAiCompat`, `Gemini`, `DeepSeek`, `ToucanGateway`), OCR stage (`TextDetector`/`TextRecognizer`), or stdio protocol command, pair it with deterministic mock-HTTP (`respx`/`httpx.MockTransport`) or fixture-based contract tests covering happy paths, streaming/cancellation, timeouts, HTTP 429 rate limits, malformed JSON, and offline errors.
3. **Spike → Lock → Checklist for OS Capture and UI Overlays:** Prototype OS-specific capture (PipeWire, `Windows.Graphics.Capture`), overlay window flags, and CSS bounding-box layouts directly on the real desktop first, then lock the adapter boundary with fake-backed integration tests and add a verification item to the manual OS checklist below.

### Core testing principles

- **Fast, deterministic, offline default suite:** Automated unit, contract, and pipeline tests run with zero live network calls, zero real API keys, zero downloaded ONNX binaries, and zero OS display dependencies by programming against Python `Protocol` ports (`CaptureSource`, `TextDetector`, `TextRecognizer`, `TranslationProvider`, `SecretStore`, `Clock`) and Rust OS traits (`OverlayController`, `HotkeyManager`).
- **Deterministic async time:** Use an injected `Clock` protocol so stability windows (`OCR-5`), rate limits, and timeouts execute in milliseconds without real `sleep()` flakiness.
- **Arrange-Act-Assert with builders:** Use small fixture helpers (`make_frame`, `make_ocr_block`, `make_request`) and assert domain invariants and failure paths rather than brittle exact LLM prose.
- **No private user data in fixtures:** Test images and text fixtures are synthetic or openly licensed and scrubbed of personal data.

### Definition of Done (per feature)

- New `apps/engine/core/` and gateway logic is covered by deterministic offline tests (Arrange-Act-Assert, zero real sleeps).
- Automated quality gates pass: Python lint/typecheck/tests, Rust shell `cargo fmt --check`, `cargo clippy --all-targets -- -D warnings`, `cargo test --lib`, and frontend `tsc --noEmit` + `vite build`.
- Windows `#[cfg(target_os = "windows")]` shell targets compile cleanly in CI.
- Affected documentation in `doc/` is updated if any contract, capability, or requirement changed.

---

## 2. Desktop client test levels

### Unit tests (`pytest`/`unittest`, `cargo test`, and frontend unit tests)

Pure logic with no OS I/O or network:

- Image-diff thresholds, normalized crop coordinate math, reading-order sorting, interior-mode color sampling, furigana cover-up masking, bubble merging, collision-clamped overlay reflow, and PPM `P6` stream parsing.
- Text stability windows, punctuation-jitter deduplication, and translation-echo suppression.
- `TranslationSession` ordering: newest-line priority, single waiting slot replacement, monotonic sequence IDs, stale-response rejection, and config-change invalidation.
- Context window caps, backlog/repeated-line deduplication, glossary injection, and untrusted-text prompt framing.
- NDJSON stdio request/response/event framing and Tauri sidecar relay parsing.
- Frontend state reducers, bounding-box layout scaling, and IPC type serialization.

### Contract and integration tests

Real components wired together with fake adapters at the OS and HTTP boundaries:

- Provider adapters verified against local mock HTTP transports (`httpx.MockTransport` / `respx`) for normal responses, streaming chunks, cancellation, timeouts, HTTP 429 rate limits, malformed JSON, and offline errors.
- OCR pipeline tested against small licensed CJK test images (horizontal Japanese, vertical Japanese, Korean, Simplified/Traditional Chinese) validating bounding-box structure and non-empty text (run locally via `toucantl-engine bench`, keeping CI offline and model-free).
- End-to-end pipeline integration tests feeding scripted frame sequences (static frames, typewriter dialogue, rapid skips, stream disconnects) through the real session service and stdio protocol.

### Cross-platform compilation and packaging checks (CI)

Because development happens on Linux while Windows is the primary target:

- Every pull request runs Python engine lint/tests, Rust shell `clippy`/`rustfmt`/`test`, frontend type-check/build, and a **Windows compilation check** (native Windows runner on GitHub Actions) to guarantee `#[cfg(target_os = "windows")]` shell code never bitrots.
- Release builds verify Windows NSIS/MSI installers (bundling the lean Python engine) and Linux AppImage/Flatpak bundles.

### System and manual OS verification

Run before milestones and releases on real OS sessions (Linux Wayland during active dev; Windows 10/11 VM or hardware before Windows beta/release):

1. **First-run onboarding:** Complete setup wizard without a terminal and translate a line.
2. **Capture permission and recovery:** Cancel, deny, close target window, and disconnect monitor; confirm clean pause and reconnect.
3. **DPI scaling and resize:** Test 100%, 125%, 150%, and 200% scaling across Continuous Watch and Hotkey Snip.
4. **Windows overlay and anti-feedback:** Verify click-through topmost overlays over a Borderless Fullscreen game and confirm `WDA_EXCLUDEFROMCAPTURE` prevents self-OCR even with In-Place Bounding-Box Overlay active.
5. **Linux Wayland fallback:** Verify Side Panel baseline works everywhere, and overlays degrade gracefully on compositors that restrict global positioning.
6. **Provider isolation:** Switch between BYOK Cloud LLM, local Ollama server, Vision-LLM, and traditional MT without leaking keys, context, or pending responses.
7. **Accessibility check:** Keyboard-only flow, focus visibility, screen-reader labels, and 200% zoom without clipped text.
8. **Soak stability:** Two-hour continuous session verifying stable RAM/VRAM usage and zero deadlocks.

---

## 3. OCR and translation quality evaluation

Treat model quality separately from CI pass/fail tests using a small, versioned synthetic/licensed benchmark set (game dialogue boxes, RPG menus, vertical manga panels across JP/KR/ZH):

- Track OCR character accuracy, bounding-box/reading-order correctness, end-to-end p50/p95 latency, and memory footprint per OCR backend (`Windows.Media.Ocr`, PaddleOCR/RapidOCR ONNX, optional manga bubble detectors, opt-in Vision-LLM).
- Compare translations with and without rolling context/glossary against a fixed rubric before adding context complexity.

---

## 4. Cloud API Gateway verification (Phase 2 / Milestone 4)

Before opening the managed gateway to real users:

- **Unit and API integration tests:** Auth token validation, per-user/IP rate limits, Redis cache hit/miss rules (confirming context/glossary/vision requests are never globally cached), upstream timeout handling, and global spend circuit breaker.
- **Credit ledger concurrency tests:** Parallel translation requests against a low balance must never produce negative balances or double-charge; duplicate Merchant-of-Record webhooks must be strictly idempotent.
- **Infrastructure and recovery drill:** Run `terraform plan` validation in CI, deploy via Docker Compose to a staging VM, and execute one full backup-and-restore drill onto a fresh instance to verify cloud portability.
