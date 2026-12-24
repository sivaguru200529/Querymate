"""Independent environment configuration for the QueryMate Streamlit frontend.

Deliberately does NOT load ``.env`` files and NEVER reads backend secrets such
as ``DATABASE_URL`` or ``GOOGLE_API_KEY``.
"""

from collections.abc import Mapping
import os
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator

DEFAULT_API_BASE_URL = "http://127.0.0.1:8000"
DEFAULT_HEALTH_TIMEOUT_SECONDS = 5.0
DEFAULT_SCHEMA_TIMEOUT_SECONDS = 15.0
DEFAULT_QUERY_TIMEOUT_SECONDS = 90.0
DEFAULT_HISTORY_MAX_ITEMS = 20

MIN_QUERY_TIMEOUT_SECONDS = 5.0
MAX_QUERY_TIMEOUT_SECONDS = 180.0


class FrontendConfigError(ValueError):
    """Raised when frontend environment configuration is invalid."""


class FrontendSettings(BaseModel):
    """Immutable, validated runtime settings for the Streamlit frontend."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    api_base_url: str = DEFAULT_API_BASE_URL
    health_timeout_seconds: float = Field(
        default=DEFAULT_HEALTH_TIMEOUT_SECONDS, gt=0.0, le=60.0
    )
    schema_timeout_seconds: float = Field(
        default=DEFAULT_SCHEMA_TIMEOUT_SECONDS, gt=0.0, le=120.0
    )
    query_timeout_seconds: float = Field(
        default=DEFAULT_QUERY_TIMEOUT_SECONDS,
        ge=MIN_QUERY_TIMEOUT_SECONDS,
        le=MAX_QUERY_TIMEOUT_SECONDS,
    )
    history_max_items: int = Field(
        default=DEFAULT_HISTORY_MAX_ITEMS, ge=1, le=200
    )

    @field_validator("api_base_url")
    @classmethod
    def _validate_api_base_url(cls, value: str) -> str:
        cleaned = value.strip().rstrip("/")
        if not cleaned:
            raise ValueError("QUERYMATE_API_BASE_URL must not be empty.")
        if any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in cleaned):
            raise ValueError("QUERYMATE_API_BASE_URL contains invalid characters.")

        parsed = urlsplit(cleaned)
        if parsed.scheme.lower() not in ("http", "https"):
            raise ValueError("QUERYMATE_API_BASE_URL must use http or https.")
        if not parsed.hostname:
            raise ValueError("QUERYMATE_API_BASE_URL must include a hostname.")
        if parsed.username is not None or parsed.password is not None:
            raise ValueError(
                "QUERYMATE_API_BASE_URL must not contain embedded credentials."
            )
        if parsed.query or parsed.fragment:
            raise ValueError(
                "QUERYMATE_API_BASE_URL must not include query parameters or fragments."
            )
        return cleaned


def _parse_float(env: Mapping[str, str], name: str, default: float) -> float:
    raw = env.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        return float(raw.strip())
    except ValueError:
        raise FrontendConfigError(f"{name} must be a valid number.") from None


def _parse_int(env: Mapping[str, str], name: str, default: int) -> int:
    raw = env.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw.strip())
    except ValueError:
        raise FrontendConfigError(f"{name} must be a valid integer.") from None


def load_frontend_settings(
    environ: Mapping[str, str] | None = None,
) -> FrontendSettings:
    """Load ``FrontendSettings`` from explicit mapping or ``os.environ`` only.

    Never reads ``.env``, ``DATABASE_URL``, or ``GOOGLE_API_KEY``.
    """
    env = os.environ if environ is None else environ
    raw_base_url = env.get("QUERYMATE_API_BASE_URL")
    base_url = (
        raw_base_url.strip()
        if raw_base_url is not None and raw_base_url.strip()
        else DEFAULT_API_BASE_URL
    )
    try:
        return FrontendSettings(
            api_base_url=base_url,
            health_timeout_seconds=_parse_float(
                env,
                "QUERYMATE_API_HEALTH_TIMEOUT_SECONDS",
                DEFAULT_HEALTH_TIMEOUT_SECONDS,
            ),
            schema_timeout_seconds=_parse_float(
                env,
                "QUERYMATE_API_SCHEMA_TIMEOUT_SECONDS",
                DEFAULT_SCHEMA_TIMEOUT_SECONDS,
            ),
            query_timeout_seconds=_parse_float(
                env,
                "QUERYMATE_API_QUERY_TIMEOUT_SECONDS",
                DEFAULT_QUERY_TIMEOUT_SECONDS,
            ),
            history_max_items=_parse_int(
                env,
                "QUERYMATE_HISTORY_MAX_ITEMS",
                DEFAULT_HISTORY_MAX_ITEMS,
            ),
        )
    except FrontendConfigError:
        raise
    except Exception as exc:
        raise FrontendConfigError(
            "Invalid frontend configuration. Check QUERYMATE_API_* settings."
        ) from exc
