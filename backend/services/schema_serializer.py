"""Deterministic, security-filtered schema context serializer for LLM consumption."""

from backend.models.schema import (
    ColumnMetadata,
    DatabaseSchema,
    ForeignKeyMetadata,
    IndexMetadata,
    TableMetadata,
)


def _format_single_line(text: str) -> str:
    """Collapse internal line breaks into single spaces for safe single-line rendering."""
    return " ".join(part.strip() for part in text.splitlines() if part.strip())


def _format_column_line(
    column: ColumnMetadata,
    *,
    include_comments: bool,
    include_defaults: bool,
) -> str:
    """Format a single ColumnMetadata entry while respecting security exclusions."""
    flags: list[str] = ["NULLABLE" if column.nullable else "NOT NULL"]
    if column.is_primary_key:
        flags.append("PK")
    if column.is_unique:
        flags.append("UNIQUE")
    if column.is_identity:
        flags.append("IDENTITY")
    elif column.autoincrement:
        flags.append("AUTOINCREMENT")
    if include_defaults and column.default is not None:
        flags.append(f"DEFAULT {column.default}")

    line = f"  - {column.name}: {column.data_type} ({', '.join(flags)})"
    if include_comments and column.comment:
        line += f" -- {_format_single_line(column.comment)}"
    return line


def _format_foreign_key_line(fk: ForeignKeyMetadata) -> str:
    """Format a single-column or composite ForeignKeyMetadata entry."""
    constrained = ", ".join(fk.constrained_columns)
    referred = ", ".join(fk.referred_columns)
    referred_target = (
        f"{fk.referred_schema}.{fk.referred_table}"
        if fk.referred_schema
        else fk.referred_table
    )
    actions: list[str] = []
    if fk.on_delete:
        actions.append(f"ON DELETE {fk.on_delete}")
    if fk.on_update:
        actions.append(f"ON UPDATE {fk.on_update}")
    action_suffix = f" [{' '.join(actions)}]" if actions else ""
    constraint_suffix = f" [constraint: {fk.constraint_name}]" if fk.constraint_name else ""
    return f"  - ({constrained}) -> {referred_target}({referred}){action_suffix}{constraint_suffix}"


def _format_index_line(index: IndexMetadata) -> str:
    """Format an IndexMetadata entry including unique, partial, and expression flags."""
    columns_text = ", ".join(index.columns) if index.columns else "<expression>"
    tags: list[str] = []
    if index.unique:
        tags.append("UNIQUE")
    if index.is_partial:
        tags.append("PARTIAL")
    if index.is_expression:
        tags.append("EXPRESSION")
    tag_suffix = f" [{', '.join(tags)}]" if tags else ""
    return f"  - {index.name} ({columns_text}){tag_suffix}"


def _format_table_block(
    table: TableMetadata,
    *,
    include_check_constraints: bool,
    include_indexes: bool,
    include_comments: bool,
    include_defaults: bool,
) -> list[str]:
    """Serialize a single TableMetadata object into deterministic text lines."""
    lines: list[str] = [f"Table: {table.schema_name}.{table.table_name}"]

    if include_comments and table.comment:
        lines.append(f"Description: {_format_single_line(table.comment)}")

    if table.primary_key:
        pk_cols = ", ".join(table.primary_key)
        pk_constraint = (
            f" [constraint: {table.primary_key_name}]" if table.primary_key_name else ""
        )
        lines.append(f"Primary Key: ({pk_cols}){pk_constraint}")
    else:
        lines.append("Primary Key: None")

    lines.append("Columns:")
    if table.columns:
        for column in table.columns:
            lines.append(
                _format_column_line(
                    column,
                    include_comments=include_comments,
                    include_defaults=include_defaults,
                )
            )
    else:
        lines.append("  (none)")

    if table.foreign_keys:
        lines.append("Foreign Keys:")
        for fk in table.foreign_keys:
            lines.append(_format_foreign_key_line(fk))

    if table.unique_constraints:
        lines.append("Unique Constraints:")
        for unique in table.unique_constraints:
            constraint_suffix = (
                f" [constraint: {unique.constraint_name}]"
                if unique.constraint_name
                else ""
            )
            lines.append(f"  - ({', '.join(unique.columns)}){constraint_suffix}")

    if include_check_constraints and table.check_constraints:
        lines.append("Check Constraints:")
        for check in table.check_constraints:
            prefix = f"{check.constraint_name}: " if check.constraint_name else ""
            lines.append(f"  - {prefix}{_format_single_line(check.sqltext)}")

    if include_indexes and table.indexes:
        lines.append("Indexes:")
        for index in table.indexes:
            lines.append(_format_index_line(index))

    return lines


class SchemaContextSerializer:
    """Serialize immutable M3 DatabaseSchema metadata into deterministic LLM context.

    Excludes database credentials, connection URLs, host/user details, row data,
    and (by default) table/column comments, column defaults, and indexes.
    """

    def __init__(
        self,
        *,
        include_check_constraints: bool = True,
        include_relationships: bool = True,
        include_indexes: bool = False,
        include_comments: bool = False,
        include_defaults: bool = False,
    ) -> None:
        self.include_check_constraints = include_check_constraints
        self.include_relationships = include_relationships
        self.include_indexes = include_indexes
        self.include_comments = include_comments
        self.include_defaults = include_defaults

    def serialize(
        self,
        schema: DatabaseSchema,
        *,
        include_check_constraints: bool | None = None,
        include_relationships: bool | None = None,
        include_indexes: bool | None = None,
        include_comments: bool | None = None,
        include_defaults: bool | None = None,
    ) -> str:
        """Convert a DatabaseSchema snapshot into deterministic text context."""
        if not isinstance(schema, DatabaseSchema):
            raise TypeError("schema must be a DatabaseSchema instance.")

        use_checks = (
            self.include_check_constraints
            if include_check_constraints is None
            else include_check_constraints
        )
        use_relationships = (
            self.include_relationships
            if include_relationships is None
            else include_relationships
        )
        use_indexes = (
            self.include_indexes if include_indexes is None else include_indexes
        )
        use_comments = (
            self.include_comments if include_comments is None else include_comments
        )
        use_defaults = (
            self.include_defaults if include_defaults is None else include_defaults
        )

        lines: list[str] = [
            f"Database: {schema.database_name}",
            f"Schema: {schema.schema_name}",
            f"Dialect: {schema.dialect}",
            f"Tables Count: {len(schema.tables)}",
        ]

        if not schema.tables:
            lines.extend(["", "Tables: (none)"])
        else:
            for table_name in schema.table_names:
                lines.append("")
                lines.extend(
                    _format_table_block(
                        schema.tables[table_name],
                        include_check_constraints=use_checks,
                        include_indexes=use_indexes,
                        include_comments=use_comments,
                        include_defaults=use_defaults,
                    )
                )

        if use_relationships:
            lines.extend(["", "Relationships:"])
            if not schema.relationships:
                lines.append("  (none)")
            else:
                for rel in schema.relationships:
                    from_cols = ", ".join(rel.from_columns)
                    to_cols = ", ".join(rel.to_columns)
                    constraint_suffix = (
                        f" [constraint: {rel.constraint_name}]"
                        if rel.constraint_name
                        else ""
                    )
                    lines.append(
                        f"  - {rel.from_table}({from_cols}) "
                        f"--[{rel.relationship_type}]--> "
                        f"{rel.to_table}({to_cols}){constraint_suffix}"
                    )

        return "\n".join(lines)


def serialize_schema_context(
    schema: DatabaseSchema,
    *,
    include_check_constraints: bool = True,
    include_relationships: bool = True,
    include_indexes: bool = False,
    include_comments: bool = False,
    include_defaults: bool = False,
) -> str:
    """Convenience function wrapping SchemaContextSerializer with explicit options."""
    return SchemaContextSerializer(
        include_check_constraints=include_check_constraints,
        include_relationships=include_relationships,
        include_indexes=include_indexes,
        include_comments=include_comments,
        include_defaults=include_defaults,
    ).serialize(schema)
