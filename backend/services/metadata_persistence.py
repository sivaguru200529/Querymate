"""Workspace-scoped metadata persistence service for M14 Stage 3.5.1.

Enforces the approved shared demo workspace identifier
(``DEMO_WORKSPACE_OWNER_ID = "demo_workspace"``) as a fixed server-side
constant so callers can never pass a browser-supplied owner ID or session ``jti``.

Note: Because Stage 3.1/3.2 uses a shared demo passcode, every authenticated
demo user shares ``demo_workspace``. Future UI screens must clearly communicate
this shared-workspace behavior until per-user identity is introduced.
"""

from uuid import UUID

from backend.config import Settings
from backend.metadata_database import (
    MetadataDatabaseUnavailableError,
    get_metadata_session_factory,
    is_metadata_database_configured,
)
from backend.models.metadata import (
    DEMO_WORKSPACE_OWNER_ID,
    QueryHistoryCreate,
    QueryHistoryEntry,
    QueryHistoryPage,
    QueryHistoryStatus,
    SavedQueryCreate,
    SavedQueryEntry,
    SavedQueryPage,
    SavedQueryUpdate,
)
from backend.repositories.metadata_repository import MetadataRepository


class MetadataPersistenceService:
    """Service facade pinning all persistence calls to the server workspace ID."""

    def __init__(
        self,
        *,
        repository: MetadataRepository | None = None,
        settings: Settings | None = None,
    ) -> None:
        self._repository = repository
        self._settings = settings

    @property
    def owner_id(self) -> str:
        """Return the fixed server-side workspace owner identifier."""
        return DEMO_WORKSPACE_OWNER_ID

    def _resolve_repository(self) -> MetadataRepository:
        if self._repository is not None:
            return self._repository
        if not is_metadata_database_configured(self._settings):
            raise MetadataDatabaseUnavailableError(
                "METADATA_DATABASE_URL is not configured. Query history and saved "
                "queries persistence is unavailable."
            )
        return MetadataRepository(get_metadata_session_factory())

    def record_query_history(self, payload: QueryHistoryCreate) -> QueryHistoryEntry:
        """Persist a query history entry for the shared demo workspace."""
        return self._resolve_repository().create_query_history(
            owner_id=DEMO_WORKSPACE_OWNER_ID,
            payload=payload,
        )

    def get_history_entry(self, history_id: UUID) -> QueryHistoryEntry | None:
        """Retrieve a single query history entry inside the shared demo workspace."""
        return self._resolve_repository().get_query_history(
            owner_id=DEMO_WORKSPACE_OWNER_ID,
            history_id=history_id,
        )

    def list_history(
        self,
        *,
        limit: int = 25,
        cursor: str | None = None,
        status: QueryHistoryStatus | None = None,
        search: str | None = None,
    ) -> QueryHistoryPage:
        """List history entries for the shared demo workspace."""
        return self._resolve_repository().list_query_history(
            owner_id=DEMO_WORKSPACE_OWNER_ID,
            limit=limit,
            cursor=cursor,
            status=status,
            search=search,
        )

    def delete_history_entry(self, history_id: UUID) -> bool:
        """Delete one history entry from the shared demo workspace."""
        return self._resolve_repository().delete_query_history(
            owner_id=DEMO_WORKSPACE_OWNER_ID,
            history_id=history_id,
        )

    def clear_history(self) -> int:
        """Delete all history entries from the shared demo workspace."""
        return self._resolve_repository().delete_all_query_history(
            owner_id=DEMO_WORKSPACE_OWNER_ID
        )

    def create_saved_query(self, payload: SavedQueryCreate) -> SavedQueryEntry:
        """Create a saved query inside the shared demo workspace."""
        return self._resolve_repository().create_saved_query(
            owner_id=DEMO_WORKSPACE_OWNER_ID,
            payload=payload,
        )

    def get_saved_query(self, saved_query_id: UUID) -> SavedQueryEntry | None:
        """Retrieve a saved query inside the shared demo workspace."""
        return self._resolve_repository().get_saved_query(
            owner_id=DEMO_WORKSPACE_OWNER_ID,
            saved_query_id=saved_query_id,
        )

    def list_saved_queries(
        self,
        *,
        limit: int = 50,
        cursor: str | None = None,
        search: str | None = None,
    ) -> SavedQueryPage:
        """List saved queries inside the shared demo workspace."""
        return self._resolve_repository().list_saved_queries(
            owner_id=DEMO_WORKSPACE_OWNER_ID,
            limit=limit,
            cursor=cursor,
            search=search,
        )

    def update_saved_query(
        self,
        saved_query_id: UUID,
        payload: SavedQueryUpdate,
    ) -> SavedQueryEntry:
        """Update a saved query atomically with optimistic concurrency check."""
        return self._resolve_repository().update_saved_query(
            owner_id=DEMO_WORKSPACE_OWNER_ID,
            saved_query_id=saved_query_id,
            payload=payload,
        )

    def delete_saved_query(self, saved_query_id: UUID) -> bool:
        """Delete one saved query from the shared demo workspace."""
        return self._resolve_repository().delete_saved_query(
            owner_id=DEMO_WORKSPACE_OWNER_ID,
            saved_query_id=saved_query_id,
        )
