"""Health and liveness endpoints for QueryMate (M8 Stage 3)."""

from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from backend.api.dependencies import get_app_settings, get_db_health_checker
from backend.api.errors import (
    DEFAULT_REQUEST_ID_HEADER,
    resolve_request_id,
    sanitize_api_error_message,
)
from backend.config import Settings
from backend.database import DatabaseConnectionError
from backend.models.api import (
    DatabaseHealthSummary,
    HealthAPIResponse,
    LLMHealthSummary,
    LiveHealthAPIResponse,
)

router = APIRouter(tags=["Health"])


@router.get(
    "/health/live",
    response_model=LiveHealthAPIResponse,
    summary="Lightweight process liveness probe",
)
def health_live() -> LiveHealthAPIResponse:
    """Confirm the API process is alive without probing PostgreSQL or Gemini."""
    return LiveHealthAPIResponse(status="ok")


@router.get(
    "/health",
    response_model=HealthAPIResponse,
    responses={
        503: {
            "model": HealthAPIResponse,
            "description": "PostgreSQL readiness check failed.",
        }
    },
    summary="Service readiness and redacted dependency status",
)
def health_ready(
    request: Request,
    settings: Settings = Depends(get_app_settings),
    db_health_checker: Callable[[], dict[str, Any]] = Depends(get_db_health_checker),
) -> JSONResponse:
    """Check PostgreSQL connectivity and report redacted LLM configuration status.

    Never makes a live Gemini API call and never exposes database credentials,
    hosts, ports, usernames, or PostgreSQL server versions.
    """
    request_id = resolve_request_id(request)
    llm_summary = LLMHealthSummary(**settings.get_safe_llm_summary())

    try:
        probe_result = db_health_checker()
        raw_db_name = probe_result.get("database")
        safe_db_name = (
            raw_db_name.strip()
            if isinstance(raw_db_name, str) and raw_db_name.strip()
            else None
        )
        db_summary = DatabaseHealthSummary(status="ok", database=safe_db_name)
        llm_ready = llm_summary.api_key_configured and llm_summary.model != "<unset>"
        overall_status = "ok" if llm_ready else "degraded"
        http_status = 200
    except DatabaseConnectionError as exc:
        db_summary = DatabaseHealthSummary(
            status="unavailable",
            error=sanitize_api_error_message(
                exc,
                fallback="Database service is currently unavailable.",
            ),
        )
        overall_status = "unavailable"
        http_status = 503
    except Exception:
        db_summary = DatabaseHealthSummary(
            status="unavailable",
            error="Database service is currently unavailable.",
        )
        overall_status = "unavailable"
        http_status = 503

    payload = HealthAPIResponse(
        status=overall_status,
        database=db_summary,
        llm=llm_summary,
    )
    return JSONResponse(
        status_code=http_status,
        content=payload.model_dump(mode="json"),
        headers={DEFAULT_REQUEST_ID_HEADER: request_id},
    )
