"""Offline unit tests for frontend config, validators, formatting, and CSV safety."""

from datetime import datetime, timezone

import pytest

from frontend.api_client import (
    APIExecutionPayload,
    FrontendAPIError,
    HealthAPIResponse,
    QueryAPIResponse,
    QueryColumnMetadata,
    QueryExecutionMetadata,
    SchemaAPIResponse,
)
from frontend.state import (
    STATE_ACTIVE_RESULT,
    STATE_ACTIVE_RESULT_IS_PREVIOUS,
    STATE_CURRENT_QUESTION,
    STATE_HEALTH_STATUS,
    STATE_IS_SUBMITTING,
    STATE_LATEST_ERROR,
    STATE_LATEST_NOTICE,
    STATE_QUERY_HISTORY,
    STATE_SCHEMA_DATA,
    STATE_SCHEMA_ERROR,
    apply_query_error,
    apply_query_response,
    begin_submission,
    consume_pending_question,
    finish_submission,
    initialize_state,
    record_history_entry,
    set_health_error,
    set_health_response,
    set_pending_question,
    set_schema_error,
    set_schema_response,
    HistoryEntry,
)
from frontend.config import (
    DEFAULT_API_BASE_URL,
    DEFAULT_HEALTH_TIMEOUT_SECONDS,
    DEFAULT_HISTORY_MAX_ITEMS,
    DEFAULT_QUERY_TIMEOUT_SECONDS,
    DEFAULT_SCHEMA_TIMEOUT_SECONDS,
    FrontendConfigError,
    FrontendSettings,
    load_frontend_settings,
)
from frontend.formatting import (
    disambiguate_column_names,
    execution_to_dataframe,
    export_execution_csv_bytes,
    format_api_error_message,
    format_execution_csv,
    sanitize_csv_cell,
)
from frontend.validators import (
    ClientValidationError,
    build_query_request,
    validate_additional_masked_columns,
    validate_business_context,
    validate_max_rows,
    validate_question,
    validate_schema_name,
    validate_timeout_ms,
)


def _sample_execution(
    *,
    status: str = "succeeded",
    columns: tuple[QueryColumnMetadata, ...] = (),
    rows: tuple[tuple[object, ...], ...] = (),
) -> APIExecutionPayload:
    return APIExecutionPayload(
        status=status,  # type: ignore[arg-type]
        columns=columns,
        rows=rows,
        metadata=QueryExecutionMetadata(
            request_id="req_fmt_1",
            database_name="querymate_db",
            schema_name="public",
            row_count=len(rows),
            truncated=False,
            max_rows=100,
            timeout_ms=5000,
            duration_ms=5.0,
            executed_at=datetime(2026, 12, 24, 9, 30, tzinfo=timezone.utc),
            read_only_enforced=True,
        ),
        masked_columns=("email", "phone"),
    )


class TestFrontendSettings:
    def test_defaults_and_trailing_slash_normalization(self) -> None:
        settings = load_frontend_settings({})
        assert settings.api_base_url == DEFAULT_API_BASE_URL
        assert settings.health_timeout_seconds == DEFAULT_HEALTH_TIMEOUT_SECONDS
        assert settings.schema_timeout_seconds == DEFAULT_SCHEMA_TIMEOUT_SECONDS
        assert settings.query_timeout_seconds == DEFAULT_QUERY_TIMEOUT_SECONDS
        assert settings.history_max_items == DEFAULT_HISTORY_MAX_ITEMS

        custom = load_frontend_settings(
            {
                "QUERYMATE_API_BASE_URL": "https://api.querymate.local:8443/",
                "QUERYMATE_API_QUERY_TIMEOUT_SECONDS": "120",
                "QUERYMATE_HISTORY_MAX_ITEMS": "10",
                # Backend secrets must be ignored entirely.
                "DATABASE_URL": "postgresql+psycopg://u:p@localhost/db",
                "GOOGLE_API_KEY": "AIzaShouldBeIgnored123456",
            }
        )
        assert custom.api_base_url == "https://api.querymate.local:8443"
        assert custom.query_timeout_seconds == 120.0
        assert custom.history_max_items == 10

    @pytest.mark.parametrize(
        "bad_url",
        [
            "ftp://127.0.0.1:8000",
            "javascript:alert(1)",
            "127.0.0.1:8000",
            "http://user:pass@127.0.0.1:8000",
            "https://token@api.example.com",
            "http://127.0.0.1:8000?foo=bar",
            "http://127.0.0.1:8000#frag",
        ],
    )
    def test_rejects_invalid_and_credentialed_urls(self, bad_url: str) -> None:
        with pytest.raises(FrontendConfigError):
            load_frontend_settings({"QUERYMATE_API_BASE_URL": bad_url})

    @pytest.mark.parametrize("bad_timeout", ["4.9", "180.1", "abc"])
    def test_query_timeout_bounds(self, bad_timeout: str) -> None:
        with pytest.raises(FrontendConfigError):
            load_frontend_settings({"QUERYMATE_API_QUERY_TIMEOUT_SECONDS": bad_timeout})

    def test_settings_model_is_frozen(self) -> None:
        settings = FrontendSettings()
        with pytest.raises(Exception):
            settings.api_base_url = "http://other:8000"  # type: ignore[misc]


class TestClientValidators:
    def test_question_boundaries(self) -> None:
        assert validate_question("  Top 5 products  ") == "Top 5 products"
        assert validate_question("a" * 2000) == "a" * 2000

        for bad in ("", "   ", "ab", "a" * 2001, "!!!", "hi\x00there"):
            with pytest.raises(ClientValidationError):
                validate_question(bad)

    def test_business_context_and_schema_name(self) -> None:
        assert validate_business_context(None) is None
        assert validate_business_context("   ") is None
        assert validate_business_context("x" * 2000) == "x" * 2000
        with pytest.raises(ClientValidationError):
            validate_business_context("x" * 2001)

        assert validate_schema_name("  public  ") == "public"
        assert validate_schema_name("   ") is None
        with pytest.raises(ClientValidationError):
            validate_schema_name("s" * 129)
        with pytest.raises(ClientValidationError):
            validate_schema_name("pub\nlic")

    def test_numeric_and_masked_column_boundaries(self) -> None:
        assert validate_max_rows(1) == 1
        assert validate_max_rows(1000) == 1000
        for bad_rows in (0, 1001, True):
            with pytest.raises(ClientValidationError):
                validate_max_rows(bad_rows)  # type: ignore[arg-type]

        assert validate_timeout_ms(100) == 100
        assert validate_timeout_ms(30_000) == 30_000
        for bad_ms in (99, 30_001, False):
            with pytest.raises(ClientValidationError):
                validate_timeout_ms(bad_ms)  # type: ignore[arg-type]

        assert validate_additional_masked_columns(" ssn, tax_id , ssn , ") == (
            "ssn",
            "tax_id",
        )
        assert len(validate_additional_masked_columns([f"c{i}" for i in range(50)])) == 50
        with pytest.raises(ClientValidationError):
            validate_additional_masked_columns([f"c{i}" for i in range(51)])

    def test_build_query_request_produces_strict_dto(self) -> None:
        req = build_query_request(
            question="  Show revenue  ",
            business_context="Exclude cancelled orders",
            max_rows=25,
            timeout_ms=4000,
            additional_masked_columns="ssn, national_id",
        )
        assert req.question == "Show revenue"
        assert req.additional_masked_columns == ("ssn", "national_id")
        assert req.include_explanation is True


class TestFormattingAndCSVSafety:
    def test_duplicate_column_disambiguation(self) -> None:
        assert disambiguate_column_names(["email", "phone", "email"]) == [
            "email",
            "phone",
            "email (2)",
        ]
        assert disambiguate_column_names(["email", "email (2)", "email"]) == [
            "email",
            "email (2)",
            "email (3)",
        ]
        assert disambiguate_column_names(["", ""]) == ["column", "column (2)"]

    def test_dataframe_preserves_positions_decimals_nulls_and_does_not_mutate(
        self,
    ) -> None:
        execution = _sample_execution(
            columns=(
                QueryColumnMetadata(name="email", data_type="varchar"),
                QueryColumnMetadata(name="phone", data_type="varchar"),
                QueryColumnMetadata(name="email", data_type="varchar"),
                QueryColumnMetadata(name="amount", data_type="numeric"),
            ),
            rows=(
                ("[REDACTED]", "[REDACTED]", "[REDACTED]", "12345.6700"),
                ("[REDACTED]", None, "[REDACTED]", "0.01"),
            ),
        )
        snapshot = execution.model_dump()
        df = execution_to_dataframe(execution)

        import pandas as pd

        assert list(df.columns) == ["email", "phone", "email (2)", "amount"]
        assert len(df) == 2
        assert df.iloc[0]["amount"] == "12345.6700"
        assert isinstance(df.iloc[0]["amount"], str)
        assert pd.isna(df.iloc[1]["phone"])
        assert execution.model_dump() == snapshot

    def test_empty_dataframe_preserves_columns(self) -> None:
        execution = _sample_execution(
            status="empty",
            columns=(
                QueryColumnMetadata(name="order_id", data_type="integer"),
                QueryColumnMetadata(name="total", data_type="numeric"),
            ),
            rows=(),
        )
        df = execution_to_dataframe(execution)
        assert df.empty
        assert list(df.columns) == ["order_id", "total"]

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("=SUM(A1:A2)", "'=SUM(A1:A2)"),
            ("+cmd|'/c calc'!A0", "'+cmd|'/c calc'!A0"),
            ("-2+3", "'-2+3"),
            ("@SUM(1,2)", "'@SUM(1,2)"),
            ("\t=1+1", "'\t=1+1"),
            ("\r=1+1", "'\r=1+1"),
            ("  =1+1", "'  =1+1"),
            ("Safe text", "Safe text"),
            ("[REDACTED]", "[REDACTED]"),
            ("1234.50", "1234.50"),
            (None, ""),
        ],
    )
    def test_csv_formula_injection_neutralization(
        self, raw: object, expected: str
    ) -> None:
        assert sanitize_csv_cell(raw) == expected

    def test_csv_export_handles_duplicate_columns_pii_and_utf8(self) -> None:
        execution = _sample_execution(
            columns=(
                QueryColumnMetadata(name="email", data_type="varchar"),
                QueryColumnMetadata(name="email", data_type="varchar"),
                QueryColumnMetadata(name="note", data_type="text"),
            ),
            rows=(("[REDACTED]", "[REDACTED]", "=HYPERLINK('http://evil')"),),
        )
        csv_text = format_execution_csv(execution)
        assert csv_text.startswith("email,email (2),note\n")
        assert "[REDACTED],[REDACTED],'=HYPERLINK('http://evil')\n" in csv_text
        assert export_execution_csv_bytes(execution) == csv_text.encode("utf-8")

    def test_friendly_error_formatting_never_leaks_internal_details(self) -> None:
        err = FrontendAPIError(
            code="SQL_VALIDATION_FAILED",
            message="SECRET_SQL_FRAGMENT DROP TABLE orders AIzaSyLeak",
            status_code=422,
            request_id="req_safe_9",
        )
        rendered = format_api_error_message(err)
        assert "read-only safety" in rendered
        assert "req_safe_9" in rendered
        assert "SECRET_SQL_FRAGMENT" not in rendered
        assert "DROP TABLE" not in rendered
        assert "AIzaSyLeak" not in rendered

        unknown = FrontendAPIError(
            code="SOMETHING_INTERNAL",
            message="Traceback (most recent call last)...",
        )
        assert "Traceback" not in format_api_error_message(unknown)

    @pytest.mark.parametrize(
        ("code", "status_code", "expected_snippet"),
        [
            ("UNAUTHORIZED", 401, "Authentication is required"),
            ("PAYLOAD_TOO_LARGE", 413, "too large"),
            ("RATE_LIMITED", 429, "Too many requests"),
        ],
    )
    def test_m13_security_error_codes_use_safe_friendly_messages(
        self, code: str, status_code: int, expected_snippet: str
    ) -> None:
        err = FrontendAPIError(
            code=code,
            message="LEAKED_BEARER_TOKEN_SHOULD_NOT_APPEAR",
            status_code=status_code,
            request_id="req_m13_sec_1",
        )
        rendered = format_api_error_message(err)
        assert expected_snippet in rendered
        assert "req_m13_sec_1" in rendered
        assert "LEAKED_BEARER_TOKEN_SHOULD_NOT_APPEAR" not in rendered


class TestFrontendSessionState:
    def test_initialize_state_sets_defaults_without_secrets(self) -> None:
        state: dict[str, object] = {}
        initialize_state(state)
        assert state[STATE_CURRENT_QUESTION] == ""
        assert state[STATE_IS_SUBMITTING] is False
        assert state[STATE_ACTIVE_RESULT] is None
        assert state[STATE_QUERY_HISTORY] == []
        for forbidden in ("DATABASE_URL", "GOOGLE_API_KEY", "api_key", "password"):
            assert forbidden not in state

    def test_pending_question_and_submission_guard(self) -> None:
        state: dict[str, object] = {}
        initialize_state(state)
        set_pending_question(state, "Top 5 customers")
        consume_pending_question(state)
        assert state[STATE_CURRENT_QUESTION] == "Top 5 customers"

        assert begin_submission(state) is True
        assert begin_submission(state) is False
        finish_submission(state)
        assert state[STATE_IS_SUBMITTING] is False

    def test_health_and_schema_state_retain_previous_schema_on_error(self) -> None:
        state: dict[str, object] = {}
        initialize_state(state)
        now = datetime(2026, 12, 24, 10, 0, tzinfo=timezone.utc)

        set_health_response(
            state,
            HealthAPIResponse(
                status="ok",
                database={"status": "ok", "database": "querymate_db", "error": None},
                llm={
                    "model": "gemini-3.5-flash-lite",
                    "api_key_configured": True,
                    "timeout_seconds": 30.0,
                    "max_output_tokens": 2048,
                    "max_attempts": 3,
                    "temperature": 0.0,
                },
                timestamp=now,
            ),
        )
        assert state[STATE_HEALTH_STATUS].status == "ok"  # type: ignore[union-attr]
        set_health_error(
            state,
            FrontendAPIError(code="CONNECTION_ERROR", message="Offline"),
        )
        assert state[STATE_HEALTH_STATUS].status == "offline"  # type: ignore[union-attr]

        schema = SchemaAPIResponse(
            database_name="querymate_db",
            schema_name="public",
            table_count=0,
            tables=(),
            relationships=(),
            introspected_at=now,
        )
        set_schema_response(state, schema)
        set_schema_error(
            state,
            FrontendAPIError(code="DATABASE_UNAVAILABLE", message="Down"),
        )
        assert state[STATE_SCHEMA_DATA] is schema
        assert state[STATE_SCHEMA_ERROR].code == "DATABASE_UNAVAILABLE"  # type: ignore[union-attr]

    def test_preserves_active_result_on_error_and_conversational_notice(self) -> None:
        state: dict[str, object] = {}
        initialize_state(state)
        exec_payload = _sample_execution(
            columns=(QueryColumnMetadata(name="total", data_type="numeric"),),
            rows=(("99.95",),),
        )
        success_resp = QueryAPIResponse(
            request_id="req_ok",
            status="succeeded",
            question="Total?",
            sql="SELECT 99.95 AS total",
            execution=exec_payload,
        )
        apply_query_response(state, success_resp, max_history_items=2)
        assert state[STATE_ACTIVE_RESULT] is success_resp
        assert state[STATE_ACTIVE_RESULT_IS_PREVIOUS] is False

        ambiguous_resp = QueryAPIResponse(
            request_id="req_amb",
            status="ambiguous",
            question="Best?",
            clarification_question="Best by revenue or count?",
        )
        apply_query_response(state, ambiguous_resp, max_history_items=2)
        assert state[STATE_ACTIVE_RESULT] is success_resp
        assert state[STATE_ACTIVE_RESULT_IS_PREVIOUS] is True
        assert state[STATE_LATEST_NOTICE] is ambiguous_resp

        err = FrontendAPIError(
            code="QUERY_TIMEOUT",
            message="Timed out.",
            status_code=504,
            request_id="req_to",
        )
        apply_query_error(state, err, question="Slow?", max_history_items=2)
        assert state[STATE_ACTIVE_RESULT] is success_resp
        assert state[STATE_ACTIVE_RESULT_IS_PREVIOUS] is True
        assert state[STATE_LATEST_ERROR] is err
        assert state[STATE_LATEST_NOTICE] is None

        # Bounded lightweight history (max_items=2) stores metadata only, no rows.
        history = state[STATE_QUERY_HISTORY]
        assert len(history) == 2
        assert [h.request_id for h in history] == ["req_to", "req_amb"]
        assert not hasattr(history[0], "rows")

    def test_history_deduplicates_repeated_request_id(self) -> None:
        state: dict[str, object] = {}
        initialize_state(state)
        entry = HistoryEntry(
            question="Same query",
            status="succeeded",
            request_id="req_dup_1",
            row_count=1,
            duration_ms=4.0,
            created_at=datetime(2026, 12, 24, 10, 0, tzinfo=timezone.utc),
        )
        record_history_entry(state, entry, max_items=5)
        record_history_entry(state, entry, max_items=5)
        assert len(state[STATE_QUERY_HISTORY]) == 1  # type: ignore[arg-type]
