"""Pydantic v2 domain models for Gemini LLM configuration and responses."""

from datetime import datetime, timezone

from pydantic import BaseModel, ConfigDict, Field, field_validator


class _ImmutableLLMModel(BaseModel):
    """Base model enforcing field immutability and rejecting unknown attributes."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class LLMUsageMetadata(_ImmutableLLMModel):
    """Token accounting metadata returned by a Gemini invocation when available."""

    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    total_tokens: int | None = Field(default=None, ge=0)


class LLMGenerationOptions(_ImmutableLLMModel):
    """Optional per-call generation overrides bounded to safe runtime ranges."""

    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    max_output_tokens: int | None = Field(default=None, ge=1, le=65536)
    timeout_seconds: float | None = Field(default=None, gt=0.0, le=300.0)


class LLMResponse(_ImmutableLLMModel):
    """Typed, immutable response payload produced by the Gemini service."""

    content: str
    model: str
    finish_reason: str | None = None
    usage_metadata: LLMUsageMetadata | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @field_validator("content")
    @classmethod
    def _validate_non_empty_content(cls, value: str) -> str:
        if not value or not value.strip():
            raise ValueError("LLM response content must not be empty.")
        return value

    @field_validator("model")
    @classmethod
    def _validate_model(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("model must not be empty.")
        return cleaned
