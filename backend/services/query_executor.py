"""Safe, read-only PostgreSQL query execution service for QueryMate Milestone 7.

Enforces a mandatory M5/M6 pre-execution security gate, bounded concurrency,
transaction-scoped PostgreSQL read-only controls (``SET TRANSACTION READ ONLY``
and ``SET LOCAL`` timeouts / restricted ``search_path``), server-side cursor
fetching capped at ``max_rows + 1``, deterministic value normalization,
guaranteed cursor close and transaction rollback, and sanitized ``SQLSTATE``
error mapping.

Never executes unvalidated SQL, never modifies SQL semantics by appending
``LIMIT``, and never exposes database credentials or raw exception details.
"""

from collections.abc import Mapping, Sequence
from datetime import date, datetime, time, timedelta
from decimal import Decimal
import threading
import time as monotonic_time
from typing import Any
from uuid import UUID

from sqlalchemy.engine import Engine
from sqlalchemy.exc import (
    DisconnectionError,
    InterfaceError,
    OperationalError,
    SQLAlchemyError,
    TimeoutError as SQLAlchemyTimeoutError,
)

from backend.config import DatabaseConfigError, Settings, get_settings
from backend.database import (
    DatabaseConnectionError,
    extract_secret_values,
    get_engine,
    sanitize_error_message,
)
from backend.models.nl2sql import NL2SQLResponse
from backend.models.query_execution import (
    QueryColumnMetadata,
    QueryExecutionErrorCode,
    QueryExecutionErrorInfo,
    QueryExecutionMetadata,
    QueryExecutionRequest,
    QueryExecutionResult,
    QueryExecutionStatus,
)
from backend.models.sql_validation import SQLValidationResult

_MAX_SCHEMA_IDENTIFIER_LENGTH = 128

# Common PostgreSQL type OIDs for lightweight cursor metadata reporting.
_PG_OID_TYPE_NAMES: Mapping[int, str] = {
    16: "boolean",
    17: "bytea",
    20: "bigint",
    21: "smallint",
    23: "integer",
    25: "text",
    114: "json",
    700: "real",
    701: "double precision",
    1042: "char",
    1043: "varchar",
    1082: "date",
    1083: "time",
    1114: "timestamp",
    1184: "timestamptz",
    1186: "interval",
    1266: "timetz",
    1700: "numeric",
    2950: "uuid",
    3802: "jsonb",
}


class QueryExecutionInputError(ValueError):
    """Raised when caller supplies invalid Python argument types to QueryExecutor."""


def _generate_request_id(provided: str | None) -> str:
    if provided:
        return provided
    from uuid import uuid4

    return str(uuid4())


def _quote_pg_identifier(identifier: str) -> str:
    """Safely validate and double-quote a PostgreSQL identifier."""
    cleaned = identifier.strip()
    if not cleaned:
        raise ValueError("Schema identifier must not be empty.")
    if len(cleaned) > _MAX_SCHEMA_IDENTIFIER_LENGTH:
        raise ValueError("Schema identifier exceeds maximum length.")
    for char in cleaned:
        code = ord(char)
        if code < 32 or code == 127:
            raise ValueError("Schema identifier contains disallowed control characters.")
    escaped = cleaned.replace('"', '""')
    return f'"{escaped}"'


def _normalize_result_value(value: Any) -> Any:
    """Normalize PostgreSQL Python values into JSON-safe immutable-friendly values."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, timedelta):
        return str(value)
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, (bytes, bytearray, memoryview)):
        return f"<binary {len(value)} bytes>"
    if isinstance(value, (list, tuple)):
        return tuple(_normalize_result_value(item) for item in value)
    if isinstance(value, Mapping):
        return {str(k): _normalize_result_value(v) for k, v in value.items()}
    return str(value)


def _extract_column_metadata(cursor_result: Any) -> tuple[QueryColumnMetadata, ...]:
    """Extract ordered column metadata preserving duplicate output column names."""
    keys = list(cursor_result.keys())
    cursor_obj = getattr(cursor_result, "cursor", None)
    description = getattr(cursor_obj, "description", None) or ()
    columns: list[QueryColumnMetadata] = []
    for idx, col_name in enumerate(keys):
        name_text = str(col_name).strip() or f"?column_{idx + 1}"
        data_type: str | None = None
        if idx < len(description):
            desc_entry = description[idx]
            type_code = getattr(desc_entry, "type_code", None)
            if type_code is None and isinstance(desc_entry, (tuple, list)) and len(desc_entry) > 1:
                type_code = desc_entry[1]
            if isinstance(type_code, int):
                data_type = _PG_OID_TYPE_NAMES.get(type_code)
            elif isinstance(type_code, str) and type_code.strip():
                data_type = type_code.strip()
        columns.append(QueryColumnMetadata(name=name_text, data_type=data_type))
    return tuple(columns)


def _extract_sqlstate(exc: BaseException) -> str | None:
    """Extract PostgreSQL SQLSTATE from a SQLAlchemy / psycopg exception if present."""
    orig = getattr(exc, "orig", None)
    for candidate in (orig, exc):
        if candidate is None:
            continue
        state = getattr(candidate, "sqlstate", None) or getattr(candidate, "pgcode", None)
        if isinstance(state, str) and state.strip():
            return state.strip().upper()
    return None


def _map_execution_error(
    exc: Exception,
    *,
    settings: Settings,
    engine: Engine | None,
) -> tuple[QueryExecutionStatus, QueryExecutionErrorCode, str]:
    """Map database exceptions and SQLSTATEs into safe, sanitized error categories."""
    sqlstate = _extract_sqlstate(exc)
    if sqlstate == "57014":
        return (
            QueryExecutionStatus.TIMED_OUT,
            QueryExecutionErrorCode.QUERY_TIMEOUT,
            "Query execution exceeded the server-side statement timeout.",
        )
    if sqlstate == "55P03":
        return (
            QueryExecutionStatus.FAILED,
            QueryExecutionErrorCode.LOCK_TIMEOUT,
            "Query execution exceeded the configured lock timeout.",
        )
    if sqlstate == "25006":
        return (
            QueryExecutionStatus.FAILED,
            QueryExecutionErrorCode.READ_ONLY_VIOLATION,
            "Write operations are forbidden inside read-only transactions.",
        )
    if sqlstate == "42501":
        return (
            QueryExecutionStatus.FAILED,
            QueryExecutionErrorCode.PERMISSION_DENIED,
            "The database role does not have permission to execute this query.",
        )
    if sqlstate == "22012":
        return (
            QueryExecutionStatus.FAILED,
            QueryExecutionErrorCode.DATA_ERROR,
            "Query failed due to division by zero.",
        )
    if sqlstate and sqlstate.startswith("22"):
        return (
            QueryExecutionStatus.FAILED,
            QueryExecutionErrorCode.DATA_ERROR,
            "Query failed due to a PostgreSQL data error.",
        )
    if sqlstate in ("42P01", "42703"):
        return (
            QueryExecutionStatus.FAILED,
            QueryExecutionErrorCode.SCHEMA_MISMATCH,
            "Referenced table or column does not match the database schema.",
        )

    if isinstance(exc, SQLAlchemyTimeoutError):
        return (
            QueryExecutionStatus.BUSY,
            QueryExecutionErrorCode.POOL_EXHAUSTED,
            "Database connection pool is currently busy. Please retry shortly.",
        )

    if isinstance(
        exc,
        (
            OperationalError,
            InterfaceError,
            DisconnectionError,
            DatabaseConfigError,
            DatabaseConnectionError,
        ),
    ):
        return (
            QueryExecutionStatus.FAILED,
            QueryExecutionErrorCode.DATABASE_UNAVAILABLE,
            "Unable to connect to or communicate with the PostgreSQL server.",
        )

    # Scrub any unexpected diagnostic text before falling back to a safe message.
    secrets = extract_secret_values(settings=settings, engine=engine)
    sanitized_lower = sanitize_error_message(exc, secrets).lower()
    if "statement timeout" in sanitized_lower or "canceling statement" in sanitized_lower:
        return (
            QueryExecutionStatus.TIMED_OUT,
            QueryExecutionErrorCode.QUERY_TIMEOUT,
            "Query execution exceeded the server-side statement timeout.",
        )
    if "read-only transaction" in sanitized_lower:
        return (
            QueryExecutionStatus.FAILED,
            QueryExecutionErrorCode.READ_ONLY_VIOLATION,
            "Write operations are forbidden inside read-only transactions.",
        )

    return (
        QueryExecutionStatus.FAILED,
        QueryExecutionErrorCode.INTERNAL_EXECUTION_ERROR,
        "Query execution failed safely.",
    )


def _rejected_result(
    request_id: str,
    code: QueryExecutionErrorCode,
    message: str,
    warnings: Sequence[str] = (),
) -> QueryExecutionResult:
    return QueryExecutionResult(
        status=QueryExecutionStatus.REJECTED,
        request_id=request_id,
        executed_sql=None,
        columns=(),
        rows=(),
        metadata=None,
        error=QueryExecutionErrorInfo(code=code, message=message),
        warnings=tuple(warnings),
    )


def _check_pre_execution_gate(
    request: QueryExecutionRequest,
    request_id: str,
) -> QueryExecutionResult | None:
    """Enforce all mandatory M5/M6 security preconditions before acquiring a DB connection."""
    response = request.nl2sql_response
    validation = request.validation_result

    # 1-2. M5 generated status and non-empty SQL
    if response.status != "generated" or not response.generated_sql:
        return _rejected_result(
            request_id,
            QueryExecutionErrorCode.NON_GENERATED_RESPONSE,
            f"Cannot execute NL2SQLResponse with status '{response.status}'.",
            warnings=validation.warnings,
        )

    # 3-8. Complete M6 validation invariants
    if validation.dialect != "postgres":
        return _rejected_result(
            request_id,
            QueryExecutionErrorCode.UNVALIDATED_SQL,
            "Only PostgreSQL-validated SQL statements may be executed.",
            warnings=validation.warnings,
        )

    if (
        not validation.is_valid
        or not validation.is_read_only_ast
        or not validation.is_schema_validated
        or validation.has_errors
        or not validation.normalized_sql
    ):
        return _rejected_result(
            request_id,
            QueryExecutionErrorCode.UNVALIDATED_SQL,
            "SQL candidate has not passed complete M6 AST and schema validation.",
            warnings=validation.warnings,
        )

    # 9. Exact SQL correspondence between M5 candidate and M6 original_sql
    if validation.original_sql.strip() != response.generated_sql.strip():
        return _rejected_result(
            request_id,
            QueryExecutionErrorCode.VALIDATION_MISMATCH,
            "Validation result does not match the supplied NL2SQLResponse SQL.",
            warnings=validation.warnings,
        )

    # 10. Exact schema-name correspondence
    if validation.schema_name != response.schema_name:
        return _rejected_result(
            request_id,
            QueryExecutionErrorCode.VALIDATION_MISMATCH,
            "Validation schema does not match the supplied NL2SQLResponse schema.",
            warnings=validation.warnings,
        )

    return None


def _bounded_fetch(
    cursor_result: Any,
    *,
    max_rows: int,
    fetch_batch_size: int,
) -> tuple[list[Any], bool]:
    """Fetch at most ``max_rows + 1`` rows using bounded chunks without COUNT(*)."""
    target_limit = max_rows + 1
    effective_batch = max(1, min(fetch_batch_size, target_limit))
    collected: list[Any] = []

    while len(collected) < target_limit:
        remaining = target_limit - len(collected)
        chunk_size = min(effective_batch, remaining)
        batch = cursor_result.fetchmany(chunk_size)
        if not batch:
            break
        collected.extend(batch)

    truncated = len(collected) > max_rows
    return collected[:max_rows], truncated


class QueryExecutor:
    """Executes only fully M6-validated PostgreSQL SELECT queries safely.

    Never executes SQL directly from an unvalidated ``NL2SQLResponse`` and
    always executes ``validation_result.normalized_sql`` inside an explicit
    read-only transaction with ``SET LOCAL`` timeouts and restricted
    ``search_path``.
    """

    def __init__(
        self,
        engine: Engine | None = None,
        settings: Settings | None = None,
        *,
        max_concurrency: int | None = None,
        acquire_timeout_seconds: float = 0.0,
    ) -> None:
        if acquire_timeout_seconds < 0.0:
            raise QueryExecutionInputError(
                "acquire_timeout_seconds must be greater than or equal to 0."
            )
        if max_concurrency is not None and (max_concurrency < 1 or max_concurrency > 50):
            raise QueryExecutionInputError(
                "max_concurrency must be between 1 and 50."
            )
        self._engine = engine
        self._settings = settings
        active_settings = settings or get_settings()
        limit = (
            max_concurrency
            if max_concurrency is not None
            else active_settings.query_max_concurrency
        )
        self._max_concurrency = limit
        self._acquire_timeout_seconds = acquire_timeout_seconds
        self._semaphore = threading.BoundedSemaphore(limit)

    @property
    def max_concurrency(self) -> int:
        return self._max_concurrency

    def _get_active_settings(self) -> Settings:
        return self._settings or get_settings()

    def _resolve_engine(self) -> Engine:
        return self._engine if self._engine is not None else get_engine()

    def execute(self, request: QueryExecutionRequest) -> QueryExecutionResult:
        """Validate preconditions and execute ``validation_result.normalized_sql`` safely."""
        if not isinstance(request, QueryExecutionRequest):
            raise QueryExecutionInputError(
                "request must be a QueryExecutionRequest instance."
            )

        request_id = _generate_request_id(request.request_id)
        gate_failure = _check_pre_execution_gate(request, request_id)
        if gate_failure is not None:
            return gate_failure

        active_settings = self._get_active_settings()
        max_rows = (
            request.max_rows
            if request.max_rows is not None
            else active_settings.query_max_rows
        )
        timeout_ms = (
            request.timeout_ms
            if request.timeout_ms is not None
            else active_settings.query_timeout_ms
        )
        lock_timeout_ms = active_settings.query_lock_timeout_ms
        idle_tx_timeout_ms = active_settings.query_idle_tx_timeout_ms
        fetch_batch_size = min(active_settings.query_fetch_batch_size, max_rows + 1)

        validation = request.validation_result
        normalized_sql = validation.normalized_sql
        assert normalized_sql is not None  # Guaranteed by _check_pre_execution_gate.

        try:
            quoted_schema = _quote_pg_identifier(validation.schema_name)
        except ValueError:
            return _rejected_result(
                request_id,
                QueryExecutionErrorCode.INVALID_EXECUTION_REQUEST,
                "Target schema identifier is invalid for execution.",
                warnings=validation.warnings,
            )

        acquired = (
            self._semaphore.acquire(blocking=False)
            if self._acquire_timeout_seconds == 0.0
            else self._semaphore.acquire(
                blocking=True, timeout=self._acquire_timeout_seconds
            )
        )
        if not acquired:
            return QueryExecutionResult(
                status=QueryExecutionStatus.BUSY,
                request_id=request_id,
                executed_sql=None,
                columns=(),
                rows=(),
                metadata=None,
                error=QueryExecutionErrorInfo(
                    code=QueryExecutionErrorCode.POOL_EXHAUSTED,
                    message="Query execution capacity is currently busy. Please retry shortly.",
                ),
                warnings=validation.warnings,
            )

        start = monotonic_time.perf_counter()
        target_engine: Engine | None = None
        database_name = request.nl2sql_response.database_name
        try:
            target_engine = self._resolve_engine()
            with target_engine.connect() as conn:
                tx = conn.begin()
                cursor_result: Any = None
                try:
                    # 1. Read-only transaction guard MUST run before other commands.
                    conn.exec_driver_sql("SET TRANSACTION READ ONLY")
                    # 2. Transaction-local bounds (never leak across pooled checkouts).
                    conn.exec_driver_sql(
                        f"SET LOCAL statement_timeout = {int(timeout_ms)}"
                    )
                    conn.exec_driver_sql(
                        f"SET LOCAL lock_timeout = {int(lock_timeout_ms)}"
                    )
                    conn.exec_driver_sql(
                        f"SET LOCAL idle_in_transaction_session_timeout = {int(idle_tx_timeout_ms)}"
                    )
                    conn.exec_driver_sql(f"SET LOCAL search_path = {quoted_schema}")

                    # 3. Execute ONLY normalized SQL with driver-level execution
                    # (avoids SQLAlchemy :param parsing of literal colons) and
                    # bounded server-side cursor buffering.
                    cursor_result = conn.exec_driver_sql(
                        normalized_sql,
                        execution_options={
                            "stream_results": True,
                            "max_row_buffer": fetch_batch_size,
                        },
                    )
                    columns = _extract_column_metadata(cursor_result)
                    raw_rows, truncated = _bounded_fetch(
                        cursor_result,
                        max_rows=max_rows,
                        fetch_batch_size=fetch_batch_size,
                    )
                    normalized_rows = tuple(
                        tuple(_normalize_result_value(cell) for cell in row)
                        for row in raw_rows
                    )
                finally:
                    if cursor_result is not None:
                        try:
                            cursor_result.close()
                        except Exception:
                            pass
                    try:
                        tx.rollback()
                    except Exception:
                        pass

            duration_ms = round((monotonic_time.perf_counter() - start) * 1000.0, 3)
            metadata = QueryExecutionMetadata(
                request_id=request_id,
                database_name=database_name,
                schema_name=validation.schema_name,
                row_count=len(normalized_rows),
                truncated=truncated,
                max_rows=max_rows,
                timeout_ms=timeout_ms,
                duration_ms=duration_ms,
                read_only_enforced=True,
            )
            status = (
                QueryExecutionStatus.SUCCEEDED
                if normalized_rows
                else QueryExecutionStatus.EMPTY
            )
            return QueryExecutionResult(
                status=status,
                request_id=request_id,
                executed_sql=normalized_sql,
                columns=columns,
                rows=normalized_rows,
                metadata=metadata,
                error=None,
                warnings=validation.warnings,
            )
        except Exception as exc:
            status, error_code, safe_message = _map_execution_error(
                exc,
                settings=active_settings,
                engine=target_engine,
            )
            return QueryExecutionResult(
                status=status,
                request_id=request_id,
                executed_sql=None
                if status == QueryExecutionStatus.BUSY
                else normalized_sql,
                columns=(),
                rows=(),
                metadata=None,
                error=QueryExecutionErrorInfo(code=error_code, message=safe_message),
                warnings=validation.warnings,
            )
        finally:
            self._semaphore.release()


def execute_validated_query(
    nl2sql_response: NL2SQLResponse,
    validation_result: SQLValidationResult,
    *,
    request_id: str | None = None,
    max_rows: int | None = None,
    timeout_ms: int | None = None,
    engine: Engine | None = None,
    settings: Settings | None = None,
) -> QueryExecutionResult:
    """Convenience wrapper executing a fully M6-validated M5 response safely."""
    request = QueryExecutionRequest(
        nl2sql_response=nl2sql_response,
        validation_result=validation_result,
        request_id=request_id,
        max_rows=max_rows,
        timeout_ms=timeout_ms,
    )
    return QueryExecutor(engine=engine, settings=settings).execute(request)
