"""Early client-side input validators mirroring M8 ``QueryAPIRequest`` limits.

These checks provide fast user feedback before sending HTTP requests; they never
replace authoritative backend validation in FastAPI.
"""

from collections.abc import Sequence

from frontend.api_client import QueryAPIRequest

MIN_QUESTION_LENGTH = 3
MAX_QUESTION_LENGTH = 2000
MAX_BUSINESS_CONTEXT_LENGTH = 2000
MAX_SCHEMA_NAME_LENGTH = 128
MIN_MAX_ROWS = 1
MAX_MAX_ROWS = 1000
MIN_TIMEOUT_MS = 100
MAX_TIMEOUT_MS = 30_000
MAX_ADDITIONAL_MASKED_COLUMNS = 50
MAX_COLUMN_NAME_LENGTH = 256


class ClientValidationError(ValueError):
    """Raised when user-supplied frontend query inputs fail early checks."""


def _reject_control_chars(value: str, field_name: str) -> None:
    for char in value:
        code = ord(char)
        if (code < 32 and char not in ("\t", "\n", "\r")) or code == 127:
            raise ClientValidationError(
                f"{field_name} contains unsupported control characters."
            )


def validate_question(question: str) -> str:
    """Trim and validate a natural-language question (3..2000 chars)."""
    if not isinstance(question, str):
        raise ClientValidationError("Please enter a valid text question.")
    _reject_control_chars(question, "Question")
    cleaned = question.strip()
    if not cleaned:
        raise ClientValidationError("Please enter a question before submitting.")
    if len(cleaned) < MIN_QUESTION_LENGTH:
        raise ClientValidationError(
            f"Question must be at least {MIN_QUESTION_LENGTH} characters long."
        )
    if len(cleaned) > MAX_QUESTION_LENGTH:
        raise ClientValidationError(
            f"Question must not exceed {MAX_QUESTION_LENGTH} characters."
        )
    if not any(char.isalnum() for char in cleaned):
        raise ClientValidationError(
            "Question must include letters or numbers."
        )
    return cleaned


def validate_business_context(business_context: str | None) -> str | None:
    """Trim optional business context (blank -> None, max 2000 chars)."""
    if business_context is None:
        return None
    if not isinstance(business_context, str):
        raise ClientValidationError("Business context must be text.")
    _reject_control_chars(business_context, "Business context")
    cleaned = business_context.strip()
    if not cleaned:
        return None
    if len(cleaned) > MAX_BUSINESS_CONTEXT_LENGTH:
        raise ClientValidationError(
            f"Business context must not exceed {MAX_BUSINESS_CONTEXT_LENGTH} characters."
        )
    return cleaned


def validate_schema_name(schema_name: str | None) -> str | None:
    """Trim optional schema name (blank -> None, max 128 chars)."""
    if schema_name is None:
        return None
    if not isinstance(schema_name, str):
        raise ClientValidationError("Schema name must be text.")
    for char in schema_name:
        if ord(char) < 32 or ord(char) == 127:
            raise ClientValidationError(
                "Schema name contains unsupported control characters."
            )
    cleaned = schema_name.strip()
    if not cleaned:
        return None
    if len(cleaned) > MAX_SCHEMA_NAME_LENGTH:
        raise ClientValidationError(
            f"Schema name must not exceed {MAX_SCHEMA_NAME_LENGTH} characters."
        )
    return cleaned


def validate_max_rows(max_rows: int | None) -> int | None:
    """Validate optional row cap (1..1000)."""
    if max_rows is None:
        return None
    if isinstance(max_rows, bool) or not isinstance(max_rows, int):
        raise ClientValidationError("Max rows must be a whole number.")
    if max_rows < MIN_MAX_ROWS or max_rows > MAX_MAX_ROWS:
        raise ClientValidationError(
            f"Max rows must be between {MIN_MAX_ROWS} and {MAX_MAX_ROWS}."
        )
    return max_rows


def validate_timeout_ms(timeout_ms: int | None) -> int | None:
    """Validate optional query timeout in milliseconds (100..30000)."""
    if timeout_ms is None:
        return None
    if isinstance(timeout_ms, bool) or not isinstance(timeout_ms, int):
        raise ClientValidationError("Timeout (ms) must be a whole number.")
    if timeout_ms < MIN_TIMEOUT_MS or timeout_ms > MAX_TIMEOUT_MS:
        raise ClientValidationError(
            f"Timeout (ms) must be between {MIN_TIMEOUT_MS} and {MAX_TIMEOUT_MS}."
        )
    return timeout_ms


def validate_additional_masked_columns(
    columns: Sequence[str] | str | None,
) -> tuple[str, ...]:
    """Parse, trim, deduplicate, and bound optional masked column names (<=50)."""
    if columns is None:
        return ()
    if isinstance(columns, str):
        raw_items = columns.split(",")
    elif isinstance(columns, Sequence):
        raw_items = list(columns)
    else:
        raise ClientValidationError(
            "Additional masked columns must be comma-separated text or a list."
        )

    deduped: list[str] = []
    for item in raw_items:
        if not isinstance(item, str):
            raise ClientValidationError("Masked column names must be text.")
        _reject_control_chars(item, "Masked column name")
        cleaned = item.strip()
        if not cleaned:
            continue
        if len(cleaned) > MAX_COLUMN_NAME_LENGTH:
            raise ClientValidationError(
                f"Masked column name must not exceed {MAX_COLUMN_NAME_LENGTH} characters."
            )
        if cleaned not in deduped:
            deduped.append(cleaned)

    if len(deduped) > MAX_ADDITIONAL_MASKED_COLUMNS:
        raise ClientValidationError(
            "Additional masked columns must not exceed "
            f"{MAX_ADDITIONAL_MASKED_COLUMNS} entries."
        )
    return tuple(deduped)


def build_query_request(
    *,
    question: str,
    business_context: str | None = None,
    schema_name: str | None = None,
    force_schema_refresh: bool = False,
    max_rows: int | None = None,
    timeout_ms: int | None = None,
    include_explanation: bool = True,
    additional_masked_columns: Sequence[str] | str | None = None,
) -> QueryAPIRequest:
    """Validate UI inputs and build a strict ``QueryAPIRequest`` DTO."""
    return QueryAPIRequest(
        question=validate_question(question),
        business_context=validate_business_context(business_context),
        schema_name=validate_schema_name(schema_name),
        force_schema_refresh=bool(force_schema_refresh),
        max_rows=validate_max_rows(max_rows),
        timeout_ms=validate_timeout_ms(timeout_ms),
        include_explanation=bool(include_explanation),
        additional_masked_columns=validate_additional_masked_columns(
            additional_masked_columns
        ),
    )
