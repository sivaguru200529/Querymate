"""Deterministic, stateless SQLGlot validator for QueryMate Milestone 6 (Stage 3).

Performs PostgreSQL tokenization, single-statement enforcement, comment policy
checks, strict read-only AST allowlisting/denylisting, schema/catalog security
checks, strict function allowlisting (with permanent dangerous-function denylist),
function-backed table rejection, set-operation branch validation, and complexity
guardrails.

Stage 3 intentionally defers schema-aware table, column, alias, and CTE scope
resolution to Stage 4; therefore ``is_schema_validated`` is honestly returned as
``False``. Passing static AST checks is defense-in-depth only and never proves
a query is safe to execute without database-level read-only roles, transactions,
and timeouts.
"""

from collections.abc import Sequence

import sqlglot
from sqlglot import Dialect, ErrorLevel, exp
from sqlglot.errors import ParseError, TokenError
from sqlglot.tokens import Token, TokenType

from backend.models.nl2sql import NL2SQLResponse
from backend.models.schema import DatabaseSchema
from backend.models.sql_validation import (
    SQLValidationCode,
    SQLValidationIssue,
    SQLValidationPolicy,
    SQLValidationResult,
    SQLValidationSeverity,
)
from backend.services._sql_schema_resolver import resolve_schema_references


class SQLValidationError(ValueError):
    """Raised for invalid caller inputs to the SQL validator service."""


_POSTGRES_DIALECT_NAME = "postgres"

_ALLOWED_ROOT_TYPES: tuple[type[exp.Expr], ...] = (exp.Select,)
_ALLOWED_SET_OP_TYPES: tuple[type[exp.Expr], ...] = (
    exp.Union,
    exp.Intersect,
    exp.Except,
)

# Forbidden statement / side-effect / command AST nodes anywhere in the tree.
_FORBIDDEN_WRITE_TYPES: tuple[type[exp.Expr], ...] = (
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Merge,
    exp.Drop,
    exp.Alter,
    exp.Create,
    exp.TruncateTable,
    exp.Grant,
    exp.Revoke,
)

_FORBIDDEN_UNSUPPORTED_TYPES: tuple[type[exp.Expr], ...] = (
    exp.Command,
    exp.Copy,
    exp.Set,
    exp.Pragma,
    exp.Show,
    exp.Transaction,
    exp.Commit,
    exp.Rollback,
    exp.Comment,
    exp.Analyze,
    exp.TableSample,
)

_SYSTEM_SCHEMAS: frozenset[str] = frozenset(
    {
        "pg_catalog",
        "information_schema",
        "pg_toast",
    }
)
_SYSTEM_SCHEMA_PREFIXES: tuple[str, ...] = (
    "pg_temp",
    "pg_toast_temp",
)

# Verified specialized SQLGlot 30.40.0 expression classes permitted as functions.
_ALLOWED_FUNC_TYPES: tuple[type[exp.Func], ...] = tuple(
    getattr(exp, name)
    for name in (
        # Aggregates
        "Count",
        "Sum",
        "Avg",
        "Min",
        "Max",
        "GroupConcat",
        "ArrayAgg",
        "Stddev",
        "StddevPop",
        "StddevSamp",
        "Variance",
        "VariancePop",
        "PercentileCont",
        "PercentileDisc",
        "Median",
        "LogicalAnd",
        "LogicalOr",
        # SQL operators / predicates that inherit from exp.Func in SQLGlot 30.x
        "And",
        "Or",
        "Case",
        "Exists",
        "Array",
        # Null / conditional / comparison
        "Coalesce",
        "Nullif",
        "If",
        "Greatest",
        "Least",
        # Numeric / math
        "Abs",
        "Round",
        "Floor",
        "Ceil",
        "Trunc",
        "Pow",
        "Sqrt",
        "Sign",
        "Ln",
        "Log",
        "Exp",
        # Date / time (read-only)
        "TimestampTrunc",
        "DateTrunc",
        "Extract",
        "TimeToStr",
        "StrToDate",
        "StrToTime",
        "CurrentDate",
        "CurrentTimestamp",
        "CurrentTime",
        "DateAdd",
        "DateSub",
        "DateDiff",
        "ToChar",
        # String
        "Lower",
        "Upper",
        "Trim",
        "Substring",
        "Length",
        "Concat",
        "ConcatWs",
        "Replace",
        "SplitPart",
        "StrPosition",
        "Left",
        "Right",
        "Pad",
        "Initcap",
        "Repeat",
        "Reverse",
        "Translate",
        "Overlay",
        "StartsWith",
        "RegexpLike",
        "RegexpReplace",
        # Window / ranking
        "RowNumber",
        "Rank",
        "DenseRank",
        "Lag",
        "Lead",
        "FirstValue",
        "LastValue",
        "Ntile",
        "PercentRank",
        "CumeDist",
        # Type conversion
        "Cast",
        "TryCast",
        "ToNumber",
    )
    if hasattr(exp, name) and issubclass(getattr(exp, name), exp.Func)
)

# Permanent denylist of specialized SQLGlot function nodes (secondary backstop).
_DENIED_FUNC_TYPES: tuple[type[exp.Func], ...] = tuple(
    getattr(exp, name)
    for name in (
        "CurrentVersion",
        "CurrentUser",
        "SessionUser",
        "CurrentSchema",
        "CurrentCatalog",
        "CurrentRole",
        "ExplodingGenerateSeries",
        "GenerateSeries",
        "Explode",
        "Unnest",
    )
    if hasattr(exp, name) and issubclass(getattr(exp, name), exp.Func)
)

# Strict allowlist of lowercase anonymous PostgreSQL function names.
_ALLOWED_ANONYMOUS_FUNCTIONS: frozenset[str] = frozenset(
    {
        "age",
        "btrim",
        "ltrim",
        "rtrim",
        "strpos",
        "char_length",
        "character_length",
        "octet_length",
        "bool_and",
        "bool_or",
        "every",
        "stddev_samp",
        "stddev_pop",
        "var_samp",
        "var_pop",
        "to_date",
        "to_timestamp",
        "make_date",
        "make_timestamp",
        "justify_interval",
        "width_bucket",
        "json_typeof",
        "jsonb_typeof",
        "json_array_length",
        "jsonb_array_length",
        "json_extract_path",
        "json_extract_path_text",
        "jsonb_extract_path",
        "jsonb_extract_path_text",
        "date_part",
        "date_trunc",
        "regexp_match",
    }
)

# Permanent dangerous-function denylist (secondary backstop, lowercase).
_DENIED_FUNCTION_NAMES: frozenset[str] = frozenset(
    {
        # Sleep / resource exhaustion
        "pg_sleep",
        "pg_sleep_for",
        "pg_sleep_until",
        "generate_series",
        "generate_subscripts",
        "unnest",
        # External / network / file I/O
        "dblink",
        "dblink_exec",
        "dblink_connect",
        "dblink_connect_u",
        "dblink_disconnect",
        "dblink_open",
        "dblink_fetch",
        "dblink_close",
        "dblink_send_query",
        "dblink_get_result",
        "pg_read_file",
        "pg_read_binary_file",
        "pg_ls_dir",
        "pg_stat_file",
        "pg_write_file",
        "lo_import",
        "lo_export",
        "lo_unlink",
        "lo_open",
        "lo_put",
        "lo_get",
        "lo_creat",
        "lo_create",
        "copy_to",
        "copy_from",
        # Session / admin / locking / sequence mutation
        "set_config",
        "current_setting",
        "pg_terminate_backend",
        "pg_cancel_backend",
        "pg_reload_conf",
        "pg_rotate_logfile",
        "pg_advisory_lock",
        "pg_advisory_xact_lock",
        "pg_try_advisory_lock",
        "pg_try_advisory_xact_lock",
        "pg_advisory_unlock",
        "pg_advisory_unlock_all",
        "pg_switch_wal",
        "pg_create_restore_point",
        "pg_export_snapshot",
        "nextval",
        "setval",
        "currval",
        "lastval",
        # Dynamic SQL / metadata reflection / host disclosure
        "query_to_xml",
        "query_to_xmlschema",
        "table_to_xml",
        "schema_to_xml",
        "database_to_xml",
        "cursor_to_xml",
        "pg_get_viewdef",
        "pg_get_functiondef",
        "pg_describe_object",
        "has_table_privilege",
        "has_schema_privilege",
        "has_database_privilege",
        "has_function_privilege",
        "version",
        "current_version",
        "current_user",
        "session_user",
        "current_role",
        "current_schema",
        "current_schemas",
        "current_database",
        "current_catalog",
        "inet_server_addr",
        "inet_server_port",
        "inet_client_addr",
        "inet_client_port",
        "pg_backend_pid",
        "pg_postmaster_start_time",
    }
)


def _normalize_pg_identifier(node: exp.Expr | str | None) -> str:
    """Normalize a PostgreSQL identifier respecting double-quote case rules."""
    if node is None:
        return ""
    if isinstance(node, exp.Identifier):
        name = node.name
        return name if node.quoted else name.lower()
    if isinstance(node, str):
        return node.lower()
    return node.name.lower() if hasattr(node, "name") else ""


def _is_system_schema(schema_name: str) -> bool:
    """Return True if a schema identifier refers to a PostgreSQL system schema."""
    lowered = schema_name.lower()
    return lowered in _SYSTEM_SCHEMAS or lowered.startswith(_SYSTEM_SCHEMA_PREFIXES)


def _has_disallowed_control_chars(value: str) -> bool:
    """Return True if text contains ASCII control chars outside tab/LF/CR."""
    for char in value:
        code = ord(char)
        if (code < 32 and char not in ("\t", "\n", "\r")) or code == 127:
            return True
    return False


def _error_issue(
    code: SQLValidationCode,
    message: str,
    detail: str | None = None,
) -> SQLValidationIssue:
    return SQLValidationIssue(
        code=code,
        severity=SQLValidationSeverity.ERROR,
        message=message,
        detail=detail,
    )


def _warning_issue(
    code: SQLValidationCode,
    message: str,
    detail: str | None = None,
) -> SQLValidationIssue:
    return SQLValidationIssue(
        code=code,
        severity=SQLValidationSeverity.WARNING,
        message=message,
        detail=detail,
    )


def _invalid_result(
    *,
    original_sql: str,
    schema_name: str,
    issues: Sequence[SQLValidationIssue],
    warnings: Sequence[str] = (),
    statement_type: str | None = None,
    referenced_tables: Sequence[str] = (),
    referenced_columns: Sequence[str] = (),
    is_read_only_ast: bool = False,
) -> SQLValidationResult:
    return SQLValidationResult(
        is_valid=False,
        original_sql=original_sql,
        normalized_sql=None,
        statement_type=statement_type,
        dialect=_POSTGRES_DIALECT_NAME,
        schema_name=schema_name,
        referenced_tables=tuple(referenced_tables),
        referenced_columns=tuple(referenced_columns),
        issues=tuple(issues),
        warnings=tuple(warnings),
        is_read_only_ast=is_read_only_ast,
        is_schema_validated=False,
    )


def _statement_type_name(node: exp.Expr) -> str:
    if isinstance(node, exp.Select):
        return "SELECT"
    if isinstance(node, exp.Union):
        return "UNION"
    if isinstance(node, exp.Intersect):
        return "INTERSECT"
    if isinstance(node, exp.Except):
        return "EXCEPT"
    return type(node).__name__.upper()


def _detect_comments(raw_sql: str, tokens: Sequence[Token]) -> bool:
    """Detect SQL comments using tokenizer metadata plus comment-only input."""
    if any(token.comments for token in tokens):
        return True
    if not tokens and raw_sql.strip():
        return True
    return False


def _has_multiple_statements_from_tokens(tokens: Sequence[Token]) -> bool:
    """Detect multiple statements or repeated semicolons reliably at token level."""
    seen_semicolon = False
    for index, token in enumerate(tokens):
        if token.token_type == TokenType.SEMICOLON:
            if seen_semicolon:
                return True
            seen_semicolon = True
            # Any token after a semicolon means a second statement or trailing junk.
            if index < len(tokens) - 1:
                return True
    return False


def _measure_cte_depth(node: exp.Expr, current_depth: int = 0) -> int:
    """Compute maximum nesting depth of CTE definitions inside CTE bodies."""
    max_depth = current_depth
    for child in node.iter_expressions():
        next_depth = current_depth + 1 if isinstance(child, exp.CTE) else current_depth
        child_depth = _measure_cte_depth(child, next_depth)
        if child_depth > max_depth:
            max_depth = child_depth
    return max_depth


def _measure_subquery_depth(node: exp.Expr, current_depth: int = 0) -> int:
    """Compute maximum nesting depth of subqueries inside the AST."""
    max_depth = current_depth
    for child in node.iter_expressions():
        next_depth = (
            current_depth + 1 if isinstance(child, exp.Subquery) else current_depth
        )
        child_depth = _measure_subquery_depth(child, next_depth)
        if child_depth > max_depth:
            max_depth = child_depth
    return max_depth


# Expression operators represented as exp.Func subclasses in SQLGlot 30.x
# that should not inflate callable function nesting depth (e.g., chained AND/OR).
_NON_CALL_FUNC_TYPES: tuple[type[exp.Func], ...] = tuple(
    getattr(exp, name)
    for name in ("And", "Or", "Case", "Exists", "Array")
    if hasattr(exp, name) and issubclass(getattr(exp, name), exp.Func)
)


def _measure_function_depth(node: exp.Expr, current_depth: int = 0) -> int:
    """Compute maximum nesting depth of callable SQL function calls."""
    max_depth = current_depth
    for child in node.iter_expressions():
        is_callable_func = isinstance(child, exp.Func) and not isinstance(
            child, _NON_CALL_FUNC_TYPES
        )
        next_depth = current_depth + 1 if is_callable_func else current_depth
        child_depth = _measure_function_depth(child, next_depth)
        if child_depth > max_depth:
            max_depth = child_depth
    return max_depth


def _collect_cte_names(root: exp.Expr) -> set[str]:
    """Collect normalized CTE alias names declared anywhere in the AST."""
    cte_names: set[str] = set()
    for cte in root.find_all(exp.CTE):
        alias_node = cte.args.get("alias")
        if isinstance(alias_node, exp.TableAlias):
            ident = alias_node.this
            name = _normalize_pg_identifier(ident)
            if name:
                cte_names.add(name)
    return cte_names


def _is_select_star(star_node: exp.Star) -> bool:
    """Distinguish SELECT * / SELECT t.* from COUNT(*)."""
    parent = star_node.parent
    if isinstance(parent, exp.Select):
        return True
    if isinstance(parent, exp.Column) and isinstance(parent.parent, exp.Select):
        return True
    return False


def _validate_set_operation_branch(
    branch: exp.Expr,
    issues: list[SQLValidationIssue],
) -> int | None:
    """Validate one set-operation branch and return its output column count if known."""
    target = branch
    while isinstance(target, exp.Subquery) and target.this is not None:
        target = target.this

    if isinstance(target, _ALLOWED_SET_OP_TYPES):
        return _validate_set_operation_arity(target, issues)

    if isinstance(target, exp.Select):
        projections = target.expressions
        if not projections:
            issues.append(
                _error_issue(
                    "SYNTAX_ERROR",
                    "Set operation branch must select at least one expression.",
                )
            )
            return None
        for proj in projections:
            if isinstance(proj, exp.Star) or (
                isinstance(proj, exp.Column) and isinstance(proj.this, exp.Star)
            ):
                issues.append(
                    _error_issue(
                        "UNRESOLVED_SCOPE",
                        "Set operation branch column count cannot be verified when using '*'.",
                        detail="Use explicit column projections in set operations.",
                    )
                )
                return None
        return len(projections)

    issues.append(
        _error_issue(
            "UNSUPPORTED_STATEMENT",
            f"Unsupported branch type '{type(target).__name__}' in set operation.",
        )
    )
    return None


def _validate_set_operation_arity(
    node: exp.Union | exp.Intersect | exp.Except,
    issues: list[SQLValidationIssue],
) -> int | None:
    """Verify both branches of a set operation have compatible output column counts."""
    left_count = _validate_set_operation_branch(node.this, issues)
    right_count = _validate_set_operation_branch(node.expression, issues)
    if left_count is None or right_count is None:
        return None
    if left_count != right_count:
        issues.append(
            _error_issue(
                "SYNTAX_ERROR",
                "Set operation branches have incompatible output column counts.",
                detail=f"Left branch has {left_count}; right branch has {right_count}.",
            )
        )
        return None
    return left_count


def _extract_function_name(func_node: exp.Func) -> str:
    """Return normalized lowercase name for anonymous or specialized function nodes."""
    if isinstance(func_node, exp.Anonymous):
        return func_node.name.lower() if func_node.name else ""
    sql_name = func_node.sql_name() if hasattr(func_node, "sql_name") else ""
    return sql_name.lower() if isinstance(sql_name, str) else type(func_node).__name__.lower()


def _check_schema_identifier(
    *,
    schema_ident: str,
    catalog_ident: str,
    allowed_schemas_normalized: frozenset[str],
    issues: list[SQLValidationIssue],
    context_label: str,
) -> bool:
    """Validate optional catalog/schema qualifiers against system blocks and allowlist."""
    if catalog_ident:
        issues.append(
            _error_issue(
                "DISALLOWED_SCHEMA",
                f"Cross-database qualifier is not permitted for {context_label}.",
                detail=f"catalog={catalog_ident}",
            )
        )
        return False

    if not schema_ident:
        return True

    if _is_system_schema(schema_ident):
        issues.append(
            _error_issue(
                "SYSTEM_CATALOG_ACCESS",
                f"Access to PostgreSQL system schema '{schema_ident}' is forbidden.",
            )
        )
        return False

    if schema_ident not in allowed_schemas_normalized:
        issues.append(
            _error_issue(
                "DISALLOWED_SCHEMA",
                f"Schema '{schema_ident}' is not permitted by the validation policy.",
            )
        )
        return False

    return True


def _validate_ast_nodes(
    root: exp.Expr,
    *,
    policy: SQLValidationPolicy,
    allowed_schemas_normalized: frozenset[str],
    issues: list[SQLValidationIssue],
    warning_issues: list[SQLValidationIssue],
    warning_messages: list[str],
) -> tuple[bool, list[str]]:
    """Inspect all AST nodes for read-only, security, function, and table rules."""
    cte_names = _collect_cte_names(root)
    referenced_tables: list[str] = []
    has_security_or_write_error = False
    qualified_func_ids: set[int] = set()

    for node in root.walk():
        # 1. Hard write/DDL/DCL/command/unsupported checks anywhere in tree
        if isinstance(node, _FORBIDDEN_WRITE_TYPES):
            issues.append(
                _error_issue(
                    "WRITE_OPERATION_FORBIDDEN",
                    f"Statement or clause '{type(node).__name__.upper()}' is forbidden.",
                )
            )
            has_security_or_write_error = True
            continue

        if isinstance(node, _FORBIDDEN_UNSUPPORTED_TYPES):
            issues.append(
                _error_issue(
                    "UNSUPPORTED_STATEMENT",
                    f"Unsupported SQL construct '{type(node).__name__.upper()}' is not allowed.",
                )
            )
            has_security_or_write_error = True
            continue

        if isinstance(node, exp.Into):
            issues.append(
                _error_issue(
                    "SELECT_INTO_FORBIDDEN",
                    "SELECT INTO clauses are forbidden.",
                )
            )
            has_security_or_write_error = True
            continue

        if isinstance(node, exp.Lock):
            issues.append(
                _error_issue(
                    "LOCKING_CLAUSE_FORBIDDEN",
                    "Row-locking clauses (e.g., FOR UPDATE / FOR SHARE) are forbidden.",
                )
            )
            has_security_or_write_error = True
            continue

        if isinstance(node, exp.With) and bool(node.args.get("recursive")):
            if not policy.allow_recursive_cte:
                issues.append(
                    _error_issue(
                        "RECURSIVE_CTE_FORBIDDEN",
                        "Recursive CTEs (WITH RECURSIVE) are not permitted by policy.",
                    )
                )
                has_security_or_write_error = True
            continue

        if isinstance(node, _ALLOWED_SET_OP_TYPES) and not policy.allow_set_operations:
            issues.append(
                _error_issue(
                    "UNSUPPORTED_STATEMENT",
                    "Set operations (UNION / INTERSECT / EXCEPT) are disabled by policy.",
                )
            )
            has_security_or_write_error = True
            continue

        # 2. Schema-qualified function calls (e.g. pg_catalog.pg_sleep(5))
        if isinstance(node, exp.Dot) and isinstance(node.expression, exp.Func):
            qualified_func_ids.add(id(node.expression))
            qualifier = _normalize_pg_identifier(node.this)
            func_name = _extract_function_name(node.expression)
            if qualifier and _is_system_schema(qualifier):
                issues.append(
                    _error_issue(
                        "SYSTEM_CATALOG_ACCESS",
                        f"System-schema-qualified function call '{qualifier}.{func_name}' is forbidden.",
                    )
                )
            else:
                issues.append(
                    _error_issue(
                        "DISALLOWED_FUNCTION",
                        f"Schema-qualified function call '{qualifier}.{func_name}' is not permitted.",
                    )
                )
            has_security_or_write_error = True
            continue

        # 3. Direct specialized or anonymous table-valued function sources (e.g. UNNEST)
        if isinstance(node, _DENIED_FUNC_TYPES):
            func_name = _extract_function_name(node)
            issues.append(
                _error_issue(
                    "DISALLOWED_FUNCTION",
                    f"Function '{func_name}' is explicitly forbidden.",
                )
            )
            has_security_or_write_error = True
            continue

        # 4. General function allowlist + permanent denylist backstop
        if isinstance(node, exp.Func):
            if id(node) in qualified_func_ids:
                continue
            func_name = _extract_function_name(node)
            if func_name in _DENIED_FUNCTION_NAMES:
                issues.append(
                    _error_issue(
                        "DISALLOWED_FUNCTION",
                        f"Function '{func_name}' is explicitly forbidden.",
                    )
                )
                has_security_or_write_error = True
                continue
            if isinstance(node, exp.Anonymous):
                if func_name not in _ALLOWED_ANONYMOUS_FUNCTIONS:
                    issues.append(
                        _error_issue(
                            "DISALLOWED_FUNCTION",
                            f"Function '{func_name}' is not in the allowed PostgreSQL function list.",
                        )
                    )
                    has_security_or_write_error = True
                continue
            if not isinstance(node, _ALLOWED_FUNC_TYPES):
                issues.append(
                    _error_issue(
                        "DISALLOWED_FUNCTION",
                        f"Function node '{type(node).__name__}' is not in the allowed PostgreSQL function list.",
                    )
                )
                has_security_or_write_error = True
            continue

        # 5. Table sources and function-backed tables
        if isinstance(node, exp.Table):
            table_this = node.this
            if not isinstance(table_this, exp.Identifier):
                if isinstance(table_this, exp.Func):
                    func_name = _extract_function_name(table_this)
                    issues.append(
                        _error_issue(
                            "DISALLOWED_FUNCTION",
                            f"Function-backed table source '{func_name}' is forbidden.",
                        )
                    )
                else:
                    issues.append(
                        _error_issue(
                            "UNSUPPORTED_STATEMENT",
                            f"Non-identifier table source '{type(table_this).__name__}' is not allowed.",
                        )
                    )
                has_security_or_write_error = True
                continue

            table_name = _normalize_pg_identifier(table_this)
            schema_node = node.args.get("db")
            catalog_node = node.args.get("catalog")
            schema_ident = (
                _normalize_pg_identifier(schema_node) if schema_node is not None else ""
            )
            catalog_ident = (
                _normalize_pg_identifier(catalog_node)
                if catalog_node is not None
                else ""
            )

            schema_ok = _check_schema_identifier(
                schema_ident=schema_ident,
                catalog_ident=catalog_ident,
                allowed_schemas_normalized=allowed_schemas_normalized,
                issues=issues,
                context_label=f"table '{table_name}'",
            )
            if not schema_ok:
                has_security_or_write_error = True
                continue

            # Exclude unqualified CTE aliases from referenced base tables.
            if table_name and (schema_ident or table_name not in cte_names):
                recorded = f"{schema_ident}.{table_name}" if schema_ident else table_name
                if recorded not in referenced_tables:
                    referenced_tables.append(recorded)
            continue

        # 6. Bare VALUES inside FROM/JOIN (e.g. SELECT * FROM (VALUES (1,2)) v)
        if isinstance(node, exp.Values):
            issues.append(
                _error_issue(
                    "UNSUPPORTED_STATEMENT",
                    "VALUES table constructors are not permitted.",
                )
            )
            has_security_or_write_error = True
            continue

        # 7. CROSS JOIN warning
        if isinstance(node, exp.Join):
            kind = node.args.get("kind")
            if isinstance(kind, str) and kind.upper() == "CROSS":
                if policy.warn_on_cross_join:
                    msg = "CROSS JOIN detected; cartesian products may be expensive."
                    warning_issues.append(
                        _warning_issue("CROSS_JOIN_USED", msg)
                    )
                    warning_messages.append(msg)
            continue

        # 8. SELECT * policy (allow with warning by default; ignore COUNT(*))
        if isinstance(node, exp.Star) and _is_select_star(node):
            if not policy.allow_select_star:
                issues.append(
                    _error_issue(
                        "UNSUPPORTED_STATEMENT",
                        "SELECT * is disabled by validation policy; specify explicit columns.",
                    )
                )
                has_security_or_write_error = True
            elif policy.warn_on_select_star:
                msg = "SELECT * used; prefer explicit column selections."
                warning_issues.append(
                    _warning_issue("SELECT_STAR_USED", msg)
                )
                warning_messages.append(msg)

    is_read_only_ast = not has_security_or_write_error
    return is_read_only_ast, referenced_tables


def _check_complexity_limits(
    root: exp.Expr,
    policy: SQLValidationPolicy,
    issues: list[SQLValidationIssue],
) -> None:
    """Enforce configured AST complexity and nesting limits."""
    node_count = sum(1 for _ in root.walk())
    if node_count > policy.max_ast_nodes:
        issues.append(
            _error_issue(
                "COMPLEXITY_LIMIT_EXCEEDED",
                "SQL query exceeds the maximum allowed AST node count.",
                detail=f"nodes={node_count}, limit={policy.max_ast_nodes}",
            )
        )

    cte_count = sum(1 for _ in root.find_all(exp.CTE))
    if cte_count > policy.max_cte_count:
        issues.append(
            _error_issue(
                "COMPLEXITY_LIMIT_EXCEEDED",
                "SQL query exceeds the maximum allowed CTE count.",
                detail=f"ctes={cte_count}, limit={policy.max_cte_count}",
            )
        )

    cte_depth = _measure_cte_depth(root)
    if cte_depth > policy.max_cte_depth:
        issues.append(
            _error_issue(
                "COMPLEXITY_LIMIT_EXCEEDED",
                "SQL query exceeds the maximum allowed CTE nesting depth.",
                detail=f"cte_depth={cte_depth}, limit={policy.max_cte_depth}",
            )
        )

    subquery_depth = _measure_subquery_depth(root)
    if subquery_depth > policy.max_subquery_depth:
        issues.append(
            _error_issue(
                "COMPLEXITY_LIMIT_EXCEEDED",
                "SQL query exceeds the maximum allowed subquery nesting depth.",
                detail=f"subquery_depth={subquery_depth}, limit={policy.max_subquery_depth}",
            )
        )

    join_count = sum(1 for _ in root.find_all(exp.Join))
    if join_count > policy.max_joins:
        issues.append(
            _error_issue(
                "COMPLEXITY_LIMIT_EXCEEDED",
                "SQL query exceeds the maximum allowed JOIN count.",
                detail=f"joins={join_count}, limit={policy.max_joins}",
            )
        )

    function_depth = _measure_function_depth(root)
    if function_depth > policy.max_function_depth:
        issues.append(
            _error_issue(
                "COMPLEXITY_LIMIT_EXCEEDED",
                "SQL query exceeds the maximum allowed function nesting depth.",
                detail=f"function_depth={function_depth}, limit={policy.max_function_depth}",
            )
        )


def _validate_policy_and_schema(
    schema: DatabaseSchema,
    policy: SQLValidationPolicy | None,
) -> SQLValidationPolicy:
    if not isinstance(schema, DatabaseSchema):
        raise SQLValidationError("schema must be a DatabaseSchema instance.")
    if policy is None:
        return SQLValidationPolicy()
    if not isinstance(policy, SQLValidationPolicy):
        raise SQLValidationError("policy must be a SQLValidationPolicy instance or None.")
    return policy


class SQLValidator:
    """Stateless, deterministic SQLGlot validator for PostgreSQL read-only SQL.

    Performs Stage 3 AST/security/function/complexity validation and Stage 4
    schema-aware table, alias, column, CTE, subquery, join, and set-operation
    scope resolution against an immutable M3 ``DatabaseSchema``.

    Passing static validation is defense-in-depth only and never proves a query
    is safe to execute without database-level read-only roles, transactions, and
    execution timeouts.
    """

    def __init__(self, policy: SQLValidationPolicy | None = None) -> None:
        if policy is not None and not isinstance(policy, SQLValidationPolicy):
            raise SQLValidationError(
                "policy must be a SQLValidationPolicy instance or None."
            )
        self._default_policy = policy or SQLValidationPolicy()

    def validate(
        self,
        sql: str,
        schema: DatabaseSchema,
        policy: SQLValidationPolicy | None = None,
    ) -> SQLValidationResult:
        """Validate a PostgreSQL SQL string against static AST security rules.

        Never executes SQL, never calls Gemini, and never connects to PostgreSQL.
        """
        active_policy = _validate_policy_and_schema(
            schema,
            policy if policy is not None else self._default_policy,
        )
        schema_name = schema.schema_name

        if not isinstance(sql, str):
            raise SQLValidationError("sql must be a string.")

        if _has_disallowed_control_chars(sql):
            return _invalid_result(
                original_sql=sql,
                schema_name=schema_name,
                issues=(
                    _error_issue(
                        "INVALID_INPUT",
                        "SQL input contains disallowed control characters.",
                    ),
                ),
            )

        if not sql.strip():
            return _invalid_result(
                original_sql=sql,
                schema_name=schema_name,
                issues=(
                    _error_issue(
                        "EMPTY_SQL",
                        "SQL input must not be empty.",
                    ),
                ),
            )

        if len(sql) > active_policy.max_sql_length:
            return _invalid_result(
                original_sql=sql,
                schema_name=schema_name,
                issues=(
                    _error_issue(
                        "COMPLEXITY_LIMIT_EXCEEDED",
                        "SQL input exceeds the maximum allowed length.",
                        detail=f"length={len(sql)}, limit={active_policy.max_sql_length}",
                    ),
                ),
            )

        try:
            dialect = Dialect.get_or_raise(_POSTGRES_DIALECT_NAME)
            tokens = dialect.tokenize(sql)
        except TokenError:
            return _invalid_result(
                original_sql=sql,
                schema_name=schema_name,
                issues=(
                    _error_issue(
                        "SYNTAX_ERROR",
                        "SQL tokenization failed due to malformed syntax.",
                    ),
                ),
            )
        except Exception:
            return _invalid_result(
                original_sql=sql,
                schema_name=schema_name,
                issues=(
                    _error_issue(
                        "INTERNAL_AST_ERROR",
                        "SQL tokenization could not be completed safely.",
                    ),
                ),
            )

        if _detect_comments(sql, tokens):
            if not active_policy.allow_comments:
                return _invalid_result(
                    original_sql=sql,
                    schema_name=schema_name,
                    issues=(
                        _error_issue(
                            "COMMENT_NOT_ALLOWED",
                            "SQL comments are not permitted by the validation policy.",
                        ),
                    ),
                )
            if not tokens:
                return _invalid_result(
                    original_sql=sql,
                    schema_name=schema_name,
                    issues=(
                        _error_issue(
                            "EMPTY_SQL",
                            "SQL input contains comments only and no executable query.",
                        ),
                    ),
                )

        if _has_multiple_statements_from_tokens(tokens):
            return _invalid_result(
                original_sql=sql,
                schema_name=schema_name,
                issues=(
                    _error_issue(
                        "MULTIPLE_STATEMENTS",
                        "Only a single SQL statement is permitted.",
                    ),
                ),
            )

        try:
            parsed = sqlglot.parse(
                sql,
                read=_POSTGRES_DIALECT_NAME,
                error_level=ErrorLevel.RAISE,
            )
        except (ParseError, TokenError):
            return _invalid_result(
                original_sql=sql,
                schema_name=schema_name,
                issues=(
                    _error_issue(
                        "SYNTAX_ERROR",
                        "SQL syntax could not be parsed as valid PostgreSQL SQL.",
                    ),
                ),
            )
        except Exception:
            return _invalid_result(
                original_sql=sql,
                schema_name=schema_name,
                issues=(
                    _error_issue(
                        "INTERNAL_AST_ERROR",
                        "SQL parsing could not be completed safely.",
                    ),
                ),
            )

        if len(parsed) != 1 or parsed[0] is None:
            return _invalid_result(
                original_sql=sql,
                schema_name=schema_name,
                issues=(
                    _error_issue(
                        "MULTIPLE_STATEMENTS" if len(parsed) > 1 else "EMPTY_SQL",
                        "Expected exactly one non-empty SQL statement.",
                    ),
                ),
            )

        root = parsed[0]
        statement_type = _statement_type_name(root)

        if isinstance(root, _FORBIDDEN_WRITE_TYPES):
            return _invalid_result(
                original_sql=sql,
                schema_name=schema_name,
                statement_type=statement_type,
                issues=(
                    _error_issue(
                        "WRITE_OPERATION_FORBIDDEN",
                        f"Statement type '{statement_type}' is forbidden; only read-only SELECT queries are allowed.",
                    ),
                ),
            )

        allowed_roots = (
            _ALLOWED_ROOT_TYPES + _ALLOWED_SET_OP_TYPES
            if active_policy.allow_set_operations
            else _ALLOWED_ROOT_TYPES
        )
        if not isinstance(root, allowed_roots):
            return _invalid_result(
                original_sql=sql,
                schema_name=schema_name,
                statement_type=statement_type,
                issues=(
                    _error_issue(
                        "UNSUPPORTED_STATEMENT",
                        f"Statement type '{statement_type}' is not permitted.",
                    ),
                ),
            )

        allowed_schemas_source = (
            active_policy.allowed_schemas
            if active_policy.allowed_schemas is not None
            else (schema.schema_name,)
        )
        allowed_schemas_normalized = frozenset(allowed_schemas_source)

        issues: list[SQLValidationIssue] = []
        warning_issues: list[SQLValidationIssue] = []
        warning_messages: list[str] = []
        resolved_tables: tuple[str, ...] = ()
        resolved_columns: tuple[str, ...] = ()

        try:
            is_read_only_ast, ast_tables = _validate_ast_nodes(
                root,
                policy=active_policy,
                allowed_schemas_normalized=allowed_schemas_normalized,
                issues=issues,
                warning_issues=warning_issues,
                warning_messages=warning_messages,
            )
            resolved_tables = tuple(ast_tables)

            # Complexity / resource limits.
            _check_complexity_limits(root, active_policy, issues)

            # Stage 4: Schema-aware table, alias, column, and scope resolution.
            # Runs only when AST read-only/security/complexity checks passed.
            is_schema_validated = False
            if is_read_only_ast and not issues:
                schema_report = resolve_schema_references(
                    root,
                    schema,
                    allowed_schemas=allowed_schemas_normalized,
                )
                resolved_tables = schema_report.referenced_tables
                resolved_columns = schema_report.referenced_columns
                if schema_report.issues:
                    issues.extend(schema_report.issues)
                else:
                    is_schema_validated = True

            normalized_sql = (
                root.sql(dialect=_POSTGRES_DIALECT_NAME)
                if not issues and is_read_only_ast and is_schema_validated
                else None
            )
        except Exception:
            return _invalid_result(
                original_sql=sql,
                schema_name=schema_name,
                statement_type=statement_type,
                issues=(
                    _error_issue(
                        "INTERNAL_AST_ERROR",
                        "SQL AST validation could not be completed safely.",
                    ),
                ),
            )

        all_issues = tuple(issues) + tuple(warning_issues)
        if issues:
            return _invalid_result(
                original_sql=sql,
                schema_name=schema_name,
                statement_type=statement_type,
                referenced_tables=resolved_tables,
                referenced_columns=resolved_columns,
                issues=all_issues,
                warnings=warning_messages,
                is_read_only_ast=is_read_only_ast,
            )

        return SQLValidationResult(
            is_valid=True,
            original_sql=sql,
            normalized_sql=normalized_sql,
            statement_type=statement_type,
            dialect=_POSTGRES_DIALECT_NAME,
            schema_name=schema_name,
            referenced_tables=resolved_tables,
            referenced_columns=resolved_columns,
            issues=all_issues,
            warnings=tuple(warning_messages),
            is_read_only_ast=True,
            is_schema_validated=True,
        )

    def validate_nl2sql_response(
        self,
        response: NL2SQLResponse,
        schema: DatabaseSchema,
        policy: SQLValidationPolicy | None = None,
    ) -> SQLValidationResult:
        """Validate candidate SQL from an M5 NL2SQLResponse without trusting LLM metadata."""
        if not isinstance(response, NL2SQLResponse):
            raise SQLValidationError("response must be an NL2SQLResponse instance.")
        _validate_policy_and_schema(
            schema,
            policy if policy is not None else self._default_policy,
        )

        if response.status != "generated" or not response.generated_sql:
            return _invalid_result(
                original_sql=response.generated_sql or "",
                schema_name=schema.schema_name,
                issues=(
                    _error_issue(
                        "NON_GENERATED_RESPONSE",
                        f"Cannot validate NL2SQLResponse with status '{response.status}'.",
                    ),
                ),
            )

        # Intentionally ignore response.referenced_tables (untrusted LLM output).
        return self.validate(response.generated_sql, schema, policy=policy)


def validate_sql(
    sql: str,
    schema: DatabaseSchema,
    policy: SQLValidationPolicy | None = None,
) -> SQLValidationResult:
    """Validate a PostgreSQL SQL string using the stateless Stage 3 SQLValidator."""
    return SQLValidator(policy=policy).validate(sql, schema, policy=policy)


def validate_nl2sql_response(
    response: NL2SQLResponse,
    schema: DatabaseSchema,
    policy: SQLValidationPolicy | None = None,
) -> SQLValidationResult:
    """Validate an M5 NL2SQLResponse candidate query without trusting LLM metadata."""
    return SQLValidator(policy=policy).validate_nl2sql_response(
        response, schema, policy=policy
    )
