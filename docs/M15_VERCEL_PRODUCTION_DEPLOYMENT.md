# QueryMate — M15: Vercel Production Deployment Report

**Date:** `2027-01-02`  
**Milestone:** M15 — Vercel Production Deployment  
**Branch / Commit:** `main` / `50e2a17` (`50e2a17e4f43b3f30d802d605b5bbd73b8ef5f65`)  
**Status:** **COMPLETED**

> **Attribution Note:** Build logs, HTTPS/security-gate probes, live JS bundle scanning, unauthenticated headless Chrome verification, Render backend health checks, and Vercel runtime-error checks were observed directly. The seven authenticated production smoke tests were executed and confirmed by the project owner (so `QUERYMATE_DEMO_PASSCODE` was never shared or exposed). Zero credentials, tokens, or secret values appear in this document.

---

## 1. Deployment Architecture

```text
Browser (HTTPS)
   │  relative same-origin /api/auth/* & /api/backend/*
   ▼
Vercel Production — Next.js 16.5.3 App Router BFF (web/, iad1, Fluid Compute)
   │  server-side HTTPS + Authorization: Bearer API_ACCESS_TOKEN
   ▼
Render FastAPI Backend (https://querymate-ta1h.onrender.com)
   │  SQLAlchemy 2.x + Psycopg 3 (TLS, Session Pooler)
   ▼
Supabase PostgreSQL 17 (read-only querymate_app + isolated querymate_meta metadata)
```

Because every browser call stays same-origin through Vercel's Node.js Route Handlers, zero backend secrets reach client bundles and no Render CORS widening was required.

---

## 2. Vercel Project Configuration

| Setting | Value |
| :--- | :--- |
| Team | `Sivaguru` (`sivaguru2`, Hobby plan) |
| Project | `querymate` (`prj_O8Ph5drKYdRWOnkqygCc3Z9V1MnU`) |
| GitHub Repository | `sivaguru200529/Querymate` (auto-deploy on push) |
| Production Branch | `main` |
| Root Directory | `web` |
| Framework Preset | `Next.js` (`16.5.3`, Turbopack) |
| Node.js Version | `22.x` *(pinned from default `26.x` to match `>=22.13.0`)* |
| Install Command | `npm ci` (`455` packages, `0` vulnerabilities) |
| Build Command | `npm run build` |
| Output Directory | Default (`.next`) |
| Fluid Compute | Enabled (`300s` default timeout, region `iad1`) |
| Deployment Protection | `ssoProtection: all_except_custom_domains` *(production alias publicly reachable; preview URLs protected)* |

---

## 3. Environment Variables Configured (Names Only)

All variables are **server-only** (zero `NEXT_PUBLIC_*` prefixes; zero values recorded):

| Variable Name | Type | Target Environments |
| :--- | :--- | :--- |
| `QUERYMATE_API_BASE_URL` | `plain` (Config) | `production`, `preview` |
| `API_ACCESS_TOKEN` | `sensitive` (Secret) | `production`, `preview`, `development` |
| `QUERYMATE_DEMO_PASSCODE` | `sensitive` (Secret) | `production` |
| `QUERYMATE_SESSION_SECRET` | `sensitive` (Secret) | `production` |

---

## 4. Production Deployment Details

| Field | Value |
| :--- | :--- |
| Production URL | `https://querymate-silk.vercel.app` |
| Aliases | `querymate-sivaguru2.vercel.app`, `querymate-git-main-sivaguru2.vercel.app` |
| Deployment ID | `dpl_4fd2Ki9TXKySDj3cvPETMv4NH3SK` (`querymate-lpz9ugi2b-sivaguru2.vercel.app`) |
| Deployed Commit | `50e2a17e4f43b3f30d802d605b5bbd73b8ef5f65` (`main`) |
| Build Status | `READY` (`30.6s`, `11` static pages + `10` dynamic `ƒ` Route Handlers, `aliasError: null`) |
| Runtime Error Scan | `No runtime errors found` (`get_runtime_errors`, `1h` window, rechecked at closure) |
| Render Backend | `https://querymate-ta1h.onrender.com` — `/health/live` `200` (`0.40s`), `/health` `200` (`4.60s`, `postgres`, `gemini-3.5-flash-lite`, `api_key_configured: true`) |

---

## 5. Build, Security & Unauthenticated Live Checks (Directly Observed)

| Check | Result | Status |
| :--- | :--- | :---: |
| Vercel build (`npm ci` + `next build`) | `0` vulnerabilities, compiled in `4.4s`, TypeScript in `5.5s`, `11/11` static pages + `10` dynamic routes | **PASS** |
| HTTPS route probes (`/`, `/login`, `/query`, `/history`, `/saved`, `/schema`, `/tables`, `/settings`, `/icon.svg`) | All HTTP `200` over HTTPS | **PASS** |
| Security headers | `Strict-Transport-Security: max-age=63072000; includeSubDomains; preload`, `X-Content-Type-Options: nosniff`, `Cache-Control: no-store, no-cache, must-revalidate, private` | **PASS** |
| `GET /api/auth/session` (unauth) | HTTP `200` `{"authenticated":false}` | **PASS** |
| `GET /api/backend/{health,history,saved-queries}` (unauth) | HTTP `401` (`UNAUTHORIZED`) | **PASS** |
| `POST /api/auth/login` (missing CSRF/Origin) | HTTP `403` (`FORBIDDEN`) | **PASS** |
| Live JS bundle scan (`10` chunks) | `LIVE_BUNDLE_SECRET_HITS=0` | **PASS** |
| Headless Chrome (`1440px` & `360px` mobile) | `/query` → `/login?next=%2Fquery`, login UI rendered, `mobile_360_overflow: false`, `console_errors: []`, `exceptions: []` | **PASS** |
| Render unauthenticated API gate | `GET /api/v1/schema` → `401`, `GET /api/v1/query-history` → `401` | **PASS** |

---

## 6. Authenticated Production Smoke Tests (Owner-Confirmed)

All **7** authenticated end-to-end production smoke tests passed on `https://querymate-silk.vercel.app`:

| # | Smoke Test | Status |
| :-: | :--- | :---: |
| 1 | Sign in via `/login` and confirm `Connected` status (`Vercel BFF → Render → Supabase PostgreSQL`) | **PASS** |
| 2 | Database schema introspection (`/schema`) | **PASS** |
| 3 | Natural-language SQL generation & SQLGlot validation (`/query`) | **PASS** |
| 4 | PII masking (`[REDACTED]`) & AI result explanation | **PASS** |
| 5 | SQL copy functionality | **PASS** |
| 6 | Query History list & detail view (`/history`) | **PASS** |
| 7 | Saved Queries workflow (`/saved`) | **PASS** |

---

## 7. Issues Identified & Resolved

1. **GitHub App repository scope:** Vercel's GitHub App (`sivaguru200529`, restricted access) initially did not include `sivaguru200529/Querymate`. Resolved after the owner granted repository access in GitHub App settings.
2. **Environment variable name mismatch caught pre-deploy:** `filter_project_envs` revealed `QUERYMATE_DEMO_CODE` instead of `QUERYMATE_DEMO_PASSCODE` (required by `web/src/lib/env.server.ts`). Renamed to `QUERYMATE_DEMO_PASSCODE` before triggering deployment, preventing a `503` login outage.
3. **Node.js runtime alignment:** Pinned Vercel project `nodeVersion` from default `26.x` to `22.x` to match `web/package.json` (`>=22.13.0`) and local verified Node `22.17.0`.

---

## 8. Benign Warnings & Upcoming Scope (M16–M17)

- **Benign build warnings:** Vercel `engines >=22.13.0` auto-upgrade advisory, npm `cache-dir` warning, and `eslint@9.39.5` deprecation notice (non-blocking).
- **M16 — Cloud Integration & Security (Upcoming):** Distributed/shared rate limiting for multi-instance serverless login throttling, comprehensive cross-stack security/regression checks, and optional custom domain hardening.
- **M17 — Documentation (Upcoming):** Final cloud documentation, demo guide, and release polish.
- **Application code modified in M15:** None (deployment configuration and documentation only).
