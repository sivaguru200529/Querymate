"""SQLAlchemy 2.x PostgreSQL engine, pooling, and session management for QueryMate."""

from collections.abc import Generator, Iterator
from contextlib import contextmanager
import re
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from backend.config import DatabaseConfigError, Settings, get_settings

_CREDENTIALS_URL_RE = re.compile(
    r"(postgresql(?:\+\w+)?://[^:/\s]+:)[^@\s]+(@)", re.IGNORECASE
)
_CONNINFO_PASSWORD_RE = re.compile(
    r"(\bpassword\s*=\s*)(?:'[^']*'|[^\s,)]+)", re.IGNORECASE
)

_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


class DatabaseConnectionError(RuntimeError):
    """Raised when connecting to or querying PostgreSQL fails safely."""


def sanitize_error_message(error: Exception, secret_values: list[str] | None = None) -> str:
    """Scrub URLs, conninfo passwords, and sensitive values from exception text."""
    message = str(error)
    message = _CREDENTIALS_URL_RE.sub(r"\1***\2", message)
    message = _CONNINFO_PASSWORD_RE.sub(r"\1***", message)
    if secret_values:
        for secret in sorted((s for s in secret_values if s), key=len, reverse=True):
            message = message.replace(secret, "***")
    return message


def extract_secret_values(
    settings: Settings | None = None,
    engine: Engine | None = None,
) -> list[str]:
    """Collect non-empty credential strings from settings and/or an engine for scrubbing."""
    candidates: list[str] = []

    if settings is not None and settings.database_url is not None:
        raw_secret = settings.database_url.get_secret_value().strip()
        if raw_secret:
            candidates.append(raw_secret)
            try:
                parsed = settings.get_validated_database_url()
                if isinstance(parsed.password, str) and parsed.password:
                    candidates.append(parsed.password)
            except DatabaseConfigError:
                pass

    if engine is not None:
        engine_url = getattr(engine, "url", None)
        engine_password = getattr(engine_url, "password", None)
        if isinstance(engine_password, str) and engine_password:
            candidates.append(engine_password)

    unique_secrets: list[str] = []
    for candidate in candidates:
        if candidate not in unique_secrets:
            unique_secrets.append(candidate)
    return unique_secrets


def _format_safe_connection_error(
    error: Exception, secret_values: list[str] | None = None
) -> str:
    """Map database exceptions into safe, actionable user-facing messages."""
    if isinstance(error, DatabaseConfigError):
        return str(error)

    sanitized = sanitize_error_message(error, secret_values)
    lowered = sanitized.lower()

    if "password authentication failed" in lowered or "fe_sendauth" in lowered:
        return (
            "PostgreSQL authentication failed. Verify the application username "
            "and password in your local .env file."
        )
    if "does not exist" in lowered and "database" in lowered:
        return (
            "Target PostgreSQL database does not exist or is inaccessible to the "
            "configured user."
        )
    if (
        "connection refused" in lowered
        or "timed out" in lowered
        or "connection timeout" in lowered
        or "timeout expired" in lowered
        or "could not connect" in lowered
        or "connection to server" in lowered
    ):
        return (
            "Unable to connect to the PostgreSQL server. Ensure the local "
            "postgresql-x64-17 service is running on the configured host and port."
        )

    return f"Database operation failed: {sanitized}"


def wrap_database_error(
    error: Exception,
    *,
    settings: Settings | None = None,
    engine: Engine | None = None,
    secret_values: list[str] | None = None,
) -> DatabaseConnectionError:
    """Wrap a database or configuration error without exposing credentials."""
    active_settings = settings
    if active_settings is None and engine is None and not secret_values:
        try:
            active_settings = get_settings()
        except Exception:
            active_settings = None

    combined_secrets: list[str] = []
    if secret_values:
        combined_secrets.extend(s for s in secret_values if s)
    combined_secrets.extend(extract_secret_values(settings=active_settings, engine=engine))
    return DatabaseConnectionError(_format_safe_connection_error(error, combined_secrets))


def create_db_engine(settings: Settings | None = None) -> Engine:
    """Create a pooled SQLAlchemy 2.x Engine configured for PostgreSQL via psycopg."""
    active_settings = settings or get_settings()
    try:
        db_url = active_settings.get_validated_database_url()
        return create_engine(
            db_url,
            pool_size=active_settings.db_pool_size,
            max_overflow=active_settings.db_max_overflow,
            pool_timeout=active_settings.db_pool_timeout,
            pool_recycle=active_settings.db_pool_recycle,
            pool_pre_ping=True,
            echo=active_settings.db_echo,
            connect_args={"connect_timeout": active_settings.db_connect_timeout},
        )
    except (DatabaseConfigError, SQLAlchemyError) as exc:
        raise wrap_database_error(exc, settings=active_settings) from None


def get_engine() -> Engine:
    """Return the shared pooled SQLAlchemy engine, creating it lazily on first use."""
    global _engine
    if _engine is None:
        _engine = create_db_engine()
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    """Return the shared SQLAlchemy 2.x sessionmaker bound to the pooled engine."""
    global _session_factory
    if _session_factory is None:
        _session_factory = sessionmaker(
            bind=get_engine(),
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
        )
    return _session_factory


def dispose_engine() -> None:
    """Dispose the shared engine and clear cached session factory (useful in tests)."""
    global _engine, _session_factory
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _session_factory = None


def get_db() -> Generator[Session, None, None]:
    """Yield a managed SQLAlchemy session for FastAPI dependency injection."""
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()


@contextmanager
def get_db_session(
    session_factory: sessionmaker[Session] | None = None,
) -> Iterator[Session]:
    """Provide a transactional context-managed SQLAlchemy session."""
    factory = session_factory or get_session_factory()
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def check_database_connection(
    engine: Engine | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Execute a lightweight connectivity probe against PostgreSQL.

    Returns database, active user, and PostgreSQL server version without
    exposing credentials in errors or output.
    """
    active_settings = settings or get_settings()
    temporary_engine: Engine | None = None
    target_engine: Engine | None = engine
    try:
        if target_engine is None:
            if settings is not None:
                temporary_engine = create_db_engine(settings)
                target_engine = temporary_engine
            else:
                target_engine = get_engine()

        with target_engine.connect() as connection:
            row = connection.execute(
                text("SELECT current_database(), current_user, version()")
            ).one()
        return {
            "status": "ok",
            "database": row[0],
            "user": row[1],
            "version": row[2],
        }
    except (DatabaseConfigError, SQLAlchemyError) as exc:
        raise wrap_database_error(
            exc,
            settings=active_settings,
            engine=target_engine,
        ) from None
    finally:
        if temporary_engine is not None:
            temporary_engine.dispose()
