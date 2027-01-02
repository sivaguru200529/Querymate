"""Unit and offline safety tests for M14 Stage 3.5.1 metadata persistence foundation.

Covers:
- METADATA_DATABASE_URL configuration, validation, separation from DATABASE_URL,
  credential scrubbing, and unavailable-state behavior.
- Metadata ORM isolation, Pydantic v2 DTO constraints, strict JSONB allowlist,
  and cursor pagination encoding/decoding.
- Full SQLAlchemy repository behavior (history CRUD, cursor pagination, status
  filter, wildcard-escaped ILIKE search, duplicate request_id, saved-query CRUD,
  case-insensitive uniqueness, optimistic concurrency, workspace isolation) on an
  isolated in-memory SQLite engine (zero live PostgreSQL writes).
- Workspace-scoped MetadataPersistenceService pinning owner_id='demo_workspace'.
- Static safety & CLI checks on versioned PostgreSQL migration/rollback scripts.
"""

from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from pydantic import ValidationError
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from backend.config import MetadataDatabaseConfigError, Settings
from backend.metadata_database import (
    MetadataDatabaseUnavailableError,
    create_metadata_engine,
    dispose_metadata_engine,
    is_metadata_database_configured,
)
from backend.models.metadata import (
    DEMO_WORKSPACE_OWNER_ID,
    METADATA_SCHEMA,
    MetadataBase,
    PersistedQuerySettings,
    QueryHistoryCreate,
    QueryHistoryRecord,
    QueryHistoryStatus,
    SavedQueryCreate,
    SavedQueryRecord,
    SavedQueryUpdate,
    decode_pagination_cursor,
    encode_pagination_cursor,
)
from backend.repositories import (
    DuplicateHistoryRequestError,
    DuplicateSavedQueryNameError,
    MetadataRecordNotFoundError,
    MetadataRepository,
    SavedQueryVersionConflictError,
    escape_like_pattern,
)
from backend.scripts import apply_metadata_migrations as mig_cli
from backend.services.metadata_persistence import MetadataPersistenceService

REPO_ROOT = Path(__file__).resolve().parents[1]
APPLY_SQL = REPO_ROOT / "database" / "migrations" / "001_create_query_persistence.sql"
ROLLBACK_SQL = (
    REPO_ROOT / "database" / "migrations" / "001_rollback_query_persistence.sql"
)


def _make_offline_repo() -> MetadataRepository:
    """Build a fresh in-memory SQLite repository mirroring querymate_meta tables."""
    engine = create_engine(
        "sqlite:///:memory:",
        execution_options={"schema_translate_map": {METADATA_SCHEMA: None}},
    )

    @event.listens_for(engine, "connect")
    def _register_sqlite_helpers(dbapi_conn, _connection_record):
        dbapi_conn.create_function("gen_random_uuid", 0, lambda: str(uuid4()))

    # Strip PostgreSQL-only ::jsonb casts solely for SQLite DDL emulation.
    saved_defaults: list[tuple[object, object]] = []
    for table in MetadataBase.metadata.tables.values():
        for col in table.columns:
            if col.server_default is not None:
                arg_text = str(getattr(col.server_default, "arg", ""))
                if "::jsonb" in arg_text or "gen_random_uuid" in arg_text:
                    saved_defaults.append((col, col.server_default))
                    col.server_default = None
    try:
        with engine.connect() as conn:
            MetadataBase.metadata.create_all(conn)
            conn.commit()
    finally:
        for col, original in saved_defaults:
            col.server_default = original

    factory = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )
    return MetadataRepository(factory)


# ---------------------------------------------------------------------------
# Configuration & engine separation tests
# ---------------------------------------------------------------------------


def test_metadata_config_missing_does_not_fallback_to_business_url():
    settings = Settings(
        _env_file=None,
        DATABASE_URL="postgresql+psycopg://querymate_app:biz_pw@localhost:5432/querymate_db",
        METADATA_DATABASE_URL=None,
    )
    assert is_metadata_database_configured(settings) is False
    with pytest.raises(MetadataDatabaseConfigError, match="METADATA_DATABASE_URL"):
        settings.get_validated_metadata_database_url()
    with pytest.raises(MetadataDatabaseUnavailableError):
        create_metadata_engine(settings)
    # Business URL stays valid and independent.
    assert settings.get_validated_database_url().username == "querymate_app"


def test_metadata_config_rejects_business_role_public_schema_and_invalid_urls():
    with pytest.raises(MetadataDatabaseConfigError, match="invalid format"):
        Settings(
            _env_file=None,
            METADATA_DATABASE_URL="://bad-secret-pw",
        ).get_validated_metadata_database_url()

    with pytest.raises(MetadataDatabaseConfigError, match="postgresql\\+psycopg"):
        Settings(
            _env_file=None,
            METADATA_DATABASE_URL="postgresql://querymate_meta_app:pw@localhost:5432/querymate_db",
        ).get_validated_metadata_database_url()

    with pytest.raises(MetadataDatabaseConfigError, match="querymate_app"):
        Settings(
            _env_file=None,
            METADATA_DATABASE_URL="postgresql+psycopg://querymate_app:pw@localhost:5432/querymate_db",
        ).get_validated_metadata_database_url()

    with pytest.raises(MetadataDatabaseConfigError, match="querymate_app"):
        Settings(
            _env_file=None,
            METADATA_DATABASE_URL="postgresql+psycopg://querymate_app.projref:pw@aws.pooler:5432/postgres",
        ).get_validated_metadata_database_url()

    with pytest.raises(ValidationError, match="public"):
        Settings(_env_file=None, metadata_schema="public")


def test_metadata_engine_rejects_same_role_and_scrubs_credentials():
    secret = "SuperSecretMetaPw123!"
    same_role = Settings(
        _env_file=None,
        DATABASE_URL=f"postgresql+psycopg://shared_role:{secret}@localhost:5432/querymate_db",
        METADATA_DATABASE_URL=f"postgresql+psycopg://shared_role:{secret}@localhost:5432/querymate_db",
    )
    with pytest.raises(MetadataDatabaseUnavailableError) as exc_info:
        create_metadata_engine(same_role)
    assert secret not in str(exc_info.value)

    valid = Settings(
        _env_file=None,
        DATABASE_URL="postgresql+psycopg://querymate_app:biz_pw@localhost:5432/querymate_db",
        METADATA_DATABASE_URL=f"postgresql+psycopg://querymate_meta_app:{secret}@localhost:5432/querymate_db",
    )
    safe_target = valid.get_safe_metadata_database_target()
    assert secret not in safe_target
    assert "querymate_meta_app@localhost:5432/querymate_db" in safe_target

    meta_engine = create_metadata_engine(valid)
    try:
        assert meta_engine.url.username == "querymate_meta_app"
        assert meta_engine.pool.size() == valid.metadata_db_pool_size
    finally:
        meta_engine.dispose()
        dispose_metadata_engine()


# ---------------------------------------------------------------------------
# Model & DTO tests
# ---------------------------------------------------------------------------


def test_metadata_models_isolated_schema_and_strict_dtos():
    assert MetadataBase.metadata.schema == METADATA_SCHEMA
    assert {t.schema for t in MetadataBase.metadata.tables.values()} == {METADATA_SCHEMA}
    assert set(MetadataBase.metadata.tables.keys()) == {
        f"{METADATA_SCHEMA}.schema_migrations",
        f"{METADATA_SCHEMA}.query_history",
        f"{METADATA_SCHEMA}.saved_queries",
    }

    # Reject unknown / sensitive fields such as rows inside PersistedQuerySettings.
    with pytest.raises(ValidationError):
        PersistedQuerySettings(rows=[["secret"]])  # type: ignore[call-arg]

    compact = PersistedQuerySettings(
        max_rows=50,
        timeout_ms=4000,
        include_explanation=False,
        additional_masked_columns=("tax_id", "tax_id", "ssn"),
    ).to_compact_dict()
    assert compact == {
        "max_rows": 50,
        "timeout_ms": 4000,
        "include_explanation": False,
        "additional_masked_columns": ["tax_id", "ssn"],
    }

    # Reject invalid status / negative count / control chars.
    with pytest.raises(ValidationError):
        QueryHistoryCreate(
            request_id="req_1",
            question="Show revenue",
            status="invalid_status",  # type: ignore[arg-type]
        )
    with pytest.raises(ValidationError):
        QueryHistoryCreate(
            request_id="req_1",
            question="Show revenue",
            status=QueryHistoryStatus.SUCCEEDED,
            row_count=-1,
        )
    with pytest.raises(ValidationError):
        SavedQueryCreate(name="Bad\x00Name", question="Show revenue")

    # Cursor round-trip and malformed rejection.
    now = datetime.now(timezone.utc)
    uid = uuid4()
    token = encode_pagination_cursor(now, uid)
    decoded_ts, decoded_id = decode_pagination_cursor(token)
    assert decoded_ts == now
    assert decoded_id == uid
    with pytest.raises(ValueError):
        decode_pagination_cursor("not-a-valid-cursor!!!")


# ---------------------------------------------------------------------------
# Repository & service tests
# ---------------------------------------------------------------------------


def test_query_history_crud_pagination_filter_search_and_isolation():
    repo = _make_offline_repo()

    e1 = repo.create_query_history(
        owner_id=DEMO_WORKSPACE_OWNER_ID,
        payload=QueryHistoryCreate(
            request_id="req_1",
            question="Show 100% revenue_share customers",
            business_context="Exclude cancelled",
            schema_name="public",
            query_settings=PersistedQuerySettings(max_rows=10),
            database_name="querymate_db",
            generated_sql="SELECT customer_id FROM customers LIMIT 10",
            status=QueryHistoryStatus.SUCCEEDED,
            row_count=10,
            truncated=False,
            execution_duration_ms=25,
            referenced_tables=("customers",),
            masked_columns=("email",),
            warnings=(),
        ),
    )
    e2 = repo.create_query_history(
        owner_id=DEMO_WORKSPACE_OWNER_ID,
        payload=QueryHistoryCreate(
            request_id="req_2",
            question="Delete all rows",
            status=QueryHistoryStatus.UNSUPPORTED,
        ),
    )
    e3 = repo.create_query_history(
        owner_id=DEMO_WORKSPACE_OWNER_ID,
        payload=QueryHistoryCreate(
            request_id="req_3",
            question="Find orders from 1999",
            status=QueryHistoryStatus.EMPTY,
            row_count=0,
            truncated=False,
            execution_duration_ms=11,
        ),
    )
    other = repo.create_query_history(
        owner_id="other_workspace",
        payload=QueryHistoryCreate(
            request_id="req_1",
            question="Other workspace question",
            status=QueryHistoryStatus.SUCCEEDED,
        ),
    )

    # Duplicate request_id within same workspace rejected.
    with pytest.raises(DuplicateHistoryRequestError):
        repo.create_query_history(
            owner_id=DEMO_WORKSPACE_OWNER_ID,
            payload=QueryHistoryCreate(
                request_id="req_1",
                question="Duplicate request",
                status=QueryHistoryStatus.FAILED,
                error_code="EXECUTION_FAILED",
            ),
        )

    # Isolation: cannot read or delete other workspace's record.
    assert repo.get_query_history(owner_id=DEMO_WORKSPACE_OWNER_ID, history_id=other.id) is None
    assert repo.delete_query_history(owner_id=DEMO_WORKSPACE_OWNER_ID, history_id=other.id) is False

    # Cursor pagination across 3 items with limit=2.
    page1 = repo.list_query_history(owner_id=DEMO_WORKSPACE_OWNER_ID, limit=2)
    assert [i.id for i in page1.items] == [e3.id, e2.id]
    assert page1.has_more is True
    assert page1.next_cursor is not None

    page2 = repo.list_query_history(
        owner_id=DEMO_WORKSPACE_OWNER_ID,
        limit=2,
        cursor=page1.next_cursor,
    )
    assert [i.id for i in page2.items] == [e1.id]
    assert page2.has_more is False
    assert page2.next_cursor is None

    # Status filter.
    filtered = repo.list_query_history(
        owner_id=DEMO_WORKSPACE_OWNER_ID,
        status=QueryHistoryStatus.UNSUPPORTED,
    )
    assert [i.id for i in filtered.items] == [e2.id]

    # Escaped wildcard ILIKE search matches literal 100% revenue_share.
    assert escape_like_pattern("100%_\\x") == "100\\%\\_\\\\x"
    searched = repo.list_query_history(
        owner_id=DEMO_WORKSPACE_OWNER_ID,
        search="100% revenue_share",
    )
    assert [i.id for i in searched.items] == [e1.id]
    no_wildcard_match = repo.list_query_history(
        owner_id=DEMO_WORKSPACE_OWNER_ID,
        search="%",
    )
    assert [i.id for i in no_wildcard_match.items] == [e1.id]

    # Individual and bulk delete stay scoped to owner.
    assert repo.delete_query_history(owner_id=DEMO_WORKSPACE_OWNER_ID, history_id=e2.id) is True
    assert repo.delete_all_query_history(owner_id=DEMO_WORKSPACE_OWNER_ID) == 2
    assert repo.get_query_history(owner_id="other_workspace", history_id=other.id) is not None


def test_saved_queries_crud_uniqueness_concurrency_and_service_pinning():
    repo = _make_offline_repo()
    service = MetadataPersistenceService(repository=repo)
    assert service.owner_id == DEMO_WORKSPACE_OWNER_ID

    created = service.create_saved_query(
        SavedQueryCreate(
            name="Top Customers",
            description="Revenue leaderboard",
            question="Show top 5 customers by revenue",
            business_context="Exclude cancelled orders",
            schema_name="public",
            query_settings=PersistedQuerySettings(max_rows=5),
        )
    )
    assert created.owner_id == DEMO_WORKSPACE_OWNER_ID
    assert created.version == 1

    # Case-insensitive unique name per workspace.
    with pytest.raises(DuplicateSavedQueryNameError):
        service.create_saved_query(
            SavedQueryCreate(
                name="top customers",
                question="Another question",
            )
        )

    # Same name allowed in another workspace (isolation proof).
    other = repo.create_saved_query(
        owner_id="other_workspace",
        payload=SavedQueryCreate(
            name="Top Customers",
            question="Other workspace question",
        ),
    )
    assert service.get_saved_query(other.id) is None

    # Optimistic concurrency update succeeds with matching version.
    updated = service.update_saved_query(
        created.id,
        SavedQueryUpdate(
            expected_version=1,
            name="Top 5 Customers",
            clear_description=True,
        ),
    )
    assert updated.version == 2
    assert updated.name == "Top 5 Customers"
    assert updated.description is None

    # Stale expected_version fails cleanly with SavedQueryVersionConflictError.
    with pytest.raises(SavedQueryVersionConflictError):
        service.update_saved_query(
            created.id,
            SavedQueryUpdate(expected_version=1, name="Stale Edit"),
        )

    # Non-existent or cross-workspace update raises MetadataRecordNotFoundError.
    with pytest.raises(MetadataRecordNotFoundError):
        service.update_saved_query(
            other.id,
            SavedQueryUpdate(expected_version=1, name="Cross-tenant Edit"),
        )

    # Rename conflict with another entry in same workspace.
    second = service.create_saved_query(
        SavedQueryCreate(name="Monthly Sales", question="Show monthly sales")
    )
    with pytest.raises(DuplicateSavedQueryNameError):
        service.update_saved_query(
            second.id,
            SavedQueryUpdate(expected_version=1, name="top 5 customers"),
        )

    page = service.list_saved_queries(search="monthly")
    assert [i.id for i in page.items] == [second.id]

    assert service.delete_saved_query(created.id) is True
    assert service.get_saved_query(created.id) is None

    # Unconfigured service fails explicitly instead of falling back to DATABASE_URL.
    unconfigured_svc = MetadataPersistenceService(
        settings=Settings(
            _env_file=None,
            DATABASE_URL="postgresql+psycopg://querymate_app:pw@localhost:5432/querymate_db",
            METADATA_DATABASE_URL=None,
        )
    )
    with pytest.raises(MetadataDatabaseUnavailableError):
        unconfigured_svc.list_history()


# ---------------------------------------------------------------------------
# Migration SQL & CLI safety checks (offline)
# ---------------------------------------------------------------------------


def test_migration_sql_files_and_cli_safety_guards(monkeypatch):
    apply_sql = APPLY_SQL.read_text(encoding="utf-8")
    rollback_sql = ROLLBACK_SQL.read_text(encoding="utf-8")
    apply_exec_sql = "\n".join(
        line for line in apply_sql.splitlines() if not line.lstrip().startswith("--")
    )
    rollback_exec_sql = "\n".join(
        line for line in rollback_sql.splitlines() if not line.lstrip().startswith("--")
    )

    # Transaction wrappers & zero destructive CASCADE in executable SQL.
    assert "BEGIN;" in apply_exec_sql and "COMMIT;" in apply_exec_sql
    assert "BEGIN;" in rollback_exec_sql and "COMMIT;" in rollback_exec_sql
    assert "DROP SCHEMA" not in apply_exec_sql.upper()
    assert "CASCADE" not in rollback_exec_sql.upper()

    # Exact tables & isolation guarantees.
    assert "querymate_meta.schema_migrations" in apply_sql
    assert "querymate_meta.query_history" in apply_sql
    assert "querymate_meta.saved_queries" in apply_sql
    assert "uq_saved_queries_owner_lower_name" in apply_sql
    assert "REVOKE ALL ON SCHEMA querymate_meta FROM PUBLIC" in apply_sql
    assert "REVOKE CREATE ON SCHEMA querymate_meta FROM querymate_meta_app" in apply_sql
    assert "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE querymate_meta.query_history TO querymate_meta_app" in apply_sql
    assert "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE querymate_meta.saved_queries TO querymate_meta_app" in apply_sql
    assert "GRANT SELECT ON TABLE querymate_meta.schema_migrations TO querymate_meta_app" in apply_sql
    # Never grants write access to querymate_app or touches public business rows.
    assert "TO querymate_app" not in apply_sql
    assert "ALTER TABLE public." not in apply_sql
    assert "INSERT INTO public." not in apply_sql
    assert "DROP TABLE IF EXISTS public." not in rollback_sql
    # Preserves existing roles (ALTER ROLE runs only inside IF NOT FOUND branch).
    assert apply_sql.index("IF NOT FOUND THEN") < apply_sql.index("ALTER ROLE %I SET lock_timeout")
    assert apply_sql.index("ALTER ROLE %I SET search_path") < apply_sql.index("ELSE")
    # Records migration version only at the very end.
    assert apply_sql.index("INSERT INTO querymate_meta.schema_migrations") > apply_sql.index(
        "ENABLE ROW LEVEL SECURITY"
    )

    # CLI refuses missing URL, runtime roles, and unconfirmed rollback.
    monkeypatch.delenv("METADATA_ADMIN_DATABASE_URL", raising=False)
    assert mig_cli.main(["--status"]) == 2
    assert mig_cli.main(["--rollback"]) == 2

    with pytest.raises(ValueError, match="querymate_app"):
        mig_cli._normalize_libpq_url(
            "postgresql+psycopg://querymate_app:pw@localhost:5432/querymate_db"
        )
    with pytest.raises(ValueError, match="querymate_meta_app"):
        mig_cli._normalize_libpq_url(
            "postgresql+psycopg://querymate_meta_app:pw@localhost:5432/querymate_db"
        )
    stripped = mig_cli._strip_outer_tx_statements(apply_sql)
    assert "format('%I'" in stripped or "CREATE ROLE %I" in stripped
    assert "BEGIN;" not in stripped
