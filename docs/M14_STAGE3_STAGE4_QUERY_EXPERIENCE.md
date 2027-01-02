# QueryMate — M14 Stage 3.4: Natural Language Query Experience

**Date:** `2026-12-30`  
**Branch:** `feat/m14-nextjs-frontend` (uncommitted, unpushed)  
**Status:** **`COMPLETED`** *(pending user review before Stage 3.5)*

---

## 1. Architecture Summary

Replaces the Stage 2 `/query` preview with the live authenticated natural-language query workspace using the existing Stage 3.1 session authentication and Stage 3.2 Next.js BFF (`POST /api/backend/query`). Zero new npm dependencies were added, and `backend/`, `frontend/` (Streamlit), `database/`, `.github/`, `web/package.json`, and `docs/MILESTONE_TRACKER.md` remain untouched.

- **Client validation & formatting (`web/src/lib/backend/query-validation.ts`):** Mirrors exact BFF/FastAPI constraints (including ASCII alphanumeric matching) and converts arbitrary cell values into safe plain-text rendering metadata (zero HTML generation).
- **Browser BFF client (`web/src/lib/backend/browser-client.ts`):** Extended with `submitBackendQuery()` reusing exported `CSRF_HEADER_NAME` / `CSRF_HEADER_VALUE` from `web/src/lib/auth/client.ts`, `credentials: "same-origin"`, `cache: "no-store"`, `95_000 ms` timeout (exceeding the BFF's `90_000 ms` timeout so upstream `504` arrives cleanly), `outcomeUnknown` tagging on timeout/network errors, and zero automatic retries.
- **Modular workspace UI (`web/src/components/query/`):**
  - `query-workspace.tsx` — Page header with live `useBackendHealth()` badge, accessible composer with character counters and Ctrl/Cmd+Enter submit, optional `business_context`, collapsible supported query settings, synchronous `inFlightRef` duplicate-submit guard, honest loading indicator, non-generated outcome cards (`ambiguous`, `unsupported`, `insufficient_schema`), focus management, and lightweight in-memory session history (max 10 items, zero `localStorage` persistence).
  - `query-sql-panel.tsx` — Read-only monospaced horizontally scrollable `<pre><code>` viewer, accessible Copy SQL button with `aria-live` feedback, validation badges (`Read-only AST`, `Schema validated`), referenced tables, M5 `explanation_note`, `assumptions`, and merged `warnings`.
  - `query-results-table.tsx` — Dynamic positional columns (`${col.name}-${colIdx}` preserving duplicate column names), sticky `<thead>` headers, horizontal/vertical scroll container, semantic `<table>`/`<caption>`/`<th scope="col">`, distinct `NULL` and `[REDACTED]` pills, exact `Decimal` strings, formatted ISO timestamps with raw `title`, empty-results state, and metadata strip displaying only backend-returned fields.
  - `query-explanation-panel.tsx` — Handles `explained`, `empty_result`, `skipped`, `unavailable` (preserving query results), and `null` without fabricating content.
  - `query-error-alert.tsx` — Handles `400`, `403`, `404`, `413`, `422` (with sanitized `issues[]`), `429` (`Retry-After` guidance), `500`, `502`, `503`, `504`, network failures, `outcomeUnknown` warnings, `Reference ID`, and manual-only Retry.

---

## 2. Exact API Contract Used

### Request (`POST /api/backend/query` → FastAPI `POST /api/v1/query`)
Headers: `Content-Type: application/json`, `X-QueryMate-Requested-With: 1`, same-origin cookies/origin.  
Allowed JSON body (`<=65,536` bytes, no extra keys, no client-supplied SQL):
- `question` (required, trimmed `3..2000` chars, ASCII alphanumeric, allows `\t\n\r`)
- `business_context` (optional, trimmed `<=2000` chars, allows `\t\n\r`)
- `schema_name` (optional, trimmed `<=128` chars, rejects all ASCII control chars `<32` and `127`)
- `force_schema_refresh` (boolean, default `false`)
- `max_rows` (optional integer `1..1000`; backend default `100`)
- `timeout_ms` (optional integer `100..30000`; backend default `5000`)
- `include_explanation` (boolean, default `true`)
- `additional_masked_columns` (optional string array, max `50` unique trimmed items, `1..256` chars each)

### Response (`200 OK` → `{ success: true, data: QueryResponseDTO }`)
- `request_id`, `status` (`"succeeded" | "empty" | "ambiguous" | "unsupported" | "insufficient_schema"`), `question`, `sql`, `explanation_note`, `assumptions`, `clarification_question`, `validation`, `execution` (positional `columns`, `rows`, `metadata`, `masked_columns`), `explanation` (`status: "explained" | "empty_result" | "skipped" | "unavailable"`, `summary`, `key_observations`, `rows_provided_to_llm`, `was_truncated_for_llm`, `masked_columns`, `model`, `usage_metadata`, `error_message`, `created_at`), `warnings`.

### Errors (`{ success: false, error: { code, message, requestId?, issues? } }`)
- `401` immediately invokes `markUnauthenticated()`, clears active result and in-memory history, and redirects to `/login?next=%2Fquery`.
- `504` timeout and network interruptions mark `outcomeUnknown: true` and advise the user to review before manually retrying; zero automatic retries occur.

---

## 3. Execution Behavior & Security

- `POST /api/v1/query` is strictly synchronous; UI displays an honest general status (`"Generating and executing your query..."`) with `role="status"` / `aria-live="polite"`. No fake multi-step progress stages or non-functional cancel buttons are rendered.
- All user questions, business context, SQL, explanations, and returned database cells are rendered strictly as plain React text nodes (no `dangerouslySetInnerHTML`, no raw SQL execution, no backend secrets or tokens in browser bundles).
- PII columns (`email`, `phone`, plus `additional_masked_columns`) arrive masked as `"[REDACTED]"` from FastAPI and render with clear visual pills.
- Recent query history is strictly in-memory React state (max `10` entries) and never written to `localStorage` or `sessionStorage`.

---

## 4. Files Created & Modified

### Created (`9`)
- `docs/M14_STAGE3_STAGE4_AUDIT.md`
- `docs/M14_STAGE3_STAGE4_QUERY_EXPERIENCE.md`
- `web/src/lib/backend/query-validation.ts`
- `web/src/components/query/query-workspace.tsx`
- `web/src/components/query/query-sql-panel.tsx`
- `web/src/components/query/query-results-table.tsx`
- `web/src/components/query/query-explanation-panel.tsx`
- `web/src/components/query/query-error-alert.tsx`
- `web/tests/query-experience.test.tsx`

### Modified (`6`)
- `web/src/lib/auth/client.ts` (exported `CSRF_HEADER_NAME` and `CSRF_HEADER_VALUE`)
- `web/src/lib/backend/browser-client.ts` (added `submitBackendQuery()`, `QuerySubmitResult`, `outcomeUnknown` flag, `500` friendly message)
- `web/src/components/ui/textarea.tsx` (extended `ComponentProps<"textarea">` so React 19 `ref` typing is valid)
- `web/src/app/query/page.tsx` (replaced Stage 2 preview with `<QueryWorkspace />`)
- `web/src/lib/navigation.ts` (updated `/query` description and removed stale `"Stage 4"` badge)
- `web/tests/dashboard.test.tsx` (updated `/query` test expectation from disabled `Generate SQL` to enabled `Run Query`)

---

## 5. Verification Results (`2026-12-30`)

| Check | Status | Result |
| :--- | :--- | :--- |
| `npm test` (`web/`) | **PASS** | `9` files, **`40/40` passed** (`15.02s`, exit `0`) |
| `npm run lint` (`web/`) | **PASS** | Exit `0` (zero errors/warnings) |
| `npx tsc --noEmit` (`web/`) | **PASS** | Exit `0` |
| `npm run build` (`web/`) | **PASS** | Next.js `16.5.3` Turbopack (`11` static routes + `6` dynamic `ƒ` routes), exit `0` |
| Python regression (`pip check`, `compileall`, `pytest -q`) | **PASS** | `pip check` clean, `compileall` exit `0`, **`553 passed, 23 warnings in 42.56s`** |
| Bundle secret & isolation scan | **PASS** | `SCANNED_STATIC_FILES=19`, `BUNDLE_SECRET_HITS=0`, `CLIENT_SERVER_ONLY_IMPORT_HITS=0` |
| Controlled live Chrome E2E (`next start :3109` + FastAPI `:8013` + PG 17, offline LLM dependency overrides) | **PASS** | Unauth `/query` → `/login?next=%2Fquery`; login → `/query` (`Connected`); valid query returned `5` real rows from `customers` with real M6 validation, real M7 read-only execution (`15 ms`), real M8 `[REDACTED]` masking on `email`/`phone`, SQL panel, explanation, and session history; unsupported query showed `Question Not Supported` with zero SQL; empty query showed `No matching rows returned`; `5` viewports (`360/390/768/1024/1440px`) `overflow: false`; `secretLeakInDom: false`; `localStorageKeys: []`; `consoleErrors: []`; `exceptions: []`; `failedRequests: []`; 3 full-page screenshots visually inspected |
| Live Gemini NL-to-SQL & explanation API execution through `/query` | **UNVERIFIED** | Intentionally not invoked against billable Gemini API quota; offline FastAPI dependency overrides used instead |
| Live Vercel/Render HTTPS deployment E2E | **UNVERIFIED** | Deferred to M15 |

---

## 6. Known Limitations

- Live billable Gemini generation/explanation through `/query` was not invoked during Stage 3.4 verification (`dependency_overrides` stubbed only the two LLM providers while keeping M3, M6, M7, M8 masking, and PostgreSQL 17 live).
- Shared `AppShell` footer text still displays `Authenticated BFF Workspace · Stage 3.3` (kept minimal to avoid editing unrelated shell code).
- Persistent query history (`/history`), saved queries (`/saved`), and CSV/export actions are intentionally out of scope for Stage 3.4.
- `layout-and-theme.test.tsx` continues to log a benign jsdom `Not implemented: navigation to another Document` notice on an unmocked `<a href="/tables">` click.
- Physical mobile device touch testing and live Render/Vercel HTTPS verification remain pending M15.
