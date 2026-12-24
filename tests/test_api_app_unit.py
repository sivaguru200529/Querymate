"""Offline unit tests for FastAPI app factory, lifespan, DI, CORS, and request IDs."""

from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from pydantic import SecretStr
import pytest

from backend.api.dependencies import (
    AppServices,
    get_db_engine,
    get_query_executor,
    get_schema_introspector,
    get_sql_validator,
)
from backend.api.errors import DEFAULT_REQUEST_ID_HEADER
from backend.config import Settings
from backend.main import APP_TITLE, APP_VERSION, create_app


def _offline_settings(**overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "_env_file": None,
        "database_url": SecretStr(
            "postgresql+psycopg://app_user:fake_pass@localhost:5432/querymate_db"
        ),
        "google_api_key": None,
        "gemini_model": None,
        "api_cors_origins": (),
    }
    defaults.update(overrides)
    return Settings(**defaults)  # type: ignore[arg-type]


class TestAppFactoryAndOpenAPI:
    def test_create_app_metadata_and_stage3_routes_only(self) -> None:
        app = create_app(settings=_offline_settings())
        assert app.title == APP_TITLE
        assert app.version == APP_VERSION

        schema = app.openapi()
        paths = set(schema["paths"].keys())
        assert "/health/live" in paths
        assert "/health" in paths
        assert "/api/v1/schema" in paths
        assert "/api/v1/query" in paths

    def test_app_creation_does_not_connect_db_or_init_gemini(self) -> None:
        with (
            patch("backend.database.create_engine") as mock_create_engine,
            patch("backend.api.dependencies.GeminiService") as mock_gemini,
        ):
            app = create_app(
                settings=_offline_settings(database_url=None, google_api_key=None)
            )
            with TestClient(app) as client:
                resp = client.get("/health/live")
            assert resp.status_code == 200
            mock_create_engine.assert_not_called()
            mock_gemini.assert_not_called()


class TestLifespanAndSingletons:
    def test_shared_engine_disposed_on_shutdown_when_acquired(self) -> None:
        fake_engine = MagicMock()
        app = create_app(settings=_offline_settings())
        with (
            patch("backend.api.dependencies.get_engine", return_value=fake_engine) as mock_get,
            patch("backend.api.dependencies.dispose_engine") as mock_dispose,
        ):
            with TestClient(app):
                resolved = app.state.services.get_engine()
                assert resolved is fake_engine
            mock_get.assert_called_once()
            mock_dispose.assert_called_once()

    def test_external_engine_override_not_disposed_by_default(self) -> None:
        fake_engine = MagicMock()
        app = create_app(settings=_offline_settings(), engine=fake_engine)
        with patch("backend.api.dependencies.dispose_engine") as mock_dispose:
            with TestClient(app):
                assert app.state.services.get_engine() is fake_engine
            mock_dispose.assert_not_called()

    def test_services_share_query_executor_introspector_and_validator(self) -> None:
        fake_engine = MagicMock()
        services = AppServices(settings=_offline_settings(), engine_override=fake_engine)

        ex1 = services.get_query_executor()
        ex2 = services.get_query_executor()
        assert ex1 is ex2

        si1 = services.get_schema_introspector()
        si2 = services.get_schema_introspector()
        assert si1 is si2

        val1 = services.get_sql_validator()
        val2 = services.get_sql_validator()
        assert val1 is val2

        # Shutdown clears cache and resets singletons cleanly.
        with patch.object(si1, "clear_cache") as mock_clear:
            services.shutdown()
            mock_clear.assert_called_once()

    def test_dependency_overrides_supported(self) -> None:
        fake_engine = MagicMock()
        fake_introspector = MagicMock()
        fake_executor = MagicMock()
        fake_validator = MagicMock()

        app = create_app(settings=_offline_settings())
        app.dependency_overrides[get_db_engine] = lambda: fake_engine
        app.dependency_overrides[get_schema_introspector] = lambda: fake_introspector
        app.dependency_overrides[get_query_executor] = lambda: fake_executor
        app.dependency_overrides[get_sql_validator] = lambda: fake_validator

        assert app.dependency_overrides[get_db_engine]() is fake_engine
        assert app.dependency_overrides[get_schema_introspector]() is fake_introspector
        assert app.dependency_overrides[get_query_executor]() is fake_executor
        assert app.dependency_overrides[get_sql_validator]() is fake_validator

    def test_default_engine_reuses_singletons_while_override_isolates(self) -> None:
        default_engine = MagicMock()
        override_engine = MagicMock()
        services = AppServices(
            settings=_offline_settings(), engine_override=default_engine
        )
        assert (
            services.get_schema_introspector(engine=default_engine)
            is services.get_schema_introspector(engine=default_engine)
        )
        assert (
            services.get_query_executor(engine=default_engine)
            is services.get_query_executor(engine=default_engine)
        )
        assert (
            services.get_schema_introspector(engine=override_engine)
            is not services.get_schema_introspector(engine=default_engine)
        )
        assert (
            services.get_query_executor(engine=override_engine)
            is not services.get_query_executor(engine=default_engine)
        )


class TestCORSAndRequestIDMiddleware:
    def test_cors_disabled_by_default(self) -> None:
        app = create_app(settings=_offline_settings(api_cors_origins=()))
        with TestClient(app) as client:
            resp = client.get(
                "/health/live",
                headers={"Origin": "http://localhost:8501"},
            )
        assert resp.status_code == 200
        assert "access-control-allow-origin" not in resp.headers

    def test_cors_allows_configured_origin_and_blocks_others(self) -> None:
        app = create_app(
            settings=_offline_settings(api_cors_origins=("http://localhost:8501",))
        )
        with TestClient(app) as client:
            allowed = client.options(
                "/health/live",
                headers={
                    "Origin": "http://localhost:8501",
                    "Access-Control-Request-Method": "GET",
                },
            )
            blocked = client.options(
                "/health/live",
                headers={
                    "Origin": "https://evil.example.com",
                    "Access-Control-Request-Method": "GET",
                },
            )
        assert allowed.headers.get("access-control-allow-origin") == "http://localhost:8501"
        assert allowed.headers.get("access-control-allow-credentials") == "true"
        assert DEFAULT_REQUEST_ID_HEADER in allowed.headers
        assert blocked.headers.get("access-control-allow-origin") is None

    def test_request_id_generation_propagation_and_sanitization(self) -> None:
        app = create_app(settings=_offline_settings())
        with TestClient(app) as client:
            generated = client.get("/health/live")
            propagated = client.get(
                "/health/live", headers={DEFAULT_REQUEST_ID_HEADER: "client-req_123.abc"}
            )
            replaced = client.get(
                "/health/live",
                headers={DEFAULT_REQUEST_ID_HEADER: "bad id <script>alert(1)</script>"},
            )
            not_found = client.get(
                "/no-such-route", headers={DEFAULT_REQUEST_ID_HEADER: "err-req-42"}
            )

        assert generated.headers[DEFAULT_REQUEST_ID_HEADER].startswith("req_")
        assert propagated.headers[DEFAULT_REQUEST_ID_HEADER] == "client-req_123.abc"
        assert replaced.headers[DEFAULT_REQUEST_ID_HEADER].startswith("req_")
        assert not_found.status_code == 404
        assert not_found.headers[DEFAULT_REQUEST_ID_HEADER] == "err-req-42"
        assert not_found.json()["error"]["request_id"] == "err-req-42"

    @pytest.mark.parametrize("bad_origin", ["*"])
    def test_create_app_rejects_wildcard_origin_if_bypassed(
        self, bad_origin: str
    ) -> None:
        settings = _offline_settings()
        object.__setattr__(settings, "api_cors_origins", (bad_origin,))
        with pytest.raises(ValueError, match="Wildcard"):
            create_app(settings=settings)
