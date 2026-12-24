"""Offline unit tests for GET /api/v1/schema endpoint."""

from datetime import datetime, timezone
from unittest.mock import MagicMock

from fastapi.testclient import TestClient
from pydantic import SecretStr

from backend.api.dependencies import get_schema_introspector
from backend.api.errors import DEFAULT_REQUEST_ID_HEADER
from backend.config import Settings
from backend.database import DatabaseConnectionError
from backend.main import create_app
from backend.models import (
    CheckConstraintMetadata,
    ColumnMetadata,
    DatabaseSchema,
    ForeignKeyMetadata,
    IndexMetadata,
    RelationshipMetadata,
    TableMetadata,
    UniqueConstraintMetadata,
)


def _settings() -> Settings:
    return Settings(
        _env_file=None,
        database_url=SecretStr(
            "postgresql+psycopg://querymate_app:SECRET_PW@localhost:5432/querymate_db"
        ),
    )


def _sample_schema(schema_name: str = "public") -> DatabaseSchema:
    customers = TableMetadata(
        schema_name=schema_name,
        table_name="customers",
        comment="HIDDEN_TABLE_COMMENT",
        columns=(
            ColumnMetadata(
                name="customer_id",
                data_type="integer",
                nullable=False,
                default="nextval('secret_seq')",
                is_primary_key=True,
                comment="HIDDEN_COL_COMMENT",
            ),
            ColumnMetadata(
                name="email",
                data_type="character varying(255)",
                nullable=False,
                is_unique=True,
            ),
        ),
        primary_key=("customer_id",),
        primary_key_name="customers_pkey",
        unique_constraints=(
            UniqueConstraintMetadata(constraint_name="uq_customers_email", columns=("email",)),
        ),
        indexes=(
            IndexMetadata(name="idx_hidden_email", columns=("email",), unique=True),
        ),
        check_constraints=(
            CheckConstraintMetadata(
                constraint_name="chk_email", sqltext="length(email) > 3"
            ),
        ),
    )
    orders = TableMetadata(
        schema_name=schema_name,
        table_name="orders",
        columns=(
            ColumnMetadata(name="order_id", data_type="integer", nullable=False, is_primary_key=True),
            ColumnMetadata(name="customer_id", data_type="integer", nullable=False),
        ),
        primary_key=("order_id",),
        foreign_keys=(
            ForeignKeyMetadata(
                constraint_name="fk_orders_customers",
                constrained_columns=("customer_id",),
                referred_schema=schema_name,
                referred_table="customers",
                referred_columns=("customer_id",),
            ),
        ),
    )
    return DatabaseSchema(
        database_name="querymate_db",
        schema_name=schema_name,
        tables={"customers": customers, "orders": orders},
        relationships=(
            RelationshipMetadata(
                from_table="orders",
                from_columns=("customer_id",),
                to_table="customers",
                to_columns=("customer_id",),
                relationship_type="many_to_one",
                constraint_name="fk_orders_customers",
            ),
        ),
        introspected_at=datetime(2026, 12, 24, 8, 30, tzinfo=timezone.utc),
    )


class TestSchemaEndpoint:
    def test_returns_sanitized_schema_metadata(self) -> None:
        fake_introspector = MagicMock()
        fake_introspector.introspect.return_value = _sample_schema()

        app = create_app(settings=_settings())
        app.dependency_overrides[get_schema_introspector] = lambda: fake_introspector

        with TestClient(app) as client:
            resp = client.get("/api/v1/schema")

        assert resp.status_code == 200
        assert DEFAULT_REQUEST_ID_HEADER in resp.headers
        fake_introspector.introspect.assert_called_once_with(
            schema_name=None, force_refresh=False
        )

        payload = resp.json()
        assert payload["database_name"] == "querymate_db"
        assert payload["schema_name"] == "public"
        assert payload["table_count"] == 2
        assert [t["table_name"] for t in payload["tables"]] == ["customers", "orders"]

        raw = resp.text
        for forbidden in (
            "HIDDEN_TABLE_COMMENT",
            "HIDDEN_COL_COMMENT",
            "nextval('secret_seq')",
            "idx_hidden_email",
            "SECRET_PW",
            "localhost",
            "5432",
        ):
            assert forbidden not in raw

        customers_table = payload["tables"][0]
        assert "indexes" not in customers_table
        assert "comment" not in customers_table
        for col in customers_table["columns"]:
            assert "default" not in col
            assert "comment" not in col

    def test_forwards_schema_name_and_refresh_params(self) -> None:
        fake_introspector = MagicMock()
        fake_introspector.introspect.return_value = _sample_schema("analytics")

        app = create_app(settings=_settings())
        app.dependency_overrides[get_schema_introspector] = lambda: fake_introspector

        with TestClient(app) as client:
            resp = client.get("/api/v1/schema?schema_name=analytics&refresh=true")

        assert resp.status_code == 200
        assert resp.json()["schema_name"] == "analytics"
        fake_introspector.introspect.assert_called_once_with(
            schema_name="analytics", force_refresh=True
        )

    def test_invalid_schema_name_returns_422_envelope(self) -> None:
        fake_introspector = MagicMock()
        app = create_app(settings=_settings())
        app.dependency_overrides[get_schema_introspector] = lambda: fake_introspector

        with TestClient(app) as client:
            blank_resp = client.get("/api/v1/schema?schema_name=%20%20%20")
            long_resp = client.get(f"/api/v1/schema?schema_name={'a' * 129}")
            ctrl_resp = client.get("/api/v1/schema?schema_name=pub%00lic")

        for resp in (blank_resp, long_resp, ctrl_resp):
            assert resp.status_code == 422
            assert DEFAULT_REQUEST_ID_HEADER in resp.headers
            assert resp.json()["error"]["code"] == "INVALID_REQUEST"
        fake_introspector.introspect.assert_not_called()

    def test_database_unavailable_returns_503_sanitized(self) -> None:
        fake_introspector = MagicMock()
        fake_introspector.introspect.side_effect = DatabaseConnectionError(
            "Unable to connect postgresql+psycopg://querymate_app:SECRET_PW@localhost:5432/querymate_db"
        )
        app = create_app(settings=_settings())
        app.dependency_overrides[get_schema_introspector] = lambda: fake_introspector

        with TestClient(app) as client:
            resp = client.get("/api/v1/schema")

        assert resp.status_code == 503
        assert DEFAULT_REQUEST_ID_HEADER in resp.headers
        body = resp.json()
        assert body["error"]["code"] == "DATABASE_UNAVAILABLE"
        assert "SECRET_PW" not in resp.text
