"""Live read-only PostgreSQL integration tests for QueryMate Milestone 3."""

from collections.abc import Generator
from types import MappingProxyType

import pytest
from sqlalchemy import text
from sqlalchemy.engine import Engine

from backend.config import DatabaseConfigError, Settings, get_settings
from backend.database import DatabaseConnectionError, create_db_engine
from backend.models import DatabaseSchema
from backend.services.schema_introspector import (
    SchemaIntrospector,
    clear_schema_cache,
    get_schema_metadata,
)


@pytest.fixture(scope="module")
def db_engine() -> Generator[Engine, None, None]:
    """Provide a pooled SQLAlchemy engine for live PostgreSQL schema verification."""
    get_settings.cache_clear()
    settings = get_settings()
    try:
        settings.get_validated_database_url()
    except DatabaseConfigError as exc:
        pytest.skip(f"Live PostgreSQL schema tests skipped: {exc}")

    clear_schema_cache()
    engine = create_db_engine(settings)
    try:
        yield engine
    finally:
        clear_schema_cache()
        engine.dispose()


def test_live_schema_discovers_all_querymate_tables_and_dynamic_db_name(
    db_engine: Engine,
) -> None:
    with db_engine.connect() as conn:
        live_db_name = conn.execute(text("SELECT current_database()")).scalar_one()

    schema = get_schema_metadata(engine=db_engine, force_refresh=True)

    assert isinstance(schema, DatabaseSchema)
    assert schema.database_name == live_db_name
    assert schema.schema_name == "public"
    assert schema.dialect == "postgresql"
    assert {"customers", "orders", "order_items", "products"}.issubset(
        set(schema.table_names)
    )
    assert isinstance(schema.tables, MappingProxyType)


def test_live_columns_types_constraints_and_indexes(db_engine: Engine) -> None:
    schema = get_schema_metadata(engine=db_engine)

    customers = schema.get_table("customers")
    assert customers is not None
    assert customers.primary_key == ("customer_id",)
    cust_cols = {c.name: c for c in customers.columns}
    assert cust_cols["customer_id"].is_primary_key is True
    assert cust_cols["customer_id"].is_identity is True
    assert cust_cols["email"].is_unique is True
    assert any(uq.columns == ("email",) for uq in customers.unique_constraints)

    products = schema.get_table("products")
    assert products is not None
    assert products.primary_key == ("product_id",)
    prod_cols = {c.name: c for c in products.columns}
    assert prod_cols["product_name"].is_unique is True
    assert prod_cols["price"].data_type == "NUMERIC(10, 2)"
    assert any(
        chk.constraint_name == "chk_products_price_positive"
        for chk in products.check_constraints
    )

    orders = schema.get_table("orders")
    assert orders is not None
    assert orders.primary_key == ("order_id",)
    order_cols = {c.name: c for c in orders.columns}
    assert order_cols["order_date"].data_type == "TIMESTAMP WITH TIME ZONE"
    assert order_cols["total_amount"].data_type == "NUMERIC(12, 2)"
    assert order_cols["order_status"].default is not None
    assert any(
        fk.constraint_name == "fk_orders_customer"
        and fk.constrained_columns == ("customer_id",)
        and fk.referred_table == "customers"
        and fk.referred_columns == ("customer_id",)
        and fk.on_delete == "RESTRICT"
        for fk in orders.foreign_keys
    )
    assert {idx.name for idx in orders.indexes}.issuperset(
        {"idx_orders_customer_id", "idx_orders_order_date", "idx_orders_order_status"}
    )
    assert any(
        chk.constraint_name == "chk_orders_status_valid"
        for chk in orders.check_constraints
    )

    order_items = schema.get_table("order_items")
    assert order_items is not None
    assert order_items.primary_key == ("order_item_id",)
    fk_by_name = {fk.constraint_name: fk for fk in order_items.foreign_keys}
    assert fk_by_name["fk_order_items_order"].referred_table == "orders"
    assert fk_by_name["fk_order_items_order"].on_delete == "CASCADE"
    assert fk_by_name["fk_order_items_product"].referred_table == "products"
    assert fk_by_name["fk_order_items_product"].on_delete == "RESTRICT"


def test_live_relationships_and_immutability(db_engine: Engine) -> None:
    schema = get_schema_metadata(engine=db_engine)
    rel_triples = {
        (r.from_table, r.to_table, r.relationship_type) for r in schema.relationships
    }
    assert ("orders", "customers", "many_to_one") in rel_triples
    assert ("customers", "orders", "one_to_many") in rel_triples
    assert ("order_items", "orders", "many_to_one") in rel_triples
    assert ("orders", "order_items", "one_to_many") in rel_triples
    assert ("order_items", "products", "many_to_one") in rel_triples
    assert ("products", "order_items", "one_to_many") in rel_triples

    orders_rels = schema.get_relationships_for_table("orders")
    assert len(orders_rels) >= 4

    with pytest.raises(TypeError):
        schema.tables["injected"] = schema.get_table("orders")  # type: ignore[index]


def test_live_caching_refresh_and_empty_schema(db_engine: Engine) -> None:
    clear_schema_cache()
    first = get_schema_metadata(engine=db_engine)
    second = get_schema_metadata(engine=db_engine)
    assert second is first
    assert second.introspected_at == first.introspected_at

    refreshed = get_schema_metadata(engine=db_engine, force_refresh=True)
    assert refreshed is not first
    assert refreshed.introspected_at >= first.introspected_at

    uncached = get_schema_metadata(engine=db_engine, cache_ttl_seconds=0)
    assert uncached is not refreshed

    # Non-existent or empty schema returns an empty DatabaseSchema safely.
    empty_schema = get_schema_metadata(
        engine=db_engine, schema_name="nonexistent_querymate_schema"
    )
    assert empty_schema.schema_name == "nonexistent_querymate_schema"
    assert empty_schema.table_names == ()
    assert empty_schema.relationships == ()


def test_live_wrong_password_raises_safe_connection_error_without_caching(
    db_engine: Engine,
) -> None:
    wrong_secret = "SchemaWrongSecret!888"
    bad_settings = Settings(
        _env_file=None,
        DATABASE_URL=(
            f"postgresql+psycopg://querymate_app:{wrong_secret}@localhost:5432/"
            f"{db_engine.url.database}"
        ),
    )
    introspector = SchemaIntrospector(settings=bad_settings)
    with pytest.raises(DatabaseConnectionError) as exc_info:
        introspector.introspect()
    assert wrong_secret not in str(exc_info.value)
    assert "authentication failed" in str(exc_info.value).lower()
    assert len(introspector._cache) == 0
