# QueryMate — M14 Stage 3.5.1: PostgreSQL Persistence Foundation

**Date:** `2026-12-30`  
**Branch:** `feat/m14-nextjs-frontend` (uncommitted, unpushed)  
**Status:** **`CODE & OFFLINE TESTS COMPLETED — LIVE MIGRATION BLOCKED PENDING ADMIN CONNECTION`**

> **Safety Notice:** Zero database modifications or DDL statements were executed against PostgreSQL during Stage 3.5.1 because no administrative PostgreSQL connection was available in the local environment (`DATABASE_URL` authenticates strictly as read-only `querymate_app`; no `METADATA_ADMIN_DATABASE_URL` or `METADATA_DATABASE_URL` is configured). Per Stage 0 safety rules, `querymate_app` was NOT granted DDL or write privileges.

---

## 1. Architecture & Database Separation

- **Business DB (unchanged):** `DATABASE_URL` → `backend/database.py` → role **`querymate_app`** → schema **`public`** (`customers`, `products`, `orders`, `order_items`), strictly read-only (`SELECT` only).
- **Metadata DB (new, isolated):** `METADATA_DATABASE_URL` → `backend/metadata_database.py` → role **`querymate_meta_app`** → schema **`querymate_meta`** (`schema_migrations`, `query_history`, `saved_queries`).
  - Completely separate SQLAlchemy 2.x `Engine` and connection pool (`pool_size=3`, `max_overflow=2`, `connect_timeout=5`).
  - Zero fallback to `DATABASE_URL`. Explicitly rejects `querymate_app` (including Supabase pooler form `querymate_app.<ref>`), rejects `metadata_schema="public"`, and rejects matching the business DB role/target.
  - When `METADATA_DATABASE_URL` is absent, existing business endpoints remain unaffected while metadata operations raise explicit `MetadataDatabaseUnavailableError`.
- **Ownership model (approved for M14 Stage 3.5):** Fixed server-side shared demo workspace constant `DEMO_WORKSPACE_OWNER_ID = "demo_workspace"`. Never accepts browser-supplied owner IDs and never uses session `jti`. *(Future UI screens must clearly state that history and saved queries are shared across demo passcode holders.)*

---

## 2. Metadata Schema (`querymate_meta`)

Defined identically in `database/migrations/001_create_query_persistence.sql` and `backend/models/metadata.py` (`MetadataBase`, isolated `MetaData(schema="querymate_meta")`):

1. **`querymate_meta.schema_migrations`** — Tracks applied versioned SQL migrations (`version` PK, `description`, `applied_at` `TIMESTAMPTZ`). Updated only at the end of the migration transaction so failed migrations are never marked applied. No Alembic introduced.
2. **`querymate_meta.query_history`** — Metadata-only query records (`id` UUID PK, `owner_id`, `request_id` unique per owner, `question` `3..2000`, `business_context` `<=2000`, `schema_name`, `query_settings` JSONB object, `database_name`, `generated_sql` nullable display-only, `status` CHECK in 8 statuses, `error_code`, `row_count >= 0`, `truncated`, `execution_duration_ms >= 0`, `referenced_tables` JSONB array, `masked_columns` JSONB array, `warnings` JSONB array, `created_at` `TIMESTAMPTZ`). **Never stores `execution.rows`, unmasked PII, credentials, tokens, or raw exceptions.**
   - Indexes: `idx_query_history_owner_created_id (owner_id, created_at DESC, id DESC)`, `idx_query_history_owner_status_created_id (owner_id, status, created_at DESC, id DESC)`, `uq_query_history_owner_request_id`.
3. **`querymate_meta.saved_queries`** — Saved request templates (`id` UUID PK, `owner_id`, `name` `1..120`, `description` `<=1000`, `question` `3..2000`, `business_context` `<=2000`, `schema_name`, `query_settings` JSONB object, `version >= 1` optimistic concurrency, `created_at`, `updated_at` `TIMESTAMPTZ`).
   - Indexes: `uq_saved_queries_owner_lower_name (owner_id, lower(name))` (maps to future HTTP `409`), `idx_saved_queries_owner_updated_id (owner_id, updated_at DESC, id DESC)`.

---

## 3. Roles & Permissions Design

- **`querymate_meta_app`** (created inside guarded `DO $$` block in `001_create_query_persistence.sql`; existing roles are strictly inspected and NEVER silently altered or have passwords changed):
  - `LOGIN`, `NOSUPERUSER`, `NOCREATEDB`, `NOCREATEROLE`, `NOINHERIT`, `NOREPLICATION`, `NOBYPASSRLS`, zero role memberships.
  - Defaults applied only on creation: `lock_timeout = '2s'`, `idle_in_transaction_session_timeout = '10s'`, `search_path = querymate_meta`.
  - Grants: `CONNECT` on DB, `USAGE` only on `querymate_meta` (`CREATE` denied), `SELECT` only on `schema_migrations`, `SELECT, INSERT, UPDATE, DELETE` on `query_history` and `saved_queries`.
  - Explicitly revoked from `public` tables and denied DDL. *(Note: `PUBLIC` retains default `USAGE` on schema `public` in PG 17 for managed extensions; business tables remain protected by `search_path = querymate_meta`, zero table grants, and RLS on Supabase.)*
- **`PUBLIC`, `anon`, `authenticated`, `service_role`, `querymate_app`:** Revoked from `querymate_meta` schema and tables (managed roles checked via `pg_roles` for local/Supabase portability).
- **Defense-in-depth RLS:** Enabled on all 3 metadata tables with explicit policies targeting `querymate_meta_app` only.

---

## 4. Environment Variables

| Variable | Purpose | Runtime Needed |
| :--- | :--- | :--- |
| `DATABASE_URL` | Existing read-only business DB (`querymate_app`) | Existing |
| `METADATA_DATABASE_URL` | New isolated metadata DB (`querymate_meta_app`, `postgresql+psycopg://...`) | Required once Stage 3.5.2+ persistence is enabled |
| `METADATA_ADMIN_DATABASE_URL` | Migration CLI only (admin/migration role; never used by FastAPI runtime) | Migration execution only |
| `METADATA_APP_PASSWORD` | Optional initial password for creating `querymate_meta_app` (passed via parameterized `set_config`, never interpolated into SQL) | First-time migration only |

*(No `.env*` files were modified.)*

---

## 5. Migration & Rollback Workflow

Script: `backend/scripts/apply_metadata_migrations.py` (never runs automatically on startup; refuses `querymate_app` and `querymate_meta_app`).

```powershell
# 1. Inspect migration status (NOT_APPLIED / ALREADY_APPLIED)
.\venv\Scripts\python.exe -m backend.scripts.apply_metadata_migrations --status

# 2. Apply migration 001 (transactional; creates role if absent using METADATA_APP_PASSWORD)
.\venv\Scripts\python.exe -m backend.scripts.apply_metadata_migrations --apply

# 3. Rollback migration 001 (disposable DB only unless authorized with backup)
.\venv\Scripts\python.exe -m backend.scripts.apply_metadata_migrations --rollback --confirm-rollback
```

Rollback (`database/migrations/001_rollback_query_persistence.sql`) drops only `querymate_meta.saved_queries`, `querymate_meta.query_history`, their RLS policies, and deletes `'001'` from `querymate_meta.schema_migrations`. It never uses `DROP SCHEMA ... CASCADE`, never alters `public` tables, and preserves the schema and role for operator inspection.

---

## 6. Models, Repository & Service

- `backend/models/metadata.py` — `MetadataBase`, `SchemaMigrationRecord`, `QueryHistoryRecord`, `SavedQueryRecord`, `QueryHistoryStatus`, `DEMO_WORKSPACE_OWNER_ID`, frozen Pydantic DTOs (`PersistedQuerySettings` with `extra="forbid"`, `QueryHistoryCreate/Entry/Page`, `SavedQueryCreate/Update/Entry/Page`), and base64url `(timestamp, id)` cursor helpers.
- `backend/repositories/metadata_repository.py` — Parameterized SQLAlchemy 2.x `MetadataRepository` with mandatory explicit `owner_id`, wildcard-escaped `ILIKE` search (`escape_like_pattern`), cursor pagination (`limit 1..100`), duplicate `request_id` / case-insensitive `name` / optimistic-concurrency `version` error mapping.
- `backend/services/metadata_persistence.py` — `MetadataPersistenceService` pinning every operation to `DEMO_WORKSPACE_OWNER_ID = "demo_workspace"` and surfacing explicit `MetadataDatabaseUnavailableError` when unconfigured.

---

## 7. Verification Status (`2026-12-30`)

| Check | Status | Evidence |
| :--- | :--- | :--- |
| Pre-implementation Git audit | **PASS** | Branch `feat/m14-nextjs-frontend`, HEAD `be43742`, existing M14 work preserved |
| Local PostgreSQL role audit (read-only) | **PASS** | Confirmed `querymate_db` connected as `querymate_app` (`db_create=false`, `pub_create=false`, `cust_sel=true`, `cust_ins=false`); only `public` schema exists (`querymate_meta` absent); non-sys roles `postgres`, `querymate_app`, and pre-existing `querymate_appwith` (untouched) |
| Live migration apply / rollback / PG 17 ACL tests | **`BLOCKED`** | No admin PostgreSQL URL (`METADATA_ADMIN_DATABASE_URL`) or `METADATA_DATABASE_URL` configured; `psql` not on `PATH`; `querymate_app` intentionally NOT used for DDL |
| Metadata unit & offline SQLAlchemy repository tests (`tests/test_metadata_foundation_unit.py`) | **PASS** | `7/7` passed after stripping SQL comment lines from static `CASCADE` check (covers config separation, credential scrubbing, DTO strictness, cursor round-trip, history CRUD/pagination/filter/search/isolation, saved-query CRUD/uniqueness/concurrency, migration SQL & CLI guards) |
| Backend regression (`pip check`, `compileall`, `pytest -q`) | **PASS** | `pip check` clean, `compileall backend` exit `0`, **`553` pre-existing tests passed** (`23` pre-existing benign `temperature` warnings) |
| Secret scan & `git diff --check` | **PASS** | `10` files scanned, `0` real secrets (3 test f-string placeholders `{secret}` only); `git diff --check` exit `0` |
| Frontend regression | **UNVERIFIED (not needed)** | Zero frontend, BFF, or API response changes in Stage 3.5.1 |

---

## 8. Files Created & Modified

### Created (`10`)
- `database/migrations/001_create_query_persistence.sql`
- `database/migrations/001_rollback_query_persistence.sql`
- `backend/metadata_database.py`
- `backend/models/metadata.py`
- `backend/repositories/__init__.py`
- `backend/repositories/metadata_repository.py`
- `backend/services/metadata_persistence.py`
- `backend/scripts/apply_metadata_migrations.py`
- `tests/test_metadata_foundation_unit.py`
- `docs/M14_STAGE3_STAGE5_STAGE1_METADATA_FOUNDATION.md`

### Modified (`1`)
- `backend/config.py` (added optional `METADATA_DATABASE_URL`, metadata pool/timeout settings, `metadata_schema` validator rejecting `"public"`, `is_metadata_database_configured()`, `get_validated_metadata_database_url()`, `get_safe_metadata_database_target()`)

---

## 9. Known Limitations & Unblock Prerequisite

1. **To unblock live migration & ACL verification:** Supply `METADATA_ADMIN_DATABASE_URL` (pointing to local `querymate_db` as an admin role such as `postgres`) and `METADATA_APP_PASSWORD` privately in your shell session (never paste into chat or commit), run `--status`, `--apply`, verify rollback on a disposable database, then set `METADATA_DATABASE_URL` using `querymate_meta_app`.
2. **Pre-existing role `querymate_appwith`:** Observed on local PostgreSQL 17 (non-privileged); left completely untouched.
3. **Shared demo workspace:** Zero per-user privacy until individual user identity is introduced in a future milestone.
4. **No FastAPI endpoints / BFF / UI wired yet:** Intentionally deferred to Stages 3.5.2–3.5.4.
