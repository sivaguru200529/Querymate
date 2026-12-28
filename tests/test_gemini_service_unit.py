"""Offline unit tests for QueryMate Milestone 4 Gemini LLM service."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import httpx
import httpx2
import pytest
from google.genai.errors import UnknownApiResponseError
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_google_genai.chat_models import (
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
from pydantic import SecretStr, ValidationError

from backend.config import LLMConfigError, Settings
from backend.models.llm import LLMResponse
from backend.services.gemini_service import (
    GeminiService,
    LLMAuthenticationError,
    LLMConfigurationError,
    LLMInvalidRequestError,
    LLMProviderError,
    LLMRateLimitError,
    LLMResponseError,
    LLMTimeoutError,
    create_gemini_service,
    sanitize_llm_error_message,
)


def _valid_settings(
    *,
    api_key: str = "AIzaDummyTestKey1234567890",
    model: str = "gemini-3.5-flash-lite",
    max_attempts: int = 3,
    timeout_seconds: float = 15.0,
    max_output_tokens: int = 1024,
    temperature: float = 0.0,
) -> Settings:
    return Settings(
        _env_file=None,
        GOOGLE_API_KEY=api_key,
        GEMINI_MODEL=model,
        llm_max_attempts=max_attempts,
        llm_timeout_seconds=timeout_seconds,
        llm_max_output_tokens=max_output_tokens,
        llm_temperature=temperature,
    )


def test_configuration_validation_and_no_silent_model_fallback() -> None:
    # Missing API key
    with pytest.raises(LLMConfigurationError, match="GOOGLE_API_KEY"):
        GeminiService(settings=Settings(_env_file=None, GEMINI_MODEL="gemini-3.5-flash-lite"))

    # Whitespace-only API key
    with pytest.raises(LLMConfigurationError, match="GOOGLE_API_KEY"):
        GeminiService(
            settings=Settings(
                _env_file=None,
                GOOGLE_API_KEY="   ",
                GEMINI_MODEL="gemini-3.5-flash-lite",
            )
        )

    # Whitespace inside API key
    with pytest.raises(LLMConfigurationError, match="invalid format"):
        GeminiService(
            settings=Settings(
                _env_file=None,
                GOOGLE_API_KEY="AIza bad key",
                GEMINI_MODEL="gemini-3.5-flash-lite",
            )
        )

    # Missing or blank GEMINI_MODEL must fail explicitly with no fallback
    with pytest.raises(LLMConfigurationError, match="GEMINI_MODEL"):
        GeminiService(
            settings=Settings(_env_file=None, GOOGLE_API_KEY="AIzaDummyTestKey1234567890")
        )
    with pytest.raises(LLMConfigurationError, match="GEMINI_MODEL"):
        GeminiService(
            settings=Settings(
                _env_file=None,
                GOOGLE_API_KEY="AIzaDummyTestKey1234567890",
                GEMINI_MODEL="   ",
            )
        )

    # Invalid runtime bounds rejected by Settings
    with pytest.raises(ValidationError):
        Settings(_env_file=None, llm_max_attempts=0)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, llm_timeout_seconds=0.0)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, llm_max_output_tokens=0)

    # Underlying LLMConfigError check directly
    with pytest.raises(LLMConfigError):
        Settings(_env_file=None).get_validated_gemini_model()


def test_service_initialization_configures_chat_google_generative_ai(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured_kwargs: dict[str, object] = {}

    class _FakeChatModel:
        def __init__(self, **kwargs: object) -> None:
            captured_kwargs.update(kwargs)

    monkeypatch.setattr(
        "backend.services.gemini_service.ChatGoogleGenerativeAI",
        _FakeChatModel,
    )

    secret = "AIzaDummyInitSecret999888"
    settings = _valid_settings(
        api_key=secret,
        model="gemini-3.8-flash",
        max_attempts=4,
        timeout_seconds=22.5,
        max_output_tokens=512,
        temperature=0.2,
    )
    service = create_gemini_service(settings=settings)

    assert service.model_name == "gemini-3.8-flash"
    assert captured_kwargs["model"] == "gemini-3.8-flash"
    assert isinstance(captured_kwargs["google_api_key"], SecretStr)
    assert captured_kwargs["google_api_key"].get_secret_value() == secret
    assert captured_kwargs["timeout"] == 22.5
    assert captured_kwargs["max_output_tokens"] == 512
    assert captured_kwargs["max_retries"] == 4
    assert captured_kwargs["temperature"] == 0.2

    summary = service.get_safe_config_summary()
    assert summary["model"] == "gemini-3.8-flash"
    assert summary["api_key_configured"] is True
    assert summary["max_attempts"] == 4
    assert secret not in repr(summary)
    assert secret not in repr(service)


def test_successful_string_and_block_responses_and_overrides() -> None:
    mock_client = MagicMock()
    mock_client.invoke.return_value = AIMessage(
        content="Structured schema acknowledged.",
        usage_metadata={"input_tokens": 20, "output_tokens": 6, "total_tokens": 26},
        response_metadata={"finish_reason": "STOP", "model_name": "gemini-3.5-flash-lite"},
    )
    service = GeminiService(settings=_valid_settings(), client=mock_client)

    resp = service.generate_text(
        "Describe readiness.",
        system_instruction="Respond concisely.",
    )
    assert isinstance(resp, LLMResponse)
    assert resp.content == "Structured schema acknowledged."
    assert resp.model == "gemini-3.5-flash-lite"
    assert resp.finish_reason == "STOP"
    assert resp.usage_metadata is not None
    assert resp.usage_metadata.total_tokens == 26

    sent_messages = mock_client.invoke.call_args.args[0]
    assert isinstance(sent_messages[0], SystemMessage)
    assert isinstance(sent_messages[1], HumanMessage)

    # Block-based content response (skips non-text blocks like thinking)
    mock_client.reset_mock()
    mock_client.invoke.return_value = AIMessage(
        content=[
            {"type": "thinking", "thinking": "internal"},
            {"type": "text", "text": "Part 1 "},
            {"type": "text", "text": "Part 2"},
        ],
        response_metadata={"normalized_finish_reason": "stop"},
    )
    block_resp = service.generate_text(
        "Hello",
        temperature=0.1,
        max_output_tokens=256,
        timeout_seconds=12.0,
    )
    assert block_resp.content == "Part 1 Part 2"
    assert block_resp.finish_reason == "stop"
    assert mock_client.invoke.call_args.kwargs == {
        "temperature": 0.1,
        "max_output_tokens": 256,
        "timeout": 12.0,
    }


def test_invalid_prompt_and_empty_or_malformed_responses() -> None:
    mock_client = MagicMock()
    service = GeminiService(settings=_valid_settings(), client=mock_client)

    with pytest.raises(LLMInvalidRequestError):
        service.generate_text("   ")
    with pytest.raises(LLMInvalidRequestError):
        service.generate_text("valid", system_instruction="   ")
    with pytest.raises(LLMInvalidRequestError):
        service.generate_messages([])
    with pytest.raises(LLMInvalidRequestError):
        service.generate_text("valid", timeout_seconds=-5.0)
    mock_client.invoke.assert_not_called()

    bad_payloads = [
        None,
        SimpleNamespace(no_content=True),
        AIMessage(content=""),
        AIMessage(content="   \n\t  "),
        AIMessage(content=[]),
        AIMessage(content=[{"type": "thinking", "thinking": "only thoughts"}]),
        SimpleNamespace(content=12345),
    ]
    for bad in bad_payloads:
        mock_client.invoke.return_value = bad
        with pytest.raises(LLMResponseError):
            service.generate_text("hello")


def test_error_mapping_and_credential_redaction_with_mock_client() -> None:
    secret = "AIzaSuperSecretTestKey98765"
    custom_secret = "CustomNonAizaSecret!444"
    settings = _valid_settings(api_key=custom_secret, max_attempts=3)
    mock_client = MagicMock()
    service = GeminiService(settings=settings, client=mock_client)

    # Auth errors do not expose credentials and do not trigger extra app retries.
    for err in (
        GoogleAuthenticationError(f"bad key {secret} ?key={custom_secret}"),
        GooglePermissionDeniedError("forbidden"),
    ):
        mock_client.invoke.reset_mock()
        mock_client.invoke.side_effect = err
        with pytest.raises(LLMAuthenticationError) as exc_info:
            service.generate_text("ping")
        assert secret not in str(exc_info.value)
        assert custom_secret not in str(exc_info.value)
        assert mock_client.invoke.call_count == 1

    # Rate limit -> LLMRateLimitError (single-owner: no extra retry loop in service)
    mock_client.invoke.reset_mock()
    mock_client.invoke.side_effect = GoogleRateLimitError("429 quota exceeded")
    with pytest.raises(LLMRateLimitError):
        service.generate_text("ping")
    assert mock_client.invoke.call_count == 1

    # Timeout errors -> LLMTimeoutError
    for timeout_exc in (
        GoogleTimeoutError("deadline exceeded"),
        httpx.ReadTimeout("httpx read timeout"),
        httpx2.ReadTimeout("httpx2 read timeout"),
        TimeoutError("timed out"),
    ):
        mock_client.invoke.side_effect = timeout_exc
        with pytest.raises(LLMTimeoutError, match="timed out"):
            service.generate_text("ping")

    # Model not found -> LLMConfigurationError
    mock_client.invoke.side_effect = GoogleModelNotFoundError("model missing")
    with pytest.raises(LLMConfigurationError, match="GEMINI_MODEL"):
        service.generate_text("ping")

    # Invalid request / context overflow -> LLMInvalidRequestError with redaction
    for req_err in (
        GoogleInvalidRequestError(f"bad payload key={secret}"),
        GoogleContextOverflowError(
            code=400,
            response_json={"error": {"message": f"token limit exceeded for {custom_secret}"}},
        ),
    ):
        mock_client.invoke.side_effect = req_err
        with pytest.raises(LLMInvalidRequestError) as exc_info:
            service.generate_text("ping")
        assert secret not in str(exc_info.value)
        assert custom_secret not in str(exc_info.value)

    # Provider / transport / malformed SDK errors -> LLMProviderError or LLMResponseError
    for prov_err in (
        GoogleAPIError(code=503, response_json={"error": {"message": f"unavailable {secret}"}}),
        GoogleConnectionError(f"socket dropped ?api_key={secret}"),
        httpx2.ConnectError("connection refused"),
    ):
        mock_client.invoke.side_effect = prov_err
        with pytest.raises(LLMProviderError) as exc_info:
            service.generate_text("ping")
        assert secret not in str(exc_info.value)

    mock_client.invoke.side_effect = UnknownApiResponseError("invalid json")
    with pytest.raises(LLMResponseError):
        service.generate_text("ping")

    # Unexpected programming errors must propagate untouched.
    mock_client.invoke.side_effect = RuntimeError("internal coding bug")
    with pytest.raises(RuntimeError, match="internal coding bug"):
        service.generate_text("ping")


def test_sdk_mock_transport_end_to_end_and_bounded_retries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Avoid wall-clock jitter delays during unit tests while keeping real SDK retry logic active.
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda _seconds: None)

    # 1. Transient 429 followed by 200 succeeds within llm_max_attempts=3 (exactly 2 calls).
    calls_recover = 0

    def _recover_handler(request: httpx2.Request) -> httpx2.Response:
        nonlocal calls_recover
        calls_recover += 1
        if calls_recover == 1:
            return httpx2.Response(
                429,
                json={"error": {"code": 429, "message": "rate limit", "status": "RESOURCE_EXHAUSTED"}},
            )
        return httpx2.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {"parts": [{"text": "Recovered cleanly"}], "role": "model"},
                        "finishReason": "STOP",
                    }
                ],
                "usageMetadata": {
                    "promptTokenCount": 12,
                    "candidatesTokenCount": 4,
                    "totalTokenCount": 16,
                },
            },
        )

    service = GeminiService(
        settings=_valid_settings(max_attempts=3),
        client_args={"transport": httpx2.MockTransport(_recover_handler)},
    )
    response = service.generate_text("hello")
    assert calls_recover == 2
    assert response.content == "Recovered cleanly"
    assert response.usage_metadata is not None
    assert response.usage_metadata.total_tokens == 16

    # 2. Persistent 429 stops cleanly at exact bounded limit (3 attempts, zero nested retries).
    calls_rate_limit = 0

    def _always_429(_request: httpx2.Request) -> httpx2.Response:
        nonlocal calls_rate_limit
        calls_rate_limit += 1
        return httpx2.Response(
            429,
            json={"error": {"code": 429, "message": "quota exhausted", "status": "RESOURCE_EXHAUSTED"}},
        )

    service_429 = GeminiService(
        settings=_valid_settings(max_attempts=3),
        client_args={"transport": httpx2.MockTransport(_always_429)},
    )
    with pytest.raises(LLMRateLimitError):
        service_429.generate_text("hello")
    assert calls_rate_limit == 3

    # 3. Persistent 503 with max_attempts=2 stops at exact 2 attempts -> LLMProviderError.
    calls_503 = 0

    def _always_503(_request: httpx2.Request) -> httpx2.Response:
        nonlocal calls_503
        calls_503 += 1
        return httpx2.Response(
            503,
            json={"error": {"code": 503, "message": "service unavailable", "status": "UNAVAILABLE"}},
        )

    service_503 = GeminiService(
        settings=_valid_settings(max_attempts=2),
        client_args={"transport": httpx2.MockTransport(_always_503)},
    )
    with pytest.raises(LLMProviderError):
        service_503.generate_text("hello")
    assert calls_503 == 2

    # 4. Transport timeout retries up to max_attempts=2 and raises LLMTimeoutError.
    calls_timeout = 0

    def _always_timeout(request: httpx2.Request) -> httpx2.Response:
        nonlocal calls_timeout
        calls_timeout += 1
        raise httpx2.ReadTimeout("simulated socket timeout", request=request)

    service_timeout = GeminiService(
        settings=_valid_settings(max_attempts=2),
        client_args={"transport": httpx2.MockTransport(_always_timeout)},
    )
    with pytest.raises(LLMTimeoutError):
        service_timeout.generate_text("hello")
    assert calls_timeout == 2

    # 5. Auth failure (401) never retries (exactly 1 attempt).
    calls_401 = 0

    def _always_401(_request: httpx2.Request) -> httpx2.Response:
        nonlocal calls_401
        calls_401 += 1
        return httpx2.Response(
            401,
            json={"error": {"code": 401, "message": "invalid api key", "status": "UNAUTHENTICATED"}},
        )

    service_401 = GeminiService(
        settings=_valid_settings(max_attempts=4),
        client_args={"transport": httpx2.MockTransport(_always_401)},
    )
    with pytest.raises(LLMAuthenticationError):
        service_401.generate_text("hello")
    assert calls_401 == 1

    # 6. HTTP 200 empty candidates -> LLMResponseError.
    def _empty_candidates(_request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, json={"candidates": []})

    service_empty = GeminiService(
        settings=_valid_settings(max_attempts=1),
        client_args={"transport": httpx2.MockTransport(_empty_candidates)},
    )
    with pytest.raises(LLMResponseError):
        service_empty.generate_text("hello")


def test_http_400_api_key_invalid_maps_to_auth_error_while_other_400_stays_invalid_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda _seconds: None)
    fake_secret = "AIzaInvalidKeyRegressionTest999"

    calls_api_key_invalid = 0

    def _api_key_invalid_400(_request: httpx2.Request) -> httpx2.Response:
        nonlocal calls_api_key_invalid
        calls_api_key_invalid += 1
        return httpx2.Response(
            400,
            json={
                "error": {
                    "code": 400,
                    "message": "API key not valid. Please pass a valid API key.",
                    "status": "INVALID_ARGUMENT",
                    "details": [
                        {
                            "@type": "type.googleapis.com/google.rpc.ErrorInfo",
                            "reason": "API_KEY_INVALID",
                            "domain": "googleapis.com",
                        }
                    ],
                }
            },
        )

    service_bad_key = GeminiService(
        settings=_valid_settings(api_key=fake_secret, max_attempts=3),
        client_args={"transport": httpx2.MockTransport(_api_key_invalid_400)},
    )
    with pytest.raises(LLMAuthenticationError) as auth_exc:
        service_bad_key.generate_text("hello")
    assert calls_api_key_invalid == 1
    assert fake_secret not in str(auth_exc.value)

    def _other_400(_request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            400,
            json={
                "error": {
                    "code": 400,
                    "message": "Invalid argument: unsupported parameter value.",
                    "status": "INVALID_ARGUMENT",
                }
            },
        )

    service_bad_req = GeminiService(
        settings=_valid_settings(api_key=fake_secret, max_attempts=1),
        client_args={"transport": httpx2.MockTransport(_other_400)},
    )
    with pytest.raises(LLMInvalidRequestError) as req_exc:
        service_bad_req.generate_text("hello")
    assert fake_secret not in str(req_exc.value)


def test_sanitize_llm_error_message_scrubs_all_secret_patterns() -> None:
    raw = RuntimeError(
        "GET https://generativelanguage.googleapis.com/v1beta/models?key=SecretParam123 "
        "x-goog-api-key: SecretHeader456 AIzaDummyPatternSecret7890 CustomSecretABC"
    )
    cleaned = sanitize_llm_error_message(raw, ["CustomSecretABC"])
    assert "SecretParam123" not in cleaned
    assert "SecretHeader456" not in cleaned
    assert "AIzaDummyPatternSecret7890" not in cleaned
    assert "CustomSecretABC" not in cleaned
    assert "***" in cleaned
