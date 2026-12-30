"""Offline unit tests for scripts/check_db_identity.py (mocked SQLAlchemy engine)."""

from unittest.mock import MagicMock

import pytest
from sqlalchemy.exc import OperationalError

from backend.database import DatabaseConnectionError
from scripts.check_db_identity import inspect_database_identity


def _make_mock_engine(
    *,
    db_user: str = "querymate_app",
    db_name: str = "postgres",
    ssl_in_use: object = True,
    raise_on_execute: Exception | None = None,
) -> tuple[MagicMock, MagicMock, MagicMock]:
    conn = MagicMock()
    tx = MagicMock()
    conn.begin.return_value = tx

    if ssl_in_use is _OMIT_PGCONN:
        conn.connection = MagicMock(spec=[])
    else:
        pgconn = MagicMock()
        pgconn.ssl_in_use = ssl_in_use
        driver_conn = MagicMock()
        driver_conn.pgconn = pgconn
        raw_proxy = MagicMock()
        raw_proxy.driver_connection = driver_conn
        conn.connection = raw_proxy

    if raise_on_execute is not None:
        conn.execute.side_effect = raise_on_execute
    else:
        user_res = MagicMock()
        user_res.scalar_one.return_value = db_user
        db_res = MagicMock()
        db_res.scalar_one.return_value = db_name
        conn.execute.side_effect = [user_res, db_res]

    ctx = MagicMock()
    ctx.__enter__.return_value = conn
    ctx.__exit__.return_value = False

    engine = MagicMock()
    engine.connect.return_value = ctx
    return engine, conn, tx


_OMIT_PGCONN = object()


class TestCheckDBIdentityDiagnostic:
    def test_returns_only_user_database_and_ssl_in_read_only_rolled_back_tx(
        self,
    ) -> None:
        engine, conn, tx = _make_mock_engine(
            db_user="querymate_app",
            db_name="postgres",
            ssl_in_use=True,
        )

        result = inspect_database_identity(engine=engine)

        assert result == {
            "database_user": "querymate_app",
            "database_name": "postgres",
            "ssl_in_use": True,
        }
        assert set(result.keys()) == {"database_user", "database_name", "ssl_in_use"}
        conn.exec_driver_sql.assert_called_once_with("SET TRANSACTION READ ONLY")
        executed_sql = [str(call.args[0]) for call in conn.execute.call_args_list]
        assert executed_sql == ["SELECT current_user;", "SELECT current_database();"]
        tx.rollback.assert_called_once()
        tx.commit.assert_not_called()

    @pytest.mark.parametrize(
        ("ssl_raw", "expected"),
        [
            (False, False),
            (1, True),
            (0, False),
            (_OMIT_PGCONN, None),
        ],
    )
    def test_handles_ssl_false_int_and_unavailable_driver_attr(
        self, ssl_raw: object, expected: bool | None
    ) -> None:
        engine, _, tx = _make_mock_engine(ssl_in_use=ssl_raw)
        result = inspect_database_identity(engine=engine)
        assert result["ssl_in_use"] is expected
        tx.rollback.assert_called_once()

    def test_sanitizes_database_errors_and_still_rolls_back(self) -> None:
        secret_pw = "SuperSecretDbPassword_999"
        err = OperationalError(
            "SELECT current_user;",
            {},
            RuntimeError(
                f"connection failed: postgresql+psycopg://querymate_app:{secret_pw}@db.example.com:5432/postgres"
            ),
        )
        engine, _, tx = _make_mock_engine(raise_on_execute=err)

        with pytest.raises(DatabaseConnectionError) as exc_info:
            inspect_database_identity(engine=engine)

        assert secret_pw not in str(exc_info.value)
        assert "***" in str(exc_info.value)
        tx.rollback.assert_called_once()

    def test_cli_main_never_prints_url_or_host_on_error(
        self, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from scripts import check_db_identity

        def _boom(*args: object, **kwargs: object) -> dict[str, object]:
            raise DatabaseConnectionError(
                "postgresql+psycopg://querymate_app:***@secret-host.example.com:5432/postgres"
            )

        monkeypatch.setattr(check_db_identity, "inspect_database_identity", _boom)
        monkeypatch.setattr(check_db_identity, "dispose_engine", lambda: None)
        rc = check_db_identity.main()
        captured = capsys.readouterr()
        assert rc == 1
        assert "secret-host.example.com" not in captured.err
        assert "postgresql+psycopg" not in captured.err
        assert "DatabaseConnectionError" in captured.err