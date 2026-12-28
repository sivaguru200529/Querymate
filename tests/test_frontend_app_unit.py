"""Offline Streamlit AppTest suite for frontend/app.py (M9 Stage 4).

Exercises the complete Streamlit UI end-to-end without live PostgreSQL,
Gemini, or a running FastAPI server by injecting a fake ``QueryMateAPIClient``
factory into ``frontend.app.main()`` (plus one ``AppTest.from_file`` smoke test
verifying the entrypoint script directly).
"""

from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from unittest.mock import patch

import httpx
import pytest
from streamlit.testing.v1 import AppTest

from frontend.api_client import (
    APIErrorDetail,
    APIExecutionPayload,
    APIValidationIssueSummary,
    APIValidationSummary,
    DatabaseHealthSummary,
    ErrorAPIResponse,
    FrontendAPIError,
    HealthAPIResponse,
    LLMHealthSummary,
    QueryAPIRequest,
    QueryAPIResponse,
    QueryColumnMetadata,
    QueryExecutionMetadata,
    QueryMateAPIClient,
    ResultExplanation,
    SchemaAPIResponse,
    SchemaColumnAPI,
    SchemaForeignKeyAPI,
    SchemaRelationshipAPI,
    SchemaTableAPI,
)
from frontend.config import FrontendSettings
from frontend.formatting import format_execution_csv
from frontend.state import (
    STATE_ACTIVE_RESULT,
    STATE_CURRENT_QUESTION,
    STATE_IS_SUBMITTING,
    STATE_QUERY_HISTORY,
    STATE_SCHEMA_DATA,
)

_NOW = datetime(2026, 12, 24, 10, 0, tzinfo=timezone.utc)
_APP_PATH = str(Path(__file__).resolve().parent.parent / "frontend" / "app.py")


class _FakeAPIClient:
    """In-memory stand-in for ``QueryMateAPIClient`` tracking calls cleanly."""

    def __init__(
        self,
        *,
        health: HealthAPIResponse | Exception | None = None,
        schemas: list[SchemaAPIResponse | Exception] | None = None,
        queries: list[QueryAPIResponse | Exception] | None = None,
    ) -> None:
        self.health_result = health if health is not None else _ok_health()
        self.schema_queue = list(schemas if schemas is not None else [_sample_schema()])
        self.query_queue = list(queries or [])
        self.health_calls = 0
        self.schema_calls: list[tuple[str | None, bool]] = []
        self.query_calls: list[QueryAPIRequest] = []

    def __enter__(self) -> "_FakeAPIClient":
        return self

    def __exit__(self, _exc_type: Any, _exc: Any, _tb: Any) -> None:
        return None

    def get_health(self) -> HealthAPIResponse:
        self.health_calls += 1
        if isinstance(self.health_result, Exception):
            raise self.health_result
        return self.health_result

    def get_schema(
        self, schema_name: str | None = None, refresh: bool = False
    ) -> SchemaAPIResponse:
        self.schema_calls.append((schema_name, refresh))
        item = self.schema_queue.pop(0) if len(self.schema_queue) > 1 else self.schema_queue[0]
        if isinstance(item, Exception):
            raise item
        return item

    def run_query(self, request: QueryAPIRequest) -> QueryAPIResponse:
        self.query_calls.append(request)
        if not self.query_queue:
            raise AssertionError("Unexpected run_query call with empty queue.")
        item = self.query_queue.pop(0) if len(self.query_queue) > 1 else self.query_queue[0]
        if isinstance(item, Exception):
            raise item
        return item


def _ok_health() -> HealthAPIResponse:
    return HealthAPIResponse(
        status="ok",
        database=DatabaseHealthSummary(status="ok", database="querymate_db", error=None),
        llm=LLMHealthSummary(
            model="gemini-3.5-flash-lite",
            api_key_configured=True,
            timeout_seconds=30.0,
            max_output_tokens=2048,
            max_attempts=3,
            temperature=0.0,
        ),
        timestamp=_NOW,
    )


def _sample_schema(table_names: tuple[str, ...] = ("customers", "orders")) -> SchemaAPIResponse:
    tables = tuple(
        SchemaTableAPI(
            schema_name="public",
            table_name=name,
            columns=(
                SchemaColumnAPI(
                    name=f"{name[:-1]}_id",
                    data_type="integer",
                    nullable=False,
                    is_primary_key=True,
                ),
                SchemaColumnAPI(
                    name="email" if name == "customers" else "total_amount",
                    data_type="varchar" if name == "customers" else "numeric",
                    nullable=False,
                    is_unique=(name == "customers"),
                ),
            ),
            primary_key=(f"{name[:-1]}_id",),
            foreign_keys=(
                (
                    SchemaForeignKeyAPI(
                        constraint_name="fk_orders_customer",
                        constrained_columns=("customer_id",),
                        referred_schema="public",
                        referred_table="customers",
                        referred_columns=("customer_id",),
                    ),
                )
                if name == "orders" and "customers" in table_names
                else ()
            ),
        )
        for name in table_names
    )
    relationships = (
        (
            SchemaRelationshipAPI(
                from_table="orders",
                from_columns=("customer_id",),
                to_table="customers",
                to_columns=("customer_id",),
                relationship_type="many_to_one",
                constraint_name="fk_orders_customer",
            ),
        )
        if "customers" in table_names and "orders" in table_names
        else ()
    )
    return SchemaAPIResponse(
        database_name="querymate_db",
        schema_name="public",
        table_count=len(tables),
        tables=tables,
        relationships=relationships,
        introspected_at=_NOW,
    )


def _sample_success_response(
    *,
    request_id: str = "req_ui_1",
    sql: str = "SELECT email, email, total_amount FROM public.orders",
    explanation_status: str = "explained",
    columns: tuple[QueryColumnMetadata, ...] | None = None,
    rows: tuple[tuple[Any, ...], ...] | None = None,
    masked_columns: tuple[str, ...] = ("email",),
) -> QueryAPIResponse:
    cols = columns or (
        QueryColumnMetadata(name="email", data_type="varchar"),
        QueryColumnMetadata(name="email", data_type="varchar"),
        QueryColumnMetadata(name="total_amount", data_type="numeric"),
    )
    data_rows = rows if rows is not None else (
        ("[REDACTED]", "[REDACTED]", "12450.50"),
        ("[REDACTED]", None, "0.0100"),
    )
    explanation = ResultExplanation(
        status=explanation_status,  # type: ignore[arg-type]
        request_id=request_id,
        summary=(
            "Total sales returned with masked email columns."
            if explanation_status == "explained"
            else None
        ),
        key_observations=(
            ("Two records returned.",) if explanation_status == "explained" else ()
        ),
        rows_provided_to_llm=len(data_rows) if explanation_status == "explained" else 0,
        masked_columns=masked_columns if explanation_status == "explained" else (),
        error_message=(
            "Explanation temporarily unavailable."
            if explanation_status == "unavailable"
            else None
        ),
        created_at=_NOW,
    )
    return QueryAPIResponse(
        request_id=request_id,
        status="succeeded",
        question="Show customer totals",
        sql=sql,
        explanation_note="Returns exact numeric totals.",
        assumptions=("Excluded cancelled orders.",),
        validation=APIValidationSummary(
            is_valid=True,
            is_read_only_ast=True,
            is_schema_validated=True,
            referenced_tables=("public.orders",),
            warnings=(),
        ),
        execution=APIExecutionPayload(
            status="succeeded",
            columns=cols,
            rows=data_rows,
            metadata=QueryExecutionMetadata(
                request_id=request_id,
                database_name="querymate_db",
                schema_name="public",
                row_count=len(data_rows),
                truncated=False,
                max_rows=100,
                timeout_ms=5000,
                duration_ms=13.5,
                executed_at=_NOW,
                read_only_enforced=True,
            ),
            masked_columns=masked_columns,
        ),
        explanation=explanation,
    )


def _sample_empty_response(request_id: str = "req_empty_ui") -> QueryAPIResponse:
    return QueryAPIResponse(
        request_id=request_id,
        status="empty",
        question="Any orders in 1999?",
        sql="SELECT order_id FROM public.orders WHERE false",
        validation=APIValidationSummary(
            is_valid=True,
            is_read_only_ast=True,
            is_schema_validated=True,
            referenced_tables=("public.orders",),
        ),
        execution=APIExecutionPayload(
            status="empty",
            columns=(QueryColumnMetadata(name="order_id", data_type="integer"),),
            rows=(),
            metadata=QueryExecutionMetadata(
                request_id=request_id,
                database_name="querymate_db",
                schema_name="public",
                row_count=0,
                truncated=False,
                max_rows=100,
                timeout_ms=5000,
                duration_ms=2.1,
                executed_at=_NOW,
                read_only_enforced=True,
            ),
            masked_columns=(),
        ),
        explanation=ResultExplanation(
            status="empty_result",
            request_id=request_id,
            summary="No matching rows were returned.",
            created_at=_NOW,
        ),
    )


def _make_app_test(fake_client: _FakeAPIClient) -> AppTest:
    def _runner(client_box):  # type: ignore[no-untyped-def]
        from frontend.app import main
        from frontend.config import FrontendSettings

        fake = client_box["client"]
        main(
            settings_override=FrontendSettings(history_max_items=5),
            client_factory=lambda _settings: fake,
        )

    return AppTest.from_function(
        _runner,
        kwargs={"client_box": {"client": fake_client}},
        default_timeout=10,
    )


class TestInitialRenderingAndSchemaPanel:
    def test_initial_render_fetches_once_and_reruns_do_not_refetch(self) -> None:
        fake = _FakeAPIClient()
        at = _make_app_test(fake).run()

        assert not at.exception
        assert at.title[0].value == "QueryMate"
        assert fake.health_calls == 1
        assert fake.schema_calls == [(None, False)]
        assert len(at.sidebar.expander) >= 2

        # Repeated reruns must reuse cached session state without extra API calls.
        at.run()
        at.run()
        assert fake.health_calls == 1
        assert fake.schema_calls == [(None, False)]

    def test_offline_backend_shows_safe_warning(self) -> None:
        fake = _FakeAPIClient(
            health=FrontendAPIError(
                code="CONNECTION_ERROR",
                message="Unable to reach the QueryMate API server.",
            ),
            schemas=[
                FrontendAPIError(
                    code="CONNECTION_ERROR",
                    message="Unable to reach the QueryMate API server.",
                )
            ],
        )
        at = _make_app_test(fake).run()

        assert not at.exception
        assert any("Service unavailable" in err.value for err in at.error)
        assert any(m.value == "Offline" for m in at.metric)
        assert all("Traceback" not in err.value for err in at.error)

    def test_schema_refresh_updates_and_failed_refresh_preserves_previous(self) -> None:
        initial = _sample_schema(("customers",))
        updated = _sample_schema(("customers", "orders", "products"))
        fake = _FakeAPIClient(
            schemas=[
                initial,
                updated,
                FrontendAPIError(
                    code="DATABASE_UNAVAILABLE",
                    message="Database down",
                    request_id="req_s_fail",
                ),
            ]
        )
        at = _make_app_test(fake).run()
        assert at.session_state[STATE_SCHEMA_DATA].table_count == 1

        at.button(key="refresh_schema_btn").click().run()
        assert fake.schema_calls == [(None, False), (None, True)]
        assert at.session_state[STATE_SCHEMA_DATA].table_count == 3

        # Failed refresh must retain the previously loaded 3-table schema.
        at.button(key="refresh_schema_btn").click().run()
        assert at.session_state[STATE_SCHEMA_DATA].table_count == 3
        assert any("req_s_fail" in w.value for w in at.sidebar.warning)

    def test_empty_schema_handled_gracefully(self) -> None:
        fake = _FakeAPIClient(schemas=[_sample_schema(())])
        at = _make_app_test(fake).run()
        assert not at.exception
        assert any("No tables were found" in info.value for info in at.sidebar.info)


class TestQueryWorkflowAndResults:
    def test_example_chip_validation_success_duplicates_decimals_and_csv(self) -> None:
        success_resp = _sample_success_response()
        fake = _FakeAPIClient(queries=[success_resp])
        at = _make_app_test(fake).run()

        # Invalid short question must stop client-side without calling run_query().
        at.text_area(key=STATE_CURRENT_QUESTION).input("hi")
        submit_btn = next(
            b for b in at.button if b.label == "Run Query"
        )
        submit_btn.click().run()
        assert len(fake.query_calls) == 0
        assert any("at least 3 characters" in w.value for w in at.warning)

        # Clicking example chip stages question cleanly into text area.
        at.button(key="example_q_0").click().run()
        assert "total revenue" in at.text_area(key=STATE_CURRENT_QUESTION).value.lower()

        # Submit valid query once -> verify SQL, masked duplicate columns, exact Decimal, explanation, history.
        next(b for b in at.button if b.label == "Run Query").click().run()
        assert not at.exception
        assert len(fake.query_calls) == 1
        assert len(at.session_state[STATE_QUERY_HISTORY]) == 1
        assert at.code[0].value == success_resp.sql
        assert any("Total sales returned" in m.value for m in at.markdown)
        assert any("Privacy masking applied" in i.value for i in at.info)

        # Duplicate columns disambiguated safely and Decimal string preserved.
        df = at.dataframe[0].value
        assert list(df.columns) == ["email", "email (2)", "total_amount"]
        assert df.iloc[0]["email"] == "[REDACTED]"
        assert df.iloc[0]["total_amount"] == "12450.50"

        # CSV formula-safe export helper remains compatible with masked rows.
        csv_text = format_execution_csv(success_resp.execution)  # type: ignore[arg-type]
        assert csv_text.startswith("email,email (2),total_amount\n")
        assert "[REDACTED],[REDACTED],12450.50\n" in csv_text

        # Rerunning does not duplicate query execution or history entries.
        at.run()
        assert len(fake.query_calls) == 1
        assert len(at.session_state[STATE_QUERY_HISTORY]) == 1

    def test_empty_result_and_explanation_unavailable(self) -> None:
        fake = _FakeAPIClient(
            queries=[
                _sample_empty_response(),
                _sample_success_response(
                    request_id="req_exp_unavail",
                    explanation_status="unavailable",
                ),
            ]
        )
        at = _make_app_test(fake).run()
        at.text_area(key=STATE_CURRENT_QUESTION).input("Any orders in 1999?")
        next(b for b in at.button if b.label == "Run Query").click().run()

        assert not at.exception
        assert not at.error
        assert any("no matching rows" in i.value.lower() for i in at.info)

        # Now run query where execution succeeds but explanation is unavailable.
        at.text_area(key=STATE_CURRENT_QUESTION).input("Show customer totals")
        next(b for b in at.button if b.label == "Run Query").click().run()

        assert not at.exception
        assert at.code[0].value == "SELECT email, email, total_amount FROM public.orders"
        assert len(at.dataframe) >= 1
        assert any("temporarily unavailable" in w.value for w in at.warning)
        assert at.session_state[STATE_ACTIVE_RESULT].request_id == "req_exp_unavail"

    @pytest.mark.parametrize(
        ("status", "clarification", "expected_snippet"),
        [
            ("ambiguous", "By revenue or quantity?", "By revenue or quantity?"),
            ("unsupported", None, "not supported"),
            ("insufficient_schema", None, "does not contain enough information"),
        ],
    )
    def test_conversational_outcomes_render_without_sql_or_table(
        self, status: str, clarification: str | None, expected_snippet: str
    ) -> None:
        notice = QueryAPIResponse(
            request_id=f"req_{status}",
            status=status,  # type: ignore[arg-type]
            question="Test question",
            explanation_note=f"Handled as {status}.",
            clarification_question=clarification,
        )
        fake = _FakeAPIClient(queries=[notice])
        at = _make_app_test(fake).run()
        at.text_area(key=STATE_CURRENT_QUESTION).input("Test question")
        next(b for b in at.button if b.label == "Run Query").click().run()

        assert not at.exception
        assert len(at.code) == 0
        assert not at.error
        rendered = " ".join(
            [*(i.value for i in at.info), *(w.value for w in at.warning), *(m.value for m in at.markdown)]
        )
        assert expected_snippet in rendered

    @pytest.mark.parametrize(
        ("error_code", "status_code", "request_id", "expected_phrase"),
        [
            ("SQL_VALIDATION_FAILED", 422, "req_e422", "read-only safety"),
            ("LLM_RATE_LIMITED", 429, "req_e429", "rate limit"),
            ("DATABASE_UNAVAILABLE", 503, "req_e503", "database service"),
            ("QUERY_TIMEOUT", 504, "req_e504", "exceeded the execution time limit"),
            ("CONNECTION_ERROR", None, "req_econn", "Unable to connect"),
            ("CLIENT_TIMEOUT", None, "req_eto", "timed out"),
        ],
    )
    def test_errors_show_safe_message_and_preserve_previous_success(
        self,
        error_code: str,
        status_code: int | None,
        request_id: str,
        expected_phrase: str,
    ) -> None:
        success_resp = _sample_success_response(request_id="req_prev_ok")
        err = FrontendAPIError(
            code=error_code,
            message="RAW_SQL_DROP_TABLE_ORDERS AIzaSecretLeak Traceback",
            status_code=status_code,
            request_id=request_id,
            issues=(
                (
                    APIValidationIssueSummary(
                        code="UNKNOWN_TABLE",
                        severity="error",
                        message="Unknown table referenced.",
                    ),
                )
                if error_code == "SQL_VALIDATION_FAILED"
                else ()
            ),
        )
        fake = _FakeAPIClient(queries=[success_resp, err])
        at = _make_app_test(fake).run()

        # First query succeeds.
        at.text_area(key=STATE_CURRENT_QUESTION).input("Valid totals query")
        next(b for b in at.button if b.label == "Run Query").click().run()
        assert at.session_state[STATE_ACTIVE_RESULT].request_id == "req_prev_ok"

        # Second query fails -> previous successful SQL & results remain visible.
        at.text_area(key=STATE_CURRENT_QUESTION).input("Failing follow-up query")
        next(b for b in at.button if b.label == "Run Query").click().run()

        assert not at.exception
        error_text = " ".join(e.value for e in at.error)
        assert expected_phrase.lower() in error_text.lower()
        assert request_id in error_text
        assert "RAW_SQL_DROP_TABLE_ORDERS" not in error_text
        assert "AIzaSecretLeak" not in error_text
        assert "Traceback" not in error_text
        assert at.session_state[STATE_ACTIVE_RESULT].request_id == "req_prev_ok"
        assert at.code[0].value == success_resp.sql

    def test_submit_button_disabled_when_is_submitting_true(self) -> None:
        fake = _FakeAPIClient()
        at = _make_app_test(fake).run()
        at.session_state[STATE_IS_SUBMITTING] = True
        at.run()
        submit_btn = next(b for b in at.button if b.label == "Run Query")
        assert submit_btn.disabled is True

    def test_advanced_options_forwarded_to_run_query_and_skipped_explanation(
        self,
    ) -> None:
        skipped_resp = _sample_success_response(
            request_id="req_adv_1",
            explanation_status="skipped",
            masked_columns=("email", "tax_id"),
        )
        fake = _FakeAPIClient(queries=[skipped_resp])
        at = _make_app_test(fake).run()

        at.text_area(key=STATE_CURRENT_QUESTION).input("Show customer totals")
        at.text_area(key="adv_business_context").input("Exclude cancelled orders.")
        at.number_input(key="adv_max_rows").set_value(25)
        at.number_input(key="adv_timeout_ms").set_value(3500)
        at.checkbox(key="adv_include_explanation").uncheck()
        at.checkbox(key="adv_force_schema_refresh").check()
        at.text_input(key="adv_additional_masked_columns").input("tax_id, postal_code")
        next(b for b in at.button if b.label == "Run Query").click().run()

        assert not at.exception
        assert len(fake.query_calls) == 1
        sent = fake.query_calls[0]
        assert sent.business_context == "Exclude cancelled orders."
        assert sent.max_rows == 25
        assert sent.timeout_ms == 3500
        assert sent.include_explanation is False
        assert sent.force_schema_refresh is True
        assert sent.additional_masked_columns == ("tax_id", "postal_code")
        assert any("skipped" in i.value.lower() for i in at.info)

    def test_refresh_status_schema_name_input_and_history_reload(self) -> None:
        ok_resp = _sample_success_response(request_id="req_hist_1")
        degraded = HealthAPIResponse(
            status="degraded",
            database=DatabaseHealthSummary(status="ok", database="querymate_db", error=None),
            llm=LLMHealthSummary(
                model="<unset>",
                api_key_configured=False,
                timeout_seconds=30.0,
                max_output_tokens=2048,
                max_attempts=3,
                temperature=0.0,
            ),
            timestamp=_NOW,
        )
        fake = _FakeAPIClient(
            health=_ok_health(),
            schemas=[_sample_schema(("customers",)), _sample_schema(("orders",))],
            queries=[ok_resp],
        )
        at = _make_app_test(fake).run()
        assert fake.health_calls == 1

        # Refresh Status calls get_health() again and updates header state.
        fake.health_result = degraded
        at.button(key="refresh_health_btn").click().run()
        assert fake.health_calls == 2
        assert any(m.value == "Not Configured" for m in at.metric)

        # Schema name input forwarded when refreshing schema.
        at.sidebar.text_input(key="schema_name_input").input("analytics").run()
        at.sidebar.button(key="refresh_schema_btn").click().run()
        assert fake.schema_calls[-1] == ("analytics", True)

        # Submit one query to populate history, then reload via history_item_0 without re-executing.
        at.text_area(key=STATE_CURRENT_QUESTION).input("First history question")
        next(b for b in at.button if b.label == "Run Query").click().run()
        assert len(fake.query_calls) == 1
        assert len(at.session_state[STATE_QUERY_HISTORY]) == 1

        at.text_area(key=STATE_CURRENT_QUESTION).input("Different draft").run()
        at.sidebar.button(key="history_item_0").click().run()
        assert len(fake.query_calls) == 1  # Must NOT re-execute SQL.
        assert at.text_area(key=STATE_CURRENT_QUESTION).value == "Show customer totals"

    def test_truncated_results_warning_validation_expander_and_csv_safety(
        self,
    ) -> None:
        from frontend.formatting import export_execution_csv_bytes

        truncated_exec = APIExecutionPayload(
            status="succeeded",
            columns=(
                QueryColumnMetadata(name="email", data_type="varchar"),
                QueryColumnMetadata(name="note", data_type="text"),
            ),
            rows=(("[REDACTED]", "=CMD|' /C calc'!A0"),),
            metadata=QueryExecutionMetadata(
                request_id="req_trunc_1",
                database_name="querymate_db",
                schema_name="public",
                row_count=1,
                truncated=True,
                max_rows=1,
                timeout_ms=5000,
                duration_ms=4.2,
                executed_at=_NOW,
                read_only_enforced=True,
            ),
            masked_columns=("email",),
        )
        truncated_resp = QueryAPIResponse(
            request_id="req_trunc_1",
            status="succeeded",
            question="Show notes",
            sql="SELECT email, note FROM public.customers",
            validation=APIValidationSummary(
                is_valid=True,
                is_read_only_ast=True,
                is_schema_validated=True,
                referenced_tables=("public.customers",),
            ),
            execution=truncated_exec,
            explanation=ResultExplanation(
                status="explained",
                request_id="req_trunc_1",
                summary="One capped row returned.",
                rows_provided_to_llm=1,
                was_truncated_for_llm=True,
                created_at=_NOW,
            ),
        )
        val_err = FrontendAPIError(
            code="SQL_VALIDATION_FAILED",
            message="RAW_REJECTED_SQL_DROP_TABLE",
            status_code=422,
            request_id="req_val_exp",
            issues=(
                APIValidationIssueSummary(
                    code="UNKNOWN_TABLE",
                    severity="error",
                    message="Unknown table referenced.",
                ),
            ),
        )
        fake = _FakeAPIClient(queries=[truncated_resp, val_err])
        at = _make_app_test(fake).run()

        at.text_area(key=STATE_CURRENT_QUESTION).input("Show notes")
        next(b for b in at.button if b.label == "Run Query").click().run()

        assert not at.exception
        assert any("capped at 1 row(s)" in w.value for w in at.warning)
        assert any("sample of 1" in w.value for w in at.warning)
        # Confirm formula-safe CSV export bytes neutralize leading '=' and keep PII masked.
        csv_bytes = export_execution_csv_bytes(truncated_exec)
        csv_text = csv_bytes.decode("utf-8")
        assert "[REDACTED]" in csv_text
        assert "'=CMD|" in csv_text
        # Confirm download button is rendered in the DOM tree.
        dl_buttons = at.get("download_button")
        assert len(dl_buttons) == 1

        # Trigger SQL validation failure -> Validation details expander renders safe issue only.
        at.text_area(key=STATE_CURRENT_QUESTION).input("Show secret table")
        next(b for b in at.button if b.label == "Run Query").click().run()
        val_expanders = [e for e in at.expander if e.label == "Validation details"]
        assert len(val_expanders) == 1
        expander_text = " ".join(t.value for t in val_expanders[0].text)
        assert "[error] UNKNOWN_TABLE: Unknown table referenced." in expander_text
        assert "RAW_REJECTED_SQL_DROP_TABLE" not in expander_text


def test_app_file_entrypoint_smoke_with_mock_transport() -> None:
    """Verify actual ``frontend/app.py`` script runs cleanly via ``AppTest.from_file``."""
    now_iso = _NOW.isoformat()

    def _handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/health":
            return httpx.Response(
                200,
                json={
                    "status": "ok",
                    "database": {"status": "ok", "database": "querymate_db", "error": None},
                    "llm": {
                        "model": "gemini-3.5-flash-lite",
                        "api_key_configured": True,
                        "timeout_seconds": 30.0,
                        "max_output_tokens": 2048,
                        "max_attempts": 3,
                        "temperature": 0.0,
                    },
                    "timestamp": now_iso,
                },
            )
        return httpx.Response(
            200,
            json={
                "database_name": "querymate_db",
                "schema_name": "public",
                "dialect": "postgresql",
                "table_count": 0,
                "tables": [],
                "relationships": [],
                "introspected_at": now_iso,
            },
        )

    transport = httpx.MockTransport(_handler)
    with patch(
        "frontend.app.QueryMateAPIClient",
        side_effect=lambda settings: QueryMateAPIClient(
            settings=settings, transport=transport
        ),
    ):
        at = AppTest.from_file(_APP_PATH, default_timeout=10).run()

    assert not at.exception
    assert at.title[0].value == "QueryMate"
