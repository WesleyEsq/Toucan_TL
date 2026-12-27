# System architecture

This document defines the overall technical architecture of ToucanTL across the desktop application (Phase 1) and its interface to the managed Cloud API Gateway (Phase 2). Platform-specific capture and overlay behavior is detailed in [4-Client-and-Overlays.md](4-Client-and-Overlays.md), UI visual language in [9-UI-Design-Direction.md](9-UI-Design-Direction.md), and cloud backend design in [5-Cloud-Gateway.md](5-Cloud-Gateway.md).

---

## 1. High-level topology

ToucanTL is split into two loosely coupled systems, with the desktop client itself cleanly separated by responsibility between a Tauri v2 OS/UI shell and a persistent Python engine CLI:

1. **ToucanTL Desktop Application (Phase 1):**
   - **Tauri v2 Desktop Shell (`apps/desktop/`):** React + TypeScript Web UI for all windows (In-Place Bounding-Box Overlay, Main Control Window, Side Panel, optional Subtitle Lens, setup wizard) paired with a focused Rust host that handles OS windowing flags (`WS_EX_TRANSPARENT`, `WDA_EXCLUDEFROMCAPTURE`), global hotkeys, and supervising the Python engine subprocess.
   - **Python Engine CLI (`apps/engine/`):** Owns screen capture, universal frame gating, text/bubble detection, OCR and post-processing, interior-mode color sampling, session ordering, translation providers (BYOK, local OpenAI-compatible servers, opt-in Vision LLMs), rolling context, SQLite glossaries, and OS keyring access.

2. **ToucanTL Cloud API Gateway (Phase 2):** An independent, containerized backend service that authenticates users, enforces free-tier rate limits or credit balances, caches safe repeat translations, and proxies requests to upstream translation/LLM providers.

The desktop client never requires the Cloud Gateway to function. From the Python engine's perspective, the Cloud Gateway is simply one implementation of the same `TranslationProvider` protocol used by direct cloud APIs and local engines.

---

## 2. Repository layout

- `doc/`: Product vision, architecture, UI design direction, cloud design, plans, testing, threat model, and SRS.
- `apps/desktop/`: Tauri v2 shell and Web UI.
  - `src/`: React + TypeScript UI windows and components styled with the flat Amber design tokens in `src/styles.css`.
  - `src-tauri/src/platform/`: OS adapters (`windows.rs` and `linux.rs`) strictly for overlay window flags, capture exclusion, and global hotkeys.
  - `src-tauri/src/sidecar/`: Process supervisor that spawns `toucantl-engine serve`, forwards typed NDJSON commands to `stdin`, relays `stdout` events to Tauri windows, and ensures clean shutdown on exit.
  - `src-tauri/src/commands/`: Thin Tauri IPC command handlers for OS window actions and engine bridge calls.
- `apps/engine/`: Python 3.12+ engine package and CLI (`toucantl-engine`).
  - `src/toucantl_engine/core/`: Pure domain types, state machine, `EngineService` orchestrator, coordinate geometry, reading-order sorting, interior-mode color sampling, OCR post-processing (noise filter, furigana cover-up masking, bubble merging), `FrameGate`/`LatestFrameSlot`, `BoundedTextCache`, `TranslationSession` (partial per-block caching, newest-line cancellation), context/glossary rules, and pure prompt assembly.
  - `src/toucantl_engine/capture/`: `CaptureSource` protocol and OS capture adapters.
  - `src/toucantl_engine/ocr/`: Split `TextDetector` and `TextRecognizer` protocols composed into `OcrPipeline`, plus ONNX model management.
  - `src/toucantl_engine/providers/`: Single unified `OpenAiCompatProvider` (persistent `httpx.AsyncClient(http2=True)` pool) serving all modes — built-in offline `Hy-MT3-1.8B` (via on-demand managed `llama-server`, CPU default or optional Vulkan GPU), external local servers (Ollama, LM Studio, `llama-server`), Cloud BYOK, and later the Phase 2 Gateway client — plus `llama_sidecar.py` to supervise the optional local server.
  - `src/toucantl_engine/storage/`: Shared SHA-256 verified streaming downloader (OCR + optional `Hy-MT3-1.8B` / `llama-server` pack), atomic `settings.json`, thin `sqlite3` glossary/profile repository, and OS `keyring` secret store.
  - `src/toucantl_engine/cli/`: Terminal subcommands (`ocr`, `bench`) and a thin NDJSON stdio router (`serve`) delegating strictly to `EngineService`.
- `services/gateway/` *(Phase 2)*: Cloud API Gateway service, auth, credit ledger, caching, and Dockerfiles.
- `infra/` *(Phase 2)*: Cloud-agnostic Terraform modules (`infra/oci/`, etc.) and `docker-compose.yml` deployment definitions.

---

## 3. Desktop-to-engine communication (Persistent Stdio CLI)

Rather than cold-booting Python on each translation (which would pay 1–3 seconds of model load latency per snip) or exposing a local HTTP port, Tauri spawns `toucantl-engine serve` once at startup and talks over standard pipes:

- **Framing:** Newline-delimited JSON (NDJSON) requests on `stdin`, responses and push events (`session_updated`, `overlay_blocks_ready`) on `stdout`, and structured diagnostics strictly on `stderr`.
- **Zero local ports:** No TCP sockets, no CORS rules, no bearer tokens, and no Windows Firewall prompts. Only the parent Tauri process owns the pipe.
- **Automatic cleanup:** When Tauri exits or crashes, Python receives `EOF` on `stdin` and terminates cleanly without leaving orphan processes.
- **Standalone CLI ergonomics:** The exact same entrypoint exposes direct developer subcommands (`toucantl-engine ocr <image>`, `toucantl-engine bench <dir>`) so OCR and translation pipelines can be tested and benchmarked directly from a terminal without launching Tauri.

---

## 4. Core translation pipeline

Inside `apps/engine/`, the pipeline runs as an **async, bounded, event-driven workflow** with strict backpressure:

```
Capture Stream (10 FPS PipeWire / WGC) OR On-Demand Hotkey Snip
  -> CaptureSource (zero-copy in-memory RGB8/BGRA8 frame)
  -> LatestFrameSlot (drop-never-queue overwrite mailbox)
  -> FrameGate (32x18 luma diff <0.2ms, scene-clear, 3-frame settle ~200ms)
  -> Warm OcrPipeline: TextDetector (boxes/bubbles) -> TextRecognizer (text + confidence)
     [OR Vision-LLM bypass when opt-in Vision mode is active]
  -> OCR Post-Processing (confidence/noise filter, furigana cover-up mask, bubble merge)
  -> Interior-Mode Color Sampler & Reading-Order Sorter
  -> TranslationSession (partial per-block 256-entry LRU cache -> uncached misses only;
     session_id, seq_id, 1 in-flight + 1 waiting, cancellation)
  -> Warm OpenAiCompatProvider (httpx HTTP/2 pool:
     Built-in Hy-MT3-1.8B llama-server | External Ollama/LM Studio | Cloud BYOK | Phase 2 Gateway)
  -> NDJSON stdout event -> Tauri Relay -> Collision-Clamped In-Place Overlay Renderer
```

### Pipeline invariants

- **Warm lifetime, zero per-frame cold starts:** Heavy resources initialize once on startup or provider switch and stay warm across frames: ONNX OCR models in RAM, the optional managed `llama-server` hosting `Hy-MT3-1.8B-Q4_K_M` (CPU default with zero VRAM or optional Vulkan GPU), and a single persistent `httpx.AsyncClient(http2=True)` socket pool (users running Ollama can set `OLLAMA_KEEP_ALIVE` on their server to avoid idle unloads on `/v1/chat/completions`).
- **Source-agnostic translation requests:** `TranslationSession` accepts normalized text-block requests (not raw screenshots, except when a Vision-capable adapter is explicitly chosen). This lets future document/PDF parsers feed the exact same session and glossary layer.
- **Partial per-block caching:** `TranslationSession` resolves cached OCR blocks in under 1 ms and dispatches only uncached blocks to the active provider before merging results in original reading order—cutting latency and token spend on menus and partially updated HUDs.
- **Non-blocking async execution:** CPU-bound OCR inference and image diffing run via `asyncio.to_thread()`, while HTTP translation runs asynchronously so cancellation and control commands stay responsive.
- **Newest-line priority in continuous mode:** At most one translation request is in flight and at most one newer stable request waits in the slot. Newer stable text replaces the waiting slot and cancels the in-flight task if supported.
- **Stale-response rejection:** Every request carries `(session_id, seq_id)`. Responses from an older session or older sequence number are dropped before reaching the UI.
- **Configuration invalidation:** Changing provider, model, language pair, capture region, or context state bumps the session generation and cancels pending work.
- **Bounded retries and simple whole-frame LLM responses:** Offline states, timeouts, and rate limits surface clear UI states instead of looping endlessly or draining quota. LLM adapters use whole-frame responses (no partial-token streaming flicker on overlays) in Phase 1.

---

## 5. Split OCR architecture (Detection + Recognition)

Because In-Place Bounding-Box Overlay is the primary display mode, OCR is modeled as two composable stages behind `OcrPipeline`:

1. **Text / Bubble Detection (`TextDetector`):** Finds normalized `(x, y, w, h)` regions and orientation. Baseline uses PaddleOCR/RapidOCR DBNet (`.onnx` via `onnxruntime`), with room to plug in manga-specific bubble detectors (such as `comic-text-detector`) without touching recognition or overlays.
2. **Text Recognition (`TextRecognizer`):** Reads text inside detected regions:
   - **Cross-platform ONNX (`onnxruntime`):** `rapidocr` using bundled **`PP-OCRv6` small** models (~31 MB offline for Japanese, Chinese, and English) and **`PP-OCRv5`** for Korean as the fast, free local baseline for games, retro/3DS UI, menus, and crisp text.
   - **Windows Native OCR (`Windows.Media.Ocr`):** Zero-download baseline on Windows 10/11.
   - **Opt-In Vision-LLM Mode:** Sends only the user-selected cropped image (or detected bubble crops) to a multimodal cloud API or local VLM (e.g., Ollama) for stylized manga fonts, furigana, and complex HUDs where lightweight local OCR falls short.

---

## 6. Translation providers, context, and local storage

- **Capability-based `TranslationProvider` protocol:** Advertises supported language pairs, context/glossary support, Vision input support, streaming, cancellation, and usage reporting mode (tokens, characters, credits, local estimate, or unavailable).
- **Supported categories (one unified Phase 1 HTTP protocol):**
  - **Built-in Offline (`Hy-MT3-1.8B-Q4_K_M`, Apache 2.0):** Optional one-click download of a standalone `llama-server` binary + quantized GGUF (102 languages incl. JA/KO/ZH; CPU default at ~1.9 GB system RAM / 0 VRAM, or optional Vulkan GPU across AMD/Intel/NVIDIA at ~1.5 GB RAM / ~72–139 ms per block after warmup). Uses Hy-MT3's official 1:1 single-line prompt template (zero JSON-array failures) over loopback `/v1/chat/completions`.
  - **External Local & Cloud BYOK (`OpenAiCompatProvider`):** Same persistent `httpx.AsyncClient(http2=True)` adapter covering Cloud BYOK LLMs (OpenAI, DeepSeek, OpenRouter, etc.) and external local servers (Ollama, LM Studio, `llama-server`).
  - **Later adapters on the same protocol:** Opt-in Vision LLMs, native Gemini / Cloud MT adapters, and the Phase 2 Managed Gateway.
- **Storage & credentials:** Durable profiles, user-confirmed glossaries, and optional local cache/history live in **`toucantl.db`** (stdlib `sqlite3` in WAL mode, foreign keys and busy timeout enabled, owned exclusively by the Python engine—never accessed directly by Rust). Simple user preferences live in **`settings.json`** using atomic temp-file + `os.replace()` writes. API keys and gateway tokens live exclusively in OS-backed keychains (Windows Credential Manager, Linux SecretService/KWallet) via Python's `keyring` behind a `SecretStore` protocol.
- **Two-part bounded context:** Session-scoped rolling dialogue window (fixed cap, clearable independently) paired with user-confirmed durable glossary entries (models never autonomously mutate durable facts).

---

## 7. Adopted design patterns

ToucanTL uses pragmatic, Pythonic patterns in `apps/engine/` alongside a focused Tauri shell in `apps/desktop/`:

1. **Hexagonal Architecture (`typing.Protocol`):** `core/` defines lightweight structural protocols (`CaptureSource`, `TextDetector`, `TextRecognizer`, `TranslationProvider`, `GlossaryRepository`, `SecretStore`, `Clock`) so OS, ONNX, HTTP, and SQLite adapters swap cleanly and test offline with trivial fakes.
2. **Explicit State Machines (Tagged Unions):** Model `SessionState` (`idle`, `waiting_permission`, `watching`, `snipping`, `translating`, `paused`, `error`) as immutable tagged state records so invalid state combinations cannot be constructed.
3. **Bounded Latest-Wins Async Pipeline:** Combine `LatestFrameSlot` + `FrameGate` (drop-never-queue, thumbnail diff, settle gate, scene-clear), `asyncio.Task.cancel()`, and `asyncio.to_thread()` for CPU work so slow OCR or network stalls never grow memory unboundedly.
4. **Composable Strategy + Capabilities:** Split `TextDetector` and `TextRecognizer` alongside capability-advertising `TranslationProvider` adapters so callers never branch on vendor names.
5. **Unidirectional Command / Event Flow over Stdio:** Tauri sends narrow NDJSON commands to Python's `stdin`; Python emits immutable state/overlay events on `stdout` that Tauri broadcasts to all UI windows.
6. **Lightweight Domain Types:** Use zero-cost `typing.NewType` for IDs (`SessionId`, `SeqId`) and validated value objects only where invariants matter (`NormalizedRect` in `[0.0, 1.0]`, `LanguageCode`, redacted `SecretString`, and `CreditMicros` integer accounting in Phase 2).
7. **Thin Repository (`sqlite3`):** Encapsulate local SQLite glossaries/profiles behind a small repository protocol without ORM overhead.
8. **Pure Prompt Assembly Functions:** Assemble system rules, durable glossaries, rolling history, and untrusted OCR text through pure functions rather than stateful prompt mutation.
9. **Supervised Persistent Sidecar:** Tauri owns the child process lifecycle, keeping models warm in memory with zero network ports and automatic exit on `stdin` EOF.
10. **Lean Packaging Discipline:** Keep `apps/engine/` on `onnxruntime` and lightweight imaging libraries (no bundled PyTorch/CUDA or LLM runtimes) so single-installer Windows/Linux distributions stay around ~100–150 MB instead of gigabytes.

---

## 8. Why Tauri v2 Shell + Python Engine CLI

- **Right tool for each job:** Tauri v2 gives crisp HTML/CSS In-Place overlays, clean multi-window control, native Win32/Wayland window flags, and standard OS installers without Qt styling friction.
- **First-class AI/OCR iteration:** Python owns the OCR, bubble detection, image processing, and LLM/VLM ecosystem—making it fast to benchmark, swap models, and maintain directly.
- **Reasonable footprint:** Avoiding PyTorch and embedded LLM runtimes keeps bundled installers compact (~100–150 MB, comparable to Discord or OBS) while remaining zero-terminal for everyday Windows users.
