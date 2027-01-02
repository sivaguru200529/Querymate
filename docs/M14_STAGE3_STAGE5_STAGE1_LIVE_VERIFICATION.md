# QueryMate — M14 Stage 3.5.1: Live Verification Report

**Date:** `2026-12-30`  
**Branch:** `feat/m14-nextjs-frontend` (HEAD `be43742`, uncommitted and unpushed)  
**Status:** **`COMPLETED & VERIFIED`** *(pending user approval before Stage 3.5.2)*

> **Attribution & Honesty Notice:** Live DDL, migration application, rollback, reapplication, DDL-denial probes, and live CRUD tests executed privately inside the user's PowerShell 5.1 session via `run_m14_s351_live_verify.py` (user-confirmed passing; raw JSON sub-metrics were not pasted into chat). Independent read-only PostgreSQL 17 catalog checks, full Python regressions, targeted unit tests, integrity checks, and secret scans were executed directly by the agent. Zero credentials, connection strings, or environment values are recorded in this document.

---

## 1. Environment & PostgreSQL Version

| Check | Status | Evidence |
| :--- | :---: | :--- |
| PostgreSQL server version | **PASS** | `PostgreSQL 17.12 on x86_64-windows, compiled by msvc-19.44.35230, 64-bit` *(directly observed)* |
| Disposable database | **PASS** | `querymate_metadata_test` exists (`HAS_DISPOSABLE_DB: True`, *directly observed*; preserved intact without cleanup) |
| Production / local business DB untouched | **PASS** | `querymate_db` untouched; read-only catalog checks only |
| Python runtime | **PASS** | Python `3.13.5`, `pytest-9.2.0` |

---

## 2. Migration Application, Idempotency, Rollback & Reapplication

Executed privately by the user via `run_m14_s351_live_verify.py` using `backend/scripts/apply_metadata_migrations.py` against `querymate_metadata_test` *(user-confirmed)*:

| Check | Status | Source |
| :--- | :---: | :--- |
| Initial `--status` (`NOT_APPLIED`) & `--apply` (`APPLIED`) | **PASS** | User-confirmed live PowerShell run |
| Idempotency check (`--status` & replay `--apply` → `ALREADY_APPLIED`) | **PASS** | User-confirmed live PowerShell run |
| Schema `querymate_meta` & tables (`schema_migrations`, `query_history`, `saved_queries`) | **PASS** | User-confirmed live PowerShell run (defined in `001_create_query_persistence.sql`) |
| Indexes & constraints (`uq_query_history_owner_request_id`, `uq_saved_queries_owner_lower_name`, cursor indexes, `CHECK` constraints) | **PASS** | User-confirmed live PowerShell run |
| Migration tracking (`querymate_meta.schema_migrations` version `'001'`) | **PASS** | User-confirmed live PowerShell run |
| Rollback (`--rollback --confirm-rollback`) & schema object removal | **PASS** | User-confirmed live PowerShell run |
| Reapplication (`--apply` verifying existing `querymate_meta_app` branch) | **PASS** | User-confirmed live PowerShell run |

---

## 3. Role Configuration & ACL Verification

### Independently Verified via Read-Only PostgreSQL 17 Catalog Query *(directly observed)*

| Role | `rolcanlogin` | `rolsuper` | `rolcreatedb` | `rolcreaterole` | `rolinherit` | `rolreplication` | `rolbypassrls` | `memberships` |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `querymate_meta_app` | `True` | `False` | `False` | `False` | `False` | `False` | `False` | `0` |
| `querymate_app` | `True` | `False` | `False` | `False` | `True` | `False` | `False` | `0` |

### `querymate_db` Business-Table Privilege Check *(directly observed)*

| Check | Observed Value | Status |
| :--- | :---: | :---: |
| `querymate_meta_app` `SELECT` on `public.customers` | `False` | **PASS** |
| `querymate_meta_app` `INSERT` on `public.customers` | `False` | **PASS** |
| `querymate_meta_app` `SELECT` on `public.orders` | `False` | **PASS** |
| `querymate_app` `SELECT` on `public.customers` | `True` | **PASS** |
| `querymate_app` `INSERT` on `public.customers` | `False` | **PASS** |
| `querymate_app` `CREATE` on schema `public` | `False` | **PASS** |

### Metadata Runtime DDL & Cross-Schema Isolation *(user-confirmed)*
- `querymate_meta_app` DDL restrictions (`CREATE TABLE`, `DROP TABLE`, `CREATE SCHEMA`, `INSERT` into `schema_migrations`): **PASS** *(user-confirmed)*.
- Business/metadata ACL isolation (`querymate_app` denied access to `querymate_meta`; separate business & metadata engines): **PASS** *(user-confirmed)*.

---

## 4. CRUD & Workspace Isolation Tests

| Check | Status | Source |
| :--- | :---: | :--- |
| Query history create/retrieve, cursor pagination `(created_at, id)`, status filter, escaped `ILIKE` search, duplicate `request_id` rejection, delete & clear | **PASS** | User-confirmed live PG 17 run + offline `tests/test_metadata_foundation_unit.py` |
| Saved queries create/retrieve, case-insensitive unique name rejection, optimistic concurrency (`version` bump & stale rejection), delete | **PASS** | User-confirmed live PG 17 run + offline `tests/test_metadata_foundation_unit.py` |
| Workspace isolation (`demo_workspace` vs `isolated_test_workspace` / `other_workspace`) | **PASS** | User-confirmed live PG 17 run + offline `tests/test_metadata_foundation_unit.py` |

---

## 5. Full Regression Test Results *(directly observed)*

| Command | Status | Exact Result |
| :--- | :---: | :--- |
| `.\venv\Scripts\python.exe -m pip check` | **PASS** | `No broken requirements found.` (exit `0`) |
| `.\venv\Scripts\python.exe -m compileall -q backend` | **PASS** | Exit `0` |
| `.\venv\Scripts\python.exe -m pytest -q` | **PASS** | **`560 passed, 23 warnings in 45.26s`** (`553` pre-existing + `7` Stage 3.5.1 tests; warnings are pre-existing benign `temperature` warnings for `gemini-3.5-flash-lite`) |
| `.\venv\Scripts\python.exe -m pytest -v tests/test_metadata_foundation_unit.py` | **PASS** | **`7 passed in 3.30s`** |
| Frontend regression checks | **N/A** | Not required (zero frontend, BFF, or API contract changes in Stage 3.5.1) |

Targeted tests passing (`7/7`):
1. `test_metadata_config_missing_does_not_fallback_to_business_url`
2. `test_metadata_config_rejects_business_role_public_schema_and_invalid_urls`
3. `test_metadata_engine_rejects_same_role_and_scrubs_credentials`
4. `test_metadata_models_isolated_schema_and_strict_dtos`
5. `test_query_history_crud_pagination_filter_search_and_isolation`
6. `test_saved_queries_crud_uniqueness_concurrency_and_service_pinning`
7. `test_migration_sql_files_and_cli_safety_guards`

---

## 6. Implementation Integrity & Security Review *(directly observed)*

Reviewed all `8` Stage 3.5.1 implementation/migration files (`backend/config.py`, `backend/metadata_database.py`, `backend/models/metadata.py`, `backend/repositories/metadata_repository.py`, `backend/services/metadata_persistence.py`, `database/migrations/001_create_query_persistence.sql`, `database/migrations/001_rollback_query_persistence.sql`, `backend/scripts/apply_metadata_migrations.py`):

| Security / Architecture Invariant | Status |
| :--- | :---: |
| Secret scan (`8` files, zero hardcoded credentials/tokens/URIs) | **PASS** (`SECRET_HITS=0`) |
| No fallback from `METADATA_DATABASE_URL` to `DATABASE_URL` | **PASS** |
| Rejects `querymate_app` (including Supabase pooler prefix) and `public` schema | **PASS** |
| Separate pooled SQLAlchemy engine (`_metadata_engine`, zero import of business `get_engine`) | **PASS** |
| No result-row columns (`result_rows` / `execution_rows` absent) or unmasked PII stored | **PASS** |
| Generated SQL stored display-only (`exec_driver_sql` absent from repo/service) | **PASS** |
| Server-controlled workspace ID (`owner_id=DEMO_WORKSPACE_OWNER_ID = "demo_workspace"`) | **PASS** |
| Parameterized queries + wildcard-escaped `ILIKE ... ESCAPE '\'` | **PASS** |
| Least-privilege runtime role (`querymate_meta_app`) verified live | **PASS** |
| `git diff --check` (zero whitespace errors; CRLF notices only) | **PASS** |

---

## 7. Remaining Limitations

- **Shared demo workspace:** `demo_workspace` provides zero per-user privacy among holders of the shared demo passcode; future Stage 3.5.4 UI screens must disclose this clearly.
- **Local `querymate_db` migration not yet applied:** Migration 001 has been verified only on disposable `querymate_metadata_test` (both `querymate_metadata_test` and `querymate_meta_app` remain preserved intentionally); applying migration 001 to `querymate_db` and configuring `METADATA_DATABASE_URL` belongs to approved follow-up deployment steps, and Supabase/Render rollout remains separate.
- **Pre-existing local role `querymate_appwith`:** Non-privileged pre-existing role; left untouched.
- **No raw live JSON log archived in repo:** Only user confirmation plus independent read-only PostgreSQL catalog checks were available during Phase 7 documentation.
- **No FastAPI endpoints, BFF routes, or UI persistence wired yet:** Deferred to Stages 3.5.2–3.5.4.
