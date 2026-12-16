"""Read-only SQLAlchemy schema introspection and thread-safe metadata caching."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
import threading
import time
from typing import Any
from weakref import WeakKeyDictionary

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine, Inspector
from sqlalchemy.exc import SQLAlchemyError

from backend.config import DatabaseConfigError, Settings, get_settings
from backend.database import create_db_engine, get_engine, wrap_database_error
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

_CacheKey = tuple[str, int, str, str]

_engine_token_lock = threading.Lock()
_engine_tokens: WeakKeyDictionary[Any, int] = WeakKeyDictionary()
_next_engine_token = 1


@dataclass(frozen=True)
class _CacheEntry:
    schema: DatabaseSchema
    created_at_monotonic: float


def _get_engine_token(engine: Engine) -> int:
    """Return a monotonic non-reused integer token for an Engine object."""
    global _next_engine_token
    with _engine_token_lock:
        try:
            existing = _engine_tokens.get(engine)
            if existing is not None:
                return existing
            token = _next_engine_token
            _next_engine_token += 1
            _engine_tokens[engine] = token
            return token
        except TypeError:
            return id(engine)


def _build_safe_engine_target(engine: Engine) -> str:
    """Build a credential-free target string identifying an Engine for cache isolation."""
    url = getattr(engine, "url", None)
    if url is not None and hasattr(url, "drivername"):
        driver = getattr(url, "drivername", None)
        username = getattr(url, "username", None)
        host = getattr(url, "host", None)
        port = getattr(url, "port", None)
        database = getattr(url, "database", None)
        if all(
            v is None or isinstance(v, (str, int))
            for v in (driver, username, host, port, database)
        ):
            user_part = f"{username}@" if username else ""
            host_part = host or ""
            port_part = f":{port}" if port is not None else ""
            db_part = database or ""
            return f"{driver or 'unknown'}://{user_part}{host_part}{port_part}/{db_part}"
    return f"engine:{type(engine).__name__}"


def _resolve_database_name(engine: Engine, active_settings: Settings) -> str:
    """Determine the target database name dynamically without hardcoding."""
    dialect = getattr(engine, "dialect", None)
    dialect_name = getattr(dialect, "name", None)

    if dialect_name == "postgresql":
        with engine.connect() as conn:
            db_name = conn.execute(text("SELECT current_database()")).scalar_one()
        if isinstance(db_name, str) and db_name.strip():
            return db_name.strip()

    url = getattr(engine, "url", None)
    url_database = getattr(url, "database", None)
    if isinstance(url_database, str) and url_database.strip():
        return url_database.strip()

    if active_settings.database_url is not None:
        try:
            parsed = active_settings.get_validated_database_url()
            if parsed.database:
                return parsed.database
        except DatabaseConfigError:
            pass

    if isinstance(dialect_name, str) and dialect_name.strip():
        return dialect_name.strip()

    return "unknown"


def _compile_column_type(raw_type: Any, dialect: Any) -> str:
    """Render SQLAlchemy column types cleanly, preserving dialect specifics like TIMESTAMPTZ."""
    if hasattr(raw_type, "compile") and dialect is not None:
        try:
            compiled = str(raw_type.compile(dialect=dialect)).strip()
            if compiled:
                return compiled
        except Exception:
            pass
    return str(raw_type)


def _extract_indexes(
    inspector: Inspector,
    table_name: str,
    schema_name: str,
) -> tuple[list[IndexMetadata], set[str], list[frozenset[str]]]:
    """Extract indexes while distinguishing partial/expression unique indexes."""
    raw_indexes = inspector.get_indexes(table_name, schema=schema_name) or []
    indexes: list[IndexMetadata] = []
    single_col_unique_from_idx: set[str] = set()
    full_unique_sets: list[frozenset[str]] = []

    for raw_idx in raw_indexes:
        name = raw_idx.get("name")
        if not isinstance(name, str) or not name.strip():
            continue

        dialect_options = raw_idx.get("dialect_options") or {}
        raw_cols = raw_idx.get("column_names") or ()
        is_expression = bool(raw_idx.get("expressions")) or any(
            col is None for col in raw_cols
        )
        is_partial = any(
            isinstance(key, str) and (key == "where" or key.endswith("_where"))
            for key in dialect_options
        )
        is_invalid = bool(dialect_options.get("postgresql_invalid", False))
        is_unique = bool(raw_idx.get("unique", False))

        columns = tuple(
            col.strip()
            for col in raw_cols
            if isinstance(col, str) and col.strip()
        )
        if not columns and not is_expression:
            continue

        index_model = IndexMetadata(
            name=name,
            columns=columns,
            unique=is_unique,
            is_partial=is_partial,
            is_expression=is_expression,
        )
        indexes.append(index_model)

        # Partial, expression, or invalid unique indexes do not guarantee column-wide uniqueness.
        if is_unique and not is_partial and not is_expression and not is_invalid and columns:
            full_unique_sets.append(frozenset(columns))
            if len(columns) == 1:
                single_col_unique_from_idx.add(columns[0])

    return indexes, single_col_unique_from_idx, full_unique_sets


def _extract_unique_constraints(
    inspector: Inspector,
    table_name: str,
    schema_name: str,
) -> tuple[list[UniqueConstraintMetadata], set[str], list[frozenset[str]]]:
    """Extract explicit UNIQUE constraints and single/composite unique column sets."""
    raw_uniques = inspector.get_unique_constraints(table_name, schema=schema_name) or []
    constraints: list[UniqueConstraintMetadata] = []
    single_col_unique: set[str] = set()
    unique_sets: list[frozenset[str]] = []

    for raw_uq in raw_uniques:
        cols = tuple(
            col.strip()
            for col in (raw_uq.get("column_names") or ())
            if isinstance(col, str) and col.strip()
        )
        if not cols:
            continue
        constraints.append(
            UniqueConstraintMetadata(
                constraint_name=raw_uq.get("name"),
                columns=cols,
            )
        )
        unique_sets.append(frozenset(cols))
        if len(cols) == 1:
            single_col_unique.add(cols[0])

    return constraints, single_col_unique, unique_sets


def _extract_foreign_keys(
    inspector: Inspector,
    table_name: str,
    schema_name: str,
) -> list[ForeignKeyMetadata]:
    """Extract single-column and composite foreign-key constraints."""
    raw_fks = inspector.get_foreign_keys(table_name, schema=schema_name) or []
    foreign_keys: list[ForeignKeyMetadata] = []
    for raw_fk in raw_fks:
        constrained_cols = tuple(
            col.strip()
            for col in (raw_fk.get("constrained_columns") or ())
            if isinstance(col, str) and col.strip()
        )
        referred_cols = tuple(
            col.strip()
            for col in (raw_fk.get("referred_columns") or ())
            if isinstance(col, str) and col.strip()
        )
        referred_table = raw_fk.get("referred_table")
        if not constrained_cols or not referred_cols or not isinstance(referred_table, str):
            continue

        options = raw_fk.get("options") or {}
        foreign_keys.append(
            ForeignKeyMetadata(
                constraint_name=raw_fk.get("name"),
                constrained_columns=constrained_cols,
                referred_schema=raw_fk.get("referred_schema"),
                referred_table=referred_table,
                referred_columns=referred_cols,
                on_delete=options.get("ondelete"),
                on_update=options.get("onupdate"),
            )
        )
    return foreign_keys


def _extract_check_constraints(
    inspector: Inspector,
    table_name: str,
    schema_name: str,
) -> list[CheckConstraintMetadata]:
    """Extract CHECK constraints when supported by the SQLAlchemy dialect."""
    if not hasattr(inspector, "get_check_constraints"):
        return []
    try:
        raw_checks = inspector.get_check_constraints(table_name, schema=schema_name) or []
    except NotImplementedError:
        return []

    checks: list[CheckConstraintMetadata] = []
    for raw_chk in raw_checks:
        sqltext = raw_chk.get("sqltext")
        if isinstance(sqltext, str) and sqltext.strip():
            checks.append(
                CheckConstraintMetadata(
                    constraint_name=raw_chk.get("name"),
                    sqltext=sqltext,
                )
            )
    return checks


def _extract_table_comment(
    inspector: Inspector,
    table_name: str,
    schema_name: str,
) -> str | None:
    """Extract table comment when supported by the SQLAlchemy dialect."""
    if not hasattr(inspector, "get_table_comment"):
        return None
    try:
        comment_info = inspector.get_table_comment(table_name, schema=schema_name)
    except NotImplementedError:
        return None
    if isinstance(comment_info, Mapping):
        text_val = comment_info.get("text")
        if isinstance(text_val, str) and text_val.strip():
            return text_val
    return None


def _introspect_table(
    inspector: Inspector,
    dialect: Any,
    table_name: str,
    schema_name: str,
) -> tuple[TableMetadata, list[frozenset[str]]]:
    """Reflect a single table and return its metadata plus full unique key sets."""
    pk_info = inspector.get_pk_constraint(table_name, schema=schema_name) or {}
    pk_columns = tuple(
        col.strip()
        for col in (pk_info.get("constrained_columns") or ())
        if isinstance(col, str) and col.strip()
    )
    pk_name = pk_info.get("name")
    pk_set = set(pk_columns)

    unique_constraints, uq_single_cols, uq_sets = _extract_unique_constraints(
        inspector, table_name, schema_name
    )
    indexes, idx_single_cols, idx_unique_sets = _extract_indexes(
        inspector, table_name, schema_name
    )
    full_unique_col_names = uq_single_cols | idx_single_cols

    full_unique_key_sets: list[frozenset[str]] = []
    if pk_columns:
        full_unique_key_sets.append(frozenset(pk_columns))
    full_unique_key_sets.extend(uq_sets)
    full_unique_key_sets.extend(idx_unique_sets)

    raw_columns = inspector.get_columns(table_name, schema=schema_name) or []
    columns: list[ColumnMetadata] = []
    for raw_col in raw_columns:
        col_name = raw_col["name"]
        raw_default = raw_col.get("default")
        raw_comment = raw_col.get("comment")
        columns.append(
            ColumnMetadata(
                name=col_name,
                data_type=_compile_column_type(raw_col["type"], dialect),
                nullable=bool(raw_col.get("nullable", True)),
                default=str(raw_default) if raw_default is not None else None,
                autoincrement=bool(raw_col.get("autoincrement", False)),
                is_identity=raw_col.get("identity") is not None,
                is_primary_key=col_name in pk_set,
                is_unique=col_name in full_unique_col_names,
                comment=raw_comment if isinstance(raw_comment, str) and raw_comment.strip() else None,
            )
        )

    foreign_keys = _extract_foreign_keys(inspector, table_name, schema_name)
    check_constraints = _extract_check_constraints(inspector, table_name, schema_name)
    table_comment = _extract_table_comment(inspector, table_name, schema_name)

    table_meta = TableMetadata(
        schema_name=schema_name,
        table_name=table_name,
        columns=tuple(columns),
        primary_key=pk_columns,
        primary_key_name=pk_name if isinstance(pk_name, str) else None,
        foreign_keys=tuple(foreign_keys),
        unique_constraints=tuple(unique_constraints),
        indexes=tuple(indexes),
        check_constraints=tuple(check_constraints),
        comment=table_comment,
    )
    return table_meta, full_unique_key_sets


def _build_relationships(
    tables: Mapping[str, TableMetadata],
    unique_key_sets_by_table: Mapping[str, list[frozenset[str]]],
) -> tuple[RelationshipMetadata, ...]:
    """Derive directional relationships from foreign keys and uniqueness guarantees."""
    relationships: list[RelationshipMetadata] = []
    seen: set[RelationshipMetadata] = set()

    for table in tables.values():
        table_unique_sets = unique_key_sets_by_table.get(table.table_name, [])
        for fk in table.foreign_keys:
            fk_col_set = frozenset(fk.constrained_columns)
            is_one_to_one = any(
                len(key_set) == len(fk.constrained_columns) and key_set == fk_col_set
                for key_set in table_unique_sets
            )

            forward_type: RelationshipType = "one_to_one" if is_one_to_one else "many_to_one"
            reverse_type: RelationshipType = "one_to_one" if is_one_to_one else "one_to_many"

            forward = RelationshipMetadata(
                from_table=table.table_name,
                from_columns=fk.constrained_columns,
                to_table=fk.referred_table,
                to_columns=fk.referred_columns,
                relationship_type=forward_type,
                constraint_name=fk.constraint_name,
            )
            reverse = RelationshipMetadata(
                from_table=fk.referred_table,
                from_columns=fk.referred_columns,
                to_table=table.table_name,
                to_columns=fk.constrained_columns,
                relationship_type=reverse_type,
                constraint_name=fk.constraint_name,
            )

            for rel in (forward, reverse):
                if rel not in seen:
                    seen.add(rel)
                    relationships.append(rel)

    return tuple(relationships)


class SchemaIntrospector:
    """Service that reflects PostgreSQL metadata into deeply immutable Pydantic models."""

    def __init__(
        self,
        engine: Engine | None = None,
        settings: Settings | None = None,
        *,
        schema_name: str | None = None,
        cache_ttl_seconds: int | None = None,
    ) -> None:
        if cache_ttl_seconds is not None and cache_ttl_seconds < 0:
            raise ValueError("cache_ttl_seconds must be greater than or equal to 0.")
        self._engine = engine
        self._settings = settings
        self._schema_name = schema_name
        self._cache_ttl_seconds = cache_ttl_seconds
        self._lock = threading.RLock()
        self._cache: dict[_CacheKey, _CacheEntry] = {}

    def clear_cache(self) -> None:
        """Invalidate all cached schema snapshots held by this introspector."""
        with self._lock:
            self._cache.clear()

    def _resolve_settings_and_schema(
        self,
        settings_override: Settings | None,
        schema_override: str | None,
        ttl_override: int | None,
    ) -> tuple[Settings, str, int, bool]:
        using_default_settings = settings_override is None and self._settings is None
        active_settings = settings_override or self._settings or get_settings()
        raw_schema = (
            schema_override
            if schema_override is not None
            else (self._schema_name if self._schema_name is not None else active_settings.db_schema)
        )
        cleaned_schema = raw_schema.strip()
        if not cleaned_schema:
            raise ValueError("schema_name must not be empty.")

        active_ttl = (
            ttl_override
            if ttl_override is not None
            else (
                self._cache_ttl_seconds
                if self._cache_ttl_seconds is not None
                else active_settings.schema_cache_ttl_seconds
            )
        )
        if active_ttl < 0:
            raise ValueError("cache_ttl_seconds must be greater than or equal to 0.")

        return active_settings, cleaned_schema, active_ttl, using_default_settings

    def _resolve_cache_key(
        self,
        *,
        engine: Engine | None,
        settings: Settings,
        schema_name: str,
        using_default_settings: bool,
    ) -> tuple[_CacheKey, Engine | None]:
        """Build a credential-free cache key distinguishing engine instance, target, and schema."""
        if engine is not None:
            safe_target = _build_safe_engine_target(engine)
            return ("engine", _get_engine_token(engine), safe_target, schema_name), engine

        if not using_default_settings:
            safe_target = settings.get_safe_database_target()
            return ("settings", 0, safe_target, schema_name), None

        shared_engine = get_engine()
        safe_target = _build_safe_engine_target(shared_engine)
        return ("engine", _get_engine_token(shared_engine), safe_target, schema_name), shared_engine

    def introspect(
        self,
        *,
        engine: Engine | None = None,
        settings: Settings | None = None,
        schema_name: str | None = None,
        force_refresh: bool = False,
        cache_ttl_seconds: int | None = None,
    ) -> DatabaseSchema:
        """Introspect the configured database schema with thread-safe TTL caching."""
        active_settings, resolved_schema, active_ttl, using_default_settings = (
            self._resolve_settings_and_schema(
                settings_override=settings,
                schema_override=schema_name,
                ttl_override=cache_ttl_seconds,
            )
        )
        effective_engine = engine if engine is not None else self._engine

        with self._lock:
            temporary_engine: Engine | None = None
            target_engine: Engine | None = effective_engine
            try:
                cache_key, resolved_engine = self._resolve_cache_key(
                    engine=effective_engine,
                    settings=active_settings,
                    schema_name=resolved_schema,
                    using_default_settings=using_default_settings,
                )
                target_engine = resolved_engine

                if active_ttl > 0 and not force_refresh:
                    cached = self._cache.get(cache_key)
                    if cached is not None:
                        age = time.monotonic() - cached.created_at_monotonic
                        if age < active_ttl:
                            return cached.schema
                        self._cache.pop(cache_key, None)

                if target_engine is None:
                    temporary_engine = create_db_engine(active_settings)
                    target_engine = temporary_engine

                schema = self._reflect_schema(
                    engine=target_engine,
                    active_settings=active_settings,
                    schema_name=resolved_schema,
                )

                if active_ttl > 0:
                    self._cache[cache_key] = _CacheEntry(
                        schema=schema,
                        created_at_monotonic=time.monotonic(),
                    )
                return schema
            except (DatabaseConfigError, SQLAlchemyError) as exc:
                raise wrap_database_error(
                    exc,
                    settings=active_settings,
                    engine=target_engine,
                ) from None
            finally:
                if temporary_engine is not None:
                    temporary_engine.dispose()

    def _reflect_schema(
        self,
        *,
        engine: Engine,
        active_settings: Settings,
        schema_name: str,
    ) -> DatabaseSchema:
        """Execute read-only SQLAlchemy inspection against the target engine."""
        inspector = inspect(engine)
        dialect = getattr(engine, "dialect", None)
        dialect_name = getattr(dialect, "name", None)
        resolved_dialect = (
            dialect_name.strip()
            if isinstance(dialect_name, str) and dialect_name.strip()
            else "postgresql"
        )
        database_name = _resolve_database_name(engine, active_settings)

        raw_table_names = inspector.get_table_names(schema=schema_name) or []
        table_names = sorted(
            name.strip()
            for name in raw_table_names
            if isinstance(name, str) and name.strip()
        )

        tables: dict[str, TableMetadata] = {}
        unique_key_sets_by_table: dict[str, list[frozenset[str]]] = {}

        for table_name in table_names:
            table_meta, unique_sets = _introspect_table(
                inspector=inspector,
                dialect=dialect,
                table_name=table_name,
                schema_name=schema_name,
            )
            tables[table_name] = table_meta
            unique_key_sets_by_table[table_name] = unique_sets

        relationships = _build_relationships(tables, unique_key_sets_by_table)

        return DatabaseSchema(
            database_name=database_name,
            schema_name=schema_name,
            dialect=resolved_dialect,
            tables=tables,
            relationships=relationships,
            introspected_at=datetime.now(timezone.utc),
        )


_default_introspector = SchemaIntrospector()


def get_schema_metadata(
    *,
    engine: Engine | None = None,
    settings: Settings | None = None,
    schema_name: str | None = None,
    force_refresh: bool = False,
    cache_ttl_seconds: int | None = None,
) -> DatabaseSchema:
    """Return cached or freshly introspected metadata for the configured database schema."""
    return _default_introspector.introspect(
        engine=engine,
        settings=settings,
        schema_name=schema_name,
        force_refresh=force_refresh,
        cache_ttl_seconds=cache_ttl_seconds,
    )


def clear_schema_cache() -> None:
    """Invalidate the shared in-memory schema metadata cache."""
    _default_introspector.clear_cache()
