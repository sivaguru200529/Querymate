# QueryMate — M11–M17 Cloud Deployment Plan

> **Scope:** Planning document only. Do not begin M12–M17 until explicitly approved. Every milestone ends with an explicit approval gate.

---

## Legend: Requirements vs. Recommendations vs. Assumptions

- **[Confirmed]** Verified from existing repo code, database, or user instructions.
- **[Recommended]** Engineering best practice proposed for this architecture (requires user approval before implementation).
- **[Assumption]** Platform/account detail to be verified before executing the milestone.

---

## M11 — Repository Audit and Cloud Deployment Design *(Completed)*

- **Objective:** Read-only audit of repository, backend, API contract, Streamlit UI, local PostgreSQL 17 metadata, deployment configs, security posture, and test suite; produce cloud architecture and M12–M17 plan.
- **Prerequisites:** M10 release pushed and CI passed (`efbf11b86b4bf5520b32c50769b72133fdfd9bab`).
- **Deliverables:**
  - `docs/M11_REPOSITORY_AUDIT.md`
  - `docs/API_CONTRACT.md`
  - `docs/CLOUD_ARCHITECTURE.md`
  - `docs/CLOUD_DEPLOYMENT_PLAN.md`
  - Final audit report delivered in chat.
- **Approval Gate:** User reviews and approves M11 documents, confirms Option 1 (direct CORS) vs. Option 2 (Next.js BFF proxy), and decides whether to add auth/rate limiting before public exposure.

---

## M12 — Supabase Database Migration

- **Objective:** Provision Supabase PostgreSQL, safely migrate the 4 tables and seed data from local PostgreSQL 17 (`querymate_db`), configure least-privilege `querymate_app`, harden Supabase Data API/RLS, and verify parity without modifying local data.
- **Prerequisites:**
  - M11 approved.
  - User creates Supabase project manually (free tier or Pro) and supplies region/connection details privately (never commit credentials).
  - **[Assumption]** Local PostgreSQL 17 (`pg_dump` / `psql`) is accessible from the migration workstation.
- **Detailed Tasks:**
  1. Take a non-destructive backup of local `querymate_db` (`pg_dump --format=custom` or `--schema-only`/`--data-only`, stored outside Git repo, e.g., in an ignored backup directory) using `postgres` admin role (NOT `querymate_app`, which lacks sequence read privilege).
  2. Inspect Supabase PostgreSQL major version, extensions, and default roles.
  3. **Migration strategy selection:**
     - *Primary [Recommended]:* Run `database/init.sql` (idempotent, clean ownership) OR `pg_restore --no-owner --no-privileges --clean=false` (if migrating any future non-seed local data) against Supabase via **Direct Connection** (if IPv6 available) or **Session Pooler (`:5432`)** with `sslmode=require`.
     - Note: With only 4 tables / 146 total rows (`8382 kB`), `database/init.sql` reproduces exact schema, constraints, indexes, identities, and seed rows cleanly while preserving a local `pg_dump` archive as backup.
  4. Verify identity sequences (`setval` if data-only restore used; verify nextval would succeed without collision).
  5. Create least-privilege `querymate_app` role (`LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION`), grant `CONNECT`, `USAGE` on `public`, `SELECT` on all 4 tables, and `ALTER DEFAULT PRIVILEGES` for `SELECT` only (no `INSERT`/`UPDATE`/`DELETE`/`CREATE`).
  6. **Supabase security hardening [Confirmed critical]:** Disable Supabase **Data API** (PostgREST) if unused, AND/OR enable RLS on all 4 `public` tables with zero policies for `anon`/`authenticated` and revoke default grants from `anon`/`authenticated`. Verify `querymate_app` can still `SELECT` cleanly (if RLS is enabled, add explicit `SELECT` policy for `querymate_app`!).
  7. Test Supavisor Session Pooler (`:5432`) connectivity with `psycopg 3` + `sslmode=require` (check exact `<role>.<project-ref>` username convention and CA cert handling).
  8. Run parity check (row counts: `customers=22`, `products=16`, `orders=36`, `order_items=72`, PK/FK/UNIQUE/CHECK constraints, indexes, analytical revenue query excluding `cancelled`, `querymate_app` write rejection `25006`/`42501`).
  9. Run existing read-only integration checks against a test env override (never point destructive tests at Supabase!).
- **Expected Files Created/Modified:**
  - *Optional:* `docs/SUPABASE_MIGRATION_REPORT.md` or migration SQL script (`database/supabase_roles.sql` — placeholders only, zero passwords).
  - No changes to existing `database/init.sql` or backend code expected unless pooler/SSL requires minor tweak.
- **Dependencies:** User-created Supabase project & credentials.
- **Potential Risks:**
  - IPv6-only Direct Connection failing on IPv4-only Windows network → mitigate via Session Pooler (`:5432`).
  - Transaction Pooler (`:6543`) breaking `stream_results=True` / prepared statements → strictly use Session Pooler (`:5432`).
  - Custom role auth format on Supavisor → verify `<role>.<project-ref>` in Supabase docs/test.
  - RLS accidentally blocking `querymate_app` → verify with live `SELECT` + `SchemaIntrospector` after RLS changes.
  - `public` tables accidentally exposed via Supabase `anon` key → disable Data API + revoke grants + enable RLS.
  - PostgreSQL version difference (local `17.12` vs. Supabase provisioned version) → verify `pg_dump`/`pg_restore` flags and `ROUND(numeric, 2)` / `TIMESTAMPTZ` compatibility.
- **Testing Strategy:** Live read-only SQL checks comparing counts, constraints, indexes, `SchemaIntrospector` output, `SET TRANSACTION READ ONLY`, `statement_timeout`, and denied `INSERT`/`UPDATE`/`DELETE`.
- **Acceptance Criteria:** Exact 4-table/146-row parity; `querymate_app` read-only verified; TLS verified; Data API/RLS hardened; local DB untouched; zero secrets committed.
- **Deliverables:** Backup confirmation (outside Git), role hardening SQL (no secrets), Supabase parity verification report.
- **Approval Gate:** User confirms Supabase DB parity and approves proceeding to M13.

---

## M13 — FastAPI Backend Deployment on Render

- **Objective:** Deploy the existing FastAPI backend (`backend.main:app`) to Render connected to Supabase PostgreSQL (Session Pooler `:5432`) and Google Gemini API.
- **Prerequisites:** M12 completed; Render account connected to `sivaguru200529/Querymate`; Gemini API key ready.
- **Detailed Tasks:**
  1. **[Recommended]** Create lean `requirements-backend.txt` (exact pinned subset matching `requirements.txt` without `streamlit`, `pandas`, `pyarrow`, `altair`, `numpy`, `pillow`, `pydeck`, `watchdog`, `pytest`) while preserving `requirements.txt`.
  2. **[Recommended]** Update `Dockerfile.backend` `CMD` to respect `${PORT:-8000}` and optionally use `requirements-backend.txt` (if deploying via Docker); otherwise configure Render native Python 3.13 service (`python -m uvicorn backend.main:app --host 0.0.0.0 --port $PORT`).
  3. **[Recommended]** Generalize local-dev message in `backend/database.py` line 101 (`"local postgresql-x64-17 service"` → cloud-neutral wording) and update affected unit test expectation if any.
  4. **[Optional — requires decision]** Add lightweight API access guard / demo token or rate limiting if deploying publicly without Next.js BFF protection; if added, also update CORS `allow_headers` for `Authorization`.
  5. Configure Render environment variables (Section 4 of `CLOUD_ARCHITECTURE.md`): `DATABASE_URL` (Session Pooler + `sslmode=require`), `GOOGLE_API_KEY`, `GEMINI_MODEL`, reduced `DB_POOL_SIZE=2`–`3`, `DB_MAX_OVERFLOW=2`, `DB_CONNECT_TIMEOUT=10`, `QUERY_MAX_CONCURRENCY=2`–`4`, `API_CORS_ORIGINS` (placeholder/exact Vercel origin once M15 deploys).
  6. Set Render Health Check Path to `/health/live`.
  7. Verify deployed `/health/live`, `/health` (confirm `status="ok"`, `database.status="ok"`, redacted LLM summary), `/api/v1/schema` (4 tables), and controlled `POST /api/v1/query` test (one benign analytical query + one unsafe SQL rejection test).
  8. Inspect Render logs for secret leaks, startup warnings, and memory usage under 512 MB.
  9. Re-run offline CI suite (`425` unit) after any code edits.
- **Expected Files Created/Modified:** `requirements-backend.txt` (new); optionally `Dockerfile.backend`, `render.yaml` (Blueprint, no secrets), `backend/database.py`, `backend/main.py`/`backend/config.py` (only if auth/rate limiting approved), matching unit tests.
- **Dependencies:** M12 Supabase URL; user-created Render service and env vars.
- **Potential Risks:** 512 MB OOM if installing full `requirements.txt`; cold-start timeout on first request; wrong pooler port (`6543`); missing `API_CORS_ORIGINS` later; accidental billable Gemini spam if unauthenticated.
- **Testing Strategy:** Local unit tests + `pip check` + live Render HTTP smoke checks (`/health/live`, `/health`, `/api/v1/schema`, controlled `POST /api/v1/query`, PII masking check, `422` unsafe query check).
- **Acceptance Criteria:** Render service live over HTTPS; `/health` returns `200 ok`; `/api/v1/schema` returns 4 tables; PII masked; zero secrets in logs or repo; memory stable under 512 MB.
- **Deliverables:** Lean backend manifest, Render configuration doc (no secrets), live endpoint verification report.
- **Approval Gate:** User verifies Render backend URL and approves starting M14.

---

## M14 — Next.js Frontend Development (`web/`)

- **Objective:** Build the modern Next.js + React + TypeScript + Tailwind CSS frontend inside `web/` consuming the existing FastAPI API contract (`docs/API_CONTRACT.md`), with full feature parity to the preserved Streamlit UI (`frontend/`).
- **Prerequisites:** M11 approved (incl. Option 1 vs Option 2 integration decision); Node.js LTS installed locally.
- **Detailed Tasks:**
  1. Scaffold `web/` (Next.js App Router, TypeScript strict mode, Tailwind CSS, ESLint).
  2. Define TypeScript DTO types matching all 26 OpenAPI schemas in `docs/API_CONTRACT.md` (especially positional `rows: unknown[][]`, string `Decimal` precision, `ErrorAPIResponse`, `HealthAPIResponse`, `SchemaAPIResponse`).
  3. Implement typed API client (and Next.js Route Handler BFF proxy under `web/app/api/*` if Option 2 approved), with explicit `X-Request-ID`, zero auto-retries on `POST /api/v1/query`, and cold-start-tolerant timeouts/UX.
  4. Build modular UI reproducing all Streamlit features:
     - Header with Backend/DB/AI readiness badges + Refresh Status (handles Render cold-start state clearly).
     - Schema explorer sidebar (optional schema name input, Refresh Schema, expandable tables/columns/PK/UQ/FK, relationships).
     - Recent Queries history in `localStorage`/React state (metadata only — never rows or secrets; click reloads input without executing).
     - Query workspace (example prompt chips, validated textarea `3..2000` chars, collapsed Advanced Options for `business_context`, `max_rows`, `timeout_ms`, `include_explanation`, `force_schema_refresh`, `additional_masked_columns`, double-submit guard).
     - Validated SQL panel (syntax display, read-only/schema badges, assumptions, warnings; never renders rejected SQL).
     - Results panel (metrics, truncation banner, PII masking notice, duplicate-column-safe scrollable table preserving `Decimal` strings, formula-injection-safe UTF-8 CSV download over masked rows).
     - Explanation panel (`explained`, `empty_result`, `skipped`, `unavailable` states) + conversational notices (`ambiguous`, `unsupported`, `insufficient_schema`) + sanitized error banner with `Validation details` accordion and reference ID.
  5. Mirror client-side input validators (`3..2000` chars, control chars, `max_rows 1..1000`, `timeout_ms 100..30000`, `<=50` masked columns).
  6. Write automated unit/component tests (e.g., Vitest + Testing Library) for DTO validation, duplicate-column disambiguation, formula-safe CSV export, PII-safe rendering, error mapping, and state preservation (mocked API — zero live Gemini calls).
  7. Verify `npm run lint`, `npm run typecheck`, `npm test`, and `npm run build` pass locally.
  8. Preserve `frontend/` (Streamlit) completely untouched.
- **Expected Files Created/Modified:** New `web/` directory; optionally extend `.github/workflows/ci.yml` with a `web-checks` job (Node lint/typecheck/test/build).
- **Dependencies:** Confirmed `API_CONTRACT.md` and Option 1 vs Option 2 decision.
- **Potential Risks:** Float coercion of `Decimal` strings; duplicate column keys collapsing in React table; CSV formula injection regression; `NEXT_PUBLIC_*` accidental secret exposure; overwriting prior successful results on follow-up error.
- **Testing Strategy:** Unit/component tests with mocked fetch + local integration against FastAPI (`127.0.0.1:8000` with local PG / mocked Gemini).
- **Acceptance Criteria:** Complete feature parity with Streamlit; zero `DATABASE_URL`/`GOOGLE_API_KEY` references in `web/`; build/lint/typecheck/tests pass; responsive UI verified on desktop/mobile viewports.
- **Deliverables:** Working `web/` app, frontend test suite, optional updated CI workflow.
- **Approval Gate:** User reviews `web/` locally and approves proceeding to M15.

---

## M15 — Vercel Deployment and Integration

- **Objective:** Deploy `web/` to Vercel, wire it to the Render FastAPI backend over HTTPS, configure exact CORS (if Option 1) or server-side proxy env var (if Option 2), and verify live end-to-end cloud communication.
- **Prerequisites:** M13 Render backend live; M14 `web/` verified and merged/pushed.
- **Detailed Tasks:**
  1. Connect GitHub repository in Vercel with **Root Directory = `web`** and Next.js preset.
  2. Configure Vercel environment variables (`QUERYMATE_BACKEND_URL` server-side for Option 2, or `NEXT_PUBLIC_API_BASE_URL` for Option 1 — zero DB/Gemini secrets!).
  3. Update Render `API_CORS_ORIGINS` (Option 1 only) to exact Vercel production URL (`["https://<project>.vercel.app"]`) and redeploy Render if changed.
  4. Configure appropriate `maxDuration` on Next.js API Route Handlers (Option 2) to cover Render cold starts + query timeout (`90s`–`120s`).
  5. Test live browser flows on Vercel URL: cold-start health check, schema browse & refresh, example prompt query, PII masking (`email`/`phone`), CSV export, `ambiguous`/`unsupported` handling, and error banner reference ID.
  6. Confirm zero browser console errors, zero leaked backend secrets in built JS bundle, and strict HTTPS.
- **Expected Files Created/Modified:** Minimal `web/vercel.json` or `next.config.*` tweaks only if needed.
- **Dependencies:** User-created Vercel project, Render backend URL.
- **Potential Risks:** Vercel preview URLs blocked by strict CORS (solved by Option 2 BFF); Render cold start causing initial browser timeout; forgotten redeploy after env var update.
- **Testing Strategy:** Live browser checks + network/bundle secret inspection + header/CORS verification (`OPTIONS` preflight if Option 1).
- **Acceptance Criteria:** Vercel production URL live over HTTPS; communicates cleanly with Render + Supabase + Gemini; zero secrets in JS bundle or network responses; cold-start UX works cleanly.
- **Deliverables:** Live Vercel deployment URL, integration verification checklist, screenshots/evidence.
- **Approval Gate:** User verifies live deployed app and approves proceeding to M16.

---

## M16 — Cloud Integration, Security and Regression Testing

- **Objective:** Validate full cloud security posture, end-to-end workflows, regression against the existing M10 pytest suite, performance/cold-start resilience, and CI green status across both Python and Next.js.
- **Prerequisites:** M15 deployed and integrated.
- **Detailed Tasks:**
  1. Re-run complete local M10 regression suite (`506` pytest tests, `pip check`, `compileall`, frontend isolation) — ensure zero regressions in `backend/` and preserved Streamlit `frontend/`.
  2. Run `web/` lint, typecheck, unit tests, and production build checks.
  3. Run cloud security verification checklist (against deployed Vercel + Render + Supabase):
     - Confirm `querymate_app` cannot write/drop on Supabase.
     - Confirm Supabase Data API is disabled / RLS blocks `anon`/`authenticated`.
     - Confirm SQL injection / multi-statement / `SELECT INTO` / `pg_sleep` / `pg_catalog` prompts return `422 SQL_VALIDATION_FAILED` with zero raw SQL echoed.
     - Confirm `email` / `phone` masked as `[REDACTED]` in API JSON, UI table, CSV download, and Gemini explanations.
     - Confirm invalid/missing secrets, `X-Request-ID`, CORS rejection of unauthorized origins, and no secrets in Vercel JS bundle or Render logs.
     - Verify auth/rate limiting behavior (if implemented) or confirm documented demo-only restrictions.
  4. Verify GitHub Actions CI passes on `main` for both Python offline suite and `web/` checks.
  5. Test negative/failure paths: Render cold start, query timeout handling, invalid input (`<3` chars, `>2000` chars), DB pool saturation (`429`).
- **Expected Files Created/Modified:** Test files/reports as needed (`docs/M16_CLOUD_QA_REPORT.md`). Never point destructive tests at Supabase production data.
- **Dependencies:** M12–M15 live.
- **Potential Risks:** Unexpected Supabase latency/cold-start timeouts; Gemini quota exhaustion during testing (keep live Gemini calls minimal and targeted); accidental mutation tests hitting Supabase.
- **Testing Strategy:** Automated offline tests (CI + local) + minimal controlled live smoke/security probes.
- **Acceptance Criteria:** All automated CI checks green; M10 506-test suite intact; zero CRITICAL/HIGH unmitigated public-exposure issues (or explicitly restricted demo mode documented and approved).
- **Deliverables:** `docs/M16_CLOUD_QA_REPORT.md`, security verification log, green CI run URL.
- **Approval Gate:** User signs off on QA & security results and approves M17 closure.

---

## M17 — Documentation and Release Readiness

- **Objective:** Finalize repository documentation, architecture diagrams, runbooks, demo guide, milestone tracker, and tagged release for QueryMate Cloud (M11–M17).
- **Prerequisites:** M16 signed off.
- **Detailed Tasks:**
  1. Update `README.md` with live architecture overview (Next.js/Vercel + FastAPI/Render + Supabase + Streamlit reference), local + cloud quickstart links, and accurate security/limitations.
  2. Update `docs/DEPLOYMENT.md` with Vercel + Render + Supabase operational runbook (cold-start behavior, Supabase 7-day pause recovery, secret rotation, backup/restore, rollback).
  3. Update `docs/MILESTONE_TRACKER.md` recording M11–M17 results, exact test counts, and CI links.
  4. Run final secret scan, broken-link check, `git diff --check`, and optional `LICENSE` addition (if approved).
  5. Prepare portfolio demo script and release tag (only after user approval).
- **Expected Files Created/Modified:** `README.md`, `docs/DEPLOYMENT.md`, `docs/MILESTONE_TRACKER.md`, optional `LICENSE`.
- **Dependencies:** M16 approved.
- **Potential Risks:** Documentation drifting from live env var names or URLs; accidental inclusion of real URLs/secrets in screenshots or examples.
- **Testing Strategy:** Link validation, doc-to-code env var audit, secret scan, CI green on release commit.
- **Acceptance Criteria:** All docs accurate and consistent; zero secrets; working demo live; CI green; milestones M1–M17 accurately tracked.
- **Deliverables:** Updated documentation, final release report, live portfolio demo checklist.
- **Approval Gate:** Final user approval to commit/tag/publish release.
