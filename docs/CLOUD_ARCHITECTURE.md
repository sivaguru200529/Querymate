# QueryMate — Cloud Architecture Design (M11)

> **Status:** Design document only (M11). No Supabase, Render, or Vercel resources have been created or configured. Existing FastAPI backend and Streamlit reference UI remain untouched.

---

## 1. Target Topology

```mermaid
flowchart LR
    Browser["User Browser"] -->|"HTTPS"| Vercel["Next.js + React + TypeScript + Tailwind\n(Vercel — web/)"]
    Vercel -->|"HTTPS JSON + CORS\n(X-Request-ID)"| Render["Existing FastAPI Backend\n(Render — Python 3.13 / backend.main:app)"]
    Render -->|"HTTPS (server-side key)"| Gemini["Google Gemini API"]
    Render -->|"postgresql+psycopg (TLS)\nSession Pooler :5432\nread-only querymate_app"| Supabase["Supabase PostgreSQL\n(Data API disabled / RLS locked)"]
    Streamlit["Preserved Streamlit UI\n(frontend/ — local reference & fallback)"] -.->|"HTTP (local / optional)"| Render
```

### Design Principles
- **Reuse existing FastAPI backend:** No rewrite of M3–M8 logic; deploy `backend.main:app` with minimal cloud-readiness adjustments (see Section 6).
- **Preserve Streamlit reference UI:** Keep `frontend/` intact as a local fallback and contract reference.
- **Zero secrets in the browser:** `DATABASE_URL` and `GOOGLE_API_KEY` stay strictly on Render. The Next.js frontend receives only the backend base URL (or server-side proxy target).
- **Defense-in-depth preserved:** SQLGlot AST allowlist, schema-aware validation, `SET TRANSACTION READ ONLY`, `SET LOCAL` timeouts/`search_path`, bounded cursor fetch, `querymate_app` least-privilege role, and `[REDACTED]` PII masking remain active.

---

## 2. Repository Layout (Proposed for M14+)

```text
QueryMate/
├── backend/                  # Existing FastAPI API (Render service)
├── frontend/                 # Existing Streamlit reference UI (preserved)
├── web/                      # PROPOSED (M14): Next.js + React + TypeScript + Tailwind (Vercel Root Directory)
├── database/
│   └── init.sql              # Existing idempotent schema + sample data
├── tests/                    # Existing M1–M10 pytest suite (506 tests)
├── docs/                     # M10 + M11 documentation
├── .github/workflows/ci.yml  # Existing offline backend/frontend CI (extend with web/ job in M14/M16)
├── Dockerfile.backend        # Existing container build (adjust PORT handling for Render in M13 if Docker-deployed)
├── Dockerfile.frontend       # Existing Streamlit container (preserved)
├── compose.yaml              # Existing local demo Compose stack (preserved)
├── requirements.txt          # Existing full dev/CI dependencies (preserved)
├── requirements-frontend.txt # Existing Streamlit runtime deps (preserved)
└── requirements-backend.txt  # PROPOSED (M13): lean backend-only runtime deps for Render 512 MB RAM
```

The existing repository layout cleanly supports adding `web/` as an independent package without disturbing `backend/`, `frontend/`, `tests/`, or existing Dockerfiles.

---

## 3. Component Configurations

### 3.1 Database — Supabase PostgreSQL (M12)

- **Critical compatibility finding (confirmed from `backend/database.py` and `backend/services/query_executor.py`):**
  - `query_executor.py` uses `stream_results=True` (PostgreSQL server-side named cursor), `SET TRANSACTION READ ONLY`, and `SET LOCAL statement_timeout / lock_timeout / idle_in_transaction_session_timeout / search_path`.
  - `backend/database.py` does **not** pass `prepare_threshold=None` in `connect_args`.
  - Therefore:
    - **Transaction pooler (Supavisor port `6543`)** is **INCOMPATIBLE** with current code (breaks prepared statements and server-side cursors across pooled transactions).
    - **Direct connection (`db.<ref>.supabase.co:5432`)** is **IPv6-only** on default Supabase projects (unless paying for the IPv4 add-on) — may fail on IPv4-only networks/runners.
    - **RECOMMENDED: Supavisor Session Pooler (`<region>.pooler.supabase.com:5432`)** — IPv4 + IPv6 compatible, supports prepared statements, server-side named cursors, and transaction-scoped `SET LOCAL`.
- **SSL/TLS:** Append `?sslmode=require` (or `verify-full` with Supabase CA certificate bundle for stricter verification in M12/M16) to `DATABASE_URL`.
- **Database role & Data API hardening:**
  - Create dedicated least-privilege role `querymate_app` (`LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION`, `CONNECT`, `USAGE` on `public`, `SELECT`-only on the 4 tables, no `INSERT`/`UPDATE`/`DELETE`/`CREATE`).
  - Verify whether Supabase Session pooler accepts custom login roles (`querymate_app.<project-ref>`) in M12 before finalizing — Supavisor formats pooled usernames as `<role>.<project-ref>`.
  - **Disable Supabase Data API** (Project Settings → Data API) because QueryMate connects solely via PostgreSQL from FastAPI. Also enable RLS (with no `anon`/`authenticated` policies) or revoke default grants from `anon`/`authenticated` on all 4 `public` tables so Supabase Security Advisor (`0013_rls_disabled_in_public`) stays clean.
- **Pool sizing recommendation:** Reduce `DB_POOL_SIZE` (e.g., `2`–`3`) and `DB_MAX_OVERFLOW` (e.g., `2`) via env vars on Render free tier + Supabase Nano compute so connections never exhaust Supabase's pooler cap.
- **Free-tier limitations:**
  - Supabase free tier uses Nano compute (~500 MB RAM, shared CPU) and **auto-pauses after ~7 days of database inactivity** (requiring manual restore in dashboard; paid Pro never pauses).

### 3.2 Backend — Render Web Service (M13)

- **Root Directory:** Repository root (`.`).
- **Runtime options:**
  - *Option A (Recommended — Native Python 3.13):*
    - Runtime: Python 3.13 (`PYTHON_VERSION=3.13.5` env var or `.python-version` if needed).
    - Build Command (after creating `requirements-backend.txt` in M13): `pip install -r requirements-backend.txt`
    - Start Command: `python -m uvicorn backend.main:app --host 0.0.0.0 --port $PORT`
  - *Option B (Docker using `Dockerfile.backend`):*
    - Requires updating `Dockerfile.backend` `CMD` to read `${PORT:-8000}` (currently hardcoded `--port 8000`) and switching to `requirements-backend.txt` to avoid installing `streamlit`, `pandas`, `pyarrow`, and `pytest` (~1.05 GB image).
- **Health Check Path:** `/health/live` (do **not** use `/health` as Render's process liveness health check because a brief Supabase wakeup or pause would trigger endless restart loops; monitor `/health` separately for readiness).
- **Why `requirements-backend.txt` matters:** AST audit of `backend/` confirmed zero imports of `streamlit`, `pandas`, `pyarrow`, `altair`, `numpy`, `pillow`, `pydeck`, `watchdog`, or `pytest`. Dropping them cuts build time and memory pressure on Render's **512 MB RAM** free tier.
- **Free-tier limitations:**
  - 512 MB RAM / 0.1 CPU.
  - **Spins down after 15 minutes of inactivity**; next request experiences ~30–60s cold start.
  - Frontend must handle slow initial wake-up gracefully (clear loading state + retry guidance on client timeout; avoid short 5s health timeouts for cold start).

### 3.3 Frontend — Vercel Next.js App (M14–M15)

- **Root Directory:** `web` (configured in Vercel Project Settings → General → Root Directory).
- **Framework Preset:** Next.js (App Router, React, TypeScript, Tailwind CSS).
- **Build Command:** `npm run build` (Vercel default inside `web/`).
- **Integration Pattern — Two Options to Decide Before M14:**
  - **Option 1 (Direct Browser → Render HTTPS):**
    - Browser calls `${NEXT_PUBLIC_API_BASE_URL}/api/v1/query` directly.
    - Simplest architecture; requires exact `API_CORS_ORIGINS` on Render matching Vercel Production domain (note: Vercel **Preview** deployment URLs change per PR — wildcard `*` is forbidden by QueryMate's backend!).
    - Any client-side API key would be visible in browser JS, so true auth must be user-based (cookie/session/JWT) or server-side proxy.
  - **Option 2 (Recommended for Security — Next.js BFF Route Handlers on Vercel):**
    - Browser calls same-origin `/api/health`, `/api/schema`, `/api/query` on Vercel.
    - Next.js server-side Route Handlers forward HTTPS requests to `QUERYMATE_BACKEND_URL` (non-`NEXT_PUBLIC_`, server-side only!).
    - Eliminates browser CORS issues for Preview deployments, hides Render URL if desired, and lets Vercel optionally attach a **server-side shared demo secret header** or user session check + server-side rate limiting without exposing secrets to browsers.
    - Vercel Hobby serverless timeout supports up to `300s` under Fluid Compute (comfortably covers Render cold starts + `90s` query timeout when `export const maxDuration` is set appropriately).
    - **Note:** Option 1 vs Option 2 should be explicitly approved before starting M14.

---

## 4. Environment Variables Matrix

### Existing Backend Variables (Render — verified in `backend/config.py`)

| Variable | Required | Recommended Cloud Value / Notes |
| :--- | :--- | :--- |
| `DATABASE_URL` | **Yes** | `postgresql+psycopg://querymate_app.<project-ref>:<encoded-pw>@<region>.pooler.supabase.com:5432/postgres?sslmode=require` *(Session Pooler; verify role/format in M12; never expose to frontend)* |
| `GOOGLE_API_KEY` | **Yes** | Google Gemini API key *(server-side only; never expose to frontend)* |
| `GEMINI_MODEL` | **Yes** | Explicit model ID (e.g. `gemini-3.5-flash-lite`; no silent fallback) |
| `DB_SCHEMA` | No | `public` |
| `SCHEMA_CACHE_TTL_SECONDS` | No | `300` |
| `DB_POOL_SIZE` | No | `2` or `3` *(lowered from default `5` for free-tier limits)* |
| `DB_MAX_OVERFLOW` | No | `2` *(lowered from default `5`)* |
| `DB_POOL_TIMEOUT` | No | `10` |
| `DB_POOL_RECYCLE` | No | `1800` (consider `300`–`600` if cloud pooler closes idle sessions early) |
| `DB_CONNECT_TIMEOUT` | No | `10` (slightly higher than local `5` for cross-region TLS handshake) |
| `DB_ECHO` | No | `false` (must stay `false`) |
| `LLM_TIMEOUT_SECONDS` | No | `30.0` |
| `LLM_MAX_OUTPUT_TOKENS` | No | `2048` |
| `LLM_MAX_ATTEMPTS` | No | `3` |
| `LLM_TEMPERATURE` | No | `0.0` |
| `QUERY_TIMEOUT_MS` | No | `5000` |
| `QUERY_LOCK_TIMEOUT_MS` | No | `2000` |
| `QUERY_IDLE_TX_TIMEOUT_MS` | No | `10000` |
| `QUERY_MAX_ROWS` | No | `100` |
| `QUERY_FETCH_BATCH_SIZE` | No | `100` |
| `QUERY_MAX_CONCURRENCY` | No | `4` (or `2`–`3` matching reduced `DB_POOL_SIZE` + `DB_MAX_OVERFLOW`) |
| `EXPLAIN_MAX_ROWS` | No | `25` |
| `EXPLAIN_MAX_CELL_CHARS` | No | `200` |
| `EXPLAIN_MAX_PAYLOAD_CHARS` | No | `12000` |
| `API_CORS_ORIGINS` | Conditional | JSON array, e.g. `["https://<app>.vercel.app"]` (required for Option 1 direct browser calls; empty `[]` if using Option 2 BFF proxy) |

### Render Platform Variable
- `PORT` (automatically injected by Render; read by uvicorn start command).
- `PYTHON_VERSION` (optional Render pinning variable, e.g. `3.13.5`).

### Proposed New Backend Variables (NOT implemented yet — optional M13/M16)
- `API_AUTH_TOKEN` or user/session auth configuration *(if protecting `/api/v1/*` with a demo gate or auth in M13/M16)*.
- `RATE_LIMIT_REQUESTS_PER_MINUTE` *(if adding in-memory/gateway rate limiting in M13/M16)*.
- `TRUSTED_PROXY_COUNT` / client-IP extraction config *(if rate-limiting behind Render's proxy)*.

### Proposed Frontend Variables (Vercel — NOT implemented yet, M14–M15)
- *Option 2 (BFF Proxy, recommended):* `QUERYMATE_BACKEND_URL` (server-side only, e.g., `https://<service>.onrender.com`, no `NEXT_PUBLIC_` prefix).
- *Option 1 (Direct Browser):* `NEXT_PUBLIC_API_BASE_URL` (public, non-secret Render base URL).
- **FORBIDDEN in Vercel (and any `NEXT_PUBLIC_*` variable):** `DATABASE_URL`, `GOOGLE_API_KEY`, Supabase `service_role` keys, or any backend credentials.

---

## 5. Free-Tier Operational Constraints Summary

| Service | Plan Constraint | Impact on QueryMate | Mitigation |
| :--- | :--- | :--- | :--- |
| **Render** | 512 MB RAM, 0.1 CPU; spins down after 15 min idle (~30–60s cold start) | First request after idle may time out; heavy deps inflate memory | Lean `requirements-backend.txt`; `/health/live` health check; generous client timeout + clear wake-up UX; optional external monitor ping if allowed within 750 monthly hours |
| **Supabase** | Nano compute (~500 MB RAM); pauses after ~7 days idle; tight connection limit; Direct endpoint IPv6-only | Paused DB yields `503` on `/health` and `/api/v1/*`; IPv4-only clients fail on Direct URL | Use Session Pooler (`:5432`, IPv4+IPv6); cap `DB_POOL_SIZE`/`DB_MAX_OVERFLOW`; document manual resume after 7-day pause |
| **Vercel** | Hobby tier (non-commercial); `NEXT_PUBLIC_*` inlined at build; up to `300s` Fluid Compute timeout | Redeploy required after env var changes; preview URLs vary | Prefer Next.js BFF Route Handlers (Option 2) with server-side `QUERYMATE_BACKEND_URL` and explicit `maxDuration` |
| **Gemini API** | Rate/quota limits and potential billing on `POST /api/v1/query` | Unauthenticated abuse can exhaust quota or incur cost | Require demo access gate / auth + rate limiting before public launch; keep `include_explanation` optional |

---

## 6. Code & Config Changes Identified for Later Milestones (NOT made in M11)

| File | Current Behavior | Required Future Behavior | Reason | Target Milestone |
| :--- | :--- | :--- | :--- | :--- |
| `requirements-backend.txt` *(new)* | Does not exist; Render would install `requirements.txt` incl. Streamlit/Pandas/PyArrow/Pytest | Lean pinned backend-only manifest | Faster builds, lower RAM on Render 512 MB tier | M13 |
| `Dockerfile.backend` | Hardcodes `--port 8000` and installs `requirements.txt` | Optional: read `${PORT:-8000}` and use `requirements-backend.txt` (only if deploying via Docker on Render) | Render dynamic `PORT` contract & smaller image | M13 |
| `backend/database.py` | Timeout error text says `"local postgresql-x64-17 service"`; no optional SSL verify docs; no `prepare_threshold` | Generalize timeout message to cloud-neutral wording; verify `sslmode=require` + Session pooler (`:5432`) | Accurate cloud diagnostics | M13 (or M16) |
| `backend/main.py` | `CORSMiddleware` allows `["Content-Type", "X-Request-ID"]`; no auth or rate limiting | Add `"Authorization"` (or custom auth header) if auth is added; add lightweight rate-limit / demo-gate middleware if approved | Secure public exposure | M13 / M16 |
| `backend/config.py` | No auth/rate-limit settings | Optional typed settings only if auth/rate limiting is approved | Configurable access controls | M13 / M16 |
| `web/*` *(new)* | Does not exist | Next.js + React + TypeScript + Tailwind frontend mirroring Streamlit features | New cloud UI | M14 |
| `.github/workflows/ci.yml` | Runs offline Python checks only | Add Node/Next.js lint, typecheck, and build job once `web/` exists | Continuous verification of `web/` | M14 / M16 |
