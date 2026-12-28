"""Offline unit tests for M8 Stage 2 centralized API error handling."""

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel
import pytest

from backend.api import (
    DEFAULT_REQUEST_ID_HEADER,
    build_execution_error_response,
    build_validation_error_response,
    register_exception_handlers,
    resolve_exception_mapping,
    resolve_request_id,
    sanitize_api_error_message,
)
from backend.database import DatabaseConnectionError
from backend.models import APIErrorCode, SQLValidationIssue, SQLValidationResult, SQLValidationSeverity
from backend.models.query_execution import (
    QueryExecutionErrorCode,
    QueryExecutionErrorInfo,
    QueryExecutionMetadata,
    QueryExecutionResult,
    QueryExecutionStatus,
)
from backend.services.gemini_service import (
    LLMAuthenticationError,
    LLMConfigurationError,
    LLMInvalidRequestError,
    LLMProviderError,
    LLMRateLimitError,
    LLMResponseError,
    LLMTimeoutError,
)
from backend.services.nl2sql_service import NL2SQLInputError, NL2SQLResponseError
from backend.services.query_executor import QueryExecutionInputError
from backend.services.result_explainer import ResultExplanationInputError
from backend.services.sql_validator import SQLValidationError


def _make_ephemeral_test_app() -> FastAPI:
    """Create a local test-only FastAPI app with registered error handlers."""
    app = FastAPI()
    register_exception_handlers(app)

    class _Payload(BaseModel):
        count: int

    @app.post("/echo-validation")
    def _echo_validation(payload: _Payload) -> dict[str, int]:
        return {"count": payload.count}

    @app.get("/raise/{kind}")
    def _raise_error(kind: str) -> dict[str, str]:
        if kind == "db":
            raise DatabaseConnectionError(
                "postgresql+psycopg://user:s3cr3t@localhost:5432/querymate_db failed"
            )
        if kind == "rate_limit":
            raise LLMRateLimitError("Quota exceeded for key AIzaSyFakeSecretKey123456")
        if kind == "timeout":
            raise LLMTimeoutError("Request timed out")
        if kind == "auth":
            raise LLMAuthenticationError("Invalid API key AIzaSyFakeSecretKey123456")
        if kind == "provider":
            raise LLMProviderError("Upstream 503 with ?key=supersecret")
        if kind == "input":
            raise NL2SQLInputError("Question cannot be blank.")
        if kind == "llm_invalid":
            raise LLMInvalidRequestError(
                "Gemini request was rejected: 400 INVALID_ARGUMENT "
                "{'error': {'details': [{'reason': 'BAD_FIELD', 'metadata': {'internal': 'yes'}}]}} "
                "AIzaSyFakeSecretKey123456"
            )
        raise RuntimeError(
            "Internal crash postgresql+psycopg://admin:TOPSECRET@db/prod AIzaSyFakeKey99999"
        )

    return app


class TestRequestIdAndSanitization:
    def test_resolve_request_id_generates_safe_id_when_missing(self) -> None:
        req_id = resolve_request_id(None)
        assert req_id.startswith("req_")
        assert len(req_id) > 8

    def test_sanitize_api_error_message_scrubs_secrets_and_urls(self) -> None:
        raw = (
            "Failed connecting postgresql+psycopg://app:MySuperSecret@localhost:5432/db "
            "with ?key=query_secret and AIzaSyVerySecretKey123456\n\x00extra"
        )
        cleaned = sanitize_api_error_message(
            raw,
            fallback="Fallback error.",
            secret_values=["MySuperSecret", "query_secret"],
        )
        assert "MySuperSecret" not in cleaned
        assert "query_secret" not in cleaned
        assert "AIzaSyVerySecretKey123456" not in cleaned
        assert "\n" not in cleaned
        assert "\x00" not in cleaned

    def test_sanitize_api_error_message_truncates_and_uses_fallback(self) -> None:
        assert (
            sanitize_api_error_message("   ", fallback="Safe fallback.")
            == "Safe fallback."
        )
        long_msg = "x" * 900
        truncated = sanitize_api_error_message(long_msg, fallback="Fallback.")
        assert len(truncated) == 500
        assert truncated.endswith("...")


class TestExceptionMapping:
    @pytest.mark.parametrize(
        ("exc", "expected_status", "expected_code"),
        [
            (NL2SQLInputError("bad input"), 400, APIErrorCode.INVALID_INPUT),
            (SQLValidationError("bad caller type"), 400, APIErrorCode.INVALID_INPUT),
            (QueryExecutionInputError("bad request"), 400, APIErrorCode.INVALID_INPUT),
            (ResultExplanationInputError("bad arg"), 400, APIErrorCode.INVALID_INPUT),
            (LLMInvalidRequestError("bad prompt"), 400, APIErrorCode.INVALID_INPUT),
            (LLMRateLimitError("429"), 429, APIErrorCode.LLM_RATE_LIMITED),
            (LLMTimeoutError("timeout"), 504, APIErrorCode.LLM_TIMEOUT),
            (LLMConfigurationError("unset"), 503, APIErrorCode.LLM_UNAVAILABLE),
            (LLMAuthenticationError("401"), 503, APIErrorCode.LLM_UNAVAILABLE),
            (LLMProviderError("502"), 502, APIErrorCode.LLM_UPSTREAM_ERROR),
            (LLMResponseError("bad json"), 502, APIErrorCode.LLM_UPSTREAM_ERROR),
            (NL2SQLResponseError("bad schema"), 502, APIErrorCode.LLM_UPSTREAM_ERROR),
            (DatabaseConnectionError("down"), 503, APIErrorCode.DATABASE_UNAVAILABLE),
            (RuntimeError("boom"), 500, APIErrorCode.INTERNAL_SERVER_ERROR),
        ],
    )
    def test_resolve_exception_mapping(
        self,
        exc: Exception,
        expected_status: int,
        expected_code: APIErrorCode,
    ) -> None:
        status, code, message = resolve_exception_mapping(exc)
        assert status == expected_status
        assert code == expected_code
        assert message


class TestValidationAndExecutionErrorBuilders:
    def test_validation_error_response_omits_raw_sql_and_details(self) -> None:
        result = SQLValidationResult(
            is_valid=False,
            original_sql="SELECT secret_col FROM private_vault WHERE pin = '1234'",
            schema_name="public",
            issues=(
                SQLValidationIssue(
                    code="UNKNOWN_TABLE",
                    severity=SQLValidationSeverity.ERROR,
                    message="Table 'private_vault' is not allowed.",
                    detail="RAW_FRAGMENT_pin=1234",
                ),
            ),
            is_read_only_ast=True,
            is_schema_validated=False,
        )
        response = build_validation_error_response(result, request_id="req_val_1")
        assert response.status_code == 422
        assert response.headers[DEFAULT_REQUEST_ID_HEADER] == "req_val_1"

        body = response.body.decode("utf-8")
        assert "private_vault" in body
        assert "secret_col" not in body
        assert "pin = '1234'" not in body
        assert "RAW_FRAGMENT_pin=1234" not in body
        assert '"code":"SQL_VALIDATION_FAILED"' in body

    def test_validation_error_builder_rejects_valid_result(self) -> None:
        valid = SQLValidationResult(
            is_valid=True,
            original_sql="SELECT 1",
            normalized_sql="SELECT 1",
            statement_type="SELECT",
            schema_name="public",
            is_read_only_ast=True,
            is_schema_validated=True,
        )
        with pytest.raises(ValueError, match="cannot be called for a valid result"):
            build_validation_error_response(valid, request_id="req_ok")

    @pytest.mark.parametrize(
        ("exec_status", "error_code", "expected_http", "expected_api_code"),
        [
            (
                QueryExecutionStatus.REJECTED,
                QueryExecutionErrorCode.UNVALIDATED_SQL,
                422,
                APIErrorCode.EXECUTION_REJECTED.value,
            ),
            (
                QueryExecutionStatus.BUSY,
                QueryExecutionErrorCode.POOL_EXHAUSTED,
                429,
                APIErrorCode.EXECUTOR_BUSY.value,
            ),
            (
                QueryExecutionStatus.TIMED_OUT,
                QueryExecutionErrorCode.QUERY_TIMEOUT,
                504,
                APIErrorCode.QUERY_TIMEOUT.value,
            ),
            (
                QueryExecutionStatus.FAILED,
                QueryExecutionErrorCode.DATA_ERROR,
                500,
                APIErrorCode.EXECUTION_FAILED.value,
            ),
        ],
    )
    def test_execution_error_response_mapping_and_no_sql_leak(
        self,
        exec_status: QueryExecutionStatus,
        error_code: QueryExecutionErrorCode,
        expected_http: int,
        expected_api_code: str,
    ) -> None:
        executed_sql = (
            None
            if exec_status in (QueryExecutionStatus.REJECTED, QueryExecutionStatus.BUSY)
            else "SELECT secret_sql_marker FROM public.orders"
        )
        result = QueryExecutionResult(
            status=exec_status,
            request_id="req_exec_1",
            executed_sql=executed_sql,
            error=QueryExecutionErrorInfo(
                code=error_code, message="Safe operational message."
            ),
        )
        response = build_execution_error_response(result, request_id="req_exec_1")
        assert response.status_code == expected_http
        assert response.headers[DEFAULT_REQUEST_ID_HEADER] == "req_exec_1"
        body = response.body.decode("utf-8")
        assert expected_api_code in body
        assert "secret_sql_marker" not in body

    def test_execution_error_builder_rejects_succeeded_or_empty(self) -> None:
        empty = QueryExecutionResult(
            status=QueryExecutionStatus.EMPTY,
            request_id="req_empty_1",
            executed_sql="SELECT 1 WHERE false",
            metadata=QueryExecutionMetadata(
                request_id="req_empty_1",
                database_name="querymate_db",
                schema_name="public",
                row_count=0,
                truncated=False,
                max_rows=10,
                timeout_ms=5000,
                duration_ms=1.0,
                read_only_enforced=True,
            ),
        )
        with pytest.raises(ValueError, match="does not accept status"):
            build_execution_error_response(empty, request_id="req_empty_1")


class TestFastAPIExceptionHandlers:
    def test_request_validation_error_never_echoes_raw_secret_input(self) -> None:
        client = TestClient(_make_ephemeral_test_app(), raise_server_exceptions=False)
        resp = client.post(
            "/echo-validation", json={"count": "SUPER_SECRET_PASSWORD_INPUT"}
        )
        assert resp.status_code == 422
        assert DEFAULT_REQUEST_ID_HEADER in resp.headers
        body = resp.json()
        assert body["error"]["code"] == "INVALID_REQUEST"
        assert "SUPER_SECRET_PASSWORD_INPUT" not in resp.text

    def test_http_404_uses_standard_envelope(self) -> None:
        client = TestClient(_make_ephemeral_test_app(), raise_server_exceptions=False)
        resp = client.get("/does-not-exist")
        assert resp.status_code == 404
        assert DEFAULT_REQUEST_ID_HEADER in resp.headers
        assert resp.json()["error"]["code"] == "INVALID_REQUEST"

    @pytest.mark.parametrize(
        ("kind", "expected_status", "expected_code"),
        [
            ("db", 503, "DATABASE_UNAVAILABLE"),
            ("rate_limit", 429, "LLM_RATE_LIMITED"),
            ("timeout", 504, "LLM_TIMEOUT"),
            ("auth", 503, "LLM_UNAVAILABLE"),
            ("provider", 502, "LLM_UPSTREAM_ERROR"),
            ("input", 400, "INVALID_INPUT"),
            ("unexpected", 500, "INTERNAL_SERVER_ERROR"),
        ],
    )
    def test_domain_and_unexpected_handlers_sanitize_all_secrets(
        self,
        kind: str,
        expected_status: int,
        expected_code: str,
    ) -> None:
        client = TestClient(_make_ephemeral_test_app(), raise_server_exceptions=False)
        resp = client.get(f"/raise/{kind}")
        assert resp.status_code == expected_status
        assert DEFAULT_REQUEST_ID_HEADER in resp.headers
        payload = resp.json()
        assert payload["error"]["code"] == expected_code
        assert payload["error"]["request_id"] == resp.headers[DEFAULT_REQUEST_ID_HEADER]
        text = resp.text
        for secret in (
            "s3cr3t",
            "TOPSECRET",
            "AIzaSyFakeSecretKey123456",
            "AIzaSyFakeKey99999",
            "supersecret",
            "Traceback",
        ):
            assert secret not in text

    def test_llm_invalid_request_returns_generic_message_without_provider_json(
        self,
    ) -> None:
        client = TestClient(_make_ephemeral_test_app(), raise_server_exceptions=False)
        resp = client.get("/raise/llm_invalid")
        assert resp.status_code == 400
        body = resp.json()
        assert body["error"]["code"] == "INVALID_INPUT"
        assert body["error"]["message"] == "The AI service rejected the request as invalid."
        assert "INVALID_ARGUMENT" not in resp.text
        assert "BAD_FIELD" not in resp.text
        assert "AIzaSyFakeSecretKey123456" not in resp.text

    def test_unexpected_500_logs_safe_request_correlated_record_once(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        import logging

        client = TestClient(_make_ephemeral_test_app(), raise_server_exceptions=False)
        with caplog.at_level(logging.ERROR, logger="querymate.api.errors"):
            resp = client.get("/raise/unexpected?secret_param=NEVER_LOG_ME")

        assert resp.status_code == 500
        req_id = resp.headers[DEFAULT_REQUEST_ID_HEADER]
        error_records = [
            rec for rec in caplog.records if rec.name == "querymate.api.errors"
        ]
        assert len(error_records) == 1
        rec = error_records[0]
        assert getattr(rec, "request_id", None) == req_id
        assert getattr(rec, "error_type", None) == "RuntimeError"
        assert getattr(rec, "http_method", None) == "GET"
        assert getattr(rec, "path", None) == "/raise/unexpected"
        assert getattr(rec, "status_code", None) == 500

        rendered = rec.getMessage()
        assert req_id in rendered
        for sensitive in (
            "TOPSECRET",
            "AIzaSyFakeKey99999",
            "postgresql+psycopg://",
            "NEVER_LOG_ME",
            "Internal crash",
        ):
            assert sensitive not in rendered
