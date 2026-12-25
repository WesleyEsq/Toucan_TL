# Functional requirements: Managed Cloud API Gateway (Phase 2)

Status: planned for Phase 2. This document specifies the functional requirements for the optional managed ToucanTL Cloud API Gateway designed in [5-Cloud-Gateway.md](../5-Cloud-Gateway.md). The desktop client must operate independently without this service.

---

## 1. Authentication and accounts (`GW-AUTH`)

- **GW-AUTH-1 (User authentication):** The gateway must authenticate desktop clients via user accounts (OAuth or verified email sign-up using PKCE / device-code browser login) and issue short-lived access tokens paired with revocable refresh tokens.

- **GW-AUTH-2 (Anti-abuse sign-up gating):** Account registration must include bot protection (such as Cloudflare Turnstile) and account status flags so abusive accounts can be throttled or suspended without affecting legitimate users.

- **GW-AUTH-3 (No client-embedded upstream secrets):** Upstream translation and LLM provider keys must exist solely in server-side runtime secrets and must never be returned to clients or leaked in error messages.

---

## 2. Translation routing and caching (`GW-TRN`)

- **GW-TRN-1 (Unified translation endpoint):** The gateway must expose a versioned HTTPS endpoint (`POST /v1/translate`) supporting structured text-block translation (and opt-in cropped image Vision translation on paid tiers), routing each request to the configured upstream provider or local MT worker based on the requested tier.

- **GW-TRN-2 (Capability and balance discovery):** The gateway must expose endpoints (`GET /v1/capabilities`, `GET /v1/account/balance`) so the desktop client dynamically learns available tiers, language pairs, rate limits, remaining free quota, and prepaid credit balance.

- **GW-TRN-3 (Privacy-safe shared translation cache):**
  - Stateless, context-free, glossary-free, non-vision text requests may be cached in Redis keyed by normalized source text, language pair, tier, and prompt version with a bounded TTL.
  - Requests carrying session context, custom glossaries, cropped images, or a user `no_cache` preference must bypass shared cache reads and writes.

- **GW-TRN-4 (Upstream resilience):** Upstream provider timeouts, 5xx errors, or rate limits must be mapped to clean client error codes without deducting credits for failed upstream calls.

---

## 3. Free tier, rate limits, and credits (`GW-BILL`)

- **GW-BILL-1 (Lightweight free tier):** Authenticated users must receive access to a lightweight free translation tier backed by the shared cache plus either self-hosted lightweight MT or strictly capped low-cost upstream models.

- **GW-BILL-2 (Multi-layer rate limiting and spend circuit breaker):**
  - Enforce per-user daily quotas and sliding-window burst limits alongside per-IP rate limits.
  - Enforce a configurable global daily upstream spend cap that automatically sheds or degrades free-tier upstream traffic if triggered.

- **GW-BILL-3 (Prepaid credit ledger):**
  - Credits must be recorded in an append-only PostgreSQL ledger supporting atomic balance checks and deductions so concurrent client requests cannot spend below zero.
  - Credit pack purchases (minimum pack size configured to keep payment processing fees sustainable, e.g., 5 USD+) must be processed via a Merchant of Record (such as Paddle or Lemon Squeezy) with cryptographically verified, idempotent webhook handling.

- **GW-BILL-4 (Transparent usage accounting):** Every gateway translation response must return exact usage metadata (cache-hit status, credits deducted, and remaining balance or free quota) for immediate display in the desktop UI.

---

## 4. Cloud-agnostic infrastructure and operations (`GW-INFRA`)

- **GW-INFRA-1 (Containerized runtime portability):** All gateway components (reverse proxy, API service, PostgreSQL, Redis, and optional MT worker) must be defined in cloud-agnostic `docker-compose.yml` files with multi-architecture (`linux/arm64` and `linux/amd64`) images and zero dependency on proprietary cloud APIs.

- **GW-INFRA-2 (Terraform infrastructure provisioning):** Host provisioning, virtual networking, firewall rules (HTTPS and restricted SSH only), and storage must be defined in provider-separated Terraform modules (starting with `infra/oci/` for Oracle Cloud Always Free ARM A1.Flex, alongside a portable VPS layout).

- **GW-INFRA-3 (Automated off-VM backups and portability):** PostgreSQL data must be backed up automatically on a daily schedule using encrypted dumps uploaded to S3-compatible object storage so the entire service can be restored on a new VM or different cloud provider with minimal downtime.
