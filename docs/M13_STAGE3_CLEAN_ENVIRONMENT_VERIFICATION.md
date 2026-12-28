# QueryMate — M13 Stage 3 Clean Environment & Render Startup Verification

**Date:** 2026-12-28
**Milestone:** M13 (Render FastAPI Deployment Preparation) — Stage 3
**Scope:** Verification only (no Render service creation, no deployment, no database changes, no Git commit/push)
**Verdict:** **GO** (initial Stage 3 run reported `CONDITIONAL GO` due to two reverted Stage 2 files on disk; corrective work restored the missing fixes, re-verified clean-env startup/security checks, and confirmed `525 passed, 0 failed` with zero new warnings)

---

## 1. Environment and Python Version

- **Repository branch:** `main` (base `HEAD`: `26178c63f86083d4ab8100dca23a53c3a5397eb5`)
- **Pinned runtime (`.python-version`):** `3.13.5`
- **Base Python used for clean venv:** `3.13.5` (`MSC v.1943 64 bit (AMD64)`, separate from the project `venv/`)
- **Clean virtual environment:** Temporary isolated directory outside the repository (`<temp-scratch>/qm_m13_s3_venv`), initialized with `pip==25.1.1` only
- **`.env`-free staging directory:** Temporary directory outside the repository (`<temp-scratch>/qm_m13_s3_app`) containing only `backend/`, `.python-version`, and `requirements-backend.txt` (verified `ENV_FILE.exists() == False`; no `.env`, `.env.supabase`, `.env.supabase.app`, `frontend/`, `tests/`, or `venv/` copied)
- **Local OS note:** Verification ran on Windows 11; Linux container/Render wheel resolution and POSIX `SIGTERM` signal behavior remain for Stage 6 deployment verification.

---

## 2. Clean Installation Result

- **Command:** `<clean-venv>/Scripts/python.exe -m pip install -r <staging-dir>/requirements-backend.txt`
- **Outcome:** **PASSED** (exit code `0`, duration `1m30s`, installed cleanly from wheel cache/PyPI without modifying `requirements.txt` or the existing project `venv/`).
- **Exact installed package parity (excluding `pip`):**
  - `requirements-backend.txt` entries: `55`
  - Installed non-`pip` packages in clean venv: `55`
  - Missing packages: `[]`
  - Extra packages: `[]`
- **`pip check` (clean venv):** `No broken requirements found.` (exit code `0`).

---

## 3. Dependency Verification

- **`requirements.txt` preserved unchanged:** `git diff -- requirements.txt` returned empty (`86` packages).
- **Subset parity against project `venv/`:** `0` version mismatches between `requirements-backend.txt` (`55` packages) and installed dev venv packages.
- **Direct third-party imports in `backend/**/*.py` (`11` top-level imports):** All resolve inside `requirements-backend.txt`:
  - `fastapi`, `google` (`google-auth`, `google-genai`), `httpx`, `httpx2`, `langchain_core`, `langchain_google_genai`, `pydantic`, `pydantic_settings`, `sqlalchemy`, `sqlglot`, `starlette`
  - Runtime/CLI/driver packages loaded dynamically (`uvicorn`, `psycopg`, `psycopg-binary`, `python-dotenv`) are also present and verified.
- **Dependency-graph root analysis (`8` root packages, `0` orphans):**
  - `fastapi`, `langchain-google-genai`, `psycopg`, `psycopg-binary`, `pydantic-settings`, `sqlalchemy`, `sqlglot`, `uvicorn`
  - Every remaining package in the 55-package file is a non-optional direct or transitive runtime dependency of those 8 roots. No unnecessary or orphaned packages were identified.
- **Excluded packages confirmed absent in clean venv (`ModuleNotFoundError`):**
  - `streamlit`, `pandas`, `pyarrow`, `numpy`, `pytest`, `langgraph`, `colorama` (`31` total packages excluded vs `requirements.txt`).
- **Portability scan of `backend/**/*.py`:** `0` hits for `localhost`, `127.0.0.1`, `C:\`, `os.environ`, `os.getenv`, or `print(`.
- **No dependency versions were modified.**
- **Note for Linux/Render:** `psycopg-binary==3.3.10` avoids requiring `libpq-dev`/C toolchain builds on Render, and `colorama` exclusion did not affect `uvicorn` startup. `tzdata==2026.6` is harmless on Linux and supports minimal containers lacking system zoneinfo data.

---

## 4. Import and Startup Test Results

### 4.1 Import Smoke Test (Clean Venv, No `.env`)

- **Explicit runtime imports (`18/18` passed):** `fastapi`, `uvicorn`, `starlette`, `pydantic`, `pydantic_settings`, `dotenv`, `sqlalchemy`, `psycopg`, `psycopg_binary`, `sqlglot`, `google.genai`, `langchain_core`, `langchain_google_genai`, `httpx`, `httpx2`, `anyio`, `cryptography`, `yaml`.
- **All `backend/` package modules (`28/28` passed):** Every module discovered by `pkgutil.walk_packages(backend.__path__, prefix="backend.")` imported cleanly with no `.env` file present.
- **Application object (`backend.main:app`):** Loaded as `QueryMate API 0.1.0`.
  - `app.routes` contains 4 direct `Route` objects (`/openapi.json`, `/docs`, `/docs/oauth2-redirect`, `/redoc`) and 3 `_IncludedRouter` objects (FastAPI `0.168.1` router representation).
  - `app.openapi()["paths"]` resolves all 4 expected endpoints: `['/api/v1/query', '/api/v1/schema', '/health', '/health/live']`.
- **SQL & Dialect offline checks:**
  - `sqlglot.parse_one("SELECT 1 AS ok", read="postgres")` rendered `SELECT 1 AS ok`.
  - SQLAlchemy `create_engine("postgresql+psycopg://...", pool_pre_ping=True)` loaded the `postgresql` / `psycopg` dialect without opening a network connection.

### 4.2 Render Startup Command Validation

Validated using the exact Render startup command shape in the `.env`-free staging directory with minimal OS environment variables, an ephemeral `PORT`, and strictly non-secret synthetic credentials:

```text
python -m uvicorn backend.main:app --host 0.0.0.0 --port $PORT
```

| Mode | Port | Result | Shutdown |
|---|---:|---|---|
| **Mode A** — Default/opt-in (`API_ACCESS_TOKEN` unset, rate limiting off, `API_CORS_ORIGINS` as JSON array) | `58922` (initial: `56204`) | **PASSED** (`live=200`, `health=503`, `schema=503`, `OPTIONS=200`, oversized `POST=413`, `openapi.json=200`) | Cleanly stopped via `terminate()` (Windows hard-stop exit `1`, `4` stderr lines, `0` secrets leaked) |
| **Mode B** — Production-like demo config (synthetic `API_ACCESS_TOKEN`, `API_RATE_LIMIT_ENABLED=true`, `API_CORS_ORIGINS` as CSV, `API_TRUST_PROXY_HEADERS=false`) | `62979` (initial: `56217`) | **PASSED** (`live=200`, `health=503`, `openapi.json=200`, `OPTIONS=200`, oversized `POST=413`, missing token `401`, wrong token `401`, 3rd attempt with valid token `429`) | Cleanly stopped via `terminate()` (Windows hard-stop exit `1`, `4` stderr lines, `0` tracebacks, `0` secrets leaked) |
| **Graceful Shutdown Check** — `CTRL_BREAK_EVENT` in new process group | `56232` | **PASSED** (`live=200`) | Uvicorn logged `Shutting down` → `Waiting for application shutdown.` → `Application shutdown complete.` → `Finished server process [18732]` (Windows signal exit code `3`) |

All responses and captured `stdout`/`stderr` outputs were asserted free of synthetic database passwords, connection URIs, placeholder API keys, and access tokens.

---

## 5. Health Endpoint Results

- **`GET /health/live`:**
  - Returns HTTP `200` with `{"status": "ok"}` and `X-Request-ID`.
  - In-process monkeypatch test forbade both `backend.database.get_engine` and `GeminiService.__init__`: neither was called during `/health/live`.
  - Accessible both with and without `API_ACCESS_TOKEN` configured.
- **`GET /health`:**
  - Accessible without `API_ACCESS_TOKEN` (returned HTTP `503` instead of `401` in Mode B).
  - With an unreachable synthetic DB endpoint (`127.0.0.1:1`), returned a safe redacted `503` response containing `X-Request-ID` and zero leaked credentials/URIs.

---

## 6. Security Configuration Test Results

All checks executed in the clean venv using non-secret synthetic values (no `.env` file present):

| Control | Test Case | Result |
|---|---|---|
| CORS JSON parsing | `API_CORS_ORIGINS='["https://demo.vercel.app/","https://alt.vercel.app"]'` | **PASSED** — normalized & deduplicated; allowed origin echoed |
| CORS CSV parsing | `API_CORS_ORIGINS=" https://demo.vercel.app/ , https://alt.vercel.app , https://demo.vercel.app "` | **PASSED** — normalized & deduplicated; disallowed origin omitted ACAO header |
| CORS rejection | `*`, `["https://ok.vercel.app", "*"]`, `https://ok.vercel.app, *`, `ftp://bad.example.com`, `["unterminated` | **PASSED** — all `5` rejected with `ValidationError` |
| Opt-in access gate | `API_ACCESS_TOKEN` unset or whitespace | **PASSED** — disabled (`GET /api/v1/schema` returned `503`, not `401`) |
| Token validation | Short token & whitespace token | **PASSED** — rejected with `SecurityConfigError` without echoing token |
| Access gate enforcement | Protected `/api/v1/*` with `API_ACCESS_TOKEN` set | **PASSED** — missing/wrong token returned `401 UNAUTHORIZED` with `WWW-Authenticate: Bearer`, `X-Request-ID`, and CORS header; wrong token not echoed |
| Health & preflight exemptions | `/health/live`, `/health`, `/openapi.json`, `OPTIONS /api/v1/schema` (with `Authorization`) | **PASSED** — exempt from auth gate; `Authorization` permitted in preflight headers |
| Rate limiting (env-enabled) | `API_RATE_LIMIT_ENABLED=true`, query/schema/auth-failure limits = `2/min` | **PASSED** — auth failures throttled on 3rd attempt (even with valid token) with `429 RATE_LIMITED` + `Retry-After`; in-process mocked tests verified `200, 200, 429` for `/api/v1/schema` and `422, 422, 429` for `/api/v1/query` |
| Body-size enforcement | `API_MAX_REQUEST_BODY_BYTES=1024`, oversized `POST /api/v1/query` | **PASSED** — returned `413 PAYLOAD_TOO_LARGE` with `X-Request-ID` and CORS header |
| Proxy header trust | `API_TRUST_PROXY_HEADERS=false` | **PASSED** — kept disabled during tests and NOT enabled for any real deployment |

---

## 7. Regression Test Results & Corrective Work

### 7.1 Final Verification Results (After Corrective Work)

| Check | Command | Result |
|---|---|---|
| Targeted security unit suite | `.\venv\Scripts\python.exe -m pytest tests/test_api_security_unit.py -v` | **PASSED — `19 passed in 5.34s` (exit `0`)** |
| Full test suite (project venv, live local PG 17, mocked Gemini) | `.\venv\Scripts\python.exe -m pytest -q` | **PASSED — `525 passed, 23 warnings in 43.89s` (exit `0`)** |
| Clean venv re-verification (synced `backend/api/security.py`) | `<clean-venv>\Scripts\python.exe <scratch>/verify_m13_s3.py` | **PASSED — `ALL_M13_STAGE3_CLEAN_ENV_CHECKS=PASSED` (exit `0`)** |
| Clean venv `pip check` | `<clean-venv>\Scripts\python.exe -m pip check` | **PASSED** — `No broken requirements found.` (exit `0`) |
| Project venv `pip check` | `.\venv\Scripts\python.exe -m pip check` | **PASSED** — `No broken requirements found.` (exit `0`) |
| Bytecode compilation | `.\venv\Scripts\python.exe -m compileall -q backend frontend tests` | **PASSED** (exit `0`) |
| Git diff & whitespace | `git diff --check` | **PASSED** (exit `0`; Windows LF→CRLF notices only) |
| Frontend isolation | AST scan of `frontend/**/*.py` for `backend` / `backend.*` | **PASSED** (`FRONTEND_BACKEND_IMPORTS: []`) |
| Secret & local-path scan | Regex scan across Stage 1–3 non-test files | **PASSED** (`SECRET_AND_PATH_HITS: []`) |
| `.env*` ignore & tracking | `git check-ignore .env .env.supabase .env.supabase.app` & `git ls-files ".env*"` | **PASSED** — all 3 ignored; only `.env.example` tracked |

- **Warnings:** All `23` warnings are the pre-existing `langchain_google_genai` `UserWarning` that `gemini-3.5-flash-lite` ignores `temperature` in favor of fixed sampling defaults. Zero new warnings were introduced.

### 7.2 Initial Regression Finding & Revert Analysis

- **Initial Stage 3 run:** `524 passed, 1 failed, 23 warnings in 47.21s` — `tests/test_api_security_unit.py::TestRequestBodySizeLimitMiddleware::test_content_length_and_invalid_headers_and_pass_through` line `312` (`assert small.status_code == 422` received `503`).
- **Git tracking status:** Both `backend/api/security.py` and `tests/test_api_security_unit.py` are untracked (`git ls-files` and `git diff` return empty), so Git cannot diff their prior revisions.
- **Forensic timeline (local transcript + filesystem timestamps):**
  - `14:00:08` / `14:00:37`: `security.py` and `test_api_security_unit.py` created during Stage 2.
  - `14:01:54–14:01:57`: Agent applied 3 edits to each file (`_PROTECTED_PATH_PREFIXES`, repeated `X-Forwarded-For` handling, offline FastAPI dependency overrides).
  - `14:02:03`: Targeted (`task-1998`, passed `66/66`) and full (`task-1999`, passed `525/525` at `14:05:21`) suites launched.
  - `14:04:59` / `14:05:00`: Both files' `LastWriteTime` jumped 1 second apart to the exact pre-edit Stage 2 contents while `CreationTime` stayed unchanged. Zero agent tool calls touched either file between `14:01:57` and `14:05:21`.
- **Root cause determination:** An external write outside the agent session restored both untracked files to their pre-edit contents. Because OS-level editor/file-watcher actions are not recorded in the repository or transcript, the exact external actor (e.g., IDE undo/revert buffer, stale-tab save, or external file sync) cannot be definitively identified from local evidence alone.

### 7.3 Corrective Changes Applied (Authorized)

1. `backend/api/security.py`:
   - Renamed `_EXEMPT_PATH_PREFIXES` → `_PROTECTED_PATH_PREFIXES`.
   - Updated `_extract_client_key()` to collect all repeated `X-Forwarded-For` header values and return the rightmost non-empty entry (`xff_parts[-1][:128]`).
2. `tests/test_api_security_unit.py`:
   - Added offline `app.dependency_overrides` for the 5 `POST /api/v1/query` route dependencies in `test_content_length_and_invalid_headers_and_pass_through` so invalid small payloads reach FastAPI `422` validation without initializing PostgreSQL or Gemini.
   - Strengthened `test_endpoint_rate_limiting_and_auth_failure_throttling` to cover repeated `X-Forwarded-For` headers and trailing whitespace/empty entries.
3. Re-synced `backend/api/security.py` into the isolated `<temp-scratch>/qm_m13_s3_app` staging copy and re-ran `verify_m13_s3.py` so clean-environment verification reflects the exact final code on disk.

---

## 8. Files Changed

- **Created / updated in Stage 3 (including corrective work):**
  - `docs/M13_STAGE3_CLEAN_ENVIRONMENT_VERIFICATION.md` (this report)
  - `backend/api/security.py` (untracked Stage 2 file; missing fixes restored)
  - `tests/test_api_security_unit.py` (untracked Stage 2 file; offline overrides + repeated/trailing-empty `X-Forwarded-For` coverage restored)
- **Temporary files outside repository (not committed):**
  - `<temp-scratch>/qm_m13_s3_venv`
  - `<temp-scratch>/qm_m13_s3_app`
  - `<temp-scratch>/verify_m13_s3.py`
- **Other existing working tree files untouched in Stage 3:**
  - Modified (`5`): `.env.example`, `backend/config.py`, `backend/database.py`, `backend/main.py`, `backend/models/api.py`
  - Untracked (`3`): `.python-version`, `docs/M13_STAGE1_DEPLOYMENT_READINESS_AUDIT.md`, `requirements-backend.txt`
- **Unchanged / protected:** `requirements.txt`, `frontend/`, Dockerfiles, `compose.yaml`, `.github/workflows/ci.yml`, `.env`, `.env.supabase`, `.env.supabase.app`, existing `venv/`, local PostgreSQL, and Supabase.
- **Git actions:** Nothing staged, committed, or pushed.

---

## 9. Remaining Risks and Blockers

- **Resolved blocker:** ~~Restore reverted Stage 2 edits in `backend/api/security.py` and `tests/test_api_security_unit.py`~~ — **resolved and verified** (`525 passed, 0 failed`, clean-env harness `ALL_M13_STAGE3_CLEAN_ENV_CHECKS=PASSED`).

1. **Render `X-Forwarded-For` proxy verification required before enabling `API_TRUST_PROXY_HEADERS=true`:** On Render, verify the exact number of proxy hops and header format appended to `X-Forwarded-For` during post-deploy smoke testing (Stage 6/8) before trusting proxy headers for per-client rate limiting or auth-failure throttling.
2. **Editor buffer awareness:** Because the two untracked files were reverted externally once during Stage 2 verification, reload/close stale editor buffers for `backend/api/security.py` and `tests/test_api_security_unit.py` before committing.
3. **Process-local state:** `SlidingWindowRateLimiter` and `QueryExecutor`'s `BoundedSemaphore` are in-memory per process/instance. This fits a single Render instance; multi-instance scaling will require a shared gateway or Redis-backed limiter.
4. **Windows vs Linux runtime differences:** Clean install and `uvicorn` startup were tested on Windows 11. Linux manylinux wheel resolution (for `psycopg-binary`, `cryptography`, `pydantic-core`, `zstandard`, `xxhash`, `meteorjson`, `uuid-utils`), POSIX `SIGTERM` graceful shutdown, and Render memory footprint will be verified on Render itself.
5. **Opt-in demo protection:** Stage 6 Render environment configuration must explicitly set `API_ACCESS_TOKEN`, `API_RATE_LIMIT_ENABLED=true`, exact `API_CORS_ORIGINS`, and keep `API_ACCESS_TOKEN` strictly server-side (never in `NEXT_PUBLIC_*`).
6. **Dependency vulnerability scan:** `pip-audit` has not yet been run against `requirements-backend.txt`.

---

## 10. Final Verdict

**GO**

The clean Python `3.13.5` deployment artifact (`requirements-backend.txt`, `.python-version`), security middleware (`backend/api/security.py`), and FastAPI backend (`backend.main:app`) are **verified ready for M13 Stage 4**:
- `55/55` exact package parity with `0` missing, `0` extra, and clean `pip check` in both clean and project environments.
- Verified `.env`-free startup (`python -m uvicorn backend.main:app --host 0.0.0.0 --port $PORT`), `/health/live` isolation, graceful shutdown, and opt-in security middleware behavior.
- Targeted security suite: `19 passed, 0 failed`.
- Full regression suite: `525 passed, 0 failed, 23 pre-existing warnings`.
- Zero hygiene, isolation, or secret-scan issues.
