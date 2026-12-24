"""Offline unit tests for Milestone 6 Stage 3 core SQLGlot validator.

All tests are offline and never execute generated SQL, connect to PostgreSQL,
or call Gemini. Schema-aware table/column/alias resolution is deferred to Stage 4.
"""

from unittest.mock import patch

import pytest

from backend.models import (
    ColumnMetadata,
    DatabaseSchema,
    NL2SQLResponse,
    SQLValidationPolicy,
    SQLValidationSeverity,
    TableMetadata,
)
from backend.services import (
    SQLValidationError,
    SQLValidator,
    validate_nl2sql_response,
    validate_sql,
)


def _sample_schema(schema_name: str = "public") -> DatabaseSchema:
    return DatabaseSchema(
        database_name="querymate_db",
        schema_name=schema_name,
        tables={
            "customers": TableMetadata(
                schema_name=schema_name,
                table_name="customers",
                columns=(
                    ColumnMetadata(
                        name="customer_id",
                        data_type="INTEGER",
                        nullable=False,
                        is_primary_key=True,
                    ),
                    ColumnMetadata(
                        name="email",
                        data_type="VARCHAR(255)",
                        nullable=False,
                        is_unique=True,
                    ),
                ),
                primary_key=("customer_id",),
            ),
            "orders": TableMetadata(
                schema_name=schema_name,
                table_name="orders",
                columns=(
                    ColumnMetadata(
                        name="order_id",
                        data_type="INTEGER",
                        nullable=False,
                        is_primary_key=True,
                    ),
                    ColumnMetadata(
                        name="customer_id",
                        data_type="INTEGER",
                        nullable=False,
                    ),
                    ColumnMetadata(
                        name="order_status",
                        data_type="VARCHAR(20)",
                        nullable=False,
                    ),
                    ColumnMetadata(
                        name="order_date",
                        data_type="TIMESTAMPTZ",
                        nullable=False,
                    ),
                    ColumnMetadata(
                        name="total_amount",
                        data_type="NUMERIC(12,2)",
                        nullable=False,
                    ),
                ),
                primary_key=("order_id",),
            ),
        },
    )


def _error_codes(result: object) -> set[str]:
    return {issue.code for issue in result.errors}  # type: ignore[attr-defined]


def _warning_codes(result: object) -> set[str]:
    return {issue.code for issue in result.warning_issues}  # type: ignore[attr-defined]


def test_valid_simple_and_qualified_select_without_limit() -> None:
    schema = _sample_schema()

    for sql in (
        "SELECT customer_id, email FROM customers",
        "SELECT o.order_id, o.total_amount FROM public.orders AS o WHERE o.order_status <> 'cancelled';",
        "SELECT 1 + 1 AS two",
        "SELECT '-- not a comment' AS note, '/* also literal */' AS note2",
        "SELECT COUNT(*) AS customer_count FROM customers",
    ):
        res = validate_sql(sql, schema)
        assert res.is_valid is True, f"Expected valid for {sql!r}, got {res.issues}"
        assert res.is_read_only_ast is True
        # Stage 4 completes schema-aware table and column validation.
        assert res.is_schema_validated is True
        assert res.statement_type == "SELECT"
        assert res.normalized_sql is not None
        assert res.errors == ()
        assert res.warning_issues == ()


def test_valid_joins_ctes_subqueries_aggregates_and_window_functions() -> None:
    schema = _sample_schema()
    queries = [
        (
            "SELECT c.email, COALESCE(SUM(o.total_amount), 0) AS net_revenue "
            "FROM customers c "
            "LEFT JOIN orders o ON o.customer_id = c.customer_id "
            "WHERE o.order_status <> 'cancelled' "
            "GROUP BY c.customer_id, c.email "
            "HAVING SUM(o.total_amount) > 100 "
            "ORDER BY net_revenue DESC"
        ),
        (
            "WITH monthly AS ("
            "  SELECT DATE_TRUNC('month', order_date) AS month_start, "
            "         SUM(total_amount) AS revenue "
            "  FROM orders "
            "  GROUP BY DATE_TRUNC('month', order_date)"
            ") "
            "SELECT month_start, revenue, "
            "       LAG(revenue) OVER (ORDER BY month_start) AS prev_revenue, "
            "       ROW_NUMBER() OVER (ORDER BY revenue DESC) AS rank_num "
            "FROM monthly"
        ),
        (
            "SELECT c.customer_id, c.email "
            "FROM customers c "
            "WHERE EXISTS ("
            "  SELECT 1 FROM orders o WHERE o.customer_id = c.customer_id"
            ")"
        ),
        (
            "SELECT sub.order_id, ROUND(sub.total_amount, 2) AS rounded_amt "
            "FROM (SELECT order_id, total_amount FROM orders) sub"
        ),
        (
            "SELECT LOWER(TRIM(email)) AS normalized_email, "
            "       TO_CHAR(NOW(), 'YYYY-MM-DD') AS today_str, "
            "       NULLIF(COUNT(order_id), 0) AS non_zero_count "
            "FROM customers c JOIN orders o ON o.customer_id = c.customer_id "
            "GROUP BY email"
        ),
    ]
    for sql in queries:
        res = validate_sql(sql, schema)
        assert res.is_valid is True, f"Expected valid for {sql!r}, got {res.issues}"
        assert res.is_read_only_ast is True
        assert res.is_schema_validated is True
        assert res.has_errors is False

    # CTE alias name must not appear as a base table in referenced_tables.
    cte_res = validate_sql(queries[1], schema)
    assert cte_res.referenced_tables == ("orders",)


def test_set_operations_valid_incompatible_disabled_and_star_fail_closed() -> None:
    schema = _sample_schema()
    for sql, expected_type in (
        ("SELECT customer_id FROM customers UNION SELECT customer_id FROM orders", "UNION"),
        ("SELECT customer_id FROM customers UNION ALL SELECT customer_id FROM orders", "UNION"),
        ("SELECT customer_id FROM customers INTERSECT SELECT customer_id FROM orders", "INTERSECT"),
        ("SELECT customer_id FROM customers EXCEPT SELECT customer_id FROM orders", "EXCEPT"),
        (
            "(SELECT customer_id FROM customers UNION SELECT customer_id FROM orders) "
            "UNION SELECT customer_id FROM orders",
            "UNION",
        ),
    ):
        res = validate_sql(sql, schema)
        assert res.is_valid is True, f"Failed for {sql!r}: {res.issues}"
        assert res.statement_type == expected_type

    # Incompatible column counts fail closed
    mismatch = validate_sql(
        "SELECT customer_id, email FROM customers UNION SELECT customer_id FROM orders",
        schema,
    )
    assert mismatch.is_valid is False
    assert "SYNTAX_ERROR" in _error_codes(mismatch)

    # Queries using AND / OR / CASE / EXISTS / ARRAY operators remain valid
    operator_sql = (
        "SELECT customer_id, CASE WHEN total_amount > 100 AND order_status = 'delivered' "
        "OR total_amount > 500 THEN 'high' ELSE 'normal' END AS tier "
        "FROM orders WHERE order_status = ANY(ARRAY['pending', 'delivered'])"
    )
    op_res = validate_sql(operator_sql, schema)
    assert op_res.is_valid is True, f"Operator query failed: {op_res.issues}"

    # Invalid DML syntax in second branch fails closed
    dml_branch_syntax = validate_sql(
        "SELECT customer_id FROM customers UNION ALL DELETE FROM orders RETURNING customer_id",
        schema,
    )
    assert dml_branch_syntax.is_valid is False
    assert "SYNTAX_ERROR" in _error_codes(dml_branch_syntax)

    # Data-modifying CTE hidden inside a valid set-operation branch fails as write forbidden
    dml_branch_cte = validate_sql(
        "SELECT customer_id FROM customers "
        "UNION ALL "
        "(WITH d AS (DELETE FROM orders RETURNING customer_id) SELECT customer_id FROM d)",
        schema,
    )
    assert dml_branch_cte.is_valid is False
    assert "WRITE_OPERATION_FORBIDDEN" in _error_codes(dml_branch_cte)

    # Wildcard projection inside set operation now resolves via Stage 4 schema expansion
    star_union = validate_sql(
        "SELECT * FROM customers UNION SELECT * FROM customers",
        schema,
    )
    assert star_union.is_valid is True
    assert star_union.is_schema_validated is True
    assert "SELECT_STAR_USED" in _warning_codes(star_union)

    # Disabled by policy
    disabled = validate_sql(
        "SELECT customer_id FROM customers UNION SELECT customer_id FROM orders",
        schema,
        policy=SQLValidationPolicy(allow_set_operations=False),
    )
    assert disabled.is_valid is False
    assert "UNSUPPORTED_STATEMENT" in _error_codes(disabled)


@pytest.mark.parametrize(
    ("bad_sql", "expected_code"),
    [
        ("", "EMPTY_SQL"),
        ("   \n\t  ", "EMPTY_SQL"),
        ("SELECT 1\x00DROP TABLE orders", "INVALID_INPUT"),
        ("SELECT FROM", "SYNTAX_ERROR"),
        ("SELECT 'unterminated", "SYNTAX_ERROR"),
        ("SELECT 1; SELECT 2", "MULTIPLE_STATEMENTS"),
        ("SELECT 1;;", "MULTIPLE_STATEMENTS"),
        ("SELECT 1; DROP TABLE orders;", "MULTIPLE_STATEMENTS"),
        ("SELECT 1 -- inline comment", "COMMENT_NOT_ALLOWED"),
        ("SELECT 1 /* block comment */", "COMMENT_NOT_ALLOWED"),
        ("/* leading */ SELECT 1", "COMMENT_NOT_ALLOWED"),
        ("SELECT 1 /* outer /* inner */ outer */", "COMMENT_NOT_ALLOWED"),
        ("-- comment only", "COMMENT_NOT_ALLOWED"),
        ("SELECT 1; -- trailing", "COMMENT_NOT_ALLOWED"),
    ],
)
def test_empty_syntax_multistatement_and_comments_rejected(
    bad_sql: str,
    expected_code: str,
) -> None:
    res = validate_sql(bad_sql, _sample_schema())
    assert res.is_valid is False
    assert res.normalized_sql is None
    assert expected_code in _error_codes(res)


def test_comments_allowed_only_when_policy_enables_and_comment_only_still_rejected() -> None:
    schema = _sample_schema()
    allow_comments = SQLValidationPolicy(allow_comments=True)

    valid = validate_sql("SELECT /* note */ customer_id FROM customers", schema, allow_comments)
    assert valid.is_valid is True

    comment_only = validate_sql("-- just a comment", schema, allow_comments)
    assert comment_only.is_valid is False
    assert "EMPTY_SQL" in _error_codes(comment_only)


@pytest.mark.parametrize(
    ("bad_sql", "expected_code"),
    [
        ("INSERT INTO orders (order_id) VALUES (1)", "WRITE_OPERATION_FORBIDDEN"),
        ("UPDATE orders SET total_amount = 0", "WRITE_OPERATION_FORBIDDEN"),
        ("DELETE FROM orders", "WRITE_OPERATION_FORBIDDEN"),
        ("MERGE INTO orders o USING customers c ON o.customer_id = c.customer_id WHEN MATCHED THEN DELETE", "WRITE_OPERATION_FORBIDDEN"),
        ("DROP TABLE orders", "WRITE_OPERATION_FORBIDDEN"),
        ("ALTER TABLE orders ADD COLUMN x INT", "WRITE_OPERATION_FORBIDDEN"),
        ("CREATE TABLE evil (id INT)", "WRITE_OPERATION_FORBIDDEN"),
        ("TRUNCATE TABLE orders", "WRITE_OPERATION_FORBIDDEN"),
        ("GRANT SELECT ON orders TO public", "WRITE_OPERATION_FORBIDDEN"),
        ("REVOKE SELECT ON orders FROM public", "WRITE_OPERATION_FORBIDDEN"),
        ("BEGIN", "UNSUPPORTED_STATEMENT"),
        ("COMMIT", "UNSUPPORTED_STATEMENT"),
        ("ROLLBACK", "UNSUPPORTED_STATEMENT"),
        ("SAVEPOINT sp1", "UNSUPPORTED_STATEMENT"),
        ("SET search_path TO public", "UNSUPPORTED_STATEMENT"),
        ("SHOW all", "UNSUPPORTED_STATEMENT"),
        ("COPY orders TO STDOUT", "UNSUPPORTED_STATEMENT"),
        ("EXPLAIN SELECT customer_id FROM customers", "UNSUPPORTED_STATEMENT"),
        ("CALL do_something()", "UNSUPPORTED_STATEMENT"),
        ("DO $$ BEGIN END $$", "UNSUPPORTED_STATEMENT"),
        ("VACUUM orders", "UNSUPPORTED_STATEMENT"),
        ("ANALYZE orders", "UNSUPPORTED_STATEMENT"),
        ("LOCK TABLE orders", "UNSUPPORTED_STATEMENT"),
        ("PREPARE p AS SELECT 1", "UNSUPPORTED_STATEMENT"),
        ("EXECUTE p", "UNSUPPORTED_STATEMENT"),
        ("LISTEN chan", "UNSUPPORTED_STATEMENT"),
        ("NOTIFY chan", "UNSUPPORTED_STATEMENT"),
        ("VALUES (1, 2)", "UNSUPPORTED_STATEMENT"),
        ("SELECT customer_id FROM orders TABLESAMPLE SYSTEM (10)", "UNSUPPORTED_STATEMENT"),
        ("SELECT a FROM (VALUES (1, 2)) AS v(a, b)", "UNSUPPORTED_STATEMENT"),
    ],
)
def test_dml_ddl_dcl_transaction_and_admin_commands_rejected(
    bad_sql: str,
    expected_code: str,
) -> None:
    res = validate_sql(bad_sql, _sample_schema())
    assert res.is_valid is False
    assert res.is_read_only_ast is False
    assert expected_code in _error_codes(res)


@pytest.mark.parametrize(
    ("bad_sql", "expected_code"),
    [
        ("SELECT customer_id INTO new_table FROM customers", "SELECT_INTO_FORBIDDEN"),
        ("SELECT customer_id FROM customers FOR UPDATE", "LOCKING_CLAUSE_FORBIDDEN"),
        ("SELECT customer_id FROM customers FOR SHARE", "LOCKING_CLAUSE_FORBIDDEN"),
        (
            "WITH RECURSIVE r AS (SELECT 1 AS n UNION ALL SELECT n + 1 FROM r WHERE n < 5) "
            "SELECT n FROM r",
            "RECURSIVE_CTE_FORBIDDEN",
        ),
        (
            "WITH deleted AS (DELETE FROM orders RETURNING order_id) "
            "SELECT order_id FROM deleted",
            "WRITE_OPERATION_FORBIDDEN",
        ),
        (
            "WITH inserted AS (INSERT INTO orders (order_id) VALUES (99) RETURNING order_id) "
            "SELECT order_id FROM inserted",
            "WRITE_OPERATION_FORBIDDEN",
        ),
        (
            "WITH updated AS (UPDATE orders SET total_amount = 0 RETURNING order_id) "
            "SELECT order_id FROM updated",
            "WRITE_OPERATION_FORBIDDEN",
        ),
    ],
)
def test_select_into_locking_recursive_cte_and_modifying_cte_rejected(
    bad_sql: str,
    expected_code: str,
) -> None:
    res = validate_sql(bad_sql, _sample_schema())
    assert res.is_valid is False
    assert res.is_read_only_ast is False
    assert expected_code in _error_codes(res)


@pytest.mark.parametrize(
    ("bad_sql", "expected_code"),
    [
        ("SELECT tablename FROM pg_catalog.pg_tables", "SYSTEM_CATALOG_ACCESS"),
        ("SELECT table_name FROM information_schema.tables", "SYSTEM_CATALOG_ACCESS"),
        ('SELECT tablename FROM "pg_catalog".pg_tables', "SYSTEM_CATALOG_ACCESS"),
        ("SELECT relname FROM pg_toast.pg_toast_123", "SYSTEM_CATALOG_ACCESS"),
        ("SELECT x FROM pg_temp_1.scratch", "SYSTEM_CATALOG_ACCESS"),
        ("SELECT x FROM other_schema.orders", "DISALLOWED_SCHEMA"),
        ("SELECT x FROM other_db.public.orders", "DISALLOWED_SCHEMA"),
        ('SELECT x FROM "Public".orders', "DISALLOWED_SCHEMA"),
    ],
)
def test_system_catalogs_and_disallowed_schemas_rejected(
    bad_sql: str,
    expected_code: str,
) -> None:
    res = validate_sql(bad_sql, _sample_schema("public"))
    assert res.is_valid is False
    assert res.is_read_only_ast is False
    assert expected_code in _error_codes(res)


def test_allowed_schemas_override_in_policy() -> None:
    schema = _sample_schema("public")
    policy = SQLValidationPolicy(allowed_schemas=("public", "analytics"))

    # Schema is permitted by policy (not DISALLOWED_SCHEMA), but unintrospected
    # schemas fail closed with UNRESOLVED_SCOPE in Stage 4 rather than skipping validation.
    unintrospected = validate_sql("SELECT order_id FROM analytics.orders", schema, policy)
    assert unintrospected.is_valid is False
    assert unintrospected.is_read_only_ast is True
    assert unintrospected.is_schema_validated is False
    assert "UNRESOLVED_SCOPE" in _error_codes(unintrospected)
    assert "DISALLOWED_SCHEMA" not in _error_codes(unintrospected)

    # Matching introspected schema succeeds when listed in allowed_schemas.
    analytics_schema = _sample_schema("analytics")
    ok = validate_sql("SELECT order_id FROM analytics.orders", analytics_schema, policy)
    assert ok.is_valid is True
    assert ok.is_schema_validated is True
    assert ok.referenced_tables == ("orders",)

    still_blocked = validate_sql("SELECT tablename FROM pg_catalog.pg_tables", schema, policy)
    assert still_blocked.is_valid is False
    assert "SYSTEM_CATALOG_ACCESS" in _error_codes(still_blocked)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT COUNT(*), SUM(total_amount), AVG(total_amount), MIN(total_amount), MAX(total_amount) FROM orders",
        "SELECT COALESCE(total_amount, 0), NULLIF(total_amount, 0), GREATEST(total_amount, 1), LEAST(total_amount, 999) FROM orders",
        "SELECT ABS(total_amount), ROUND(total_amount, 2), FLOOR(total_amount), CEIL(total_amount), CEILING(total_amount), TRUNC(total_amount, 1) FROM orders",
        "SELECT POWER(total_amount, 2), SQRT(total_amount), SIGN(total_amount), MOD(order_id, 2) FROM orders",
        "SELECT DATE_TRUNC('month', order_date), DATE_PART('year', order_date), EXTRACT(YEAR FROM order_date), TO_CHAR(order_date, 'YYYY-MM'), AGE(order_date) FROM orders",
        "SELECT LOWER(email), UPPER(email), TRIM(email), BTRIM(email), SUBSTRING(email, 1, 5), LENGTH(email), CONCAT(email, '!'), SPLIT_PART(email, '@', 1), POSITION('@' IN email), LEFT(email, 3), RIGHT(email, 3), LPAD(email, 20, ' ') FROM customers",
        "SELECT STRING_AGG(order_status, ','), BOOL_AND(total_amount > 0), BOOL_OR(total_amount > 0) FROM orders",
        "SELECT ROW_NUMBER() OVER (), RANK() OVER (), DENSE_RANK() OVER (), LAG(total_amount) OVER (), LEAD(total_amount) OVER (), FIRST_VALUE(total_amount) OVER (), LAST_VALUE(total_amount) OVER (), NTILE(4) OVER () FROM orders",
        "SELECT CAST(order_id AS TEXT), CURRENT_DATE, CURRENT_TIMESTAMP, NOW() FROM orders",
    ],
)
def test_allowed_postgresql_functions_pass(sql: str) -> None:
    res = validate_sql(sql, _sample_schema())
    assert res.is_valid is True, f"Expected allowed functions in {sql!r}, got {res.issues}"


@pytest.mark.parametrize(
    ("bad_sql", "expected_code"),
    [
        ("SELECT pg_sleep(10)", "DISALLOWED_FUNCTION"),
        ("SELECT PG_SLEEP_FOR('1 second')", "DISALLOWED_FUNCTION"),
        ("SELECT pg_catalog.pg_sleep(5)", "SYSTEM_CATALOG_ACCESS"),
        ("SELECT public.pg_sleep(5)", "DISALLOWED_FUNCTION"),
        ("SELECT public.my_custom_fn(1)", "DISALLOWED_FUNCTION"),
        ("SELECT version()", "DISALLOWED_FUNCTION"),
        ("SELECT pg_catalog.version()", "SYSTEM_CATALOG_ACCESS"),
        ("SELECT current_user", "DISALLOWED_FUNCTION"),
        ("SELECT session_user", "DISALLOWED_FUNCTION"),
        ("SELECT current_schema()", "DISALLOWED_FUNCTION"),
        ("SELECT current_database()", "DISALLOWED_FUNCTION"),
        ("SELECT inet_server_addr()", "DISALLOWED_FUNCTION"),
        ("SELECT set_config('search_path', 'evil', false)", "DISALLOWED_FUNCTION"),
        ("SELECT current_setting('data_directory')", "DISALLOWED_FUNCTION"),
        ("SELECT pg_read_file('/etc/passwd')", "DISALLOWED_FUNCTION"),
        ("SELECT lo_export(1, '/tmp/out')", "DISALLOWED_FUNCTION"),
        ("SELECT pg_terminate_backend(123)", "DISALLOWED_FUNCTION"),
        ("SELECT nextval('orders_order_id_seq')", "DISALLOWED_FUNCTION"),
        ("SELECT query_to_xml('SELECT 1', true, false, '')", "DISALLOWED_FUNCTION"),
        ("SELECT unknown_udf(order_id) FROM orders", "DISALLOWED_FUNCTION"),
        ("SELECT dblink('host=evil', 'SELECT 1')", "DISALLOWED_FUNCTION"),
        ("SELECT x FROM dblink('host=evil', 'SELECT 1') AS t(x INT)", "DISALLOWED_FUNCTION"),
        ("SELECT g FROM generate_series(1, 1000000) AS g", "DISALLOWED_FUNCTION"),
        ("SELECT u FROM unnest(ARRAY[1, 2, 3]) AS u", "DISALLOWED_FUNCTION"),
    ],
)
def test_disallowed_special_and_table_valued_functions_rejected(
    bad_sql: str,
    expected_code: str,
) -> None:
    res = validate_sql(bad_sql, _sample_schema())
    assert res.is_valid is False
    assert res.is_read_only_ast is False
    assert expected_code in _error_codes(res)


def test_select_star_and_cross_join_warnings_and_policy_toggle() -> None:
    schema = _sample_schema()

    star_res = validate_sql("SELECT * FROM orders", schema)
    assert star_res.is_valid is True
    assert "SELECT_STAR_USED" in _warning_codes(star_res)
    assert star_res.has_warnings is True
    assert star_res.warning_issues[0].severity == SQLValidationSeverity.WARNING

    tbl_star_res = validate_sql("SELECT o.* FROM orders o", schema)
    assert tbl_star_res.is_valid is True
    assert "SELECT_STAR_USED" in _warning_codes(tbl_star_res)

    star_blocked = validate_sql(
        "SELECT * FROM orders",
        schema,
        policy=SQLValidationPolicy(allow_select_star=False),
    )
    assert star_blocked.is_valid is False
    assert "UNSUPPORTED_STATEMENT" in _error_codes(star_blocked)

    cross_res = validate_sql(
        "SELECT c.customer_id, o.order_id FROM customers c CROSS JOIN orders o",
        schema,
    )
    assert cross_res.is_valid is True
    assert "CROSS_JOIN_USED" in _warning_codes(cross_res)
    assert cross_res.has_errors is False

    # Suppressing warnings via policy still keeps queries valid with no warnings.
    quiet = validate_sql(
        "SELECT * FROM customers c CROSS JOIN orders o",
        schema,
        policy=SQLValidationPolicy(warn_on_select_star=False, warn_on_cross_join=False),
    )
    assert quiet.is_valid is True
    assert quiet.warnings == ()


def test_every_configured_complexity_limit_enforced() -> None:
    schema = _sample_schema()

    # 1. max_sql_length
    res_len = validate_sql(
        "SELECT customer_id FROM customers",
        schema,
        policy=SQLValidationPolicy(max_sql_length=10),
    )
    assert res_len.is_valid is False
    assert "COMPLEXITY_LIMIT_EXCEEDED" in _error_codes(res_len)

    # 2. max_ast_nodes
    res_nodes = validate_sql(
        "SELECT customer_id, email, customer_id, email FROM customers WHERE customer_id IN (1,2,3,4,5,6,7,8,9,10)",
        schema,
        policy=SQLValidationPolicy(max_ast_nodes=12),
    )
    assert res_nodes.is_valid is False
    assert "COMPLEXITY_LIMIT_EXCEEDED" in _error_codes(res_nodes)

    # 3. max_cte_count
    res_cte_count = validate_sql(
        "WITH a AS (SELECT customer_id FROM customers), b AS (SELECT order_id FROM orders) SELECT customer_id FROM a",
        schema,
        policy=SQLValidationPolicy(max_cte_count=1),
    )
    assert res_cte_count.is_valid is False
    assert "COMPLEXITY_LIMIT_EXCEEDED" in _error_codes(res_cte_count)

    # 4. max_cte_depth
    res_cte_depth = validate_sql(
        "WITH outer_cte AS ("
        "  WITH inner_cte AS (SELECT customer_id FROM customers) "
        "  SELECT customer_id FROM inner_cte"
        ") SELECT customer_id FROM outer_cte",
        schema,
        policy=SQLValidationPolicy(max_cte_depth=1),
    )
    assert res_cte_depth.is_valid is False
    assert "COMPLEXITY_LIMIT_EXCEEDED" in _error_codes(res_cte_depth)

    # 5. max_subquery_depth
    res_subq = validate_sql(
        "SELECT customer_id FROM (SELECT customer_id FROM (SELECT customer_id FROM customers) s1) s2",
        schema,
        policy=SQLValidationPolicy(max_subquery_depth=1),
    )
    assert res_subq.is_valid is False
    assert "COMPLEXITY_LIMIT_EXCEEDED" in _error_codes(res_subq)

    # 6. max_joins
    res_joins = validate_sql(
        "SELECT c.customer_id FROM customers c "
        "JOIN orders o1 ON o1.customer_id = c.customer_id "
        "JOIN orders o2 ON o2.customer_id = c.customer_id",
        schema,
        policy=SQLValidationPolicy(max_joins=1),
    )
    assert res_joins.is_valid is False
    assert "COMPLEXITY_LIMIT_EXCEEDED" in _error_codes(res_joins)

    # 7. max_function_depth
    res_func_depth = validate_sql(
        "SELECT UPPER(LOWER(TRIM(email))) FROM customers",
        schema,
        policy=SQLValidationPolicy(max_function_depth=2),
    )
    assert res_func_depth.is_valid is False
    assert "COMPLEXITY_LIMIT_EXCEEDED" in _error_codes(res_func_depth)


def test_untrusted_llm_metadata_ignored_and_non_generated_response_rejected() -> None:
    schema = _sample_schema()
    llm_resp = NL2SQLResponse(
        status="generated",
        question="Count customers",
        generated_sql="SELECT COUNT(*) AS cnt FROM customers",
        explanation="Counts customers.",
        referenced_tables=("totally_fake_table",),
        database_name="querymate_db",
        schema_name="public",
        model="gemini-3.5-flash-lite",
    )
    res = validate_nl2sql_response(llm_resp, schema)
    assert res.is_valid is True
    assert res.referenced_tables == ("customers",)
    assert "totally_fake_table" not in res.referenced_tables
    # M5 NL2SQLResponse remains unvalidated in-place.
    assert llm_resp.is_validated is False

    refused = NL2SQLResponse(
        status="unsupported",
        question="Drop orders",
        generated_sql=None,
        explanation="Write requests are unsupported.",
        database_name="querymate_db",
        schema_name="public",
        model="gemini-3.5-flash-lite",
    )
    refused_res = validate_nl2sql_response(refused, schema)
    assert refused_res.is_valid is False
    assert "NON_GENERATED_RESPONSE" in _error_codes(refused_res)


def test_caller_input_errors_and_internal_ast_error_sanitized() -> None:
    schema = _sample_schema()
    validator = SQLValidator()

    with pytest.raises(SQLValidationError, match="DatabaseSchema"):
        validate_sql("SELECT 1", "not-a-schema")  # type: ignore[arg-type]

    with pytest.raises(SQLValidationError, match="SQLValidationPolicy"):
        validate_sql("SELECT 1", schema, policy="bad-policy")  # type: ignore[arg-type]

    with pytest.raises(SQLValidationError, match="string"):
        validator.validate(123, schema)  # type: ignore[arg-type]

    with pytest.raises(SQLValidationError, match="NL2SQLResponse"):
        validate_nl2sql_response("not-a-response", schema)  # type: ignore[arg-type]

    # Unexpected internal SQLGlot exception fails closed with sanitized message.
    secret = "SecretDbPasswordShouldNeverLeak!99"
    with patch("backend.services.sql_validator.sqlglot.parse", side_effect=RuntimeError(secret)):
        failed = validator.validate("SELECT customer_id FROM customers", schema)
    assert failed.is_valid is False
    assert "INTERNAL_AST_ERROR" in _error_codes(failed)
    assert secret not in str(failed.errors[0].message)
    assert secret not in str(failed.errors[0].detail or "")
