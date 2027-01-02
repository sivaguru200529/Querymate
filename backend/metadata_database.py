"""Isolated SQLAlchemy 2.x engine and session management for QueryMate metadata persistence.

Deliberately separated from ``backend.database`` so:
- The business read-only engine (``DATABASE_URL`` / ``querymate_app``) and the
  metadata read/write engine (``METADATA_DATABASE_URL`` / ``querymate_meta_app``)
  never share pools, credentials, or lifecycle.
- Missing ``METADATA_DATABASE_URL`` never breaks existing NL2SQL/schema/query
  endpoints and never falls back to ``DATABASE_URL``.
- Migrations never execute automatically during application startup.
"""

from collections.abc import Iterator
from contextlib import contextmanager
import threading
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from backend.config import (
    DatabaseConfigError,
    MetadataDatabaseConfigError,
    Settings,
    get_settings,
)
from backend.database import sanitize_error_message

_lock = threading.RLock()
_metadata_engine: Engine | None = None
_metadata_session_factory: sessionmaker[Session] | None = None


class MetadataDatabaseUnavailableError(RuntimeError):
    """Raised when metadata persistence is unconfigured or unreachable."""


def _extract_metadata_secrets(
    settings: Settings | None = None,
    engine: Engine | None = None,
) -> list[str]:
    """Collect metadata DB credential substrings solely for error scrubbing."""
    candidates: list[str] = []
    if settings is not None and settings.metadata_database_url is not None:
        raw_secret = settings.metadata_database_url.get_secret_value().strip()
        if raw_secret:
            candidates.append(raw_secret)
            try:
                parsed = settings.get_validated_metadata_database_url()
                if isinstance(parsed.password, str) and parsed.password:
                    candidates.append(parsed.password)
            except DatabaseConfigError:
                pass
    if engine is not None:
        engine_url = getattr(engine, "url", None)
        engine_password = getattr(engine_url, "password", None)
        if isinstance(engine_password, str) and engine_password:
            candidates.append(engine_password)
    unique: list[str] = []
    for item in candidates:
        if item not in unique:
            unique.append(item)
    return unique


def _wrap_metadata_error(
    error: Exception,
    *,
    settings: Settings | None = None,
    engine: Engine | None = None,
) -> MetadataDatabaseUnavailableError:
    """Wrap metadata database errors without leaking URLs, passwords, or details."""
    if isinstance(error, MetadataDatabaseConfigError):
        return MetadataDatabaseUnavailableError(str(error))

    secrets = _extract_metadata_secrets(settings=settings, engine=engine)
    sanitized = sanitize_error_message(error, secrets)
    lowered = sanitized.lower()

    if "password authentication failed" in lowered or "fe_sendauth" in lowered:
        return MetadataDatabaseUnavailableError(
            "Metadata PostgreSQL authentication failed. Verify metadata role credentials."
        )
    if (
        "connection refused" in lowered
        or "timed out" in lowered
        or "connection timeout" in lowered
        or "could not connect" in lowered
    ):
        return MetadataDatabaseUnavailableError(
            "Unable to connect to the metadata PostgreSQL database."
        )
    return MetadataDatabaseUnavailableError(
        f"Metadata database operation failed: {sanitized}"
    )


def create_metadata_engine(settings: Settings | None = None) -> Engine:
    """Create a dedicated pooled SQLAlchemy 2.x Engine for ``querymate_meta``."""
    active_settings = settings or get_settings()
    try:
        metadata_url = active_settings.get_validated_metadata_database_url()
        # Extra guard against accidentally matching the read-only business role.
        if active_settings.database_url is not None:
            try:
                business_url = active_settings.get_validated_database_url()
                if (
                    business_url.username
                    and metadata_url.username
                    and business_url.username.strip().lower()
                    == metadata_url.username.strip().lower()
                    and (business_url.host or "").lower()
                    == (metadata_url.host or "").lower()
                    and (business_url.port or 5432) == (metadata_url.port or 5432)
                    and (business_url.database or "") == (metadata_url.database or "")
                ):
                    raise MetadataDatabaseConfigError(
                        "METADATA_DATABASE_URL must use a separate database role from DATABASE_URL."
                    )
            except MetadataDatabaseConfigError:
                raise
            except DatabaseConfigError:
                pass

        return create_engine(
            metadata_url,
            pool_size=active_settings.metadata_db_pool_size,
            max_overflow=active_settings.metadata_db_max_overflow,
            pool_timeout=active_settings.metadata_db_pool_timeout,
            pool_recycle=active_settings.metadata_db_pool_recycle,
            pool_pre_ping=True,
            echo=False,
            connect_args={
                "connect_timeout": active_settings.metadata_db_connect_timeout
            },
        )
    except (DatabaseConfigError, SQLAlchemyError) as exc:
        raise _wrap_metadata_error(exc, settings=active_settings) from None


def is_metadata_database_configured(settings: Settings | None = None) -> bool:
    """Return True when METADATA_DATABASE_URL is configured."""
    active_settings = settings or get_settings()
    return active_settings.is_metadata_database_configured()


def get_metadata_engine() -> Engine:
    """Return the lazy singleton metadata Engine without touching business Engine."""
    global _metadata_engine
    with _lock:
        if _metadata_engine is None:
            _metadata_engine = create_metadata_engine()
        return _metadata_engine


def get_metadata_session_factory() -> sessionmaker[Session]:
    """Return the lazy singleton sessionmaker bound to the metadata Engine."""
    global _metadata_session_factory
    with _lock:
        if _metadata_session_factory is None:
            _metadata_session_factory = sessionmaker(
                bind=get_metadata_engine(),
                autoflush=False,
                autocommit=False,
                expire_on_commit=False,
            )
        return _metadata_session_factory


def dispose_metadata_engine() -> None:
    """Dispose the metadata Engine independently of ``backend.database``."""
    global _metadata_engine, _metadata_session_factory
    with _lock:
        if _metadata_engine is not None:
            _metadata_engine.dispose()
        _metadata_engine = None
        _metadata_session_factory = None


@contextmanager
def get_metadata_db_session(
    session_factory: sessionmaker[Session] | None = None,
) -> Iterator[Session]:
    """Yield a transactional SQLAlchemy session for metadata persistence."""
    factory = session_factory or get_metadata_session_factory()
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def check_metadata_database_connection(
    engine: Engine | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Run a lightweight secret-free identity probe against the metadata DB."""
    active_settings = settings or get_settings()
    temporary_engine: Engine | None = None
    target_engine = engine
    try:
        if target_engine is None:
            if settings is not None:
                temporary_engine = create_metadata_engine(settings)
                target_engine = temporary_engine
            else:
                target_engine = get_metadata_engine()
        with target_engine.connect() as conn:
            row = conn.execute(
                text("SELECT current_database(), current_user, current_schema()")
            ).one()
        return {
            "status": "ok",
            "database": row[0],
            "user": row[1],
            "schema": row[2],
            "target_metadata_schema": active_settings.metadata_schema,
        }
    except (DatabaseConfigError, SQLAlchemyError, MetadataDatabaseUnavailableError) as exc:
        if isinstance(exc, MetadataDatabaseUnavailableError):
            raise
        raise _wrap_metadata_error(
            exc, settings=active_settings, engine=target_engine
        ) from None
    finally:
        if temporary_engine is not None:
            temporary_engine.dispose()
