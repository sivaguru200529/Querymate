"""Pydantic v2 request, response, and error models for the QueryMate FastAPI layer.

All models are frozen with ``extra="forbid"`` and preserve existing M1-M7
service contracts without duplicating SQL generation, validation, or execution
logic.

Security guarantees enforced at the model boundary:
- Schema responses expose sanitized structural metadata only (no column default
  expressions, comments, or indexes).
- API execution payloads mask default PII columns (``email``, ``phone``) and any
  caller-specified ``additional_masked_columns`` case-insensitively with
  ``[REDACTED]``, preserving duplicate-column positional handling without
  mutating the source ``QueryExecutionResult``.
- SQL validation error envelopes omit raw rejected/unvalidated SQL and validator
  detail fragments.
"""

from collections.abc import Collection
from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.models.nl2sql import NL2SQLRequest
from backend.models.query_execution import (
    DEFAULT_MASKED_EXPLANATION_COLUMNS,
    QueryColumnMetadata,
    QueryExecutionMetadata,
    QueryExecutionResult,
    QueryExecutionStatus,
    ResultExplanation,
)
from backend.models.schema import DatabaseSchema, RelationshipType
from backend.models.sql_validation import (
    SQLValidationCode,
    SQLValidationResult,
    SQLValidationSeverity,
)

REDACTED_MARKER = "[REDACTED]"
DEFAULT_API_MASKED_COLUMNS: frozenset[str] = DEFAULT_MASKED_EXPLANATION_COLUMNS

HealthStatus = Literal["ok", "degraded", "unavailable"]
DatabaseHealthStatus = Literal["ok", "unavailable"]

_MIN_QUESTION_LENGTH = 3
_MAX_QUESTION_LENGTH = 2000
_MAX_BUSINESS_CONTEXT_LENGTH = 2000
_MAX_SCHEMA_NAME_LENGTH = 128
_MAX_REQUEST_ID_LENGTH = 128
_MAX_IDENTIFIER_LENGTH = 256
_MAX_ADDITIONAL_MASKED_COLUMNS = 50
_MAX_ERROR_MESSAGE_LENGTH = 500
_MAX_ASSUMPTION_LENGTH = 500
_MAX_WARNING_LENGTH = 500


class APIQueryStatus(str, Enum):
    """Top-level outcome status for ``POST /api/v1/query`` responses."""

    SUCCEEDED = "succeeded"
    EMPTY = "empty"
    AMBIGUOUS = "ambiguous"
    UNSUPPORTED = "unsupported"
    INSUFFICIENT_SCHEMA = "insufficient_schema"


class APIErrorCode(str, Enum):
    """Machine-readable error codes returned by the QueryMate HTTP API."""

    INVALID_REQUEST = "INVALID_REQUEST"
    INVALID_INPUT = "INVALID_INPUT"
    UNAUTHORIZED = "UNAUTHORIZED"
    PAYLOAD_TOO_LARGE = "PAYLOAD_TOO_LARGE"
    RATE_LIMITED = "RATE_LIMITED"
    SQL_VALIDATION_FAILED = "SQL_VALIDATION_FAILED"
    EXECUTION_REJECTED = "EXECUTION_REJECTED"
    EXECUTOR_BUSY = "EXECUTOR_BUSY"
    QUERY_TIMEOUT = "QUERY_TIMEOUT"
    LLM_RATE_LIMITED = "LLM_RATE_LIMITED"
    LLM_TIMEOUT = "LLM_TIMEOUT"
    LLM_UNAVAILABLE = "LLM_UNAVAILABLE"
    LLM_UPSTREAM_ERROR = "LLM_UPSTREAM_ERROR"
    DATABASE_UNAVAILABLE = "DATABASE_UNAVAILABLE"
    METADATA_DB_UNAVAILABLE = "METADATA_DB_UNAVAILABLE"
    NOT_FOUND = "NOT_FOUND"
    CONFLICT = "CONFLICT"
    EXECUTION_FAILED = "EXECUTION_FAILED"
    INTERNAL_SERVER_ERROR = "INTERNAL_SERVER_ERROR"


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
    min_length: int | None = None,
    max_length: int | None = None,
) -> str:
    """Trim whitespace, reject disallowed control chars, and enforce length bounds."""
    _reject_disallowed_control_chars(value, field_name)
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field_name} must not be empty.")
    if min_length is not None and len(cleaned) < min_length:
        raise ValueError(f"{field_name} must be at least {min_length} characters long.")
    if max_length is not None and len(cleaned) > max_length:
        raise ValueError(f"{field_name} must not exceed {max_length} characters.")
    return cleaned


def _optional_clean_text(
    value: str | None,
    field_name: str,
    *,
    max_length: int | None = None,
) -> str | None:
    """Normalize optional text, collapsing whitespace-only strings to None."""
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
    max_items: int | None = None,
    max_item_length: int | None = None,
) -> tuple[str, ...]:
    """Trim, validate, and deduplicate a tuple of strings while preserving order."""
    deduped: list[str] = []
    for item in values:
        cleaned = _require_clean_text(item, field_name, max_length=max_item_length)
        if cleaned not in deduped:
            deduped.append(cleaned)
    if max_items is not None and len(deduped) > max_items:
        raise ValueError(f"{field_name} must not contain more than {max_items} items.")
    return tuple(deduped)


def _normalize_cell_value(value: Any) -> Any:
    """Preserve exact Decimal precision as strings and freeze nested sequences."""
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, list):
        return tuple(_normalize_cell_value(item) for item in value)
    if isinstance(value, tuple):
        return tuple(_normalize_cell_value(item) for item in value)
    if isinstance(value, dict):
        return {k: _normalize_cell_value(v) for k, v in value.items()}
    return value


def _build_mask_lookup(
    additional_masked_columns: Collection[str] | None = None,
) -> frozenset[str]:
    """Build a lowercase column-name lookup set combining default and opt-in PII columns."""
    lookup = {col.strip().lower() for col in DEFAULT_API_MASKED_COLUMNS}
    if additional_masked_columns:
        for col in additional_masked_columns:
            if isinstance(col, str):
                cleaned = col.strip().lower()
                if cleaned:
                    lookup.add(cleaned)
    return frozenset(lookup)


class _ImmutableAPIModel(BaseModel):
    """Base model enforcing field immutability and rejecting unknown attributes."""

    model_config = ConfigDict(frozen=True, extra="forbid")


# ---------------------------------------------------------------------------
# Health models
# ---------------------------------------------------------------------------


class LiveHealthAPIResponse(_ImmutableAPIModel):
    """Lightweight response for ``GET /health/live`` (no database probe)."""

    status: Literal["ok"] = "ok"


class DatabaseHealthSummary(_ImmutableAPIModel):
    """Sanitized PostgreSQL readiness summary (omits host, port, credentials, version)."""

    status: DatabaseHealthStatus
    database: str | None = None
    error: str | None = None

    @field_validator("database")
    @classmethod
    def _validate_database(cls, value: str | None) -> str | None:
        return _optional_clean_text(value, "database", max_length=_MAX_IDENTIFIER_LENGTH)

    @field_validator("error")
    @classmethod
    def _validate_error(cls, value: str | None) -> str | None:
        return _optional_clean_text(value, "error", max_length=_MAX_ERROR_MESSAGE_LENGTH)

    @model_validator(mode="after")
    def _validate_health_state(self) -> "DatabaseHealthSummary":
        if self.status == "ok" and self.error is not None:
            raise ValueError("error must be None when database status is 'ok'.")
        if self.status == "unavailable" and self.error is None:
            raise ValueError("error is required when database status is 'unavailable'.")
        return self


class LLMHealthSummary(_ImmutableAPIModel):
    """Redacted Gemini configuration summary safe for readiness responses."""

    model: str
    api_key_configured: bool
    timeout_seconds: float = Field(gt=0.0, le=300.0)
    max_output_tokens: int = Field(ge=1, le=65536)
    max_attempts: int = Field(ge=1, le=6)
    temperature: float = Field(ge=0.0, le=2.0)

    @field_validator("model")
    @classmethod
    def _validate_model(cls, value: str) -> str:
        return _require_clean_text(value, "model", max_length=_MAX_IDENTIFIER_LENGTH)


class HealthAPIResponse(_ImmutableAPIModel):
    """Readiness response for ``GET /health``."""

    status: HealthStatus
    database: DatabaseHealthSummary
    llm: LLMHealthSummary
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


# ---------------------------------------------------------------------------
# Sanitized schema models (excludes defaults, comments, and indexes)
# ---------------------------------------------------------------------------


class SchemaColumnAPI(_ImmutableAPIModel):
    """Sanitized column metadata exposed by ``GET /api/v1/schema``."""

    name: str
    data_type: str
    nullable: bool
    is_primary_key: bool = False
    is_unique: bool = False

    @field_validator("name")
    @classmethod
    def _validate_name(cls, value: str) -> str:
        return _require_clean_text(value, "name", max_length=_MAX_IDENTIFIER_LENGTH)

    @field_validator("data_type")
    @classmethod
    def _validate_data_type(cls, value: str) -> str:
        return _require_clean_text(value, "data_type", max_length=_MAX_IDENTIFIER_LENGTH)


class SchemaForeignKeyAPI(_ImmutableAPIModel):
    """Sanitized foreign-key metadata exposed by ``GET /api/v1/schema``."""

    constraint_name: str | None = None
    constrained_columns: tuple[str, ...]
    referred_schema: str | None = None
    referred_table: str
    referred_columns: tuple[str, ...]
    on_delete: str | None = None
    on_update: str | None = None

    @field_validator("referred_table")
    @classmethod
    def _validate_referred_table(cls, value: str) -> str:
        return _require_clean_text(
            value, "referred_table", max_length=_MAX_IDENTIFIER_LENGTH
        )

    @model_validator(mode="after")
    def _validate_arity(self) -> "SchemaForeignKeyAPI":
        if not self.constrained_columns or not self.referred_columns:
            raise ValueError("Foreign-key column tuples must not be empty.")
        if len(self.constrained_columns) != len(self.referred_columns):
            raise ValueError(
                "constrained_columns and referred_columns must have the same length."
            )
        return self


class SchemaUniqueConstraintAPI(_ImmutableAPIModel):
    """Sanitized unique constraint metadata exposed by ``GET /api/v1/schema``."""

    constraint_name: str | None = None
    columns: tuple[str, ...]

    @field_validator("columns")
    @classmethod
    def _validate_columns(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if not value:
            raise ValueError("columns must contain at least one column.")
        return _dedupe_clean_tuple(
            value, "unique constraint column", max_item_length=_MAX_IDENTIFIER_LENGTH
        )


class SchemaCheckConstraintAPI(_ImmutableAPIModel):
    """Sanitized check constraint metadata exposed by ``GET /api/v1/schema``."""

    constraint_name: str | None = None
    sqltext: str

    @field_validator("sqltext")
    @classmethod
    def _validate_sqltext(cls, value: str) -> str:
        return _require_clean_text(value, "sqltext")


class SchemaRelationshipAPI(_ImmutableAPIModel):
    """Sanitized relationship metadata exposed by ``GET /api/v1/schema``."""

    from_table: str
    from_columns: tuple[str, ...]
    to_table: str
    to_columns: tuple[str, ...]
    relationship_type: RelationshipType
    constraint_name: str | None = None


class SchemaTableAPI(_ImmutableAPIModel):
    """Sanitized table metadata omitting defaults, comments, and indexes."""

    schema_name: str
    table_name: str
    columns: tuple[SchemaColumnAPI, ...] = ()
    primary_key: tuple[str, ...] = ()
    primary_key_name: str | None = None
    foreign_keys: tuple[SchemaForeignKeyAPI, ...] = ()
    unique_constraints: tuple[SchemaUniqueConstraintAPI, ...] = ()
    check_constraints: tuple[SchemaCheckConstraintAPI, ...] = ()


class SchemaAPIResponse(_ImmutableAPIModel):
    """Sanitized structural schema response for ``GET /api/v1/schema``."""

    database_name: str
    schema_name: str
    dialect: str = "postgresql"
    table_count: int = Field(ge=0)
    tables: tuple[SchemaTableAPI, ...] = ()
    relationships: tuple[SchemaRelationshipAPI, ...] = ()
    introspected_at: datetime

    @field_validator("database_name")
    @classmethod
    def _validate_database_name(cls, value: str) -> str:
        return _require_clean_text(
            value, "database_name", max_length=_MAX_IDENTIFIER_LENGTH
        )

    @field_validator("schema_name")
    @classmethod
    def _validate_schema_name(cls, value: str) -> str:
        return _require_clean_text(
            value, "schema_name", max_length=_MAX_SCHEMA_NAME_LENGTH
        )

    @model_validator(mode="after")
    def _validate_table_count(self) -> "SchemaAPIResponse":
        if self.table_count != len(self.tables):
            raise ValueError("table_count must equal len(tables).")
        return self

    @classmethod
    def from_database_schema(cls, schema: DatabaseSchema) -> "SchemaAPIResponse":
        """Project an M3 ``DatabaseSchema`` into sanitized API metadata."""
        api_tables = tuple(
            SchemaTableAPI(
                schema_name=table.schema_name,
                table_name=table.table_name,
                columns=tuple(
                    SchemaColumnAPI(
                        name=col.name,
                        data_type=col.data_type,
                        nullable=col.nullable,
                        is_primary_key=col.is_primary_key,
                        is_unique=col.is_unique,
                    )
                    for col in table.columns
                ),
                primary_key=table.primary_key,
                primary_key_name=table.primary_key_name,
                foreign_keys=tuple(
                    SchemaForeignKeyAPI(
                        constraint_name=fk.constraint_name,
                        constrained_columns=fk.constrained_columns,
                        referred_schema=fk.referred_schema,
                        referred_table=fk.referred_table,
                        referred_columns=fk.referred_columns,
                        on_delete=fk.on_delete,
                        on_update=fk.on_update,
                    )
                    for fk in table.foreign_keys
                ),
                unique_constraints=tuple(
                    SchemaUniqueConstraintAPI(
                        constraint_name=uq.constraint_name,
                        columns=uq.columns,
                    )
                    for uq in table.unique_constraints
                ),
                check_constraints=tuple(
                    SchemaCheckConstraintAPI(
                        constraint_name=chk.constraint_name,
                        sqltext=chk.sqltext,
                    )
                    for chk in table.check_constraints
                ),
            )
            for table in schema.tables.values()
        )
        api_relationships = tuple(
            SchemaRelationshipAPI(
                from_table=rel.from_table,
                from_columns=rel.from_columns,
                to_table=rel.to_table,
                to_columns=rel.to_columns,
                relationship_type=rel.relationship_type,
                constraint_name=rel.constraint_name,
            )
            for rel in schema.relationships
        )
        return cls(
            database_name=schema.database_name,
            schema_name=schema.schema_name,
            dialect=schema.dialect,
            table_count=len(api_tables),
            tables=api_tables,
            relationships=api_relationships,
            introspected_at=schema.introspected_at,
        )


# ---------------------------------------------------------------------------
# Query request and response models
# ---------------------------------------------------------------------------


class QueryAPIRequest(_ImmutableAPIModel):
    """Validated request body for ``POST /api/v1/query``.

    Does not accept client-supplied SQL, validation results, or concurrency
    overrides.
    """

    question: str
    business_context: str | None = None
    schema_name: str | None = None
    force_schema_refresh: bool = False
    max_rows: int | None = Field(default=None, ge=1, le=1000)
    timeout_ms: int | None = Field(default=None, ge=100, le=30_000)
    include_explanation: bool = True
    additional_masked_columns: tuple[str, ...] = ()

    @field_validator("question")
    @classmethod
    def _validate_question(cls, value: str) -> str:
        cleaned = _require_clean_text(
            value,
            "question",
            min_length=_MIN_QUESTION_LENGTH,
            max_length=_MAX_QUESTION_LENGTH,
        )
        if not any(char.isalnum() for char in cleaned):
            raise ValueError("question must contain alphanumeric content.")
        return cleaned

    @field_validator("business_context")
    @classmethod
    def _validate_business_context(cls, value: str | None) -> str | None:
        return _optional_clean_text(
            value, "business_context", max_length=_MAX_BUSINESS_CONTEXT_LENGTH
        )

    @field_validator("schema_name")
    @classmethod
    def _validate_schema_name(cls, value: str | None) -> str | None:
        return _optional_clean_text(
            value, "schema_name", max_length=_MAX_SCHEMA_NAME_LENGTH
        )

    @field_validator("additional_masked_columns")
    @classmethod
    def _validate_additional_masked_columns(
        cls, value: tuple[str, ...]
    ) -> tuple[str, ...]:
        return _dedupe_clean_tuple(
            value,
            "additional_masked_columns item",
            max_items=_MAX_ADDITIONAL_MASKED_COLUMNS,
            max_item_length=_MAX_IDENTIFIER_LENGTH,
        )

    def to_nl2sql_request(
        self,
        *,
        force_schema_refresh: bool | None = None,
    ) -> NL2SQLRequest:
        """Convert to an M5 ``NL2SQLRequest`` reusing validated fields."""
        refresh = (
            self.force_schema_refresh
            if force_schema_refresh is None
            else force_schema_refresh
        )
        return NL2SQLRequest(
            question=self.question,
            schema_name=self.schema_name,
            force_schema_refresh=refresh,
            business_context=self.business_context,
        )


class APIValidationSummary(_ImmutableAPIModel):
    """Summary of a passing M6 validation result (omits raw ``original_sql``)."""

    is_valid: bool
    is_read_only_ast: bool
    is_schema_validated: bool
    referenced_tables: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()

    @field_validator("referenced_tables")
    @classmethod
    def _validate_referenced_tables(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _dedupe_clean_tuple(
            value, "referenced_table", max_item_length=_MAX_IDENTIFIER_LENGTH
        )

    @field_validator("warnings")
    @classmethod
    def _validate_warnings(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _dedupe_clean_tuple(
            value, "warning", max_item_length=_MAX_WARNING_LENGTH
        )

    @model_validator(mode="after")
    def _validate_flags(self) -> "APIValidationSummary":
        if self.is_valid and not (self.is_read_only_ast and self.is_schema_validated):
            raise ValueError(
                "is_valid=True requires both is_read_only_ast=True and "
                "is_schema_validated=True."
            )
        return self

    @classmethod
    def from_validation_result(
        cls, result: SQLValidationResult
    ) -> "APIValidationSummary":
        """Build a summary from a fully validated M6 ``SQLValidationResult``."""
        if not (
            result.is_valid
            and result.is_read_only_ast
            and result.is_schema_validated
        ):
            raise ValueError(
                "APIValidationSummary requires a fully validated SQLValidationResult."
            )
        return cls(
            is_valid=True,
            is_read_only_ast=True,
            is_schema_validated=True,
            referenced_tables=result.referenced_tables,
            warnings=result.warnings,
        )


class APIExecutionPayload(_ImmutableAPIModel):
    """PII-masked execution payload for successful/empty API query responses.

    Preserves positional tuple rows paired with column metadata so duplicate
    column names remain unambiguous. Enforces as an invariant that every cell
    belonging to a default or explicitly masked column equals ``[REDACTED]``.
    """

    status: Literal[QueryExecutionStatus.SUCCEEDED, QueryExecutionStatus.EMPTY]
    columns: tuple[QueryColumnMetadata, ...] = ()
    rows: tuple[tuple[Any, ...], ...] = ()
    metadata: QueryExecutionMetadata
    masked_columns: tuple[str, ...] = ()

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

    @field_validator("masked_columns")
    @classmethod
    def _validate_masked_columns(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _dedupe_clean_tuple(
            value, "masked_column", max_item_length=_MAX_IDENTIFIER_LENGTH
        )

    @model_validator(mode="after")
    def _enforce_payload_and_masking_invariants(self) -> "APIExecutionPayload":
        if self.columns and self.rows:
            expected_width = len(self.columns)
            for idx, row in enumerate(self.rows):
                if len(row) != expected_width:
                    raise ValueError(
                        f"Row {idx} has {len(row)} value(s), expected {expected_width} "
                        "to match columns metadata."
                    )

        if self.status == QueryExecutionStatus.SUCCEEDED:
            if self.metadata.row_count < 1:
                raise ValueError(
                    "metadata.row_count must be >= 1 when status is 'succeeded'."
                )
            if len(self.rows) != self.metadata.row_count:
                raise ValueError("len(rows) must equal metadata.row_count.")
        else:
            if self.metadata.row_count != 0 or self.rows:
                raise ValueError("EMPTY execution payload must contain zero rows.")
            if self.metadata.truncated:
                raise ValueError("EMPTY execution payload cannot be marked truncated.")

        # Defense-in-depth: guarantee masked columns never carry unmasked values.
        mask_lookup = _build_mask_lookup(self.masked_columns)
        masked_indices = {
            idx
            for idx, col in enumerate(self.columns)
            if col.name.strip().lower() in mask_lookup
        }
        for row_idx, row in enumerate(self.rows):
            for col_idx in masked_indices:
                if col_idx < len(row) and row[col_idx] != REDACTED_MARKER:
                    raise ValueError(
                        f"Masked column '{self.columns[col_idx].name}' at row {row_idx}, "
                        f"column {col_idx} must equal '{REDACTED_MARKER}'."
                    )

        return self

    @classmethod
    def from_execution_result(
        cls,
        result: QueryExecutionResult,
        *,
        additional_masked_columns: Collection[str] | None = None,
    ) -> "APIExecutionPayload":
        """Create a PII-masked API payload without mutating ``result``."""
        if result.status not in (
            QueryExecutionStatus.SUCCEEDED,
            QueryExecutionStatus.EMPTY,
        ):
            raise ValueError(
                "APIExecutionPayload only accepts SUCCEEDED or EMPTY "
                f"QueryExecutionResult (got '{result.status.value}')."
            )
        if result.metadata is None:
            raise ValueError("QueryExecutionResult.metadata is required.")

        mask_lookup = _build_mask_lookup(additional_masked_columns)
        masked_indices: set[int] = set()
        masked_names: list[str] = []
        for idx, col in enumerate(result.columns):
            if col.name.strip().lower() in mask_lookup:
                masked_indices.add(idx)
                cleaned_name = col.name.strip()
                if cleaned_name not in masked_names:
                    masked_names.append(cleaned_name)

        masked_rows = tuple(
            tuple(
                REDACTED_MARKER if col_idx in masked_indices else _normalize_cell_value(cell)
                for col_idx, cell in enumerate(row)
            )
            for row in result.rows
        )

        return cls(
            status=result.status,
            columns=result.columns,
            rows=masked_rows,
            metadata=result.metadata,
            masked_columns=tuple(masked_names),
        )


class QueryAPIResponse(_ImmutableAPIModel):
    """Structured response envelope for ``POST /api/v1/query``."""

    request_id: str
    status: APIQueryStatus
    question: str
    sql: str | None = None
    explanation_note: str | None = None
    assumptions: tuple[str, ...] = ()
    clarification_question: str | None = None
    validation: APIValidationSummary | None = None
    execution: APIExecutionPayload | None = None
    explanation: ResultExplanation | None = None
    warnings: tuple[str, ...] = ()

    @field_validator("request_id")
    @classmethod
    def _validate_request_id(cls, value: str) -> str:
        return _require_clean_text(
            value, "request_id", max_length=_MAX_REQUEST_ID_LENGTH
        )

    @field_validator("question")
    @classmethod
    def _validate_question(cls, value: str) -> str:
        return _require_clean_text(value, "question", max_length=_MAX_QUESTION_LENGTH)

    @field_validator("sql")
    @classmethod
    def _validate_sql(cls, value: str | None) -> str | None:
        return _optional_clean_text(value, "sql")

    @field_validator("explanation_note")
    @classmethod
    def _validate_explanation_note(cls, value: str | None) -> str | None:
        return _optional_clean_text(value, "explanation_note")

    @field_validator("clarification_question")
    @classmethod
    def _validate_clarification_question(cls, value: str | None) -> str | None:
        return _optional_clean_text(value, "clarification_question")

    @field_validator("assumptions")
    @classmethod
    def _validate_assumptions(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _dedupe_clean_tuple(
            value, "assumption", max_item_length=_MAX_ASSUMPTION_LENGTH
        )

    @field_validator("warnings")
    @classmethod
    def _validate_warnings(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _dedupe_clean_tuple(
            value, "warning", max_item_length=_MAX_WARNING_LENGTH
        )

    @model_validator(mode="after")
    def _enforce_response_invariants(self) -> "QueryAPIResponse":
        if self.status in (APIQueryStatus.SUCCEEDED, APIQueryStatus.EMPTY):
            if not self.sql:
                raise ValueError(
                    f"sql is required when status is '{self.status.value}'."
                )
            if self.validation is None or not (
                self.validation.is_valid
                and self.validation.is_read_only_ast
                and self.validation.is_schema_validated
            ):
                raise ValueError(
                    "Fully validated APIValidationSummary is required when "
                    f"status is '{self.status.value}'."
                )
            if self.execution is None:
                raise ValueError(
                    f"execution is required when status is '{self.status.value}'."
                )
            if self.execution.status.value != self.status.value:
                raise ValueError(
                    "execution.status must match QueryAPIResponse.status."
                )
            if self.execution.metadata.request_id != self.request_id:
                raise ValueError(
                    "execution.metadata.request_id must match QueryAPIResponse.request_id."
                )
            if self.explanation is not None and self.explanation.request_id != self.request_id:
                raise ValueError(
                    "explanation.request_id must match QueryAPIResponse.request_id."
                )
        else:
            if self.sql is not None:
                raise ValueError(
                    f"sql must be None when status is '{self.status.value}'."
                )
            if self.validation is not None:
                raise ValueError(
                    f"validation must be None when status is '{self.status.value}'."
                )
            if self.execution is not None:
                raise ValueError(
                    f"execution must be None when status is '{self.status.value}'."
                )
            if self.explanation is not None:
                raise ValueError(
                    f"explanation must be None when status is '{self.status.value}'."
                )
            if (
                self.status == APIQueryStatus.AMBIGUOUS
                and not self.clarification_question
            ):
                raise ValueError(
                    "clarification_question is required when status is 'ambiguous'."
                )
        return self


# ---------------------------------------------------------------------------
# Error response models (never expose secrets, tracebacks, or rejected SQL)
# ---------------------------------------------------------------------------


class APIValidationIssueSummary(_ImmutableAPIModel):
    """Sanitized SQL validation issue summary omitting raw SQL fragments."""

    code: SQLValidationCode
    severity: SQLValidationSeverity
    message: str

    @field_validator("message")
    @classmethod
    def _validate_message(cls, value: str) -> str:
        return _require_clean_text(
            value, "message", max_length=_MAX_ERROR_MESSAGE_LENGTH
        )


class APIErrorDetail(_ImmutableAPIModel):
    """Sanitized, bounded error payload included in every API error response."""

    code: APIErrorCode
    message: str
    request_id: str
    issues: tuple[APIValidationIssueSummary, ...] = ()

    @field_validator("message")
    @classmethod
    def _validate_message(cls, value: str) -> str:
        return _require_clean_text(
            value, "message", max_length=_MAX_ERROR_MESSAGE_LENGTH
        )

    @field_validator("request_id")
    @classmethod
    def _validate_request_id(cls, value: str) -> str:
        return _require_clean_text(
            value, "request_id", max_length=_MAX_REQUEST_ID_LENGTH
        )


class ErrorAPIResponse(_ImmutableAPIModel):
    """Standardized error response envelope for all QueryMate API errors."""

    error: APIErrorDetail
