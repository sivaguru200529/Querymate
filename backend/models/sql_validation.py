"""Pydantic v2 models and policy definitions for Milestone 6 SQL validation.

These models describe SQL validation policies and outcomes only. They do not
parse, validate, normalize, or execute SQL, and they never certify that a SQL
query is safe to execute without database-level read-only controls.
"""

from datetime import datetime, timezone
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class SQLValidationSeverity(str, Enum):
    """Severity level for structured SQL validation issues."""

    ERROR = "error"
    WARNING = "warning"

SQLValidationCode = Literal[
    "EMPTY_SQL",
    "INVALID_INPUT",
    "SYNTAX_ERROR",
    "MULTIPLE_STATEMENTS",
    "UNSUPPORTED_STATEMENT",
    "WRITE_OPERATION_FORBIDDEN",
    "LOCKING_CLAUSE_FORBIDDEN",
    "SELECT_INTO_FORBIDDEN",
    "RECURSIVE_CTE_FORBIDDEN",
    "DISALLOWED_SCHEMA",
    "SYSTEM_CATALOG_ACCESS",
    "DISALLOWED_FUNCTION",
    "UNKNOWN_TABLE",
    "UNKNOWN_COLUMN",
    "AMBIGUOUS_COLUMN",
    "UNRESOLVED_SCOPE",
    "COMMENT_NOT_ALLOWED",
    "COMPLEXITY_LIMIT_EXCEEDED",
    "NON_GENERATED_RESPONSE",
    "INTERNAL_AST_ERROR",
    "SELECT_STAR_USED",
    "CROSS_JOIN_USED",
]

SQLValidationDialect = Literal["postgres"]

_MAX_MESSAGE_LENGTH = 500
_MAX_DETAIL_LENGTH = 500
_MAX_SCHEMA_NAME_LENGTH = 128
_MAX_IDENTIFIER_LENGTH = 256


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


class _ImmutableValidationModel(BaseModel):
    """Base model enforcing field immutability and rejecting unknown attributes."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class SQLValidationIssue(_ImmutableValidationModel):
    """Structured error or warning produced during SQL validation.

    Avoid storing raw exception text, tracebacks, credentials, or secrets in
    ``message`` or ``detail``.
    """

    code: SQLValidationCode
    severity: SQLValidationSeverity
    message: str
    detail: str | None = None

    @field_validator("message")
    @classmethod
    def _validate_message(cls, value: str) -> str:
        return _require_clean_text(value, "message", max_length=_MAX_MESSAGE_LENGTH)

    @field_validator("detail")
    @classmethod
    def _validate_detail(cls, value: str | None) -> str | None:
        if value is None:
            return None
        _reject_disallowed_control_chars(value, "detail")
        cleaned = value.strip()
        if not cleaned:
            return None
        if len(cleaned) > _MAX_DETAIL_LENGTH:
            raise ValueError(
                f"detail must not exceed {_MAX_DETAIL_LENGTH} characters."
            )
        return cleaned


class SQLValidationPolicy(_ImmutableValidationModel):
    """Immutable configuration controlling SQL AST, security, and complexity checks.

    A ``None`` value for ``allowed_schemas`` means validation restricts table
    references to the introspected ``DatabaseSchema.schema_name`` only.
    """

    dialect: SQLValidationDialect = "postgres"
    allowed_schemas: tuple[str, ...] | None = None
    allow_set_operations: bool = True
    allow_comments: bool = False
    allow_select_star: bool = True
    allow_recursive_cte: bool = False
    warn_on_select_star: bool = True
    warn_on_cross_join: bool = True
    max_sql_length: int = Field(default=10_000, ge=1, le=100_000)
    max_ast_nodes: int = Field(default=1_000, ge=10, le=50_000)
    max_cte_count: int = Field(default=5, ge=0, le=50)
    max_cte_depth: int = Field(default=3, ge=0, le=20)
    max_subquery_depth: int = Field(default=5, ge=0, le=20)
    max_joins: int = Field(default=10, ge=0, le=50)
    max_function_depth: int = Field(default=10, ge=1, le=50)

    @field_validator("allowed_schemas")
    @classmethod
    def _validate_allowed_schemas(
        cls, value: tuple[str, ...] | None
    ) -> tuple[str, ...] | None:
        if value is None:
            return None
        cleaned = _dedupe_clean_tuple(
            value,
            "allowed_schemas item",
            max_item_length=_MAX_SCHEMA_NAME_LENGTH,
        )
        if not cleaned:
            raise ValueError(
                "allowed_schemas must contain at least one schema name when provided."
            )
        return cleaned


class SQLValidationResult(_ImmutableValidationModel):
    """Immutable outcome of static SQL validation for a SQL candidate.

    A result with ``is_valid=True`` indicates only that the query satisfied the
    validation stages executed (check ``is_read_only_ast`` and
    ``is_schema_validated`` individually). Callers requiring full schema-aware
    table/column validation must check both ``is_valid`` and
    ``is_schema_validated``. Database-level read-only roles, transactions, and
    execution timeouts remain required before execution.
    """

    is_valid: bool
    original_sql: str
    normalized_sql: str | None = None
    statement_type: str | None = None
    dialect: SQLValidationDialect = "postgres"
    schema_name: str
    referenced_tables: tuple[str, ...] = ()
    referenced_columns: tuple[str, ...] = ()
    issues: tuple[SQLValidationIssue, ...] = ()
    warnings: tuple[str, ...] = ()
    is_read_only_ast: bool = False
    is_schema_validated: bool = False
    validated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @field_validator("normalized_sql")
    @classmethod
    def _normalize_sql_field(cls, value: str | None) -> str | None:
        if value is None:
            return None
        _reject_disallowed_control_chars(value, "normalized_sql")
        cleaned = value.strip()
        return cleaned if cleaned else None

    @field_validator("statement_type")
    @classmethod
    def _normalize_statement_type(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = _require_clean_text(value, "statement_type", max_length=64)
        return cleaned.upper()

    @field_validator("schema_name")
    @classmethod
    def _validate_schema_name(cls, value: str) -> str:
        return _require_clean_text(
            value, "schema_name", max_length=_MAX_SCHEMA_NAME_LENGTH
        )

    @field_validator("referenced_tables")
    @classmethod
    def _validate_referenced_tables(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _dedupe_clean_tuple(
            value, "referenced_table", max_item_length=_MAX_IDENTIFIER_LENGTH
        )

    @field_validator("referenced_columns")
    @classmethod
    def _validate_referenced_columns(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _dedupe_clean_tuple(
            value, "referenced_column", max_item_length=_MAX_IDENTIFIER_LENGTH
        )

    @field_validator("warnings")
    @classmethod
    def _validate_warnings(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _dedupe_clean_tuple(
            value, "warning", max_item_length=_MAX_MESSAGE_LENGTH
        )

    @model_validator(mode="after")
    def _enforce_result_invariants(self) -> "SQLValidationResult":
        error_issues = tuple(
            issue
            for issue in self.issues
            if issue.severity == SQLValidationSeverity.ERROR
        )
        if self.is_valid:
            if error_issues:
                raise ValueError(
                    "is_valid cannot be True when error-severity issues are present."
                )
            if not self.is_read_only_ast:
                raise ValueError(
                    "is_read_only_ast must be True when is_valid is True."
                )
            if not self.normalized_sql:
                raise ValueError(
                    "normalized_sql must be non-empty when is_valid is True."
                )
            if not self.statement_type:
                raise ValueError(
                    "statement_type must be non-empty when is_valid is True."
                )
        else:
            if not error_issues:
                raise ValueError(
                    "is_valid=False requires at least one error-severity issue."
                )
            if self.is_read_only_ast and self.is_schema_validated:
                raise ValueError(
                    "An invalid result cannot claim both is_read_only_ast=True "
                    "and is_schema_validated=True."
                )
            if self.normalized_sql is not None:
                raise ValueError(
                    "normalized_sql must be None when is_valid is False."
                )

        return self

    @property
    def errors(self) -> tuple[SQLValidationIssue, ...]:
        """Return all error-severity issues in original order."""
        return tuple(
            issue
            for issue in self.issues
            if issue.severity == SQLValidationSeverity.ERROR
        )

    @property
    def warning_issues(self) -> tuple[SQLValidationIssue, ...]:
        """Return all warning-severity issues in original order."""
        return tuple(
            issue
            for issue in self.issues
            if issue.severity == SQLValidationSeverity.WARNING
        )

    @property
    def has_errors(self) -> bool:
        """Return True if at least one error-severity issue is recorded."""
        return any(
            issue.severity == SQLValidationSeverity.ERROR for issue in self.issues
        )

    @property
    def has_warnings(self) -> bool:
        """Return True if any warning issue or warning message is recorded."""
        return bool(self.warnings) or any(
            issue.severity == SQLValidationSeverity.WARNING for issue in self.issues
        )
