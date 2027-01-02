"""Persisted saved-query endpoints for QueryMate (M14 Stage 3.5.2).

All operations are scoped server-side to the shared demo workspace
(``DEMO_WORKSPACE_OWNER_ID = "demo_workspace"``). Saved queries store natural-
language request templates only — never executable SQL and never result rows.

Note (shared-workspace privacy limitation): Every holder of the shared demo
authentication token shares the same saved-query workspace until individual
user identity is introduced in a future milestone.
"""

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.responses import JSONResponse

from backend.api.dependencies import get_metadata_persistence_service
from backend.api.errors import build_error_response, resolve_request_id
from backend.models.api import APIErrorCode, ErrorAPIResponse
from backend.models.persistence_api import (
    SavedQueryAPIResponse,
    SavedQueryCreateAPIRequest,
    SavedQueryDeleteAPIResponse,
    SavedQueryListAPIResponse,
    SavedQueryUpdateAPIRequest,
)
from backend.repositories.metadata_repository import MetadataRecordNotFoundError
from backend.services.metadata_persistence import MetadataPersistenceService

router = APIRouter(prefix="/api/v1/saved-queries", tags=["Saved Queries"])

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
    response_model=SavedQueryListAPIResponse,
    responses={
        401: {"model": ErrorAPIResponse, "description": "Authentication required."},
        422: {"model": ErrorAPIResponse, "description": "Invalid pagination or search parameters."},
        503: {"model": ErrorAPIResponse, "description": "Metadata persistence unavailable."},
    },
    summary="List saved queries (shared demo workspace)",
    description=(
        "Returns saved natural-language query templates ordered newest-updated first "
        "with opaque cursor pagination scoped to the shared demo workspace."
    ),
)
def list_saved_queries(
    request: Request,
    limit: int = Query(default=20, ge=1, le=100),
    cursor: str | None = Query(default=None, max_length=512),
    search: str | None = Query(default=None, max_length=_MAX_SEARCH_LENGTH),
    metadata_service: MetadataPersistenceService = Depends(
        get_metadata_persistence_service
    ),
) -> SavedQueryListAPIResponse | JSONResponse:
    request_id = resolve_request_id(request)
    try:
        clean_search = _validate_optional_search(search)
        page = metadata_service.list_saved_queries(
            limit=limit,
            cursor=cursor,
            search=clean_search,
        )
    except ValueError as exc:
        return build_error_response(
            422,
            APIErrorCode.INVALID_REQUEST,
            str(exc),
            request_id=request_id,
        )
    return SavedQueryListAPIResponse.from_page(page, limit=limit)


@router.post(
    "",
    response_model=SavedQueryAPIResponse,
    status_code=status.HTTP_201_CREATED,
    responses={
        401: {"model": ErrorAPIResponse, "description": "Authentication required."},
        409: {"model": ErrorAPIResponse, "description": "Duplicate saved-query name."},
        422: {"model": ErrorAPIResponse, "description": "Invalid saved-query payload."},
        503: {"model": ErrorAPIResponse, "description": "Metadata persistence unavailable."},
    },
    summary="Create a saved query",
    description=(
        "Stores a natural-language query template in the shared demo workspace. "
        "Names are case-insensitively unique per workspace. Never accepts owner_id or SQL."
    ),
)
def create_saved_query(
    payload: SavedQueryCreateAPIRequest,
    metadata_service: MetadataPersistenceService = Depends(
        get_metadata_persistence_service
    ),
) -> SavedQueryAPIResponse:
    entry = metadata_service.create_saved_query(payload.to_domain_create())
    return SavedQueryAPIResponse.from_entry(entry)


@router.get(
    "/{saved_query_id}",
    response_model=SavedQueryAPIResponse,
    responses={
        401: {"model": ErrorAPIResponse, "description": "Authentication required."},
        404: {"model": ErrorAPIResponse, "description": "Saved query not found."},
        422: {"model": ErrorAPIResponse, "description": "Invalid saved-query UUID."},
        503: {"model": ErrorAPIResponse, "description": "Metadata persistence unavailable."},
    },
    summary="Retrieve one saved query",
    description=(
        "Returns a single saved query belonging to the shared demo workspace. "
        "Records outside the workspace return 404."
    ),
)
def get_saved_query(
    saved_query_id: UUID,
    metadata_service: MetadataPersistenceService = Depends(
        get_metadata_persistence_service
    ),
) -> SavedQueryAPIResponse:
    entry = metadata_service.get_saved_query(saved_query_id)
    if entry is None:
        raise MetadataRecordNotFoundError("Saved query was not found.")
    return SavedQueryAPIResponse.from_entry(entry)


@router.patch(
    "/{saved_query_id}",
    response_model=SavedQueryAPIResponse,
    responses={
        401: {"model": ErrorAPIResponse, "description": "Authentication required."},
        404: {"model": ErrorAPIResponse, "description": "Saved query not found."},
        409: {"model": ErrorAPIResponse, "description": "Duplicate name or stale version."},
        422: {"model": ErrorAPIResponse, "description": "Invalid update payload or UUID."},
        503: {"model": ErrorAPIResponse, "description": "Metadata persistence unavailable."},
    },
    summary="Update a saved query (optimistic concurrency)",
    description=(
        "Partially updates a saved query inside the shared demo workspace. Requires "
        "`expected_version`; returns 409 on stale version or case-insensitive name collision."
    ),
)
def update_saved_query(
    saved_query_id: UUID,
    payload: SavedQueryUpdateAPIRequest,
    metadata_service: MetadataPersistenceService = Depends(
        get_metadata_persistence_service
    ),
) -> SavedQueryAPIResponse:
    existing_settings = None
    if payload.has_settings_patch():
        existing = metadata_service.get_saved_query(saved_query_id)
        if existing is None:
            raise MetadataRecordNotFoundError("Saved query was not found.")
        existing_settings = existing.query_settings

    updated = metadata_service.update_saved_query(
        saved_query_id,
        payload.to_domain_update(existing_settings=existing_settings),
    )
    return SavedQueryAPIResponse.from_entry(updated)


@router.delete(
    "/{saved_query_id}",
    response_model=SavedQueryDeleteAPIResponse,
    responses={
        401: {"model": ErrorAPIResponse, "description": "Authentication required."},
        404: {"model": ErrorAPIResponse, "description": "Saved query not found."},
        422: {"model": ErrorAPIResponse, "description": "Invalid saved-query UUID."},
        503: {"model": ErrorAPIResponse, "description": "Metadata persistence unavailable."},
    },
    summary="Delete a saved query",
    description=(
        "Deletes a saved query inside the shared demo workspace. "
        "Returns 404 if missing or outside the workspace."
    ),
)
def delete_saved_query(
    saved_query_id: UUID,
    metadata_service: MetadataPersistenceService = Depends(
        get_metadata_persistence_service
    ),
) -> SavedQueryDeleteAPIResponse:
    deleted = metadata_service.delete_saved_query(saved_query_id)
    if not deleted:
        raise MetadataRecordNotFoundError("Saved query was not found.")
    return SavedQueryDeleteAPIResponse(deleted=True, id=saved_query_id)
