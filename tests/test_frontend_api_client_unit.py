"""Offline unit tests for frontend/api_client.py using httpx.MockTransport."""

from collections.abc import Callable
from datetime import datetime, timezone
import json

import httpx
from pydantic import ValidationError
import pytest

from frontend.api_client import (
    REQUEST_ID_HEADER,
    FrontendAPIError,
    HealthAPIResponse,
    QueryAPIRequest,
    QueryMateAPIClient,
    SchemaAPIResponse,
)
from frontend.config import FrontendSettings

_NOW_ISO = datetime(2026, 12, 24, 9, 15, tzinfo=timezone.utc).isoformat()


def _health_payload(status: str = "ok", db_status: str = "ok") -> dict[str, object]:
    return {
        "status": status,
        "database": {
            "status": db_status,
            "database": "querymate_db" if db_status == "ok" else None,
            "error": None if db_status == "ok" else "Database service is unavailable.",
        },
        "llm": {
            "model": "gemini-3.5-flash-lite",
            "api_key_configured": status == "ok",
            "timeout_seconds": 30.0,
            "max_output_tokens": 2048,
            "max_attempts": 3,
            "temperature": 0.0,
        },
        "timestamp": _NOW_ISO,
    }


def _schema_payload(schema_name: str = "public") -> dict[str, object]:
    return {
        "database_name": "querymate_db",
        "schema_name": schema_name,
        "dialect": "postgresql",
        "table_count": 1,
        "tables": [
            {
                "schema_name": schema_name,
                "table_name": "customers",
                "columns": [
                    {
                        "name": "customer_id",
                        "data_type": "integer",
                        "nullable": False,
                        "is_primary_key": True,
                        "is_unique": False,
                    },
                    {
                        "name": "email",
                        "data_type": "character varying",
                        "nullable": False,
                        "is_primary_key": False,
                        "is_unique": True,
                    },
                ],
                "primary_key": ["customer_id"],
                "primary_key_name": "customers_pkey",
                "foreign_keys": [],
                "unique_constraints": [
                    {"constraint_name": "uq_email", "columns": ["email"]}
                ],
                "check_constraints": [],
            }
        ],
        "relationships": [],
        "introspected_at": _NOW_ISO,
    }


def _error_payload(
    code: str,
    message: str = "Safe error message.",
    request_id: str = "req_err_1",
    issues: list[dict[str, str]] | None = None,
) -> dict[str, object]:
    return {
        "error": {
            "code": code,
            "message": message,
            "request_id": request_id,
            "issues": issues or [],
        }
    }


def _make_client(
    handler: Callable[[httpx.Request], httpx.Response],
    **settings_overrides: object,
) -> QueryMateAPIClient:
    defaults: dict[str, object] = {
        "api_base_url": "http://127.0.0.1:8000",
        "health_timeout_seconds": 5.0,
        "schema_timeout_seconds": 15.0,
        "query_timeout_seconds": 90.0,
    }
    defaults.update(settings_overrides)
    settings = FrontendSettings(**defaults)  # type: ignore[arg-type]
    return QueryMateAPIClient(
        settings=settings,
        transport=httpx.MockTransport(handler),
    )


def _succeeded_query_payload() -> dict[str, object]:
    return {
        "request_id": "req_q_1",
        "status": "succeeded",
        "question": "Total revenue?",
        "sql": "SELECT COALESCE(SUM(total_amount), 0) AS revenue FROM public.orders",
        "explanation_note": "Sums order totals.",
        "assumptions": ["Excluded cancelled orders."],
        "clarification_question": None,
        "validation": {
            "is_valid": True,
            "is_read_only_ast": True,
            "is_schema_validated": True,
            "referenced_tables": ["public.orders"],
            "warnings": [],
        },
        "execution": {
            "status": "succeeded",
            "columns": [
                {"name": "email", "data_type": "varchar"},
                {"name": "revenue", "data_type": "numeric"},
            ],
            "rows": [["[REDACTED]", "12450.50"]],
            "metadata": {
                "request_id": "req_q_1",
                "database_name": "querymate_db",
                "schema_name": "public",
                "row_count": 1,
                "truncated": False,
                "max_rows": 100,
                "timeout_ms": 5000,
                "duration_ms": 11.2,
                "executed_at": _NOW_ISO,
                "read_only_enforced": True,
            },
            "masked_columns": ["email"],
        },
        "explanation": {
            "status": "explained",
            "request_id": "req_q_1",
            "summary": "Total revenue is 12450.50.",
            "key_observations": ["One row returned."],
            "rows_provided_to_llm": 1,
            "was_truncated_for_llm": False,
            "masked_columns": ["email"],
            "model": "gemini-3.5-flash-lite",
            "usage_metadata": {
                "input_tokens": 100,
                "output_tokens": 25,
                "total_tokens": 125,
            },
            "error_message": None,
            "created_at": _NOW_ISO,
        },
        "warnings": [],
    }


class TestHealthClient:
    @pytest.mark.parametrize(
        ("http_status", "overall_status", "db_status"),
        [
            (200, "ok", "ok"),
            (200, "degraded", "ok"),
            (503, "unavailable", "unavailable"),
        ],
    )
    def test_get_health_parses_200_and_503_as_health_dto(
        self, http_status: int, overall_status: str, db_status: str
    ) -> None:
        def _handler(request: httpx.Request) -> httpx.Response:
            assert request.method == "GET"
            assert request.url.path == "/health"
            assert REQUEST_ID_HEADER in request.headers
            return httpx.Response(
                http_status,
                json=_health_payload(overall_status, db_status),
                headers={REQUEST_ID_HEADER: "srv_h_1"},
            )

        with _make_client(_handler) as client:
            result = client.get_health()
        assert isinstance(result, HealthAPIResponse)
        assert result.status == overall_status
        assert result.database.status == db_status

    def test_get_health_connection_refused_and_timeout(self) -> None:
        def _conn_err(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("refused", request=request)

        def _timeout_err(request: httpx.Request) -> httpx.Response:
            raise httpx.ReadTimeout("timed out", request=request)

        with _make_client(_conn_err) as client:
            with pytest.raises(FrontendAPIError) as exc_info:
                client.get_health()
            assert exc_info.value.code == "CONNECTION_ERROR"

        with _make_client(_timeout_err) as client:
            with pytest.raises(FrontendAPIError) as exc_info:
                client.get_health()
            assert exc_info.value.code == "CLIENT_TIMEOUT"


class TestSchemaClient:
    def test_get_schema_success_and_refresh_params(self) -> None:
        captured_urls: list[httpx.URL] = []

        def _handler(request: httpx.Request) -> httpx.Response:
            captured_urls.append(request.url)
            schema_name = request.url.params.get("schema_name", "public")
            return httpx.Response(200, json=_schema_payload(schema_name))

        with _make_client(_handler) as client:
            default_schema = client.get_schema()
            refreshed = client.get_schema(schema_name="analytics", refresh=True)

        assert isinstance(default_schema, SchemaAPIResponse)
        assert default_schema.schema_name == "public"
        assert "refresh" not in captured_urls[0].params
        assert refreshed.schema_name == "analytics"
        assert captured_urls[1].params["schema_name"] == "analytics"
        assert captured_urls[1].params["refresh"] == "true"

    @pytest.mark.parametrize(
        ("http_status", "error_code"),
        [(422, "INVALID_REQUEST"), (503, "DATABASE_UNAVAILABLE")],
    )
    def test_get_schema_http_errors(self, http_status: int, error_code: str) -> None:
        def _handler(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                http_status, json=_error_payload(error_code, request_id="req_s_err")
            )

        with _make_client(_handler) as client:
            with pytest.raises(FrontendAPIError) as exc_info:
                client.get_schema()
        assert exc_info.value.code == error_code
        assert exc_info.value.status_code == http_status
        assert exc_info.value.request_id == "req_s_err"

    def test_get_schema_timeout(self) -> None:
        def _handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ReadTimeout("timeout", request=request)

        with _make_client(_handler) as client:
            with pytest.raises(FrontendAPIError) as exc_info:
                client.get_schema()
        assert exc_info.value.code == "CLIENT_TIMEOUT"


class TestQueryClient:
    def test_run_query_succeeded_preserves_decimal_string_and_masked_pii(self) -> None:
        captured_bodies: list[dict[str, object]] = []

        def _handler(request: httpx.Request) -> httpx.Response:
            assert request.method == "POST"
            assert request.url.path == "/api/v1/query"
            body = json.loads(request.content.decode("utf-8"))
            captured_bodies.append(body)
            return httpx.Response(
                200,
                json=_succeeded_query_payload(),
                headers={REQUEST_ID_HEADER: "req_q_1"},
            )

        req = QueryAPIRequest(question="Total revenue?", max_rows=10)
        with _make_client(_handler) as client:
            resp = client.run_query(req)

        assert resp.status == "succeeded"
        assert resp.execution is not None
        assert resp.execution.rows == (("[REDACTED]", "12450.50"),)
        assert isinstance(resp.execution.rows[0][1], str)
        assert resp.explanation is not None
        assert resp.explanation.status == "explained"
        assert len(captured_bodies) == 1
        assert "sql" not in captured_bodies[0]

    def test_run_query_empty_and_conversational_outcomes(self) -> None:
        payloads = [
            {
                "request_id": "req_e",
                "status": "empty",
                "question": "None?",
                "sql": "SELECT 1 WHERE false",
                "execution": {
                    "status": "empty",
                    "columns": [{"name": "col", "data_type": "integer"}],
                    "rows": [],
                    "metadata": {
                        "request_id": "req_e",
                        "database_name": "querymate_db",
                        "schema_name": "public",
                        "row_count": 0,
                        "truncated": False,
                        "max_rows": 100,
                        "timeout_ms": 5000,
                        "duration_ms": 2.0,
                        "executed_at": _NOW_ISO,
                        "read_only_enforced": True,
                    },
                    "masked_columns": [],
                },
                "explanation": {
                    "status": "empty_result",
                    "request_id": "req_e",
                    "summary": "No rows returned.",
                    "created_at": _NOW_ISO,
                },
            },
            {
                "request_id": "req_a",
                "status": "ambiguous",
                "question": "Top items",
                "clarification_question": "By revenue or quantity?",
            },
            {
                "request_id": "req_u",
                "status": "unsupported",
                "question": "Delete orders",
                "explanation_note": "Read-only queries only.",
            },
            {
                "request_id": "req_i",
                "status": "insufficient_schema",
                "question": "Show salaries",
                "explanation_note": "No matching table.",
            },
        ]
        idx = 0

        def _handler(_request: httpx.Request) -> httpx.Response:
            nonlocal idx
            body = payloads[idx]
            idx += 1
            return httpx.Response(200, json=body)

        with _make_client(_handler) as client:
            for expected in ("empty", "ambiguous", "unsupported", "insufficient_schema"):
                res = client.run_query(QueryAPIRequest(question="Test question"))
                assert res.status == expected

    @pytest.mark.parametrize(
        ("http_status", "error_code", "issues"),
        [
            (
                422,
                "SQL_VALIDATION_FAILED",
                [
                    {
                        "code": "UNKNOWN_TABLE",
                        "severity": "error",
                        "message": "Unknown table.",
                    }
                ],
            ),
            (429, "EXECUTOR_BUSY", None),
            (429, "LLM_RATE_LIMITED", None),
            (500, "EXECUTION_FAILED", None),
            (502, "LLM_UPSTREAM_ERROR", None),
            (503, "DATABASE_UNAVAILABLE", None),
            (504, "QUERY_TIMEOUT", None),
        ],
    )
    def test_run_query_http_errors_preserve_code_issues_and_never_retry(
        self,
        http_status: int,
        error_code: str,
        issues: list[dict[str, str]] | None,
    ) -> None:
        calls = 0

        def _handler(_request: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            return httpx.Response(
                http_status,
                json=_error_payload(error_code, request_id="req_err_q", issues=issues),
            )

        with _make_client(_handler) as client:
            with pytest.raises(FrontendAPIError) as exc_info:
                client.run_query(QueryAPIRequest(question="Run test query"))

        assert calls == 1  # No automatic POST retries.
        assert exc_info.value.code == error_code
        assert exc_info.value.status_code == http_status
        assert exc_info.value.request_id == "req_err_q"
        if issues:
            assert len(exc_info.value.issues) == 1
            assert exc_info.value.issues[0].code == "UNKNOWN_TABLE"

    def test_run_query_connection_refused_timeout_and_never_retries(self) -> None:
        timeout_calls = 0

        def _timeout(request: httpx.Request) -> httpx.Response:
            nonlocal timeout_calls
            timeout_calls += 1
            raise httpx.ReadTimeout("timeout", request=request)

        def _refused(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("refused", request=request)

        with _make_client(_timeout) as client:
            with pytest.raises(FrontendAPIError) as exc_info:
                client.run_query(QueryAPIRequest(question="Slow question"))
        assert exc_info.value.code == "CLIENT_TIMEOUT"
        assert timeout_calls == 1

        with _make_client(_refused) as client:
            with pytest.raises(FrontendAPIError) as exc_info:
                client.run_query(QueryAPIRequest(question="Offline question"))
        assert exc_info.value.code == "CONNECTION_ERROR"

    def test_malformed_json_and_unexpected_response_shape(self) -> None:
        def _bad_json(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, text="<html>not json</html>")

        def _bad_shape(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"unexpected": "shape"})

        with _make_client(_bad_json) as client:
            with pytest.raises(FrontendAPIError) as exc_info:
                client.run_query(QueryAPIRequest(question="Bad json"))
            assert exc_info.value.code == "MALFORMED_RESPONSE"

        with _make_client(_bad_shape) as client:
            with pytest.raises(FrontendAPIError) as exc_info:
                client.run_query(QueryAPIRequest(question="Bad shape"))
            assert exc_info.value.code == "UNEXPECTED_RESPONSE_FORMAT"

    def test_request_dto_rejects_raw_sql_and_invalid_type(self) -> None:
        with pytest.raises(ValidationError):
            QueryAPIRequest(question="Hello", sql="SELECT * FROM customers")  # type: ignore[call-arg]

        with _make_client(lambda _r: httpx.Response(200, json={})) as client:
            with pytest.raises(TypeError):
                client.run_query({"question": "not a dto"})  # type: ignore[arg-type]

    def test_uses_endpoint_specific_timeouts(self) -> None:
        seen_timeouts: dict[str, httpx.Timeout] = {}

        def _handler(request: httpx.Request) -> httpx.Response:
            seen_timeouts[request.url.path] = request.extensions["timeout"]  # type: ignore[assignment]
            if request.url.path == "/health":
                return httpx.Response(200, json=_health_payload())
            if request.url.path == "/api/v1/schema":
                return httpx.Response(200, json=_schema_payload())
            return httpx.Response(200, json=_succeeded_query_payload())

        with _make_client(
            _handler,
            health_timeout_seconds=4.0,
            schema_timeout_seconds=12.0,
            query_timeout_seconds=75.0,
        ) as client:
            client.get_health()
            client.get_schema()
            client.run_query(QueryAPIRequest(question="Show totals"))

        assert seen_timeouts["/health"]["read"] == 4.0  # type: ignore[index]
        assert seen_timeouts["/api/v1/schema"]["read"] == 12.0  # type: ignore[index]
        assert seen_timeouts["/api/v1/query"]["read"] == 75.0  # type: ignore[index]
