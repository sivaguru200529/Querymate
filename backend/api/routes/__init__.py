"""FastAPI route modules for QueryMate."""

from backend.api.routes.health import router as health_router
from backend.api.routes.query import router as query_router
from backend.api.routes.schema import router as schema_router

__all__ = [
    "health_router",
    "query_router",
    "schema_router",
]
