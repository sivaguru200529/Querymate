"""Minimal static dark-theme CSS for QueryMate.

Security note: ``unsafe_allow_html=True`` is used strictly for the static
constant ``_STATIC_THEME_CSS`` below. No user input, SQL, database values, API
responses, or explanations are ever interpolated into HTML or CSS.
"""

import streamlit as st

_STATIC_THEME_CSS = """
<style>
    :root {
        --qm-bg: #0e1117;
        --qm-surface: #151b26;
        --qm-surface-alt: #1b2332;
        --qm-border: #273244;
        --qm-text: #e6edf3;
        --qm-muted: #9aa7b8;
        --qm-accent: #38bdf8;
        --qm-teal: #14b8a6;
    }

    .stApp {
        background-color: var(--qm-bg);
        color: var(--qm-text);
    }

    section[data-testid="stSidebar"] {
        background-color: var(--qm-surface);
        border-right: 1px solid var(--qm-border);
    }

    .block-container {
        padding-top: 1.5rem;
        padding-bottom: 2.5rem;
        max-width: 1200px;
    }

    div[data-testid="stMetric"] {
        background-color: var(--qm-surface);
        border: 1px solid var(--qm-border);
        border-radius: 10px;
        padding: 0.7rem 0.9rem;
    }

    div[data-testid="stMetricLabel"] {
        color: var(--qm-muted);
    }

    div[data-testid="stForm"] {
        background-color: var(--qm-surface);
        border: 1px solid var(--qm-border);
        border-radius: 12px;
        padding: 1.1rem 1.25rem;
    }

    div[data-testid="stExpander"] {
        background-color: var(--qm-surface-alt);
        border: 1px solid var(--qm-border);
        border-radius: 10px;
    }

    pre code {
        font-size: 0.88rem !important;
        line-height: 1.5 !important;
    }

    .stButton > button[kind="primary"],
    .stFormSubmitButton > button[kind="primary"] {
        background: linear-gradient(90deg, #0ea5e9, #14b8a6);
        border: none;
        color: #0b1220;
        font-weight: 600;
        border-radius: 8px;
    }

    .stButton > button,
    .stDownloadButton > button {
        border-radius: 8px;
        border: 1px solid var(--qm-border);
    }
</style>
"""


def apply_theme() -> None:
    """Inject static dark-theme styling once per Streamlit rerun."""
    st.markdown(_STATIC_THEME_CSS, unsafe_allow_html=True)
