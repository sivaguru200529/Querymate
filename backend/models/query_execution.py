"""Pydantic v2 models for Milestone 7 safe query execution and result explanation.

These models define immutable execution requests, typed results, sanitized
error records, and separate natural-language explanation envelopes. They do not
execute SQL, connect to PostgreSQL, or call Gemini.
"""

from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.models.llm import LLMUsageMetadata
from backend.models.nl2sql import NL2SQLResponse
from backend.models.sql_validation import SQLValidationResult

DEFAULT_MASKED_EXPLANATION_COLUMNS: frozenset[str] = frozenset({"email", "phone"})

_MAX_REQUEST_ID_LENGTH = 128
_MAX_IDENTIFIER_LENGTH = 256
_MAX_ERROR_MESSAGE_LENGTH = 500
_MAX_SUMMARY_LENGTH = 4000
_MAX_OBSERVATION_LENGTH = 500


class QueryExecutionStatus(str, Enum):
    """Outcome status for a gated SQL execution attempt."""

    SUCCEEDED = "succeeded"
    EMPTY = "empty"
    REJECTED = "rejected"
    FAILED = "failed"
    TIMED_OUT = "timed_out"
    BUSY = "busy"


class QueryExecutionErrorCode(str, Enum):
    """Machine-readable, sanitized failure codes for query execution."""

    UNVALIDATED_SQL = "UNVALIDATED_SQL"
    NON_GENERATED_RESPONSE = "NON_GENERATED_RESPONSE"
    VALIDATION_MISMATCH = "VALIDATION_MISMATCH"
    INVALID_EXECUTION_REQUEST = "INVALID_EXECUTION_REQUEST"
    READ_ONLY_VIOLATION = "READ_ONLY_VIOLATION"
    PERMISSION_DENIED = "PERMISSION_DENIED"
    QUERY_TIMEOUT = "QUERY_TIMEOUT"
    LOCK_TIMEOUT = "LOCK_TIMEOUT"
    POOL_EXHAUSTED = "POOL_EXHAUSTED"
    DATABASE_UNAVAILABLE = "DATABASE_UNAVAILABLE"
    DATA_ERROR = "DATA_ERROR"
    SCHEMA_MISMATCH = "SCHEMA_MISMATCH"
    CONNECTION_ERROR = "CONNECTION_ERROR"
    INTERNAL_EXECUTION_ERROR = "INTERNAL_EXECUTION_ERROR"


class ResultExplanationStatus(str, Enum):
    """Outcome status for optional LLM-generated result explanations."""

    EXPLAINED = "explained"
    EMPTY_RESULT = "empty_result"
    SKIPPED = "skipped"
    UNAVAILABLE = "unavailable"


def _reject_disallowed_control_chars(value: str, field_name: str) -> None:
    """Reject ASCII control characters except tab, newline, and carriage return."""
    for char in value:
        code = ord(char)
        if (code < 32 and char not in ("\t", "\n", "\r")) or code == 127:
            raise ValueError(f"{field_name} contains disallowed control characters.")


def _require_clean_text(
    value: str,
    field_name: str,
    *,
    max_length: int | None = None,
) -> str:
    """Trim whitespace, reject disallowed control chars, and require non-empty text."""
    _reject_disallowed_control_chars(value, field_name)
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field_name} must not be empty.")
    if max_length is not None and len(cleaned) > max_length:
        raise ValueError(f"{field_name} must not exceed {max_length} characters.")
    return cleaned


def _optional_clean_text(
    value: str | None,
    field_name: str,
    *,
    max_length: int | None = None,
) -> str | None:
    """Normalize optional text, returning None for whitespace-only strings."""
    if value is None:
        return None
    _reject_disallowed_control_chars(value, field_name)
    cleaned = value.strip()
    if not cleaned:
        return None
    if max_length is not None and len(cleaned) > max_length:
        raise ValueError(f"{field_name} must not exceed {max_length} characters.")
    return cleaned


def _dedupe_clean_tuple(
    values: tuple[str, ...],
    field_name: str,
    *,
    max_item_length: int | None = None,
) -> tuple[str, ...]:
    """Validate, trim, and deduplicate a tuple of strings while preserving order."""
    deduped: list[str] = []
    for item in values:
        cleaned = _require_clean_text(item, field_name, max_length=max_item_length)
        if cleaned not in deduped:
            deduped.append(cleaned)
    return tuple(deduped)


def _normalize_cell_value(value: Any) -> Any:
    """Preserve exact Decimal precision as string and normalize nested lists to tuples."""
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, list):
        return tuple(_normalize_cell_value(item) for item in value)
    if isinstance(value, tuple):
        return tuple(_normalize_cell_value(item) for item in value)
    if isinstance(value, dict):
        return {k: _normalize_cell_value(v) for k, v in value.items()}
    return value


class _ImmutableExecutionModel(BaseModel):
    """Base model enforcing field immutability and rejecting unknown attributes."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class QueryColumnMetadata(_ImmutableExecutionModel):
    """Metadata describing a positional result column returned by PostgreSQL."""

    name: str
    data_type: str | None = None

    @field_validator("name")
    @classmethod
    def _validate_name(cls, value: str) -> str:
        return _require_clean_text(value, "name", max_length=_MAX_IDENTIFIER_LENGTH)

    @field_validator("data_type")
    @classmethod
    def _validate_data_type(cls, value: str | None) -> str | None:
        return _optional_clean_text(value, "data_type", max_length=_MAX_IDENTIFIER_LENGTH)


class QueryExecutionErrorInfo(_ImmutableExecutionModel):
    """Sanitized, bounded error record safe for API responses and logs."""

    code: QueryExecutionErrorCode
    message: str

    @field_validator("message")
    @classmethod
    def _validate_message(cls, value: str) -> str:
        return _require_clean_text(value, "message", max_length=_MAX_ERROR_MESSAGE_LENGTH)


class QueryExecutionMetadata(_ImmutableExecutionModel):
    """Operational telemetry describing a completed PostgreSQL query execution."""

    request_id: str
    database_name: str
    schema_name: str
    row_count: int = Field(ge=0)
    truncated: bool
    max_rows: int = Field(ge=1, le=1000)
    timeout_ms: int = Field(ge=100, le=30_000)
    duration_ms: float = Field(ge=0.0)
    executed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    read_only_enforced: bool

    @field_validator("request_id")
    @classmethod
    def _validate_request_id(cls, value: str) -> str:
        return _require_clean_text(value, "request_id", max_length=_MAX_REQUEST_ID_LENGTH)

    @field_validator("database_name")
    @classmethod
    def _validate_database_name(cls, value: str) -> str:
        return _require_clean_text(value, "database_name", max_length=_MAX_IDENTIFIER_LENGTH)

    @field_validator("schema_name")
    @classmethod
    def _validate_schema_name(cls, value: str) -> str:
        return _require_clean_text(value, "schema_name", max_length=_MAX_IDENTIFIER_LENGTH)

    @model_validator(mode="after")
    def _validate_row_bounds(self) -> "QueryExecutionMetadata":
        if self.row_count > self.max_rows:
            raise ValueError("row_count cannot exceed max_rows.")
        if self.truncated and self.row_count == 0:
            raise ValueError("truncated cannot be True when row_count is 0.")
        return self


class QueryExecutionRequest(_ImmutableExecutionModel):
    """Input contract pairing an M5 NL2SQLResponse with its M6 SQLValidationResult."""

    nl2sql_response: NL2SQLResponse
    validation_result: SQLValidationResult
    request_id: str | None = None
    max_rows: int | None = Field(default=None, ge=1, le=1000)
    timeout_ms: int | None = Field(default=None, ge=100, le=30_000)
    include_explanation: bool = False

    @field_validator("request_id")
    @classmethod
    def _validate_request_id(cls, value: str | None) -> str | None:
        return _optional_clean_text(value, "request_id", max_length=_MAX_REQUEST_ID_LENGTH)


class QueryExecutionResult(_ImmutableExecutionModel):
    """Immutable outcome of executing (or rejecting) a validated read-only query.

    Uses positional ``rows`` tuples paired with ``columns`` metadata so duplicate
    column names are preserved accurately without dict-key collisions.
    """

    status: QueryExecutionStatus
    request_id: str
    executed_sql: str | None = None
    columns: tuple[QueryColumnMetadata, ...] = ()
    rows: tuple[tuple[Any, ...], ...] = ()
    metadata: QueryExecutionMetadata | None = None
    error: QueryExecutionErrorInfo | None = None
    warnings: tuple[str, ...] = ()

    @field_validator("request_id")
    @classmethod
    def _validate_request_id(cls, value: str) -> str:
        return _require_clean_text(value, "request_id", max_length=_MAX_REQUEST_ID_LENGTH)

    @field_validator("executed_sql")
    @classmethod
    def _validate_executed_sql(cls, value: str | None) -> str | None:
        return _optional_clean_text(value, "executed_sql")

    @field_validator("rows", mode="before")
    @classmethod
    def _normalize_rows(cls, value: Any) -> Any:
        if not isinstance(value, (list, tuple)):
            return value
        normalized_rows: list[tuple[Any, ...]] = []
        for row in value:
            if not isinstance(row, (list, tuple)):
                return value
            normalized_rows.append(tuple(_normalize_cell_value(cell) for cell in row))
        return tuple(normalized_rows)

    @field_validator("warnings")
    @classmethod
    def _validate_warnings(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _dedupe_clean_tuple(value, "warning", max_item_length=_MAX_ERROR_MESSAGE_LENGTH)

    @model_validator(mode="after")
    def _enforce_result_invariants(self) -> "QueryExecutionResult":
        if self.metadata is not None and self.metadata.request_id != self.request_id:
            raise ValueError("metadata.request_id must match QueryExecutionResult.request_id.")

        if self.columns and self.rows:
            expected_width = len(self.columns)
            for idx, row in enumerate(self.rows):
                if len(row) != expected_width:
                    raise ValueError(
                        f"Row {idx} has {len(row)} value(s), expected {expected_width} "
                        "to match columns metadata."
                    )

        if self.status == QueryExecutionStatus.SUCCEEDED:
            if self.error is not None:
                raise ValueError("error must be None when status is 'succeeded'.")
            if self.metadata is None:
                raise ValueError("metadata is required when status is 'succeeded'.")
            if not self.executed_sql:
                raise ValueError("executed_sql is required when status is 'succeeded'.")
            if self.metadata.row_count < 1:
                raise ValueError("metadata.row_count must be >= 1 when status is 'succeeded'.")
            if len(self.rows) != self.metadata.row_count:
                raise ValueError("len(rows) must equal metadata.row_count.")
        elif self.status == QueryExecutionStatus.EMPTY:
            if self.error is not None:
                raise ValueError("error must be None when status is 'empty'.")
            if self.metadata is None:
                raise ValueError("metadata is required when status is 'empty'.")
            if not self.executed_sql:
                raise ValueError("executed_sql is required when status is 'empty'.")
            if self.metadata.row_count != 0 or self.rows:
                raise ValueError("EMPTY result must contain zero rows and row_count=0.")
            if self.metadata.truncated:
                raise ValueError("EMPTY result cannot be marked truncated.")
        else:
            if self.error is None:
                raise ValueError(
                    f"error is required when status is '{self.status.value}'."
                )
            if self.rows:
                raise ValueError(
                    f"rows must be empty when status is '{self.status.value}'."
                )
            if self.status in (QueryExecutionStatus.REJECTED, QueryExecutionStatus.BUSY):
                if self.executed_sql is not None:
                    raise ValueError(
                        f"executed_sql must be None when status is '{self.status.value}'."
                    )

        return self


class ResultExplanation(_ImmutableExecutionModel):
    """Separate immutable envelope for optional Gemini-generated result explanations.

    Kept decoupled from ``QueryExecutionResult`` so LLM failures never discard
    or invalidate already-retrieved PostgreSQL query results.
    """

    status: ResultExplanationStatus
    request_id: str
    summary: str | None = None
    key_observations: tuple[str, ...] = ()
    rows_provided_to_llm: int = Field(default=0, ge=0)
    was_truncated_for_llm: bool = False
    masked_columns: tuple[str, ...] = ()
    model: str | None = None
    usage_metadata: LLMUsageMetadata | None = None
    error_message: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @field_validator("request_id")
    @classmethod
    def _validate_request_id(cls, value: str) -> str:
        return _require_clean_text(value, "request_id", max_length=_MAX_REQUEST_ID_LENGTH)

    @field_validator("summary")
    @classmethod
    def _validate_summary(cls, value: str | None) -> str | None:
        return _optional_clean_text(value, "summary", max_length=_MAX_SUMMARY_LENGTH)

    @field_validator("key_observations")
    @classmethod
    def _validate_key_observations(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _dedupe_clean_tuple(
            value, "key_observation", max_item_length=_MAX_OBSERVATION_LENGTH
        )

    @field_validator("masked_columns")
    @classmethod
    def _validate_masked_columns(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _dedupe_clean_tuple(
            value, "masked_column", max_item_length=_MAX_IDENTIFIER_LENGTH
        )

    @field_validator("model")
    @classmethod
    def _validate_model(cls, value: str | None) -> str | None:
        return _optional_clean_text(value, "model", max_length=_MAX_IDENTIFIER_LENGTH)

    @field_validator("error_message")
    @classmethod
    def _validate_error_message(cls, value: str | None) -> str | None:
        return _optional_clean_text(
            value, "error_message", max_length=_MAX_ERROR_MESSAGE_LENGTH
        )

    @model_validator(mode="after")
    def _enforce_explanation_invariants(self) -> "ResultExplanation":
        if self.status == ResultExplanationStatus.EXPLAINED:
            if not self.summary:
                raise ValueError("summary is required when status is 'explained'.")
            if self.error_message is not None:
                raise ValueError("error_message must be None when status is 'explained'.")
        elif self.status == ResultExplanationStatus.EMPTY_RESULT:
            if not self.summary:
                raise ValueError("summary is required when status is 'empty_result'.")
            if self.rows_provided_to_llm != 0:
                raise ValueError(
                    "rows_provided_to_llm must be 0 when status is 'empty_result'."
                )
            if self.error_message is not None:
                raise ValueError(
                    "error_message must be None when status is 'empty_result'."
                )
        elif self.status == ResultExplanationStatus.SKIPPED:
            if self.rows_provided_to_llm != 0:
                raise ValueError(
                    "rows_provided_to_llm must be 0 when status is 'skipped'."
                )
            if self.error_message is not None:
                raise ValueError(
                    "error_message must be None when status is 'skipped'."
                )
        elif self.status == ResultExplanationStatus.UNAVAILABLE:
            if not self.error_message:
                raise ValueError(
                    "error_message is required when status is 'unavailable'."
                )
            if self.summary is not None:
                raise ValueError(
                    "summary must be None when status is 'unavailable'."
                )

        return self
