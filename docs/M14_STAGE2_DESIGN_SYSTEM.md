# QueryMate — M14 Stage 2 Design System & Main Dashboard Shell

**Milestone:** M14 — Next.js Frontend Development (`Stage 2: Design System & Main Dashboard Shell`)  
**Branch:** `feat/m14-nextjs-frontend` (uncommitted, unpushed)  
**Date:** `2026-12-30`  
**Overall M14 Status:** `IN PROGRESS` (Stage 2 implemented; Stages 3–8 deferred)

---

## 1. Design Philosophy

Stage 2 replaces the minimal Stage 1 placeholder shell with a completely new, dark-first AI developer workspace inspired by Linear, Vercel, and Supabase. It deliberately does **not** reproduce the preserved Streamlit UI (`frontend/`), displays **zero fake metrics, schemas, tables, histories, or user identities**, and makes **zero backend API calls**.

Core principles:
- Layered charcoal surfaces with subtle single-pixel borders and restrained violet accents.
- High-contrast typography using deterministic system sans/mono stacks (no build-time font fetches).
- Honest empty/preview states clearly labeling features pending Stages 3–5.
- Zero additional npm dependencies beyond Stage 1 (`web/package.json` unchanged).

---

## 2. Color System & Design Tokens (`web/src/app/globals.css`)

Defined via CSS custom properties and mapped into Tailwind CSS v4 `@theme inline`.

| Token | Dark (Default) | Light | Purpose |
| :--- | :--- | :--- | :--- |
| `--qm-background` | `#09090B` | `#FAFAFA` | Main viewport canvas |
| `--qm-sidebar` | `#101014` | `#F4F4F6` | Left navigation rail & mobile drawer |
| `--qm-surface` | `#15151B` | `#FFFFFF` | Cards and primary panels |
| `--qm-elevated` | `#1B1B23` | `#F4F4F5` | Inputs, secondary buttons, active nav, tooltips |
| `--qm-surface-muted` | `#1F1F29` | `#EDEDF0` | Hover states and disabled surfaces |
| `--qm-border` / `--qm-border-strong` | `#27272F` / `#363642` | `#E4E4E7` / `#D4D4D8` | Structural dividers and focus-adjacent borders |
| `--qm-foreground` | `#F4F4F5` | `#09090B` | Primary text |
| `--qm-secondary` | `#A1A1AA` | `#52525B` | Body & supporting copy |
| `--qm-muted` | `#8B8B96` | `#71717A` | Subtle captions & inactive icons (WCAG AA `5.9:1` dark, `4.63:1` light) |
| `--qm-accent` / `--qm-accent-solid` | `#8B5CF6` / `#7C3AED` | `#7C3AED` / `#6D28D9` | Brand highlight and WCAG-friendly primary button fill |
| `--qm-success` | `#22C55E` | `#15803D` | Success status |
| `--qm-warning` | `#F59E0B` | `#B45309` | Preview / pending notices |
| `--qm-error` | `#EF4444` | `#DC2626` | Error states |

Additional tokens cover radii (`--qm-radius-sm..xl`), shadows (`--qm-shadow-sm`, `--qm-shadow-md`, `--qm-shadow-glow`), transitions (`--qm-ease`, `150ms`/`220ms`), custom thin scrollbars, and `prefers-reduced-motion` compliance.

---

## 3. Typography

- **Sans:** `ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif`
- **Mono:** `ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, "Liberation Mono", "Courier New", monospace` (step numerals and future SQL output)
- Hierarchy: `h1` (`text-2xl sm:text-4xl font-semibold tracking-tight`), section `h2` (`text-lg font-semibold`), card titles (`text-sm sm:text-base font-semibold`), body (`text-sm leading-relaxed`), micro labels (`text-[11px]` uppercase tracking-wider).

---

## 4. Component Inventory

### UI Primitives (`web/src/components/ui/`)
- `Button` (`primary`, `secondary`, `outline`, `ghost`, `danger`; `sm`/`md`/`lg`; `isLoading` + `aria-busy`)
- `Input` & `Textarea` (elevated surface, subtle border, `hasError` / `aria-invalid`)
- `Card` family (`elevated`, `interactive` hover border/surface transition)
- `Badge` (`neutral`, `accent`, `success`, `warning`, `error`)
- `Avatar` (generic icon or initials; no invented personal identity)
- `Separator` (semantic `role="separator"`, horizontal/vertical)
- `IconButton` (enforces required `aria-label`)
- `Tooltip` (dependency-free hover + `focus-within` tooltip for collapsed sidebar)
- `Spinner` (`role="status"`, `aria-live="polite"`, `sr-only` label)

### Layout Shell (`web/src/components/layout/`)
- `ThemeProvider` / `useTheme()` (`useSyncExternalStore` + `localStorage` key `querymate-theme` + `storage` cross-tab sync)
- `Sidebar` (desktop `hidden lg:flex`, `w-64` ↔ `w-[68px]` collapsible & persisted via `querymate-sidebar-collapsed`, tooltips when collapsed, active left violet bar + `aria-current="page"`)
- `MobileNav` (`lg:hidden` slide-over drawer, `role="dialog"`, `aria-modal="true"`, Escape to close, close on link click, auto-focus on close button, body scroll lock)
- `Header` (sticky `h-14`, mobile menu trigger, breadcrumb derived from route, honest `Backend Not Connected` badge, theme toggle, guest avatar)
- `AppShell` (skip link to `#main-content`, `overflow-x-hidden`, `min-w-0` main column, minimal footer)

### Dashboard & Shared Pages (`web/src/components/dashboard/`)
- `WelcomeSection`: branding, welcome message, primary `Open Query Workspace` CTA (`/query`), secondary `Database Schema` link (`/schema`), honest preview badge
- `FeatureCard`: 4 capability cards (Natural Language to SQL, PostgreSQL Support, Query Explanation, Query Safety)
- `GettingStarted`: 3 numbered onboarding steps clearly tagged `Stage 3` / `Stage 5` / `Stage 4`
- `WorkspacePreview`: disabled natural-language textarea, placeholder example question, disabled `Generate SQL` button, `PostgreSQL` badge, informational notice
- `PlaceholderPage`: honest empty-state template for future routes
- `ThemeSettingsCard`: working Dark/Light preference switcher on `/settings`

---

## 5. Navigation Architecture (`web/src/lib/navigation.ts`)

| Group | Item | Route | Status |
| :--- | :--- | :--- | :--- |
| **WORKSPACE** | Overview | `/` | Active UI shell |
| **WORKSPACE** | Query Workspace | `/query` | Preview only (`Stage 4`) |
| **WORKSPACE** | Query History | `/history` | Placeholder (`Stage 5` session-only) |
| **WORKSPACE** | Saved Queries | `/saved` | Placeholder (future enhancement) |
| **DATA** | Database Schema | `/schema` | Placeholder (`Stage 5`) |
| **DATA** | Tables | `/tables` | Placeholder (`Stage 5`) |
| **ACCOUNT** | Settings | `/settings` | Local theme switcher; backend not connected |

---

## 6. Responsive & Theme Behavior

- **Breakpoints (CSS / Tailwind classes verified statically):**
  - `<1024px` (`360px`, `390px`, `768px`): desktop sidebar hidden, hamburger menu visible (`h-10 w-10` touch target), slide-over drawer (`max-w-[85vw]`), single/two-column fluid grids, full-width mobile `Generate SQL` button, `overflow-x-hidden` on root shell and `html/body`.
  - `>=1024px` (`1024px`, `1440px`): persistent collapsible left rail (`w-64` / `w-[68px]`), 2–4 column capability grid (`xl:grid-cols-4`), 3-column onboarding grid (`md:grid-cols-3`).
- **Theme:** Default is `dark` (`data-theme="dark"` on `<html>`). A tiny static inline script (`THEME_INIT_SCRIPT` in `web/src/lib/theme.ts`) reads `localStorage.getItem("querymate-theme")` before first paint to prevent theme flash; React state stays synchronized via `useSyncExternalStore` without `setState` inside `useEffect`.

---

## 7. Accessibility Considerations

- Semantic landmarks (`<aside>`, `<nav>`, `<header>`, `<main id="main-content">`, `<footer>`).
- Skip-to-content link visible on keyboard focus.
- `:focus-visible` violet outline globally across interactive controls.
- `aria-current="page"` on active links, `aria-expanded` on sidebar toggle, `aria-pressed` on Settings theme buttons, `aria-modal="true"` + Escape handling + focus placement on mobile drawer.
- `prefers-reduced-motion` media query disables transitions/animations.
- Accessible `IconButton` requires explicit `aria-label`.

---

## 8. Verification Performed (`2026-12-30`)

| Check | Status | Evidence |
| :--- | :--- | :--- |
| `npm run lint` (`web/`) | **PASS** | Exit `0` (zero errors/warnings) |
| `npm run typecheck` (`web/`) | **PASS** | `next typegen && tsc --noEmit`, exit `0` |
| `npm run test` (`web/`) | **PASS** | `3` files, **`10` tests passed** (`7.38s`, exit `0`) — UI primitives, `env.server.ts`, sidebar nav/active/collapse/tooltips, mobile drawer button/Escape/nav-click, theme toggle & persistence, skip link, dashboard & placeholder routes |
| `npm run build` (`web/`) | **PASS** | Next.js `16.5.3` Turbopack, `2.3s` compile, `4.0s` TS, **`10/10` static pages prerendered** (`/`, `/_not-found`, `/history`, `/icon.svg`, `/query`, `/saved`, `/schema`, `/settings`, `/tables`), exit `0` |
| Route HTTP smoke test (`next start -H 127.0.0.1 -p 3102`) | **PASS** | All `7` routes returned HTTP `200` with `data-theme` and `QueryMate` present; process terminated cleanly |
| Client bundle secret scan (`web/.next/static`) | **PASS** | `14` files scanned, `0` hits for env vars, `NEXT_PUBLIC_`, `ServerEnvError`, API keys, DB URIs, Render URL, or Supabase refs |
| Python regression (`pip check`, `compileall`, `pytest -q`) | **PASS** | `pip check` clean, `compileall` exit `0`, **`553 passed, 23 warnings in 52.40s`** |
| `backend/`, `frontend/`, `database/`, `.github/`, `MILESTONE_TRACKER.md` | **PASS** | Zero modifications |
| Live headless Chrome CDP browser verification | **PASS** | All `5` viewports (`360/390/768/1024/1440px`), all `7` routes, sidebar collapse/expand, mobile drawer, theme toggle + reload persistence, keyboard focus, contrast, **`0` console errors / exceptions / failed requests** (see Section 8b) |

### 8b. Live Browser Verification Results (Headless Chrome CDP, `2026-12-30`)

Executed against `next start -H 127.0.0.1 -p 3105` using installed Google Chrome (`--headless=new`) via Chrome DevTools Protocol (`websockets`, zero extra dependencies). Screenshots were visually inspected across all viewports and states.

#### Per-Viewport Matrix

| Viewport | Status | `scrollWidth` / `clientWidth` | Horizontal Overflow | Header Overlaps | Clipped Elements | Sidebar Visible (`width`) | Menu Button (`size`) |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **`360px`** (`360×844`) | **PASS** | `360 / 360` | `false` | `0` | `0` | `false` (`0px`) | `true` (`40×40`) |
| **`390px`** (`390×844`) | **PASS** | `390 / 390` | `false` | `0` | `0` | `false` (`0px`) | `true` (`40×40`) |
| **`768px`** (`768×1024`) | **PASS** | `768 / 768` | `false` | `0` | `0` | `false` (`0px`) | `true` (`40×40`) |
| **`1024px`** (`1024×900`) | **PASS** | `1016 / 1016` | `false` | `0` | `0` | `true` (`256px`) | `false` |
| **`1440px`** (`1440×900`) | **PASS** | `1432 / 1432` | `false` | `0` | `0` | `true` (`256px`) | `false` |

#### Functional, Contrast & Console Checks

- **Sidebar collapse / expand (`1440px`):** **PASS** — `256px` → `68px` (`aria-expanded="false"`, `localStorage["querymate-sidebar-collapsed"]="true"`, `9` tooltips present) → `256px`.
- **Mobile drawer (`360×844`):** **PASS** — dialog opens with focus on `Close navigation menu`, `drawerOverflow=false`, Escape closes cleanly, clicking `/schema` navigates to `/schema` and auto-closes drawer.
- **All 7 routes & active highlighting:** **PASS** — `/`, `/query`, `/history`, `/saved`, `/schema`, `/tables`, `/settings` all match `pathname`, `h1`, `aria-current="page"`, and `overflow=false`.
- **Query workspace preview (`/query`):** **PASS** — textarea disabled with example placeholder; `Generate SQL` button disabled.
- **Theme switch & persistence:** **PASS** — default `dark`; Settings Light button switches `data-theme="light"` and saves `localStorage["querymate-theme"]="light"`; persists across full `Page.reload`; Header toggle switches back to `dark`.
- **Keyboard navigation:** **PASS** — Tab 1 focuses `Skip to main content` (`outline: solid`); Tab 2 focuses workspace home link (`outline: solid`).
- **Computed WCAG AA contrast ratios:** **PASS**
  - Dark: `h1` `16.54:1`, body `7.09:1`, muted footer `5.9:1` *(after polish from `#71717A` `4.12:1` → `#8B8B96`)*, primary CTA `5.7:1`, active nav `15.56:1`.
  - Light: `h1` `19.9:1`, body `7.73:1`, muted footer `4.63:1`, primary CTA `7.1:1`, active nav `18.1:1`.
- **Browser console / runtime / network:** **PASS** — `consoleErrors: []`, `exceptions: []`, `failedRequests: []` *(added `web/src/app/icon.svg` to eliminate the initial `/favicon.ico` `404`).*

---

## 9. Known Limitations & Deferred Features

- **Physical device touch testing:** Headless Chrome emulation verified all 5 viewports and interactive flows; testing on physical iOS/Android hardware can optionally be done prior to public release.
- **Benign jsdom stderr notice:** Clicking `<a href="/tables">` in `layout-and-theme.test.tsx` logs `Not implemented: navigation to another Document` in jsdom without failing assertions.
- **No backend or BFF integration yet:** Deferred to Stages 3–5 (BFF Route Handlers, demo passcode gate, Render health/schema/query endpoints, SQL viewer, masked results table, CSV export, AI explanations, and client-side session history).
- **Stage 2 polish additions:** `web/src/app/icon.svg` (favicon) and dark-theme `--qm-muted` `#8B8B96` contrast tweak (`web/src/app/globals.css`).
