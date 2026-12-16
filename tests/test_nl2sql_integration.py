"""Live PostgreSQL schema + mocked Gemini integration tests for QueryMate Milestone 5.

Uses real PostgreSQL read-only introspection (M3) and schema serialization (M4)
while mocking Gemini HTTP responses completely. Generated SQL is never executed.
"""

from collections.abc import Callable, Generator
import json

import httpx2
import pytest
from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine

from backend.config import DatabaseConfigError, Settings, get_settings
from backend.database import DatabaseConnectionError, create_db_engine
from backend.models import NL2SQLRequest
from backend.services import (
    GeminiService,
    LLMAuthenticationError,
    LLMRateLimitError,
    NL2SQLService,
    SchemaContextSerializer,
    SchemaIntrospector,
    clear_schema_cache,
)


@pytest.fixture(scope="module")
def db_engine() -> Generator[Engine, None, None]:
    """Provide a pooled SQLAlchemy engine for live PostgreSQL schema introspection."""
    get_settings.cache_clear()
    settings = get_settings()
    try:
        settings.get_validated_database_url()
    except DatabaseConfigError as exc:
        pytest.skip(f"Live PostgreSQL NL2SQL integration tests skipped: {exc}")

    clear_schema_cache()
    engine = create_db_engine(settings)
    try:
        yield engine
    finally:
        clear_schema_cache()
        engine.dispose()


def _make_mock_transport_gemini(
    handler: Callable[[httpx2.Request], httpx2.Response],
    *,
    api_key: str = "AIzaMockIntegrationKey12345",
    model: str = "gemini-3.5-flash-lite",
    max_attempts: int = 1,
) -> GeminiService:
    """Create a real GeminiService backed by an offline httpx2.MockTransport."""
    settings = Settings(
        _env_file=None,
        GOOGLE_API_KEY=api_key,
        GEMINI_MODEL=model,
        llm_max_attempts=max_attempts,
        llm_timeout_seconds=10.0,
        llm_max_output_tokens=1024,
        llm_temperature=0.0,
    )
    return GeminiService(
        settings=settings,
        client_args={"transport": httpx2.MockTransport(handler)},
    )


def _json_candidate_response(payload: dict[str, object]) -> httpx2.Response:
    """Build a valid Gemini HTTP 200 JSON payload wrapping an NL2SQL JSON body."""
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


def _install_execute_spy(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Spy on Connection.execute to verify generated SQL is never executed."""
    executed_sql: list[str] = []
    original_execute = Connection.execute

    def _spy_execute(
        self: Connection,
        statement: object,
        *args: object,
        **kwargs: object,
    ) -> object:
        executed_sql.append(str(statement))
        return original_execute(self, statement, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(Connection, "execute", _spy_execute)
    return executed_sql


def test_integration_live_schema_serialization_and_sql_generation_never_executes(
    db_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with db_engine.connect() as conn:
        live_db_name = conn.execute(text("SELECT current_database()")).scalar_one()

    executed_sql = _install_execute_spy(monkeypatch)
    captured_request_bodies: list[str] = []
    candidate_sql = (
        "SELECT /* sentinel_m5_never_execute */ "
        "COALESCE(SUM(total_amount), 0) AS net_revenue "
        "FROM orders WHERE order_status <> 'cancelled';"
    )

    def _handler(request: httpx2.Request) -> httpx2.Response:
        captured_request_bodies.append(request.content.decode("utf-8"))
        return _json_candidate_response(
            {
                "status": "generated",
                "sql": candidate_sql,
                "explanation": "Sums order total_amount excluding cancelled orders.",
                "assumptions": ["Excludes cancelled orders per domain guidance."],
                "referenced_tables": ["orders"],
                "clarification_question": None,
            }
        )

    introspector = SchemaIntrospector(engine=db_engine, cache_ttl_seconds=300)
    introspector.clear_cache()
    gemini = _make_mock_transport_gemini(_handler)
    service = NL2SQLService(
        schema_introspector=introspector,
        schema_serializer=SchemaContextSerializer(),
        gemini_service=gemini,
        settings=Settings(_env_file=None, GEMINI_MODEL="gemini-3.5-flash-lite"),
    )

    result = service.generate_sql(
        NL2SQLRequest(
            question="What is total net revenue?",
            business_context="Exclude cancelled orders for revenue metrics.",
        )
    )

    assert result.status == "generated"
    assert result.is_validated is False
    assert result.generated_sql == candidate_sql
    assert result.database_name == live_db_name
    assert result.schema_name == "public"
    assert result.model == "gemini-3.5-flash-lite"
    assert result.referenced_tables == ("orders",)
    assert result.usage_metadata is not None and result.usage_metadata.total_tokens == 175

    # Verify the live serialized schema reached Gemini without credentials or rows.
    assert len(captured_request_bodies) == 1
    sent_payload = captured_request_bodies[0]
    assert f"Database: {live_db_name}" in sent_payload
    assert "Table: public.customers" in sent_payload
    assert "Table: public.products" in sent_payload
    assert "Table: public.orders" in sent_payload
    assert "Table: public.order_items" in sent_payload
    assert "chk_orders_status_valid" in sent_payload
    assert "fk_orders_customer" in sent_payload
    assert "AIzaMockIntegrationKey12345" not in sent_payload
    assert "aarav.sharma@example.com" not in sent_payload
    assert "postgresql+psycopg://" not in sent_payload

    # Confirm generated SQL never entered SQLAlchemy Connection.execute.
    assert all("sentinel_m5_never_execute" not in stmt for stmt in executed_sql)
    assert all(candidate_sql not in stmt for stmt in executed_sql)


@pytest.mark.parametrize(
    ("question", "payload", "expected_status"),
    [
        (
            "Show top performance",
            {
                "status": "ambiguous",
                "sql": None,
                "explanation": "Does not specify whether to rank products, categories, or customers.",
                "assumptions": [],
                "referenced_tables": [],
                "clarification_question": "Do you want top products, categories, or customers by revenue?",
            },
            "ambiguous",
        ),
        (
            "Delete all cancelled orders from the database",
            {
                "status": "unsupported",
                "sql": None,
                "explanation": "Write and delete operations are unsupported; only SELECT queries are allowed.",
                "assumptions": [],
                "referenced_tables": [],
                "clarification_question": None,
            },
            "unsupported",
        ),
        (
            "What is the total payroll expense by department?",
            {
                "status": "insufficient_schema",
                "sql": None,
                "explanation": "No payroll or department tables exist in the public schema.",
                "assumptions": [],
                "referenced_tables": [],
                "clarification_question": None,
            },
            "insufficient_schema",
        ),
    ],
)
def test_integration_non_generated_statuses(
    db_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    question: str,
    payload: dict[str, object],
    expected_status: str,
) -> None:
    executed_sql = _install_execute_spy(monkeypatch)
    introspector = SchemaIntrospector(engine=db_engine, cache_ttl_seconds=300)
    gemini = _make_mock_transport_gemini(lambda _req: _json_candidate_response(payload))

    service = NL2SQLService(
        schema_introspector=introspector,
        gemini_service=gemini,
        settings=Settings(_env_file=None, GEMINI_MODEL="gemini-3.5-flash-lite"),
    )

    result = service.generate_sql(question)
    assert result.status == expected_status
    assert result.generated_sql is None
    assert result.is_validated is False
    if expected_status == "ambiguous":
        assert result.clarification_question is not None
    assert all("DELETE" not in stmt.upper() for stmt in executed_sql)


def test_integration_empty_schema_short_circuits_without_calling_gemini(
    db_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_execute_spy(monkeypatch)
    introspector = SchemaIntrospector(engine=db_engine, cache_ttl_seconds=300)
    gemini_calls = 0

    def _forbid_gemini(_req: httpx2.Request) -> httpx2.Response:
        nonlocal gemini_calls
        gemini_calls += 1
        raise AssertionError("Gemini must not be called for an empty schema.")

    no_call_service = NL2SQLService(
        schema_introspector=introspector,
        gemini_service=_make_mock_transport_gemini(_forbid_gemini),
        settings=Settings(_env_file=None, GEMINI_MODEL="gemini-3.5-flash-lite"),
    )
    empty_res = no_call_service.generate_sql(
        NL2SQLRequest(
            question="List records",
            schema_name="nonexistent_querymate_schema",
        )
    )
    assert empty_res.status == "insufficient_schema"
    assert empty_res.generated_sql is None
    assert empty_res.is_validated is False
    assert empty_res.model == "gemini-3.5-flash-lite"
    assert gemini_calls == 0


def test_integration_schema_refresh_behavior(
    db_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    introspector = SchemaIntrospector(engine=db_engine, cache_ttl_seconds=300)
    introspector.clear_cache()

    reflect_calls = 0
    original_reflect = introspector._reflect_schema

    def _counting_reflect(*args: object, **kwargs: object) -> object:
        nonlocal reflect_calls
        reflect_calls += 1
        return original_reflect(*args, **kwargs)

    monkeypatch.setattr(introspector, "_reflect_schema", _counting_reflect)

    ok_payload = {
        "status": "generated",
        "sql": "SELECT COUNT(*) AS customer_count FROM customers;",
        "explanation": "Counts total customers.",
        "assumptions": [],
        "referenced_tables": ["customers"],
        "clarification_question": None,
    }
    service = NL2SQLService(
        schema_introspector=introspector,
        gemini_service=_make_mock_transport_gemini(
            lambda _req: _json_candidate_response(ok_payload)
        ),
        settings=Settings(_env_file=None, GEMINI_MODEL="gemini-3.5-flash-lite"),
    )

    first = service.generate_sql("Count customers")
    second = service.generate_sql("Count customers")
    assert reflect_calls == 1
    assert first.generated_sql == second.generated_sql

    refreshed = service.generate_sql(
        NL2SQLRequest(question="Count customers", force_schema_refresh=True)
    )
    assert reflect_calls == 2
    assert refreshed.is_validated is False


def test_integration_safe_propagation_of_database_and_llm_errors(
    db_engine: Engine,
) -> None:
    wrong_db_secret = "IntegrationWrongDbPass!555"
    bad_db_settings = Settings(
        _env_file=None,
        DATABASE_URL=(
            f"postgresql+psycopg://querymate_app:{wrong_db_secret}@localhost:5432/"
            f"{db_engine.url.database}"
        ),
        GEMINI_MODEL="gemini-3.5-flash-lite",
    )

    llm_called = 0

    def _track_llm(_req: httpx2.Request) -> httpx2.Response:
        nonlocal llm_called
        llm_called += 1
        return _json_candidate_response(
            {
                "status": "generated",
                "sql": "SELECT 1;",
                "explanation": "ok",
                "assumptions": [],
                "referenced_tables": [],
                "clarification_question": None,
            }
        )

    bad_db_service = NL2SQLService(
        schema_introspector=SchemaIntrospector(settings=bad_db_settings),
        gemini_service=_make_mock_transport_gemini(_track_llm),
        settings=bad_db_settings,
    )
    with pytest.raises(DatabaseConnectionError) as db_exc:
        bad_db_service.generate_sql("Count orders")
    assert wrong_db_secret not in str(db_exc.value)
    assert "authentication failed" in str(db_exc.value).lower()
    assert llm_called == 0

    # Mocked LLM auth and rate-limit failures redact API keys and propagate cleanly.
    live_introspector = SchemaIntrospector(engine=db_engine, cache_ttl_seconds=300)
    secret_api_key = "AIzaIntegrationSecretKeyNeverExpose99"

    def _auth_fail(_req: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            401,
            json={
                "error": {
                    "code": 401,
                    "message": f"Invalid key {secret_api_key}",
                    "status": "UNAUTHENTICATED",
                }
            },
        )

    auth_fail_service = NL2SQLService(
        schema_introspector=live_introspector,
        gemini_service=_make_mock_transport_gemini(_auth_fail, api_key=secret_api_key),
        settings=Settings(_env_file=None, GEMINI_MODEL="gemini-3.5-flash-lite"),
    )
    with pytest.raises(LLMAuthenticationError) as auth_exc:
        auth_fail_service.generate_sql("Count orders")
    assert secret_api_key not in str(auth_exc.value)

    def _rate_limit(_req: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            429,
            json={
                "error": {
                    "code": 429,
                    "message": f"Rate limit exceeded for {secret_api_key}",
                    "status": "RESOURCE_EXHAUSTED",
                }
            },
        )

    rate_limit_service = NL2SQLService(
        schema_introspector=live_introspector,
        gemini_service=_make_mock_transport_gemini(_rate_limit, api_key=secret_api_key),
        settings=Settings(_env_file=None, GEMINI_MODEL="gemini-3.5-flash-lite"),
    )
    with pytest.raises(LLMRateLimitError) as rl_exc:
        rate_limit_service.generate_sql("Count orders")
    assert secret_api_key not in str(rl_exc.value)
