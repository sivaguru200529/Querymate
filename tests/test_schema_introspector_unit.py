"""Offline unit tests for QueryMate Milestone 3 schema introspection service."""

from concurrent.futures import ThreadPoolExecutor
from types import MappingProxyType
from unittest.mock import MagicMock

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError

from backend.config import Settings
from backend.database import DatabaseConnectionError
from backend.models import DatabaseSchema
from backend.services.schema_introspector import (
    SchemaIntrospector,
    clear_schema_cache,
    get_schema_metadata,
)


class _FakeDialect:
    def __init__(self, name: str = "postgresql") -> None:
        self.name = name


class _FakeType:
    def __init__(self, generic_str: str, compiled_str: str | None = None) -> None:
        self._generic = generic_str
        self._compiled = compiled_str

    def compile(self, dialect: object = None) -> str:
        if self._compiled is not None:
            return self._compiled
        return self._generic

    def __str__(self) -> str:
        return self._generic


class _FakeInspector:
    """In-memory SQLAlchemy Inspector double for deterministic unit testing."""

    def __init__(
        self,
        *,
        tables: list[str] | None = None,
        columns: dict[str, list[dict]] | None = None,
        pks: dict[str, dict] | None = None,
        fks: dict[str, list[dict]] | None = None,
        uniques: dict[str, list[dict]] | None = None,
        indexes: dict[str, list[dict]] | None = None,
        checks: dict[str, list[dict]] | None = None,
        table_comments: dict[str, dict] | None = None,
        fail_on_table: str | None = None,
    ) -> None:
        self._tables = tables if tables is not None else []
        self._columns = columns or {}
        self._pks = pks or {}
        self._fks = fks or {}
        self._uniques = uniques or {}
        self._indexes = indexes or {}
        self._checks = checks or {}
        self._table_comments = table_comments or {}
        self._fail_on_table = fail_on_table

    def get_table_names(self, schema: str | None = None) -> list[str]:
        return list(self._tables)

    def get_columns(self, table_name: str, schema: str | None = None) -> list[dict]:
        if self._fail_on_table == table_name:
            raise OperationalError(
                "SELECT pg_attribute",
                {},
                Exception("reflection failure for password=InlineSecret!42"),
            )
        return list(self._columns.get(table_name, []))

    def get_pk_constraint(self, table_name: str, schema: str | None = None) -> dict:
        return dict(self._pks.get(table_name, {"constrained_columns": [], "name": None}))

    def get_foreign_keys(self, table_name: str, schema: str | None = None) -> list[dict]:
        return list(self._fks.get(table_name, []))

    def get_unique_constraints(self, table_name: str, schema: str | None = None) -> list[dict]:
        return list(self._uniques.get(table_name, []))

    def get_indexes(self, table_name: str, schema: str | None = None) -> list[dict]:
        return list(self._indexes.get(table_name, []))

    def get_check_constraints(self, table_name: str, schema: str | None = None) -> list[dict]:
        return list(self._checks.get(table_name, []))

    def get_table_comment(self, table_name: str, schema: str | None = None) -> dict:
        return dict(self._table_comments.get(table_name, {"text": None}))


def _make_mock_engine(
    *,
    database: str = "app_db",
    dialect_name: str = "postgresql",
    password: str = "MockPass!123",
) -> MagicMock:
    engine = MagicMock()
    engine.dialect = _FakeDialect(dialect_name)
    engine.url.drivername = "postgresql+psycopg"
    engine.url.username = "app_user"
    engine.url.password = password
    engine.url.host = "localhost"
    engine.url.port = 5432
    engine.url.database = database
    conn = engine.connect.return_value.__enter__.return_value
    conn.execute.return_value.scalar_one.return_value = database
    return engine


def _build_rich_fake_inspector() -> _FakeInspector:
    return _FakeInspector(
        tables=["invoices", "tenants", "employees", "tenant_profiles", "audit_events"],
        columns={
            "tenants": [
                {
                    "name": "tenant_id",
                    "type": _FakeType("INTEGER"),
                    "nullable": False,
                    "default": None,
                    "autoincrement": True,
                    "identity": {"start": 1},
                    "comment": "Primary tenant key",
                },
                {
                    "name": "slug",
                    "type": _FakeType("VARCHAR(64)"),
                    "nullable": False,
                    "default": None,
                    "autoincrement": False,
                },
            ],
            "tenant_profiles": [
                {
                    "name": "tenant_id",
                    "type": _FakeType("INTEGER"),
                    "nullable": False,
                    "default": None,
                    "autoincrement": False,
                },
                {
                    "name": "billing_email",
                    "type": _FakeType("VARCHAR(255)"),
                    "nullable": False,
                    "default": None,
                    "autoincrement": False,
                },
                {
                    "name": "alt_code",
                    "type": _FakeType("VARCHAR(50)"),
                    "nullable": True,
                    "default": None,
                    "autoincrement": False,
                },
                {
                    "name": "region_tag",
                    "type": _FakeType("VARCHAR(20)"),
                    "nullable": True,
                    "default": None,
                    "autoincrement": False,
                },
            ],
            "invoices": [
                {
                    "name": "tenant_id",
                    "type": _FakeType("INTEGER"),
                    "nullable": False,
                    "default": None,
                    "autoincrement": False,
                },
                {
                    "name": "invoice_no",
                    "type": _FakeType("INTEGER"),
                    "nullable": False,
                    "default": None,
                    "autoincrement": False,
                },
                {
                    "name": "issued_at",
                    "type": _FakeType("TIMESTAMP", "TIMESTAMP WITH TIME ZONE"),
                    "nullable": False,
                    "default": "CURRENT_TIMESTAMP",
                    "autoincrement": False,
                },
                {
                    "name": "total",
                    "type": _FakeType("NUMERIC(12, 2)"),
                    "nullable": False,
                    "default": "0.00",
                    "autoincrement": False,
                },
            ],
            "employees": [
                {
                    "name": "emp_id",
                    "type": _FakeType("INTEGER"),
                    "nullable": False,
                    "default": None,
                    "autoincrement": True,
                    "identity": {"start": 1},
                },
                {
                    "name": "manager_id",
                    "type": _FakeType("INTEGER"),
                    "nullable": True,
                    "default": None,
                    "autoincrement": False,
                },
            ],
            "audit_events": [
                {
                    "name": "payload",
                    "type": _FakeType("JSONB"),
                    "nullable": False,
                    "default": None,
                    "autoincrement": False,
                }
            ],
        },
        pks={
            "tenants": {"constrained_columns": ["tenant_id"], "name": "pk_tenants"},
            "tenant_profiles": {
                "constrained_columns": ["tenant_id"],
                "name": "pk_tenant_profiles",
            },
            "invoices": {
                "constrained_columns": ["tenant_id", "invoice_no"],
                "name": "pk_invoices",
            },
            "employees": {"constrained_columns": ["emp_id"], "name": "pk_employees"},
            "audit_events": {"constrained_columns": [], "name": None},
        },
        fks={
            "tenant_profiles": [
                {
                    "name": "fk_profile_tenant",
                    "constrained_columns": ["tenant_id"],
                    "referred_schema": "custom",
                    "referred_table": "tenants",
                    "referred_columns": ["tenant_id"],
                    "options": {"ondelete": "CASCADE"},
                }
            ],
            "invoices": [
                {
                    "name": "fk_invoice_tenant",
                    "constrained_columns": ["tenant_id"],
                    "referred_schema": "custom",
                    "referred_table": "tenants",
                    "referred_columns": ["tenant_id"],
                    "options": {"ondelete": "RESTRICT", "onupdate": "CASCADE"},
                }
            ],
            "employees": [
                {
                    "name": "fk_emp_manager",
                    "constrained_columns": ["manager_id"],
                    "referred_schema": "custom",
                    "referred_table": "employees",
                    "referred_columns": ["emp_id"],
                    "options": {"ondelete": "SET NULL"},
                }
            ],
        },
        uniques={
            "tenants": [{"name": "uq_tenants_slug", "column_names": ["slug"]}],
        },
        indexes={
            "tenant_profiles": [
                {
                    "name": "uq_idx_billing_email",
                    "unique": True,
                    "column_names": ["billing_email"],
                },
                {
                    "name": "uq_idx_partial_alt_code",
                    "unique": True,
                    "column_names": ["alt_code"],
                    "dialect_options": {"postgresql_where": "alt_code IS NOT NULL"},
                },
                {
                    "name": "uq_idx_expr_region",
                    "unique": True,
                    "column_names": [None],
                    "expressions": ["lower((region_tag)::text)"],
                },
                {
                    "name": "uq_idx_mixed_expr_partial_check",
                    "unique": True,
                    "column_names": ["region_tag", None],
                    "expressions": ["region_tag", "lower((alt_code)::text)"],
                },
            ],
            "invoices": [
                {
                    "name": "idx_invoices_issued_at",
                    "unique": False,
                    "column_names": ["issued_at"],
                }
            ],
        },
        checks={
            "invoices": [
                {"name": "chk_invoices_total_nonneg", "sqltext": "total >= 0::numeric"}
            ]
        },
        table_comments={"tenants": {"text": "Top-level customer tenants"}},
    )


def test_dynamic_table_column_key_constraint_and_relationship_extraction(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_inspector = _build_rich_fake_inspector()
    monkeypatch.setattr("backend.services.schema_introspector.inspect", lambda _e: fake_inspector)

    engine = _make_mock_engine(database="custom_analytics")
    settings = Settings(_env_file=None, db_schema="custom", schema_cache_ttl_seconds=300)
    introspector = SchemaIntrospector(engine=engine, settings=settings)

    schema = introspector.introspect()

    assert isinstance(schema, DatabaseSchema)
    assert schema.database_name == "custom_analytics"
    assert schema.schema_name == "custom"
    assert schema.dialect == "postgresql"
    assert schema.table_names == (
        "audit_events",
        "employees",
        "invoices",
        "tenant_profiles",
        "tenants",
    )

    tenants = schema.get_table("tenants")
    assert tenants is not None
    assert tenants.comment == "Top-level customer tenants"
    assert tenants.columns[0].is_identity is True
    assert tenants.columns[0].is_primary_key is True
    assert tenants.columns[0].comment == "Primary tenant key"
    assert tenants.columns[1].is_unique is True

    invoices = schema.get_table("invoices")
    assert invoices is not None
    assert invoices.primary_key == ("tenant_id", "invoice_no")
    issued_col = next(c for c in invoices.columns if c.name == "issued_at")
    assert issued_col.data_type == "TIMESTAMP WITH TIME ZONE"
    assert issued_col.default == "CURRENT_TIMESTAMP"
    assert invoices.foreign_keys[0].on_delete == "RESTRICT"
    assert invoices.foreign_keys[0].on_update == "CASCADE"
    assert invoices.check_constraints[0].constraint_name == "chk_invoices_total_nonneg"

    # Partial and expression unique indexes must not mark columns as universally unique.
    profiles = schema.get_table("tenant_profiles")
    assert profiles is not None
    cols_by_name = {c.name: c for c in profiles.columns}
    assert cols_by_name["billing_email"].is_unique is True
    assert cols_by_name["alt_code"].is_unique is False
    assert cols_by_name["region_tag"].is_unique is False
    idx_by_name = {i.name: i for i in profiles.indexes}
    assert idx_by_name["uq_idx_partial_alt_code"].is_partial is True
    assert idx_by_name["uq_idx_expr_region"].is_expression is True
    assert idx_by_name["uq_idx_expr_region"].columns == ()

    # Primary-key-less table is supported.
    audit_events = schema.get_table("audit_events")
    assert audit_events is not None
    assert audit_events.primary_key == ()

    # Relationships distinguish one_to_one, many_to_one, one_to_many, and self-referential FKs.
    rels = {(r.from_table, r.to_table, r.relationship_type) for r in schema.relationships}
    assert ("tenant_profiles", "tenants", "one_to_one") in rels
    assert ("tenants", "tenant_profiles", "one_to_one") in rels
    assert ("invoices", "tenants", "many_to_one") in rels
    assert ("tenants", "invoices", "one_to_many") in rels
    assert ("employees", "employees", "many_to_one") in rels
    assert ("employees", "employees", "one_to_many") in rels

    # Result remains deeply immutable and JSON-serializable.
    assert isinstance(schema.tables, MappingProxyType)
    reloaded = DatabaseSchema.model_validate_json(schema.model_dump_json())
    assert reloaded == schema


def test_composite_one_to_one_and_partial_fk_index_classification(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_inspector = _FakeInspector(
        tables=["parent", "child_unique", "child_partial_unique"],
        columns={
            "parent": [
                {"name": "k1", "type": _FakeType("INTEGER"), "nullable": False},
                {"name": "k2", "type": _FakeType("INTEGER"), "nullable": False},
            ],
            "child_unique": [
                {"name": "k1", "type": _FakeType("INTEGER"), "nullable": False},
                {"name": "k2", "type": _FakeType("INTEGER"), "nullable": False},
            ],
            "child_partial_unique": [
                {"name": "id", "type": _FakeType("INTEGER"), "nullable": False},
                {"name": "k1", "type": _FakeType("INTEGER"), "nullable": False},
                {"name": "k2", "type": _FakeType("INTEGER"), "nullable": False},
            ],
        },
        pks={
            "parent": {"constrained_columns": ["k1", "k2"]},
            "child_unique": {"constrained_columns": []},
            "child_partial_unique": {"constrained_columns": ["id"]},
        },
        fks={
            "child_unique": [
                {
                    "name": "fk_child_unique_parent",
                    "constrained_columns": ["k1", "k2"],
                    "referred_table": "parent",
                    "referred_columns": ["k1", "k2"],
                }
            ],
            "child_partial_unique": [
                {
                    "name": "fk_child_partial_parent",
                    "constrained_columns": ["k1", "k2"],
                    "referred_table": "parent",
                    "referred_columns": ["k1", "k2"],
                }
            ],
        },
        uniques={
            "child_unique": [{"name": "uq_child_pair", "column_names": ["k1", "k2"]}],
        },
        indexes={
            "child_partial_unique": [
                {
                    "name": "uq_partial_pair",
                    "unique": True,
                    "column_names": ["k1", "k2"],
                    "dialect_options": {"postgresql_where": "k1 > 0"},
                }
            ]
        },
    )
    monkeypatch.setattr("backend.services.schema_introspector.inspect", lambda _e: fake_inspector)

    schema = SchemaIntrospector(
        engine=_make_mock_engine(),
        settings=Settings(_env_file=None),
    ).introspect()

    rels = {(r.from_table, r.to_table, r.relationship_type) for r in schema.relationships}
    assert ("child_unique", "parent", "one_to_one") in rels
    assert ("parent", "child_unique", "one_to_one") in rels
    # Partial unique index on (k1, k2) must NOT promote the FK to one_to_one.
    assert ("child_partial_unique", "parent", "many_to_one") in rels
    assert ("parent", "child_partial_unique", "one_to_many") in rels


def test_empty_schema_returns_empty_database_schema(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    empty_inspector = _FakeInspector(tables=[])
    monkeypatch.setattr("backend.services.schema_introspector.inspect", lambda _e: empty_inspector)

    schema = SchemaIntrospector(
        engine=_make_mock_engine(database="empty_db"),
        settings=Settings(_env_file=None, db_schema="reporting"),
    ).introspect()

    assert schema.database_name == "empty_db"
    assert schema.schema_name == "reporting"
    assert schema.table_names == ()
    assert schema.relationships == ()


def test_dialect_without_check_constraints_or_comments_supported(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _MinimalInspector:
        def get_table_names(self, schema: str | None = None) -> list[str]:
            return ["logs"]

        def get_columns(self, table_name: str, schema: str | None = None) -> list[dict]:
            return [{"name": "id", "type": _FakeType("INTEGER"), "nullable": False}]

        def get_pk_constraint(self, table_name: str, schema: str | None = None) -> dict:
            return {"constrained_columns": ["id"]}

        def get_foreign_keys(self, table_name: str, schema: str | None = None) -> list[dict]:
            return []

        def get_unique_constraints(self, table_name: str, schema: str | None = None) -> list[dict]:
            return []

        def get_indexes(self, table_name: str, schema: str | None = None) -> list[dict]:
            return []

        def get_check_constraints(self, table_name: str, schema: str | None = None) -> list[dict]:
            raise NotImplementedError

        def get_table_comment(self, table_name: str, schema: str | None = None) -> dict:
            raise NotImplementedError

    monkeypatch.setattr("backend.services.schema_introspector.inspect", lambda _e: _MinimalInspector())

    sqlite_engine = create_engine("sqlite:///:memory:")
    try:
        schema = SchemaIntrospector(
            engine=sqlite_engine,
            settings=Settings(_env_file=None),
        ).introspect()
    finally:
        sqlite_engine.dispose()

    assert schema.dialect == "sqlite"
    assert schema.database_name == ":memory:"
    assert schema.table_names == ("logs",)
    assert schema.get_table("logs").check_constraints == ()  # type: ignore[union-attr]


def test_connection_and_reflection_errors_scrub_credentials_and_preserve_bugs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secret_pw = "IntrospectSecret!777"
    settings = Settings(
        _env_file=None,
        DATABASE_URL=f"postgresql+psycopg://querymate_app:{secret_pw}@localhost:5432/querymate_db",
    )
    engine = _make_mock_engine(password=secret_pw)

    # 1. Failure during inspect(engine) itself.
    def _failing_inspect(_eng: object) -> object:
        raise OperationalError(
            "CONNECT",
            {},
            Exception(
                f"password authentication failed for "
                f"postgresql+psycopg://querymate_app:{secret_pw}@localhost:5432/querymate_db"
            ),
        )

    monkeypatch.setattr("backend.services.schema_introspector.inspect", _failing_inspect)
    introspector = SchemaIntrospector(engine=engine, settings=settings)

    with pytest.raises(DatabaseConnectionError) as exc_info:
        introspector.introspect()
    assert secret_pw not in str(exc_info.value)
    assert "authentication failed" in str(exc_info.value).lower()
    # Failed introspection must not populate cache.
    assert len(introspector._cache) == 0

    # 2. Failure during mid-reflection operation (get_columns).
    failing_mid_inspector = _FakeInspector(tables=["orders"], fail_on_table="orders")
    monkeypatch.setattr(
        "backend.services.schema_introspector.inspect",
        lambda _e: failing_mid_inspector,
    )
    with pytest.raises(DatabaseConnectionError) as mid_exc:
        introspector.introspect()
    assert "InlineSecret!42" not in str(mid_exc.value)
    assert secret_pw not in str(mid_exc.value)
    assert len(introspector._cache) == 0

    # 3. Unexpected programming errors must NOT be swallowed.
    def _buggy_inspect(_eng: object) -> object:
        raise RuntimeError("unexpected programming bug")

    monkeypatch.setattr("backend.services.schema_introspector.inspect", _buggy_inspect)
    with pytest.raises(RuntimeError, match="unexpected programming bug"):
        introspector.introspect()


def test_caching_ttl_force_refresh_clear_and_failure_recovery(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = [100.0]
    monkeypatch.setattr("backend.services.schema_introspector.time.monotonic", lambda: now[0])

    inspect_calls = 0
    should_fail = False
    inspector = _FakeInspector(
        tables=["items"],
        columns={"items": [{"name": "id", "type": _FakeType("INTEGER"), "nullable": False}]},
        pks={"items": {"constrained_columns": ["id"]}},
    )

    def _counting_inspect(_eng: object) -> _FakeInspector:
        nonlocal inspect_calls
        inspect_calls += 1
        if should_fail:
            raise OperationalError("SELECT 1", {}, Exception("connection refused"))
        return inspector

    monkeypatch.setattr("backend.services.schema_introspector.inspect", _counting_inspect)

    secret_pw = "CacheKeySecret!99"
    engine = _make_mock_engine(password=secret_pw)
    settings = Settings(
        _env_file=None,
        DATABASE_URL=f"postgresql+psycopg://querymate_app:{secret_pw}@localhost:5432/querymate_db",
        schema_cache_ttl_seconds=300,
    )
    introspector = SchemaIntrospector(engine=engine, settings=settings)

    # Initial miss -> populates cache.
    first = introspector.introspect()
    assert inspect_calls == 1

    # Cache keys must never store credentials or passwords.
    for key in introspector._cache:
        assert secret_pw not in repr(key)

    # Cache hit within TTL.
    now[0] += 100.0
    second = introspector.introspect()
    assert inspect_calls == 1
    assert second is first

    # Force refresh bypasses cache.
    third = introspector.introspect(force_refresh=True)
    assert inspect_calls == 2
    assert third is not first

    # TTL expiration triggers refresh.
    now[0] += 301.0
    fourth = introspector.introspect()
    assert inspect_calls == 3

    # Clear cache forces next call to re-introspect.
    introspector.clear_cache()
    fifth = introspector.introspect()
    assert inspect_calls == 4
    assert fifth is not fourth

    # TTL=0 disables caching altogether.
    introspector.introspect(cache_ttl_seconds=0)
    introspector.introspect(cache_ttl_seconds=0)
    assert inspect_calls == 6

    # Failed introspection is never cached and recovers cleanly on next call.
    introspector.clear_cache()
    should_fail = True
    with pytest.raises(DatabaseConnectionError):
        introspector.introspect()
    assert len(introspector._cache) == 0

    should_fail = False
    recovered = introspector.introspect()
    assert recovered.table_names == ("items",)
    assert len(introspector._cache) == 1


def test_cache_isolation_across_engines_and_schemas_and_thread_safety(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    insp_a = _FakeInspector(
        tables=["alpha"],
        columns={"alpha": [{"name": "id", "type": _FakeType("INTEGER"), "nullable": False}]},
        pks={"alpha": {"constrained_columns": ["id"]}},
    )
    insp_b = _FakeInspector(
        tables=["beta"],
        columns={"beta": [{"name": "id", "type": _FakeType("INTEGER"), "nullable": False}]},
        pks={"beta": {"constrained_columns": ["id"]}},
    )

    eng_a = _make_mock_engine(database="db_a", password="SecretA")
    eng_b = _make_mock_engine(database="db_b", password="SecretB")

    def _inspect_router(engine: object) -> _FakeInspector:
        if engine is eng_a:
            return insp_a
        if engine is eng_b:
            return insp_b
        raise AssertionError("Unexpected engine")

    monkeypatch.setattr("backend.services.schema_introspector.inspect", _inspect_router)

    clear_schema_cache()
    try:
        settings = Settings(_env_file=None, schema_cache_ttl_seconds=300)
        schema_a = get_schema_metadata(engine=eng_a, settings=settings, schema_name="public")
        schema_b = get_schema_metadata(engine=eng_b, settings=settings, schema_name="public")
        schema_a_analytics = get_schema_metadata(
            engine=eng_a, settings=settings, schema_name="analytics"
        )

        assert schema_a.table_names == ("alpha",)
        assert schema_b.table_names == ("beta",)
        assert schema_a_analytics.schema_name == "analytics"
        assert schema_a is not schema_b
        assert schema_a is not schema_a_analytics

        # Concurrent reads across threads succeed safely.
        with ThreadPoolExecutor(max_workers=6) as pool:
            futures = [
                pool.submit(
                    get_schema_metadata,
                    engine=eng_a if idx % 2 == 0 else eng_b,
                    settings=settings,
                    schema_name="public",
                )
                for idx in range(12)
            ]
            results = [f.result() for f in futures]
        assert all(
            r.table_names == ("alpha",) if idx % 2 == 0 else r.table_names == ("beta",)
            for idx, r in enumerate(results)
        )
    finally:
        clear_schema_cache()
