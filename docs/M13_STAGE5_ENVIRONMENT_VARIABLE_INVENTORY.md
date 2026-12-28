# QueryMate — M13 Stage 5 Environment-Variable Inventory

**Date:** 2026-12-28
**Source of truth:** `backend/config.py` (`Settings`, `extra="ignore"`) — **33** application settings + **1** platform-injected variable (`PORT`).
**Security notice:** This document contains **zero** real credentials, tokens, API keys, or connection strings. All examples are non-secret placeholders. Do not paste secrets into chat, commits, or `NEXT_PUBLIC_*` variables.

> **Important note on variable names:** Actual backend settings are `QUERY_MAX_ROWS` (not `MAX_ROWS`) and `API_CORS_ORIGINS` (not `CORS_ALLOWED_ORIGINS`). All names below were verified directly from `Settings.model_fields` in `backend/config.py`.

---

## 1. Platform-Injected Runtime Variable

| Variable | Required | Secret | Default | Safe Example | Purpose & Render Recommendation |
|---|---|---|---|---|---|
| `PORT` | Render-managed | No | N/A (assigned by Render) | `10000` | Listening TCP port injected by Render at runtime and passed to `--port $PORT` in `python -m uvicorn backend.main:app --host 0.0.0.0 --port $PORT`. Do not hardcode locally or in `backend/`. |

*(Note: `PYTHON_VERSION` is not needed as a dashboard override when `.python-version` (`3.13.5`) is honored by Render Native Python; optionally verify `3.13.5` in build logs during Stage 6–7.)*

---

## 2. Core Required Credentials & Model Selection

| Variable | Type / Bounds | Required | Secret | Default | Safe Example / Placeholder | Purpose & Render Recommendation |
|---|---|---|---|---|---|---|
| `DATABASE_URL` | `SecretStr \| None` (`postgresql+psycopg://` with host + DB) | **Yes** (for `/health`, `/api/v1/schema`, `/api/v1/query`) | **Yes** | `None` | `postgresql+psycopg://querymate_app.<project-ref>:<password>@<pooler-host>:5432/postgres?sslmode=require` | Least-privileged PostgreSQL connection URI. **On Render:** supply the `querymate_app` Supabase Session Pooler URI (`:5432`, `?sslmode=require`). **Never** use `postgres` admin or Supabase service-role credentials. |
| `GOOGLE_API_KEY` | `SecretStr \| None` (no whitespace) | **Yes** (for `/api/v1/query`) | **Yes** | `None` | `<your-google-ai-studio-api-key>` | Server-side Gemini API key. **On Render:** store as a secret env var only; pair with spend/quota alerts in Google AI Studio / GCP. Never expose to frontend JS. |
| `GEMINI_MODEL` | `str \| None` (non-blank; **no silent fallback**) | **Yes** (for `/api/v1/query`) | No | `None` | `gemini-3.5-flash-lite` | Explicit Gemini model identifier. Must be set explicitly in every deployment environment. |

---

## 3. Database Pooling, Schema & Introspection Settings

| Variable | Type / Bounds | Required | Secret | Default | Safe Example | Purpose & Render Recommendation |
|---|---|---|---|---|---|---|
| `DB_POOL_SIZE` | `int` (`1..50`) | No | No | `5` | `2` | SQLAlchemy `QueuePool` steady-state connection count. **Render:** **`2`** for single-instance deployment. |
| `DB_MAX_OVERFLOW` | `int` (`0..50`) | No | No | `5` | `2` | Extra burst connections allowed above `DB_POOL_SIZE` (max pool = `size + overflow`). **Render:** **`2`** (max `4` connections per instance). |
| `DB_POOL_TIMEOUT` | `int` (`1..120`, seconds) | No | No | `10` | `10` | Seconds SQLAlchemy waits for an available pool slot before raising `TimeoutError`. **Render:** keep **`10`**. |
| `DB_POOL_RECYCLE` | `int` (`>=60`, seconds) | No | No | `1800` | `300` | Max connection age before transparent recycle (avoids stale idle TCP/TLS pooler sockets). **Render:** **`300`**. |
| `DB_CONNECT_TIMEOUT` | `int` (`1..60`, seconds) | No | No | `5` | `10` | Driver `connect_args={"connect_timeout": ...}` timeout for establishing new PostgreSQL/TLS connections. **Render:** **`10`** for cross-region Supabase Session Pooler TLS (`ap-northeast-1`). |
| `DB_ECHO` | `bool` | No | No | `false` | `false` | SQLAlchemy SQL statement logging. **Render:** **must stay `false`** (prevents SQL/metadata leakage into logs). |
| `DB_SCHEMA` | `str` (`min_length=1`) | No | No | `public` | `public` | Default PostgreSQL schema for introspection and `search_path`. **Render:** `public`. |
| `SCHEMA_CACHE_TTL_SECONDS` | `int` (`>=0`, seconds; `0` disables) | No | No | `300` | `300` | Thread-safe in-memory TTL for `SchemaIntrospector`. **Render:** `300`. |

*(Note: `pool_pre_ping=True` is hardcoded in `backend/database.py:create_db_engine()` and is not an environment variable.)*

---

## 4. Gemini LLM Runtime Settings

| Variable | Type / Bounds | Required | Secret | Default | Safe Example | Purpose & Render Recommendation |
|---|---|---|---|---|---|---|
| `LLM_TIMEOUT_SECONDS` | `float` (`>0.0`, `<=300.0`) | No | No | `30.0` | `30.0` | Request timeout passed to Google SDK client. **Render:** `30.0`. |
| `LLM_MAX_OUTPUT_TOKENS` | `int` (`1..65536`) | No | No | `2048` | `2048` | Maximum tokens generated per Gemini call. **Render:** `2048` (bounds cost/latency). |
| `LLM_MAX_ATTEMPTS` | `int` (`1..6`) | No | No | `3` | `3` (or `2`) | Total bounded SDK retry attempts (Google SDK is sole retry owner). **Render:** `2`–`3`. |
| `LLM_TEMPERATURE` | `float` (`0.0..2.0`) | No | No | `0.0` | `0.0` | Sampling temperature passed to model config (note: `gemini-3.5-flash-lite` emits a `UserWarning` that it ignores `temperature`). **Render:** `0.0`. |

---

## 5. Safe Query Execution & Result Explanation Settings

| Variable | Type / Bounds | Required | Secret | Default | Safe Example | Purpose & Render Recommendation |
|---|---|---|---|---|---|---|
| `QUERY_TIMEOUT_MS` | `int` (`100..30000`, ms) | No | No | `5000` | `5000` | Default transaction-local `SET LOCAL statement_timeout`. **Render:** `5000`. |
| `QUERY_LOCK_TIMEOUT_MS` | `int` (`100..30000`, ms) | No | No | `2000` | `2000` | Default `SET LOCAL lock_timeout` (matches `querymate_app` role default `2s`). **Render:** `2000`. |
| `QUERY_IDLE_TX_TIMEOUT_MS` | `int` (`500..60000`, ms) | No | No | `10000` | `10000` | Default `SET LOCAL idle_in_transaction_session_timeout` (matches role default `10s`). **Render:** `10000`. |
| `QUERY_MAX_ROWS` | `int` (`1..1000`) | No | No | `100` | `100` | Default max rows fetched per query via bounded cursor (`fetchmany(max_rows + 1)`). **Render:** `100`. |
| `QUERY_FETCH_BATCH_SIZE` | `int` (`1..1000`) | No | No | `100` | `100` | Server-side cursor batch size (clamped to `min(batch, max_rows + 1)`). **Render:** `100`. |
| `QUERY_MAX_CONCURRENCY` | `int` (`1..50`) | No | No | `4` | `2` | `QueryExecutor` process-local `BoundedSemaphore` limit. **Render:** **`2`** (matches `DB_POOL_SIZE=2` so bursts return `429 EXECUTOR_BUSY` cleanly instead of exhausting DB slots). |
| `EXPLAIN_MAX_ROWS` | `int` (`1..200`) | No | No | `25` | `25` | Max rows serialized into Gemini result-explanation prompt (after PII masking). **Render:** `25`. |
| `EXPLAIN_MAX_CELL_CHARS` | `int` (`20..2000`) | No | No | `200` | `200` | Per-cell truncation cap in explanation prompt. **Render:** `200`. |
| `EXPLAIN_MAX_PAYLOAD_CHARS` | `int` (`500..100000`) | No | No | `12000` | `12000` | Total serialized explanation-payload cap sent to Gemini. **Render:** `12000`. |

---

## 6. API Security, CORS, Rate Limiting & Body-Size Settings

| Variable | Type / Bounds | Required | Secret | Default | Safe Example / Placeholder | Purpose & Render Recommendation |
|---|---|---|---|---|---|---|
| `API_ACCESS_TOKEN` | `SecretStr \| None` (`>=16` printable ASCII chars, no whitespace/control chars) | Conditional (opt-in locally; **required for public demo**) | **Yes** | `None` (disabled) | `<generate-32-plus-random-ascii-bytes>` | Shared server-side demo access gate (`Authorization: Bearer <token>`, constant-time comparison). **Never** expose in browser JS or `NEXT_PUBLIC_*`. Note: **not** per-user authentication. |
| `API_RATE_LIMIT_ENABLED` | `bool` | No | No | `false` | `true` | Enables process-local per-client sliding-window rate limiting and auth-failure throttling. **Render public demo:** **`true`**. |
| `API_RATE_LIMIT_QUERY_PER_MINUTE` | `int` (`1..600`) | No | No | `10` | `10` | Independent per-client limit for `POST /api/v1/query` (60s sliding window). **Render:** `10`. |
| `API_RATE_LIMIT_SCHEMA_PER_MINUTE` | `int` (`1..600`) | No | No | `30` | `30` | Independent per-client limit for `GET /api/v1/schema` (60s sliding window). **Render:** `30`. |
| `API_RATE_LIMIT_AUTH_FAILURES_PER_MINUTE` | `int` (`1..600`) | No | No | `10` | `10` | Failed auth attempts allowed per client key per 60s before returning `429 RATE_LIMITED` + `Retry-After`. **Render:** `10`. |
| `API_RATE_LIMIT_MAX_CLIENTS` | `int` (`10..100000`) | No | No | `1000` | `1000` | Upper bound on tracked in-memory client buckets per limiter (evicts expired first, then non-limited before limited). **Render:** `1000`. |
| `API_TRUST_PROXY_HEADERS` | `bool` | No | No | `false` | `false` | Enables rightmost validated IPv4/IPv6 extraction from repeated `X-Forwarded-For` headers. **Render initial deploy:** **must stay `false`** until Render's actual proxy hop count and header format are verified live. |
| `API_CORS_ORIGINS` | `tuple[str, ...]` (`NoDecode` — JSON array or CSV HTTP(S) origins; rejects `*`, wildcard subdomains, credentials, paths, queries, fragments, bad ports) | No | No | `()` (disabled) | `["https://your-app.vercel.app"]` *(or empty if Next.js BFF)* | Explicit browser CORS allowlist (`allow_credentials=True`, allows `Authorization`, `Content-Type`, `X-Request-ID`). **Render:** empty `[]`/unset when using server-side Next.js BFF, or exact deployed HTTPS origin(s) only. Never use wildcards. |
| `API_MAX_REQUEST_BODY_BYTES` | `int` (`1024..10485760`, bytes) | No | No | `65536` | `65536` | Strict cap on both single `Content-Length` and streamed/chunked request body bytes (`413 PAYLOAD_TOO_LARGE` / `400 INVALID_REQUEST`). **Render:** keep **`65536`** (64 KB). |

---

## 7. Quick Copy-Paste Non-Secret Render Baseline (Reference Only)

Set secrets (`DATABASE_URL`, `GOOGLE_API_KEY`, `API_ACCESS_TOKEN`) **privately** in Render Dashboard environment settings. Non-secret baseline values:

```text
GEMINI_MODEL=gemini-3.5-flash-lite
DB_POOL_SIZE=2
DB_MAX_OVERFLOW=2
DB_POOL_TIMEOUT=10
DB_POOL_RECYCLE=300
DB_CONNECT_TIMEOUT=10
DB_ECHO=false
DB_SCHEMA=public
SCHEMA_CACHE_TTL_SECONDS=300
QUERY_MAX_CONCURRENCY=2
QUERY_TIMEOUT_MS=5000
QUERY_LOCK_TIMEOUT_MS=2000
QUERY_IDLE_TX_TIMEOUT_MS=10000
QUERY_MAX_ROWS=100
LLM_TIMEOUT_SECONDS=30.0
LLM_MAX_OUTPUT_TOKENS=2048
LLM_MAX_ATTEMPTS=3
LLM_TEMPERATURE=0.0
API_RATE_LIMIT_ENABLED=true
API_RATE_LIMIT_QUERY_PER_MINUTE=10
API_RATE_LIMIT_SCHEMA_PER_MINUTE=30
API_RATE_LIMIT_AUTH_FAILURES_PER_MINUTE=10
API_RATE_LIMIT_MAX_CLIENTS=1000
API_TRUST_PROXY_HEADERS=false
API_MAX_REQUEST_BODY_BYTES=65536
```

*(Omit `API_CORS_ORIGINS` when behind the planned M14–M15 Next.js BFF; otherwise set it to the exact HTTPS frontend origin(s) only.)*

---

## 8. Local Development vs. Production Defaults Summary

| Area | Local Dev Default (Unchanged) | Public Render Recommendation |
|---|---|---|
| Access gate (`API_ACCESS_TOKEN`) | Unset (disabled — Streamlit works unchanged) | Required high-entropy secret (`>=32` random printable-ASCII chars) |
| Rate limiting (`API_RATE_LIMIT_ENABLED`) | `false` | `true` |
| Proxy trust (`API_TRUST_PROXY_HEADERS`) | `false` | **`false`** (verify Render topology before changing) |
| Database pool (`DB_POOL_SIZE` / `DB_MAX_OVERFLOW` / `QUERY_MAX_CONCURRENCY`) | `5` / `5` / `4` | `2` / `2` / `2` |
| Database connect & recycle (`DB_CONNECT_TIMEOUT` / `DB_POOL_RECYCLE`) | `5` / `1800` | `10` / `300` |
| Body size (`API_MAX_REQUEST_BODY_BYTES`) | `65536` | `65536` |
| SQL logging (`DB_ECHO`) | `false` | `false` |
