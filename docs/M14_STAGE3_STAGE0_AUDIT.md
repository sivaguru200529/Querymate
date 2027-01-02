# QueryMate — M14 Stage 3 Stage 0: Security & Backend Contract Audit

**Date:** `2026-12-30`  
**Branch:** `feat/m14-nextjs-frontend` (baseline Stage 1 + Stage 2 uncommitted; zero production code modified in this audit)  
**Mode:** Audit & architecture design only — **Stage 3.1+ implementation has NOT started.**  
**Architecture Approved:** Option A — Next.js Backend-for-Frontend (BFF) with `QUERYMATE_DEMO_PASSCODE` gate.

---

## 1. Current Repository & Environment State

- **Active branch:** `feat/m14-nextjs-frontend` (Stage 1 foundation, Stage 2 design system, and Stage 2 headless Chrome verification complete; `553/553` Python tests passing, `10/10` Vitest tests passing, `10/10` static Next.js routes built, `0` bundle secret hits).
- **Frontend files audited:** `web/package.json`, `web/next.config.ts`, `web/src/lib/env.server.ts`, `web/src/lib/theme.ts`, `web/src/app/layout.tsx`, `web/src/app/page.tsx`, `web/src/components/layout/app-shell.tsx`, and all 7 routes (`/`, `/query`, `/history`, `/saved`, `/schema`, `/tables`, `/settings`).
- **Backend files audited:** `backend/main.py`, `backend/config.py`, `backend/api/dependencies.py`, `backend/api/errors.py`, `backend/api/security.py`, `backend/api/routes/{health,schema,query}.py`, and `backend/models/api.py`.
- **Deployment docs audited:** `docs/M13_STAGE4_SECURITY_THREAT_MODEL.md`, `docs/M13_STAGE5_ENVIRONMENT_VARIABLE_INVENTORY.md`, `docs/M13_STAGE5_RENDER_DEPLOYMENT_RUNBOOK.md`, and live `https://querymate-ta1h.onrender.com/openapi.json` (verified in M14 Stage 0).
- **Local Stage 3 env presence (booleans only, no values read):** `web/.env.local` absent; `QUERYMATE_API_BASE_URL=False`, `API_ACCESS_TOKEN=False`, `QUERYMATE_DEMO_PASSCODE=False`, `QUERYMATE_SESSION_SECRET=False`.

---

## 2. Answers to the 12 Audit Questions

| # | Question | Verified Answer |
| :--- | :--- | :--- |
| **1** | Does FastAPI validate `API_ACCESS_TOKEN`? | **Yes.** `AccessGateAndRateLimitMiddleware` (`backend/api/security.py`) enforces constant-time `hmac.compare_digest` when `API_ACCESS_TOKEN` is configured (`>=16` printable ASCII chars, no whitespace). Enabled on Render; disabled locally by default. |
| **2** | How is auth currently implemented? | Single **shared server-side demo Bearer token** (`Authorization: Bearer <token>`). Repeated or malformed `Authorization` headers fail closed with `401`. **No per-user login, JWT, or OAuth exists on FastAPI.** |
| **3** | Which backend routes are public? | `GET /health/live`, `GET /health`, `GET /openapi.json`, `GET /docs`, `GET /redoc`, and `OPTIONS /api/v1/*`. |
| **4** | Which backend routes require auth? | All `/api/v1/*` routes: `GET /api/v1/schema` and `POST /api/v1/query`. |
| **5** | Exact HTTP headers required? | `Authorization: Bearer <API_ACCESS_TOKEN>` (protected routes), `Content-Type: application/json` (`POST /api/v1/query`), optional `X-Request-ID` (`^[A-Za-z0-9._-]{1,128}$`). |
| **6** | Response formats returned? | `LiveHealthAPIResponse` (`200`), `HealthAPIResponse` (`200`/`503`), `SchemaAPIResponse` (`200`), `QueryAPIResponse` (`200`, positional `rows: unknown[][]`, `Decimal` values serialized as strings, `[REDACTED]` masking, failure-isolated `explanation.status`). |
| **7** | Error response schemas? | Standardized `ErrorAPIResponse` (`{ error: { code, message, request_id, issues[] } }`) with `16` `APIErrorCode` values; `401` includes `WWW-Authenticate: Bearer`; `429` includes `Retry-After`. **Exception:** `GET /health` `503` returns `HealthAPIResponse` (`status: "unavailable"`), *not* `ErrorAPIResponse`. |
| **8** | Health endpoint for connectivity? | `GET /health/live` (process liveness only, zero DB/LLM I/O) and `GET /health` (PostgreSQL connectivity + redacted LLM summary; distinguishes backend reachable vs DB connected/unavailable). |
| **9** | Which API routes should the BFF proxy? | **Explicit allowlist only:** `GET /api/backend/health` → `/health`, `GET /api/backend/schema` → `/api/v1/schema`, `POST /api/backend/query` → `/api/v1/query`. Local auth routes (`POST /api/auth/login`, `GET /api/auth/session`, `POST /api/auth/logout`) stay solely in Next.js. |
| **10** | What when Python backend is unavailable? | Connection/DNS errors → BFF `503` (`BACKEND_UNAVAILABLE`); `AbortController` timeout → BFF `504` (`UPSTREAM_TIMEOUT`); invalid/non-JSON upstream → BFF `502` (`INVALID_UPSTREAM_RESPONSE`). Remember Render Free-tier cold starts take ~`41.8 s` (measured in M13). |
| **11** | Are there existing rate limits? | **Yes (process-local on Render):** defaults `query=10/min`, `schema=30/min`, `auth_failures=10/min`, `max_clients=1000` (60s sliding window) returning `429 RATE_LIMITED` + `Retry-After`. |
| **12** | Required deployment env vars (Vercel)? | `QUERYMATE_API_BASE_URL`, `API_ACCESS_TOKEN`, `QUERYMATE_DEMO_PASSCODE`, and **new dedicated `QUERYMATE_SESSION_SECRET`** (plus optional `QUERYMATE_SESSION_SECRET_PREVIOUS` for zero-downtime key rotation). All strictly **server-only** (zero `NEXT_PUBLIC_*`). |

---

## 3. Verified Backend API Contract Summary

*(Source: `backend/main.py`, `backend/api/routes/*.py`, `backend/models/api.py`, live OpenAPI `3.1.0`)*

1. **`GET /health/live`** — Public, `200 { "status": "ok" }`.
2. **`GET /health`** — Public, `200` (`ok` / `degraded`) or `503` (`unavailable`), body = `HealthAPIResponse`:
   - `status`: `"ok" | "degraded" | "unavailable"`
   - `database`: `{ status: "ok" | "unavailable", database: string | null, error: string | null }`
   - `llm`: `{ model, api_key_configured, timeout_seconds, max_output_tokens, max_attempts, temperature }`
   - `timestamp`: ISO-8601 UTC string
3. **`GET /api/v1/schema`** — Protected (`Bearer`), query params `schema_name?` (`1..128`, trimmed, no control chars), `refresh?` (`boolean`, default `false`). Returns `SchemaAPIResponse` (sanitized structural metadata; omits defaults, comments, indexes). Errors: `401`, `422`, `429` (`Retry-After`), `503`.
4. **`POST /api/v1/query`** — Protected (`Bearer`), max body `65,536` bytes (`413 PAYLOAD_TOO_LARGE`). Request `QueryAPIRequest` (`extra="forbid"`):
   - `question` (required, `3..2000` chars, alnum, control-char check)
   - `business_context?` (`<=2000`), `schema_name?` (`<=128`), `force_schema_refresh` (bool, default `false`), `max_rows?` (`1..1000`), `timeout_ms?` (`100..30000`), `include_explanation` (bool, default `true`), `additional_masked_columns` (`<=50`, each `<=256`).
   - Returns `QueryAPIResponse` (`200`, `status`: `succeeded | empty | ambiguous | unsupported | insufficient_schema`). Errors: `400`, `401`, `413`, `422` (`INVALID_REQUEST` / `SQL_VALIDATION_FAILED` / `EXECUTION_REJECTED`), `429` (`RATE_LIMITED` / `EXECUTOR_BUSY` / `LLM_RATE_LIMITED`), `500`, `502`, `503`, `504`.
5. **Global backend middleware note:** `CORSMiddleware` exposes `X-Request-ID` only (not `Retry-After`). Because the BFF calls FastAPI server-side (same-origin from the browser's perspective), the BFF can read and forward `Retry-After` cleanly **with zero changes to `backend/main.py`**.
6. **OpenAPI discrepancy:** Auth, `413`, and `429` live in pure ASGI middleware and are omitted from `/openapi.json` (source code + M13 reports are the authoritative contract).

---

## 4. Security Gaps Identified

1. **Missing dedicated session-signing secret (`QUERYMATE_SESSION_SECRET`):** `web/src/lib/env.server.ts` and `web/.env.example` currently contain only `QUERYMATE_API_BASE_URL`, `API_ACCESS_TOKEN`, and `QUERYMATE_DEMO_PASSCODE`. Session cookies must **not** be signed directly with the passcode or backend API token.
2. **No authentication endpoints, cookie helpers, login UI, or auth guard** exist yet in `web/`.
3. **No `Cache-Control: no-store` headers** yet for `/api/*` dynamic routes.
4. **No BFF login brute-force protection** yet (required alongside Render's API rate limits).
5. **No CSRF verification helper** yet for state-changing BFF `POST` routes.
6. **No upstream timeout / cold-start policy** defined yet (`60 s` health, `90–120 s` query; Vercel `maxDuration` in M15).
7. **Shared outbound IP caveat:** Render's rate limiter sees the Vercel BFF's egress IP rather than each end user's IP (`API_TRUST_PROXY_HEADERS=false` on Render). Acceptable for a single-passcode portfolio demo, documented honestly.
8. **Doc drift:** `docs/API_CONTRACT.md` (M11) still lists Auth as `None` and omits M13's `401`/`413`/`429` responses (to sync in M14 Stage 8).
9. **Local dev passcode minimum:** `env.server.ts` currently enforces `>=8` chars for `QUERYMATE_DEMO_PASSCODE`; production deployments should use a high-entropy passcode (`>=16` random chars).

---

## 5. Recommended BFF Route Design (`web/src/app/api/**`)

All BFF responses set `Cache-Control: no-store, no-cache, must-revalidate, private`, `Pragma: no-cache`, and `X-Content-Type-Options: nosniff`. Unsupported HTTP methods return `405` cleanly. No wildcard or client-supplied target URLs are ever accepted.

### Local Authentication Routes (Next.js Only)

| Method | Route | Auth Required | CSRF Check | Purpose |
| :--- | :--- | :--- | :--- | :--- |
| `POST` | `/api/auth/login` | No | **Yes** | Validates body size (`<=4 KB`), `Content-Type: application/json`, passcode via constant-time compare (`crypto.timingSafeEqual` over SHA-256 digests so length isn't leaked), enforces login brute-force rate limit (`429` + `Retry-After`), rotates session with fresh random `jti`, sets `HttpOnly` cookie, returns `{ authenticated: true, expiresAt }`. Generic `401` on wrong passcode; generic `503` if server auth env is incomplete (never names which variable is missing!). |
| `GET` | `/api/auth/session` | No | No | Verifies session cookie signature, `exp`, and revocation set; returns `{ authenticated: true, expiresAt }` or `{ authenticated: false }` (`200`, zero secrets). |
| `POST` | `/api/auth/logout` | No (or valid cookie) | **Yes** | Records `jti` in process-local revocation set (best-effort single-instance) and clears cookie (`Max-Age=0`, matching cookie attributes). Returns `{ authenticated: false }`. |

### Allowlisted Backend BFF Proxy Routes

| Method | BFF Route | Upstream Target | Auth Token Forwarded? | Timeout | Notes |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `GET` | `/api/backend/health` | `GET ${base}/health` | No *(public upstream)* | `60 s` | **Requires valid session cookie** so anonymous callers cannot probe Render wake-up. Returns sanitized `{ backendReachable, overallStatus, databaseStatus, databaseName, llmConfigured, llmModel, error, checkedAt }` distinguishing backend reachable/unavailable from DB connected/unavailable. |
| `GET` | `/api/backend/schema` | `GET ${base}/api/v1/schema` | **Yes** (`API_ACCESS_TOKEN` if set) | `30 s` | Validates `schema_name` (`1..128`, trimmed, no control chars) and `refresh` (`true`/`false` only); drops unknown query params; strips browser `Authorization`/`Cookie` headers; forwards validated `X-Request-ID` and `Retry-After`. |
| `POST` | `/api/backend/query` | `POST ${base}/api/v1/query` | **Yes** (`API_ACCESS_TOKEN` if set) | `90 s` | Enforces CSRF check, `<=65,536` byte cap, strict allowlisted JSON fields matching `QueryAPIRequest` (rejects unknown fields like `sql` with `400`), strips browser `Authorization`/`Cookie`, never auto-retries, validates upstream response shape before returning safe subset, forwards `X-Request-ID` and `Retry-After`. |

### Safe Error Mapping (No Blind Upstream Body Forwarding)

| Status | Code | Trigger |
| :--- | :--- | :--- |
| `400` | `INVALID_REQUEST` / `INVALID_INPUT` | Malformed JSON, unknown fields, invalid query params |
| `401` | `UNAUTHORIZED` | Missing/expired/invalid session cookie, wrong passcode, or upstream `401` *(never leaks whether `API_ACCESS_TOKEN` is wrong or missing!)* |
| `403` | `FORBIDDEN` | Failed CSRF origin/header verification |
| `404` | `NOT_FOUND` | Unknown/disallowed resource |
| `413` | `PAYLOAD_TOO_LARGE` | Body exceeds `4 KB` (login) or `64 KB` (query) |
| `422` | `INVALID_REQUEST` / `SQL_VALIDATION_FAILED` / `EXECUTION_REJECTED` | Safe backend validation envelope (`issues` sanitized, zero raw SQL) |
| `429` | `RATE_LIMITED` / `EXECUTOR_BUSY` / `LLM_RATE_LIMITED` | Login throttle or upstream `429`, preserving numeric `Retry-After` header |
| `502` | `INVALID_UPSTREAM_RESPONSE` / `LLM_UPSTREAM_ERROR` | Non-JSON or schema-mismatched upstream response |
| `503` | `BACKEND_UNAVAILABLE` / `DATABASE_UNAVAILABLE` / `LLM_UNAVAILABLE` / `AUTH_UNAVAILABLE` | Backend unreachable, missing server env (generic message), or upstream `503` |
| `504` | `UPSTREAM_TIMEOUT` / `QUERY_TIMEOUT` / `LLM_TIMEOUT` | BFF `AbortController` timeout or upstream `504` |

---

## 6. Session Management Recommendation

**Selected: HMAC-SHA256 Signed Stateless Session Cookie (`crypto` built-in, zero new dependencies).**

- **Cookie name:** `__Host-querymate_session` in production HTTPS (`NODE_ENV === "production"` — enforces `Secure`, `Path=/`, no `Domain` attribute per RFC 6265bis!) and `querymate_session` in local HTTP dev.
- **Attributes:** `HttpOnly`, `SameSite=Lax`, `Path=/`, `Secure` in production (`NODE_ENV === "production"`), `Max-Age=28800` (`8 hours` fixed expiry — no silent infinite extension).
- **Payload (base64url JSON):** `{ v: 1, sub: "demo", iat, exp, jti }` (random 16-byte `jti` on every login → **prevents session fixation / guarantees rotation**).
- **Signature & key separation:**
  - Dedicated `QUERYMATE_SESSION_SECRET` (`>=32` printable ASCII chars), never reusing `QUERYMATE_DEMO_PASSCODE` or `API_ACCESS_TOKEN`.
  - Derive signing key via SHA-256 HMAC domain tag (e.g., `"querymate-session-v1"`).
  - Verify using `crypto.timingSafeEqual`.
  - Optional `QUERYMATE_SESSION_SECRET_PREVIOUS` accepted for verification only during key rotation.
- **Why NOT an in-memory session store?** Vercel serverless functions spin up ephemerally across isolated workers; an in-memory `Map` drops sessions randomly across cold starts and scales. A database/Redis store would add an unnecessary infrastructure dependency for a single-passcode demo.
- **Honest trade-off:** Logout clears the cookie immediately and records `jti` in a bounded process-local revocation set. In multi-instance serverless deployments (Vercel), a copy of a pre-logout cookie could remain valid on another cold worker until `exp` unless `QUERYMATE_SESSION_SECRET` is rotated.

---

## 7. CSRF Strategy

Applied to `POST /api/auth/login`, `POST /api/auth/logout`, and `POST /api/backend/query`:
1. **`SameSite=Lax`** cookie attribute blocks cross-site subresource/POST cookie sending on modern browsers.
2. **Strict `Origin` check:** Compare `Origin` header origin against the request's expected origin (derived from `X-Forwarded-Host` / `Host` + protocol on Vercel/local, normalized via `new URL()`). Reject missing/mismatched `Origin` with `403 FORBIDDEN` when `Sec-Fetch-Site` indicates cross-site (`cross-site`), and always reject mismatched `Origin`.
3. **JSON content-type enforcement:** Require `Content-Type: application/json` on `POST` routes accepting JSON (`login`, `query`), blocking simple HTML `<form>` submissions.
4. **Custom same-origin header (`X-QueryMate-Requested-With: 1`):** Sent automatically by the typed browser API client; triggers fail-closed CSRF check on cross-origin browser requests without needing a separate token endpoint.

---

## 8. Rate-Limiting Strategy

1. **Login brute-force protection (`/api/auth/login`):**
   - Bounded in-memory sliding-window limiter (`max 5` failed attempts per `15 min` per client key, `maxClients = 1000`, evicts expired entries first, returns `429 RATE_LIMITED` + `Retry-After`).
   - Client key derived from direct socket / `X-Forwarded-For` rightmost entry when on Vercel (note: clearly documented as **best-effort per-instance** in serverless; distributed enforcement requires Vercel Firewall / Upstash Redis if scaled beyond demo traffic).
2. **Backend API protection:** Existing Render sliding-window limits (`query=10/min`, `schema=30/min`, `auth_failures=10/min`) remain unchanged and enforced upstream; BFF forwards `429` + `Retry-After` faithfully.
3. **No automatic retries** in BFF or browser client for `POST /api/backend/query` or `POST /api/auth/login`.

---

## 9. Deployment Considerations (Vercel, Root Directory = `web`)

- **Independent deploy:** Vercel builds `web/` only; Render backend (`https://querymate-ta1h.onrender.com`) remains untouched with `API_CORS_ORIGINS` unset/empty.
- **Required Vercel Environment Variables (Server-only, encrypted, never `NEXT_PUBLIC_`):**
  - `QUERYMATE_API_BASE_URL` = `https://querymate-ta1h.onrender.com`
  - `API_ACCESS_TOKEN` = `<matching Render token>`
  - `QUERYMATE_DEMO_PASSCODE` = `<strong demo passcode, >=16 chars recommended>`
  - `QUERYMATE_SESSION_SECRET` = `<random 32+ char secret>`
  - `QUERYMATE_SESSION_SECRET_PREVIOUS` = *(optional, rotation only)*
- **HTTPS cookies:** Vercel serves Production & Preview deployments over HTTPS (`NODE_ENV=production`), so `__Host-querymate_session` receives `Secure; HttpOnly; SameSite=Lax; Path=/`.
- **Function duration (`maxDuration`):** Set `maxDuration = 60`–`120` on `health` and `query` route handlers (configured when deploying in M15) to accommodate Render Free-tier cold starts (`~41.8 s`).
- **Next.js 16 note:** Next.js 16 favors `src/proxy.ts` over legacy `middleware.ts`. Stage 3 will keep auth checks explicit inside every BFF Route Handler (fail-closed, defense-in-depth — never relying solely on edge redirects) plus an `AuthProvider` client gate (`GET /api/auth/session` once on mount, clean loading state avoiding hydration mismatch and dashboard flash).

---

## 10. Proposed Stage 3 Implementation Breakdown

| Sub-stage | Scope | Verification Gate |
| :--- | :--- | :--- |
| **Stage 3.1** | Extend `env.server.ts` (`QUERYMATE_SESSION_SECRET`, optional `_PREVIOUS`), update `web/.env.example`, create `session.server.ts`, `csrf.server.ts`, `rate-limit.server.ts`, `http.server.ts`, auth routes (`/api/auth/login`, `/session`, `/logout`), and dark/light Login view matching Stage 2 design system | Auth unit tests, cookie/CSRF/rate-limit tests, `lint`, `typecheck`, `build` |
| **Stage 3.2** | Create `backend-proxy.server.ts` (explicit allowlist, strict request validation, upstream timeouts, safe error mapping, secret stripping, `Cache-Control: no-store`) and `/api/backend/{health,schema,query}/route.ts` | BFF unit tests (mocked `fetch`: `200`, `401`, `413`, `422`, `429`+`Retry-After`, `502`, `503`, `504`, invalid JSON, unknown fields, secret leakage) |
| **Stage 3.3** | Integrate `AuthProvider`, login gate, logout button in Sidebar/Header/MobileNav, session-expiry handling, and real backend connectivity indicator (`Backend reachable` / `unavailable` vs `Database connected` / `unavailable`) while preserving Stage 2 shell & routes | Frontend auth/gate/logout/expiry tests, zero hydration mismatches |
| **Stage 3.4** | Typed browser BFF client (`web/src/lib/api-client.ts`) wired strictly to `/api/backend/*` (matching verified FastAPI DTOs), read-only connectivity verification (against mocked/local FastAPI — no unauthorized Render mutation) | Client tests + live connectivity check if local env configured |
| **Stage 3.5** | Complete Stage 3 security verification, `.next/static` secret scan, full `lint`/`typecheck`/`test`/`build`, `553` Python regression check, headless Chrome verification at `360/390/768/1024/1440px`, and `docs/M14_STAGE3_AUTHENTICATION_BFF.md` | All acceptance checks recorded with `PASS`/`FAIL`/`UNVERIFIED`; await approval before commit/push/tracker update |

---

## 11. Stage 0 Decisions Requested Before Stage 3.1

1. Approve adding **`QUERYMATE_SESSION_SECRET`** (and optional `QUERYMATE_SESSION_SECRET_PREVIOUS`) as server-only env vars for dedicated HMAC-SHA256 session cookie signing.
2. Approve the **signed stateless `__Host-querymate_session` cookie** (`8h` TTL, `HttpOnly`, `Secure` in prod, `SameSite=Lax`, fresh `jti` rotation, best-effort process-local logout revocation) and documented serverless trade-off.
3. Approve the **CSRF strategy** (`SameSite=Lax` + `Origin` check + `Content-Type: application/json` + `X-QueryMate-Requested-With: 1`).
4. Approve starting **Stage 3.1 — Authentication Implementation** (login/session/logout BFF routes + dark/light Login UI only).
