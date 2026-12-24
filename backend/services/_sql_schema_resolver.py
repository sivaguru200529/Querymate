"""Internal PostgreSQL schema-aware table, column, and scope resolver (M6 Stage 4).

Walks validated SQLGlot ASTs deterministically using PostgreSQL identifier
case-folding and quoting rules, verifying every physical table, alias, column,
CTE, derived table, correlated subquery, JOIN ON/USING/NATURAL, GROUP BY/ORDER BY
output alias, wildcard projection, and set-operation branch against an immutable
M3 ``DatabaseSchema``.

Fails closed whenever a table, column, alias, or scope cannot be resolved
confidently. Never executes SQL.
"""

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import Literal

from sqlglot import exp

from backend.models.schema import DatabaseSchema, TableMetadata
from backend.models.sql_validation import (
    SQLValidationCode,
    SQLValidationIssue,
    SQLValidationSeverity,
)

_SET_OP_TYPES: tuple[type[exp.Expr], ...] = (
    exp.Union,
    exp.Intersect,
    exp.Except,
)
_QUERY_BOUNDARY_TYPES: tuple[type[exp.Expr], ...] = (
    exp.Select,
    exp.Union,
    exp.Intersect,
    exp.Except,
    exp.Subquery,
    exp.CTE,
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


def _normalize_pg_ident(node: exp.Expr | str | None) -> str:
    """Normalize a PostgreSQL identifier respecting double-quote case rules."""
    if node is None:
        return ""
    if isinstance(node, exp.Identifier):
        return node.name if node.quoted else node.name.lower()
    if isinstance(node, str):
        return node.lower()
    return node.name.lower() if hasattr(node, "name") else ""


def _is_system_schema(schema_name: str) -> bool:
    lowered = schema_name.lower()
    return lowered in _SYSTEM_SCHEMAS or lowered.startswith(_SYSTEM_SCHEMA_PREFIXES)


def _error(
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


def _iter_local_nodes(root: exp.Expr) -> Iterator[exp.Expr]:
    """Yield AST descendants owned by ``root``, stopping at nested query boundaries."""
    stack: list[exp.Expr] = list(reversed(list(root.iter_expressions())))
    while stack:
        current = stack.pop()
        if isinstance(current, _QUERY_BOUNDARY_TYPES):
            continue
        yield current
        children = list(current.iter_expressions())
        if children:
            stack.extend(reversed(children))


def _iter_nested_queries(root: exp.Expr) -> Iterator[exp.Expr]:
    """Yield immediate nested subquery expressions (excluding FROM/JOIN/WITH roots)."""
    excluded_ids: set[int] = set()
    from_node = root.args.get("from_") or root.args.get("from")
    if isinstance(from_node, exp.Expr):
        excluded_ids.add(id(from_node))
    for join_node in root.args.get("joins") or ():
        if isinstance(join_node, exp.Join) and isinstance(join_node.this, exp.Expr):
            excluded_ids.add(id(join_node.this))
    with_node = root.args.get("with_") or root.args.get("with")
    if isinstance(with_node, exp.Expr):
        excluded_ids.add(id(with_node))

    stack: list[exp.Expr] = []
    for child in reversed(list(root.iter_expressions())):
        if id(child) in excluded_ids:
            # Still inspect JOIN ON clauses for correlated subqueries.
            if isinstance(child, exp.Join):
                on_node = child.args.get("on")
                if isinstance(on_node, exp.Expr):
                    stack.append(on_node)
            continue
        stack.append(child)

    while stack:
        current = stack.pop()
        if isinstance(current, (exp.Select, exp.Union, exp.Intersect, exp.Except)):
            yield current
            continue
        if isinstance(current, exp.Subquery):
            if current.this is not None:
                yield current.this
            continue
        if isinstance(current, exp.CTE):
            continue
        # Handle JOIN ON subqueries pushed directly
        if isinstance(current, exp.Join):
            on_node = current.args.get("on")
            if isinstance(on_node, exp.Expr):
                stack.append(on_node)
            continue
        children = list(current.iter_expressions())
        if children:
            stack.extend(reversed(children))


def _is_in_group_or_order_clause(node: exp.Expr, owner_select: exp.Select) -> bool:
    """Return True if ``node`` belongs to ``owner_select``'s GROUP BY or ORDER BY."""
    current = node.parent
    while current is not None and current is not owner_select:
        if isinstance(current, (exp.Group, exp.Order)):
            return True
        if isinstance(current, (exp.Where, exp.Having, exp.From, exp.Join)):
            return False
        current = current.parent
    return False


def _is_inside_join_on(node: exp.Expr, owner_select: exp.Select) -> bool:
    current = node.parent
    while current is not None and current is not owner_select:
        if isinstance(current, exp.Join):
            return True
        current = current.parent
    return False


def _is_select_projection_alias_column(node: exp.Column) -> bool:
    """Return True when a column node is the ``alias`` inside ``SELECT expr AS alias``."""
    return False


@dataclass(frozen=True)
class _SourceBinding:
    """Columns and base-table lineage exposed by a FROM/JOIN source or CTE."""

    kind: Literal["base_table", "derived"]
    alias: str
    columns: tuple[str, ...]
    column_lineage: dict[str, tuple[tuple[str, str], ...]]
    base_table_name: str | None = None
    schema_name: str | None = None

    @property
    def column_set(self) -> frozenset[str]:
        return frozenset(self.columns)

    def lineage_for(self, column_name: str) -> tuple[tuple[str, str], ...]:
        if self.kind == "base_table" and self.base_table_name is not None:
            return ((self.base_table_name, column_name),)
        return self.column_lineage.get(column_name, ())


@dataclass(frozen=True)
class _QueryOutput:
    """Projected column list and base-table lineage produced by a SELECT / set-op."""

    columns: tuple[str, ...]
    column_lineage: dict[str, tuple[tuple[str, str], ...]]
    # Exact positions that came from explicit output names (or source columns)
    has_ambiguous_output_names: bool = False


@dataclass(frozen=True)
class SchemaResolutionReport:
    """Deterministic result of Stage 4 schema-aware validation."""

    issues: tuple[SQLValidationIssue, ...]
    referenced_tables: tuple[str, ...]
    referenced_columns: tuple[str, ...]

    @property
    def is_schema_validated(self) -> bool:
        return not self.issues


class _SchemaResolver:
    """Stateful single-query resolver operating over an immutable DatabaseSchema."""

    def __init__(
        self,
        schema: DatabaseSchema,
        allowed_schemas: frozenset[str],
    ) -> None:
        self._schema = schema
        self._allowed_schemas = allowed_schemas
        self._table_index: dict[str, TableMetadata] = dict(schema.tables)
        self._issues: list[SQLValidationIssue] = []
        self._referenced_tables: set[str] = set()
        self._referenced_columns: set[str] = set()

    def _record_base_table(self, table_meta: TableMetadata) -> None:
        self._referenced_tables.add(table_meta.table_name)

    def _record_lineage(self, lineage: Sequence[tuple[str, str]]) -> None:
        for tbl_name, col_name in lineage:
            self._referenced_columns.add(f"{tbl_name}.{col_name}")

    def _fail(
        self,
        code: SQLValidationCode,
        message: str,
        detail: str | None = None,
    ) -> None:
        issue = _error(code, message, detail=detail)
        if issue not in self._issues:
            self._issues.append(issue)

    def _apply_column_aliases(
        self,
        output: _QueryOutput,
        alias_node: exp.TableAlias | None,
        owner_label: str,
    ) -> _QueryOutput | None:
        """Apply explicit column alias list such as ``cte(a, b)`` or ``sub(x, y)``."""
        if alias_node is None:
            return output
        alias_cols = alias_node.args.get("columns") or []
        if not alias_cols:
            return output
        renamed: list[str] = []
        for col_ident in alias_cols:
            name = _normalize_pg_ident(col_ident)
            if not name:
                self._fail(
                    "UNRESOLVED_SCOPE",
                    f"Empty column alias declared on {owner_label}.",
                )
                return None
            if name in renamed:
                self._fail(
                    "UNRESOLVED_SCOPE",
                    f"Duplicate column alias '{name}' declared on {owner_label}.",
                )
                return None
            renamed.append(name)

        if len(renamed) != len(output.columns):
            self._fail(
                "UNRESOLVED_SCOPE",
                f"Column alias count does not match output column count for {owner_label}.",
                detail=f"aliases={len(renamed)}, outputs={len(output.columns)}",
            )
            return None

        new_lineage: dict[str, tuple[tuple[str, str], ...]] = {}
        for old_name, new_name in zip(output.columns, renamed, strict=True):
            new_lineage[new_name] = output.column_lineage.get(old_name, ())
        return _QueryOutput(columns=tuple(renamed), column_lineage=new_lineage)

    def _resolve_with_clause(
        self,
        expr: exp.Expr,
        outer_cte_env: dict[str, _SourceBinding],
    ) -> dict[str, _SourceBinding]:
        """Resolve CTEs in declaration order so later CTEs can reference earlier ones."""
        cte_env = dict(outer_cte_env)
        with_node = expr.args.get("with_") or expr.args.get("with")
        if not isinstance(with_node, exp.With):
            return cte_env

        seen_in_with: set[str] = set()
        for cte in with_node.expressions:
            if not isinstance(cte, exp.CTE):
                continue
            alias_node = cte.args.get("alias")
            cte_name = (
                _normalize_pg_ident(alias_node.this)
                if isinstance(alias_node, exp.TableAlias)
                else ""
            )
            if not cte_name:
                self._fail(
                    "UNRESOLVED_SCOPE",
                    "CTE declaration is missing a valid name.",
                )
                continue
            if cte_name in seen_in_with:
                self._fail(
                    "UNRESOLVED_SCOPE",
                    f"Duplicate CTE name '{cte_name}' declared in WITH clause.",
                )
                continue
            seen_in_with.add(cte_name)

            if cte.this is None:
                self._fail(
                    "UNRESOLVED_SCOPE",
                    f"CTE '{cte_name}' has an empty query body.",
                )
                continue

            # CTEs cannot correlate to outer query sources in PostgreSQL.
            cte_output = self._resolve_query(
                cte.this,
                cte_env=cte_env,
                parent_envs=(),
                allow_correlation=False,
            )
            if cte_output is None:
                continue

            aliased = self._apply_column_aliases(
                cte_output,
                alias_node if isinstance(alias_node, exp.TableAlias) else None,
                f"CTE '{cte_name}'",
            )
            if aliased is None:
                continue

            cte_env[cte_name] = _SourceBinding(
                kind="derived",
                alias=cte_name,
                columns=aliased.columns,
                column_lineage=aliased.column_lineage,
            )
        return cte_env

    def _resolve_source_node(
        self,
        source_expr: exp.Expr,
        *,
        cte_env: dict[str, _SourceBinding],
        local_sources: dict[str, _SourceBinding],
        parent_envs: tuple[dict[str, _SourceBinding], ...],
        allow_correlation: bool,
    ) -> _SourceBinding | None:
        """Resolve a single FROM or JOIN target into a _SourceBinding."""
        if isinstance(source_expr, exp.Table):
            if not isinstance(source_expr.this, exp.Identifier):
                self._fail(
                    "UNRESOLVED_SCOPE",
                    "Non-table source in FROM/JOIN cannot be resolved against schema.",
                )
                return None

            table_name = _normalize_pg_ident(source_expr.this)
            db_node = source_expr.args.get("db")
            catalog_node = source_expr.args.get("catalog")
            schema_ident = _normalize_pg_ident(db_node) if db_node is not None else ""
            catalog_ident = (
                _normalize_pg_ident(catalog_node) if catalog_node is not None else ""
            )

            if catalog_ident:
                self._fail(
                    "DISALLOWED_SCHEMA",
                    f"Cross-database qualifier is not permitted for table '{table_name}'.",
                )
                return None

            if schema_ident:
                if _is_system_schema(schema_ident):
                    self._fail(
                        "SYSTEM_CATALOG_ACCESS",
                        f"Access to PostgreSQL system schema '{schema_ident}' is forbidden.",
                    )
                    return None
                if schema_ident not in self._allowed_schemas:
                    self._fail(
                        "DISALLOWED_SCHEMA",
                        f"Schema '{schema_ident}' is not permitted by the validation policy.",
                    )
                    return None
                if schema_ident != self._schema.schema_name:
                    self._fail(
                        "UNRESOLVED_SCOPE",
                        f"Schema metadata is not available for '{schema_ident}'.",
                        detail=f"Loaded schema metadata covers '{self._schema.schema_name}' only.",
                    )
                    return None

            alias_node = source_expr.args.get("alias")
            explicit_alias = (
                _normalize_pg_ident(alias_node.this)
                if isinstance(alias_node, exp.TableAlias) and alias_node.this is not None
                else ""
            )
            binding_alias = explicit_alias or table_name

            # Unqualified reference checks CTE scope first (matches PostgreSQL).
            if not schema_ident and table_name in cte_env:
                cte_binding = cte_env[table_name]
                if isinstance(alias_node, exp.TableAlias) and alias_node.args.get("columns"):
                    aliased_out = self._apply_column_aliases(
                        _QueryOutput(
                            columns=cte_binding.columns,
                            column_lineage=cte_binding.column_lineage,
                        ),
                        alias_node,
                        f"table alias '{binding_alias}'",
                    )
                    if aliased_out is None:
                        return None
                    return _SourceBinding(
                        kind="derived",
                        alias=binding_alias,
                        columns=aliased_out.columns,
                        column_lineage=aliased_out.column_lineage,
                    )
                return _SourceBinding(
                    kind="derived",
                    alias=binding_alias,
                    columns=cte_binding.columns,
                    column_lineage=cte_binding.column_lineage,
                )

            table_meta = self._table_index.get(table_name)
            if table_meta is None:
                qualified = (
                    f"{schema_ident}.{table_name}" if schema_ident else table_name
                )
                self._fail(
                    "UNKNOWN_TABLE",
                    f"Table '{qualified}' does not exist in schema '{self._schema.schema_name}'.",
                )
                return None

            self._record_base_table(table_meta)
            col_names = tuple(col.name for col in table_meta.columns)
            base_binding = _SourceBinding(
                kind="base_table",
                alias=binding_alias,
                columns=col_names,
                column_lineage={
                    col: ((table_meta.table_name, col),) for col in col_names
                },
                base_table_name=table_meta.table_name,
                schema_name=table_meta.schema_name,
            )

            if isinstance(alias_node, exp.TableAlias) and alias_node.args.get("columns"):
                aliased_out = self._apply_column_aliases(
                    _QueryOutput(
                        columns=base_binding.columns,
                        column_lineage=base_binding.column_lineage,
                    ),
                    alias_node,
                    f"table alias '{binding_alias}'",
                )
                if aliased_out is None:
                    return None
                return _SourceBinding(
                    kind="derived",
                    alias=binding_alias,
                    columns=aliased_out.columns,
                    column_lineage=aliased_out.column_lineage,
                )
            return base_binding

        if isinstance(source_expr, exp.Subquery):
            if source_expr.this is None:
                self._fail(
                    "UNRESOLVED_SCOPE",
                    "Derived table subquery has an empty body.",
                )
                return None
            alias_node = source_expr.args.get("alias")
            alias_name = (
                _normalize_pg_ident(alias_node.this)
                if isinstance(alias_node, exp.TableAlias) and alias_node.this is not None
                else ""
            )
            if not alias_name:
                self._fail(
                    "UNRESOLVED_SCOPE",
                    "Derived table subquery must declare an alias in PostgreSQL.",
                )
                return None

            # Standard derived tables in FROM/JOIN cannot correlate unless LATERAL.
            inner_output = self._resolve_query(
                source_expr.this,
                cte_env=cte_env,
                parent_envs=(),
                allow_correlation=False,
            )
            if inner_output is None:
                return None

            aliased = self._apply_column_aliases(
                inner_output,
                alias_node if isinstance(alias_node, exp.TableAlias) else None,
                f"derived table '{alias_name}'",
            )
            if aliased is None:
                return None

            return _SourceBinding(
                kind="derived",
                alias=alias_name,
                columns=aliased.columns,
                column_lineage=aliased.column_lineage,
            )

        if isinstance(source_expr, exp.Lateral):
            inner_expr = source_expr.this
            alias_node = source_expr.args.get("alias")
            if isinstance(inner_expr, exp.Subquery):
                sub_alias = inner_expr.args.get("alias")
                effective_alias_node = (
                    sub_alias if isinstance(sub_alias, exp.TableAlias) else alias_node
                )
                alias_name = (
                    _normalize_pg_ident(effective_alias_node.this)
                    if isinstance(effective_alias_node, exp.TableAlias)
                    and effective_alias_node.this is not None
                    else ""
                )
                if not alias_name or inner_expr.this is None:
                    self._fail(
                        "UNRESOLVED_SCOPE",
                        "LATERAL subquery must declare an alias and query body.",
                    )
                    return None
                lateral_parents = (local_sources,) + (
                    parent_envs if allow_correlation else ()
                )
                inner_output = self._resolve_query(
                    inner_expr.this,
                    cte_env=cte_env,
                    parent_envs=lateral_parents,
                    allow_correlation=True,
                )
                if inner_output is None:
                    return None
                aliased = self._apply_column_aliases(
                    inner_output,
                    effective_alias_node
                    if isinstance(effective_alias_node, exp.TableAlias)
                    else None,
                    f"LATERAL subquery '{alias_name}'",
                )
                if aliased is None:
                    return None
                return _SourceBinding(
                    kind="derived",
                    alias=alias_name,
                    columns=aliased.columns,
                    column_lineage=aliased.column_lineage,
                )

            self._fail(
                "UNRESOLVED_SCOPE",
                "Unsupported LATERAL source construct cannot be resolved against schema.",
            )
            return None

        self._fail(
            "UNRESOLVED_SCOPE",
            f"Unsupported FROM/JOIN source '{type(source_expr).__name__}' cannot be resolved.",
        )
        return None

    def _register_source(
        self,
        local_sources: dict[str, _SourceBinding],
        ordered_sources: list[_SourceBinding],
        binding: _SourceBinding,
    ) -> bool:
        if binding.alias in local_sources:
            self._fail(
                "UNRESOLVED_SCOPE",
                f"Duplicate table or alias '{binding.alias}' in the same FROM scope.",
            )
            return False
        local_sources[binding.alias] = binding
        ordered_sources.append(binding)
        return True

    def _resolve_join_using_and_natural(
        self,
        join_node: exp.Join,
        left_sources: Sequence[_SourceBinding],
        right_binding: _SourceBinding,
        merged_columns: dict[str, list[tuple[str, str]]],
    ) -> None:
        """Validate JOIN USING and NATURAL JOIN column matching and lineage merging."""
        using_cols = join_node.args.get("using")
        if using_cols:
            for col_ident in using_cols:
                col_name = _normalize_pg_ident(col_ident)
                left_matches = [src for src in left_sources if col_name in src.column_set]
                if not left_matches:
                    self._fail(
                        "UNKNOWN_COLUMN",
                        f"Column '{col_name}' in JOIN USING does not exist on the left side.",
                    )
                    continue
                if len(left_matches) > 1 and col_name not in merged_columns:
                    self._fail(
                        "AMBIGUOUS_COLUMN",
                        f"Column '{col_name}' in JOIN USING is ambiguous on the left side.",
                    )
                    continue
                if col_name not in right_binding.column_set:
                    self._fail(
                        "UNKNOWN_COLUMN",
                        f"Column '{col_name}' in JOIN USING does not exist in '{right_binding.alias}'.",
                    )
                    continue
                combined: list[tuple[str, str]] = list(merged_columns.get(col_name, ()))
                for src in left_matches:
                    combined.extend(src.lineage_for(col_name))
                combined.extend(right_binding.lineage_for(col_name))
                merged_columns[col_name] = combined
                self._record_lineage(combined)
            return

        method = join_node.args.get("method")
        if isinstance(method, str) and method.upper() == "NATURAL":
            left_col_names: set[str] = set()
            for src in left_sources:
                left_col_names.update(src.column_set)
            shared = sorted(left_col_names & right_binding.column_set)
            for col_name in shared:
                left_matches = [src for src in left_sources if col_name in src.column_set]
                combined = list(merged_columns.get(col_name, ()))
                for src in left_matches:
                    combined.extend(src.lineage_for(col_name))
                combined.extend(right_binding.lineage_for(col_name))
                merged_columns[col_name] = combined
                self._record_lineage(combined)

    def _resolve_column_node(
        self,
        col_node: exp.Column,
        *,
        local_sources: dict[str, _SourceBinding],
        merged_columns: dict[str, list[tuple[str, str]]],
        parent_envs: tuple[dict[str, _SourceBinding], ...],
        allow_correlation: bool,
        allow_select_alias: bool,
        select_aliases: set[str],
    ) -> tuple[str, tuple[tuple[str, str], ...]] | None:
        """Resolve a single exp.Column node to (output_name, base_lineage)."""
        if isinstance(col_node.this, exp.Star):
            return None

        col_name = _normalize_pg_ident(col_node.this)
        if not col_name:
            self._fail("UNRESOLVED_SCOPE", "Column reference has an empty identifier.")
            return None

        table_node = col_node.args.get("table")
        db_node = col_node.args.get("db")
        catalog_node = col_node.args.get("catalog")

        if catalog_node is not None:
            self._fail(
                "DISALLOWED_SCHEMA",
                f"Cross-database qualifier is not permitted for column '{col_name}'.",
            )
            return None

        table_ident = _normalize_pg_ident(table_node) if table_node is not None else ""
        db_ident = _normalize_pg_ident(db_node) if db_node is not None else ""

        # 3-part qualified column: schema.table.column
        if db_ident:
            if _is_system_schema(db_ident):
                self._fail(
                    "SYSTEM_CATALOG_ACCESS",
                    f"Access to PostgreSQL system schema '{db_ident}' is forbidden.",
                )
                return None
            if db_ident not in self._allowed_schemas:
                self._fail(
                    "DISALLOWED_SCHEMA",
                    f"Schema '{db_ident}' is not permitted by the validation policy.",
                )
                return None
            if db_ident != self._schema.schema_name:
                self._fail(
                    "UNRESOLVED_SCOPE",
                    f"Schema metadata is not available for '{db_ident}'.",
                )
                return None
            binding = local_sources.get(table_ident)
            if binding is None or binding.kind != "base_table" or binding.schema_name != db_ident:
                self._fail(
                    "UNKNOWN_TABLE",
                    f"Qualified source '{db_ident}.{table_ident}' is not in scope for column '{col_name}'.",
                )
                return None
            if col_name not in binding.column_set:
                self._fail(
                    "UNKNOWN_COLUMN",
                    f"Column '{col_name}' does not exist in '{binding.base_table_name}'.",
                )
                return None
            lineage = binding.lineage_for(col_name)
            self._record_lineage(lineage)
            return col_name, lineage

        # 2-part qualified column: alias_or_table.column
        if table_ident:
            binding = local_sources.get(table_ident)
            if binding is None and allow_correlation:
                for env in parent_envs:
                    binding = env.get(table_ident)
                    if binding is not None:
                        break
            if binding is None:
                self._fail(
                    "UNKNOWN_TABLE",
                    f"Unknown table or alias '{table_ident}' referenced in column '{table_ident}.{col_name}'.",
                )
                return None
            if col_name not in binding.column_set:
                target_label = binding.base_table_name or binding.alias
                self._fail(
                    "UNKNOWN_COLUMN",
                    f"Column '{col_name}' does not exist in '{target_label}'.",
                )
                return None
            lineage = binding.lineage_for(col_name)
            self._record_lineage(lineage)
            return col_name, lineage

        # Unqualified column
        local_matches = [
            src for src in local_sources.values() if col_name in src.column_set
        ]
        if len(local_matches) == 1:
            lineage = local_matches[0].lineage_for(col_name)
            self._record_lineage(lineage)
            return col_name, lineage

        if len(local_matches) > 1:
            if col_name in merged_columns:
                lineage = tuple(dict.fromkeys(merged_columns[col_name]))
                self._record_lineage(lineage)
                return col_name, lineage
            self._fail(
                "AMBIGUOUS_COLUMN",
                f"Unqualified column '{col_name}' is ambiguous across multiple sources.",
                detail=", ".join(sorted(src.alias for src in local_matches)),
            )
            return None

        # Zero local matches: allow SELECT output alias in PostgreSQL GROUP BY / ORDER BY.
        if allow_select_alias and col_name in select_aliases:
            return col_name, ()

        # Zero local matches: search enclosing scopes if correlated subquery.
        if allow_correlation:
            for env in parent_envs:
                outer_matches = [
                    src for src in env.values() if col_name in src.column_set
                ]
                if len(outer_matches) == 1:
                    lineage = outer_matches[0].lineage_for(col_name)
                    self._record_lineage(lineage)
                    return col_name, lineage
                if len(outer_matches) > 1:
                    self._fail(
                        "AMBIGUOUS_COLUMN",
                        f"Correlated column '{col_name}' is ambiguous across outer sources.",
                    )
                    return None

        self._fail(
            "UNKNOWN_COLUMN",
            f"Column '{col_name}' does not exist in any table or alias in scope.",
        )
        return None

    def _validate_order_ordinals(
        self,
        order_node: exp.Order | None,
        output_count: int,
    ) -> None:
        """Ensure ORDER BY numeric ordinals fall within 1..output_count."""
        if order_node is None:
            return
        for ordered in order_node.expressions:
            target = ordered.this if isinstance(ordered, exp.Ordered) else ordered
            if isinstance(target, exp.Literal) and target.is_int:
                try:
                    pos = int(target.this)
                except ValueError:
                    continue
                if pos < 1 or pos > output_count:
                    self._fail(
                        "SYNTAX_ERROR",
                        f"ORDER BY position {pos} is out of range for {output_count} output column(s).",
                    )

    def _resolve_select_projections(
        self,
        select_node: exp.Select,
        *,
        local_sources: dict[str, _SourceBinding],
        ordered_sources: Sequence[_SourceBinding],
        merged_columns: dict[str, list[tuple[str, str]]],
        parent_envs: tuple[dict[str, _SourceBinding], ...],
        allow_correlation: bool,
    ) -> tuple[_QueryOutput, set[str]]:
        """Compute output columns, lineage, and output aliases for a SELECT list."""
        output_cols: list[str] = []
        output_lineage: dict[str, tuple[tuple[str, str], ...]] = {}
        select_aliases: set[str] = set()
        ambiguous_names = False

        if not select_node.expressions:
            self._fail("SYNTAX_ERROR", "SELECT statement must project at least one expression.")
            return _QueryOutput(columns=(), column_lineage={}), select_aliases

        for idx, proj in enumerate(select_node.expressions):
            # SELECT *
            if isinstance(proj, exp.Star):
                if not ordered_sources:
                    self._fail(
                        "UNRESOLVED_SCOPE",
                        "SELECT * cannot be resolved without a FROM source.",
                    )
                    continue
                emitted_merged: set[str] = set()
                for col_name in merged_columns:
                    lineage = tuple(dict.fromkeys(merged_columns[col_name]))
                    self._record_lineage(lineage)
                    output_cols.append(col_name)
                    output_lineage[col_name] = lineage
                    emitted_merged.add(col_name)
                for src in ordered_sources:
                    for col_name in src.columns:
                        if col_name in emitted_merged:
                            continue
                        lineage = src.lineage_for(col_name)
                        self._record_lineage(lineage)
                        if col_name in output_lineage:
                            ambiguous_names = True
                        output_cols.append(col_name)
                        output_lineage.setdefault(col_name, lineage)
                continue

            # SELECT alias.*
            if isinstance(proj, exp.Column) and isinstance(proj.this, exp.Star):
                table_node = proj.args.get("table")
                alias_ident = _normalize_pg_ident(table_node)
                binding = local_sources.get(alias_ident)
                if binding is None:
                    self._fail(
                        "UNKNOWN_TABLE",
                        f"Unknown table or alias '{alias_ident}' referenced in '{alias_ident}.*'.",
                    )
                    continue
                for col_name in binding.columns:
                    lineage = binding.lineage_for(col_name)
                    self._record_lineage(lineage)
                    if col_name in output_lineage:
                        ambiguous_names = True
                    output_cols.append(col_name)
                    output_lineage.setdefault(col_name, lineage)
                continue

            # SELECT expr AS alias
            if isinstance(proj, exp.Alias):
                alias_name = _normalize_pg_ident(proj.args.get("alias"))
                inner = proj.this
                lineage: tuple[tuple[str, str], ...] = ()
                if isinstance(inner, exp.Column) and not isinstance(inner.this, exp.Star):
                    resolved = self._resolve_column_node(
                        inner,
                        local_sources=local_sources,
                        merged_columns=merged_columns,
                        parent_envs=parent_envs,
                        allow_correlation=allow_correlation,
                        allow_select_alias=False,
                        select_aliases=set(),
                    )
                    if resolved is not None:
                        lineage = resolved[1]
                out_name = alias_name or f"?column_{idx + 1}"
                if alias_name:
                    select_aliases.add(alias_name)
                if out_name in output_lineage:
                    ambiguous_names = True
                output_cols.append(out_name)
                output_lineage.setdefault(out_name, lineage)
                continue

            # Bare column projection: SELECT col or SELECT t.col
            if isinstance(proj, exp.Column):
                col_name = _normalize_pg_ident(proj.this)
                resolved = self._resolve_column_node(
                    proj,
                    local_sources=local_sources,
                    merged_columns=merged_columns,
                    parent_envs=parent_envs,
                    allow_correlation=allow_correlation,
                    allow_select_alias=False,
                    select_aliases=set(),
                )
                lineage = resolved[1] if resolved is not None else ()
                out_name = col_name or f"?column_{idx + 1}"
                if out_name in output_lineage:
                    ambiguous_names = True
                output_cols.append(out_name)
                output_lineage.setdefault(out_name, lineage)
                continue

            # Arbitrary expression without explicit alias
            out_name = f"?column_{idx + 1}"
            output_cols.append(out_name)
            output_lineage[out_name] = ()

        return (
            _QueryOutput(
                columns=tuple(output_cols),
                column_lineage=output_lineage,
                has_ambiguous_output_names=ambiguous_names,
            ),
            select_aliases,
        )

    def _resolve_select(
        self,
        select_node: exp.Select,
        *,
        cte_env: dict[str, _SourceBinding],
        parent_envs: tuple[dict[str, _SourceBinding], ...],
        allow_correlation: bool,
    ) -> _QueryOutput | None:
        """Resolve a single SELECT scope independently and validate all references."""
        active_cte_env = self._resolve_with_clause(select_node, cte_env)
        local_sources: dict[str, _SourceBinding] = {}
        ordered_sources: list[_SourceBinding] = []
        merged_columns: dict[str, list[tuple[str, str]]] = {}

        # 1. FROM source
        from_node = select_node.args.get("from_") or select_node.args.get("from")
        if isinstance(from_node, exp.From) and from_node.this is not None:
            binding = self._resolve_source_node(
                from_node.this,
                cte_env=active_cte_env,
                local_sources=local_sources,
                parent_envs=parent_envs,
                allow_correlation=allow_correlation,
            )
            if binding is not None:
                self._register_source(local_sources, ordered_sources, binding)

        # 2. JOIN sources in left-to-right order (validating ON / USING / NATURAL)
        joins = select_node.args.get("joins") or ()
        for join_node in joins:
            if not isinstance(join_node, exp.Join) or join_node.this is None:
                self._fail("UNRESOLVED_SCOPE", "JOIN clause has an empty or invalid source.")
                continue
            left_snapshot = list(ordered_sources)
            right_binding = self._resolve_source_node(
                join_node.this,
                cte_env=active_cte_env,
                local_sources=local_sources,
                parent_envs=parent_envs,
                allow_correlation=allow_correlation,
            )
            if right_binding is not None:
                registered = self._register_source(
                    local_sources, ordered_sources, right_binding
                )
                if registered:
                    self._resolve_join_using_and_natural(
                        join_node,
                        left_snapshot,
                        right_binding,
                        merged_columns,
                    )

        # 3. Compute SELECT projections, wildcard expansions, and output aliases
        output, select_aliases = self._resolve_select_projections(
            select_node,
            local_sources=local_sources,
            ordered_sources=ordered_sources,
            merged_columns=merged_columns,
            parent_envs=parent_envs,
            allow_correlation=allow_correlation,
        )

        # 4. Validate every local exp.Column owned by this SELECT scope.
        # (Direct SELECT list bare/aliased columns were validated above; validate
        # columns inside computed SELECT expressions, WHERE, JOIN ON, GROUP BY,
        # HAVING, ORDER BY, and window clauses.)
        already_validated_ids: set[int] = set()
        for proj in select_node.expressions:
            if isinstance(proj, exp.Column):
                already_validated_ids.add(id(proj))
            elif isinstance(proj, exp.Alias) and isinstance(proj.this, exp.Column):
                already_validated_ids.add(id(proj.this))

        for node in _iter_local_nodes(select_node):
            if not isinstance(node, exp.Column):
                continue
            if id(node) in already_validated_ids or isinstance(node.this, exp.Star):
                continue
            # Do not treat alias identifier inside SELECT expr AS alias as column.
            if _is_select_projection_alias_column(node):
                continue
            allow_alias = _is_in_group_or_order_clause(node, select_node)
            self._resolve_column_node(
                node,
                local_sources=local_sources,
                merged_columns=merged_columns,
                parent_envs=parent_envs,
                allow_correlation=allow_correlation,
                allow_select_alias=allow_alias,
                select_aliases=select_aliases,
            )

        # 5. Validate ORDER BY ordinal bounds
        order_node = select_node.args.get("order")
        if isinstance(order_node, exp.Order):
            self._validate_order_ordinals(order_node, len(output.columns))

        # 6. Validate nested correlated subqueries inside SELECT/WHERE/HAVING/ON/etc.
        nested_parent_envs = (local_sources,) + parent_envs
        for nested in _iter_nested_queries(select_node):
            self._resolve_query(
                nested,
                cte_env=active_cte_env,
                parent_envs=nested_parent_envs,
                allow_correlation=True,
            )

        return output

    def _resolve_set_operation(
        self,
        set_op: exp.Union | exp.Intersect | exp.Except,
        *,
        cte_env: dict[str, _SourceBinding],
        parent_envs: tuple[dict[str, _SourceBinding], ...],
        allow_correlation: bool,
    ) -> _QueryOutput | None:
        """Resolve UNION/INTERSECT/EXCEPT branches, verify arity, and check outer ORDER BY."""
        active_cte_env = self._resolve_with_clause(set_op, cte_env)

        left_expr = set_op.this
        right_expr = set_op.expression
        if left_expr is None or right_expr is None:
            self._fail("SYNTAX_ERROR", "Set operation is missing a query branch.")
            return None

        left_output = self._resolve_query(
            left_expr,
            cte_env=active_cte_env,
            parent_envs=parent_envs,
            allow_correlation=allow_correlation,
        )
        right_output = self._resolve_query(
            right_expr,
            cte_env=active_cte_env,
            parent_envs=parent_envs,
            allow_correlation=allow_correlation,
        )
        if left_output is None or right_output is None:
            return None

        if len(left_output.columns) != len(right_output.columns):
            self._fail(
                "SYNTAX_ERROR",
                "Set operation branches have incompatible output column counts.",
                detail=(
                    f"Left branch has {len(left_output.columns)}; "
                    f"right branch has {len(right_output.columns)}."
                ),
            )
            return None

        # Validate outer ORDER BY against leftmost branch output columns/ordinals.
        order_node = set_op.args.get("order")
        if isinstance(order_node, exp.Order):
            self._validate_order_ordinals(order_node, len(left_output.columns))
            left_names = set(left_output.columns)
            for node in _iter_local_nodes(order_node):
                if not isinstance(node, exp.Column):
                    continue
                if node.args.get("table") is not None or node.args.get("db") is not None:
                    self._fail(
                        "UNKNOWN_TABLE",
                        "Qualified column reference is not valid in outer set-operation ORDER BY.",
                    )
                    continue
                col_name = _normalize_pg_ident(node.this)
                if col_name not in left_names:
                    self._fail(
                        "UNKNOWN_COLUMN",
                        f"Column '{col_name}' does not match any output column of the set operation.",
                    )

        return left_output

    def _resolve_query(
        self,
        expr: exp.Expr,
        *,
        cte_env: dict[str, _SourceBinding],
        parent_envs: tuple[dict[str, _SourceBinding], ...],
        allow_correlation: bool,
    ) -> _QueryOutput | None:
        target = expr
        while isinstance(target, exp.Subquery) and target.this is not None:
            target = target.this

        if isinstance(target, exp.Select):
            return self._resolve_select(
                target,
                cte_env=cte_env,
                parent_envs=parent_envs,
                allow_correlation=allow_correlation,
            )

        if isinstance(target, _SET_OP_TYPES):
            return self._resolve_set_operation(
                target,
                cte_env=cte_env,
                parent_envs=parent_envs,
                allow_correlation=allow_correlation,
            )

        self._fail(
            "UNRESOLVED_SCOPE",
            f"Unsupported query node '{type(target).__name__}' cannot be resolved against schema.",
        )
        return None

    def resolve(self, root: exp.Expr) -> SchemaResolutionReport:
        self._resolve_query(
            root,
            cte_env={},
            parent_envs=(),
            allow_correlation=False,
        )
        return SchemaResolutionReport(
            issues=tuple(self._issues),
            referenced_tables=tuple(sorted(self._referenced_tables)),
            referenced_columns=tuple(sorted(self._referenced_columns)),
        )


def resolve_schema_references(
    root: exp.Expr,
    schema: DatabaseSchema,
    *,
    allowed_schemas: frozenset[str],
) -> SchemaResolutionReport:
    """Resolve and validate all table, alias, column, and scope references in ``root``."""
    return _SchemaResolver(schema=schema, allowed_schemas=allowed_schemas).resolve(root)
