# QueryMate — M14 Stage 3.5.2: FastAPI Persistence APIs

**Date:** `2026-12-30`  
**Branch:** `feat/m14-nextjs-frontend` (uncommitted, unpushed)  
**Status:** **`COMPLETED & VERIFIED`** *(pending user approval before Stage 3.5.3)*

---

## 1. API Endpoint Inventory

All endpoints sit under `/api/v1/*`, so they automatically inherit M13's `AccessGateAndRateLimitMiddleware` (`Authorization: Bearer <API_ACCESS_TOKEN>` when configured) and `RequestBodySizeLimitMiddleware` (`65_536`-byte max body).

| Method | Path | Tag | Purpose | Status Codes |
| :--- | :--- | :--- | :--- | :--- |
| `GET` | `/api/v1/query-history` | Query History | List history newest-first (`limit=1..100` default `20`, `cursor`, `status`, `search`) | `200`, `401`, `422`, `503` |
| `GET` | `/api/v1/query-history/{history_id}` | Query History | Retrieve one workspace-scoped history entry | `200`, `401`, `404`, `422`, `503` |
| `DELETE` | `/api/v1/query-history/{history_id}` | Query History | Delete one workspace-scoped history entry | `200`, `401`, `404`, `422`, `503` |
| `DELETE` | `/api/v1/query-history?confirm=true` | Query History | Bulk-clear workspace history (`confirm=true` required) | `200`, `401`, `422`, `503` |
| `GET` | `/api/v1/saved-queries` | Saved Queries | List saved queries newest-updated first (`limit=1..100` default `20`, `cursor`, `search`) | `200`, `401`, `422`, `503` |
| `POST` | `/api/v1/saved-queries` | Saved Queries | Create saved query (case-insensitive unique name per workspace) | `201`, `401`, `409`, `422`, `503` |
| `GET` | `/api/v1/saved-queries/{saved_query_id}` | Saved Queries | Retrieve one workspace-scoped saved query | `200`, `401`, `404`, `422`, `503` |
| `PATCH` | `/api/v1/saved-queries/{saved_query_id}` | Saved Queries | Partial update with optimistic concurrency (`expected_version`) | `200`, `401`, `404`, `409`, `422`, `503` |
| `DELETE` | `/api/v1/saved-queries/{saved_query_id}` | Saved Queries | Delete one workspace-scoped saved query | `200`, `401`, `404`, `422`, `503` |

*(Existing endpoints `/health/live`, `/health`, `/api/v1/schema`, and `/api/v1/query` remain intact with unchanged response contracts.)*

---

## 2. Schemas & Contracts (`backend/models/persistence_api.py`)

All request and response models are frozen Pydantic v2 models with `extra="forbid"`.

### Query History
- **`QueryHistoryItemAPIResponse`:** `id`, `request_id`, `question`, `business_context`, `schema_name`, `query_settings`, `database_name`, `generated_sql` *(display-only)*, `status`, `error_code`, `row_count`, `truncated`, `execution_duration_ms`, `referenced_tables`, `masked_columns`, `warnings`, `created_at` *(omits internal `owner_id`; never contains `rows`)*.
- **`QueryHistoryListAPIResponse`:** `items`, `next_cursor`, `has_more`, `limit`.
- **`QueryHistoryDeleteAPIResponse`:** `{ "deleted": true, "id": "<uuid>" }`.
- **`QueryHistoryBulkDeleteAPIResponse`:** `{ "deleted_count": <int> }`.

### Saved Queries
- **`SavedQueryCreateAPIRequest`:** `name` (`1..120`), `description` (`<=1000`), `question` (`3..2000`), `business_context` (`<=2000`), `schema_name` (`<=128`), `max_rows` (`1..1000`), `timeout_ms` (`100..30000`), `include_explanation` (`bool?`), `force_schema_refresh` (`bool?`), `additional_masked_columns` (`<=50`). Rejects `owner_id`, `generated_sql`, `sql`, and any unknown field with `422`.
- **`SavedQueryUpdateAPIRequest`:** Requires `expected_version >= 1`. All other fields optional; includes `clear_description`, `clear_business_context`, `clear_schema_name`. Partial query-settings patches merge cleanly onto existing settings without dropping untouched options.
- **`SavedQueryAPIResponse`:** `id`, `name`, `description`, `question`, `business_context`, `schema_name`, `max_rows`, `timeout_ms`, `include_explanation`, `force_schema_refresh`, `additional_masked_columns`, `version`, `created_at`, `updated_at` *(omits internal `owner_id`)*.
- **`SavedQueryListAPIResponse`:** `items`, `next_cursor`, `has_more`, `limit`.
- **`SavedQueryDeleteAPIResponse`:** `{ "deleted": true, "id": "<uuid>" }`.

---

## 3. Authentication, Ownership & Security

- **Authentication:** Reuses `AccessGateAndRateLimitMiddleware` (`API_ACCESS_TOKEN` Bearer gate on `/api/v1/*`). No auth architecture changes.
- **Ownership:** Every repository/service call pins strictly to server-controlled `DEMO_WORKSPACE_OWNER_ID = "demo_workspace"`. Clients cannot pass `owner_id` in query params, bodies, or headers. Cross-workspace or missing IDs always return `404` without disclosing existence.
- **Shared-workspace privacy limitation:** All holders of the shared demo authentication token share `demo_workspace` until per-user identity is introduced in a future milestone.
- **CORS (`backend/main.py`):** Updated `allow_methods` to `["GET", "POST", "PATCH", "DELETE", "OPTIONS"]` (active only when explicit `api_cors_origins` are configured).
- **No SQL execution / no result rows:** Stored `generated_sql` is strictly display-only; saved queries store natural-language templates only; query history never stores `execution.rows` or unmasked PII.

---

## 4. Pagination, Error Mapping & Best-Effort History Capture

### Pagination
Opaque base64url cursor encoding `(timestamp, id)` (`next_cursor`, `has_more`, `limit`). Invalid cursors return `422 INVALID_REQUEST`. Search terms reject control characters (`<=200` chars) and escape `%`, `_`, `\` inside parameterized `ILIKE ... ESCAPE '\'`.

### Error Status Mappings (`backend/api/errors.py`, `backend/models/api.py`)
| Condition | HTTP | `error.code` |
| :--- | ---: | :--- |
| Invalid request / cursor / UUID / extra field / missing `confirm=true` | `422` | `INVALID_REQUEST` |
| Missing or cross-workspace record | `404` | `NOT_FOUND` |
| Duplicate saved-query name or stale `expected_version` or duplicate `request_id` | `409` | `CONFLICT` |
| `METADATA_DATABASE_URL` missing or metadata DB unreachable | `503` | `METADATA_DB_UNAVAILABLE` |
| Unexpected repository/internal failure | `500` | `INTERNAL_SERVER_ERROR` |

### Best-Effort Capture in `POST /api/v1/query`
- Captures `succeeded`, `empty`, `ambiguous`, `unsupported`, `insufficient_schema`, `validation_failed`, `timed_out`, `failed`.
- Stores `request_id`, sanitized `error_code`, display-only normalized SQL (`generated_sql=None` for non-generated and `validation_failed` so unvalidated rejected SQL is never persisted), `row_count`, `truncated`, `execution_duration_ms`, `referenced_tables`, `masked_columns`, `warnings`.
- Never stores `execution.rows`, unmasked PII, raw exceptions, or credentials.
- Swallows `MetadataDatabaseUnavailableError`, `DuplicateHistoryRequestError`, and unexpected metadata failures with a secret-free warning log (`request_id` + `error_type` only), so metadata outages never fail otherwise valid queries.
- `QueryAPIResponse` contract is 100% unchanged.

---

## 5. Example PowerShell Requests

```powershell
$headers = @{ Authorization = "Bearer $env:API_ACCESS_TOKEN" }
$base = "http://127.0.0.1:8000"

# List query history
Invoke-RestMethod -Uri "$base/api/v1/query-history?limit=20" -Headers $headers

# Create saved query
$body = @{
  name = "Top Customers"
  description = "Top spending customers excluding cancelled orders"
  question = "Show top 5 customers by revenue"
  max_rows = 5
  include_explanation = $true
} | ConvertTo-Json
$created = Invoke-RestMethod -Method Post -Uri "$base/api/v1/saved-queries" -Headers $headers -ContentType "application/json" -Body $body

# Update saved query (optimistic concurrency)
$patch = @{ expected_version = $created.version; name = "Top 5 Customers" } | ConvertTo-Json
Invoke-RestMethod -Method Patch -Uri "$base/api/v1/saved-queries/$($created.id)" -Headers $headers -ContentType "application/json" -Body $patch

# Clear workspace history (requires explicit confirm=true)
Invoke-RestMethod -Method Delete -Uri "$base/api/v1/query-history?confirm=true" -Headers $headers
```

---

## 6. Verification & Known Limitations

- **Tests (`tests/test_persistence_api_unit.py`):** Offline `TestClient` + `StaticPool` in-memory SQLAlchemy tests covering all 9 endpoints, auth `401`, outage `503`, `404`/`409`/`422`, pagination, filtering, escaped search, optimistic concurrency, partial settings merge, extra/owner/SQL field rejection, best-effort history capture (`succeeded`, `unsupported`, `validation_failed`, `timed_out`, duplicate `request_id`, metadata outage resilience), zero result rows/PII, and OpenAPI schema inspection.
- **OpenAPI audit:** Updated `tests/test_api_integration.py::test_openapi_docs_and_redoc_audit` to include the 4 approved Stage 3.5.2 paths.
- **Known limitations:** Shared `demo_workspace` has zero per-user privacy; metadata persistence endpoints are not yet exposed through the Next.js BFF or UI (deferred to Stages 3.5.3–3.5.4); dedicated rate-limit buckets for persistence routes are not yet added beyond the existing global access gate.
- **Final regression counts (`2026-12-30`):** `pip check` clean (exit `0`), `python -m compileall -q backend` exit `0`, full `pytest -q`: **`565 passed, 23 warnings in 78.76s`**, targeted `tests/test_persistence_api_unit.py`: **`5 passed in 6.49s`**, OpenAPI inspection (`8` paths, `9` new persistence operations), secret scan (`10` files, `0` hits), `git diff --check` exit `0`.
