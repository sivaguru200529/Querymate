"""Sidebar database schema browser and lightweight recent-query history."""

from collections.abc import Callable

import pandas as pd
import streamlit as st

from frontend.api_client import FrontendAPIError, SchemaAPIResponse
from frontend.formatting import format_api_error_message
from frontend.state import (
    STATE_SCHEMA_NAME_INPUT,
    HistoryEntry,
)


def render_schema_panel(
    *,
    schema_data: SchemaAPIResponse | None,
    schema_error: FrontendAPIError | None,
    history: list[HistoryEntry],
    on_refresh_schema: Callable[[], None],
    on_select_question: Callable[[str], None],
) -> None:
    """Render sanitized schema metadata, refresh controls, and recent history."""
    with st.sidebar:
        st.subheader("Database Schema")
        st.text_input(
            "Schema name (optional)",
            key=STATE_SCHEMA_NAME_INPUT,
            max_chars=128,
            placeholder="Default schema",
            help="Leave blank to use the backend's configured schema.",
        )
        st.button(
            "Refresh Schema",
            key="refresh_schema_btn",
            on_click=on_refresh_schema,
            width="stretch",
        )

        if schema_error is not None:
            st.warning(format_api_error_message(schema_error))

        if schema_data is None:
            if schema_error is None:
                st.caption("No schema metadata loaded yet.")
        else:
            st.caption(
                f"Database: `{schema_data.database_name}` · "
                f"Schema: `{schema_data.schema_name}` · "
                f"Tables: **{schema_data.table_count}**"
            )
            if schema_data.table_count == 0:
                st.info("No tables were found in this schema.")
            else:
                for table in schema_data.tables:
                    label = f"{table.table_name} ({len(table.columns)} cols)"
                    with st.expander(label, expanded=False):
                        if table.columns:
                            col_rows = [
                                {
                                    "Column": col.name,
                                    "Type": col.data_type,
                                    "Null": "Yes" if col.nullable else "No",
                                    "Key": (
                                        "PK"
                                        if col.is_primary_key
                                        else ("UQ" if col.is_unique else "")
                                    ),
                                }
                                for col in table.columns
                            ]
                            st.dataframe(
                                pd.DataFrame(col_rows),
                                hide_index=True,
                                width="stretch",
                            )
                        if table.foreign_keys:
                            st.caption("Foreign keys:")
                            for fk in table.foreign_keys:
                                src = ", ".join(fk.constrained_columns)
                                dst = ", ".join(fk.referred_columns)
                                st.text(f"• ({src}) → {fk.referred_table}({dst})")

            if schema_data.relationships:
                with st.expander(
                    f"Relationships ({len(schema_data.relationships)})", expanded=False
                ):
                    for rel in schema_data.relationships:
                        from_cols = ", ".join(rel.from_columns)
                        to_cols = ", ".join(rel.to_columns)
                        st.text(
                            f"• {rel.from_table}({from_cols}) → "
                            f"{rel.to_table}({to_cols}) [{rel.relationship_type}]"
                        )

        st.divider()
        st.subheader("Recent Queries")
        if not history:
            st.caption("Submitted queries will appear here.")
        else:
            for idx, entry in enumerate(history):
                short_q = (
                    entry.question[:48] + "…"
                    if len(entry.question) > 48
                    else entry.question
                )
                meta_parts = [entry.status]
                if entry.row_count is not None:
                    meta_parts.append(f"{entry.row_count} rows")
                if entry.duration_ms is not None:
                    meta_parts.append(f"{entry.duration_ms:.0f} ms")
                st.button(
                    f"{short_q}",
                    key=f"history_item_{idx}",
                    help=" · ".join(meta_parts),
                    on_click=on_select_question,
                    args=(entry.question,),
                    width="stretch",
                )
                st.caption(" · ".join(meta_parts))
