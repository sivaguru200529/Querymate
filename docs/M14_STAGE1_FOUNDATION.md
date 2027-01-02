# QueryMate — M14 Stage 1 Foundation Report

**Milestone:** M14 — Next.js Frontend Development (`Stage 1: Next.js Project Foundation`)  
**Branch:** `feat/m14-nextjs-frontend` (branched from `main` at `be437427de12f2657408fb1497bc279189bf04e0`, uncommitted / unpushed)  
**Date:** `2026-12-30`  
**Overall M14 Status:** `IN PROGRESS` (Stage 1 complete; Stages 2–8 not started)

---

## 1. Stage 1 Objectives

Establish a clean, secure, TypeScript-strict Next.js App Router foundation under `web/` without altering the existing FastAPI backend (`backend/`), PostgreSQL schema (`database/`), or Streamlit frontend (`frontend/`).

Out of scope for Stage 1 (deferred to Stages 2–8): BFF Route Handlers, demo passcode authentication flow, Render/Supabase integration, SQL generation, query execution, schema exploration, AI result explanations, query history, GitHub Actions frontend CI (Stage 7), and Vercel deployment (M15).

---

## 2. Technology Choices & Verified Versions

Local toolchain: **Node.js `v22.17.0`**, **npm `10.9.2`**.

All package versions were checked against `peerDependencies` and `engines` prior to installation and locked in `web/package-lock.json` (`450` packages added, `0` vulnerabilities reported by `npm audit`).

### Runtime Dependencies

| Package | Version | Purpose |
| :--- | :--- | :--- |
| `next` | `16.5.3` | App Router framework (Turbopack, React 19 compatible) |
| `react` / `react-dom` | `19.3.1` | UI runtime |
| `lucide-react` | `1.97.0` | Accessible SVG icons |
| `clsx` | `2.1.1` | Conditional class helper |
| `tailwind-merge` | `3.7.3` | Conflict-safe Tailwind class merging |
| `server-only` | `0.0.1` | Compile-time guard blocking server modules from client bundles |

### Development Dependencies

| Package | Version | Purpose |
| :--- | :--- | :--- |
| `typescript` | `5.9.3` | Strict type checking (pinned `<6.1.0` for `eslint-config-next` peer compatibility; latest `7.1.2` excluded) |
| `tailwindcss` / `@tailwindcss/postcss` | `4.3.5` | CSS-first styling and design tokens |
| `eslint` | `9.39.5` | Linting (kept on v9 for plugin compatibility; see Known Limitations) |
| `eslint-config-next` | `16.5.3` | Next.js core-web-vitals + TypeScript flat ESLint config |
| `@types/node` | `22.20.8` | Node 22 type definitions |
| `@types/react` / `@types/react-dom` | `19.3.4` / `19.3.0` | React 19 type definitions |
| `vitest` / `vite` | `5.1.2` / `8.4.6` | Test runner |
| `@vitejs/plugin-react` | `6.4.0` | JSX transform for Vitest |
| `@testing-library/react` / `@testing-library/dom` | `16.3.3` / `10.4.2` | Component testing |
| `@testing-library/jest-dom` | `8.0.0` | DOM assertions (`vitest >=5 <6`) |
| `jsdom` | `29.1.1` | DOM environment compatible with Node `22.17.0` (`jsdom@31` requires `>=22.22.2`) |

---

## 3. Directory Structure

```text
web/
├── .env.example                    # Placeholder-only server env template
├── package.json
├── package-lock.json
├── next.config.ts                  # reactStrictMode: true, poweredByHeader: false
├── tsconfig.json                   # strict: true, noUncheckedIndexedAccess: true
├── eslint.config.mjs               # Flat config (core-web-vitals + typescript)
├── postcss.config.mjs              # @tailwindcss/postcss
├── vitest.config.ts                # jsdom + @/* alias + tests/setup.ts
├── src/
│   ├── app/
│   │   ├── globals.css             # Light/dark CSS design tokens & base styles
│   │   ├── layout.tsx              # Root HTML shell & metadata
│   │   └── page.tsx                # Stage 1 placeholder homepage (no live queries)
│   ├── components/
│   │   ├── layout/
│   │   │   └── app-shell.tsx       # Responsive header, main container, footer
│   │   └── ui/
│   │       ├── badge.tsx
│   │       ├── button.tsx
│   │       ├── card.tsx
│   │       ├── index.ts
│   │       ├── input.tsx
│   │       ├── spinner.tsx
│   │       └── textarea.tsx
│   └── lib/
│       ├── env.server.ts           # server-only lazy env validator (zero secret echoes)
│       └── utils.ts                # cn() class-merging helper
└── tests/
    ├── setup.ts
    └── smoke.test.tsx              # 4 offline Vitest smoke tests
```

---

## 4. Local Setup Instructions

```powershell
cd web
npm install
Copy-Item .env.example .env.local   # Optional in Stage 1; populate in Stage 3
npm run dev
```

Open `http://127.0.0.1:3000` (default Next.js dev server port).

---

## 5. Environment Variables (Server-Only)

Defined in `web/.env.example` and validated lazily by `web/src/lib/env.server.ts` (guarded with `import "server-only"`):

| Variable | Required at Runtime | Validation & Purpose |
| :--- | :--- | :--- |
| `QUERYMATE_API_BASE_URL` | Yes (Stage 3+) | Valid `http://` or `https://` origin only; no credentials, path, query, or fragment |
| `API_ACCESS_TOKEN` | Optional (required for Render) | Printable ASCII, no whitespace, min `16` chars (matches backend `Settings`) |
| `QUERYMATE_DEMO_PASSCODE` | Optional (required before public deploy) | Printable ASCII, min `8` chars; server-side demo access gate |

Zero `NEXT_PUBLIC_*` variables are defined or read. `env.server.ts` never logs or includes secret values in thrown `ServerEnvError` messages, and `getSafeServerEnvSummary()` returns booleans only.

Root `.gitignore` was extended with: `web/node_modules/`, `web/.next/`, `web/out/`, `web/*.tsbuildinfo`, `web/.env.local`, `web/.env.*.local`, and `web/coverage/`, while keeping `web/.env.example` trackable (`!.env.example`).

---

## 6. Available npm Commands

Run inside `web/`:

- `npm run dev` — Start Next.js development server
- `npm run build` — Production build (`next build`)
- `npm run start` — Serve production build (`next start`)
- `npm run lint` — ESLint flat-config check (`eslint .`)
- `npm run typecheck` — Generate Next.js route types and run `tsc --noEmit`
- `npm run test` — Run Vitest offline suite (`vitest run`)

---

## 7. Verification Results (`2026-12-30`)

| Check | Status | Result |
| :--- | :--- | :--- |
| `npm install` (`web/`) | **PASS** | `450` packages added, `0` vulnerabilities |
| `npm run lint` | **PASS** | Exit `0` (zero errors/warnings) |
| `npm run typecheck` | **PASS** | `next typegen && tsc --noEmit` exit `0` (`strict: true`, `noUncheckedIndexedAccess: true`) |
| `npm run test` | **PASS** | `1` file, `4` tests passed (`7.27s`, exit `0`; see Known Limitations for sandbox note) |
| `npm run build` | **PASS** | Next.js `16.5.3` Turbopack, compiled `5.0s`, TS `7.7s`, static prerender `/` & `/_not-found` (`481ms`), exit `0` |
| Production server smoke test (`next start -H 127.0.0.1 -p 3101`) | **PASS** | HTTP `200`, contains `QueryMate`, `Natural Language to SQL for PostgreSQL`, and `Stage 1`; port `3101` cleared |
| Client bundle secret scan (`web/.next/static`) | **PASS** | `11` files scanned, `0` hits for env names, `NEXT_PUBLIC_`, `ServerEnvError`, API keys, DB URIs, or cloud hosts |
| `.gitignore` verification | **PASS** | `web/.env.example` trackable; `.env.local`, `.env.*.local`, `node_modules`, `.next`, `out`, `*.tsbuildinfo` ignored |
| `backend/`, `frontend/`, `database/`, `.github/` untouched | **PASS** | `git diff` empty across all four directories |
| Python regression (`pip check`, `compileall`, `pytest -q`) | **PASS** | `pip check` clean, `compileall` exit `0`, **`553 passed, 23 warnings in 62.01s`** (pre-existing benign `temperature` warnings) |
| Visual browser check at `360px` / dark mode | **UNVERIFIED** | Responsive CSS safeguards (`overflow-x: hidden`, `min-w-0`, responsive grids) implemented; live headless browser verification deferred to Stage 2/6 |

---

## 8. Known Limitations

1. **ESLint v9 deprecation notice:** `npm install` logged a deprecation warning for `eslint@9.39.5`; pinned to v9 for compatibility with `eslint-config-next@16.5.3` transitive plugins (`eslint-plugin-react@7.37.0`, `eslint-plugin-import@2.32.0`). Revisit when Next.js/plugins formally adopt ESLint 10.
2. **Next.js workspace warning:** `next build` noted it ignored an unrelated `package-lock.json` in the user home directory outside the Git repository. Harmless; `turbopack.root` is intentionally left unset for clean Vercel `Root Directory = web` builds.
3. **System fonts:** `globals.css` uses modern system sans/monospace stacks instead of `next/font/google` so production builds remain deterministic and work offline without fetching external font assets.
4. **Windows sandbox Vitest note:** Running Vitest inside the restricted Windows sandbox produced an `EPERM` when resolving parent `package.json` outside the workspace even though all 4 tests passed; running outside the sandbox exited `0` cleanly.
5. **No functional backend integration yet:** Homepage controls are intentionally disabled preview primitives pending Stages 2–5.

---

## 9. Stage 1 Acceptance Status

Stage 1 foundation criteria are met (with real browser viewport/dark-mode visual inspection explicitly noted as `UNVERIFIED` until Stage 2/6). **M14 remains `IN PROGRESS`**; `docs/MILESTONE_TRACKER.md` has not been updated yet pending Stage 1 approval.
