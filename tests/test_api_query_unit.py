"""Comprehensive offline unit tests for POST /api/v1/query (M8 Stage 4)."""

from datetime import datetime, timezone
from decimal import Decimal
from unittest.mock import MagicMock

from fastapi.testclient import TestClient
from pydantic import SecretStr
import pytest

from backend.api.dependencies import (
    get_nl2sql_service,
    get_query_executor,
    get_result_explainer,
    get_schema_introspector,
    get_sql_validator,
)
from backend.api.errors import DEFAULT_REQUEST_ID_HEADER
from backend.config import Settings
from backend.database import DatabaseConnectionError
from backend.main import create_app
from backend.models import (
    REDACTED_MARKER,
    ColumnMetadata,
    DatabaseSchema,
    NL2SQLResponse,
    SQLValidationIssue,
    SQLValidationResult,
    SQLValidationSeverity,
    TableMetadata,
)
from backend.models.query_execution import (
    QueryColumnMetadata,
    QueryExecutionErrorCode,
    QueryExecutionErrorInfo,
    QueryExecutionMetadata,
    QueryExecutionResult,
    QueryExecutionStatus,
    ResultExplanation,
    ResultExplanationStatus,
)
from backend.services.gemini_service import (
    LLMAuthenticationError,
    LLMConfigurationError,
    LLMProviderError,
    LLMRateLimitError,
    LLMTimeoutError,
)
from backend.services.nl2sql_service import NL2SQLResponseError


def _settings() -> Settings:
    return Settings(
        _env_file=None,
        database_url=SecretStr(
            "postgresql+psycopg://querymate_app:TOP_SECRET_DB_PW@localhost:5432/querymate_db"
        ),
        google_api_key=SecretStr("AIzaSyFakeSecretGeminiKey123456"),
        gemini_model="gemini-3.5-flash-lite",
    )


def _sample_schema(schema_name: str = "public") -> DatabaseSchema:
    return DatabaseSchema(
        database_name="querymate_db",
        schema_name=schema_name,
        tables={
            "customers": TableMetadata(
                schema_name=schema_name,
                table_name="customers",
                columns=(
                    ColumnMetadata(
                        name="customer_id",
                        data_type="integer",
                        nullable=False,
                        is_primary_key=True,
                    ),
                    ColumnMetadata(
                        name="email",
                        data_type="character varying",
                        nullable=False,
                    ),
                    ColumnMetadata(
                        name="phone",
                        data_type="character varying",
                        nullable=True,
                    ),
                ),
                primary_key=("customer_id",),
            )
        },
        introspected_at=datetime(2026, 12, 24, 9, 0, tzinfo=timezone.utc),
    )


def _generated_response(
    *,
    sql: str = "select customer_id from customers",
    schema_name: str = "public",
) -> NL2SQLResponse:
    return NL2SQLResponse(
        status="generated",
        question="Show customer totals",
        generated_sql=sql,
        is_validated=False,
        explanation="Selects customer records from public.customers.",
        assumptions=("Excluded cancelled orders.",),
        referenced_tables=("customers",),
        database_name="querymate_db",
        schema_name=schema_name,
        model="gemini-3.5-flash-lite",
    )


def _valid_validation(
    *,
    original_sql: str = "select customer_id from customers",
    normalized_sql: str = "SELECT customer_id FROM public.customers",
    warnings: tuple[str, ...] = ("CROSS JOIN warning",),
) -> SQLValidationResult:
    return SQLValidationResult(
        is_valid=True,
        original_sql=original_sql,
        normalized_sql=normalized_sql,
        statement_type="SELECT",
        schema_name="public",
        referenced_tables=("public.customers",),
        referenced_columns=("public.customers.customer_id",),
        warnings=warnings,
        is_read_only_ast=True,
        is_schema_validated=True,
    )


def _execution_metadata(
    request_id: str,
    *,
    row_count: int = 1,
    max_rows: int = 100,
    truncated: bool = False,
) -> QueryExecutionMetadata:
    return QueryExecutionMetadata(
        request_id=request_id,
        database_name="querymate_db",
        schema_name="public",
        row_count=row_count,
        truncated=truncated,
        max_rows=max_rows,
        timeout_ms=5000,
        duration_ms=9.4,
        read_only_enforced=True,
    )


def _make_app_with_mocks() -> tuple[TestClient, dict[str, MagicMock]]:
    mocks = {
        "introspector": MagicMock(),
        "nl2sql": MagicMock(),
        "validator": MagicMock(),
        "executor": MagicMock(),
        "explainer": MagicMock(),
    }
    mocks["introspector"].introspect.return_value = _sample_schema()
    mocks["nl2sql"].generate_sql.return_value = _generated_response()
    mocks["validator"].validate_nl2sql_response.return_value = _valid_validation()

    app = create_app(settings=_settings())
    app.dependency_overrides[get_schema_introspector] = lambda: mocks["introspector"]
    app.dependency_overrides[get_nl2sql_service] = lambda: mocks["nl2sql"]
    app.dependency_overrides[get_sql_validator] = lambda: mocks["validator"]
    app.dependency_overrides[get_query_executor] = lambda: mocks["executor"]
    app.dependency_overrides[get_result_explainer] = lambda: mocks["explainer"]
    return TestClient(app, raise_server_exceptions=False), mocks


class TestQueryEndpointSuccessFlows:
    def test_successful_query_returns_validated_sql_decimal_strings_and_explanation(
        self,
    ) -> None:
        client, mocks = _make_app_with_mocks()
        req_id = "req_ok_42"
        exec_result = QueryExecutionResult(
            status=QueryExecutionStatus.SUCCEEDED,
            request_id=req_id,
            executed_sql="SELECT customer_id, total FROM public.customers",
            columns=(
                QueryColumnMetadata(name="customer_id", data_type="integer"),
                QueryColumnMetadata(name="total", data_type="numeric"),
            ),
            rows=((7, Decimal("1234.50")),),
            metadata=_execution_metadata(req_id, row_count=1, max_rows=5),
            warnings=("CROSS JOIN warning", "Row warning"),
        )
        mocks["executor"].execute.return_value = exec_result
        mocks["explainer"].explain.return_value = ResultExplanation(
            status=ResultExplanationStatus.EXPLAINED,
            request_id=req_id,
            summary="Customer 7 spent 1234.50.",
            key_observations=("Single customer returned.",),
            rows_provided_to_llm=1,
            model="gemini-3.5-flash-lite",
        )

        with client:
            resp = client.post(
                "/api/v1/query",
                json={
                    "question": "Show customer totals",
                    "business_context": "Exclude cancelled orders.",
                    "max_rows": 5,
                    "timeout_ms": 3000,
                },
                headers={DEFAULT_REQUEST_ID_HEADER: req_id},
            )

        assert resp.status_code == 200
        assert resp.headers[DEFAULT_REQUEST_ID_HEADER] == req_id
        body = resp.json()
        assert body["request_id"] == req_id
        assert body["status"] == "succeeded"
        assert body["sql"] == "SELECT customer_id FROM public.customers"
        assert body["execution"]["rows"] == [[7, "1234.50"]]
        assert body["execution"]["metadata"]["read_only_enforced"] is True
        assert body["explanation"]["status"] == "explained"
        assert body["warnings"] == ["CROSS JOIN warning", "Row warning"]

        exec_req_arg = mocks["executor"].execute.call_args.args[0]
        assert exec_req_arg.request_id == req_id
        assert exec_req_arg.max_rows == 5
        assert exec_req_arg.timeout_ms == 3000
        assert exec_req_arg.include_explanation is True

    def test_empty_result_returns_200_with_empty_result_explanation(self) -> None:
        client, mocks = _make_app_with_mocks()
        req_id = "req_empty_1"
        mocks["executor"].execute.return_value = QueryExecutionResult(
            status=QueryExecutionStatus.EMPTY,
            request_id=req_id,
            executed_sql="SELECT customer_id FROM public.customers WHERE false",
            columns=(QueryColumnMetadata(name="customer_id", data_type="integer"),),
            rows=(),
            metadata=_execution_metadata(req_id, row_count=0),
        )
        mocks["explainer"].explain.return_value = ResultExplanation(
            status=ResultExplanationStatus.EMPTY_RESULT,
            request_id=req_id,
            summary="The query returned no matching rows.",
        )

        with client:
            resp = client.post(
                "/api/v1/query",
                json={"question": "Any customers in Antarctica?"},
                headers={DEFAULT_REQUEST_ID_HEADER: req_id},
            )

        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "empty"
        assert body["execution"]["rows"] == []
        assert body["execution"]["metadata"]["row_count"] == 0
        assert body["explanation"]["status"] == "empty_result"

    def test_include_explanation_false_skips_explainer(self) -> None:
        client, mocks = _make_app_with_mocks()
        req_id = "req_no_exp"
        mocks["executor"].execute.return_value = QueryExecutionResult(
            status=QueryExecutionStatus.SUCCEEDED,
            request_id=req_id,
            executed_sql="SELECT customer_id FROM public.customers",
            columns=(QueryColumnMetadata(name="customer_id", data_type="integer"),),
            rows=((1,),),
            metadata=_execution_metadata(req_id, row_count=1),
        )

        with client:
            resp = client.post(
                "/api/v1/query",
                json={"question": "List customer IDs", "include_explanation": False},
                headers={DEFAULT_REQUEST_ID_HEADER: req_id},
            )

        assert resp.status_code == 200
        assert resp.json()["explanation"]["status"] == "skipped"
        mocks["explainer"].explain.assert_not_called()

    def test_explanation_failure_preserves_successful_query_results(self) -> None:
        client, mocks = _make_app_with_mocks()
        req_id = "req_exp_down"
        mocks["executor"].execute.return_value = QueryExecutionResult(
            status=QueryExecutionStatus.SUCCEEDED,
            request_id=req_id,
            executed_sql="SELECT customer_id FROM public.customers",
            columns=(QueryColumnMetadata(name="customer_id", data_type="integer"),),
            rows=((42,),),
            metadata=_execution_metadata(req_id, row_count=1),
        )
        mocks["explainer"].explain.return_value = ResultExplanation(
            status=ResultExplanationStatus.UNAVAILABLE,
            request_id=req_id,
            rows_provided_to_llm=1,
            error_message="Result explanation service is temporarily unavailable.",
        )

        with client:
            resp = client.post(
                "/api/v1/query",
                json={"question": "List customer IDs"},
                headers={DEFAULT_REQUEST_ID_HEADER: req_id},
            )

        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "succeeded"
        assert body["execution"]["rows"] == [[42]]
        assert body["explanation"]["status"] == "unavailable"


class TestQueryEndpointPIIMaskingAndSchemaRefresh:
    def test_masks_default_and_opt_in_pii_with_duplicate_columns_without_mutation(
        self,
    ) -> None:
        client, mocks = _make_app_with_mocks()
        req_id = "req_pii_1"
        exec_result = QueryExecutionResult(
            status=QueryExecutionStatus.SUCCEEDED,
            request_id=req_id,
            executed_sql="SELECT email, PHONE, email, tax_id, customer_id FROM public.customers",
            columns=(
                QueryColumnMetadata(name="email", data_type="varchar"),
                QueryColumnMetadata(name="PHONE", data_type="varchar"),
                QueryColumnMetadata(name="email", data_type="varchar"),
                QueryColumnMetadata(name="Tax_ID", data_type="varchar"),
                QueryColumnMetadata(name="customer_id", data_type="integer"),
            ),
            rows=(
                ("alice@example.com", "555-0101", "alt@example.com", "TX-99", 5),
            ),
            metadata=_execution_metadata(req_id, row_count=1),
        )
        mocks["executor"].execute.return_value = exec_result
        mocks["explainer"].explain.return_value = ResultExplanation(
            status=ResultExplanationStatus.EXPLAINED,
            request_id=req_id,
            summary="Returned 1 customer with masked contact fields.",
            masked_columns=("email", "PHONE", "Tax_ID"),
        )

        with client:
            resp = client.post(
                "/api/v1/query",
                json={
                    "question": "Show customer contact details",
                    "additional_masked_columns": ["tax_id"],
                },
                headers={DEFAULT_REQUEST_ID_HEADER: req_id},
            )

        assert resp.status_code == 200
        body = resp.json()
        assert body["execution"]["rows"] == [
            [REDACTED_MARKER, REDACTED_MARKER, REDACTED_MARKER, REDACTED_MARKER, 5]
        ]
        assert body["execution"]["masked_columns"] == ["email", "PHONE", "Tax_ID"]
        assert "alice@example.com" not in resp.text
        assert "555-0101" not in resp.text
        assert "alt@example.com" not in resp.text
        assert "TX-99" not in resp.text

        # Source QueryExecutionResult passed to M7 remains unmutated.
        assert exec_result.rows[0][0] == "alice@example.com"
        assert exec_result.rows[0][1] == "555-0101"
        assert mocks["explainer"].explain.call_args.kwargs[
            "additional_masked_columns"
        ] == ("tax_id",)

    def test_force_schema_refresh_refreshes_once_and_shares_snapshot(self) -> None:
        client, mocks = _make_app_with_mocks()
        refreshed_schema = _sample_schema("sales")
        mocks["introspector"].introspect.return_value = refreshed_schema
        mocks["nl2sql"].generate_sql.return_value = _generated_response(
            schema_name="sales"
        )
        mocks["executor"].execute.return_value = QueryExecutionResult(
            status=QueryExecutionStatus.EMPTY,
            request_id="req_ref_1",
            executed_sql="SELECT customer_id FROM sales.customers WHERE false",
            columns=(QueryColumnMetadata(name="customer_id", data_type="integer"),),
            rows=(),
            metadata=_execution_metadata("req_ref_1", row_count=0),
        )
        mocks["explainer"].explain.return_value = ResultExplanation(
            status=ResultExplanationStatus.EMPTY_RESULT,
            request_id="req_ref_1",
            summary="No rows.",
        )

        with client:
            resp = client.post(
                "/api/v1/query",
                json={
                    "question": "Show sales customers",
                    "schema_name": "sales",
                    "force_schema_refresh": True,
                },
                headers={DEFAULT_REQUEST_ID_HEADER: "req_ref_1"},
            )

        assert resp.status_code == 200
        # Schema refreshed ONCE at the route boundary; M5 receives force_schema_refresh=False.
        mocks["introspector"].introspect.assert_called_once_with(
            schema_name="sales", force_refresh=True
        )
        nl2sql_req_arg = mocks["nl2sql"].generate_sql.call_args.args[0]
        assert nl2sql_req_arg.schema_name == "sales"
        assert nl2sql_req_arg.force_schema_refresh is False
        # Validator receives the exact refreshed snapshot instance.
        assert mocks["validator"].validate_nl2sql_response.call_args.args[1] is refreshed_schema


class TestQueryEndpointConversationalOutcomes:
    @pytest.mark.parametrize(
        ("status", "clarification"),
        [
            ("ambiguous", "Do you mean top customers by spend or by order count?"),
            ("unsupported", None),
            ("insufficient_schema", None),
        ],
    )
    def test_non_generated_outcomes_return_200_without_validating_or_executing(
        self, status: str, clarification: str | None
    ) -> None:
        client, mocks = _make_app_with_mocks()
        mocks["nl2sql"].generate_sql.return_value = NL2SQLResponse(
            status=status,  # type: ignore[arg-type]
            question="Test question",
            generated_sql=None,
            is_validated=False,
            explanation=f"Outcome: {status}.",
            clarification_question=clarification,
            database_name="querymate_db",
            schema_name="public",
            model="gemini-3.5-flash-lite",
        )

        with client:
            resp = client.post(
                "/api/v1/query",
                json={"question": "Test question"},
                headers={DEFAULT_REQUEST_ID_HEADER: "req_conv_1"},
            )

        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == status
        assert body["sql"] is None
        assert body["validation"] is None
        assert body["execution"] is None
        assert body["explanation"] is None
        assert body["clarification_question"] == clarification
        mocks["validator"].validate_nl2sql_response.assert_not_called()
        mocks["executor"].execute.assert_not_called()
        mocks["explainer"].explain.assert_not_called()


class TestQueryEndpointErrorHandlingAndSecurity:
    def test_sql_validation_failure_returns_422_omits_sql_and_never_executes(
        self,
    ) -> None:
        client, mocks = _make_app_with_mocks()
        mocks["validator"].validate_nl2sql_response.return_value = SQLValidationResult(
            is_valid=False,
            original_sql="SELECT secret_pin FROM private_vault",
            schema_name="public",
            issues=(
                SQLValidationIssue(
                    code="UNKNOWN_TABLE",
                    severity=SQLValidationSeverity.ERROR,
                    message="Table 'private_vault' does not exist.",
                    detail="RAW_SECRET_DETAIL_pin=9999",
                ),
            ),
            is_read_only_ast=True,
            is_schema_validated=False,
        )

        with client:
            resp = client.post(
                "/api/v1/query",
                json={"question": "Show vault pins"},
                headers={DEFAULT_REQUEST_ID_HEADER: "req_val_fail"},
            )

        assert resp.status_code == 422
        assert resp.headers[DEFAULT_REQUEST_ID_HEADER] == "req_val_fail"
        assert resp.json()["error"]["code"] == "SQL_VALIDATION_FAILED"
        assert "secret_pin" not in resp.text
        assert "RAW_SECRET_DETAIL_pin=9999" not in resp.text
        mocks["executor"].execute.assert_not_called()
        mocks["explainer"].explain.assert_not_called()

    @pytest.mark.parametrize(
        ("exec_status", "err_code", "expected_http", "expected_api_code"),
        [
            (
                QueryExecutionStatus.REJECTED,
                QueryExecutionErrorCode.UNVALIDATED_SQL,
                422,
                "EXECUTION_REJECTED",
            ),
            (
                QueryExecutionStatus.BUSY,
                QueryExecutionErrorCode.POOL_EXHAUSTED,
                429,
                "EXECUTOR_BUSY",
            ),
            (
                QueryExecutionStatus.TIMED_OUT,
                QueryExecutionErrorCode.QUERY_TIMEOUT,
                504,
                "QUERY_TIMEOUT",
            ),
            (
                QueryExecutionStatus.FAILED,
                QueryExecutionErrorCode.DATA_ERROR,
                500,
                "EXECUTION_FAILED",
            ),
            (
                QueryExecutionStatus.FAILED,
                QueryExecutionErrorCode.DATABASE_UNAVAILABLE,
                503,
                "DATABASE_UNAVAILABLE",
            ),
        ],
    )
    def test_execution_failure_mappings_never_leak_sql(
        self,
        exec_status: QueryExecutionStatus,
        err_code: QueryExecutionErrorCode,
        expected_http: int,
        expected_api_code: str,
    ) -> None:
        client, mocks = _make_app_with_mocks()
        executed_sql = (
            None
            if exec_status in (QueryExecutionStatus.REJECTED, QueryExecutionStatus.BUSY)
            else "SELECT secret_exec_marker FROM public.customers"
        )
        mocks["executor"].execute.return_value = QueryExecutionResult(
            status=exec_status,
            request_id="req_exec_err",
            executed_sql=executed_sql,
            error=QueryExecutionErrorInfo(
                code=err_code, message="Safe execution failure message."
            ),
        )

        with client:
            resp = client.post(
                "/api/v1/query",
                json={"question": "Run query"},
                headers={DEFAULT_REQUEST_ID_HEADER: "req_exec_err"},
            )

        assert resp.status_code == expected_http
        assert resp.json()["error"]["code"] == expected_api_code
        assert "secret_exec_marker" not in resp.text
        mocks["explainer"].explain.assert_not_called()

    def test_introspection_database_failure_fails_fast_before_gemini(self) -> None:
        client, mocks = _make_app_with_mocks()
        mocks["introspector"].introspect.side_effect = DatabaseConnectionError(
            "Unable to connect postgresql+psycopg://querymate_app:TOP_SECRET_DB_PW@localhost:5432/querymate_db"
        )

        with client:
            resp = client.post(
                "/api/v1/query",
                json={"question": "Show customer counts"},
            )

        assert resp.status_code == 503
        assert resp.json()["error"]["code"] == "DATABASE_UNAVAILABLE"
        assert "TOP_SECRET_DB_PW" not in resp.text
        mocks["nl2sql"].generate_sql.assert_not_called()

    @pytest.mark.parametrize(
        ("exc", "expected_http", "expected_code"),
        [
            (LLMRateLimitError("429 AIzaSyFakeSecretGeminiKey123456"), 429, "LLM_RATE_LIMITED"),
            (LLMTimeoutError("timeout"), 504, "LLM_TIMEOUT"),
            (LLMAuthenticationError("401 AIzaSyFakeSecretGeminiKey123456"), 503, "LLM_UNAVAILABLE"),
            (LLMConfigurationError("missing model"), 503, "LLM_UNAVAILABLE"),
            (LLMProviderError("502 upstream"), 502, "LLM_UPSTREAM_ERROR"),
            (NL2SQLResponseError("malformed json"), 502, "LLM_UPSTREAM_ERROR"),
        ],
    )
    def test_gemini_and_nl2sql_errors_return_sanitized_http_codes(
        self, exc: Exception, expected_http: int, expected_code: str
    ) -> None:
        client, mocks = _make_app_with_mocks()
        mocks["nl2sql"].generate_sql.side_effect = exc

        with client:
            resp = client.post(
                "/api/v1/query",
                json={"question": "Show customer counts"},
            )

        assert resp.status_code == expected_http
        assert resp.json()["error"]["code"] == expected_code
        assert "AIzaSyFakeSecretGeminiKey123456" not in resp.text
        assert "TOP_SECRET_DB_PW" not in resp.text
        mocks["executor"].execute.assert_not_called()

    @pytest.mark.parametrize(
        "bad_payload",
        [
            {"question": "hi"},
            {"question": "???"},
            {"question": "Valid question", "sql": "DROP TABLE customers"},
            {"question": "Valid question", "validation_result": {"is_valid": True}},
            {"question": "Valid question", "max_rows": 5000},
            {"question": "Valid question", "timeout_ms": 10},
        ],
    )
    def test_invalid_or_extra_fields_rejected_with_422(
        self, bad_payload: dict[str, object]
    ) -> None:
        client, mocks = _make_app_with_mocks()
        with client:
            resp = client.post("/api/v1/query", json=bad_payload)

        assert resp.status_code == 422
        assert resp.json()["error"]["code"] == "INVALID_REQUEST"
        assert "DROP TABLE customers" not in resp.text
        mocks["introspector"].introspect.assert_not_called()
        mocks["nl2sql"].generate_sql.assert_not_called()
        mocks["executor"].execute.assert_not_called()
