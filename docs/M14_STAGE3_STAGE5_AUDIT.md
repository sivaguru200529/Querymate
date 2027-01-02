# QueryMate — M14 Stage 3.5: PostgreSQL Persistence Audit & Implementation Plan

**Date:** `2026-12-30`  
**Branch:** `feat/m14-nextjs-frontend`  
**Status:** **`STAGE 0 AUDIT ONLY — BLOCKED PENDING DECISIONS & APPROVAL`**

> **Strict Scope Notice:** Zero database tables, migrations, roles, backend routes, BFF routes, frontend components, environment variables, dependencies, or existing docs were created or modified in this stage. This document records verified codebase findings alongside proposed designs clearly labeled **`VERIFIED`**, **`PROPOSED`**, **`ASSUMPTION`**, **`BLOCKED`**, or **`REQUIRES APPROVAL`**.

---

## 1. Git Audit (`VERIFIED`)

| Check | Result |
| :--- | :--- |
| Current branch | `feat/m14-nextjs-frontend` |
| HEAD commit | `be43742` (`feat(m13): complete production deployment verification`) |
| Recent commits | `be43742`, `b375499`, `23a423d`, `26178c6`, `74f671e` |
| Modified tracked files | `.gitignore` (`+9` lines, prior M14 stage; LF→CRLF warning only) |
| Untracked M14 docs | `M14_STAGE1_FOUNDATION.md`, `M14_STAGE2_DESIGN_SYSTEM.md`, `M14_STAGE3_AUTHENTICATION_BFF.md`, `M14_STAGE3_STAGE0_AUDIT.md`, `M14_STAGE3_STAGE3_AUDIT.md`, `M14_STAGE3_STAGE3_FRONTEND_INTEGRATION.md`, `M14_STAGE3_STAGE4_AUDIT.md`, `M14_STAGE3_STAGE4_QUERY_EXPERIENCE.md` |
| Untracked app dir | `web/` (all Stage 1–3.4 files present) |
| Unrelated changes | None detected; zero files modified, reset, stashed, committed, or pushed |

---

## 2. Backend & Database Architecture Findings (`VERIFIED` + `BLOCKED` Constraint)

### Existing Architecture (`VERIFIED`)
1. **ORM / Driver:** SQLAlchemy `2.1.10` + psycopg `3.3.10` + Pydantic `2.14.4` (`requirements-backend.txt`, `55` pinned runtime packages).
2. **Engine & Pooling (`backend/database.py`, `backend/config.py`):** Single lazy pooled `Engine` driven by `DATABASE_URL` (`pool_size=5`, `max_overflow=5`, `pool_timeout=10`, `pool_recycle=1800`, `connect_timeout=5`, `pool_pre_ping=True`). Centralized `get_db()` and `get_db_session()` exist, though M1–M13 endpoints use `AppServices` in `backend/api/dependencies.py` with `SchemaIntrospector` and `QueryExecutor`.
3. **Migration Framework:** **None** (no Alembic or migration table). Schema setup uses standalone idempotent SQL scripts (`database/init.sql`, M12 Part A/B scripts).
4. **Database Schema (`database/init.sql`):** Exactly `4` business tables in `public`: `customers`, `products`, `orders`, `order_items` (`146` rows total). No `users`, `workspaces`, `query_history`, or `saved_queries` tables exist.
5. **Error Handling (`backend/database.py`, `backend/api/errors.py`):** Centralized credential scrubbing (`sanitize_error_message`, `sanitize_api_error_message`) and `ErrorAPIResponse` envelope with `X-Request-ID`.
6. **CORS (`backend/main.py`):** `allow_methods=["GET", "POST", "OPTIONS"]` (does not affect server-to-server Next.js BFF calls, though worth noting if direct browser calls are ever considered).
7. **Rate Limiting (`backend/api/security.py`):** Process-local sliding-window limiter covers only `POST /api/v1/query`, `GET /api/v1/schema`, and auth failures (does not yet cover persistence endpoints).

### Critical Database Role Constraint (`BLOCKED` / `REQUIRES APPROVAL`)
Verified in `docs/M12_SECURITY_DESIGN.md` and `docs/M12_STAGE4_EXECUTION_REPORT.md` (both local `querymate_db` and Supabase PostgreSQL `17.12`):
- The FastAPI runtime role **`querymate_app`** enforces:
  - `default_transaction_read_only = on` (writes fail with `SQLSTATE 25006`)
  - `SELECT` **only** on `public.{customers, products, orders, order_items}` (`INSERT`/`UPDATE`/`DELETE`/`TRUNCATE`/`CREATE` fail with `SQLSTATE 42501`)
  - Zero sequence privileges and zero access to other schemas
- `backend/services/query_executor.py` also enforces `SET TRANSACTION READ ONLY` and `tx.rollback()` on every NL2SQL query.
- **Architectural blocker:** **`querymate_app` cannot write to `query_history` or `saved_queries`**, and **MUST NOT** be granted write privileges because doing so would weaken QueryMate's defense-in-depth read-only boundary for AI-generated SQL.
- **Schema-isolation hazard:** If persistence tables were placed in `public`, `SchemaIntrospector` (defaulting to `db_schema="public"`) would risk exposing them if granted to `querymate_app`.

**Recommended Resolution (`PROPOSED` / `REQUIRES APPROVAL`):**
- Create a **dedicated non-`public` schema** (e.g., **`querymate_meta`**) exclusively for `query_history` and `saved_queries`.
- Create a **second least-privilege PostgreSQL role** (e.g., **`querymate_meta_app`**) with:
  - `LOGIN`, `NOSUPERUSER`, `NOCREATEDB`, `NOCREATEROLE`, `NOINHERIT`, `NOREPLICATION`, `NOBYPASSRLS`, zero role memberships.
  - `CONNECT` on DB, `USAGE` **only** on `querymate_meta` (`CREATE` denied).
  - `SELECT, INSERT, UPDATE, DELETE` **only** on `querymate_meta.{query_history, saved_queries}` (zero grants on `public` business tables).
  - Explicit RLS policies targeting `querymate_meta_app` on Supabase (Data API stays OFF; `anon`/`authenticated`/`service_role` receive zero grants on `querymate_meta`).
- Configure a **second environment variable** (`METADATA_DATABASE_URL`) and a **second lazy pooled SQLAlchemy `Engine`** in FastAPI (`backend/database.py` + `backend/config.py`) strictly for the persistence repository/service. Keep `DATABASE_URL` (`querymate_app`) strictly read-only for `SchemaIntrospector` and `QueryExecutor`.
- **Fallback behavior:** If `METADATA_DATABASE_URL` is unset (e.g., minimal local/test setups), history/saved-query endpoints return `503 METADATA_DB_UNAVAILABLE` cleanly while existing `/health`, `/api/v1/schema`, and `/api/v1/query` remain operational (optional graceful degradation).

---

## 3. Authentication & Record Ownership Audit (`VERIFIED` + `BLOCKED` Decision)

### Verified Identity Facts (`VERIFIED`)
1. **Stage 3.1 Session (`web/src/lib/auth/session.server.ts`):** Payload is strictly `{ v: 1, sub: "demo", iat, exp, jti }`.
   - `sub` is always the constant string `"demo"` (shared `QUERYMATE_DEMO_PASSCODE`).
   - `jti` is a random 16-byte nonce generated per login — **NOT** a stable user ID (changes on every login and differs across devices).
2. **Stage 3.2 BFF → FastAPI (`web/src/lib/backend/client.server.ts`, `backend/api/security.py`):** Sends a **single shared `API_ACCESS_TOKEN`** Bearer token. FastAPI receives zero per-user identity claim.
3. **Database Identity:** No `users`, `accounts`, `tenants`, or `workspaces` table exists.

### Ownership Options Evaluated

| Option | Description | Pros | Cons / Risks | Status |
| :--- | :--- | :--- | :--- | :--- |
| **Option A — Single Shared Demo Workspace** | Fixed **server-side** constant `owner_id = "demo_workspace"` (never browser-supplied) | Matches existing shared passcode & `API_ACCESS_TOKEN` architecture; persists across refresh, restart, logout/login, and devices; minimal scope | **Zero per-user isolation:** anyone with the demo passcode can read, edit, or delete all demo history and saved queries | **`RECOMMENDED` for M14 Stage 3.5 (`REQUIRES APPROVAL`)** |
| **Option B — Individual User Identity** | Add persistent user accounts/auth (passwords or OAuth/OIDC/Supabase Auth), user table, per-user signed claims BFF → FastAPI | True multi-user isolation & private history | Major redesign of Stage 3.1/3.2 auth + FastAPI middleware + secrets/email/reset lifecycle; belongs in its own milestone (e.g., M16) | `PROPOSED` (future milestone) |
| **Option C — Existing Ownership Mechanism** | Reuse existing tenant/workspace/account model | None | **Does not exist** in repository | `UNAVAILABLE` |

> **Important Rule:** Do **NOT** use `jti` as an `owner_id` (history would vanish on every logout/login and across devices). Do **NOT** trust an `owner_id` sent by the browser. Include an `owner_id` column and composite index `(owner_id, ...)` in the schema now so Option B can be layered later without schema rewrites.

---

## 4. Query Contract & Sensitive Data Audit (`VERIFIED` + `PROPOSED` Policy)

### Data Available After `POST /api/v1/query` (`VERIFIED`)
- **Request:** `question`, `business_context`, `schema_name`, `force_schema_refresh`, `max_rows`, `timeout_ms`, `include_explanation`, `additional_masked_columns`.
- **Success (`200 OK`):** `request_id`, `status` (`succeeded | empty | ambiguous | unsupported | insufficient_schema`), `question`, `sql` (M6 normalized SQL; `null` for non-generated), `explanation_note`, `assumptions`, `clarification_question`, `validation` (`referenced_tables`, `warnings`), `execution` (`columns`, `rows`, `metadata.{database_name, schema_name, row_count, truncated, max_rows, timeout_ms, duration_ms, executed_at, read_only_enforced}`, `masked_columns`), `explanation` (decoupled), `warnings`.
- **Error Responses:** `400`, `422` (`SQL_VALIDATION_FAILED`, `EXECUTION_REJECTED`, `INVALID_REQUEST`), `429` (`EXECUTOR_BUSY`, `LLM_RATE_LIMITED`), `500` (`EXECUTION_FAILED`, `INTERNAL_SERVER_ERROR`), `502` (`LLM_UPSTREAM_ERROR`), `503` (`DATABASE_UNAVAILABLE`, `LLM_UNAVAILABLE`), `504` (`QUERY_TIMEOUT`, `LLM_TIMEOUT`).

### Sensitive Data Policy (`PROPOSED` / `REQUIRES APPROVAL`)
- **DO NOT persist `execution.rows`** (no full query results, no customer/business data rows, no unmasked PII).
- **DO NOT persist** raw exceptions, stack traces, API tokens, passcodes, database URLs, or full `explanation` text by default (re-running retrieves fresh masked results & explanations).
- **Store metadata only:** question, optional `business_context`, `schema_name`, query settings, status, sanitized `error_code`, `row_count`, `execution_duration_ms`, `truncated`, `request_id`, `database_name`, `referenced_tables`, `masked_columns`, `warnings`, and timestamp.
- **`generated_sql` storage trade-off:** Storing `generated_sql` (M6 normalized read-only SQL) is useful for inspection on `/history`, **but note** literal filter values typed in `question` (e.g., an email or name) can appear inside `WHERE` clauses. Because `question` itself is already persisted and `execution.rows` are excluded, storing `generated_sql` (nullable, truncated safely if oversized, **never** directly re-executed!) is reasonable for a demo workspace — **confirm explicitly during approval** whether to persist `generated_sql` or omit it.
- **Re-execution safety rule:** Clicking "Run again" on history or saved queries **MUST** send `question` + `business_context` + `schema_name` + supported settings back through `POST /api/backend/query` (M5 → M6 → M7). Stored `generated_sql` is **display-only** and must never be executed directly.

---

## 5. Frontend Audit (`VERIFIED`)

- `web/src/app/history/page.tsx`: Static `PlaceholderPage` (`"Stage 5 · Client Session Only"`, `"No query history yet"`). Zero mock data.
- `web/src/app/saved/page.tsx`: Static `PlaceholderPage` (`"Future Enhancement"`, `"No saved queries"`). Zero mock data.
- `web/src/components/query/query-workspace.tsx`: Live Stage 3.4 workspace with in-memory `sessionHistory` (max `10` items, zero `localStorage`), reusing `useAuth()`, `useBackendHealth()`, `submitBackendQuery()`, and UI primitives (`Badge`, `Button`, `Card`, `Input`, `Spinner`, `Textarea`).
- `web/src/lib/backend/browser-client.ts`: Needs history & saved-query helpers reusing `CSRF_HEADER_NAME` / `CSRF_HEADER_VALUE` and `parseErrorInfo()`.
- **Navigation & design system:** Preserve existing Stage 2 dark-first tokens and Stage 3.4 query experience; no new design system or npm dependencies required.
- **Note on `/query?historyId=...` or `?savedId=...`:** Reopening a record cleanly pre-fills `QueryWorkspace` (read-only metadata + editable composer) without auto-firing billable Gemini calls unless the user explicitly clicks **Run Query** (or confirms **Run**).

---

## 6. Proposed PostgreSQL Schema (`PROPOSED` — Schema `querymate_meta`, NOT Created)

Uses PostgreSQL 17 native `gen_random_uuid()`, `TIMESTAMPTZ`, explicit `CHECK` constraints, and zero redundant result rows.

### Table A: `querymate_meta.query_history`
```sql
CREATE TABLE querymate_meta.query_history (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id                VARCHAR(128) NOT NULL,          -- Server-enforced constant ('demo_workspace') for Option A
    request_id              VARCHAR(128) NOT NULL,
    question                TEXT NOT NULL CHECK (char_length(question) BETWEEN 3 AND 2000),
    business_context        TEXT CHECK (business_context IS NULL OR char_length(business_context) <= 2000),
    schema_name             VARCHAR(128),
    query_settings          JSONB NOT NULL DEFAULT '{}'::jsonb, -- Strictly validated allowlist: max_rows, timeout_ms, include_explanation, force_schema_refresh, additional_masked_columns
    database_name           VARCHAR(256),
    generated_sql           TEXT,                           -- Nullable; display-only (REQUIRES APPROVAL)
    status                  VARCHAR(32) NOT NULL CHECK (status IN (
                                'succeeded', 'empty', 'ambiguous', 'unsupported',
                                'insufficient_schema', 'validation_failed', 'failed', 'timed_out'
                            )),
    error_code              VARCHAR(64),                    -- Sanitized APIErrorCode only; never raw exception text
    row_count               INTEGER CHECK (row_count IS NULL OR row_count >= 0),
    truncated               BOOLEAN,
    execution_duration_ms   DOUBLE PRECISION CHECK (execution_duration_ms IS NULL OR execution_duration_ms >= 0),
    referenced_tables       JSONB NOT NULL DEFAULT '[]'::jsonb,
    masked_columns          JSONB NOT NULL DEFAULT '[]'::jsonb,
    warnings                JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Cursor pagination: newest-first per owner
CREATE INDEX idx_query_history_owner_created_id
    ON querymate_meta.query_history (owner_id, created_at DESC, id DESC);

-- Filter by status + cursor pagination
CREATE INDEX idx_query_history_owner_status_created
    ON querymate_meta.query_history (owner_id, status, created_at DESC, id DESC);

-- Safe deduplication lookup by request_id per owner
CREATE UNIQUE INDEX uq_query_history_owner_request_id
    ON querymate_meta.query_history (owner_id, request_id);
```

### Table B: `querymate_meta.saved_queries`
```sql
CREATE TABLE querymate_meta.saved_queries (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id                VARCHAR(128) NOT NULL,
    name                    VARCHAR(120) NOT NULL CHECK (char_length(btrim(name)) BETWEEN 1 AND 120),
    description             TEXT CHECK (description IS NULL OR char_length(description) <= 1000),
    question                TEXT NOT NULL CHECK (char_length(question) BETWEEN 3 AND 2000),
    business_context        TEXT CHECK (business_context IS NULL OR char_length(business_context) <= 2000),
    schema_name             VARCHAR(128),
    query_settings          JSONB NOT NULL DEFAULT '{}'::jsonb, -- Strictly validated allowlist matching QueryAPIRequest
    version                 INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1), -- Optimistic concurrency check on PATCH
    created_at              TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Enforce case-insensitive unique name per owner (friendly 409 Conflict)
CREATE UNIQUE INDEX uq_saved_queries_owner_lower_name
    ON querymate_meta.saved_queries (owner_id, lower(name));

-- Listing newest-updated first
CREATE INDEX idx_saved_queries_owner_updated_id
    ON querymate_meta.saved_queries (owner_id, updated_at DESC, id DESC);
```

### Design Choices & Trade-offs
- **Explicit columns vs. `JSONB`:** Core queryable/indexed fields (`owner_id`, `status`, `name`, `question`, `schema_name`, `row_count`, `execution_duration_ms`, `created_at`, `updated_at`) use explicit typed columns; only bounded optional query-option bags (`max_rows`, `timeout_ms`, `include_explanation`, `force_schema_refresh`, `additional_masked_columns`) use strictly validated `JSONB` (`query_settings`) so schema stays clean as optional request flags evolve.
- **Search strategy:** Parameterized `ILIKE` with escaped `%`/`_`/`\` wildcards (`ESCAPE '\'`) against `question` / `name` / `description` (bounded length `<=200` chars). Fast and zero-extension for demo-scale workloads (`<10k` rows); `pg_trgm` GIN index can be added later only if volume warrants it.
- **Pagination strategy:** **Keyset/cursor pagination** `(created_at, id)` using opaque base64url cursor (`limit` `1..100`, default `25`) — avoids offset drift on concurrent inserts/deletes and uses the composite index cleanly.
- **Retention:** No automatic background purge job in Stage 3.5; document optional manual/cron retention (e.g., 90 days) as a future ops task.
- **Concurrent updates:** `version` integer column checked on `PATCH` (`WHERE id = :id AND owner_id = :owner_id AND version = :version`), returning `409 Conflict` on stale writes.
- **Automatic history recording:** Record history **inside FastAPI `POST /api/v1/query`** (best-effort, non-fatal — if metadata write fails, log a secret-free warning and still return the query result so users never lose executed results!). Client cannot forge history entries.

---

## 7. Proposed API & Next.js BFF Architecture (`PROPOSED` — Not Implemented)

Browser never talks to FastAPI or PostgreSQL directly:  
**Next.js UI → Next.js BFF (`/api/backend/*`) → FastAPI (`/api/v1/*`) → PostgreSQL (`querymate_meta` via `querymate_meta_app`)**

### FastAPI Endpoints (`PROPOSED`)
| Method | Path | Purpose | Status Codes |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/v1/query-history` | List history (`limit`, `cursor`, `q`, `status`) | `200`, `400/422`, `401`, `429`, `503` |
| `GET` | `/api/v1/query-history/{id}` | Get single history record (owner-scoped) | `200`, `404`, `401`, `422`, `503` |
| `DELETE` | `/api/v1/query-history/{id}` | Delete single history record | `200/204`, `404`, `401`, `422`, `503` |
| `DELETE` | `/api/v1/query-history` | Clear owner history *(requires explicit confirmation; `REQUIRES APPROVAL`)* | `200`, `401`, `429`, `503` |
| `GET` | `/api/v1/saved-queries` | List saved queries (`limit`, `cursor`, `q`) | `200`, `400/422`, `401`, `429`, `503` |
| `POST` | `/api/v1/saved-queries` | Create saved query | `201`, `400/422`, `409`, `401`, `429`, `503` |
| `GET` | `/api/v1/saved-queries/{id}` | Get single saved query | `200`, `404`, `401`, `422`, `503` |
| `PATCH` | `/api/v1/saved-queries/{id}` | Rename/edit saved query (checks `version`) | `200`, `404`, `409`, `400/422`, `401`, `429`, `503` |
| `DELETE` | `/api/v1/saved-queries/{id}` | Delete saved query | `200/204`, `404`, `401`, `422`, `503` |

### Next.js BFF Routes (`PROPOSED`)
- `/api/backend/history/route.ts` (`GET`, optional `DELETE` if bulk-clear approved)
- `/api/backend/history/[id]/route.ts` (`GET`, `DELETE` — strict UUID regex check before calling FastAPI!)
- `/api/backend/saved-queries/route.ts` (`GET`, `POST`)
- `/api/backend/saved-queries/[id]/route.ts` (`GET`, `PATCH`, `DELETE` — strict UUID regex check!)

All BFF routes reuse:
- `requireAuthenticatedSession()` (`401`)
- `verifyCsrfRequest()` on `POST`, `PATCH`, `DELETE` (`403` — note `verifyCsrfRequest` requires `Content-Type: application/json`, custom header `X-QueryMate-Requested-With: 1`, `Origin`, and non-cross-site `Sec-Fetch-Site`!)
- Fixed `UPSTREAM_PATHS` allowlist in `client.server.ts` (never arbitrary URLs), server-side `API_ACCESS_TOKEN`, `no-store`, `redirect: "error"`, `X-Request-ID`, sanitized error envelopes, and bounded JSON body limits (`16 KB`).

---

## 8. UX Plan (`PROPOSED`)

### Query History (`/history`)
- Header with title, description, debounced search input, status filter (`All`, `Succeeded`, `Empty`, `Ambiguous`, `Unsupported`, `Insufficient schema`, `Validation failed`, `Failed`, `Timed out`), Refresh button, and optional Clear History (with explicit modal confirmation if approved).
- Server-side cursor pagination (`Load more` / `Next` button).
- Per-item display: question, status badge, timestamp, row count (if present), duration (if present), schema name, expandable detail view (generated SQL if stored, `business_context`, `error_code`, warnings, `request_id`).
- Actions: **Open in Workspace** (`/query?historyId=<uuid>` — pre-fills composer, zero auto-execution), **Run Again** (explicit action navigating to `/query` and running through `POST /api/backend/query`), **Save Query** (opens Save dialog), **Delete** (confirmation prompt).
- States: loading, empty history, empty search results, error + retry, `401` redirect.

### Saved Queries (`/saved`) & Save Dialog in `/query`
- Save dialog triggered from `/query` composer/result header or `/history` item: Name (required, `1..120` chars), Description (optional, `<=1000` chars), previews question/context/settings, handles `409 Conflict` duplicate-name errors cleanly.
- `/saved` page lists saved queries with search, cursor pagination, Open (`/query?savedId=<uuid>`), Run, Edit/Rename modal (sending `version`), Delete confirmation, created/updated timestamps.
- Strictly zero `localStorage` persistence; existing Stage 3.4 in-memory quick strip on `/query` can remain or stay clearly marked as session-quick-access.

---

## 9. Security & Reliability Review

1. **Ownership & IDOR:** Every query (`SELECT`, `UPDATE`, `DELETE`) MUST filter by `WHERE owner_id = :server_owner_id` — server-side constant for Option A (never from client body/query/header). Non-matching IDs return `404` (avoid leaking record existence).
2. **Read-Only Isolation:** Keep `querymate_app` strictly read-only (`public` only); isolate persistence in `querymate_meta` with `querymate_meta_app`.
3. **SQL Injection Prevention:** 100% parameterized SQLAlchemy Core/ORM queries; escape `%`, `_`, `\` in `ILIKE` search strings; validate UUID path params strictly (`uuid.UUID`).
4. **CSRF & Auth:** All BFF mutations enforce Stage 3.1 signed session + Stage 3.2 `verifyCsrfRequest()` (`Content-Type: application/json`, `X-QueryMate-Requested-With: 1`, `Origin`, `Sec-Fetch-Site`).
5. **No Direct SQL Execution:** Stored `generated_sql` is read-only display data; re-execution always invokes `POST /api/backend/query` (M5 → M6 → M7).
6. **Rate Limiting:** Add bounded read & mutation limits (e.g., `60/min` reads, `20/min` mutations) in `AccessGateAndRateLimitMiddleware` once approved.
7. **Input Bounds & Sanitization:** Enforce exact length/control-character bounds on `name`, `description`, `question`, `business_context`, `schema_name`, `query_settings`, `q`, `limit`, and `cursor`.
8. **Transaction & Failure Isolation:** History recording runs in its own short transaction on `querymate_meta_app` **after** `QueryExecutor` closes its read-only transaction — never wraps or blocks `QueryExecutor`, and catches metadata failures non-fatally.
9. **Concurrency:** `PATCH /api/v1/saved-queries/{id}` checks `version` atomically, returning `409` on conflict.
10. **Deployment Notes (Supabase + Render):** Supabase migration requires Data API staying OFF, explicit RLS policies for `querymate_meta_app`, and adding `METADATA_DATABASE_URL` to Render secrets.

---

## 10. Migration & Rollback Strategy (`PROPOSED`)

- **No new migration framework required:** Add versioned SQL files (keeps `requirements-backend.txt` lean at 55 packages; avoids introducing Alembic unnecessarily):
  - `database/migrations/001_create_query_persistence.sql` (transactional: creates `querymate_meta` schema, `query_history` & `saved_queries`, indexes, guarded `querymate_meta_app` creation/verification, explicit grants, optional Supabase RLS block).
  - `database/migrations/001_rollback_query_persistence.sql` (transactional: drops `querymate_meta.query_history` and `querymate_meta.saved_queries`; does **not** touch `public` tables or drop `querymate_meta_app` unless confirmed).
- **Local first, then Supabase:** Verify migration + rollback + privilege tests on local PostgreSQL 17 (`querymate_db`) before ever touching Supabase. Keep `pg_dump` backup prior to applying to Supabase.

---

## 11. Test Plan (`PROPOSED`)

- **Backend unit & integration tests (local PG 17):** History insert (all statuses, non-fatal failure), list/search/escaping/status filter/cursor pagination, get/delete/clear-all, UUID validation, saved query CRUD + duplicate-name `409` + stale-`version` `409`, `querymate_meta_app` ACL separation (cannot read/write `public.*`; `querymate_app` cannot read/write `querymate_meta.*`), unauthorized `401`, ownership isolation (`WHERE owner_id = ...`), `503` when `METADATA_DATABASE_URL` unset.
- **BFF tests (Vitest):** Session `401`, CSRF `403` on `POST`/`PATCH`/`DELETE`, UUID path validation, allowlisted paths, body caps, `409`/`404`/`429`/`503` mapping, `no-store`, zero header leakage.
- **Frontend tests (Vitest):** `/history` & `/saved` loading, empty, search, filter, pagination, delete confirmation, rename/edit, Save dialog from `/query` (including `409`), reopen/rerun without auto-executing, `401` expiry, error/retry, responsive/a11y checks.
- **Live integration (local PG 17 + Chrome):** Persistence across FastAPI restart, logout/login, and page reload; saved query execution via `POST /api/backend/query`; `360/390/768/1024/1440px` sweep.

---

## 12. Proposed Staged Implementation Plan

| Stage | Scope | Approval Gate |
| :--- | :--- | :--- |
| **3.5.1 — DB Persistence Foundation** | SQL migration + rollback (`querymate_meta` + `querymate_meta_app`), `METADATA_DATABASE_URL` setting & second lazy engine, Pydantic models, repository service, local PG 17 unit/integration tests | **Approve schema, ownership, `querymate_meta_app` role, and SQL storage policy first** |
| **3.5.2 — FastAPI Persistence APIs** | History & saved-query routers, best-effort history capture in `POST /api/v1/query`, rate limits, CORS methods update, backend tests | Review Stage 3.5.1 results |
| **3.5.3 — Next.js BFF Integration** | `/api/backend/history{,/[id]}` & `/api/backend/saved-queries{,/[id]}`, validation, CSRF, error mapping, BFF tests | Review Stage 3.5.2 results |
| **3.5.4 — Frontend Integration** | Replace `/history` & `/saved` placeholders, add Save dialog & reopen/rerun wiring on `/query`, Vitest + Chrome responsive sweep | Review Stage 3.5.3 results |

*(Optional Stage 3.5.5 before live Render/Supabase rollout: apply `001_create_query_persistence.sql` to Supabase and configure `METADATA_DATABASE_URL` on Render.)*

---

## 13. Unresolved Decisions & Blockers (`REQUIRES APPROVAL` / `BLOCKED`)

1. **`BLOCKED` — Ownership Model:** Choose **Option A** (shared demo workspace `owner_id = "demo_workspace"`, recommended for M14) vs. **Option B** (defer persistence until individual user accounts exist in M16).
2. **`BLOCKED` — Write Role & Schema Isolation:** Approve adding a **separate `querymate_meta` schema + `querymate_meta_app` role + `METADATA_DATABASE_URL`** (strongly recommended) rather than altering `querymate_app`.
3. **`REQUIRES APPROVAL` — Storing `generated_sql` in `query_history`:** Approve storing normalized read-only SQL (display-only, may include literal filter values from `question`) vs. omitting SQL from history.
4. **`REQUIRES APPROVAL` — Bulk `DELETE /api/v1/query-history`:** Approve whether "Clear all history" is enabled in the shared demo workspace or restricted to individual delete only.
5. **`REQUIRES APPROVAL` — Duplicate Saved-Query Names:** Confirm case-insensitive uniqueness per owner (`409 Conflict`) vs. allowing duplicate names.
6. **`REQUIRES APPROVAL` — Migration Tooling:** Confirm standalone versioned SQL files under `database/migrations/` (zero new dependencies) vs. introducing Alembic.
7. **`REQUIRES APPROVAL` — Failed-Query Persistence:** Confirm capturing `validation_failed`, `failed`, and `timed_out` attempts in `query_history` (with sanitized `error_code` only) alongside `200 OK` outcomes.
8. **`ASSUMPTION` — Scope boundary:** Local PostgreSQL 17 is updated and tested in Stages 3.5.1–3.5.4; Supabase/Render rollout is deferred to an explicitly approved deployment sub-stage.

---

## 14. Exact Files Inspected in Stage 0

- Backend: `backend/main.py`, `backend/database.py`, `backend/config.py`, `backend/api/security.py`, `backend/api/dependencies.py`, `backend/api/errors.py`, `backend/api/routes/health.py`, `backend/api/routes/schema.py`, `backend/api/routes/query.py`, `backend/models/api.py`, `backend/models/nl2sql.py`, `backend/models/query_execution.py`, `backend/services/schema_introspector.py` (lines 1–160, 340–420), `backend/services/query_executor.py` (lines 1–160, 420–520).
- Database & Dependencies: `database/init.sql`, `requirements-backend.txt`.
- Docs: `docs/M12_SECURITY_DESIGN.md` (lines 1–250), `docs/M12_STAGE4_EXECUTION_REPORT.md`, `docs/M14_STAGE3_AUTHENTICATION_BFF.md`, `docs/M14_STAGE3_STAGE3_AUDIT.md`, `docs/M14_STAGE3_STAGE3_FRONTEND_INTEGRATION.md`, `docs/M14_STAGE3_STAGE4_AUDIT.md`, `docs/M14_STAGE3_STAGE4_QUERY_EXPERIENCE.md`, `docs/MILESTONE_TRACKER.md` (keyword matches).
- Frontend: `web/src/lib/auth/session.server.ts`, `web/src/lib/auth/passcode.server.ts`, `web/src/lib/auth/csrf.server.ts`, `web/src/lib/auth/client.ts`, `web/src/lib/env.server.ts` (lines 1–250), `web/src/lib/backend/{types,contracts,browser-client,validation,errors,client.server}.ts`, `web/src/app/{history,saved,query}/page.tsx`, `web/src/app/api/backend/query/route.ts`, `web/src/components/dashboard/placeholder-page.tsx`, `web/src/components/query/query-workspace.tsx`, `web/src/components/layout/app-shell.tsx`.
- *(Private `.env`, `.env.supabase`, `.env.supabase.app` files were NOT read or inspected.)*

**Exact file created:** `docs/M14_STAGE3_STAGE5_AUDIT.md` (only file created; zero files modified).
