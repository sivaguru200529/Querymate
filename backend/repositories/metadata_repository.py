"""Workspace-scoped SQLAlchemy 2.x repository for ``querymate_meta`` tables.

All methods:
- Require an explicit ``owner_id`` supplied by server-side code (never browser input).
- Use strictly parameterized SQLAlchemy expressions.
- Escape ``ILIKE`` wildcards (``\\``, ``%``, ``_``) on search terms.
- Map PostgreSQL/SQLite ``IntegrityError`` constraint failures into clean domain
  exceptions without exposing raw SQL, credentials, or exception tracebacks.
"""

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import and_, delete, func, or_, select, tuple_, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from backend.metadata_database import (
    MetadataDatabaseUnavailableError,
    get_metadata_db_session,
)
from backend.models.metadata import (
    QueryHistoryCreate,
    QueryHistoryEntry,
    QueryHistoryPage,
    QueryHistoryRecord,
    QueryHistoryStatus,
    SavedQueryCreate,
    SavedQueryEntry,
    SavedQueryPage,
    SavedQueryRecord,
    SavedQueryUpdate,
    decode_pagination_cursor,
    encode_pagination_cursor,
)

_MAX_PAGE_LIMIT = 100
_DEFAULT_HISTORY_LIMIT = 25
_DEFAULT_SAVED_LIMIT = 50
_MAX_SEARCH_LENGTH = 200


class MetadataRepositoryError(RuntimeError):
    """Base exception for metadata persistence repository failures."""


class MetadataRecordNotFoundError(MetadataRepositoryError):
    """Raised when a requested record does not exist within the workspace."""


class DuplicateHistoryRequestError(MetadataRepositoryError):
    """Raised when a history record with the same ``(owner_id, request_id)`` exists."""


class DuplicateSavedQueryNameError(MetadataRepositoryError):
    """Raised when a saved-query name collides case-insensitively in the workspace."""


class SavedQueryVersionConflictError(MetadataRepositoryError):
    """Raised when optimistic-concurrency ``expected_version`` does not match."""


def escape_like_pattern(term: str) -> str:
    """Escape SQL LIKE wildcards so user search terms match literally."""
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _require_owner_id(owner_id: str) -> str:
    if not isinstance(owner_id, str):
        raise ValueError("owner_id must be a string.")
    cleaned = owner_id.strip()
    if not cleaned or len(cleaned) > 128:
        raise ValueError("owner_id must be a non-empty identifier (<= 128 chars).")
    return cleaned


def _validate_limit(limit: int, default_value: int) -> int:
    if limit is None:
        return default_value
    if not isinstance(limit, int) or isinstance(limit, bool):
        raise ValueError("limit must be an integer.")
    if limit < 1 or limit > _MAX_PAGE_LIMIT:
        raise ValueError(f"limit must be between 1 and {_MAX_PAGE_LIMIT}.")
    return limit


def _clean_search(search: str | None) -> str | None:
    if search is None:
        return None
    cleaned = search.strip()
    if not cleaned:
        return None
    if len(cleaned) > _MAX_SEARCH_LENGTH:
        raise ValueError(f"search term must not exceed {_MAX_SEARCH_LENGTH} characters.")
    return cleaned


def _is_unique_violation(exc: IntegrityError, constraint_hint: str) -> bool:
    orig_msg = str(getattr(exc, "orig", exc)).lower()
    if constraint_hint.lower() in orig_msg:
        return True
    sqlstate = getattr(getattr(exc, "orig", None), "sqlstate", None)
    return sqlstate == "23505"


class MetadataRepository:
    """Parameterized repository operating strictly inside ``querymate_meta``."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def _session(self):
        return get_metadata_db_session(self._session_factory)

    # -----------------------------------------------------------------------
    # Query History
    # -----------------------------------------------------------------------

    def create_query_history(
        self,
        *,
        owner_id: str,
        payload: QueryHistoryCreate,
    ) -> QueryHistoryEntry:
        """Persist a single metadata-only query history entry."""
        clean_owner = _require_owner_id(owner_id)
        record = QueryHistoryRecord(
            owner_id=clean_owner,
            request_id=payload.request_id,
            question=payload.question,
            business_context=payload.business_context,
            schema_name=payload.schema_name,
            query_settings=payload.query_settings.to_compact_dict(),
            database_name=payload.database_name,
            generated_sql=payload.generated_sql,
            status=payload.status.value,
            error_code=payload.error_code,
            row_count=payload.row_count,
            truncated=payload.truncated,
            execution_duration_ms=payload.execution_duration_ms,
            referenced_tables=list(payload.referenced_tables),
            masked_columns=list(payload.masked_columns),
            warnings=list(payload.warnings),
            created_at=datetime.now(timezone.utc),
        )
        try:
            with self._session() as session:
                session.add(record)
                session.flush()
                return QueryHistoryEntry.from_orm_record(record)
        except IntegrityError as exc:
            if _is_unique_violation(exc, "uq_query_history_owner_request_id") or (
                "request_id" in str(getattr(exc, "orig", exc)).lower()
            ):
                raise DuplicateHistoryRequestError(
                    "A query history record with this request_id already exists."
                ) from None
            raise MetadataRepositoryError(
                "Query history record violated a database constraint."
            ) from None
        except SQLAlchemyError as exc:
            raise MetadataDatabaseUnavailableError(
                "Unable to persist query history record."
            ) from exc

    def get_query_history(
        self,
        *,
        owner_id: str,
        history_id: UUID,
    ) -> QueryHistoryEntry | None:
        """Fetch a single history entry scoped strictly to ``owner_id``."""
        clean_owner = _require_owner_id(owner_id)
        stmt = select(QueryHistoryRecord).where(
            QueryHistoryRecord.owner_id == clean_owner,
            QueryHistoryRecord.id == history_id,
        )
        try:
            with self._session() as session:
                record = session.execute(stmt).scalar_one_or_none()
                return (
                    QueryHistoryEntry.from_orm_record(record)
                    if record is not None
                    else None
                )
        except SQLAlchemyError as exc:
            raise MetadataDatabaseUnavailableError(
                "Unable to retrieve query history record."
            ) from exc

    def list_query_history(
        self,
        *,
        owner_id: str,
        limit: int = _DEFAULT_HISTORY_LIMIT,
        cursor: str | None = None,
        status: QueryHistoryStatus | None = None,
        search: str | None = None,
    ) -> QueryHistoryPage:
        """List workspace history newest-first using ``(created_at, id)`` cursor paging."""
        clean_owner = _require_owner_id(owner_id)
        page_limit = _validate_limit(limit, _DEFAULT_HISTORY_LIMIT)
        clean_search = _clean_search(search)

        conditions = [QueryHistoryRecord.owner_id == clean_owner]
        if status is not None:
            conditions.append(QueryHistoryRecord.status == status.value)
        if clean_search is not None:
            pattern = f"%{escape_like_pattern(clean_search)}%"
            conditions.append(
                or_(
                    QueryHistoryRecord.question.ilike(pattern, escape="\\"),
                    QueryHistoryRecord.business_context.ilike(pattern, escape="\\"),
                )
            )
        if cursor is not None and cursor.strip():
            cursor_ts, cursor_id = decode_pagination_cursor(cursor)
            conditions.append(
                tuple_(QueryHistoryRecord.created_at, QueryHistoryRecord.id)
                < (cursor_ts, cursor_id)
            )

        stmt = (
            select(QueryHistoryRecord)
            .where(and_(*conditions))
            .order_by(
                QueryHistoryRecord.created_at.desc(),
                QueryHistoryRecord.id.desc(),
            )
            .limit(page_limit + 1)
        )
        try:
            with self._session() as session:
                rows = list(session.execute(stmt).scalars().all())
        except SQLAlchemyError as exc:
            raise MetadataDatabaseUnavailableError(
                "Unable to list query history records."
            ) from exc

        has_more = len(rows) > page_limit
        visible_rows = rows[:page_limit]
        items = tuple(QueryHistoryEntry.from_orm_record(r) for r in visible_rows)
        next_cursor = (
            encode_pagination_cursor(items[-1].created_at, items[-1].id)
            if has_more and items
            else None
        )
        return QueryHistoryPage(
            items=items,
            next_cursor=next_cursor,
            has_more=has_more,
        )

    def delete_query_history(
        self,
        *,
        owner_id: str,
        history_id: UUID,
    ) -> bool:
        """Delete one workspace history entry; returns True when a row was removed."""
        clean_owner = _require_owner_id(owner_id)
        stmt = delete(QueryHistoryRecord).where(
            QueryHistoryRecord.owner_id == clean_owner,
            QueryHistoryRecord.id == history_id,
        )
        try:
            with self._session() as session:
                result = session.execute(stmt)
                return bool(result.rowcount and result.rowcount > 0)
        except SQLAlchemyError as exc:
            raise MetadataDatabaseUnavailableError(
                "Unable to delete query history record."
            ) from exc

    def delete_all_query_history(self, *, owner_id: str) -> int:
        """Delete all history records belonging strictly to ``owner_id``."""
        clean_owner = _require_owner_id(owner_id)
        stmt = delete(QueryHistoryRecord).where(
            QueryHistoryRecord.owner_id == clean_owner
        )
        try:
            with self._session() as session:
                result = session.execute(stmt)
                return int(result.rowcount or 0)
        except SQLAlchemyError as exc:
            raise MetadataDatabaseUnavailableError(
                "Unable to clear query history records."
            ) from exc

    # -----------------------------------------------------------------------
    # Saved Queries
    # -----------------------------------------------------------------------

    def create_saved_query(
        self,
        *,
        owner_id: str,
        payload: SavedQueryCreate,
    ) -> SavedQueryEntry:
        """Persist a new saved-query template (case-insensitive unique name per owner)."""
        clean_owner = _require_owner_id(owner_id)
        now = datetime.now(timezone.utc)
        record = SavedQueryRecord(
            owner_id=clean_owner,
            name=payload.name,
            description=payload.description,
            question=payload.question,
            business_context=payload.business_context,
            schema_name=payload.schema_name,
            query_settings=payload.query_settings.to_compact_dict(),
            version=1,
            created_at=now,
            updated_at=now,
        )
        try:
            with self._session() as session:
                session.add(record)
                session.flush()
                return SavedQueryEntry.from_orm_record(record)
        except IntegrityError as exc:
            if _is_unique_violation(exc, "uq_saved_queries_owner_lower_name") or (
                "unique" in str(getattr(exc, "orig", exc)).lower()
            ):
                raise DuplicateSavedQueryNameError(
                    "A saved query with this name already exists in this workspace."
                ) from None
            raise MetadataRepositoryError(
                "Saved query violated a database constraint."
            ) from None
        except SQLAlchemyError as exc:
            raise MetadataDatabaseUnavailableError(
                "Unable to create saved query."
            ) from exc

    def get_saved_query(
        self,
        *,
        owner_id: str,
        saved_query_id: UUID,
    ) -> SavedQueryEntry | None:
        """Fetch a single saved query scoped strictly to ``owner_id``."""
        clean_owner = _require_owner_id(owner_id)
        stmt = select(SavedQueryRecord).where(
            SavedQueryRecord.owner_id == clean_owner,
            SavedQueryRecord.id == saved_query_id,
        )
        try:
            with self._session() as session:
                record = session.execute(stmt).scalar_one_or_none()
                return (
                    SavedQueryEntry.from_orm_record(record)
                    if record is not None
                    else None
                )
        except SQLAlchemyError as exc:
            raise MetadataDatabaseUnavailableError(
                "Unable to retrieve saved query."
            ) from exc

    def list_saved_queries(
        self,
        *,
        owner_id: str,
        limit: int = _DEFAULT_SAVED_LIMIT,
        cursor: str | None = None,
        search: str | None = None,
    ) -> SavedQueryPage:
        """List saved queries newest-updated first using ``(updated_at, id)`` cursor paging."""
        clean_owner = _require_owner_id(owner_id)
        page_limit = _validate_limit(limit, _DEFAULT_SAVED_LIMIT)
        clean_search = _clean_search(search)

        conditions = [SavedQueryRecord.owner_id == clean_owner]
        if clean_search is not None:
            pattern = f"%{escape_like_pattern(clean_search)}%"
            conditions.append(
                or_(
                    SavedQueryRecord.name.ilike(pattern, escape="\\"),
                    SavedQueryRecord.description.ilike(pattern, escape="\\"),
                    SavedQueryRecord.question.ilike(pattern, escape="\\"),
                )
            )
        if cursor is not None and cursor.strip():
            cursor_ts, cursor_id = decode_pagination_cursor(cursor)
            conditions.append(
                tuple_(SavedQueryRecord.updated_at, SavedQueryRecord.id)
                < (cursor_ts, cursor_id)
            )

        stmt = (
            select(SavedQueryRecord)
            .where(and_(*conditions))
            .order_by(
                SavedQueryRecord.updated_at.desc(),
                SavedQueryRecord.id.desc(),
            )
            .limit(page_limit + 1)
        )
        try:
            with self._session() as session:
                rows = list(session.execute(stmt).scalars().all())
        except SQLAlchemyError as exc:
            raise MetadataDatabaseUnavailableError(
                "Unable to list saved queries."
            ) from exc

        has_more = len(rows) > page_limit
        visible_rows = rows[:page_limit]
        items = tuple(SavedQueryEntry.from_orm_record(r) for r in visible_rows)
        next_cursor = (
            encode_pagination_cursor(items[-1].updated_at, items[-1].id)
            if has_more and items
            else None
        )
        return SavedQueryPage(
            items=items,
            next_cursor=next_cursor,
            has_more=has_more,
        )

    def update_saved_query(
        self,
        *,
        owner_id: str,
        saved_query_id: UUID,
        payload: SavedQueryUpdate,
    ) -> SavedQueryEntry:
        """Atomically update a saved query enforcing ``expected_version`` concurrency."""
        clean_owner = _require_owner_id(owner_id)
        values: dict[str, object] = {
            "version": SavedQueryRecord.version + 1,
            "updated_at": datetime.now(timezone.utc),
        }

        if payload.name is not None:
            values["name"] = payload.name
        if payload.clear_description:
            values["description"] = None
        elif payload.description is not None:
            values["description"] = payload.description
        if payload.question is not None:
            values["question"] = payload.question
        if payload.clear_business_context:
            values["business_context"] = None
        elif payload.business_context is not None:
            values["business_context"] = payload.business_context
        if payload.clear_schema_name:
            values["schema_name"] = None
        elif payload.schema_name is not None:
            values["schema_name"] = payload.schema_name
        if payload.query_settings is not None:
            values["query_settings"] = payload.query_settings.to_compact_dict()

        stmt = (
            update(SavedQueryRecord)
            .where(
                SavedQueryRecord.owner_id == clean_owner,
                SavedQueryRecord.id == saved_query_id,
                SavedQueryRecord.version == payload.expected_version,
            )
            .values(**values)
        )
        try:
            with self._session() as session:
                result = session.execute(stmt)
                if not result.rowcount:
                    exists = session.execute(
                        select(SavedQueryRecord.id).where(
                            SavedQueryRecord.owner_id == clean_owner,
                            SavedQueryRecord.id == saved_query_id,
                        )
                    ).scalar_one_or_none()
                    if exists is None:
                        raise MetadataRecordNotFoundError(
                            "Saved query was not found in this workspace."
                        )
                    raise SavedQueryVersionConflictError(
                        "Saved query was modified by another request. Refresh and retry."
                    )

                updated = session.execute(
                    select(SavedQueryRecord).where(
                        SavedQueryRecord.owner_id == clean_owner,
                        SavedQueryRecord.id == saved_query_id,
                    )
                ).scalar_one()
                return SavedQueryEntry.from_orm_record(updated)
        except IntegrityError as exc:
            if _is_unique_violation(exc, "uq_saved_queries_owner_lower_name") or (
                "unique" in str(getattr(exc, "orig", exc)).lower()
            ):
                raise DuplicateSavedQueryNameError(
                    "A saved query with this name already exists in this workspace."
                ) from None
            raise MetadataRepositoryError(
                "Saved query update violated a database constraint."
            ) from None
        except SQLAlchemyError as exc:
            raise MetadataDatabaseUnavailableError(
                "Unable to update saved query."
            ) from exc

    def delete_saved_query(
        self,
        *,
        owner_id: str,
        saved_query_id: UUID,
    ) -> bool:
        """Delete one saved query scoped strictly to ``owner_id``."""
        clean_owner = _require_owner_id(owner_id)
        stmt = delete(SavedQueryRecord).where(
            SavedQueryRecord.owner_id == clean_owner,
            SavedQueryRecord.id == saved_query_id,
        )
        try:
            with self._session() as session:
                result = session.execute(stmt)
                return bool(result.rowcount and result.rowcount > 0)
        except SQLAlchemyError as exc:
            raise MetadataDatabaseUnavailableError(
                "Unable to delete saved query."
            ) from exc
