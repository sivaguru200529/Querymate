"""Comprehensive offline unit tests for M14 Stage 3.5.2 FastAPI persistence APIs.

Uses FastAPI TestClient with dependency overrides backed by an isolated
in-memory SQLite SQLAlchemy repository (zero live PostgreSQL writes and zero
billable Gemini API calls).
"""

from datetime import datetime, timezone
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.api.dependencies import (
    get_metadata_persistence_service,
    get_nl2sql_service,
    get_query_executor,
    get_result_explainer,
    get_schema_introspector,
    get_sql_validator,
)
from backend.config import Settings
from backend.main import create_app
from backend.metadata_database import MetadataDatabaseUnavailableError
from backend.models.metadata import (
    DEMO_WORKSPACE_OWNER_ID,
    METADATA_SCHEMA,
    MetadataBase,
    PersistedQuerySettings,
    QueryHistoryCreate,
    QueryHistoryStatus,
    SavedQueryCreate,
)
from backend.models.nl2sql import NL2SQLResponse
from backend.models.query_execution import (
    QueryColumnMetadata,
    QueryExecutionErrorCode,
    QueryExecutionErrorInfo,
    QueryExecutionMetadata,
    QueryExecutionResult,
    QueryExecutionStatus,
    ResultExplanation,
    ResultExplanationStatus,
)
from backend.models.schema import ColumnMetadata, DatabaseSchema, TableMetadata
from backend.models.sql_validation import (
    SQLValidationIssue,
    SQLValidationResult,
    SQLValidationSeverity,
)
from backend.repositories import MetadataRepository
from backend.services.metadata_persistence import MetadataPersistenceService


def _make_offline_repo() -> MetadataRepository:
    engine = create_engine(
        "sqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
        execution_options={"schema_translate_map": {METADATA_SCHEMA: None}},
    )

    @event.listens_for(engine, "connect")
    def _register_uuid(dbapi_conn, _record):
        dbapi_conn.create_function("gen_random_uuid", 0, lambda: str(uuid4()))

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


def _make_test_app(
    repo: MetadataRepository | None = None,
    *,
    access_token: str | None = None,
    metadata_url: str | None = None,
):
    settings = Settings(
        _env_file=None,
        API_ACCESS_TOKEN=access_token,
        METADATA_DATABASE_URL=metadata_url,
    )
    app = create_app(settings=settings)
    if repo is not None:
        svc = MetadataPersistenceService(repository=repo, settings=settings)
        app.dependency_overrides[get_metadata_persistence_service] = lambda: svc
    return app


def _sample_schema() -> DatabaseSchema:
    return DatabaseSchema(
        database_name="querymate_db",
        schema_name="public",
        dialect="postgresql",
        tables={
            "customers": TableMetadata(
                schema_name="public",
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
            )
        },
        introspected_at=datetime.now(timezone.utc),
    )


# ---------------------------------------------------------------------------
# Query History API tests
# ---------------------------------------------------------------------------


def test_query_history_list_filter_search_pagination_get_delete_and_bulk():
    repo = _make_offline_repo()
    app = _make_test_app(repo)

    with TestClient(app) as client:
        # Empty listing
        res = client.get("/api/v1/query-history")
        assert res.status_code == 200
        assert res.json() == {
            "items": [],
            "next_cursor": None,
            "has_more": False,
            "limit": 20,
        }

        h1 = repo.create_query_history(
            owner_id=DEMO_WORKSPACE_OWNER_ID,
            payload=QueryHistoryCreate(
                request_id="req_h1",
                question="Show 100% revenue_share",
                status=QueryHistoryStatus.SUCCEEDED,
                generated_sql="SELECT customer_id FROM customers",
                row_count=5,
                truncated=False,
                execution_duration_ms=14,
                referenced_tables=("customers",),
                masked_columns=("email",),
            ),
        )
        h2 = repo.create_query_history(
            owner_id=DEMO_WORKSPACE_OWNER_ID,
            payload=QueryHistoryCreate(
                request_id="req_h2",
                question="Delete old records",
                status=QueryHistoryStatus.UNSUPPORTED,
            ),
        )
        h3 = repo.create_query_history(
            owner_id=DEMO_WORKSPACE_OWNER_ID,
            payload=QueryHistoryCreate(
                request_id="req_h3",
                question="Find empty orders",
                status=QueryHistoryStatus.EMPTY,
                row_count=0,
            ),
        )
        other = repo.create_query_history(
            owner_id="other_workspace",
            payload=QueryHistoryCreate(
                request_id="req_other",
                question="Secret other workspace query",
                status=QueryHistoryStatus.SUCCEEDED,
            ),
        )

        # Pagination newest-first
        p1 = client.get("/api/v1/query-history?limit=2")
        assert p1.status_code == 200
        body1 = p1.json()
        assert [i["id"] for i in body1["items"]] == [str(h3.id), str(h2.id)]
        assert body1["has_more"] is True
        assert body1["next_cursor"] is not None
        # Internal owner_id and generated_sql never exposed in list responses
        assert "owner_id" not in body1["items"][0]
        for item in body1["items"]:
            assert "generated_sql" not in item
            assert "sql" not in item

        p2 = client.get(f"/api/v1/query-history?limit=2&cursor={body1['next_cursor']}")
        assert p2.status_code == 200
        body2 = p2.json()
        assert [i["id"] for i in body2["items"]] == [str(h1.id)]
        assert body2["has_more"] is False
        assert "generated_sql" not in body2["items"][0]
        assert "SELECT customer_id" not in str(body2["items"][0])

        # Invalid cursor -> 422
        bad_cur = client.get("/api/v1/query-history?cursor=not-a-valid-cursor!!!")
        assert bad_cur.status_code == 422
        assert bad_cur.json()["error"]["code"] == "INVALID_REQUEST"

        # Status filter & escaped search
        filt = client.get("/api/v1/query-history?status=unsupported")
        assert filt.status_code == 200
        assert [i["id"] for i in filt.json()["items"]] == [str(h2.id)]

        srch = client.get("/api/v1/query-history?search=100%25%20revenue_share")
        assert srch.status_code == 200
        assert [i["id"] for i in srch.json()["items"]] == [str(h1.id)]

        # Retrieve existing detail (includes display-only SQL) / missing / invalid UUID / cross-workspace
        detail_res = client.get(f"/api/v1/query-history/{h1.id}")
        assert detail_res.status_code == 200
        assert detail_res.json()["generated_sql"] == "SELECT customer_id FROM customers"
        assert "owner_id" not in detail_res.json()
        assert client.get(f"/api/v1/query-history/{uuid4()}").status_code == 404
        assert client.get("/api/v1/query-history/not-a-uuid").status_code == 422
        cross_get = client.get(f"/api/v1/query-history/{other.id}")
        assert cross_get.status_code == 404
        assert cross_get.json()["error"]["code"] == "NOT_FOUND"

        # Delete cross-workspace -> 404; delete existing -> 200
        assert client.delete(f"/api/v1/query-history/{other.id}").status_code == 404
        del_one = client.delete(f"/api/v1/query-history/{h2.id}")
        assert del_one.status_code == 200
        assert del_one.json() == {"deleted": True, "id": str(h2.id)}
        assert client.get(f"/api/v1/query-history/{h2.id}").status_code == 404

        # Bulk delete without confirmation -> 422, nothing deleted
        no_confirm = client.delete("/api/v1/query-history")
        assert no_confirm.status_code == 422
        assert len(client.get("/api/v1/query-history").json()["items"]) == 2

        # Bulk delete with confirm=true -> exact count, other workspace intact
        bulk = client.delete("/api/v1/query-history?confirm=true")
        assert bulk.status_code == 200
        assert bulk.json() == {"deleted_count": 2}
        assert repo.get_query_history(owner_id="other_workspace", history_id=other.id) is not None


# ---------------------------------------------------------------------------
# Saved Queries API tests
# ---------------------------------------------------------------------------


def test_saved_queries_crud_validation_conflicts_concurrency_and_isolation():
    repo = _make_offline_repo()
    app = _make_test_app(repo)

    with TestClient(app) as client:
        # Reject client-supplied owner_id, generated_sql, and unexpected fields
        for bad_payload in [
            {"name": "X", "question": "Show data", "owner_id": "other_workspace"},
            {"name": "X", "question": "Show data", "generated_sql": "SELECT 1"},
            {"name": "X", "question": "Show data", "sql": "SELECT 1"},
            {"name": "X", "question": "Show data", "extra_field": True},
        ]:
            assert client.post("/api/v1/saved-queries", json=bad_payload).status_code == 422

        # Create
        created = client.post(
            "/api/v1/saved-queries",
            json={
                "name": "Top Customers",
                "description": "Revenue leaderboard",
                "question": "Show top 5 customers",
                "business_context": "Exclude cancelled orders",
                "schema_name": "public",
                "max_rows": 5,
                "timeout_ms": 4000,
                "include_explanation": True,
            },
        )
        assert created.status_code == 201
        c_body = created.json()
        sq_id = c_body["id"]
        assert c_body["version"] == 1
        assert c_body["max_rows"] == 5
        assert c_body["timeout_ms"] == 4000
        assert "owner_id" not in c_body

        # Duplicate case-insensitive name -> 409
        dup = client.post(
            "/api/v1/saved-queries",
            json={"name": "top customers", "question": "Another question"},
        )
        assert dup.status_code == 409
        assert dup.json()["error"]["code"] == "CONFLICT"

        # Same name in another workspace allowed and invisible
        other = repo.create_saved_query(
            owner_id="other_workspace",
            payload=SavedQueryCreate(name="Top Customers", question="Other question"),
        )
        assert client.get(f"/api/v1/saved-queries/{other.id}").status_code == 404
        assert (
            client.patch(
                f"/api/v1/saved-queries/{other.id}",
                json={"expected_version": 1, "name": "Hijack"},
            ).status_code
            == 404
        )
        assert client.delete(f"/api/v1/saved-queries/{other.id}").status_code == 404

        # List + search
        listed = client.get("/api/v1/saved-queries?search=revenue")
        assert listed.status_code == 200
        assert [i["id"] for i in listed.json()["items"]] == [sq_id]

        # Partial update (rename only preserves settings)
        u1 = client.patch(
            f"/api/v1/saved-queries/{sq_id}",
            json={"expected_version": 1, "name": "Top 5 Customers"},
        )
        assert u1.status_code == 200
        assert u1.json()["version"] == 2
        assert u1.json()["name"] == "Top 5 Customers"
        assert u1.json()["max_rows"] == 5
        assert u1.json()["timeout_ms"] == 4000

        # Settings-only partial update merges without dropping timeout_ms
        u2 = client.patch(
            f"/api/v1/saved-queries/{sq_id}",
            json={"expected_version": 2, "max_rows": 25},
        )
        assert u2.status_code == 200
        assert u2.json()["version"] == 3
        assert u2.json()["max_rows"] == 25
        assert u2.json()["timeout_ms"] == 4000

        # Reject stale version -> 409
        stale = client.patch(
            f"/api/v1/saved-queries/{sq_id}",
            json={"expected_version": 1, "name": "Stale edit"},
        )
        assert stale.status_code == 409
        assert stale.json()["error"]["code"] == "CONFLICT"

        # Reject owner_id / generated_sql on PATCH -> 422
        assert (
            client.patch(
                f"/api/v1/saved-queries/{sq_id}",
                json={"expected_version": 3, "owner_id": "other_workspace"},
            ).status_code
            == 422
        )
        assert (
            client.patch(
                f"/api/v1/saved-queries/{sq_id}",
                json={"expected_version": 3, "generated_sql": "SELECT 1"},
            ).status_code
            == 422
        )

        # Delete
        deleted = client.delete(f"/api/v1/saved-queries/{sq_id}")
        assert deleted.status_code == 200
        assert deleted.json() == {"deleted": True, "id": sq_id}
        assert client.get(f"/api/v1/saved-queries/{sq_id}").status_code == 404


# ---------------------------------------------------------------------------
# Security, auth gate, outage behavior & best-effort capture in POST /api/v1/query
# ---------------------------------------------------------------------------


def test_auth_gate_and_metadata_db_unavailable_return_safe_errors():
    token = "TestBearerToken-1234567890"
    app = _make_test_app(repo=None, access_token=token, metadata_url=None)

    with TestClient(app) as client:
        # Protected by shared Bearer token gate (list, detail, and saved queries)
        assert client.get("/api/v1/query-history").status_code == 401
        assert client.get(f"/api/v1/query-history/{uuid4()}").status_code == 401
        assert client.get("/api/v1/saved-queries").status_code == 401

        headers = {"Authorization": f"Bearer {token}"}
        res_h = client.get("/api/v1/query-history", headers=headers)
        assert res_h.status_code == 503
        assert res_h.json()["error"]["code"] == "METADATA_DB_UNAVAILABLE"
        assert token not in res_h.text
        assert res_h.headers.get("X-Request-ID")

        res_s = client.post(
            "/api/v1/saved-queries",
            headers=headers,
            json={"name": "Sample", "question": "Show customers"},
        )
        assert res_s.status_code == 503
        assert res_s.json()["error"]["code"] == "METADATA_DB_UNAVAILABLE"


def test_query_endpoint_best_effort_history_capture_and_outage_resilience():
    repo = _make_offline_repo()
    app = _make_test_app(repo)
    schema = _sample_schema()

    class _FakeIntrospector:
        def introspect(self, schema_name=None, force_refresh=False):
            return schema

    class _FakeNL2SQL:
        def __init__(self, mode="ok"):
            self.mode = mode

        def generate_sql(self, req):
            if self.mode == "unsupported":
                return NL2SQLResponse(
                    status="unsupported",
                    question=req.question,
                    generated_sql=None,
                    explanation="Not supported.",
                    database_name="querymate_db",
                    schema_name="public",
                    model="fake",
                )
            return NL2SQLResponse(
                status="generated",
                question=req.question,
                generated_sql="SELECT customer_id, email FROM customers LIMIT 1",
                explanation="Fetches one customer.",
                referenced_tables=("customers",),
                database_name="querymate_db",
                schema_name="public",
                model="fake",
            )

    class _FakeValidator:
        def __init__(self, valid=True):
            self.valid = valid

        def validate_nl2sql_response(self, resp, _schema):
            if not self.valid:
                return SQLValidationResult(
                    original_sql="DROP TABLE customers",
                    normalized_sql=None,
                    is_valid=False,
                    is_read_only_ast=False,
                    is_schema_validated=False,
                    schema_name="public",
                    issues=(
                        SQLValidationIssue(
                            code="WRITE_OPERATION_FORBIDDEN",
                            severity=SQLValidationSeverity.ERROR,
                            message="Only SELECT statements are allowed.",
                        ),
                    ),
                )
            return SQLValidationResult(
                original_sql=resp.generated_sql,
                normalized_sql=resp.generated_sql,
                is_valid=True,
                is_read_only_ast=True,
                is_schema_validated=True,
                statement_type="SELECT",
                schema_name="public",
                referenced_tables=("customers",),
            )

    class _FakeExecutor:
        def __init__(self, timed_out=False):
            self.timed_out = timed_out

        def execute(self, req):
            if self.timed_out:
                return QueryExecutionResult(
                    status=QueryExecutionStatus.TIMED_OUT,
                    request_id=req.request_id,
                    executed_sql=req.validation_result.normalized_sql,
                    error=QueryExecutionErrorInfo(
                        code=QueryExecutionErrorCode.QUERY_TIMEOUT,
                        message="Timed out.",
                    ),
                )
            return QueryExecutionResult(
                status=QueryExecutionStatus.SUCCEEDED,
                request_id=req.request_id,
                executed_sql=req.validation_result.normalized_sql,
                columns=(
                    QueryColumnMetadata(name="customer_id", data_type="integer"),
                    QueryColumnMetadata(name="email", data_type="varchar"),
                ),
                rows=((1, "private.person@example.com"),),
                metadata=QueryExecutionMetadata(
                    request_id=req.request_id,
                    database_name="querymate_db",
                    schema_name="public",
                    row_count=1,
                    truncated=False,
                    max_rows=10,
                    timeout_ms=5000,
                    duration_ms=12.6,
                    read_only_enforced=True,
                ),
            )

    class _FakeExplainer:
        def explain(self, question, result, additional_masked_columns=None):
            return ResultExplanation(
                status=ResultExplanationStatus.EXPLAINED,
                request_id=result.request_id,
                summary="Returned 1 customer.",
                rows_provided_to_llm=1,
                was_truncated_for_llm=False,
                masked_columns=("email",),
                model="fake",
            )

    app.dependency_overrides[get_schema_introspector] = lambda: _FakeIntrospector()
    app.dependency_overrides[get_result_explainer] = lambda: _FakeExplainer()

    with TestClient(app) as client:
        # 1. Succeeded query captured without rows or unmasked PII
        app.dependency_overrides[get_nl2sql_service] = lambda: _FakeNL2SQL("ok")
        app.dependency_overrides[get_sql_validator] = lambda: _FakeValidator(True)
        app.dependency_overrides[get_query_executor] = lambda: _FakeExecutor(False)
        r_ok = client.post(
            "/api/v1/query",
            headers={"X-Request-ID": "cap_ok_1"},
            json={"question": "Show one customer email", "max_rows": 10},
        )
        assert r_ok.status_code == 200
        assert r_ok.json()["execution"]["rows"] == [[1, "[REDACTED]"]]

        # Duplicate request_id does not fail the query or duplicate the record
        r_dup = client.post(
            "/api/v1/query",
            headers={"X-Request-ID": "cap_ok_1"},
            json={"question": "Show one customer email", "max_rows": 10},
        )
        assert r_dup.status_code == 200

        # 2. Unsupported query captured with generated_sql=None
        app.dependency_overrides[get_nl2sql_service] = lambda: _FakeNL2SQL("unsupported")
        assert (
            client.post(
                "/api/v1/query",
                headers={"X-Request-ID": "cap_unsup_1"},
                json={"question": "Delete customers"},
            ).status_code
            == 200
        )

        # 3. Validation failed captured with generated_sql=None (never stores rejected SQL)
        app.dependency_overrides[get_nl2sql_service] = lambda: _FakeNL2SQL("ok")
        app.dependency_overrides[get_sql_validator] = lambda: _FakeValidator(False)
        assert (
            client.post(
                "/api/v1/query",
                headers={"X-Request-ID": "cap_val_1"},
                json={"question": "Drop customers table"},
            ).status_code
            == 422
        )

        # 4. Timed-out execution captured cleanly
        app.dependency_overrides[get_sql_validator] = lambda: _FakeValidator(True)
        app.dependency_overrides[get_query_executor] = lambda: _FakeExecutor(True)
        assert (
            client.post(
                "/api/v1/query",
                headers={"X-Request-ID": "cap_to_1"},
                json={"question": "Slow query"},
            ).status_code
            == 504
        )

        hist = client.get("/api/v1/query-history").json()["items"]
        by_req = {item["request_id"]: item for item in hist}
        assert len(hist) == 4
        assert by_req["cap_ok_1"]["status"] == "succeeded"
        assert by_req["cap_ok_1"]["execution_duration_ms"] == 13
        assert by_req["cap_ok_1"]["masked_columns"] == ["email"]
        assert "private.person@example.com" not in str(by_req["cap_ok_1"])
        assert "rows" not in by_req["cap_ok_1"]
        for item in hist:
            assert "generated_sql" not in item
            assert "sql" not in item
        assert "SELECT customer_id" not in str(by_req["cap_ok_1"])
        assert by_req["cap_unsup_1"]["status"] == "unsupported"
        assert by_req["cap_val_1"]["status"] == "validation_failed"
        assert by_req["cap_val_1"]["error_code"] == "SQL_VALIDATION_FAILED"
        assert by_req["cap_to_1"]["status"] == "timed_out"
        assert by_req["cap_to_1"]["error_code"] == "QUERY_TIMEOUT"

        # Verify SQL visibility strictly via detail endpoint
        ok_detail = client.get(f"/api/v1/query-history/{by_req['cap_ok_1']['id']}").json()
        unsup_detail = client.get(f"/api/v1/query-history/{by_req['cap_unsup_1']['id']}").json()
        val_detail = client.get(f"/api/v1/query-history/{by_req['cap_val_1']['id']}").json()
        assert ok_detail["generated_sql"] == "SELECT customer_id, email FROM customers LIMIT 1"
        assert unsup_detail["generated_sql"] is None
        assert val_detail["generated_sql"] is None

        # 5. Metadata DB outage does NOT break an otherwise successful query
        class _BrokenMetaService:
            def record_query_history(self, _entry):
                raise MetadataDatabaseUnavailableError("metadata down")

        app.dependency_overrides[get_metadata_persistence_service] = lambda: _BrokenMetaService()
        app.dependency_overrides[get_query_executor] = lambda: _FakeExecutor(False)
        r_resilient = client.post(
            "/api/v1/query",
            headers={"X-Request-ID": "cap_outage_1"},
            json={"question": "Show one customer email"},
        )
        assert r_resilient.status_code == 200
        assert r_resilient.json()["status"] == "succeeded"


def test_openapi_registers_all_persistence_endpoints():
    app = _make_test_app()
    schema = app.openapi()
    paths = schema["paths"]

    expected = {
        "/api/v1/query-history": {"get", "delete"},
        "/api/v1/query-history/{history_id}": {"get", "delete"},
        "/api/v1/saved-queries": {"get", "post"},
        "/api/v1/saved-queries/{saved_query_id}": {"get", "patch", "delete"},
        "/health/live": {"get"},
        "/health": {"get"},
        "/api/v1/schema": {"get"},
        "/api/v1/query": {"post"},
    }
    for path, methods in expected.items():
        assert path in paths, f"Missing route {path}"
        assert methods.issubset(set(paths[path].keys())), f"Missing methods on {path}"
