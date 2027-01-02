"""FastAPI application factory and entry point for QueryMate (M8 Stage 3)."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import re
import uuid

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.engine import Engine
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import Response

from backend.api.dependencies import AppServices
from backend.api.errors import DEFAULT_REQUEST_ID_HEADER, register_exception_handlers
from backend.api.routes import (
    health_router,
    history_router,
    query_router,
    saved_queries_router,
    schema_router,
)
from backend.api.security import (
    AccessGateAndRateLimitMiddleware,
    RequestBodySizeLimitMiddleware,
)
from backend.config import Settings, get_settings

APP_TITLE = "QueryMate API"
APP_VERSION = "0.1.0"
APP_DESCRIPTION = (
    "Read-only Natural Language to SQL backend for PostgreSQL powered by "
    "schema introspection, SQLGlot validation, and Google Gemini."
)

_SAFE_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")


def _extract_or_generate_request_id(raw_header: str | None) -> str:
    """Accept a strictly validated client request ID or generate a new safe ID."""
    if raw_header is not None:
        candidate = raw_header.strip()
        if _SAFE_REQUEST_ID_RE.fullmatch(candidate):
            return candidate
    return f"req_{uuid.uuid4().hex}"


class RequestIDMiddleware(BaseHTTPMiddleware):
    """Attach a validated ``X-Request-ID`` to request state and HTTP responses."""

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        request_id = _extract_or_generate_request_id(
            request.headers.get(DEFAULT_REQUEST_ID_HEADER)
        )
        request.state.request_id = request_id
        response = await call_next(request)
        response.headers[DEFAULT_REQUEST_ID_HEADER] = request_id
        return response


def create_app(
    *,
    settings: Settings | None = None,
    engine: Engine | None = None,
) -> FastAPI:
    """Create and configure a QueryMate FastAPI application instance.

    Does not connect to PostgreSQL or initialize Gemini during import/creation;
    shared resources are initialized lazily and disposed cleanly on shutdown.
    """
    active_settings = settings or get_settings()
    services = AppServices(settings=active_settings, engine_override=engine)

    @asynccontextmanager
    async def lifespan(fastapi_app: FastAPI) -> AsyncIterator[None]:
        fastapi_app.state.settings = active_settings
        fastapi_app.state.services = services
        try:
            yield
        finally:
            services.shutdown()

    fastapi_app = FastAPI(
        title=APP_TITLE,
        version=APP_VERSION,
        description=APP_DESCRIPTION,
        lifespan=lifespan,
    )
    fastapi_app.state.settings = active_settings
    fastapi_app.state.services = services

    # Starlette executes last-added middleware outermost:
    # RequestIDMiddleware -> CORSMiddleware -> RequestBodySizeLimitMiddleware
    # -> AccessGateAndRateLimitMiddleware -> FastAPI routers.
    fastapi_app.add_middleware(
        AccessGateAndRateLimitMiddleware,
        settings=active_settings,
    )
    fastapi_app.add_middleware(
        RequestBodySizeLimitMiddleware,
        max_body_bytes=active_settings.api_max_request_body_bytes,
    )

    if active_settings.api_cors_origins:
        origins = list(active_settings.api_cors_origins)
        if any("*" in origin for origin in origins):
            raise ValueError("Wildcard '*' CORS origin is forbidden.")
        fastapi_app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=["Authorization", "Content-Type", DEFAULT_REQUEST_ID_HEADER],
            expose_headers=[DEFAULT_REQUEST_ID_HEADER],
        )

    fastapi_app.add_middleware(RequestIDMiddleware)
    register_exception_handlers(fastapi_app)
    fastapi_app.include_router(health_router)
    fastapi_app.include_router(schema_router)
    fastapi_app.include_router(query_router)
    fastapi_app.include_router(history_router)
    fastapi_app.include_router(saved_queries_router)

    return fastapi_app


app = create_app()
