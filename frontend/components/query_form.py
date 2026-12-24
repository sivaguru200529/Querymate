"""Natural-language query form with example prompts and advanced options."""

from collections.abc import Callable
from dataclasses import dataclass

import streamlit as st

from frontend.state import STATE_CURRENT_QUESTION, consume_pending_question
from frontend.validators import (
    MAX_BUSINESS_CONTEXT_LENGTH,
    MAX_MAX_ROWS,
    MAX_QUESTION_LENGTH,
    MAX_TIMEOUT_MS,
    MIN_MAX_ROWS,
    MIN_TIMEOUT_MS,
)

EXAMPLE_QUESTIONS: tuple[str, ...] = (
    "What is the total revenue excluding cancelled orders?",
    "Show the top 5 customers by total spending excluding cancelled orders.",
    "Which products generated the highest revenue excluding cancelled orders?",
    "Show the order count and total value grouped by order status.",
)


@dataclass(frozen=True)
class QueryFormSubmission:
    """Raw values captured from the Streamlit query form for validation."""

    question: str
    business_context: str
    max_rows: int
    timeout_ms: int
    include_explanation: bool
    force_schema_refresh: bool
    additional_masked_columns: str


def render_query_form(
    *,
    is_submitting: bool,
    on_select_example: Callable[[str], None],
) -> QueryFormSubmission | None:
    """Render example chips, question input, collapsed options, and submit button."""
    st.subheader("Ask a Question")

    example_cols = st.columns(len(EXAMPLE_QUESTIONS))
    for idx, example in enumerate(EXAMPLE_QUESTIONS):
        short_label = (
            "Total revenue",
            "Top 5 customers",
            "Top products",
            "Order statuses",
        )[idx]
        with example_cols[idx]:
            st.button(
                short_label,
                key=f"example_q_{idx}",
                help=example,
                disabled=is_submitting,
                on_click=on_select_example,
                args=(example,),
                width="stretch",
            )

    # Apply any staged question update safely before instantiating text_area.
    consume_pending_question(st.session_state)

    with st.form(key="querymate_query_form", clear_on_submit=False):
        question = st.text_area(
            "Natural-language question",
            key=STATE_CURRENT_QUESTION,
            height=110,
            max_chars=MAX_QUESTION_LENGTH,
            placeholder=(
                "e.g., Show monthly revenue and order counts excluding cancelled orders."
            ),
            help="Enter a plain-English analytics question (3 to 2,000 characters).",
        )

        with st.expander("Advanced Options", expanded=False):
            business_context = st.text_area(
                "Business context (optional)",
                key="adv_business_context",
                height=80,
                max_chars=MAX_BUSINESS_CONTEXT_LENGTH,
                placeholder=(
                    "e.g., Exclude cancelled orders from revenue calculations."
                ),
            )
            opt_col1, opt_col2 = st.columns(2)
            with opt_col1:
                max_rows = int(
                    st.number_input(
                        "Maximum rows",
                        min_value=MIN_MAX_ROWS,
                        max_value=MAX_MAX_ROWS,
                        value=100,
                        step=10,
                        key="adv_max_rows",
                    )
                )
                include_explanation = st.checkbox(
                    "Include AI explanation",
                    value=True,
                    key="adv_include_explanation",
                )
            with opt_col2:
                timeout_ms = int(
                    st.number_input(
                        "Query timeout (ms)",
                        min_value=MIN_TIMEOUT_MS,
                        max_value=MAX_TIMEOUT_MS,
                        value=5000,
                        step=500,
                        key="adv_timeout_ms",
                    )
                )
                force_schema_refresh = st.checkbox(
                    "Force schema refresh",
                    value=False,
                    key="adv_force_schema_refresh",
                )
            additional_masked_columns = st.text_input(
                "Additional masked columns (optional, comma-separated)",
                key="adv_additional_masked_columns",
                placeholder="e.g., tax_id, postal_code",
                help="email and phone are always masked automatically.",
            )

        submitted = st.form_submit_button(
            "Run Query",
            type="primary",
            disabled=is_submitting,
            width="stretch",
        )

    if not submitted:
        return None

    return QueryFormSubmission(
        question=question,
        business_context=business_context,
        max_rows=max_rows,
        timeout_ms=timeout_ms,
        include_explanation=include_explanation,
        force_schema_refresh=force_schema_refresh,
        additional_masked_columns=additional_masked_columns,
    )
