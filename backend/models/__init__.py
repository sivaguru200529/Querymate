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

__all__ = [
    "CheckConstraintMetadata",
    "ColumnMetadata",
    "DatabaseSchema",
    "ForeignKeyMetadata",
    "IndexMetadata",
    "LLMGenerationOptions",
    "LLMResponse",
    "LLMUsageMetadata",
    "NL2SQLRequest",
    "NL2SQLResponse",
    "NL2SQLStatus",
    "RelationshipMetadata",
    "RelationshipType",
    "TableMetadata",
    "UniqueConstraintMetadata",
]
