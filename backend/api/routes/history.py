"""Persisted query history endpoints for QueryMate (M14 Stage 3.5.2).

All operations are scoped server-side to the shared demo workspace
(``DEMO_WORKSPACE_OWNER_ID = "demo_workspace"``). Browser clients can never
supply or override ``owner_id``. Stored history contains metadata and
display-only SQL — never query result rows or unmasked PII.

Note (shared-workspace privacy limitation): Every holder of the shared demo
authentication token shares the same history workspace until individual user
identity is introduced in a future milestone.
"""

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse

from backend.api.dependencies import get_metadata_persistence_service
from backend.api.errors import build_error_response, resolve_request_id
from backend.models.api import APIErrorCode, ErrorAPIResponse
from backend.models.metadata import QueryHistoryStatus
from backend.models.persistence_api import (
    QueryHistoryBulkDeleteAPIResponse,
    QueryHistoryDeleteAPIResponse,
    QueryHistoryItemAPIResponse,
    QueryHistoryListAPIResponse,
)
from backend.repositories.metadata_repository import MetadataRecordNotFoundError
from backend.services.metadata_persistence import MetadataPersistenceService

router = APIRouter(prefix="/api/v1/query-history", tags=["Query History"])

_MAX_SEARCH_LENGTH = 200


def _validate_optional_search(search: str | None) -> str | None:
    if search is None:
        return None
    for ch in search:
        code = ord(ch)
        if code < 32 or code == 127:
            raise ValueError("search contains disallowed control characters.")
    cleaned = search.strip()
    if not cleaned:
        return None
    if len(cleaned) > _MAX_SEARCH_LENGTH:
        raise ValueError(f"search must not exceed {_MAX_SEARCH_LENGTH} characters.")
    return cleaned


@router.get(
    "",
    response_model=QueryHistoryListAPIResponse,
    responses={
        401: {"model": ErrorAPIResponse, "description": "Authentication required."},
        422: {"model": ErrorAPIResponse, "description": "Invalid pagination or filter parameters."},
        503: {"model": ErrorAPIResponse, "description": "Metadata persistence unavailable."},
    },
    summary="List persisted query history (shared demo workspace)",
    description=(
        "Returns newest-first metadata-only query history summaries using opaque cursor pagination "
        "scoped server-side to the shared demo workspace. Omits generated_sql and never returns result rows; "
        "fetch GET /api/v1/query-history/{history_id} for display-only SQL."
    ),
)
def list_query_history(
    request: Request,
    limit: int = Query(default=20, ge=1, le=100),
    cursor: str | None = Query(default=None, max_length=512),
    status: QueryHistoryStatus | None = Query(default=None),
    search: str | None = Query(default=None, max_length=_MAX_SEARCH_LENGTH),
    metadata_service: MetadataPersistenceService = Depends(
        get_metadata_persistence_service
    ),
) -> QueryHistoryListAPIResponse | JSONResponse:
    request_id = resolve_request_id(request)
    try:
        clean_search = _validate_optional_search(search)
        page = metadata_service.list_history(
            limit=limit,
            cursor=cursor,
            status=status,
            search=clean_search,
        )
    except ValueError as exc:
        return build_error_response(
            422,
            APIErrorCode.INVALID_REQUEST,
            str(exc),
            request_id=request_id,
        )
    return QueryHistoryListAPIResponse.from_page(page, limit=limit)


@router.get(
    "/{history_id}",
    response_model=QueryHistoryItemAPIResponse,
    responses={
        401: {"model": ErrorAPIResponse, "description": "Authentication required."},
        404: {"model": ErrorAPIResponse, "description": "History entry not found."},
        422: {"model": ErrorAPIResponse, "description": "Invalid history UUID."},
        503: {"model": ErrorAPIResponse, "description": "Metadata persistence unavailable."},
    },
    summary="Retrieve one query history record",
    description=(
        "Returns one metadata-only query history entry belonging to the server-controlled "
        "shared demo workspace. Records outside the workspace return 404."
    ),
)
def get_query_history_item(
    history_id: UUID,
    metadata_service: MetadataPersistenceService = Depends(
        get_metadata_persistence_service
    ),
) -> QueryHistoryItemAPIResponse:
    entry = metadata_service.get_history_entry(history_id)
    if entry is None:
        raise MetadataRecordNotFoundError("Query history entry was not found.")
    return QueryHistoryItemAPIResponse.from_entry(entry)


@router.delete(
    "/{history_id}",
    response_model=QueryHistoryDeleteAPIResponse,
    responses={
        401: {"model": ErrorAPIResponse, "description": "Authentication required."},
        404: {"model": ErrorAPIResponse, "description": "History entry not found."},
        422: {"model": ErrorAPIResponse, "description": "Invalid history UUID."},
        503: {"model": ErrorAPIResponse, "description": "Metadata persistence unavailable."},
    },
    summary="Delete one query history record",
    description=(
        "Deletes a single query history entry inside the server-controlled shared demo "
        "workspace. Returns 404 if missing or outside the workspace."
    ),
)
def delete_query_history_item(
    history_id: UUID,
    metadata_service: MetadataPersistenceService = Depends(
        get_metadata_persistence_service
    ),
) -> QueryHistoryDeleteAPIResponse:
    deleted = metadata_service.delete_history_entry(history_id)
    if not deleted:
        raise MetadataRecordNotFoundError("Query history entry was not found.")
    return QueryHistoryDeleteAPIResponse(deleted=True, id=history_id)


@router.delete(
    "",
    response_model=QueryHistoryBulkDeleteAPIResponse,
    responses={
        401: {"model": ErrorAPIResponse, "description": "Authentication required."},
        422: {"model": ErrorAPIResponse, "description": "Explicit confirmation required."},
        503: {"model": ErrorAPIResponse, "description": "Metadata persistence unavailable."},
    },
    summary="Clear all query history for the shared demo workspace",
    description=(
        "Requires explicit query parameter `confirm=true`. Deletes only entries belonging "
        "to the server-controlled shared demo workspace and returns the exact deletion count."
    ),
)
def clear_query_history(
    request: Request,
    confirm: bool = Query(
        default=False,
        description="Must be true to confirm bulk deletion of workspace query history.",
    ),
    metadata_service: MetadataPersistenceService = Depends(
        get_metadata_persistence_service
    ),
) -> QueryHistoryBulkDeleteAPIResponse | JSONResponse:
    if not confirm:
        return build_error_response(
            422,
            APIErrorCode.INVALID_REQUEST,
            "Explicit confirmation (confirm=true) is required to clear query history.",
            request_id=resolve_request_id(request),
        )
    deleted_count = metadata_service.clear_history()
    return QueryHistoryBulkDeleteAPIResponse(deleted_count=deleted_count)
