"""Pydantic v2 API request and response models for M14 Stage 3.5.2 persistence APIs.

All models are frozen with ``extra="forbid"`` so client requests cannot inject
``owner_id``, ``generated_sql``, ``sql``, or any unexpected fields.
"""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.models.metadata import (
    PersistedQuerySettings,
    QueryHistoryEntry,
    QueryHistoryPage,
    QueryHistoryStatus,
    SavedQueryCreate,
    SavedQueryEntry,
    SavedQueryPage,
    SavedQueryUpdate,
)

_MAX_SAVED_NAME_LENGTH = 120
_MAX_SAVED_DESCRIPTION_LENGTH = 1000
_MIN_QUESTION_LENGTH = 3
_MAX_QUESTION_LENGTH = 2000
_MAX_BUSINESS_CONTEXT_LENGTH = 2000
_MAX_SCHEMA_NAME_LENGTH = 128
_MAX_ADDITIONAL_MASKED_COLUMNS = 50
_MAX_COLUMN_NAME_LENGTH = 256


def _reject_control_chars(
    value: str,
    field_name: str,
    *,
    allow_newlines_and_tabs: bool = True,
) -> None:
    for ch in value:
        code = ord(ch)
        if code == 127:
            raise ValueError(f"{field_name} contains disallowed control characters.")
        if code < 32:
            if allow_newlines_and_tabs and ch in ("\t", "\n", "\r"):
                continue
            raise ValueError(f"{field_name} contains disallowed control characters.")


def _clean_masked_columns(value: tuple[str, ...]) -> tuple[str, ...]:
    deduped: list[str] = []
    for item in value:
        _reject_control_chars(item, "additional_masked_columns")
        cleaned = item.strip()
        if not cleaned or len(cleaned) > _MAX_COLUMN_NAME_LENGTH:
            raise ValueError(
                "Each additional_masked_columns entry must be 1 to 256 characters."
            )
        if cleaned not in deduped:
            deduped.append(cleaned)
    if len(deduped) > _MAX_ADDITIONAL_MASKED_COLUMNS:
        raise ValueError(
            f"additional_masked_columns must not exceed {_MAX_ADDITIONAL_MASKED_COLUMNS} entries."
        )
    return tuple(deduped)


class _ImmutablePersistenceAPIModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


# ---------------------------------------------------------------------------
# Query History API DTOs
# ---------------------------------------------------------------------------


class QueryHistorySummaryAPIResponse(_ImmutablePersistenceAPIModel):
    """Metadata-only summary for history list responses (strictly omits generated_sql)."""

    id: UUID
    request_id: str
    question: str
    business_context: str | None = None
    schema_name: str | None = None
    query_settings: PersistedQuerySettings
    database_name: str | None = None
    status: QueryHistoryStatus
    error_code: str | None = None
    row_count: int | None = None
    truncated: bool | None = None
    execution_duration_ms: int | None = None
    referenced_tables: tuple[str, ...] = ()
    masked_columns: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    created_at: datetime

    @classmethod
    def from_entry(cls, entry: QueryHistoryEntry) -> "QueryHistorySummaryAPIResponse":
        return cls(
            id=entry.id,
            request_id=entry.request_id,
            question=entry.question,
            business_context=entry.business_context,
            schema_name=entry.schema_name,
            query_settings=entry.query_settings,
            database_name=entry.database_name,
            status=entry.status,
            error_code=entry.error_code,
            row_count=entry.row_count,
            truncated=entry.truncated,
            execution_duration_ms=entry.execution_duration_ms,
            referenced_tables=entry.referenced_tables,
            masked_columns=entry.masked_columns,
            warnings=entry.warnings,
            created_at=entry.created_at,
        )


class QueryHistoryItemAPIResponse(_ImmutablePersistenceAPIModel):
    """Metadata-only persisted query history detail record (never contains result rows)."""

    id: UUID
    request_id: str
    question: str
    business_context: str | None = None
    schema_name: str | None = None
    query_settings: PersistedQuerySettings
    database_name: str | None = None
    generated_sql: str | None = Field(
        default=None,
        description="Display-only SQL produced during the query attempt. Never executable.",
    )
    status: QueryHistoryStatus
    error_code: str | None = None
    row_count: int | None = None
    truncated: bool | None = None
    execution_duration_ms: int | None = None
    referenced_tables: tuple[str, ...] = ()
    masked_columns: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    created_at: datetime

    @classmethod
    def from_entry(cls, entry: QueryHistoryEntry) -> "QueryHistoryItemAPIResponse":
        return cls(
            id=entry.id,
            request_id=entry.request_id,
            question=entry.question,
            business_context=entry.business_context,
            schema_name=entry.schema_name,
            query_settings=entry.query_settings,
            database_name=entry.database_name,
            generated_sql=entry.generated_sql,
            status=entry.status,
            error_code=entry.error_code,
            row_count=entry.row_count,
            truncated=entry.truncated,
            execution_duration_ms=entry.execution_duration_ms,
            referenced_tables=entry.referenced_tables,
            masked_columns=entry.masked_columns,
            warnings=entry.warnings,
            created_at=entry.created_at,
        )


class QueryHistoryListAPIResponse(_ImmutablePersistenceAPIModel):
    """Cursor-paginated list of persisted query history summaries (no generated_sql)."""

    items: tuple[QueryHistorySummaryAPIResponse, ...]
    next_cursor: str | None = None
    has_more: bool = False
    limit: int = Field(ge=1, le=100)

    @classmethod
    def from_page(
        cls,
        page: QueryHistoryPage,
        *,
        limit: int,
    ) -> "QueryHistoryListAPIResponse":
        return cls(
            items=tuple(
                QueryHistorySummaryAPIResponse.from_entry(i) for i in page.items
            ),
            next_cursor=page.next_cursor,
            has_more=page.has_more,
            limit=limit,
        )


class QueryHistoryDeleteAPIResponse(_ImmutablePersistenceAPIModel):
    """Confirmation payload after deleting one query history entry."""

    deleted: bool = True
    id: UUID


class QueryHistoryBulkDeleteAPIResponse(_ImmutablePersistenceAPIModel):
    """Confirmation payload after clearing the current workspace's query history."""

    deleted_count: int = Field(ge=0)


# ---------------------------------------------------------------------------
# Saved Queries API DTOs
# ---------------------------------------------------------------------------


class SavedQueryCreateAPIRequest(_ImmutablePersistenceAPIModel):
    """Request payload for creating a saved query (no owner_id or SQL allowed)."""

    name: str
    description: str | None = None
    question: str
    business_context: str | None = None
    schema_name: str | None = None
    max_rows: int | None = Field(default=None, ge=1, le=1000)
    timeout_ms: int | None = Field(default=None, ge=100, le=30_000)
    include_explanation: bool | None = None
    force_schema_refresh: bool | None = None
    additional_masked_columns: tuple[str, ...] = ()

    @field_validator("name")
    @classmethod
    def _val_name(cls, value: str) -> str:
        _reject_control_chars(value, "name", allow_newlines_and_tabs=False)
        cleaned = value.strip()
        if not cleaned or len(cleaned) > _MAX_SAVED_NAME_LENGTH:
            raise ValueError(
                f"name must be between 1 and {_MAX_SAVED_NAME_LENGTH} characters."
            )
        return cleaned

    @field_validator("description")
    @classmethod
    def _val_description(cls, value: str | None) -> str | None:
        if value is None:
            return None
        _reject_control_chars(value, "description")
        cleaned = value.strip()
        if not cleaned:
            return None
        if len(cleaned) > _MAX_SAVED_DESCRIPTION_LENGTH:
            raise ValueError(
                f"description must not exceed {_MAX_SAVED_DESCRIPTION_LENGTH} characters."
            )
        return cleaned

    @field_validator("question")
    @classmethod
    def _val_question(cls, value: str) -> str:
        _reject_control_chars(value, "question")
        cleaned = value.strip()
        if len(cleaned) < _MIN_QUESTION_LENGTH or len(cleaned) > _MAX_QUESTION_LENGTH:
            raise ValueError(
                f"question must be between {_MIN_QUESTION_LENGTH} and {_MAX_QUESTION_LENGTH} characters."
            )
        return cleaned

    @field_validator("business_context")
    @classmethod
    def _val_context(cls, value: str | None) -> str | None:
        if value is None:
            return None
        _reject_control_chars(value, "business_context")
        cleaned = value.strip()
        if not cleaned:
            return None
        if len(cleaned) > _MAX_BUSINESS_CONTEXT_LENGTH:
            raise ValueError(
                f"business_context must not exceed {_MAX_BUSINESS_CONTEXT_LENGTH} characters."
            )
        return cleaned

    @field_validator("schema_name")
    @classmethod
    def _val_schema(cls, value: str | None) -> str | None:
        if value is None:
            return None
        _reject_control_chars(value, "schema_name", allow_newlines_and_tabs=False)
        cleaned = value.strip()
        if not cleaned:
            return None
        if len(cleaned) > _MAX_SCHEMA_NAME_LENGTH:
            raise ValueError(
                f"schema_name must not exceed {_MAX_SCHEMA_NAME_LENGTH} characters."
            )
        return cleaned

    @field_validator("additional_masked_columns")
    @classmethod
    def _val_masked(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _clean_masked_columns(value)

    def to_domain_create(self) -> SavedQueryCreate:
        return SavedQueryCreate(
            name=self.name,
            description=self.description,
            question=self.question,
            business_context=self.business_context,
            schema_name=self.schema_name,
            query_settings=PersistedQuerySettings(
                max_rows=self.max_rows,
                timeout_ms=self.timeout_ms,
                include_explanation=self.include_explanation,
                force_schema_refresh=self.force_schema_refresh,
                additional_masked_columns=self.additional_masked_columns,
            ),
        )


class SavedQueryUpdateAPIRequest(_ImmutablePersistenceAPIModel):
    """Partial update payload enforcing optimistic concurrency via ``expected_version``."""

    expected_version: int = Field(ge=1)
    name: str | None = None
    description: str | None = None
    clear_description: bool = False
    question: str | None = None
    business_context: str | None = None
    clear_business_context: bool = False
    schema_name: str | None = None
    clear_schema_name: bool = False
    max_rows: int | None = Field(default=None, ge=1, le=1000)
    timeout_ms: int | None = Field(default=None, ge=100, le=30_000)
    include_explanation: bool | None = None
    force_schema_refresh: bool | None = None
    additional_masked_columns: tuple[str, ...] | None = None

    @field_validator("name")
    @classmethod
    def _val_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        _reject_control_chars(value, "name", allow_newlines_and_tabs=False)
        cleaned = value.strip()
        if not cleaned or len(cleaned) > _MAX_SAVED_NAME_LENGTH:
            raise ValueError(
                f"name must be between 1 and {_MAX_SAVED_NAME_LENGTH} characters."
            )
        return cleaned

    @field_validator("description")
    @classmethod
    def _val_description(cls, value: str | None) -> str | None:
        if value is None:
            return None
        _reject_control_chars(value, "description")
        cleaned = value.strip()
        if not cleaned:
            return None
        if len(cleaned) > _MAX_SAVED_DESCRIPTION_LENGTH:
            raise ValueError(
                f"description must not exceed {_MAX_SAVED_DESCRIPTION_LENGTH} characters."
            )
        return cleaned

    @field_validator("question")
    @classmethod
    def _val_question(cls, value: str | None) -> str | None:
        if value is None:
            return None
        _reject_control_chars(value, "question")
        cleaned = value.strip()
        if len(cleaned) < _MIN_QUESTION_LENGTH or len(cleaned) > _MAX_QUESTION_LENGTH:
            raise ValueError(
                f"question must be between {_MIN_QUESTION_LENGTH} and {_MAX_QUESTION_LENGTH} characters."
            )
        return cleaned

    @field_validator("business_context")
    @classmethod
    def _val_context(cls, value: str | None) -> str | None:
        if value is None:
            return None
        _reject_control_chars(value, "business_context")
        cleaned = value.strip()
        if not cleaned:
            return None
        if len(cleaned) > _MAX_BUSINESS_CONTEXT_LENGTH:
            raise ValueError(
                f"business_context must not exceed {_MAX_BUSINESS_CONTEXT_LENGTH} characters."
            )
        return cleaned

    @field_validator("schema_name")
    @classmethod
    def _val_schema(cls, value: str | None) -> str | None:
        if value is None:
            return None
        _reject_control_chars(value, "schema_name", allow_newlines_and_tabs=False)
        cleaned = value.strip()
        if not cleaned:
            return None
        if len(cleaned) > _MAX_SCHEMA_NAME_LENGTH:
            raise ValueError(
                f"schema_name must not exceed {_MAX_SCHEMA_NAME_LENGTH} characters."
            )
        return cleaned

    @field_validator("additional_masked_columns")
    @classmethod
    def _val_masked(cls, value: tuple[str, ...] | None) -> tuple[str, ...] | None:
        if value is None:
            return None
        return _clean_masked_columns(value)

    def has_settings_patch(self) -> bool:
        return bool(
            self.model_fields_set
            & {
                "max_rows",
                "timeout_ms",
                "include_explanation",
                "force_schema_refresh",
                "additional_masked_columns",
            }
        )

    def to_domain_update(
        self,
        existing_settings: PersistedQuerySettings | None = None,
    ) -> SavedQueryUpdate:
        merged_settings: PersistedQuerySettings | None = None
        if self.has_settings_patch():
            base = existing_settings or PersistedQuerySettings()
            data: dict[str, Any] = {
                "max_rows": base.max_rows,
                "timeout_ms": base.timeout_ms,
                "include_explanation": base.include_explanation,
                "force_schema_refresh": base.force_schema_refresh,
                "additional_masked_columns": base.additional_masked_columns,
            }
            if "max_rows" in self.model_fields_set:
                data["max_rows"] = self.max_rows
            if "timeout_ms" in self.model_fields_set:
                data["timeout_ms"] = self.timeout_ms
            if "include_explanation" in self.model_fields_set:
                data["include_explanation"] = self.include_explanation
            if "force_schema_refresh" in self.model_fields_set:
                data["force_schema_refresh"] = self.force_schema_refresh
            if "additional_masked_columns" in self.model_fields_set:
                data["additional_masked_columns"] = (
                    self.additional_masked_columns or ()
                )
            merged_settings = PersistedQuerySettings(**data)

        return SavedQueryUpdate(
            expected_version=self.expected_version,
            name=self.name,
            description=self.description,
            clear_description=self.clear_description,
            question=self.question,
            business_context=self.business_context,
            clear_business_context=self.clear_business_context,
            schema_name=self.schema_name,
            clear_schema_name=self.clear_schema_name,
            query_settings=merged_settings,
        )


class SavedQueryAPIResponse(_ImmutablePersistenceAPIModel):
    """Saved query representation safe for browser clients (omits internal owner_id)."""

    id: UUID
    name: str
    description: str | None = None
    question: str
    business_context: str | None = None
    schema_name: str | None = None
    max_rows: int | None = None
    timeout_ms: int | None = None
    include_explanation: bool | None = None
    force_schema_refresh: bool | None = None
    additional_masked_columns: tuple[str, ...] = ()
    version: int = Field(ge=1)
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_entry(cls, entry: SavedQueryEntry) -> "SavedQueryAPIResponse":
        s = entry.query_settings
        return cls(
            id=entry.id,
            name=entry.name,
            description=entry.description,
            question=entry.question,
            business_context=entry.business_context,
            schema_name=entry.schema_name,
            max_rows=s.max_rows,
            timeout_ms=s.timeout_ms,
            include_explanation=s.include_explanation,
            force_schema_refresh=s.force_schema_refresh,
            additional_masked_columns=s.additional_masked_columns,
            version=entry.version,
            created_at=entry.created_at,
            updated_at=entry.updated_at,
        )


class SavedQueryListAPIResponse(_ImmutablePersistenceAPIModel):
    """Cursor-paginated list of saved queries."""

    items: tuple[SavedQueryAPIResponse, ...]
    next_cursor: str | None = None
    has_more: bool = False
    limit: int = Field(ge=1, le=100)

    @classmethod
    def from_page(
        cls,
        page: SavedQueryPage,
        *,
        limit: int,
    ) -> "SavedQueryListAPIResponse":
        return cls(
            items=tuple(SavedQueryAPIResponse.from_entry(i) for i in page.items),
            next_cursor=page.next_cursor,
            has_more=page.has_more,
            limit=limit,
        )


class SavedQueryDeleteAPIResponse(_ImmutablePersistenceAPIModel):
    """Confirmation payload after deleting one saved query."""

    deleted: bool = True
    id: UUID
