"""Reusable Google Gemini LLM service wrapping LangChain ChatGoogleGenerativeAI."""

from collections.abc import Mapping, Sequence
import json
import re
from typing import Any

from google.genai.errors import APIError, ClientError, ServerError, UnknownApiResponseError
import httpx
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_google_genai.chat_models import (
    ChatGoogleGenerativeAIError,
    GoogleAPIError,
    GoogleAuthenticationError,
    GoogleConnectionError,
    GoogleContextOverflowError,
    GoogleInvalidRequestError,
    GoogleModelNotFoundError,
    GooglePermissionDeniedError,
    GoogleRateLimitError,
    GoogleTimeoutError,
)
from pydantic import ValidationError

from backend.config import LLMConfigError, Settings, get_settings
from backend.database import sanitize_error_message
from backend.models.llm import LLMGenerationOptions, LLMResponse, LLMUsageMetadata

try:
    import httpx2
except ImportError:  # pragma: no cover
    httpx2 = None  # type: ignore[assignment]

_HTTPX_TIMEOUT_EXCEPTIONS: tuple[type[BaseException], ...] = tuple(
    cls
    for cls in (
        getattr(httpx, "TimeoutException", None),
        getattr(httpx2, "TimeoutException", None) if httpx2 is not None else None,
    )
    if isinstance(cls, type)
)

_HTTPX_REQUEST_EXCEPTIONS: tuple[type[BaseException], ...] = tuple(
    cls
    for cls in (
        getattr(httpx, "RequestError", None),
        getattr(httpx2, "RequestError", None) if httpx2 is not None else None,
    )
    if isinstance(cls, type)
)

_GOOGLE_API_KEY_RE = re.compile(r"AIza[0-9A-Za-z_-]{10,}")
_KEY_HEADER_OR_PARAM_RE = re.compile(
    r"([?&](?:key|api_key)=)([^\s&'\"]+)"
    r"|(\b(?:x-goog-api-key|api_key)\s*[:=]\s*)(?:'[^']*'|\"[^\"]*\"|[^\s,;]+)",
    re.IGNORECASE,
)


class LLMServiceError(RuntimeError):
    """Base exception for safe, credential-scrubbed Gemini LLM service failures."""


class LLMConfigurationError(LLMServiceError):
    """Raised when Gemini configuration or model selection is missing or invalid."""


class LLMAuthenticationError(LLMServiceError):
    """Raised when Gemini authentication or API-key authorization fails."""


class LLMRateLimitError(LLMServiceError):
    """Raised when Gemini API rate limits or quotas are exceeded."""


class LLMTimeoutError(LLMServiceError):
    """Raised when a Gemini API request exceeds its configured timeout."""


class LLMInvalidRequestError(LLMServiceError):
    """Raised when a prompt, message list, or generation option is rejected."""


class LLMProviderError(LLMServiceError):
    """Raised when the Gemini provider or transport layer fails."""


class LLMResponseError(LLMServiceError):
    """Raised when Gemini returns an empty or malformed response."""


def sanitize_llm_error_message(
    error: Exception,
    secret_values: Sequence[str] | None = None,
) -> str:
    """Scrub API keys, header/query secrets, and URLs from LLM exception messages."""
    secrets = [s for s in (secret_values or ()) if s]
    message = sanitize_error_message(error, secrets)
    message = _GOOGLE_API_KEY_RE.sub("***", message)
    message = _KEY_HEADER_OR_PARAM_RE.sub(
        lambda match: f"{match.group(1) or match.group(3)}***",
        message,
    )
    return message


def _extract_response_text(response: Any) -> str:
    """Normalize string or content-block Gemini responses into non-empty text."""
    if response is None or not hasattr(response, "content"):
        raise LLMResponseError("Gemini API returned a malformed response without content.")

    content = response.content
    if isinstance(content, str):
        text_value = content
    elif isinstance(content, Sequence) and not isinstance(content, (bytes, bytearray)):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, Mapping):
                block_type = block.get("type")
                block_text = block.get("text")
                if block_type in (None, "text") and isinstance(block_text, str):
                    parts.append(block_text)
        text_value = "".join(parts)
    else:
        raise LLMResponseError("Gemini API returned an unsupported response content format.")

    if not text_value or not text_value.strip():
        raise LLMResponseError("Gemini API returned an empty or malformed response.")

    return text_value


def _extract_usage_metadata(response: Any) -> LLMUsageMetadata | None:
    """Extract normalized token accounting metadata when present on AIMessage."""
    raw_usage = getattr(response, "usage_metadata", None)
    if not isinstance(raw_usage, Mapping):
        return None
    try:
        return LLMUsageMetadata(
            input_tokens=raw_usage.get("input_tokens"),
            output_tokens=raw_usage.get("output_tokens"),
            total_tokens=raw_usage.get("total_tokens"),
        )
    except ValidationError:
        return None


def _extract_finish_reason(response: Any) -> str | None:
    """Extract normalized finish reason from AIMessage.response_metadata if available."""
    raw_meta = getattr(response, "response_metadata", None)
    if not isinstance(raw_meta, Mapping):
        return None
    reason = raw_meta.get("finish_reason") or raw_meta.get("normalized_finish_reason")
    return str(reason) if isinstance(reason, str) and reason.strip() else None


def _is_invalid_api_key_error(exc: Exception) -> bool:
    """Return True only when Google reports an invalid API key via HTTP 400."""
    details_obj = getattr(exc, "details", None)
    if isinstance(details_obj, Mapping):
        error_obj = details_obj.get("error")
        if isinstance(error_obj, Mapping):
            raw_details = error_obj.get("details")
            if isinstance(raw_details, Sequence) and not isinstance(
                raw_details, (str, bytes)
            ):
                for item in raw_details:
                    if (
                        isinstance(item, Mapping)
                        and item.get("reason") == "API_KEY_INVALID"
                    ):
                        return True
            err_msg = error_obj.get("message")
            if isinstance(err_msg, str) and "api key not valid" in err_msg.lower():
                return True

    text = str(exc).lower()
    return "api_key_invalid" in text or "api key not valid" in text


def _map_llm_exception(
    exc: Exception,
    *,
    timeout_seconds: float,
    secret_values: Sequence[str] | None = None,
) -> LLMServiceError:
    """Map LangChain, google-genai, and transport errors to safe typed LLMServiceError."""
    if isinstance(exc, LLMServiceError):
        return exc

    if isinstance(exc, LLMConfigError):
        return LLMConfigurationError(sanitize_llm_error_message(exc, secret_values))

    if isinstance(exc, (GoogleAuthenticationError, GooglePermissionDeniedError)):
        return LLMAuthenticationError(
            "Gemini API authentication or permission check failed. "
            "Verify GOOGLE_API_KEY in your local .env file."
        )

    if isinstance(exc, GoogleRateLimitError):
        return LLMRateLimitError(
            "Gemini API rate limit exceeded. Please retry shortly."
        )

    if isinstance(exc, GoogleTimeoutError) or (
        _HTTPX_TIMEOUT_EXCEPTIONS and isinstance(exc, _HTTPX_TIMEOUT_EXCEPTIONS)
    ) or isinstance(exc, TimeoutError):
        return LLMTimeoutError(
            f"Gemini API request timed out after {timeout_seconds:g}s."
        )

    if isinstance(exc, GoogleModelNotFoundError):
        return LLMConfigurationError(
            "Configured Gemini model was not found or is inaccessible. "
            "Verify GEMINI_MODEL in your local .env file."
        )

    if isinstance(exc, GoogleInvalidRequestError) and _is_invalid_api_key_error(exc):
        return LLMAuthenticationError(
            "Gemini API authentication or permission check failed. "
            "Verify GOOGLE_API_KEY in your local .env file."
        )

    if isinstance(exc, (GoogleContextOverflowError, GoogleInvalidRequestError)):
        sanitized = sanitize_llm_error_message(exc, secret_values)
        return LLMInvalidRequestError(f"Gemini request was rejected: {sanitized}")

    if isinstance(exc, (UnknownApiResponseError, json.JSONDecodeError)):
        return LLMResponseError("Gemini API returned an empty or malformed response.")

    if isinstance(exc, ClientError):
        code = getattr(exc, "code", None)
        if code in (401, 403):
            return LLMAuthenticationError(
                "Gemini API authentication or permission check failed. "
                "Verify GOOGLE_API_KEY in your local .env file."
            )
        if code == 400 and _is_invalid_api_key_error(exc):
            return LLMAuthenticationError(
                "Gemini API authentication or permission check failed. "
                "Verify GOOGLE_API_KEY in your local .env file."
            )
        if code == 404:
            return LLMConfigurationError(
                "Configured Gemini model was not found or is inaccessible. "
                "Verify GEMINI_MODEL in your local .env file."
            )
        if code == 408:
            return LLMTimeoutError(
                f"Gemini API request timed out after {timeout_seconds:g}s."
            )
        if code == 429:
            return LLMRateLimitError(
                "Gemini API rate limit exceeded. Please retry shortly."
            )
        if code in (400, 422):
            sanitized = sanitize_llm_error_message(exc, secret_values)
            return LLMInvalidRequestError(f"Gemini request was rejected: {sanitized}")

    if isinstance(exc, (ServerError, GoogleAPIError)):
        code = getattr(exc, "code", None)
        if code == 504:
            return LLMTimeoutError(
                f"Gemini API request timed out after {timeout_seconds:g}s."
            )
        sanitized = sanitize_llm_error_message(exc, secret_values)
        return LLMProviderError(f"Gemini provider error: {sanitized}")

    if isinstance(exc, (GoogleConnectionError, ChatGoogleGenerativeAIError, APIError)) or (
        _HTTPX_REQUEST_EXCEPTIONS and isinstance(exc, _HTTPX_REQUEST_EXCEPTIONS)
    ):
        sanitized = sanitize_llm_error_message(exc, secret_values)
        return LLMProviderError(f"Gemini provider communication failed: {sanitized}")

    raise exc


class GeminiService:
    """Reusable Google Gemini client service with single-owner SDK retry handling."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        client: Any | None = None,
        client_args: dict[str, Any] | None = None,
    ) -> None:
        active_settings = settings or get_settings()
        self._settings = active_settings
        self._timeout_seconds = active_settings.llm_timeout_seconds
        self._max_output_tokens = active_settings.llm_max_output_tokens
        self._max_attempts = active_settings.llm_max_attempts
        self._temperature = active_settings.llm_temperature
        self._secret_values: list[str] = []

        if client is not None:
            if settings is not None:
                try:
                    api_key = active_settings.get_validated_google_api_key()
                    self._secret_values.append(api_key.get_secret_value())
                    self._model_name = active_settings.get_validated_gemini_model()
                except LLMConfigError as exc:
                    raise LLMConfigurationError(
                        sanitize_llm_error_message(exc, self._secret_values)
                    ) from None
            else:
                client_model = getattr(client, "model", None)
                if isinstance(client_model, str) and client_model.strip():
                    self._model_name = client_model.strip()
                else:
                    try:
                        self._model_name = active_settings.get_validated_gemini_model()
                    except LLMConfigError as exc:
                        raise LLMConfigurationError(
                            sanitize_llm_error_message(exc)
                        ) from None
                if active_settings.google_api_key is not None:
                    raw_key = active_settings.google_api_key.get_secret_value().strip()
                    if raw_key:
                        self._secret_values.append(raw_key)
            self._client = client
            return

        try:
            api_key = active_settings.get_validated_google_api_key()
            self._secret_values.append(api_key.get_secret_value())
            self._model_name = active_settings.get_validated_gemini_model()
            self._client = ChatGoogleGenerativeAI(
                model=self._model_name,
                google_api_key=api_key,
                temperature=self._temperature,
                max_output_tokens=self._max_output_tokens,
                timeout=self._timeout_seconds,
                # google-genai owns retry attempts via HttpRetryOptions(attempts=...).
                max_retries=self._max_attempts,
                client_args=client_args,
            )
        except LLMConfigError as exc:
            raise LLMConfigurationError(
                sanitize_llm_error_message(exc, self._secret_values)
            ) from None
        except Exception as exc:
            if isinstance(exc, ValueError):
                raise LLMConfigurationError(
                    sanitize_llm_error_message(exc, self._secret_values)
                ) from None
            raise _map_llm_exception(
                exc,
                timeout_seconds=self._timeout_seconds,
                secret_values=self._secret_values,
            ) from None

    @property
    def model_name(self) -> str:
        """Return the explicitly configured Gemini model identifier."""
        return self._model_name

    def __repr__(self) -> str:
        return (
            f"GeminiService(model={self._model_name!r}, "
            f"max_attempts={self._max_attempts})"
        )

    def get_safe_config_summary(self) -> dict[str, Any]:
        """Return non-sensitive Gemini service configuration diagnostics."""
        summary = self._settings.get_safe_llm_summary()
        summary["model"] = self._model_name
        return summary

    def generate_text(
        self,
        prompt: str,
        *,
        system_instruction: str | None = None,
        temperature: float | None = None,
        max_output_tokens: int | None = None,
        timeout_seconds: float | None = None,
    ) -> LLMResponse:
        """Invoke Gemini with a text prompt and optional system instruction."""
        if not isinstance(prompt, str) or not prompt.strip():
            raise LLMInvalidRequestError("Prompt must be a non-empty string.")

        messages: list[BaseMessage] = []
        if system_instruction is not None:
            if not isinstance(system_instruction, str) or not system_instruction.strip():
                raise LLMInvalidRequestError(
                    "system_instruction must be a non-empty string when provided."
                )
            messages.append(SystemMessage(content=system_instruction))
        messages.append(HumanMessage(content=prompt))

        return self.generate_messages(
            messages,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
            timeout_seconds=timeout_seconds,
        )

    def generate_messages(
        self,
        messages: Sequence[BaseMessage],
        *,
        temperature: float | None = None,
        max_output_tokens: int | None = None,
        timeout_seconds: float | None = None,
    ) -> LLMResponse:
        """Invoke Gemini with LangChain messages and return a typed LLMResponse."""
        if not messages:
            raise LLMInvalidRequestError("messages must contain at least one message.")

        try:
            options = LLMGenerationOptions(
                temperature=temperature,
                max_output_tokens=max_output_tokens,
                timeout_seconds=timeout_seconds,
            )
        except ValidationError as exc:
            raise LLMInvalidRequestError(
                sanitize_llm_error_message(exc, self._secret_values)
            ) from None

        invoke_kwargs: dict[str, Any] = {}
        if options.temperature is not None:
            invoke_kwargs["temperature"] = options.temperature
        if options.max_output_tokens is not None:
            invoke_kwargs["max_output_tokens"] = options.max_output_tokens
        if options.timeout_seconds is not None:
            invoke_kwargs["timeout"] = options.timeout_seconds

        effective_timeout = (
            options.timeout_seconds
            if options.timeout_seconds is not None
            else self._timeout_seconds
        )

        try:
            raw_response: AIMessage | Any = (
                self._client.invoke(list(messages), **invoke_kwargs)
                if invoke_kwargs
                else self._client.invoke(list(messages))
            )
            text_content = _extract_response_text(raw_response)
        except Exception as exc:
            mapped = _map_llm_exception(
                exc,
                timeout_seconds=effective_timeout,
                secret_values=self._secret_values,
            )
            raise mapped from None

        raw_meta = getattr(raw_response, "response_metadata", None)
        reported_model = (
            raw_meta.get("model_name")
            if isinstance(raw_meta, Mapping)
            and isinstance(raw_meta.get("model_name"), str)
            and raw_meta["model_name"].strip()
            else self._model_name
        )

        return LLMResponse(
            content=text_content,
            model=reported_model,
            finish_reason=_extract_finish_reason(raw_response),
            usage_metadata=_extract_usage_metadata(raw_response),
        )


def create_gemini_service(
    settings: Settings | None = None,
    *,
    client: Any | None = None,
    client_args: dict[str, Any] | None = None,
) -> GeminiService:
    """Factory helper creating a configured GeminiService instance."""
    return GeminiService(settings=settings, client=client, client_args=client_args)
