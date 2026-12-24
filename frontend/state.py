"""Pure session-state schema and helpers for the QueryMate Streamlit frontend.

Keeps state transitions independently testable without importing Streamlit or
``backend.*``. Never stores database credentials, API keys, or full result
tables in query history.
"""

from collections.abc import MutableMapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal

from frontend.api_client import (
    FrontendAPIError,
    HealthAPIResponse,
    QueryAPIResponse,
    SchemaAPIResponse,
)

HealthDisplayState = Literal["ok", "degraded", "unavailable", "offline"]

STATE_CURRENT_QUESTION = "current_question"
STATE_PENDING_QUESTION = "pending_question"
STATE_IS_SUBMITTING = "is_submitting"
STATE_INITIAL_LOAD_DONE = "initial_load_done"
STATE_HEALTH_STATUS = "health_status"
STATE_SCHEMA_DATA = "schema_data"
STATE_SCHEMA_ERROR = "schema_error"
STATE_SCHEMA_NAME_INPUT = "schema_name_input"
STATE_ACTIVE_RESULT = "active_result"
STATE_ACTIVE_RESULT_IS_PREVIOUS = "active_result_is_previous"
STATE_LATEST_NOTICE = "latest_notice"
STATE_LATEST_ERROR = "latest_error"
STATE_QUERY_HISTORY = "query_history"
STATE_LAST_HISTORY_KEY = "last_history_key"


@dataclass(frozen=True)
class HealthStateSnapshot:
    """Redacted backend/database/LLM readiness summary stored in session state."""

    status: HealthDisplayState
    database_status: str
    database_name: str | None = None
    llm_model: str | None = None
    llm_configured: bool = False
    error_message: str | None = None
    checked_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass(frozen=True)
class HistoryEntry:
    """Lightweight query history entry (never stores result rows or secrets)."""

    question: str
    status: str
    request_id: str | None
    row_count: int | None
    duration_ms: float | None
    created_at: datetime


def initialize_state(state: MutableMapping[str, Any]) -> None:
    """Initialize all QueryMate session-state keys if absent."""
    defaults: dict[str, Any] = {
        STATE_CURRENT_QUESTION: "",
        STATE_PENDING_QUESTION: None,
        STATE_IS_SUBMITTING: False,
        STATE_INITIAL_LOAD_DONE: False,
        STATE_HEALTH_STATUS: None,
        STATE_SCHEMA_DATA: None,
        STATE_SCHEMA_ERROR: None,
        STATE_SCHEMA_NAME_INPUT: "",
        STATE_ACTIVE_RESULT: None,
        STATE_ACTIVE_RESULT_IS_PREVIOUS: False,
        STATE_LATEST_NOTICE: None,
        STATE_LATEST_ERROR: None,
        STATE_QUERY_HISTORY: [],
        STATE_LAST_HISTORY_KEY: None,
    }
    for key, value in defaults.items():
        if key not in state:
            state[key] = value


def set_pending_question(state: MutableMapping[str, Any], question: str) -> None:
    """Stage a question update to apply safely before the text widget renders."""
    state[STATE_PENDING_QUESTION] = question


def consume_pending_question(state: MutableMapping[str, Any]) -> None:
    """Apply any staged question text into ``current_question`` before rendering."""
    pending = state.get(STATE_PENDING_QUESTION)
    if isinstance(pending, str):
        state[STATE_CURRENT_QUESTION] = pending
        state[STATE_PENDING_QUESTION] = None


def set_health_response(
    state: MutableMapping[str, Any], response: HealthAPIResponse
) -> None:
    """Store redacted readiness status from ``GET /health``."""
    state[STATE_HEALTH_STATUS] = HealthStateSnapshot(
        status=response.status,
        database_status=response.database.status,
        database_name=response.database.database,
        llm_model=response.llm.model,
        llm_configured=response.llm.api_key_configured,
        error_message=response.database.error,
        checked_at=response.timestamp,
    )


def set_health_error(
    state: MutableMapping[str, Any], error: FrontendAPIError
) -> None:
    """Store safe offline/unreachable status when ``GET /health`` fails."""
    state[STATE_HEALTH_STATUS] = HealthStateSnapshot(
        status="offline",
        database_status="unavailable",
        database_name=None,
        llm_model=None,
        llm_configured=False,
        error_message=error.message,
        checked_at=datetime.now(timezone.utc),
    )


def set_schema_response(
    state: MutableMapping[str, Any], schema: SchemaAPIResponse
) -> None:
    """Store freshly fetched schema metadata and clear any prior schema error."""
    state[STATE_SCHEMA_DATA] = schema
    state[STATE_SCHEMA_ERROR] = None


def set_schema_error(
    state: MutableMapping[str, Any], error: FrontendAPIError
) -> None:
    """Record a schema fetch failure while retaining any previously loaded schema."""
    state[STATE_SCHEMA_ERROR] = error


def begin_submission(state: MutableMapping[str, Any]) -> bool:
    """Acquire the in-flight query flag; returns False if already submitting."""
    if state.get(STATE_IS_SUBMITTING):
        return False
    state[STATE_IS_SUBMITTING] = True
    return True


def finish_submission(state: MutableMapping[str, Any]) -> None:
    """Release the in-flight query flag."""
    state[STATE_IS_SUBMITTING] = False


def record_history_entry(
    state: MutableMapping[str, Any],
    entry: HistoryEntry,
    *,
    max_items: int,
) -> None:
    """Prepend a lightweight history item, deduplicating repeated request IDs."""
    bounded_max = max(1, max_items)
    dedupe_key = (
        f"{entry.request_id}|{entry.status}"
        if entry.request_id
        else None
    )
    if dedupe_key is not None and state.get(STATE_LAST_HISTORY_KEY) == dedupe_key:
        return

    existing: list[HistoryEntry] = list(state.get(STATE_QUERY_HISTORY) or [])
    existing.insert(0, entry)
    state[STATE_QUERY_HISTORY] = existing[:bounded_max]
    if dedupe_key is not None:
        state[STATE_LAST_HISTORY_KEY] = dedupe_key


def apply_query_response(
    state: MutableMapping[str, Any],
    response: QueryAPIResponse,
    *,
    max_history_items: int,
) -> None:
    """Apply a successful or conversational ``QueryAPIResponse`` to session state.

    Preserves ``active_result`` on ``ambiguous``, ``unsupported``, and
    ``insufficient_schema`` outcomes.
    """
    row_count: int | None = None
    duration_ms: float | None = None

    if response.status in ("succeeded", "empty"):
        state[STATE_ACTIVE_RESULT] = response
        state[STATE_ACTIVE_RESULT_IS_PREVIOUS] = False
        state[STATE_LATEST_NOTICE] = None
        state[STATE_LATEST_ERROR] = None
        if response.execution is not None:
            row_count = response.execution.metadata.row_count
            duration_ms = response.execution.metadata.duration_ms
    else:
        state[STATE_LATEST_NOTICE] = response
        state[STATE_LATEST_ERROR] = None
        state[STATE_ACTIVE_RESULT_IS_PREVIOUS] = (
            state.get(STATE_ACTIVE_RESULT) is not None
        )

    record_history_entry(
        state,
        HistoryEntry(
            question=response.question,
            status=response.status,
            request_id=response.request_id,
            row_count=row_count,
            duration_ms=duration_ms,
            created_at=datetime.now(timezone.utc),
        ),
        max_items=max_history_items,
    )


def apply_query_error(
    state: MutableMapping[str, Any],
    error: FrontendAPIError,
    *,
    question: str,
    max_history_items: int,
) -> None:
    """Record a failed query request while preserving any prior ``active_result``."""
    state[STATE_LATEST_ERROR] = error
    state[STATE_LATEST_NOTICE] = None
    state[STATE_ACTIVE_RESULT_IS_PREVIOUS] = (
        state.get(STATE_ACTIVE_RESULT) is not None
    )
    record_history_entry(
        state,
        HistoryEntry(
            question=question.strip() or question,
            status=error.code.lower(),
            request_id=error.request_id,
            row_count=None,
            duration_ms=None,
            created_at=datetime.now(timezone.utc),
        ),
        max_items=max_history_items,
    )
