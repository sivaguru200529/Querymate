"""Offline unit tests for Milestone 7 configuration settings and result models."""

from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum

import pytest
from pydantic import ValidationError

from backend.config import Settings
from backend.models import (
    DEFAULT_MASKED_EXPLANATION_COLUMNS,
    LLMUsageMetadata,
    NL2SQLResponse,
    QueryColumnMetadata,
    QueryExecutionErrorCode,
    QueryExecutionErrorInfo,
    QueryExecutionMetadata,
    QueryExecutionRequest,
    QueryExecutionResult,
    QueryExecutionStatus,
    ResultExplanation,
    ResultExplanationStatus,
    SQLValidationResult,
)


def _sample_nl2sql_response() -> NL2SQLResponse:
    return NL2SQLResponse(
        status="generated",
        question="Total revenue by customer",
        generated_sql="SELECT customer_id, total_amount FROM orders",
        explanation="Selects order amounts per customer.",
        referenced_tables=("orders",),
        database_name="querymate_db",
        schema_name="public",
        model="gemini-3.5-flash-lite",
    )


def _sample_validation_result() -> SQLValidationResult:
    return SQLValidationResult(
        is_valid=True,
        original_sql="SELECT customer_id, total_amount FROM orders",
        normalized_sql="SELECT customer_id, total_amount FROM orders",
        statement_type="SELECT",
        schema_name="public",
        referenced_tables=("orders",),
        referenced_columns=("orders.customer_id", "orders.total_amount"),
        is_read_only_ast=True,
        is_schema_validated=True,
    )


def test_config_default_and_custom_m7_settings() -> None:
    defaults = Settings(_env_file=None)
    assert defaults.query_timeout_ms == 5000
    assert defaults.query_lock_timeout_ms == 2000
    assert defaults.query_idle_tx_timeout_ms == 10_000
    assert defaults.query_max_rows == 100
    assert defaults.query_fetch_batch_size == 100
    assert defaults.query_max_concurrency == 4
    assert defaults.explain_max_rows == 25
    assert defaults.explain_max_cell_chars == 200
    assert defaults.explain_max_payload_chars == 12_000

    custom = Settings(
        _env_file=None,
        query_timeout_ms=8000,
        query_lock_timeout_ms=1500,
        query_idle_tx_timeout_ms=15_000,
        query_max_rows=250,
        query_fetch_batch_size=50,
        query_max_concurrency=8,
        explain_max_rows=40,
        explain_max_cell_chars=300,
        explain_max_payload_chars=20_000,
    )
    assert custom.query_timeout_ms == 8000
    assert custom.query_max_rows == 250
    assert custom.explain_max_payload_chars == 20_000


@pytest.mark.parametrize(
    "bad_kwargs",
    [
        {"query_timeout_ms": 99},
        {"query_timeout_ms": 30_001},
        {"query_lock_timeout_ms": 50},
        {"query_lock_timeout_ms": 30_001},
        {"query_idle_tx_timeout_ms": 499},
        {"query_idle_tx_timeout_ms": 60_001},
        {"query_max_rows": 0},
        {"query_max_rows": 1001},
        {"query_fetch_batch_size": 0},
        {"query_fetch_batch_size": 1001},
        {"query_max_concurrency": 0},
        {"query_max_concurrency": 51},
        {"explain_max_rows": 0},
        {"explain_max_rows": 201},
        {"explain_max_cell_chars": 19},
        {"explain_max_cell_chars": 2001},
        {"explain_max_payload_chars": 499},
        {"explain_max_payload_chars": 100_001},
    ],
)
def test_config_rejects_invalid_m7_bounds(bad_kwargs: dict[str, int]) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **bad_kwargs)


def test_enums_and_default_pii_masking_constant() -> None:
    assert issubclass(QueryExecutionStatus, (str, Enum))
    assert issubclass(QueryExecutionErrorCode, (str, Enum))
    assert issubclass(ResultExplanationStatus, (str, Enum))
    assert {s.value for s in QueryExecutionStatus} == {
        "succeeded",
        "empty",
        "rejected",
        "failed",
        "timed_out",
        "busy",
    }
    assert {s.value for s in ResultExplanationStatus} == {
        "explained",
        "empty_result",
        "skipped",
        "unavailable",
    }
    assert DEFAULT_MASKED_EXPLANATION_COLUMNS == frozenset({"email", "phone"})


def test_succeeded_result_decimal_precision_duplicate_columns_and_roundtrip() -> None:
    metadata = QueryExecutionMetadata(
        request_id="req-123",
        database_name="querymate_db",
        schema_name="public",
        row_count=2,
        truncated=True,
        max_rows=2,
        timeout_ms=5000,
        duration_ms=14.25,
        read_only_enforced=True,
    )
    assert metadata.executed_at.tzinfo == timezone.utc
    assert isinstance(metadata.executed_at, datetime)

    result = QueryExecutionResult(
        status=QueryExecutionStatus.SUCCEEDED,
        request_id="req-123",
        executed_sql="SELECT c.customer_id, o.customer_id, o.total_amount FROM customers c JOIN orders o ON o.customer_id = c.customer_id",
        columns=(
            QueryColumnMetadata(name="customer_id", data_type="INTEGER"),
            QueryColumnMetadata(name="customer_id", data_type="INTEGER"),
            QueryColumnMetadata(name="total_amount", data_type="NUMERIC(12,2)"),
        ),
        rows=[
            [1, 1, Decimal("1234.50")],
            (2, 2, Decimal("0.05")),
        ],
        metadata=metadata,
        warnings=("SELECT * used;", "SELECT * used;"),
    )

    # Decimal preserved as exact string; duplicate column names preserved positionally
    assert [col.name for col in result.columns] == [
        "customer_id",
        "customer_id",
        "total_amount",
    ]
    assert result.rows == ((1, 1, "1234.50"), (2, 2, "0.05"))
    assert isinstance(result.rows, tuple)
    assert isinstance(result.rows[0], tuple)
    assert result.warnings == ("SELECT * used;",)

    # JSON round-trip preserves exact decimal strings and tuple immutability
    reloaded = QueryExecutionResult.model_validate_json(result.model_dump_json())
    assert reloaded == result
    assert reloaded.rows[0][2] == "1234.50"

    # Frozen immutability and extra-field rejection
    with pytest.raises(ValidationError):
        result.status = QueryExecutionStatus.EMPTY  # type: ignore[misc]
    with pytest.raises(ValidationError):
        QueryExecutionResult(
            status=QueryExecutionStatus.EMPTY,
            request_id="req-1",
            executed_sql="SELECT 1 WHERE false",
            metadata=QueryExecutionMetadata(
                request_id="req-1",
                database_name="querymate_db",
                schema_name="public",
                row_count=0,
                truncated=False,
                max_rows=100,
                timeout_ms=5000,
                duration_ms=1.0,
                read_only_enforced=True,
            ),
            unexpected="x",  # type: ignore[call-arg]
        )


def test_empty_and_error_result_representations() -> None:
    empty_meta = QueryExecutionMetadata(
        request_id="req-empty",
        database_name="querymate_db",
        schema_name="public",
        row_count=0,
        truncated=False,
        max_rows=100,
        timeout_ms=5000,
        duration_ms=2.3,
        read_only_enforced=True,
    )
    empty = QueryExecutionResult(
        status=QueryExecutionStatus.EMPTY,
        request_id="req-empty",
        executed_sql="SELECT order_id FROM orders WHERE 1 = 0",
        columns=(QueryColumnMetadata(name="order_id", data_type="INTEGER"),),
        rows=(),
        metadata=empty_meta,
    )
    assert empty.status == QueryExecutionStatus.EMPTY
    assert empty.rows == ()
    assert empty.error is None

    rejected = QueryExecutionResult(
        status=QueryExecutionStatus.REJECTED,
        request_id="req-rej",
        error=QueryExecutionErrorInfo(
            code=QueryExecutionErrorCode.UNVALIDATED_SQL,
            message="SQL candidate has not passed full M6 validation.",
        ),
    )
    assert rejected.executed_sql is None
    assert rejected.rows == ()
    assert rejected.error is not None
    assert rejected.error.code == QueryExecutionErrorCode.UNVALIDATED_SQL


def test_execution_invariants_reject_inconsistent_states() -> None:
    base_meta = QueryExecutionMetadata(
        request_id="req-1",
        database_name="querymate_db",
        schema_name="public",
        row_count=1,
        truncated=False,
        max_rows=10,
        timeout_ms=5000,
        duration_ms=3.0,
        read_only_enforced=True,
    )
    err_info = QueryExecutionErrorInfo(
        code=QueryExecutionErrorCode.QUERY_TIMEOUT,
        message="Query exceeded server-side timeout.",
    )

    # Metadata invariants
    with pytest.raises(ValidationError, match="row_count cannot exceed"):
        QueryExecutionMetadata(
            request_id="req-1",
            database_name="db",
            schema_name="public",
            row_count=11,
            truncated=True,
            max_rows=10,
            timeout_ms=5000,
            duration_ms=1.0,
            read_only_enforced=True,
        )
    with pytest.raises(ValidationError, match="truncated cannot be True"):
        QueryExecutionMetadata(
            request_id="req-1",
            database_name="db",
            schema_name="public",
            row_count=0,
            truncated=True,
            max_rows=10,
            timeout_ms=5000,
            duration_ms=1.0,
            read_only_enforced=True,
        )

    # SUCCEEDED cannot carry error or zero rows or mismatched row count
    with pytest.raises(ValidationError, match="error must be None"):
        QueryExecutionResult(
            status=QueryExecutionStatus.SUCCEEDED,
            request_id="req-1",
            executed_sql="SELECT 1",
            rows=((1,),),
            metadata=base_meta,
            error=err_info,
        )
    with pytest.raises(ValidationError, match="row_count must be >= 1"):
        QueryExecutionResult(
            status=QueryExecutionStatus.SUCCEEDED,
            request_id="req-1",
            executed_sql="SELECT 1",
            rows=(),
            metadata=base_meta.model_copy(update={"row_count": 0}),
        )
    with pytest.raises(ValidationError, match="len\\(rows\\) must equal"):
        QueryExecutionResult(
            status=QueryExecutionStatus.SUCCEEDED,
            request_id="req-1",
            executed_sql="SELECT 1",
            rows=((1,), (2,)),
            metadata=base_meta,
        )

    # Row width mismatch against columns metadata
    with pytest.raises(ValidationError, match="expected 2"):
        QueryExecutionResult(
            status=QueryExecutionStatus.SUCCEEDED,
            request_id="req-1",
            executed_sql="SELECT 1, 2",
            columns=(QueryColumnMetadata(name="a"), QueryColumnMetadata(name="b")),
            rows=((1,),),
            metadata=base_meta,
        )

    # request_id mismatch
    with pytest.raises(ValidationError, match="request_id must match"):
        QueryExecutionResult(
            status=QueryExecutionStatus.SUCCEEDED,
            request_id="other-id",
            executed_sql="SELECT 1",
            rows=((1,),),
            metadata=base_meta,
        )

    # REJECTED/FAILED cannot carry rows or omit error; REJECTED forbids executed_sql
    with pytest.raises(ValidationError, match="rows must be empty"):
        QueryExecutionResult(
            status=QueryExecutionStatus.FAILED,
            request_id="req-1",
            rows=((1,),),
            error=err_info,
        )
    with pytest.raises(ValidationError, match="error is required"):
        QueryExecutionResult(
            status=QueryExecutionStatus.TIMED_OUT,
            request_id="req-1",
        )
    with pytest.raises(ValidationError, match="executed_sql must be None"):
        QueryExecutionResult(
            status=QueryExecutionStatus.REJECTED,
            request_id="req-1",
            executed_sql="SELECT 1",
            error=err_info,
        )

    # Error message validation (empty, control chars, length)
    for bad_msg in ("   ", "bad\x00msg", "x" * 501):
        with pytest.raises(ValidationError):
            QueryExecutionErrorInfo(
                code=QueryExecutionErrorCode.CONNECTION_ERROR,
                message=bad_msg,
            )


def test_request_and_explanation_models_invariants_and_secret_free_fields() -> None:
    req = QueryExecutionRequest(
        nl2sql_response=_sample_nl2sql_response(),
        validation_result=_sample_validation_result(),
        request_id="  req-42  ",
        max_rows=50,
        timeout_ms=3000,
        include_explanation=True,
    )
    assert req.request_id == "req-42"
    with pytest.raises(ValidationError):
        req.max_rows = 10  # type: ignore[misc]
    with pytest.raises(ValidationError):
        QueryExecutionRequest(
            nl2sql_response=_sample_nl2sql_response(),
            validation_result=_sample_validation_result(),
            max_rows=1001,
        )

    explained = ResultExplanation(
        status=ResultExplanationStatus.EXPLAINED,
        request_id="req-42",
        summary="Two orders matched; highest total is 1234.50.",
        key_observations=("Email column was masked.", "Email column was masked."),
        rows_provided_to_llm=2,
        was_truncated_for_llm=False,
        masked_columns=("email", "phone"),
        model="gemini-3.5-flash-lite",
        usage_metadata=LLMUsageMetadata(input_tokens=120, output_tokens=30, total_tokens=150),
    )
    assert explained.key_observations == ("Email column was masked.",)
    assert ResultExplanation.model_validate_json(explained.model_dump_json()) == explained

    empty_exp = ResultExplanation(
        status=ResultExplanationStatus.EMPTY_RESULT,
        request_id="req-42",
        summary="No rows matched the query.",
    )
    assert empty_exp.rows_provided_to_llm == 0

    skipped_exp = ResultExplanation(
        status=ResultExplanationStatus.SKIPPED,
        request_id="req-42",
    )
    assert skipped_exp.summary is None

    unavail_exp = ResultExplanation(
        status=ResultExplanationStatus.UNAVAILABLE,
        request_id="req-42",
        error_message="Explanation service timed out.",
    )
    assert unavail_exp.summary is None

    # Invalid explanation states
    with pytest.raises(ValidationError, match="summary is required"):
        ResultExplanation(status=ResultExplanationStatus.EXPLAINED, request_id="req-42")
    with pytest.raises(ValidationError, match="rows_provided_to_llm must be 0"):
        ResultExplanation(
            status=ResultExplanationStatus.EMPTY_RESULT,
            request_id="req-42",
            summary="No rows.",
            rows_provided_to_llm=1,
        )
    with pytest.raises(ValidationError, match="error_message is required"):
        ResultExplanation(status=ResultExplanationStatus.UNAVAILABLE, request_id="req-42")
    with pytest.raises(ValidationError, match="summary must be None"):
        ResultExplanation(
            status=ResultExplanationStatus.UNAVAILABLE,
            request_id="req-42",
            summary="Should not be here",
            error_message="Provider failed.",
        )

    # Secret-free schemas across all M7 models
    forbidden_fields = {
        "database_url",
        "password",
        "api_key",
        "google_api_key",
        "credentials",
        "connection_string",
        "traceback",
        "raw_exception",
    }
    for cls in (
        QueryColumnMetadata,
        QueryExecutionErrorInfo,
        QueryExecutionMetadata,
        QueryExecutionRequest,
        QueryExecutionResult,
        ResultExplanation,
    ):
        assert forbidden_fields.isdisjoint(cls.model_fields.keys())
