"""FastAPI route modules for QueryMate."""

from backend.api.routes.health import router as health_router
from backend.api.routes.history import router as history_router
from backend.api.routes.query import router as query_router
from backend.api.routes.saved_queries import router as saved_queries_router
from backend.api.routes.schema import router as schema_router

__all__ = [
    "health_router",
    "history_router",
    "query_router",
    "saved_queries_router",
    "schema_router",
]
