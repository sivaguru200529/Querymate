"""FastAPI API layer helpers and centralized error handling for QueryMate."""

from backend.api.errors import (
    DEFAULT_REQUEST_ID_HEADER,
    build_error_response,
    build_execution_error_response,
    build_validation_error_response,
    register_exception_handlers,
    resolve_exception_mapping,
    resolve_request_id,
    sanitize_api_error_message,
)

__all__ = [
    "DEFAULT_REQUEST_ID_HEADER",
    "build_error_response",
    "build_execution_error_response",
    "build_validation_error_response",
    "register_exception_handlers",
    "resolve_exception_mapping",
    "resolve_request_id",
    "sanitize_api_error_message",
]
