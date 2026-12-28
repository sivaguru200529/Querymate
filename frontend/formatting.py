"""Result formatting, duplicate-column handling, safe CSV export, and error text.

Never imports ``backend.*``, never unmasks PII, and never mutates source DTOs.
"""

from collections.abc import Sequence
import csv
import io
import json
from typing import Any

import pandas as pd

from frontend.api_client import APIExecutionPayload, FrontendAPIError

_DANGEROUS_CSV_PREFIXES: tuple[str, ...] = ("=", "+", "-", "@", "\t", "\r")

_FRIENDLY_ERROR_MESSAGES: dict[str, str] = {
    "INVALID_REQUEST": "Please review your query inputs and try again.",
    "INVALID_INPUT": "The submitted request could not be accepted as written.",
    "UNAUTHORIZED": (
        "Authentication is required to access the QueryMate backend API."
    ),
    "PAYLOAD_TOO_LARGE": (
        "The request payload is too large. Please shorten your question or context and try again."
    ),
    "RATE_LIMITED": (
        "Too many requests were sent in a short time. Please wait briefly and try again."
    ),
    "SQL_VALIDATION_FAILED": (
        "The generated query did not pass read-only safety and schema checks, "
        "so it was not executed."
    ),
    "EXECUTION_REJECTED": (
        "The query was rejected by security controls before execution."
    ),
    "EXECUTOR_BUSY": (
        "The query engine is currently busy handling other requests. "
        "Please retry in a moment."
    ),
    "QUERY_TIMEOUT": (
        "The query exceeded the execution time limit and was stopped safely."
    ),
    "LLM_RATE_LIMITED": (
        "The AI service rate limit was reached. Please wait briefly and try again."
    ),
    "LLM_TIMEOUT": (
        "The AI service took too long to respond. Please try again."
    ),
    "LLM_UNAVAILABLE": (
        "The AI service is currently unavailable or not configured on the backend."
    ),
    "LLM_UPSTREAM_ERROR": (
        "The AI service returned an unavailable or unexpected response. "
        "Please try again."
    ),
    "DATABASE_UNAVAILABLE": (
        "The database service is currently unavailable. Please verify connectivity."
    ),
    "EXECUTION_FAILED": (
        "The database query could not be completed safely."
    ),
    "INTERNAL_SERVER_ERROR": (
        "An unexpected server error occurred while processing your request."
    ),
    "CLIENT_TIMEOUT": (
        "The request timed out while waiting for the QueryMate backend API."
    ),
    "CONNECTION_ERROR": (
        "Unable to connect to the QueryMate backend API. "
        "Ensure FastAPI is running and reachable."
    ),
    "MALFORMED_RESPONSE": (
        "Received an unreadable response from the QueryMate backend API."
    ),
    "UNEXPECTED_RESPONSE_FORMAT": (
        "Received an unexpected response structure from the QueryMate backend API."
    ),
    "UNEXPECTED_ERROR": (
        "An unexpected error occurred while communicating with the backend API."
    ),
}


def disambiguate_column_names(columns: Sequence[str]) -> list[str]:
    """Return unique display column names while preserving positional order.

    Example: ``["email", "phone", "email"]`` -> ``["email", "phone", "email (2)"]``.
    Avoids collisions if a suffixed name like ``"email (2)"`` already exists.
    """
    used: set[str] = set()
    counts: dict[str, int] = {}
    unique_names: list[str] = []

    for raw_name in columns:
        base_name = raw_name if raw_name else "column"
        count = counts.get(base_name, 0) + 1
        counts[base_name] = count

        if count == 1 and base_name not in used:
            candidate = base_name
        else:
            suffix = max(count, 2)
            candidate = f"{base_name} ({suffix})"
            while candidate in used:
                suffix += 1
                candidate = f"{base_name} ({suffix})"

        used.add(candidate)
        unique_names.append(candidate)

    return unique_names


def _safe_display_cell(value: Any) -> Any:
    """Preserve exact strings (including Decimal strings) and stringify containers."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (dict, list, tuple)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def execution_to_dataframe(execution: APIExecutionPayload) -> pd.DataFrame:
    """Convert an ``APIExecutionPayload`` to a pandas DataFrame safely.

    - Handles empty results and nullable values cleanly.
    - Disambiguates duplicate column names for pandas/PyArrow compatibility.
    - Preserves ``Decimal`` values serialized as strings without float conversion.
    - Does not mutate ``execution``.
    """
    raw_names = [col.name for col in execution.columns]
    if not raw_names and execution.rows:
        raw_names = [f"column_{idx + 1}" for idx in range(len(execution.rows[0]))]

    display_columns = disambiguate_column_names(raw_names)
    if not execution.rows:
        return pd.DataFrame(columns=display_columns)

    display_rows = [
        [_safe_display_cell(cell) for cell in row]
        for row in execution.rows
    ]
    return pd.DataFrame(display_rows, columns=display_columns)


def sanitize_csv_cell(value: Any) -> str:
    """Neutralize spreadsheet formula injection while preserving safe values."""
    if value is None:
        return ""
    text_value = (
        json.dumps(value, ensure_ascii=False)
        if isinstance(value, (dict, list, tuple))
        else str(value)
    )
    if text_value and (
        text_value.startswith(_DANGEROUS_CSV_PREFIXES)
        or text_value.lstrip(" ").startswith(_DANGEROUS_CSV_PREFIXES)
    ):
        return f"'{text_value}"
    return text_value


def format_execution_csv(execution: APIExecutionPayload) -> str:
    """Serialize already PII-masked execution rows into formula-safe UTF-8 CSV."""
    df = execution_to_dataframe(execution)
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow([sanitize_csv_cell(col) for col in df.columns])
    for row in execution.rows:
        writer.writerow([sanitize_csv_cell(cell) for cell in row])
    return buffer.getvalue()


def export_execution_csv_bytes(execution: APIExecutionPayload) -> bytes:
    """Return UTF-8 encoded bytes for safe CSV download."""
    return format_execution_csv(execution).encode("utf-8")


def format_api_error_message(error: FrontendAPIError) -> str:
    """Return a concise, safe user-facing message for a ``FrontendAPIError``.

    Never exposes stack traces, credentials, connection strings, raw rejected
    SQL, or internal transport exception details.
    """
    base_message = _FRIENDLY_ERROR_MESSAGES.get(
        error.code,
        "The request could not be completed. Please try again.",
    )
    if error.request_id:
        return f"{base_message} (Reference ID: {error.request_id})"
    return base_message
