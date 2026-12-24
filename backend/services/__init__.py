"""Business logic and LLM service modules for QueryMate."""

from backend.services.gemini_service import (
    GeminiService,
    LLMAuthenticationError,
    LLMConfigurationError,
    LLMInvalidRequestError,
    LLMProviderError,
    LLMRateLimitError,
    LLMResponseError,
    LLMServiceError,
    LLMTimeoutError,
    create_gemini_service,
    sanitize_llm_error_message,
)
from backend.services.nl2sql_prompts import (
    NL2SQLPromptBundle,
    build_nl2sql_prompts,
)
from backend.services.nl2sql_service import (
    NL2SQLError,
    NL2SQLInputError,
    NL2SQLResponseError,
    NL2SQLService,
    generate_sql_from_question,
)
from backend.services.query_executor import (
    QueryExecutionInputError,
    QueryExecutor,
    execute_validated_query,
)
from backend.services.result_explainer import (
    ResultExplainer,
    ResultExplanationInputError,
    explain_query_result,
)
from backend.services.schema_introspector import (
    SchemaIntrospector,
    clear_schema_cache,
    get_schema_metadata,
)
from backend.services.schema_serializer import (
    SchemaContextSerializer,
    serialize_schema_context,
)
from backend.services.sql_validator import (
    SQLValidationError,
    SQLValidator,
    validate_nl2sql_response,
    validate_sql,
)

__all__ = [
    "GeminiService",
    "LLMAuthenticationError",
    "LLMConfigurationError",
    "LLMInvalidRequestError",
    "LLMProviderError",
    "LLMRateLimitError",
    "LLMResponseError",
    "LLMServiceError",
    "LLMTimeoutError",
    "NL2SQLError",
    "NL2SQLInputError",
    "NL2SQLPromptBundle",
    "NL2SQLResponseError",
    "NL2SQLService",
    "QueryExecutionInputError",
    "QueryExecutor",
    "ResultExplainer",
    "ResultExplanationInputError",
    "SQLValidationError",
    "SQLValidator",
    "SchemaContextSerializer",
    "SchemaIntrospector",
    "build_nl2sql_prompts",
    "clear_schema_cache",
    "create_gemini_service",
    "execute_validated_query",
    "explain_query_result",
    "generate_sql_from_question",
    "get_schema_metadata",
    "sanitize_llm_error_message",
    "serialize_schema_context",
    "validate_nl2sql_response",
    "validate_sql",
]
