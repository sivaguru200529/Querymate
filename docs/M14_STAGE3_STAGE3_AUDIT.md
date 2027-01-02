# QueryMate — M14 Stage 3.3 Pre-Implementation Audit

**Date:** `2026-12-30`  
**Branch:** `feat/m14-nextjs-frontend`  
**Status:** `COMPLETED` *(all planned Stage 3.3 items implemented and verified on `2026-12-30`; see [M14_STAGE3_STAGE3_FRONTEND_INTEGRATION.md](M14_STAGE3_STAGE3_FRONTEND_INTEGRATION.md))*

---

## 1. Existing Components & API Contracts Inspected

### Authentication (Stage 3.1)
- `web/src/components/auth/auth-provider.tsx` — Context holding `status` (`"loading" | "authenticated" | "unauthenticated"`), `expiresAt`, `refreshSession()`, `markAuthenticated()`, `signOut()`. Runs `GET /api/auth/session` once on mount.
- `web/src/components/auth/login-form.tsx` — Passcode input, Show/Hide toggle, loading & error states, calls `submitPasscodeLogin()`, pushes `/`.
- `web/src/components/auth/auth-status-control.tsx` — Compact `Sign in` link / `Signed in` badge + `Sign out` button.
- `web/src/lib/auth/client.ts` — Calls `/api/auth/session` (`GET`), `/api/auth/login` (`POST` + CSRF header), `/api/auth/logout` (`POST` + CSRF header).
- Auth routes: `POST /api/auth/login`, `GET /api/auth/session`, `POST /api/auth/logout` (`runtime = "nodejs"`, `force-dynamic`, `no-store`, HMAC-SHA256 stateless cookie with 8h TTL).

### Backend BFF (Stage 3.2)
- `GET /api/backend/health` → `{ success: true, data: SanitizedHealthData }` (`200`) or `{ success: false, error: { code: "DATABASE_UNAVAILABLE", ... }, data: SanitizedHealthData }` (`503`, backend reachable!) or `503 BACKEND_UNAVAILABLE` / `504 UPSTREAM_TIMEOUT` / `502 INVALID_UPSTREAM_RESPONSE` / `401 UNAUTHORIZED`.
- `GET /api/backend/schema` → optional `?schema_name` (`1..128`) and `?refresh=true|false`; returns `{ success: true, data: SchemaResponseDTO }` (`200`) or sanitized `ErrorResponse` (`400`/`401`/`422`/`429`/`502`/`503`/`504`).
- `POST /api/backend/query` → unchanged; **not wired in Stage 3.3** (UI remains Stage 2 preview).

### Layout & Pages (Stage 2)
- `web/src/app/layout.tsx` wraps `<ThemeProvider><AuthProvider><AppShell>`.
- Protected routes: `/`, `/query`, `/history`, `/saved`, `/schema`, `/tables`, `/settings`.
- Public route: `/login`.
- `web/src/components/layout/{app-shell,sidebar,mobile-nav,header}.tsx` preserve Stage 2 dark-first design tokens and responsive drawer.

---

## 2. Gaps & Missing Functionality Identified

1. **`contracts.ts` is `server-only`:** Shared DTO types must be extracted into browser-safe `web/src/lib/backend/types.ts` (re-exported by `contracts.ts`) so client components never import a `server-only` module.
2. **No protected route gating:** `AppShell` currently renders protected nav and content even when `status === "loading"` or `"unauthenticated"`.
3. **No open-redirect-safe `?next=` handling** or authenticated `/login` → `/` redirect.
4. **No `markUnauthenticated()`** helper on `AuthProvider` for `401` session-expiry handling from BFF calls.
5. **No typed browser BFF client** (`web/src/lib/backend/browser-client.ts`) handling `400/401/403/404/413/422/429/502/503/504`, `Retry-After`, `X-Request-ID`, timeouts, and `503` health payloads preserving `data`.
6. **Dashboard (`/`) & Header** still display static `"Backend Not Connected"` rather than real `/api/backend/health` state.
7. **`/schema` and `/tables`** still show static placeholders instead of real `GET /api/backend/schema` metadata (`schema_name` filter, `refresh=true`, loading/empty/error/retry).
8. **Touch targets:** Several header/mobile icon buttons are `h-9 w-9` (`36px`) or `h-10 w-10` (`40px`); upgrade interactive mobile controls to `min-h-11 min-w-11` (`44px`).
9. **Logout in Sidebar & MobileNav:** Add accessible logout button in authenticated account slot and ensure mobile drawer closes on both navigation and logout.
10. **Settings page** should reflect real session status (no secrets) while keeping theme switcher intact.

---

## 3. Files Planned for Creation / Modification

### New Files
- `web/src/lib/backend/types.ts` (shared browser-safe DTO types)
- `web/src/lib/backend/browser-client.ts` (typed same-origin BFF client for `health` & `schema`)
- `web/src/lib/auth/redirects.ts` (strict open-redirect-safe `getSafeRedirectPath()`)
- `web/src/components/backend/backend-health-provider.tsx` (single shared health fetch on auth)
- `web/src/components/backend/backend-status-card.tsx` (Dashboard live health card)
- `web/src/components/backend/schema-explorer.tsx` (real `/api/backend/schema` explorer for `/schema` & `/tables`)
- `web/tests/backend-integration.test.tsx` (health, schema, error handling, retry, 401 expiry tests)

### Modified Files
- `web/src/lib/backend/contracts.ts` (re-export types from `./types`)
- `web/src/components/auth/auth-provider.tsx` (add `markUnauthenticated()`)
- `web/src/components/auth/login-form.tsx` (safe `?next=` redirect, redirect away when already authenticated, remove unauthenticated Overview escape link)
- `web/src/components/auth/auth-status-control.tsx` (`44px` mobile touch target, clean sign-out)
- `web/src/app/login/page.tsx` (`<Suspense>` wrapper for `useSearchParams()`)
- `web/src/components/layout/{app-shell,header,sidebar,mobile-nav}.tsx` (AuthGate loading/redirect, hide nav when unauth, real health badge, authenticated account slot + logout, close drawer on logout, `44px` touch targets)
- `web/src/app/page.tsx` (add `BackendStatusCard`, preserve Stage 2 layout & preview)
- `web/src/app/schema/page.tsx` & `web/src/app/tables/page.tsx` (wire `SchemaExplorer`)
- `web/src/app/settings/page.tsx` (show honest session status alongside theme switcher)
- `web/src/app/query/page.tsx` (unchanged preview — zero query execution UI)
- `web/tests/{auth-ui,layout-and-theme,dashboard}.test.tsx` (updated/expanded assertions)

---

## 4. Test & Verification Plan

- Vitest: auth restoration (auth/unauth), login success/failure, logout, expired session (`401`), protected redirect, `/login` redirect when authenticated, open-redirect rejection, no flash while loading, all 6 health states + retry, schema loading/success/empty/filter/refresh/error/retry/`401`/no fake data, mobile drawer close on nav + logout, theme preservation.
- Full validation: `npm test`, `npm run lint`, `npx tsc --noEmit`, `npm run build`, `pip check`, `python -m compileall backend`, `pytest -q` (`553` baseline).
- Secret scan of `web/.next/static` + client import isolation scan (`0` hits).
- Live headless Chrome CDP verification across `360px`, `390px`, `768px`, `1024px`, `1440px` against local FastAPI + Next.js + local PG 17 (ephemeral in-memory secrets, zero Gemini charges).
