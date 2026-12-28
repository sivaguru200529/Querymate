# QueryMate — Deployment & CI Guide

> **Security Notice:** QueryMate now includes **opt-in** M13 cloud API security controls (`API_ACCESS_TOKEN` shared demo gate, `API_RATE_LIMIT_ENABLED` process-local rate limiting/auth-failure throttling, and default `64 KB` request-body size limits). They remain **disabled by default** for local development/Docker Compose and do **not** provide individual user accounts/OAuth. For Native Python cloud deployments on Render, see [M13_STAGE5_RENDER_DEPLOYMENT_RUNBOOK.md](M13_STAGE5_RENDER_DEPLOYMENT_RUNBOOK.md) and [M13_STAGE5_ENVIRONMENT_VARIABLE_INVENTORY.md](M13_STAGE5_ENVIRONMENT_VARIABLE_INVENTORY.md).

---

## 1. Architecture

QueryMate runs as two independent, non-root containers on an isolated Docker bridge network (`querymate_net`) connected to an existing PostgreSQL 17 instance and the Google Gemini API.

```mermaid
flowchart LR
    User["User Browser"] -->|"http://127.0.0.1:8501"| FE["Streamlit Frontend\n(Dockerfile.frontend :8501)"]
    FE -->|"http://backend:8000\n(querymate_net)"| BE["FastAPI Backend\n(Dockerfile.backend :8000)"]
    BE -->|"HTTPS"| Gemini["Google Gemini API"]
    BE -->|"postgresql+psycopg\n(querymate_app, read-only)"| PG["PostgreSQL 17\n(External / Host)"]
```

- **Frontend (`frontend`):** Runs Streamlit headless on port `8501`, reads only `QUERYMATE_API_*` environment variables, contains zero `backend.*` imports, and never touches `.env`, `DATABASE_URL`, or `GOOGLE_API_KEY`.
- **Backend (`backend`):** Runs Uvicorn (`backend.main:app`) on port `8000`, validates candidate SQL with SQLGlot, enforces `SET TRANSACTION READ ONLY` + `SET LOCAL` timeouts and `search_path`, masks PII (`email`, `phone`, plus opt-in columns), and returns sanitized `ErrorAPIResponse` payloads with `X-Request-ID`.
- **Database (external):** No PostgreSQL container is bundled automatically in `compose.yaml` because `database/init.sql` initializes tables and seed data only; creating the least-privilege `querymate_app` role and password remains an explicit administrative step (see [README.md](../README.md)).

---

## 2. Prerequisites

- **Docker Desktop** (Windows/macOS) or **Docker Engine** (Linux)
- **Docker Compose v2** (`docker compose`)
- **PostgreSQL 17** initialized with [database/init.sql](../database/init.sql) and a least-privilege read-only `querymate_app` role
- A valid **Google Gemini API key**

---

## 3. Environment Configuration

Copy `.env.example` to `.env` in the repository root and fill in real values privately (`.env` is gitignored and excluded from Docker build contexts by `.dockerignore`).

### Required Backend Variables (supplied via `.env` at runtime)

| Variable | Service | Description |
| :--- | :--- | :--- |
| `DATABASE_URL` | `backend` | `postgresql+psycopg://querymate_app:<password>@<host>:5432/querymate_db` (percent-encode special characters in `<password>`) |
| `GOOGLE_API_KEY` | `backend` | Google Gemini API key |
| `GEMINI_MODEL` | `backend` | Explicit Gemini model identifier (no silent fallback; e.g., `gemini-3.5-flash-lite`) |

### Optional Backend Variables

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `DB_SCHEMA` | `public` | Target PostgreSQL schema |
| `SCHEMA_CACHE_TTL_SECONDS` | `300` | In-memory schema cache TTL (`0` disables caching) |
| `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` | `5` / `5` | SQLAlchemy pool sizing |
| `DB_POOL_TIMEOUT` / `DB_POOL_RECYCLE` | `10` / `1800` | Pool wait timeout and recycle interval (seconds) |
| `DB_CONNECT_TIMEOUT` | `5` | Psycopg connect timeout (seconds) |
| `DB_ECHO` | `false` | SQL logging (keep `false` outside debugging) |
| `LLM_TIMEOUT_SECONDS` | `30.0` | Gemini request timeout |
| `LLM_MAX_OUTPUT_TOKENS` | `2048` | Max Gemini output tokens |
| `LLM_MAX_ATTEMPTS` | `3` | Bounded Google SDK retry attempts |
| `LLM_TEMPERATURE` | `0.0` | Sampling temperature |
| `QUERY_TIMEOUT_MS` | `5000` | Server-side `statement_timeout` (ms) |
| `QUERY_LOCK_TIMEOUT_MS` | `2000` | Server-side `lock_timeout` (ms) |
| `QUERY_IDLE_TX_TIMEOUT_MS` | `10000` | Server-side `idle_in_transaction_session_timeout` (ms) |
| `QUERY_MAX_ROWS` | `100` | Default max returned rows (`1..1000`) |
| `QUERY_FETCH_BATCH_SIZE` | `100` | Server-side cursor batch size |
| `QUERY_MAX_CONCURRENCY` | `4` | Concurrent query semaphore limit |
| `EXPLAIN_MAX_ROWS` | `25` | Max rows sent to Gemini for explanation |
| `EXPLAIN_MAX_CELL_CHARS` | `200` | Max chars per cell sent to Gemini |
| `EXPLAIN_MAX_PAYLOAD_CHARS` | `12000` | Max explanation prompt size |
| `API_CORS_ORIGINS` | `()` | JSON array or comma-separated explicit HTTP(S) origins (wildcards/paths rejected; not needed for Streamlit) |
| `API_ACCESS_TOKEN` | `None` | Optional server-side shared demo Bearer secret (`>=16` printable ASCII chars; required for public demos) |
| `API_RATE_LIMIT_ENABLED` | `false` | Enables process-local per-client rate limiting and auth-failure throttling (`QUERY=10/min`, `SCHEMA=30/min`, `AUTH_FAILURES=10/min`, `MAX_CLIENTS=1000`) |
| `API_TRUST_PROXY_HEADERS` | `false` | Keep `false` until reverse-proxy `X-Forwarded-For` topology is verified live |
| `API_MAX_REQUEST_BODY_BYTES` | `65536` | Strict cap on declared and streamed/chunked HTTP request body bytes (`413`) |

### Optional Frontend Variables

| Variable | Default in Compose | Purpose |
| :--- | :--- | :--- |
| `QUERYMATE_API_BASE_URL` | `http://backend:8000` | Backend base URL (uses Compose service name inside Docker) |
| `QUERYMATE_API_HEALTH_TIMEOUT_SECONDS` | `5.0` | Read timeout for `GET /health` |
| `QUERYMATE_API_SCHEMA_TIMEOUT_SECONDS` | `15.0` | Read timeout for `GET /api/v1/schema` |
| `QUERYMATE_API_QUERY_TIMEOUT_SECONDS` | `90.0` | Read timeout for `POST /api/v1/query` (`5.0..180.0`) |
| `QUERYMATE_HISTORY_MAX_ITEMS` | `20` | Max recent-query entries in session state |

### Safe `.env` Placeholder Example

```dotenv
# Replace placeholders locally. Never commit .env.
DATABASE_URL=postgresql+psycopg://querymate_app:<percent_encoded_password>@host.docker.internal:5432/querymate_db
GOOGLE_API_KEY=<your_google_api_key>
GEMINI_MODEL=gemini-3.5-flash-lite

# Optional overrides
# DB_SCHEMA=public
# SCHEMA_CACHE_TTL_SECONDS=300
# LLM_TIMEOUT_SECONDS=30.0
# LLM_MAX_OUTPUT_TOKENS=2048
# LLM_MAX_ATTEMPTS=3
# LLM_TEMPERATURE=0.0
```

> **Note:** Inside the backend container, `localhost` refers to the container itself — **not** your host machine. Use `host.docker.internal` (Windows/macOS Docker Desktop, and Linux via `extra_hosts: host-gateway` in `compose.yaml`) when PostgreSQL runs on the host.

---

## 4. Docker Build and Run

Run all commands from the repository root:

```powershell
# Validate Compose configuration
docker compose config

# Build backend and frontend images
docker compose build

# Start both services in the background
docker compose up -d

# Check container status and health checks
docker compose ps

# Follow logs (Ctrl+C to stop following)
docker compose logs -f
docker compose logs -f backend
docker compose logs -f frontend

# Rebuild after code or dependency changes
docker compose up -d --build

# Stop and remove containers and network
docker compose down
```

Note: `compose.yaml` binds ports strictly to `127.0.0.1` (`127.0.0.1:8000` and `127.0.0.1:8501`) to avoid unintentionally exposing demo services on LAN interfaces. `Dockerfile.backend` intentionally installs `requirements.txt` and binds port `8000` for local Compose compatibility; Render Native Python deployments use `requirements-backend.txt` and `$PORT` (see [M13_STAGE5_RENDER_DEPLOYMENT_RUNBOOK.md](M13_STAGE5_RENDER_DEPLOYMENT_RUNBOOK.md)).

---

## 5. Accessing QueryMate

- **Streamlit Frontend:** `http://127.0.0.1:8501`
- **FastAPI Backend Base:** `http://127.0.0.1:8000`
- **Liveness Probe (no DB check):** `http://127.0.0.1:8000/health/live`
- **Readiness Probe (DB + redacted LLM config):** `http://127.0.0.1:8000/health`
- **Schema Endpoint:** `http://127.0.0.1:8000/api/v1/schema`
- **Swagger UI:** `http://127.0.0.1:8000/docs`
- **ReDoc:** `http://127.0.0.1:8000/redoc`

---

## 6. External PostgreSQL Configuration

### Host PostgreSQL (Windows Docker Desktop)

1. Ensure the `postgresql-x64-17` service is running.
2. In `.env`, point `DATABASE_URL` to `host.docker.internal:5432`.
3. By default, local PostgreSQL listens on `127.0.0.1` only. Docker Desktop forwards `host.docker.internal` to the host loopback interface in most configurations; if connection is refused, check your PostgreSQL `listen_addresses` and `pg_hba.conf` rules and firewall policy carefully without opening port `5432` to the public internet.

### Linux Docker Engine

`compose.yaml` includes:

```yaml
extra_hosts:
  - "host.docker.internal:host-gateway"
```

Ensure PostgreSQL accepts connections from the Docker bridge subnet (with `scram-sha-256` auth) and firewall rules restrict access to local interfaces only.

### Managed Cloud PostgreSQL (TLS / SSL)

When connecting to a managed PostgreSQL provider (for example, RDS, Neon, or Supabase), append `sslmode=require` (or `sslmode=verify-full` with provider CA bundle) to `DATABASE_URL`:

```dotenv
DATABASE_URL=postgresql+psycopg://querymate_app:<percent_encoded_password>@<db-host>:5432/querymate_db?sslmode=require
```

Always keep `querymate_app` as a `NOSUPERUSER`, `SELECT`-only role.

---

## 7. GitHub Actions CI

The workflow at [.github/workflows/ci.yml](../.github/workflows/ci.yml) runs automatically on:
- Every `push` to `main`
- Every `pull_request` targeting `main`

Checks executed on `ubuntu-latest` with Python `3.13` and pip caching (`permissions: contents: read`, `timeout-minutes: 15`):
1. `pip install -r requirements.txt`
2. `python -m pip check`
3. `python -m compileall -q backend frontend tests`
4. Frontend import-isolation verification (ensures zero `backend.*` imports in `frontend/`)
5. `python -m pytest -m "not integration and not e2e" -q`

**Why live PostgreSQL and Gemini tests are excluded from standard CI:**
Standard CI runs completely offline with zero secrets, zero live PostgreSQL instances, and zero billable Gemini API calls. Live database tests (`-m integration`) and multi-process HTTP tests (`-m e2e`) are run locally against a configured PostgreSQL 17 instance.

---

## 8. Security Considerations

- **Read-only database role:** Always connect with `querymate_app` (`NOSUPERUSER`, `NOCREATEDB`, `NOCREATEROLE`, `SELECT`-only).
- **Defense-in-depth SQL controls:** SQLGlot PostgreSQL AST allowlist/denylist, schema-aware validation, `SET TRANSACTION READ ONLY`, `SET LOCAL` timeouts and `search_path`, and `max_rows` cursor caps remain active in the containerized backend.
- **PII masking:** `email` and `phone` (plus optional caller-specified columns) are masked as `[REDACTED]` in both Gemini explanation inputs and HTTP API `execution.rows`.
- **Runtime secrets & non-root containers:** Both Dockerfiles run as non-root `appuser`, copy only required code, set `no-new-privileges:true`, and exclude `.env` via `.dockerignore`. Secrets are injected strictly at runtime.
- **Public internet exposure guidance:** M13 adds opt-in single-instance protections (`API_ACCESS_TOKEN`, `API_RATE_LIMIT_ENABLED=true`, `API_MAX_REQUEST_BODY_BYTES=65536`, strict `API_CORS_ORIGINS`, `API_TRUST_PROXY_HEADERS=false`). Because `API_ACCESS_TOKEN` is a **shared demo secret** (not per-user auth) and limiters are process-local, keep Render single-instance, never expose `API_ACCESS_TOKEN` to browser JS (`NEXT_PUBLIC_*`), enforce HTTPS/TLS, and monitor Gemini quota/billing alerts. See [M13_STAGE4_SECURITY_THREAT_MODEL.md](M13_STAGE4_SECURITY_THREAT_MODEL.md).
- **Safe server logging:** Unexpected `500` errors log structured `request_id`, `error_type`, method, path, and status code without exception messages, query strings, credentials, or SQL; `querymate.api.security` logs `400`/`401`/`413`/`429` events with a truncated SHA-256 `client_ref` only.

---

## 9. Troubleshooting

| Issue | Likely Cause & Resolution |
| :--- | :--- |
| **Backend `/health` reports `unavailable` (DB connection failed)** | Verify PostgreSQL 17 is running, `DATABASE_URL` uses `postgresql+psycopg://`, special password characters are percent-encoded, and Docker uses `host.docker.internal` instead of `localhost`. Check `docker compose logs backend`. |
| **Invalid Gemini API key (`503 LLM_UNAVAILABLE`)** | Google returned `401`/`403` or `400 API_KEY_INVALID`. Verify `GOOGLE_API_KEY` and explicit `GEMINI_MODEL` in `.env`, then restart (`docker compose up -d`). |
| **Backend container health check failing** | Run `docker compose logs backend` and confirm `uvicorn backend.main:app` started cleanly and port `8000` is reachable inside the container (`http://127.0.0.1:8000/health/live`). |
| **Frontend shows Backend API `Offline`** | Ensure `backend` is `healthy` in `docker compose ps`, verify `QUERYMATE_API_BASE_URL=http://backend:8000` (not `localhost`), and inspect `docker compose logs frontend`. |
| **Port `8000` or `8501` already in use** | Stop any local `uvicorn` / `streamlit` process using that port before running `docker compose up -d`, or adjust the host-side port binding in `compose.yaml`. |
| **Docker build fails** | Ensure Docker Desktop / Engine is running and has internet access to pull `python:3.13-slim` and PyPI wheels; verify `.env` exists before `docker compose up -d` (`env_file` has `required: true`). |
