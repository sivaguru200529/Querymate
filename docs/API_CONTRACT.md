# QueryMate — API Contract Inventory (M11)

> **Source of truth:** Derived directly from [backend/main.py](../backend/main.py), [backend/api/routes/health.py](../backend/api/routes/health.py), [backend/api/routes/schema.py](../backend/api/routes/schema.py), [backend/api/routes/query.py](../backend/api/routes/query.py), [backend/models/api.py](../backend/models/api.py), [backend/api/errors.py](../backend/api/errors.py), and offline `app.openapi()` inspection (`OpenAPI 3.1.0`, title `QueryMate API`, version `0.1.0`). No endpoints have been invented or modified.

---

## 1. Summary Inventory

| Method | Endpoint | Status | Purpose | Request | Response | Errors | Auth | DB Dep | Gemini Dep |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `GET` | `/health/live` | **Implemented** | Lightweight process liveness probe | None | `LiveHealthAPIResponse` (`200`) | None (always `200` if process serves HTTP) | None | No | No |
| `GET` | `/health` | **Implemented** | Readiness probe (DB connectivity + redacted LLM config) | None | `HealthAPIResponse` (`200` `ok`/`degraded`) | `503` (`HealthAPIResponse` with `status="unavailable"`) | None | Yes | Config check only (no API call) |
| `GET` | `/api/v1/schema` | **Implemented** | Sanitized structural PostgreSQL schema metadata | Query: `schema_name?`, `refresh?` | `SchemaAPIResponse` (`200`) | `422` (`ErrorAPIResponse`), `503` (`ErrorAPIResponse`) | None | Yes | No |
| `POST` | `/api/v1/query` | **Implemented** | Full M3 → M5 → M6 → M7 → `ResultExplainer` pipeline | Body: `QueryAPIRequest` | `QueryAPIResponse` (`200`) | `400`, `422`, `429`, `500`, `502`, `503`, `504` (`ErrorAPIResponse`) | None | Yes | Yes (for NL2SQL; optional for explanation) |
| `GET` | `/openapi.json` | Built-in (FastAPI) | OpenAPI 3.1.0 schema JSON | None | OpenAPI JSON (`200`) | — | None | No | No |
| `GET` | `/docs` | Built-in (FastAPI) | Swagger UI | None | HTML (`200`) | — | None | No | No |
| `GET` | `/redoc` | Built-in (FastAPI) | ReDoc UI | None | HTML (`200`) | — | None | No | No |
| `POST` | `/api/v1/query/generate` | **Missing / Deferred** | SQL generation/preview without executing | — | — | — | — | — | — |
| `GET` | `/api/v1/query/history` | **Missing (Not planned)** | Server-side persisted query history | — | — | — | — | — | — |
| `POST` | `/api/v1/query/explain` | **Missing (Not planned)** | Standalone explanation endpoint | — | — | — | — | — | — |

### Endpoint Classification for Next.js Frontend

- **Implemented & ready to consume:** `GET /health/live`, `GET /health`, `GET /api/v1/schema`, `POST /api/v1/query`.
- **Partially implemented:** None.
- **Missing (deferred):** `POST /api/v1/query/generate` (SQL preview without execution). Not required for feature parity with the existing Streamlit frontend.
- **Proposed future (optional, M13+ only if approved):** Authentication/demo access guard (e.g., API key / Bearer token / access gate) and rate limiting middleware; neither changes existing request/response payloads beyond optional `Authorization` header (and adding `Authorization` to CORS `allow_headers`).

---

## 2. Global HTTP Conventions & Headers

### Request/Response Correlation Header
- Header: `X-Request-ID`
- Behavior (`RequestIDMiddleware` in `backend/main.py`):
  - Accepts caller-supplied `X-Request-ID` if it matches `^[A-Za-z0-9._-]{1,128}$`.
  - Otherwise generates `req_<32-hex-chars>`.
  - Stores in `request.state.request_id` and echoes in every HTTP response header (including error responses).

### CORS (`CORSMiddleware` in `backend/main.py`)
- Disabled when `API_CORS_ORIGINS` is empty (default `()`).
- Wildcard `"*"` is rejected at both config validation and `create_app()`.
- When configured:
  - `allow_origins`: explicit HTTP(S) origin list from `API_CORS_ORIGINS` (JSON array).
  - `allow_credentials`: `True`
  - `allow_methods`: `["GET", "POST", "OPTIONS"]`
  - `allow_headers`: `["Content-Type", "X-Request-ID"]` *(note: does NOT currently include `Authorization` — required change in M13/M16 if Bearer auth is added)*.
  - `expose_headers`: `["X-Request-ID"]`

### Model Strictness
- All backend API models inherit `_ImmutableAPIModel`: `ConfigDict(frozen=True, extra="forbid")`.
- Clients must not send unknown properties (e.g., client-supplied `sql` is rejected with `422 INVALID_REQUEST`).

---

## 3. Detailed Endpoint Contracts

### 3.1 `GET /health/live`

Lightweight process liveness probe for container orchestrators and Render health checks. Performs zero database or Gemini I/O.

- **Success (`200 OK`):** `LiveHealthAPIResponse`
  ```json
  { "status": "ok" }
  ```
- **Error codes:** None.

---

### 3.2 `GET /health`

Readiness probe checking PostgreSQL connectivity and reporting redacted LLM configuration status (never makes a live Gemini API call; omits host, port, username, password, and PostgreSQL version).

- **Success (`200 OK`):** `HealthAPIResponse` with `status: "ok"` (DB ok + LLM key & model configured) or `status: "degraded"` (DB ok + LLM incomplete).
- **Failure (`503 Service Unavailable`):** `HealthAPIResponse` with `status: "unavailable"` and `database.status: "unavailable"`.
- **Note for clients:** Unlike other error statuses, `503` on `/health` returns `HealthAPIResponse` (NOT `ErrorAPIResponse`).

**Response schema (`HealthAPIResponse`):**

| Field | Type | Required | Constraints / Notes |
| :--- | :--- | :--- | :--- |
| `status` | `"ok" \| "degraded" \| "unavailable"` | Yes | Overall readiness |
| `database` | `DatabaseHealthSummary` | Yes | `{ status: "ok" \| "unavailable", database: string \| null, error: string \| null }` (`error` required iff `unavailable`) |
| `llm` | `LLMHealthSummary` | Yes | `{ model: string, api_key_configured: bool, timeout_seconds: float, max_output_tokens: int, max_attempts: int, temperature: float }` |
| `timestamp` | `string` (ISO-8601 UTC) | Yes | Defaults to UTC now |

---

### 3.3 `GET /api/v1/schema`

Returns sanitized structural PostgreSQL metadata for the configured (or requested) schema. Excludes column default expressions, table/column comments, and indexes.

- **Query parameters:**

  | Name | Type | Required | Default | Constraints |
  | :--- | :--- | :--- | :--- | :--- |
  | `schema_name` | `string \| null` | No | `settings.db_schema` (`"public"`) | `min_length=1`, `max_length=128`; trimmed; rejects blank and ASCII control chars |
  | `refresh` | `boolean` | No | `false` | When `true`, bypasses in-memory TTL cache and re-introspects PostgreSQL |

- **Success (`200 OK`):** `SchemaAPIResponse`

  | Field | Type | Required | Notes |
  | :--- | :--- | :--- | :--- |
  | `database_name` | `string` | Yes | Dynamically resolved via `SELECT current_database()` |
  | `schema_name` | `string` | Yes | Target schema name |
  | `dialect` | `string` | Yes | Default `"postgresql"` |
  | `table_count` | `int` | Yes | `>= 0`, invariant `== len(tables)` |
  | `tables` | `SchemaTableAPI[]` | Yes | Deterministic table ordering; includes `schema_name`, `table_name`, `columns[]` (`name`, `data_type`, `nullable`, `is_primary_key`, `is_unique`), `primary_key[]`, `primary_key_name`, `foreign_keys[]` (`constraint_name`, `constrained_columns[]`, `referred_schema`, `referred_table`, `referred_columns[]`, `on_delete`, `on_update`), `unique_constraints[]`, `check_constraints[]` (`constraint_name`, `sqltext`) |
  | `relationships` | `SchemaRelationshipAPI[]` | Yes | `from_table`, `from_columns[]`, `to_table`, `to_columns[]`, `relationship_type` (`"many_to_one" \| "one_to_many" \| "one_to_one"`), `constraint_name` |
  | `introspected_at` | `string` (ISO-8601 UTC) | Yes | Snapshot timestamp |

- **Errors:**
  - `422 Unprocessable Entity` (`ErrorAPIResponse`, `code: "INVALID_REQUEST"`) — blank/control-char/oversized `schema_name` or invalid boolean `refresh`.
  - `503 Service Unavailable` (`ErrorAPIResponse`, `code: "DATABASE_UNAVAILABLE"`) — PostgreSQL unreachable or introspection failure.

---

### 3.4 `POST /api/v1/query`

Orchestrates the full pipeline:
1. `SchemaIntrospector.introspect()` (primes cache once when `force_schema_refresh=true`).
2. `NL2SQLService.generate_sql()` (M5, reusing M4 `GeminiService.generate_text()`).
3. If `status != "generated"`, returns `200 OK` with `ambiguous`, `unsupported`, or `insufficient_schema` (`sql=None`).
4. `SQLValidator.validate_nl2sql_response()` (M6 SQLGlot AST + schema validation). Rejects failures with `422 SQL_VALIDATION_FAILED` (never returns rejected SQL).
5. `QueryExecutor.execute()` (M7 read-only transaction, `SET LOCAL` timeouts/`search_path`, bounded cursor fetch, shared concurrency semaphore).
6. `APIExecutionPayload.from_execution_result()` (case-insensitive `[REDACTED]` masking of `email`, `phone`, plus `additional_masked_columns`, preserving positional duplicate columns and `Decimal` strings).
7. Optional `ResultExplainer.explain()` when `include_explanation=true` (failure-isolated so LLM errors return `200` with `explanation.status="unavailable"` and intact results).

**Request body (`QueryAPIRequest`, `extra="forbid"`):**

| Field | Type | Required | Default | Constraints |
| :--- | :--- | :--- | :--- | :--- |
| `question` | `string` | **Yes** | — | Trimmed, `3..2000` chars, must contain alphanumeric chars, rejects disallowed control chars (`\t`, `\n`, `\r` allowed) |
| `business_context` | `string \| null` | No | `null` | Trimmed (`""` → `null`), max `2000` chars, untrusted input |
| `schema_name` | `string \| null` | No | `null` | Trimmed (`""` → `null`), max `128` chars |
| `force_schema_refresh` | `boolean` | No | `false` | Re-introspects schema once before M5/M6 |
| `max_rows` | `int \| null` | No | `null` (server default `100`) | `1..1000` |
| `timeout_ms` | `int \| null` | No | `null` (server default `5000`) | `100..30000` |
| `include_explanation` | `boolean` | No | `true` | When `false`, returns `explanation.status = "skipped"` |
| `additional_masked_columns` | `string[]` | No | `[]` | Max `50` deduplicated non-empty names, each max `256` chars |

**Success response (`200 OK`, `QueryAPIResponse`):**

| Field | Type | Present when | Notes |
| :--- | :--- | :--- | :--- |
| `request_id` | `string` | Always | Matches `X-Request-ID` header |
| `status` | `"succeeded" \| "empty" \| "ambiguous" \| "unsupported" \| "insufficient_schema"` | Always | Top-level outcome |
| `question` | `string` | Always | Trimmed question |
| `sql` | `string \| null` | `succeeded` / `empty` | Validated `normalized_sql` only (`null` otherwise) |
| `explanation_note` | `string \| null` | Optional | Concise M5 explanation/refusal note |
| `assumptions` | `string[]` | Always | Default `[]` |
| `clarification_question` | `string \| null` | Required when `ambiguous` | `null` otherwise |
| `validation` | `APIValidationSummary \| null` | `succeeded` / `empty` | `{ is_valid, is_read_only_ast, is_schema_validated, referenced_tables[], warnings[] }` |
| `execution` | `APIExecutionPayload \| null` | `succeeded` / `empty` | `{ status: "succeeded" \| "empty", columns: [{ name, data_type }], rows: [[...]], metadata: { request_id, database_name, schema_name, row_count, truncated, max_rows, timeout_ms, duration_ms, executed_at, read_only_enforced }, masked_columns[] }` |
| `explanation` | `ResultExplanation \| null` | `succeeded` / `empty` | `{ status: "explained" \| "empty_result" \| "skipped" \| "unavailable", request_id, summary, key_observations[], rows_provided_to_llm, was_truncated_for_llm, masked_columns[], model, usage_metadata: { input_tokens, output_tokens, total_tokens } \| null, error_message, created_at }` |
| `warnings` | `string[]` | Always | Deduplicated validation + execution warnings |

**Important payload details for TypeScript DTOs:**
- `execution.rows` are **positional tuples** (array of arrays), NOT objects — preserves duplicate column names unambiguously.
- PostgreSQL `NUMERIC`/`DECIMAL` values are serialized as **JSON strings** (e.g., `"1289.98"`) to preserve exact precision.
- Cells in `email`, `phone` (case-insensitive), and `additional_masked_columns` equal `"[REDACTED]"`.
- `validation` omits `original_sql`; error responses omit rejected/unvalidated SQL and `executed_sql`.

**Error responses (`ErrorAPIResponse`):**

```json
{
  "error": {
    "code": "SQL_VALIDATION_FAILED",
    "message": "Generated SQL did not pass read-only schema validation.",
    "request_id": "req_...",
    "issues": [
      {
        "code": "UNKNOWN_TABLE",
        "severity": "error",
        "message": "..."
      }
    ]
  }
}
```

| HTTP Status | `error.code` | Cause |
| :--- | :--- | :--- |
| `400` | `INVALID_INPUT` | `LLMInvalidRequestError` (generic message), `NL2SQLInputError`, `SQLValidationError`, `QueryExecutionInputError`, `ResultExplanationInputError` |
| `404` (etc. `4xx`) | `INVALID_REQUEST` | Unknown route / `StarletteHTTPException` `4xx` |
| `422` | `INVALID_REQUEST` | Pydantic/FastAPI request validation failure (raw input values omitted) |
| `422` | `SQL_VALIDATION_FAILED` | M6 AST or schema validation rejection (up to 20 safe `issues`; zero rejected SQL) |
| `429` | `EXECUTOR_BUSY` | `QueryExecutor` semaphore saturated (`QueryExecutionStatus.BUSY`) |
| `429` | `LLM_RATE_LIMITED` | Gemini HTTP `429` / quota exceeded |
| `500` | `EXECUTION_FAILED` | Unexpected execution failure |
| `500` | `INTERNAL_SERVER_ERROR` | Unhandled server exception (logged safely on `querymate.api.errors` with no secrets/SQL/query strings) |
| `502` | `LLM_UPSTREAM_ERROR` | `LLMProviderError`, `LLMResponseError`, or `NL2SQLResponseError` |
| `503` | `DATABASE_UNAVAILABLE` | `DatabaseConnectionError` or `QueryExecutionErrorCode.DATABASE_UNAVAILABLE` |
| `503` | `LLM_UNAVAILABLE` | `LLMConfigurationError` or `LLMAuthenticationError` (including Google HTTP `400 API_KEY_INVALID`) |
| `504` | `QUERY_TIMEOUT` | PostgreSQL `statement_timeout` (`QueryExecutionStatus.TIMED_OUT`) |
| `504` | `LLM_TIMEOUT` | Gemini request timeout |

---

## 4. OpenAPI Component Schemas (26 verified)

`APIErrorCode`, `APIErrorDetail`, `APIExecutionPayload`, `APIQueryStatus`, `APIValidationIssueSummary`, `APIValidationSummary`, `DatabaseHealthSummary`, `ErrorAPIResponse`, `HealthAPIResponse`, `LLMHealthSummary`, `LLMUsageMetadata`, `LiveHealthAPIResponse`, `QueryAPIRequest`, `QueryAPIResponse`, `QueryColumnMetadata`, `QueryExecutionMetadata`, `ResultExplanation`, `ResultExplanationStatus`, `SQLValidationSeverity`, `SchemaAPIResponse`, `SchemaCheckConstraintAPI`, `SchemaColumnAPI`, `SchemaForeignKeyAPI`, `SchemaRelationshipAPI`, `SchemaTableAPI`, `SchemaUniqueConstraintAPI`.
