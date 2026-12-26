# Managed Cloud API Gateway

Status: planned for Phase 2 (implemented after the Phase 1 Tauri desktop client is validated with BYOK and local engines). This document preserves the full design, economic model, and cloud-agnostic infrastructure plan for ToucanTL's managed translation service.

---

## 1. Purpose and motivation

Bring-Your-Own-Key (BYOK) works well for technical users, but everyday gamers and manga readers do not want to create developer accounts on Gemini, DeepSeek, or OpenAI, manage billing dashboards, or paste API keys into settings.

To make ToucanTL work out of the box for non-technical users, Phase 2 introduces a managed **ToucanTL API Gateway**:

- Desktop clients authenticate to the gateway and send translation requests over HTTPS.
- The gateway validates auth, checks quotas or credits, checks the translation cache, forwards requests to upstream translation/LLM providers using server-owned keys, and returns normalized responses plus usage metadata.
- Upstream provider keys never leave the server and never ship inside any client binary.

Because the desktop client treats the gateway as a standard `TranslationProvider` adapter, BYOK and local endpoints remain permanently available and independent.

---

## 2. Service architecture

The gateway is designed to stay lean, fast, and cheap to operate on a single small cloud VM (and horizontally scalable later if traffic grows):

- **Edge / Reverse Proxy:** Cloudflare (DNS, TLS termination, DDoS protection, IP rate limiting, Turnstile verification for sign-up) in front of Caddy or Nginx on the host VM.
- **Gateway API Service:** Lightweight async HTTP service (Rust with `axum`, or Go/TypeScript—Rust shares request/response types directly with the Tauri client) maintaining persistent HTTP/2 connection pools to upstream providers.
- **PostgreSQL:** Stores user accounts, auth sessions, credit ledger (append-only transactions), usage summaries, and abuse/ban flags.
- **Redis (or Valkey):** Handles sliding-window rate limits, short-lived session caches, and high-speed translation caching.
- **Optional Lightweight MT Worker (Container):** Self-hosted traditional machine translation (such as `CTranslate2` running commercially permissive `OPUS-MT`, `M2M100`, or `MADLAD-400` checkpoints) running on CPU to serve zero-marginal-cost free translations.

---

## 3. Free tier, low-margin credits, and abuse control

The goal of the managed service is accessibility and engineering experience rather than high profit margins. Even at near-cost pricing, sustainability depends on solving two realities: **abuse prevention** and **payment fee math**.

### Lightweight free tier

A public desktop app binary cannot hide a client secret; any unauthenticated free endpoint will be scraped by bots. The free tier therefore uses defense in depth:

- **Account required:** Sign up with OAuth or verified email plus bot verification (Cloudflare Turnstile) to prevent mass automated account farming.
- **Zero- or near-zero marginal cost backend:** Free requests route first to the server-side translation cache, then either to the self-hosted lightweight MT container on the gateway VM or to an ultra-low-cost upstream LLM with strict per-user daily caps and burst rate limits.
- **Hard global circuit breaker:** A server-wide daily upstream spend cap automatically degrades free traffic to cache/local MT if unexpected abuse occurs, protecting the operator from runaway provider bills.

### Low-margin prepaid credits

- **Prepaid credit packs (no surprise overages):** Users buy small non-expiring (or long-lived) credit packs (starting around 5 to 10 USD) to access higher-quality LLMs, context-aware translation, or opt-in Vision-LLM translation.
- **Avoid micro-transactions:** Payment processing fees (typically 3–5% plus 0.30–0.50 USD per charge) would consume a large fraction of a 1–2 USD purchase. Pricing packs at 5 USD or higher keeps margins slim without losing money on transaction fees.
- **Merchant of Record (MoR):** Use a Merchant of Record (such as Paddle or Lemon Squeezy) rather than raw Stripe so global VAT/sales tax collection, invoicing, and chargeback compliance are handled automatically for a solo developer.
- **Immutable credit ledger:** Credits are tracked as append-only debit/credit entries in PostgreSQL with idempotent webhook processing and atomic balance checks (`SELECT ... FOR UPDATE` or atomic deduction with reconciliation) so concurrent requests cannot spend below zero.

### Privacy-safe server-side translation cache

Popular JRPGs, indie games, and manga share thousands of identical source lines across users:

- **Eligible for caching:** Context-free, glossary-free, non-vision text translations keyed by `(normalized_source_text, src_lang, tgt_lang, provider_tier, prompt_version)`.
- **Never cached globally:** Requests containing user session context, custom glossaries, or cropped screenshots (Vision-LLM), and any request where the user opts out of shared caching.
- Cached hits return in under 20 ms at zero upstream cost and can be billed at zero or heavily discounted credits.

---

## 4. Cloud-agnostic infrastructure (Terraform + Docker Compose)

The gateway must not depend on proprietary cloud services (no vendor-locked serverless functions, proprietary queues, or cloud-specific databases). Everything runs inside standard containers orchestrated by Docker Compose, with infrastructure provisioned by Terraform.

### Repository structure for Phase 2

```
services/gateway/
  Dockerfile
  docker-compose.yml         # Cloud-agnostic runtime: proxy, gateway, postgres, redis, optional mt-worker
  docker-compose.prod.yml    # Production logging, restart policies, resource limits
  ...
infra/
  oci/                       # Initial target: Oracle Cloud Always Free (VCN, firewall, A1.Flex compute, backups)
  generic-vps/               # Portable fallback module (e.g., Hetzner, DigitalOcean, Linode)
```

### Initial hosting target: Oracle Cloud (OCI) Always Free

Oracle Cloud's Always Free tier offers Ampere ARM (`VM.Standard.A1.Flex`, up to 4 OCPUs and 24 GB RAM) plus generous outbound bandwidth, which is more than enough to host the gateway, PostgreSQL, Redis, and an optional lightweight CPU MT worker.

Practical OCI operational constraints to plan for from day one:

- **Capacity and idle reclamation:** Pure Free Tier OCI accounts frequently face "Out of host capacity" errors when provisioning A1.Flex instances and risk automatic reclamation of "idle" VMs. Upgrading the OCI account to **Pay-As-You-Go (PAYG)** while staying strictly within Always Free shape limits (and configuring strict OCI budget alerts) avoids both problems while keeping hosting costs at zero.
- **ARM64 multi-arch builds:** Build all gateway Docker images for `linux/arm64` (and `linux/amd64` for portability to x86 VPS providers).
- **Zero-lock-in backups and migration:** Run automated encrypted daily `pg_dump` backups to an S3-compatible object store (such as OCI Object Storage or Cloudflare R2). If OCI ever reclaims an instance or another provider becomes preferable, spinning up a fresh VM via Terraform, restoring the backup, running `docker compose up -d`, and updating DNS moves the entire service in minutes.

---

## 5. Client-to-gateway API contract (high-level)

- `POST /v1/auth/...`: OAuth / device-code or PKCE browser login flow returning short-lived access tokens and refresh tokens stored in the desktop OS keyring.
- `GET /v1/capabilities`: Returns available translation tiers/models, supported language pairs, rate limits, and current credit/quota status.
- `POST /v1/translate`: Accepts structured text blocks (or opt-in cropped image for Vision tier), source/target languages, optional bounded context/glossary, and selected model tier; returns translated blocks, cache-hit flag, and exact credit/token usage.
- `GET /v1/account/balance`: Returns current free-tier remaining quota and prepaid credit balance for display in the desktop UI.
