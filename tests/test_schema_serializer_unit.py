"""Offline unit tests for QueryMate Milestone 4 schema context serializer."""

from datetime import datetime, timezone

import pytest

from backend.models.schema import (
    CheckConstraintMetadata,
    ColumnMetadata,
    DatabaseSchema,
    ForeignKeyMetadata,
    IndexMetadata,
    RelationshipMetadata,
    TableMetadata,
    UniqueConstraintMetadata,
)
from backend.services.schema_serializer import (
    SchemaContextSerializer,
    serialize_schema_context,
)


def _build_test_schema(*, introspected_at: datetime | None = None) -> DatabaseSchema:
    """Build a representative DatabaseSchema covering PK, FK, composite, and sensitive fields."""
    customers = TableMetadata(
        schema_name="public",
        table_name="Customers",
        comment="Internal PII table\nAdmin contact: owner@internal.local",
        columns=[
            ColumnMetadata(
                name="CustomerID",
                data_type="INTEGER",
                nullable=False,
                is_identity=True,
                is_primary_key=True,
                comment="Surrogate key note",
            ),
            ColumnMetadata(
                name="email",
                data_type="VARCHAR(255)",
                nullable=False,
                is_unique=True,
                default="'noreply@internal.local'::character varying",
                comment="Sensitive contact field",
            ),
        ],
        primary_key=["CustomerID"],
        primary_key_name="pk_Customers",
        unique_constraints=[
            UniqueConstraintMetadata(constraint_name="uq_Customers_email", columns=["email"])
        ],
        indexes=[
            IndexMetadata(name="idx_Customers_email", columns=["email"], unique=True),
            IndexMetadata(
                name="idx_Customers_lower_email",
                columns=[],
                unique=True,
                is_expression=True,
            ),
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
                name="tenant_id",
                data_type="INTEGER",
                nullable=False,
                autoincrement=True,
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
            ColumnMetadata(
                name="notes",
                data_type="TEXT",
                nullable=True,
            ),
        ],
        primary_key=["order_id"],
        primary_key_name="orders_pkey",
        foreign_keys=[
            ForeignKeyMetadata(
                constraint_name="fk_orders_customer",
                constrained_columns=["customer_id"],
                referred_schema="public",
                referred_table="Customers",
                referred_columns=["CustomerID"],
                on_delete="RESTRICT",
                on_update="CASCADE",
            )
        ],
        unique_constraints=[
            UniqueConstraintMetadata(
                constraint_name="uq_orders_tenant_order",
                columns=["tenant_id", "order_id"],
            )
        ],
        indexes=[
            IndexMetadata(
                name="idx_orders_active_cust",
                columns=["customer_id"],
                unique=False,
                is_partial=True,
            )
        ],
        check_constraints=[
            CheckConstraintMetadata(
                constraint_name="chk_orders_status_valid",
                sqltext="order_status IN ('pending', 'delivered', 'cancelled')",
            )
        ],
    )

    audit_log = TableMetadata(
        schema_name="public",
        table_name="audit_log",
        columns=[
            ColumnMetadata(name="event_data", data_type="JSONB", nullable=False),
        ],
        primary_key=[],
    )

    relationships = [
        RelationshipMetadata(
            from_table="orders",
            from_columns=["customer_id"],
            to_table="Customers",
            to_columns=["CustomerID"],
            relationship_type="many_to_one",
            constraint_name="fk_orders_customer",
        ),
        RelationshipMetadata(
            from_table="Customers",
            from_columns=["CustomerID"],
            to_table="orders",
            to_columns=["customer_id"],
            relationship_type="one_to_many",
            constraint_name="fk_orders_customer",
        ),
    ]

    return DatabaseSchema(
        database_name="analytics_db",
        schema_name="public",
        dialect="postgresql",
        tables={"orders": orders, "Customers": customers, "audit_log": audit_log},
        relationships=relationships,
        introspected_at=introspected_at or datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc),
    )


def test_deterministic_serialization_and_exact_identifiers() -> None:
    schema_t1 = _build_test_schema(
        introspected_at=datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)
    )
    schema_t2 = _build_test_schema(
        introspected_at=datetime(2026, 12, 16, 13, 30, tzinfo=timezone.utc)
    )

    out_1 = serialize_schema_context(schema_t1)
    out_2 = serialize_schema_context(schema_t2)

    assert out_1 == out_2
    assert "Database: analytics_db" in out_1
    assert "Schema: public" in out_1
    assert "Dialect: postgresql" in out_1
    assert "Tables Count: 3" in out_1

    # Exact mixed-case identifiers preserved.
    assert "Table: public.Customers" in out_1
    assert "  - CustomerID: INTEGER (NOT NULL, PK, IDENTITY)" in out_1
    assert "Primary Key: (CustomerID) [constraint: pk_Customers]" in out_1
    assert "  - email: VARCHAR(255) (NOT NULL, UNIQUE)" in out_1

    # Structural metadata, composite unique constraints, FKs, checks, and PK-less tables included.
    assert "  - tenant_id: INTEGER (NOT NULL, AUTOINCREMENT)" in out_1
    assert "  - notes: TEXT (NULLABLE)" in out_1
    assert (
        "  - (customer_id) -> public.Customers(CustomerID) "
        "[ON DELETE RESTRICT ON UPDATE CASCADE] [constraint: fk_orders_customer]"
    ) in out_1
    assert "  - (tenant_id, order_id) [constraint: uq_orders_tenant_order]" in out_1
    assert (
        "  - chk_orders_status_valid: order_status IN ('pending', 'delivered', 'cancelled')"
    ) in out_1
    assert "Table: public.audit_log\nPrimary Key: None" in out_1
    assert "  - orders(customer_id) --[many_to_one]--> Customers(CustomerID)" in out_1
    assert "  - Customers(CustomerID) --[one_to_many]--> orders(customer_id)" in out_1


def test_default_exclusions_omit_comments_defaults_indexes_and_secrets() -> None:
    schema = _build_test_schema()
    rendered = serialize_schema_context(schema)

    # Sensitive/verbose metadata excluded by default.
    assert "owner@internal.local" not in rendered
    assert "Internal PII table" not in rendered
    assert "Sensitive contact field" not in rendered
    assert "Surrogate key note" not in rendered
    assert "noreply@internal.local" not in rendered
    assert "DEFAULT " not in rendered
    assert "Indexes:" not in rendered
    assert "idx_Customers_email" not in rendered
    assert "idx_orders_active_cust" not in rendered

    # No credentials, connection URLs, or NL2SQL instructions emitted.
    lowered = rendered.lower()
    assert "postgresql+psycopg://" not in lowered
    assert "password" not in lowered
    assert "localhost" not in lowered
    assert "5432" not in lowered
    assert "generate sql" not in lowered


def test_optional_inclusion_and_exclusion_flags() -> None:
    schema = _build_test_schema()
    serializer = SchemaContextSerializer(
        include_check_constraints=False,
        include_relationships=False,
        include_indexes=True,
        include_comments=True,
        include_defaults=True,
    )
    rendered = serializer.serialize(schema)

    assert "Check Constraints:" not in rendered
    assert "Relationships:" not in rendered
    assert "Description: Internal PII table Admin contact: owner@internal.local" in rendered
    assert "-- Surrogate key note" in rendered
    assert "DEFAULT 'pending'::character varying" in rendered
    assert "Indexes:" in rendered
    assert "  - idx_Customers_email (email) [UNIQUE]" in rendered
    assert "  - idx_Customers_lower_email (<expression>) [UNIQUE, EXPRESSION]" in rendered
    assert "  - idx_orders_active_cust (customer_id) [PARTIAL]" in rendered

    # Per-call overrides supersede constructor defaults.
    overridden = serializer.serialize(
        schema,
        include_comments=False,
        include_defaults=False,
        include_indexes=False,
        include_relationships=True,
    )
    assert "Description:" not in overridden
    assert "DEFAULT " not in overridden
    assert "Indexes:" not in overridden
    assert "Relationships:" in overridden


def test_composite_primary_key_composite_fk_and_self_referential_edges() -> None:
    employees = TableMetadata(
        schema_name="hr",
        table_name="employees",
        columns=[
            ColumnMetadata(name="tenant_id", data_type="UUID", nullable=False, is_primary_key=True),
            ColumnMetadata(name="emp_id", data_type="INTEGER", nullable=False, is_primary_key=True),
            ColumnMetadata(name="manager_id", data_type="INTEGER", nullable=True),
        ],
        primary_key=["tenant_id", "emp_id"],
        primary_key_name="pk_employees",
        foreign_keys=[
            ForeignKeyMetadata(
                constraint_name="fk_emp_mgr",
                constrained_columns=["tenant_id", "manager_id"],
                referred_schema="hr",
                referred_table="employees",
                referred_columns=["tenant_id", "emp_id"],
                on_delete="SET NULL",
            )
        ],
    )
    schema = DatabaseSchema(
        database_name="corp_db",
        schema_name="hr",
        tables={"employees": employees},
        relationships=[
            RelationshipMetadata(
                from_table="employees",
                from_columns=["tenant_id", "manager_id"],
                to_table="employees",
                to_columns=["tenant_id", "emp_id"],
                relationship_type="many_to_one",
                constraint_name="fk_emp_mgr",
            )
        ],
    )

    rendered = serialize_schema_context(schema)
    assert "Primary Key: (tenant_id, emp_id) [constraint: pk_employees]" in rendered
    assert (
        "  - (tenant_id, manager_id) -> hr.employees(tenant_id, emp_id) "
        "[ON DELETE SET NULL] [constraint: fk_emp_mgr]"
    ) in rendered
    assert (
        "  - employees(tenant_id, manager_id) --[many_to_one]--> "
        "employees(tenant_id, emp_id) [constraint: fk_emp_mgr]"
    ) in rendered


def test_empty_schema_and_empty_columns_and_type_validation() -> None:
    empty_schema = DatabaseSchema(database_name="empty_db", schema_name="analytics")
    rendered_empty = serialize_schema_context(empty_schema)

    assert "Database: empty_db" in rendered_empty
    assert "Schema: analytics" in rendered_empty
    assert "Tables Count: 0" in rendered_empty
    assert "Tables: (none)" in rendered_empty
    assert "Relationships:\n  (none)" in rendered_empty

    bare_table_schema = DatabaseSchema(
        database_name="bare_db",
        tables={"stub": TableMetadata(table_name="stub")},
    )
    rendered_bare = serialize_schema_context(bare_table_schema)
    assert "Table: public.stub\nPrimary Key: None\nColumns:\n  (none)" in rendered_bare

    with pytest.raises(TypeError, match="DatabaseSchema"):
        serialize_schema_context("not-a-schema")  # type: ignore[arg-type]
