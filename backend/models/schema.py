"""Structured, deeply immutable Pydantic v2 models for database schema metadata."""

from collections.abc import Mapping
from datetime import datetime, timezone
from types import MappingProxyType
from typing import Annotated, Any, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    PlainSerializer,
    field_validator,
    model_validator,
)

RelationshipType = Literal["many_to_one", "one_to_many", "one_to_one"]


def _require_non_empty(value: str, field_name: str) -> str:
    """Trim surrounding whitespace and reject empty identifier/value strings."""
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field_name} must not be empty.")
    return cleaned


def _validate_identifier_tuple(
    values: tuple[str, ...], field_name: str, *, allow_empty: bool = False
) -> tuple[str, ...]:
    """Validate a tuple of non-empty column or identifier names, preserving order."""
    if not allow_empty and not values:
        raise ValueError(f"{field_name} must contain at least one column.")
    return tuple(_require_non_empty(item, f"{field_name} item") for item in values)


class _ImmutableSchemaModel(BaseModel):
    """Base model enforcing field immutability and rejecting unknown attributes."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class ColumnMetadata(_ImmutableSchemaModel):
    """Metadata describing a single table column."""

    name: str
    data_type: str
    nullable: bool
    default: str | None = None
    autoincrement: bool = False
    is_identity: bool = False
    is_primary_key: bool = False
    is_unique: bool = False
    comment: str | None = None

    @field_validator("name")
    @classmethod
    def _validate_name(cls, value: str) -> str:
        return _require_non_empty(value, "name")

    @field_validator("data_type")
    @classmethod
    def _validate_data_type(cls, value: str) -> str:
        return _require_non_empty(value, "data_type")


class ForeignKeyMetadata(_ImmutableSchemaModel):
    """Metadata describing a single-column or composite foreign-key constraint."""

    constraint_name: str | None = None
    constrained_columns: tuple[str, ...]
    referred_schema: str | None = None
    referred_table: str
    referred_columns: tuple[str, ...]
    on_delete: str | None = None
    on_update: str | None = None

    @field_validator("referred_table")
    @classmethod
    def _validate_referred_table(cls, value: str) -> str:
        return _require_non_empty(value, "referred_table")

    @field_validator("constrained_columns")
    @classmethod
    def _validate_constrained_columns(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _validate_identifier_tuple(value, "constrained_columns")

    @field_validator("referred_columns")
    @classmethod
    def _validate_referred_columns(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _validate_identifier_tuple(value, "referred_columns")

    @model_validator(mode="after")
    def _validate_column_arity(self) -> "ForeignKeyMetadata":
        if len(self.constrained_columns) != len(self.referred_columns):
            raise ValueError(
                "constrained_columns and referred_columns must have the same length."
            )
        return self


class UniqueConstraintMetadata(_ImmutableSchemaModel):
    """Metadata describing a single-column or composite UNIQUE constraint."""

    constraint_name: str | None = None
    columns: tuple[str, ...]

    @field_validator("columns")
    @classmethod
    def _validate_columns(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _validate_identifier_tuple(value, "columns")


class IndexMetadata(_ImmutableSchemaModel):
    """Metadata describing a table index, including partial and expression flags."""

    name: str
    columns: tuple[str, ...] = ()
    unique: bool = False
    is_partial: bool = False
    is_expression: bool = False

    @field_validator("name")
    @classmethod
    def _validate_name(cls, value: str) -> str:
        return _require_non_empty(value, "name")

    @field_validator("columns")
    @classmethod
    def _validate_columns(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _validate_identifier_tuple(value, "columns", allow_empty=True)

    @model_validator(mode="after")
    def _validate_columns_or_expression(self) -> "IndexMetadata":
        if not self.columns and not self.is_expression:
            raise ValueError(
                "columns must contain at least one column unless is_expression is True."
            )
        return self


class CheckConstraintMetadata(_ImmutableSchemaModel):
    """Metadata describing a table CHECK constraint."""

    constraint_name: str | None = None
    sqltext: str

    @field_validator("sqltext")
    @classmethod
    def _validate_sqltext(cls, value: str) -> str:
        return _require_non_empty(value, "sqltext")


class RelationshipMetadata(_ImmutableSchemaModel):
    """Directional relationship derived between two database tables."""

    from_table: str
    from_columns: tuple[str, ...]
    to_table: str
    to_columns: tuple[str, ...]
    relationship_type: RelationshipType
    constraint_name: str | None = None

    @field_validator("from_table")
    @classmethod
    def _validate_from_table(cls, value: str) -> str:
        return _require_non_empty(value, "from_table")

    @field_validator("to_table")
    @classmethod
    def _validate_to_table(cls, value: str) -> str:
        return _require_non_empty(value, "to_table")

    @field_validator("from_columns")
    @classmethod
    def _validate_from_columns(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _validate_identifier_tuple(value, "from_columns")

    @field_validator("to_columns")
    @classmethod
    def _validate_to_columns(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _validate_identifier_tuple(value, "to_columns")

    @model_validator(mode="after")
    def _validate_column_arity(self) -> "RelationshipMetadata":
        if len(self.from_columns) != len(self.to_columns):
            raise ValueError("from_columns and to_columns must have the same length.")
        return self


class TableMetadata(_ImmutableSchemaModel):
    """Structured metadata for a single relational table and its constraints."""

    schema_name: str = "public"
    table_name: str
    columns: tuple[ColumnMetadata, ...] = ()
    primary_key: tuple[str, ...] = ()
    primary_key_name: str | None = None
    foreign_keys: tuple[ForeignKeyMetadata, ...] = ()
    unique_constraints: tuple[UniqueConstraintMetadata, ...] = ()
    indexes: tuple[IndexMetadata, ...] = ()
    check_constraints: tuple[CheckConstraintMetadata, ...] = ()
    comment: str | None = None

    @field_validator("schema_name")
    @classmethod
    def _validate_schema_name(cls, value: str) -> str:
        return _require_non_empty(value, "schema_name")

    @field_validator("table_name")
    @classmethod
    def _validate_table_name(cls, value: str) -> str:
        return _require_non_empty(value, "table_name")

    @field_validator("primary_key")
    @classmethod
    def _validate_primary_key(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _validate_identifier_tuple(value, "primary_key", allow_empty=True)

    @model_validator(mode="after")
    def _normalize_and_validate(self) -> "TableMetadata":
        seen_columns: set[str] = set()
        for col in self.columns:
            if col.name in seen_columns:
                raise ValueError(
                    f"Duplicate column name '{col.name}' in table '{self.table_name}'."
                )
            seen_columns.add(col.name)

        # Normalize constraint and index collections into deterministic order
        # while preserving ordinal column order and composite primary-key order.
        sorted_fks = tuple(
            sorted(
                self.foreign_keys,
                key=lambda fk: (
                    fk.constraint_name or "",
                    fk.referred_table,
                    fk.constrained_columns,
                    fk.referred_columns,
                ),
            )
        )
        sorted_uniques = tuple(
            sorted(
                self.unique_constraints,
                key=lambda uq: (uq.constraint_name or "", uq.columns),
            )
        )
        sorted_indexes = tuple(
            sorted(
                self.indexes,
                key=lambda idx: (idx.name, idx.columns),
            )
        )
        sorted_checks = tuple(
            sorted(
                self.check_constraints,
                key=lambda chk: (chk.constraint_name or "", chk.sqltext),
            )
        )

        object.__setattr__(self, "foreign_keys", sorted_fks)
        object.__setattr__(self, "unique_constraints", sorted_uniques)
        object.__setattr__(self, "indexes", sorted_indexes)
        object.__setattr__(self, "check_constraints", sorted_checks)
        return self


def _freeze_table_mapping(
    value: Mapping[str, TableMetadata],
) -> Mapping[str, TableMetadata]:
    """Sort tables deterministically by table name and wrap in MappingProxyType."""
    sorted_items: dict[str, TableMetadata] = {}
    for key, table in sorted(value.items(), key=lambda item: item[0]):
        cleaned_key = _require_non_empty(key, "table key")
        if cleaned_key != table.table_name:
            raise ValueError(
                f"Table mapping key '{cleaned_key}' does not match "
                f"TableMetadata.table_name '{table.table_name}'."
            )
        sorted_items[cleaned_key] = table
    return MappingProxyType(sorted_items)


ImmutableTableMapping = Annotated[
    Mapping[str, TableMetadata],
    AfterValidator(_freeze_table_mapping),
    PlainSerializer(lambda value: dict(value), return_type=dict[str, TableMetadata]),
]


class DatabaseSchema(_ImmutableSchemaModel):
    """Complete deeply immutable snapshot of an introspected database schema."""

    database_name: str
    schema_name: str = "public"
    dialect: str = "postgresql"
    tables: ImmutableTableMapping = Field(default_factory=lambda: MappingProxyType({}))
    relationships: tuple[RelationshipMetadata, ...] = ()
    introspected_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @field_validator("database_name")
    @classmethod
    def _validate_database_name(cls, value: str) -> str:
        return _require_non_empty(value, "database_name")

    @field_validator("schema_name")
    @classmethod
    def _validate_schema_name(cls, value: str) -> str:
        return _require_non_empty(value, "schema_name")

    @field_validator("dialect")
    @classmethod
    def _validate_dialect(cls, value: str) -> str:
        return _require_non_empty(value, "dialect")

    @model_validator(mode="after")
    def _sort_relationships(self) -> "DatabaseSchema":
        sorted_relationships = tuple(
            sorted(
                self.relationships,
                key=lambda rel: (
                    rel.from_table,
                    rel.to_table,
                    rel.relationship_type,
                    rel.from_columns,
                    rel.to_columns,
                    rel.constraint_name or "",
                ),
            )
        )
        object.__setattr__(self, "relationships", sorted_relationships)
        return self

    @property
    def table_names(self) -> tuple[str, ...]:
        """Return deterministically sorted table names in the schema."""
        return tuple(self.tables.keys())

    def get_table(self, name: str) -> TableMetadata | None:
        """Look up metadata for a table by exact name, or return None if absent."""
        return self.tables.get(name)

    def get_relationships_for_table(
        self,
        name: str,
        *,
        include_incoming: bool = True,
    ) -> tuple[RelationshipMetadata, ...]:
        """Return deterministic relationships involving the given table."""
        if include_incoming:
            return tuple(
                rel
                for rel in self.relationships
                if rel.from_table == name or rel.to_table == name
            )
        return tuple(rel for rel in self.relationships if rel.from_table == name)

    def __deepcopy__(self, memo: dict[int, Any] | None = None) -> "DatabaseSchema":
        # All nested fields (tuples, frozen models, MappingProxyType) are immutable,
        # and Python's default deepcopy cannot pickle mappingproxy objects.
        return self

    def model_copy(
        self,
        *,
        update: Mapping[str, Any] | None = None,
        deep: bool = False,
    ) -> "DatabaseSchema":
        """Create a safe copy while preserving MappingProxyType immutability."""
        if update:
            merged = dict(self.__dict__)
            merged["tables"] = dict(self.tables)
            merged.update(update)
            return self.model_validate(merged)
        if deep:
            return self
        return super().model_copy(update={"tables": MappingProxyType(dict(self.tables))}, deep=False)
