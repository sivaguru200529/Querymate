"""Unit tests for QueryMate Milestone 3 Pydantic schema metadata models."""

import copy
from datetime import datetime, timezone
from types import MappingProxyType

import pytest
from pydantic import ValidationError

from backend.models import (
    CheckConstraintMetadata,
    ColumnMetadata,
    DatabaseSchema,
    ForeignKeyMetadata,
    IndexMetadata,
    RelationshipMetadata,
    TableMetadata,
    UniqueConstraintMetadata,
)


def _sample_schema() -> DatabaseSchema:
    """Build a sample multi-table schema with mixed PKs, FKs, and constraints."""
    customers = TableMetadata(
        schema_name="public",
        table_name="customers",
        columns=[
            ColumnMetadata(
                name="customer_id",
                data_type="INTEGER",
                nullable=False,
                autoincrement=True,
                is_identity=True,
                is_primary_key=True,
            ),
            ColumnMetadata(
                name="email",
                data_type="VARCHAR(255)",
                nullable=False,
                is_unique=True,
            ),
        ],
        primary_key=["customer_id"],
        primary_key_name="customers_pkey",
        unique_constraints=[
            UniqueConstraintMetadata(
                constraint_name="uq_customers_email",
                columns=["email"],
            )
        ],
        indexes=[
            IndexMetadata(
                name="idx_customers_email_lower",
                columns=[],
                unique=True,
                is_expression=True,
            )
        ],
    )

    orders = TableMetadata(
        schema_name="public",
        table_name="orders",
        columns=[
            ColumnMetadata(
                name="order_id",
                data_type="INTEGER",
                nullable=False,
                is_identity=True,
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
                default="'pending'::character varying",
            ),
        ],
        primary_key=["order_id"],
        primary_key_name="orders_pkey",
        foreign_keys=[
            ForeignKeyMetadata(
                constraint_name="fk_orders_customer",
                constrained_columns=["customer_id"],
                referred_schema="public",
                referred_table="customers",
                referred_columns=["customer_id"],
                on_delete="RESTRICT",
            )
        ],
        indexes=[
            IndexMetadata(
                name="idx_orders_active_customer",
                columns=["customer_id"],
                unique=False,
                is_partial=True,
            )
        ],
        check_constraints=[
            CheckConstraintMetadata(
                constraint_name="chk_orders_status",
                sqltext="order_status IN ('pending', 'delivered', 'cancelled')",
            )
        ],
    )

    relationships = [
        RelationshipMetadata(
            from_table="customers",
            from_columns=["customer_id"],
            to_table="orders",
            to_columns=["customer_id"],
            relationship_type="one_to_many",
            constraint_name="fk_orders_customer",
        ),
        RelationshipMetadata(
            from_table="orders",
            from_columns=["customer_id"],
            to_table="customers",
            to_columns=["customer_id"],
            relationship_type="many_to_one",
            constraint_name="fk_orders_customer",
        ),
    ]

    return DatabaseSchema(
        database_name="sample_analytics_db",
        schema_name="public",
        dialect="postgresql",
        tables={"orders": orders, "customers": customers},
        relationships=relationships,
        introspected_at=datetime(2026, 12, 16, 10, 0, tzinfo=timezone.utc),
    )


def test_valid_model_construction_and_json_roundtrip() -> None:
    schema = _sample_schema()

    assert schema.database_name == "sample_analytics_db"
    assert schema.schema_name == "public"
    assert schema.dialect == "postgresql"
    assert len(schema.tables) == 2

    customers = schema.get_table("customers")
    assert customers is not None
    assert customers.primary_key_name == "customers_pkey"
    assert customers.columns[0].is_identity is True
    assert customers.columns[1].is_unique is True
    assert customers.indexes[0].is_expression is True

    orders = schema.get_table("orders")
    assert orders is not None
    assert orders.foreign_keys[0].on_delete == "RESTRICT"
    assert orders.indexes[0].is_partial is True
    assert orders.check_constraints[0].constraint_name == "chk_orders_status"

    json_payload = schema.model_dump_json()
    reloaded = DatabaseSchema.model_validate_json(json_payload)
    assert reloaded == schema

    json_schema = DatabaseSchema.model_json_schema()
    assert "tables" in json_schema["properties"]


def test_required_fields_and_optional_defaults() -> None:
    col = ColumnMetadata(name="amount", data_type="NUMERIC(10, 2)", nullable=False)
    assert col.default is None
    assert col.autoincrement is False
    assert col.is_identity is False
    assert col.is_primary_key is False
    assert col.is_unique is False
    assert col.comment is None

    table = TableMetadata(table_name="events", columns=[col])
    assert table.schema_name == "public"
    assert table.primary_key == ()
    assert table.primary_key_name is None
    assert table.foreign_keys == ()
    assert table.unique_constraints == ()
    assert table.indexes == ()
    assert table.check_constraints == ()
    assert table.comment is None

    with pytest.raises(ValidationError):
        ColumnMetadata(name="missing_type", nullable=True)  # type: ignore[call-arg]

    with pytest.raises(ValidationError):
        ColumnMetadata(name="   ", data_type="INTEGER", nullable=False)

    with pytest.raises(ValidationError):
        IndexMetadata(name="idx_empty", columns=[], is_expression=False)

    with pytest.raises(ValidationError):
        ColumnMetadata(
            name="extra",
            data_type="TEXT",
            nullable=True,
            unexpected="rejected",  # type: ignore[call-arg]
        )


def test_invalid_relationship_types_and_arity_rejected() -> None:
    with pytest.raises(ValidationError):
        RelationshipMetadata(
            from_table="orders",
            from_columns=["customer_id"],
            to_table="customers",
            to_columns=["customer_id"],
            relationship_type="many_to_many",  # type: ignore[arg-type]
        )

    with pytest.raises(ValidationError, match="same length"):
        RelationshipMetadata(
            from_table="orders",
            from_columns=["tenant_id", "customer_id"],
            to_table="customers",
            to_columns=["customer_id"],
            relationship_type="many_to_one",
        )

    with pytest.raises(ValidationError, match="same length"):
        ForeignKeyMetadata(
            constrained_columns=["tenant_id", "customer_id"],
            referred_table="customers",
            referred_columns=["customer_id"],
        )


def test_empty_database_schema() -> None:
    schema = DatabaseSchema(database_name="empty_db")
    assert schema.schema_name == "public"
    assert schema.dialect == "postgresql"
    assert schema.table_names == ()
    assert len(schema.tables) == 0
    assert schema.relationships == ()
    assert schema.get_table("nonexistent") is None
    assert schema.get_relationships_for_table("nonexistent") == ()


def test_single_column_composite_and_missing_primary_keys() -> None:
    single_pk = TableMetadata(
        table_name="users",
        columns=[ColumnMetadata(name="user_id", data_type="INTEGER", nullable=False, is_primary_key=True)],
        primary_key=["user_id"],
        primary_key_name="pk_users",
    )
    composite_pk = TableMetadata(
        table_name="tenant_memberships",
        columns=[
            ColumnMetadata(name="tenant_id", data_type="UUID", nullable=False, is_primary_key=True),
            ColumnMetadata(name="user_id", data_type="INTEGER", nullable=False, is_primary_key=True),
        ],
        primary_key=["tenant_id", "user_id"],
        primary_key_name="pk_tenant_memberships",
    )
    no_pk = TableMetadata(
        table_name="audit_log",
        columns=[ColumnMetadata(name="payload", data_type="JSONB", nullable=False)],
    )

    assert single_pk.primary_key == ("user_id",)
    assert composite_pk.primary_key == ("tenant_id", "user_id")
    assert no_pk.primary_key == ()
    assert no_pk.primary_key_name is None


def test_composite_foreign_keys() -> None:
    fk = ForeignKeyMetadata(
        constraint_name="fk_line_items_order",
        constrained_columns=["tenant_id", "order_id"],
        referred_schema="sales",
        referred_table="orders",
        referred_columns=["tenant_id", "order_id"],
        on_delete="CASCADE",
        on_update="NO ACTION",
    )
    rel = RelationshipMetadata(
        from_table="order_lines",
        from_columns=["tenant_id", "order_id"],
        to_table="orders",
        to_columns=["tenant_id", "order_id"],
        relationship_type="one_to_one",
        constraint_name="fk_line_items_order",
    )

    assert fk.constrained_columns == ("tenant_id", "order_id")
    assert fk.referred_schema == "sales"
    assert fk.referred_columns == ("tenant_id", "order_id")
    assert fk.on_update == "NO ACTION"
    assert rel.relationship_type == "one_to_one"


def test_convenience_methods_including_self_referential_relationships() -> None:
    schema = _sample_schema()
    assert schema.table_names == ("customers", "orders")
    assert schema.get_table("orders") is not None
    assert schema.get_table("missing") is None

    orders_all = schema.get_relationships_for_table("orders")
    assert len(orders_all) == 2

    orders_outgoing = schema.get_relationships_for_table("orders", include_incoming=False)
    assert len(orders_outgoing) == 1
    assert orders_outgoing[0].relationship_type == "many_to_one"
    assert orders_outgoing[0].to_table == "customers"

    self_ref_rel = RelationshipMetadata(
        from_table="employees",
        from_columns=["manager_id"],
        to_table="employees",
        to_columns=["employee_id"],
        relationship_type="many_to_one",
        constraint_name="fk_employees_manager",
    )
    employees = TableMetadata(
        table_name="employees",
        columns=[
            ColumnMetadata(name="employee_id", data_type="INTEGER", nullable=False, is_primary_key=True),
            ColumnMetadata(name="manager_id", data_type="INTEGER", nullable=True),
        ],
        primary_key=["employee_id"],
    )
    hr_schema = DatabaseSchema(
        database_name="hr_db",
        tables={"employees": employees},
        relationships=[self_ref_rel],
    )
    assert hr_schema.get_relationships_for_table("employees") == (self_ref_rel,)


def test_deterministic_ordering_and_key_consistency() -> None:
    table = TableMetadata(
        table_name="items",
        columns=[
            ColumnMetadata(name="z_first", data_type="INTEGER", nullable=False),
            ColumnMetadata(name="a_second", data_type="TEXT", nullable=True),
        ],
        primary_key=["z_first", "a_second"],
        foreign_keys=[
            ForeignKeyMetadata(
                constraint_name="fk_b",
                constrained_columns=["z_first"],
                referred_table="t2",
                referred_columns=["id"],
            ),
            ForeignKeyMetadata(
                constraint_name="fk_a",
                constrained_columns=["a_second"],
                referred_table="t1",
                referred_columns=["code"],
            ),
        ],
        unique_constraints=[
            UniqueConstraintMetadata(constraint_name="uq_b", columns=["z_first"]),
            UniqueConstraintMetadata(constraint_name="uq_a", columns=["a_second"]),
        ],
        indexes=[
            IndexMetadata(name="idx_b", columns=["z_first"]),
            IndexMetadata(name="idx_a", columns=["a_second"]),
        ],
        check_constraints=[
            CheckConstraintMetadata(constraint_name="chk_b", sqltext="z_first > 0"),
            CheckConstraintMetadata(constraint_name="chk_a", sqltext="a_second <> ''"),
        ],
    )
    # Column ordinal position and composite PK order are preserved.
    assert [c.name for c in table.columns] == ["z_first", "a_second"]
    assert table.primary_key == ("z_first", "a_second")
    # Constraints and indexes are deterministically sorted.
    assert [fk.constraint_name for fk in table.foreign_keys] == ["fk_a", "fk_b"]
    assert [uq.constraint_name for uq in table.unique_constraints] == ["uq_a", "uq_b"]
    assert [idx.name for idx in table.indexes] == ["idx_a", "idx_b"]
    assert [chk.constraint_name for chk in table.check_constraints] == ["chk_a", "chk_b"]

    schema = DatabaseSchema(
        database_name="ordering_db",
        tables={"zeta": TableMetadata(table_name="zeta"), "alpha": TableMetadata(table_name="alpha")},
        relationships=[
            RelationshipMetadata(
                from_table="zeta",
                from_columns=["id"],
                to_table="alpha",
                to_columns=["id"],
                relationship_type="many_to_one",
            ),
            RelationshipMetadata(
                from_table="alpha",
                from_columns=["id"],
                to_table="zeta",
                to_columns=["id"],
                relationship_type="one_to_many",
            ),
        ],
    )
    assert schema.table_names == ("alpha", "zeta")
    assert list(schema.tables.keys()) == ["alpha", "zeta"]
    assert [(r.from_table, r.to_table) for r in schema.relationships] == [
        ("alpha", "zeta"),
        ("zeta", "alpha"),
    ]

    with pytest.raises(ValidationError, match="does not match"):
        DatabaseSchema(
            database_name="bad_db",
            tables={"wrong_key": TableMetadata(table_name="actual_name")},
        )

    with pytest.raises(ValidationError, match="Duplicate column"):
        TableMetadata(
            table_name="dup_cols",
            columns=[
                ColumnMetadata(name="id", data_type="INTEGER", nullable=False),
                ColumnMetadata(name="id", data_type="INTEGER", nullable=False),
            ],
        )


def test_deep_immutability_prevents_accidental_mutation() -> None:
    source_cols = [
        ColumnMetadata(name="id", data_type="INTEGER", nullable=False, is_primary_key=True),
    ]
    source_table = TableMetadata(
        table_name="accounts",
        columns=source_cols,
        primary_key=["id"],
    )
    source_tables = {"accounts": source_table}
    schema = DatabaseSchema(database_name="secure_db", tables=source_tables)

    # Mutating caller-owned containers after construction does not affect schema.
    source_cols.append(ColumnMetadata(name="injected", data_type="TEXT", nullable=True))
    source_tables["injected"] = TableMetadata(table_name="injected")
    assert len(schema.get_table("accounts").columns) == 1  # type: ignore[union-attr]
    assert schema.table_names == ("accounts",)

    # Direct model field mutation is blocked by frozen=True.
    with pytest.raises(ValidationError):
        schema.database_name = "mutated_db"  # type: ignore[misc]

    accounts = schema.get_table("accounts")
    assert accounts is not None
    with pytest.raises(ValidationError):
        accounts.table_name = "mutated_accounts"  # type: ignore[misc]

    # Sequence fields are tuples, preventing in-place append/item assignment.
    assert isinstance(accounts.columns, tuple)
    assert isinstance(accounts.primary_key, tuple)
    assert isinstance(schema.relationships, tuple)
    with pytest.raises(AttributeError):
        accounts.columns.append(source_cols[1])  # type: ignore[attr-defined]

    # Table mapping is wrapped in MappingProxyType, preventing dict mutation.
    assert isinstance(schema.tables, MappingProxyType)
    with pytest.raises(TypeError):
        schema.tables["hacked"] = source_table  # type: ignore[index]
    with pytest.raises(TypeError):
        del schema.tables["accounts"]  # type: ignore[attr-defined]

    # Deep copying and model_copy remain functional without mappingproxy pickle errors.
    assert copy.deepcopy(schema) == schema
    assert schema.model_copy(deep=True) == schema
    updated = schema.model_copy(update={"schema_name": "analytics"}, deep=True)
    assert updated.schema_name == "analytics"
    assert isinstance(updated.tables, MappingProxyType)
