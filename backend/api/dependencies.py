"""FastAPI dependency injection providers and app-scoped service container.

Ensures expensive or stateful resources are shared per FastAPI application:
- ``SQLAlchemy`` ``Engine`` is created lazily once (reusing ``backend.database.get_engine``)
  and disposed cleanly on app shutdown.
- ``SchemaIntrospector`` is shared so its TTL schema cache works across requests.
- ``QueryExecutor`` is shared so its ``BoundedSemaphore`` enforces app-wide concurrency.
- ``GeminiService`` and dependent LLM services are initialized lazily only when
  explicitly requested, so startup and ``/health`` never require live API calls.
"""

from collections.abc import Callable
import threading
from typing import Any

from fastapi import Depends, Request
from sqlalchemy.engine import Engine

from backend.config import Settings, get_settings
from backend.database import check_database_connection, dispose_engine, get_engine
from backend.metadata_database import dispose_metadata_engine
from backend.services.gemini_service import GeminiService
from backend.services.metadata_persistence import MetadataPersistenceService
from backend.services.nl2sql_service import NL2SQLService
from backend.services.query_executor import QueryExecutor
from backend.services.result_explainer import ResultExplainer
from backend.services.schema_introspector import SchemaIntrospector
from backend.services.sql_validator import SQLValidator


class AppServices:
    """Thread-safe container holding lazy app-scoped M3-M7 service singletons."""

    def __init__(
        self,
        settings: Settings,
        *,
        engine_override: Engine | None = None,
    ) -> None:
        self._settings = settings
        self._engine_override = engine_override
        self._acquired_engine: Engine | None = None
        self._owns_shared_engine = False
        self._lock = threading.RLock()

        self._schema_introspector: SchemaIntrospector | None = None
        self._gemini_service: GeminiService | None = None
        self._nl2sql_service: NL2SQLService | None = None
        self._sql_validator: SQLValidator | None = None
        self._query_executor: QueryExecutor | None = None
        self._result_explainer: ResultExplainer | None = None
        self._metadata_persistence_service: MetadataPersistenceService | None = None

    @property
    def settings(self) -> Settings:
        """Return the active application settings."""
        return self._settings

    def get_engine(self) -> Engine:
        """Return the shared pooled SQLAlchemy engine, initializing lazily once."""
        if self._engine_override is not None:
            return self._engine_override
        with self._lock:
            engine = get_engine()
            self._acquired_engine = engine
            self._owns_shared_engine = True
            return engine

    def _is_default_engine(self, engine: Engine | None) -> bool:
        if engine is None:
            return True
        if self._engine_override is not None:
            return engine is self._engine_override
        return self._acquired_engine is not None and engine is self._acquired_engine

    def get_schema_introspector(
        self, *, engine: Engine | None = None
    ) -> SchemaIntrospector:
        """Return the shared ``SchemaIntrospector`` (or one bound to an override engine)."""
        with self._lock:
            if self._is_default_engine(engine):
                if self._schema_introspector is None:
                    self._schema_introspector = SchemaIntrospector(
                        engine=self.get_engine(),
                        settings=self._settings,
                    )
                return self._schema_introspector
            return SchemaIntrospector(engine=engine, settings=self._settings)

    def get_gemini_service(self) -> GeminiService:
        """Return the shared ``GeminiService`` (lazily initialized on first use)."""
        with self._lock:
            if self._gemini_service is None:
                self._gemini_service = GeminiService(settings=self._settings)
            return self._gemini_service

    def get_nl2sql_service(
        self,
        *,
        schema_introspector: SchemaIntrospector | None = None,
        gemini_service: GeminiService | None = None,
    ) -> NL2SQLService:
        """Return the shared ``NL2SQLService`` (respecting DI overrides)."""
        with self._lock:
            default_introspector = (
                schema_introspector is None
                or schema_introspector is self._schema_introspector
            )
            default_gemini = (
                gemini_service is None or gemini_service is self._gemini_service
            )
            if default_introspector and default_gemini:
                if self._nl2sql_service is None:
                    self._nl2sql_service = NL2SQLService(
                        schema_introspector=(
                            schema_introspector or self.get_schema_introspector()
                        ),
                        gemini_service=gemini_service or self.get_gemini_service(),
                        settings=self._settings,
                    )
                return self._nl2sql_service
            return NL2SQLService(
                schema_introspector=(
                    schema_introspector or self.get_schema_introspector()
                ),
                gemini_service=gemini_service or self.get_gemini_service(),
                settings=self._settings,
            )

    def get_sql_validator(self) -> SQLValidator:
        """Return the shared stateless ``SQLValidator``."""
        with self._lock:
            if self._sql_validator is None:
                self._sql_validator = SQLValidator()
            return self._sql_validator

    def get_query_executor(self, *, engine: Engine | None = None) -> QueryExecutor:
        """Return the shared ``QueryExecutor`` (or one bound to an override engine)."""
        with self._lock:
            if self._is_default_engine(engine):
                if self._query_executor is None:
                    self._query_executor = QueryExecutor(
                        engine=self.get_engine(),
                        settings=self._settings,
                    )
                return self._query_executor
            return QueryExecutor(engine=engine, settings=self._settings)

    def get_result_explainer(
        self, *, gemini_service: GeminiService | None = None
    ) -> ResultExplainer:
        """Return the shared ``ResultExplainer`` (respecting DI overrides)."""
        with self._lock:
            if gemini_service is None or gemini_service is self._gemini_service:
                if self._result_explainer is None:
                    self._result_explainer = ResultExplainer(
                        gemini_service=gemini_service or self.get_gemini_service(),
                        settings=self._settings,
                    )
                return self._result_explainer
            return ResultExplainer(
                gemini_service=gemini_service,
                settings=self._settings,
            )

    def get_metadata_persistence_service(self) -> MetadataPersistenceService:
        """Return the shared ``MetadataPersistenceService`` (lazy metadata engine)."""
        with self._lock:
            if self._metadata_persistence_service is None:
                self._metadata_persistence_service = MetadataPersistenceService(
                    settings=self._settings
                )
            return self._metadata_persistence_service

    def shutdown(self) -> None:
        """Clear cached references and dispose shared engines if acquired."""
        with self._lock:
            if self._schema_introspector is not None:
                self._schema_introspector.clear_cache()
            if self._owns_shared_engine:
                dispose_engine()
                self._owns_shared_engine = False
                self._acquired_engine = None
            if self._metadata_persistence_service is not None:
                dispose_metadata_engine()

            self._schema_introspector = None
            self._gemini_service = None
            self._nl2sql_service = None
            self._sql_validator = None
            self._query_executor = None
            self._result_explainer = None
            self._metadata_persistence_service = None


def _get_or_init_services(request: Request) -> AppServices:
    """Retrieve ``AppServices`` from ``app.state`` (lazily initialized if absent)."""
    services = getattr(request.app.state, "services", None)
    if isinstance(services, AppServices):
        return services
    settings = getattr(request.app.state, "settings", None) or get_settings()
    services = AppServices(settings=settings)
    request.app.state.services = services
    return services


def get_app_settings(request: Request) -> Settings:
    """FastAPI dependency returning active application settings."""
    return _get_or_init_services(request).settings


def get_app_services(request: Request) -> AppServices:
    """FastAPI dependency returning the app-scoped service container."""
    return _get_or_init_services(request)


def get_db_engine(
    services: AppServices = Depends(get_app_services),
) -> Engine:
    """FastAPI dependency returning the shared SQLAlchemy ``Engine``."""
    return services.get_engine()


def get_schema_introspector(
    services: AppServices = Depends(get_app_services),
    engine: Engine = Depends(get_db_engine),
) -> SchemaIntrospector:
    """FastAPI dependency returning the shared ``SchemaIntrospector``."""
    return services.get_schema_introspector(engine=engine)


def get_gemini_service(
    services: AppServices = Depends(get_app_services),
) -> GeminiService:
    """FastAPI dependency returning the shared ``GeminiService``."""
    return services.get_gemini_service()


def get_nl2sql_service(
    services: AppServices = Depends(get_app_services),
    schema_introspector: SchemaIntrospector = Depends(get_schema_introspector),
    gemini_service: GeminiService = Depends(get_gemini_service),
) -> NL2SQLService:
    """FastAPI dependency returning the shared ``NL2SQLService``."""
    return services.get_nl2sql_service(
        schema_introspector=schema_introspector,
        gemini_service=gemini_service,
    )


def get_sql_validator(
    services: AppServices = Depends(get_app_services),
) -> SQLValidator:
    """FastAPI dependency returning the shared ``SQLValidator``."""
    return services.get_sql_validator()


def get_query_executor(
    services: AppServices = Depends(get_app_services),
    engine: Engine = Depends(get_db_engine),
) -> QueryExecutor:
    """FastAPI dependency returning the shared ``QueryExecutor`` singleton."""
    return services.get_query_executor(engine=engine)


def get_result_explainer(
    services: AppServices = Depends(get_app_services),
    gemini_service: GeminiService = Depends(get_gemini_service),
) -> ResultExplainer:
    """FastAPI dependency returning the shared ``ResultExplainer``."""
    return services.get_result_explainer(gemini_service=gemini_service)


def get_metadata_persistence_service(
    services: AppServices = Depends(get_app_services),
) -> MetadataPersistenceService:
    """FastAPI dependency returning the shared ``MetadataPersistenceService``."""
    return services.get_metadata_persistence_service()


def get_db_health_checker(
    services: AppServices = Depends(get_app_services),
) -> Callable[[], dict[str, Any]]:
    """FastAPI dependency returning a callable PostgreSQL readiness probe."""

    def _probe() -> dict[str, Any]:
        return check_database_connection(
            engine=services.get_engine(),
            settings=services.settings,
        )

    return _probe
