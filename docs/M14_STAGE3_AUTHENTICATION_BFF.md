# QueryMate — M14 Stage 3: Authentication & Next.js BFF

**Branch:** `feat/m14-nextjs-frontend` (uncommitted, unpushed)  
**Date:** `2026-12-30`  
**Current Sub-Stage:** **Stage 3.2 — Backend BFF Infrastructure (`COMPLETED`, pending review)**  
**Deferred Sub-Stages:** Stage 3.3 (frontend mandatory auth gate & logout flow integration), Stage 3.4 (frontend typed API client connectivity wiring), Stage 3.5 (full end-to-end integration & browser sweep).

---

## 1. Stage 3.1 Scope

Implemented exclusively:
- Dedicated server-only session signing secret configuration (`QUERYMATE_SESSION_SECRET`, optional `QUERYMATE_SESSION_SECRET_PREVIOUS`).
- HMAC-SHA256 stateless signed session cookie library (`web/src/lib/auth/session.server.ts`).
- Constant-time demo passcode verification (`web/src/lib/auth/passcode.server.ts`).
- Strict CSRF defense-in-depth helper (`web/src/lib/auth/csrf.server.ts`).
- Bounded login brute-force rate limiter (`web/src/lib/auth/rate-limit.server.ts`).
- Safe JSON / bounded-body HTTP helpers (`web/src/lib/auth/http.server.ts`).
- Next.js Node-runtime dynamic authentication endpoints:
  - `POST /api/auth/login`
  - `GET /api/auth/session`
  - `POST /api/auth/logout`
- Dark/light theme-compatible Login page (`/login`) and non-blocking session status control (`AuthStatusControl` in Header).

**Deliberately NOT implemented in Stage 3.1:** `/api/backend/*` proxy routes (verified returning `404`), schema retrieval, SQL execution, changes to FastAPI/Streamlit/database/CI, or `MILESTONE_TRACKER.md` updates.

---

## 2. Environment Variables (Server-Only)

Updated `web/src/lib/env.server.ts` and `web/.env.example` (placeholders only, zero `NEXT_PUBLIC_*` variables):

| Variable | Required for Auth | Validation & Notes |
| :--- | :--- | :--- |
| `QUERYMATE_DEMO_PASSCODE` | **Yes** | Printable ASCII, min `8` chars (`16+` recommended in production) |
| `QUERYMATE_SESSION_SECRET` | **Yes** | Printable ASCII, no whitespace, min `32` chars; **enforced distinct** from `QUERYMATE_DEMO_PASSCODE` and `API_ACCESS_TOKEN` |
| `QUERYMATE_SESSION_SECRET_PREVIOUS` | No | Optional previous signing key accepted for **verification only** during zero-downtime key rotation |
| `QUERYMATE_API_BASE_URL` | No (Stage 3.2+) | Valid HTTP(S) origin only; decoupled from `getAuthEnv()` |
| `API_ACCESS_TOKEN` | No (Stage 3.2+) | Printable ASCII, no whitespace, min `16` chars |

`getAuthEnv()` throws generic errors without echoing values or exposing secret names to public HTTP responses (`POST /api/auth/login` returns generic `503 AUTH_UNAVAILABLE`). `getSafeServerEnvSummary()` returns booleans only.

---

## 3. Session Architecture & Honest Limitations

- **Token format:** `<base64url(payload)>.<base64url(hmac-sha256)>`
- **Payload:** `{ v: 1, sub: "demo", iat, exp, jti }`
  - `exp - iat = 28800` seconds (**8-hour maximum lifetime**).
  - `jti`: fresh `crypto.randomBytes(16).toString("base64url")` minted on every successful login (**prevents session fixation**).
  - Signing key derived with SHA-256 domain separation (`"querymate-session-v1:" + secret`).
  - Verified in constant time via `crypto.timingSafeEqual` against `QUERYMATE_SESSION_SECRET` (and optional `_PREVIOUS`).
  - Rejects malformed tokens, oversized cookies (`>1024` chars), extra keys, invalid timestamps, expired tokens, and duplicate session cookies.
- **Cookie attributes:**
  - Name: **`__Host-querymate_session`** in production (`NODE_ENV === "production"`), `querymate_session` in local HTTP dev.
  - Flags: `HttpOnly`, `SameSite=Lax`, `Path=/`, `Max-Age=28800` (`Max-Age=0` on logout), `Secure` in production, **no `Domain` attribute** (RFC 6265bis requirement for `__Host-`).

> **Important Stateless Logout Limitation:** Logout clears the browser cookie (`Max-Age=0`) so the browser stops sending it. **No process-local revocation list or Redis store is used as a security guarantee.** Consequently, a previously copied stateless cookie remains cryptographically valid until its `exp` timestamp (up to 8 hours) unless `QUERYMATE_SESSION_SECRET` (and `_PREVIOUS`) are rotated. Immediate per-session server-side revocation would require an external store (e.g., Redis/KV) outside Stage 3.1 scope.

---

## 4. CSRF, Payload Limits & Rate Limiting

- **CSRF (`POST /api/auth/login`, `POST /api/auth/logout`):**
  1. `SameSite=Lax` cookie attribute.
  2. `Content-Type: application/json` media-type check.
  3. Exact custom header `X-QueryMate-Requested-With: 1`.
  4. `Sec-Fetch-Site: cross-site` rejected with `403`.
  5. Strict `Origin` header required and matched against request origin (missing, `"null"`, invalid, or mismatched → `403 FORBIDDEN`).
- **Passcode verification:** `crypto.timingSafeEqual` over SHA-256 digests (`<=256` char bound) so passcode length is not leaked by timing. Never logs or echoes submitted passcodes.
- **Body caps:** Login `4 KB` (`4096` bytes), Logout `1 KB` (`1024` bytes), enforced on both `Content-Length` and streamed chunks (`413 PAYLOAD_TOO_LARGE`). Login rejects unexpected extra JSON keys (`400 INVALID_REQUEST`).
- **Brute-force rate limiting:** Bounded process-local `LoginRateLimiter` (`5` failed attempts per `15 min` window, `maxClients = 1000`, hashed client keys) returns `429 RATE_LIMITED` + `Retry-After`. *Note: in multi-instance serverless deployments (e.g., Vercel), this limiter is best-effort per worker instance.*
- **Caching & headers:** Every auth API response sets `Cache-Control: no-store, no-cache, must-revalidate, private`, `Pragma: no-cache`, and `X-Content-Type-Options: nosniff`. Unexported HTTP methods return `405`.

---

## 5. Authentication Endpoints

| Method | Route | Request | Responses |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/auth/login` | `{ "passcode": "<string>" }` + CSRF headers | `200 { authenticated: true, expiresAt }` + `Set-Cookie`; `400`, `401` (generic `"Invalid passcode."`), `403`, `413`, `429` (`Retry-After`), `503` (generic `"Authentication is currently unavailable."`) |
| `GET` | `/api/auth/session` | Session cookie (optional) | `200 { authenticated: true, expiresAt }` or `200 { authenticated: false }` (fails closed if unconfigured) |
| `POST` | `/api/auth/logout` | `{}` + CSRF headers | `200 { authenticated: false }` + clearing `Set-Cookie` (`Max-Age=0`); `400`, `403`, `413` |

---

## 6. Frontend Auth UI

- **`/login` (`web/src/app/login/page.tsx` + `web/src/components/auth/login-form.tsx`):** Clean centered auth layout (no sidebar clutter, theme toggle retained), passcode input (`autoComplete="current-password"`), accessible Show/Hide toggle (`aria-pressed`), empty check, loading state (`aria-busy`), generic `role="alert"` error banner (with `Retry-After` seconds on `429`), redirects to `/` on success.
- **`AuthProvider` & `AuthStatusControl`:** Fetches `GET /api/auth/session` once on mount; Header displays `Sign in` link (unauthenticated) or `Signed in` badge + `Sign out` button (authenticated). Full route-level auth gating is deferred to Stage 3.3 as planned.

---

## 7. Verification Results (`2026-12-30`)

| Check | Status | Evidence |
| :--- | :--- | :--- |
| `npm run test` (`web/`) | **PASS** | `5` files, **`22` tests passed** (`12.31s`, exit `0`): `auth-server.test.ts` (`9`), `auth-ui.test.tsx` (`3`), `smoke.test.tsx` (`3`), `dashboard.test.tsx` (`2`), `layout-and-theme.test.tsx` (`5`) |
| `npm run lint` (`web/`) | **PASS** | Exit `0` (zero errors/warnings) |
| `npm run typecheck` (`web/`) | **PASS** | `next typegen && tsc --noEmit`, exit `0` |
| `npm run build` (`web/`) | **PASS** | Next.js `16.5.3` Turbopack (`11` static routes + `3` dynamic `ƒ /api/auth/*` routes), exit `0` |
| Client bundle secret scan (`web/.next/static`) | **PASS** | `15` files scanned, **`0` hits** for env names, `NEXT_PUBLIC_`, server helper symbols, API keys, DB URIs, Render URL, or Supabase refs |
| Live auth-route HTTP smoke test (`next start -H 127.0.0.1 -p 3106`) | **PASS** | `GET /login` `200`, `GET /api/auth/session` `200` (`no-store`), `GET /api/auth/login` `405`, bad-CSRF `POST /api/auth/login` `403`, `GET /api/backend/health` `404` (absent by design) |
| Python regression (`pip check`, `compileall`, `pytest -q`) | **PASS** | `pip check` clean, `compileall` exit `0`, **`553 passed, 23 warnings in 58.37s`** |
| `backend/`, `frontend/`, `database/`, `.github/`, `MILESTONE_TRACKER.md` | **PASS** | Zero modifications |
| Live headless browser visual check of `/login` | **UNVERIFIED** | Deferred to Stage 3.5 sweep (`360px`–`1440px`) |
| Live Vercel HTTPS `__Host-` cookie test | **UNVERIFIED** | Deferred to M15 deployment |

---

## 8. Known Limitations

1. Stateless cookie logout cannot revoke a copied token before `exp` without secret rotation or an external store.
2. Process-local `LoginRateLimiter` is best-effort per serverless worker instance (pair with Vercel Firewall / Redis for global limits).
3. Full mandatory dashboard login wall (`/` redirecting or showing `/login`) is deferred to Stage 3.3.
4. No `/api/backend/*` proxy routes exist yet (Stage 3.2).
5. `/login` visual check in headless Chrome and HTTPS `__Host-` cookie check on Vercel remain pending Stage 3.5 / M15.

---

## Stage 3.2 — Backend BFF Infrastructure (`COMPLETED`, pending review)

Implemented exclusively server-side BFF modules and the three allowlisted Route Handlers under `web/`. Zero modifications to `backend/`, `frontend/`, `database/`, `.github/`, `web/package.json`, or `docs/MILESTONE_TRACKER.md`.

### 9. Stage 3.2 File Structure

- `web/src/lib/backend/contracts.ts` — Exact DTOs matching FastAPI `backend/models/api.py`, `ALLOWED_BACKEND_ERROR_CODES` (`16` codes), and `BACKEND_MAX_QUERY_BODY_BYTES` (`65,536`).
- `web/src/lib/backend/validation.ts` — Strict runtime validators for schema query params, `QueryAPIRequest` body (rejects unknown fields like `sql`), and upstream response parsers/projectors (drops unknown properties, enforces `succeeded`/`empty` invariants, scrubs secrets/control chars).
- `web/src/lib/backend/errors.ts` — Consistent `{ success: true, data }` / `{ success: false, error: { code, message, requestId?, issues? } }` envelopes, `requireAuthenticatedSession()` reusing Stage 3.1 cookie verification, safe `X-Request-ID` & numeric `Retry-After` header propagation, and `mapUpstreamErrorResponse()` (never blindly forwards raw upstream bodies; upstream `401` maps generically to `502` without revealing token state).
- `web/src/lib/backend/client.server.ts` — Centralized `server-only` HTTP client reading `QUERYMATE_API_BASE_URL` and `API_ACCESS_TOKEN` exclusively via `getServerEnv()`.
- `web/src/app/api/backend/health/route.ts` — `GET /api/backend/health` → `GET /health`
- `web/src/app/api/backend/schema/route.ts` — `GET /api/backend/schema` → `GET /api/v1/schema`
- `web/src/app/api/backend/query/route.ts` — `POST /api/backend/query` → `POST /api/v1/query`
- `web/tests/backend-client.test.ts` (`4` tests) & `web/tests/backend-routes.test.ts` (`3` tests).

*(All three routes declare `runtime = "nodejs"` and `dynamic = "force-dynamic"`, and set `Cache-Control: no-store, no-cache, must-revalidate, private`, `Pragma: no-cache`, and `X-Content-Type-Options: nosniff`.)*

### 10. Upstream Mapping, Timeouts & Security Controls

| BFF Route | Upstream Path | Session Required | CSRF Required | Server Bearer Token | Timeout | Body / Param Limits |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `GET /api/backend/health` | `GET /health` | **Yes** (`401`) | No | No *(public upstream)* | `60 s` *(Render cold start)* | None |
| `GET /api/backend/schema` | `GET /api/v1/schema` | **Yes** (`401`) | No | **Yes** (if set) | `30 s` | `schema_name` (`1..128`), `refresh` (`true`/`false`) only |
| `POST /api/backend/query` | `POST /api/v1/query` | **Yes** (`401`) | **Yes** (`403`) | **Yes** (if set) | `90 s` | `<=65,536` bytes; exact `QueryAPIRequest` allowlist |

- **No generic proxy:** Fixed `UPSTREAM_PATHS` map; client-supplied URLs never accepted.
- **No header leakage:** Browser `Authorization` and `Cookie` headers are never forwarded to FastAPI.
- **No redirects / caching / retries:** `redirect: "error"` (3xx mapped to `502 INVALID_UPSTREAM_RESPONSE`), `cache: "no-store"`, zero automatic retries, zero body/SQL/token logging.
- **Upstream `X-Request-ID` & `Retry-After`:** Preserved only after strict format validation (`^[A-Za-z0-9._-]{1,128}$` and positive integer seconds `<=86400`).

### 11. Health Status Semantics (`GET /api/backend/health`)

| Scenario | BFF HTTP | `success` | `error.code` / `data.outcome` | `backendReachable` | `database.status` |
| :--- | :--- | :--- | :--- | :--- | :--- |
| Backend `200`, DB `ok`, LLM ready | `200` | `true` | `data.outcome = "healthy"` | `true` | `"ok"` |
| Backend `200`, DB `ok`, LLM incomplete | `200` | `true` | `data.outcome = "degraded"` | `true` | `"ok"` |
| Backend `503` valid `HealthAPIResponse`, DB `unavailable` | `503` | `false` | `DATABASE_UNAVAILABLE` / `data.outcome = "database_unavailable"` | `true` | `"unavailable"` |
| Network / DNS / unreachable | `503` | `false` | `BACKEND_UNAVAILABLE` | — | — |
| `AbortSignal.timeout` | `504` | `false` | `UPSTREAM_TIMEOUT` | — | — |
| Malformed JSON / inconsistent payload | `502` | `false` | `INVALID_UPSTREAM_RESPONSE` | — | — |

### 12. Stage 3.2 Verification Results (`2026-12-30`)

| Check | Status | Result |
| :--- | :--- | :--- |
| `npm run test` (`web/`) | **PASS** | `7` files, **`29/29` passed** (`7.88s`, exit `0`; `backend-client.test.ts` `4`, `backend-routes.test.ts` `3`) |
| `npm run lint` (`web/`) | **PASS** | Exit `0` (zero errors/warnings) |
| `npm run typecheck` (`web/`) | **PASS** | `next typegen && tsc --noEmit` exit `0` |
| `npm run build` (`web/`) | **PASS** | Next.js `16.5.3` Turbopack (`11` static routes + `6` dynamic `ƒ` routes), exit `0` |
| Client bundle & import isolation scan | **PASS** | `15` static files scanned (`0` secret hits); `0` client imports of `lib/backend/*` or `*.server` |
| Python regression (`pip check`, `compileall`, `pytest -q`) | **PASS** | `pip check` clean, `compileall` exit `0`, **`553 passed, 23 warnings in 49.02s`** |
| Live local integration (FastAPI `:8011` + Next.js `:3107` + local PG 17, ephemeral tokens) | **PASS** | Unauth `/api/backend/{health,schema,query}` → `401`; direct unauth FastAPI `/api/v1/schema` → `401`; `/api/auth/login` → `200` (`HttpOnly`); auth `health` → `200` (`healthy`, `backendReachable=true`, `dbStatus=ok`, `X-Request-ID`); auth `schema` → `200` (`4` tables); invalid query (`"ab"`, extra `sql`) → `400`; `0` secret leaks |
| Live Gemini NL-to-SQL `POST /api/backend/query` execution | **UNVERIFIED** | Intentionally not invoked against live Gemini to avoid unapproved API charges; mocked upstream paths pass |
| Live Render/Vercel end-to-end integration | **UNVERIFIED** | Deferred to M15 |

### 13. Stage 3.2 Known Limitations

- **Frontend dashboard not yet wired to `/api/backend/*`** (deferred to Stages 3.3–3.4).
- **Live Gemini query execution through BFF** not exercised against real Gemini API quota during offline/local verification.
- **Process-local rate limiting** (Stage 3.1 login limiter + Render upstream limiter) remains single-instance scoped.
- **`POST /api/backend/query` `maxDuration`** for Vercel serverless cold starts will be configured during M15 deployment preparation.
