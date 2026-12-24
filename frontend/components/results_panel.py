"""Tabular query results panel with metrics and safe CSV export."""

import streamlit as st

from frontend.api_client import QueryAPIResponse
from frontend.formatting import execution_to_dataframe, export_execution_csv_bytes


def render_results_panel(result: QueryAPIResponse) -> None:
    """Render execution telemetry, duplicate-safe DataFrame, and safe CSV download."""
    execution = result.execution
    if execution is None:
        return

    meta = execution.metadata
    st.subheader("Query Results")

    m_col1, m_col2, m_col3, m_col4 = st.columns(4)
    with m_col1:
        st.metric("Rows Returned", str(meta.row_count))
    with m_col2:
        st.metric("Execution Time", f"{meta.duration_ms:.1f} ms")
    with m_col3:
        st.metric("Read-Only", "Enforced" if meta.read_only_enforced else "No")
    with m_col4:
        st.metric("Truncated", "Yes" if meta.truncated else "No")

    if meta.truncated:
        st.warning(
            f"Results were capped at {meta.max_rows} row(s). "
            "Increase 'Maximum rows' under Advanced Options if needed."
        )

    if execution.masked_columns:
        masked_list = ", ".join(execution.masked_columns)
        st.info(
            f"Privacy masking applied to column(s): {masked_list} (shown as [REDACTED])."
        )

    df = execution_to_dataframe(execution)
    if result.status == "empty" or meta.row_count == 0:
        st.info("The query executed successfully and returned no matching rows.")
        if len(df.columns) > 0:
            st.caption("Columns: " + ", ".join(df.columns))
        return

    st.dataframe(
        df,
        height=420,
        hide_index=True,
        width="stretch",
    )

    csv_bytes = export_execution_csv_bytes(execution)
    st.download_button(
        label="Download CSV (masked)",
        data=csv_bytes,
        file_name=f"querymate_{result.request_id}.csv",
        mime="text/csv",
        key=f"download_csv_{result.request_id}",
    )
    st.caption(f"Request ID: `{result.request_id}`")
