# Functional requirements: Translation and context

Status: active baseline. This document specifies translation session coordination, provider capability adapters, and bounded context/glossary management. Architectural context lives in [3-Architecture.md](../3-Architecture.md).

---

## 1. Translation session and queue ordering (`TRN`)

- **TRN-1 (Source-agnostic request model and sequence IDs):** A single `TranslationSession` service must coordinate all translation requests using a source-agnostic block/text request model so future PDF/document parsers or text hooks can feed the same pipeline. Every request receives the active `session_id` and a monotonically increasing `seq_id`.

- **TRN-2 (Newest-line priority and bounded queue):** In Continuous Region Watch mode, at most one translation request may be in flight and at most one newer stable line may wait in the pending slot. If an even newer stable line arrives before the waiting slot begins, the older waiting line must be dropped.

- **TRN-3 (Cancellation of obsolete work):** When a newer stable line supersedes an in-flight request, or when the user pauses capture, triggers a new Hotkey Snip, or changes session configuration, the session service must cancel the in-flight request if the active provider supports cancellation.

- **TRN-4 (Stale-response rejection):** Incoming responses must match the active `session_id` and have a `seq_id` strictly newer than the currently displayed result. Older or cross-session responses must be discarded and must never overwrite newer text on screen.

- **TRN-5 (Configuration invalidation):** Changing translation provider, model, source/target language, capture region, or context state must immediately increment the session generation and invalidate pending requests.

- **TRN-6 (Bounded retries and clear failure states):** Network timeouts, offline errors, HTTP 429 rate limits, insufficient gateway credits, and malformed responses must use strictly bounded retries, stop queueing retries while failing, and report a clear actionable error state to the UI.

---

## 2. Translation providers (`PRV`)

- **PRV-1 (Capability-based provider interface):** Every translation engine must implement `TranslationProvider` and explicitly advertise:
  - Supported source-to-target language pairs.
  - Context and glossary support.
  - Vision (direct cropped image) input support.
  - Streaming partial output and cancellation support.
  - Usage reporting mode (provider tokens, characters, gateway credits, local estimate, or unavailable).

- **PRV-2 (Supported provider categories):** Without coupling the core session to any vendor, the architecture must support:
  - **BYOK Cloud LLMs:** OpenAI-compatible APIs, Gemini, DeepSeek, etc.
  - **External Local LLM Servers:** Any user-run loopback OpenAI-compatible server (Ollama, LM Studio, `llama-server`) configured by base URL and model name, without bundling LLM runtimes inside ToucanTL.
  - **Traditional Machine Translation:** BYOK cloud MT APIs and optional lightweight local MT for fast, context-free translation.
  - **Opt-In Vision LLMs:** Multimodal cloud or local endpoints accepting cropped images for combined OCR and translation.
  - **ToucanTL Managed Cloud Gateway (Phase 2):** Authenticated HTTPS adapter connecting to the Phase 2 gateway (`5-Functional-Cloud-Gateway.md`).

- **PRV-3 (Provider isolation):** Switching providers must start a clean session state so pending requests, API keys, auth tokens, usage counters, and context prompts never leak across providers.

- **PRV-4 (Persistent HTTP connection reuse):** All remote and loopback HTTP provider adapters in Python must share pooled persistent HTTP connections (`httpx.AsyncClient`) to minimize TLS and handshake latency.

- **PRV-5 (Local ONNX model management):** Downloading and loading local ONNX OCR models must be owned by a dedicated model manager with SHA-256 verification, cancellation, progress reporting, and graceful out-of-memory or CPU-fallback handling.

---

## 3. Session context and glossaries (`CTX`)

- **CTX-1 (Optional and session-scoped by default):** Rolling conversation context must be optional and scoped strictly to the active session. Starting a new session must not silently carry over prior dialogue history.

- **CTX-2 (Two-part bounded structure):** For context-capable providers, context consists of two bounded components:
  - **Rolling dialogue window:** A fixed maximum number of recent source/translated line pairs from the active session.
  - **Durable user glossary / game profiles:** User-confirmed character names, pronouns, terms, and short setting notes saved locally per profile with explicit provenance.

- **CTX-3 (User control):** Users must be able to inspect, edit, or delete glossary entries, clear the rolling dialogue window independently of durable glossary entries (for example, after loading a save or switching scenes), clear all context, or disable context entirely, taking effect on the very next translation request.

- **CTX-4 (Protection against context poisoning):** OCR text and model outputs are untrusted data. Translation models must never autonomously create, edit, or delete durable glossary entries or application settings.

- **CTX-5 (Non-linear reading and repeated lines):** Viewing an in-game backlog, loading a save, or encountering a repeated line already at the tail of the rolling window must display the translation normally without inserting duplicate consecutive entries into the rolling window.

- **CTX-6 (Local translation cache signature):** If local session caching is enabled, cache keys must include normalized source text, source language, target language, provider ID, model ID, prompt version, and a fingerprint of active context/glossary state.
