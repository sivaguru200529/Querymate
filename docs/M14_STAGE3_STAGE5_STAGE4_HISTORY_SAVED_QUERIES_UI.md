# M14 Stage 3.5.4 — History & Saved Queries UI Verification Report

**Milestone:** M14 — Next.js Frontend Development  
**Stage:** Stage 3.5.4 — History & Saved Queries UI (final stage of M14 Stage 3.5)  
**Branch:** `feat/m14-nextjs-frontend` (HEAD `be43742`; uncommitted, unpushed)  
**Status:** **PARTIAL** — UI implementation, offline Vitest tests, ESLint/TypeScript/build, backend regressions, bundle security scans, and offline-metadata headless Chrome responsive/theme verification all passed; **live PostgreSQL 17 end-to-end metadata persistence verification is `BLOCKED`** because `METADATA_DATABASE_URL` is not configured in the process environment or `.env`.

---

## 1. Scope & Execution Guardrails

- Implemented **Stage 3.5.4 only** (UI, typed BFF browser client, client form validation, reusable modals, Query Workspace integration, Vitest coverage, documentation).
- Preserved all prior uncommitted M14 work (Stages 1–3.5.3).
- No branch switches, resets, stashes, commits, pushes, merges, or deployments were performed.
- No new npm or Python dependencies were added.
- Untouched components confirmed via `git status --short`:
  - Streamlit frontend (`frontend/`)
  - Database migrations (`database/migrations/`) and `database/init.sql`
  - FastAPI persistence routes and contracts (`backend/api/routes/history.py`, `backend/api/routes/saved_queries.py`, `backend/models/metadata.py`, `backend/models/persistence_api.py`)
  - Auth architecture (`web/src/lib/auth/*`, `web/src/app/api/auth/*`)
  - Environment files (`.env*`)
  - Milestone tracker (`docs/MILESTONE_TRACKER.md`)

---

## 2. Architecture & Data Flow

```text
Browser UI (/history, /saved, /query)
   │  relative same-origin fetch() + CSRF header on mutations
   │  (zero direct FastAPI calls, zero secrets, zero localStorage query persistence)
   ▼
Next.js BFF Route Handlers
   ├─ /api/backend/history{,/[id]}
   └─ /api/backend/saved-queries{,/[id]}
   ▼
FastAPI Backend
   ├─ /api/v1/query-history{,/{id}}
   └─ /api/v1/saved-queries{,/{id}}
   ▼
PostgreSQL metadata schema (querymate_meta) via querymate_meta_app
```

---

## 3. Contract Verification & Key Findings

1. **History status enum alignment:** Verified actual `QueryHistoryStatus` in `backend/models/metadata.py` and `web/src/lib/backend/types.ts` uses `"failed"` (not `"execution_failed"`). `HISTORY_STATUS_OPTIONS` lists the exact 8 supported backend values:
   `succeeded`, `empty`, `ambiguous`, `unsupported`, `insufficient_schema`, `validation_failed`, `timed_out`, `failed`.
2. **Reuse / Open transfer safety:** Implemented via opaque UUID query parameters (`/query?historyId=<uuid>` and `/query?savedId=<uuid>`). `QueryWorkspace` validates UUID syntax client-side before calling the BFF, loads the record via `GET /api/backend/history/[id]` or `GET /api/backend/saved-queries/[id]`, displays a `"Loaded from Query History"` / `"Loaded saved query: <name>"` banner, and **never** auto-executes `POST /api/backend/query`. No questions, SQL, or query settings are written to `localStorage`.
3. **Shared workspace notice:** Both `/history` and `/saved` display an explicit shared demo workspace notice without exposing internal `owner_id`.
4. **Live metadata database availability:** Checked presence only (never read or printed secret values):
   - `PROC_METADATA_DATABASE_URL=ABSENT`
   - `DOTENV_METADATA_DATABASE_URL=False`

---

## 4. Files Created & Updated (Stage 3.5.4)

### Created
- [dialog.tsx](file:///c:/Users/91934/Documents/Projects/QueryMate/web/src/components/ui/dialog.tsx) — Accessible modal dialog (`role="dialog"`, `aria-modal="true"`, `Escape` close, initial focus & focus restoration, backdrop close guarded by `preventClose`, scrollable body, `44px` mobile close target).
- [persistence-form-validation.ts](file:///c:/Users/91934/Documents/Projects/QueryMate/web/src/lib/backend/persistence-form-validation.ts) — Client UUID check, exact 8 `HISTORY_STATUS_OPTIONS`, status badge mapping, timestamp formatter, and Saved Query create/update form validators emitting `expected_version` and `clear_*` flags while strictly omitting `owner_id`, `sql`, and `generated_sql`.
- [shared-workspace-notice.tsx](file:///c:/Users/91934/Documents/Projects/QueryMate/web/src/components/persistence/shared-workspace-notice.tsx) — Notice explaining shared demo workspace visibility.
- [confirm-delete-dialog.tsx](file:///c:/Users/91934/Documents/Projects/QueryMate/web/src/components/persistence/confirm-delete-dialog.tsx) — Reusable confirmation dialog for single history delete, bulk history clear, and saved query delete.
- [saved-query-form-dialog.tsx](file:///c:/Users/91934/Documents/Projects/QueryMate/web/src/components/persistence/saved-query-form-dialog.tsx) — Create/edit modal handling validation, `409 CONFLICT` (duplicate name / stale version + `Reload Latest`), `401` expiry, and synchronous `inFlightRef` duplicate-submit guard (key-remounted inner form; zero effect-driven state resets).
- [history-explorer.tsx](file:///c:/Users/91934/Documents/Projects/QueryMate/web/src/components/persistence/history-explorer.tsx) — Complete `/history` workspace with debounced search (`300ms`), stale out-of-order response guard (`requestSeqRef`), all 8 real status filters, cursor-stack Previous/Next pagination, desktop table (no SQL column) + mobile cards, detail modal with display-only SQL + Copy SQL + `Reuse Question` link, single delete & shared-workspace bulk clear showing actual `deleted_count`, loading/empty/error states, and `aria-live="polite"` status banner.
- [saved-queries-explorer.tsx](file:///c:/Users/91934/Documents/Projects/QueryMate/web/src/components/persistence/saved-queries-explorer.tsx) — Complete `/saved` workspace with debounced search, stale response guard, cursor pagination, responsive template cards (name, description, question, schema, settings, `updated_at`, `v<N>`), `Open` (`/query?savedId=<uuid>`), `Edit`, `Delete`, create modal, loading/empty/error states, and `aria-live="polite"` status banner.
- [history-and-saved-ui.test.tsx](file:///c:/Users/91934/Documents/Projects/QueryMate/web/tests/history-and-saved-ui.test.tsx) — **35 Vitest tests** (16 History + 17 Saved Queries/Workspace + 2 dedicated Security invariant tests).
- [M14_STAGE3_STAGE5_STAGE4_HISTORY_SAVED_QUERIES_UI.md](file:///c:/Users/91934/Documents/Projects/QueryMate/docs/M14_STAGE3_STAGE5_STAGE4_HISTORY_SAVED_QUERIES_UI.md) — This report.

### Updated
- [browser-client.ts](file:///c:/Users/91934/Documents/Projects/QueryMate/web/src/lib/backend/browser-client.ts) — Added `409` friendly message, `BffResult<T>`, `callPersistenceBff<T>()`, DTO guards, and all 9 typed persistence methods (relative same-origin URLs, `credentials: "same-origin"`, `cache: "no-store"`, CSRF headers on mutations, `AbortSignal.timeout(20_000)`, zero auto-retries).
- [index.ts](file:///c:/Users/91934/Documents/Projects/QueryMate/web/src/components/ui/index.ts) — Re-exported `Dialog`.
- [page.tsx](file:///c:/Users/91934/Documents/Projects/QueryMate/web/src/app/history/page.tsx) — Renders `<HistoryExplorer />`.
- [page.tsx](file:///c:/Users/91934/Documents/Projects/QueryMate/web/src/app/saved/page.tsx) — Renders `<SavedQueriesExplorer />`.
- [page.tsx](file:///c:/Users/91934/Documents/Projects/QueryMate/web/src/app/query/page.tsx) — Wraps `<QueryWorkspace />` in `<Suspense>` with accessible loading fallback.
- [query-workspace.tsx](file:///c:/Users/91934/Documents/Projects/QueryMate/web/src/components/query/query-workspace.tsx) — Added `?historyId=` / `?savedId=` BFF prefill (restoring question, context, schema, and settings without auto-execution; invalid UUID rejected client-side; `settingsOpen` auto-expanded when non-default settings load), loaded-source banner, `Save Query` button + snapshot-initialized `<SavedQueryFormDialog mode="create" />`, and inline confirmation banner.
- [navigation.ts](file:///c:/Users/91934/Documents/Projects/QueryMate/web/src/lib/navigation.ts) — Updated `/history` and `/saved` descriptions from placeholder wording to live descriptions.
- [dashboard.test.tsx](file:///c:/Users/91934/Documents/Projects/QueryMate/web/tests/dashboard.test.tsx) — Updated `/history` test to stub `/api/backend/history` and assert `"No queries yet."`.
- [query-experience.test.tsx](file:///c:/Users/91934/Documents/Projects/QueryMate/web/tests/query-experience.test.tsx) — Added `useSearchParams: () => new URLSearchParams()` to its `next/navigation` mock.

---

## 5. React 19 ESLint Resolution

Initial `eslint .` flagged 4 `react-hooks/set-state-in-effect` errors:
1. `history-explorer.tsx` — Refactored to derive `isLoading = !isRefreshing && resolvedKey !== queryKey` and perform async `listQueryHistory(...).then(...)` directly inside `useEffect` (zero synchronous `setState` in effect).
2. `saved-queries-explorer.tsx` — Same derived `isLoading` + async `.then(...)` pattern.
3. `saved-query-form-dialog.tsx` — Extracted `SavedQueryFormDialogInner` keyed on mode/record ID/version when `open` is true, initializing form state synchronously via `useState` (removed `useEffect` entirely).
4. `query-workspace.tsx` — Derived `invalidPrefillError` and `isLoadingPrefill` during render; only async BFF `.then(...)` callbacks call `setState`.

Also removed duplicate `sr-only` `aria-live="polite"` spans in `history-explorer.tsx` and `saved-queries-explorer.tsx` so status banners announce once via `role="status" aria-live="polite"`.

---

## 6. Automated Verification Results

| Check | Command | Result |
|---|---|---|
| ESLint | `npm run lint` | **PASS** — exit `0` (`0` errors, `0` warnings) |
| TypeScript | `npm run typecheck` | **PASS** — exit `0` |
| Production build | `npm run build` | **PASS** — exit `0` (`11` static + `10` dynamic `ƒ` routes; benign external `package-lock.json` warning unchanged) |
| Frontend tests | `npm test` (Vitest) | **PASS** — **11 test files, 79/79 tests passed** (`35` new Stage 3.5.4 + `44` prior) |
| Python deps | `.\venv\Scripts\python.exe -m pip check` | **PASS** — `No broken requirements found.` |
| Python compile | `.\venv\Scripts\python.exe -m compileall -q backend` | **PASS** — exit `0` |
| Backend tests | `.\venv\Scripts\python.exe -m pytest -q` | **PASS** — **565 passed, 23 pre-existing benign warnings** (`48.23s`) |
| Bundle & isolation scan | `scan_bundles.py` | **PASS** — `SCANNED_STATIC_FILES=21 BUNDLE_SECRET_HITS=0 CLIENT_SERVER_ONLY_IMPORT_HITS=0` |
| Whitespace check | `git diff --check` | **PASS** — exit `0` (LF→CRLF notices only) |

Note: `web/tests/layout-and-theme.test.tsx` continues to log the benign jsdom notice `Not implemented: navigation to another Document`.

---

## 7. Vitest Coverage Matrix (`tests/history-and-saved-ui.test.tsx`)

- **Query History (16/16 PASS):** loading state; metadata table without SQL column; empty state + `/query` CTA; debounced search (`300ms`); all 8 exact API statuses (`failed`, never `execution_failed`); cursor pagination (Next/Previous preserving filter); detail dialog (metadata, SQL, warnings, `error_code`, referenced tables, masked columns); Copy SQL clipboard action; Reuse Question link (`/query?historyId=<uuid>`) + prefill without auto-run; single delete confirmation + CSRF header; shared-workspace bulk clear warning + actual `deleted_count`; failed delete (no auto-retry); `401` expiry; `503` unavailable (no fabricated rows); stale out-of-order response suppression; retry recovery + reset filters.
- **Saved Queries & Workspace Integration (17/17 PASS):** loading state; template card metadata; empty state + create CTA; debounced search; form validation; creation without `owner_id`/`sql`/`generated_sql` + CSRF header; `409` duplicate name conflict; edit with `expected_version` and `clear_*` flags preserving unchanged settings; `409` stale version conflict + `Reload Latest`; delete confirmation cancel; delete success + CSRF header; failed delete (no auto-retry); `Open` link (`/query?savedId=<uuid>`); `QueryWorkspace` restoring all saved settings without auto-execution; `QueryWorkspace` `Save Query` dialog prefill & submit; `401` expiry; `503` unavailable.
- **Security Invariants (2/2 PASS):** relative `/api/auth/` and `/api/backend/` paths only (zero direct FastAPI URLs), inert rendering of `<img src=x onerror=alert(1)>` in question/name/description/SQL, zero `localStorage` query storage, and malformed UUID rejection without calling the BFF.

---

## 8. Offline-Metadata Headless Chrome Responsive & Theme Verification

**Important distinction:** This check ran against an isolated scratch FastAPI launcher (`mocked_metadata_backend.py`) overriding `get_metadata_persistence_service` with an in-memory SQLite `StaticPool` `MetadataRepository` and stubbing Gemini dependencies. It verifies **real Next.js production rendering, responsiveness, themes, dialogs, and BFF wiring** — it does **not** verify live PostgreSQL 17 metadata persistence.

- **Viewport sweep (`360`, `390`, `768`, `1024`, `1440` px):**
  - `/history`: `overflow: false` at all 5 widths; mobile cards (`tableVisible: false`, `minButtonHeight: 44px`) at `360px` & `390px`; desktop table (`tableVisible: true`) at `768px`, `1024px`, `1440px`.
  - `/saved`: `overflow: false` at all 5 widths.
- **Visual inspection (dark & light themes):**
  - Inspected screenshots for `/history` (1440 dark/light, 360 dark, SQL detail dialog), `/saved` (1440 dark/light, 360 dark, create modal), and `/query` prefilled from saved query (`?savedId=`).
  - Confirmed SQL is absent from the table and displayed read-only inside the detail dialog with `Copy SQL` and `Reuse Question`.
  - Confirmed genuine light theme via real header theme toggle (`data-theme="light"`).
  - Confirmed mobile drawer opens cleanly at `360px`.
- **Interactive flow results:**
  - `loginToHistory`: `true`
  - `historySqlOnlyInDialog`: `true`
  - `historyReusePrefill`: `prefilled: true`, `autoExecuteCalls: 0`
  - `savedLoaded`: `true`
  - `savedCreate`: `dialogOpen: true`, `created: true`
  - `savedOpenPrefill`: `prefilled: true`, `autoExecuteCalls: 0`
  - `savedDelete`: modal opened (`modal: true`); script's naive `!document.body.innerText.includes('Browser Check Template')` check returned `false` because the post-delete confirmation banner displays `Deleted saved query "Browser Check Template".` (deletion behavior itself is verified in Vitest test 11).
  - `secrets_leaked`: `false`, `console_errors`: `[]`, `exceptions`: `[]`.
  - Observed `/api/backend/health` `503` in `failed_requests` solely because local PostgreSQL port `5432` is unreachable inside the sandboxed process; unrelated to `/history` or `/saved` BFF routes.

---

## 9. Live PostgreSQL 17 End-to-End Persistence Verification

**Status: `BLOCKED`**

- `METADATA_DATABASE_URL` is absent from both the process environment and `.env`.
- Per execution rules, `.env*` files were not modified and no credentials were requested or printed.
- To unblock real PostgreSQL 17 E2E verification, provide a configured `METADATA_DATABASE_URL` pointing to a migrated `querymate_meta` database (using least-privilege role `querymate_meta_app`) and run an authenticated smoke check covering:
  1. Execute a query on `/query` → verify a row appears in `/history`.
  2. Filter, search, paginate, open details, copy SQL, reuse question without auto-executing.
  3. Create, edit (including `409` stale version conflict check), reopen on `/query`, and delete a saved query.
  4. Delete a single history record and verify clear-all `deleted_count` on a disposable workspace.

---

## 10. Minor Pre-Existing Observation

- The shared `AppShell` footer currently displays `"Authenticated BFF Workspace · Stage 3.3"` (unchanged to avoid unnecessary edits outside Stage 3.5.4 scope).

---

## 11. Next Recommended Action

- Review and approve Stage 3.5.4 UI implementation (`PASS` for all offline/build/bundle/responsive checks; `BLOCKED` solely on live PostgreSQL `METADATA_DATABASE_URL` E2E verification).
- Keep all work uncommitted on `feat/m14-nextjs-frontend` until explicitly authorized to run live E2E checks or proceed to the next M14 stage / Git release.
