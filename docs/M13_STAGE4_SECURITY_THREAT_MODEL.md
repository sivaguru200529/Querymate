# QueryMate — M13 Stage 4 Security Threat Model

**Date:** 2026-12-28
**Milestone:** M13 (Render FastAPI Deployment Preparation) — Stage 4
**Target Architecture:** Next.js on Vercel (future M14–M15 BFF) → FastAPI Backend on Render (Native Python `3.13.5`) → Supabase PostgreSQL `17.12` (`querymate_app` via Session Pooler `:5432`, TLS) + Google Gemini API (server-side)
**Scope:** Threat model for the FastAPI backend prior to public demo deployment. No OAuth, per-user accounts, Redis, or Render deployment are introduced in Stage 4.

---

## Control Status Legend

- **[IMPLEMENTED-DEFAULT]** — Active automatically in every environment and verified by automated tests.
- **[CONFIGURABLE-OFF]** — Implemented and tested, disabled or permissive by default to preserve local development and existing Streamlit workflows; **must** be explicitly enabled for public Render deployments.
- **[VERIFY-ON-RENDER]** — Cannot be fully verified locally; requires post-deploy verification on Render's Linux/proxy runtime.
- **[DEFERRED]** — Planned outside M13 Stage 4 (e.g., M14–M15 BFF, shared store, CI vulnerability scan).

---

## 1. System Components and Trust Boundaries

```text
[Public Internet / Browser Client]
        |  (UNTRUSTED boundary: arbitrary headers, payloads, rate, CORS Origin)
        v
[Future: Next.js BFF on Vercel (M14–M15)]  <-- holds API_ACCESS_TOKEN server-side
        |  (HTTPS; Render edge proxy in front of FastAPI process)
        v
[Render Edge Proxy]  <-- adds/rewrites X-Forwarded-For (topology UNVERIFIED locally)
        |
        v
[FastAPI Application (backend.main:app)]
  1. RequestIDMiddleware            (outermost; validates/generates X-Request-ID)
  2. CORSMiddleware                 (optional explicit HTTP(S) allowlist; no wildcards)
  3. RequestBodySizeLimitMiddleware (Content-Length + streamed byte cap -> 400/413)
  4. AccessGateAndRateLimitMiddleware (optional Bearer gate + bounded sliding-window limiters)
  5. Route handlers & centralized exception handlers (sanitized ErrorAPIResponse)
        |                                  |
        | (TLS, querymate_app, SELECT-only)| (HTTPS, server-side GOOGLE_API_KEY)
        v                                  v
[Supabase PostgreSQL 17.12]        [Google Gemini API]
```

**Trust boundaries:**
1. **Internet → Render / BFF:** Completely untrusted input (headers, query parameters, JSON bodies, natural-language prompts, business context, `Origin`, `X-Forwarded-For`, `Authorization`).
2. **BFF / Authorized Client → FastAPI:** Authenticated only by the shared server-side `API_ACCESS_TOKEN` when configured (no individual user identity).
3. **FastAPI → Gemini API:** Prompt text contains untrusted user `question` and `business_context`, separated structurally from system instructions; model output is strictly **untrusted** until parsed and validated by M6 SQLGlot.
4. **FastAPI → Supabase PostgreSQL:** Read-only least-privilege role (`querymate_app`), RLS enabled, `default_transaction_read_only=on`, `SET TRANSACTION READ ONLY`, and `SET LOCAL` timeouts.

---

## 2. Protected API Endpoints

| Endpoint | Method | Auth Gate (`API_ACCESS_TOKEN`) | Rate Limit (`API_RATE_LIMIT_ENABLED`) | Notes |
|---|---|---|---|---|
| `/health/live` | `GET` | Exempt | Exempt | Process liveness only; zero DB or Gemini I/O |
| `/health` | `GET` | Exempt | Exempt | DB readiness probe + redacted LLM config (no host/port/user/version/key) |
| `/openapi.json`, `/docs`, `/redoc` | `GET` | Exempt | Exempt | API schema/docs (public unless disabled later) |
| `OPTIONS /api/v1/*` | `OPTIONS` | Exempt | Exempt | CORS preflight |
| `/api/v1/schema` | `GET` | **Protected** (`401`) | **Separate bucket** (`30/min` default) | Supports `?refresh=true` (DB introspection cost) |
| `/api/v1/query` | `POST` | **Protected** (`401`) | **Separate bucket** (`10/min` default) | Triggers 1–2 billable Gemini calls + SQL execution |

---

## 3. Assets Requiring Protection

1. **Billable Google Gemini API quota & `GOOGLE_API_KEY`.**
2. **Supabase PostgreSQL availability, connection pool slots (`60` max pooler ceiling), and CPU/IO.**
3. **Database contents & PII (`email`, `phone`, and opt-in masked columns).**
4. **Shared demo access token (`API_ACCESS_TOKEN`) and PostgreSQL URI (`DATABASE_URL`).**
5. **Application availability & memory footprint on a small single-instance Render service.**
6. **Structural metadata exposure (table/column names, check constraints via `/api/v1/schema`).**

---

## 4. Threat Actors and Realistic Attack Scenarios

- **Opportunistic internet scanners / bots:** Enumerate `/api/v1/*`, probe weak tokens, send malformed `Content-Length` / `Authorization` / `X-Forwarded-For` headers, spam `POST /api/v1/query`.
- **Curious or abusive demo users:** Repeatedly submit complex queries, set `max_rows=1000`, `timeout_ms=30000`, `force_schema_refresh=true`, or `?refresh=true` to amplify DB/LLM load.
- **Prompt-injection attackers:** Attempt to coerce Gemini into generating destructive SQL, calling dangerous functions, exfiltrating schema comments/defaults, or leaking PII/secrets via result explanations.
- **Malicious cross-origin websites:** Attempt browser-based CSRF/CORS abuse if a permissive wildcard origin were configured with credentials.
- **Credential-stuffing / brute-force clients:** Guess `API_ACCESS_TOKEN` or churn fake client keys to evade in-memory rate limits.

---

## 5. Abuse Scenarios Involving Gemini API Costs

- **Scenario:** Unauthenticated or automated loop calling `POST /api/v1/query` (each valid request invokes Gemini once for NL-to-SQL and a second time for result explanation when `include_explanation=true`).
- **Mitigations:**
  - `API_ACCESS_TOKEN` shared server-side gate blocks unauthenticated callers **[CONFIGURABLE-OFF]**.
  - Per-client sliding-window limit on `POST /api/v1/query` (`api_rate_limit_query_per_minute=10` default, `1..600` bounds) **[CONFIGURABLE-OFF]**.
  - `llm_max_output_tokens`, `llm_timeout_seconds`, and bounded SDK retries (`llm_max_attempts=3`) cap per-request cost **[IMPLEMENTED-DEFAULT]**.
  - `explain_max_rows=25`, `explain_max_cell_chars=200`, `explain_max_payload_chars=12_000` cap explanation prompt size **[IMPLEMENTED-DEFAULT]**.
  - `include_explanation` can be set `false` by clients/BFF **[IMPLEMENTED-DEFAULT]**.
- **Residual gap:** Any client holding a legitimate path through the BFF can still invoke queries up to the per-minute limit; **hard billing caps / budget alerts in Google AI Studio / GCP** remain essential **[DEFERRED / OPERATIONAL]**.

---

## 6. Database Load and Resource Exhaustion Scenarios

- **Scenario:** Repeated `GET /api/v1/schema?refresh=true`, `force_schema_refresh=true`, `max_rows=1000`, `timeout_ms=30000`, or concurrent heavy analytical queries exhausting the SQLAlchemy pool or Supabase Session Pooler connections.
- **Mitigations:**
  - `QueryExecutor` `BoundedSemaphore` (`query_max_concurrency=4` default; recommended `2`–`3` on Render) **[IMPLEMENTED-DEFAULT]**.
  - PostgreSQL read-only role (`querymate_app`), `default_transaction_read_only=on`, RLS policies, and `SET TRANSACTION READ ONLY` **[IMPLEMENTED-DEFAULT]**.
  - `SET LOCAL statement_timeout`, `lock_timeout`, `idle_in_transaction_session_timeout` + streaming bounded `fetchmany(max_rows + 1)` **[IMPLEMENTED-DEFAULT]**.
  - SQLGlot AST validation (read-only allowlist, dangerous-function denylist, CTE/subquery/join/node bounds, no `WITH RECURSIVE`) **[IMPLEMENTED-DEFAULT]**.
  - Separate `POST /api/v1/query` and `GET /api/v1/schema` rate limiters **[CONFIGURABLE-OFF]**.
  - Lower `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` / `DB_POOL_RECYCLE` / `DB_CONNECT_TIMEOUT` configured on Render **[VERIFY-ON-RENDER]**.
- **Residual gap:** Callers passing the access gate can still request `max_rows=1000`, `timeout_ms=30000`, and `?refresh=true` within their rate limit. Server-side public profile caps are **[DEFERRED]**.

---

## 7. Authentication and Token Leakage Risks

- **Risks:** Weak/guessable `API_ACCESS_TOKEN`, exposure in browser JS (`NEXT_PUBLIC_*`), leakage into logs or `401`/`429` error responses, timing side-channels, ambiguous repeated `Authorization` headers, or non-ASCII/control-character header issues.
- **Mitigations:**
  - `API_ACCESS_TOKEN` stored as `SecretStr` (redacted in `repr(settings)`) **[IMPLEMENTED-DEFAULT]**.
  - Minimum `16`-character printable-ASCII validation (rejects whitespace, control chars, non-ASCII) without echoing token material **[IMPLEMENTED-DEFAULT]**.
  - Constant-time `hmac.compare_digest` comparison **[IMPLEMENTED-DEFAULT]**.
  - Repeated `Authorization` headers fail closed as `401` (`multiple_authorization_headers`) **[IMPLEMENTED-DEFAULT]**.
  - `401`/`429` error envelopes use static safe messages, pass `secret_values=(presented,)` to the sanitizer, and never echo the presented token or header **[IMPLEMENTED-DEFAULT]**.
  - Structured security logs (`querymate.api.security`) emit only event name, `request_id`, method, path, status, safe reason code, and a truncated SHA-256 `client_ref` — never raw `Authorization` headers, tokens, or raw client IPs **[IMPLEMENTED-DEFAULT]**.
  - `API_ACCESS_TOKEN` must remain strictly server-side (never placed in `NEXT_PUBLIC_*` env vars or browser code) **[DEFERRED / M14–M15 BFF]**.
- **Residual gap:** Shared demo token has no per-user revocation, rotation grace period (single active token), or audit identity. Rotation causes brief `401`s until both Render and BFF are updated. Also `backend/database.py:extract_secret_values()` currently collects DB URL/password only (not `API_ACCESS_TOKEN` or `GOOGLE_API_KEY`; Gemini keys are scrubbed by regex in `sanitize_llm_error_message` and `security.py` explicitly passes presented tokens).

---

## 8. IP Spoofing and Proxy Trust Assumptions

- **Risks:** Attackers forge leftmost `X-Forwarded-For` values, repeat `X-Forwarded-For` headers, inject malformed/non-IP bucket keys, or use IPv6 spelling variants (`2001:0db8::1` vs `2001:db8::1`) to evade rate limits or churn `max_clients` buckets.
- **Mitigations:**
  - **`API_TRUST_PROXY_HEADERS` defaults to `false`** (direct `scope["client"][0]` used; `X-Forwarded-For` ignored) **[IMPLEMENTED-DEFAULT]**.
  - When enabled, `_extract_client_key()` gathers all repeated `X-Forwarded-For` headers, selects the rightmost non-empty entry, validates it via `ipaddress.ip_address()`, and canonicalizes IPv4/IPv6 notation; malformed rightmost values fall back to `scope["client"][0]` **[CONFIGURABLE-OFF]**.
  - `SlidingWindowRateLimiter._evict_if_full()` drops expired entries first, then evicts **non-limited** buckets before falling back to oldest-first eviction of actively limited buckets — preventing trivial key-churn resets while strictly capping memory at `api_rate_limit_max_clients` **[IMPLEMENTED-DEFAULT]**.
- **Shared-IP / NAT caveat:** Auth-failure throttling keys on `client_key` and intentionally returns `429` to that same IP during the cooldown window (including valid tokens from that IP) to stop brute-force probing. Behind a shared NAT or single BFF egress IP, abuse from one user can temporarily throttle other users sharing that IP.
- **Mandatory pre-enablement check:** Do **not** set `API_TRUST_PROXY_HEADERS=true` until Render's actual proxy topology and exact `X-Forwarded-For` hop count (single proxy vs CDN + proxy appending multiple IPs) are verified live **[VERIFY-ON-RENDER]**. Rightmost-IP extraction is valid **only** when the immediately trusted proxy appends the true client IP (or the single peer you want to rate-limit).

---

## 9. Request-Body Exhaustion Risks

- **Risks:** Oversized JSON payloads exhausting RAM or CPU during parsing, missing `Content-Length` chunked uploads bypassing naive header checks, conflicting/repeated `Content-Length` headers causing proxy/app desync, or malformed numeric literals (`-1`, `+10`, `1_000`, `"10, 10"`).
- **Mitigations:**
  - `RequestBodySizeLimitMiddleware` runs outside `AccessGateAndRateLimitMiddleware` and inside `CORSMiddleware` + `RequestIDMiddleware` **[IMPLEMENTED-DEFAULT]**.
  - Enforces default `65_536` byte cap (`api_max_request_body_bytes`, `1024..10_485_760`) **[IMPLEMENTED-DEFAULT]**.
  - Rejects repeated/conflicting `Content-Length` headers (`len > 1`) and non-ASCII/non-digit/signed/underscore values with `400 INVALID_REQUEST` **[IMPLEMENTED-DEFAULT]**.
  - Streams incoming chunks without extra buffering; raises `_PayloadTooLargeError` immediately when cumulative bytes exceed `max_body_bytes` (covering both missing `Content-Length` and lying `Content-Length` headers) and returns `413 PAYLOAD_TOO_LARGE` **[IMPLEMENTED-DEFAULT]**.
  - Preserves `X-Request-ID`, CORS headers, and safe structured logs on `400` and `413`.
  - Valid bodies at or below the limit pass through intact without corruption.
- **Residual gap:** Header count/size and Slowloris connection-holding attacks are mitigated primarily at the Render edge proxy/reverse server, not inside ASGI middleware **[VERIFY-ON-RENDER]**.

---

## 10. Current Mitigations Summary

| Layer | Control | Status |
|---|---|---|
| Request ID & CORS | `RequestIDMiddleware` validation, `CORSMiddleware` explicit `urlsplit`-validated HTTP(S) allowlist (rejects `*`, wildcard subdomains, credentials, paths, queries, fragments, bad ports) | **Implemented-default** (CORS allowlist itself is **configurable-off**, empty by default) |
| Body limits | `RequestBodySizeLimitMiddleware` (strict single `Content-Length` + streamed cap) | **Implemented-default** (`64 KB`) |
| Access gate | Constant-time `Authorization: Bearer <token>`, fail-closed repeated headers, printable-ASCII `>=16` chars | **Configurable-off** (`API_ACCESS_TOKEN` unset locally) |
| Rate limiting | Separate sliding-window limiters for `query`, `schema`, and `auth_failures`, bounded eviction preferring non-limited buckets | **Configurable-off** (`API_RATE_LIMIT_ENABLED=false` locally) |
| Proxy trust | `API_TRUST_PROXY_HEADERS=false`; canonical IPv4/IPv6 rightmost `XFF` validation when enabled | **Configurable-off** + **verify-on-render** |
| SQL & DB safety | SQLGlot allowlist/denylist, schema validation, read-only role + RLS + `SET TRANSACTION READ ONLY` + `SET LOCAL` timeouts | **Implemented-default** |
| PII & error safety | `[REDACTED]` masking (`email`, `phone`, opt-in cols), zero raw rejected SQL, credential scrubbing, secret-free `500` and security logs | **Implemented-default** |

---

## 11. Residual Risks

1. **Process-local enforcement:** `SlidingWindowRateLimiter` and `QueryExecutor`'s `BoundedSemaphore` are in-memory per process/instance. Multiple Uvicorn workers or Render instances will not share counts; limits multiply by worker/instance count.
2. **Unverified Render proxy chain:** `API_TRUST_PROXY_HEADERS` must stay `false` until Render's actual `X-Forwarded-For` format is confirmed live.
3. **Single shared demo token:** No individual user attribution, token rotation overlap, or per-user quotas.
4. **Public metadata endpoints:** `/health` (redacted DB name, model ID, LLM numeric config bounds) and `/docs`/`/redoc`/`/openapi.json` remain unauthenticated by design.
5. **Query parameter amplification by authorized callers:** `max_rows=1000`, `timeout_ms=30000`, and `refresh=true` remain callable by authenticated clients within rate limits.
6. **Dependency CVEs:** Automated vulnerability scanning (`pip-audit`) has not yet been executed against `requirements-backend.txt`.
7. **Linux/Render runtime differences:** Clean install and startup were verified on Windows 11; Linux wheels, POSIX `SIGTERM`, TLS edge behavior, and memory footprint await Stage 6–8 verification.

---

## 12. Deployment-Specific Security Requirements (Render Stage 6+)

1. Set `DATABASE_URL` to the least-privileged **`querymate_app`** Supabase Session Pooler URI (`:5432`, `?sslmode=require`) — **never** the `postgres` admin role.
2. Set `GOOGLE_API_KEY` and explicit `GEMINI_MODEL` privately in Render environment variables; configure **spend/quota alerts** in Google AI Studio / GCP.
3. Generate and set a high-entropy `API_ACCESS_TOKEN` (`>=32` random printable-ASCII bytes) in Render — **never** expose it in browser JS or `NEXT_PUBLIC_*`.
4. Set `API_RATE_LIMIT_ENABLED=true` with conservative demo limits (e.g., `API_RATE_LIMIT_QUERY_PER_MINUTE=10`, `API_RATE_LIMIT_SCHEMA_PER_MINUTE=30`, `API_RATE_LIMIT_AUTH_FAILURES_PER_MINUTE=10`).
5. Keep `API_TRUST_PROXY_HEADERS=false` initially; verify Render's `X-Forwarded-For` behavior live before deciding whether to enable it.
6. Keep `DB_ECHO=false`.
7. Set `API_CORS_ORIGINS` strictly to the exact deployed frontend origin(s) (or empty `()` when all browser traffic flows through a same-origin Next.js BFF). Never use wildcards.
8. Run a **single** Uvicorn worker/instance (matching process-local limiters and semaphore assumptions) with reduced pool settings (`DB_POOL_SIZE=2`, `DB_MAX_OVERFLOW=2`, `DB_POOL_RECYCLE=300`, `DB_CONNECT_TIMEOUT=10`, `QUERY_MAX_CONCURRENCY=2`).
9. Confirm `/health/live` is the Render health-check path and verify Render logs contain no secrets or raw tokens during smoke tests.

---

## 13. Deferred Improvements

- **M14–M15 (Next.js BFF on Vercel):** Server-side proxy holding `API_ACCESS_TOKEN` and Render URL, keeping `API_CORS_ORIGINS` empty in production.
- **Distributed rate limiting:** Redis or edge-gateway limiter (e.g., Cloudflare/Upstash/API Gateway) if scaling beyond one instance.
- **Dependency vulnerability scanning:** Add `pip-audit` (or GitHub Dependabot) against `requirements-backend.txt` and `requirements.txt`.
- **Optional docs toggle & public param caps:** Env-gated disabling of `/docs`/`/redoc`/`/openapi.json` and tighter public-demo caps on `max_rows`/`timeout_ms`/`refresh` if needed.
- **Full end-user auth (out of scope for demo):** OAuth / per-user quotas and audit logs if QueryMate evolves from a portfolio demo to a multi-tenant service.
