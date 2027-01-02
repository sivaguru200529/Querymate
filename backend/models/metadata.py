"""SQLAlchemy 2.x ORM models and Pydantic v2 DTOs for M14 Stage 3.5.1 metadata persistence.

Stores query history metadata (plus display-only SQL) and saved-query request
templates inside the isolated ``querymate_meta`` schema. Never stores complete
query result rows, unmasked PII, API tokens, passcodes, or raw exceptions.

Ownership model (approved for M14 Stage 3.5):
- Fixed shared demo workspace identifier: ``DEMO_WORKSPACE_OWNER_ID = "demo_workspace"``.
- Never accept an owner/workspace ID from browser input.
- Never use session ``jti`` as an owner ID.
"""

import base64
from datetime import datetime, timezone
from enum import Enum
import json
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    Index,
    Integer,
    MetaData,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

METADATA_SCHEMA = "querymate_meta"
DEMO_WORKSPACE_OWNER_ID = "demo_workspace"

_MIN_QUESTION_LENGTH = 3
_MAX_QUESTION_LENGTH = 2000
_MAX_BUSINESS_CONTEXT_LENGTH = 2000
_MAX_SCHEMA_NAME_LENGTH = 128
_MAX_OWNER_ID_LENGTH = 128
_MAX_REQUEST_ID_LENGTH = 128
_MAX_DATABASE_NAME_LENGTH = 256
_MAX_ERROR_CODE_LENGTH = 64
_MAX_SAVED_NAME_LENGTH = 120
_MAX_SAVED_DESCRIPTION_LENGTH = 1000
_MAX_ADDITIONAL_MASKED_COLUMNS = 50
_MAX_COLUMN_NAME_LENGTH = 256
_MAX_CURSOR_LENGTH = 512

# Emits genuine JSONB on PostgreSQL and JSON on SQLite for offline unit tests.
_JSONB_VARIANT = JSON().with_variant(JSONB(), "postgresql")


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _normalize_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _reject_disallowed_control_chars(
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


class QueryHistoryStatus(str, Enum):
    """Allowed persisted status values for ``querymate_meta.query_history``."""

    SUCCEEDED = "succeeded"
    EMPTY = "empty"
    AMBIGUOUS = "ambiguous"
    UNSUPPORTED = "unsupported"
    INSUFFICIENT_SCHEMA = "insufficient_schema"
    VALIDATION_FAILED = "validation_failed"
    FAILED = "failed"
    TIMED_OUT = "timed_out"


# ---------------------------------------------------------------------------
# SQLAlchemy 2.x ORM Models (isolated metadata MetaData)
# ---------------------------------------------------------------------------


class MetadataBase(DeclarativeBase):
    """Declarative base strictly isolated to the ``querymate_meta`` schema."""

    metadata = MetaData(schema=METADATA_SCHEMA)


class SchemaMigrationRecord(MetadataBase):
    """Tracks applied versioned SQL migrations in ``querymate_meta.schema_migrations``."""

    __tablename__ = "schema_migrations"
    __table_args__ = (
        CheckConstraint(
            "length(trim(version)) > 0",
            name="chk_schema_migrations_version_nonempty",
        ),
        CheckConstraint(
            "length(trim(description)) > 0",
            name="chk_schema_migrations_desc_nonempty",
        ),
    )

    version: Mapped[str] = mapped_column(String(64), primary_key=True)
    description: Mapped[str] = mapped_column(String(256), nullable=False)
    applied_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utc_now,
        server_default=text("CURRENT_TIMESTAMP"),
    )


class QueryHistoryRecord(MetadataBase):
    """Metadata-only persisted query history record (never stores result rows)."""

    __tablename__ = "query_history"
    __table_args__ = (
        CheckConstraint(
            "length(trim(owner_id)) BETWEEN 1 AND 128",
            name="chk_query_history_owner_nonempty",
        ),
        CheckConstraint(
            "length(trim(request_id)) BETWEEN 1 AND 128",
            name="chk_query_history_request_id_nonempty",
        ),
        CheckConstraint(
            "length(trim(question)) BETWEEN 3 AND 2000",
            name="chk_query_history_question_bounds",
        ),
        CheckConstraint(
            "business_context IS NULL OR length(business_context) <= 2000",
            name="chk_query_history_business_context_len",
        ),
        CheckConstraint(
            "status IN ('succeeded', 'empty', 'ambiguous', 'unsupported', "
            "'insufficient_schema', 'validation_failed', 'failed', 'timed_out')",
            name="chk_query_history_status_valid",
        ),
        CheckConstraint(
            "row_count IS NULL OR row_count >= 0",
            name="chk_query_history_row_count_nonneg",
        ),
        CheckConstraint(
            "execution_duration_ms IS NULL OR execution_duration_ms >= 0",
            name="chk_query_history_duration_nonneg",
        ),
        UniqueConstraint(
            "owner_id",
            "request_id",
            name="uq_query_history_owner_request_id",
        ),
        Index(
            "idx_query_history_owner_created_id",
            "owner_id",
            text("created_at DESC"),
            text("id DESC"),
        ),
        Index(
            "idx_query_history_owner_status_created_id",
            "owner_id",
            "status",
            text("created_at DESC"),
            text("id DESC"),
        ),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    owner_id: Mapped[str] = mapped_column(String(128), nullable=False)
    request_id: Mapped[str] = mapped_column(String(128), nullable=False)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    business_context: Mapped[str | None] = mapped_column(Text, nullable=True)
    schema_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    query_settings: Mapped[dict[str, Any]] = mapped_column(
        _JSONB_VARIANT,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    database_name: Mapped[str | None] = mapped_column(String(256), nullable=True)
    generated_sql: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    row_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    truncated: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    execution_duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    referenced_tables: Mapped[list[str]] = mapped_column(
        _JSONB_VARIANT,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    masked_columns: Mapped[list[str]] = mapped_column(
        _JSONB_VARIANT,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    warnings: Mapped[list[str]] = mapped_column(
        _JSONB_VARIANT,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utc_now,
        server_default=text("CURRENT_TIMESTAMP"),
    )


class SavedQueryRecord(MetadataBase):
    """Persisted saved-query request template with optimistic concurrency."""

    __tablename__ = "saved_queries"
    __table_args__ = (
        CheckConstraint(
            "length(trim(owner_id)) BETWEEN 1 AND 128",
            name="chk_saved_queries_owner_nonempty",
        ),
        CheckConstraint(
            "length(trim(name)) BETWEEN 1 AND 120",
            name="chk_saved_queries_name_bounds",
        ),
        CheckConstraint(
            "description IS NULL OR length(description) <= 1000",
            name="chk_saved_queries_description_len",
        ),
        CheckConstraint(
            "length(trim(question)) BETWEEN 3 AND 2000",
            name="chk_saved_queries_question_bounds",
        ),
        CheckConstraint(
            "business_context IS NULL OR length(business_context) <= 2000",
            name="chk_saved_queries_business_context_len",
        ),
        CheckConstraint(
            "version >= 1",
            name="chk_saved_queries_version_positive",
        ),
        Index(
            "uq_saved_queries_owner_lower_name",
            "owner_id",
            func.lower(text("name")),
            unique=True,
        ),
        Index(
            "idx_saved_queries_owner_updated_id",
            "owner_id",
            text("updated_at DESC"),
            text("id DESC"),
        ),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    owner_id: Mapped[str] = mapped_column(String(128), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    business_context: Mapped[str | None] = mapped_column(Text, nullable=True)
    schema_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    query_settings: Mapped[dict[str, Any]] = mapped_column(
        _JSONB_VARIANT,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    version: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=1,
        server_default=text("1"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utc_now,
        server_default=text("CURRENT_TIMESTAMP"),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utc_now,
        server_default=text("CURRENT_TIMESTAMP"),
    )


# ---------------------------------------------------------------------------
# Cursor pagination helpers
# ---------------------------------------------------------------------------


def encode_pagination_cursor(timestamp: datetime, record_id: UUID) -> str:
    """Encode a deterministic opaque base64url cursor from ``(timestamp, id)``."""
    payload = json.dumps(
        {
            "t": _normalize_utc(timestamp).isoformat(),
            "id": str(record_id),
        },
        separators=(",", ":"),
    ).encode("utf-8")
    return base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")


def decode_pagination_cursor(cursor: str) -> tuple[datetime, UUID]:
    """Decode and strictly validate an opaque ``(timestamp, id)`` cursor."""
    cleaned = cursor.strip()
    if not cleaned or len(cleaned) > _MAX_CURSOR_LENGTH:
        raise ValueError("Invalid pagination cursor.")
    padding = "=" * (-len(cleaned) % 4)
    try:
        raw = base64.urlsafe_b64decode((cleaned + padding).encode("ascii"))
        parsed = json.loads(raw.decode("utf-8"))
        if not isinstance(parsed, dict) or set(parsed.keys()) != {"t", "id"}:
            raise ValueError("Invalid pagination cursor structure.")
        ts = datetime.fromisoformat(str(parsed["t"]))
        record_id = UUID(str(parsed["id"]))
        return _normalize_utc(ts), record_id
    except (ValueError, TypeError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("Invalid pagination cursor.") from exc


# ---------------------------------------------------------------------------
# Frozen Pydantic v2 DTOs (extra="forbid")
# ---------------------------------------------------------------------------


class _ImmutableMetadataDTO(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class PersistedQuerySettings(_ImmutableMetadataDTO):
    """Strictly allowlisted optional settings saved alongside history/bookmarks."""

    max_rows: int | None = Field(default=None, ge=1, le=1000)
    timeout_ms: int | None = Field(default=None, ge=100, le=30_000)
    include_explanation: bool | None = None
    force_schema_refresh: bool | None = None
    additional_masked_columns: tuple[str, ...] = ()

    @field_validator("additional_masked_columns")
    @classmethod
    def _validate_masked_columns(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        deduped: list[str] = []
        for item in value:
            _reject_disallowed_control_chars(item, "additional_masked_columns")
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

    def to_compact_dict(self) -> dict[str, Any]:
        """Serialize only explicitly configured options for compact JSONB storage."""
        data: dict[str, Any] = {}
        if self.max_rows is not None:
            data["max_rows"] = self.max_rows
        if self.timeout_ms is not None:
            data["timeout_ms"] = self.timeout_ms
        if self.include_explanation is not None:
            data["include_explanation"] = self.include_explanation
        if self.force_schema_refresh is not None:
            data["force_schema_refresh"] = self.force_schema_refresh
        if self.additional_masked_columns:
            data["additional_masked_columns"] = list(self.additional_masked_columns)
        return data


def _validate_required_question(value: str) -> str:
    _reject_disallowed_control_chars(value, "question", allow_newlines_and_tabs=True)
    cleaned = value.strip()
    if len(cleaned) < _MIN_QUESTION_LENGTH or len(cleaned) > _MAX_QUESTION_LENGTH:
        raise ValueError(
            f"question must be between {_MIN_QUESTION_LENGTH} and {_MAX_QUESTION_LENGTH} characters."
        )
    return cleaned


def _validate_optional_context(value: str | None) -> str | None:
    if value is None:
        return None
    _reject_disallowed_control_chars(
        value, "business_context", allow_newlines_and_tabs=True
    )
    cleaned = value.strip()
    if not cleaned:
        return None
    if len(cleaned) > _MAX_BUSINESS_CONTEXT_LENGTH:
        raise ValueError(
            f"business_context must not exceed {_MAX_BUSINESS_CONTEXT_LENGTH} characters."
        )
    return cleaned


def _validate_optional_schema_name(value: str | None) -> str | None:
    if value is None:
        return None
    _reject_disallowed_control_chars(
        value, "schema_name", allow_newlines_and_tabs=False
    )
    cleaned = value.strip()
    if not cleaned:
        return None
    if len(cleaned) > _MAX_SCHEMA_NAME_LENGTH:
        raise ValueError(
            f"schema_name must not exceed {_MAX_SCHEMA_NAME_LENGTH} characters."
        )
    return cleaned


def _validate_saved_name(value: str) -> str:
    _reject_disallowed_control_chars(value, "name", allow_newlines_and_tabs=False)
    cleaned = value.strip()
    if not cleaned or len(cleaned) > _MAX_SAVED_NAME_LENGTH:
        raise ValueError(
            f"name must be between 1 and {_MAX_SAVED_NAME_LENGTH} characters."
        )
    return cleaned


def _validate_optional_description(value: str | None) -> str | None:
    if value is None:
        return None
    _reject_disallowed_control_chars(
        value, "description", allow_newlines_and_tabs=True
    )
    cleaned = value.strip()
    if not cleaned:
        return None
    if len(cleaned) > _MAX_SAVED_DESCRIPTION_LENGTH:
        raise ValueError(
            f"description must not exceed {_MAX_SAVED_DESCRIPTION_LENGTH} characters."
        )
    return cleaned


class QueryHistoryCreate(_ImmutableMetadataDTO):
    """Input DTO for persisting one metadata-only query history entry."""

    request_id: str = Field(min_length=1, max_length=_MAX_REQUEST_ID_LENGTH)
    question: str
    business_context: str | None = None
    schema_name: str | None = None
    query_settings: PersistedQuerySettings = Field(
        default_factory=PersistedQuerySettings
    )
    database_name: str | None = Field(
        default=None, max_length=_MAX_DATABASE_NAME_LENGTH
    )
    generated_sql: str | None = None
    status: QueryHistoryStatus
    error_code: str | None = Field(default=None, max_length=_MAX_ERROR_CODE_LENGTH)
    row_count: int | None = Field(default=None, ge=0)
    truncated: bool | None = None
    execution_duration_ms: int | None = Field(default=None, ge=0)
    referenced_tables: tuple[str, ...] = ()
    masked_columns: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()

    @field_validator("request_id")
    @classmethod
    def _val_request_id(cls, value: str) -> str:
        _reject_disallowed_control_chars(
            value, "request_id", allow_newlines_and_tabs=False
        )
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("request_id must not be empty.")
        return cleaned

    @field_validator("question")
    @classmethod
    def _val_question(cls, value: str) -> str:
        return _validate_required_question(value)

    @field_validator("business_context")
    @classmethod
    def _val_context(cls, value: str | None) -> str | None:
        return _validate_optional_context(value)

    @field_validator("schema_name")
    @classmethod
    def _val_schema(cls, value: str | None) -> str | None:
        return _validate_optional_schema_name(value)

    @field_validator("generated_sql")
    @classmethod
    def _val_sql(cls, value: str | None) -> str | None:
        if value is None:
            return None
        _reject_disallowed_control_chars(
            value, "generated_sql", allow_newlines_and_tabs=True
        )
        cleaned = value.strip()
        return cleaned if cleaned else None


class QueryHistoryEntry(_ImmutableMetadataDTO):
    """Read DTO returned from repository/service for persisted query history."""

    id: UUID
    owner_id: str = Field(max_length=_MAX_OWNER_ID_LENGTH)
    request_id: str
    question: str
    business_context: str | None = None
    schema_name: str | None = None
    query_settings: PersistedQuerySettings
    database_name: str | None = None
    generated_sql: str | None = None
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
    def from_orm_record(cls, record: QueryHistoryRecord) -> "QueryHistoryEntry":
        return cls(
            id=record.id,
            owner_id=record.owner_id,
            request_id=record.request_id,
            question=record.question,
            business_context=record.business_context,
            schema_name=record.schema_name,
            query_settings=PersistedQuerySettings.model_validate(
                record.query_settings or {}
            ),
            database_name=record.database_name,
            generated_sql=record.generated_sql,
            status=QueryHistoryStatus(record.status),
            error_code=record.error_code,
            row_count=record.row_count,
            truncated=record.truncated,
            execution_duration_ms=record.execution_duration_ms,
            referenced_tables=tuple(record.referenced_tables or ()),
            masked_columns=tuple(record.masked_columns or ()),
            warnings=tuple(record.warnings or ()),
            created_at=_normalize_utc(record.created_at),
        )


class QueryHistoryPage(_ImmutableMetadataDTO):
    """Cursor-paginated slice of query history entries."""

    items: tuple[QueryHistoryEntry, ...]
    next_cursor: str | None = None
    has_more: bool = False


class SavedQueryCreate(_ImmutableMetadataDTO):
    """Input DTO for creating a saved query."""

    name: str
    description: str | None = None
    question: str
    business_context: str | None = None
    schema_name: str | None = None
    query_settings: PersistedQuerySettings = Field(
        default_factory=PersistedQuerySettings
    )

    @field_validator("name")
    @classmethod
    def _val_name(cls, value: str) -> str:
        return _validate_saved_name(value)

    @field_validator("description")
    @classmethod
    def _val_desc(cls, value: str | None) -> str | None:
        return _validate_optional_description(value)

    @field_validator("question")
    @classmethod
    def _val_question(cls, value: str) -> str:
        return _validate_required_question(value)

    @field_validator("business_context")
    @classmethod
    def _val_context(cls, value: str | None) -> str | None:
        return _validate_optional_context(value)

    @field_validator("schema_name")
    @classmethod
    def _val_schema(cls, value: str | None) -> str | None:
        return _validate_optional_schema_name(value)


class SavedQueryUpdate(_ImmutableMetadataDTO):
    """Partial update DTO requiring optimistic-concurrency ``expected_version``."""

    expected_version: int = Field(ge=1)
    name: str | None = None
    description: str | None = None
    clear_description: bool = False
    question: str | None = None
    business_context: str | None = None
    clear_business_context: bool = False
    schema_name: str | None = None
    clear_schema_name: bool = False
    query_settings: PersistedQuerySettings | None = None

    @field_validator("name")
    @classmethod
    def _val_name(cls, value: str | None) -> str | None:
        return None if value is None else _validate_saved_name(value)

    @field_validator("description")
    @classmethod
    def _val_desc(cls, value: str | None) -> str | None:
        return _validate_optional_description(value)

    @field_validator("question")
    @classmethod
    def _val_question(cls, value: str | None) -> str | None:
        return None if value is None else _validate_required_question(value)

    @field_validator("business_context")
    @classmethod
    def _val_context(cls, value: str | None) -> str | None:
        return _validate_optional_context(value)

    @field_validator("schema_name")
    @classmethod
    def _val_schema(cls, value: str | None) -> str | None:
        return _validate_optional_schema_name(value)


class SavedQueryEntry(_ImmutableMetadataDTO):
    """Read DTO returned from repository/service for persisted saved queries."""

    id: UUID
    owner_id: str = Field(max_length=_MAX_OWNER_ID_LENGTH)
    name: str
    description: str | None = None
    question: str
    business_context: str | None = None
    schema_name: str | None = None
    query_settings: PersistedQuerySettings
    version: int = Field(ge=1)
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_orm_record(cls, record: SavedQueryRecord) -> "SavedQueryEntry":
        return cls(
            id=record.id,
            owner_id=record.owner_id,
            name=record.name,
            description=record.description,
            question=record.question,
            business_context=record.business_context,
            schema_name=record.schema_name,
            query_settings=PersistedQuerySettings.model_validate(
                record.query_settings or {}
            ),
            version=record.version,
            created_at=_normalize_utc(record.created_at),
            updated_at=_normalize_utc(record.updated_at),
        )


class SavedQueryPage(_ImmutableMetadataDTO):
    """Cursor-paginated slice of saved queries."""

    items: tuple[SavedQueryEntry, ...]
    next_cursor: str | None = None
    has_more: bool = False
