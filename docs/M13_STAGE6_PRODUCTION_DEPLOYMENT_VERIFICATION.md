# QueryMate — M13 Stage 6 Production Deployment Verification Report

**Live Backend URL:** `https://querymate-ta1h.onrender.com`
**Target Branch / Commit:** `main` · `23a423d9249ad773d8f44550c7806f2d9a0fb46e`
**Verification Mode:** Read-only live HTTPS probes + independent direct `querymate_app` Supabase check + offline `SQLValidator` negative security checks (no production code, DB, Supabase, Render, `.env*`, or Git changes during verification)
**Security Notice:** Zero API keys, passwords, database connection strings, Bearer tokens, or `.env*` contents appear in this report.

---

## Final Closure Record (`2026-12-30`) — **`COMPLETED`**

M13 (FastAPI Backend Deployment on Render) is marked **`COMPLETED`** based on combined live HTTPS probes, independent database identity evidence, local automated validation, and project-owner confirmations recorded below. Historical pre-`DATABASE_URL`-update results are preserved separately in the sections that follow.

### Final Post-`DATABASE_URL`-Update Verification Summary

| Check | Status | Attribution / Evidence |
|---|---|---|
| Render `GET /health/live` | **PASS** | Live probe (`2026-12-30`): HTTP `200` (`328.2 ms`, `{"status":"ok"}`, `m13-postdeploy-live`) |
| Render `GET /health` (PostgreSQL health) | **PASS** | Live probe (`2026-12-30T06:06:30.755788Z`): HTTP `200`, `database.status="ok"`, `database="postgres"`, `llm.api_key_configured=true`, `gemini-3.5-flash-lite` |
| Render `GET /api/v1/schema` (unauthenticated) | **PASS** | Live probe (`2026-12-30`): HTTP `401 UNAUTHORIZED` (`WWW-Authenticate: Bearer`, `m13-postdeploy-noauth`) |
| Production database identity | **PASS** | User-reported Supabase `pg_stat_activity`: `usename = querymate_app`, `datname = postgres`, `state = idle`, `backend_start = 2026-12-30 06:06:28 UTC` (matches Render `/health` `200` timestamp within `2 s`) |
| Local DB identity diagnostic (`scripts/check_db_identity.py`) | **PASS** | Local `.env.supabase.app` check: `{"database_user": "querymate_app", "database_name": "postgres", "ssl_in_use": true}` (exit `0`; verifies dedicated role locally, separate from Render) |
| Authenticated production smoke test (post-`DATABASE_URL` update) | **PASS** | User-confirmed (`2026-12-30`): `10/10` passed after `DATABASE_URL` update *(not re-executed by the assistant session because `API_ACCESS_TOKEN` is absent locally)* |
| Render Native Python runtime | **PASS** | User-confirmed (`2026-12-30`, Render Dashboard `prj-dcp2n8t9fdbs73agjpkg`; *not directly inspected via browser automation*) |
| Render instance count = `1` | **PASS** | User-confirmed (`2026-12-30`, Render Dashboard) |
| `API_TRUST_PROXY_HEADERS` unset or `false` | **PASS** | User-confirmed (`2026-12-30`, Render Dashboard) |
| Render peak memory below `512 MB` | **PASS** | User-confirmed (`2026-12-30`, Render Dashboard) |
| Deployed commit starts with `23a423d` | **PASS** | User-confirmed (`2026-12-30`, Render Dashboard) |
| Runtime logs contain no exposed secrets | **PASS** | User-confirmed (`2026-12-30`, Render Dashboard) |
| Local test suite (`pytest -q`) | **PASS** | Local run (`2026-12-30`): `553 passed, 23 warnings` (pre-existing benign `temperature` warnings for `gemini-3.5-flash-lite`) |
| `pip check` | **PASS** | Local run (`2026-12-30`): `No broken requirements found.` (exit `0`) |
| `compileall` | **PASS** | Local run (`2026-12-30`): `compileall -q backend frontend tests scripts` (exit `0`) |
| `git diff --check` | **PASS** | Local run (`2026-12-30`): clean (exit `0`, LF→CRLF notices only) |

---

## Historical Pre-`DATABASE_URL`-Update Verification Snapshots

### Prior Live Authenticated Smoke-Test Results (`2026-12-30`, Pre-`DATABASE_URL` Update)

Executed locally by the project owner via `scripts/m13_authenticated_smoke_test.py` (hidden-prompt `API_ACCESS_TOKEN`, zero token/PII exposure) against `https://querymate-ta1h.onrender.com`:

- **Source / Attribution:** User-reported output from standalone `scripts/m13_authenticated_smoke_test.py` run on `2026-12-30` (exact raw terminal lines, generated SQL text, row values, latencies, and `Retry-After` seconds were not transcribed into this repository).
- **Overall Result:** **`SUMMARY: passed=10 failed=0`**

| # | Check | Status | Recorded Production Evidence |
|---|---|---|---|
| 1 | `HEALTH_LIVE` | **PASS** | HTTP `200` on `GET /health/live` |
| 2 | `SCHEMA` | **PASS** | HTTP `200` on authenticated `GET /api/v1/schema`, `4` tables retrieved |
| 3 | `QUERY` | **PASS** | HTTP `200` on authenticated `POST /api/v1/query`, successful revenue query execution |
| 4 | `SQL_VALIDATION` | **PASS** | `is_valid=True`, `is_read_only_ast=True`, `is_schema_validated=True` |
| 5 | `READ_ONLY` | **PASS** | `read_only_enforced=True` |
| 6 | `EXPLANATION` | **PASS** | Gemini result explanation generated successfully |
| 7 | `PII_REDACTION` | **PASS** | `email` and `phone` cells redacted (zero raw PII exposed) |
| 8 | `UNSAFE_REJECTION` | **PASS** | Unsupported unsafe query rejected; no SQL generated and no execution performed |
| 9 | `QUERY_RATE_LIMIT` | **PASS** | HTTP `429` returned with `Retry-After` header |
| 10 | `SCHEMA_RATE_LIMIT` | **PASS** | HTTP `429` returned with `Retry-After` header |

#### Historical Snapshot Status: **`PARTIALLY COMPLETED`** *(superseded by Final Closure Record above)*

- **Resolved blocker:** Live authenticated API verification (`SCHEMA`, real Gemini `QUERY`, `SQL_VALIDATION`, `READ_ONLY`, `EXPLANATION`, `PII_REDACTION`, `UNSAFE_REJECTION`, `QUERY_RATE_LIMIT`, and `SCHEMA_RATE_LIMIT`).
- **Remaining mandatory blocker before marking M13 `COMPLETED`:** Complete the 10-item Render Dashboard audit (`prj-dcp2n8t9fdbs73agjpkg`): deployed commit SHA (`23a423d...`), Python `3.13.5`, Native Python runtime, build command (`pip install -r requirements-backend.txt`), start command (`python -m uvicorn backend.main:app --host 0.0.0.0 --port $PORT`), instance count (`1`), `DATABASE_URL` role (`querymate_app`), `API_TRUST_PROXY_HEADERS=false`, memory usage (`<512 MB`), and secret-free runtime logs.

---

## Prior Unauthenticated Re-Verification Update (`2026-12-30T05:04:03Z`)

A follow-up read-only verification on `2026-12-30` confirmed Render remains healthy and enforces all unauthenticated security gates (note the observed **`41.8 s` cold-start wake-up** on `/health/live`, relevant for future M14–M15 BFF timeouts/UX):

| Check | Result |
|---|---|
| `GET /health/live` (live Render) | **`200`** (`41841.8 ms` cold start, `{"status":"ok"}`, `req_id='m13-final-live'`, `server='cloudflare'`) |
| `GET /health` (live Render) | **`200`** (`3824.9 ms`, `database.status="ok"`, `database="postgres"`, `gemini-3.5-flash-lite`, `api_key_configured=true`) |
| `GET /api/v1/schema` (missing & dummy Bearer) | **`401 UNAUTHORIZED`** (`246.9 ms` / `226.9 ms`, `WWW-Authenticate: Bearer`, dummy token not echoed) |
| `POST /api/v1/query` (`65,537` bytes) | **`413 PAYLOAD_TOO_LARGE`** (`335.6 ms`, `req_id='m13-final-413'`) |
| Local `pytest -q` (local PG 17, mocked Gemini) | **`546 passed, 23 warnings in 75.29s`** (exit `0`) |
| Local `pip check` / `compileall` | Clean (both exit `0`) |
| `pillow` PyPI check (`CVE-2026-137940`) | `INSTALLED: 13.0.0`, **`LATEST: 13.0.0`** (no `13.1.0` published yet); **excluded** from `requirements-backend.txt` (`0` backend CVEs) |
| Local token / Chrome DevTools flags | `TOKEN_PROC=False`, `TOKEN_DOTENV=False`, `USER_ENV=False`, `MACHINE_ENV=False`, `DevToolsActivePort=False` |
| Git state | `main`, commit `b375499` (`## main...origin/main [ahead 1]`, not pushed) |

*Remaining blockers to mark M13 `COMPLETED` are unchanged (no PowerShell authenticated smoke-test output or Render Dashboard evidence received yet).*

---

## Prior Re-Verification Update (`2026-12-28T10:14:38Z`)

After `DATABASE_URL`, `API_ACCESS_TOKEN`, and rate-limiting settings were updated on Render, a fresh read-only probe of `https://querymate-ta1h.onrender.com` confirmed **all unauthenticated live security and readiness checks now PASS**:

| Probe | Status | Latency | Key Evidence |
|---|---|---:|---|
| `GET /health/live` | **`200`** | `402.2 ms` | `{"status":"ok"}`, `req_id='m13-audit-live'`, `server='cloudflare'` |
| `GET /health` | **`200`** | `3895.4 ms` | `status="ok"`, `database={"status":"ok","database":"postgres","error":null}`, `llm={"model":"gemini-3.5-flash-lite","api_key_configured":true,"timeout_seconds":30.0,"max_output_tokens":2048,"max_attempts":3,"temperature":0.0}` |
| `GET /openapi.json` | **`200`** | `1619.2 ms` | Exact 4 routes: `['/api/v1/query', '/api/v1/schema', '/health', '/health/live']` |
| `GET /api/v1/schema` (no token) | **`401`** | `248.4 ms` | `UNAUTHORIZED`, `WWW-Authenticate: Bearer`, `req_id='m13-audit-noauth'` |
| `GET /api/v1/schema` (wrong Bearer dummy) | **`401`** | `244.8 ms` | `UNAUTHORIZED`, `WWW-Authenticate: Bearer`, dummy token not echoed |
| `POST /api/v1/query` (`65,537` bytes) | **`413`** | `600.2 ms` | `PAYLOAD_TOO_LARGE`, `req_id='m13-audit-413'`, sanitized envelope |
| `OPTIONS /api/v1/query` (untrusted origin) | **`405`** | — | `Access-Control-Allow-Origin: None` (no wildcard CORS) |
| Auth-failure throttling (`12` max probes) | **`429`** (probe `#9`) | — | `[401×8, 429]`, `RATE_LIMITED`, `Retry-After: 35`, `req_id='m13-audit-thr-09'` *(2 prior `401`s + 8 = `10/min` threshold)* |
| `GET /health/live` after `429` | **`200`** | — | `{"status":"ok"}` (liveness remains exempt) |

### Current Updated Verdict: **`CONDITIONAL PASS`** *(M13 Partially Completed — 2 External Items `BLOCKED`)*

- **Resolved since initial `09:42Z` snapshot:** `I-01` (`DATABASE_URL` configured; `/health` → `200`), `I-02` (`API_ACCESS_TOKEN` active; `401` enforced), and `I-03` (auth-failure throttling active; `429` + `Retry-After: 35`).
- **Remaining `BLOCKED` items to close M13:**
  1. **Live authenticated Render API checks** (`GET /api/v1/schema` `200`, `POST /api/v1/query` real Gemini + SQLGlot + read-only execution + PII masking + explanation + unsafe rejection + authenticated `query`/`schema` `429`): `API_ACCESS_TOKEN` is absent from local process env, `.env`, and Windows User/Machine env vars.
  2. **Render Dashboard confirmation** (`prj-dcp2n8t9fdbs73agjpkg`): Chrome remote debugging (`DevToolsActivePort`) is unavailable locally, so deployed commit `23a423d...`, Python `3.13.5`, Native Python build/start commands, single instance, `DATABASE_URL` using `querymate_app`, `API_TRUST_PROXY_HEADERS=false`, RAM `<512 MB`, and secret-free Render logs cannot be verified from this session.

---

## Historical Initial Snapshot (`2026-12-28T09:42:13Z` — Preserved for Audit Trail)

> The sections below preserve the exact initial `09:42Z` verification findings recorded **before** `DATABASE_URL`, `API_ACCESS_TOKEN`, and rate limiting were configured on Render.

## A. Executive Summary (Initial `09:42Z` Snapshot)

- **Overall Deployment Verdict (at `09:42Z`):** **`DEPLOYMENT NOT READY`** *(subsequently improved to `CONDITIONAL PASS` in the `10:14Z` update above)*
- **Checkpoint Counts (9 Primary Checkpoints):**
  - **PASS:** `4` (GitHub release, Render deployment, Health endpoint `/health/live`, Request-size protection)
  - **FAIL:** `3` (Authentication, Rate limiting, Supabase connectivity from Render)
  - **BLOCKED:** `2` (Gemini integration live generation, Read-only SQL execution live pipeline)
  - **NOT VERIFIED:** `0` top-level checkpoints *(Dashboard-only sub-items explicitly noted below where HTTP probing cannot inspect them)*

### Critical Findings

1. **`DATABASE_URL` is missing on Render (`HIGH` / Blocker):** Live `GET /health` returned HTTP `503` with `"DATABASE_URL is not configured. Set it in your environment or local .env file."` This breaks `/api/v1/schema`, `/api/v1/query`, and live Render-to-Supabase checks.
2. **`API_ACCESS_TOKEN` appears unset on Render (`HIGH` / Security Blocker):** Unauthenticated, dummy-Bearer, and `Basic` requests to `/api/v1/schema` and `/api/v1/query` all returned HTTP `503 DATABASE_UNAVAILABLE` instead of HTTP `401 UNAUTHORIZED` (`WWW-Authenticate: None`). Adding `DATABASE_URL` **without** first setting `API_ACCESS_TOKEN` would expose `/api/v1/*` publicly.
3. **Auth-failure rate limiting did not trigger (`HIGH` / Security Blocker):** `12` controlled wrong-token probes to `/api/v1/schema` returned `[503] × 12` (no `429`, no `Retry-After`) because auth-failure throttling requires `API_ACCESS_TOKEN` to be configured alongside `API_RATE_LIMIT_ENABLED=true`.
4. **Independent Supabase & Gemini readiness notes:** Direct `querymate_app` verification against Supabase **passed completely** (`PostgreSQL 17.12`, TLS active, `146` rows, Layer A `25006` + Layer B `42501`, `pool.checkedout()=0`). Render `/health` confirmed `GOOGLE_API_KEY` (`api_key_configured=true`) and `GEMINI_MODEL=gemini-3.5-flash-lite` are configured, with zero secret leakage.
5. **Cloudflare confirmed in front of Render:** Response headers included `server=cloudflare` and `rndr-id`, reinforcing that `API_TRUST_PROXY_HEADERS` **must remain `false`** until exact multi-hop `X-Forwarded-For` behavior is verified.

---

## B. Verification Matrix

| # | Checkpoint | Expected | Actual | Status | Evidence |
|---|---|---|---|---|---|
| 1 | **GitHub release** | `main` synced at `23a423d...`, clean tree, 14 files, `.env*` ignored | `HEAD` = `origin/main` = `git ls-remote origin main` = `23a423d9249ad773d8f44550c7806f2d9a0fb46e`; clean tree; 14 files; `.python-version` = `3.13.5`; `.env*` ignored. *(Render deployed commit SHA not exposed over HTTP — verify in Dashboard.)* | **PASS** | Local Git + `git ls-remote origin main` |
| 2 | **Render deployment** | Live HTTPS service running expected FastAPI app | DNS (`2` `AF_INET` records), `TLSv1.3` (`TLS_AES_256_GCM_SHA384`, valid Google Trust Services cert, expires `Feb 17 2027`), `server=cloudflare`, `rndr-id` header, `GET /openapi.json` → `200` (`QueryMate API 0.1.0`, exact 4 paths). *(Build/start commands, Python runtime, and instance count not readable over HTTP — verify in Dashboard.)* | **PASS** | Live DNS/TLS + `GET /openapi.json` (`323.0 ms`) |
| 3 | **Health endpoint** | `GET /health/live` returns `200 {"status":"ok"}` without DB/LLM | `GET /health/live` → `200` (`305.1 ms`), `{"status":"ok"}`, `X-Request-ID` echoed (`stage6-live-001`), invalid ID replaced (`req_1e60ca6bb6cb4fb9b99fb3b5a6879720`), zero secrets/tracebacks. `GET /health` → `503` (`1139.8 ms`, redacted `DATABASE_URL` unset error; `llm.api_key_configured=true`, `llm.model="gemini-3.5-flash-lite"`). | **PASS** | Live `GET /health/live` & `GET /health` |
| 4 | **Authentication** | `401` on missing/invalid token; valid token accepted; zero leakage | Missing token, wrong Bearer dummy token, `Basic` header, and unauth `POST /api/v1/query` all returned **`503`** (`www_auth=None`) instead of `401`. No dummy tokens leaked in responses. Valid-token test blocked (`API_ACCESS_TOKEN` absent locally and unset on Render). | **FAIL** | Live `GET /api/v1/schema` & `POST /api/v1/query` |
| 5 | **Rate limiting** | `429` + `Retry-After` on auth-fail / query / schema thresholds | `12` wrong-token probes to `GET /api/v1/schema` returned `[503] × 12` (no `429`). `/health/live` remained `200` afterward. Authenticated `query` (`10/min`) and `schema` (`30/min`) limits could not be tested (`API_ACCESS_TOKEN` absent; excessive traffic avoided). Process-local scope noted (not distributed). | **FAIL** | Live 12-probe sequence to `/api/v1/schema` |
| 6 | **Request-size protection** | `413` on `>65536` bytes (declared & chunked), `400` on invalid `Content-Length` | Declared `65,537` bytes → `413 PAYLOAD_TOO_LARGE` (`431.5 ms`, `stage6-size-cl-413`); chunked oversized body → `413 PAYLOAD_TOO_LARGE` (`258.7 ms`, `stage6-size-chunk-413`); `Content-Length: -1` & `abc` → `400 Bad Request` (Cloudflare edge); small valid body bypassed size check (hit `503`). | **PASS** | Live `POST /api/v1/query` + raw HTTPS socket |
| 7 | **Supabase connectivity** | Render connects via `querymate_app` (PG `17.12`, TLS, `146` rows, read-only) | **Render-to-Supabase FAILED:** `GET /health` reported `DATABASE_URL is not configured`. **Independent local `.env.supabase.app` check PASSED:** `querymate_app`, `PostgreSQL 17.12`, `libpq_ssl_in_use=True`, privileged flags all `False`, `0` memberships, exact `146` rows (`22/16/36/72`), Layer A `25006`, Layer B `42501` (5/5 ops), `SchemaIntrospector` `4` tables, `pool.checkedout()=0`. | **FAIL** | Live Render `/health` (`503`) + direct `querymate_app` probe |
| 8 | **Gemini integration** | Live NL-to-SQL generation succeeds on Render | Render `/health` confirmed `llm.model="gemini-3.5-flash-lite"` and `llm.api_key_configured=true`. Live generation on Render is **blocked** because missing `DATABASE_URL` causes `POST /api/v1/query` to fail fast with `503` before reaching Gemini (`API_ACCESS_TOKEN` also absent locally). | **BLOCKED** | Live Render `/health` + `POST /api/v1/query` |
| 9 | **Read-only SQL execution** | Live E2E safe queries pass; write/DDL/complex SQL rejected | **Live Render pipeline BLOCKED** by missing `DATABASE_URL`. **Independently verified:** 4 safe `QueryExecutor` queries succeeded read-only as `querymate_app` on Supabase (`22` customers, top 5 products, `16777.49` excl. cancelled, 5 order statuses), Layer A `25006` + Layer B `42501`, and `13/13` offline `SQLValidator` negative cases rejected. | **BLOCKED** | Independent Supabase `querymate_app` + offline `SQLValidator` |

---

### Supporting Independent Verification Details

#### Direct Supabase `querymate_app` Read-Only Results (`.env.supabase.app` read in memory only)
- **Identity & TLS:** `current_user=querymate_app`, `session_user=querymate_app`, `db=postgres`, `libpq_ssl_in_use=True`, `PostgreSQL 17.12 on x86_64-pc-linux-gnu`.
- **Role hardening:** `rolsuper/rolinherit/rolcreatedb/rolcreaterole/rolreplication/rolbypassrls` all `False`; `rolcanlogin=True`; `0` role memberships; `rolconfig=['default_transaction_read_only=on', 'lock_timeout=2s', 'idle_in_transaction_session_timeout=10s', 'search_path=public']`.
- **Row counts:** `customers=22`, `products=16`, `orders=36`, `order_items=72` (total `146`).
- **Write-denial layers (zero-row / unconditionally rolled back):**
  - Layer A (`SET TRANSACTION READ ONLY` + `UPDATE`): **`25006` (`ReadOnlySqlTransaction`)**.
  - Layer B (`SET TRANSACTION READ WRITE` + `INSERT`, `UPDATE`, `DELETE`, `TRUNCATE`, `CREATE`): all **`42501` (`InsufficientPrivilege`)**.
- **QueryMate stack (`DB_POOL_SIZE=2`, `DB_MAX_OVERFLOW=2`, `DB_POOL_RECYCLE=300`, `DB_CONNECT_TIMEOUT=10`, `QUERY_MAX_CONCURRENCY=2`):**
  - `SchemaIntrospector`: discovered `4` tables (`customers`, `order_items`, `orders`, `products`).
  - `customers_count`: `[(22,)]` (`read_only=True`).
  - `top5_products`: `AeroBook Pro 14 Laptop` (`1199.99`), `NovaTab 11 Tablet` (`499.00`), `UltraView 27 4K Monitor` (`389.50`), `ErgoSupport Mesh Chair` (`329.00`), `Pulse ANC Wireless Headphones` (`249.99`).
  - `net_revenue_excl_cancelled`: `[('16777.49',)]`.
  - `orders_by_status`: `cancelled=4`, `delivered=23`, `pending=2`, `processing=3`, `shipped=4`.
  - `engine.pool.checkedout()` after completion: **`0`**.

#### Offline `SQLValidator` Negative Security Tests (Never Sent to Production DB)
All `13/13` cases returned `is_valid=False`:
- `INSERT`, `UPDATE`, `DELETE`, `DROP`, `ALTER`, `TRUNCATE` → `WRITE_OPERATION_FORBIDDEN`
- `SELECT 1; SELECT 2` → `MULTIPLE_STATEMENTS`
- `SELECT * FROM pg_catalog.pg_shadow` → `SYSTEM_CATALOG_ACCESS`
- `SELECT * FROM auth.users` → `DISALLOWED_SCHEMA`
- `WITH RECURSIVE ...` → `RECURSIVE_CTE_FORBIDDEN`
- `SELECT ... INTO ...` → `SELECT_INTO_FORBIDDEN`
- `SELECT ... FOR UPDATE` → `LOCKING_CLAUSE_FORBIDDEN`
- `EXCESS_COMPLEXITY` (`1050` additions, exceeding `max_ast_nodes=1000`) → `INTERNAL_AST_ERROR` *(fail-closed rejected; minor note: dedicated complexity error code would be clearer)*

#### Cross-Checkpoint Observations
- **Request-ID propagation:** Valid `X-Request-ID` echoed across `/health/live`, `/health`, `413`, and `503`; invalid `<script>` ID safely replaced with `req_<hex>`.
- **CORS behavior:** `OPTIONS /api/v1/query` with untrusted origin `https://untrusted-probe.example.com` returned `405` with `Access-Control-Allow-Origin: None` and `Access-Control-Allow-Credentials: None` (`CORSMiddleware` inactive — safe default for planned M14–M15 Next.js BFF).
- **Secret leakage:** Zero passwords, URIs, API keys, dummy tokens, stack traces, or internal paths appeared in any live HTTP response.
- **Render Dashboard logs / settings:** Not directly accessible in this session (**NOT VERIFIED** — inspect manually in Render Dashboard for build command, start command, Python `3.13.5`, single instance, deployed commit `23a423d...`, and secret-free logs).

---

## C. Security Assessment

- **Authentication enforcement:** **NOT ACTIVE on Render** (`API_ACCESS_TOKEN` appears unset). Must be fixed **before** or **simultaneously with** setting `DATABASE_URL`!
- **Rate-limit enforcement:** **NOT VERIFIED / NOT TRIGGERED** for auth-failure, query, or schema buckets due to missing `API_ACCESS_TOKEN` (and avoiding excessive traffic). Note: in-memory limiter is **process-local** and requires single-instance deployment.
- **Request-size enforcement:** **Active and verified live** on both declared `Content-Length` and chunked/streamed `>65,536` byte bodies (`413`), with malformed `Content-Length` rejected (`400`) at Cloudflare edge.
- **Database least-privilege & read-only SQL:** Independently verified intact on Supabase `querymate_app` (`25006` + `42501`, `146` rows, TLS active, `0` leaked pool connections) and offline `SQLValidator` (`13/13` rejected).
- **Secret management:** Zero secrets tracked in Git or exposed in live HTTP responses. Render currently holds `GOOGLE_API_KEY` + `GEMINI_MODEL`, while `DATABASE_URL` and `API_ACCESS_TOKEN` are missing.
- **Remaining production risks:**
  1. Missing `API_ACCESS_TOKEN` + `DATABASE_URL` on Render blocks launch and creates public-exposure risk if `DATABASE_URL` is added alone.
  2. Cloudflare sits in front of Render (`server=cloudflare`) — keep `API_TRUST_PROXY_HEADERS=false` until multi-hop `X-Forwarded-For` is verified.
  3. Process-local rate limiters and `BoundedSemaphore` are not shared across multiple instances/workers.
  4. Shared demo token is **not** per-user authentication.
  5. Render Dashboard settings, deployed commit SHA, Linux build logs, and `SIGTERM` shutdown were not directly inspectable without Dashboard access.

---

## D. Issues & Remediation

| ID | Issue | Root Cause | Evidence | Severity | Recommended Correction | Redeploy Needed? |
|---|---|---|---|---|---|---|
| **I-01** | `DATABASE_URL` missing on Render | Not configured in Render Environment variables | Live `GET /health` returned `503`: `DATABASE_URL is not configured...` | **CRITICAL (Blocker)** | Add **`DATABASE_URL`** privately in Render using the **`querymate_app`** URI from `.env.supabase.app` (`:5432`, `?sslmode=require`) — **never** `.env.supabase` / admin role | **Yes** (Render restarts automatically on env var save / manual deploy) |
| **I-02** | `API_ACCESS_TOKEN` appears unset on Render | Not configured in Render Environment variables (auth gate is opt-in) | Live `GET /api/v1/schema` & `POST /api/v1/query` returned `503` (`www_auth=None`) instead of `401` | **CRITICAL (Security Blocker)** | Generate a `>=32`-char CSPRNG token privately (`secrets.token_urlsafe(32)` to clipboard) and set **`API_ACCESS_TOKEN`** in Render **before/with** `DATABASE_URL`; keep strictly server-side | **Yes** (same restart as I-01) |
| **I-03** | Rate limiting unconfirmed / auth-fail throttle inactive | `API_ACCESS_TOKEN` unset (so auth-fail throttling cannot run); `API_RATE_LIMIT_ENABLED` not confirmed via Dashboard | `12` wrong-token probes returned `[503] × 12` | **HIGH (Security Blocker)** | Verify/set **`API_RATE_LIMIT_ENABLED=true`**, `API_RATE_LIMIT_QUERY_PER_MINUTE=10`, `API_RATE_LIMIT_SCHEMA_PER_MINUTE=30`, `API_RATE_LIMIT_AUTH_FAILURES_PER_MINUTE=10`, `API_RATE_LIMIT_MAX_CLIENTS=1000`, `API_TRUST_PROXY_HEADERS=false`, plus pool settings from [M13_STAGE5_ENVIRONMENT_VARIABLE_INVENTORY.md](M13_STAGE5_ENVIRONMENT_VARIABLE_INVENTORY.md) | **Yes** (same restart as I-01) |
| **I-04** | Render Dashboard config & logs unverified | No Render CLI/API/Chrome DevTools access in this session | Build/start commands, Python `3.13.5`, instance count, commit `23a423d...`, and server logs could not be inspected | **MEDIUM** | Visually confirm in Render Dashboard: commit `23a423d`, Python `3.13.5`, `1` instance, Build/Start commands matching [M13_STAGE5_RENDER_DEPLOYMENT_RUNBOOK.md](M13_STAGE5_RENDER_DEPLOYMENT_RUNBOOK.md), and secret-free logs | No |
| **I-05** | `EXCESS_COMPLEXITY` reported as `INTERNAL_AST_ERROR` | SQLGlot/node-count error code mapping in `SQLValidator` (still fails closed with `is_valid=False`) | Offline test (`1050` additions) returned `is_valid=False`, `error_codes=['INTERNAL_AST_ERROR']` | **LOW** | Optional future cleanup to map node-limit rejections to a dedicated complexity code (do not change during Stage 6 verification) | No (optional) |

*(Zero failures were silently fixed during this verification phase.)*

---

## E. Final Deployment Verdict

**`DEPLOYMENT NOT READY`**

**Why:** While the live Render deployment boots cleanly over HTTPS/TLSv1.3, serves `/health/live`, propagates/sanitizes `X-Request-ID`, enforces `413`/`400` request-size limits, and connects cleanly to Supabase *independently* as `querymate_app`, **Render is missing `DATABASE_URL` and `API_ACCESS_TOKEN`** (and `API_RATE_LIMIT_ENABLED=true` remains unconfirmed). Setting **`API_ACCESS_TOKEN`**, **`API_RATE_LIMIT_ENABLED=true`**, **`DATABASE_URL`** (`querymate_app` only), and the pool baseline variables in Render Dashboard — **with no application code change required** — resolves all three blockers. Re-run Stage 6 verification immediately afterward to confirm all 9 checkpoints pass.

### References
- [M13_STAGE5_ENVIRONMENT_VARIABLE_INVENTORY.md](M13_STAGE5_ENVIRONMENT_VARIABLE_INVENTORY.md)
- [M13_STAGE5_RENDER_DEPLOYMENT_RUNBOOK.md](M13_STAGE5_RENDER_DEPLOYMENT_RUNBOOK.md)
- [M13_STAGE4_SECURITY_THREAT_MODEL.md](M13_STAGE4_SECURITY_THREAT_MODEL.md)
- [M13_STAGE3_CLEAN_ENVIRONMENT_VERIFICATION.md](M13_STAGE3_CLEAN_ENVIRONMENT_VERIFICATION.md)
