# QueryMate

An AI-powered Natural Language to SQL (NL2SQL) application that enables users to ask business questions in plain English and receive validated PostgreSQL SQL queries, real database query results, and clear natural-language explanations.

## Objectives

- Translate natural-language business questions into accurate PostgreSQL queries using Google Gemini via LangChain.
- Enforce safe, read-only SQL validation with SQLGlot and PostgreSQL transaction-level read-only controls before returning results.
- Present validated SQL queries, masked tabular results, and natural-language explanations through an independent FastAPI + Streamlit architecture.
- Maintain a clean, modular codebase built with a strict milestone-driven workflow.

## Problem Statement

Business and analytics users often need answers from relational databases without writing SQL manually, while sending free-form prompts directly to an LLM and executing raw generated SQL creates severe risks of destructive statements, data leakage, runaway queries, and hallucinated schema references. QueryMate bridges this gap by combining schema-grounded NL-to-SQL generation with deterministic AST validation, read-only PostgreSQL execution, PII masking, and clear natural-language explanations.

## Key Features

- **Automated Schema Introspection:** Discovers PostgreSQL tables, columns, keys, constraints, and relationships dynamically with thread-safe TTL caching.
- **Grounded NL-to-SQL Generation:** Uses Google Gemini with prompt-injection-resistant prompts separated from untrusted user input and structured JSON response validation.
- **Deterministic SQL Validation:** Parses candidate queries with SQLGlot (PostgreSQL dialect), enforces a strict read-only AST allowlist/denylist, blocks system catalogs and unsafe functions, and verifies referenced tables and columns against the discovered schema.
- **Safe Read-Only Execution:** Runs validated SQL inside `SET TRANSACTION READ ONLY` with server-side timeouts, restricted `search_path`, bounded cursor row caps, and app-wide concurrency limiting.
- **Privacy-Aware Results & Explanations:** Masks `email`, `phone`, and opt-in sensitive columns as `[REDACTED]` in both Gemini explanation inputs and HTTP API rows, with formula-injection-safe CSV export.
- **Decoupled FastAPI + Streamlit UI:** Exposes typed REST endpoints (`/health/live`, `/health`, `/api/v1/schema`, `POST /api/v1/query`) consumed by an independent Streamlit frontend with zero `backend.*` imports.

## Architecture

```mermaid
flowchart LR
    UI["Streamlit Frontend\n(frontend/)"] -->|HTTP JSON| API["FastAPI Backend\n(backend/api/)"]
    API --> Intro["M3 SchemaIntrospector\n& TTL Cache"]
    API --> NL2SQL["M5 NL2SQLService\n(M4 GeminiService)"]
    NL2SQL --> Val["M6 SQLValidator\n(SQLGlot AST + Schema)"]
    Val --> Exec["M7 QueryExecutor\n(Read-Only PG 17)"]
    Exec --> Exp["M7 ResultExplainer\n(PII-Masked Gemini)"]
    Exp --> UI
```

## Security Features

- **Least-Privilege Database Role:** Connects as `querymate_app` (`NOSUPERUSER`, `NOCREATEDB`, `NOCREATEROLE`, `SELECT`-only).
- **Defense-in-Depth SQL Controls:** Single-statement enforcement, comment rejection, strict AST allowlist/denylist, function allowlist, complexity limits, and schema-aware resolution before any DB call.
- **Transaction & Resource Safeguards:** `SET TRANSACTION READ ONLY`, `SET LOCAL` statement/lock/idle-tx timeouts, restricted `search_path`, `max_rows` cursor caps, and bounded concurrency semaphore.
- **PII Masking & Safe Exports:** Case-insensitive `[REDACTED]` masking of `email`, `phone`, and caller-specified columns, plus spreadsheet formula-injection neutralization in CSV downloads.
- **Secret Hygiene & Sanitized Errors:** `.env` excluded from Git and Docker images, non-root containers with `no-new-privileges:true` and loopback port bindings, `X-Request-ID` correlation, redacted error responses (never echoing rejected SQL or credentials), and secret-free `500` and security event logging (`querymate.api.security`).
- **Opt-In Cloud API Security Controls (M13):** Optional server-side shared demo access gate (`API_ACCESS_TOKEN`, constant-time Bearer check), bounded per-client sliding-window rate limiting and auth-failure throttling (`API_RATE_LIMIT_ENABLED`), strict `64 KB` request-body size limits (`API_MAX_REQUEST_BODY_BYTES`), and `urlsplit`-validated explicit CORS origins (`API_CORS_ORIGINS`; wildcards rejected). Disabled by default locally to keep Streamlit workflows unchanged.

## Technology Stack

- **Language:** Python 3.13 (verified with 3.13.5)
- **Backend API:** FastAPI + Uvicorn
- **Database:** PostgreSQL 17
- **Database Drivers & ORM:** SQLAlchemy 2.x + Psycopg 3 (`psycopg`)
- **LLM Orchestration:** LangChain + `langchain-google-genai` (Google Gemini API)
- **SQL Parsing & Validation:** SQLGlot
- **Frontend UI:** Streamlit + Pandas + PyArrow + HTTPX
- **Configuration:** `python-dotenv` + `pydantic-settings`
- **Testing:** Pytest + HTTPX + Streamlit `AppTest`

# Getting Started – Run QueryMate Locally

Follow these steps to clone, configure, run, and test QueryMate on your local machine. Commands use **Windows PowerShell** as the primary shell, with **macOS / Linux** equivalents included where they differ.

### 1. Prerequisites

- **Python 3.13** (verified with Python 3.13.5)
- **PostgreSQL 17** ([postgresql.org/download](https://www.postgresql.org/download/))
- **Git**
- **pip** (bundled with Python)
- A **Google Gemini API key** (required only for live NL-to-SQL generation and AI explanations)

### 2. Clone the repository

```powershell
git clone https://github.com/sivaguru200529/Querymate.git
cd Querymate
```

### 3. Create a virtual environment

**Windows PowerShell:**

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
```

If PowerShell blocks `Activate.ps1`, allow script execution for the current terminal session only:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\venv\Scripts\Activate.ps1
```

**macOS / Linux:**

```bash
python3 -m venv venv
source venv/bin/activate
```

Verify that `python` and `pip` point to `venv`:

```powershell
python -c "import sys; print(sys.executable)"
python -m pip --version
```

### 4. Install dependencies

```powershell
python -m pip install --upgrade pip
pip install -r requirements.txt
```

### 5. Configure environment variables

Copy `.env.example` to `.env` and fill in your local values (never commit `.env` to Git):

**Windows PowerShell:**

```powershell
Copy-Item .env.example .env
```

**macOS / Linux:**

```bash
cp .env.example .env
```

#### Backend Variables (`.env`)

The backend reads configuration from `.env` and environment variables via [backend/config.py](backend/config.py).

**Required:**

| Variable | Description | Example / Format |
| :--- | :--- | :--- |
| `DATABASE_URL` | PostgreSQL connection URL using the `postgresql+psycopg` driver and a **least-privilege read-only user** (never the `postgres` superuser). Percent-encode special characters in the password (for example, `@` → `%40`). | `postgresql+psycopg://querymate_app:<password>@localhost:5432/querymate_db` |
| `GOOGLE_API_KEY` | Google Gemini API key (keep secret; never commit or share). | `<your_google_api_key>` |
| `GEMINI_MODEL` | Explicit Gemini model identifier (no silent fallback). `.env.example` uses `gemini-3.5-flash-lite`. | `gemini-3.5-flash-lite` |

**Optional (defaults shown):**

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `DB_SCHEMA` | `public` | Target PostgreSQL schema for introspection and query `search_path` |
| `SCHEMA_CACHE_TTL_SECONDS` | `300` | In-memory schema cache TTL in seconds (`0` disables caching) |
| `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` | `5` / `5` | SQLAlchemy connection-pool limits |
| `DB_POOL_TIMEOUT` / `DB_POOL_RECYCLE` | `10` / `1800` | Pool wait timeout and connection recycle interval (seconds) |
| `DB_CONNECT_TIMEOUT` | `5` | Psycopg connect timeout (seconds) |
| `DB_ECHO` | `false` | Log SQLAlchemy SQL statements (keep `false` in normal use) |
| `LLM_TIMEOUT_SECONDS` | `30.0` | Gemini request timeout (`0 < x <= 300`) |
| `LLM_MAX_OUTPUT_TOKENS` | `2048` | Maximum tokens generated per Gemini call (`1..65536`) |
| `LLM_MAX_ATTEMPTS` | `3` | Bounded Google SDK retry attempts (`1..6`) |
| `LLM_TEMPERATURE` | `0.0` | Sampling temperature (`0.0..2.0`) |
| `QUERY_TIMEOUT_MS` | `5000` | Server-side `statement_timeout` per query (`100..30000`) |
| `QUERY_LOCK_TIMEOUT_MS` | `2000` | Server-side `lock_timeout` (`100..30000`) |
| `QUERY_IDLE_TX_TIMEOUT_MS` | `10000` | Server-side `idle_in_transaction_session_timeout` (`500..60000`) |
| `QUERY_MAX_ROWS` | `100` | Default maximum rows returned per query (`1..1000`) |
| `QUERY_FETCH_BATCH_SIZE` | `100` | Server-side cursor batch size (`1..1000`) |
| `QUERY_MAX_CONCURRENCY` | `4` | Maximum concurrent executed queries (`1..50`) |
| `EXPLAIN_MAX_ROWS` | `25` | Maximum rows sent to Gemini for explanation (`1..200`) |
| `EXPLAIN_MAX_CELL_CHARS` | `200` | Maximum characters per cell sent to Gemini (`20..2000`) |
| `EXPLAIN_MAX_PAYLOAD_CHARS` | `12000` | Maximum explanation prompt size (`500..100000`) |
| `API_CORS_ORIGINS` | `()` | Optional JSON array or comma-separated explicit HTTP(S) origins (wildcards and paths rejected; not needed for Streamlit) |
| `API_ACCESS_TOKEN` | `None` | Optional server-side shared demo Bearer secret (`>=16` printable ASCII chars; disabled locally, required for public demos) |
| `API_RATE_LIMIT_ENABLED` | `false` | Enables process-local per-client rate limiting and auth-failure throttling (`API_RATE_LIMIT_QUERY_PER_MINUTE=10`, `SCHEMA=30`, `AUTH_FAILURES=10`, `MAX_CLIENTS=1000`) |
| `API_TRUST_PROXY_HEADERS` | `false` | Keep `false` unless reverse-proxy `X-Forwarded-For` topology is verified live |
| `API_MAX_REQUEST_BODY_BYTES` | `65536` | Strict cap on declared and streamed/chunked HTTP request bodies (`413 PAYLOAD_TOO_LARGE`) |

#### Frontend Variables (Process Environment Only)

The Streamlit frontend ([frontend/config.py](frontend/config.py)) intentionally does **not** load `.env` and never reads `DATABASE_URL` or `GOOGLE_API_KEY`.

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `QUERYMATE_API_BASE_URL` | `http://127.0.0.1:8000` | FastAPI backend base URL (HTTP/HTTPS only, no embedded credentials) |
| `QUERYMATE_API_HEALTH_TIMEOUT_SECONDS` | `5.0` | Read timeout for `GET /health` |
| `QUERYMATE_API_SCHEMA_TIMEOUT_SECONDS` | `15.0` | Read timeout for `GET /api/v1/schema` |
| `QUERYMATE_API_QUERY_TIMEOUT_SECONDS` | `90.0` | Read timeout for `POST /api/v1/query` (`5.0..180.0`) |
| `QUERYMATE_HISTORY_MAX_ITEMS` | `20` | Maximum recent-query history entries stored in session state (`1..200`) |

### 6. Database setup

1. **Start PostgreSQL 17:**
   - **Windows:** Ensure the `postgresql-x64-17` service is running (Services panel or `Get-Service postgresql-x64-17`).
   - **macOS / Linux:** Start via your service manager (for example, `sudo systemctl start postgresql` or `brew services start postgresql@17`).

2. **Connect as the `postgres` administrator** *(only to create the database, load [database/init.sql](database/init.sql), and grant least-privilege access — never use `postgres` in `.env`)*:

   **Windows PowerShell:**

   ```powershell
   & "C:\Program Files\PostgreSQL\17\bin\psql.exe" -U postgres -h localhost -p 5432
   ```

   **macOS / Linux:**

   ```bash
   psql -U postgres -h localhost -p 5432
   ```

3. **Create the read-only application role, database, schema, and seed data inside `psql`:**

   Passwords are entered interactively via `\password` so they are never placed in shell history.

   ```sql
   CREATE ROLE querymate_app WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION;
   \password querymate_app
   CREATE DATABASE querymate_db;
   \c querymate_db
   \i database/init.sql
   GRANT CONNECT ON DATABASE querymate_db TO querymate_app;
   GRANT USAGE ON SCHEMA public TO querymate_app;
   GRANT SELECT ON ALL TABLES IN SCHEMA public TO querymate_app;
   ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public
       GRANT SELECT ON TABLES TO querymate_app;
   \q
   ```

   *(If you launched `psql` from outside the repository root, pass the relative or full path to `database/init.sql` using forward slashes `/`.)*

4. **Verify connectivity with `querymate_app`** (after configuring `.env`):

   ```powershell
   .\venv\Scripts\python.exe -c "from backend.database import check_database_connection; print(check_database_connection())"
   ```

   The backend connects as `querymate_app` using SQLAlchemy connection pooling (`backend/database.py`), enforces read-only transactions (`SET TRANSACTION READ ONLY`) with `SET LOCAL` timeouts and restricted `search_path`, and never modifies database objects.

### 7. Run the FastAPI backend

From the project root:

```powershell
.\venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

*(On macOS / Linux with `venv` activated: `uvicorn backend.main:app --host 127.0.0.1 --port 8000`.)*

Backend URLs:
- API base: `http://127.0.0.1:8000`
- Swagger documentation: `http://127.0.0.1:8000/docs`
- ReDoc: `http://127.0.0.1:8000/redoc`
- Health (readiness & redacted LLM config): `http://127.0.0.1:8000/health`
- Liveness (no database check): `http://127.0.0.1:8000/health/live`

### 8. Run the Streamlit frontend

The FastAPI backend and Streamlit frontend run as **independent processes**. Keep the backend running, open a **second terminal** in the project root, and run:

```powershell
.\venv\Scripts\python.exe -m streamlit run frontend/app.py --server.address 127.0.0.1 --server.port 8501
```

*(On macOS / Linux with `venv` activated: `streamlit run frontend/app.py --server.address 127.0.0.1 --server.port 8501`.)*

Frontend URL: `http://127.0.0.1:8501`

If the FastAPI backend runs on a different host or port, set `QUERYMATE_API_BASE_URL` before launching Streamlit:

**Windows PowerShell:**

```powershell
$env:QUERYMATE_API_BASE_URL = "http://127.0.0.1:8001"
.\venv\Scripts\python.exe -m streamlit run frontend/app.py --server.address 127.0.0.1 --server.port 8501
```

**macOS / Linux:**

```bash
export QUERYMATE_API_BASE_URL="http://127.0.0.1:8001"
streamlit run frontend/app.py --server.address 127.0.0.1 --server.port 8501
```

### 9. Using QueryMate

1. Open `http://127.0.0.1:8501` in your browser.
2. Check the **Backend API**, **Database**, and **AI Service** status indicators in the header (use **Refresh Status** as needed).
3. Explore available tables, columns, keys, and relationships in the sidebar **Database Schema** panel (use **Refresh Schema** after schema changes).
4. Enter a plain-English analytics question (or click an example prompt chip). Optionally expand **Advanced Options** to supply business context, row cap, timeout, explanation toggle, schema refresh, or extra PII-masked columns.
5. Click **Run Query**.
6. Review the generated, read-only validated SQL and validation badges (rejected or unvalidated SQL is never displayed).
7. Inspect returned rows in the scrollable results table (default PII columns `email` and `phone` are masked as `[REDACTED]`).
8. Read the AI-generated explanation and observations (if explanation generation is temporarily unavailable, your SQL and results remain visible).
9. Click **Download CSV (masked)** to export already masked results with spreadsheet formula-injection neutralization.

**Example question** (using the sample e-commerce schema: `customers`, `products`, `orders`, `order_items`):

> `Show the top 5 customers by total spending excluding cancelled orders.`

### 10. Running tests

Run the complete test suite (live PostgreSQL integration and E2E tests require your local PostgreSQL 17 instance and `.env`, while Gemini remains mocked):

```powershell
.\venv\Scripts\python.exe -m pytest -q
```

Run individual test categories using the markers configured in `pytest.ini`:

```powershell
.\venv\Scripts\python.exe -m pytest -m unit -q
.\venv\Scripts\python.exe -m pytest -m "not integration and not e2e" -q
.\venv\Scripts\python.exe -m pytest -m integration -q
.\venv\Scripts\python.exe -m pytest -m e2e -q
```

Verify dependency integrity and bytecode compilation:

```powershell
.\venv\Scripts\python.exe -m pip check
.\venv\Scripts\python.exe -m compileall -q backend frontend tests
```

*(On macOS / Linux with `venv` activated, use `python -m pytest -q`, `python -m pip check`, and `python -m compileall -q backend frontend tests`.)*

### 11. Troubleshooting

- **PostgreSQL connection failure:** Confirm the PostgreSQL 17 service is running on `localhost:5432`, verify `DATABASE_URL` uses `postgresql+psycopg://` (not `postgresql://`), confirm special characters in the password are percent-encoded, and verify `querymate_app` has `CONNECT`, schema `USAGE`, and table `SELECT` privileges.
- **Missing or invalid Gemini API key:** Set both `GOOGLE_API_KEY` and an explicit `GEMINI_MODEL` in `.env` (no silent model fallback exists). Restart the FastAPI backend after editing `.env` so cached settings reload.
- **FastAPI not responding:** Confirm Terminal 1 is running `uvicorn backend.main:app` with no startup errors and probe `http://127.0.0.1:8000/health/live`.
- **Streamlit unable to connect to FastAPI:** Ensure the backend is running and verify `QUERYMATE_API_BASE_URL` matches the backend's scheme, host, and port (no trailing slash needed, no embedded credentials).
- **Missing Python dependencies:** Confirm your virtual environment is activated and re-run `pip install -r requirements.txt` followed by `python -m pip check`.
- **Port 8000 or 8501 already in use:** Stop the existing process occupying the port, or launch with an alternate port (`--port 8001` for Uvicorn + set `QUERYMATE_API_BASE_URL=http://127.0.0.1:8001` for Streamlit, or `--server.port 8502` for Streamlit).
- **Database schema not found / empty schema:** Verify `database/init.sql` was executed inside `querymate_db`, confirm `DB_SCHEMA` matches your target schema (default `public`), and click **Refresh Schema** in the Streamlit sidebar.

### Containerized Deployment & CI

For Docker Compose deployment (`Dockerfile.backend`, `Dockerfile.frontend`, `compose.yaml`), external PostgreSQL connectivity, GitHub Actions CI, and security notes, see [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

## Database Architecture & Sample Schema

QueryMate uses **PostgreSQL 17** (`querymate_db`) initialized idempotently via [database/init.sql](database/init.sql) (`CREATE TABLE IF NOT EXISTS`, `CREATE INDEX IF NOT EXISTS`, `ON CONFLICT DO NOTHING`, and `WHERE NOT EXISTS` guards so re-running never drops tables or duplicates rows).

| Table | Purpose | Primary Key | Key Constraints & Foreign Keys |
| :--- | :--- | :--- | :--- |
| `customers` | Customer profile and location details | `customer_id` | `UNIQUE (email)` |
| `products` | E-commerce catalog with `NUMERIC(10,2)` pricing | `product_id` | `UNIQUE (product_name)`, `price > 0`, `stock_quantity >= 0` |
| `orders` | Order header, status, and `NUMERIC(12,2)` total | `order_id` | `FK (customer_id) -> customers`, valid status `CHECK`, `total_amount >= 0` |
| `order_items` | Line items per order and product | `order_item_id` | `FK (order_id) -> orders`, `FK (product_id) -> products`, `quantity > 0`, `subtotal = ROUND(quantity * unit_price, 2)` |

- `customers (1) ──< orders (many)` (`ON DELETE RESTRICT`)
- `orders (1) ──< order_items (many)` (`ON DELETE CASCADE`)
- `products (1) ──< order_items (many)` (`ON DELETE RESTRICT`)

### Analytical Business Rule & Example SQL Queries

> **Business Rule:** Orders include five statuses (`pending`, `processing`, `shipped`, `delivered`, `cancelled`). By default, **revenue, monthly sales, top customer spending, and product/category revenue queries exclude `cancelled` orders** (`WHERE o.order_status <> 'cancelled'`). Order-status breakdown queries include all five statuses.

**1. Total Revenue (excluding cancelled orders):**

```sql
SELECT COALESCE(SUM(total_amount), 0) AS total_revenue
FROM orders
WHERE order_status <> 'cancelled';
```

**2. Monthly Sales (excluding cancelled orders):**

```sql
SELECT DATE_TRUNC('month', order_date)::DATE AS month,
       COUNT(*) AS order_count,
       SUM(total_amount) AS monthly_revenue
FROM orders
WHERE order_status <> 'cancelled'
GROUP BY DATE_TRUNC('month', order_date)
ORDER BY month;
```

**3. Best-Selling Products & Category Performance (excluding cancelled orders):**

```sql
SELECT p.category,
       p.product_name,
       SUM(oi.quantity) AS units_sold,
       SUM(oi.subtotal) AS product_revenue
FROM order_items oi
JOIN orders o ON o.order_id = oi.order_id
JOIN products p ON p.product_id = oi.product_id
WHERE o.order_status <> 'cancelled'
GROUP BY p.category, p.product_name
ORDER BY product_revenue DESC;
```

**4. Top Customers by Spending (excluding cancelled orders):**

```sql
SELECT c.first_name || ' ' || c.last_name AS customer_name,
       c.country,
       COUNT(o.order_id) AS order_count,
       SUM(o.total_amount) AS total_spent
FROM customers c
JOIN orders o ON o.customer_id = c.customer_id
WHERE o.order_status <> 'cancelled'
GROUP BY c.customer_id, customer_name, c.country
ORDER BY total_spent DESC
LIMIT 5;
```

**5. Order Status Distribution (includes all five statuses):**

```sql
SELECT order_status,
       COUNT(*) AS order_count,
       SUM(total_amount) AS gross_order_value
FROM orders
GROUP BY order_status
ORDER BY order_count DESC;
```

## Project Directory Structure

```text
QueryMate/
│
├── backend/
│   ├── __init__.py
│   ├── main.py
│   ├── config.py
│   ├── database.py
│   ├── api/
│   │   ├── dependencies.py
│   │   ├── errors.py
│   │   ├── security.py
│   │   └── routes/
│   │       ├── health.py
│   │       ├── schema.py
│   │       └── query.py
│   ├── models/
│   └── services/
│
├── frontend/
│   ├── __init__.py
│   ├── app.py
│   ├── config.py
│   ├── api_client.py
│   ├── state.py
│   ├── validators.py
│   ├── formatting.py
│   ├── components/
│   └── styles/
│
├── database/
│   └── init.sql
│
├── tests/
│   ├── conftest.py
│   ├── test_e2e_http.py
│   └── ... (unit, integration, and Streamlit AppTest suites)
│
├── docs/
│   ├── DEPLOYMENT.md
│   ├── MILESTONE_TRACKER.md
│   ├── CLOUD_DEPLOYMENT_PLAN.md
│   └── M11–M13 audit, Supabase, security & Render runbook docs
│
├── .github/
│   └── workflows/
│       └── ci.yml
│
├── .dockerignore
├── .env.example
├── .gitignore
├── .python-version
├── compose.yaml
├── Dockerfile.backend
├── Dockerfile.frontend
├── pytest.ini
├── requirements.txt
├── requirements-backend.txt
├── requirements-frontend.txt
└── README.md
```

## Limitations

- **No per-user authentication (shared demo gate only):** M13 adds an opt-in server-side shared demo Bearer token (`API_ACCESS_TOKEN`), process-local rate limiting, and `64 KB` body-size enforcement for single-instance Render deployment. For local development these remain off by default; individual user accounts, OAuth, and distributed (Redis/gateway) rate limiting are not yet implemented (see [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) and [docs/M13_STAGE4_SECURITY_THREAT_MODEL.md](docs/M13_STAGE4_SECURITY_THREAT_MODEL.md)).
- **CI execution scope:** `.github/workflows/ci.yml` runs offline checks and unit tests only; live PostgreSQL integration and E2E suites run locally against `querymate_db` (never against Supabase).
- **Browser & live LLM coverage:** Automated frontend tests use headless Streamlit `AppTest` (not a full browser DOM/JS runner), and automated backend/E2E tests mock Gemini HTTP responses to avoid unapproved API charges.
- **Schema scope:** M3 introspects PostgreSQL base tables in one target schema at a time (views are excluded).
- **Cloud deployment status:** Supabase PostgreSQL (`M12`) is migrated and verified read-only (`querymate_app`), and the FastAPI backend (`M13`) is deployed on Render Native Python `3.13.5` (lean `requirements-backend.txt`). Final M13 closure awaits live authenticated `POST /api/v1/query` verification and Render Dashboard checks; Next.js frontend deployment (`M14–M15`) has not yet started.

## Development Milestone Overview

QueryMate is developed incrementally across 10 planned milestones (tracked in [docs/MILESTONE_TRACKER.md](docs/MILESTONE_TRACKER.md)):

1. **M1 – Environment & Project Setup**
2. **M2 – Database Integration**
3. **M3 – Schema Introspection & Metadata Layer**
4. **M4 – LLM Integration & NL-to-SQL Generation**
5. **M5 – Natural Language to SQL Generation**
6. **M6 – SQL Validation & Security**
7. **M7 – Safe Query Execution & Result Explanation**
8. **M8 – FastAPI Backend Endpoints**
9. **M9 – Streamlit Frontend UI**
10. **M10 – Automated Testing, Polish & Deployment Readiness**

**Cloud Deployment Program (M11–M17, see [docs/CLOUD_DEPLOYMENT_PLAN.md](docs/CLOUD_DEPLOYMENT_PLAN.md)):**
- **M11 – Repository Audit & Cloud Deployment Design** (`COMPLETED`)
- **M12 – Supabase PostgreSQL Cloud Database Migration** (`COMPLETED`)
- **M13 – FastAPI Backend Deployment on Render** (`PARTIALLY COMPLETED` — live Render HTTPS healthy, DB-connected, `401`/`413`/`429` active; authenticated live `POST /api/v1/query` and Render Dashboard confirmation pending)
- **M14–M17 – Next.js Frontend, Vercel Deployment, Cloud QA & Release Docs** (`PLANNED`)
