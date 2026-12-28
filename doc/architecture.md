# Architecture

ToucanTL splits responsibilities between two processes: a **Tauri v2 desktop shell** for UI, overlays, and OS integration, and a persistent **Python engine CLI** for capture, OCR, and translation.

## Repository layout

- `apps/desktop/` — Tauri v2 application.
  - `src/` — React + TypeScript UI for the control panel and transparent overlay window.
  - `src-tauri/src/platform/` — OS adapters (`linux.rs`, `windows.rs`, `unsupported.rs`) for overlay flags, capture exclusion, placement, and hotkeys.
  - `src-tauri/src/sidecar/` — Process supervisor that launches `toucantl-engine serve`, sends commands on `stdin`, relays events from `stdout`, and stops the child cleanly on exit.
  - `src-tauri/src/commands/` — Tauri IPC handlers for window actions and engine calls.
- `apps/engine/` — Python 3.12+ package and CLI (`toucantl-engine`).
  - `src/toucantl_engine/core/` — Pure domain types, session state machine, `EngineService`, geometry, reading-order sorting, color sampling, OCR post-processing, `FrameGate`, `LatestFrameSlot`, text cache, `TranslationSession`, and prompt assembly.
  - `src/toucantl_engine/capture/` — Screen capture adapters (currently `wayland_portal.py`).
  - `src/toucantl_engine/ocr/` — ONNX OCR backend (`rapidocr_backend.py`) and model management (`models.py`).
  - `src/toucantl_engine/providers/` — `OpenAiCompatProvider` (persistent HTTP/2 client via `httpx`) and `llama_sidecar.py` for managing a local loopback `llama-server`.
  - `src/toucantl_engine/storage/` — Artifact downloader, atomic `settings.json` persistence, and OS keyring wrapper (`secrets.py`).
  - `src/toucantl_engine/cli/` — Subcommands (`serve`, `status`, `ocr`, `bench`) and the NDJSON stdio dispatcher.

## Desktop-to-engine communication

Instead of running a local HTTP server or cold-starting Python on every capture, Tauri spawns `toucantl-engine serve` once and communicates over standard pipes:

- **Framing:** Newline-delimited JSON (NDJSON) requests on `stdin`, responses and push events (`engine_ready`, `session_updated`, `capture_source_ready`, `overlay_blocks_ready`, `translation_config_updated`, `hymt3_download_progress`) on `stdout`, and diagnostic logs on `stderr`. RPC errors are returned in response envelopes (`{"ok": false, "error": ...}`), which the Tauri supervisor surfaces to the UI as `engine_error`.
- **No network ports:** No localhost TCP sockets, CORS rules, or firewall prompts. Only the parent Tauri process holds the pipe.
- **Shutdown:** Closing `stdin` (including when the desktop app exits or crashes) triggers a clean engine shutdown.
- **Standalone CLI:** The same executable exposes `status`, `ocr`, and `bench` subcommands for testing and benchmarking without launching the UI.

## Translation pipeline

```text
Capture stream (PipeWire)
  -> LatestFrameSlot (overwrite mailbox, drops stale frames)
  -> FrameGate (128x72 grayscale grid, 16x9 local tiles, scene-clear, settle frames)
  -> OCR backend (rapidocr / ONNX Runtime, runs in a worker thread)
  -> Post-processing (noise filter, furigana masking, bubble merge)
  -> Color sampler and reading-order sort
  -> TranslationSession (per-block LRU cache, monotonic session/sequence IDs,
     1 in-flight + 1 waiting slot, cancellation of stale work)
  -> OpenAiCompatProvider (loopback llama-server, external local server, or BYOK API)
  -> NDJSON stdout event -> Tauri relay -> overlay renderer
```

### Key invariants

- **Warm lifetime:** ONNX OCR models, the optional local `llama-server`, and the `httpx` HTTP/2 connection pool stay alive across frames to avoid per-frame cold starts.
- **Partial per-block caching:** Cached blocks return immediately; only uncached blocks are sent to the translation provider and merged back in reading order.
- **Non-blocking loop:** CPU-bound OCR and image diffing run via `asyncio.to_thread()` so control commands and cancellation remain responsive.
- **Newest-line priority:** At most one translation request is in flight and one newer request waits in the slot. Newer stable text replaces the waiting request and cancels stale in-flight work.
- **Stale-response rejection:** Requests carry `(session_id, seq_id)`. Responses from older sessions or sequence numbers are dropped before reaching the UI.
- **Config invalidation:** Changing provider, model, language pair, or capture crop region bumps the session ID and cancels pending work (changing the crop region also resets the frame gate and clears stale overlay blocks while preserving the translation cache).

## Translation providers and local storage

- **Unified HTTP adapter (`OpenAiCompatProvider`):** Uses a persistent `httpx.AsyncClient` pool (HTTP/2 when `h2` is installed, falling back to HTTP/1.1 keep-alive otherwise) for all OpenAI-compatible endpoints:
  - Optional managed local `llama-server` hosting `Hy-MT3-1.8B-Q4_K_M.gguf` (CPU default, optional Vulkan GPU).
  - External local servers (Ollama, LM Studio, or user-managed `llama-server`).
  - Cloud BYOK APIs (OpenAI, DeepSeek, OpenRouter, etc.).
- **OCR-only mode:** Runs capture, detection, and OCR locally without calling a translation provider.
- **Preferences:** Stored atomically in `settings.json` (`~/.config/toucantl/settings.json` on Linux, `%APPDATA%\ToucanTL\settings.json` on Windows).
- **Credentials:** Stored in the OS keyring via `keyring` (Linux SecretService/KWallet, Windows Credential Manager).
