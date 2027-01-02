# QueryMate — M14 Stage 3.4 Pre-Implementation Audit

**Date:** `2026-12-30`  
**Branch:** `feat/m14-nextjs-frontend`  
**Status:** `COMPLETED` *(all planned Stage 3.4 items implemented and verified on `2026-12-30`; see [M14_STAGE3_STAGE4_QUERY_EXPERIENCE.md](M14_STAGE3_STAGE4_QUERY_EXPERIENCE.md))*

---

## 1. Files Inspected

### Frontend & BFF
- `web/src/app/query/page.tsx` — Currently renders static Stage 2 `WorkspacePreview` (`Stage 4` / `Backend Not Connected` badges, disabled textarea and button).
- `web/src/lib/backend/types.ts` — Already exports browser-safe DTOs matching FastAPI (`ValidatedQueryRequestDTO`, `QueryResponseDTO`, `QueryValidationSummaryDTO`, `QueryExecutionPayloadDTO`, `QueryColumnMetadataDTO`, `QueryExecutionMetadataDTO`, `ResultExplanationDTO`, `ValidationIssueSummaryDTO`, `LLMUsageMetadataDTO`).
- `web/src/lib/backend/contracts.ts` — `server-only` wrapper re-exporting types from `./types`, `BACKEND_MAX_QUERY_BODY_BYTES = 65_536`, and `ALLOWED_BACKEND_ERROR_CODES`.
- `web/src/lib/backend/browser-client.ts` — Currently exposes `fetchBackendHealth()` and `fetchBackendSchema()` with `credentials: "same-origin"`, `cache: "no-store"`, `AbortSignal.timeout`, `parseErrorInfo()`, `Retry-After`, and `X-Request-ID`. Does **not** yet expose `POST /api/backend/query`.
- `web/src/lib/backend/validation.ts` — Enforces strict allowlist `ALLOWED_QUERY_KEYS`, length/control-character bounds, and exact response parsing for `POST /api/backend/query`.
- `web/src/lib/backend/client.server.ts` — Fixed `UPSTREAM_PATHS` map; `BACKEND_TIMEOUTS_MS.query = 90_000`; `redirect: "error"`, `cache: "no-store"`, zero automatic retries.
- `web/src/lib/backend/errors.ts` — Standardized `{ success: true, data }` / `{ success: false, error: { code, message, requestId?, issues? } }` envelopes; scrubs secrets/URLs; maps upstream `401` to generic `502`.
- `web/src/app/api/backend/query/route.ts` — `POST`, `runtime = "nodejs"`, `dynamic = "force-dynamic"`, enforces session (`401`), CSRF (`403`), `65_536`-byte JSON limit (`413`), strict body validation (`400`), forwards to FastAPI `POST /api/v1/query`.
- `web/src/lib/auth/client.ts` — Uses `CSRF_HEADER_NAME = "X-QueryMate-Requested-With"` and `CSRF_HEADER_VALUE = "1"`.
- `web/src/components/auth/auth-provider.tsx` — Provides `status`, `expiresAt`, `markUnauthenticated()`, `signOut()`.
- `web/src/components/backend/backend-health-provider.tsx` — Mounted in `AppShell` for all authenticated routes; exposes `displayStatus`, `data`, `error`, `lastCheckedAt`, `refresh()`.
- `web/tests/dashboard.test.tsx` — Lines 91–102 currently import `QueryWorkspacePage` and assert `Generate SQL` is disabled (must be updated when `/query` goes live; `HomePage` keeps `WorkspacePreview` disabled).

### Backend (Read-Only Verification)
- `backend/api/routes/query.py` — Synchronous `POST /api/v1/query` orchestrating M3 → M5 → M6 → M7 → `ResultExplainer`. No streaming, progress events, or cancellation endpoint.
- `backend/models/api.py` — Frozen Pydantic v2 models (`extra="forbid"`): `QueryAPIRequest`, `QueryAPIResponse`, `APIValidationSummary`, `APIExecutionPayload`, `ErrorAPIResponse`, `APIValidationIssueSummary`.
- `backend/models/query_execution.py` — `QueryColumnMetadata`, `QueryExecutionMetadata`, `ResultExplanation`, `ResultExplanationStatus`.
- `backend/api/errors.py` — Standardized sanitized `ErrorAPIResponse` mapping (`400`, `422`, `429`, `500`, `502`, `503`, `504`); never returns raw rejected/unvalidated SQL.

---

## 2. Exact API Contract Summary (All 13 Audit Questions)

1. **Request JSON (`POST /api/backend/query` → `POST /api/v1/query`):**
   - `question` (required string, trimmed `3..2000` chars, must contain alphanumeric content, allows `\t`, `\n`, `\r`, rejects other ASCII control chars `<32` and `127`).
   - `business_context` (optional `string | null`, trimmed `<=2000` chars, allows `\t`, `\n`, `\r`).
   - `schema_name` (optional `string | null`, trimmed `<=128` chars, rejects all control chars `<32` and `127`).
   - `force_schema_refresh` (optional `boolean`, default `false`).
   - `max_rows` (optional integer `1..1000` or `null`; backend default is `100`).
   - `timeout_ms` (optional integer `100..30000` or `null`; backend default is `5000`).
   - `include_explanation` (optional `boolean`, default `true`).
   - `additional_masked_columns` (optional `string[]`, max `50` unique trimmed items, each `1..256` chars).
   - No client-supplied SQL, validation state, or extra keys allowed. Body limit: `65,536` bytes.
2. **Success envelope (`200 OK`):** `{ success: true, data: QueryResponseDTO }` with:
   - `request_id: string`
   - `status: "succeeded" | "empty" | "ambiguous" | "unsupported" | "insufficient_schema"`
   - `question: string`
   - `sql: string | null` (present on `succeeded`/`empty`; `null` otherwise)
   - `explanation_note: string | null`
   - `assumptions: string[]`
   - `clarification_question: string | null` (present on `ambiguous`)
   - `validation: QueryValidationSummaryDTO | null` (`is_valid`, `is_read_only_ast`, `is_schema_validated`, `referenced_tables`, `warnings`)
   - `execution: QueryExecutionPayloadDTO | null`
   - `explanation: ResultExplanationDTO | null`
   - `warnings: string[]`
3. **Generated SQL:** `data.sql` (`validation_result.normalized_sql` from M6). Read-only normalized SQL string; `null` for non-generated statuses.
4. **Query results:** `data.execution.rows` (`unknown[][]`) — positional row arrays paired with `data.execution.columns` to preserve duplicate column names unambiguously. `Decimal` values arrive as exact strings. Default PII columns (`email`, `phone`) plus `additional_masked_columns` arrive masked as `"[REDACTED]"`, listed in `data.execution.masked_columns`.
5. **Column metadata:** `data.execution.columns` (`{ name: string; data_type: string | null }[]`).
6. **Result explanations:** `data.explanation` (`status: "explained" | "empty_result" | "skipped" | "unavailable"`, `summary`, `key_observations`, `rows_provided_to_llm`, `was_truncated_for_llm`, `masked_columns`, `model`, `usage_metadata`, `error_message`, `created_at`). Decoupled so explanation failure never discards query results.
7. **Row limits & truncation:** `execution.metadata.row_count`, `execution.metadata.max_rows`, `execution.metadata.truncated`.
8. **Execution metadata:** `execution.metadata.{request_id, database_name, schema_name, row_count, truncated, max_rows, timeout_ms, duration_ms, executed_at, read_only_enforced}`.
9. **SQL / request validation errors:**
   - BFF invalid body → `400 INVALID_REQUEST`.
   - FastAPI `RequestValidationError` → `422 INVALID_REQUEST`.
   - M6 SQL validation failed → `422 SQL_VALIDATION_FAILED` with sanitized `error.issues[]` (`code`, `severity`, `message`; zero raw SQL).
   - M7 execution rejected → `422 EXECUTION_REJECTED`.
10. **Execution & upstream errors:** `400` (`INVALID_INPUT`), `401` (expired session), `403` (CSRF/forbidden), `404` (`NOT_FOUND`), `413` (`PAYLOAD_TOO_LARGE`), `429` (`EXECUTOR_BUSY` / `LLM_RATE_LIMITED` / `RATE_LIMITED` + `Retry-After`), `500` (`EXECUTION_FAILED` / `INTERNAL_SERVER_ERROR`), `502` (`LLM_UPSTREAM_ERROR` / `INVALID_UPSTREAM_RESPONSE`), `503` (`DATABASE_UNAVAILABLE` / `LLM_UNAVAILABLE` / `BACKEND_UNAVAILABLE`), `504` (`QUERY_TIMEOUT` / `LLM_TIMEOUT` / `UPSTREAM_TIMEOUT`).
11. **Execution model:** Strictly synchronous single HTTP request (`90s` BFF timeout; client timeout set to `95s` so server `504` arrives cleanly). No progress stream or cancellation endpoint.
12. **Optional/nullable fields:** `sql`, `explanation_note`, `clarification_question`, `validation`, `execution`, `explanation`, `data_type`, `summary`, `model`, `usage_metadata`, `usage_metadata.*`, `error_message`, `requestId`, `issues`, `retryAfterSeconds`.
13. **Reusable components:** `AuthProvider` (`markUnauthenticated`), `BackendHealthProvider` (`useBackendHealth`), `ui/{Badge,Button,Card,Input,Spinner,Textarea}`, `browser-client.ts`, `auth/client.ts` CSRF constants.

---

## 3. Contract Compatibility Verdict

**Compatible — zero backend or BFF changes required.** Note one minor validator nuance: BFF `validateQueryRequestBody()` checks ASCII alphanumeric `/[A-Za-z0-9]/` (slightly stricter than Python's `str.isalnum()`), so client-side validation will match the BFF rule directly to prevent unexpected `400` responses.

---

## 4. Implementation Plan

- Export `CSRF_HEADER_NAME` / `CSRF_HEADER_VALUE` from `web/src/lib/auth/client.ts`.
- Create `web/src/lib/backend/query-validation.ts` for client-side request validation, payload construction, and safe cell/duration formatting utilities (zero backend imports).
- Extend `web/src/lib/backend/browser-client.ts` with `submitBackendQuery()` (adds CSRF header, `95s` timeout, `outcomeUnknown` flag on network/timeout errors, zero automatic retries).
- Build modular UI components under `web/src/components/query/`:
  - `query-workspace.tsx` (page header w/ live health badge, composer w/ Ctrl/Cmd+Enter & char count, optional business context & supported query settings, in-flight guard, honest loading state, lightweight in-memory session history, focus management)
  - `query-sql-panel.tsx` (monospaced scrollable SQL block, accessible copy button, validation summary & warnings)
  - `query-results-table.tsx` (dynamic positional columns, sticky headers, horizontal scroll, safe cell formatting, `NULL` & `[REDACTED]` distinction, empty state, metadata strip)
  - `query-explanation-panel.tsx` (handles `explained`, `empty_result`, `skipped`, `unavailable`, `null`)
  - `query-error-alert.tsx` (handles all HTTP statuses `400–504`, `issues[]`, `Retry-After`, `requestId`, unknown-outcome warning, manual Retry button)
- Replace `web/src/app/query/page.tsx` with `<QueryWorkspace />`.
- Update `web/src/lib/navigation.ts` query item description/badge (remove stale `"Stage 4"` badge).
- Update `web/tests/dashboard.test.tsx` (no longer asserts `/query` is disabled).
- Create `web/tests/query-experience.test.tsx` covering input, API/CSRF, duplicate submission guard, results, SQL copy, explanation, all HTTP errors + unknown outcome, and accessibility.
- Verify with `npm test`, `npm run lint`, `npx tsc --noEmit`, `npm run build`, Python regression (`pip check`, `compileall`, `pytest -q`), secret/import isolation scan, and headless Chrome responsive sweep (`360/390/768/1024/1440px`) + controlled local mocked-LLM live browser integration (no billable Gemini calls).
