# QueryMate — M14 Stage 3.5.4 Finalisation Report: API Contract & Database Configuration

**Date:** `2027-01-02`  
**Branch:** `feat/m14-nextjs-frontend` (HEAD `be43742`; all changes uncommitted, unpushed)  
**Stage:** M14 Stage 3.5.4 — Finalisation (History SQL Response Contract & PostgreSQL Configuration Documentation)  
**Final Milestone Status:** **COMPLETE** *(ready for review & approval; deployment-time provisioning of `METADATA_DATABASE_URL` on port `5432` / cloud remains an ops setup task, and shared `demo_workspace` privacy limitation remains documented until per-user auth is introduced).*

---

## 1. API Contract Decision

**Audit finding:** Previously, `QueryHistoryListAPIResponse.items` reused `QueryHistoryItemAPIResponse`, causing both `GET /api/v1/query-history` (FastAPI) and `GET /api/backend/history` (Next.js BFF) to expose `generated_sql` in list payloads even though the UI table intentionally omitted it. Because all Stage 3.5 work resides uncommitted on `feat/m14-nextjs-frontend` with zero external published consumers, removing `generated_sql` strictly from list responses is the smallest, cleanest, fully compatible contract refinement.

**Final approved contract:**
| Endpoint | DTO | `generated_sql` |
| :--- | :--- | :--- |
| `GET /api/v1/query-history` | `QueryHistoryListAPIResponse` (`items: tuple[QueryHistorySummaryAPIResponse, ...]`) | **Omitted** (zero SQL leakage in list items) |
| `GET /api/v1/query-history/{history_id}` | `QueryHistoryItemAPIResponse` | **Included** (display-only; `null` for `unsupported` and `validation_failed`) |
| `GET /api/backend/history` | `QueryHistoryListDTO` (`items: QueryHistorySummaryDTO[]`) | **Omitted** (BFF `parseQueryHistorySummary` explicitly drops `generated_sql` even if sent upstream) |
| `GET /api/backend/history/[id]` | `QueryHistoryItemDTO` | **Included** (display-only; requires valid session) |

- Internal `owner_id` remains omitted from all API and BFF responses.
- Saved Queries endpoints and database migrations were not altered.

---

## 2. Files Changed

| File | Summary |
| :--- | :--- |
| [persistence_api.py](file:///c:/Users/91934/Documents/Projects/QueryMate/backend/models/persistence_api.py) | Added `QueryHistorySummaryAPIResponse` (no `generated_sql`); updated `QueryHistoryListAPIResponse.items`; preserved `QueryHistoryItemAPIResponse` for detail endpoint. |
| [history.py](file:///c:/Users/91934/Documents/Projects/QueryMate/backend/api/routes/history.py) | Updated `GET /api/v1/query-history` OpenAPI description to reflect metadata summaries without `generated_sql`. |
| [test_persistence_api_unit.py](file:///c:/Users/91934/Documents/Projects/QueryMate/tests/test_persistence_api_unit.py) | Asserted `"generated_sql"` and `"sql"` are absent from list responses (and zero SQL text leaked), present on authorized detail responses (`null` for `unsupported` / `validation_failed`), and `401` on unauthorized detail requests. |
| [types.ts](file:///c:/Users/91934/Documents/Projects/QueryMate/web/src/lib/backend/types.ts) | Added `QueryHistorySummaryDTO`; `QueryHistoryItemDTO extends QueryHistorySummaryDTO` with `generated_sql: string | null`; updated `QueryHistoryListDTO.items`. |
| [contracts.ts](file:///c:/Users/91934/Documents/Projects/QueryMate/web/src/lib/backend/contracts.ts) | Exported `QueryHistorySummaryDTO`. |
| [persistence-validation.ts](file:///c:/Users/91934/Documents/Projects/QueryMate/web/src/lib/backend/persistence-validation.ts) | Added `parseQueryHistorySummary()` (explicitly strips `generated_sql`); updated `parseQueryHistoryList()`; preserved `parseQueryHistoryItem()`. |
| [browser-client.ts](file:///c:/Users/91934/Documents/Projects/QueryMate/web/src/lib/backend/browser-client.ts) | Added `isHistorySummaryDTO` for list validation; updated `isHistoryItemDTO` for detail validation without relying on `generated_sql` in summaries. |
| [history-explorer.tsx](file:///c:/Users/91934/Documents/Projects/QueryMate/web/src/components/persistence/history-explorer.tsx) | Switched list/delete/selected-summary state to `QueryHistorySummaryDTO`; opening the Details dialog now calls `GET /api/backend/history/[id]` (`getQueryHistory`) with loading spinner, `detailSeqRef` stale-response guard, `401` expiry handling, safe error banner + `Retry Details`, `Copy SQL`, and `Reuse Question` (`/query?historyId=<uuid>`). |
| [backend-persistence-routes.test.ts](file:///c:/Users/91934/Documents/Projects/QueryMate/web/tests/backend-persistence-routes.test.ts) | Asserted BFF list route omits `generated_sql` even when mocked upstream includes it, and detail route returns `generated_sql`. |
| [history-and-saved-ui.test.tsx](file:///c:/Users/91934/Documents/Projects/QueryMate/web/tests/history-and-saved-ui.test.tsx) | Switched list fixtures to `makeHistorySummary()` (no `generated_sql`); stubbed detail endpoint for modal/Copy SQL/XSS tests; added test `7b` covering detail `503` + `Retry Details` recovery (**36** tests total in file). |
| [.env.example](file:///c:/Users/91934/Documents/Projects/QueryMate/.env.example) | Documented `METADATA_DATABASE_URL`, `METADATA_SCHEMA`, optional pool variables, and `apply_metadata_migrations` commands with safe placeholders (zero real credentials). |
| [M14_STAGE3_5_4_FINALISATION_REPORT.md](file:///c:/Users/91934/Documents/Projects/QueryMate/docs/M14_STAGE3_5_4_FINALISATION_REPORT.md) | This report. |

---

## 3. Backend Changes

- `QueryHistorySummaryAPIResponse` includes all metadata fields (`id`, `request_id`, `question`, `business_context`, `schema_name`, `query_settings`, `database_name`, `status`, `error_code`, `row_count`, `truncated`, `execution_duration_ms`, `referenced_tables`, `masked_columns`, `warnings`, `created_at`) and strictly omits `generated_sql` (and `sql` / `owner_id` / result rows).
- `QueryHistoryItemAPIResponse` remains unchanged for `GET /api/v1/query-history/{history_id}` (returns display-only `generated_sql`, or `null` when unvalidated/unsupported).
- Pagination, status filtering, wildcard-escaped `ILIKE` search, single delete, and bulk clear (`confirm=true`) remain unchanged.

---

## 4. Frontend & BFF Changes

- Defense-in-depth at the Next.js BFF: `parseQueryHistorySummary()` builds an explicit allowlisted summary object omitting `generated_sql` even if an upstream response included it.
- `HistoryExplorer` renders the table and mobile cards purely from `QueryHistorySummaryDTO`.
- Clicking **Details** opens the modal immediately with summary metadata and fetches `GET /api/backend/history/[id]` for display-only SQL, with:
  - loading indicator (`"Loading display-only SQL details..."`),
  - `detailSeqRef` cancellation guard so closing or switching rows never shows stale SQL,
  - safe error alert + `Retry Details` button on failure,
  - `401` session expiration handling (`markUnauthenticated()`),
  - unchanged `Copy SQL` and `Reuse Question` (`/query?historyId=<uuid>`, never auto-executes).

---

## 5. PostgreSQL Configuration Documentation

Added safe documentation and placeholders to [`.env.example`](file:///c:/Users/91934/Documents/Projects/QueryMate/.env.example) (did **not** touch `.env`, `.env.supabase`, or `.env.supabase.app`):

- **Environment variable:** `METADATA_DATABASE_URL` (must use `postgresql+psycopg://`, must not fall back to `DATABASE_URL`, and must not use read-only role `querymate_app`).
- **Expected role & schema:** Dedicated least-privilege read/write role `querymate_meta_app` inside isolated schema `querymate_meta` (never `public`; zero access to business tables; zero DDL rights).
- **Local PostgreSQL 17 format:**
  `METADATA_DATABASE_URL=postgresql+psycopg://querymate_meta_app:<your_password>@localhost:5432/querymate_db`
- **Cloud PostgreSQL / Supabase Session Pooler format (TLS required):**
  `METADATA_DATABASE_URL=postgresql+psycopg://querymate_meta_app.<project_ref>:<your_password>@<pooler_host>:5432/postgres?sslmode=require`
- **Optional tuning variables (defaults):**
  `METADATA_SCHEMA=querymate_meta`, `METADATA_DB_POOL_SIZE=3`, `METADATA_DB_MAX_OVERFLOW=2`, `METADATA_DB_POOL_TIMEOUT=10`, `METADATA_DB_POOL_RECYCLE=1800`, `METADATA_DB_CONNECT_TIMEOUT=5`.
- **Migration & verification commands (admin credentials supplied only via private env vars; never run at app startup):**
  ```powershell
  python -m backend.scripts.apply_metadata_migrations --status
  python -m backend.scripts.apply_metadata_migrations --apply
  ```
- **Verify PostgreSQL (not SQLite) is active:** Call `backend.metadata_database.check_metadata_database_connection()` and confirm `engine.dialect.name == "postgresql"`, `engine.dialect.driver == "psycopg"`, `user == "querymate_meta_app"`, and `schema == "querymate_meta"`.
- **Secret hygiene:** Keep all credentials strictly in local `.env` or deployment secret managers; never commit or log real passwords, tokens, or connection URIs.

---

## 6. Security Considerations

- **No SQL in list responses:** Verified at both FastAPI (`GET /api/v1/query-history`) and Next.js BFF (`GET /api/backend/history`) layers; no alternative list field leaks SQL.
- **Authorized detail-only SQL:** `GET /api/v1/query-history/{id}` requires authentication (`401` verified live) and returns `generated_sql` as display-only text (`null` for rejected/unsupported queries).
- **CSRF & auth:** Unauthenticated persistence calls return `401`; missing CSRF header on BFF mutation returns `403`.
- **Payload hardening:** `owner_id`, `sql`, and `generated_sql` rejected (`422`) on Saved Query writes; `owner_id` omitted from all responses.
- **Client storage & bundles:** Zero queries/SQL in `localStorage`; `SCANNED_STATIC_FILES=21 BUNDLE_SECRET_HITS=0 CLIENT_SERVER_ONLY_IMPORT_HITS=0`; zero secrets in DOM or console.

---

## 7. Regression Results

| Command | Result | Status |
| :--- | :--- | :---: |
| `.\venv\Scripts\python.exe -m pip check` | `No broken requirements found.` (exit `0`) | **PASS** |
| `.\venv\Scripts\python.exe -m compileall -q backend` | Exit `0` | **PASS** |
| `.\venv\Scripts\python.exe -m pytest -q` | **`565 passed, 23 warnings in 63.18s`** (pre-existing benign `temperature` warnings) | **PASS** |
| `npm run lint` (`web/`) | Exit `0` (`0` errors, `0` warnings) | **PASS** |
| `npm run typecheck` (`web/`) | Exit `0` | **PASS** |
| `npm run build` (`web/`) | Exit `0` (`11` static + `10` dynamic `ƒ` routes; benign external `package-lock.json` notice) | **PASS** |
| `npm test` (`web/`, Vitest) | **`11` test files, `80/80` passed** (`16.64s`) | **PASS** |
| `scan_bundles.py` | `SCANNED_STATIC_FILES=21 BUNDLE_SECRET_HITS=0 CLIENT_SERVER_ONLY_IMPORT_HITS=0` | **PASS** |

---

## 8. Live PostgreSQL 17.12 Verification Results

Re-executed against an isolated ephemeral **`PostgreSQL 17.12 on x86_64-windows`** cluster (`127.0.0.1:55432`, stopped and deleted after completion; port `5432`, `.env*`, and Supabase untouched; Gemini LLM providers deterministically stubbed):

| Check | Evidence | Status |
| :--- | :--- | :---: |
| Migration `001` CLI | `NOT_APPLIED` → `APPLIED` → `ALREADY_APPLIED` → idempotent replay `ALREADY_APPLIED` | **PASS** |
| Dialect & identity | `postgresql` / `psycopg`, `querymate_meta_app`, `querymate_meta` | **PASS** |
| RLS, indexes, constraints, ACLs | `3` tables (`rowsecurity=true`), `3` policies, `8` indexes, `24` constraints, strict ACL isolation | **PASS** |
| **List omits SQL (FastAPI)** | `generated_sql_absent_from_api_list: true` | **PASS** |
| **List omits SQL (Next.js BFF)** | `bff_history_list_omits_sql: true` | **PASS** |
| **Detail returns SQL / `null` appropriately** | `succeeded_detail_has_sql: true`, `validation_failed_detail_sql_is_null: true` | **PASS** |
| **Unauth detail rejected** | `api_unauth_detail_401: true` | **PASS** |
| Pagination, filter, escaped `ILIKE` | Disjoint pages, literal `%`/`_` match `1`, miss `0` | **PASS** |
| Saved Queries CRUD & concurrency | `201`, dup `409`, `PATCH v2`, stale `409`, partial preserves settings (`v3`), `DELETE`→`404`, `owner_id`/`generated_sql` `422` | **PASS** |
| FastAPI restart persistence | `history_persisted: true`, `saved_query_persisted: true` | **PASS** |
| Cross-workspace isolation & rollback | `DuplicateHistoryRequestError` rejected; `other_isolated_workspace` `404` & survived bulk clear (`7` rows) | **PASS** |
| Frontend E2E (`next start` + Chrome) | Login, execute with `[REDACTED]`, save from workspace, `/history` table (no SQL), detail modal fetches & renders SQL, reuse without auto-exec (`0`), `/saved` edit (`v2`, `max_rows=40`) persists on reload, open prefill without auto-exec (`0`), delete absent from UI & PG 17 (`0`), `360`/`1440px` `overflow: false`, `console_errors: []`, `exceptions: []` | **PASS** |

---

## 9. Remaining Limitations

1. **Deployment-time provisioning:** `METADATA_DATABASE_URL` still must be configured privately on the local port-`5432` `.env` and on cloud environments (with Migration `001` applied where not already present).
2. **Shared demo workspace:** Per-user ownership/auth is outside M14 scope (`demo_workspace` is shared across demo passcode holders and disclosed in the UI).
3. **Live Gemini LLM calls:** Intentionally stubbed in the E2E launcher to avoid billable API calls.
4. **Pre-existing minor UI text:** `AppShell` footer still reads `"Authenticated BFF Workspace · Stage 3.3"` (left untouched to avoid out-of-scope edits).

---

## 10. Final Milestone Recommendation

**M14 Stage 3.5.4 — COMPLETE.** Every completion criterion is satisfied: consistent history list/detail API contracts, detail-only SQL visibility enforced at FastAPI/BFF/UI layers, `.env.example` metadata DB documentation added, `565/565` pytest + `80/80` Vitest + lint/typecheck/build + bundle scan passed, and live PostgreSQL `17.12` end-to-end verification passed with zero unexplained regressions. All changes remain uncommitted on `feat/m14-nextjs-frontend` awaiting your approval for commit/next stage.
