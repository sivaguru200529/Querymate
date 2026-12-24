"""Offline unit tests for GET /health/live and GET /health endpoints."""

from unittest.mock import patch

from fastapi.testclient import TestClient
from pydantic import SecretStr

from backend.api.dependencies import get_db_health_checker
from backend.api.errors import DEFAULT_REQUEST_ID_HEADER
from backend.config import Settings
from backend.database import DatabaseConnectionError
from backend.main import create_app


def _settings(*, api_key: str | None = None, model: str | None = None) -> Settings:
    return Settings(
        _env_file=None,
        database_url=SecretStr(
            "postgresql+psycopg://querymate_app:TOP_SECRET_PW@localhost:5432/querymate_db"
        ),
        google_api_key=SecretStr(api_key) if api_key else None,
        gemini_model=model,
    )


class TestHealthEndpoints:
    def test_liveness_returns_ok_without_db_or_llm(self) -> None:
        app = create_app(settings=_settings())
        with (
            patch("backend.api.dependencies.check_database_connection") as mock_db,
            patch("backend.api.dependencies.GeminiService") as mock_gemini,
        ):
            with TestClient(app) as client:
                resp = client.get("/health/live")

        assert resp.status_code == 200
        assert resp.json() == {"status": "ok"}
        assert DEFAULT_REQUEST_ID_HEADER in resp.headers
        mock_db.assert_not_called()
        mock_gemini.assert_not_called()

    def test_health_ready_ok_when_db_and_llm_configured(self) -> None:
        app = create_app(
            settings=_settings(
                api_key="AIzaSyFakeSecretValue123456",
                model="gemini-3.5-flash-lite",
            )
        )
        app.dependency_overrides[get_db_health_checker] = lambda: lambda: {
            "status": "ok",
            "database": "querymate_db",
            "user": "querymate_app",
            "version": "PostgreSQL 17.12 on x86_64-windows",
        }
        with (
            patch("backend.api.dependencies.GeminiService") as mock_gemini,
            TestClient(app) as client,
        ):
            resp = client.get("/health")

        assert resp.status_code == 200
        assert DEFAULT_REQUEST_ID_HEADER in resp.headers
        data = resp.json()
        assert data["status"] == "ok"
        assert data["database"] == {
            "status": "ok",
            "database": "querymate_db",
            "error": None,
        }
        assert data["llm"]["model"] == "gemini-3.5-flash-lite"
        assert data["llm"]["api_key_configured"] is True

        raw_text = resp.text
        for forbidden in (
            "PostgreSQL 17.12",
            "version",
            "querymate_app",
            "localhost",
            "5432",
            "TOP_SECRET_PW",
            "AIzaSyFakeSecretValue123456",
        ):
            assert forbidden not in raw_text
        mock_gemini.assert_not_called()

    def test_health_degraded_when_db_ok_but_llm_missing(self) -> None:
        app = create_app(settings=_settings(api_key=None, model=None))
        app.dependency_overrides[get_db_health_checker] = lambda: lambda: {
            "status": "ok",
            "database": "querymate_db",
        }
        with TestClient(app) as client:
            resp = client.get("/health")

        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "degraded"
        assert data["llm"]["api_key_configured"] is False
        assert data["llm"]["model"] == "<unset>"

    def test_health_returns_503_and_scrubs_secrets_when_db_unavailable(self) -> None:
        app = create_app(settings=_settings(api_key="AIzaSyFakeKey123456", model="m"))

        def _failing_probe() -> dict[str, str]:
            raise DatabaseConnectionError(
                "Connection failed: postgresql+psycopg://querymate_app:TOP_SECRET_PW@localhost:5432/querymate_db"
            )

        app.dependency_overrides[get_db_health_checker] = lambda: _failing_probe
        with TestClient(app) as client:
            resp = client.get("/health")

        assert resp.status_code == 503
        assert DEFAULT_REQUEST_ID_HEADER in resp.headers
        data = resp.json()
        assert data["status"] == "unavailable"
        assert data["database"]["status"] == "unavailable"
        assert data["database"]["error"] is not None
        assert "TOP_SECRET_PW" not in resp.text
        assert "AIzaSyFakeKey123456" not in resp.text

    def test_health_returns_503_on_unexpected_probe_exception(self) -> None:
        app = create_app(settings=_settings())

        def _boom_probe() -> dict[str, str]:
            raise RuntimeError("INTERNAL_CRASH_SECRET_PW")

        app.dependency_overrides[get_db_health_checker] = lambda: _boom_probe
        with TestClient(app) as client:
            resp = client.get("/health")

        assert resp.status_code == 503
        assert resp.json()["status"] == "unavailable"
        assert "INTERNAL_CRASH_SECRET_PW" not in resp.text
