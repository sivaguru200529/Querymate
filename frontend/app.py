"""Streamlit frontend application entry point for QueryMate (M9 Stage 3).

Communicates exclusively with the FastAPI backend over HTTP via
``frontend.api_client.QueryMateAPIClient``. Zero imports from ``backend.*``.
"""

from collections.abc import Callable

import streamlit as st

from frontend.api_client import FrontendAPIError, QueryMateAPIClient
from frontend.components.explanation_panel import (
    render_conversational_notice,
    render_error_banner,
    render_explanation_panel,
)
from frontend.components.header import render_header
from frontend.components.query_form import render_query_form
from frontend.components.results_panel import render_results_panel
from frontend.components.schema_panel import render_schema_panel
from frontend.components.sql_panel import render_sql_panel
from frontend.config import FrontendConfigError, FrontendSettings, load_frontend_settings
from frontend.state import (
    STATE_ACTIVE_RESULT,
    STATE_ACTIVE_RESULT_IS_PREVIOUS,
    STATE_HEALTH_STATUS,
    STATE_INITIAL_LOAD_DONE,
    STATE_IS_SUBMITTING,
    STATE_LATEST_ERROR,
    STATE_LATEST_NOTICE,
    STATE_QUERY_HISTORY,
    STATE_SCHEMA_DATA,
    STATE_SCHEMA_ERROR,
    STATE_SCHEMA_NAME_INPUT,
    apply_query_error,
    apply_query_response,
    begin_submission,
    finish_submission,
    initialize_state,
    set_health_error,
    set_health_response,
    set_pending_question,
    set_schema_error,
    set_schema_response,
)
from frontend.styles.theme import apply_theme
from frontend.validators import ClientValidationError, build_query_request


ClientFactory = Callable[[FrontendSettings], QueryMateAPIClient]


def _fetch_health(settings: FrontendSettings, client_factory: ClientFactory) -> None:
    try:
        with client_factory(settings) as client:
            health = client.get_health()
        set_health_response(st.session_state, health)
    except FrontendAPIError as exc:
        set_health_error(st.session_state, exc)


def _fetch_schema(
    settings: FrontendSettings,
    client_factory: ClientFactory,
    *,
    refresh: bool = False,
) -> None:
    raw_schema = st.session_state.get(STATE_SCHEMA_NAME_INPUT)
    schema_name = (
        raw_schema.strip()
        if isinstance(raw_schema, str) and raw_schema.strip()
        else None
    )
    try:
        with client_factory(settings) as client:
            schema = client.get_schema(schema_name=schema_name, refresh=refresh)
        set_schema_response(st.session_state, schema)
    except FrontendAPIError as exc:
        set_schema_error(st.session_state, exc)


def _process_submission(
    settings: FrontendSettings,
    client_factory: ClientFactory,
    submission: object,
) -> None:
    from frontend.components.query_form import QueryFormSubmission

    if not isinstance(submission, QueryFormSubmission):
        return

    raw_schema = st.session_state.get(STATE_SCHEMA_NAME_INPUT)
    schema_name = (
        raw_schema.strip()
        if isinstance(raw_schema, str) and raw_schema.strip()
        else None
    )

    try:
        request_dto = build_query_request(
            question=submission.question,
            business_context=submission.business_context,
            schema_name=schema_name,
            force_schema_refresh=submission.force_schema_refresh,
            max_rows=submission.max_rows,
            timeout_ms=submission.timeout_ms,
            include_explanation=submission.include_explanation,
            additional_masked_columns=submission.additional_masked_columns,
        )
    except ClientValidationError as exc:
        st.warning(str(exc))
        return

    if not begin_submission(st.session_state):
        return

    try:
        with st.spinner("Generating, validating, and running your query..."):
            with client_factory(settings) as client:
                response = client.run_query(request_dto)
        apply_query_response(
            st.session_state,
            response,
            max_history_items=settings.history_max_items,
        )
    except FrontendAPIError as exc:
        apply_query_error(
            st.session_state,
            exc,
            question=request_dto.question,
            max_history_items=settings.history_max_items,
        )
    finally:
        finish_submission(st.session_state)


def main(
    *,
    settings_override: FrontendSettings | None = None,
    client_factory: ClientFactory | None = None,
) -> None:
    """Render the QueryMate Streamlit workspace."""
    st.set_page_config(
        page_title="QueryMate",
        page_icon="🔍",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    apply_theme()

    if settings_override is not None:
        settings = settings_override
    else:
        try:
            settings = load_frontend_settings()
        except FrontendConfigError as exc:
            st.error(str(exc))
            st.stop()
            return

    active_factory: ClientFactory = client_factory or QueryMateAPIClient
    initialize_state(st.session_state)

    # Fetch readiness and schema metadata once per session (not on every rerun).
    if not st.session_state[STATE_INITIAL_LOAD_DONE]:
        _fetch_health(settings, active_factory)
        _fetch_schema(settings, active_factory, refresh=False)
        st.session_state[STATE_INITIAL_LOAD_DONE] = True

    def _on_refresh_health() -> None:
        _fetch_health(settings, active_factory)

    def _on_refresh_schema() -> None:
        _fetch_schema(settings, active_factory, refresh=True)

    def _on_select_question(selected_question: str) -> None:
        set_pending_question(st.session_state, selected_question)

    render_header(
        st.session_state[STATE_HEALTH_STATUS],
        on_refresh_health=_on_refresh_health,
    )

    render_schema_panel(
        schema_data=st.session_state[STATE_SCHEMA_DATA],
        schema_error=st.session_state[STATE_SCHEMA_ERROR],
        history=st.session_state[STATE_QUERY_HISTORY],
        on_refresh_schema=_on_refresh_schema,
        on_select_question=_on_select_question,
    )

    submission = render_query_form(
        is_submitting=bool(st.session_state[STATE_IS_SUBMITTING]),
        on_select_example=_on_select_question,
    )
    if submission is not None:
        _process_submission(settings, active_factory, submission)

    latest_error = st.session_state[STATE_LATEST_ERROR]
    if latest_error is not None:
        render_error_banner(latest_error)

    latest_notice = st.session_state[STATE_LATEST_NOTICE]
    if latest_notice is not None:
        render_conversational_notice(latest_notice)

    active_result = st.session_state[STATE_ACTIVE_RESULT]
    if active_result is not None:
        if st.session_state[STATE_ACTIVE_RESULT_IS_PREVIOUS]:
            st.caption("Showing previous successful result:")
        st.divider()
        render_sql_panel(active_result)
        render_results_panel(active_result)
        render_explanation_panel(active_result.explanation)


if __name__ == "__main__":
    main()
