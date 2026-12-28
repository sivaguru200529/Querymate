"""Multi-process HTTP end-to-end test: QueryMateAPIClient -> Uvicorn -> PostgreSQL.

Opt-in via ``@pytest.mark.e2e`` (excluded by ``pytest -m "not integration and not e2e"``).
Uses the real local PostgreSQL 17 database (least-privilege ``querymate_app`` role)
and mocks Gemini inside the Uvicorn subprocess via ``httpx2.MockTransport`` so zero
real Gemini API calls are ever made and zero production code is modified.
"""

import json
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

from fastapi import FastAPI
import httpx2
import pytest
from sqlalchemy import text

from backend.api.dependencies import get_gemini_service
from backend.config import DatabaseConfigError, Settings, get_settings
from backend.database import create_db_engine
from backend.main import create_app
from backend.services.gemini_service import GeminiService
from frontend.api_client import FrontendAPIError, QueryAPIRequest, QueryMateAPIClient
from frontend.config import FrontendSettings

pytestmark = pytest.mark.e2e

_FAKE_KEY = "AIzaMockE2EProcessKeyNeverLeak01"
_FAKE_MODEL = "gemini-3.5-flash-lite"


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
                "promptTokenCount": 90,
                "candidatesTokenCount": 24,
                "totalTokenCount": 114,
            },
        },
    )


def create_e2e_app() -> FastAPI:
    """ASGI factory launched by Uvicorn in the E2E subprocess (mocked Gemini only)."""
    get_settings.cache_clear()
    real_settings = get_settings()
    app_settings = real_settings.model_copy(
        update={
            "google_api_key": Settings(
                _env_file=None,
                GOOGLE_API_KEY=_FAKE_KEY,
                GEMINI_MODEL=_FAKE_MODEL,
            ).google_api_key,
            "gemini_model": _FAKE_MODEL,
            "llm_max_attempts": 1,
        }
    )

    def _mock_gemini_handler(request: httpx2.Request) -> httpx2.Response:
        body = request.content.decode("utf-8")
        if "result_rows" in body:
            return _gemini_json_response(
                {
                    "summary": "Returned live query results safely.",
                    "key_observations": ["Read-only execution completed."],
                }
            )
        lowered = body.lower()
        if "delete all orders" in lowered:
            return _gemini_json_response(
                {
                    "status": "generated",
                    "sql": "DELETE FROM orders",
                    "explanation": "Unsafe delete attempt.",
                    "assumptions": [],
                    "referenced_tables": ["orders"],
                    "clarification_question": None,
                }
            )
        if "customer emails" in lowered:
            return _gemini_json_response(
                {
                    "status": "generated",
                    "sql": "SELECT email, first_name FROM customers ORDER BY customer_id LIMIT 2",
                    "explanation": "Reads customer emails and first names.",
                    "assumptions": [],
                    "referenced_tables": ["customers"],
                    "clarification_question": None,
                }
            )
        return _gemini_json_response(
            {
                "status": "generated",
                "sql": (
                    "SELECT COALESCE(SUM(total_amount), 0) AS net_revenue "
                    "FROM orders WHERE order_status <> 'cancelled'"
                ),
                "explanation": "Sums non-cancelled order totals.",
                "assumptions": ["Excluded cancelled orders."],
                "referenced_tables": ["orders"],
                "clarification_question": None,
            }
        )

    mock_gemini = GeminiService(
        settings=Settings(
            _env_file=None,
            GOOGLE_API_KEY=_FAKE_KEY,
            GEMINI_MODEL=_FAKE_MODEL,
            llm_max_attempts=1,
            llm_timeout_seconds=10.0,
            llm_max_output_tokens=512,
            llm_temperature=0.0,
        ),
        client_args={"transport": httpx2.MockTransport(_mock_gemini_handler)},
    )
    app = create_app(settings=app_settings)
    app.dependency_overrides[get_gemini_service] = lambda: mock_gemini
    return app


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_for_server(base_url: str, *, timeout_seconds: float = 15.0) -> None:
    deadline = time.monotonic() + timeout_seconds
    health_url = f"{base_url}/health/live"
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(health_url, timeout=1.0) as resp:
                if resp.status == 200:
                    return
        except (urllib.error.URLError, TimeoutError, OSError):
            time.sleep(0.15)
    raise RuntimeError(f"E2E Uvicorn server did not become ready at {health_url}")


def test_multiprocess_http_e2e_client_uvicorn_postgres() -> None:
    get_settings.cache_clear()
    settings = get_settings()
    try:
        parsed = settings.get_validated_database_url()
    except DatabaseConfigError as exc:
        pytest.skip(f"E2E PostgreSQL test skipped: {exc}")
    assert parsed.username == "querymate_app"

    engine = create_db_engine(settings)
    try:
        with engine.connect() as conn:
            expected_revenue = conn.execute(
                text(
                    "SELECT COALESCE(SUM(total_amount), 0) "
                    "FROM orders WHERE order_status <> 'cancelled'"
                )
            ).scalar_one()
    finally:
        engine.dispose()

    port = _find_free_port()
    base_url = f"http://127.0.0.1:{port}"
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "tests.test_e2e_http:create_e2e_app",
            "--factory",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        _wait_for_server(base_url, timeout_seconds=15.0)

        with QueryMateAPIClient(
            FrontendSettings(api_base_url=base_url)
        ) as client:
            health = client.get_health()
            assert health.status == "ok"
            assert health.database.status == "ok"
            assert health.database.database == "querymate_db"

            schema = client.get_schema()
            assert schema.database_name == "querymate_db"
            assert schema.table_count == 4
            assert [t.table_name for t in schema.tables] == [
                "customers",
                "order_items",
                "orders",
                "products",
            ]

            revenue_resp = client.run_query(
                QueryAPIRequest(question="What is total net revenue?")
            )
            assert revenue_resp.status == "succeeded"
            assert revenue_resp.validation is not None
            assert revenue_resp.validation.is_valid is True
            assert revenue_resp.validation.is_read_only_ast is True
            assert revenue_resp.validation.is_schema_validated is True
            assert revenue_resp.execution is not None
            assert revenue_resp.execution.metadata.read_only_enforced is True
            assert revenue_resp.execution.rows == ((str(expected_revenue),),)
            assert revenue_resp.explanation is not None
            assert revenue_resp.explanation.status == "explained"

            pii_resp = client.run_query(
                QueryAPIRequest(question="Show customer emails")
            )
            assert pii_resp.status == "succeeded"
            assert pii_resp.execution is not None
            assert pii_resp.execution.masked_columns == ("email",)
            for row in pii_resp.execution.rows:
                assert row[0] == "[REDACTED]"
                assert "@example.com" not in str(row[0])

            with pytest.raises(FrontendAPIError) as rej_exc:
                client.run_query(QueryAPIRequest(question="Delete all orders"))
            assert rej_exc.value.code == "SQL_VALIDATION_FAILED"
            assert rej_exc.value.status_code == 422
            assert "DELETE FROM orders" not in rej_exc.value.message
    finally:
        proc.terminate()
        try:
            proc.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
