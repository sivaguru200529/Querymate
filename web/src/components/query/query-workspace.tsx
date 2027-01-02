"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import {
  useEffect,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
} from "react";
import {
  AlertCircle,
  BookmarkPlus,
  ChevronDown,
  ChevronRight,
  HelpCircle,
  History,
  Info,
  Play,
  SlidersHorizontal,
  Trash2,
  X,
} from "lucide-react";

import { useAuth } from "@/components/auth/auth-provider";
import {
  useBackendHealth,
  type HealthDisplayStatus,
} from "@/components/backend/backend-health-provider";
import { SavedQueryFormDialog } from "@/components/persistence/saved-query-form-dialog";
import { QueryErrorAlert } from "@/components/query/query-error-alert";
import { QueryExplanationPanel } from "@/components/query/query-explanation-panel";
import { QueryResultsTable } from "@/components/query/query-results-table";
import { QuerySqlPanel } from "@/components/query/query-sql-panel";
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
  Textarea,
  type BadgeVariant,
} from "@/components/ui";
import {
  getQueryHistory,
  getSavedQuery,
  submitBackendQuery,
  type BffErrorInfo,
} from "@/lib/backend/browser-client";
import {
  isValidClientUuid,
  type SavedQueryFormValues,
} from "@/lib/backend/persistence-form-validation";
import {
  DEFAULT_QUERY_FORM_VALUES,
  QUERY_LIMITS,
  validateQueryForm,
  type QueryFieldErrors,
  type QueryFormValues,
} from "@/lib/backend/query-validation";
import type { QueryResponseDTO, SavedQueryDTO } from "@/lib/backend/types";

const MAX_SESSION_HISTORY = 10;

const HEALTH_BADGE_MAP: Record<
  HealthDisplayStatus,
  { readonly label: string; readonly variant: BadgeVariant }
> = {
  idle: { label: "Checking status", variant: "neutral" },
  loading: { label: "Checking status", variant: "neutral" },
  connected: { label: "Connected", variant: "success" },
  degraded: { label: "AI incomplete", variant: "warning" },
  database_unavailable: { label: "Database unavailable", variant: "error" },
  backend_unavailable: { label: "Backend unavailable", variant: "error" },
  timeout: { label: "Connection timed out", variant: "warning" },
  unavailable: { label: "Status unavailable", variant: "warning" },
};

interface SessionHistoryItem {
  readonly id: string;
  readonly submittedAt: string;
  readonly response: QueryResponseDTO;
}

interface LoadedSourceBanner {
  readonly kind: "history" | "saved";
  readonly id: string;
  readonly label: string;
}

export function QueryWorkspace() {
  const { status: authStatus, markUnauthenticated } = useAuth();
  const { displayStatus } = useBackendHealth();
  const searchParams = useSearchParams();
  const healthBadge = HEALTH_BADGE_MAP[displayStatus];

  const [values, setValues] = useState<QueryFormValues>(
    DEFAULT_QUERY_FORM_VALUES,
  );
  const [fieldErrors, setFieldErrors] = useState<QueryFieldErrors>({});
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [activeResponse, setActiveResponse] = useState<QueryResponseDTO | null>(
    null,
  );
  const [activeError, setActiveError] = useState<BffErrorInfo | null>(null);
  const [sessionHistory, setSessionHistory] = useState<SessionHistoryItem[]>(
    [],
  );

  const [resolvedPrefillKey, setResolvedPrefillKey] = useState<string | null>(
    null,
  );
  const [prefillError, setPrefillError] = useState<string | null>(null);
  const [dismissedInvalidKey, setDismissedInvalidKey] = useState<string | null>(
    null,
  );
  const [loadedSourceBanner, setLoadedSourceBanner] =
    useState<LoadedSourceBanner | null>(null);

  const [saveDialogOpen, setSaveDialogOpen] = useState(false);
  const [saveInitialValues, setSaveInitialValues] = useState<
    Partial<SavedQueryFormValues> | undefined
  >(undefined);
  const [saveConfirmation, setSaveConfirmation] = useState<string | null>(null);

  // Synchronous guard so rapid clicks or repeated keyboard shortcuts cannot
  // dispatch duplicate POST /api/backend/query requests before state flushes.
  const inFlightRef = useRef(false);
  const lastSubmittedValuesRef = useRef<QueryFormValues | null>(null);
  const questionInputRef = useRef<HTMLTextAreaElement | null>(null);
  const outcomeHeadingRef = useRef<HTMLHeadingElement | null>(null);

  const rawSavedId = searchParams?.get("savedId")?.trim() || null;
  const rawHistoryId = searchParams?.get("historyId")?.trim() || null;
  const targetKind = rawSavedId
    ? "saved"
    : rawHistoryId
      ? "history"
      : null;
  const targetId = rawSavedId ?? rawHistoryId;
  const prefillKey = targetKind && targetId ? `${targetKind}:${targetId}` : null;
  const isValidPrefill = Boolean(targetId && isValidClientUuid(targetId));
  const invalidPrefillError =
    targetKind &&
    prefillKey &&
    !isValidPrefill &&
    dismissedInvalidKey !== prefillKey
      ? targetKind === "saved"
        ? "The referenced saved query identifier is invalid."
        : "The referenced query history identifier is invalid."
      : null;
  const visiblePrefillError = prefillError ?? invalidPrefillError;
  const isLoadingPrefill = Boolean(
    prefillKey &&
      isValidPrefill &&
      authStatus === "authenticated" &&
      resolvedPrefillKey !== prefillKey,
  );

  useEffect(() => {
    if (
      !targetKind ||
      !targetId ||
      !prefillKey ||
      !isValidPrefill ||
      authStatus !== "authenticated"
    ) {
      return;
    }

    let cancelled = false;

    if (targetKind === "saved") {
      void getSavedQuery(targetId).then((result) => {
        if (cancelled) return;
        setResolvedPrefillKey(prefillKey);
        setSaveConfirmation(null);

        if (!result.ok) {
          if (result.error.status === 401) {
            markUnauthenticated();
            return;
          }
          setLoadedSourceBanner(null);
          setPrefillError(result.error.message);
          return;
        }

        const item = result.data;
        const nextValues: QueryFormValues = {
          question: item.question,
          businessContext: item.business_context ?? "",
          schemaName: item.schema_name ?? "",
          maxRows:
            item.max_rows !== null && item.max_rows !== undefined
              ? String(item.max_rows)
              : "",
          timeoutMs:
            item.timeout_ms !== null && item.timeout_ms !== undefined
              ? String(item.timeout_ms)
              : "",
          includeExplanation:
            item.include_explanation === false ? false : true,
          forceSchemaRefresh: item.force_schema_refresh === true,
          additionalMaskedColumns: item.additional_masked_columns.join(", "),
        };
        const hasNonDefaultSettings = Boolean(
          nextValues.schemaName ||
            nextValues.maxRows ||
            nextValues.timeoutMs ||
            !nextValues.includeExplanation ||
            nextValues.forceSchemaRefresh ||
            nextValues.additionalMaskedColumns,
        );

        setValues(nextValues);
        setFieldErrors({});
        setActiveResponse(null);
        setActiveError(null);
        setPrefillError(null);
        if (hasNonDefaultSettings) {
          setSettingsOpen(true);
        }
        setLoadedSourceBanner({
          kind: "saved",
          id: item.id,
          label: `Loaded saved query: ${item.name}`,
        });
        window.setTimeout(() => {
          questionInputRef.current?.focus();
        }, 0);
      });
    } else {
      void getQueryHistory(targetId).then((result) => {
        if (cancelled) return;
        setResolvedPrefillKey(prefillKey);
        setSaveConfirmation(null);

        if (!result.ok) {
          if (result.error.status === 401) {
            markUnauthenticated();
            return;
          }
          setLoadedSourceBanner(null);
          setPrefillError(result.error.message);
          return;
        }

        const item = result.data;
        const s = item.query_settings ?? {};
        const nextValues: QueryFormValues = {
          question: item.question,
          businessContext: item.business_context ?? "",
          schemaName: item.schema_name ?? "",
          maxRows:
            s.max_rows !== null && s.max_rows !== undefined
              ? String(s.max_rows)
              : "",
          timeoutMs:
            s.timeout_ms !== null && s.timeout_ms !== undefined
              ? String(s.timeout_ms)
              : "",
          includeExplanation: s.include_explanation === false ? false : true,
          forceSchemaRefresh: s.force_schema_refresh === true,
          additionalMaskedColumns: Array.isArray(s.additional_masked_columns)
            ? s.additional_masked_columns.join(", ")
            : "",
        };
        const hasNonDefaultSettings = Boolean(
          nextValues.schemaName ||
            nextValues.maxRows ||
            nextValues.timeoutMs ||
            !nextValues.includeExplanation ||
            nextValues.forceSchemaRefresh ||
            nextValues.additionalMaskedColumns,
        );

        setValues(nextValues);
        setFieldErrors({});
        setActiveResponse(null);
        setActiveError(null);
        setPrefillError(null);
        if (hasNonDefaultSettings) {
          setSettingsOpen(true);
        }
        setLoadedSourceBanner({
          kind: "history",
          id: item.id,
          label: "Loaded from Query History",
        });
        window.setTimeout(() => {
          questionInputRef.current?.focus();
        }, 0);
      });
    }

    return () => {
      cancelled = true;
    };
  }, [targetKind, targetId, prefillKey, isValidPrefill, authStatus, markUnauthenticated]);

  function updateField<K extends keyof QueryFormValues>(
    key: K,
    nextValue: QueryFormValues[K],
  ) {
    setValues((prev) => ({ ...prev, [key]: nextValue }));
    if (key in fieldErrors) {
      setFieldErrors((prev) => {
        const next = { ...prev };
        delete next[key as keyof QueryFieldErrors];
        return next;
      });
    }
  }

  function focusOutcomeHeading() {
    window.setTimeout(() => {
      outcomeHeadingRef.current?.focus({ preventScroll: false });
    }, 0);
  }

  async function executeQuery(sourceValues: QueryFormValues) {
    if (inFlightRef.current) {
      return;
    }

    const validation = validateQueryForm(sourceValues);
    if (!validation.ok) {
      setFieldErrors(validation.errors);
      if (validation.errors.question) {
        questionInputRef.current?.focus();
      } else if (
        validation.errors.schemaName ||
        validation.errors.maxRows ||
        validation.errors.timeoutMs ||
        validation.errors.additionalMaskedColumns
      ) {
        setSettingsOpen(true);
      }
      return;
    }

    inFlightRef.current = true;
    lastSubmittedValuesRef.current = sourceValues;
    setFieldErrors({});
    setActiveError(null);
    setActiveResponse(null);
    setIsSubmitting(true);

    try {
      const result = await submitBackendQuery(validation.payload);
      if (result.ok) {
        setActiveResponse(result.data);
        setActiveError(null);
        setSessionHistory((prev) => [
          {
            id: `${result.data.request_id}-${Date.now()}`,
            submittedAt: new Date().toLocaleTimeString([], {
              hour: "2-digit",
              minute: "2-digit",
            }),
            response: result.data,
          },
          ...prev.filter((item) => item.response.request_id !== result.data.request_id),
        ].slice(0, MAX_SESSION_HISTORY));
        focusOutcomeHeading();
        return;
      }

      if (result.error.status === 401) {
        setActiveResponse(null);
        setActiveError(null);
        setSessionHistory([]);
        markUnauthenticated();
        return;
      }

      setActiveError(result.error);
      focusOutcomeHeading();
    } finally {
      inFlightRef.current = false;
      setIsSubmitting(false);
    }
  }

  function handleFormSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void executeQuery(values);
  }

  function handleQuestionKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
      event.preventDefault();
      if (!inFlightRef.current) {
        void executeQuery(values);
      }
    }
  }

  function handleClearWorkspace() {
    if (inFlightRef.current) {
      return;
    }
    setValues(DEFAULT_QUERY_FORM_VALUES);
    setFieldErrors({});
    setActiveResponse(null);
    setActiveError(null);
    setLoadedSourceBanner(null);
    setPrefillError(null);
    setSaveConfirmation(null);
    questionInputRef.current?.focus();
  }

  function handleOpenSaveDialog() {
    setSaveConfirmation(null);
    setSaveInitialValues({
      question: values.question,
      businessContext: values.businessContext,
      schemaName: values.schemaName,
      maxRows: values.maxRows,
      timeoutMs: values.timeoutMs,
      includeExplanation: values.includeExplanation ? "true" : "false",
      forceSchemaRefresh: values.forceSchemaRefresh,
      additionalMaskedColumns: values.additionalMaskedColumns,
    });
    setSaveDialogOpen(true);
  }

  function handleSaveSuccess(saved: SavedQueryDTO) {
    setSaveDialogOpen(false);
    setSaveConfirmation(`Saved query "${saved.name}" to the shared workspace.`);
  }

  function handleManualRetry() {
    if (inFlightRef.current) {
      return;
    }
    const retryValues = lastSubmittedValuesRef.current ?? values;
    void executeQuery(retryValues);
  }

  function handleRestoreHistoryItem(item: SessionHistoryItem) {
    if (inFlightRef.current) {
      return;
    }
    setActiveError(null);
    setActiveResponse(item.response);
    setValues((prev) => ({ ...prev, question: item.response.question }));
    focusOutcomeHeading();
  }

  const questionLength = values.question.length;
  const businessContextLength = values.businessContext.length;

  return (
    <div className="flex flex-col gap-6">
      {/* Page Header */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div className="flex min-w-0 flex-col gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <Badge variant={healthBadge.variant}>{healthBadge.label}</Badge>
            <Badge variant="neutral">Read-Only SQL</Badge>
          </div>
          <h1 className="text-2xl font-semibold tracking-tight text-foreground sm:text-3xl">
            Query Workspace
          </h1>
          <p className="max-w-2xl text-sm leading-relaxed text-secondary">
            Ask a natural-language question about your PostgreSQL database.
            QueryMate generates validated read-only SQL through the
            authenticated Next.js BFF and returns masked results with an
            optional explanation.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 self-start">
          <Button
            type="button"
            variant="secondary"
            size="sm"
            disabled={isSubmitting || isLoadingPrefill}
            onClick={handleOpenSaveDialog}
            className="min-h-11 sm:min-h-9"
          >
            <BookmarkPlus className="h-3.5 w-3.5" aria-hidden="true" />
            Save Query
          </Button>
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={isSubmitting}
            onClick={handleClearWorkspace}
            className="min-h-11 sm:min-h-9"
          >
            <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
            Clear
          </Button>
        </div>
      </div>

      {/* Prefill Loading / Error / Loaded Source / Save Confirmation Banners */}
      {isLoadingPrefill ? (
        <div
          role="status"
          aria-live="polite"
          className="flex items-center gap-2.5 rounded-lg border border-border bg-elevated/60 px-3.5 py-2.5 text-xs text-secondary"
        >
          <Spinner size="sm" label="Loading selected query" />
          <span>Loading selected query into the workspace...</span>
        </div>
      ) : null}

      {visiblePrefillError ? (
        <div
          role="alert"
          className="flex items-start justify-between gap-3 rounded-lg border border-error-border bg-error-soft px-3.5 py-2.5 text-xs text-error"
        >
          <div className="flex items-start gap-2">
            <AlertCircle
              className="mt-0.5 h-4 w-4 shrink-0"
              aria-hidden="true"
            />
            <span>{visiblePrefillError}</span>
          </div>
          <button
            type="button"
            aria-label="Dismiss error"
            onClick={() => {
              setPrefillError(null);
              if (prefillKey) {
                setDismissedInvalidKey(prefillKey);
              }
            }}
            className="inline-flex h-7 w-7 shrink-0 cursor-pointer items-center justify-center rounded-md hover:bg-error/10"
          >
            <X className="h-3.5 w-3.5" aria-hidden="true" />
          </button>
        </div>
      ) : null}

      {loadedSourceBanner ? (
        <div
          role="status"
          aria-live="polite"
          className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border bg-elevated/70 px-3.5 py-2.5 text-xs text-foreground"
        >
          <div className="flex flex-wrap items-center gap-2">
            <Badge variant="neutral">
              {loadedSourceBanner.kind === "saved" ? "Saved Template" : "History"}
            </Badge>
            <span className="break-words">{loadedSourceBanner.label}</span>
            <span className="text-muted">
              Review before running — nothing was executed automatically.
            </span>
          </div>
          <button
            type="button"
            aria-label="Dismiss notice"
            onClick={() => setLoadedSourceBanner(null)}
            className="inline-flex h-7 w-7 shrink-0 cursor-pointer items-center justify-center rounded-md text-muted hover:bg-elevated hover:text-foreground"
          >
            <X className="h-3.5 w-3.5" aria-hidden="true" />
          </button>
        </div>
      ) : null}

      {saveConfirmation ? (
        <div
          role="status"
          aria-live="polite"
          className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-success-border bg-success-soft px-3.5 py-2.5 text-xs text-success"
        >
          <span>{saveConfirmation}</span>
          <Link
            href="/saved"
            className="font-medium underline underline-offset-2 hover:opacity-80"
          >
            View Saved Queries
          </Link>
        </div>
      ) : null}

      {/* Query Composer */}
      <Card className="overflow-hidden">
        <CardHeader className="border-b border-border bg-elevated/40 pb-4">
          <CardTitle>Ask a question in plain English</CardTitle>
          <CardDescription>
            Press Ctrl+Enter (or Cmd+Enter on macOS) to run your query.
          </CardDescription>
        </CardHeader>

        <CardContent className="pt-5">
          <form
            onSubmit={handleFormSubmit}
            noValidate
            className="flex flex-col gap-5"
          >
            {/* Question Textarea */}
            <div className="flex flex-col gap-1.5">
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <label
                  htmlFor="query-question-input"
                  className="text-xs font-medium text-secondary"
                >
                  Natural-language question{" "}
                  <span className="text-error" aria-hidden="true">
                    *
                  </span>
                </label>
                <span
                  className={
                    questionLength > QUERY_LIMITS.maxQuestionLength
                      ? "font-mono text-xs text-error"
                      : "font-mono text-xs text-muted"
                  }
                >
                  {questionLength} / {QUERY_LIMITS.maxQuestionLength}
                </span>
              </div>
              <Textarea
                ref={questionInputRef}
                id="query-question-input"
                rows={4}
                value={values.question}
                onChange={(event) => updateField("question", event.target.value)}
                onKeyDown={handleQuestionKeyDown}
                disabled={isSubmitting}
                hasError={Boolean(fieldErrors.question)}
                aria-describedby={
                  fieldErrors.question ? "query-question-error" : undefined
                }
                placeholder="e.g., Show the top 5 customers by total completed order revenue."
                className="font-sans"
              />
              {fieldErrors.question ? (
                <p
                  id="query-question-error"
                  role="alert"
                  className="text-xs text-error"
                >
                  {fieldErrors.question}
                </p>
              ) : null}
            </div>

            {/* Optional Business Context */}
            <div className="flex flex-col gap-1.5">
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <label
                  htmlFor="query-business-context"
                  className="text-xs font-medium text-secondary"
                >
                  Business context (optional)
                </label>
                <span
                  className={
                    businessContextLength >
                    QUERY_LIMITS.maxBusinessContextLength
                      ? "font-mono text-xs text-error"
                      : "font-mono text-xs text-muted"
                  }
                >
                  {businessContextLength} /{" "}
                  {QUERY_LIMITS.maxBusinessContextLength}
                </span>
              </div>
              <Textarea
                id="query-business-context"
                rows={2}
                value={values.businessContext}
                onChange={(event) =>
                  updateField("businessContext", event.target.value)
                }
                disabled={isSubmitting}
                hasError={Boolean(fieldErrors.businessContext)}
                aria-describedby="query-business-context-hint"
                placeholder="e.g., Exclude cancelled orders from revenue."
                className="font-sans"
              />
              <p
                id="query-business-context-hint"
                className="text-xs text-muted"
              >
                Clarifies domain terms for SQL generation. Treated as untrusted
                context by the backend.
              </p>
              {fieldErrors.businessContext ? (
                <p role="alert" className="text-xs text-error">
                  {fieldErrors.businessContext}
                </p>
              ) : null}
            </div>

            {/* Collapsible Supported Query Settings */}
            <div className="rounded-lg border border-border bg-elevated/30">
              <button
                type="button"
                aria-expanded={settingsOpen}
                aria-controls="query-settings-panel"
                onClick={() => setSettingsOpen((prev) => !prev)}
                className="flex min-h-11 w-full cursor-pointer items-center justify-between gap-2 rounded-lg px-4 py-2.5 text-left text-xs font-medium text-secondary transition-colors hover:bg-elevated/60 hover:text-foreground"
              >
                <span className="inline-flex items-center gap-2">
                  <SlidersHorizontal
                    className="h-3.5 w-3.5 text-accent"
                    aria-hidden="true"
                  />
                  Query settings
                </span>
                {settingsOpen ? (
                  <ChevronDown className="h-4 w-4 text-muted" aria-hidden="true" />
                ) : (
                  <ChevronRight className="h-4 w-4 text-muted" aria-hidden="true" />
                )}
              </button>

              {settingsOpen ? (
                <div
                  id="query-settings-panel"
                  className="grid grid-cols-1 gap-4 border-t border-border p-4 sm:grid-cols-2"
                >
                  <div className="flex flex-col gap-1.5">
                    <label
                      htmlFor="query-max-rows"
                      className="text-xs font-medium text-secondary"
                    >
                      Max rows ({QUERY_LIMITS.minMaxRows}–
                      {QUERY_LIMITS.maxMaxRows})
                    </label>
                    <Input
                      id="query-max-rows"
                      type="number"
                      inputMode="numeric"
                      min={QUERY_LIMITS.minMaxRows}
                      max={QUERY_LIMITS.maxMaxRows}
                      step={1}
                      value={values.maxRows}
                      onChange={(event) =>
                        updateField("maxRows", event.target.value)
                      }
                      disabled={isSubmitting}
                      hasError={Boolean(fieldErrors.maxRows)}
                      placeholder="Backend default (100)"
                      className="h-11 sm:h-10"
                    />
                    {fieldErrors.maxRows ? (
                      <p role="alert" className="text-xs text-error">
                        {fieldErrors.maxRows}
                      </p>
                    ) : null}
                  </div>

                  <div className="flex flex-col gap-1.5">
                    <label
                      htmlFor="query-timeout-ms"
                      className="text-xs font-medium text-secondary"
                    >
                      Timeout in ms ({QUERY_LIMITS.minTimeoutMs}–
                      {QUERY_LIMITS.maxTimeoutMs})
                    </label>
                    <Input
                      id="query-timeout-ms"
                      type="number"
                      inputMode="numeric"
                      min={QUERY_LIMITS.minTimeoutMs}
                      max={QUERY_LIMITS.maxTimeoutMs}
                      step={100}
                      value={values.timeoutMs}
                      onChange={(event) =>
                        updateField("timeoutMs", event.target.value)
                      }
                      disabled={isSubmitting}
                      hasError={Boolean(fieldErrors.timeoutMs)}
                      placeholder="Backend default (5000)"
                      className="h-11 sm:h-10"
                    />
                    {fieldErrors.timeoutMs ? (
                      <p role="alert" className="text-xs text-error">
                        {fieldErrors.timeoutMs}
                      </p>
                    ) : null}
                  </div>

                  <div className="flex flex-col gap-1.5">
                    <label
                      htmlFor="query-schema-name"
                      className="text-xs font-medium text-secondary"
                    >
                      Schema name (optional)
                    </label>
                    <Input
                      id="query-schema-name"
                      value={values.schemaName}
                      onChange={(event) =>
                        updateField("schemaName", event.target.value)
                      }
                      disabled={isSubmitting}
                      hasError={Boolean(fieldErrors.schemaName)}
                      placeholder="Default schema (e.g., public)"
                      className="h-11 sm:h-10"
                    />
                    {fieldErrors.schemaName ? (
                      <p role="alert" className="text-xs text-error">
                        {fieldErrors.schemaName}
                      </p>
                    ) : null}
                  </div>

                  <div className="flex flex-col gap-1.5">
                    <label
                      htmlFor="query-masked-columns"
                      className="text-xs font-medium text-secondary"
                    >
                      Additional masked columns (comma-separated)
                    </label>
                    <Input
                      id="query-masked-columns"
                      value={values.additionalMaskedColumns}
                      onChange={(event) =>
                        updateField(
                          "additionalMaskedColumns",
                          event.target.value,
                        )
                      }
                      disabled={isSubmitting}
                      hasError={Boolean(fieldErrors.additionalMaskedColumns)}
                      placeholder="e.g., address, tax_id"
                      className="h-11 sm:h-10"
                    />
                    <p className="text-[11px] text-muted">
                      <code>email</code> and <code>phone</code> are masked
                      automatically.
                    </p>
                    {fieldErrors.additionalMaskedColumns ? (
                      <p role="alert" className="text-xs text-error">
                        {fieldErrors.additionalMaskedColumns}
                      </p>
                    ) : null}
                  </div>

                  <div className="flex flex-col gap-3 sm:col-span-2 sm:flex-row sm:flex-wrap sm:items-center sm:gap-6">
                    <label
                      htmlFor="query-include-explanation"
                      className="inline-flex min-h-11 cursor-pointer items-center gap-2.5 text-xs text-foreground sm:min-h-0"
                    >
                      <input
                        id="query-include-explanation"
                        type="checkbox"
                        checked={values.includeExplanation}
                        onChange={(event) =>
                          updateField(
                            "includeExplanation",
                            event.target.checked,
                          )
                        }
                        disabled={isSubmitting}
                        className="h-4 w-4 accent-[var(--qm-accent)]"
                      />
                      Include AI result explanation
                    </label>

                    <label
                      htmlFor="query-force-refresh"
                      className="inline-flex min-h-11 cursor-pointer items-center gap-2.5 text-xs text-foreground sm:min-h-0"
                    >
                      <input
                        id="query-force-refresh"
                        type="checkbox"
                        checked={values.forceSchemaRefresh}
                        onChange={(event) =>
                          updateField(
                            "forceSchemaRefresh",
                            event.target.checked,
                          )
                        }
                        disabled={isSubmitting}
                        className="h-4 w-4 accent-[var(--qm-accent)]"
                      />
                      Refresh database schema before generating SQL
                    </label>
                  </div>
                </div>
              ) : null}
            </div>

            {/* Submit Bar */}
            <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
              <div className="flex items-start gap-2 text-xs leading-relaxed text-muted">
                <Info
                  className="mt-0.5 h-4 w-4 shrink-0 text-accent"
                  aria-hidden="true"
                />
                <span>
                  Only read-only SELECT queries validated against the schema
                  are allowed. Requests are sent through{" "}
                  <code>POST /api/backend/query</code>.
                </span>
              </div>

              <Button
                type="submit"
                variant="primary"
                isLoading={isSubmitting}
                disabled={isSubmitting}
                className="min-h-11 w-full sm:w-auto"
              >
                {!isSubmitting ? (
                  <Play className="h-4 w-4" aria-hidden="true" />
                ) : null}
                {isSubmitting ? "Running query..." : "Run Query"}
              </Button>
            </div>
          </form>
        </CardContent>
      </Card>

      {/* Honest Synchronous Execution State */}
      {isSubmitting ? (
        <Card>
          <CardContent
            role="status"
            aria-live="polite"
            className="flex flex-col items-center gap-3 py-10 text-center"
          >
            <Spinner size="md" label="Generating and executing query" />
            <div className="flex flex-col gap-1">
              <p className="text-sm font-medium text-foreground">
                Generating and executing your query...
              </p>
              <p className="max-w-md text-xs text-secondary">
                The backend validates the generated SQL against your schema and
                executes it in read-only mode before responding.
              </p>
            </div>
          </CardContent>
        </Card>
      ) : null}

      {/* Error Alert */}
      {!isSubmitting && activeError ? (
        <QueryErrorAlert
          error={activeError}
          isSubmitting={isSubmitting}
          onRetry={handleManualRetry}
          headingRef={outcomeHeadingRef}
        />
      ) : null}

      {/* Active Query Response */}
      {!isSubmitting && activeResponse ? (
        <section
          aria-labelledby="query-outcome-heading"
          className="flex flex-col gap-5"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-2">
              <h2
                id="query-outcome-heading"
                ref={outcomeHeadingRef}
                tabIndex={-1}
                className="text-lg font-semibold tracking-tight text-foreground outline-none"
              >
                {activeResponse.status === "succeeded"
                  ? "Query Completed"
                  : activeResponse.status === "empty"
                    ? "Query Completed (No Rows)"
                    : activeResponse.status === "ambiguous"
                      ? "Clarification Needed"
                      : activeResponse.status === "unsupported"
                        ? "Question Not Supported"
                        : "Insufficient Schema"}
              </h2>
              <Badge
                variant={
                  activeResponse.status === "succeeded"
                    ? "success"
                    : activeResponse.status === "empty"
                      ? "neutral"
                      : "warning"
                }
              >
                {activeResponse.status}
              </Badge>
            </div>

            <span className="font-mono text-xs text-muted">
              Request ID: {activeResponse.request_id}
            </span>
          </div>

          {/* Non-generated Outcomes (ambiguous / unsupported / insufficient_schema) */}
          {activeResponse.status === "ambiguous" ||
          activeResponse.status === "unsupported" ||
          activeResponse.status === "insufficient_schema" ? (
            <Card>
              <CardHeader>
                <div className="flex items-start gap-2.5">
                  <HelpCircle
                    className="mt-0.5 h-5 w-5 shrink-0 text-warning"
                    aria-hidden="true"
                  />
                  <div className="flex flex-col gap-1">
                    <CardTitle>
                      {activeResponse.status === "ambiguous"
                        ? "More detail is needed to generate SQL"
                        : activeResponse.status === "unsupported"
                          ? "This request cannot be answered as a read-only SQL query"
                          : "The available schema does not cover this question"}
                    </CardTitle>
                    {activeResponse.clarification_question ? (
                      <CardDescription className="text-foreground">
                        {activeResponse.clarification_question}
                      </CardDescription>
                    ) : null}
                  </div>
                </div>
              </CardHeader>
              <CardContent className="flex flex-col gap-3">
                {activeResponse.explanation_note ? (
                  <p className="text-sm leading-relaxed text-secondary">
                    {activeResponse.explanation_note}
                  </p>
                ) : null}
                {activeResponse.assumptions.length > 0 ? (
                  <ul className="list-disc space-y-1 pl-5 text-xs text-secondary">
                    {activeResponse.assumptions.map((item, idx) => (
                      <li key={`${idx}-${item.slice(0, 24)}`}>{item}</li>
                    ))}
                  </ul>
                ) : null}
                <div>
                  <Button
                    type="button"
                    variant="secondary"
                    size="sm"
                    onClick={() => questionInputRef.current?.focus()}
                    className="min-h-11 sm:min-h-9"
                  >
                    Refine Question
                  </Button>
                </div>
              </CardContent>
            </Card>
          ) : (
            <>
              <QuerySqlPanel
                sql={activeResponse.sql}
                validation={activeResponse.validation}
                explanationNote={activeResponse.explanation_note}
                assumptions={activeResponse.assumptions}
                warnings={activeResponse.warnings}
              />

              {activeResponse.execution ? (
                <QueryResultsTable execution={activeResponse.execution} />
              ) : null}

              <QueryExplanationPanel explanation={activeResponse.explanation} />
            </>
          )}
        </section>
      ) : null}

      {/* Lightweight In-Memory Session History */}
      {sessionHistory.length > 0 ? (
        <Card>
          <CardHeader className="pb-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <CardTitle className="flex items-center gap-2">
                <History className="h-4 w-4 text-muted" aria-hidden="true" />
                Recent in this session
              </CardTitle>
              <span className="text-xs text-muted">
                Session only — not persisted across reloads
              </span>
            </div>
          </CardHeader>
          <CardContent>
            <ul className="flex flex-col divide-y divide-border/70">
              {sessionHistory.map((item) => {
                const isActive =
                  activeResponse?.request_id === item.response.request_id;
                return (
                  <li key={item.id} className="py-1.5 first:pt-0 last:pb-0">
                    <button
                      type="button"
                      disabled={isSubmitting}
                      aria-current={isActive ? "true" : undefined}
                      onClick={() => handleRestoreHistoryItem(item)}
                      className="flex min-h-11 w-full cursor-pointer items-center justify-between gap-3 rounded-lg px-3 py-2 text-left text-xs transition-colors hover:bg-elevated disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      <span className="min-w-0 truncate text-foreground">
                        {item.response.question}
                      </span>
                      <div className="flex shrink-0 items-center gap-2">
                        <Badge
                          variant={
                            item.response.status === "succeeded"
                              ? "success"
                              : item.response.status === "empty"
                                ? "neutral"
                                : "warning"
                          }
                        >
                          {item.response.status}
                        </Badge>
                        <span className="text-muted">{item.submittedAt}</span>
                      </div>
                    </button>
                  </li>
                );
              })}
            </ul>
          </CardContent>
        </Card>
      ) : null}
      <SavedQueryFormDialog
        open={saveDialogOpen}
        onClose={() => setSaveDialogOpen(false)}
        mode="create"
        initialValues={saveInitialValues}
        onSuccess={handleSaveSuccess}
      />
    </div>
  );
}
