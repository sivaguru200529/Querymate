"""Live PostgreSQL integration tests for QueryMate Milestone 2.

These tests are read-only and non-destructive. They skip cleanly if
DATABASE_URL is not configured yet in the local .env file or environment.
"""

from collections.abc import Generator
from decimal import Decimal

import pytest
from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

from backend.config import DatabaseConfigError, Settings, get_settings
from backend.database import (
    DatabaseConnectionError,
    check_database_connection,
    create_db_engine,
)


@pytest.fixture(scope="module")
def db_engine() -> Generator[Engine, None, None]:
    """Provide a pooled SQLAlchemy engine for live PostgreSQL verification."""
    get_settings.cache_clear()
    settings = get_settings()
    try:
        settings.get_validated_database_url()
    except DatabaseConfigError as exc:
        pytest.skip(f"Live PostgreSQL tests skipped: {exc}")

    engine = create_db_engine(settings)
    try:
        yield engine
    finally:
        engine.dispose()


def test_live_database_connection_and_version(db_engine: Engine) -> None:
    info = check_database_connection(engine=db_engine)
    assert info["status"] == "ok"
    assert info["database"] == "querymate_db"
    assert info["user"] == "querymate_app"
    assert "PostgreSQL 17" in info["version"]


def test_application_user_is_non_superuser_and_read_only(db_engine: Engine) -> None:
    tables = ("customers", "products", "orders", "order_items")
    with db_engine.connect() as conn:
        is_super = conn.execute(
            text("SELECT rolsuper FROM pg_roles WHERE rolname = current_user")
        ).scalar_one()
        assert is_super is False

        for table_name in tables:
            can_select = conn.execute(
                text("SELECT has_table_privilege(current_user, :tbl, 'SELECT')"),
                {"tbl": table_name},
            ).scalar_one()
            can_insert = conn.execute(
                text("SELECT has_table_privilege(current_user, :tbl, 'INSERT')"),
                {"tbl": table_name},
            ).scalar_one()
            can_update = conn.execute(
                text("SELECT has_table_privilege(current_user, :tbl, 'UPDATE')"),
                {"tbl": table_name},
            ).scalar_one()
            can_delete = conn.execute(
                text("SELECT has_table_privilege(current_user, :tbl, 'DELETE')"),
                {"tbl": table_name},
            ).scalar_one()

            assert can_select is True
            assert can_insert is False
            assert can_update is False
            assert can_delete is False


def test_all_four_tables_exist(db_engine: Engine) -> None:
    inspector = inspect(db_engine)
    table_names = set(inspector.get_table_names(schema="public"))
    assert {"customers", "products", "orders", "order_items"}.issubset(table_names)


def test_primary_keys_foreign_keys_and_unique_constraints(db_engine: Engine) -> None:
    inspector = inspect(db_engine)

    assert inspector.get_pk_constraint("customers")["constrained_columns"] == ["customer_id"]
    assert inspector.get_pk_constraint("products")["constrained_columns"] == ["product_id"]
    assert inspector.get_pk_constraint("orders")["constrained_columns"] == ["order_id"]
    assert inspector.get_pk_constraint("order_items")["constrained_columns"] == ["order_item_id"]

    orders_fks = inspector.get_foreign_keys("orders")
    assert any(
        fk["constrained_columns"] == ["customer_id"]
        and fk["referred_table"] == "customers"
        and fk["referred_columns"] == ["customer_id"]
        for fk in orders_fks
    )

    order_items_fks = inspector.get_foreign_keys("order_items")
    assert any(
        fk["constrained_columns"] == ["order_id"]
        and fk["referred_table"] == "orders"
        and fk["referred_columns"] == ["order_id"]
        for fk in order_items_fks
    )
    assert any(
        fk["constrained_columns"] == ["product_id"]
        and fk["referred_table"] == "products"
        and fk["referred_columns"] == ["product_id"]
        for fk in order_items_fks
    )

    customer_uniques = [u["column_names"] for u in inspector.get_unique_constraints("customers")]
    product_uniques = [u["column_names"] for u in inspector.get_unique_constraints("products")]
    order_uniques = [u["column_names"] for u in inspector.get_unique_constraints("orders")]
    item_uniques = [u["column_names"] for u in inspector.get_unique_constraints("order_items")]

    assert ["email"] in customer_uniques
    assert ["product_name"] in product_uniques
    assert ["customer_id", "order_date"] not in order_uniques
    assert ["order_id", "product_id"] not in item_uniques


def test_sample_data_minimum_counts(db_engine: Engine) -> None:
    with db_engine.connect() as conn:
        counts = {
            tbl: conn.execute(text(f"SELECT COUNT(*) FROM {tbl}")).scalar_one()
            for tbl in ("customers", "products", "orders", "order_items")
        }
    assert counts["customers"] >= 20
    assert counts["products"] >= 15
    assert counts["orders"] >= 30
    assert counts["order_items"] >= 50


def test_relationships_joins_and_monetary_consistency(db_engine: Engine) -> None:
    with db_engine.connect() as conn:
        orphan_orders = conn.execute(
            text(
                "SELECT COUNT(*) FROM orders o "
                "LEFT JOIN customers c ON c.customer_id = o.customer_id "
                "WHERE c.customer_id IS NULL"
            )
        ).scalar_one()
        assert orphan_orders == 0

        orphan_items = conn.execute(
            text(
                "SELECT COUNT(*) FROM order_items oi "
                "LEFT JOIN orders o ON o.order_id = oi.order_id "
                "LEFT JOIN products p ON p.product_id = oi.product_id "
                "WHERE o.order_id IS NULL OR p.product_id IS NULL"
            )
        ).scalar_one()
        assert orphan_items == 0

        subtotal_mismatches = conn.execute(
            text(
                "SELECT COUNT(*) FROM order_items "
                "WHERE subtotal <> ROUND(quantity * unit_price, 2)"
            )
        ).scalar_one()
        assert subtotal_mismatches == 0

        total_mismatches = conn.execute(
            text(
                "SELECT COUNT(*) FROM orders o "
                "LEFT JOIN ("
                "    SELECT order_id, COALESCE(SUM(subtotal), 0) AS items_sum "
                "    FROM order_items GROUP BY order_id"
                ") s ON s.order_id = o.order_id "
                "WHERE o.total_amount <> COALESCE(s.items_sum, 0)"
            )
        ).scalar_one()
        assert total_mismatches == 0


def test_analytical_revenue_excludes_cancelled_orders(db_engine: Engine) -> None:
    with db_engine.connect() as conn:
        net_revenue = conn.execute(
            text(
                "SELECT COALESCE(SUM(total_amount), 0) "
                "FROM orders WHERE order_status <> 'cancelled'"
            )
        ).scalar_one()
        gross_including_cancelled = conn.execute(
            text("SELECT COALESCE(SUM(total_amount), 0) FROM orders")
        ).scalar_one()
        assert isinstance(net_revenue, Decimal)
        assert net_revenue > Decimal("0")
        assert net_revenue < gross_including_cancelled

        monthly_rows = conn.execute(
            text(
                "SELECT DATE_TRUNC('month', order_date) AS month, "
                "COUNT(*) AS order_count, SUM(total_amount) AS monthly_revenue "
                "FROM orders "
                "WHERE order_status <> 'cancelled' "
                "GROUP BY DATE_TRUNC('month', order_date) "
                "ORDER BY month"
            )
        ).all()
        assert len(monthly_rows) >= 6
        assert all(row.monthly_revenue > Decimal("0") for row in monthly_rows)

        best_selling = conn.execute(
            text(
                "SELECT p.product_name, SUM(oi.quantity) AS units_sold, "
                "SUM(oi.subtotal) AS product_revenue "
                "FROM order_items oi "
                "JOIN orders o ON o.order_id = oi.order_id "
                "JOIN products p ON p.product_id = oi.product_id "
                "WHERE o.order_status <> 'cancelled' "
                "GROUP BY p.product_id, p.product_name "
                "ORDER BY units_sold DESC, product_revenue DESC "
                "LIMIT 5"
            )
        ).all()
        assert len(best_selling) == 5
        assert all(row.units_sold > 0 and row.product_revenue > 0 for row in best_selling)

        top_customers = conn.execute(
            text(
                "SELECT c.customer_id, c.email, COUNT(o.order_id) AS order_count, "
                "SUM(o.total_amount) AS total_spent "
                "FROM customers c "
                "JOIN orders o ON o.customer_id = c.customer_id "
                "WHERE o.order_status <> 'cancelled' "
                "GROUP BY c.customer_id, c.email "
                "ORDER BY total_spent DESC "
                "LIMIT 5"
            )
        ).all()
        assert len(top_customers) == 5
        assert top_customers[0].order_count >= 2
        assert top_customers[0].total_spent > Decimal("0")

        purchase_history = conn.execute(
            text(
                "SELECT o.order_id, o.order_date, o.order_status, p.product_name, "
                "oi.quantity, oi.subtotal "
                "FROM customers c "
                "JOIN orders o ON o.customer_id = c.customer_id "
                "JOIN order_items oi ON oi.order_id = o.order_id "
                "JOIN products p ON p.product_id = oi.product_id "
                "WHERE c.email = 'aarav.sharma@example.com' "
                "ORDER BY o.order_date, p.product_name"
            )
        ).all()
        assert len(purchase_history) >= 4

        category_perf = conn.execute(
            text(
                "SELECT p.category, SUM(oi.quantity) AS units_sold, "
                "SUM(oi.subtotal) AS category_revenue "
                "FROM order_items oi "
                "JOIN orders o ON o.order_id = oi.order_id "
                "JOIN products p ON p.product_id = oi.product_id "
                "WHERE o.order_status <> 'cancelled' "
                "GROUP BY p.category "
                "ORDER BY category_revenue DESC"
            )
        ).all()
        assert len(category_perf) == 5
        assert all(row.category_revenue > Decimal("0") for row in category_perf)


def test_order_status_distribution_includes_all_five_statuses(
    db_engine: Engine,
) -> None:
    with db_engine.connect() as conn:
        status_rows = conn.execute(
            text(
                "SELECT order_status, COUNT(*) AS order_count, "
                "SUM(total_amount) AS gross_amount "
                "FROM orders "
                "GROUP BY order_status "
                "ORDER BY order_count DESC"
            )
        ).all()
    statuses = {row.order_status for row in status_rows}
    assert statuses == {"pending", "processing", "shipped", "delivered", "cancelled"}
    assert all(row.order_count > 0 and row.gross_amount > 0 for row in status_rows)


def test_wrong_password_raises_safe_connection_error(db_engine: Engine) -> None:
    wrong_secret = "WrongTestPassword!999"
    bad_settings = Settings(
        _env_file=None,
        DATABASE_URL=(
            f"postgresql+psycopg://querymate_app:{wrong_secret}@localhost:5432/querymate_db"
        ),
    )
    with pytest.raises(DatabaseConnectionError) as exc_info:
        check_database_connection(settings=bad_settings)
    assert wrong_secret not in str(exc_info.value)
