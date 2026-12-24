"""Offline unit tests for Milestone 6 Stage 4 schema-aware SQL validation.

All tests use synthetic immutable M3 DatabaseSchema metadata only. Zero SQL
execution, zero PostgreSQL connections, and zero Gemini API calls occur.
"""

import pytest

from backend.models import (
    ColumnMetadata,
    DatabaseSchema,
    NL2SQLResponse,
    SQLValidationPolicy,
    TableMetadata,
)
from backend.services import validate_nl2sql_response, validate_sql


def _ecommerce_schema() -> DatabaseSchema:
    return DatabaseSchema(
        database_name="querymate_db",
        schema_name="public",
        tables={
            "customers": TableMetadata(
                schema_name="public",
                table_name="customers",
                columns=(
                    ColumnMetadata(name="customer_id", data_type="INTEGER", nullable=False, is_primary_key=True),
                    ColumnMetadata(name="full_name", data_type="VARCHAR(120)", nullable=False),
                    ColumnMetadata(name="email", data_type="VARCHAR(255)", nullable=False, is_unique=True),
                ),
                primary_key=("customer_id",),
            ),
            "orders": TableMetadata(
                schema_name="public",
                table_name="orders",
                columns=(
                    ColumnMetadata(name="order_id", data_type="INTEGER", nullable=False, is_primary_key=True),
                    ColumnMetadata(name="customer_id", data_type="INTEGER", nullable=False),
                    ColumnMetadata(name="order_status", data_type="VARCHAR(20)", nullable=False),
                    ColumnMetadata(name="order_date", data_type="TIMESTAMPTZ", nullable=False),
                    ColumnMetadata(name="total_amount", data_type="NUMERIC(12,2)", nullable=False),
                ),
                primary_key=("order_id",),
            ),
            "order_items": TableMetadata(
                schema_name="public",
                table_name="order_items",
                columns=(
                    ColumnMetadata(name="order_item_id", data_type="INTEGER", nullable=False, is_primary_key=True),
                    ColumnMetadata(name="order_id", data_type="INTEGER", nullable=False),
                    ColumnMetadata(name="product_id", data_type="INTEGER", nullable=False),
                    ColumnMetadata(name="quantity", data_type="INTEGER", nullable=False),
                    ColumnMetadata(name="unit_price", data_type="NUMERIC(12,2)", nullable=False),
                ),
                primary_key=("order_item_id",),
            ),
            "products": TableMetadata(
                schema_name="public",
                table_name="products",
                columns=(
                    ColumnMetadata(name="product_id", data_type="INTEGER", nullable=False, is_primary_key=True),
                    ColumnMetadata(name="product_name", data_type="VARCHAR(150)", nullable=False),
                    ColumnMetadata(name="category", data_type="VARCHAR(80)", nullable=False),
                ),
                primary_key=("product_id",),
            ),
        },
    )


def _quoted_case_schema() -> DatabaseSchema:
    return DatabaseSchema(
        database_name="quoted_db",
        schema_name="public",
        tables={
            "SalesOrders": TableMetadata(
                schema_name="public",
                table_name="SalesOrders",
                columns=(
                    ColumnMetadata(name="OrderID", data_type="INTEGER", nullable=False, is_primary_key=True),
                    ColumnMetadata(name="OrderTotal", data_type="NUMERIC(12,2)", nullable=False),
                ),
                primary_key=("OrderID",),
            ),
            "orders": TableMetadata(
                schema_name="public",
                table_name="orders",
                columns=(
                    ColumnMetadata(name="order_id", data_type="INTEGER", nullable=False, is_primary_key=True),
                    ColumnMetadata(name="total_amount", data_type="NUMERIC(12,2)", nullable=False),
                ),
                primary_key=("order_id",),
            ),
        },
    )


def _error_codes(result: object) -> set[str]:
    return {issue.code for issue in result.errors}  # type: ignore[attr-defined]


def test_existing_and_nonexistent_tables_and_columns() -> None:
    schema = _ecommerce_schema()

    ok = validate_sql(
        "SELECT customer_id, email FROM public.customers WHERE full_name = 'Aarav'",
        schema,
    )
    assert ok.is_valid is True
    assert ok.is_read_only_ast is True
    assert ok.is_schema_validated is True
    assert ok.referenced_tables == ("customers",)
    assert ok.referenced_columns == (
        "customers.customer_id",
        "customers.email",
        "customers.full_name",
    )

    # 3-part schema.table.column reference
    three_part = validate_sql(
        "SELECT public.customers.customer_id FROM public.customers",
        schema,
    )
    assert three_part.is_valid is True
    assert three_part.is_schema_validated is True
    assert three_part.referenced_columns == ("customers.customer_id",)

    # Nonexistent table: AST read-only succeeds, schema validation fails
    bad_table = validate_sql("SELECT payroll_id FROM payroll", schema)
    assert bad_table.is_valid is False
    assert bad_table.is_read_only_ast is True
    assert bad_table.is_schema_validated is False
    assert "UNKNOWN_TABLE" in _error_codes(bad_table)

    # Nonexistent column on existing table
    bad_col = validate_sql("SELECT secret_ssn FROM customers", schema)
    assert bad_col.is_valid is False
    assert bad_col.is_read_only_ast is True
    assert bad_col.is_schema_validated is False
    assert "UNKNOWN_COLUMN" in _error_codes(bad_col)

    # Empty schema rejects table queries but allows literal SELECT 1
    empty = DatabaseSchema(database_name="empty_db", schema_name="public")
    assert "UNKNOWN_TABLE" in _error_codes(validate_sql("SELECT id FROM orders", empty))
    literal_ok = validate_sql("SELECT 1 AS one", empty)
    assert literal_ok.is_valid is True
    assert literal_ok.is_schema_validated is True
    assert literal_ok.referenced_tables == ()
    assert literal_ok.referenced_columns == ()


def test_table_aliases_shadowing_and_ambiguous_vs_qualified_columns() -> None:
    schema = _ecommerce_schema()

    # Alias hides physical table name in PostgreSQL
    shadowed = validate_sql("SELECT orders.order_id FROM orders AS o", schema)
    assert shadowed.is_valid is False
    assert shadowed.is_read_only_ast is True
    assert "UNKNOWN_TABLE" in _error_codes(shadowed)

    # Unqualified ambiguous column across joined tables fails
    ambiguous = validate_sql(
        "SELECT customer_id FROM customers c JOIN orders o ON c.customer_id = o.customer_id",
        schema,
    )
    assert ambiguous.is_valid is False
    assert ambiguous.is_read_only_ast is True
    assert "AMBIGUOUS_COLUMN" in _error_codes(ambiguous)

    # Ambiguous column in WHERE clause also fails
    ambiguous_where = validate_sql(
        "SELECT o.order_id FROM customers c JOIN orders o ON c.customer_id = o.customer_id "
        "WHERE customer_id = 1",
        schema,
    )
    assert ambiguous_where.is_valid is False
    assert "AMBIGUOUS_COLUMN" in _error_codes(ambiguous_where)

    # Unknown qualifier alias fails
    bad_alias = validate_sql("SELECT x.order_id FROM orders o", schema)
    assert bad_alias.is_valid is False
    assert "UNKNOWN_TABLE" in _error_codes(bad_alias)

    # Qualified columns resolve cleanly with exact base-table metadata
    qualified = validate_sql(
        "SELECT c.email, o.order_id FROM customers c JOIN orders o ON c.customer_id = o.customer_id",
        schema,
    )
    assert qualified.is_valid is True
    assert qualified.is_schema_validated is True
    assert qualified.referenced_tables == ("customers", "orders")
    assert qualified.referenced_columns == (
        "customers.customer_id",
        "customers.email",
        "orders.customer_id",
        "orders.order_id",
    )


def test_multiple_joins_inner_left_right_full_and_self_join() -> None:
    schema = _ecommerce_schema()
    sql = (
        "SELECT c.full_name, p.product_name, SUM(oi.quantity * oi.unit_price) AS line_total "
        "FROM customers c "
        "INNER JOIN orders o ON o.customer_id = c.customer_id "
        "LEFT JOIN order_items oi ON oi.order_id = o.order_id "
        "RIGHT JOIN products p ON p.product_id = oi.product_id "
        "FULL JOIN orders o2 ON o2.order_id = o.order_id "
        "GROUP BY c.full_name, p.product_name"
    )
    res = validate_sql(sql, schema)
    assert res.is_valid is True
    assert res.is_schema_validated is True
    assert res.referenced_tables == ("customers", "order_items", "orders", "products")
    assert "order_items.quantity" in res.referenced_columns
    assert "order_items.unit_price" in res.referenced_columns
    assert "products.product_name" in res.referenced_columns


def test_join_using_and_natural_join_handling() -> None:
    schema = _ecommerce_schema()

    # JOIN USING merges customer_id so unqualified reference is unambiguous
    using_ok = validate_sql(
        "SELECT customer_id, email, order_id FROM customers JOIN orders USING (customer_id)",
        schema,
    )
    assert using_ok.is_valid is True
    assert using_ok.is_schema_validated is True
    assert "customers.customer_id" in using_ok.referenced_columns
    assert "orders.customer_id" in using_ok.referenced_columns

    # SELECT * with JOIN USING emits 7 merged columns (not 8)
    star_using = validate_sql(
        "SELECT * FROM customers JOIN orders USING (customer_id) "
        "UNION "
        "SELECT c.customer_id, c.full_name, c.email, o.order_id, o.order_status, o.order_date, o.total_amount "
        "FROM customers c JOIN orders o ON c.customer_id = o.customer_id",
        schema,
    )
    assert star_using.is_valid is True, f"Unexpected issues: {star_using.issues}"

    # Invalid column in JOIN USING fails
    using_bad = validate_sql(
        "SELECT c.email FROM customers c JOIN orders o USING (nonexistent_key)",
        schema,
    )
    assert using_bad.is_valid is False
    assert "UNKNOWN_COLUMN" in _error_codes(using_bad)

    # NATURAL JOIN merges shared columns cleanly
    natural_ok = validate_sql(
        "SELECT customer_id, email, order_id FROM customers NATURAL JOIN orders",
        schema,
    )
    assert natural_ok.is_valid is True
    assert natural_ok.is_schema_validated is True

    # NATURAL JOIN referencing a bogus column still fails
    natural_bad = validate_sql(
        "SELECT customer_id, does_not_exist FROM customers NATURAL LEFT JOIN orders",
        schema,
    )
    assert natural_bad.is_valid is False
    assert "UNKNOWN_COLUMN" in _error_codes(natural_bad)


def test_multiple_ctes_chaining_output_aliases_and_shadowing() -> None:
    schema = _ecommerce_schema()

    # Chained CTEs with explicit output aliases
    sql = (
        "WITH paid_orders(ord_id, cust_id, amt) AS ("
        "  SELECT order_id, customer_id, total_amount FROM orders WHERE order_status <> 'cancelled'"
        "), customer_totals AS ("
        "  SELECT cust_id, SUM(amt) AS total_spent FROM paid_orders GROUP BY cust_id"
        ") "
        "SELECT c.full_name, ct.total_spent "
        "FROM customers c JOIN customer_totals ct ON ct.cust_id = c.customer_id "
        "ORDER BY ct.total_spent DESC"
    )
    res = validate_sql(sql, schema)
    assert res.is_valid is True
    assert res.is_schema_validated is True
    # CTE names must never appear in referenced_tables
    assert res.referenced_tables == ("customers", "orders")
    assert "paid_orders" not in res.referenced_tables
    assert "customer_totals" not in res.referenced_tables
    assert res.referenced_columns == (
        "customers.customer_id",
        "customers.full_name",
        "orders.customer_id",
        "orders.order_id",
        "orders.order_status",
        "orders.total_amount",
    )

    # Referencing an old column name hidden by CTE column alias fails
    old_name_hidden = validate_sql(
        "WITH paid_orders(ord_id, cust_id) AS (SELECT order_id, customer_id FROM orders) "
        "SELECT order_id FROM paid_orders",
        schema,
    )
    assert old_name_hidden.is_valid is False
    assert "UNKNOWN_COLUMN" in _error_codes(old_name_hidden)

    # Mismatched CTE alias count fails closed
    bad_alias_count = validate_sql(
        "WITH paid_orders(a, b, c) AS (SELECT order_id, customer_id FROM orders) "
        "SELECT a FROM paid_orders",
        schema,
    )
    assert bad_alias_count.is_valid is False
    assert "UNRESOLVED_SCOPE" in _error_codes(bad_alias_count)

    # CTE shadows physical table name when unqualified
    shadow_cte = validate_sql(
        "WITH customers AS (SELECT order_id AS id FROM orders) SELECT id FROM customers",
        schema,
    )
    assert shadow_cte.is_valid is True
    assert shadow_cte.referenced_tables == ("orders",)
    assert shadow_cte.referenced_columns == ("orders.order_id",)

    # Schema-qualified table bypasses CTE shadow (orders is also referenced in the CTE body)
    bypass_shadow = validate_sql(
        "WITH customers AS (SELECT order_id AS id FROM orders) "
        "SELECT customer_id FROM public.customers",
        schema,
    )
    assert bypass_shadow.is_valid is True
    assert bypass_shadow.referenced_tables == ("customers", "orders")
    assert bypass_shadow.referenced_columns == ("customers.customer_id", "orders.order_id")


def test_derived_tables_nested_and_correlated_subqueries() -> None:
    schema = _ecommerce_schema()

    derived_ok = validate_sql(
        "SELECT s.cid, s.total_amt "
        "FROM (SELECT customer_id AS cid, SUM(total_amount) AS total_amt "
        "      FROM orders GROUP BY customer_id) AS s "
        "WHERE s.total_amt > 50",
        schema,
    )
    assert derived_ok.is_valid is True
    assert derived_ok.is_schema_validated is True
    assert derived_ok.referenced_tables == ("orders",)

    # Unknown column projected from derived table fails
    derived_bad = validate_sql(
        "SELECT s.missing_col FROM (SELECT order_id FROM orders) s",
        schema,
    )
    assert derived_bad.is_valid is False
    assert "UNKNOWN_COLUMN" in _error_codes(derived_bad)

    # Standard derived table cannot correlate to outer table in PostgreSQL
    illegal_corr = validate_sql(
        "SELECT c.customer_id FROM customers c "
        "JOIN (SELECT o.order_id FROM orders o WHERE o.customer_id = c.customer_id) s "
        "ON s.order_id = c.customer_id",
        schema,
    )
    assert illegal_corr.is_valid is False
    assert "UNKNOWN_TABLE" in _error_codes(illegal_corr)

    # Correlated EXISTS subquery works and validates both inner and outer references
    corr_ok = validate_sql(
        "SELECT c.full_name FROM customers c "
        "WHERE EXISTS (SELECT 1 FROM orders o WHERE o.customer_id = c.customer_id "
        "              AND o.order_status = 'delivered')",
        schema,
    )
    assert corr_ok.is_valid is True
    assert corr_ok.is_schema_validated is True
    assert corr_ok.referenced_tables == ("customers", "orders")

    # Unknown column inside correlated subquery is NOT silently ignored
    corr_bad = validate_sql(
        "SELECT c.full_name FROM customers c "
        "WHERE EXISTS (SELECT 1 FROM orders o WHERE o.customer_id = c.nonexistent_col)",
        schema,
    )
    assert corr_bad.is_valid is False
    assert "UNKNOWN_COLUMN" in _error_codes(corr_bad)


def test_select_output_aliases_in_group_by_order_by_and_forbidden_clauses() -> None:
    schema = _ecommerce_schema()

    ok = validate_sql(
        "SELECT customer_id AS cid, COUNT(*) AS order_cnt "
        "FROM orders GROUP BY cid ORDER BY order_cnt DESC, 1 ASC",
        schema,
    )
    assert ok.is_valid is True
    assert ok.is_schema_validated is True
    assert ok.referenced_columns == ("orders.customer_id",)

    # PostgreSQL forbids SELECT output aliases in WHERE, HAVING, JOIN ON, and sibling SELECT
    for bad_sql in (
        "SELECT total_amount AS amt FROM orders WHERE amt > 100",
        "SELECT customer_id, SUM(total_amount) AS rev FROM orders GROUP BY customer_id HAVING rev > 100",
        "SELECT c.customer_id AS cid FROM customers c JOIN orders o ON o.customer_id = cid",
        "SELECT total_amount AS amt, amt + 1 AS amt2 FROM orders",
    ):
        res = validate_sql(bad_sql, schema)
        assert res.is_valid is False, f"Expected failure for {bad_sql!r}"
        assert "UNKNOWN_COLUMN" in _error_codes(res)

    # ORDER BY ordinal out of range fails
    bad_ord = validate_sql("SELECT customer_id FROM orders ORDER BY 3", schema)
    assert bad_ord.is_valid is False
    assert "SYNTAX_ERROR" in _error_codes(bad_ord)


def test_union_family_compatibility_and_wildcards() -> None:
    schema = _ecommerce_schema()

    # Wildcard table counts: customers (3 cols) vs orders (5 cols) -> mismatch!
    star_mismatch = validate_sql(
        "SELECT * FROM customers UNION SELECT * FROM orders",
        schema,
    )
    assert star_mismatch.is_valid is False
    assert star_mismatch.is_read_only_ast is True
    assert "SYNTAX_ERROR" in _error_codes(star_mismatch)

    # Wildcard matching explicit column count succeeds
    star_match = validate_sql(
        "SELECT c.* FROM customers c UNION ALL SELECT product_id, product_name, category FROM products",
        schema,
    )
    assert star_match.is_valid is True
    assert star_match.is_schema_validated is True
    assert star_match.referenced_tables == ("customers", "products")

    # Outer ORDER BY validates against leftmost branch output names
    outer_order_ok = validate_sql(
        "SELECT customer_id AS id FROM customers UNION SELECT customer_id AS other_name FROM orders ORDER BY id",
        schema,
    )
    assert outer_order_ok.is_valid is True
    assert outer_order_ok.is_schema_validated is True

    outer_order_bad = validate_sql(
        "SELECT customer_id AS id FROM customers INTERSECT SELECT customer_id AS other_name FROM orders ORDER BY other_name",
        schema,
    )
    assert outer_order_bad.is_valid is False
    assert "UNKNOWN_COLUMN" in _error_codes(outer_order_bad)

    # Invalid column inside right branch of EXCEPT fails
    except_bad = validate_sql(
        "SELECT customer_id FROM customers EXCEPT SELECT ghost_id FROM orders",
        schema,
    )
    assert except_bad.is_valid is False
    assert "UNKNOWN_COLUMN" in _error_codes(except_bad)


def test_quoted_identifiers_and_case_sensitivity() -> None:
    schema = _quoted_case_schema()

    # Exact quoted mixed-case table and columns succeed
    quoted_ok = validate_sql(
        'SELECT "OrderID", "OrderTotal" FROM "SalesOrders"',
        schema,
    )
    assert quoted_ok.is_valid is True
    assert quoted_ok.is_schema_validated is True
    assert quoted_ok.referenced_tables == ("SalesOrders",)
    assert quoted_ok.referenced_columns == ("SalesOrders.OrderID", "SalesOrders.OrderTotal")

    # Unquoted mixed-case folds to lowercase and fails against "SalesOrders"
    unquoted_fail = validate_sql("SELECT OrderID FROM SalesOrders", schema)
    assert unquoted_fail.is_valid is False
    assert "UNKNOWN_TABLE" in _error_codes(unquoted_fail)

    # Unquoted UPPERCASE matches lowercase table/column
    upper_ok = validate_sql("SELECT ORDER_ID, TOTAL_AMOUNT FROM ORDERS", schema)
    assert upper_ok.is_valid is True
    assert upper_ok.referenced_tables == ("orders",)
    assert upper_ok.referenced_columns == ("orders.order_id", "orders.total_amount")

    # Quoted UPPERCASE fails against lowercase table/column
    quoted_upper_fail = validate_sql('SELECT "ORDER_ID" FROM orders', schema)
    assert quoted_upper_fail.is_valid is False
    assert "UNKNOWN_COLUMN" in _error_codes(quoted_upper_fail)


def test_system_schema_cross_schema_and_unresolved_scope_failures() -> None:
    schema = _ecommerce_schema()

    # System schema rejected
    sys_res = validate_sql("SELECT tablename FROM pg_catalog.pg_tables", schema)
    assert sys_res.is_valid is False
    assert sys_res.is_read_only_ast is False
    assert "SYSTEM_CATALOG_ACCESS" in _error_codes(sys_res)

    # Cross-schema disallowed by default policy
    cross_disallowed = validate_sql("SELECT order_id FROM billing.invoices", schema)
    assert cross_disallowed.is_valid is False
    assert "DISALLOWED_SCHEMA" in _error_codes(cross_disallowed)

    # Cross-schema permitted by policy but lacking introspected metadata fails closed
    policy = SQLValidationPolicy(allowed_schemas=("public", "billing"))
    cross_unintrospected = validate_sql("SELECT order_id FROM billing.invoices", schema, policy)
    assert cross_unintrospected.is_valid is False
    assert cross_unintrospected.is_read_only_ast is True
    assert cross_unintrospected.is_schema_validated is False
    assert "UNRESOLVED_SCOPE" in _error_codes(cross_unintrospected)

    # SELECT * without FROM fails closed with UNRESOLVED_SCOPE
    no_from_star = validate_sql("SELECT *", schema)
    assert no_from_star.is_valid is False
    assert "UNRESOLVED_SCOPE" in _error_codes(no_from_star)

    # Duplicate table aliases fail closed
    dup_alias = validate_sql(
        "SELECT x.customer_id FROM customers x JOIN orders x ON x.customer_id = x.customer_id",
        schema,
    )
    assert dup_alias.is_valid is False
    assert "UNRESOLVED_SCOPE" in _error_codes(dup_alias)

    # Unknown alias wildcard fails
    bad_star_alias = validate_sql("SELECT ghost.* FROM customers c", schema)
    assert bad_star_alias.is_valid is False
    assert "UNKNOWN_TABLE" in _error_codes(bad_star_alias)


def test_deterministic_metadata_and_untrusted_llm_response_ignored() -> None:
    schema = _ecommerce_schema()
    sql = (
        "SELECT o.order_id, c.email, o.total_amount "
        "FROM orders o JOIN customers c ON o.customer_id = c.customer_id "
        "WHERE o.total_amount > 0"
    )
    resp = NL2SQLResponse(
        status="generated",
        question="List positive orders with customer emails",
        generated_sql=sql,
        explanation="Joins orders and customers.",
        referenced_tables=("hallucinated_table",),
        database_name="querymate_db",
        schema_name="public",
        model="gemini-3.5-flash-lite",
    )
    res1 = validate_nl2sql_response(resp, schema)
    res2 = validate_nl2sql_response(resp, schema)
    assert res1.is_valid is True
    assert res1.is_read_only_ast is True
    assert res1.is_schema_validated is True
    assert res1.referenced_tables == ("customers", "orders")
    assert res1.referenced_columns == (
        "customers.customer_id",
        "customers.email",
        "orders.customer_id",
        "orders.order_id",
        "orders.total_amount",
    )
    assert res1.referenced_tables == res2.referenced_tables
    assert res1.referenced_columns == res2.referenced_columns
    assert res1.normalized_sql == res2.normalized_sql
    assert resp.is_validated is False
