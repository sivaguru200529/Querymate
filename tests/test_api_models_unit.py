"""Offline unit tests for M8 Stage 2 API Pydantic models and CORS settings."""

from datetime import datetime, timezone
from decimal import Decimal
import json

from pydantic import ValidationError
import pytest

from backend.config import Settings
from backend.models import (
    DEFAULT_API_MASKED_COLUMNS,
    REDACTED_MARKER,
    APIErrorCode,
    APIErrorDetail,
    APIExecutionPayload,
    APIQueryStatus,
    APIValidationIssueSummary,
    APIValidationSummary,
    CheckConstraintMetadata,
    ColumnMetadata,
    DatabaseHealthSummary,
    DatabaseSchema,
    ErrorAPIResponse,
    ForeignKeyMetadata,
    HealthAPIResponse,
    IndexMetadata,
    LLMHealthSummary,
    LiveHealthAPIResponse,
    QueryAPIRequest,
    QueryAPIResponse,
    RelationshipMetadata,
    SQLValidationIssue,
    SQLValidationResult,
    SQLValidationSeverity,
    SchemaAPIResponse,
    TableMetadata,
    UniqueConstraintMetadata,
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


def _sample_schema() -> DatabaseSchema:
    customers = TableMetadata(
        schema_name="public",
        table_name="customers",
        comment="Internal customer comment that must not leak",
        columns=(
            ColumnMetadata(
                name="customer_id",
                data_type="integer",
                nullable=False,
                default="nextval('customers_id_seq')",
                is_primary_key=True,
                comment="PK internal note",
            ),
            ColumnMetadata(
                name="email",
                data_type="character varying(255)",
                nullable=False,
                is_unique=True,
                default="'placeholder@example.com'",
                comment="PII email comment",
            ),
        ),
        primary_key=("customer_id",),
        primary_key_name="customers_pkey",
        unique_constraints=(
            UniqueConstraintMetadata(constraint_name="uq_email", columns=("email",)),
        ),
        indexes=(
            IndexMetadata(name="idx_customers_email", columns=("email",), unique=True),
        ),
        check_constraints=(
            CheckConstraintMetadata(
                constraint_name="chk_email_nonempty",
                sqltext="length(email) > 0",
            ),
        ),
    )
    orders = TableMetadata(
        schema_name="public",
        table_name="orders",
        columns=(
            ColumnMetadata(
                name="order_id",
                data_type="integer",
                nullable=False,
                is_primary_key=True,
            ),
            ColumnMetadata(
                name="customer_id",
                data_type="integer",
                nullable=False,
            ),
        ),
        primary_key=("order_id",),
        foreign_keys=(
            ForeignKeyMetadata(
                constraint_name="fk_orders_customer",
                constrained_columns=("customer_id",),
                referred_schema="public",
                referred_table="customers",
                referred_columns=("customer_id",),
                on_delete="RESTRICT",
            ),
        ),
    )
    return DatabaseSchema(
        database_name="querymate_db",
        schema_name="public",
        tables={"customers": customers, "orders": orders},
        relationships=(
            RelationshipMetadata(
                from_table="orders",
                from_columns=("customer_id",),
                to_table="customers",
                to_columns=("customer_id",),
                relationship_type="many_to_one",
                constraint_name="fk_orders_customer",
            ),
        ),
        introspected_at=datetime(2026, 12, 24, 8, 0, tzinfo=timezone.utc),
    )


def _sample_metadata(
    *,
    request_id: str = "req_test_1",
    row_count: int = 2,
    truncated: bool = False,
    max_rows: int = 10,
) -> QueryExecutionMetadata:
    return QueryExecutionMetadata(
        request_id=request_id,
        database_name="querymate_db",
        schema_name="public",
        row_count=row_count,
        truncated=truncated,
        max_rows=max_rows,
        timeout_ms=5000,
        duration_ms=12.5,
        read_only_enforced=True,
    )


def _sample_valid_validation() -> SQLValidationResult:
    return SQLValidationResult(
        is_valid=True,
        original_sql="select customer_id from customers",
        normalized_sql="SELECT customer_id FROM public.customers",
        statement_type="SELECT",
        schema_name="public",
        referenced_tables=("public.customers",),
        referenced_columns=("public.customers.customer_id",),
        warnings=("SELECT * avoided",),
        is_read_only_ast=True,
        is_schema_validated=True,
    )


class TestCORSConfigSettings:
    def test_cors_origins_defaults_to_empty_tuple(self) -> None:
        settings = Settings(_env_file=None)
        assert settings.api_cors_origins == ()

    def test_cors_origins_normalizes_and_deduplicates(self) -> None:
        settings = Settings(
            _env_file=None,
            api_cors_origins=(
                " http://localhost:8501/ ",
                "https://querymate.example.com",
                "http://localhost:8501",
            ),
        )
        assert settings.api_cors_origins == (
            "http://localhost:8501",
            "https://querymate.example.com",
        )

    @pytest.mark.parametrize(
        "bad_origins",
        [
            ("*",),
            ("http://localhost:8501", "*"),
            ("   ",),
            ("localhost:8501",),
            ("javascript:alert(1)",),
        ],
    )
    def test_cors_origins_rejects_wildcard_and_invalid_values(
        self, bad_origins: tuple[str, ...]
    ) -> None:
        with pytest.raises(ValidationError):
            Settings(_env_file=None, api_cors_origins=bad_origins)


class TestHealthModels:
    def test_live_health_response_defaults_and_immutability(self) -> None:
        live = LiveHealthAPIResponse()
        assert live.status == "ok"
        with pytest.raises(ValidationError):
            live.status = "ok"  # type: ignore[misc]
        with pytest.raises(ValidationError):
            LiveHealthAPIResponse(extra="nope")  # type: ignore[call-arg]

    def test_database_health_invariants(self) -> None:
        ok = DatabaseHealthSummary(status="ok", database="querymate_db")
        assert ok.error is None

        down = DatabaseHealthSummary(
            status="unavailable", error="Database connection failed."
        )
        assert down.status == "unavailable"

        with pytest.raises(ValidationError):
            DatabaseHealthSummary(status="ok", error="should not exist")
        with pytest.raises(ValidationError):
            DatabaseHealthSummary(status="unavailable")

    def test_health_response_round_trip(self) -> None:
        health = HealthAPIResponse(
            status="ok",
            database=DatabaseHealthSummary(status="ok", database="querymate_db"),
            llm=LLMHealthSummary(
                model="gemini-3.5-flash-lite",
                api_key_configured=True,
                timeout_seconds=30.0,
                max_output_tokens=2048,
                max_attempts=3,
                temperature=0.0,
            ),
        )
        raw_json = health.model_dump_json()
        parsed = HealthAPIResponse.model_validate_json(raw_json)
        assert parsed == health
        assert "version" not in raw_json


class TestSchemaAPIResponse:
    def test_from_database_schema_excludes_defaults_comments_and_indexes(self) -> None:
        api_schema = SchemaAPIResponse.from_database_schema(_sample_schema())
        assert api_schema.table_count == 2
        assert [t.table_name for t in api_schema.tables] == ["customers", "orders"]

        dumped = json.loads(api_schema.model_dump_json())
        customers_dump = dumped["tables"][0]
        assert "comment" not in customers_dump
        assert "indexes" not in customers_dump
        for col in customers_dump["columns"]:
            assert "default" not in col
            assert "comment" not in col

        serialized = json.dumps(dumped)
        assert "Internal customer comment" not in serialized
        assert "nextval(" not in serialized
        assert "idx_customers_email" not in serialized
        assert "PII email comment" not in serialized
        assert len(api_schema.relationships) == 1
        assert api_schema.tables[0].check_constraints[0].sqltext == "length(email) > 0"

    def test_table_count_must_match_tables_length(self) -> None:
        schema = SchemaAPIResponse.from_database_schema(_sample_schema())
        with pytest.raises(ValidationError):
            SchemaAPIResponse(
                database_name=schema.database_name,
                schema_name=schema.schema_name,
                table_count=99,
                tables=schema.tables,
                introspected_at=schema.introspected_at,
            )


class TestQueryAPIRequest:
    def test_defaults_and_to_nl2sql_request(self) -> None:
        req = QueryAPIRequest(
            question="  Show top 5 customers  ",
            business_context="   ",
            additional_masked_columns=("ssn", " SSN ", "ssn"),
        )
        assert req.include_explanation is True
        assert req.force_schema_refresh is False
        assert req.question == "Show top 5 customers"
        assert req.business_context is None
        assert req.additional_masked_columns == ("ssn", "SSN")

        nl2sql_req = req.to_nl2sql_request(force_schema_refresh=True)
        assert nl2sql_req.question == "Show top 5 customers"
        assert nl2sql_req.force_schema_refresh is True

    def test_rejects_extra_fields_and_invalid_bounds(self) -> None:
        with pytest.raises(ValidationError):
            QueryAPIRequest(question="Valid question", sql="SELECT 1")  # type: ignore[call-arg]
        with pytest.raises(ValidationError):
            QueryAPIRequest(question="hi")
        with pytest.raises(ValidationError):
            QueryAPIRequest(question="!!!")
        with pytest.raises(ValidationError):
            QueryAPIRequest(question="Valid\x00question")
        with pytest.raises(ValidationError):
            QueryAPIRequest(question="Valid question", max_rows=0)
        with pytest.raises(ValidationError):
            QueryAPIRequest(question="Valid question", max_rows=1001)
        with pytest.raises(ValidationError):
            QueryAPIRequest(question="Valid question", timeout_ms=50)
        with pytest.raises(ValidationError):
            QueryAPIRequest(question="Valid question", timeout_ms=31_000)
        with pytest.raises(ValidationError):
            QueryAPIRequest(
                question="Valid question",
                additional_masked_columns=tuple(f"col_{i}" for i in range(51)),
            )


class TestAPIValidationSummary:
    def test_from_validation_result_omits_original_sql(self) -> None:
        summary = APIValidationSummary.from_validation_result(_sample_valid_validation())
        assert summary.is_valid is True
        assert summary.is_read_only_ast is True
        assert summary.is_schema_validated is True
        assert "original_sql" not in summary.model_dump()

    def test_rejects_partial_or_invalid_validation_result(self) -> None:
        invalid = SQLValidationResult(
            is_valid=False,
            original_sql="DROP TABLE customers",
            schema_name="public",
            issues=(
                SQLValidationIssue(
                    code="WRITE_OPERATION_FORBIDDEN",
                    severity=SQLValidationSeverity.ERROR,
                    message="Write operations are forbidden.",
                ),
            ),
            is_read_only_ast=False,
            is_schema_validated=False,
        )
        with pytest.raises(ValueError):
            APIValidationSummary.from_validation_result(invalid)

        with pytest.raises(ValidationError):
            APIValidationSummary(
                is_valid=True,
                is_read_only_ast=True,
                is_schema_validated=False,
            )


class TestAPIExecutionPayloadMasking:
    def test_masks_default_and_additional_pii_case_insensitively_without_mutation(
        self,
    ) -> None:
        source = QueryExecutionResult(
            status=QueryExecutionStatus.SUCCEEDED,
            request_id="req_test_1",
            executed_sql="SELECT email, PHONE, email, tax_id, amount FROM public.customers",
            columns=(
                QueryColumnMetadata(name="email", data_type="varchar"),
                QueryColumnMetadata(name="PHONE", data_type="varchar"),
                QueryColumnMetadata(name="email", data_type="varchar"),
                QueryColumnMetadata(name="Tax_ID", data_type="varchar"),
                QueryColumnMetadata(name="amount", data_type="numeric"),
            ),
            rows=(
                (
                    "alice@example.com",
                    "555-0100",
                    "alice.alt@example.com",
                    "TAX-99",
                    Decimal("123.45"),
                ),
                (None, None, "bob@example.com", "TAX-100", Decimal("67.80")),
            ),
            metadata=_sample_metadata(row_count=2),
        )

        payload = APIExecutionPayload.from_execution_result(
            source, additional_masked_columns=("tax_id",)
        )

        assert DEFAULT_API_MASKED_COLUMNS == frozenset({"email", "phone"})
        assert payload.masked_columns == ("email", "PHONE", "Tax_ID")
        assert payload.rows == (
            (REDACTED_MARKER, REDACTED_MARKER, REDACTED_MARKER, REDACTED_MARKER, "123.45"),
            (REDACTED_MARKER, REDACTED_MARKER, REDACTED_MARKER, REDACTED_MARKER, "67.80"),
        )
        # Original QueryExecutionResult must remain completely unmutated.
        assert source.rows[0][0] == "alice@example.com"
        assert source.rows[0][1] == "555-0100"
        assert source.rows[0][2] == "alice.alt@example.com"
        assert source.rows[0][3] == "TAX-99"
        assert source.rows[1][0] is None

    def test_direct_construction_rejects_unmasked_pii_values(self) -> None:
        with pytest.raises(ValidationError, match="Masked column"):
            APIExecutionPayload(
                status=QueryExecutionStatus.SUCCEEDED,
                columns=(
                    QueryColumnMetadata(name="Email", data_type="varchar"),
                    QueryColumnMetadata(name="total", data_type="numeric"),
                ),
                rows=(("leak@example.com", "10.00"),),
                metadata=_sample_metadata(row_count=1),
            )

        with pytest.raises(ValidationError, match="Masked column"):
            APIExecutionPayload(
                status=QueryExecutionStatus.SUCCEEDED,
                columns=(QueryColumnMetadata(name="ssn", data_type="varchar"),),
                rows=(("123-45-6789",),),
                metadata=_sample_metadata(row_count=1),
                masked_columns=("SSN",),
            )

    def test_rejects_non_success_execution_results(self) -> None:
        failed = QueryExecutionResult(
            status=QueryExecutionStatus.FAILED,
            request_id="req_test_1",
            error=QueryExecutionErrorInfo(
                code=QueryExecutionErrorCode.DATA_ERROR,
                message="Invalid input syntax.",
            ),
        )
        with pytest.raises(ValueError, match="only accepts SUCCEEDED or EMPTY"):
            APIExecutionPayload.from_execution_result(failed)


class TestQueryAndErrorResponseModels:
    def test_query_response_succeeded_and_empty_invariants(self) -> None:
        validation = APIValidationSummary.from_validation_result(_sample_valid_validation())
        execution = APIExecutionPayload(
            status=QueryExecutionStatus.EMPTY,
            columns=(QueryColumnMetadata(name="customer_id", data_type="integer"),),
            rows=(),
            metadata=_sample_metadata(row_count=0),
        )
        explanation = ResultExplanation(
            status=ResultExplanationStatus.EMPTY_RESULT,
            request_id="req_test_1",
            summary="No matching rows were returned.",
        )
        response = QueryAPIResponse(
            request_id="req_test_1",
            status=APIQueryStatus.EMPTY,
            question="Any customers in Antarctica?",
            sql="SELECT customer_id FROM public.customers WHERE false",
            validation=validation,
            execution=execution,
            explanation=explanation,
        )
        assert response.status == APIQueryStatus.EMPTY

        # Mismatched explanation request_id rejected.
        with pytest.raises(ValidationError):
            QueryAPIResponse(
                request_id="req_test_1",
                status=APIQueryStatus.EMPTY,
                question="Any customers in Antarctica?",
                sql="SELECT customer_id FROM public.customers WHERE false",
                validation=validation,
                execution=execution,
                explanation=ResultExplanation(
                    status=ResultExplanationStatus.EMPTY_RESULT,
                    request_id="req_other",
                    summary="No rows.",
                ),
            )

    def test_query_response_non_executed_statuses(self) -> None:
        ambiguous = QueryAPIResponse(
            request_id="req_amb",
            status=APIQueryStatus.AMBIGUOUS,
            question="Show top items",
            clarification_question="Top by revenue or by quantity?",
        )
        assert ambiguous.sql is None

        with pytest.raises(ValidationError):
            QueryAPIResponse(
                request_id="req_amb",
                status=APIQueryStatus.AMBIGUOUS,
                question="Show top items",
            )
        with pytest.raises(ValidationError):
            QueryAPIResponse(
                request_id="req_uns",
                status=APIQueryStatus.UNSUPPORTED,
                question="Delete all rows",
                sql="DELETE FROM customers",
            )

    def test_error_response_model_omits_detail_and_enforces_bounds(self) -> None:
        err = ErrorAPIResponse(
            error=APIErrorDetail(
                code=APIErrorCode.SQL_VALIDATION_FAILED,
                message="Generated SQL did not pass validation.",
                request_id="req_err_1",
                issues=(
                    APIValidationIssueSummary(
                        code="UNKNOWN_TABLE",
                        severity=SQLValidationSeverity.ERROR,
                        message="Unknown table referenced.",
                    ),
                ),
            )
        )
        dumped = err.model_dump(mode="json")
        assert "detail" not in dumped["error"]["issues"][0]
        assert dumped["error"]["request_id"] == "req_err_1"

        with pytest.raises(ValidationError):
            APIValidationIssueSummary(
                code="UNKNOWN_TABLE",
                severity=SQLValidationSeverity.ERROR,
                message="Unknown table.",
                detail="SELECT * FROM secrets",  # type: ignore[call-arg]
            )
