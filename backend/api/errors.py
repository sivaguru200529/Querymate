"""Centralized, credential-safe error handling for the QueryMate FastAPI layer.

All HTTP error responses use the standardized ``ErrorAPIResponse`` envelope,
attach ``X-Request-ID``, sanitize credentials/URLs/API keys, omit stack traces,
and never echo raw rejected or unvalidated SQL back to callers.
"""

from collections.abc import Sequence
import logging
import uuid

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from backend.database import DatabaseConnectionError, extract_secret_values
from backend.metadata_database import MetadataDatabaseUnavailableError
from backend.models.api import (
    APIErrorCode,
    APIErrorDetail,
    APIValidationIssueSummary,
    ErrorAPIResponse,
)
from backend.models.query_execution import (
    QueryExecutionErrorCode,
    QueryExecutionResult,
    QueryExecutionStatus,
)
from backend.models.sql_validation import SQLValidationResult
from backend.repositories.metadata_repository import (
    DuplicateHistoryRequestError,
    DuplicateSavedQueryNameError,
    MetadataRecordNotFoundError,
    MetadataRepositoryError,
    SavedQueryVersionConflictError,
)
from backend.services.gemini_service import (
    LLMAuthenticationError,
    LLMConfigurationError,
    LLMInvalidRequestError,
    LLMProviderError,
    LLMRateLimitError,
    LLMResponseError,
    LLMServiceError,
    LLMTimeoutError,
    sanitize_llm_error_message,
)
from backend.services.nl2sql_service import (
    NL2SQLError,
    NL2SQLInputError,
    NL2SQLResponseError,
)
from backend.services.query_executor import QueryExecutionInputError
from backend.services.result_explainer import ResultExplanationInputError
from backend.services.sql_validator import SQLValidationError

logger = logging.getLogger("querymate.api.errors")

DEFAULT_REQUEST_ID_HEADER = "X-Request-ID"
_MAX_REQUEST_ID_LENGTH = 128
_MAX_ERROR_MESSAGE_LENGTH = 500
_MAX_VALIDATION_ISSUES = 20

_GENERIC_INTERNAL_ERROR = "An unexpected internal server error occurred."
_GENERIC_DB_UNAVAILABLE = "Database service is currently unavailable."
_GENERIC_METADATA_DB_UNAVAILABLE = (
    "Query history and saved queries persistence is currently unavailable."
)
_GENERIC_NOT_FOUND = "The requested record was not found."
_GENERIC_DUPLICATE_NAME = (
    "A saved query with this name already exists in this workspace."
)
_GENERIC_VERSION_CONFLICT = (
    "Saved query was modified by another request. Refresh and retry."
)
_GENERIC_DUPLICATE_HISTORY = (
    "A query history record with this request ID already exists."
)
_GENERIC_LLM_UNAVAILABLE = "LLM service is currently unavailable."
_GENERIC_LLM_INVALID_REQUEST = "The AI service rejected the request as invalid."
_GENERIC_LLM_RATE_LIMITED = "LLM rate limit exceeded. Please retry shortly."
_GENERIC_LLM_TIMEOUT = "LLM request timed out. Please try again."
_GENERIC_LLM_UPSTREAM_ERROR = (
    "LLM service returned an invalid or unavailable response."
)
_GENERIC_VALIDATION_FAILED = (
    "Generated SQL did not pass read-only schema validation."
)
_GENERIC_REQUEST_VALIDATION_FAILED = "Request payload or parameters are invalid."

_EXECUTION_STATUS_MAP: dict[QueryExecutionStatus, tuple[int, APIErrorCode, str]] = {
    QueryExecutionStatus.REJECTED: (
        422,
        APIErrorCode.EXECUTION_REJECTED,
        "Query execution was rejected by security validation checks.",
    ),
    QueryExecutionStatus.BUSY: (
        429,
        APIErrorCode.EXECUTOR_BUSY,
        "Query execution capacity is currently busy. Please retry shortly.",
    ),
    QueryExecutionStatus.TIMED_OUT: (
        504,
        APIErrorCode.QUERY_TIMEOUT,
        "Query execution exceeded the configured timeout.",
    ),
    QueryExecutionStatus.FAILED: (
        500,
        APIErrorCode.EXECUTION_FAILED,
        "Query execution failed safely.",
    ),
}


def resolve_request_id(request: Request | None = None) -> str:
    """Return a clean request ID from request state or generate a new safe ID."""
    if request is not None:
        state_id = getattr(getattr(request, "state", None), "request_id", None)
        if isinstance(state_id, str):
            cleaned = state_id.strip()
            if (
                cleaned
                and len(cleaned) <= _MAX_REQUEST_ID_LENGTH
                and all(32 <= ord(ch) < 127 for ch in cleaned)
            ):
                return cleaned
    return f"req_{uuid.uuid4().hex}"


def sanitize_api_error_message(
    message: str | Exception | None,
    *,
    fallback: str,
    secret_values: Sequence[str] | None = None,
) -> str:
    """Scrub credentials, URLs, API keys, and control chars from API error messages."""
    raw = str(message) if message is not None else ""
    if not raw.strip():
        return fallback

    secrets = list(secret_values or ())
    try:
        secrets.extend(extract_secret_values())
    except Exception:
        # Never allow settings inspection failures to block safe error handling.
        pass

    scrubbed = sanitize_llm_error_message(RuntimeError(raw), secrets)
    normalized = " ".join(
        "".join(
            ch if (ord(ch) >= 32 and ord(ch) != 127) else " "
            for ch in scrubbed
        ).split()
    )
    if not normalized:
        return fallback
    if len(normalized) > _MAX_ERROR_MESSAGE_LENGTH:
        return normalized[: _MAX_ERROR_MESSAGE_LENGTH - 3].rstrip() + "..."
    return normalized


def build_error_response(
    status_code: int,
    code: APIErrorCode,
    message: str,
    *,
    request_id: str,
    issues: tuple[APIValidationIssueSummary, ...] = (),
    secret_values: Sequence[str] | None = None,
) -> JSONResponse:
    """Construct a standardized, sanitized ``JSONResponse`` error envelope."""
    safe_message = sanitize_api_error_message(
        message,
        fallback=_GENERIC_INTERNAL_ERROR,
        secret_values=secret_values,
    )
    payload = ErrorAPIResponse(
        error=APIErrorDetail(
            code=code,
            message=safe_message,
            request_id=request_id,
            issues=issues[:_MAX_VALIDATION_ISSUES],
        )
    )
    return JSONResponse(
        status_code=status_code,
        content=payload.model_dump(mode="json"),
        headers={DEFAULT_REQUEST_ID_HEADER: request_id},
    )


def build_validation_error_response(
    result: SQLValidationResult,
    *,
    request_id: str,
) -> JSONResponse:
    """Return a sanitized ``422`` error response for failed M6 SQL validation.

    Never includes ``original_sql``, ``normalized_sql``, or raw issue details
    that could expose unvalidated SQL fragments.
    """
    if result.is_valid and result.is_read_only_ast and result.is_schema_validated:
        raise ValueError(
            "build_validation_error_response cannot be called for a valid result."
        )

    safe_issues = tuple(
        APIValidationIssueSummary(
            code=issue.code,
            severity=issue.severity,
            message=sanitize_api_error_message(
                issue.message,
                fallback=_GENERIC_VALIDATION_FAILED,
            ),
        )
        for issue in result.issues[:_MAX_VALIDATION_ISSUES]
    )
    return build_error_response(
        422,
        APIErrorCode.SQL_VALIDATION_FAILED,
        _GENERIC_VALIDATION_FAILED,
        request_id=request_id,
        issues=safe_issues,
    )


def build_execution_error_response(
    result: QueryExecutionResult,
    *,
    request_id: str,
) -> JSONResponse:
    """Return a sanitized error response for non-successful M7 execution outcomes.

    Never echoes ``executed_sql`` back to API callers.
    """
    mapping = _EXECUTION_STATUS_MAP.get(result.status)
    if mapping is None:
        raise ValueError(
            "build_execution_error_response does not accept status "
            f"'{result.status.value}'."
        )
    status_code, error_code, fallback_message = mapping
    if (
        result.status == QueryExecutionStatus.FAILED
        and result.error is not None
        and result.error.code == QueryExecutionErrorCode.DATABASE_UNAVAILABLE
    ):
        status_code = 503
        error_code = APIErrorCode.DATABASE_UNAVAILABLE
        fallback_message = _GENERIC_DB_UNAVAILABLE
    raw_message = result.error.message if result.error is not None else fallback_message
    return build_error_response(
        status_code,
        error_code,
        raw_message,
        request_id=request_id,
    )


def resolve_exception_mapping(exc: Exception) -> tuple[int, APIErrorCode, str]:
    """Map known QueryMate exceptions to ``(http_status, error_code, safe_message)``."""
    if isinstance(exc, LLMInvalidRequestError):
        return (400, APIErrorCode.INVALID_INPUT, _GENERIC_LLM_INVALID_REQUEST)
    if isinstance(
        exc,
        (
            NL2SQLInputError,
            SQLValidationError,
            QueryExecutionInputError,
            ResultExplanationInputError,
        ),
    ):
        return (
            400,
            APIErrorCode.INVALID_INPUT,
            sanitize_api_error_message(exc, fallback="Invalid request input."),
        )
    if isinstance(exc, LLMRateLimitError):
        return (429, APIErrorCode.LLM_RATE_LIMITED, _GENERIC_LLM_RATE_LIMITED)
    if isinstance(exc, LLMTimeoutError):
        return (504, APIErrorCode.LLM_TIMEOUT, _GENERIC_LLM_TIMEOUT)
    if isinstance(exc, (LLMConfigurationError, LLMAuthenticationError)):
        return (503, APIErrorCode.LLM_UNAVAILABLE, _GENERIC_LLM_UNAVAILABLE)
    if isinstance(exc, (LLMProviderError, LLMResponseError, NL2SQLResponseError)):
        return (502, APIErrorCode.LLM_UPSTREAM_ERROR, _GENERIC_LLM_UPSTREAM_ERROR)
    if isinstance(exc, DatabaseConnectionError):
        return (503, APIErrorCode.DATABASE_UNAVAILABLE, _GENERIC_DB_UNAVAILABLE)
    if isinstance(exc, MetadataDatabaseUnavailableError):
        return (
            503,
            APIErrorCode.METADATA_DB_UNAVAILABLE,
            _GENERIC_METADATA_DB_UNAVAILABLE,
        )
    if isinstance(exc, MetadataRecordNotFoundError):
        return (404, APIErrorCode.NOT_FOUND, _GENERIC_NOT_FOUND)
    if isinstance(exc, DuplicateSavedQueryNameError):
        return (409, APIErrorCode.CONFLICT, _GENERIC_DUPLICATE_NAME)
    if isinstance(exc, SavedQueryVersionConflictError):
        return (409, APIErrorCode.CONFLICT, _GENERIC_VERSION_CONFLICT)
    if isinstance(exc, DuplicateHistoryRequestError):
        return (409, APIErrorCode.CONFLICT, _GENERIC_DUPLICATE_HISTORY)
    if isinstance(exc, MetadataRepositoryError):
        return (500, APIErrorCode.INTERNAL_SERVER_ERROR, _GENERIC_INTERNAL_ERROR)
    return (500, APIErrorCode.INTERNAL_SERVER_ERROR, _GENERIC_INTERNAL_ERROR)


def _format_request_validation_message(exc: RequestValidationError) -> str:
    """Summarize FastAPI validation errors without echoing raw input values."""
    parts: list[str] = []
    for err in exc.errors()[:5]:
        loc = ".".join(str(segment) for segment in err.get("loc", ()) if segment != "body")
        msg = str(err.get("msg", "Invalid value"))
        if loc:
            parts.append(f"{loc}: {msg}")
        else:
            parts.append(msg)
    if not parts:
        return _GENERIC_REQUEST_VALIDATION_FAILED
    return f"{_GENERIC_REQUEST_VALIDATION_FAILED} ({'; '.join(parts)})"


def register_exception_handlers(app: FastAPI) -> None:
    """Register centralized, sanitized exception handlers on a FastAPI app."""

    @app.exception_handler(RequestValidationError)
    async def _handle_request_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        request_id = resolve_request_id(request)
        return build_error_response(
            422,
            APIErrorCode.INVALID_REQUEST,
            _format_request_validation_message(exc),
            request_id=request_id,
        )

    @app.exception_handler(StarletteHTTPException)
    async def _handle_http_exception(
        request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        request_id = resolve_request_id(request)
        code = (
            APIErrorCode.INVALID_REQUEST
            if 400 <= exc.status_code < 500
            else APIErrorCode.INTERNAL_SERVER_ERROR
        )
        detail = exc.detail if isinstance(exc.detail, str) else "HTTP error."
        return build_error_response(
            exc.status_code,
            code,
            detail,
            request_id=request_id,
        )

    @app.exception_handler(DatabaseConnectionError)
    @app.exception_handler(MetadataDatabaseUnavailableError)
    @app.exception_handler(MetadataRepositoryError)
    @app.exception_handler(LLMServiceError)
    @app.exception_handler(NL2SQLError)
    @app.exception_handler(SQLValidationError)
    @app.exception_handler(QueryExecutionInputError)
    @app.exception_handler(ResultExplanationInputError)
    async def _handle_domain_exception(
        request: Request, exc: Exception
    ) -> JSONResponse:
        request_id = resolve_request_id(request)
        status_code, error_code, safe_message = resolve_exception_mapping(exc)
        return build_error_response(
            status_code,
            error_code,
            safe_message,
            request_id=request_id,
        )

    @app.exception_handler(Exception)
    async def _handle_unexpected_exception(
        request: Request, exc: Exception
    ) -> JSONResponse:
        request_id = resolve_request_id(request)
        status_code, error_code, safe_message = resolve_exception_mapping(exc)
        # Log safe structured context only (never raw exception text, secrets,
        # query strings, SQL, or stack frames that may contain sensitive locals).
        logger.error(
            "Unhandled internal server error (request_id=%s, error_type=%s, method=%s, path=%s, status=%s)",
            request_id,
            type(exc).__name__,
            request.method,
            request.url.path,
            status_code,
            extra={
                "request_id": request_id,
                "error_type": type(exc).__name__,
                "http_method": request.method,
                "path": request.url.path,
                "status_code": status_code,
            },
        )
        return build_error_response(
            status_code,
            error_code,
            safe_message,
            request_id=request_id,
        )
