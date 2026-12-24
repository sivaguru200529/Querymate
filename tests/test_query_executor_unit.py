"""Offline unit tests for Milestone 7 Stage 3 safe QueryExecutor service.

All tests mock SQLAlchemy engines, connections, transactions, and cursors.
Zero PostgreSQL connections, zero Gemini API calls, and zero real SQL execution.
"""

from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
import threading
from typing import Any
from unittest.mock import MagicMock
from uuid import UUID

import pytest
from sqlalchemy.exc import OperationalError, TimeoutError as SQLAlchemyTimeoutError

from backend.config import Settings
from backend.models import (
    NL2SQLResponse,
    QueryExecutionErrorCode,
    QueryExecutionRequest,
    QueryExecutionStatus,
    SQLValidationIssue,
    SQLValidationResult,
    SQLValidationSeverity,
)
from backend.services import (
    QueryExecutionInputError,
    QueryExecutor,
    execute_validated_query,
)


def _valid_m5(
    sql: str = "SELECT customer_id, total_amount FROM orders",
    *,
    schema_name: str = "public",
    status: str = "generated",
    clarification: str | None = None,
) -> NL2SQLResponse:
    return NL2SQLResponse(
        status=status,  # type: ignore[arg-type]
        question="Show order amounts",
        generated_sql=sql if status == "generated" else None,
        explanation="Generated or refused SQL.",
        referenced_tables=("orders",) if status == "generated" else (),
        clarification_question=clarification,
        database_name="querymate_db",
        schema_name=schema_name,
        model="gemini-3.5-flash-lite",
    )


def _valid_m6(
    original_sql: str = "SELECT customer_id, total_amount FROM orders",
    normalized_sql: str | None = "SELECT customer_id, total_amount FROM orders",
    *,
    is_valid: bool = True,
    is_read_only_ast: bool = True,
    is_schema_validated: bool = True,
    schema_name: str = "public",
    warnings: tuple[str, ...] = (),
    error_code: str | None = None,
) -> SQLValidationResult:
    issues: tuple[SQLValidationIssue, ...] = ()
    if error_code is not None:
        issues = (
            SQLValidationIssue(
                code=error_code,  # type: ignore[arg-type]
                severity=SQLValidationSeverity.ERROR,
                message="Validation error.",
            ),
        )
    return SQLValidationResult(
        is_valid=is_valid,
        original_sql=original_sql,
        normalized_sql=normalized_sql if is_valid else None,
        statement_type="SELECT" if is_valid else None,
        schema_name=schema_name,
        referenced_tables=("orders",),
        referenced_columns=("orders.customer_id", "orders.total_amount")
        if is_schema_validated
        else (),
        issues=issues,
        warnings=warnings,
        is_read_only_ast=is_read_only_ast,
        is_schema_validated=is_schema_validated,
    )


def _make_fake_engine(
    *,
    keys: list[str],
    rows: list[tuple[Any, ...]],
    description: list[tuple[Any, ...]] | None = None,
    query_side_effect: Exception | None = None,
) -> tuple[MagicMock, MagicMock, MagicMock, MagicMock, list[tuple[str, dict[str, Any] | None]]]:
    """Build mocked Engine, Connection, Transaction, and CursorResult capturing SQL."""
    executed: list[tuple[str, dict[str, Any] | None]] = []
    remaining = list(rows)

    cursor_result = MagicMock()
    cursor_result.keys.return_value = keys
    cursor_result.cursor = MagicMock()
    cursor_result.cursor.description = description or [(k, 25) for k in keys]

    def _fetchmany(size: int) -> list[tuple[Any, ...]]:
        chunk = remaining[:size]
        del remaining[:size]
        return chunk

    cursor_result.fetchmany.side_effect = _fetchmany

    tx = MagicMock()
    conn = MagicMock()
    conn.begin.return_value = tx

    def _exec_driver_sql(
        sql: str,
        parameters: Any = None,
        execution_options: dict[str, Any] | None = None,
    ) -> Any:
        executed.append((sql, execution_options))
        if execution_options is not None and query_side_effect is not None:
            raise query_side_effect
        return cursor_result

    conn.exec_driver_sql.side_effect = _exec_driver_sql

    ctx_mgr = MagicMock()
    ctx_mgr.__enter__.return_value = conn
    ctx_mgr.__exit__.return_value = False

    engine = MagicMock()
    engine.connect.return_value = ctx_mgr
    return engine, conn, tx, cursor_result, executed


def _fake_sqlstate_error(sqlstate: str, message: str = "db failure secret_pass=abc") -> OperationalError:
    orig = RuntimeError(message)
    orig.sqlstate = sqlstate  # type: ignore[attr-defined]
    return OperationalError("SELECT 1", {}, orig)


def test_pre_execution_gate_rejects_every_invalid_state_before_connecting() -> None:
    engine = MagicMock()
    settings = Settings(_env_file=None)
    executor = QueryExecutor(engine=engine, settings=settings)

    bad_requests = [
        # Non-generated M5 response
        (
            _valid_m5(status="ambiguous", clarification="Which metric?"),
            _valid_m6(),
            QueryExecutionErrorCode.NON_GENERATED_RESPONSE,
        ),
        (
            _valid_m5(status="unsupported"),
            _valid_m6(),
            QueryExecutionErrorCode.NON_GENERATED_RESPONSE,
        ),
        (
            _valid_m5(status="insufficient_schema"),
            _valid_m6(),
            QueryExecutionErrorCode.NON_GENERATED_RESPONSE,
        ),
        # AST-only valid result (is_schema_validated=False)
        (
            _valid_m5(),
            _valid_m6(is_schema_validated=False),
            QueryExecutionErrorCode.UNVALIDATED_SQL,
        ),
        # Invalid M6 result
        (
            _valid_m5(),
            _valid_m6(
                is_valid=False,
                is_read_only_ast=True,
                is_schema_validated=False,
                error_code="UNKNOWN_COLUMN",
            ),
            QueryExecutionErrorCode.UNVALIDATED_SQL,
        ),
        # SQL mismatch between M5 and M6
        (
            _valid_m5(sql="SELECT order_id FROM orders"),
            _valid_m6(original_sql="SELECT customer_id FROM customers", normalized_sql="SELECT customer_id FROM customers"),
            QueryExecutionErrorCode.VALIDATION_MISMATCH,
        ),
        # Schema mismatch between M5 and M6
        (
            _valid_m5(schema_name="public"),
            _valid_m6(schema_name="analytics"),
            QueryExecutionErrorCode.VALIDATION_MISMATCH,
        ),
    ]

    for m5_resp, m6_res, expected_code in bad_requests:
        res = executor.execute(
            QueryExecutionRequest(nl2sql_response=m5_resp, validation_result=m6_res)
        )
        assert res.status == QueryExecutionStatus.REJECTED
        assert res.executed_sql is None
        assert res.rows == ()
        assert res.error is not None
        assert res.error.code == expected_code

    engine.connect.assert_not_called()


def test_executes_only_normalized_sql_with_read_only_local_guards_and_literal_colons() -> None:
    m5_sql = "select '12:30:00' as ts, customer_id from orders;"
    normalized_sql = "SELECT '12:30:00' AS ts, customer_id FROM orders"
    engine, _conn, tx, cursor_result, executed = _make_fake_engine(
        keys=["ts", "customer_id"],
        rows=[("12:30:00", 7)],
        description=[("ts", 25), ("customer_id", 23)],
    )
    settings = Settings(
        _env_file=None,
        query_timeout_ms=4200,
        query_lock_timeout_ms=1300,
        query_idle_tx_timeout_ms=9000,
        query_max_rows=50,
        query_fetch_batch_size=200,
    )

    res = execute_validated_query(
        _valid_m5(sql=m5_sql),
        _valid_m6(
            original_sql=m5_sql,
            normalized_sql=normalized_sql,
            warnings=("SELECT * used;",),
        ),
        request_id="req-exec-1",
        engine=engine,
        settings=settings,
    )

    assert res.status == QueryExecutionStatus.SUCCEEDED
    assert res.request_id == "req-exec-1"
    assert res.executed_sql == normalized_sql
    assert res.warnings == ("SELECT * used;",)
    assert res.metadata is not None
    assert res.metadata.read_only_enforced is True
    assert res.metadata.row_count == 1
    assert res.metadata.truncated is False
    assert res.columns[0].data_type == "text"
    assert res.columns[1].data_type == "integer"

    # Verify exact command order and SET LOCAL guards
    sql_statements = [stmt for stmt, _opts in executed]
    assert sql_statements == [
        "SET TRANSACTION READ ONLY",
        "SET LOCAL statement_timeout = 4200",
        "SET LOCAL lock_timeout = 1300",
        "SET LOCAL idle_in_transaction_session_timeout = 9000",
        'SET LOCAL search_path = "public"',
        normalized_sql,
    ]
    # Streaming bounded fetch options applied to query only; batch capped at max_rows+1
    assert executed[-1][1] == {"stream_results": True, "max_row_buffer": 51}
    # Cursor closed and transaction rolled back cleanly
    cursor_result.close.assert_called_once()
    tx.rollback.assert_called_once()
    tx.commit.assert_not_called()


def test_bounded_fetch_truncation_empty_and_duplicate_columns() -> None:
    # Truncation: 4 rows available with max_rows=3 -> fetch at most 4, return 3, truncated=True
    engine, _conn, tx, cursor_result, _executed = _make_fake_engine(
        keys=["customer_id", "customer_id"],
        rows=[(1, 1), (2, 2), (3, 3), (4, 4)],
        description=[("customer_id", 23), ("customer_id", 23)],
    )
    settings = Settings(_env_file=None, query_max_rows=3, query_fetch_batch_size=100)
    res = execute_validated_query(_valid_m5(), _valid_m6(), engine=engine, settings=settings)

    assert res.status == QueryExecutionStatus.SUCCEEDED
    assert res.rows == ((1, 1), (2, 2), (3, 3))
    assert [c.name for c in res.columns] == ["customer_id", "customer_id"]
    assert res.metadata is not None
    assert res.metadata.row_count == 3
    assert res.metadata.truncated is True
    # fetchmany requested at most max_rows + 1 = 4
    assert all(call.args[0] <= 4 for call in cursor_result.fetchmany.call_args_list)
    cursor_result.close.assert_called_once()
    tx.rollback.assert_called_once()

    # Empty result returns EMPTY with truncated=False
    empty_engine, _econn, etx, ecursor, _eexec = _make_fake_engine(
        keys=["customer_id"],
        rows=[],
        description=[("customer_id", 23)],
    )
    empty_res = execute_validated_query(
        _valid_m5(), _valid_m6(), engine=empty_engine, settings=settings
    )
    assert empty_res.status == QueryExecutionStatus.EMPTY
    assert empty_res.rows == ()
    assert empty_res.metadata is not None
    assert empty_res.metadata.row_count == 0
    assert empty_res.metadata.truncated is False
    ecursor.close.assert_called_once()
    etx.rollback.assert_called_once()


def test_value_normalization_preserves_decimal_and_handles_rich_types() -> None:
    sample_dt = datetime(2026, 12, 24, 10, 30, 0, tzinfo=timezone.utc)
    sample_date = date(2026, 12, 24)
    sample_time = time(10, 30, 0)
    sample_delta = timedelta(hours=2, minutes=15)
    sample_uuid = UUID("12345678-1234-5678-1234-567812345678")
    raw_bytes = b"\x01\x02\x03"

    engine, _conn, _tx, _cursor, _executed = _make_fake_engine(
        keys=["amt", "dt", "d", "t", "td", "uid", "bin", "mem", "nested"],
        rows=[
            (
                Decimal("98765.40"),
                sample_dt,
                sample_date,
                sample_time,
                sample_delta,
                sample_uuid,
                raw_bytes,
                memoryview(b"ab"),
                {"prices": [Decimal("1.50"), {"fee": Decimal("0.25")}]},
            )
        ],
    )
    res = execute_validated_query(
        _valid_m5(), _valid_m6(), engine=engine, settings=Settings(_env_file=None)
    )
    assert res.status == QueryExecutionStatus.SUCCEEDED
    row = res.rows[0]
    assert row[0] == "98765.40" and isinstance(row[0], str)
    assert row[1] == sample_dt.isoformat()
    assert row[2] == "2026-12-24"
    assert row[3] == "10:30:00"
    assert row[4] == str(sample_delta)
    assert row[5] == str(sample_uuid)
    assert row[6] == "<binary 3 bytes>"
    assert row[7] == "<binary 2 bytes>"
    assert row[8] == {"prices": ("1.50", {"fee": "0.25"})}


@pytest.mark.parametrize(
    ("exc", "expected_status", "expected_code"),
    [
        (_fake_sqlstate_error("57014"), QueryExecutionStatus.TIMED_OUT, QueryExecutionErrorCode.QUERY_TIMEOUT),
        (_fake_sqlstate_error("55P03"), QueryExecutionStatus.FAILED, QueryExecutionErrorCode.LOCK_TIMEOUT),
        (_fake_sqlstate_error("25006"), QueryExecutionStatus.FAILED, QueryExecutionErrorCode.READ_ONLY_VIOLATION),
        (_fake_sqlstate_error("42501"), QueryExecutionStatus.FAILED, QueryExecutionErrorCode.PERMISSION_DENIED),
        (_fake_sqlstate_error("22012"), QueryExecutionStatus.FAILED, QueryExecutionErrorCode.DATA_ERROR),
        (_fake_sqlstate_error("22P02"), QueryExecutionStatus.FAILED, QueryExecutionErrorCode.DATA_ERROR),
        (_fake_sqlstate_error("42P01"), QueryExecutionStatus.FAILED, QueryExecutionErrorCode.SCHEMA_MISMATCH),
        (_fake_sqlstate_error("42703"), QueryExecutionStatus.FAILED, QueryExecutionErrorCode.SCHEMA_MISMATCH),
        (SQLAlchemyTimeoutError("pool timeout secret=xyz"), QueryExecutionStatus.BUSY, QueryExecutionErrorCode.POOL_EXHAUSTED),
        (OperationalError("SELECT 1", {}, RuntimeError("connection refused postgresql+psycopg://u:pw@h/d")), QueryExecutionStatus.FAILED, QueryExecutionErrorCode.DATABASE_UNAVAILABLE),
        (RuntimeError("unexpected internal secret_pass=SUPERSECRET"), QueryExecutionStatus.FAILED, QueryExecutionErrorCode.INTERNAL_EXECUTION_ERROR),
    ],
)
def test_sqlstate_error_mapping_rollback_and_secret_scrubbing(
    exc: Exception,
    expected_status: QueryExecutionStatus,
    expected_code: QueryExecutionErrorCode,
) -> None:
    engine, _conn, tx, _cursor, _executed = _make_fake_engine(
        keys=["customer_id"],
        rows=[],
        query_side_effect=exc,
    )
    res = execute_validated_query(
        _valid_m5(),
        _valid_m6(),
        engine=engine,
        settings=Settings(
            _env_file=None,
            DATABASE_URL="postgresql+psycopg://querymate_app:SUPERSECRET@localhost:5432/querymate_db",
        ),
    )
    assert res.status == expected_status
    assert res.rows == ()
    assert res.error is not None
    assert res.error.code == expected_code
    assert "SUPERSECRET" not in res.error.message
    assert "secret_pass" not in res.error.message
    assert "postgresql+psycopg://" not in res.error.message
    tx.rollback.assert_called_once()


def test_concurrency_limit_returns_busy_and_releases_permits() -> None:
    entered = threading.Event()
    release = threading.Event()

    def _blocking_exec(
        sql: str,
        parameters: Any = None,
        execution_options: dict[str, Any] | None = None,
    ) -> Any:
        if execution_options is not None:
            entered.set()
            release.wait(timeout=5.0)
        cursor = MagicMock()
        cursor.keys.return_value = ["v"]
        cursor.cursor = MagicMock(description=[("v", 23)])
        cursor.fetchmany.side_effect = [[(1,)], []]
        return cursor

    conn = MagicMock()
    conn.begin.return_value = MagicMock()
    conn.exec_driver_sql.side_effect = _blocking_exec
    ctx_mgr = MagicMock()
    ctx_mgr.__enter__.return_value = conn
    ctx_mgr.__exit__.return_value = False
    engine = MagicMock()
    engine.connect.return_value = ctx_mgr

    executor = QueryExecutor(
        engine=engine,
        settings=Settings(_env_file=None, query_max_concurrency=1),
        acquire_timeout_seconds=0.0,
    )
    req = QueryExecutionRequest(nl2sql_response=_valid_m5(), validation_result=_valid_m6())

    holder: list[Any] = []
    worker = threading.Thread(target=lambda: holder.append(executor.execute(req)))
    worker.start()
    assert entered.wait(timeout=2.0)

    # While first query holds the single permit, second request fails fast with BUSY.
    busy_res = executor.execute(req)
    assert busy_res.status == QueryExecutionStatus.BUSY
    assert busy_res.executed_sql is None
    assert busy_res.error is not None
    assert busy_res.error.code == QueryExecutionErrorCode.POOL_EXHAUSTED

    release.set()
    worker.join(timeout=5.0)
    assert len(holder) == 1 and holder[0].status == QueryExecutionStatus.SUCCEEDED

    # Permit is released cleanly after completion.
    after_res = executor.execute(req)
    assert after_res.status == QueryExecutionStatus.SUCCEEDED


def test_quoted_search_path_and_invalid_executor_inputs() -> None:
    engine, _conn, _tx, _cursor, executed = _make_fake_engine(
        keys=["id"],
        rows=[(1,)],
    )
    res = execute_validated_query(
        _valid_m5(schema_name='Weird"Schema'),
        _valid_m6(schema_name='Weird"Schema'),
        engine=engine,
        settings=Settings(_env_file=None),
    )
    assert res.status == QueryExecutionStatus.SUCCEEDED
    assert 'SET LOCAL search_path = "Weird""Schema"' in [stmt for stmt, _ in executed]

    with pytest.raises(QueryExecutionInputError):
        QueryExecutor(max_concurrency=0)
    with pytest.raises(QueryExecutionInputError):
        QueryExecutor(acquire_timeout_seconds=-1.0)
    with pytest.raises(QueryExecutionInputError):
        QueryExecutor().execute("not-a-request")  # type: ignore[arg-type]
