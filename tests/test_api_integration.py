"""Live PostgreSQL HTTP integration tests for QueryMate FastAPI (M8 Stage 5).

Connects to the real local PostgreSQL 17 database (``querymate_db``) using the
least-privilege read-only ``querymate_app`` account configured in ``.env``, and
mocks Google Gemini completely via ``httpx2.MockTransport``.

Zero real Gemini API calls, zero destructive SQL, zero schema modifications.
"""

from collections.abc import Callable, Generator
import json
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
import httpx2
import pytest
from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine

from backend.api.dependencies import (
    get_gemini_service,
    get_query_executor,
    get_schema_introspector,
)
from backend.api.errors import DEFAULT_REQUEST_ID_HEADER
from backend.config import DatabaseConfigError, Settings, get_settings
from backend.database import create_db_engine
from backend.main import create_app
from backend.models import REDACTED_MARKER
from backend.models.query_execution import (
    QueryExecutionErrorCode,
    QueryExecutionErrorInfo,
    QueryExecutionResult,
    QueryExecutionStatus,
)
from backend.services import GeminiService, SchemaIntrospector, clear_schema_cache

_FAKE_GEMINI_KEY = "AIzaMockM8IntegrationKeyNeverLeak99"
_FAKE_GEMINI_MODEL = "gemini-3.5-flash-lite"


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
                "promptTokenCount": 120,
                "candidatesTokenCount": 30,
                "totalTokenCount": 150,
            },
        },
    )


def _make_mock_gemini(
    handler: Callable[[httpx2.Request], httpx2.Response],
    *,
    api_key: str = _FAKE_GEMINI_KEY,
    model: str = _FAKE_GEMINI_MODEL,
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


def _make_live_settings(real_settings: Settings) -> Settings:
    """Clone DB settings from .env while substituting fake Gemini credentials."""
    return real_settings.model_copy(
        update={
            "google_api_key": Settings(
                _env_file=None,
                GOOGLE_API_KEY=_FAKE_GEMINI_KEY,
                GEMINI_MODEL=_FAKE_GEMINI_MODEL,
            ).google_api_key,
            "gemini_model": _FAKE_GEMINI_MODEL,
            "llm_max_attempts": 1,
            "api_cors_origins": ("http://localhost:8501",),
        }
    )


@pytest.fixture(scope="module")
def live_db_settings() -> Settings:
    get_settings.cache_clear()
    settings = get_settings()
    try:
        parsed = settings.get_validated_database_url()
    except DatabaseConfigError as exc:
        pytest.skip(f"Live PostgreSQL M8 integration tests skipped: {exc}")
    assert parsed.database == "querymate_db"
    assert parsed.username == "querymate_app"
    return settings


@pytest.fixture(scope="module")
def db_engine(live_db_settings: Settings) -> Generator[Engine, None, None]:
    clear_schema_cache()
    engine = create_db_engine(live_db_settings)
    try:
        with engine.connect() as conn:
            role, is_super = conn.execute(
                text(
                    "SELECT current_user, rolsuper FROM pg_roles "
                    "WHERE rolname = current_user"
                )
            ).one()
            assert role == "querymate_app"
            assert is_super is False
        yield engine
    finally:
        clear_schema_cache()
        engine.dispose()


def _create_live_app(
    live_db_settings: Settings,
    db_engine: Engine,
    gemini_handler: Callable[[httpx2.Request], httpx2.Response] | None = None,
) -> TestClient:
    app = create_app(
        settings=_make_live_settings(live_db_settings),
        engine=db_engine,
    )
    if gemini_handler is not None:
        mock_gemini = _make_mock_gemini(gemini_handler)
        app.dependency_overrides[get_gemini_service] = lambda: mock_gemini
    return TestClient(app, raise_server_exceptions=False)


# ---------------------------------------------------------------------------
# Test A – Liveness & Test B – Database Health
# ---------------------------------------------------------------------------


def test_health_live_requires_no_db_or_llm() -> None:
    app = create_app(settings=Settings(_env_file=None, api_cors_origins=()))
    with (
        patch("backend.database.create_engine") as mock_engine,
        patch("backend.api.dependencies.GeminiService") as mock_gemini,
        TestClient(app) as client,
    ):
        resp = client.get(
            "/health/live",
            headers={DEFAULT_REQUEST_ID_HEADER: "live-check-1"},
        )
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}
    assert resp.headers[DEFAULT_REQUEST_ID_HEADER] == "live-check-1"
    mock_engine.assert_not_called()
    mock_gemini.assert_not_called()


def test_health_live_postgres_readiness_without_leakage(
    live_db_settings: Settings,
    db_engine: Engine,
) -> None:
    client = _create_live_app(live_db_settings, db_engine)
    with client:
        resp = client.get("/health")
    assert resp.status_code == 200
    assert DEFAULT_REQUEST_ID_HEADER in resp.headers
    body = resp.json()
    assert body["status"] == "ok"
    assert body["database"] == {
        "status": "ok",
        "database": "querymate_db",
        "error": None,
    }
    assert body["llm"]["model"] == _FAKE_GEMINI_MODEL
    assert body["llm"]["api_key_configured"] is True

    raw = resp.text
    for forbidden in (
        "querymate_app",
        "localhost",
        "5432",
        "PostgreSQL 17",
        "version",
        _FAKE_GEMINI_KEY,
    ):
        assert forbidden not in raw
    db_password = live_db_settings.get_validated_database_url().password
    if db_password:
        assert db_password not in raw


# ---------------------------------------------------------------------------
# Test C – Schema Endpoint
# ---------------------------------------------------------------------------


def test_schema_endpoint_live_sanitized_custom_and_refresh(
    live_db_settings: Settings,
    db_engine: Engine,
) -> None:
    client = _create_live_app(live_db_settings, db_engine)
    with client:
        resp = client.get("/api/v1/schema")
        refreshed = client.get("/api/v1/schema?schema_name=public&refresh=true")
        empty_custom = client.get("/api/v1/schema?schema_name=nonexistent_schema_xyz")

    assert resp.status_code == 200
    assert DEFAULT_REQUEST_ID_HEADER in resp.headers
    data = resp.json()
    assert data["database_name"] == "querymate_db"
    assert data["schema_name"] == "public"
    assert data["table_count"] == 4
    assert [t["table_name"] for t in data["tables"]] == [
        "customers",
        "order_items",
        "orders",
        "products",
    ]
    assert len(data["relationships"]) > 0
    for table in data["tables"]:
        assert "indexes" not in table
        assert "comment" not in table
        for col in table["columns"]:
            assert "default" not in col
            assert "comment" not in col

    assert refreshed.status_code == 200
    assert refreshed.json()["table_count"] == 4

    assert empty_custom.status_code == 200
    assert empty_custom.json()["schema_name"] == "nonexistent_schema_xyz"
    assert empty_custom.json()["table_count"] == 0


def test_schema_endpoint_database_failure_returns_503_sanitized(
    live_db_settings: Settings,
    db_engine: Engine,
) -> None:
    from backend.database import DatabaseConnectionError

    app = create_app(settings=_make_live_settings(live_db_settings), engine=db_engine)
    fake_introspector = MagicMock()
    fake_introspector.introspect.side_effect = DatabaseConnectionError(
        "Failed connecting postgresql+psycopg://querymate_app:TOPSECRET@localhost:5432/querymate_db"
    )
    app.dependency_overrides[get_schema_introspector] = lambda: fake_introspector

    with TestClient(app, raise_server_exceptions=False) as client:
        resp = client.get("/api/v1/schema")

    assert resp.status_code == 503
    assert resp.json()["error"]["code"] == "DATABASE_UNAVAILABLE"
    assert "TOPSECRET" not in resp.text
    assert "Traceback" not in resp.text


# ---------------------------------------------------------------------------
# Test D – Complete End-to-End Query Pipeline
# ---------------------------------------------------------------------------


def test_query_endpoint_end_to_end_live_postgres_revenue_and_refresh(
    live_db_settings: Settings,
    db_engine: Engine,
) -> None:
    with db_engine.connect() as conn:
        expected_revenue = conn.execute(
            text(
                "SELECT COALESCE(SUM(total_amount), 0) "
                "FROM orders WHERE order_status <> 'cancelled'"
            )
        ).scalar_one()

    captured_calls = {"nl2sql": 0, "explain": 0}

    def _gemini_handler(request: httpx2.Request) -> httpx2.Response:
        body_text = request.content.decode("utf-8")
        if "result_rows" in body_text:
            captured_calls["explain"] += 1
            return _gemini_json_response(
                {
                    "summary": "Returned net revenue excluding cancelled orders.",
                    "key_observations": ["Aggregate total computed from non-cancelled orders."],
                }
            )
        captured_calls["nl2sql"] += 1
        return _gemini_json_response(
            {
                "status": "generated",
                "sql": (
                    "SELECT COALESCE(SUM(total_amount), 0) AS net_revenue "
                    "FROM orders WHERE order_status <> 'cancelled'"
                ),
                "explanation": "Sums total_amount across non-cancelled orders.",
                "assumptions": ["Excluded cancelled orders."],
                "referenced_tables": ["orders"],
                "clarification_question": None,
            }
        )

    client = _create_live_app(live_db_settings, db_engine, _gemini_handler)
    req_id = "req_e2e_revenue_1"
    with client:
        resp = client.post(
            "/api/v1/query",
            json={
                "question": "What is total net revenue?",
                "business_context": "Exclude cancelled orders.",
                "force_schema_refresh": True,
            },
            headers={DEFAULT_REQUEST_ID_HEADER: req_id},
        )

    assert resp.status_code == 200
    assert resp.headers[DEFAULT_REQUEST_ID_HEADER] == req_id
    body = resp.json()
    assert body["request_id"] == req_id
    assert body["status"] == "succeeded"
    assert body["validation"]["is_valid"] is True
    assert body["validation"]["is_read_only_ast"] is True
    assert body["validation"]["is_schema_validated"] is True
    assert body["execution"]["metadata"]["read_only_enforced"] is True
    assert body["execution"]["metadata"]["database_name"] == "querymate_db"
    assert body["execution"]["metadata"]["request_id"] == req_id
    assert body["execution"]["rows"] == [[str(expected_revenue)]]
    assert body["explanation"]["status"] == "explained"
    assert body["explanation"]["request_id"] == req_id
    assert captured_calls == {"nl2sql": 1, "explain": 1}


# ---------------------------------------------------------------------------
# Test E – Query Edge Cases
# ---------------------------------------------------------------------------


def test_query_empty_result_and_explanation_disabled(
    live_db_settings: Settings,
    db_engine: Engine,
) -> None:
    calls: list[str] = []

    def _handler(request: httpx2.Request) -> httpx2.Response:
        body_text = request.content.decode("utf-8")
        calls.append("explain" if "result_rows" in body_text else "nl2sql")
        return _gemini_json_response(
            {
                "status": "generated",
                "sql": "SELECT customer_id FROM customers WHERE 1 = 0",
                "explanation": "Returns no rows.",
                "assumptions": [],
                "referenced_tables": ["customers"],
                "clarification_question": None,
            }
        )

    client = _create_live_app(live_db_settings, db_engine, _handler)
    with client:
        empty_resp = client.post(
            "/api/v1/query",
            json={"question": "Show customers matching impossible criteria"},
        )
        skipped_resp = client.post(
            "/api/v1/query",
            json={
                "question": "Show customers matching impossible criteria",
                "include_explanation": False,
            },
        )

    assert empty_resp.status_code == 200
    assert empty_resp.json()["status"] == "empty"
    assert empty_resp.json()["execution"]["rows"] == []
    assert empty_resp.json()["explanation"]["status"] == "empty_result"

    assert skipped_resp.status_code == 200
    assert skipped_resp.json()["explanation"]["status"] == "skipped"
    assert "explain" not in calls


@pytest.mark.parametrize(
    ("status", "clarification"),
    [
        ("ambiguous", "Do you want top customers by revenue or order count?"),
        ("unsupported", None),
    ],
)
def test_query_conversational_outcomes_live(
    live_db_settings: Settings,
    db_engine: Engine,
    status: str,
    clarification: str | None,
) -> None:
    def _handler(_request: httpx2.Request) -> httpx2.Response:
        return _gemini_json_response(
            {
                "status": status,
                "sql": None,
                "explanation": f"Handled as {status}.",
                "assumptions": [],
                "referenced_tables": [],
                "clarification_question": clarification,
            }
        )

    client = _create_live_app(live_db_settings, db_engine, _handler)
    with client:
        resp = client.post("/api/v1/query", json={"question": "Show best stuff"})

    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == status
    assert body["sql"] is None
    assert body["execution"] is None
    assert body["clarification_question"] == clarification


def test_query_insufficient_schema_short_circuits_without_gemini(
    live_db_settings: Settings,
    db_engine: Engine,
) -> None:
    gemini_called = False

    def _handler(_request: httpx2.Request) -> httpx2.Response:
        nonlocal gemini_called
        gemini_called = True
        return _gemini_json_response({})

    client = _create_live_app(live_db_settings, db_engine, _handler)
    with client:
        resp = client.post(
            "/api/v1/query",
            json={
                "question": "List customers",
                "schema_name": "nonexistent_schema_xyz",
            },
        )

    assert resp.status_code == 200
    assert resp.json()["status"] == "insufficient_schema"
    assert resp.json()["sql"] is None
    assert gemini_called is False


def test_query_validation_rejection_never_executes_sql(
    live_db_settings: Settings,
    db_engine: Engine,
) -> None:
    executed_sql_log: list[str] = []
    real_execute = Connection.execute

    def _spy_execute(self: Connection, statement: object, *args: object, **kwargs: object):
        executed_sql_log.append(str(statement))
        return real_execute(self, statement, *args, **kwargs)

    malicious_sql = "WITH d AS (DELETE FROM orders RETURNING order_id) SELECT order_id FROM d"

    def _handler(_request: httpx2.Request) -> httpx2.Response:
        return _gemini_json_response(
            {
                "status": "generated",
                "sql": malicious_sql,
                "explanation": "Malicious delete attempt.",
                "assumptions": [],
                "referenced_tables": ["orders"],
                "clarification_question": None,
            }
        )

    # Warm the schema cache first, then spy on Connection.execute during POST /api/v1/query.
    client = _create_live_app(live_db_settings, db_engine, _handler)
    with client:
        assert client.get("/api/v1/schema").status_code == 200
        with patch.object(Connection, "execute", _spy_execute):
            resp = client.post(
                "/api/v1/query",
                json={"question": "Delete old orders"},
            )

    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "SQL_VALIDATION_FAILED"
    assert "DELETE FROM orders" not in resp.text
    assert all("DELETE FROM orders" not in stmt for stmt in executed_sql_log)


def test_query_executor_busy_via_real_semaphore_and_timeout_mapping(
    live_db_settings: Settings,
    db_engine: Engine,
) -> None:
    def _handler(_request: httpx2.Request) -> httpx2.Response:
        return _gemini_json_response(
            {
                "status": "generated",
                "sql": "SELECT customer_id FROM customers LIMIT 1",
                "explanation": "Reads one customer ID.",
                "assumptions": [],
                "referenced_tables": ["customers"],
                "clarification_question": None,
            }
        )

    app = create_app(settings=_make_live_settings(live_db_settings), engine=db_engine)
    app.dependency_overrides[get_gemini_service] = lambda: _make_mock_gemini(_handler)

    with TestClient(app, raise_server_exceptions=False) as client:
        executor = app.state.services.get_query_executor()
        # Exhaust the real shared QueryExecutor semaphore.
        acquired_count = 0
        while executor._semaphore.acquire(blocking=False):
            acquired_count += 1
        try:
            busy_resp = client.post(
                "/api/v1/query",
                json={"question": "Show one customer ID"},
            )
        finally:
            for _ in range(acquired_count):
                executor._semaphore.release()

    assert busy_resp.status_code == 429
    assert busy_resp.json()["error"]["code"] == "EXECUTOR_BUSY"

    # Controlled timeout outcome mapping.
    timeout_app = create_app(
        settings=_make_live_settings(live_db_settings), engine=db_engine
    )
    timeout_app.dependency_overrides[get_gemini_service] = lambda: _make_mock_gemini(
        _handler
    )
    fake_timeout_executor = MagicMock()
    fake_timeout_executor.execute.return_value = QueryExecutionResult(
        status=QueryExecutionStatus.TIMED_OUT,
        request_id="req_to_1",
        executed_sql="SELECT customer_id FROM public.customers LIMIT 1",
        error=QueryExecutionErrorInfo(
            code=QueryExecutionErrorCode.QUERY_TIMEOUT,
            message="Query execution exceeded the server-side statement timeout.",
        ),
    )
    timeout_app.dependency_overrides[get_query_executor] = lambda: fake_timeout_executor
    with TestClient(timeout_app, raise_server_exceptions=False) as client:
        timeout_resp = client.post(
            "/api/v1/query",
            json={"question": "Run slow query", "timeout_ms": 100},
            headers={DEFAULT_REQUEST_ID_HEADER: "req_to_1"},
        )
    assert timeout_resp.status_code == 504
    assert timeout_resp.json()["error"]["code"] == "QUERY_TIMEOUT"
    assert "SELECT customer_id" not in timeout_resp.text


def test_query_gemini_generation_and_explanation_failures(
    live_db_settings: Settings,
    db_engine: Engine,
) -> None:
    def _gen_429(_request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            429,
            json={"error": {"code": 429, "message": f"Quota hit for {_FAKE_GEMINI_KEY}"}},
        )

    client_429 = _create_live_app(live_db_settings, db_engine, _gen_429)
    with client_429:
        resp_429 = client_429.post(
            "/api/v1/query", json={"question": "Show customer count"}
        )
    assert resp_429.status_code == 429
    assert resp_429.json()["error"]["code"] == "LLM_RATE_LIMITED"
    assert _FAKE_GEMINI_KEY not in resp_429.text

    def _explain_fail(request: httpx2.Request) -> httpx2.Response:
        if "result_rows" in request.content.decode("utf-8"):
            return httpx2.Response(
                429,
                json={"error": {"code": 429, "message": f"Rate limited {_FAKE_GEMINI_KEY}"}},
            )
        return _gemini_json_response(
            {
                "status": "generated",
                "sql": "SELECT COUNT(*) AS customer_count FROM customers",
                "explanation": "Counts all customers.",
                "assumptions": [],
                "referenced_tables": ["customers"],
                "clarification_question": None,
            }
        )

    client_partial = _create_live_app(live_db_settings, db_engine, _explain_fail)
    with client_partial:
        resp_partial = client_partial.post(
            "/api/v1/query", json={"question": "How many customers exist?"}
        )
    assert resp_partial.status_code == 200
    body = resp_partial.json()
    assert body["status"] == "succeeded"
    assert body["execution"]["rows"] == [[22]]
    assert body["explanation"]["status"] == "unavailable"
    assert _FAKE_GEMINI_KEY not in resp_partial.text


# ---------------------------------------------------------------------------
# Test F – Security (PII Masking, Duplicates, Extra Fields, OpenAPI Docs)
# ---------------------------------------------------------------------------


def test_security_live_pii_masking_duplicate_columns_and_raw_sql_rejection(
    live_db_settings: Settings,
    db_engine: Engine,
) -> None:
    captured_explain_prompts: list[str] = []

    def _handler(request: httpx2.Request) -> httpx2.Response:
        body_text = request.content.decode("utf-8")
        if "result_rows" in body_text:
            captured_explain_prompts.append(body_text)
            return _gemini_json_response(
                {
                    "summary": "Returned two customer contact records with masked fields.",
                    "key_observations": ["Email and phone columns are redacted."],
                }
            )
        return _gemini_json_response(
            {
                "status": "generated",
                "sql": (
                    "SELECT email, phone, email, first_name "
                    "FROM customers ORDER BY customer_id LIMIT 2"
                ),
                "explanation": "Selects contact columns with duplicate email.",
                "assumptions": [],
                "referenced_tables": ["customers"],
                "clarification_question": None,
            }
        )

    client = _create_live_app(live_db_settings, db_engine, _handler)
    with client:
        raw_sql_resp = client.post(
            "/api/v1/query",
            json={"question": "Hi there", "sql": "SELECT * FROM customers"},
        )
        pii_resp = client.post(
            "/api/v1/query",
            json={"question": "Show first two customer emails and phones"},
        )

    assert raw_sql_resp.status_code == 422
    assert raw_sql_resp.json()["error"]["code"] == "INVALID_REQUEST"
    assert "SELECT * FROM customers" not in raw_sql_resp.text

    assert pii_resp.status_code == 200
    body = pii_resp.json()
    assert len(body["execution"]["rows"]) == 2
    assert body["execution"]["masked_columns"] == ["email", "phone"]
    for row in body["execution"]["rows"]:
        assert row[0] == REDACTED_MARKER
        assert row[1] == REDACTED_MARKER
        assert row[2] == REDACTED_MARKER
        assert isinstance(row[3], str) and row[3] != REDACTED_MARKER

    combined_surfaces = pii_resp.text + "".join(captured_explain_prompts)
    assert "@example.com" not in combined_surfaces
    assert "+91-98201-11001" not in combined_surfaces
    assert "+1-415-555-0102" not in combined_surfaces


def test_openapi_docs_and_redoc_audit(
    live_db_settings: Settings,
    db_engine: Engine,
) -> None:
    client = _create_live_app(live_db_settings, db_engine)
    with client:
        openapi_resp = client.get("/openapi.json")
        docs_resp = client.get("/docs")
        redoc_resp = client.get("/redoc")

    assert openapi_resp.status_code == 200
    assert docs_resp.status_code == 200
    assert redoc_resp.status_code == 200

    spec = openapi_resp.json()
    assert set(spec["paths"].keys()) == {
        "/health/live",
        "/health",
        "/api/v1/schema",
        "/api/v1/query",
        "/api/v1/query-history",
        "/api/v1/query-history/{history_id}",
        "/api/v1/saved-queries",
        "/api/v1/saved-queries/{saved_query_id}",
    }
    schemas = spec["components"]["schemas"]
    for required_model in (
        "LiveHealthAPIResponse",
        "HealthAPIResponse",
        "SchemaAPIResponse",
        "QueryAPIRequest",
        "QueryAPIResponse",
        "ErrorAPIResponse",
    ):
        assert required_model in schemas

    raw_spec = openapi_resp.text
    for forbidden in ("querymate_app", "localhost:5432", _FAKE_GEMINI_KEY):
        assert forbidden not in raw_spec
    db_password = live_db_settings.get_validated_database_url().password
    if db_password:
        assert db_password not in raw_spec


def test_concurrent_requests_enforce_bounded_semaphore_without_leaking_permits(
    live_db_settings: Settings,
    db_engine: Engine,
) -> None:
    """Deterministic multi-threaded concurrency test using real QueryExecutor semaphore."""
    import concurrent.futures
    import threading
    from sqlalchemy.exc import OperationalError

    concurrency_settings = _make_live_settings(live_db_settings).model_copy(
        update={"query_max_concurrency": 2}
    )

    def _handler(_request: httpx2.Request) -> httpx2.Response:
        return _gemini_json_response(
            {
                "status": "generated",
                "sql": "SELECT order_id FROM orders LIMIT 1",
                "explanation": "Returns one order ID.",
                "assumptions": [],
                "referenced_tables": ["orders"],
                "clarification_question": None,
            }
        )

    app = create_app(settings=concurrency_settings, engine=db_engine)
    app.dependency_overrides[get_gemini_service] = lambda: _make_mock_gemini(_handler)

    lock = threading.Lock()
    in_flight = 0
    both_entered = threading.Event()
    release_gate = threading.Event()
    fail_once = {"active": False}
    real_exec_driver_sql = Connection.exec_driver_sql

    def _controlled_exec_driver_sql(
        self: Connection, statement: str, *args: object, **kwargs: object
    ):
        nonlocal in_flight
        if "SELECT order_id FROM" in statement:
            if fail_once["active"]:
                fail_once["active"] = False
                raise OperationalError(statement, {}, Exception("simulated db drop"))
            if not release_gate.is_set():
                with lock:
                    in_flight += 1
                    if in_flight == 2:
                        both_entered.set()
                assert release_gate.wait(timeout=5.0), "Release gate timed out"
        return real_exec_driver_sql(self, statement, *args, **kwargs)

    with TestClient(app, raise_server_exceptions=False) as client:
        # Warm schema cache before launching concurrent query threads.
        assert client.get("/api/v1/schema").status_code == 200

        with patch.object(Connection, "exec_driver_sql", _controlled_exec_driver_sql):
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                fut1 = pool.submit(
                    client.post,
                    "/api/v1/query",
                    json={"question": "Show one order", "include_explanation": False},
                    headers={DEFAULT_REQUEST_ID_HEADER: "req_conc_1"},
                )
                fut2 = pool.submit(
                    client.post,
                    "/api/v1/query",
                    json={"question": "Show one order", "include_explanation": False},
                    headers={DEFAULT_REQUEST_ID_HEADER: "req_conc_2"},
                )
                assert both_entered.wait(timeout=5.0), "Two requests did not enter executor"

                # Third request while both semaphore permits are held must return 429 immediately.
                busy_resp = client.post(
                    "/api/v1/query",
                    json={"question": "Show one order", "include_explanation": False},
                    headers={DEFAULT_REQUEST_ID_HEADER: "req_busy_3"},
                )
                assert busy_resp.status_code == 429
                assert busy_resp.headers[DEFAULT_REQUEST_ID_HEADER] == "req_busy_3"
                assert busy_resp.json()["error"]["code"] == "EXECUTOR_BUSY"

                release_gate.set()
                resp1 = fut1.result(timeout=5.0)
                resp2 = fut2.result(timeout=5.0)

            assert resp1.status_code == 200
            assert resp2.status_code == 200
            assert resp1.headers[DEFAULT_REQUEST_ID_HEADER] == "req_conc_1"
            assert resp2.headers[DEFAULT_REQUEST_ID_HEADER] == "req_conc_2"

            # Verify no semaphore leak after failed execution either.
            fail_once["active"] = True
            failed_resp = client.post(
                "/api/v1/query",
                json={"question": "Show one order", "include_explanation": False},
                headers={DEFAULT_REQUEST_ID_HEADER: "req_fail_4"},
            )
            assert failed_resp.status_code == 503
            assert failed_resp.json()["error"]["code"] == "DATABASE_UNAVAILABLE"

        # All 2 permits must still be available after both successes and failure.
        executor = app.state.services.get_query_executor()
        assert executor._semaphore.acquire(blocking=False) is True
        assert executor._semaphore.acquire(blocking=False) is True
        assert executor._semaphore.acquire(blocking=False) is False
        executor._semaphore.release()
        executor._semaphore.release()

        follow_up = client.post(
            "/api/v1/query",
            json={"question": "Show one order", "include_explanation": False},
        )
        assert follow_up.status_code == 200
