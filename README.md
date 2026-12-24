# QueryMate

An AI-powered Natural Language to SQL (NL2SQL) application that enables users to ask business questions in plain English and receive validated PostgreSQL SQL queries, real database query results, and clear natural-language explanations.

## Objectives

- Translate natural-language business questions into accurate PostgreSQL queries using Google Gemini via LangChain.
- Enforce safe, read-only SQL validation with SQLGlot before executing queries against PostgreSQL.
- Present SQL queries, tabular results, and natural-language explanations through a lightweight FastAPI + Streamlit architecture.
- Maintain a clean, modular codebase built with a strict milestone-driven workflow.

## Planned Technology Stack

- **Language:** Python 3.13.5
- **Backend API:** FastAPI + Uvicorn
- **Database:** PostgreSQL 17
- **Database Drivers & ORM:** SQLAlchemy + Psycopg 3 (`psycopg[binary]`)
- **LLM Orchestration:** LangChain + `langchain-google-genai` (Google Gemini API)
- **SQL Parsing & Validation:** SQLGlot
- **Frontend UI:** Streamlit + Pandas
- **Configuration:** `python-dotenv` + `pydantic-settings`
- **Testing:** Pytest + HTTPX

## Installation & Environment Setup (Windows PowerShell)

### 1. Prerequisites

- **Python 3.13.5** installed and accessible on Windows.
- **PostgreSQL 17** installed natively on Windows (official installer from [postgresql.org/download/windows](https://www.postgresql.org/download/windows/)).

### 2. Navigate to the Project Directory

```powershell
cd C:\Users\91934\Documents\Projects\QueryMate
```

### 3. Create and Activate the Virtual Environment

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
```

If PowerShell blocks `Activate.ps1` due to execution policy restrictions, allow scripts for the current terminal session only:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\venv\Scripts\Activate.ps1
```

Verify that `python` and `pip` point to `venv`:

```powershell
python -c "import sys; print(sys.executable)"
python -m pip --version
```

### 4. Install Dependencies

Upgrade `pip` inside the active virtual environment and install project dependencies:

```powershell
python -m pip install --upgrade pip
pip install -r requirements.txt
```

### 5. Environment Variable Configuration

Copy `.env.example` to `.env` and fill in your local credentials (never commit `.env` to Git):

```powershell
Copy-Item .env.example .env
```

Required environment variables:

- `DATABASE_URL`: PostgreSQL connection string using the read-only application user (never `postgres` superuser), e.g.:
  `postgresql+psycopg://querymate_app:<password>@localhost:5432/querymate_db`
- `GOOGLE_API_KEY`: Your Google Gemini API key *(used in M4)*
- `GEMINI_MODEL`: Target Gemini model identifier *(used in M4)*

## Database Architecture (Milestone 2)

QueryMate uses **PostgreSQL 17** (`querymate_db`) accessed via **SQLAlchemy 2.x** and the **Psycopg 3 (`psycopg`)** driver with connection pooling (`backend/config.py` and `backend/database.py`):

- **Database Ownership & Least Privilege:** `postgres` owns `querymate_db` and creates the schema/seed data. The application connects as `querymate_app` (`LOGIN`, `NOSUPERUSER`, `NOCREATEDB`, `NOCREATEROLE`, `NOREPLICATION`) using `scram-sha-256` with only `CONNECT`, schema `USAGE`, and table `SELECT` permissions (plus `ALTER DEFAULT PRIVILEGES FOR ROLE postgres`).
- **Connection Pooling & Safety:** `backend/database.py` creates a lazy pooled `Engine` (`pool_size=5`, `max_overflow=5`, `pool_pre_ping=True`), a shared `sessionmaker`, a `get_db()` dependency for FastAPI, and `check_database_connection()` with credential-scrubbed error handling.
- **Idempotent Initialization:** [database/init.sql](database/init.sql) uses `CREATE TABLE IF NOT EXISTS`, `CREATE INDEX IF NOT EXISTS`, natural `UNIQUE` constraints with `ON CONFLICT DO NOTHING` (`customers`, `products`), and `WHERE NOT EXISTS` checks (`orders`, `order_items`) so re-running initialization never drops tables, duplicates sample data, or overwrites existing records.

### Tables & Relationships

| Table | Purpose | Primary Key | Key Constraints & Foreign Keys |
| :--- | :--- | :--- | :--- |
| `customers` | Customer profile and location details | `customer_id` | `UNIQUE (email)` |
| `products` | E-commerce catalog with `NUMERIC(10,2)` pricing | `product_id` | `UNIQUE (product_name)`, `price > 0`, `stock_quantity >= 0` |
| `orders` | Order header, status, and `NUMERIC(12,2)` total | `order_id` | `FK (customer_id) -> customers`, valid status `CHECK`, `total_amount >= 0` |
| `order_items` | Line items per order and product | `order_item_id` | `FK (order_id) -> orders`, `FK (product_id) -> products`, `quantity > 0`, `subtotal = ROUND(quantity * unit_price, 2)` |

- `customers (1) ──< orders (many)`: Each order belongs to an existing customer (`ON DELETE RESTRICT`).
- `orders (1) ──< order_items (many)`: Each order contains one or more line items (`ON DELETE CASCADE`).
- `products (1) ──< order_items (many)`: Each line item references a catalog product (`ON DELETE RESTRICT`).

### PostgreSQL Database & Application User Setup

Connect as the `postgres` administrator in PowerShell *(passwords are entered privately via `psql` prompts)*:

```powershell
& "C:\Program Files\PostgreSQL\17\bin\psql.exe" -U postgres -h localhost -p 5432
```

Run these administrative SQL commands inside `psql`:

```sql
CREATE ROLE querymate_app WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION;
\password querymate_app
CREATE DATABASE querymate_db;
\c querymate_db
\i C:/Users/91934/Documents/Projects/QueryMate/database/init.sql
GRANT CONNECT ON DATABASE querymate_db TO querymate_app;
GRANT USAGE ON SCHEMA public TO querymate_app;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO querymate_app;
ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public
    GRANT SELECT ON TABLES TO querymate_app;
\q
```

### Database Connectivity & Testing

Verify connectivity using the `querymate_app` account (after creating `.env`):

```powershell
.\venv\Scripts\Activate.ps1
python -c "from backend.database import check_database_connection; print(check_database_connection())"
```

Run unit tests (offline, no live DB required):

```powershell
pytest tests/test_database_unit.py -v
```

Run the complete M2 suite (unit + live PostgreSQL integration tests):

```powershell
pytest -v
```

### Analytical Business Rule & Example SQL Queries

> **Business Rule:** Orders include all five statuses (`pending`, `processing`, `shipped`, `delivered`, `cancelled`). By default, **revenue, monthly sales, top customer spending, and product/category revenue queries exclude `cancelled` orders** (`WHERE o.order_status <> 'cancelled'`). Separate order-status breakdown queries include all five statuses.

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

**5. Order Status Distribution (includes all five statuses, including `cancelled`):**

```sql
SELECT order_status,
       COUNT(*) AS order_count,
       SUM(total_amount) AS gross_order_value
FROM orders
GROUP BY order_status
ORDER BY order_count DESC;
```

## Running Locally (FastAPI Backend + Streamlit Frontend)

The FastAPI backend and Streamlit frontend run as **independent processes**. The Streamlit frontend communicates exclusively with FastAPI over HTTP (`QUERYMATE_API_BASE_URL`) and never imports `backend.*`, connects to PostgreSQL, or reads `.env` secrets (`DATABASE_URL` / `GOOGLE_API_KEY`).

**Terminal 1 – Start the FastAPI backend:**

```powershell
.\venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

- Liveness: `http://127.0.0.1:8000/health/live`
- Readiness: `http://127.0.0.1:8000/health`
- Interactive API docs: `http://127.0.0.1:8000/docs`

**Terminal 2 – Start the Streamlit frontend:**

```powershell
# Optional: override the backend URL (defaults to http://127.0.0.1:8000)
# $env:QUERYMATE_API_BASE_URL = "http://127.0.0.1:8000"
.\venv\Scripts\python.exe -m streamlit run frontend/app.py --server.address 127.0.0.1 --server.port 8501
```

Open `http://127.0.0.1:8501` in your browser. Optional frontend environment variables:
- `QUERYMATE_API_BASE_URL` (default `http://127.0.0.1:8000`, HTTP/HTTPS only, no embedded credentials)
- `QUERYMATE_API_HEALTH_TIMEOUT_SECONDS` (default `5.0`)
- `QUERYMATE_API_SCHEMA_TIMEOUT_SECONDS` (default `15.0`)
- `QUERYMATE_API_QUERY_TIMEOUT_SECONDS` (default `90.0`, range `5.0..180.0`)
- `QUERYMATE_HISTORY_MAX_ITEMS` (default `20`)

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
│   └── ... (unit, integration, and Streamlit AppTest suites)
│
├── docs/
│   └── MILESTONE_TRACKER.md
│
├── .env.example
├── .gitignore
├── requirements.txt
└── README.md
```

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
