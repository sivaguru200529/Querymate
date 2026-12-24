"""Independent Pydantic v2 DTOs and HTTPX client for the QueryMate FastAPI API.

This module deliberately has ZERO imports from ``backend.*`` and ZERO Streamlit
imports. All DTO fields mirror the verified M8 FastAPI contracts in
``backend/models/api.py``, ``backend/models/query_execution.py``, and
``backend/models/llm.py``.
"""

from datetime import datetime
from typing import Any, Literal
import uuid

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from frontend.config import FrontendSettings, load_frontend_settings

REQUEST_ID_HEADER = "X-Request-ID"

HealthStatus = Literal["ok", "degraded", "unavailable"]
DatabaseHealthStatus = Literal["ok", "unavailable"]
RelationshipType = Literal["many_to_one", "one_to_many", "one_to_one"]
QueryOutcomeStatus = Literal[
    "succeeded",
    "empty",
    "ambiguous",
    "unsupported",
    "insufficient_schema",
]
ExecutionStatus = Literal["succeeded", "empty"]
ExplanationStatus = Literal["explained", "empty_result", "skipped", "unavailable"]
ValidationSeverity = Literal["error", "warning"]


# ---------------------------------------------------------------------------
# Independent frontend DTOs mirroring verified M8 API contracts
# ---------------------------------------------------------------------------


class _FrontendResponseDTO(BaseModel):
    """Frozen response DTO tolerant of future additive backend fields."""

    model_config = ConfigDict(frozen=True, extra="ignore")


class _FrontendRequestDTO(BaseModel):
    """Frozen request DTO rejecting unknown fields (e.g., raw SQL)."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class DatabaseHealthSummary(_FrontendResponseDTO):
    status: DatabaseHealthStatus
    database: str | None = None
    error: str | None = None


class LLMHealthSummary(_FrontendResponseDTO):
    model: str
    api_key_configured: bool
    timeout_seconds: float
    max_output_tokens: int
    max_attempts: int
    temperature: float


class HealthAPIResponse(_FrontendResponseDTO):
    status: HealthStatus
    database: DatabaseHealthSummary
    llm: LLMHealthSummary
    timestamp: datetime


class SchemaColumnAPI(_FrontendResponseDTO):
    name: str
    data_type: str
    nullable: bool
    is_primary_key: bool = False
    is_unique: bool = False


class SchemaForeignKeyAPI(_FrontendResponseDTO):
    constraint_name: str | None = None
    constrained_columns: tuple[str, ...]
    referred_schema: str | None = None
    referred_table: str
    referred_columns: tuple[str, ...]
    on_delete: str | None = None
    on_update: str | None = None


class SchemaUniqueConstraintAPI(_FrontendResponseDTO):
    constraint_name: str | None = None
    columns: tuple[str, ...]


class SchemaCheckConstraintAPI(_FrontendResponseDTO):
    constraint_name: str | None = None
    sqltext: str


class SchemaRelationshipAPI(_FrontendResponseDTO):
    from_table: str
    from_columns: tuple[str, ...]
    to_table: str
    to_columns: tuple[str, ...]
    relationship_type: RelationshipType
    constraint_name: str | None = None


class SchemaTableAPI(_FrontendResponseDTO):
    schema_name: str
    table_name: str
    columns: tuple[SchemaColumnAPI, ...] = ()
    primary_key: tuple[str, ...] = ()
    primary_key_name: str | None = None
    foreign_keys: tuple[SchemaForeignKeyAPI, ...] = ()
    unique_constraints: tuple[SchemaUniqueConstraintAPI, ...] = ()
    check_constraints: tuple[SchemaCheckConstraintAPI, ...] = ()


class SchemaAPIResponse(_FrontendResponseDTO):
    database_name: str
    schema_name: str
    dialect: str = "postgresql"
    table_count: int = Field(ge=0)
    tables: tuple[SchemaTableAPI, ...] = ()
    relationships: tuple[SchemaRelationshipAPI, ...] = ()
    introspected_at: datetime


class QueryAPIRequest(_FrontendRequestDTO):
    """Typed payload for ``POST /api/v1/query`` (never accepts raw SQL)."""

    question: str
    business_context: str | None = None
    schema_name: str | None = None
    force_schema_refresh: bool = False
    max_rows: int | None = Field(default=None, ge=1, le=1000)
    timeout_ms: int | None = Field(default=None, ge=100, le=30_000)
    include_explanation: bool = True
    additional_masked_columns: tuple[str, ...] = ()


class APIValidationSummary(_FrontendResponseDTO):
    is_valid: bool
    is_read_only_ast: bool
    is_schema_validated: bool
    referenced_tables: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


class QueryColumnMetadata(_FrontendResponseDTO):
    name: str
    data_type: str | None = None


class QueryExecutionMetadata(_FrontendResponseDTO):
    request_id: str
    database_name: str
    schema_name: str
    row_count: int = Field(ge=0)
    truncated: bool
    max_rows: int = Field(ge=1, le=1000)
    timeout_ms: int = Field(ge=100, le=30_000)
    duration_ms: float = Field(ge=0.0)
    executed_at: datetime
    read_only_enforced: bool


class APIExecutionPayload(_FrontendResponseDTO):
    status: ExecutionStatus
    columns: tuple[QueryColumnMetadata, ...] = ()
    rows: tuple[tuple[Any, ...], ...] = ()
    metadata: QueryExecutionMetadata
    masked_columns: tuple[str, ...] = ()


class LLMUsageMetadata(_FrontendResponseDTO):
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    total_tokens: int | None = Field(default=None, ge=0)


class ResultExplanation(_FrontendResponseDTO):
    status: ExplanationStatus
    request_id: str
    summary: str | None = None
    key_observations: tuple[str, ...] = ()
    rows_provided_to_llm: int = Field(default=0, ge=0)
    was_truncated_for_llm: bool = False
    masked_columns: tuple[str, ...] = ()
    model: str | None = None
    usage_metadata: LLMUsageMetadata | None = None
    error_message: str | None = None
    created_at: datetime


class QueryAPIResponse(_FrontendResponseDTO):
    request_id: str
    status: QueryOutcomeStatus
    question: str
    sql: str | None = None
    explanation_note: str | None = None
    assumptions: tuple[str, ...] = ()
    clarification_question: str | None = None
    validation: APIValidationSummary | None = None
    execution: APIExecutionPayload | None = None
    explanation: ResultExplanation | None = None
    warnings: tuple[str, ...] = ()


class APIValidationIssueSummary(_FrontendResponseDTO):
    code: str
    severity: ValidationSeverity
    message: str


class APIErrorDetail(_FrontendResponseDTO):
    code: str
    message: str
    request_id: str
    issues: tuple[APIValidationIssueSummary, ...] = ()


class ErrorAPIResponse(_FrontendResponseDTO):
    error: APIErrorDetail


class FrontendAPIError(RuntimeError):
    """Safe, structured error raised by ``QueryMateAPIClient`` for UI handling."""

    def __init__(
        self,
        *,
        code: str,
        message: str,
        status_code: int | None = None,
        request_id: str | None = None,
        issues: tuple[APIValidationIssueSummary, ...] = (),
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.request_id = request_id
        self.issues = issues


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _generate_client_request_id() -> str:
    return f"ui_{uuid.uuid4().hex}"


def _extract_request_id(response: httpx.Response, fallback: str) -> str:
    header_id = response.headers.get(REQUEST_ID_HEADER)
    if header_id and header_id.strip():
        return header_id.strip()[:128]
    return fallback


def _build_timeout(read_seconds: float, *, connect_seconds: float = 3.0) -> httpx.Timeout:
    return httpx.Timeout(
        connect=min(connect_seconds, read_seconds),
        read=read_seconds,
        write=min(5.0, read_seconds),
        pool=min(5.0, read_seconds),
    )


def _parse_json_body(
    response: httpx.Response,
    *,
    request_id: str,
) -> Any:
    try:
        return response.json()
    except ValueError:
        raise FrontendAPIError(
            code="MALFORMED_RESPONSE",
            message="The QueryMate API returned a malformed non-JSON response.",
            status_code=response.status_code,
            request_id=request_id,
        ) from None


def _parse_error_response(
    response: httpx.Response,
    *,
    fallback_request_id: str,
) -> FrontendAPIError:
    request_id = _extract_request_id(response, fallback_request_id)
    try:
        raw_json = response.json()
    except ValueError:
        return FrontendAPIError(
            code="MALFORMED_RESPONSE",
            message="The QueryMate API returned an unexpected non-JSON error response.",
            status_code=response.status_code,
            request_id=request_id,
        )

    try:
        parsed = ErrorAPIResponse.model_validate(raw_json)
        detail = parsed.error
        return FrontendAPIError(
            code=detail.code,
            message=detail.message,
            status_code=response.status_code,
            request_id=detail.request_id or request_id,
            issues=detail.issues,
        )
    except ValidationError:
        return FrontendAPIError(
            code="UNEXPECTED_ERROR",
            message="The QueryMate API returned an unexpected error response format.",
            status_code=response.status_code,
            request_id=request_id,
        )


def _validate_dto(
    model_cls: type[BaseModel],
    payload: Any,
    *,
    status_code: int,
    request_id: str,
) -> Any:
    try:
        return model_cls.model_validate(payload)
    except ValidationError:
        raise FrontendAPIError(
            code="UNEXPECTED_RESPONSE_FORMAT",
            message="The QueryMate API response did not match the expected contract.",
            status_code=status_code,
            request_id=request_id,
        ) from None


# ---------------------------------------------------------------------------
# HTTPX API Client (no automatic retries on POST /api/v1/query)
# ---------------------------------------------------------------------------


class QueryMateAPIClient:
    """Typed HTTP client communicating exclusively with the QueryMate FastAPI API."""

    def __init__(
        self,
        settings: FrontendSettings | None = None,
        *,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._settings = settings or load_frontend_settings()
        self._client = httpx.Client(
            base_url=self._settings.api_base_url,
            transport=transport,
            follow_redirects=False,
        )

    @property
    def settings(self) -> FrontendSettings:
        return self._settings

    def close(self) -> None:
        """Close underlying HTTP connection pool resources."""
        self._client.close()

    def __enter__(self) -> "QueryMateAPIClient":
        return self

    def __exit__(self, _exc_type: Any, _exc: Any, _tb: Any) -> None:
        self.close()

    def _send(
        self,
        method: str,
        path: str,
        *,
        timeout: httpx.Timeout,
        request_id: str,
        params: dict[str, str] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> httpx.Response:
        headers = {REQUEST_ID_HEADER: request_id}
        try:
            return self._client.request(
                method,
                path,
                params=params,
                json=json_body,
                headers=headers,
                timeout=timeout,
            )
        except httpx.TimeoutException:
            raise FrontendAPIError(
                code="CLIENT_TIMEOUT",
                message="The request timed out while waiting for the QueryMate API.",
                request_id=request_id,
            ) from None
        except httpx.RequestError:
            raise FrontendAPIError(
                code="CONNECTION_ERROR",
                message=(
                    "Unable to reach the QueryMate API server. "
                    "Ensure the FastAPI backend is running."
                ),
                request_id=request_id,
            ) from None

    def get_health(self) -> HealthAPIResponse:
        """Call ``GET /health``, parsing ``HealthAPIResponse`` for both 200 and 503."""
        request_id = _generate_client_request_id()
        response = self._send(
            "GET",
            "/health",
            timeout=_build_timeout(
                self._settings.health_timeout_seconds, connect_seconds=2.0
            ),
            request_id=request_id,
        )
        resolved_id = _extract_request_id(response, request_id)
        if response.status_code in (200, 503):
            payload = _parse_json_body(response, request_id=resolved_id)
            return _validate_dto(
                HealthAPIResponse,
                payload,
                status_code=response.status_code,
                request_id=resolved_id,
            )
        raise _parse_error_response(response, fallback_request_id=request_id)

    def get_schema(
        self,
        schema_name: str | None = None,
        refresh: bool = False,
    ) -> SchemaAPIResponse:
        """Call ``GET /api/v1/schema`` and return sanitized metadata."""
        request_id = _generate_client_request_id()
        params: dict[str, str] = {}
        if schema_name is not None and schema_name.strip():
            params["schema_name"] = schema_name.strip()
        if refresh:
            params["refresh"] = "true"

        response = self._send(
            "GET",
            "/api/v1/schema",
            params=params or None,
            timeout=_build_timeout(
                self._settings.schema_timeout_seconds, connect_seconds=3.0
            ),
            request_id=request_id,
        )
        resolved_id = _extract_request_id(response, request_id)
        if response.status_code == 200:
            payload = _parse_json_body(response, request_id=resolved_id)
            return _validate_dto(
                SchemaAPIResponse,
                payload,
                status_code=response.status_code,
                request_id=resolved_id,
            )
        raise _parse_error_response(response, fallback_request_id=request_id)

    def run_query(self, request: QueryAPIRequest) -> QueryAPIResponse:
        """Call ``POST /api/v1/query`` exactly once (never retries automatically)."""
        if not isinstance(request, QueryAPIRequest):
            raise TypeError("request must be a QueryAPIRequest instance.")

        request_id = _generate_client_request_id()
        response = self._send(
            "POST",
            "/api/v1/query",
            json_body=request.model_dump(mode="json", exclude_none=True),
            timeout=_build_timeout(
                self._settings.query_timeout_seconds, connect_seconds=3.0
            ),
            request_id=request_id,
        )
        resolved_id = _extract_request_id(response, request_id)
        if response.status_code == 200:
            payload = _parse_json_body(response, request_id=resolved_id)
            return _validate_dto(
                QueryAPIResponse,
                payload,
                status_code=response.status_code,
                request_id=resolved_id,
            )
        raise _parse_error_response(response, fallback_request_id=request_id)
