# QueryMate — M14 Stage 3.3: Frontend Authentication Integration

**Date:** `2026-12-30`  
**Branch:** `feat/m14-nextjs-frontend` (uncommitted, unpushed)  
**Status:** **`COMPLETED`** *(pending user review before Stage 3.4)*

---

## 1. Architecture Summary

Integrates Stage 3.1 stateless HMAC-SHA256 authentication and Stage 3.2 server-only Next.js BFF routes into the Stage 2 design system without adding dependencies, modifying `backend/` or `frontend/`, or introducing natural-language query execution UI (`/query` remains the Stage 2 preview).

- **Shared browser-safe DTOs:** Extracted into `web/src/lib/backend/types.ts` and re-exported by `server-only` `web/src/lib/backend/contracts.ts`.
- **Typed browser BFF client (`web/src/lib/backend/browser-client.ts`):** Calls same-origin `GET /api/backend/health` and `GET /api/backend/schema` (`credentials: "same-origin"`, `cache: "no-store"`, `AbortSignal.timeout`), handles `400/401/403/404/413/422/429/502/503/504`, preserves `Retry-After` & `X-Request-ID`, and retains embedded `data` on HTTP `503` health responses so `database_unavailable` stays distinct from `backend_unavailable`.
- **Single shared health fetch (`BackendHealthProvider`):** Mounted only inside the authenticated shell so Header and Dashboard share one `/api/backend/health` request (no polling spam; manual Refresh/Retry).

---

## 2. Protected Routes, Redirects & Session Lifecycle

- **Protected routes:** `/`, `/query`, `/history`, `/saved`, `/schema`, `/tables`, `/settings`.
- **Public route:** `/login` (clean centered shell without sidebar or protected header).
- **No protected content flash:** While `authStatus === "loading"` or `"unauthenticated"`, `AppShell` renders only a centered accessible loading/redirect indicator — sidebar, header, and page children never mount.
- **Open-redirect protection (`web/src/lib/auth/redirects.ts`):** `getSafeRedirectPath()` allowlists only known internal routes, rejecting external URLs, `//`, `\`, control chars, and `/login` redirect loops.
- **Session restoration:** `AuthProvider` calls `GET /api/auth/session` once on mount and restores `status` and `expiresAt`.
- **Authenticated `/login` redirect:** `LoginForm` redirects already-authenticated users to the validated `?next=` path or `/`. Wrapped in `<Suspense>` inside `web/src/app/login/page.tsx` for clean static prerendering.
- **Session expiry (`401`):** Any `401` from `/api/backend/health` or `/api/backend/schema` invokes `markUnauthenticated()`, clearing UI data and redirecting cleanly to `/login?next=...`.
- **Logout & limitation:** Sign out buttons in Header, Sidebar, and MobileNav call `POST /api/auth/logout`, close the mobile drawer (on mobile), clear client auth state, and redirect to `/login`. **Preserved stateless cookie limitation:** logout clears the browser cookie only; a previously copied cookie remains valid until its `exp` (8h max) unless `QUERYMATE_SESSION_SECRET` (and `_PREVIOUS`) are rotated.

---

## 3. Health & Schema Integration

### Backend Connectivity (`/`, Header)
Uses real `GET /api/backend/health` responses only (zero fabricated metrics):
- **Backend `200`, DB `ok`, AI ready:** `Connected` (`Online (<database>)`, model name).
- **Backend `200`, DB `ok`, AI incomplete:** `AI incomplete`.
- **Backend `503` valid `HealthAPIResponse`, DB `unavailable`:** **`Database unavailable`** (`Backend API: Reachable`).
- **Backend unreachable / network error:** `Backend unavailable`.
- **Timeout (`504` / client timeout):** `Connection timed out`.
- **Malformed / unexpected response:** `Status unavailable`.
- **Session expired (`401`):** Clears state and redirects to `/login`.
- Displays last checked timestamp, manual `Refresh Status` button, and safe `Reference ID` (`requestId`).

### Database Schema (`/schema`, `/tables`)
Uses real `GET /api/backend/schema` responses via `SchemaExplorer`:
- Optional `schema_name` filter (`Apply Filter`) and `Refresh Schema` (`?refresh=true`).
- Displays real `database_name`, `schema_name`, `dialect`, `table_count`, `relationships`, expandable table accordions (columns, data types, nullability, PK/UQ badges, foreign keys), and `introspected_at`.
- Handles loading, empty (`table_count === 0`), error (with `Reference ID` and `Retry`), and `401` expiry states without fabricating data.

### Touch Targets & Stage 2 Preservation
- Preserved Stage 2 dark-first tokens, sidebar collapse/tooltips, mobile drawer, and light/dark theme toggle.
- Mobile interactive controls upgraded to minimum `44px` touch targets (`h-11 w-11` / `min-h-11`).
- Honest account slot shows `Demo Session` + session expiry time (no invented personal identity).

---

## 4. Files Created & Modified

### Created
- `docs/M14_STAGE3_STAGE3_AUDIT.md`
- `docs/M14_STAGE3_STAGE3_FRONTEND_INTEGRATION.md`
- `web/src/lib/backend/types.ts`
- `web/src/lib/backend/browser-client.ts`
- `web/src/lib/auth/redirects.ts`
- `web/src/components/backend/backend-health-provider.tsx`
- `web/src/components/backend/backend-status-card.tsx`
- `web/src/components/backend/schema-explorer.tsx`
- `web/tests/backend-integration.test.tsx`

### Modified
- `web/src/lib/backend/contracts.ts` (re-export types from `./types`)
- `web/src/components/auth/auth-provider.tsx` (`markUnauthenticated()`)
- `web/src/components/auth/login-form.tsx` (safe `?next=`, redirect when auth, `<Suspense>` compatible, `44px` controls)
- `web/src/components/auth/auth-status-control.tsx` (`44px` mobile target, `replace("/login")`)
- `web/src/app/login/page.tsx` (`<Suspense>`)
- `web/src/components/layout/{app-shell,header,sidebar,mobile-nav}.tsx` (AuthGate, hide nav unauth, live health badge, session account slot + logout, drawer close on logout, `44px` mobile targets)
- `web/src/components/dashboard/welcome-section.tsx` (`Authenticated Workspace` badge)
- `web/src/app/page.tsx` (`BackendStatusCard`)
- `web/src/app/schema/page.tsx`, `web/src/app/tables/page.tsx` (`SchemaExplorer`)
- `web/src/app/settings/page.tsx` (honest session & backend status)
- `web/tests/{auth-ui,dashboard,layout-and-theme}.test.tsx`

---

## 5. Verification Results (`2026-12-30`)

| Check | Status | Result |
| :--- | :--- | :--- |
| `npm test` (`web/`) | **PASS** | `8` files, **`36/36` passed** (`9.38s`, exit `0`) |
| `npm run lint` (`web/`) | **PASS** | Exit `0` (zero errors/warnings) |
| `npx tsc --noEmit` (`web/`) | **PASS** | Exit `0` |
| `npm run build` (`web/`) | **PASS** | Next.js `16.5.3` Turbopack (`11` static routes + `6` dynamic `ƒ` routes), exit `0` |
| Secret & import-isolation scan | **PASS** | `17` static files scanned (`0` secret hits); `0` client imports of `server-only` backend modules |
| Python regression (`pip check`, `compileall`, `pytest -q`) | **PASS** | `pip check` clean, `compileall` exit `0`, **`553 passed, 23 warnings in 44.54s`** |
| Live headless Chrome E2E (`next start :3108` + `uvicorn :8012` + local PG 17, ephemeral secrets) | **PASS** | Unauth `/schema` → `/login?next=%2Fschema`; login → `/schema` (`customers`, `order_items`, `orders`, `products`, `querymate_db`, `6` relationships); expand table; authenticated `/login` → `/` (`Connected`, `Online (querymate_db)`, `gemini-3.5-flash-lite`); reload persists session; mobile drawer Sign out closes drawer & redirects to `/login`; all `5` viewports (`360/390/768/1024/1440px`) `overflow: false`; `secretLeakInDom: false`; `consoleErrors: []`; `exceptions: []`; `failedRequests: []` |
| Live Gemini NL query execution | **UNVERIFIED** | Out of scope for Stage 3.3 (no query execution UI; deferred to Stage 3.4/4) |
| Live Vercel HTTPS deployment | **UNVERIFIED** | Deferred to M15 |

*(Visual inspection note: screenshots of `/login`, `/schema`, `/` desktop, and `/` `360px` mobile were inspected directly. The script's string assertion looked for `'Online (postgres)'` while local `.env` connects to `querymate_db`, so visually confirmed `'Online (querymate_db)'` and `'Connected'` loaded cleanly both before and after reload.)*

---

## 6. Known Limitations

- Natural-language query execution UI is intentionally not implemented yet (`/query` remains a preview).
- Stateless cookie logout cannot revoke copied tokens before expiry without rotating signing secrets.
- `layout-and-theme.test.tsx` logs a benign jsdom `Not implemented: navigation to another Document` stderr notice when clicking a link without mocking `next/link`.
- Live Render/Vercel end-to-end verification and physical mobile device touch testing remain pending M15.
