# QueryMate — M13 Stage 5 Render Deployment & Operational Runbook

**Date:** 2026-12-28
**Milestone:** M13 (Render FastAPI Deployment Preparation) — Stage 5
**Mode:** **Preparation only** — no Render service has been created and no deployment has been initiated.
**Companion document:** [M13_STAGE5_ENVIRONMENT_VARIABLE_INVENTORY.md](M13_STAGE5_ENVIRONMENT_VARIABLE_INVENTORY.md)
**Security reference:** [M13_STAGE4_SECURITY_THREAT_MODEL.md](M13_STAGE4_SECURITY_THREAT_MODEL.md)

---

## 1. Proposed Render Native Python Web Service Specification

| Setting | Value | Rationale / Evidence |
|---|---|---|
| Service type | **Web Service** | Stateless ASGI HTTP API (`backend.main:app`). |
| Environment / Runtime | **Native Python** (`3.13.5`) | `.python-version` at repo root pins `3.13.5`. No Docker introduced. |
| Repository / Branch | `sivaguru200529/Querymate` · `main` | Matches existing remote `origin`. |
| Root directory | `.` (repository root) | `backend/`, `.python-version`, and `requirements-backend.txt` reside at root. |
| Build command | `pip install -r requirements-backend.txt` | Installs verified **55-package** backend runtime closure (excludes `31` Streamlit/test/LangGraph packages); preserves `requirements.txt` (`86` packages) for local dev/CI. |
| Start command | `python -m uvicorn backend.main:app --host 0.0.0.0 --port $PORT` | Verified locally in Stage 3 in an isolated `.env`-free staging copy with `PORT` injected via env. Runs **single worker** (no `--workers` flag). |
| Health-check path | `/health/live` | Lightweight liveness probe (`{"status": "ok"}`); zero DB or Gemini I/O. |
| Instance count | **1 instance** (initial) | Matches process-local `SlidingWindowRateLimiter`, `SchemaIntrospector` TTL cache, and `QueryExecutor` `BoundedSemaphore`. |
| Auto-deploy | Off initially (recommended) | Enable only after Stage 7–8 smoke tests pass and CI stays green. |
| `render.yaml` | **Not created** | Dashboard setup is simpler, avoids accidental Blueprint drift, and keeps secrets out of IaC. May be added later only if Infrastructure-as-Code is explicitly requested. |

---

## 2. Database & Connection-Pool Analysis (Supabase Session Pooler)

### 2.1 Verified Implementation (`backend/database.py` & `backend/services/query_executor.py`)

- **Pool implementation:** SQLAlchemy `QueuePool` with `pool_pre_ping=True` (hardcoded), `echo=settings.db_echo` (`false`), and `connect_args={"connect_timeout": settings.db_connect_timeout}`.
- **Session/transaction execution:** Every query acquires `QueryExecutor._semaphore` (`BoundedSemaphore(query_max_concurrency)`), opens a pooled connection, begins a transaction, executes:
  1. `SET TRANSACTION READ ONLY`
  2. `SET LOCAL statement_timeout = <timeout_ms>`
  3. `SET LOCAL lock_timeout = <lock_timeout_ms>`
  4. `SET LOCAL idle_in_transaction_session_timeout = <idle_tx_timeout_ms>`
  5. `SET LOCAL search_path = "<schema>"`
  6. Driver-level query with `stream_results=True`, `max_row_buffer=fetch_batch_size`, bounded `fetchmany(max_rows + 1)`
  7. Guaranteed cursor close and `tx.rollback()` in `finally` (zero `SET LOCAL` leakage).
- **Supabase Session Pooler baseline (from M12 Stage 4–5 report — no live Supabase call performed in Stage 5):**
  - Host mode: Session Pooler, port **`5432`**, TLS (`sslmode=require`, `libpq_ssl_in_use=true`).
  - Role: **`querymate_app`** (non-superuser, `NOBYPASSRLS`, `SELECT`-only grants + RLS policies, `default_transaction_read_only=on`, `lock_timeout=2s`, `idle_in_transaction_session_timeout=10s`, `search_path=public`, no conflicting role-level `statement_timeout`).
  - `prepare_threshold=None` is **not** required on Session Pooler (`:5432`).

### 2.2 Proposed Single-Instance Pool Configuration (Verified Offline on `QueuePool`)

| Variable | Local Default | Proposed Render Value | Verified Behavior |
|---|---:|---:|---|
| `DB_POOL_SIZE` | `5` | **`2`** | Steady-state pooled sockets kept open per instance. |
| `DB_MAX_OVERFLOW` | `5` | **`2`** | Max burst sockets above `DB_POOL_SIZE` (`2 + 2 = 4` total DB connections/instance). |
| `DB_POOL_TIMEOUT` | `10` | **`10`** | Seconds waiting for a slot in `QueuePool` before raising `TimeoutError`. |
| `DB_POOL_RECYCLE` | `1800` | **`300`** | Recycles idle sockets every `5 min` before Supavisor/NAT idle teardown. |
| `DB_CONNECT_TIMEOUT` | `5` | **`10`** | Accommodates cross-region TLS handshake latency (`ap-northeast-1`). |
| `QUERY_MAX_CONCURRENCY` | `4` | **`2`** | Caps concurrent query executions to `2`, leaving headroom in the `4`-connection pool for `/health` and `/api/v1/schema`. Excess queries fail fast with `429 EXECUTOR_BUSY` instead of queueing/exhausting sockets. |
| `QUERY_TIMEOUT_MS` | `5000` | **`5000`** | Default `SET LOCAL statement_timeout` (`5s`, max client-configurable `30s`). |

### 2.3 Connection-Budget Math & Single-Worker Rationale

- **Max DB connections per Render worker:** `DB_POOL_SIZE + DB_MAX_OVERFLOW = 2 + 2 = 4`.
- **During rolling deploys (brief zero-downtime overlap on Render):** `2` instances × `4` max connections = **`8` connections** peak — well inside Supabase Session Pooler's documented `60`-connection ceiling (as noted in M11/M13 Stage 1), leaving ample room for maintenance/admin diagnostics.
- **Why single worker initially:**
  1. `SlidingWindowRateLimiter` (`query`, `schema`, `auth_failures`), `SchemaIntrospector` TTL cache, and `QueryExecutor` `BoundedSemaphore` are all **process-local**; `N` workers multiply effective rate limits and DB pool counts by `N`.
  2. Low-memory Render instances (e.g., 512 MB) stay comfortably within RAM with one Python `3.13.5` worker running the lean 55-package backend closure.
  3. Multiple workers/instances should only be introduced alongside a shared/Redis rate limiter and revised pool math (`workers × (pool_size + max_overflow) × 2 <= pooler_ceiling`).

---

## 3. Linux & Render Compatibility Assessment

| Dimension | Verification Type | Status | Findings & Notes |
|---|---|---|---|
| Python `3.13` syntax & runtime | Static + Local Win `3.13.5` | **Verified locally** | `.python-version` = `3.13.5`; clean-venv install & `compileall` passed; matches CI (`ubuntu-latest`, Python `3.13`). |
| Case-sensitive imports | Static AST audit | **Verified** | `0` case mismatches across all `backend/**/*.py` imports (`CASE_MISMATCHES: []`). |
| Filesystem / OS / Windows coupling | Static scan | **Verified** | `0` hits in `backend/` for `open(`, `write_text`, `write_bytes`, `mkdir(`, `unlink(`, `os.path`, `os.environ`, `os.getenv`, `win32`, `msvcrt`, `ctypes`, `subprocess`, `C:\`. Only `Path(__file__).resolve().parent.parent / ".env"` in `config.py` (optional read; succeeds cleanly when `.env` is absent). |
| Environment-variable parsing | Clean-venv test | **Verified locally** | `API_CORS_ORIGINS` accepts JSON arrays, CSV, or blank; `API_ACCESS_TOKEN`, `API_RATE_LIMIT_*`, `DB_*`, `PORT` all work without `.env`. |
| Compiled native extension packages (`12`) | Static metadata audit | **Linux runtime UNVERIFIED** | `PyYAML==6.0.5`, `SQLAlchemy==2.1.10`, `cffi==2.1.1`, `charset-normalizer==3.5.3`, `cryptography==51.0.1`, `meteorjson==3.13.0`, `psycopg-binary==3.3.10`, `pydantic_core==2.50.5`, `uuid_utils==0.20.0`, `websockets==17.4`, `xxhash==4.1.0`, `zstandard==0.26.0`. All rely on PyPI `manylinux` `cp313` wheels during Render build; **must be confirmed on actual Render Linux build logs** (no Docker/Linux runtime was available locally). |
| `psycopg-binary` vs `libpq-dev` | Static review | **Linux runtime UNVERIFIED** | `psycopg-binary==3.3.10` bundles `libpq` on manylinux wheels, avoiding native C compilation on Render. |
| `tzdata==2026.6` / `colorama` | Clean-venv test | **Verified locally** | `colorama` is excluded and Uvicorn runs cleanly without it; `tzdata` is harmless on Linux and guards minimal containers without system zoneinfo. |
| Process signals & shutdown | Local Win `CTRL_BREAK_EVENT` | **POSIX `SIGTERM` UNVERIFIED** | Windows `CTRL_BREAK_EVENT` executed full Uvicorn lifespan shutdown (`Application shutdown complete.`). Linux `SIGTERM` on Render should trigger the same graceful path and **must be observed in Stage 7 logs**. |
| Runtime memory footprint | Estimate only | **UNVERIFIED on Render** | Lean 55-package closure (excluding `pandas`, `pyarrow`, `numpy`, `streamlit`, `pillow`, `langgraph`) reduces memory substantially vs `requirements.txt`, but actual RSS on a 512 MB Render instance is unverified until Stage 7. |

> **Explicit disclaimer:** Render Linux builds, `manylinux` wheel resolution, POSIX `SIGTERM`, edge TLS, `X-Forwarded-For` format, cold-start duration, and actual RAM usage have **NOT** been live-tested in Stage 5.

---

## 4. Health Checks & Observability Design

### 4.1 Liveness vs. Readiness

- **`GET /health/live` (use as Render Health Check Path):**
  - Always returns HTTP `200` `{"status": "ok"}` + `X-Request-ID`.
  - Performs **zero** database, network, or Gemini calls (verified by monkeypatch isolation test).
  - Exempt from `API_ACCESS_TOKEN` and rate limiting.
  - **Why not `/health` for Render health checks?** If Supabase temporarily pauses (free-tier inactivity) or experiences a brief network blip, `/health` returns `503`. Using `/health` as the platform liveness check would cause Render restart loops and take down even `/health/live` diagnostics.
- **`GET /health` (use for manual / external readiness monitoring):**
  - Probes PostgreSQL connectivity (`SELECT current_database(), current_user, version()`, never returned verbatim to callers) and reports redacted LLM config (`model`, `api_key_configured`, numeric bounds).
  - Returns `200` (`ok` or `degraded` if LLM unset) or `503` (`unavailable`, redacted error) with `X-Request-ID`.
  - Exempt from `API_ACCESS_TOKEN`; no host, port, username, password, version, or API key exposed.

### 4.2 Safe Logging & Monitoring Signals

| Signal / Logger | Fields Logged | Never Logged |
|---|---|---|
| Uvicorn startup / shutdown | Process ID, bind port, lifespan start/complete messages | Environment variables, secrets, DB URL |
| Request correlation (`RequestIDMiddleware`) | `X-Request-ID` header (validated `^[A-Za-z0-9._-]{1,128}$` or generated `req_<hex>`) propagated to responses & logs | Unvalidated control chars or injected strings |
| `querymate.api.security` (`WARNING`) | `event`, `request_id`, `http_method`, `path`, `status_code`, safe `reason`, 12-char SHA-256 `client_ref`, `retry_after_s` (for `429`) | `Authorization` header, Bearer tokens, raw client IPs, request bodies |
| `querymate.api.errors` (`ERROR`, HTTP `500`) | `request_id`, `error_type`, `http_method`, `path`, `status_code` | Exception text, stack traces, SQL, DB URL, API keys |

**Operational alerts / checks to watch after deploy:**
- **Spikes in `401` (`unauthorized`):** Token misconfiguration in BFF/client, or external probing against `API_ACCESS_TOKEN`.
- **Spikes in `413` (`payload_too_large`):** Oversized client requests or automated fuzzing.
- **Spikes in `429` (`rate_limited` / `EXECUTOR_BUSY`):** Either rate limiter protecting against abuse, a shared BFF/NAT IP hitting auth-fail cooldown, or DB query saturation (`QUERY_MAX_CONCURRENCY=2` saturated).
- **Spikes in `500` / `503` / `504`:** Correlate by `X-Request-ID` in Render logs; check Supabase project pause state, Session Pooler saturation, and `DB_POOL_TIMEOUT` / `QUERY_TIMEOUT_MS`.
- **Gemini quota & billing:** Configure hard spend caps / budget alerts directly in Google AI Studio / GCP (outside QueryMate).

---

## 5. Step-by-Step Future Deployment & Rollback Runbook

> **Authorization gate:** Every step marked **`[USER AUTHORIZATION REQUIRED]`** modifies external accounts, cloud infrastructure, or Git state and must NOT be executed until explicitly approved.

### Phase 1 — Prerequisites
1. **`[USER AUTHORIZATION REQUIRED]`** Confirm Git working tree changes (M13 Stages 1–5) are reviewed, stale editor buffers closed/reloaded, tests green (`543+ passed`), and committed/pushed to `origin/main` so Render builds the intended commit.
2. Confirm Supabase project (`hywgwwsvngvppgbtzpmz`) is active (not paused), Data API remains OFF, and the `querymate_app` Session Pooler URI (`:5432`, `?sslmode=require`) is available privately in `.env.supabase.app` (never read into chat/logs).
3. Confirm Google AI Studio / GCP Gemini API key is active and **billing/quota alerts** are enabled.
4. Generate a fresh high-entropy server-only `API_ACCESS_TOKEN` (`>=32` random printable-ASCII characters, e.g., Python `secrets.token_urlsafe(32)`) stored only in your password manager and Render secrets.
5. **`[USER AUTHORIZATION REQUIRED]`** Ensure a Render account is logged in and connected to the GitHub repository (`sivaguru200529/Querymate`).

### Phase 2 — Service Creation & Configuration (Render Stage 6)
6. **`[USER AUTHORIZATION REQUIRED]`** Create a new Render **Web Service** linked to `sivaguru200529/Querymate`, branch `main`, root directory `.`, **Native Python** runtime (no Docker), single instance, auto-deploy initially **off**.
7. **`[USER AUTHORIZATION REQUIRED]`** Set:
   - Build command: `pip install -r requirements-backend.txt`
   - Start command: `python -m uvicorn backend.main:app --host 0.0.0.0 --port $PORT`
   - Health check path: `/health/live`
8. **`[USER AUTHORIZATION REQUIRED]`** Configure environment variables privately in Render Dashboard using [M13_STAGE5_ENVIRONMENT_VARIABLE_INVENTORY.md](M13_STAGE5_ENVIRONMENT_VARIABLE_INVENTORY.md):
   - Secret vars (Dashboard only, never in Git): `DATABASE_URL` (`querymate_app` only!), `GOOGLE_API_KEY`, `API_ACCESS_TOKEN`.
   - Non-secret baseline: `GEMINI_MODEL=gemini-3.5-flash-lite`, `DB_POOL_SIZE=2`, `DB_MAX_OVERFLOW=2`, `DB_POOL_TIMEOUT=10`, `DB_POOL_RECYCLE=300`, `DB_CONNECT_TIMEOUT=10`, `DB_ECHO=false`, `QUERY_MAX_CONCURRENCY=2`, `API_RATE_LIMIT_ENABLED=true`, `API_TRUST_PROXY_HEADERS=false`, `API_MAX_REQUEST_BODY_BYTES=65536`, and `API_CORS_ORIGINS` (unset/empty for Next.js BFF or exact HTTPS origin(s) only).

### Phase 3 — Initial Deployment & Smoke Verification (Render Stages 7–8)
9. **`[USER AUTHORIZATION REQUIRED]`** Trigger initial deploy in Render. Inspect build logs to verify:
   - Python `3.13.5` selected (from `.python-version`).
   - All `55` packages from `requirements-backend.txt` installed cleanly (Linux manylinux wheels resolved, zero build failures).
   - Uvicorn started cleanly on `0.0.0.0:$PORT`, `/health/live` returned `200`, zero tracebacks, zero secrets logged.
10. Run read-only API smoke tests over HTTPS (never printing tokens or DB URLs):
    - `GET /health/live` → `200 {"status": "ok"}` + `X-Request-ID`.
    - `GET /health` → `200`, `database.status == "ok"`, `database.database == "postgres"`, `llm.api_key_configured == true`, zero credentials/host/port/version exposed.
    - `GET /api/v1/schema` without token → `401 UNAUTHORIZED`, `WWW-Authenticate: Bearer`, `X-Request-ID`.
    - `GET /api/v1/schema` with valid token → `200` (4 tables: `customers`, `order_items`, `orders`, `products`; zero defaults/comments/indexes).
    - `POST /api/v1/query` oversized payload (`>65536` bytes) → `413 PAYLOAD_TOO_LARGE` + `X-Request-ID`.
    - `POST /api/v1/query` with 1 benign question (valid token) → `200`, `read_only_enforced=true`, PII masked (`[REDACTED]`).
    - Confirm `POST /api/v1/query` exceeding per-minute limit returns `429 RATE_LIMITED` + `Retry-After`.
    - Inspect Render logs after smoke tests: verify `401`/`413`/`429` structured events contain `client_ref` only — zero raw tokens, `Authorization` headers, request bodies, or DB URIs.
11. Verify Render's actual `X-Forwarded-For` proxy header format/hop count before ever considering changing `API_TRUST_PROXY_HEADERS` from `false` to `true`.
12. **Database connectivity checks (read-only):** Verify `/health` stays `200` after >5 minutes idle (confirms `DB_POOL_RECYCLE=300` + `pool_pre_ping=True` handle idle Supavisor sockets). Confirm Supabase connection count remains well below `60` (max `4` per instance). Do **not** run destructive tests or pytest integration/E2E suites against Supabase.

### Phase 4 — Failure Investigation
- **Build fails on Python version or wheel:** Check build log Python version matches `3.13.5`; if a pinned wheel lacks Linux `cp313`, stop and diagnose before modifying `requirements-backend.txt`.
- **Startup crash (`SettingsError` / `SecurityConfigError`):** Verify `API_CORS_ORIGINS` format (JSON array or CSV, no wildcards/paths), `API_ACCESS_TOKEN` (`>=16` printable ASCII, no whitespace), and `GEMINI_MODEL` set explicitly.
- **`/health` returns `503` while `/health/live` is `200`:** Check Supabase project pause status, `DATABASE_URL` percent-encoding, `?sslmode=require`, and port `5432`.
- **`504` / `429 EXECUTOR_BUSY`:** Inspect query complexity and `ap-northeast-1` latency (`~1.4–2.1s` observed in M12) vs `QUERY_TIMEOUT_MS` / `QUERY_MAX_CONCURRENCY`.

### Phase 5 — Rollback Procedure
- **`[USER AUTHORIZATION REQUIRED]`** **Application rollback on Render:** In Render Dashboard → Events / Deploys, roll back to the previous healthy commit/deploy (preserves env vars).
- **Emergency traffic stop:** Clear/rotate `API_ACCESS_TOKEN` (blocks all `/api/v1/*` callers immediately) or suspend the Render Web Service from the dashboard.
- **Database rollback (if ever needed):** Local PostgreSQL `17.12` (`querymate_db`), local `.env`, and the verified M12 `.dump` backup remain untouched as rollback assets. Note that QueryMate runtime is strictly read-only (`querymate_app`), so normal backend rollback requires zero database rollback.

### Phase 6 — Post-Deployment Monitoring
- Keep external uptime probe pointed at `/health/live` (and a separate lower-frequency alert on `/health` that does not restart the container).
- Periodically review Render `401`/`413`/`429`/`500` structured logs, Supabase connection usage, and Google AI Studio / GCP spend alerts.
- Rotate `API_ACCESS_TOKEN` periodically (update Render + future Next.js BFF together; expect brief `401` window during rotation).

---

## 6. Deployment Security Checklist

| # | Requirement | Status in M13 Stage 5 Spec |
|---|---|---|
| 1 | Uses only `querymate_app` database credentials | **Required in Stage 6** (`DATABASE_URL` from `.env.supabase.app`) |
| 2 | Does **not** use Supabase `service_role` or `postgres` admin credentials | **Enforced in runbook** |
| 3 | Uses TLS (`?sslmode=require` on Session Pooler `:5432`) | **Enforced in runbook** (verified in M12 Stage 5) |
| 4 | High-entropy server-only `API_ACCESS_TOKEN` (`>=32` random printable-ASCII chars) | **Required in Stage 6** (implemented & validated in code) |
| 5 | `API_RATE_LIMIT_ENABLED=true` | **Required in Stage 6** (implemented & tested in code) |
| 6 | Exact `API_CORS_ORIGINS` (or empty behind BFF); no wildcards | **Enforced in code & runbook** (`urlsplit` rejects `*` and wildcard subdomains) |
| 7 | `API_TRUST_PROXY_HEADERS=false` pending live Render proxy verification | **Default `false` & kept `false` in baseline** |
| 8 | Single Uvicorn worker / single Render instance initially | **Enforced in start command** (`no --workers`) |
| 9 | Zero secrets exposed via `NEXT_PUBLIC_*` or browser JS | **Enforced in spec** (BFF planned M14–M15) |
| 10 | Health-check path is `/health/live` | **Enforced in spec** (isolated from DB & Gemini) |
| 11 | Documented rollback path | **Included in Section 5, Phase 5** |
| 12 | `DB_ECHO=false` | **Default `false` & enforced in baseline** |
| 13 | Explicit note: shared demo gate is **not** individual user authentication | **Confirmed** — `API_ACCESS_TOKEN` gates demo access collectively with no per-user identity, RBAC, or per-user quotas. |

---

## 7. Known Limitations & Remaining Blockers Before Public Launch

- **Not blockers for Stage 6 initial deploy:** All code, tests (`543+`), dependency closure (`55` packages), and threat model are verified locally.
- **Must be verified live in Stages 6–8 (Render):**
  1. Linux `cp313` wheel installation for the `12` compiled-extension packages.
  2. POSIX `SIGTERM` graceful shutdown and actual RSS memory footprint.
  3. Live `X-Forwarded-For` header behavior before ever enabling `API_TRUST_PROXY_HEADERS`.
  4. `querymate_app` connectivity, TLS, idle recycle behavior, and secret-free logs.
- **Deferred beyond M13 Stage 5:**
  - M14–M15 Next.js BFF on Vercel (server-side secret holder).
  - Distributed rate limiter (Redis/edge gateway) if scaling beyond 1 instance.
  - Automated dependency CVE scanning (`pip-audit`).
  - Optional server-side public caps on `max_rows` / `timeout_ms` / `refresh` and optional `/docs` disable toggle.
