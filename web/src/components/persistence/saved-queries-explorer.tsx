"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  ArrowUpRight,
  Bookmark,
  ChevronLeft,
  ChevronRight,
  Pencil,
  Plus,
  RefreshCw,
  Search,
  Trash2,
  X,
} from "lucide-react";

import { useAuth } from "@/components/auth/auth-provider";
import { ConfirmDeleteDialog } from "@/components/persistence/confirm-delete-dialog";
import { SavedQueryFormDialog } from "@/components/persistence/saved-query-form-dialog";
import { SharedWorkspaceNotice } from "@/components/persistence/shared-workspace-notice";
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Input,
  Spinner,
} from "@/components/ui";
import {
  deleteSavedQuery,
  listSavedQueries,
  type BffErrorInfo,
} from "@/lib/backend/browser-client";
import { formatPersistenceTimestamp } from "@/lib/backend/persistence-form-validation";
import type { SavedQueryDTO } from "@/lib/backend/types";

const PAGE_SIZE = 20;

export function SavedQueriesExplorer() {
  const { status: authStatus, markUnauthenticated } = useAuth();

  const [items, setItems] = useState<SavedQueryDTO[]>([]);
  const [hasMore, setHasMore] = useState(false);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [cursorStack, setCursorStack] = useState<Array<string | null>>([null]);

  const [searchInput, setSearchInput] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");

  const [resolvedKey, setResolvedKey] = useState<string | null>(null);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [error, setError] = useState<BffErrorInfo | null>(null);
  const [liveMessage, setLiveMessage] = useState("");

  const [formOpen, setFormOpen] = useState(false);
  const [formMode, setFormMode] = useState<"create" | "edit">("create");
  const [editingItem, setEditingItem] = useState<SavedQueryDTO | null>(null);

  const [deleteTarget, setDeleteTarget] = useState<SavedQueryDTO | null>(null);
  const [isDeleting, setIsDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  const requestSeqRef = useRef(0);
  const hasLoadedOnceRef = useRef(false);
  const currentCursor = cursorStack[cursorStack.length - 1] ?? null;
  const queryKey = JSON.stringify([currentCursor, debouncedSearch]);
  const isLoading = !isRefreshing && resolvedKey !== queryKey;

  useEffect(() => {
    const timer = window.setTimeout(() => {
      const cleaned = searchInput.trim();
      setDebouncedSearch((prev) => {
        if (prev !== cleaned) {
          setCursorStack([null]);
          setError(null);
        }
        return cleaned;
      });
    }, 300);
    return () => window.clearTimeout(timer);
  }, [searchInput]);

  const applyFetchResult = useCallback(
    (
      seq: number,
      targetKey: string,
      result: Awaited<ReturnType<typeof listSavedQueries>>,
    ) => {
      if (seq !== requestSeqRef.current) {
        return;
      }
      setIsRefreshing(false);
      setResolvedKey(targetKey);
      hasLoadedOnceRef.current = true;

      if (result.ok) {
        setItems(result.data.items);
        setHasMore(result.data.has_more);
        setNextCursor(result.data.next_cursor);
        setError(null);
        return;
      }

      if (result.error.status === 401) {
        setItems([]);
        markUnauthenticated();
        return;
      }

      setError(result.error);
    },
    [markUnauthenticated],
  );

  const fetchPage = useCallback(
    async (options: {
      cursor: string | null;
      search: string;
      isRefresh?: boolean;
    }) => {
      const seq = requestSeqRef.current + 1;
      requestSeqRef.current = seq;
      const targetKey = JSON.stringify([options.cursor, options.search]);

      if (options.isRefresh && hasLoadedOnceRef.current) {
        setIsRefreshing(true);
      }
      setError(null);

      const result = await listSavedQueries({
        limit: PAGE_SIZE,
        cursor: options.cursor,
        search: options.search,
      });

      applyFetchResult(seq, targetKey, result);
    },
    [applyFetchResult],
  );

  useEffect(() => {
    if (authStatus !== "authenticated") {
      return;
    }
    let cancelled = false;
    const seq = requestSeqRef.current + 1;
    requestSeqRef.current = seq;
    const targetKey = JSON.stringify([currentCursor, debouncedSearch]);

    void listSavedQueries({
      limit: PAGE_SIZE,
      cursor: currentCursor,
      search: debouncedSearch,
    }).then((result) => {
      if (cancelled) {
        return;
      }
      applyFetchResult(seq, targetKey, result);
    });

    return () => {
      cancelled = true;
    };
  }, [authStatus, currentCursor, debouncedSearch, applyFetchResult]);

  function openCreateDialog() {
    setFormMode("create");
    setEditingItem(null);
    setFormOpen(true);
  }

  function openEditDialog(item: SavedQueryDTO) {
    setFormMode("edit");
    setEditingItem(item);
    setFormOpen(true);
  }

  function handleFormSuccess(saved: SavedQueryDTO) {
    setFormOpen(false);
    setEditingItem(null);
    setLiveMessage(
      formMode === "edit"
        ? `Updated saved query "${saved.name}" (v${saved.version}).`
        : `Created saved query "${saved.name}".`,
    );
    setCursorStack([null]);
    void fetchPage({
      cursor: null,
      search: debouncedSearch,
      isRefresh: true,
    });
  }

  function handleReloadConflict() {
    setFormOpen(false);
    setEditingItem(null);
    setLiveMessage("Reloaded latest saved queries.");
    setCursorStack([null]);
    void fetchPage({
      cursor: null,
      search: debouncedSearch,
      isRefresh: true,
    });
  }

  async function handleConfirmDelete() {
    if (!deleteTarget || isDeleting) {
      return;
    }
    setIsDeleting(true);
    setDeleteError(null);
    const result = await deleteSavedQuery(deleteTarget.id);
    setIsDeleting(false);

    if (result.ok) {
      const removedName = deleteTarget.name;
      setDeleteTarget(null);
      setLiveMessage(`Deleted saved query "${removedName}".`);
      setCursorStack([null]);
      void fetchPage({
        cursor: null,
        search: debouncedSearch,
        isRefresh: true,
      });
      return;
    }

    if (result.error.status === 401) {
      setDeleteTarget(null);
      markUnauthenticated();
      return;
    }

    setDeleteError(result.error.message);
  }

  const canGoPrev = cursorStack.length > 1;

  return (
    <div className="flex flex-col gap-6">
      {/* Header */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div className="flex min-w-0 flex-col gap-2">
          <h1 className="text-2xl font-semibold tracking-tight text-foreground sm:text-3xl">
            Saved Queries
          </h1>
          <p className="max-w-2xl text-sm leading-relaxed text-secondary">
            Manage reusable natural-language query templates.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button
            type="button"
            variant="secondary"
            size="sm"
            disabled={isLoading || isRefreshing}
            isLoading={isRefreshing}
            onClick={() =>
              void fetchPage({
                cursor: currentCursor,
                search: debouncedSearch,
                isRefresh: true,
              })
            }
            className="min-h-11 sm:min-h-10"
          >
            {!isRefreshing ? (
              <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
            ) : null}
            Refresh
          </Button>
          <Button
            type="button"
            variant="primary"
            size="sm"
            onClick={openCreateDialog}
            className="min-h-11 sm:min-h-10"
          >
            <Plus className="h-4 w-4" aria-hidden="true" />
            Create Saved Query
          </Button>
        </div>
      </div>

      <SharedWorkspaceNotice />

      {liveMessage ? (
        <div
          role="status"
          aria-live="polite"
          className="rounded-lg border border-success-border bg-success-soft px-3.5 py-2 text-xs text-success"
        >
          {liveMessage}
        </div>
      ) : null}

      {/* Search */}
      <Card>
        <CardContent className="pt-5">
          <div className="flex flex-col gap-1.5">
            <label
              htmlFor="saved-search-input"
              className="text-xs font-medium text-secondary"
            >
              Search saved queries
            </label>
            <div className="relative flex items-center">
              <Search
                className="pointer-events-none absolute left-3 h-4 w-4 text-muted"
                aria-hidden="true"
              />
              <Input
                id="saved-search-input"
                type="search"
                value={searchInput}
                onChange={(event) => setSearchInput(event.target.value)}
                placeholder="Search by name, description, or question..."
                maxLength={200}
                className="h-11 pl-9 pr-10 sm:h-10"
              />
              {searchInput ? (
                <button
                  type="button"
                  aria-label="Clear search"
                  onClick={() => {
                    setSearchInput("");
                    setDebouncedSearch("");
                    setCursorStack([null]);
                  }}
                  className="absolute right-1 inline-flex h-9 w-9 cursor-pointer items-center justify-center rounded-md text-muted hover:bg-elevated hover:text-foreground"
                >
                  <X className="h-4 w-4" aria-hidden="true" />
                </button>
              ) : null}
            </div>
          </div>
        </CardContent>
      </Card>

      {/* Error */}
      {error ? (
        <div
          role="alert"
          className="flex flex-col gap-3 rounded-xl border border-error-border bg-error-soft p-4 text-sm text-error sm:flex-row sm:items-center sm:justify-between"
        >
          <div className="flex items-start gap-2.5">
            <AlertCircle
              className="mt-0.5 h-4 w-4 shrink-0"
              aria-hidden="true"
            />
            <div className="flex flex-col gap-1">
              <span>{error.message}</span>
              {error.requestId ? (
                <span className="font-mono text-xs text-error/80">
                  Reference ID: {error.requestId}
                </span>
              ) : null}
            </div>
          </div>
          <Button
            type="button"
            variant="secondary"
            size="sm"
            onClick={() =>
              void fetchPage({
                cursor: currentCursor,
                search: debouncedSearch,
                isRefresh: true,
              })
            }
            className="min-h-11 shrink-0 sm:min-h-9"
          >
            Retry
          </Button>
        </div>
      ) : null}

      {/* Loading / Empty / Grid */}
      {isLoading ? (
        <Card>
          <CardContent className="flex flex-col items-center gap-3 py-12 text-center">
            <Spinner size="md" label="Loading saved queries" />
            <p className="text-sm text-secondary">Loading saved queries...</p>
          </CardContent>
        </Card>
      ) : !error && items.length === 0 ? (
        <Card>
          <CardHeader className="items-start">
            <span className="flex h-10 w-10 items-center justify-center rounded-xl border border-border bg-elevated text-muted">
              <Bookmark className="h-5 w-5" aria-hidden="true" />
            </span>
            <CardTitle className="pt-2">
              {debouncedSearch
                ? "No matching saved queries"
                : "No saved queries yet."}
            </CardTitle>
            <CardDescription className="max-w-md">
              {debouncedSearch
                ? "Try clearing your search term."
                : "Save reusable natural-language prompts and settings so anyone in the demo workspace can reopen and run them."}
            </CardDescription>
          </CardHeader>
          <CardContent>
            {debouncedSearch ? (
              <Button
                type="button"
                variant="secondary"
                onClick={() => {
                  setSearchInput("");
                  setDebouncedSearch("");
                  setCursorStack([null]);
                }}
                className="min-h-11 sm:min-h-10"
              >
                Clear search
              </Button>
            ) : (
              <Button
                type="button"
                variant="primary"
                onClick={openCreateDialog}
                className="min-h-11 sm:min-h-10"
              >
                <Plus className="h-4 w-4" aria-hidden="true" />
                Create your first saved query
              </Button>
            )}
          </CardContent>
        </Card>
      ) : !error ? (
        <>
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            {items.map((item) => (
              <Card key={item.id} className="flex flex-col justify-between">
                <CardHeader className="pb-3">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <CardTitle className="break-words">{item.name}</CardTitle>
                    <Badge variant="neutral">v{item.version}</Badge>
                  </div>
                  {item.description ? (
                    <CardDescription className="break-words">
                      {item.description}
                    </CardDescription>
                  ) : null}
                </CardHeader>

                <CardContent className="flex flex-col gap-4">
                  <p className="rounded-lg border border-border bg-elevated/40 px-3 py-2 text-xs leading-relaxed text-foreground break-words">
                    {item.question}
                  </p>

                  <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted">
                    <span>
                      Schema:{" "}
                      <span className="font-mono text-secondary">
                        {item.schema_name ?? "default"}
                      </span>
                    </span>
                    {item.max_rows !== null && item.max_rows !== undefined ? (
                      <span>Max rows: {item.max_rows}</span>
                    ) : null}
                    {item.timeout_ms !== null &&
                    item.timeout_ms !== undefined ? (
                      <span>Timeout: {item.timeout_ms} ms</span>
                    ) : null}
                    <span>
                      Updated: {formatPersistenceTimestamp(item.updated_at)}
                    </span>
                  </div>

                  <div className="flex flex-wrap items-center gap-2 pt-1">
                    <Link
                      href={`/query?savedId=${encodeURIComponent(item.id)}`}
                      className="inline-flex min-h-11 items-center justify-center gap-1.5 rounded-lg bg-accent-solid px-3.5 text-xs font-medium text-accent-foreground transition-colors hover:bg-accent-hover sm:min-h-9"
                    >
                      Open
                      <ArrowUpRight className="h-3.5 w-3.5" aria-hidden="true" />
                    </Link>
                    <Button
                      type="button"
                      variant="secondary"
                      size="sm"
                      onClick={() => openEditDialog(item)}
                      className="min-h-11 sm:min-h-9"
                    >
                      <Pencil className="h-3.5 w-3.5" aria-hidden="true" />
                      Edit
                    </Button>
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      onClick={() => {
                        setDeleteError(null);
                        setDeleteTarget(item);
                      }}
                      className="min-h-11 text-error hover:bg-error-soft hover:text-error sm:min-h-9"
                    >
                      <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                      Delete
                    </Button>
                  </div>
                </CardContent>
              </Card>
            ))}
          </div>

          <nav
            aria-label="Saved queries pagination"
            className="flex flex-wrap items-center justify-between gap-3"
          >
            <span className="text-xs text-muted">
              Showing {items.length} loaded{" "}
              {items.length === 1 ? "template" : "templates"}
            </span>
            <div className="flex items-center gap-2">
              <Button
                type="button"
                variant="secondary"
                size="sm"
                disabled={!canGoPrev || isLoading || isRefreshing}
                onClick={() => setCursorStack((prev) => prev.slice(0, -1))}
                className="min-h-11 sm:min-h-9"
              >
                <ChevronLeft className="h-4 w-4" aria-hidden="true" />
                Previous
              </Button>
              <Button
                type="button"
                variant="secondary"
                size="sm"
                disabled={!hasMore || !nextCursor || isLoading || isRefreshing}
                onClick={() => {
                  if (nextCursor) setCursorStack((prev) => [...prev, nextCursor]);
                }}
                className="min-h-11 sm:min-h-9"
              >
                Next
                <ChevronRight className="h-4 w-4" aria-hidden="true" />
              </Button>
            </div>
          </nav>
        </>
      ) : null}

      <SavedQueryFormDialog
        open={formOpen}
        onClose={() => {
          setFormOpen(false);
          setEditingItem(null);
        }}
        mode={formMode}
        existing={editingItem}
        onSuccess={handleFormSuccess}
        onReloadConflict={handleReloadConflict}
      />

      <ConfirmDeleteDialog
        open={Boolean(deleteTarget)}
        onClose={() => {
          if (!isDeleting) {
            setDeleteTarget(null);
            setDeleteError(null);
          }
        }}
        onConfirm={() => void handleConfirmDelete()}
        title="Delete saved query"
        description={
          deleteTarget
            ? `Permanently delete saved query "${deleteTarget.name}" from the shared demo workspace?`
            : ""
        }
        confirmLabel="Delete Saved Query"
        isDeleting={isDeleting}
        errorMessage={deleteError}
      />
    </div>
  );
}
