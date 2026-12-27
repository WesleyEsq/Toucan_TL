# Non-functional requirements

Status: active baseline. This document defines accessibility, performance, security, privacy, reliability, and packaging requirements across the desktop client and Phase 2 Cloud Gateway. Verification procedures live in [7-Testing-strategy.md](../7-Testing-strategy.md) and security analysis in [8-Threat-model.md](../8-Threat-model.md).

---

## 1. Accessibility (`NFR-ACC`)

ToucanTL uses WCAG 2 principles as practical desktop guidance without claiming formal web conformance.

- **NFR-ACC-1 (Keyboard-only operation):** Every action in the setup wizard, main control window, region selector, glossary editor, and focusable Side Panel must be operable via keyboard alone with logical tab order and visible focus rings.

- **NFR-ACC-2 (Screen-reader semantics):** Interactive UI controls, status banners, and completed translations in focusable windows must expose clear ARIA roles, accessible names, and live-region announcements (waiting for full line completion when streaming so screen readers are not interrupted per token).

- **NFR-ACC-3 (UI zoom without clipping):** Control windows, Side Panel, and subtitle lens must support scaling up to 200% with clean reflow and no clipped controls or text.

- **NFR-ACC-4 (Plain high-contrast themes):** Built-in themes must use flat, solid colors without decorative animations or gradients, including a high-contrast preset designed to stay readable over busy game visuals.

---

## 2. Performance and resource budgets (`NFR-PERF`)

- **NFR-PERF-1 (Recorded reference benchmarks):** Baseline startup/model-load time, peak RSS memory, and OCR latency measured in Milestone 1 on the Linux dev host are recorded in [6-Development-plan.md](../6-Development-plan.md) and tracked as release gates thereafter.

- **NFR-PERF-2 (Near-zero idle overhead):** When the watched region is static, image-diff gating must prevent OCR and translation calls so CPU/GPU usage stays minimal and zero cloud API quota or credits are spent.

- **NFR-PERF-3 (Lean client footprint and optional offline runtime):** The base desktop bundle (Tauri v2 shell using OS WebView2 / WebKitGTK + lean onedir Python engine using `onnxruntime` and lightweight imaging libraries) must avoid bundling full browser engines, PyTorch/CUDA, or multi-GB LLM weights so installer size stays reasonable (~100–150 MB; runtime RSS baseline in Milestone 1 is ~225–330 MB with ONNX OCR models warm in memory). The optional on-demand `Hy-MT3-1.8B-Q4_K_M` pack runs via a standalone `llama-server` (~1.9 GB system RAM / 0 VRAM on CPU default, or ~1.5 GB RAM with optional Vulkan GPU offload).

- **NFR-PERF-4 (Bounded memory under load):** Rapidly changing screens or slow provider responses must never cause unbounded growth in frame buffers, pending queues, or session context memory.

---

## 3. Security and privacy (`NFR-SEC`)

These requirements enforce [8-Threat-model.md](../8-Threat-model.md):

- **NFR-SEC-1 (Explicit data boundaries):** Screenshots stay in local memory by default and are never sent over the network unless the user explicitly enables an opt-in Vision-LLM provider. Standard cloud text providers receive only recognized OCR text and user-enabled context/glossary.

- **NFR-SEC-2 (OS-backed secret storage):** BYOK API keys and Phase 2 Gateway auth tokens must be stored in OS-backed keyrings (Windows Credential Manager, Linux SecretService) via `SecretStore`, never in `localStorage`, plaintext config files, logs, or crash reports.

- **NFR-SEC-3 (Privacy-safe logging):** Default client and gateway logs must not store raw screenshots, recognized OCR text, prompts, context, or translations. Diagnostic capture/prompt logging on the client must be opt-in, temporary, and clearly indicated.

- **NFR-SEC-4 (Untrusted input isolation):** OCR output and remote model responses must be treated strictly as untrusted data and never executed as code, shell commands, or autonomous updates to durable glossaries or settings.

- **NFR-SEC-5 (Verified local model downloads):** Downloaded ONNX OCR models must come from pinned URLs, pass SHA-256 checksum validation, reside in standard OS app-data directories, and document their licenses.

- **NFR-SEC-6 (Gateway transport and key isolation):** All Phase 2 Gateway traffic must use HTTPS (TLS 1.2+), keep upstream provider keys exclusively server-side, verify Merchant-of-Record webhook signatures, and exclude context/glossary/vision payloads from shared caching.

---

## 4. Reliability, maintainability, and packaging (`NFR-REL`, `NFR-PKG`)

- **NFR-REL-1 (Soak stability):** The desktop client must complete a two-hour continuous reference session without crashes, unhandled panics, deadlocked channels, or unbounded memory growth.

- **NFR-REL-2 (Fault isolation):** Failures in capture streams, OCR inference, OS keyring access, or remote providers must be caught at adapter boundaries and surfaced as typed UI errors without crashing the application.

- **NFR-REL-3 (Cross-platform maintainability):** Domain logic must remain decoupled from OS APIs and HTTP clients so offline unit and integration suites run fast on any platform, and Windows builds are continuously verified in CI even when primary development occurs on Linux.

- **NFR-PKG-1 (Consumer-ready Windows installation):** Windows releases must ship as a standard single installer (NSIS or MSI) that installs, upgrades, and uninstalls cleanly without terminal commands or manual runtime setup, and runs fully offline when paired with local OCR and a local translation backend.

- **NFR-PKG-2 (Linux packaging and clean uninstall):** Linux builds must provide clean desktop packaging (AppImage/Flatpak) and document all config (`XDG_CONFIG_HOME`), model data (`XDG_DATA_HOME`), and keyring locations for clean removal.
