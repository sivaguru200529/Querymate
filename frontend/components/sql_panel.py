"""Validated SQL display component (never renders rejected or unvalidated SQL)."""

import streamlit as st

from frontend.api_client import QueryAPIResponse


def render_sql_panel(result: QueryAPIResponse) -> None:
    """Render validated SQL, validation badges, assumptions, and warnings."""
    if result.status not in ("succeeded", "empty") or not result.sql:
        return

    st.subheader("Generated SQL")
    st.code(result.sql, language="sql")

    validation = result.validation
    if validation is not None:
        badges: list[str] = []
        if validation.is_read_only_ast:
            badges.append("Read-only AST verified")
        if validation.is_schema_validated:
            badges.append("Schema validated")
        if validation.referenced_tables:
            badges.append("Tables: " + ", ".join(validation.referenced_tables))
        if badges:
            st.caption(" · ".join(badges))

    if result.explanation_note:
        st.caption(f"Query note: {result.explanation_note}")

    if result.assumptions:
        with st.expander("Assumptions", expanded=False):
            for assumption in result.assumptions:
                st.text(f"• {assumption}")

    if result.warnings:
        for warning in result.warnings:
            st.warning(warning)
