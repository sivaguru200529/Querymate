"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  ArrowRight,
  Check,
  ChevronLeft,
  ChevronRight,
  Copy,
  Eye,
  History,
  RefreshCw,
  Search,
  Trash2,
  X,
} from "lucide-react";

import { useAuth } from "@/components/auth/auth-provider";
import { ConfirmDeleteDialog } from "@/components/persistence/confirm-delete-dialog";
import { SharedWorkspaceNotice } from "@/components/persistence/shared-workspace-notice";
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Dialog,
  Input,
  Spinner,
} from "@/components/ui";
import {
  clearQueryHistory,
  deleteQueryHistory,
  getQueryHistory,
  listQueryHistory,
  type BffErrorInfo,
} from "@/lib/backend/browser-client";
import {
  HISTORY_STATUS_OPTIONS,
  formatPersistenceTimestamp,
  getHistoryStatusMeta,
} from "@/lib/backend/persistence-form-validation";
import { formatDurationMs } from "@/lib/backend/query-validation";
import type {
  QueryHistoryItemDTO,
  QueryHistoryStatus,
  QueryHistorySummaryDTO,
} from "@/lib/backend/types";

const PAGE_SIZE = 20;

export function HistoryExplorer() {
  const { status: authStatus, markUnauthenticated } = useAuth();

  const [items, setItems] = useState<QueryHistorySummaryDTO[]>([]);
  const [hasMore, setHasMore] = useState(false);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [cursorStack, setCursorStack] = useState<Array<string | null>>([null]);

  const [searchInput, setSearchInput] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState<QueryHistoryStatus | "">("");

  const [resolvedKey, setResolvedKey] = useState<string | null>(null);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [error, setError] = useState<BffErrorInfo | null>(null);
  const [liveMessage, setLiveMessage] = useState("");

  const [selectedSummary, setSelectedSummary] =
    useState<QueryHistorySummaryDTO | null>(null);
  const [selectedDetail, setSelectedDetail] =
    useState<QueryHistoryItemDTO | null>(null);
  const [isLoadingDetail, setIsLoadingDetail] = useState(false);
  const [detailError, setDetailError] = useState<BffErrorInfo | null>(null);
  const [copyState, setCopyState] = useState<"idle" | "copied" | "failed">(
    "idle",
  );

  const [deleteTarget, setDeleteTarget] =
    useState<QueryHistorySummaryDTO | null>(null);
  const [isDeletingOne, setIsDeletingOne] = useState(false);
  const [deleteOneError, setDeleteOneError] = useState<string | null>(null);

  const [clearDialogOpen, setClearDialogOpen] = useState(false);
  const [isClearingAll, setIsClearingAll] = useState(false);
  const [clearError, setClearError] = useState<string | null>(null);

  const requestSeqRef = useRef(0);
  const detailSeqRef = useRef(0);
  const hasLoadedOnceRef = useRef(false);

  const currentCursor = cursorStack[cursorStack.length - 1] ?? null;
  const queryKey = JSON.stringify([currentCursor, debouncedSearch, statusFilter]);
  const isLoading = !isRefreshing && resolvedKey !== queryKey;

  // Debounce search input ~300ms and reset cursor pagination on change.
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
      result: Awaited<ReturnType<typeof listQueryHistory>>,
    ) => {
      if (seq !== requestSeqRef.current) {
        return; // Ignore stale out-of-order response.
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
        detailSeqRef.current += 1;
        setSelectedSummary(null);
        setSelectedDetail(null);
        setDetailError(null);
        setIsLoadingDetail(false);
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
      status: QueryHistoryStatus | "";
      isRefresh?: boolean;
    }) => {
      const seq = requestSeqRef.current + 1;
      requestSeqRef.current = seq;
      const targetKey = JSON.stringify([
        options.cursor,
        options.search,
        options.status,
      ]);

      if (options.isRefresh && hasLoadedOnceRef.current) {
        setIsRefreshing(true);
      }
      setError(null);

      const result = await listQueryHistory({
        limit: PAGE_SIZE,
        cursor: options.cursor,
        status: options.status,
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
    const targetKey = JSON.stringify([
      currentCursor,
      debouncedSearch,
      statusFilter,
    ]);

    void listQueryHistory({
      limit: PAGE_SIZE,
      cursor: currentCursor,
      status: statusFilter,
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
  }, [
    authStatus,
    currentCursor,
    debouncedSearch,
    statusFilter,
    applyFetchResult,
  ]);

  function handleStatusChange(nextStatus: QueryHistoryStatus | "") {
    setStatusFilter(nextStatus);
    setCursorStack([null]);
  }

  function handleClearSearch() {
    setSearchInput("");
    setDebouncedSearch("");
    setCursorStack([null]);
  }

  function handleNextPage() {
    if (!hasMore || !nextCursor || isLoading || isRefreshing) {
      return;
    }
    setCursorStack((prev) => [...prev, nextCursor]);
  }

  function handlePreviousPage() {
    if (cursorStack.length <= 1 || isLoading || isRefreshing) {
      return;
    }
    setCursorStack((prev) => prev.slice(0, -1));
  }

  function handleRefresh() {
    if (isLoading || isRefreshing) {
      return;
    }
    void fetchPage({
      cursor: currentCursor,
      search: debouncedSearch,
      status: statusFilter,
      isRefresh: true,
    });
  }

  async function handleCopySql(sql: string) {
    try {
      await navigator.clipboard.writeText(sql);
      setCopyState("copied");
      setLiveMessage("SQL copied to clipboard.");
    } catch {
      setCopyState("failed");
      setLiveMessage("Unable to copy SQL to clipboard.");
    }
    window.setTimeout(() => setCopyState("idle"), 2500);
  }

  function closeDetailsDialog() {
    detailSeqRef.current += 1;
    setSelectedSummary(null);
    setSelectedDetail(null);
    setDetailError(null);
    setIsLoadingDetail(false);
    setCopyState("idle");
  }

  async function openDetails(item: QueryHistorySummaryDTO) {
    const seq = detailSeqRef.current + 1;
    detailSeqRef.current = seq;
    setCopyState("idle");
    setSelectedSummary(item);
    setSelectedDetail(null);
    setDetailError(null);
    setIsLoadingDetail(true);

    const result = await getQueryHistory(item.id);
    if (seq !== detailSeqRef.current) {
      return;
    }
    setIsLoadingDetail(false);

    if (result.ok) {
      setSelectedDetail(result.data);
      return;
    }

    if (result.error.status === 401) {
      closeDetailsDialog();
      markUnauthenticated();
      return;
    }

    setDetailError(result.error);
  }

  async function handleConfirmDeleteOne() {
    if (!deleteTarget || isDeletingOne) {
      return;
    }
    setIsDeletingOne(true);
    setDeleteOneError(null);
    const result = await deleteQueryHistory(deleteTarget.id);
    setIsDeletingOne(false);

    if (result.ok) {
      if (selectedSummary?.id === deleteTarget.id) {
        closeDetailsDialog();
      }
      setDeleteTarget(null);
      setLiveMessage("Query history entry deleted.");
      setCursorStack([null]);
      void fetchPage({
        cursor: null,
        search: debouncedSearch,
        status: statusFilter,
        isRefresh: true,
      });
      return;
    }

    if (result.error.status === 401) {
      setDeleteTarget(null);
      markUnauthenticated();
      return;
    }

    setDeleteOneError(result.error.message);
  }

  async function handleConfirmClearAll() {
    if (isClearingAll) {
      return;
    }
    setIsClearingAll(true);
    setClearError(null);
    const result = await clearQueryHistory();
    setIsClearingAll(false);

    if (result.ok) {
      setClearDialogOpen(false);
      closeDetailsDialog();
      setLiveMessage(
        `Cleared ${result.data.deleted_count} history ${result.data.deleted_count === 1 ? "record" : "records"}.`,
      );
      setCursorStack([null]);
      void fetchPage({
        cursor: null,
        search: debouncedSearch,
        status: statusFilter,
        isRefresh: true,
      });
      return;
    }

    if (result.error.status === 401) {
      setClearDialogOpen(false);
      markUnauthenticated();
      return;
    }

    setClearError(result.error.message);
  }

  const hasFilters = Boolean(debouncedSearch || statusFilter);
  const canGoPrev = cursorStack.length > 1;

  return (
    <div className="flex flex-col gap-6">
      {/* Header */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div className="flex min-w-0 flex-col gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <Badge variant="neutral">
              {items.length} loaded
            </Badge>
            {statusFilter ? (
              <Badge variant={getHistoryStatusMeta(statusFilter).variant}>
                Filter: {getHistoryStatusMeta(statusFilter).label}
              </Badge>
            ) : null}
          </div>
          <h1 className="text-2xl font-semibold tracking-tight text-foreground sm:text-3xl">
            Query History
          </h1>
          <p className="max-w-2xl text-sm leading-relaxed text-secondary">
            Review, search, and manage your previous database queries.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button
            type="button"
            variant="secondary"
            size="sm"
            disabled={isLoading || isRefreshing}
            isLoading={isRefreshing}
            onClick={handleRefresh}
            className="min-h-11 sm:min-h-10"
          >
            {!isRefreshing ? (
              <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
            ) : null}
            Refresh
          </Button>
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={isLoading || isClearingAll}
            onClick={() => {
              setClearError(null);
              setClearDialogOpen(true);
            }}
            className="min-h-11 sm:min-h-10"
          >
            <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
            Clear History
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

      {/* Search & Status Filter */}
      <Card>
        <CardContent className="grid grid-cols-1 gap-3 pt-5 md:grid-cols-[1fr_240px]">
          <div className="flex flex-col gap-1.5">
            <label
              htmlFor="history-search-input"
              className="text-xs font-medium text-secondary"
            >
              Search questions
            </label>
            <div className="relative flex items-center">
              <Search
                className="pointer-events-none absolute left-3 h-4 w-4 text-muted"
                aria-hidden="true"
              />
              <Input
                id="history-search-input"
                type="search"
                value={searchInput}
                onChange={(event) => setSearchInput(event.target.value)}
                placeholder="Search natural-language questions..."
                maxLength={200}
                className="h-11 pl-9 pr-10 sm:h-10"
              />
              {searchInput ? (
                <button
                  type="button"
                  aria-label="Clear search"
                  onClick={handleClearSearch}
                  className="absolute right-1 inline-flex h-9 w-9 cursor-pointer items-center justify-center rounded-md text-muted hover:bg-elevated hover:text-foreground"
                >
                  <X className="h-4 w-4" aria-hidden="true" />
                </button>
              ) : null}
            </div>
          </div>

          <div className="flex flex-col gap-1.5">
            <label
              htmlFor="history-status-filter"
              className="text-xs font-medium text-secondary"
            >
              Status filter
            </label>
            <select
              id="history-status-filter"
              value={statusFilter}
              onChange={(event) =>
                handleStatusChange(event.target.value as QueryHistoryStatus | "")
              }
              className="h-11 w-full rounded-lg border border-border bg-elevated px-3 text-sm text-foreground hover:border-border-strong sm:h-10"
            >
              <option value="">All statuses</option>
              {HISTORY_STATUS_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </div>
        </CardContent>
      </Card>

      {/* Error Banner */}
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
            onClick={handleRefresh}
            className="min-h-11 shrink-0 sm:min-h-9"
          >
            Retry
          </Button>
        </div>
      ) : null}

      {/* Initial Loading Skeleton */}
      {isLoading ? (
        <Card>
          <CardContent className="flex flex-col items-center gap-3 py-12 text-center">
            <Spinner size="md" label="Loading query history" />
            <p className="text-sm text-secondary">Loading query history...</p>
          </CardContent>
        </Card>
      ) : !error && items.length === 0 ? (
        <Card>
          <CardHeader className="items-start">
            <span className="flex h-10 w-10 items-center justify-center rounded-xl border border-border bg-elevated text-muted">
              <History className="h-5 w-5" aria-hidden="true" />
            </span>
            <CardTitle className="pt-2">
              {hasFilters ? "No matching queries found" : "No queries yet."}
            </CardTitle>
            <CardDescription className="max-w-md">
              {hasFilters
                ? "Try clearing your search or choosing a different status filter."
                : "Executed queries from the workspace are recorded as metadata here (never raw result rows)."}
            </CardDescription>
          </CardHeader>
          <CardContent className="flex flex-wrap gap-2">
            {hasFilters ? (
              <Button
                type="button"
                variant="secondary"
                onClick={() => {
                  setSearchInput("");
                  setDebouncedSearch("");
                  setStatusFilter("");
                  setCursorStack([null]);
                }}
                className="min-h-11 sm:min-h-10"
              >
                Reset filters
              </Button>
            ) : (
              <Link
                href="/query"
                className="inline-flex min-h-11 items-center justify-center gap-2 rounded-lg bg-accent-solid px-4 text-sm font-medium text-accent-foreground transition-colors hover:bg-accent-hover sm:min-h-10"
              >
                Run your first query
                <ArrowRight className="h-4 w-4" aria-hidden="true" />
              </Link>
            )}
          </CardContent>
        </Card>
      ) : !error ? (
        <>
          {/* Desktop Table (no generated SQL column) */}
          <Card className="hidden overflow-hidden md:block">
            <div className="w-full overflow-x-auto">
              <table className="w-full border-collapse text-left text-sm">
                <caption className="sr-only">
                  Persisted query history showing {items.length} loaded records
                </caption>
                <thead className="border-b border-border bg-elevated/60 text-xs font-medium tracking-wider text-muted uppercase">
                  <tr>
                    <th scope="col" className="px-4 py-3">
                      Question
                    </th>
                    <th scope="col" className="px-4 py-3 whitespace-nowrap">
                      Status
                    </th>
                    <th scope="col" className="px-4 py-3 whitespace-nowrap">
                      Database
                    </th>
                    <th scope="col" className="px-4 py-3 text-right whitespace-nowrap">
                      Rows
                    </th>
                    <th scope="col" className="px-4 py-3 text-right whitespace-nowrap">
                      Duration
                    </th>
                    <th scope="col" className="px-4 py-3 whitespace-nowrap">
                      Created
                    </th>
                    <th scope="col" className="px-4 py-3 text-right whitespace-nowrap">
                      Actions
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border/70">
                  {items.map((item) => {
                    const meta = getHistoryStatusMeta(item.status);
                    return (
                      <tr
                        key={item.id}
                        className="transition-colors hover:bg-elevated/35"
                      >
                        <td className="max-w-[340px] px-4 py-3 align-top">
                          <span className="line-clamp-2 text-sm text-foreground break-words">
                            {item.question}
                          </span>
                        </td>
                        <td className="px-4 py-3 align-top whitespace-nowrap">
                          <Badge variant={meta.variant}>{meta.label}</Badge>
                        </td>
                        <td className="px-4 py-3 align-top font-mono text-xs text-secondary whitespace-nowrap">
                          {item.database_name ?? "—"}
                        </td>
                        <td className="px-4 py-3 text-right align-top font-mono text-xs tabular-nums text-foreground whitespace-nowrap">
                          {item.row_count !== null && item.row_count !== undefined
                            ? item.row_count
                            : "—"}
                        </td>
                        <td className="px-4 py-3 text-right align-top font-mono text-xs tabular-nums text-secondary whitespace-nowrap">
                          {item.execution_duration_ms !== null &&
                          item.execution_duration_ms !== undefined
                            ? formatDurationMs(item.execution_duration_ms)
                            : "—"}
                        </td>
                        <td className="px-4 py-3 align-top text-xs text-secondary whitespace-nowrap">
                          {formatPersistenceTimestamp(item.created_at)}
                        </td>
                        <td className="px-4 py-3 align-top text-right whitespace-nowrap">
                          <div className="inline-flex items-center gap-1.5">
                            <Button
                              type="button"
                              variant="secondary"
                              size="sm"
                              aria-label={`View details for ${item.question}`}
                              onClick={() => void openDetails(item)}
                            >
                              <Eye className="h-3.5 w-3.5" aria-hidden="true" />
                              Details
                            </Button>
                            <Button
                              type="button"
                              variant="ghost"
                              size="sm"
                              aria-label={`Delete history record ${item.question}`}
                              onClick={() => {
                                setDeleteOneError(null);
                                setDeleteTarget(item);
                              }}
                              className="text-error hover:bg-error-soft hover:text-error"
                            >
                              <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                            </Button>
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </Card>

          {/* Mobile Cards */}
          <div className="flex flex-col gap-3 md:hidden">
            {items.map((item) => {
              const meta = getHistoryStatusMeta(item.status);
              return (
                <Card key={item.id}>
                  <CardContent className="flex flex-col gap-3 pt-4">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <Badge variant={meta.variant}>{meta.label}</Badge>
                      <span className="text-xs text-muted">
                        {formatPersistenceTimestamp(item.created_at)}
                      </span>
                    </div>
                    <p className="text-sm leading-relaxed text-foreground break-words">
                      {item.question}
                    </p>
                    <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-secondary">
                      <span>DB: {item.database_name ?? "—"}</span>
                      <span>
                        Rows:{" "}
                        {item.row_count !== null && item.row_count !== undefined
                          ? item.row_count
                          : "—"}
                      </span>
                      <span>
                        Duration:{" "}
                        {item.execution_duration_ms !== null &&
                        item.execution_duration_ms !== undefined
                          ? formatDurationMs(item.execution_duration_ms)
                          : "—"}
                      </span>
                    </div>
                    <div className="flex items-center gap-2 pt-1">
                      <Button
                        type="button"
                        variant="secondary"
                        size="sm"
                        onClick={() => void openDetails(item)}
                        className="min-h-11 flex-1"
                      >
                        <Eye className="h-3.5 w-3.5" aria-hidden="true" />
                        Details
                      </Button>
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        aria-label={`Delete history record ${item.question}`}
                        onClick={() => {
                          setDeleteOneError(null);
                          setDeleteTarget(item);
                        }}
                        className="min-h-11 text-error hover:bg-error-soft hover:text-error"
                      >
                        <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                        Delete
                      </Button>
                    </div>
                  </CardContent>
                </Card>
              );
            })}
          </div>

          {/* Cursor Pagination */}
          <nav
            aria-label="Query history pagination"
            className="flex flex-wrap items-center justify-between gap-3"
          >
            <span className="text-xs text-muted">
              Showing {items.length} loaded{" "}
              {items.length === 1 ? "record" : "records"}
            </span>
            <div className="flex items-center gap-2">
              <Button
                type="button"
                variant="secondary"
                size="sm"
                disabled={!canGoPrev || isLoading || isRefreshing}
                onClick={handlePreviousPage}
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
                onClick={handleNextPage}
                className="min-h-11 sm:min-h-9"
              >
                Next
                <ChevronRight className="h-4 w-4" aria-hidden="true" />
              </Button>
            </div>
          </nav>
        </>
      ) : null}

      {/* History Detail Dialog (fetches display-only SQL from detail endpoint) */}
      <Dialog
        open={Boolean(selectedSummary)}
        onClose={closeDetailsDialog}
        size="lg"
        title="Query History Details"
        description={
          selectedSummary
            ? `Recorded ${formatPersistenceTimestamp(selectedSummary.created_at)} · Generated SQL is display-only.`
            : undefined
        }
        footer={
          selectedSummary ? (
            <>
              <Button
                type="button"
                variant="secondary"
                onClick={closeDetailsDialog}
                className="min-h-11 sm:min-h-10"
              >
                Close
              </Button>
              <Link
                href={`/query?historyId=${encodeURIComponent(selectedSummary.id)}`}
                className="inline-flex min-h-11 items-center justify-center gap-2 rounded-lg bg-accent-solid px-4 text-sm font-medium text-accent-foreground transition-colors hover:bg-accent-hover sm:min-h-10"
              >
                Reuse Question
                <ArrowRight className="h-4 w-4" aria-hidden="true" />
              </Link>
            </>
          ) : null
        }
      >
        {selectedSummary ? (() => {
          const activeItem = selectedDetail ?? selectedSummary;
          return (
            <div className="flex flex-col gap-4">
              <div className="flex flex-wrap items-center gap-2">
                <Badge variant={getHistoryStatusMeta(activeItem.status).variant}>
                  {getHistoryStatusMeta(activeItem.status).label}
                </Badge>
                {activeItem.truncated ? (
                  <Badge variant="warning">Result truncated</Badge>
                ) : null}
                <span className="font-mono text-xs text-muted">
                  Request ID: {activeItem.request_id}
                </span>
              </div>

              <div className="flex flex-col gap-1">
                <span className="text-xs font-medium tracking-wider text-muted uppercase">
                  Natural-language question
                </span>
                <p className="text-sm leading-relaxed text-foreground break-words">
                  {activeItem.question}
                </p>
              </div>

              {activeItem.business_context ? (
                <div className="flex flex-col gap-1">
                  <span className="text-xs font-medium tracking-wider text-muted uppercase">
                    Business context
                  </span>
                  <p className="text-sm leading-relaxed text-secondary break-words">
                    {activeItem.business_context}
                  </p>
                </div>
              ) : null}

              <dl className="grid grid-cols-2 gap-3 rounded-lg border border-border bg-elevated/40 p-3.5 text-xs sm:grid-cols-4">
                <div>
                  <dt className="text-muted">Database</dt>
                  <dd className="mt-0.5 font-mono text-foreground">
                    {activeItem.database_name ?? "—"}
                  </dd>
                </div>
                <div>
                  <dt className="text-muted">Schema</dt>
                  <dd className="mt-0.5 font-mono text-foreground">
                    {activeItem.schema_name ?? "—"}
                  </dd>
                </div>
                <div>
                  <dt className="text-muted">Rows</dt>
                  <dd className="mt-0.5 font-mono text-foreground">
                    {activeItem.row_count !== null &&
                    activeItem.row_count !== undefined
                      ? activeItem.row_count
                      : "—"}
                  </dd>
                </div>
                <div>
                  <dt className="text-muted">Duration</dt>
                  <dd className="mt-0.5 font-mono text-foreground">
                    {activeItem.execution_duration_ms !== null &&
                    activeItem.execution_duration_ms !== undefined
                      ? formatDurationMs(activeItem.execution_duration_ms)
                      : "—"}
                  </dd>
                </div>
              </dl>

              {activeItem.error_code ? (
                <div className="rounded-lg border border-error-border bg-error-soft px-3.5 py-2.5 text-xs text-error">
                  Safe error code:{" "}
                  <span className="font-mono font-semibold">
                    {activeItem.error_code}
                  </span>
                </div>
              ) : null}

              {isLoadingDetail ? (
                <div
                  role="status"
                  aria-live="polite"
                  className="flex items-center gap-2.5 rounded-lg border border-border bg-elevated/40 px-3.5 py-3 text-xs text-secondary"
                >
                  <Spinner size="sm" label="Loading generated SQL details" />
                  <span>Loading display-only SQL details...</span>
                </div>
              ) : detailError ? (
                <div
                  role="alert"
                  className="flex flex-col gap-2 rounded-lg border border-error-border bg-error-soft px-3.5 py-3 text-xs text-error sm:flex-row sm:items-center sm:justify-between"
                >
                  <span>{detailError.message}</span>
                  <Button
                    type="button"
                    variant="secondary"
                    size="sm"
                    onClick={() => void openDetails(selectedSummary)}
                    className="min-h-9 shrink-0"
                  >
                    Retry Details
                  </Button>
                </div>
              ) : selectedDetail?.generated_sql ? (
                <div className="flex flex-col gap-2">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-xs font-medium tracking-wider text-muted uppercase">
                      Generated SQL (display-only)
                    </span>
                    <Button
                      type="button"
                      variant="secondary"
                      size="sm"
                      onClick={() =>
                        void handleCopySql(selectedDetail.generated_sql!)
                      }
                      className="min-h-11 sm:min-h-8"
                    >
                      {copyState === "copied" ? (
                        <Check
                          className="h-3.5 w-3.5 text-success"
                          aria-hidden="true"
                        />
                      ) : (
                        <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                      )}
                      {copyState === "copied"
                        ? "Copied SQL"
                        : copyState === "failed"
                          ? "Copy failed"
                          : "Copy SQL"}
                    </Button>
                  </div>
                  <div className="overflow-x-auto rounded-lg border border-border bg-background p-3.5">
                    <pre className="m-0 font-mono text-xs leading-relaxed whitespace-pre text-foreground">
                      <code>{selectedDetail.generated_sql}</code>
                    </pre>
                  </div>
                </div>
              ) : null}

              {activeItem.referenced_tables.length > 0 ? (
                <div className="flex flex-wrap items-center gap-1.5 text-xs">
                  <span className="text-muted">Referenced tables:</span>
                  {activeItem.referenced_tables.map((t) => (
                    <Badge key={t} variant="neutral" className="font-mono">
                      {t}
                    </Badge>
                  ))}
                </div>
              ) : null}

              {activeItem.masked_columns.length > 0 ? (
                <div className="flex flex-wrap items-center gap-1.5 text-xs">
                  <span className="text-muted">Masked columns:</span>
                  {activeItem.masked_columns.map((c) => (
                    <Badge key={c} variant="neutral" className="font-mono">
                      {c}
                    </Badge>
                  ))}
                </div>
              ) : null}

              {activeItem.warnings.length > 0 ? (
                <div className="flex flex-col gap-1 rounded-lg border border-warning-border bg-warning-soft px-3.5 py-2.5 text-xs text-warning">
                  <span className="font-semibold">Warnings</span>
                  <ul className="list-disc space-y-1 pl-5">
                    {activeItem.warnings.map((w, idx) => (
                      <li key={`${idx}-${w.slice(0, 20)}`}>{w}</li>
                    ))}
                  </ul>
                </div>
              ) : null}
            </div>
          );
        })() : null}
      </Dialog>

      {/* Single Delete Confirmation */}
      <ConfirmDeleteDialog
        open={Boolean(deleteTarget)}
        onClose={() => {
          if (!isDeletingOne) {
            setDeleteTarget(null);
            setDeleteOneError(null);
          }
        }}
        onConfirm={() => void handleConfirmDeleteOne()}
        title="Delete history entry"
        description={
          deleteTarget
            ? `Permanently delete the history record for "${deleteTarget.question.slice(0, 120)}"?`
            : ""
        }
        confirmLabel="Delete Entry"
        isDeleting={isDeletingOne}
        errorMessage={deleteOneError}
      />

      {/* Bulk Clear Confirmation */}
      <ConfirmDeleteDialog
        open={clearDialogOpen}
        onClose={() => {
          if (!isClearingAll) {
            setClearDialogOpen(false);
            setClearError(null);
          }
        }}
        onConfirm={() => void handleConfirmClearAll()}
        title="Clear all query history"
        description="This permanently clears all query history in the shared demo workspace for everyone with demo access."
        confirmLabel="Clear Workspace History"
        isDeleting={isClearingAll}
        errorMessage={clearError}
      />
    </div>
  );
}
