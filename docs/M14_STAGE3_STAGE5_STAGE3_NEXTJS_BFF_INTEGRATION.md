# QueryMate — M14 Stage 3.5.3: Next.js BFF Persistence Integration

**Date:** `2026-12-30` (verified `2027-01-02`)  
**Branch:** `feat/m14-nextjs-frontend` (uncommitted, unpushed)  
**Status:** **`COMPLETED & VERIFIED`** *(pending user approval before Stage 3.5.4)*

---

## 1. BFF Endpoint Inventory & FastAPI Forwarding Paths

All routes declare `runtime = "nodejs"` and `dynamic = "force-dynamic"`, reuse the Stage 3.1/3.2 server-only BFF stack, and forward strictly through the fixed `UPSTREAM_PATHS` allowlist in `web/src/lib/backend/client.server.ts`.

| Method | Next.js BFF Route | FastAPI Upstream Path | Auth | CSRF | Timeout | Body Limit |
| :--- | :--- | :--- | :---: | :---: | ---: | ---: |
| `GET` | `/api/backend/history` | `GET /api/v1/query-history` | Yes (`401`) | No | `15 s` | — |
| `DELETE` | `/api/backend/history?confirm=true` | `DELETE /api/v1/query-history?confirm=true` | Yes (`401`) | Yes (`403`) | `15 s` | — |
| `GET` | `/api/backend/history/[id]` | `GET /api/v1/query-history/{id}` | Yes (`401`) | No | `15 s` | — |
| `DELETE` | `/api/backend/history/[id]` | `DELETE /api/v1/query-history/{id}` | Yes (`401`) | Yes (`403`) | `15 s` | — |
| `GET` | `/api/backend/saved-queries` | `GET /api/v1/saved-queries` | Yes (`401`) | No | `15 s` | — |
| `POST` | `/api/backend/saved-queries` | `POST /api/v1/saved-queries` | Yes (`401`) | Yes (`403`) | `15 s` | `16 KB` |
| `GET` | `/api/backend/saved-queries/[id]` | `GET /api/v1/saved-queries/{id}` | Yes (`401`) | No | `15 s` | — |
| `PATCH` | `/api/backend/saved-queries/[id]` | `PATCH /api/v1/saved-queries/{id}` | Yes (`401`) | Yes (`403`) | `15 s` | `16 KB` |
| `DELETE` | `/api/backend/saved-queries/[id]` | `DELETE /api/v1/saved-queries/{id}` | Yes (`401`) | Yes (`403`) | `15 s` | — |

*(Existing routes `/api/auth/{login,session,logout}` and `/api/backend/{health,schema,query}` remain intact.)*

---

## 2. Request Validation (`web/src/lib/backend/persistence-validation.ts`)

- **UUID path segments:** Strict regex `^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$` (case-insensitive) enforced **both** in route handlers (`422 INVALID_REQUEST`) and inside `buildUpstreamUrl()` (blocks path traversal like `../health`).
- **List query params:** Only `limit` (`1..100`), `cursor` (`<=512`, base64url, no control chars), `search` (`<=200`, no control chars), and `status` (history only, 8-value allowlist) are accepted. Duplicate or unexpected params (including `owner_id`) return `422`.
- **Bulk delete (`DELETE /api/backend/history`):** Requires exactly `?confirm=true`; rejects missing/false/extra params (including `owner_id`) with `422`.
- **Saved-query `POST` / `PATCH` bodies:** Require `Content-Type: application/json`, bounded to `16_384` bytes (`BACKEND_MAX_PERSISTENCE_BODY_BYTES`). Strictly allowlist Stage 3.5.2 fields (`PATCH` requires `expected_version >= 1`). Rejects unknown fields, `owner_id`, `generated_sql`, and `sql` with `422` (never silently strips invalid keys).
- **Upstream response parsers:** Strictly project known DTO fields and validate types/UUIDs/limits, dropping unexpected keys.

---

## 3. Authentication, CSRF, Caching & Error Handling

- **Authentication:** Reuses `requireAuthenticatedSession(request)` verifying the Stage 3.1 HMAC-SHA256 stateless cookie (`__Host-querymate_session` in production). Browser `Authorization` and `Cookie` headers are never forwarded to FastAPI.
- **CSRF:** Every `POST`, `PATCH`, and `DELETE` calls `verifyCsrfRequest(request)` (`Content-Type: application/json`, `X-QueryMate-Requested-With: 1`, matching `Origin`, non-cross-site `Sec-Fetch-Site`).
- **Caching & retries:** Every response sets `Cache-Control: no-store, no-cache, must-revalidate, private`, `Pragma: no-cache`, and `X-Content-Type-Options: nosniff`. Zero automatic retries; `redirect: "error"`.
- **Request ID propagation:** Validated `X-Request-ID` forwarded upstream and returned on success and error envelopes.
- **Error envelope & status preservation:** Extended `web/src/lib/backend/contracts.ts` and `web/src/lib/backend/errors.ts` with `METADATA_DB_UNAVAILABLE` (`503`), `NOT_FOUND` (`404`), and `CONFLICT` (`409`, now preserved instead of collapsing to `502`). Upstream `401` maps generically to `502`; timeouts map to `504 UPSTREAM_TIMEOUT`; connection failures map to `503 BACKEND_UNAVAILABLE`; malformed JSON maps to `502 INVALID_UPSTREAM_RESPONSE`. Internal exception text, URLs, and tokens are never forwarded.

---

## 4. Security Summary

- Backend base URL and `API_ACCESS_TOKEN` remain strictly server-only (`0` secret hits in client bundles; `0` client imports of `server-only` modules).
- Fixed `UPSTREAM_PATHS` map prevents arbitrary URL or path forwarding.
- Shared `demo_workspace` ownership remains enforced solely server-side by FastAPI (clients cannot pass `owner_id`).
- Saved queries store natural-language templates only; zero SQL execution paths added.

---

## 5. Example Frontend Fetch Calls (For Future Stage 3.5.4 UI)

```ts
// List query history
const list = await fetch("/api/backend/history?limit=20&status=succeeded", {
  method: "GET",
  credentials: "same-origin",
  cache: "no-store",
});

// Create saved query
const created = await fetch("/api/backend/saved-queries", {
  method: "POST",
  credentials: "same-origin",
  cache: "no-store",
  headers: {
    "Content-Type": "application/json",
    "X-QueryMate-Requested-With": "1",
  },
  body: JSON.stringify({
    name: "Top Customers",
    question: "Show top 5 customers by revenue",
    max_rows: 5,
    include_explanation: true,
  }),
});

// Update saved query (optimistic concurrency)
await fetch(`/api/backend/saved-queries/${id}`, {
  method: "PATCH",
  credentials: "same-origin",
  cache: "no-store",
  headers: {
    "Content-Type": "application/json",
    "X-QueryMate-Requested-With": "1",
  },
  body: JSON.stringify({ expected_version: 1, name: "Top 5 Customers" }),
});

// Bulk-clear workspace history
await fetch("/api/backend/history?confirm=true", {
  method: "DELETE",
  credentials: "same-origin",
  cache: "no-store",
  headers: {
    "Content-Type": "application/json",
    "X-QueryMate-Requested-With": "1",
  },
  body: JSON.stringify({}),
});
```

---

## 6. Verification Results

| Check | Status | Result |
| :--- | :---: | :--- |
| `npm run lint` (`web/`) | **PASS** | Exit `0` (zero errors/warnings) |
| `npx tsc --noEmit` (`web/`) | **PASS** | Exit `0` |
| `npm test` (`web/`) | **PASS** | **`10` files, `44/44` passed** (`36.49s`; includes `4` comprehensive test blocks in `backend-persistence-routes.test.ts`) |
| `npm run build` (`web/`) | **PASS** | Next.js `16.5.3` Turbopack (`11` static + **`10` dynamic `ƒ` routes**), exit `0` |
| Bundle secret & import-isolation scan | **PASS** | `SCANNED_STATIC_FILES=19`, `BUNDLE_SECRET_HITS=0`, `CLIENT_SERVER_ONLY_IMPORT_HITS=0` |
| Python regression (`pip check`, `compileall`, `pytest -q`) | **PASS** | `pip check` clean, `compileall backend` exit `0`, **`565 passed, 23 warnings in 55.69s`** |
| Local HTTP smoke (`next start :3110` + FastAPI `:8014` + PG 17, ephemeral secrets, zero Gemini calls) | **PASS** | `unauth_session=200`, `unauth_history=401`, `unauth_saved=401`, `login=200` (`__Host-`, `HttpOnly`, `Secure`, `SameSite=Lax`), `health=200` (`healthy`), `schema=200` (`4` tables), `query_invalid=400`, `history_list_no_meta=503` (`METADATA_DB_UNAVAILABLE`, `no-store`, `X-Request-ID`), `history_bad_uuid=422`, `history_bulk_no_confirm=422`, `history_bulk_no_csrf=403`, `saved_list_no_meta=503`, `saved_create_reject_owner=422`, `saved_patch_missing_version=422`, `saved_create_no_meta=503`, `logout=200`, `secret_leaked=false` |
| `git diff --check` | **PASS** | Exit `0` (CRLF notices only) |

*(Note on `smoke_m14_s353.py`: `next start` runs `NODE_ENV=production` so the login cookie carries `__Host-` + `Secure`; `httpx` omits `Secure` cookies over plain `http://127.0.0.1`, so the smoke test forwarded the exact returned `Set-Cookie` pair explicitly in the `Cookie` header to exercise the authenticated BFF round-trips.)*

---

## 7. Files Created & Modified

### Created (`7`)
- `web/src/lib/backend/persistence-validation.ts`
- `web/src/app/api/backend/history/route.ts`
- `web/src/app/api/backend/history/[id]/route.ts`
- `web/src/app/api/backend/saved-queries/route.ts`
- `web/src/app/api/backend/saved-queries/[id]/route.ts`
- `web/tests/backend-persistence-routes.test.ts`
- `docs/M14_STAGE3_STAGE5_STAGE3_NEXTJS_BFF_INTEGRATION.md`

### Modified (`4`)
- `web/src/lib/backend/types.ts` (added browser-safe persistence DTO types)
- `web/src/lib/backend/contracts.ts` (added `BACKEND_MAX_PERSISTENCE_BODY_BYTES`, 3 error codes, DTO re-exports)
- `web/src/lib/backend/errors.ts` (added `409 CONFLICT` preservation + `METADATA_DB_UNAVAILABLE` / `NOT_FOUND` / `CONFLICT` safe messages)
- `web/src/lib/backend/client.server.ts` (added `persistence: 15_000`, `history` & `savedQueries` fixed paths, `PATCH`/`DELETE` support, UUID-validated `pathId`)
