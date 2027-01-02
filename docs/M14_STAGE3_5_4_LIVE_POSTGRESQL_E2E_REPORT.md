# QueryMate — M14 Stage 3.5.4 Live PostgreSQL 17 End-to-End Persistence Verification Report

**Date:** `2027-01-02`  
**Branch:** `feat/m14-nextjs-frontend` (HEAD `be43742`; all changes uncommitted, unpushed)  
**Target Milestone:** M14 Stage 3.5.4 — History & Saved Queries UI  
**Verification Verdict:** **PASS (Isolated Real PostgreSQL 17.12 E2E)** — with explicit operational notes below on port-`5432`/cloud `METADATA_DATABASE_URL` provisioning, list-endpoint `generated_sql` contract, and shared demo workspace scope.

---

## 1. Objective and Scope

Execute genuine end-to-end verification of QueryMate's Query History and Saved Queries stack against a **real PostgreSQL 17** server (SQLAlchemy 2.x + Psycopg 3 + `JSONB` + `gen_random_uuid()` + Migration `001` + `querymate_meta_app` least-privilege role + RLS + FastAPI + Next.js production server + headless Chrome). No SQLite databases, mocked repositories, or mocked persistence API responses were used.

**Scope boundaries preserved:**
- No commits, pushes, branch switches, resets, stashes, or deployments.
- Zero edits to `.env*` files, existing migrations, application source code, `docs/MILESTONE_TRACKER.md`, or existing databases (`querymate_db`, `querymate_metadata_test`, or Supabase).
- Only the two Gemini LLM providers (`get_nl2sql_service` and `get_result_explainer`) were replaced with deterministic offline stubs inside the scratch FastAPI launcher so zero billable external LLM calls occurred.

---

## 2. Actual PostgreSQL Version & Environment

| Item | Observed Value | Status |
| :--- | :--- | :---: |
| Existing local PostgreSQL service | `postgresql-x64-17` — `Running` on `127.0.0.1:5432` | **PASS** |
| Existing port-`5432` credentials | `fe_sendauth: no password supplied`; `pgpass.conf`: `False`; `METADATA_DATABASE_URL`: `ABSENT` (env & `.env`) | **BLOCKED** (not accessed) |
| Docker Desktop Engine | Offline (`npipe:////./pipe/dockerDesktopLinuxEngine` unavailable) | **BLOCKED** |
| Isolated E2E PostgreSQL 17 cluster | Temporary `initdb.exe` / `pg_ctl.exe` cluster on `127.0.0.1:55432` (stopped & deleted after run) | **PASS** |
| Exact server version | `PostgreSQL 17.12 on x86_64-windows, compiled by msvc-19.44.35230, 64-bit` | **PASS** |
| Client tools | `psql (PostgreSQL) 17.12`, `initdb.exe`, `pg_ctl.exe` | **PASS** |
| Ephemeral cluster cleanup | `pg_ctl stop -m immediate` + directory deleted (`Test-Path` = `False`) | **PASS** |

---

## 3. Database Connection Verification (Secret-Free)

- Verified exact configuration variable in `backend/config.py`: **`METADATA_DATABASE_URL`** (must use `postgresql+psycopg://`, must not use `querymate_app`, must not share the business role on the same host/port/database, and never falls back to `DATABASE_URL`).
- Business role target observed from `.env` (redacted): `postgresql+psycopg://querymate_app@localhost:5432/querymate_db` (`META_CONFIGURED=False`).
- Isolated E2E identity probe (`check_metadata_database_connection()`):
  - `dialect`: `postgresql` (**not** SQLite)
  - `driver`: `psycopg`
  - `status`: `ok`
  - `database`: `querymate_e2e_db`
  - `user`: `querymate_meta_app`
  - `schema`: `querymate_meta`
  - `target_metadata_schema`: `querymate_meta`
- No passwords, tokens, API keys, or complete connection strings were printed or written to disk.

---

## 4. Database & Schema Verification (`querymate_e2e_db`)

| Check | Evidence | Status |
| :--- | :--- | :---: |
| Business sample database (`database/init.sql`) | Loaded idempotently (`customers`: `22`, `orders`: `36` verified) | **PASS** |
| Isolated schema `querymate_meta` tables | `query_history`, `saved_queries`, `schema_migrations` | **PASS** |
| Row Level Security (`pg_tables.rowsecurity`) | `true` on all `3` tables | **PASS** |
| RLS policies (`pg_policies`) | `querymate_meta_app_all_query_history`, `querymate_meta_app_all_saved_queries`, `querymate_meta_app_select_migrations` scoped to `querymate_meta_app` | **PASS** |
| Indexes (`pg_indexes`) | `8` indexes including `idx_query_history_owner_created_id`, `idx_query_history_owner_status_created_id`, `idx_saved_queries_owner_updated_id`, `uq_query_history_owner_request_id`, `uq_saved_queries_owner_lower_name`, plus `3` PKs | **PASS** |
| Constraints (`pg_constraint`, `p`/`u`/`c`) | `24` constraints verified | **PASS** |
| Result-row storage absence | Zero `rows`, `result_rows`, or `execution_rows` columns in `querymate_meta.query_history` | **PASS** |
| `querymate_meta_app` role flags | `super=false`, `createdb=false`, `createrole=false`, `canlogin=true`, `bypassrls=false` | **PASS** |
| Cross-schema ACL isolation | `meta_select_customers=false`, `meta_select_orders=false`, `meta_create_schema=false`, `meta_insert_migrations=false`, `bus_select_history=false`, `bus_insert_customers=false` | **PASS** |

---

## 5. Migration Status (`backend.scripts.apply_metadata_migrations`)

Executed the unmodified CLI against `querymate_e2e_db` using an ephemeral administrative role and ephemeral `METADATA_APP_PASSWORD`:

| Step | Output | Status |
| :--- | :--- | :---: |
| Initial `--status` | `MIGRATION_001_STATUS=NOT_APPLIED` | **PASS** |
| First `--apply` | `MIGRATION_001_STATUS=APPLIED` | **PASS** |
| Post-apply `--status` | `MIGRATION_001_STATUS=ALREADY_APPLIED` | **PASS** |
| Idempotent replay `--apply` | `MIGRATION_001_STATUS=ALREADY_APPLIED` | **PASS** |
| `querymate_meta.schema_migrations` | `["001"]` | **PASS** |

---

## 6. Backend Live PostgreSQL 17 E2E Results (Phase 3)

| Test | Observed Result | Status |
| :--- | :--- | :---: |
| `GET /health` against real PG 17 | HTTP `200` | **PASS** |
| `POST /api/v1/query` (`succeeded`) | HTTP `200`; persisted in `query_history` (`row_count` matched; PII masked) | **PASS** |
| `POST /api/v1/query` (`empty`) | HTTP `200`; persisted with `status='empty'` | **PASS** |
| `POST /api/v1/query` (`unsupported`) | HTTP `200`; persisted with `status='unsupported'`, `generated_sql=NULL` | **PASS** |
| `POST /api/v1/query` (`validation_failed` — real M6 SQLGlot rejecting `DROP TABLE customers`) | HTTP `422`; persisted with `status='validation_failed'`, `generated_sql=NULL` | **PASS** |
| `POST /api/v1/query` wildcard literal (`100% revenue_target`) | HTTP `200`; persisted (`5` total rows confirmed via direct PG 17 `COUNT(*)`) | **PASS** |
| Cursor pagination (`limit=2`) | `page1_count=2`, `page1_has_more=true`, `page2_count=2`, `disjoint_pages=true` | **PASS** |
| Status filter (`status=succeeded`) | `succeeded_count=2` | **PASS** |
| Escaped `ILIKE` search (`100% revenue_target`, `%%%`) | Literal match `1`, miss `0` | **PASS** |
| Detail (`GET /api/v1/query-history/{id}`) | `200`; `owner_id` omitted; missing UUID `404`; invalid UUID `422` | **PASS** |
| Duplicate `(owner_id, request_id)` constraint / rollback | `DuplicateHistoryRequestError` raised cleanly; zero corruption | **PASS** |
| Saved Query create (`POST /api/v1/saved-queries`) | `201`; `owner_id` omitted | **PASS** |
| Reject `owner_id` / `generated_sql` (`POST`) | `422` / `422` | **PASS** |
| Case-insensitive duplicate name | `409` | **PASS** |
| Update (`PATCH`, `expected_version=1`) | `200`, `version=2`, updated name/description/`max_rows` | **PASS** |
| Stale optimistic concurrency (`expected_version=1`) | `409` | **PASS** |
| Partial update (`expected_version=2`, name only) | `200`, `version=3`; preserved `max_rows=30`, `include_explanation=false`, `additional_masked_columns=['address']` | **PASS** |
| Delete (`DELETE`) + subsequent `GET` | `200` → `404` | **PASS** |
| Bulk delete without `confirm=true` | `422` | **PASS** |
| Repository cross-workspace isolation (`demo_workspace` vs `other_isolated_workspace`) | Cross-workspace `GET`/`DELETE` on history & saved queries returned `404`; bulk clear removed `7` `demo_workspace` rows while `other_isolated_workspace` records survived | **PASS** |
| Per-user multi-tenant auth isolation | Not implemented by design (single shared `demo_workspace` passcode model; see Section 9 & 13) | **BLOCKED** |
| SQL omitted from `GET /api/v1/query-history` list response | **See finding:** `generated_sql` **is** returned inside list response items per approved Stage 3.5.2/3.5.3 contract (`generated_sql_present_in_api_list: true`), while UI hides SQL from the table and renders it only in the detail dialog | **FAIL** *(contract gap vs prompt)* |

---

## 7. Frontend-to-PostgreSQL 17 E2E Results (Phase 4)

Executed against real `next start` (`127.0.0.1:3111`) → real FastAPI (`127.0.0.1:8015`) → real PostgreSQL `17.12` (`127.0.0.1:55432`) via headless Chrome CDP:

| Flow | Result | Status |
| :--- | :--- | :---: |
| Unauthenticated `/query` redirect + login → `Connected` | `login_to_query_connected: true` | **PASS** |
| Execute query from `/query` against real PG 17 (with PII redaction) | `execute_query_real_pg17: true` | **PASS** |
| Save query from `QueryWorkspace` dialog (`max_rows=25`) | `save_query_from_workspace: true` | **PASS** |
| History page shows executed record | `history_record_visible: true` | **PASS** |
| SQL hidden in table, shown in detail dialog | `history_sql_hidden_in_table_shown_in_dialog: true` | **PASS** |
| `Reuse Question` (`/query?historyId=<uuid>`) prefills without auto-running | `prefilled: true`, `auto_exec_calls: 0` | **PASS** |
| Saved Queries page shows saved record | `saved_record_visible: true` | **PASS** |
| Edit saved query (`v2`, `max_rows=40`) persists across full reload | `saved_edit_persisted_after_reload: true` | **PASS** |
| `Open` saved query (`/query?savedId=<uuid>`) restores settings without auto-running | `prefilled: true`, `auto_exec_calls: 0` | **PASS** |
| Delete saved query removed from UI banner, card list, **and** PG 17 DB | `banner: true`, `card_absent: true`, `pg17_row_count: 0` | **PASS** |
| Responsive overflow check (`history` `360`/`1440`, `saved` `360`) | `false`, `false`, `false` | **PASS** |

---

## 8. Restart Persistence Results

1. Created a history record via `POST /api/v1/query` and a saved query (`max_rows=12`) via `POST /api/v1/saved-queries` against PG `17.12`.
2. Cleanly terminated the FastAPI Uvicorn process.
3. Started a brand-new FastAPI Uvicorn process against the same `querymate_e2e_db` cluster.
4. Retrieved both via API:
   - `history_persisted`: **`true`** (**PASS**)
   - `saved_query_persisted`: **`true`** (`max_rows == 12`, **PASS**)

---

## 9. Security Verification (Phase 5)

| Security Control | Evidence | Status |
| :--- | :--- | :---: |
| FastAPI auth enforcement on persistence routes | Unauth `GET /api/v1/query-history` & `/saved-queries` → `401` | **PASS** |
| Next.js BFF auth enforcement | Unauth `GET /api/backend/history`, `GET/POST /api/backend/saved-queries` → `401` | **PASS** |
| Next.js BFF CSRF enforcement | In-browser `POST /api/backend/saved-queries` without `X-QueryMate-CSRF` → `403` | **PASS** |
| Client-controlled `owner_id` / SQL injection blocked | `POST` with `owner_id` or `generated_sql` → `422`; `owner_id` absent from responses | **PASS** |
| Rejected SQL never persisted | M6 SQLGlot rejection (`DROP TABLE customers`) saved `generated_sql=NULL` | **PASS** |
| `localStorage` hygiene | `localStorage_no_queries_or_sql: true` | **PASS** |
| DOM / bundle secret scan | `no_secrets_in_dom: true`; `SCANNED_STATIC_FILES=21 BUNDLE_SECRET_HITS=0 CLIENT_SERVER_ONLY_IMPORT_HITS=0` | **PASS** |
| Console / runtime errors | `console_errors: []`, `exceptions: []` (only expected `403` from missing-CSRF probe) | **PASS** |
| Cross-workspace DB isolation | `other_isolated_workspace` records returned `404` and survived bulk clear | **PASS** |
| API list-response SQL omission | `generated_sql_present_in_api_list: true` (per approved Stage 3.5.2/3.5.3 contract; UI hides SQL from table) | **FAIL** *(contract gap vs prompt)* |
| Real PostgreSQL `5432` / cloud credentials untouched | Zero changes to port `5432`, `.env*`, or Supabase | **PASS** |

---

## 10. Regression Test Results (Phase 6)

| Command | Result | Status |
| :--- | :--- | :---: |
| `.\venv\Scripts\python.exe -m pip check` | `No broken requirements found.` (exit `0`) | **PASS** |
| `.\venv\Scripts\python.exe -m compileall -q backend` | Exit `0` | **PASS** |
| `.\venv\Scripts\python.exe -m pytest -q` | **`565 passed, 23 warnings in 54.07s`** (pre-existing benign `temperature` warnings) | **PASS** |
| `npm run lint` (in `web/`) | Exit `0` (`0` errors, `0` warnings) | **PASS** |
| `npm run typecheck` (in `web/`) | Exit `0` | **PASS** |
| `npm run build` (in `web/`) | Exit `0` (`11` static + `10` dynamic `ƒ` routes; benign external `package-lock.json` notice) | **PASS** |
| `npm test` (Vitest in `web/`) | **`11` files, `79/79` passed** (`19.94s`) | **PASS** |
| `scan_bundles.py` | `SCANNED_STATIC_FILES=21 BUNDLE_SECRET_HITS=0 CLIENT_SERVER_ONLY_IMPORT_HITS=0` | **PASS** |

---

## 11. Bugs Identified & Fixes Implemented

- **Application / migration code bugs found:** **None.** Zero production files were modified.
- **Scratch harness fixes made during verification:**
  1. `pg_ctl.exe start` / `stop` inherited pipe handles under `subprocess.run(..., capture_output=True)` causing a wait hang on Windows → switched to `stdin/stdout/stderr=DEVNULL`.
  2. Catalog query referenced `pg_tables.table_name` instead of `pg_tables.tablename` → fixed to `tablename`.

---

## 12. Visual Evidence (Captured Against Real PostgreSQL 17.12)

Stored under conversation scratch directory (`stage3_5_4_pg17_e2e/` — not committed to repo):
- `e2e_pg17_query_executed.png` — `/query` `Connected`, `Query Completed succeeded`, `Read-only AST`, `Schema validated`.
- `e2e_pg17_history_table.png` — `/history` showing real `querymate_e2e_db` row (`5` rows, `15 ms`, no SQL column).
- `e2e_pg17_history_detail.png` — Detail modal displaying `GENERATED SQL (DISPLAY-ONLY)`, `Copy SQL`, `customers`, `email`/`phone`, `Reuse Question`.
- `e2e_pg17_saved_cards.png` — `/saved` card (`PG17 E2E Saved Template`, `v1`, `Max rows: 25`).
- `e2e_pg17_query_prefill_saved.png` — `/query?savedId=` restored `PG17 E2E Edited Template` with `Query settings` expanded and `Max rows: 40` (zero auto-execution).

---

## 13. Remaining Blockers & Follow-Up Decisions

1. **Local port-`5432` & cloud environment provisioning (`BLOCKED`):** `METADATA_DATABASE_URL` is not configured in `.env` or runtime environments yet, and `.env.example` does not yet document `METADATA_DATABASE_URL`. To persist real user traffic on port `5432` or Supabase/Render, apply Migration `001` to the target database (if not already applied) and configure `METADATA_DATABASE_URL` privately.
2. **List-response `generated_sql` contract decision:** `GET /api/v1/query-history` (and BFF `GET /api/backend/history`) currently return `generated_sql` on list items per the approved Stage 3.5.2/3.5.3 DTO contract (though the UI hides it from the table). Decide whether to keep that contract or add a summary DTO omitting `generated_sql` from list responses.
3. **Shared demo workspace privacy:** Per-user ownership/authentication is not implemented in M14 (`demo_workspace` is shared by all demo passcode holders).
4. **Live Gemini LLM calls:** Intentionally stubbed during this E2E pass (`NOT RUN` to avoid billable API usage; live Gemini was previously verified in M13 smoke tests).

---

## 14. Final Milestone Status

- **Real PostgreSQL 17.12 E2E persistence verification:** **PASS** *(isolated ephemeral PG `17.12` cluster; `100%` of live DB, migration, API, restart, cross-workspace repository, BFF, UI, security, and regression checks passed except the noted Stage 3.5.2 list-SQL contract discrepancy).*
- **Can M14 Stage 3.5.4 be marked COMPLETE?** **YES — conditionally ready for completion/approval** once you confirm whether:
  1. Keeping `generated_sql` on the `GET /api/v1/query-history` API list DTO (hidden in the UI table) is acceptable as approved in Stage 3.5.2/3.5.3.
  2. Port-`5432` / cloud `METADATA_DATABASE_URL` provisioning (and documenting it in `.env.example`) is tracked as deployment/ops setup rather than a Stage 3.5.4 UI blocker.
