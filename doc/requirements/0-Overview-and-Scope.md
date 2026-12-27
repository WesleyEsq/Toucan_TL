# Software requirements overview and scope

Status: active baseline. This directory contains the Software Requirements Specification (SRS) for Toucan Translation Lens (ToucanTL). It defines the functional and non-functional requirements for the Phase 1 desktop client and the Phase 2 managed Cloud API Gateway.

For background and architecture, see [1-About.md](../1-About.md), [3-Architecture.md](../3-Architecture.md), [4-Client-and-Overlays.md](../4-Client-and-Overlays.md), [5-Cloud-Gateway.md](../5-Cloud-Gateway.md), [6-Development-plan.md](../6-Development-plan.md), [7-Testing-strategy.md](../7-Testing-strategy.md), [8-Threat-model.md](../8-Threat-model.md), and [9-UI-Design-Direction.md](../9-UI-Design-Direction.md).

---

## 1. Purpose

ToucanTL is a cross-platform desktop application (Windows-first target, developed on Linux Wayland) pairing a Tauri v2 UI/overlay shell (React + Rust) with a persistent Python engine CLI (`apps/engine/`) that captures on-screen text from Japanese, Korean, and Chinese games, manga, emulators, and digital media, detects and recognizes text via local OCR (or opt-in Vision LLM), translates it through pluggable providers, and renders low-latency in-place overlays on screen.

In Phase 2, ToucanTL adds an independent, cloud-agnostic managed API Gateway so non-technical users can translate out of the box using a lightweight free tier or low-margin prepaid credits without managing upstream API keys.

---

## 2. Operating environment and actors

- **Primary actor (Desktop User):** Installs ToucanTL, configures languages and translation providers (BYOK, local LLM server, or ToucanTL Gateway account), captures a region or triggers hotkey snips, reads overlays, and manages optional session context or glossaries.
- **Windows 10/11 Desktop (Primary Target):** Provides GPU-backed capture (`Windows.Graphics.Capture`), overlay exclusion (`WDA_EXCLUDEFROMCAPTURE`), native OCR (`Windows.Media.Ocr`), topmost click-through Win32 windows, and Windows Credential Manager.
- **Linux Wayland Desktop (Dev & Secondary Target):** Provides capture via `xdg-desktop-portal` (ScreenCast) and PipeWire, credentials via SecretService, and compositor-dependent overlay or side-panel display.
- **Local Engines:** Cross-platform ONNX OCR and text/bubble detection models (`onnxruntime` in Python), optional Windows native OCR, optional user-hosted local LLM/VLM servers (Ollama, LM Studio, `llama-server` over loopback HTTP), and optional lightweight local MT.
- **External Providers (BYOK):** User-configured cloud LLM, Vision LLM, or traditional MT APIs accessed over HTTPS using keys stored in the OS keyring.
- **ToucanTL Cloud API Gateway (Phase 2):** Containerized backend (Terraform + Docker Compose, initially on Oracle Cloud Always Free ARM) managing user accounts, quotas, translation caching, Merchant-of-Record credits, and upstream API routing.

---

## 3. Scope boundaries

### Phase 1: Desktop Client (v1)

- Tauri v2 desktop shell (React UI + Rust OS overlay/hotkey/sidecar host) paired with a bundled Python engine CLI (`toucantl-engine`) for Windows 10/11 and Linux Wayland.
- Two capture triggers: On-Demand Hotkey Snip / Full-Screen Translate and Continuous Region Watch.
- Three display modes: In-Place Bounding-Box Overlay (primary), optional Floating Subtitle Lens, and Docked / Second-Monitor Side Panel.
- Local-first OCR and text/bubble detection (ONNX Runtime models cross-platform; Windows native OCR on Windows) plus explicit opt-in Cloud/Local Vision-LLM mode.
- Ordered, bounded translation sessions supporting BYOK Cloud LLMs, BYOK Cloud MT, external local OpenAI-compatible LLM servers, and lightweight local MT.
- Optional, session-scoped rolling context and user-confirmed durable glossary/character profiles.
- Terminal-free first-run wizard, plain high-contrast themes, keyboard navigation, and 200% UI zoom without clipping.

### Phase 2: Managed Cloud API Gateway

- Authenticated HTTPS gateway with OAuth/email sign-up and bot protection.
- Lightweight free tier backed by server-side caching, strict per-user/IP rate limits, and self-hosted MT or capped low-cost models.
- Prepaid low-margin credit packs via a Merchant of Record with an immutable PostgreSQL credit ledger.
- Cloud-agnostic Terraform + Docker Compose deployment (initial OCI Always Free ARM target with automated off-VM encrypted backups).

### Phase 3+: Post-gateway ecosystem

- Native Document / Manga / PDF / CBZ reader mode reusing the bounding-box OCR and glossary pipeline.
- Additional UI localizations (Spanish, French, Japanese, Mandarin Chinese).
- Companion browser extension and longer-term localization assistance tooling.

### Explicitly out of scope

- DirectX/Vulkan/OpenGL DLL injection or game memory hooking for legacy exclusive fullscreen modes.
- Bundling PyTorch, CUDA, or multi-GB LLM weights inside the base desktop installer (optional offline `Hy-MT3-1.8B` + standalone `llama-server` downloads on demand).
- Built-in text-to-speech synthesis.
- Unbounded capture/translation queues or autonomous AI edits to durable user glossaries.

---

## 4. Domain glossary

- **Capture source:** The monitor or application window selected by the user for Continuous Region Watch or Hotkey Snip.
- **Normalized crop region:** A rectangle stored in `[0.0, 1.0]` coordinates relative to the captured frame dimensions so DPI scaling and proportional resizing stay aligned.
- **OCR block:** A recognized text segment paired with its normalized bounding box `(x, y, w, h)`, text orientation (horizontal or vertical), and confidence score.
- **Stable text:** Recognized OCR text in continuous mode that differs from the last translated line and remains unchanged across the stability window.
- **Translation session:** The stateful coordinator owning session and sequence IDs, bounded queues, cancellation, stale-response rejection, and optional session context.
- **In-place overlay:** A transparent click-through layer rendering translated text blocks directly over detected source bounding boxes.
- **Managed gateway:** The Phase 2 ToucanTL Cloud API Gateway proxying authenticated client translation requests to upstream engines.

---

## 5. Specification map

- [1-Functional-Capture-and-OCR.md](1-Functional-Capture-and-OCR.md): Windows and Linux capture, Continuous Watch and Hotkey Snip triggers, self-OCR prevention, image diffing, tiered OCR, and stability (`CAP-*`, `OCR-*`).
- [2-Functional-Translation-and-Context.md](2-Functional-Translation-and-Context.md): Session ordering, provider capabilities, BYOK/local/Vision/Gateway adapters, and bounded context/glossaries (`TRN-*`, `PRV-*`, `CTX-*`).
- [3-Functional-UI-and-Workspaces.md](3-Functional-UI-and-Workspaces.md): First-run wizard, main window, three overlay modes, region selector, hotkeys, privacy disclosures, and usage/credit display (`UI-*`).
- [4-Non-Functional-Requirements.md](4-Non-Functional-Requirements.md): Accessibility, latency/memory/installer budgets, security/privacy, reliability, and cross-platform packaging (`NFR-*`).
- [5-Functional-Cloud-Gateway.md](5-Functional-Cloud-Gateway.md): Phase 2 managed gateway auth, routing, caching, free-tier abuse control, prepaid credits, and cloud-agnostic infrastructure (`GW-*`).
