"""Database schema metadata endpoint for QueryMate (M8 Stage 3)."""

from fastapi import APIRouter, Depends, Query
from fastapi.exceptions import RequestValidationError

from backend.api.dependencies import get_schema_introspector
from backend.models.api import ErrorAPIResponse, SchemaAPIResponse
from backend.services.schema_introspector import SchemaIntrospector

router = APIRouter(prefix="/api/v1", tags=["Schema"])


def _validate_optional_schema_name(schema_name: str | None) -> str | None:
    """Trim optional schema_name and reject blank or control-character values."""
    if schema_name is None:
        return None
    for char in schema_name:
        code = ord(char)
        if code < 32 or code == 127:
            raise RequestValidationError(
                [
                    {
                        "type": "value_error",
                        "loc": ("query", "schema_name"),
                        "msg": "schema_name contains disallowed control characters.",
                    }
                ]
            )
    cleaned = schema_name.strip()
    if not cleaned:
        raise RequestValidationError(
            [
                {
                    "type": "value_error",
                    "loc": ("query", "schema_name"),
                    "msg": "schema_name must not be empty.",
                }
            ]
        )
    return cleaned


@router.get(
    "/schema",
    response_model=SchemaAPIResponse,
    responses={
        422: {"model": ErrorAPIResponse, "description": "Invalid query parameters."},
        503: {"model": ErrorAPIResponse, "description": "Database unavailable."},
    },
    summary="Retrieve sanitized PostgreSQL schema metadata",
)
def get_schema(
    schema_name: str | None = Query(
        default=None,
        min_length=1,
        max_length=128,
        description="Optional PostgreSQL schema name (defaults to configured db_schema).",
    ),
    refresh: bool = Query(
        default=False,
        description="When true, bypass the schema cache and re-introspect PostgreSQL.",
    ),
    introspector: SchemaIntrospector = Depends(get_schema_introspector),
) -> SchemaAPIResponse:
    """Return sanitized structural metadata without defaults, comments, or indexes."""
    validated_schema = _validate_optional_schema_name(schema_name)
    discovered = introspector.introspect(
        schema_name=validated_schema,
        force_refresh=refresh,
    )
    return SchemaAPIResponse.from_database_schema(discovered)
