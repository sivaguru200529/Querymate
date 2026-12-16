# QueryMate – Milestone Tracker

This document tracks development progress across all 10 planned milestones for **QueryMate**. Milestones are marked completed only after verification.

| Milestone | Title | Scope Summary | Status |
| :--- | :--- | :--- | :--- |
| **M1** | Environment & Project Setup | Directory scaffolding, Python 3.13.5 `venv`, dependency installation, `requirements.txt`, PostgreSQL 17 verification/installation, `.env.example`, `.gitignore`, `README.md`, and validation | COMPLETED |
| **M2** | Database Integration | PostgreSQL 17 database creation, `database/init.sql` schema and seed data, `backend/config.py`, `backend/database.py`, and connectivity verification | COMPLETED |
| **M3** | Schema Introspection & Metadata Layer | Automated extraction of PostgreSQL tables, columns, data types, keys, and relationships for LLM prompting context | COMPLETED |
| **M4** | LLM Integration & NL-to-SQL Generation | LangChain + Google Gemini API integration to translate natural-language business questions into PostgreSQL SQL | COMPLETED |
| **M5** | SQL Validation & Read-Only Guardrails | SQLGlot parsing, syntax validation, dialect normalization, and strict read-only (`SELECT`) safety enforcement | NOT STARTED |
| **M6** | Safe Query Execution & Result Explanation | Execute validated read-only SQL queries against PostgreSQL, format result rows, and generate natural-language explanations | NOT STARTED |
| **M7** | FastAPI Backend Endpoints | REST endpoints in `backend/main.py` for health checks, schema metadata, and NL2SQL queries with Pydantic request/response models | NOT STARTED |
| **M8** | Streamlit Frontend UI | Interactive user interface in `frontend/app.py` for natural-language questions, generated SQL display, result tables, and explanations | NOT STARTED |
| **M9** | Automated Testing & Verification | Pytest + HTTPX unit and integration tests covering SQL guardrails, database access, API endpoints, and mocked LLM workflows | NOT STARTED |
| **M10** | Polish, Performance & Deployment Readiness | End-to-end QA, prompt/UI refinements, lightweight error handling polish, and final MVP documentation review | NOT STARTED |

---

## Milestone 1 Notes

- **Python Environment:** Python 3.13.5 virtual environment (`venv`) with all 13 requested packages and `requirements.txt` verified.
- **PostgreSQL 17:** PostgreSQL `17.12` (`17.12-4`) installed at `C:\Program Files\PostgreSQL\17`; Windows service `postgresql-x64-17` running (`Automatic`); `psql (PostgreSQL) 17.12` and `pgAdmin 4` verified.
- **Security & Connectivity:** `postgresql.conf` configured with `listen_addresses = 'localhost'` and `port = 5432` (verified listening exclusively on `127.0.0.1:5432` and `[::1]:5432`); `pg_hba.conf` restored to `scram-sha-256` with zero active `trust` rules; `postgresql.conf.bak` and `pg_hba.conf.bak` preserved; `pg_isready` accepts localhost connections and `postgres` authentication verified.
- **Optional Remaining Configuration (Before M2):** Optionally add `C:\Program Files\PostgreSQL\17\bin` to Windows User `PATH` (currently invoked via full path), and copy `.env.example` to `.env` with local credentials when starting **M2 – Database Integration**.

---

## Milestone 2 Notes

- **PostgreSQL Database & Least-Privilege Role:** `querymate_db` initialized idempotently via `database/init.sql` on PostgreSQL `17.12`. Application role `querymate_app` verified as `LOGIN`, `NOSUPERUSER`, `NOCREATEDB`, `NOCREATEROLE`, `NOREPLICATION`, with `CONNECT` on `querymate_db`, `USAGE` (no `CREATE`) on `public`, and `SELECT`-only privileges (no `INSERT`, `UPDATE`, or `DELETE`) across all four tables.
- **Schema & Seed Data Verified Live:** All four tables (`customers`: 22, `products`: 16, `orders`: 36, `order_items`: 72) verified with primary keys, foreign keys, unique/check constraints, zero orphan records, exact monetary consistency, all five order statuses (`pending`, `processing`, `shipped`, `delivered`, `cancelled`), and cancelled orders excluded from default revenue queries.
- **SQLAlchemy Configuration & Error Safety:** `backend/config.py` and `backend/database.py` verified with pooled `postgresql+psycopg` connectivity, credential redaction, and safe connection/timeout error mapping (`23 passed` in `pytest -v`: 14 unit tests + 9 live PostgreSQL integration tests).

---

## Milestone 3 Notes

- **Configuration & Reusable Error Safety:** Extended `backend/config.py` (`db_schema`, `schema_cache_ttl_seconds`) and extracted `extract_secret_values()` and `wrap_database_error()` in `backend/database.py` so introspection shares credential-scrubbed error handling without duplication.
- **Deeply Immutable Metadata Models:** Implemented 8 frozen Pydantic v2 models in `backend/models/schema.py` (`ColumnMetadata`, `ForeignKeyMetadata`, `UniqueConstraintMetadata`, `IndexMetadata`, `CheckConstraintMetadata`, `RelationshipMetadata`, `TableMetadata`, `DatabaseSchema`) using `tuple` collections and `MappingProxyType`-backed table mappings with deterministic ordering and convenience methods (`table_names`, `get_table()`, `get_relationships_for_table()`).
- **Read-Only Introspection & Caching:** Implemented `SchemaIntrospector`, `get_schema_metadata()`, and `clear_schema_cache()` in `backend/services/schema_introspector.py` using SQLAlchemy `Inspector` per-table reflection, dynamic database-name resolution, partial/expression unique index handling, directional relationship derivation (`many_to_one`, `one_to_many`, `one_to_one`), thread-safe TTL caching (300s default, `0` disables caching, `force_refresh=True`), and credential-free cache keys.
- **Verification:** `44 / 44` tests passing (`14` M2 unit, `9` M2 live PostgreSQL integration, `9` M3 model unit, `7` M3 introspector unit, `5` M3 live PostgreSQL integration) and `pip check` passed with zero broken requirements.

---

## Milestone 4 Notes

- **Configuration & Typed LLM Models:** Extended `backend/config.py` (`LLMConfigError`, `llm_timeout_seconds`, `llm_max_output_tokens`, `llm_max_attempts`, `llm_temperature`, `get_validated_google_api_key()`, `get_validated_gemini_model()`, `get_safe_llm_summary()`), updated `.env.example` (`GEMINI_MODEL=gemini-3.5-flash-lite` + optional `LLM_*` defaults), and added frozen Pydantic v2 models (`LLMUsageMetadata`, `LLMGenerationOptions`, `LLMResponse`) in `backend/models/llm.py`. Requires explicit `GOOGLE_API_KEY` and `GEMINI_MODEL` with zero silent model fallback.
- **Security-Filtered Schema Context Serializer:** Implemented `SchemaContextSerializer` and `serialize_schema_context()` in `backend/services/schema_serializer.py` consuming M3's immutable `DatabaseSchema` deterministically, preserving exact identifiers and structural metadata (columns, types, nullability, PKs, FKs, unique constraints, check constraints, relationships) while excluding comments, default expressions, and indexes by default and never exposing credentials, URLs, or database rows.
- **Gemini Service & Single-Owner Retries:** Implemented `GeminiService` and `create_gemini_service()` in `backend/services/gemini_service.py` wrapping `langchain_google_genai.ChatGoogleGenerativeAI` (`4.6.0` on `google-genai==3.10.0`), keeping `google-genai` (`HttpRetryOptions`) as the sole bounded retry owner (`llm_max_attempts=3`), normalizing string/block responses, mapping empty/malformed/auth/rate-limit/timeout/provider/transport errors into typed `LLMServiceError` subclasses, and scrubbing API keys via `sanitize_llm_error_message()`.
- **Boundary & Verification:** NL-to-SQL generation, SQL prompt engineering, SQL validation, and execution remain deferred to M5+. `56 / 56` tests pass offline + live PostgreSQL (`12` M4 unit tests + `44` M2/M3 tests) and `pip check` reports no broken requirements. Known benign warning: `ChatGoogleGenerativeAI` emits a `UserWarning` when `temperature=0.0` is passed to `gemini-3.5-flash-lite` (fixed sampling defaults ignore `temperature`).
