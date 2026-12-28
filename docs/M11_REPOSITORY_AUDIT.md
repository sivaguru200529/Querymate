# QueryMate — M11 Repository Audit

> **Audit mode:** Strictly read-only inspection (no application code, tests, Dockerfiles, database objects, environment files, or Git history modified).
>
> **Companion documents:** [API_CONTRACT.md](API_CONTRACT.md) · [CLOUD_ARCHITECTURE.md](CLOUD_ARCHITECTURE.md) · [CLOUD_DEPLOYMENT_PLAN.md](CLOUD_DEPLOYMENT_PLAN.md)

---

## 1. Git & Repository Audit (Stage 1)

| Field | Verified Value |
| :--- | :--- |
| Working Directory | `<repo-root>` (local Windows workstation) |
| Git Repository Root | `<repo-root>` |
| Current Branch | `main` |
| Current `HEAD` | `efbf11b86b4bf5520b32c50769b72133fdfd9bab` |
| M10 Release Commit Match | **Confirmed exact match** (`feat(m10): complete testing and deployment readiness`, `18` files, `+1290 / -7`) |
| Remote `origin` | `https://github.com/sivaguru200529/Querymate.git` |
| Working Tree (at start of M11) | Clean (`nothing to commit, working tree clean`; `0` staged, `0` unstaged, `0` untracked) |
| Tracked File Count | `88` files |

### Recent Commit History
1. `efbf11b` — `feat(m10): complete testing and deployment readiness` *(M10)*
2. `ce1bd06` — `docs: improve README with local setup instructions`
3. `fdf9ef9` — `feat(m9): complete Streamlit frontend UI` *(M9)*
4. `665b18e` — `feat(m8): complete FastAPI backend endpoints` *(M8)*
5. `0753112` — `feat(m7): implement safe query execution and result explanation` *(M7)*
6. `48883cd` — `feat(m6): implement SQL validation and schema-aware query verification` *(M6)*
7. `62eba0a` — `Complete Milestone 5: Natural Language to SQL Generation` *(M5)*
8. `e90fa9e` — `Complete Milestone 4: LLM Integration and Schema Context` *(M4)*
9. `61162ff` — `Complete Milestone 3: Schema Introspection and Metadata Layer` *(M3)*
10. `53110a9` — `Initial commit: Complete QueryMate Milestones 1 and 2` *(M1–M2)*

### Directory Layout Summary
- **`backend/` (28 `.py` files):** FastAPI app (`main.py`), settings (`config.py`), engine/pooling (`database.py`), API layer (`api/dependencies.py`, `api/errors.py`, `api/routes/{health,schema,query}.py`), Pydantic v2 models (`models/{api,llm,nl2sql,query_execution,schema,sql_validation}.py`), services (`services/{gemini_service,nl2sql_prompts,nl2sql_service,query_executor,result_explainer,schema_introspector,schema_serializer,sql_validator,_sql_schema_resolver}.py`).
- **`frontend/` (16 `.py` files):** Preserved Streamlit reference UI (`app.py`, `config.py`, `api_client.py`, `state.py`, `validators.py`, `formatting.py`, `components/*.py`, `styles/theme.py`).
- **`tests/` (30 files incl. `__init__.py` & `conftest.py`, 28 test modules):** Unit, integration, and E2E suites.
- **`database/`:** `init.sql` (idempotent PostgreSQL 17 DDL + 146 sample rows).
- **`docs/` (pre-M11):** `DEPLOYMENT.md`, `MILESTONE_TRACKER.md`.
- **Root / CI / Docker:** `.dockerignore`, `.env.example`, `.gitignore`, `.github/workflows/ci.yml`, `compose.yaml`, `Dockerfile.backend`, `Dockerfile.frontend`, `pytest.ini`, `README.md`, `requirements.txt`, `requirements-frontend.txt`.

---

## 2. Backend Architecture Audit (Stage 2)

- **Actual ASGI entry point:** `backend.main:app` (`app = create_app()` in `backend/main.py`).
- **Recommended Render start command:** `python -m uvicorn backend.main:app --host 0.0.0.0 --port $PORT`.
- **Dependency isolation check (AST scan of `backend/`):** Top-level imports are limited to stdlib + `fastapi`, `google`, `httpx`, `httpx2`, `langchain_core`, `langchain_google_genai`, `pydantic`, `pydantic_settings`, `sqlalchemy`, `sqlglot`, `starlette` (plus runtime `psycopg` / `uvicorn` / `python-dotenv`). **Zero imports of `streamlit`, `pandas`, `pyarrow`, `altair`, `numpy`, `pillow`, `pydeck`, `watchdog`, or `pytest`.**

| Component | File Path | Main Responsibility | Key Classes / Functions | Config Dependencies | Cloud Deployment Considerations | Future Modification |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| App factory & middleware | `backend/main.py` | FastAPI lifespan, `RequestIDMiddleware`, `CORSMiddleware`, router & exception handler wiring | `create_app()`, `RequestIDMiddleware`, `app` | `API_CORS_ORIGINS` | Lazy DB/LLM init (no startup crash); CORS forbids `*` and omits `Authorization` header | Add `"Authorization"` to `allow_headers` & optional auth/rate-limit middleware only if approved (M13/M16) |
| Configuration | `backend/config.py` | Pydantic Settings validation, secret getters, redacted summaries | `Settings`, `DatabaseConfigError`, `LLMConfigError`, `get_settings()` | `DATABASE_URL`, `GOOGLE_API_KEY`, `GEMINI_MODEL`, `DB_*`, `LLM_*`, `QUERY_*`, `EXPLAIN_*`, `API_CORS_ORIGINS` | Loads `.env` locally, env vars in cloud; no silent model fallback | Optional auth/rate-limit env settings if approved (M13/M16) |
| Engine & pooling | `backend/database.py` | SQLAlchemy 2.x pooled `postgresql+psycopg` engine, credential scrubbing, readiness probe | `create_db_engine()`, `get_engine()`, `dispose_engine()`, `check_database_connection()`, `sanitize_error_message()`, `wrap_database_error()` | `DATABASE_URL`, `DB_POOL_SIZE`, `DB_MAX_OVERFLOW`, `DB_POOL_TIMEOUT`, `DB_POOL_RECYCLE`, `DB_CONNECT_TIMEOUT`, `DB_ECHO` | Does **not** set `prepare_threshold=None`; relies on `?sslmode=require` in URL; line 101 message cites `"local postgresql-x64-17 service"` | Use Supabase Session Pooler (`:5432`); reduce pool size (`2–3`); generalize error text (M13) |
| DI container | `backend/api/dependencies.py` | App-scoped lazy singletons (`SchemaIntrospector` cache, `QueryExecutor` semaphore, `GeminiService`) | `AppServices`, `get_*()` providers | `Settings` | Safe per-process singletons; semaphore is process-local (not shared across replicas) | None required for single-instance Render deploy |
| Error handling & logging | `backend/api/errors.py` | Standardized `ErrorAPIResponse`, `X-Request-ID`, secret scrubbing, safe `500` structured logging | `resolve_request_id()`, `sanitize_api_error_message()`, `build_validation_error_response()`, `build_execution_error_response()`, `resolve_exception_mapping()`, `register_exception_handlers()` | `DEFAULT_REQUEST_ID_HEADER` | Logs `request_id`, `error_type`, `http_method`, `path`, `status_code` on `querymate.api.errors` without secrets/SQL/query strings | Optional JSON log formatter for log aggregation (M13/M16) |
| Health routes | `backend/api/routes/health.py` | `/health/live` (zero I/O) and `/health` (DB probe + redacted LLM config) | `health_live()`, `health_ready()` | `Settings`, `check_database_connection` | Use `/health/live` for Render health checks so DB pause does not trigger restart loops | None required |
| Schema route | `backend/api/routes/schema.py` | Sanitized structural schema metadata (no defaults, comments, indexes) | `get_schema()` | `SchemaIntrospector` | `?refresh=true` bypasses cache without auth/rate limit | Protect behind auth/rate limit if publicly exposed (M13/M16) |
| Query route | `backend/api/routes/query.py` | Orchestrates M3 → M5 → M6 → M7 → `APIExecutionPayload` → `ResultExplainer` | `run_query()` | All M3–M7 services | Unauthenticated caller controls `max_rows` (≤1000), `timeout_ms` (≤30s), `force_schema_refresh` | Protect behind auth/BFF/rate limit before public exposure (M13/M16) |
| Schema introspection | `backend/services/schema_introspector.py` | Dynamic SQLAlchemy Inspector reflection + thread-safe TTL cache | `SchemaIntrospector`, `get_schema_metadata()`, `clear_schema_cache()` | `DB_SCHEMA`, `SCHEMA_CACHE_TTL_SECONDS` | Runs `SELECT current_database()` + reflection; base tables only (views excluded); works with Session pooler | None required |
| Schema serializer | `backend/services/schema_serializer.py` | Deterministic structural text context for Gemini (excludes comments, defaults, indexes) | `SchemaContextSerializer`, `serialize_schema_context()` | `DatabaseSchema` | Pure in-memory, zero secrets/rows | None required |
| Gemini LLM client | `backend/services/gemini_service.py` | `ChatGoogleGenerativeAI` wrapper, single-owner SDK retries, typed errors, key scrubbing | `GeminiService`, `LLMServiceError` hierarchy, `sanitize_llm_error_message()` | `GOOGLE_API_KEY`, `GEMINI_MODEL`, `LLM_*` | Maps HTTP `400 API_KEY_INVALID` → `LLMAuthenticationError` (`503`); keep key server-side on Render | None required |
| NL2SQL prompts & service | `backend/services/nl2sql_prompts.py`, `nl2sql_service.py` | Untrusted-input XML-separated prompts, structured JSON parsing, empty-schema short-circuit | `build_nl2sql_prompts()`, `NL2SQLService` | `SchemaIntrospector`, `SchemaContextSerializer`, `GeminiService` | Zero SQL execution; enforces `is_validated=False` | None required |
| SQL validation | `backend/services/sql_validator.py`, `_sql_schema_resolver.py` | SQLGlot `30.40.0` PostgreSQL parser, read-only AST allowlist/denylist, function & catalog blocks, schema scope resolution | `SQLValidator`, `validate_sql()`, `validate_nl2sql_response()` | `SQLValidationPolicy` | Stateless CPU-only validation; defense-in-depth | None required |
| Safe query execution | `backend/services/query_executor.py` | 10-point M5/M6 gate, `BoundedSemaphore`, `SET TRANSACTION READ ONLY`, `SET LOCAL` timeouts/`search_path`, `stream_results=True`, `fetchmany(max_rows+1)`, rollback | `QueryExecutor`, `execute_validated_query()` | `QUERY_TIMEOUT_MS`, `QUERY_LOCK_TIMEOUT_MS`, `QUERY_IDLE_TX_TIMEOUT_MS`, `QUERY_MAX_ROWS`, `QUERY_FETCH_BATCH_SIZE`, `QUERY_MAX_CONCURRENCY` | **`stream_results=True` (server-side cursor) requires Supabase Session Pooler (`:5432`) or Direct — NOT Transaction Pooler (`:6543`)** | None if using Session Pooler `:5432` |
| Result explanation | `backend/services/result_explainer.py` | PII-masked, row/cell/payload-bounded Gemini explanations with failure isolation | `ResultExplainer`, `explain_query_result()` | `EXPLAIN_*`, `GeminiService` | Zero raw SQL/credentials sent to Gemini; masks `email`, `phone` + opt-in columns as `[REDACTED]` | None required |
| API models & PII gate | `backend/models/api.py` | Frozen `extra="forbid"` DTOs, `APIExecutionPayload` invariant enforcing `[REDACTED]` | `QueryAPIRequest`, `QueryAPIResponse`, `APIExecutionPayload`, `SchemaAPIResponse`, `HealthAPIResponse`, `ErrorAPIResponse` | — | Authoritative response contract; `Decimal` preserved as strings; positional rows | Mirror identically in Next.js TypeScript DTOs (M14) |

---

## 3. Existing Streamlit Frontend Audit (Stage 4)

- **Entry point:** `frontend/app.py` (independent process, zero `backend.*` imports, reads only `QUERYMATE_API_*` from `os.environ`, never loads `.env`).
- **Session state (`frontend/state.py`):** Tracks `current_question`, `pending_question`, `is_submitting`, `initial_load_done`, `health_status`, `schema_data`, `schema_error`, `schema_name_input`, `active_result`, `active_result_is_previous`, `latest_notice`, `latest_error`, `query_history` (bounded lightweight metadata only, default `20`), `last_history_key`.
- **Theme (`frontend/styles/theme.py`):** Static dark CSS only (`unsafe_allow_html=True` strictly limited to `_STATIC_THEME_CSS`).

| Existing Streamlit Feature | Backend API Used | Next.js Equivalent (`web/`) | Implementation Notes |
| :--- | :--- | :--- | :--- |
| Branding & Backend/DB/AI readiness metrics + Refresh Status (`header.py`) | `GET /health` (parses `200` & `503`) | Top status bar component + manual refresh button | Add explicit Render cold-start / waking-up indicator |
| Sidebar schema browser & optional `schema_name` input + Refresh Schema (`schema_panel.py`) | `GET /api/v1/schema?schema_name=&refresh=` | Collapsible sidebar/drawer with table/column accordions + relationship list | Omit defaults/comments/indexes (already omitted by API) |
| Recent Queries history list (metadata only; click reloads question) (`schema_panel.py`, `state.py`) | None (client-side session state) | `localStorage` + React state (bounded, e.g., 20 entries) | Never persist rows/secrets; reload input only without auto-executing |
| Example prompt chips (4 e-commerce questions) (`query_form.py`) | None (populates input) | Prompt suggestion chips | Keep excluded-cancelled-orders wording |
| Question input + client-side validation (`query_form.py`, `validators.py`) | `POST /api/v1/query` (on submit) | Controlled textarea + Zod/TypeScript validator | Mirror `3..2000` chars, control-char rejection, alphanumeric check |
| Collapsed Advanced Options (`business_context`, `max_rows`, `timeout_ms`, `include_explanation`, `force_schema_refresh`, `additional_masked_columns`) (`query_form.py`) | `POST /api/v1/query` | Collapsible advanced settings panel | Mirror exact bounds (`max_rows 1..1000`, `timeout_ms 100..30000`, `<=50` masked cols) |
| Double-submit guard & spinner (`app.py`, `state.py`) | `POST /api/v1/query` (no auto-retry) | Disabled submit button + loading skeleton | Warn clearly during slow Render wake-up |
| Validated SQL panel + badges + assumptions + warnings (`sql_panel.py`) | `POST /api/v1/query` response | Code block panel with copy button + badges | Never render rejected or unvalidated SQL |
| Results metrics + truncation/PII notices + duplicate-column & Decimal-safe table (`results_panel.py`, `formatting.py`) | `POST /api/v1/query` response | Metrics strip + scrollable data table keyed by column index | Handle positional `rows[][]` & keep `Decimal` strings exact (no `Number()` coercion) |
| Formula-injection-safe masked CSV download (`results_panel.py`, `formatting.py`) | None (client-side over API-masked rows) | Client-side UTF-8 Blob download | Replicate `=`, `+`, `-`, `@`, `\t`, `\r` prefix neutralization (`'`) |
| AI Explanation panel (4 states: `explained`, `empty_result`, `skipped`, `unavailable`) (`explanation_panel.py`) | `POST /api/v1/query` response | Explanation card with truncation & masked-column note | Keep SQL & results visible when `unavailable` |
| Conversational notices (`ambiguous`, `unsupported`, `insufficient_schema`) (`explanation_panel.py`) | `POST /api/v1/query` response | Distinct info/warning callouts | Preserve prior `active_result` visibly |
| Sanitized error banner + `Validation details` expander + reference ID (`explanation_panel.py`, `formatting.py`) | `ErrorAPIResponse` (`X-Request-ID`) | Alert banner + expandable issue list + copyable `request_id` | Never expose raw rejected SQL or stack traces |

**Preservation:** `frontend/` remains untouched as the reference implementation and local fallback.

---

## 4. Database & Migration Audit (Stage 5)

Live metadata inspected **strictly read-only** (`SET TRANSACTION READ ONLY` + rollback, zero credentials printed) as `querymate_app` against `postgresql+psycopg://querymate_app@localhost:5432/querymate_db`:

- **Server version:** `PostgreSQL 17.12 on x86_64-windows, compiled by msvc-19.44.35230, 64-bit`
- **Database / Encoding / Size:** `querymate_db` · `UTF8` · `8382 kB`
- **Extensions:** `plpgsql` (`1.0`) only — zero custom extensions required!
- **Views / Functions:** `0` views, `0` user-defined functions in `public`.
- **RLS status (local):** `relrowsecurity = false` on all 4 tables.

### Tables, Row Counts & Columns

| Table | Rows | Primary Key | Unique / Check / Foreign Key Constraints | Secondary Indexes |
| :--- | ---: | :--- | :--- | :--- |
| `public.customers` | `22` | `customer_id` (`INTEGER IDENTITY BY DEFAULT`) | `uq_customers_email` (`email`) | `idx_customers_country` |
| `public.products` | `16` | `product_id` (`INTEGER IDENTITY BY DEFAULT`) | `uq_products_name` (`product_name`); `chk_products_price_positive` (`price > 0`); `chk_products_stock_nonnegative` (`stock_quantity >= 0`) | `idx_products_category` |
| `public.orders` | `36` | `order_id` (`INTEGER IDENTITY BY DEFAULT`) | `fk_orders_customer` (`customer_id` → `customers.customer_id` `ON DELETE RESTRICT`); `chk_orders_status_valid` (`pending`, `processing`, `shipped`, `delivered`, `cancelled`); `chk_orders_total_nonnegative` (`total_amount >= 0`) | `idx_orders_customer_id`, `idx_orders_order_date`, `idx_orders_order_status` |
| `public.order_items` | `72` | `order_item_id` (`INTEGER IDENTITY BY DEFAULT`) | `fk_order_items_order` (`order_id` → `orders.order_id` `ON DELETE CASCADE`); `fk_order_items_product` (`product_id` → `products.product_id` `ON DELETE RESTRICT`); `chk_order_items_quantity_positive` (`quantity > 0`); `chk_order_items_unit_price_positive` (`unit_price > 0`); `chk_order_items_subtotal_exact` (`subtotal = round(quantity::numeric * unit_price, 2)`) | `idx_order_items_order_id`, `idx_order_items_product_id` |

*(Total rows: `146`. Exact column definitions verified: `customers` 9 cols, `products` 7 cols, `orders` 5 cols, `order_items` 6 cols. Full schema DDL in [database/init.sql](../database/init.sql).)*

### Sequences & Privileges (Local)
- **Sequences:** `customers_customer_id_seq`, `order_items_order_item_id_seq`, `orders_order_id_seq`, `products_product_id_seq` (`integer`, `start_value=1`, `increment_by=1`; `last_value` hidden from `querymate_app` because it lacks sequence `SELECT`).
- **Role `querymate_app`:** `rolsuper=false`, `rolcreatedb=false`, `rolcreaterole=false`, `rolcanlogin=true`, `rolreplication=false`, `rolbypassrls=false`.
- **Database privileges:** `CONNECT=true`, `CREATE=false`, `TEMP=true` *(default PostgreSQL `PUBLIC` grant)*.
- **Schema `public` privileges:** `USAGE=true`, `CREATE=false`.
- **Table privileges (all 4 tables):** `SELECT=true`, `INSERT=false`, `UPDATE=false`, `DELETE=false`, `TRUNCATE=false`.

### Migration & Compatibility Assessment (Supabase)
- **Tools:** `pg_dump` / `pg_restore` (must run as `postgres` admin, NOT `querymate_app`) for backup; [database/init.sql](../database/init.sql) is clean, idempotent, and produces identical schema + 146 seed rows with zero ownership conflicts.
- **Connection mode:** Must use **Supavisor Session Pooler (`:5432`, IPv4+IPv6)** or Direct Connection (`:5432`, IPv6-only unless IPv4 add-on). **Transaction Pooler (`:6543`) is incompatible** with `query_executor.py` (`stream_results=True`) and `psycopg` 3 default prepared statements.
- **SSL:** Require `sslmode=require` (or `verify-full` with CA cert).
- **Supabase Data API / RLS warning:** Local `public` tables have `relrowsecurity=false`. On Supabase, disable Data API and/or revoke `anon`/`authenticated` grants + enable RLS (ensuring explicit `SELECT` policy if RLS is enabled for `querymate_app`).
- **Ownership:** Avoid restoring local `postgres` owner names directly (`--no-owner --no-privileges` if using `pg_restore`).

---

## 5. Deployment Configuration Audit (Stage 6)

| File | Assessment | Notes |
| :--- | :--- | :--- |
| `Dockerfile.backend` | Needs minor M13 update if Docker-deployed on Render | Hardcodes `--port 8000` (Render injects `$PORT`) and installs full `requirements.txt` (~1.05 GB image incl. Streamlit/Pandas/PyArrow/Pytest) |
| `Dockerfile.frontend` | Ready for local/demo Docker | Preserved Streamlit container (`requirements-frontend.txt`, non-root) |
| `compose.yaml` | Ready for local/demo Docker | Preserved; connects to external PG via `host.docker.internal` |
| `.dockerignore` | Ready | Excludes `.env`, `.git`, `.github`, tests, docs, `database/`, venvs |
| `.env.example` | Ready | Placeholders only; note `DB_*`, `QUERY_*`, `EXPLAIN_*`, `API_CORS_ORIGINS` live in `backend/config.py` / `README.md` / `docs/DEPLOYMENT.md` |
| `requirements.txt` | Preserved for dev/CI | Too heavy for Render 512 MB free tier; add `requirements-backend.txt` in M13 |
| `requirements-frontend.txt` | Ready | Minimal pinned Streamlit deps |
| `pytest.ini` | Ready | `--strict-markers`: `unit`, `integration`, `e2e` |
| `.github/workflows/ci.yml` | Verified green remotely (`Run #1`, `56s`) | Extend with `web/` lint/typecheck/test/build job in M14/M16 |
| `docs/DEPLOYMENT.md` | Accurate for local Docker/CI | Update in M17 with Vercel + Render + Supabase runbook |
| `README.md` | Accurate for M1–M10 | Update in M17 once cloud stack is live |

**Can the backend run on Render without code changes?**
Yes — via native Python 3.13 (`python -m uvicorn backend.main:app --host 0.0.0.0 --port $PORT`) using Supabase Session Pooler (`:5432`) with `?sslmode=require`, though adding a lean `requirements-backend.txt` and generalizing the error text in `backend/database.py` is strongly recommended for reliability and clarity on Render's 512 MB RAM tier.

---

## 6. Security Assessment for Public Cloud Exposure (Stage 7)

| ID | Severity | Finding | Evidence / File | Required Mitigation |
| :--- | :--- | :--- | :--- | :--- |
| SEC-01 | **HIGH** | No end-user authentication on `POST /api/v1/query` or `GET /api/v1/schema` | `backend/api/routes/query.py`, `schema.py` | Add demo access gate / auth (or Next.js BFF server-side auth) before unrestricted public exposure |
| SEC-02 | **HIGH** | No per-IP or per-user rate limiting; billable Gemini quota & DB pool exposed | `backend/main.py`, `query.py` | Add rate limiting at API gateway / Next.js BFF / FastAPI middleware before public exposure |
| SEC-03 | **HIGH** *(cloud migration risk)* | All 4 `public` tables have `relrowsecurity=false`; Supabase Data API exposes `public` via `anon` key by default | Local PG metadata check | In M12, disable Supabase Data API, revoke `anon`/`authenticated` grants, and/or enable RLS with explicit policy |
| SEC-04 | **MEDIUM** | Unauthenticated callers can amplify cost/load via `force_schema_refresh=true`, `max_rows=1000`, `timeout_ms=30000`, and `GET /api/v1/schema?refresh=true` | `backend/models/api.py`, `schema.py` | Pair with SEC-01/SEC-02; consider tighter server-side defaults/caps for public demo mode |
| SEC-05 | **MEDIUM** | `CORSMiddleware` `allow_headers` omits `Authorization` and strict origin list complicates dynamic Vercel Preview URLs | `backend/main.py` | Prefer Next.js BFF proxy (Option 2) or update `allow_headers` + exact origin list if Option 1 with auth |
| SEC-06 | **MEDIUM** | `requirements.txt` contains unused frontend/test packages if installed on Render; no automated dependency vulnerability scanner in CI | `requirements.txt`, `ci.yml` | Add lean `requirements-backend.txt` (M13) and optional `pip-audit` / Dependabot review (M16) |
| SEC-07 | **LOW** | `GET /health` exposes database name, model identifier, and redacted runtime bounds (`timeout_seconds`, `max_attempts`, etc.) publicly; `/docs`/`/redoc`/`/openapi.json` enabled publicly | `backend/api/routes/health.py`, `main.py` | Acceptable for portfolio demo; consider hiding docs or trimming metadata in strict production |
| SEC-08 | **LOW** | `GET /api/v1/schema` exposes `check_constraints` (`sqltext`) to unauthenticated callers | `backend/models/api.py` | Structural only (no rows/defaults/comments/indexes); gated once SEC-01 is resolved |
| SEC-09 | **LOW** | Process-local `BoundedSemaphore` does not coordinate concurrency across multiple Render instances | `backend/services/query_executor.py` | Single-instance on Render free tier works; document if scaling horizontally |
| SEC-10 | **INFORMATIONAL** | `querymate_app` has default PostgreSQL `TEMP` privilege on `querymate_db`; `SET TRANSACTION READ ONLY` blocks temp table creation inside query transactions | Local PG metadata check | Optionally `REVOKE TEMPORARY` on Supabase DB during M12 hardening |
| SEC-11 | **INFORMATIONAL** | Verified strong existing controls: SQLGlot AST allowlist/denylist, read-only tx, `SET LOCAL` timeouts & `search_path`, bounded cursor fetch, `querymate_app` `SELECT`-only role, `[REDACTED]` PII masking, formula-safe CSV, secret scrubbing, safe `500` logs, `X-Request-ID`, `.env` ignored & excluded from Docker | M2–M10 codebase | Preserve unchanged across M12–M17 |

**Assessment:** QueryMate is **NOT yet ready for unrestricted public internet deployment** due to `SEC-01` and `SEC-02` (and `SEC-03` once migrated to Supabase). Controlled private/demo deployment is feasible once M12 hardens Supabase and the team chooses an access-protection strategy (auth/BFF/rate limit).

---

## 7. Testing & Regression Audit (Stage 8)

- **Configuration:** `pytest.ini` (`testpaths = tests`, `addopts = --strict-markers`), `tests/conftest.py` (dependency-based auto-marking via `_LIVE_DB_FIXTURES = {"db_engine", "live_db_settings", "live_schema", "live_settings"}`).
- **Live verified inventory (read-only `-p no:cacheprovider`, `PYTHONDONTWRITEBYTECODE=1`):**
  - `unit` (`-m "not integration and not e2e"`): **`425 / 506` collected** — **freshly executed offline in M11: `425 passed, 81 deselected, 2 warnings in 39.35s` (exit `0`)**
  - `integration` (`-m integration`): **`80 / 506` collected** (requires live PostgreSQL 17; NOT re-run in M11; last passed in M10 release at `80/80`)
  - `e2e` (`-m e2e`): **`1 / 506` collected** (launches real Uvicorn subprocess + PostgreSQL 17; NOT re-run in M11; last passed in M10 release at `1/1`)
- **Known warnings:** `2` offline (`23` full suite) benign `langchain_google_genai` `UserWarning` notices that `gemini-3.5-flash-lite` uses fixed sampling defaults and ignores `temperature`.
- **Tests that must NOT run against production Supabase:**
  - `tests/test_query_execution_integration.py` (tests `25006` / `57014` live edge cases), `tests/test_api_integration.py` (live concurrency saturation), `tests/test_e2e_http.py` (spawns Uvicorn with local settings), and `tests/test_database_integration.py` (expects local seed assumptions and `querymate_db` name). Keep these pointed exclusively at local PostgreSQL 17.
- **Preservation strategy for M11–M17:** Run `pytest -m "not integration and not e2e" -q` on every PR via GitHub Actions; keep full `506`-test local regression mandatory whenever `backend/` or `frontend/` changes; add separate Node/Vitest tests inside `web/` during M14.
