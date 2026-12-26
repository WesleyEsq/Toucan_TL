# Threat model

Status: active design baseline. This threat model covers both the Phase 1 Tauri desktop client and the Phase 2 managed Cloud API Gateway based on ToucanTL's actual data flows.

---

## 1. Assets to protect

- **User screen content:** Captured frames and OCR text, which may accidentally include private chats, passwords, emails, or account details if the user captures a full monitor.
- **Credentials:** User-supplied BYOK API keys, ToucanTL Gateway auth tokens, and server-side upstream provider keys.
- **User accounts and financial integrity (Phase 2):** Prepaid credit balances, webhook payment authenticity, and the operator's upstream cloud spend limits.
- **Local integrity:** Downloaded ONNX OCR models, user glossaries, and application configuration.

---

## 2. Data flows and trust boundaries

1. **Local-only flow (Default capture + local OCR + local engine):** Frames, OCR text, and context never leave the user's machine. Frames stay in memory and are not written to disk unless an explicit temporary debug mode is enabled.
2. **Cloud text flow (BYOK Cloud or ToucanTL Gateway text tier):** Only recognized OCR text and user-enabled context/glossary cross the network over TLS. Screenshots never leave the device.
3. **Opt-in Vision-LLM flow:** Only the user-selected cropped image region crosses the network over TLS to the explicitly chosen Vision provider (direct BYOK or Gateway Vision tier), after explicit user opt-in and clear UI indication.
4. **Gateway boundary (Phase 2):** Desktop clients are untrusted remote callers. All authentication, authorization, rate limiting, credit accounting, and upstream key injection happen strictly server-side.

---

## 3. Desktop client threats and mitigations

- **Sidecar IPC isolation:** Communication between the Tauri shell and the Python engine runs strictly over parent-owned `stdin`/`stdout` pipes (`toucantl-engine serve`), opening zero localhost TCP ports so browser tabs or unrelated local processes cannot invoke the engine.
- **API key and token exposure:** Store BYOK keys and gateway refresh tokens exclusively in OS-backed keyrings (Windows Credential Manager, Linux SecretService) via `SecretStore` (Python `keyring`). Never store secrets in frontend `localStorage`, plain JSON configs, logs, crash dumps, or test fixtures. If OS keyring access fails, warn the user explicitly instead of silently writing plaintext files.
- **Unexpected cloud or screenshot disclosure:** Display the active provider and data mode (Local / Cloud Text / Cloud Vision) clearly in the UI. Switching providers isolates sessions immediately so queued text or images never leak to a newly selected provider. Vision-LLM mode requires explicit opt-in.
- **Sensitive logging:** Default logs never record frames, OCR text, prompts, context, or translations. Diagnostic exports must be opt-in, temporary, clearly indicated, and redacted where possible.
- **Prompt injection and context poisoning:** OCR text and model responses are always untrusted input. Frame OCR text strictly as data to translate inside provider prompts. Models never execute commands, alter app settings, or autonomously mutate durable glossary facts.
- **Anti-cheat and process safety (Windows):** Never inject DLLs or read game process memory in the OCR client. Use official OS capture APIs (`Windows.Graphics.Capture`) and standard Win32 overlay windows.
- **Model supply chain:** Download ONNX OCR models only from pinned, versioned URLs with SHA-256 checksum verification into OS app-data directories. Never execute downloaded model files as code.
- **Resource and quota exhaustion:** Enforce bounded frame queues, newest-line translation slots, bounded retries, and automatic capture pause on stream errors so a stuck screen or failing provider cannot burn user API credits.

---

## 4. Cloud API Gateway threats and mitigations (Phase 2)

- **Upstream API key theft:** Upstream LLM/MT provider keys live only in server-side secret environment/files on the gateway host, never committed to git and never exposed in client builds or error responses.
- **Free-tier abuse and bot draining:** Assume any desktop binary can be reverse-engineered. Require authenticated accounts (with bot verification such as Turnstile on sign-up), enforce per-user daily caps and per-IP sliding-window rate limits at Cloudflare and Redis, back the free tier with cached or low-cost/self-hosted translation, and enforce a global daily upstream spend circuit breaker.
- **Credit ledger manipulation and race conditions:** Verify cryptographic webhook signatures from the Merchant of Record before crediting accounts, enforce webhook idempotency keys, and deduct credits atomically in PostgreSQL transactions so parallel requests cannot overdraw balances.
- **Cross-user data leakage via translation cache:** Never cache Vision images or requests containing user session context or custom glossaries in the shared Redis cache. Cache only stateless, context-free text lines (with user opt-out available) and apply bounded TTLs.
- **Data retention and privacy:** Do not persist raw user translation payloads or Vision images in PostgreSQL or server logs by default. Retain only aggregate usage metrics (timestamps, token/credit counts, provider tier, HTTP status) needed for billing and abuse auditing.
- **Host compromise and availability:** Harden the OCI/VPS host via Terraform firewall rules (expose only HTTPS 443 and restricted SSH), run containers as non-root with read-only filesystems where possible, pin image digests/tags, and encrypt automated off-VM PostgreSQL backups.

---

## 5. Pre-release security checks

- Inspect local config files, logs, and temp directories after running both local and cloud modes to confirm zero leaked keys or captured text.
- Verify provider switching and Vision-mode opt-in boundaries.
- Before launching Phase 2 Gateway: verify webhook signature rejection, concurrent credit-spend stress tests, rate-limit enforcement, cache isolation (context-bearing requests never hit or populate shared cache), and encrypted backup restoration.
