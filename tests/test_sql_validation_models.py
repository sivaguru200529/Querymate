"""Offline unit tests for Milestone 6 SQL validation models and policy."""

from datetime import datetime, timezone
from enum import Enum
from typing import get_args

import pytest
from pydantic import ValidationError

from backend.models import (
    NL2SQLResponse,
    SQLValidationCode,
    SQLValidationDialect,
    SQLValidationIssue,
    SQLValidationPolicy,
    SQLValidationResult,
    SQLValidationSeverity,
)


def test_default_policy_values_and_dialect() -> None:
    policy = SQLValidationPolicy()

    assert policy.dialect == "postgres"
    assert policy.allowed_schemas is None
    assert policy.allow_set_operations is True
    assert policy.allow_comments is False
    assert policy.allow_select_star is True
    assert policy.allow_recursive_cte is False
    assert policy.warn_on_select_star is True
    assert policy.warn_on_cross_join is True
    assert policy.max_sql_length == 10_000
    assert policy.max_ast_nodes == 1_000
    assert policy.max_cte_count == 5
    assert policy.max_cte_depth == 3
    assert policy.max_subquery_depth == 5
    assert policy.max_joins == 10
    assert policy.max_function_depth == 10


def test_policy_custom_values_normalization_and_bounds() -> None:
    policy = SQLValidationPolicy(
        allowed_schemas=("  public  ", "analytics", "public"),
        allow_comments=True,
        allow_select_star=False,
        allow_recursive_cte=True,
        warn_on_select_star=False,
        warn_on_cross_join=False,
        max_sql_length=500,
        max_ast_nodes=100,
        max_cte_count=2,
        max_cte_depth=2,
        max_subquery_depth=3,
        max_joins=4,
        max_function_depth=5,
    )
    assert policy.allowed_schemas == ("public", "analytics")
    assert isinstance(policy.allowed_schemas, tuple)

    # Invalid bounds, empty schema lists, wrong dialect, and extra fields rejected
    invalid_kwargs: list[dict[str, object]] = [
        {"dialect": "mysql"},
        {"allowed_schemas": ()},
        {"allowed_schemas": ("   ",)},
        {"allowed_schemas": ("bad\x00schema",)},
        {"allowed_schemas": ("s" * 129,)},
        {"max_sql_length": 0},
        {"max_sql_length": 100_001},
        {"max_ast_nodes": 9},
        {"max_ast_nodes": 50_001},
        {"max_cte_count": -1},
        {"max_cte_count": 51},
        {"max_cte_depth": -1},
        {"max_cte_depth": 21},
        {"max_subquery_depth": -1},
        {"max_subquery_depth": 21},
        {"max_joins": -1},
        {"max_joins": 51},
        {"max_function_depth": 0},
        {"max_function_depth": 51},
        {"unexpected_flag": True},
    ]
    for kwargs in invalid_kwargs:
        with pytest.raises(ValidationError):
            SQLValidationPolicy(**kwargs)  # type: ignore[arg-type]

    # Frozen immutability
    with pytest.raises(ValidationError):
        policy.allow_comments = True  # type: ignore[misc]


def test_required_codes_and_severities_present() -> None:
    assert issubclass(SQLValidationSeverity, str)
    assert issubclass(SQLValidationSeverity, Enum)
    assert {item.value for item in SQLValidationSeverity} == {"error", "warning"}
    assert SQLValidationSeverity.ERROR == "error"
    assert SQLValidationSeverity.WARNING == "warning"

    dialects = set(get_args(SQLValidationDialect))
    assert dialects == {"postgres"}

    codes = set(get_args(SQLValidationCode))
    required_codes = {
        "EMPTY_SQL",
        "INVALID_INPUT",
        "SYNTAX_ERROR",
        "MULTIPLE_STATEMENTS",
        "UNSUPPORTED_STATEMENT",
        "WRITE_OPERATION_FORBIDDEN",
        "LOCKING_CLAUSE_FORBIDDEN",
        "SELECT_INTO_FORBIDDEN",
        "RECURSIVE_CTE_FORBIDDEN",
        "DISALLOWED_SCHEMA",
        "SYSTEM_CATALOG_ACCESS",
        "DISALLOWED_FUNCTION",
        "UNKNOWN_TABLE",
        "UNKNOWN_COLUMN",
        "AMBIGUOUS_COLUMN",
        "UNRESOLVED_SCOPE",
        "COMMENT_NOT_ALLOWED",
        "COMPLEXITY_LIMIT_EXCEEDED",
        "NON_GENERATED_RESPONSE",
        "INTERNAL_AST_ERROR",
        "SELECT_STAR_USED",
        "CROSS_JOIN_USED",
    }
    assert required_codes.issubset(codes)


def test_sql_validation_issue_construction_normalization_and_immutability() -> None:
    err = SQLValidationIssue(
        code="WRITE_OPERATION_FORBIDDEN",
        severity="error",
        message="  DELETE statements are not permitted.  ",
        detail="  Found Delete node inside CTE  ",
    )
    assert err.code == "WRITE_OPERATION_FORBIDDEN"
    assert err.severity == "error"
    assert err.message == "DELETE statements are not permitted."
    assert err.detail == "Found Delete node inside CTE"

    warn = SQLValidationIssue(
        code="SELECT_STAR_USED",
        severity="warning",
        message="SELECT * used; explicit columns are preferred.",
        detail="   ",
    )
    assert warn.detail is None

    with pytest.raises(ValidationError):
        SQLValidationIssue(
            code="NOT_A_CODE",  # type: ignore[arg-type]
            severity="error",
            message="Bad code",
        )
    with pytest.raises(ValidationError):
        SQLValidationIssue(
            code="SYNTAX_ERROR",
            severity="critical",  # type: ignore[arg-type]
            message="Bad severity",
        )
    with pytest.raises(ValidationError):
        SQLValidationIssue(
            code="SYNTAX_ERROR",
            severity="error",
            message="   ",
        )
    with pytest.raises(ValidationError):
        SQLValidationIssue(
            code="SYNTAX_ERROR",
            severity="error",
            message="Bad\x00message",
        )
    with pytest.raises(ValidationError):
        SQLValidationIssue(
            code="SYNTAX_ERROR",
            severity="error",
            message="m" * 501,
        )
    with pytest.raises(ValidationError):
        SQLValidationIssue(
            code="SYNTAX_ERROR",
            severity="error",
            message="Valid message",
            detail="d" * 501,
        )
    with pytest.raises(ValidationError):
        SQLValidationIssue(
            code="SYNTAX_ERROR",
            severity="error",
            message="Valid message",
            extra_field="nope",  # type: ignore[call-arg]
        )
    with pytest.raises(ValidationError):
        err.message = "mutated"  # type: ignore[misc]


def test_valid_result_construction_warnings_and_json_roundtrip() -> None:
    warn_issue = SQLValidationIssue(
        code="SELECT_STAR_USED",
        severity="warning",
        message="SELECT * used on table orders.",
    )
    result = SQLValidationResult(
        is_valid=True,
        original_sql="SELECT * FROM orders",
        normalized_sql="  SELECT * FROM orders  ",
        statement_type=" select ",
        schema_name=" public ",
        referenced_tables=("orders", "orders", "customers"),
        referenced_columns=("orders.order_id", "orders.order_id"),
        issues=(warn_issue,),
        warnings=("SELECT * used on table orders.", "SELECT * used on table orders."),
        is_read_only_ast=True,
        is_schema_validated=True,
    )

    assert result.is_valid is True
    assert result.normalized_sql == "SELECT * FROM orders"
    assert result.statement_type == "SELECT"
    assert result.dialect == "postgres"
    assert result.schema_name == "public"
    assert result.referenced_tables == ("orders", "customers")
    assert result.referenced_columns == ("orders.order_id",)
    assert result.warnings == ("SELECT * used on table orders.",)
    assert result.errors == ()
    assert result.warning_issues == (warn_issue,)
    assert result.has_errors is False
    assert result.has_warnings is True
    assert isinstance(result.referenced_tables, tuple)
    assert isinstance(result.referenced_columns, tuple)
    assert isinstance(result.issues, tuple)
    assert isinstance(result.warnings, tuple)
    assert result.validated_at.tzinfo == timezone.utc
    assert isinstance(result.validated_at, datetime)

    # JSON round-trip and immutability
    reloaded = SQLValidationResult.model_validate_json(result.model_dump_json())
    assert reloaded == result

    with pytest.raises(ValidationError):
        result.is_valid = False  # type: ignore[misc]
    with pytest.raises(ValidationError):
        result.issues = ()  # type: ignore[misc]
    with pytest.raises(TypeError):
        result.referenced_tables[0] = "other"  # type: ignore[index]


def test_invalid_result_construction_partial_validation() -> None:
    # Failed during parsing (neither AST read-only nor schema validated)
    syntax_err = SQLValidationIssue(
        code="SYNTAX_ERROR",
        severity="error",
        message="Unable to parse SQL statement.",
    )
    parse_failed = SQLValidationResult(
        is_valid=False,
        original_sql="SELECT FROM",
        schema_name="public",
        issues=(syntax_err,),
        is_read_only_ast=False,
        is_schema_validated=False,
    )
    assert parse_failed.is_valid is False
    assert parse_failed.normalized_sql is None
    assert parse_failed.errors == (syntax_err,)
    assert parse_failed.has_errors is True
    assert parse_failed.has_warnings is False

    # Empty SQL allowed on original_sql for EMPTY_SQL result
    empty_result = SQLValidationResult(
        is_valid=False,
        original_sql="",
        schema_name="public",
        issues=(
            SQLValidationIssue(
                code="EMPTY_SQL",
                severity="error",
                message="SQL input is empty.",
            ),
        ),
    )
    assert empty_result.original_sql == ""

    # Read-only AST succeeded, schema validation failed (partial progress allowed)
    schema_failed = SQLValidationResult(
        is_valid=False,
        original_sql="SELECT secret_col FROM orders",
        statement_type="SELECT",
        schema_name="public",
        referenced_tables=("orders",),
        issues=(
            SQLValidationIssue(
                code="UNKNOWN_COLUMN",
                severity="error",
                message="Column 'secret_col' does not exist on table 'orders'.",
            ),
        ),
        is_read_only_ast=True,
        is_schema_validated=False,
    )
    assert schema_failed.is_read_only_ast is True
    assert schema_failed.is_schema_validated is False


def test_result_invariants_reject_inconsistent_states_and_extra_fields() -> None:
    error_issue = SQLValidationIssue(
        code="UNKNOWN_TABLE",
        severity="error",
        message="Table 'payroll' does not exist.",
    )
    warning_issue = SQLValidationIssue(
        code="CROSS_JOIN_USED",
        severity="warning",
        message="CROSS JOIN may produce a large cartesian product.",
    )

    # Valid result cannot contain errors
    with pytest.raises(ValidationError, match="error-severity"):
        SQLValidationResult(
            is_valid=True,
            original_sql="SELECT * FROM payroll",
            normalized_sql="SELECT * FROM payroll",
            statement_type="SELECT",
            schema_name="public",
            issues=(error_issue,),
            is_read_only_ast=True,
            is_schema_validated=True,
        )

    # Valid result requires is_read_only_ast=True
    with pytest.raises(ValidationError, match="is_read_only_ast"):
        SQLValidationResult(
            is_valid=True,
            original_sql="SELECT 1",
            normalized_sql="SELECT 1",
            statement_type="SELECT",
            schema_name="public",
            is_read_only_ast=False,
            is_schema_validated=True,
        )

    # AST-only valid result (is_schema_validated=False) is allowed honestly for Stage 3
    ast_only = SQLValidationResult(
        is_valid=True,
        original_sql="SELECT 1",
        normalized_sql="SELECT 1",
        statement_type="SELECT",
        schema_name="public",
        is_read_only_ast=True,
        is_schema_validated=False,
    )
    assert ast_only.is_valid is True
    assert ast_only.is_read_only_ast is True
    assert ast_only.is_schema_validated is False

    # Valid result requires non-empty normalized_sql and statement_type
    with pytest.raises(ValidationError, match="normalized_sql"):
        SQLValidationResult(
            is_valid=True,
            original_sql="SELECT 1",
            normalized_sql="   ",
            statement_type="SELECT",
            schema_name="public",
            is_read_only_ast=True,
            is_schema_validated=True,
        )
    with pytest.raises(ValidationError, match="statement_type"):
        SQLValidationResult(
            is_valid=True,
            original_sql="SELECT 1",
            normalized_sql="SELECT 1",
            statement_type=None,
            schema_name="public",
            is_read_only_ast=True,
            is_schema_validated=True,
        )

    # Invalid result requires at least one error-severity issue
    with pytest.raises(ValidationError, match="at least one error-severity issue"):
        SQLValidationResult(
            is_valid=False,
            original_sql="SELECT 1",
            schema_name="public",
            issues=(warning_issue,),
        )

    # Invalid result cannot claim both read-only AST and schema validation passed
    with pytest.raises(ValidationError, match="both is_read_only_ast=True"):
        SQLValidationResult(
            is_valid=False,
            original_sql="SELECT 1",
            schema_name="public",
            issues=(error_issue,),
            is_read_only_ast=True,
            is_schema_validated=True,
        )

    # Invalid result must not emit normalized_sql
    with pytest.raises(ValidationError, match="normalized_sql must be None"):
        SQLValidationResult(
            is_valid=False,
            original_sql="SELECT * FROM payroll",
            normalized_sql="SELECT * FROM payroll",
            schema_name="public",
            issues=(error_issue,),
        )

    # Extra fields rejected
    with pytest.raises(ValidationError):
        SQLValidationResult(
            is_valid=False,
            original_sql="SELECT 1",
            schema_name="public",
            issues=(error_issue,),
            is_safe_to_execute=True,  # type: ignore[call-arg]
        )


def test_models_contain_no_secret_fields_and_preserve_m5_contract() -> None:
    forbidden_field_names = {
        "database_url",
        "password",
        "api_key",
        "google_api_key",
        "credentials",
        "connection_string",
        "traceback",
        "raw_exception",
        "is_safe_to_execute",
    }
    for model_cls in (SQLValidationIssue, SQLValidationPolicy, SQLValidationResult):
        assert forbidden_field_names.isdisjoint(model_cls.model_fields.keys())

    # M5 NL2SQLResponse invariant remains untouched
    with pytest.raises(ValidationError, match="validated"):
        NL2SQLResponse(
            status="generated",
            question="Count orders",
            generated_sql="SELECT COUNT(*) FROM orders",
            is_validated=True,
            explanation="Counts orders.",
            database_name="querymate_db",
            schema_name="public",
            model="gemini-3.5-flash-lite",
        )
