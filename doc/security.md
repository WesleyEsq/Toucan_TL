# Security and privacy

This document covers the data flows, local security boundaries, and privacy defaults for the ToucanTL desktop application.

## Data flows

1. **OCR-only mode (`ocr_only`):** Captured frames and recognized text stay strictly in memory on the user's machine. No network requests are made for translation.
2. **Local translation (`builtin_hymt3`, `local_openai`):** Recognized text is sent over HTTP to a local endpoint (managed loopback `llama-server` on `127.0.0.1`, or a user-configured server such as Ollama/LM Studio).
3. **Cloud BYOK (`cloud_byok`):** Only recognized OCR text (not screenshots) is sent over TLS to the configured OpenAI-compatible API endpoint using the user's own API key.

Captured frames are held in memory for frame gating and OCR and are not written to disk during normal operation.

## Desktop safeguards

- **No local IPC ports:** The Tauri shell and Python engine communicate strictly over parent-owned `stdin`/`stdout` pipes (`toucantl-engine serve`). No TCP port is opened, so other local processes or browser tabs cannot call the engine.
- **Loopback isolation for local `llama-server`:** When running the managed `llama-server`, it binds to `127.0.0.1` on an ephemeral port with a generated per-session API key passed via the `LLAMA_API_KEY` environment variable (not on `argv`).
- **Optional runtime downloads (`builtin_hymt3`):** Downloading the offline `Hy-MT3-1.8B` pack fetches a pinned `ggml-org/llama.cpp` release archive and a pinned `Hy-MT3-1.8B-Q4_K_M.gguf` revision into the user's app-data directory (`$XDG_DATA_HOME/toucantl/models` on Linux, `%LOCALAPPDATA%\ToucanTL\models` on Windows). Both downloads are verified against pinned SHA-256 digests before moving into place, and archive extraction validates every entry against directory traversal.
- **Credential storage:** API keys are stored in the OS keyring via Python's `keyring` package (Linux SecretService/KWallet, Windows Credential Manager). Keys are never written to `settings.json` or frontend `localStorage`.
- **Logging:** Default logs do not record frames, OCR text, prompts, translations, or raw API keys.
- **Untrusted OCR input:** OCR text is treated as untrusted data inside translation prompts. Model responses cannot run commands or modify application settings.
- **No process injection:** ToucanTL uses OS capture APIs and standard overlay windows only. It never hooks game APIs or injects DLLs into other processes.
- **Bounded requests:** Drop-never-queue frame gating, single in-flight/waiting translation slots, and automatic pause on stream loss prevent runaway loops from burning API quota.

## Reporting issues

If you find a security issue, please report it privately through GitHub Security Advisories or contact the maintainer directly before opening a public issue.
