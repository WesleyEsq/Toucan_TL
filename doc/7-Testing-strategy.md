# Testing strategy

Status: planning. This document defines how the ToucanTL desktop client and future Cloud API Gateway are verified so regressions are caught early without slowing down iteration.

---

## 1. Core principles

- **Fast, deterministic, offline default suite:** Automated unit, contract, and pipeline tests run with zero live network calls, zero real API keys, and zero OS display dependencies by programming against Rust traits (`CaptureBackend`, `OcrEngine`, `TranslationProvider`, `SecretStore`).
- **Arrange-Act-Assert clarity:** Tests focus on domain invariants and failure paths rather than brittle assertions on exact LLM phrasing or internal implementation details.
- **No private user data in fixtures:** Test images and text fixtures are synthetic or openly licensed and scrubbed of personal data.

---

## 2. Desktop client test levels

### Unit tests (`cargo test` and frontend unit tests)

Pure logic with no OS I/O or network:

- Image-diff thresholds, normalized crop coordinate math, and aspect-ratio resize detection.
- Text stability windows, punctuation-jitter deduplication, and translation-echo suppression.
- `TranslationSession` ordering: newest-line priority, single waiting slot replacement, monotonic sequence IDs, stale-response rejection, and config-change invalidation.
- Context window caps, backlog/repeated-line deduplication, glossary injection, and untrusted-text prompt framing.
- Frontend state reducers, bounding-box layout scaling, and IPC type serialization.

### Contract and integration tests

Real components wired together with fake adapters at the OS and HTTP boundaries:

- Provider adapters verified against local mock HTTP servers (`wiremock`) for normal responses, streaming chunks, cancellation, timeouts, HTTP 429 rate limits, malformed JSON, and offline errors.
- OCR adapters tested against small licensed CJK test images (horizontal Japanese, vertical Japanese, Korean, Simplified/Traditional Chinese) validating bounding-box structure and non-empty text.
- End-to-end pipeline integration tests feeding scripted frame sequences (static frames, typewriter dialogue, rapid skips, stream disconnects) through the real session service.

### Cross-platform compilation and packaging checks (CI)

Because development happens on Linux while Windows is the primary target:

- Every pull request runs Rust unit/integration tests, `clippy`, `rustfmt`, frontend type-check/tests, and a **Windows compilation check** (native Windows runner on GitHub Actions) to guarantee `#[cfg(target_os = "windows")]` code never bitrots.
- Release builds verify Windows NSIS/MSI installers and Linux AppImage/Flatpak bundles.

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

Treat model quality separately from CI pass/fail tests using a small, versioned synthetic/licensed benchmark set (VN dialogue boxes, RPG menus, vertical manga panels across JP/KR/ZH):

- Track OCR character accuracy, reading-order correctness, end-to-end p50/p95 latency, and memory footprint per OCR engine (`Windows.Media.Ocr`, ONNX RapidOCR, optional `manga-ocr`, opt-in Vision-LLM).
- Compare translations with and without rolling context/glossary against a fixed rubric before adding context complexity.

---

## 4. Cloud API Gateway verification (Phase 4)

Before opening the managed gateway to real users:

- **Unit and API integration tests:** Auth token validation, per-user/IP rate limits, Redis cache hit/miss rules (confirming context/glossary/vision requests are never globally cached), upstream timeout handling, and global spend circuit breaker.
- **Credit ledger concurrency tests:** Parallel translation requests against a low balance must never produce negative balances or double-charge; duplicate Merchant-of-Record webhooks must be strictly idempotent.
- **Infrastructure and recovery drill:** Run `terraform plan` validation in CI, deploy via Docker Compose to a staging VM, and execute one full backup-and-restore drill onto a fresh instance to verify cloud portability.
