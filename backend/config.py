"""Application settings and environment configuration for QueryMate."""

from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = PROJECT_ROOT / ".env"


class DatabaseConfigError(ValueError):
    """Raised when database configuration is missing or invalid."""


class LLMConfigError(ValueError):
    """Raised when Gemini LLM configuration is missing or invalid."""


class Settings(BaseSettings):
    """Environment-backed application configuration."""

    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: SecretStr | None = Field(default=None, alias="DATABASE_URL")
    google_api_key: SecretStr | None = Field(default=None, alias="GOOGLE_API_KEY")
    gemini_model: str | None = Field(default=None, alias="GEMINI_MODEL")

    db_pool_size: int = Field(default=5, ge=1, le=50)
    db_max_overflow: int = Field(default=5, ge=0, le=50)
    db_pool_timeout: int = Field(default=10, ge=1, le=120)
    db_pool_recycle: int = Field(default=1800, ge=60)
    db_connect_timeout: int = Field(default=5, ge=1, le=60)
    db_echo: bool = False
    db_schema: str = Field(default="public", min_length=1)
    schema_cache_ttl_seconds: int = Field(default=300, ge=0)

    llm_timeout_seconds: float = Field(default=30.0, gt=0.0, le=300.0)
    llm_max_output_tokens: int = Field(default=2048, ge=1, le=65536)
    llm_max_attempts: int = Field(default=3, ge=1, le=6)
    llm_temperature: float = Field(default=0.0, ge=0.0, le=2.0)

    query_timeout_ms: int = Field(default=5000, ge=100, le=30_000)
    query_lock_timeout_ms: int = Field(default=2000, ge=100, le=30_000)
    query_idle_tx_timeout_ms: int = Field(default=10_000, ge=500, le=60_000)
    query_max_rows: int = Field(default=100, ge=1, le=1000)
    query_fetch_batch_size: int = Field(default=100, ge=1, le=1000)
    query_max_concurrency: int = Field(default=4, ge=1, le=50)
    explain_max_rows: int = Field(default=25, ge=1, le=200)
    explain_max_cell_chars: int = Field(default=200, ge=20, le=2000)
    explain_max_payload_chars: int = Field(default=12_000, ge=500, le=100_000)
    api_cors_origins: tuple[str, ...] = ()

    @field_validator("db_schema")
    @classmethod
    def _validate_db_schema(cls, value: str) -> str:
        """Ensure target schema name is non-empty after trimming whitespace."""
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("db_schema must be a non-empty schema name.")
        return cleaned

    @field_validator("api_cors_origins")
    @classmethod
    def _validate_api_cors_origins(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        """Validate explicit HTTP(S) CORS origins and reject wildcard entries."""
        deduped: list[str] = []
        for raw_origin in value:
            cleaned = raw_origin.strip().rstrip("/")
            if not cleaned:
                raise ValueError("api_cors_origins must not contain empty entries.")
            if cleaned == "*":
                raise ValueError(
                    "Wildcard '*' origin is not allowed in api_cors_origins."
                )
            if not (cleaned.startswith("http://") or cleaned.startswith("https://")):
                raise ValueError(
                    "api_cors_origins entries must start with 'http://' or 'https://'."
                )
            if cleaned not in deduped:
                deduped.append(cleaned)
        return tuple(deduped)

    def get_validated_database_url(self) -> URL:
        """Validate and return the SQLAlchemy URL using the psycopg driver.

        Never includes credentials in raised error messages.
        """
        raw_value = (
            self.database_url.get_secret_value().strip()
            if self.database_url is not None
            else ""
        )
        if not raw_value:
            raise DatabaseConfigError(
                "DATABASE_URL is not configured. Set it in your local .env file."
            )

        try:
            parsed_url = make_url(raw_value)
        except ArgumentError:
            raise DatabaseConfigError(
                "DATABASE_URL has an invalid format. Expected: "
                "postgresql+psycopg://<user>:<password>@<host>:<port>/<database>."
            ) from None

        if parsed_url.drivername != "postgresql+psycopg":
            raise DatabaseConfigError(
                "DATABASE_URL must use the 'postgresql+psycopg' dialect/driver."
            )

        if not parsed_url.host or not parsed_url.database:
            raise DatabaseConfigError(
                "DATABASE_URL must specify both a host and a database name."
            )

        return parsed_url

    def get_safe_database_target(self) -> str:
        """Return a redacted connection summary safe for logs and diagnostics."""
        url = self.get_validated_database_url()
        username = url.username or "<unset>"
        port = url.port or 5432
        return f"{url.drivername}://{username}@{url.host}:{port}/{url.database}"

    def get_validated_google_api_key(self) -> SecretStr:
        """Validate and return the Google Gemini API key as a SecretStr.

        Never includes key material in raised error messages.
        """
        raw_key = (
            self.google_api_key.get_secret_value().strip()
            if self.google_api_key is not None
            else ""
        )
        if not raw_key:
            raise LLMConfigError(
                "GOOGLE_API_KEY is not configured. Set it in your local .env file."
            )
        if any(char.isspace() for char in raw_key):
            raise LLMConfigError(
                "GOOGLE_API_KEY has an invalid format and must not contain whitespace."
            )
        return SecretStr(raw_key)

    def get_validated_gemini_model(self) -> str:
        """Validate and return the explicitly configured Gemini model identifier."""
        model_name = self.gemini_model.strip() if self.gemini_model is not None else ""
        if not model_name:
            raise LLMConfigError(
                "GEMINI_MODEL is not configured. Set an explicit Gemini model "
                "identifier in your local .env file."
            )
        return model_name

    def get_safe_llm_summary(self) -> dict[str, Any]:
        """Return redacted LLM configuration diagnostics safe for logs and health checks."""
        raw_key = (
            self.google_api_key.get_secret_value().strip()
            if self.google_api_key is not None
            else ""
        )
        raw_model = self.gemini_model.strip() if self.gemini_model is not None else ""
        return {
            "model": raw_model or "<unset>",
            "api_key_configured": bool(raw_key),
            "timeout_seconds": self.llm_timeout_seconds,
            "max_output_tokens": self.llm_max_output_tokens,
            "max_attempts": self.llm_max_attempts,
            "temperature": self.llm_temperature,
        }


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings loaded from environment and .env."""
    return Settings()
