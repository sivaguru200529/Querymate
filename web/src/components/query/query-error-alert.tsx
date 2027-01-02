"use client";

import type { RefObject } from "react";
import { AlertCircle, AlertTriangle, RotateCcw } from "lucide-react";

import { Badge, Button } from "@/components/ui";
import type { BffErrorInfo } from "@/lib/backend/browser-client";

export interface QueryErrorAlertProps {
  readonly error: BffErrorInfo;
  readonly isSubmitting: boolean;
  readonly onRetry: () => void;
  readonly headingRef?: RefObject<HTMLHeadingElement | null>;
}

const STATUS_TITLES: Record<number, string> = {
  400: "Invalid request",
  403: "Access or verification error",
  404: "Resource unavailable",
  413: "Request payload too large",
  422: "Validation error",
  429: "Rate limit reached",
  500: "Internal processing error",
  502: "Backend service error",
  503: "Service unavailable",
  504: "Request timed out",
};

export function QueryErrorAlert({
  error,
  isSubmitting,
  onRetry,
  headingRef,
}: QueryErrorAlertProps) {
  const isUnknownOutcome = error.outcomeUnknown === true;
  const title =
    error.code === "SQL_VALIDATION_FAILED"
      ? "SQL validation rejected the query"
      : error.code === "EXECUTION_REJECTED"
        ? "Query execution rejected"
        : error.code === "QUERY_TIMEOUT"
          ? "Query execution timed out"
          : error.code === "DATABASE_UNAVAILABLE"
            ? "Database unavailable"
            : error.code === "EXECUTOR_BUSY"
              ? "Query executor is busy"
              : error.code === "LLM_RATE_LIMITED"
                ? "AI service rate limit reached"
                : error.code === "LLM_UNAVAILABLE"
                  ? "AI service unavailable"
                  : STATUS_TITLES[error.status] ?? "Query failed";

  const canOfferManualRetry =
    error.status !== 401 && error.status !== 404 && error.status !== 413;

  return (
    <div
      role="alert"
      className={
        isUnknownOutcome
          ? "flex flex-col gap-4 rounded-xl border border-warning-border bg-warning-soft p-5 text-foreground"
          : "flex flex-col gap-4 rounded-xl border border-error-border bg-error-soft p-5 text-foreground"
      }
    >
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div className="flex min-w-0 items-start gap-3">
          {isUnknownOutcome ? (
            <AlertTriangle
              className="mt-0.5 h-5 w-5 shrink-0 text-warning"
              aria-hidden="true"
            />
          ) : (
            <AlertCircle
              className="mt-0.5 h-5 w-5 shrink-0 text-error"
              aria-hidden="true"
            />
          )}
          <div className="flex min-w-0 flex-col gap-1.5">
            <div className="flex flex-wrap items-center gap-2">
              <h2
                ref={headingRef}
                tabIndex={-1}
                className="text-sm font-semibold tracking-tight outline-none sm:text-base"
              >
                {title}
              </h2>
              <Badge variant={isUnknownOutcome ? "warning" : "error"}>
                HTTP {error.status}
              </Badge>
            </div>
            <p className="text-sm leading-relaxed text-secondary">
              {error.message}
            </p>
            {isUnknownOutcome ? (
              <p className="text-xs leading-relaxed text-warning">
                The request outcome is unknown because the response did not
                complete. The backend may still have processed or executed this
                query. Please review your question before retrying manually.
              </p>
            ) : null}
            {error.retryAfterSeconds ? (
              <p className="text-xs font-medium text-secondary">
                Suggested wait before retrying: {error.retryAfterSeconds}{" "}
                seconds.
              </p>
            ) : null}
          </div>
        </div>

        {canOfferManualRetry ? (
          <Button
            type="button"
            variant="secondary"
            size="sm"
            disabled={isSubmitting}
            onClick={onRetry}
            className="min-h-11 shrink-0 sm:min-h-9"
          >
            <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
            Retry Query
          </Button>
        ) : null}
      </div>

      {error.issues && error.issues.length > 0 ? (
        <div className="flex flex-col gap-2 rounded-lg border border-border bg-surface p-3.5">
          <span className="text-xs font-medium tracking-wider text-muted uppercase">
            Validation details
          </span>
          <ul className="flex flex-col gap-1.5 text-xs text-secondary">
            {error.issues.map((issue, idx) => (
              <li
                key={`${issue.code}-${idx}`}
                className="flex flex-wrap items-baseline gap-2"
              >
                <Badge
                  variant={issue.severity === "error" ? "error" : "warning"}
                >
                  {issue.code}
                </Badge>
                <span className="min-w-0 break-words">{issue.message}</span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {error.requestId ? (
        <p className="font-mono text-xs text-muted">
          Reference ID: {error.requestId}
        </p>
      ) : null}
    </div>
  );
}
