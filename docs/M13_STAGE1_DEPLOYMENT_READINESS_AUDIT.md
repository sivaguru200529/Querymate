# QueryMate — M13 Stage 1: Render FastAPI Deployment Readiness Audit

> **Audit mode:** Strictly read-only inspection (no application code, dependencies, `.env*` files, database objects, Supabase settings, Render services, or Git history modified).
>
> **Target commit audited:** `26178c63f86083d4ab8100dca23a53c3a5397eb5` (`docs(m12): document Supabase migration and verification`)
>
> **Target architecture:** Next.js on Vercel (M14–M15) → Existing FastAPI backend on Render (M13) → Supabase PostgreSQL `querymate_app` (M12 DONE) + Google Gemini API (server-side)

---

## 1. Executive Summary

QueryMate's existing FastAPI backend (`backend.main:app`) is **architecturally ready for Render Web Service deployment** with minimal preparation — it is stateless, uses zero local filesystem writes, initializes PostgreSQL and Gemini lazily, enforces strong defense-in-depth SQL/PII/error controls, and has already been verified live against Supabase PostgreSQL 17.12 (`querymate_app` over Session Pooler `:5432`) in M12.

**Verdict: Conditional GO for M13 Stages 2–3 (Preparation), NO-GO for unrestricted public internet launch until access protection is addressed.**

Key evidence-backed gaps before first public Render deployment:
1. **Unauthenticated & un-rate-limited public API (`HIGH`):** `POST /api/v1/query` and `GET /api/v1/schema` have zero authentication and zero rate limiting — direct public exposure risks billable Gemini API abuse and database pool exhaustion.
2. **Oversized dependency manifest (`MEDIUM`):** `requirements.txt` installs `86` packages; tracing `backend/` runtime roots yields **`55` required packages** (`31` excluded frontend/test/LangGraph packages such as `streamlit`, `pandas`, `pyarrow`, `numpy`, `pillow`, `pytest`, `langgraph*`). A lean `requirements-backend.txt` is recommended for low-memory Render builds/runtime.
3. **`API_CORS_ORIGINS` strict JSON parsing (`MEDIUM`):** Setting `API_CORS_ORIGINS=https://app.vercel.app` (plain string instead of JSON array `["https://app.vercel.app"]`) raises `SettingsError` at startup. Also `CORSMiddleware` currently omits `Authorization` in `allow_headers`.
4. **No HTTP request-body-size middleware (`MEDIUM`):** Pydantic bounds field lengths, but no ASGI `Content-Length` cap rejects oversized payloads before JSON parsing.
5. **Minor cloud-readiness items (`LOW`):** `Dockerfile.backend` hardcodes `--port 8000` (relevant only if Docker-deployed on Render; native Python start command uses `$PORT`), error strings cite `"local .env file"` / `"local postgresql-x64-17 service"`, and `DB_POOL_SIZE=5` + `DB_MAX_OVERFLOW=5` should be tuned downward via env vars (`2`–`3` / `2`).

---

## 2. Repository & Git Audit

| Field | Verified Value |
| :--- | :--- |
| Branch | `main` (`Your branch is up to date with 'origin/main'.`) |
| `HEAD` | `26178c63f86083d4ab8100dca23a53c3a5397eb5` (**exact match**) |
| Remote `origin` | `https://github.com/sivaguru200529/Querymate.git` |
| Working tree | Clean (`nothing to commit, working tree clean`) |
| Recent commits | `26178c6` (M12) · `74f671e` (M11) · `efbf11b` (M10) · `ce1bd06` (README) · `fdf9ef9` (M9) |
| Env file ignores | `.gitignore:2:.env` (`.env`), `.gitignore:3:.env.*` (`.env.supabase`, `.env.supabase.app`) |
| Tracked `.env*` | `.env.example` only |

### Relevant Repository Structure
- `backend/` (`28` `.py` files): `main.py`, `config.py`, `database.py`, `api/{dependencies,errors}.py`, `api/routes/{health,schema,query}.py`, `models/{api,llm,nl2sql,query_execution,schema,sql_validation}.py`, `services/{gemini_service,nl2sql_prompts,nl2sql_service,query_executor,result_explainer,schema_introspector,schema_serializer,sql_validator,_sql_schema_resolver}.py`
- `frontend/` (`16` `.py` files): Preserved Streamlit reference UI (independent, zero `backend.*` imports)
- `tests/` (`28` test modules + `__init__.py` + `conftest.py`)
- `database/`: `init.sql` (idempotent local/baseline DDL + 146 seed rows)
- `docs/` (`10` files pre-M13): `API_CONTRACT.md`, `CLOUD_ARCHITECTURE.md`, `CLOUD_DEPLOYMENT_PLAN.md`, `DEPLOYMENT.md`, `M11_REPOSITORY_AUDIT.md`, `M12_MIGRATION_DESIGN.md`, `M12_SECURITY_DESIGN.md`, `M12_STAGE4_EXECUTION_REPORT.md`, `M12_VERIFICATION_PLAN.md`, `MILESTONE_TRACKER.md`
- Root / CI / Docker: `.dockerignore`, `.env.example`, `.github/workflows/ci.yml`, `.gitignore`, `compose.yaml`, `Dockerfile.backend`, `Dockerfile.frontend`, `pytest.ini`, `README.md`, `requirements.txt`, `requirements-frontend.txt`

---

## 3. FastAPI Application Audit

Verified from [backend/main.py](../backend/main.py), [backend/api/dependencies.py](../backend/api/dependencies.py), [backend/api/errors.py](../backend/api/errors.py), and `backend/api/routes/*.py`:

- **Entry point:** `backend.main:app` (`app = create_app()` in `backend/main.py`). Confirmed unchanged.
- **Router registration & prefixes:**
  - `GET /health/live` (`health_router`, no prefix) — zero DB/LLM I/O, returns `{"status": "ok"}`.
  - `GET /health` (`health_router`, no prefix) — DB probe + redacted LLM config (`200 ok/degraded`, `503 unavailable`).
  - `GET /api/v1/schema` (`schema_router`, prefix `/api/v1`) — sanitized structural metadata (`schema_name?`, `refresh?`).
  - `POST /api/v1/query` (`query_router`, prefix `/api/v1`) — full M3 → M5 → M6 → M7 → PII-masked `APIExecutionPayload` → optional `ResultExplainer`.
- **OpenAPI:** `OpenAPI 3.1.0` (`QueryMate API v0.1.0`), `/docs`, `/redoc`, `/openapi.json` enabled by default.
- **Middleware:** `RequestIDMiddleware` (outermost, strictly validates `^[A-Za-z0-9._-]{1,128}$` or generates `req_<hex>`) + optional `CORSMiddleware` (only added when `API_CORS_ORIGINS` is non-empty).
- **Exception handling:** Centralized sanitized `ErrorAPIResponse` envelope, secret/URL scrubbing, zero rejected SQL echoed, structured secret-free `500` logging on `querymate.api.errors` (`request_id`, `error_type`, `http_method`, `path`, `status_code` only).
- **Lifespan & DI:** `AppServices` initializes `Engine`, `SchemaIntrospector`, `GeminiService`, `NL2SQLService`, `SQLValidator`, `QueryExecutor`, and `ResultExplainer` lazily on demand and calls `services.shutdown()` (`clear_cache()` + `dispose_engine()`) cleanly on shutdown.
- **Zero hardcoded localhost / `127.0.0.1` / `print(` / `C:\` paths** anywhere in `backend/` (confirmed via `git grep`).
- **`PORT` handling:** Not read inside Python (standard for ASGI apps).
  - *Native Python Render start command (supported today with zero code changes):* `python -m uvicorn backend.main:app --host 0.0.0.0 --port $PORT`
  - *Local command:* `uvicorn backend.main:app --host 0.0.0.0 --port 8000` (works cleanly)
  - *`Dockerfile.backend`:* Currently hardcodes `--port 8000` (must switch to `${PORT:-8000}` in M13 Stage 3 only if deploying via Docker on Render).

---

## 4. Python Version & Dependency Audit

- **Local Python version:** `3.13.5` (matches CI `python-version: "3.13"` and `Dockerfile.backend` `python:3.13-slim`). No `.python-version` or `runtime.txt` exists yet (add `PYTHON_VERSION` env var on Render or `.python-version` in Stage 2).
- **Manifest:** `requirements.txt` (`86` fully pinned packages `==`; no `pyproject.toml`).
- **Key installed versions:** `fastapi==0.168.1`, `uvicorn==0.57.0`, `starlette==1.10.0`, `SQLAlchemy==2.1.10`, `psycopg==3.3.10`, `psycopg-binary==3.3.10`, `sqlglot==30.40.0`, `pydantic==2.14.4`, `pydantic-settings==2.16.4`, `python-dotenv==1.2.4`, `langchain==1.7.0`, `langchain-core==1.9.5`, `langchain-google-genai==4.6.0`, `google-genai==3.10.0`, `httpx==0.29.0`, `httpx2==2.18.1`, `tenacity==9.1.4`, `streamlit==1.68.0`, `pandas==3.1.2`, `pyarrow==26.0.1`, `pytest==9.2.0`, `colorama==0.4.6`, `tzdata==2026.6`, `pywin32` (`NOT_INSTALLED`).
- **Backend runtime transitive closure:** **`55` packages** needed vs. **`31` excluded** (`Jinja2`, `MarkupSafe`, `Pygments`, `altair`, `attrs`, `colorama`, `iniconfig`, `itsdangerous`, `jsonschema`, `jsonschema-specifications`, `langchain`, `langgraph`, `langgraph-checkpoint`, `langgraph-prebuilt`, `langgraph-sdk`, `narwhals`, `numpy`, `ormsgpack`, `pandas`, `pillow`, `pluggy`, `protobuf`, `pyarrow`, `pydeck`, `pytest`, `python-dateutil`, `python-multipart`, `referencing`, `rpds-py`, `streamlit`, `watchdog`).
  - *Verified finding:* All backend runtime dependencies are declared in `requirements.txt` and pinned with `==`. Zero Windows-only hard dependencies (`pywin32` absent; `psycopg-binary` ships Linux manylinux wheels; `colorama` is not even in the backend closure).
  - *Recommendation:* Add pinned `requirements-backend.txt` (`55` packages) in M13 Stage 3 to speed builds and reduce RAM pressure on Render, while keeping `requirements.txt` intact for local dev/CI.

---

## 5. Environment Configuration Audit

Verified directly in [backend/config.py](../backend/config.py) (`Settings`, `extra="ignore"`):

- **Missing `.env` behavior verified offline:** `Settings(_env_file="nonexistent.env")` succeeds cleanly and falls back to OS environment variables and safe defaults (`database_url=None`, `db_schema="public"`, `query_timeout_ms=5000`).
- **Safe failure verified offline:** `get_validated_database_url()` raises `DatabaseConfigError`, `get_validated_google_api_key()` and `get_validated_gemini_model()` raise `LLMConfigError` — zero silent model fallback, zero secret material in messages.
- **Cloud URL acceptance verified offline:** `DATABASE_URL` accepts `postgresql+psycopg://querymate_app.<ref>:<pw>@<pooler>:5432/postgres?sslmode=require` and `get_safe_database_target()` redacts passwords cleanly.
- **`.env.supabase.app` presence check (contents NOT read):** Present (`198` bytes), ignored by `.gitignore:3:.env.*`. Compatible with Render env var `DATABASE_URL` using `querymate_app` (never `postgres` admin!).

| Variable | Required? | Current Source / Default | Production Recommendation (Render) |
| :--- | :---: | :--- | :--- |
| `DATABASE_URL` | **Yes** | `None` (`SecretStr`, `.env`/env) | Set privately in Render to `querymate_app` Session Pooler URI (`:5432`, `?sslmode=require`) — never admin role |
| `GOOGLE_API_KEY` | **Yes** | `None` (`SecretStr`, `.env`/env) | Set privately in Render; never expose to frontend |
| `GEMINI_MODEL` | **Yes** | `None` (no fallback) | Set explicitly (e.g. `gemini-3.5-flash-lite`) |
| `DB_SCHEMA` | No | `"public"` | `"public"` |
| `SCHEMA_CACHE_TTL_SECONDS` | No | `300` (`>=0`) | `300` |
| `DB_POOL_SIZE` | No | `5` (`1..50`) | Lower to **`2`** or **`3`** for small Render instance + Supabase pooler |
| `DB_MAX_OVERFLOW` | No | `5` (`0..50`) | Lower to **`2`** |
| `DB_POOL_TIMEOUT` | No | `10` (`1..120`) | `10` |
| `DB_POOL_RECYCLE` | No | `1800` (`>=60`) | `300`–`600` (avoids stale idle pooler sockets) |
| `DB_CONNECT_TIMEOUT` | No | `5` (`1..60`) | Raise to **`10`** for cross-region TLS (`ap-northeast-1`) |
| `DB_ECHO` | No | `false` | **Must stay `false`** (prevents SQL logging) |
| `LLM_TIMEOUT_SECONDS` | No | `30.0` (`0<x<=300`) | `30.0` |
| `LLM_MAX_OUTPUT_TOKENS` | No | `2048` (`1..65536`) | `2048` |
| `LLM_MAX_ATTEMPTS` | No | `3` (`1..6`) | `3` (or `2` to tighten latency/cost) |
| `LLM_TEMPERATURE` | No | `0.0` (`0..2`) | `0.0` |
| `QUERY_TIMEOUT_MS` | No | `5000` (`100..30000`) | `5000` |
| `QUERY_LOCK_TIMEOUT_MS` | No | `2000` (`100..30000`) | `2000` |
| `QUERY_IDLE_TX_TIMEOUT_MS` | No | `10000` (`500..60000`) | `10000` |
| `QUERY_MAX_ROWS` | No | `100` (`1..1000`) | `100` |
| `QUERY_FETCH_BATCH_SIZE` | No | `100` (`1..1000`) | `100` |
| `QUERY_MAX_CONCURRENCY` | No | `4` (`1..50`) | **`2`–`3`** (aligned with reduced pool size) |
| `EXPLAIN_MAX_ROWS` | No | `25` (`1..200`) | `25` |
| `EXPLAIN_MAX_CELL_CHARS` | No | `200` (`20..2000`) | `200` |
| `EXPLAIN_MAX_PAYLOAD_CHARS` | No | `12000` (`500..100000`) | `12000` |
| `API_CORS_ORIGINS` | Conditional | `()` (empty tuple) | **JSON array format only**, e.g. `["https://<app>.vercel.app"]` (empty if using Next.js BFF proxy) |

*(Note: `MAX_ROWS` and `CORS_ALLOWED_ORIGINS` do **not** exist in the codebase — actual names are `QUERY_MAX_ROWS` and `API_CORS_ORIGINS`.)*

- **Secret leak check:** `DB_ECHO` defaults to `false`; no prompts, generated SQL, API keys, or connection strings are logged anywhere in `backend/` (`backend/api/errors.py:345` is the only logger).

---

## 6. Database Connectivity & Pooling Audit

Verified from [backend/database.py](../backend/database.py), [backend/services/query_executor.py](../backend/services/query_executor.py), and M12 Stage 5 live evidence:

- **Engine & pooling:** `create_db_engine()` uses `pool_size=5`, `max_overflow=5`, `pool_timeout=10`, `pool_recycle=1800`, `pool_pre_ping=True`, `connect_args={"connect_timeout": 5}`.
- **Session & transaction lifecycle:** `QueryExecutor` opens a connection, begins an explicit transaction, runs `SET TRANSACTION READ ONLY` + `SET LOCAL statement_timeout / lock_timeout / idle_in_transaction_session_timeout / search_path`, streams rows via `stream_results=True` + `fetchmany(max_rows + 1)`, closes cursor and rolls back in `finally`, and releases the `BoundedSemaphore` in outer `finally`.
- **Supabase Session Pooler compatibility (proven in M12 Stage 5):**
  - `querymate_app` authenticates cleanly with `sslmode=require` (`libpq_ssl_in_use=true`).
  - `prepare_threshold=None` is **NOT** required on Session Pooler (`:5432`).
  - Server-side streaming cursors (`stream_results=True`) truncated `order_items` at `10` rows cleanly with zero `SET LOCAL` leakage.
  - Pool returned to `0` checked-out connections cleanly.
- **Startup & outage resilience:** Lazy engine initialization means the app boots and serves `/health/live` even when Supabase is paused or temporarily unreachable; `/health` returns `503` safely without leaking credentials.
- **Cloud-tuning recommendation:** Set `DB_POOL_SIZE=2`, `DB_MAX_OVERFLOW=2`, `DB_POOL_RECYCLE=300`–`600`, `DB_CONNECT_TIMEOUT=10`, `QUERY_MAX_CONCURRENCY=2`–`3` via Render env vars to stay well within small Render RAM and Supabase's `60`-connection ceiling. Note `ap-northeast-1` latency observed in M12 was ~`1.4–2.1s` per query.

---

## 7. API Security Audit

### Direct Answers to Public-Deployment Questions
1. **Can an unauthenticated internet user access `/api/v1/query`?** **Yes.**
2. **Is any authentication mechanism implemented?** **No.**
3. **Is rate limiting implemented?** **No.**
4. **Can users trigger excessive Gemini API usage?** **Yes** (repeated calls to `POST /api/v1/query` trigger 1–2 Gemini calls each).
5. **Can users submit expensive DB queries repeatedly?** **Partially bounded** (`BoundedSemaphore`, `5s` default timeout, `100` default rows, AST complexity limits), **but** callers can set `max_rows=1000`, `timeout_ms=30000`, `force_schema_refresh=true`, and call `/api/v1/schema?refresh=true` repeatedly without throttling.
6. **Can database errors expose internal info?** **No** — scrubbed via `sanitize_error_message` / `sanitize_api_error_message` and mapped to safe `SQLSTATE` codes.
7. **Are prompts or generated SQL logged?** **No** (zero prompt/SQL logging in `backend/`).
8. **Can env vars or secrets leak through diagnostics?** **No** — `/health` omits host/port/user/password/version; `500` logs omit exception messages, query strings, and tracebacks; `422` omits raw rejected SQL and input values.
9. **Are there HTTP request-body-size limits?** **No** explicit `Content-Length` / body-size middleware (Pydantic validates field bounds only after JSON parsing).
10. **Is CORS configured safely?** **Yes** — disabled by default, rejects `*`, enforces explicit HTTP(S) allowlist (requires JSON array format; omits `Authorization` header currently).

### Classified Findings

| ID | Severity | File / Config | Evidence | Impact | Recommended Remediation |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **F-01** | **HIGH** | `backend/api/routes/query.py`, `schema.py` | No auth dependency or middleware | Unrestricted public access to query/schema endpoints and Gemini billing | Add API/demo access gate or route exclusively via authenticated Next.js BFF before public launch (M13 Stage 4 / M14) |
| **F-02** | **HIGH** | `backend/main.py`, `query.py` | No rate-limiting middleware | Gemini quota exhaustion & DB pool saturation via scripted abuse | Add per-IP/per-session rate limiting at proxy/BFF/middleware (M13 Stage 4) |
| **F-03** | **MEDIUM** | `backend/models/api.py`, `schema.py` | Callers control `force_schema_refresh`, `max_rows<=1000`, `timeout_ms<=30000`, `?refresh=true` | Cost & load amplification without auth/rate limiting | Pair with F-01/F-02; consider optional server-enforced public caps |
| **F-04** | **MEDIUM** | `backend/main.py` | No ASGI `Content-Length` / max-body-size middleware | Oversized JSON bodies buffered before Pydantic validation | Add small max-body middleware (e.g., 64 KB limit on `/api/v1/query`) in M13 Stage 4 |
| **F-05** | **MEDIUM** | `backend/config.py`, `main.py` | `API_CORS_ORIGINS` rejects non-JSON strings with `SettingsError`; `allow_headers` omits `Authorization` | Misconfiguration crashes boot; future Bearer auth preflight would fail | Document JSON format clearly; add `"Authorization"` only if auth is added |
| **F-06** | **MEDIUM** | `requirements.txt`, `.github/workflows/ci.yml` | `86` packages (31 unused by backend); no dependency vulnerability scan in CI | Slower/heavier Render builds; undetected CVEs | Add lean `requirements-backend.txt` (M13 Stage 3) + optional `pip-audit` |
| **F-07** | **LOW** | `backend/api/routes/health.py`, `main.py` | `/health` exposes DB name, model ID, LLM config bounds; `/docs`, `/redoc`, `/openapi.json` public | Minor information disclosure | Acceptable for demo; optionally toggle docs off via env var if desired |
| **F-08** | **LOW** | `backend/models/api.py` | `GET /api/v1/schema` exposes `check_constraints` (`sqltext`) | Structural metadata disclosure if unauthenticated | Mitigated once F-01 is enforced |
| **F-09** | **LOW** | `backend/config.py:104`, `backend/database.py:85,102` | Error text says `"local .env file"` / `"local postgresql-x64-17 service"` | Misleading diagnostics on Render | Generalize wording in M13 Stage 2 |
| **F-10** | **LOW** | `backend/services/query_executor.py` | Process-local `BoundedSemaphore` | Not shared across multiple Render instances | Safe for single-instance deploy; document constraint |

*(Existing M1–M12 strengths verified intact: SQLGlot AST allowlist/denylist, schema-aware checks, `SET TRANSACTION READ ONLY`, `SET LOCAL` timeouts/`search_path`, bounded cursor fetch, `querymate_app` `SELECT`-only role + RLS, `[REDACTED]` PII masking, `X-Request-ID`, secret scrubbing.)*

---

## 8. Render Deployment Compatibility

| Requirement | Status | Evidence |
| :--- | :--- | :--- |
| Service type | **Web Service** | FastAPI HTTP ASGI server |
| Dynamic `PORT` | **Supported (native Python)** | `python -m uvicorn backend.main:app --host 0.0.0.0 --port $PORT` (`Dockerfile.backend` hardcodes `--port 8000` — adjust only if Docker-deployed) |
| Python runtime spec | **Supported** | Pin `PYTHON_VERSION=3.13.5` in Render or add `.python-version` |
| Reproducible deps | **Supported** | Fully pinned `==` manifest (`requirements-backend.txt` recommended) |
| Persistent filesystem | **Not required** | Zero runtime file writes; only optional `.env` read (`Path` in `config.py`) |
| Local DB dependency at boot | **None** | Lazy engine creation; `/health/live` needs zero DB |
| Background workers | **None** | Pure request/response stateless API |
| Best health-check path | **`/health/live`** | Zero DB/LLM I/O; avoids restart loops if Supabase pauses |
| Low-resource suitability | **Good (with lean manifest)** | Dropping 31 unused packages helps fit comfortably in 512 MB RAM; cold starts (~30–60s on free tier if chosen) require generous client timeouts |

---

## 9. CORS & Future Next.js (Vercel) Integration

- **Backend supports configurable CORS today** via `API_CORS_ORIGINS` (JSON array, wildcard `*` forbidden, `allow_credentials=True`, `GET`/`POST`/`OPTIONS`, `Content-Type` + `X-Request-ID`).
- **Recommended approach (M14–M15): Next.js BFF Route Handlers on Vercel**
  - Browser calls same-origin `/api/*` on Vercel; server-side Next.js handlers call Render using server-only `QUERYMATE_BACKEND_URL` (no `NEXT_PUBLIC_` prefix).
  - Avoids dynamic Vercel **Preview** deployment CORS churn, keeps the Render URL and any optional shared demo secret server-side, and allows `API_CORS_ORIGINS` to remain empty (`[]`) in production unless direct browser calls are needed.
  - Fallback (Option 1 — direct browser calls): set `API_CORS_ORIGINS=["https://<prod-domain>.vercel.app"]` explicitly (keep localhost dev origins separate).

---

## 10. Testing & CI/CD Audit

- **Existing suite (`pytest.ini` + `tests/conftest.py`):** `506` total tests across `28` modules — `425` `unit` (offline, zero DB/Gemini), `80` `integration` (local PG 17), `1` `e2e` (local Uvicorn + PG 17).
- **CI (`.github/workflows/ci.yml`):** Triggers on `push`/`pull_request` to `main`, `ubuntu-latest`, Python `3.13`, `permissions: contents: read`, runs `pip check`, `compileall`, frontend import isolation, and `pytest -m "not integration and not e2e" -q` with **zero secrets, zero DB, zero Gemini**. Verified green remotely in M10 (`Run #1`, `56s`).
- **Render deployment safety:** Offline CI tests need zero Supabase credentials. Never point `integration`/`e2e` suites at Supabase.
- **Missing deployment-specific checks (add in M13 Stage 5 / Stage 8):** Production-mode `uvicorn --port` startup check, body-size / auth / rate-limit unit tests (if implemented in Stage 4), `requirements-backend.txt` install + offline unit test smoke check, and live Render smoke test script (read-only + redacted).

---

## 11. Recommended Deployment Strategy

| Setting | Value | Ownership |
| :--- | :--- | :--- |
| Service Type | Render **Web Service** (Python 3 native, single instance) | Render Dashboard |
| Repository / Branch | `https://github.com/sivaguru200529/Querymate` · `main` | Already supported |
| Root Directory | `.` (repository root) | Already supported |
| Python Version | `PYTHON_VERSION=3.13.5` (or `.python-version`) | Stage 2 / Render Dashboard |
| Build Command | `pip install -r requirements-backend.txt` *(after Stage 3)* | Code change (new file) + Dashboard |
| Start Command | `python -m uvicorn backend.main:app --host 0.0.0.0 --port $PORT` | Already supported |
| Health Check Path | `/health/live` | Already supported |
| Database URL | `DATABASE_URL` = `querymate_app` Session Pooler URI (`:5432`, `?sslmode=require`) | Render secret env var (M12 done) |
| Gemini Config | `GOOGLE_API_KEY`, `GEMINI_MODEL=gemini-3.5-flash-lite` | Render secret env var |
| Tuning Vars | `DB_POOL_SIZE=2`, `DB_MAX_OVERFLOW=2`, `DB_POOL_RECYCLE=300`, `DB_CONNECT_TIMEOUT=10`, `QUERY_MAX_CONCURRENCY=2` | Render Dashboard |
| CORS | `[]` (if Next.js BFF) or `["https://<vercel-domain>"]` | Render Dashboard |
| Logging / Monitoring | Render logs (already secret-free `500` structured logs) + separate readiness monitor on `/health` | Render Dashboard |
| Rollback | Re-deploy previous Render commit; local PG 17 + M12 backup archive remain intact | Operational |

---

## 12. Summary of Findings by Severity

- **Critical (`0`):** None.
- **High (`2`):** `F-01` (no authentication), `F-02` (no rate limiting).
- **Medium (`4`):** `F-03` (unauthenticated cost/load params), `F-04` (no request body-size limit), `F-05` (`API_CORS_ORIGINS` strict JSON + missing `Authorization` header), `F-06` (heavy `requirements.txt` + no vuln scan).
- **Low (`4`):** `F-07` (`/health` & `/docs` public metadata), `F-08` (public schema `check_constraints`), `F-09` (local-dev error text), `F-10` (process-local semaphore).

---

## 13. Proposed M13 Implementation Roadmap

| Stage | Objective | Files Likely to Change | Prerequisites | Verification Criteria | Key Risks | Approval Gate |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Stage 1** | Deployment readiness audit *(done)* | `docs/M13_STAGE1_DEPLOYMENT_READINESS_AUDIT.md` | M12 done | Report delivered, clean Git | — | User approves Stage 2 |
| **Stage 2** | Configuration & runtime preparation | Optional `.python-version`, cloud-neutral error text in `backend/config.py` & `backend/database.py`, matching unit tests | Stage 1 approved | Full local pytest + `compileall` + `pip check` pass | Breaking existing error-text assertions | User approves Stage 3 |
| **Stage 3** | Production dependency & startup preparation | New `requirements-backend.txt` (`55` pinned packages); optionally `Dockerfile.backend` (`${PORT:-8000}`), `render.yaml` (no secrets), CI check | Stage 2 approved | Clean venv install from `requirements-backend.txt` boots `backend.main:app` + passes `pip check` | Missing transitive package | User approves Stage 4 |
| **Stage 4** | Deployment security hardening *(scope decision required)* | Optional demo access guard / API key auth, rate limiting, max-body middleware (`backend/main.py`, `backend/config.py`, `backend/api/`), unit tests | User picks auth/rate-limit design | Unit tests pass; `401`/`429`/`413` verified; existing M10 tests preserved | Blocking BFF or legitimate demo traffic | User approves Stage 5 |
| **Stage 5** | Local production-mode testing | None (or test helper script) | Stage 4 approved | Boot with `requirements-backend.txt`, missing `.env`, `PORT=8080`, `querymate_app` Supabase URL; probe `/health/live`, `/health`, `/api/v1/schema` | Accidentally modifying local `.env` | User approves Stage 6 |
| **Stage 6** | Render service configuration | None (Dashboard / private secrets) | Stage 5 approved; Render account ready | Service created, env vars set privately, `/health/live` configured | Plain-string `API_CORS_ORIGINS` mistake; wrong DB role | User approves Stage 7 |
| **Stage 7** | First cloud deployment | None | Stage 6 done | Build succeeds, service boots healthy, logs clean of secrets | Cold-start / OOM on 512 MB tier | User approves Stage 8 |
| **Stage 8** | Production smoke tests & verification | `docs/M13_DEPLOYMENT_REPORT.md` | Stage 7 live | HTTPS `/health/live`, `/health`, `/api/v1/schema`, 1 benign + 1 rejected query, PII mask, `401`/`429` if enabled; zero secrets in logs | Gemini quota hit during smoke tests | Final M13 approval |

---

## 14. Final Go / No-Go Assessment

- **M13 Stage 2–3 Preparation:** **GO** — codebase is clean, stateless, well-tested, and already proven on Supabase `querymate_app`.
- **Private / Controlled Render Deployment (Stage 7):** **GO** once Stage 2–5 pass and `DATABASE_URL` uses `querymate_app` (never `postgres` admin).
- **Unrestricted Public Launch:** **NO-GO** until `F-01` (auth / BFF access gate) and `F-02` (rate limiting) are implemented or enforced at an edge/gateway layer.

### Safety Confirmation
- No application, dependency, `.env*`, database, Supabase, or Render changes occurred.
- Zero secrets, connection URIs, or personal file paths included.
- Only permitted new file created: `docs/M13_STAGE1_DEPLOYMENT_READINESS_AUDIT.md` (untracked; nothing staged, committed, or pushed).
