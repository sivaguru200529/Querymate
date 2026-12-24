"""Pydantic v2 domain models for QueryMate."""

from backend.models.llm import (
    LLMGenerationOptions,
    LLMResponse,
    LLMUsageMetadata,
)
from backend.models.nl2sql import (
    NL2SQLRequest,
    NL2SQLResponse,
    NL2SQLStatus,
)
from backend.models.query_execution import (
    DEFAULT_MASKED_EXPLANATION_COLUMNS,
    QueryColumnMetadata,
    QueryExecutionErrorCode,
    QueryExecutionErrorInfo,
    QueryExecutionMetadata,
    QueryExecutionRequest,
    QueryExecutionResult,
    QueryExecutionStatus,
    ResultExplanation,
    ResultExplanationStatus,
)
from backend.models.schema import (
    CheckConstraintMetadata,
    ColumnMetadata,
    DatabaseSchema,
    ForeignKeyMetadata,
    IndexMetadata,
    RelationshipMetadata,
    RelationshipType,
    TableMetadata,
    UniqueConstraintMetadata,
)
from backend.models.sql_validation import (
    SQLValidationCode,
    SQLValidationDialect,
    SQLValidationIssue,
    SQLValidationPolicy,
    SQLValidationResult,
    SQLValidationSeverity,
)

__all__ = [
    "CheckConstraintMetadata",
    "ColumnMetadata",
    "DEFAULT_MASKED_EXPLANATION_COLUMNS",
    "DatabaseSchema",
    "ForeignKeyMetadata",
    "IndexMetadata",
    "LLMGenerationOptions",
    "LLMResponse",
    "LLMUsageMetadata",
    "NL2SQLRequest",
    "NL2SQLResponse",
    "NL2SQLStatus",
    "QueryColumnMetadata",
    "QueryExecutionErrorCode",
    "QueryExecutionErrorInfo",
    "QueryExecutionMetadata",
    "QueryExecutionRequest",
    "QueryExecutionResult",
    "QueryExecutionStatus",
    "RelationshipMetadata",
    "RelationshipType",
    "ResultExplanation",
    "ResultExplanationStatus",
    "SQLValidationCode",
    "SQLValidationDialect",
    "SQLValidationIssue",
    "SQLValidationPolicy",
    "SQLValidationResult",
    "SQLValidationSeverity",
    "TableMetadata",
    "UniqueConstraintMetadata",
]
