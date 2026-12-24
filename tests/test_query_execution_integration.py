"""Live PostgreSQL integration tests for M7 Safe Query Execution & Result Explanation.

Uses the existing least-privilege ``querymate_app`` role on ``querymate_db``
(PostgreSQL 17, read-only) and mocks Gemini via ``httpx2.MockTransport``.
Zero real Gemini API calls, zero destructive SQL, and zero schema modifications.
"""

from collections.abc import Callable, Generator
import json

import httpx2
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import DBAPIError

from backend.config import DatabaseConfigError, Settings, get_settings
from backend.database import create_db_engine
from backend.models import (
    DatabaseSchema,
    NL2SQLRequest,
    NL2SQLResponse,
    QueryExecutionErrorCode,
    QueryExecutionRequest,
    QueryExecutionStatus,
    ResultExplanationStatus,
    SQLValidationResult,
)
from backend.services import (
    GeminiService,
    NL2SQLService,
    QueryExecutor,
    ResultExplainer,
    SchemaContextSerializer,
    SchemaIntrospector,
    clear_schema_cache,
    execute_validated_query,
    explain_query_result,
    validate_nl2sql_response,
    validate_sql,
)


@pytest.fixture(scope="module")
def db_engine() -> Generator[Engine, None, None]:
    """Provide a pooled SQLAlchemy engine using querymate_app from local .env."""
    get_settings.cache_clear()
    settings = get_settings()
    try:
        settings.get_validated_database_url()
    except DatabaseConfigError as exc:
        pytest.skip(f"Live PostgreSQL M7 integration tests skipped: {exc}")

    clear_schema_cache()
    engine = create_db_engine(settings)
    try:
        yield engine
    finally:
        clear_schema_cache()
        engine.dispose()


@pytest.fixture(scope="module")
def live_settings() -> Settings:
    get_settings.cache_clear()
    return get_settings()


@pytest.fixture(scope="module")
def live_schema(db_engine: Engine) -> DatabaseSchema:
    introspector = SchemaIntrospector(engine=db_engine, cache_ttl_seconds=300)
    introspector.clear_cache()
    return introspector.introspect()


def _make_mock_transport_gemini(
    handler: Callable[[httpx2.Request], httpx2.Response],
    *,
    api_key: str = "AIzaMockM7IntegrationKey123",
    model: str = "gemini-3.5-flash-lite",
) -> GeminiService:
    settings = Settings(
        _env_file=None,
        GOOGLE_API_KEY=api_key,
        GEMINI_MODEL=model,
        llm_max_attempts=1,
        llm_timeout_seconds=10.0,
        llm_max_output_tokens=1024,
        llm_temperature=0.0,
    )
    return GeminiService(
        settings=settings,
        client_args={"transport": httpx2.MockTransport(handler)},
    )


def _gemini_json_response(payload: dict[str, object]) -> httpx2.Response:
    return httpx2.Response(
        200,
        json={
            "candidates": [
                {
                    "content": {
                        "parts": [{"text": json.dumps(payload)}],
                        "role": "model",
                    },
                    "finishReason": "STOP",
                }
            ],
            "usageMetadata": {
                "promptTokenCount": 140,
                "candidatesTokenCount": 35,
                "totalTokenCount": 175,
            },
        },
    )


def _make_m5_response(sql: str, db_name: str = "querymate_db") -> NL2SQLResponse:
    return NL2SQLResponse(
        status="generated",
        question="Test query",
        generated_sql=sql,
        explanation="Generated test query.",
        referenced_tables=(),
        database_name=db_name,
        schema_name="public",
        model="gemini-3.5-flash-lite",
    )


def test_end_to_end_m3_m5_m6_m7_live_postgres_revenue_and_explanation(
    db_engine: Engine,
    live_schema: DatabaseSchema,
    live_settings: Settings,
) -> None:
    introspector = SchemaIntrospector(engine=db_engine, cache_ttl_seconds=300)
    candidate_sql = (
        "SELECT COALESCE(SUM(total_amount), 0) AS net_revenue "
        "FROM orders WHERE order_status <> 'cancelled'"
    )
    secret_key = "AIzaM7E2ESecretNeverExpose11"
    captured_explain_bodies: list[str] = []

    def _nl2sql_handler(_req: httpx2.Request) -> httpx2.Response:
        return _gemini_json_response(
            {
                "status": "generated",
                "sql": candidate_sql,
                "explanation": "Computes net revenue excluding cancelled orders.",
                "assumptions": ["Excludes cancelled orders."],
                "referenced_tables": ["orders"],
                "clarification_question": None,
            }
        )

    def _explain_handler(request: httpx2.Request) -> httpx2.Response:
        captured_explain_bodies.append(request.content.decode("utf-8"))
        return _gemini_json_response(
            {
                "summary": "Net revenue excluding cancelled orders was returned as a single aggregate value.",
                "key_observations": ["Cancelled orders were excluded."],
            }
        )

    m5_service = NL2SQLService(
        schema_introspector=introspector,
        schema_serializer=SchemaContextSerializer(),
        gemini_service=_make_mock_transport_gemini(_nl2sql_handler, api_key=secret_key),
        settings=Settings(_env_file=None, GEMINI_MODEL="gemini-3.5-flash-lite"),
    )
    m5_resp = m5_service.generate_sql(
        NL2SQLRequest(
            question="What is total net revenue?",
            business_context="Exclude cancelled orders from revenue.",
        )
    )
    m6_res = validate_nl2sql_response(m5_resp, live_schema)
    assert m6_res.is_valid is True
    assert m6_res.is_read_only_ast is True
    assert m6_res.is_schema_validated is True

    exec_res = execute_validated_query(
        m5_resp,
        m6_res,
        engine=db_engine,
        settings=live_settings,
    )
    assert exec_res.status == QueryExecutionStatus.SUCCEEDED
    assert exec_res.metadata is not None
    assert exec_res.metadata.read_only_enforced is True
    assert exec_res.metadata.row_count == 1
    assert exec_res.metadata.truncated is False
    # Exact Decimal precision preserved as string (never float).
    assert isinstance(exec_res.rows[0][0], str)
    assert float(exec_res.rows[0][0]) > 0

    explanation = explain_query_result(
        m5_resp.question,
        exec_res,
        gemini_service=_make_mock_transport_gemini(_explain_handler, api_key=secret_key),
        settings=live_settings,
    )
    assert explanation.status == ResultExplanationStatus.EXPLAINED
    assert explanation.rows_provided_to_llm == 1
    assert explanation.was_truncated_for_llm is False
    assert secret_key not in explanation.model_dump_json()
    assert len(captured_explain_bodies) == 1
    # Raw SQL must never appear in explanation prompt payload.
    assert "COALESCE(SUM(total_amount), 0)" not in captured_explain_bodies[0]


def test_live_empty_result_order_statuses_truncation_colons_and_duplicates(
    db_engine: Engine,
    live_schema: DatabaseSchema,
    live_settings: Settings,
) -> None:
    # 1. Empty result skips Gemini
    empty_sql = "SELECT order_id FROM orders WHERE 1 = 0"
    empty_exec = execute_validated_query(
        _make_m5_response(empty_sql, live_schema.database_name),
        validate_sql(empty_sql, live_schema),
        engine=db_engine,
        settings=live_settings,
    )
    assert empty_exec.status == QueryExecutionStatus.EMPTY
    assert empty_exec.rows == ()
    assert empty_exec.metadata is not None
    assert empty_exec.metadata.row_count == 0
    assert empty_exec.metadata.truncated is False

    gemini_called = 0

    def _forbid_gemini(_req: httpx2.Request) -> httpx2.Response:
        nonlocal gemini_called
        gemini_called += 1
        raise AssertionError("Gemini must not be called for EMPTY result.")

    empty_exp = explain_query_result(
        "Find impossible orders",
        empty_exec,
        gemini_service=_make_mock_transport_gemini(_forbid_gemini),
        settings=live_settings,
    )
    assert empty_exp.status == ResultExplanationStatus.EMPTY_RESULT
    assert gemini_called == 0

    # 2. All five order statuses present
    status_sql = "SELECT order_status, COUNT(*) AS cnt FROM orders GROUP BY order_status ORDER BY order_status"
    status_exec = execute_validated_query(
        _make_m5_response(status_sql, live_schema.database_name),
        validate_sql(status_sql, live_schema),
        engine=db_engine,
        settings=live_settings,
    )
    assert status_exec.status == QueryExecutionStatus.SUCCEEDED
    returned_statuses = {row[0] for row in status_exec.rows}
    assert returned_statuses == {
        "pending",
        "processing",
        "shipped",
        "delivered",
        "cancelled",
    }

    # 3. Bounded server-side cursor truncation on order_items (72 rows)
    items_sql = "SELECT order_item_id, quantity, unit_price FROM order_items ORDER BY order_item_id"
    items_exec = execute_validated_query(
        _make_m5_response(items_sql, live_schema.database_name),
        validate_sql(items_sql, live_schema),
        max_rows=10,
        engine=db_engine,
        settings=live_settings,
    )
    assert items_exec.status == QueryExecutionStatus.SUCCEEDED
    assert len(items_exec.rows) == 10
    assert items_exec.metadata is not None
    assert items_exec.metadata.row_count == 10
    assert items_exec.metadata.truncated is True
    assert isinstance(items_exec.rows[0][2], str)  # Decimal preserved as str

    # 4. Literal colons work cleanly via exec_driver_sql() + stream_results=True
    colon_sql = "SELECT '12:30:00' AS label_time, customer_id FROM customers ORDER BY customer_id LIMIT 2"
    colon_exec = execute_validated_query(
        _make_m5_response(colon_sql, live_schema.database_name),
        validate_sql(colon_sql, live_schema),
        engine=db_engine,
        settings=live_settings,
    )
    assert colon_exec.status == QueryExecutionStatus.SUCCEEDED
    assert colon_exec.rows[0][0] == "12:30:00"

    # 5. Duplicate column names preserved positionally
    dup_sql = (
        "SELECT c.customer_id, o.customer_id "
        "FROM customers c JOIN orders o ON o.customer_id = c.customer_id "
        "ORDER BY o.order_id LIMIT 2"
    )
    dup_exec = execute_validated_query(
        _make_m5_response(dup_sql, live_schema.database_name),
        validate_sql(dup_sql, live_schema),
        engine=db_engine,
        settings=live_settings,
    )
    assert dup_exec.status == QueryExecutionStatus.SUCCEEDED
    assert [col.name for col in dup_exec.columns] == ["customer_id", "customer_id"]
    assert len(dup_exec.rows[0]) == 2


def test_live_pii_masking_and_gemini_failure_isolation(
    db_engine: Engine,
    live_schema: DatabaseSchema,
    live_settings: Settings,
) -> None:
    pii_sql = "SELECT first_name, email, phone FROM customers ORDER BY customer_id LIMIT 3"
    exec_res = execute_validated_query(
        _make_m5_response(pii_sql, live_schema.database_name),
        validate_sql(pii_sql, live_schema),
        engine=db_engine,
        settings=live_settings,
    )
    assert exec_res.status == QueryExecutionStatus.SUCCEEDED
    sample_email = exec_res.rows[0][1]
    captured_body: list[str] = []

    def _explain_capture(req: httpx2.Request) -> httpx2.Response:
        captured_body.append(req.content.decode("utf-8"))
        return _gemini_json_response(
            {
                "summary": "Returned 3 customers with sensitive contact fields masked.",
                "key_observations": ["Email and phone values were redacted."],
            }
        )

    explanation = explain_query_result(
        "Show customer contacts",
        exec_res,
        gemini_service=_make_mock_transport_gemini(_explain_capture),
        settings=live_settings,
    )
    assert explanation.status == ResultExplanationStatus.EXPLAINED
    assert explanation.masked_columns == ("email", "phone")
    assert len(captured_body) == 1
    assert "[REDACTED]" in captured_body[0]
    if isinstance(sample_email, str) and sample_email:
        assert sample_email not in captured_body[0]
    # Original QueryExecutionResult remains unmutated.
    assert exec_res.rows[0][1] == sample_email

    # Gemini HTTP 429 failure leaves live PostgreSQL result intact.
    secret_key = "AIzaM7FailureIsolationKey55"

    def _rate_limit(_req: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            429,
            json={
                "error": {
                    "code": 429,
                    "message": f"Quota exceeded for {secret_key}",
                    "status": "RESOURCE_EXHAUSTED",
                }
            },
        )

    failed_exp = explain_query_result(
        "Show customer contacts",
        exec_res,
        gemini_service=_make_mock_transport_gemini(_rate_limit, api_key=secret_key),
        settings=live_settings,
    )
    assert failed_exp.status == ResultExplanationStatus.UNAVAILABLE
    assert failed_exp.summary is None
    assert failed_exp.error_message is not None
    assert secret_key not in failed_exp.error_message
    assert exec_res.status == QueryExecutionStatus.SUCCEEDED
    assert len(exec_res.rows) == 3


def test_live_rejected_sql_never_reaches_postgres_and_db_role_controls(
    db_engine: Engine,
    live_schema: DatabaseSchema,
    live_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    executed_sql: list[str] = []
    original_execute = Connection.execute

    def _spy_execute(self: Connection, stmt: object, *args: object, **kwargs: object) -> object:
        executed_sql.append(str(stmt))
        return original_execute(self, stmt, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(Connection, "execute", _spy_execute)

    # Rejected destructive SQL never touches Connection.execute.
    bad_sql = "DELETE FROM orders"
    bad_m6 = validate_sql(bad_sql, live_schema)
    rej_res = execute_validated_query(
        _make_m5_response(bad_sql, live_schema.database_name),
        bad_m6,
        engine=db_engine,
        settings=live_settings,
    )
    assert rej_res.status == QueryExecutionStatus.REJECTED
    assert rej_res.error is not None
    assert rej_res.error.code == QueryExecutionErrorCode.UNVALIDATED_SQL
    assert executed_sql == []

    # Direct PostgreSQL defense-in-depth checks on least-privilege querymate_app role:
    # 1. Read-only transaction rejects INSERT (SQLSTATE 25006).
    with db_engine.connect() as conn:
        tx = conn.begin()
        try:
            conn.exec_driver_sql("SET TRANSACTION READ ONLY")
            with pytest.raises(DBAPIError) as ro_exc:
                conn.exec_driver_sql(
                    "INSERT INTO customers (first_name, last_name, email, city, state) "
                    "VALUES ('Test', 'User', 'never@example.com', 'X', 'Y')"
                )
            assert getattr(ro_exc.value.orig, "sqlstate", None) == "25006"
        finally:
            tx.rollback()

    # 2. Server-side statement_timeout cancels slow query (SQLSTATE 57014).
    with db_engine.connect() as conn:
        tx = conn.begin()
        try:
            conn.exec_driver_sql("SET TRANSACTION READ ONLY")
            conn.exec_driver_sql("SET LOCAL statement_timeout = 150")
            with pytest.raises(DBAPIError) as to_exc:
                conn.exec_driver_sql("SELECT pg_sleep(2)")
            assert getattr(to_exc.value.orig, "sqlstate", None) == "57014"
        finally:
            tx.rollback()


def test_live_set_local_does_not_leak_across_pooled_connections(
    live_schema: DatabaseSchema,
    live_settings: Settings,
) -> None:
    """Use a single-connection pool to prove SET LOCAL resets cleanly after rollback."""
    single_engine = create_engine(
        live_settings.get_validated_database_url(),
        pool_size=1,
        max_overflow=0,
        pool_pre_ping=True,
    )
    try:
        with single_engine.connect() as conn:
            default_timeout = conn.execute(text("SHOW statement_timeout")).scalar_one()
            default_ro = conn.execute(text("SHOW transaction_read_only")).scalar_one()

        sql = "SELECT order_id FROM orders ORDER BY order_id LIMIT 1"
        exec_res = execute_validated_query(
            _make_m5_response(sql, live_schema.database_name),
            validate_sql(sql, live_schema),
            timeout_ms=1234,
            engine=single_engine,
            settings=live_settings,
        )
        assert exec_res.status == QueryExecutionStatus.SUCCEEDED

        with single_engine.connect() as conn:
            after_timeout = conn.execute(text("SHOW statement_timeout")).scalar_one()
            after_ro = conn.execute(text("SHOW transaction_read_only")).scalar_one()
            current_role = conn.execute(text("SELECT current_user")).scalar_one()
            is_super = conn.execute(
                text("SELECT rolsuper FROM pg_roles WHERE rolname = current_user")
            ).scalar_one()

        assert after_timeout == default_timeout
        assert after_ro == default_ro
        assert current_role == "querymate_app"
        assert is_super is False
    finally:
        single_engine.dispose()
