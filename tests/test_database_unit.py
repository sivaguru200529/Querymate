"""Unit tests for QueryMate configuration and SQLAlchemy database helpers.

These tests do not require a live PostgreSQL connection.
"""

from unittest.mock import MagicMock

import pytest
from sqlalchemy.exc import OperationalError
from sqlalchemy.pool import QueuePool

from backend.config import DatabaseConfigError, Settings
from backend.database import (
    DatabaseConnectionError,
    check_database_connection,
    create_db_engine,
    dispose_engine,
    get_db,
    get_db_session,
    get_engine,
    sanitize_error_message,
)


def test_missing_database_url_raises_config_error() -> None:
    settings = Settings(_env_file=None, DATABASE_URL=None)
    with pytest.raises(DatabaseConfigError, match="DATABASE_URL is not configured"):
        settings.get_validated_database_url()


def test_empty_database_url_raises_config_error() -> None:
    settings = Settings(_env_file=None, DATABASE_URL="   ")
    with pytest.raises(DatabaseConfigError, match="DATABASE_URL is not configured"):
        settings.get_validated_database_url()


def test_invalid_database_url_format_hides_raw_input() -> None:
    raw_secret = "not-a-valid-url-with-secret-pass-9876"
    settings = Settings(_env_file=None, DATABASE_URL=raw_secret)
    with pytest.raises(DatabaseConfigError) as exc_info:
        settings.get_validated_database_url()
    assert raw_secret not in str(exc_info.value)


def test_non_psycopg_driver_rejected_without_leaking_password() -> None:
    secret_pw = "TopSecretPassword123!"
    settings = Settings(
        _env_file=None,
        DATABASE_URL=f"postgresql://querymate_app:{secret_pw}@localhost:5432/querymate_db",
    )
    with pytest.raises(DatabaseConfigError, match="postgresql\\+psycopg") as exc_info:
        settings.get_validated_database_url()
    assert secret_pw not in str(exc_info.value)


def test_missing_database_name_rejected() -> None:
    settings = Settings(
        _env_file=None,
        DATABASE_URL="postgresql+psycopg://querymate_app:secret@localhost:5432/",
    )
    with pytest.raises(DatabaseConfigError, match="host and a database name"):
        settings.get_validated_database_url()


def test_settings_redacts_secrets_in_repr_and_safe_target() -> None:
    secret_pw = "HiddenPass!456"
    api_key = "AIzaSecretKeyExample"
    settings = Settings(
        _env_file=None,
        DATABASE_URL=f"postgresql+psycopg://querymate_app:{secret_pw}@localhost:5432/querymate_db",
        GOOGLE_API_KEY=api_key,
    )
    assert secret_pw not in repr(settings)
    assert api_key not in repr(settings)
    safe_target = settings.get_safe_database_target()
    assert safe_target == "postgresql+psycopg://querymate_app@localhost:5432/querymate_db"
    assert secret_pw not in safe_target


def test_create_db_engine_configures_psycopg_and_pooling() -> None:
    settings = Settings(
        _env_file=None,
        DATABASE_URL="postgresql+psycopg://querymate_app:pw@localhost:5432/querymate_db",
        db_pool_size=4,
        db_max_overflow=2,
        db_pool_timeout=15,
        db_pool_recycle=900,
    )
    engine = create_db_engine(settings)
    try:
        assert engine.dialect.name == "postgresql"
        assert engine.dialect.driver == "psycopg"
        assert isinstance(engine.pool, QueuePool)
        assert engine.pool.size() == 4
        assert engine.pool._max_overflow == 2
        assert engine.pool._timeout == 15
        assert engine.pool._pre_ping is True
    finally:
        engine.dispose()


def test_sanitize_error_message_scrubs_credentials() -> None:
    secret_pw = "MySuperSecret99"
    err = RuntimeError(
        f"connection failed for postgresql+psycopg://querymate_app:{secret_pw}@localhost:5432/querymate_db"
    )
    cleaned = sanitize_error_message(err, [secret_pw])
    assert secret_pw not in cleaned
    assert "***" in cleaned


def test_check_database_connection_wraps_errors_safely() -> None:
    secret_pw = "SecretShouldNeverAppear777"
    settings = Settings(
        _env_file=None,
        DATABASE_URL=f"postgresql+psycopg://querymate_app:{secret_pw}@localhost:5432/querymate_db",
    )
    failing_engine = MagicMock()
    failing_engine.connect.side_effect = OperationalError(
        "SELECT 1",
        {},
        Exception(
            f"password authentication failed for user with dsn "
            f"postgresql+psycopg://querymate_app:{secret_pw}@localhost:5432/querymate_db"
        ),
    )

    with pytest.raises(DatabaseConnectionError) as exc_info:
        check_database_connection(engine=failing_engine, settings=settings)

    error_text = str(exc_info.value)
    assert secret_pw not in error_text
    assert "authentication failed" in error_text.lower()


def test_check_database_connection_maps_timeout_errors_safely() -> None:
    secret_pw = "TimeoutSecretPass!321"
    settings = Settings(
        _env_file=None,
        DATABASE_URL=f"postgresql+psycopg://querymate_app:{secret_pw}@localhost:5432/querymate_db",
    )
    failing_engine = MagicMock()
    failing_engine.connect.side_effect = OperationalError(
        "SELECT 1",
        {},
        Exception(
            "(psycopg.errors.ConnectionTimeout) connection timeout expired for "
            f"postgresql+psycopg://querymate_app:{secret_pw}@localhost:5432/querymate_db"
        ),
    )

    with pytest.raises(DatabaseConnectionError) as exc_info:
        check_database_connection(engine=failing_engine, settings=settings)

    error_text = str(exc_info.value)
    assert secret_pw not in error_text
    assert "unable to connect to the postgresql server" in error_text.lower()


def test_check_database_connection_with_missing_config_raises_safe_error() -> None:
    settings = Settings(_env_file=None, DATABASE_URL=None)
    with pytest.raises(DatabaseConnectionError, match="DATABASE_URL is not configured"):
        check_database_connection(settings=settings)


def test_get_db_closes_session_after_yield(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_session = MagicMock()
    fake_factory = MagicMock(return_value=fake_session)
    monkeypatch.setattr("backend.database.get_session_factory", lambda: fake_factory)

    generator = get_db()
    yielded = next(generator)
    assert yielded is fake_session
    fake_session.close.assert_not_called()

    with pytest.raises(StopIteration):
        next(generator)
    fake_session.close.assert_called_once()


def test_get_db_session_commits_and_rolls_back_on_error() -> None:
    fake_session = MagicMock()
    fake_factory = MagicMock(return_value=fake_session)

    with get_db_session(session_factory=fake_factory) as session:
        assert session is fake_session
    fake_session.commit.assert_called_once()
    fake_session.rollback.assert_not_called()
    fake_session.close.assert_called_once()

    fake_session_err = MagicMock()
    fake_factory_err = MagicMock(return_value=fake_session_err)
    with pytest.raises(RuntimeError, match="boom"):
        with get_db_session(session_factory=fake_factory_err):
            raise RuntimeError("boom")
    fake_session_err.commit.assert_not_called()
    fake_session_err.rollback.assert_called_once()
    fake_session_err.close.assert_called_once()


def test_get_engine_reuses_singleton_until_disposed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dispose_engine()
    settings = Settings(
        _env_file=None,
        DATABASE_URL="postgresql+psycopg://querymate_app:pw@localhost:5432/querymate_db",
    )
    monkeypatch.setattr("backend.database.get_settings", lambda: settings)

    engine_one = get_engine()
    engine_two = get_engine()
    assert engine_one is engine_two

    dispose_engine()
    engine_three = get_engine()
    assert engine_three is not engine_one
    dispose_engine()
