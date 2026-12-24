"""Application header and redacted readiness status component."""

from collections.abc import Callable

import streamlit as st

from frontend.state import HealthStateSnapshot


def render_header(
    health: HealthStateSnapshot | None,
    *,
    on_refresh_health: Callable[[], None],
) -> None:
    """Render QueryMate branding and safe Backend/DB/LLM status indicators.

    Never reveals hostnames, ports, credentials, or server versions.
    """
    title_col, action_col = st.columns([5, 1])
    with title_col:
        st.title("QueryMate")
        st.caption(
            "Read-only AI analytics workspace — ask questions in plain English "
            "to generate validated PostgreSQL queries, inspect results, and read explanations."
        )
    with action_col:
        st.write("")
        st.button(
            "Refresh Status",
            key="refresh_health_btn",
            on_click=on_refresh_health,
            width="stretch",
        )

    if health is None:
        st.info("Checking backend service status...")
        return

    col_api, col_db, col_llm = st.columns(3)
    with col_api:
        if health.status == "offline":
            st.metric("Backend API", "Offline")
        else:
            st.metric("Backend API", "Connected")

    with col_db:
        if health.database_status == "ok":
            db_label = health.database_name or "Ready"
            st.metric("Database", f"Online ({db_label})")
        else:
            st.metric("Database", "Unavailable")

    with col_llm:
        if health.status == "offline":
            st.metric("AI Service", "Unknown")
        elif health.llm_configured and health.llm_model and health.llm_model != "<unset>":
            st.metric("AI Service", "Ready")
        else:
            st.metric("AI Service", "Not Configured")

    if health.status == "degraded":
        st.warning(
            "The database is reachable, but AI service configuration is incomplete "
            "on the backend. Schema browsing remains available."
        )
    elif health.status in ("unavailable", "offline"):
        detail = health.error_message or "Backend or database is currently unreachable."
        st.error(f"Service unavailable: {detail}")

    st.divider()
