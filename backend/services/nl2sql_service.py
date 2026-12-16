"""Natural-language-to-SQL generation service for QueryMate Milestone 5."""

from collections.abc import Mapping
import json
import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from backend.config import LLMConfigError, Settings, get_settings
from backend.database import extract_secret_values
from backend.models.nl2sql import NL2SQLRequest, NL2SQLResponse, NL2SQLStatus
from backend.models.schema import DatabaseSchema
from backend.services.gemini_service import (
    GeminiService,
    LLMConfigurationError,
    sanitize_llm_error_message,
)
from backend.services.nl2sql_prompts import build_nl2sql_prompts
from backend.services.schema_introspector import SchemaIntrospector
from backend.services.schema_serializer import SchemaContextSerializer

_CODE_FENCE_RE = re.compile(
    r"^\s*```(?:json)?\s*\r?\n?(.*?)\r?\n?\s*```\s*$",
    re.DOTALL | re.IGNORECASE,
)


class NL2SQLError(RuntimeError):
    """Base exception for Milestone 5 NL-to-SQL generation failures."""


class NL2SQLInputError(NL2SQLError):
    """Raised when the caller supplies an invalid NL-to-SQL request."""


class NL2SQLResponseError(NL2SQLError):
    """Raised when the LLM output is malformed or violates the JSON contract."""


class _LLMNL2SQLPayload(BaseModel):
    """Internal validation contract for structured JSON returned by Gemini."""

    model_config = ConfigDict(extra="ignore")

    status: NL2SQLStatus
    sql: str | None = None
    explanation: str
    assumptions: tuple[str, ...] = ()
    referenced_tables: tuple[str, ...] = ()
    clarification_question: str | None = None

    @field_validator("assumptions", "referenced_tables", mode="before")
    @classmethod
    def _coerce_null_sequence(cls, value: Any) -> Any:
        if value is None:
            return ()
        return value


def _strip_json_code_fence(raw_text: str) -> str:
    """Strip a single outer markdown JSON code fence when present."""
    stripped = raw_text.strip()
    match = _CODE_FENCE_RE.match(stripped)
    if match:
        return match.group(1).strip()
    return stripped


def _parse_llm_payload(
    raw_content: str,
    *,
    secret_values: list[str] | None = None,
) -> _LLMNL2SQLPayload:
    """Parse and validate structured JSON output from Gemini safely."""
    candidate = _strip_json_code_fence(raw_content)
    try:
        parsed_obj = json.loads(candidate)
    except json.JSONDecodeError as exc:
        sanitized = sanitize_llm_error_message(exc, secret_values)
        raise NL2SQLResponseError(
            f"LLM returned malformed JSON for NL-to-SQL generation: {sanitized}"
        ) from None

    if not isinstance(parsed_obj, Mapping):
        raise NL2SQLResponseError(
            "LLM NL-to-SQL response must be a JSON object."
        )

    try:
        return _LLMNL2SQLPayload.model_validate(parsed_obj)
    except ValidationError as exc:
        sanitized = sanitize_llm_error_message(exc, secret_values)
        raise NL2SQLResponseError(
            f"LLM NL-to-SQL JSON failed contract validation: {sanitized}"
        ) from None


class NL2SQLService:
    """Orchestrates schema introspection, context serialization, and Gemini SQL generation.

    Generates candidate PostgreSQL SELECT SQL only. Never validates SQL ASTs (M6)
    and never executes generated SQL.
    """

    def __init__(
        self,
        *,
        schema_introspector: SchemaIntrospector | None = None,
        schema_serializer: SchemaContextSerializer | None = None,
        gemini_service: GeminiService | None = None,
        settings: Settings | None = None,
    ) -> None:
        self._settings = settings
        self._introspector = schema_introspector or SchemaIntrospector(settings=settings)
        self._serializer = schema_serializer or SchemaContextSerializer()
        self._gemini_service = gemini_service

    def _get_active_settings(self) -> Settings:
        return self._settings or get_settings()

    def _resolve_model_name_without_calling_llm(self) -> str:
        """Resolve configured Gemini model name without triggering any API call."""
        if self._gemini_service is not None:
            return self._gemini_service.model_name
        active_settings = self._get_active_settings()
        try:
            return active_settings.get_validated_gemini_model()
        except LLMConfigError as exc:
            raise LLMConfigurationError(sanitize_llm_error_message(exc)) from None

    def _get_or_create_gemini_service(self) -> GeminiService:
        if self._gemini_service is None:
            self._gemini_service = GeminiService(settings=self._get_active_settings())
        return self._gemini_service

    def _coerce_request(self, request: NL2SQLRequest | str) -> NL2SQLRequest:
        if isinstance(request, NL2SQLRequest):
            return request
        if isinstance(request, str):
            try:
                return NL2SQLRequest(question=request)
            except ValidationError as exc:
                raise NL2SQLInputError(sanitize_llm_error_message(exc)) from None
        raise NL2SQLInputError("request must be an NL2SQLRequest or non-empty string.")

    def _empty_schema_response(
        self,
        request: NL2SQLRequest,
        schema: DatabaseSchema,
    ) -> NL2SQLResponse:
        model_name = self._resolve_model_name_without_calling_llm()
        return NL2SQLResponse(
            status="insufficient_schema",
            question=request.question,
            generated_sql=None,
            is_validated=False,
            explanation=(
                f"No tables were discovered in schema '{schema.schema_name}' of "
                f"database '{schema.database_name}', so SQL cannot be generated."
            ),
            assumptions=(),
            referenced_tables=(),
            clarification_question=None,
            database_name=schema.database_name,
            schema_name=schema.schema_name,
            model=model_name,
            usage_metadata=None,
        )

    def generate_sql(self, request: NL2SQLRequest | str) -> NL2SQLResponse:
        """Generate a candidate PostgreSQL SELECT query (or structured refusal) via Gemini.

        Never executes the generated SQL and always returns is_validated=False.
        """
        validated_request = self._coerce_request(request)

        schema = self._introspector.introspect(
            schema_name=validated_request.schema_name,
            force_refresh=validated_request.force_schema_refresh,
        )

        if not schema.tables:
            return self._empty_schema_response(validated_request, schema)

        schema_context = self._serializer.serialize(schema)
        prompts = build_nl2sql_prompts(
            schema_context=schema_context,
            question=validated_request.question,
            business_context=validated_request.business_context,
        )

        gemini = self._get_or_create_gemini_service()
        gen_kwargs: dict[str, Any] = {}
        if validated_request.generation_options is not None:
            opts = validated_request.generation_options
            if opts.temperature is not None:
                gen_kwargs["temperature"] = opts.temperature
            if opts.max_output_tokens is not None:
                gen_kwargs["max_output_tokens"] = opts.max_output_tokens
            if opts.timeout_seconds is not None:
                gen_kwargs["timeout_seconds"] = opts.timeout_seconds

        llm_response = gemini.generate_text(
            prompts.user_prompt,
            system_instruction=prompts.system_instruction,
            **gen_kwargs,
        )

        active_settings = self._get_active_settings()
        secret_values: list[str] = extract_secret_values(settings=active_settings)
        if active_settings.google_api_key is not None:
            raw_key = active_settings.google_api_key.get_secret_value().strip()
            if raw_key and raw_key not in secret_values:
                secret_values.append(raw_key)
        gemini_secrets = getattr(gemini, "_secret_values", None)
        if isinstance(gemini_secrets, (list, tuple)):
            for secret in gemini_secrets:
                if isinstance(secret, str) and secret and secret not in secret_values:
                    secret_values.append(secret)

        payload = _parse_llm_payload(
            llm_response.content,
            secret_values=secret_values,
        )

        try:
            return NL2SQLResponse(
                status=payload.status,
                question=validated_request.question,
                generated_sql=payload.sql,
                is_validated=False,
                explanation=payload.explanation,
                assumptions=payload.assumptions,
                referenced_tables=payload.referenced_tables,
                clarification_question=payload.clarification_question,
                database_name=schema.database_name,
                schema_name=schema.schema_name,
                model=llm_response.model,
                usage_metadata=llm_response.usage_metadata,
            )
        except ValidationError as exc:
            sanitized = sanitize_llm_error_message(exc, secret_values)
            raise NL2SQLResponseError(
                f"LLM NL-to-SQL output violated response invariants: {sanitized}"
            ) from None


def generate_sql_from_question(
    request: NL2SQLRequest | str,
    *,
    schema_introspector: SchemaIntrospector | None = None,
    schema_serializer: SchemaContextSerializer | None = None,
    gemini_service: GeminiService | None = None,
    settings: Settings | None = None,
) -> NL2SQLResponse:
    """Convenience wrapper executing M5 NL-to-SQL generation without SQL execution."""
    return NL2SQLService(
        schema_introspector=schema_introspector,
        schema_serializer=schema_serializer,
        gemini_service=gemini_service,
        settings=settings,
    ).generate_sql(request)
