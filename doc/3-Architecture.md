# System architecture

This document defines the overall technical architecture of ToucanTL across the desktop client (Phase 1) and its interface to the managed Cloud API Gateway (Phase 2). Platform-specific capture and overlay behavior is detailed in [4-Client-and-Overlays.md](4-Client-and-Overlays.md), and cloud backend design is detailed in [5-Cloud-Gateway.md](5-Cloud-Gateway.md).

---

## 1. High-level topology

ToucanTL is split into two loosely coupled systems:

1. **ToucanTL Desktop Client (Phase 1):** A Tauri v2 desktop application with a Rust core backend and a lightweight Web UI frontend. It handles screen capture, frame gating, local OCR, overlays, hotkeys, local context/glossaries, and direct translation calls (BYOK or local OpenAI-compatible servers).

2. **ToucanTL Cloud API Gateway (Phase 2):** An independent, containerized backend service that authenticates users, enforces free-tier rate limits or credit balances, caches safe repeat translations, and proxies requests to upstream translation/LLM providers.

The desktop client never requires the Cloud Gateway to function. From the client's perspective, the Cloud Gateway is simply one implementation of the same `TranslationProvider` adapter interface used by direct cloud APIs and local engines.

---

## 2. Repository layout (target structure)

Once implementation begins, the repository is organized cleanly around Tauri v2 and independent cloud/infrastructure folders:

- `doc/`: Product vision, architecture, cloud design, plans, testing, threat model, and SRS.
- `apps/desktop/`: Tauri v2 desktop application.
  - `src-tauri/src/core/`: Pure domain logic (pipeline state machine, frame differ, text stability/dedup, session sequencer, context/glossary store, prompt builder).
  - `src-tauri/src/platform/`: OS trait definitions and implementations (`windows/` and `linux/`) for screen capture, overlay window flags, global hotkeys, native OCR, and OS keyring.
  - `src-tauri/src/ocr/`: OCR adapter trait and engines (Windows WinRT OCR, ONNX CJK/manga models via `ort`).
  - `src-tauri/src/providers/`: Translation provider adapters (OpenAI-compatible cloud/local, Gemini, DeepSeek, Cloud MT, local MT, Vision LLM, and ToucanTL Gateway client).
  - `src-tauri/src/storage/`: Local SQLite/JSON persistence for settings, profiles, and user-confirmed glossaries.
  - `src-tauri/src/commands/`: Thin Tauri IPC command handlers and event emitters.
  - `src/`: TypeScript Web UI (main control window, floating subtitle lens, in-place bounding-box overlay, region selector, first-run wizard).
- `services/gateway/` *(Phase 2)*: Cloud API Gateway service, auth, credit ledger, caching, and Dockerfiles.
- `infra/` *(Phase 2)*: Cloud-agnostic Terraform modules (`infra/oci/`, etc.) and `docker-compose.yml` deployment definitions.

---

## 3. Desktop core pipeline

Rather than traditional OOP MVC, the Rust core runs an **event-driven, bounded pipeline** with strict backpressure:

```
Capture Trigger (Continuous Region Watch OR Hotkey Snip)
  -> Platform Capture Adapter (in-memory BGRA/RGBA frame)
  -> Crop & Image-Diff Gate (drop unchanged frames in continuous mode)
  -> OCR Adapter (returns text blocks + bounding boxes + confidence)
     [OR Vision-LLM bypass when opt-in Vision mode is active]
  -> Text Stability & Dedup Gate (continuous mode only)
  -> Translation Session Service (session_id, seq_id, bounded queue, cancellation)
  -> Provider Adapter (BYOK / Local Server / Local MT / Managed Gateway)
  -> UI State Event -> Overlay / Side Panel Renderer
```

### Pipeline invariants

- **Source-agnostic translation requests:** The `TranslationSession` accepts normalized text-block requests (not raw screenshots, except when a Vision-capable adapter is explicitly chosen). This lets future document/PDF parsers or text hooks feed the exact same session and glossary layer.
- **Newest-line priority in continuous mode:** At most one translation request is in flight and at most one newer stable request waits in the slot. Newer stable text replaces the waiting slot and cancels the in-flight request if supported.
- **Stale-response rejection:** Every request carries `(session_id, seq_id)`. Responses from an older session or older sequence number are dropped before reaching the UI.
- **Configuration invalidation:** Changing provider, language pair, capture region, or context state bumps the session generation and cancels pending work.
- **Bounded retries:** Offline states, timeouts, and rate limits surface clear UI states instead of looping endlessly or draining quota.

---

## 4. OCR architecture

OCR runs behind a unified `OcrEngine` trait that accepts an in-memory cropped image plus source language and returns structured blocks (`text`, normalized `bbox`, orientation, confidence).

ToucanTL uses a pragmatic tiered OCR strategy rather than relying on a single heavy Python framework:

1. **Windows Native OCR (`Windows.Media.Ocr` via `windows-rs`):** Zero download size, fast execution, built into Windows 10/11. Strong baseline for clean horizontal text.
2. **Cross-Platform ONNX OCR (`ort` / ONNX Runtime):** Runs lightweight exported models (such as PaddleOCR/RapidOCR detection+recognition for JP/KR/ZH and optional specialized vertical Japanese models like `manga-ocr` ONNX) directly in Rust with no Python runtime.
3. **Opt-In Cloud Vision-LLM Mode:** Sends only the user-selected cropped image to a multimodal LLM for combined reading and translation. Particularly effective for stylized manga fonts, furigana, and noisy RPG HUDs. Requires explicit opt-in and clear privacy disclosure.

---

## 5. Translation provider architecture

Every translation engine implements a `TranslationProvider` trait that advertises explicit capabilities:

- Supported source and target language pairs.
- Context and glossary prompt support.
- Vision (direct cropped image) support.
- Streaming partial output and in-flight cancellation support.
- Usage reporting type (tokens, characters, credits, local estimate, or unavailable).

### Supported provider categories

- **BYOK Cloud LLMs:** OpenAI-compatible endpoints, Gemini, DeepSeek, etc., using persistent HTTP connection pooling (`reqwest`).
- **Local LLMs (External Server):** Connects to user-managed local servers (Ollama, LM Studio, `llama-server`) over loopback HTTP (`OpenAI-compatible` API). ToucanTL intentionally does not bundle `llama.cpp` or GPU drivers.
- **Traditional Machine Translation:** Cloud MT APIs (BYOK) and optional lightweight local MT (such as ONNX/CTranslate2-based models or external local service) for fast, low-resource, context-free translation.
- **ToucanTL Managed Gateway (Phase 2):** Authenticated HTTPS client connecting to the ToucanTL API Gateway using account tokens instead of user-owned upstream keys.

---

## 6. Context, glossaries, and local storage

- **Configuration and glossaries:** Stored locally in standard OS app-data directories (`AppData` on Windows, `XDG_CONFIG_HOME` / `XDG_DATA_HOME` on Linux) using SQLite (for glossaries, game profiles, and optional history) and typed JSON/TOML settings.
- **Credentials:** API keys and gateway auth tokens are stored strictly in OS-backed keychains (Windows Credential Manager via Win32, Linux SecretService/libsecret) through a `SecretStore` trait—never in plaintext config files or logs.
- **Two-part bounded context:**
  - **Rolling session window:** Fixed cap of recent source/translated line pairs, scoped strictly to the active session, inspectable and clearable independently of glossaries.
  - **User-confirmed durable facts (glossaries/profiles):** Character names, pronouns, and terminology stored per game/project profile. Models never autonomously mutate durable facts.

---

## 7. Adopted design patterns

ToucanTL standardizes on eight idiomatic patterns chosen specifically for an async Rust + Tauri v2 desktop pipeline and cloud gateway (avoiding heavy OOP inheritance trees and unnecessary abstraction):

1. **Hexagonal Architecture (Ports and Adapters):** `core/` owns pure domain traits (`CaptureBackend`, `OcrEngine`, `TranslationProvider`, `OverlayController`, `SecretStore`, `GlossaryRepository`, `Clock`) while OS APIs, ONNX Runtime, HTTP clients, and databases sit outside as swappable adapters.
2. **Explicit State Machines (Algebraic `enum`s):** Model `SessionState` (`Idle`, `WaitingPermission`, `Watching`, `Snipping`, `Translating`, `Paused`, `Error(SessionError)`) and capture modes as typed enums carrying state-specific data so invalid combinations are impossible to represent.
3. **Bounded Pipeline / Latest-Wins Channels:** Connect capture, OCR, and translation stages via bounded channels (`tokio::sync::watch` for newest-item overwrite semantics, bounded `mpsc` for commands) paired with `CancellationToken` for aborting superseded work.
4. **Strategy + Capability Descriptor:** Interchangeable OCR and translation engines advertise declarative `Capabilities` structs (languages, context, vision, streaming, cancellation, usage unit) so callers never branch on vendor names.
5. **Command / Unidirectional Event Flow (CQRS-lite at IPC):** The Web UI dispatches narrow typed commands to Rust (`StartWatch`, `TriggerSnip`, `ClearContext`), and Rust emits immutable state snapshots/events (`SessionUpdated`, `OverlayBlocksReady`) so all windows stay synchronized to one source of truth.
6. **Domain Newtypes:** Wrap critical primitives in zero-cost types (`SessionId(u64)`, `SeqId(u64)`, `NormalizedRect` validated to `[0.0, 1.0]`, `LanguageCode`, and `CreditMicros(i64)` in Phase 2—never floats for credits or money).
7. **Repository Pattern:** Encapsulate SQLite (desktop glossaries/profiles) and PostgreSQL (gateway accounts/credit ledger) behind small repository traits for clean migrations and in-memory test fakes.
8. **Structured Builders:** Use a dedicated `PromptBuilder` to separate system rules, durable glossary facts, rolling dialogue, and untrusted OCR text, alongside fluent fixture builders in tests.

---

## 8. Why Tauri v2 over Python/PySide6

- **Distribution for everyday Windows users:** Produces ~10–20 MB native installers (NSIS/MSI) using the system WebView2 runtime, avoiding 150 MB–2 GB Python/Qt/PaddlePaddle bundles and DLL conflicts.
- **Direct native OS access:** Rust calls `Windows.Graphics.Capture`, `SetWindowDisplayAffinity`, Win32 overlay styles, `Windows.Media.Ocr`, and Linux `ashpd`/PipeWire directly with minimal memory overhead.
- **Modern overlay rendering:** Rendering crisp, zoomable, accessible floating lenses and multi-bubble in-place overlays (and later a manga/PDF reader view) is dramatically cleaner in HTML/CSS than Qt Style Sheets, and shares frontend tooling with any future web extension.
