"""AI explanation, conversational outcome, and safe error-display components."""

import streamlit as st

from frontend.api_client import (
    FrontendAPIError,
    QueryAPIResponse,
    ResultExplanation,
)
from frontend.formatting import format_api_error_message


def render_explanation_panel(explanation: ResultExplanation | None) -> None:
    """Render all four explanation states safely without dynamic HTML."""
    st.subheader("AI Explanation")
    if explanation is None:
        st.info("No explanation was provided for this query.")
        return

    if explanation.status == "explained":
        if explanation.summary:
            st.write(explanation.summary)
        if explanation.key_observations:
            st.caption("Key observations")
            for obs in explanation.key_observations:
                st.text(f"• {obs}")
        if explanation.was_truncated_for_llm:
            st.warning(
                f"Explanation is based on a sample of {explanation.rows_provided_to_llm} "
                "returned row(s), not necessarily the entire dataset."
            )
        if explanation.masked_columns:
            st.caption(
                "Masked before explanation: " + ", ".join(explanation.masked_columns)
            )
        return

    if explanation.status == "empty_result":
        st.info(
            explanation.summary
            or "The query executed successfully and returned no matching rows."
        )
        return

    if explanation.status == "skipped":
        st.info("AI explanation was skipped for this query.")
        return

    # status == "unavailable" — query results above remain preserved and visible.
    st.warning(
        "Query results were retrieved successfully, but the AI explanation "
        "is temporarily unavailable."
    )


def render_conversational_notice(notice: QueryAPIResponse) -> None:
    """Render ambiguous, unsupported, or insufficient_schema outcomes clearly."""
    if notice.status == "ambiguous":
        st.info("More detail is needed to answer your question.")
        if notice.clarification_question:
            st.write(f"**Clarification needed:** {notice.clarification_question}")
        if notice.explanation_note:
            st.caption(notice.explanation_note)
        return

    if notice.status == "unsupported":
        st.warning("This request is not supported.")
        if notice.explanation_note:
            st.write(notice.explanation_note)
        return

    # insufficient_schema
    st.warning("The available database schema does not contain enough information.")
    if notice.explanation_note:
        st.write(notice.explanation_note)


def render_error_banner(error: FrontendAPIError) -> None:
    """Render sanitized API/transport errors with safe issues and request ID."""
    st.error(format_api_error_message(error))
    if error.issues:
        with st.expander("Validation details", expanded=False):
            for issue in error.issues:
                st.text(f"• [{issue.severity}] {issue.code}: {issue.message}")
