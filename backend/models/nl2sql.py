"""Pydantic v2 request and response models for Milestone 5 NL-to-SQL generation."""

from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.models.llm import LLMGenerationOptions, LLMUsageMetadata

NL2SQLStatus = Literal[
    "generated",
    "ambiguous",
    "unsupported",
    "insufficient_schema",
]

_MIN_QUESTION_LENGTH = 3
_MAX_QUESTION_LENGTH = 2000
_MAX_BUSINESS_CONTEXT_LENGTH = 2000
_MAX_SCHEMA_NAME_LENGTH = 128


def _reject_disallowed_control_chars(value: str, field_name: str) -> None:
    """Reject ASCII control characters except tab, newline, and carriage return."""
    for char in value:
        code = ord(char)
        if (code < 32 and char not in ("\t", "\n", "\r")) or code == 127:
            raise ValueError(f"{field_name} contains disallowed control characters.")


def _require_clean_text(value: str, field_name: str) -> str:
    """Trim whitespace, reject control chars, and require non-empty text."""
    _reject_disallowed_control_chars(value, field_name)
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field_name} must not be empty.")
    return cleaned


class _ImmutableNL2SQLModel(BaseModel):
    """Base model enforcing field immutability and rejecting unknown attributes."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class NL2SQLRequest(_ImmutableNL2SQLModel):
    """Validated natural-language question input for SQL generation."""

    question: str
    schema_name: str | None = None
    force_schema_refresh: bool = False
    business_context: str | None = None
    generation_options: LLMGenerationOptions | None = None

    @field_validator("question")
    @classmethod
    def _validate_question(cls, value: str) -> str:
        cleaned = _require_clean_text(value, "question")
        if len(cleaned) < _MIN_QUESTION_LENGTH:
            raise ValueError(
                f"question must be at least {_MIN_QUESTION_LENGTH} characters long."
            )
        if len(cleaned) > _MAX_QUESTION_LENGTH:
            raise ValueError(
                f"question must not exceed {_MAX_QUESTION_LENGTH} characters."
            )
        if not any(char.isalnum() for char in cleaned):
            raise ValueError("question must contain alphanumeric content.")
        return cleaned

    @field_validator("schema_name")
    @classmethod
    def _validate_schema_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = _require_clean_text(value, "schema_name")
        if len(cleaned) > _MAX_SCHEMA_NAME_LENGTH:
            raise ValueError(
                f"schema_name must not exceed {_MAX_SCHEMA_NAME_LENGTH} characters."
            )
        return cleaned

    @field_validator("business_context")
    @classmethod
    def _validate_business_context(cls, value: str | None) -> str | None:
        if value is None:
            return None
        _reject_disallowed_control_chars(value, "business_context")
        cleaned = value.strip()
        if not cleaned:
            return None
        if len(cleaned) > _MAX_BUSINESS_CONTEXT_LENGTH:
            raise ValueError(
                "business_context must not exceed "
                f"{_MAX_BUSINESS_CONTEXT_LENGTH} characters."
            )
        return cleaned


class NL2SQLResponse(_ImmutableNL2SQLModel):
    """Structured, unvalidated candidate SQL generation result from M5."""

    status: NL2SQLStatus
    question: str
    generated_sql: str | None = None
    is_validated: bool = False
    explanation: str
    assumptions: tuple[str, ...] = ()
    referenced_tables: tuple[str, ...] = ()
    clarification_question: str | None = None
    database_name: str
    schema_name: str
    model: str
    usage_metadata: LLMUsageMetadata | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @field_validator("question")
    @classmethod
    def _validate_question(cls, value: str) -> str:
        return _require_clean_text(value, "question")

    @field_validator("explanation")
    @classmethod
    def _validate_explanation(cls, value: str) -> str:
        return _require_clean_text(value, "explanation")

    @field_validator("database_name")
    @classmethod
    def _validate_database_name(cls, value: str) -> str:
        return _require_clean_text(value, "database_name")

    @field_validator("schema_name")
    @classmethod
    def _validate_schema_name(cls, value: str) -> str:
        return _require_clean_text(value, "schema_name")

    @field_validator("model")
    @classmethod
    def _validate_model(cls, value: str) -> str:
        return _require_clean_text(value, "model")

    @field_validator("is_validated")
    @classmethod
    def _enforce_unvalidated_in_m5(cls, value: bool) -> bool:
        if value is not False:
            raise ValueError(
                "M5 NL2SQLResponse cannot mark generated SQL as validated; "
                "SQL validation belongs to M6."
            )
        return False

    @field_validator("assumptions")
    @classmethod
    def _validate_assumptions(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(_require_clean_text(item, "assumption") for item in values)

    @field_validator("referenced_tables")
    @classmethod
    def _validate_referenced_tables(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        cleaned_tables: list[str] = []
        for item in values:
            cleaned = _require_clean_text(item, "referenced_table")
            if cleaned not in cleaned_tables:
                cleaned_tables.append(cleaned)
        return tuple(cleaned_tables)

    @field_validator("generated_sql")
    @classmethod
    def _normalize_generated_sql(cls, value: str | None) -> str | None:
        if value is None:
            return None
        _reject_disallowed_control_chars(value, "generated_sql")
        cleaned = value.strip()
        return cleaned if cleaned else None

    @field_validator("clarification_question")
    @classmethod
    def _normalize_clarification_question(cls, value: str | None) -> str | None:
        if value is None:
            return None
        _reject_disallowed_control_chars(value, "clarification_question")
        cleaned = value.strip()
        return cleaned if cleaned else None

    @model_validator(mode="after")
    def _enforce_status_invariants(self) -> "NL2SQLResponse":
        if self.status == "generated":
            if self.generated_sql is None:
                raise ValueError(
                    "generated_sql must be non-empty when status is 'generated'."
                )
        else:
            if self.generated_sql is not None:
                raise ValueError(
                    f"generated_sql must be None when status is '{self.status}'."
                )

        if self.status == "ambiguous" and not self.clarification_question:
            raise ValueError(
                "clarification_question must be non-empty when status is 'ambiguous'."
            )

        return self
